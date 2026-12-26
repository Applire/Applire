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

"""Agent-door bridge over the ADR-046 reconciler (E045, US254 — ADR-054).

`submit_claims` testimony lands here: agent = interviewer, Applire = notary.
Each claim's free-text statement runs through the existing reconcile → stance →
apply chain with `agent_interview` provenance; receipts, confirmation parking
and the keyword-ledger upgrade reuse the interview/import seams — a new entry
point, not new machinery (vision §8 #6)."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from applire.exceptions import LLMTruncatedError, ReconcileFailedError
from applire.models.gap import GapAnalysis
from applire.providers.llm.base import LLMProvider
from applire.schemas.claims import (
    ClaimResult,
    ClaimsSubmission,
    SubmissionResult,
)
from applire.schemas.profile import MasterProfileData, ProfileMetadata
from applire.services.keyword_ledger import (
    _norm,
    assert_claimable_backed,
    upgrade_ledger_for_concepts,
)
from applire.services.interview.no_example import agent_follow_ups
from applire.services.profile.commit import (
    CommitProvenance,
    TurnGrounding,
    VaultWriteRevertedError,
    commit_ops,
)
from applire.services.profile.reconcile.engine import reconcile
from applire.services.profile.reconcile.placement import stamp_turn, with_earlier_placements
from applire.services.profile.reconcile.stance import denial_release_corpus

logger = logging.getLogger(__name__)

_SOURCE = "agent_interview"


def _derive_status(
    result: ClaimResult, *, has_applied_changes: bool, has_denial: bool
) -> str:
    """Documented precedence: error > needs_confirmation > conflict > applied
    > denial_recorded > no_change (the three lists are parallel — one claim
    can yield all). ``has_applied_changes``/``has_denial`` are passed
    separately from ``result.changes`` (#231): that list may carry BOTH a real
    op change and a denial receipt, and only the former counts as "applied" —
    a denial-only turn must read as its own honest status, never masquerade
    as an applied profile change."""
    if result.detail is not None:
        return "error"
    if result.confirmations:
        return "needs_confirmation"
    if result.conflicts:
        return "conflict"
    if has_applied_changes:
        return "applied"
    if has_denial:
        return "denial_recorded"
    return "no_change"


async def _latest_gap_analysis(
    job_id: uuid.UUID, db: AsyncSession, user_id: uuid.UUID
) -> GapAnalysis | None:
    """The OWNER's newest live gap analysis for a posting (ADR-092 cl. 3, S-17:
    the posting is shared — another user's ledger must never gate these claims)."""
    result = await db.execute(
        select(GapAnalysis)
        .where(
            GapAnalysis.user_id == user_id,
            GapAnalysis.job_analysis_id == job_id,
            GapAnalysis.deleted_at.is_(None),
        )
        .order_by(desc(GapAnalysis.created_at))
        .limit(1)
    )
    return result.scalar_one_or_none()


async def _validate_gap_claims(
    submission: ClaimsSubmission,
    job_id: uuid.UUID | None,
    db: AsyncSession,
    user_id: uuid.UUID,
) -> GapAnalysis | None:
    """Up-front, before ANY LLM spend: every `gap` must be an exact (normalized
    EQUALITY, never substring — the "Go"/"R"/"AI" over-flip trap) member of the
    job's latest keyword ledger. A non-member rejects the whole call — nothing
    partially applied."""
    gap_values = [c.gap for c in submission.claims if c.gap]
    if not gap_values:
        return None
    if job_id is None:
        raise ValueError(
            "claims with `gap` set require job_id (the gap must be an exact "
            "concept from that job's keyword ledger — see analyze_gaps)"
        )
    gap_row = await _latest_gap_analysis(job_id, db, user_id)
    members = {
        _norm(e.get("concept", ""))
        for e in (gap_row.keyword_ledger if gap_row else None) or []
    } - {""}
    if not members:
        raise ValueError(
            "no keyword ledger exists for this job — run analyze_gaps first, "
            "then copy exact `concept` strings from its output"
        )
    for value in gap_values:
        if _norm(value) not in members:
            raise ValueError(
                f"gap '{value}' is not a concept in the job's keyword ledger — "
                "copy the exact `concept` string from analyze_gaps output"
            )
    return gap_row


async def submit_agent_claims(
    submission: ClaimsSubmission,
    job_id: uuid.UUID | None,
    db: AsyncSession,
    provider: LLMProvider,
    *,
    user_id: uuid.UUID | None = None,
) -> SubmissionResult:
    """Reconcile a batch of agent-elicited claims into the vault.

    Sequential per claim (later claims see earlier claims' profile state).
    Raises LookupError for missing profile/job, ValueError for gap-contract
    violations (mapped to -32001/-32602 at the MCP layer). Each claim's write
    is assigned and FLUSHED by `commit_ops`; this door commits ONCE at the end,
    so the batch is still one transaction. A truncated or failed
    (`ReconcileFailedError`, R2-13) reconcile fails only its own claim.
    """
    # Lazy imports: applire.services.profile imports this package's siblings.
    from applire.ownership import OwnedNotFound
    from applire.services.job import get_job_for_user
    from applire.services.owner_resolution import resolve_user_id
    from applire.services.profile import get_profile_for_user
    from applire.services.session import get_ui_language

    uid = resolve_user_id(user_id, "agent_bridge.submit_agent_claims")
    record = await get_profile_for_user(db, uid)
    if record is None:
        raise LookupError("No profile found — import a CV or create a profile first")
    if job_id is not None:
        # ADR-092 cl. 5c: only a posting the caller is linked to (S-10: a foreign
        # id is the same "not found" as a missing one).
        try:
            await get_job_for_user(db, job_id, uid)
        except OwnedNotFound:
            raise LookupError(f"Job {job_id} not found") from None

    gap_row = await _validate_gap_claims(submission, job_id, db, uid)

    lang = await get_ui_language(db, user_id=uid)
    submission_id = str(uuid.uuid4())
    current = MasterProfileData.model_validate(record.profile_json)
    if current.metadata is None:
        current.metadata = ProfileMetadata(
            completeness_score=current.calculate_completeness()
        )

    results: list[ClaimResult] = []
    ledger_upgraded: list[str] = []
    for index, claim in enumerate(submission.claims):
        new_info: dict[str, object] = {"answer": claim.statement}
        if claim.question:
            new_info["question"] = claim.question
        if claim.gap:
            new_info["gap"] = claim.gap
        # MD-SG15 — the person's earlier replies to "which employer was that?".
        with_earlier_placements(new_info, current)

        try:
            rc = await reconcile(current, new_info, _SOURCE, provider, lang)
        except LLMTruncatedError as exc:
            # Data-loss guard (engine docstring): a truncated reconcile must not
            # half-merge — fail THIS claim, keep the batch going.
            results.append(
                ClaimResult(
                    index=index,
                    status="error",
                    detail=str(exc) or "LLM output truncated — restate the claim",
                )
            )
            continue
        except ReconcileFailedError:
            # R2-13 (Hazelnut build 4) — the reconcile call failed after its one
            # retry: THIS claim was not saved (never "no_change"); the batch goes
            # on, and `current` stays at its pre-claim state for the next claim.
            results.append(
                ClaimResult(
                    index=index,
                    status="error",
                    error_code="not_saved",
                    detail=(
                        "This claim was not saved — the AI reply could not be "
                        "read. Nothing was changed; restate the same claim to retry."
                    ),
                )
            )
            continue

        # MD-SG15 — a "which employer?" ask carries the claim it came from.
        stamp_turn(rc.ambiguities, question=claim.question, answer=claim.statement)

        # ADR-063 — the ONE write path. Apply, park confirmations/conflicts,
        # record this claim's denials, receipt and assign are all the
        # committer's invariant set now (the receipt in particular is no longer
        # conditional — a claim that changed nothing used to leave no trace).
        # Per claim, as before: later claims see earlier claims' profile state,
        # and each claim keeps its own receipt.
        try:
            committed = await commit_ops(
                db,
                rc.ops,
                CommitProvenance(
                    source=_SOURCE,
                    intake="agent_claims",
                    session_id=submission_id,
                    actor="agent",
                ),
                record=record,
                # §7.4 — the claim's own statement is this turn's grounding.
                # M-1c — the claim's own statement; a claim that stated
                # something and wrote nothing leaves a receipt.
                turn_text=claim.statement,
                # M5.1.4 — see the interview door; same reason, same receipt.
                empty_reason=rc.empty_reason,
                grounding=TurnGrounding(
                    text=claim.statement,
                    question=claim.question,
                    gap=claim.gap,
                    denials=list(rc.denials),
                    refused_denials=list(getattr(rc, "refused_denials", None) or ()),
                    refused_conflicts=list(getattr(rc, "refused_conflicts", None) or ()),
                ),
                ambiguities=list(rc.ambiguities),
                snapshot=None,
                embedding_provider=None,
            )
        except VaultWriteRevertedError as exc:
            # ADR-063 amended 2026-08-28 (#597) — same "fail only THIS claim,
            # keep the batch going" idiom as the LLMTruncatedError branch
            # above: nothing was persisted for this one claim, `current`
            # stays at its pre-claim state for the next claim in the batch,
            # and the batch's eventual `db.commit()` below never sees this
            # claim's (discarded) write.
            results.append(
                ClaimResult(
                    index=index,
                    status="error",
                    detail=(
                        "This claim could not be saved — the vault write was "
                        f"reverted ({exc.detail}). Please restate the claim."
                    ),
                )
            )
            continue

        current = committed.profile
        confirmations = committed.pending_confirmations
        denial_changes = committed.denials
        receipt_changes = committed.enrichment_record.changes

        if receipt_changes:
            # Ledger polarity seam. The #188 addressed-gate — only a claim that
            # actually changed the profile may flip its (pre-validated,
            # exact-member) concept — is preserved EXACTLY, but it has moved
            # from the door's `if` into `upgrade=`: it now gates the upgrade,
            # not the whole block.
            #
            # #352: gating the block on `applied.changes` also gated the ADR-059
            # denial floor, and a pure denial ("actually scratch that, I have
            # never touched Kubernetes") produces no ops. So the one claim that
            # is a retraction was the one claim the floor never saw, and an
            # entry an earlier claim in the SAME batch had already flipped to
            # `direct`/`claimable` survived the candidate taking it back — the
            # stale row being the one both writers read. ADR-059 clause 3:
            # polarity is consulted at EVERY ledger write seam.
            if (
                claim.gap
                and gap_row is not None
                and gap_row.keyword_ledger
                and (committed.changes or denial_changes)
            ):
                # #341 — door parity (ADR-058 clause 2). The interview door
                # (session.py) passes the candidate's live denials into this
                # call; this door never did, so ``upgrade_ledger_for_concepts``'
                # second floor — the live, same-session denial check — was
                # structurally unreachable on the agent channel and only the
                # persisted-status floor applied. The sharp case is INSIDE one
                # claim: the committer has already written this turn's
                # denials onto ``current.metadata``, so a mixed
                # statement ("Docker ja, Kubernetes nie angefasst") would
                # otherwise flip its own denied concept to claimable with the
                # denial sentence as the backing evidence — the exact ADR-059
                # run-#7 blocker, one door over.
                # ADR-064/#486 — the raw DeniedConcept shape, so this seam
                # asserts the durable denial's own `denial_level` instead of
                # defaulting every denial it records to "direct".
                denied_concepts = [
                    d.model_dump(mode="json")
                    for d in current.metadata.denied_concepts
                    if d.concept
                ]
                # #351 — same door parity, one level down: the containment
                # branch of the denial predicate needs the vault's own
                # attestations to judge against, or it fail-closes and records a
                # denial of every concept merely CONTAINED in a denied
                # compound. Built from `current` (post-apply, pre-persist), so
                # this claim's own new evidence counts.
                # #480 §7.5(a) / ADR-059 amended 2026-08-09 — site 5 of five.
                # ATTESTED ENTITY LABELS only: an `unconfirmed` entry backs
                # nothing (ADR-061 clause 3, step 1), and neither does a
                # sentence the candidate typed into a document (step 2).
                vault_corpus = denial_release_corpus(
                    current.model_dump(mode="json")
                )
                new_ledger, changed = upgrade_ledger_for_concepts(
                    gap_row.keyword_ledger,
                    [claim.gap],
                    claim.statement,
                    denied_concepts=denied_concepts,
                    upgrade=bool(committed.changes),
                    vault_corpus=vault_corpus,
                )
                # #318 / ADR-061 — the affirmative invariant, at this door too
                # (ADR-058 door parity): a claimable row with no vault evidence
                # must be impossible whichever door wrote it. `current` is the
                # post-apply, pre-persist profile, so THIS claim's own new
                # evidence counts — a claim whose ops landed still upgrades;
                # one whose ops the stance guard dropped no longer does.
                new_ledger, violations = assert_claimable_backed(
                    new_ledger,
                    current.model_dump(mode="json"),
                    seam="agent submit_claims",
                )
                if changed or violations:
                    # Plain _JSON column — reassign the WHOLE attribute so
                    # SQLAlchemy flags it dirty (session.py:1278 parity).
                    gap_row.keyword_ledger = new_ledger
                if changed:
                    # Echo the CANONICAL ledger concept, not the caller's
                    # casing (membership is normalized equality).
                    entry = next(
                        (
                            e
                            for e in new_ledger
                            if _norm(e.get("concept", "")) == _norm(claim.gap)
                        ),
                        None,
                    )
                    # ``changed`` is also True when the floor RECORDED the
                    # concept as denied. That is a real ledger write worth
                    # persisting, but it is the opposite of an upgrade —
                    # reporting it in ``ledger_upgraded`` would tell the agent
                    # its claim was accepted as a strength. The denial reaches
                    # the caller honestly, as a receipt FieldChange in
                    # ``changes``.
                    canonical = entry.get("concept", "") if entry else claim.gap
                    # `not claimable` covers both the ADR-059 floor writing
                    # `denied` and the #318 invariant healing an unbacked row
                    # to `gap`: neither is a strength the agent may be told it
                    # gained.
                    if entry is not None and not entry.get("claimable"):
                        # #352 — the reversal case: an EARLIER claim in this
                        # same batch put this concept into ``ledger_upgraded``.
                        # The wire report is part of the state the upgrade
                        # wrote, so the retraction has to reach it too — a
                        # batch that ends with a denied entry must not still
                        # report the concept as upgraded.
                        ledger_upgraded[:] = [
                            c for c in ledger_upgraded if _norm(c) != _norm(canonical)
                        ]
                    else:
                        ledger_upgraded.append(canonical)

        result = ClaimResult(
            index=index,
            status="no_change",
            changes=receipt_changes,
            confirmations=confirmations,
            conflicts=committed.conflicts,
            # #853 shape 2 — the one question owed per no-example item.
            follow_up_questions=agent_follow_ups(list(getattr(rc, "no_example", None) or ()), lang),
        )
        result = result.model_copy(
            update={
                "status": _derive_status(
                    result,
                    has_applied_changes=bool(committed.changes),
                    has_denial=bool(denial_changes),
                )
            }
        )
        results.append(result)

    # The committer already assigned and FLUSHED each claim's write; this door
    # still owns the transaction (ADR-063 amended clause 6 — dropping this line
    # is a silent no-write, which is what the door-level test detects).
    await db.commit()
    from applire.services.profile.language_hint import raise_after_write

    await raise_after_write(db, provider, user_id)  # ADR-111

    return SubmissionResult(
        submission_id=submission_id,
        results=results,
        ledger_upgraded=ledger_upgraded,
        pending_review_count=sum(
            len(r.confirmations) + len(r.conflicts) for r in results
        ),
    )
