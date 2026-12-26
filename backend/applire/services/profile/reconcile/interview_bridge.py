# Copyright (C) 2024-2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""Interview-path bridge over the ADR-046 reconciler (US182a).

The interview holds profile JSONB dicts; the engine works on MasterProfileData.
This helper does the model bridge once, commits the turn through ADR-063's
`commit_ops`, and maps engine Conflicts to the interview's ConflictSummary.

#480 PR 2 — it takes the session and the profile row because it IS the
interview's intake adapter, the same shape `submit_testimony` and the
agent-claims bridge took in PR 1: reconcile, then hand the ops and the turn's
grounding to the one write path. It **flushes and never commits** (ADR-063
amended clause 6) — `services/session.py` writes `session.state` in the same
transaction as the vault, and splitting that could desync "gap addressed" from
the profile. Both doors keep their own `db.commit()`."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from applire.models.profile import MasterProfile
from applire.providers.llm.base import LLMProvider
from applire.schemas.profile import (
    Conflict,
    FieldChange,
    MasterProfileData,
    PendingConfirmation,
)
from applire.schemas.session import ConflictSummary
from applire.services.profile.commit import (
    CommitProvenance,
    TurnGrounding,
    commit_ops,
)
from applire.services.profile.entity_label import label_for
from applire.services.profile.reconcile.engine import reconcile
from applire.services.profile.reconcile.op_receipt import OP_RECEIPT_REASONS
from applire.services.profile.reconcile.placement import (
    PLACEMENT_KEY,
    stamp_turn,
    with_earlier_placements,
)
from applire.services.profile.reconcile.restatement import hold_back_restatements
from applire.services.profile.replace_loop import propose_replacements, still_held
from applire.services.profile.reconcile.stance import OFFERED_CHOICES_KEY
from applire.utils.display import format_display_value

_SOURCE = "interview"


@dataclass
class InterviewTurnResult:
    profile_dict: dict
    changes: list[FieldChange]
    addressed: bool  # True iff the answer produced at least one profile change
    conflict_summaries: list[ConflictSummary] = field(default_factory=list)
    # The engine's ambiguities plus the applier's own, in that order — since
    # #480 PR 2 these are the committer's `PendingConfirmation`s (question,
    # options and context are identical). Since PR 5 they are ALSO parked on
    # `metadata.pending_confirmations`, and these objects carry the very
    # `confirmation_id` the session persists and hands back to
    # `ResolveConfirmation` to clear the park.
    pending_confirmations: list[PendingConfirmation] = field(default_factory=list)
    # #231 — True iff this turn recorded a NEW/refreshed explicit denial (even
    # when `addressed` is False, i.e. nothing else in the profile changed).
    # Kept separate from `addressed`: a denial must never gate the ledger
    # upgrade / gap-advance logic that `addressed` drives (F8 — denying a
    # skill must not read as "resolved this gap").
    denial_recorded: bool = False
    # ADR-064 — the raw concept text(s) this turn's `record_denials` call
    # touched (mirrors `result.denials`, stripped). The interview's denial
    # transfer-probe trigger (session.py) reads this to find WHICH concept to
    # check for JD-criticality / probed-state — never re-parses the answer.
    denied_concepts: list[str] = field(default_factory=list)
    # #763 (SF-LLM.7 / SF-LLM.3) — the turn's "nothing was recorded" receipt,
    # read off the very `not_applied` item the committer persisted for the
    # Health hub (`witness.compute_no_write`, M-1c). One of the three
    # `no_write*` reasons, or None when the turn wrote something or stated
    # nothing positive. NO new judgement: this only carries what the
    # applier's own predicate already decided to the interview's response.
    no_write_receipt: str | None = None
    # Sorbet invite-gate WP-V — the bullet-replace loop's proposals for this
    # turn (``ReplaceProposal.as_state``), each to be put to the person as one
    # closed question. Empty unless the caller asked (``propose_replace``).
    replace_proposals: list[dict] = field(default_factory=list)
    # Sorbet invite-gate WP-V round 3 (adv/vault NF-1) — a closed answer of this
    # turn (the replace, leadership-kind or size chip) wrote the vault through
    # its own `commit_ops` call. Kept apart from `addressed` on purpose:
    # `addressed` drives the ledger upgrade and the cluster re-judge, which a
    # chip answer never triggered; this flag only lets the turn SAY it wrote.
    decided: bool = False
    # The profile's `updated_at` after this turn moved the row (reconcile or
    # chip; NF-12: also a denial- or dispute-only turn); None when it did not.
    # Carried to `profile_updated_at`.
    written_at: datetime | None = None
    # #853 shape 1 — the reconciler's denials this turn did NOT record (the
    # answer names neither the item nor a negation); on the turn's record too.
    refused_denials: list[str] = field(default_factory=list)
    # #853 shape 2 — the items the person only said they cannot give an example
    # of (``ReconcileResult.no_example``): the session asks the one follow-up.
    no_example: list[str] = field(default_factory=list)


#: The `ImportNotApplied.reason` values `witness.compute_no_write` emits — the
#: closed set the interview receipt (#763) may carry. Every other reason on the
#: channel (an import's figure/op items, an attribution answer's outcome) has
#: its own surface and is not an interview receipt.
NO_WRITE_REASONS = frozenset({"no_write", "no_write_already_known", "no_write_question_only"})


def no_write_receipt_of(not_applied, *, nothing_else: bool = False) -> str | None:
    """The turn's no-write receipt reason, or None (#763).

    Reads the committed record's `not_applied`, never recomputes it: the Health
    hub and the interview must say the same thing about the same turn, so both
    read the one item the applier wrote (`apply.py`'s M-1c block).
    """
    for item in not_applied or ():
        if item.reason in NO_WRITE_REASONS:
            return item.reason
    # RULING T-4 (b) — an op the profile took nothing of has its own receipt, and a
    # turn with nothing else to show is still told that nothing was recorded.
    if nothing_else and any(i.reason in OP_RECEIPT_REASONS for i in not_applied or ()):
        return "no_write"
    return None


def _to_summary(conflict: Conflict, profile: MasterProfileData | None) -> ConflictSummary:
    """#604 — name the entry the dispute hangs off, not just the field.

    The live interview's ``ConflictCard`` showed ``end_date: "2019-12" vs
    "2020-01"`` with no way to tell WHICH job — the very defect #626 fixed in
    the Health hub, still standing here because this card is fed by a second
    mechanism. ``Conflict.entity_id`` (#218) already carried the answer on
    both paths; both now resolve it through the same module.
    """
    return ConflictSummary(
        conflict_id=conflict.conflict_id,
        field=conflict.field,
        old_value=format_display_value(conflict.existing_value),
        new_value=format_display_value(conflict.incoming_value),
        entity_label=label_for(profile, conflict.entity_id),
        section=conflict.section or None,
        source=conflict.source,
    )


def _frames_answer(choice: dict, cut_opening: str | None) -> bool:
    """MD-Q13 N5: ``choice`` is the opening cut as the answer's prefix and
    carries the concept it asked about."""
    concept = choice.get("answers_concept")
    return (
        isinstance(cut_opening, str)
        and isinstance(choice.get("text"), str)
        and choice["text"].strip() == cut_opening.strip()
        and isinstance(concept, str)
        and bool(concept.strip())
    )


async def reconcile_interview_turn(
    db: AsyncSession,
    *,
    profile_record: MasterProfile,
    gap: str,
    question: str,
    answer: str,
    provider: LLMProvider,
    session_id: str,
    lang: str = "en",
    record_source: str = _SOURCE,
    intake: str = "interview",
    offered_choices: list[dict] | None = None,
    cut_opening: str | None = None,
    document_kind: str | None = None,
    document_id: str | None = None,
    propose_replace: bool = False,
    answer_about: str | None = None,
    placement: dict[str, str] | None = None,
    spoken: str | None = None,
) -> InterviewTurnResult:
    """Reconcile one interview answer into the vault. ONE write path.

    ``propose_replace`` (Sorbet invite-gate WP-V; the interview session only):
    a new bullet that rewords a held bullet with more detail runs the
    bullet-replace loop after the commit; its proposals come back on
    ``replace_proposals`` for the session to ask the person about. Nothing of
    the loop is written here.

    Everything this bridge used to do inline after `apply_ops` — record the
    denials, build the receipt, append the trail, hand a dict back for the
    caller to assign — is the committer's invariant set since #480 PR 2. What
    is left is the interview's own wire shape: the engine call, and the mapping
    of the committed outcome onto the interview's DTOs.

    Two holes close by construction. The trail was gated on
    `if receipt_changes:`, so a turn that changed nothing left no trace it had
    happened; it is unconditional now. And the completeness recompute, which
    was import-only, now runs on every turn (ADR-063 amendment (4)).

    R2-13 (Hazelnut build 4): a failed reconcile call raises
    ``ReconcileFailedError`` out of this function BEFORE ``commit_ops`` — the
    answer was not saved, and the caller says so (the interview turn's
    ``not_saved`` state; the profile-enrich door's 503 ``not_saved``). It is
    never committed as an empty, "changed nothing" turn.

    783:60 (Hazelnut build 4, ruling V-3 = A): the CV assist's accepted answer
    rides this same door — the turn is interview-shaped (an Applire-authored
    gap + question, the candidate's answer) so the reconciler and its stance
    guards read it exactly as an interview turn; only the durable record
    differs (``record_source="testimony"``, ``intake="cv_assist"``), and it
    names the CV it was given from (``document_kind``/``document_id``, A-5):
    that CV already carries the suggestion, so its cue does not fire on it.

    ``placement`` (MD-SG15): this call re-reads a turn because the person
    answered the merge's "which employer was that?" card —
    ``{"statement": <the clause>, "answer": <their reply>}``.

    ``spoken`` (TF-6): the sentences ``answer`` was cut from, for the title check.
    """
    before = MasterProfileData.model_validate(profile_record.profile_json)
    new_info = {"gap": gap, "question": question, "answer": answer}
    # G-3 (ADR-064 amended 2026-11-04): the choices Applire offered that this
    # answer contains (``choice_grounding.offered_choices_in_answer``), each
    # with the concepts it names WITHOUT claiming. Carried only when there is
    # one, so an ordinary turn's NEW INFORMATION is unchanged. A list, not a
    # string: the grounding corpus (``stance._raw_grounding_text``) reads the
    # string fields only, so Applire's choice text never becomes testimony
    # through this key — the answer itself already carries what was selected.
    if offered_choices:
        new_info[OFFERED_CHOICES_KEY] = [
            {
                "text": c["text"],
                "names_without_claiming": list(c.get("names_without_claiming") or []),
                # UAT-2 (ADR-064 amended 2026-11-08): a sent honest bridge's no.
                "states_no_to": list(c.get("states_no_to") or []),
                # MD-Q11 F8: a clicked opening's concept, structurally — the
                # answer after "Zu OEE:" is about OEE, whatever the question
                # named. MD-Q13 N5: only for the opening cut as the answer's
                # PREFIX ("Bei MES nein. Zu OEE: ja" is not about OEE only).
                **({"answers_concept": c["answers_concept"]}
                   if _frames_answer(c, cut_opening) else {}),
            }
            for c in offered_choices
            if isinstance(c, dict) and isinstance(c.get("text"), str)
        ]
    # MD-Q11 F8: the clicked opening's ONE concept, next to the answer it frames.
    about = {
        c["answers_concept"].strip()
        for c in offered_choices or []
        if isinstance(c, dict) and _frames_answer(c, cut_opening)
    }
    if len(about) == 1:
        new_info["answer_about"] = next(iter(about))
    # #853 shape 2 — the reply to the no-example follow-up ("Hast du damit
    # gearbeitet, auch ohne konkretes Beispiel?") is about THAT item: "damit"
    # names nothing, so the item travels structurally, exactly like a clicked
    # opening's concept (rule 9's ``answer_about``).
    if answer_about and answer_about.strip():
        new_info["answer_about"] = answer_about.strip()
    # MD-SG15 — the reply on the card, and every reply recorded before it.
    if placement:
        new_info[PLACEMENT_KEY] = dict(placement)
    with_earlier_placements(new_info, before)
    result = await reconcile(
        before, new_info, _SOURCE, provider, lang, **({"spoken": spoken} if spoken else {})
    )
    # MD-SG15 — a "which employer?" ask carries the turn it came from, so the
    # card answer can re-read the person's own words.
    stamp_turn(result.ambiguities, question=question, answer=answer)
    # D-17 (Hazelnut build 5, ADR-046 + ADR-063 amended) — the import's
    # restatement check on this door too: an answer that retells a held fact
    # comes back as new bullets onto the entry that holds it, and the reconcile
    # prompt's "not a SECOND TIME" rule does not stop it (delivery run 3: 4 of
    # 5 write-back turns). One small call, only when a turn adds bullets to an
    # entry that already holds some; fail-open; nothing held is touched.
    # Q3-4 (Sorbet wave 2b, rulings Q3-4 / Q8-3): on this door only, a new
    # bullet the model says states EVERY fact of one held bullet of the entry
    # and adds detail replaces that bullet (with an undo on the profile); any
    # doubt keeps both bullets.
    reworded: list[dict[str, str]] | None = [] if propose_replace else None
    ops, restated = await hold_back_restatements(
        before, result.ops, provider, replace=True, reworded=reworded
    )

    basis_before = profile_record.updated_at  # NF-12: did this turn move the row?
    committed = await commit_ops(
        db,
        ops,
        CommitProvenance(
            source=record_source,
            intake=intake,
            session_id=session_id,
            actor="candidate",
            document_id=document_id,
            document_kind=document_kind if document_id is not None else None,
        ),
        record=profile_record,
        # §7.4 — a turn-based intake passes its turn text; the committer records
        # the reconciler's own denial verdict about it (#231), so this bridge no
        # longer calls `record_denials` itself. Stance and attribution already
        # ran over the same text inside `reconcile()` above.
        # M-1c — the answer's own words, so a turn that stated something and
        # wrote nothing leaves a receipt instead of silence.
        turn_text=answer,
        # M5.1.4 — the reconciler's own reason for an empty batch, so the
        # no-write receipt says WHY instead of only THAT.
        empty_reason=result.empty_reason,
        grounding=TurnGrounding(
            text=answer, question=question, gap=gap, denials=list(result.denials),
            refused_denials=list(getattr(result, "refused_denials", None) or ()),
            refused_conflicts=list(getattr(result, "refused_conflicts", None) or ()),
        ),
        ambiguities=list(result.ambiguities),
        # Ambiguities are parked DURABLY since #480 PR 5 built the matching
        # clear (`ResolveConfirmation`). The interview still answers its own
        # asks in session state (#187), but that path now also clears the
        # metadata park through the op — so an answered ask cannot resurface in
        # a later session, and an ABANDONED one is still owed to the candidate
        # instead of dying with the session that raised it.
        # ADR-063 amendment (5) — an interview turn snapshots NOTHING. Ten of
        # them would otherwise evict the import snapshot the undo exists for.
        snapshot=None,
        restated=restated,
    )

    # The POST-commit profile: a conflict was flagged against the entity this
    # record now holds, so it is the one that resolves `entity_id`. Validated
    # once per turn, not once per conflict.
    after: MasterProfileData | None = (
        MasterProfileData.model_validate(committed.record.profile_json)
        if committed.conflicts
        else None
    )

    proposals: list[dict] = []
    if reworded:
        proposals = [
            p.as_state()
            for p in await propose_replacements(
                provider, still_held(committed.record.profile_json, reworded)
            )
        ]

    return InterviewTurnResult(
        profile_dict=committed.record.profile_json,
        changes=committed.enrichment_record.changes,
        # `addressed` stays exactly "did positive content land" — a denial must
        # never read as "this gap was addressed" (F8: it drives the ledger
        # upgrade + gap-advance logic in session.py). `CommitResult` keeps that
        # separation for us: denials and demotions have their own lists and are
        # deliberately absent from `changes`.
        addressed=bool(committed.changes),
        conflict_summaries=[_to_summary(c, after) for c in committed.conflicts],
        pending_confirmations=committed.pending_confirmations,
        denial_recorded=bool(committed.denials),
        denied_concepts=[d.strip() for d in result.denials if d and d.strip()],
        no_write_receipt=no_write_receipt_of(
            committed.enrichment_record.not_applied,
            nothing_else=not (
                committed.changes or committed.conflicts or committed.pending_confirmations
                or committed.denials
            ),
        ),
        replace_proposals=proposals,
        refused_denials=list(getattr(result, "refused_denials", None) or ()),
        no_example=list(getattr(result, "no_example", None) or ()),
        # NF-12 (adv/vault re-probe 2) — the row's basis whenever this turn
        # moved it: a denial or a parked dispute moves it too (tb t4).
        written_at=(
            committed.record.updated_at
            if committed.record.updated_at != basis_before else None
        ),
    )
