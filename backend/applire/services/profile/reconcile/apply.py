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

"""ADR-046 — the deterministic op applier.

``apply_ops`` folds a list of typed reconciliation ops (``ops.py``) into a
Master Profile. It is a PURE function: it operates on a deep copy, never
touching the input, the DB, or any LLM. The caller owns persistence and the
ADR-042 pre-merge snapshot.

Op semantics implement ADR-013 additive-merge rules (alias-fold, case-insensitive
bullet dedup) but trust the LLM's entity-matching choices — the applier never
re-decides whether two entities are "the same"; it merges into the ``target`` it
was given and creates a new entity when ``target`` is ``None``.
"""
from __future__ import annotations

import json
import logging
import re
import types
import typing
import unicodedata
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, Union

from pydantic import BaseModel, TypeAdapter, ValidationError

from applire.schemas.profile import (
    Certification,
    Conflict,
    EducationEntry,
    ExperienceBase,
    FieldChange,
    ImportNotApplied,
    MatchReceipt,
    KeptSeparateReceipt,
    RestatedReceipt,
    Language,
    MasterProfileData,
    ProfileMetaBlock,
    ProjectEntry,
    Publication,
    SignatureStory,
    Skill,
    USER_MANAGED_PERSONAL_INFO_FIELDS,
    VAULT_SECTIONS,
    VolunteerActivity,
    DatedRoleAlias,
    WorkEntry,
    normalise_partial_date,
    ExtractionReview,
)

from applire.services.profile.role_facts import project_profile_role_facts

from applire.services.profile.reconcile.dedupe import (
    DupeVerdict,
    classify_certification_dupe,
    classify_dupe,
    classify_education_dupe,
    classify_engagement_dupe,
    education_dates_exclude,
    education_institution_is_same,
)
from applire.services.profile.reconcile.confirmations import (
    entity_dupe_confirmation,
    resolve_option_key,
    skill_containment_confirmation,
    skill_overlap_confirmation,
)
# Bug #723 — the attribution family's RESOLUTION. The plan is computed there
# (pure, beside the guard that raised the ask — ADR-066, one implementation of
# employer attribution) and executed here, where the profile is being edited.
from applire.services.profile.reconcile.attribution import (
    _held_label,
    plan_attribution_resolution,
    EVIDENCE_LINK_FIELDS,
)
from applire.services.profile.label_text import truncate_at_word
from applire.services.profile.reconcile.role_end import (
    BOOL_CONFLICT_FIELDS,
    DATE_CONFLICT_FIELDS,
    DATED_ENTRY_SECTIONS,
    UNREADABLE,
    coerce_conflict_value,
    role_end_verdict,
)
from applire.services.profile.reconcile.witness import compute_no_write
from applire.services.profile.reconcile import aliases as _aliases
from applire.services.profile.reconcile import op_receipt as _op_receipt
from applire.services.profile.reconcile.second_wording import record_removals
from applire.services.profile.reconcile.entity_answer import listed_labels, waiver_ref
from applire.services.profile import names as _names
from applire.services.profile.language_names import canonical_language, same_language
from applire.services.profile.reconcile.ops import (
    LEADERSHIP_KIND_FIELDS,
    TEXT_LIST_FIELDS,
    text_list,
    AddBullets,
    AddRole,
    ApplyImportMerge,
    CloseRole,
    CommitOp,
    DemoteSkill,
    EscalateDenialLevel,
    FlagConflict,
    MarkProbeAsked,
    MatchExisting,
    ReplaceSection,
    SeparateMatch,
    ConfirmMatch,
    WithdrawDenial,
    RecordNoFigure,
    WithdrawNoFigure,
    RestoreDenialCheck,
    SetAvailability,
    DismissAvailabilityReminder,
    MergeEntries,
    KeepEntriesSeparate,
    RecordEntryIdentityVerdicts,
    RequestConfirmation,
    ResolveConfirmation,
    ResolveField,
    RecordLanguageHints,
    SwapNameLanguages,
    RemoveNameLanguages,
    SetNameWordings,
    SetField,
    SetPersonalInfo,
    SetProfileMeta,
    SetSummary,
    UpsertCertification,
    UpsertEducation,
    UpsertLanguage,
    UpsertProject,
    UpsertPublication,
    UpsertSkill,
    UpsertStory,
    UpsertVolunteer,
    UpsertWork,
)
from applire.content_log import content_logger
from applire.content_log import label

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

_PROFICIENCY_ORDER = {"basic": 0, "intermediate": 1, "advanced": 2, "expert": 3}


def _promote_to_confirmed(entity: Any, op_status: str) -> bool:
    """THE promote-only merge rule, in one place — used by all four merge sites
    (skill user-confirmed merge, skill near-dupe auto-merge, certification
    merge, language merge). Returns True iff it moved ``entity.status``.

    ADR-061 clause 3: a merge only ever PROMOTES an existing entry to
    ``confirmed``, never demotes one — a later, weaker mention must not erase
    an already-established vault fact.

    ADR-061 amended 2026-08-08 (#485), and this is why the rule is a function
    rather than four copies of an ``if``: with ``denied`` in the skill status
    vocabulary, the original condition (``existing.status != "confirmed"``)
    reads a retracted entry as merely "not yet confirmed" and silently
    resurrects it — a CV re-import naming the skill suffices, which is the
    live vector the adversarial pass found. **Nothing leaves ``denied`` except
    the explicit ADR-059 un-denial act**, which does not exist yet, so no
    ordinary op may move a denied entry at all.

    The certification and language sites cannot hold ``denied`` today (#485
    scopes the taxonomy change to skills), but they call the same helper: the
    invariant is stated once, so a later widening of the taxonomy cannot land
    with three of the four sites still promoting out of it.
    """
    if op_status != "confirmed":
        return False
    if entity.status == "confirmed":
        return False
    if entity.status == "denied":
        return False
    entity.status = "confirmed"
    return True


def _merge_declared_proficiency(existing: str | None, incoming: str | None) -> str | None:
    """ADR-061 clause 5 — a declared proficiency is a ceiling, not a floor.

    ``existing`` is the tier already recorded on the profile's skill. A prior
    incident (#304) had this merge keep-the-higher-of-two, which let a second
    write (interview or import) silently ratchet a deliberately modest
    self-declaration (e.g. ``"Anwender"`` → ``basic``) up to ``expert`` on the
    next import. An explicit self-declaration is the strongest evidence this
    system has about a claim's strength, so once ``existing`` carries a
    recognised tier it is **never raised** by a later write — regardless of
    what ``incoming`` says.

    ``incoming`` only fills the slot when ``existing`` carries no recognised
    tier at all (``_PROFICIENCY_ORDER.get(existing)`` is ``None``) — "the page
    was silent" — which also closes the sibling defect named alongside this
    one: the old code's ``.get(existing.proficiency, 1)`` fallback silently
    asserted *at least intermediate* for an unrecognised value. That default
    is gone; an unrecognised existing value is genuinely unknown, not a floor.
    """
    if incoming is None:
        return existing
    if _PROFICIENCY_ORDER.get(existing) is None:
        return incoming
    return existing


def _prefer_mixed_case_spelling(existing: str, incoming: str) -> str:
    """#602/#620 — a layout-driven extraction (e.g. a table CV) can render an
    employer ALL-CAPS while another source states the ordinary mixed-case
    rendering of the SAME name. A deterministic preference between two
    SPELLINGS of one name, never a judgement about whether two names are the
    same entity — callers apply this only where identity is already settled
    (an explicit ``target``, or an entity the caller's own near-dupe
    instrument already matched).

    Fires only when both sides are, ignoring case, the identical string
    (``_norm`` — NFC + casefold) AND the existing value is all-uppercase while
    the incoming one is not — i.e. incoming actually carries mixed case to
    prefer. Any other pairing (both mixed case, both ALL-CAPS, or genuinely
    different names) is left to the caller's existing rule unchanged.
    """
    if (
        existing
        and incoming
        and existing.isupper()
        and not incoming.isupper()
        and _norm(existing) == _norm(incoming)
    ):
        return incoming
    return existing


class ApplyResult(BaseModel):
    """The outcome of applying a batch of ops (no persistence)."""

    profile: MasterProfileData
    changes: list[FieldChange] = []
    conflicts: list[Conflict] = []
    pending_confirmations: list[RequestConfirmation] = []
    # #485 — receipts for `demote_skill` ops, kept OFF `changes` on purpose.
    #
    # `bool(applied.changes)` is read by four gates that all mean the same
    # thing: "this turn produced positive, gap-addressing content" — the
    # interview's `addressed` flag (F8: a denial must never read as "resolved
    # this gap"), the `_derive_status` wire status on both agent doors, and —
    # sharpest — `agent_bridge`'s `upgrade=bool(applied.changes)` ledger gate,
    # where a pure retraction counting as a change would request an upgrade
    # with the candidate's own denial sentence as the backing evidence (the
    # ADR-059 run-#7 blocker, #352).
    #
    # A demotion is the exact opposite of gap-addressing content, so it gets
    # its own list — the same separation #231 already makes for `record_denials`
    # receipts, one layer down. Callers FOLD this into the turn's
    # `EnrichmentRecord` (ADR-059 clause 1: negative testimony is receipted
    # like positive) and must never fold it into an addressed/upgrade gate.
    demotions: list[FieldChange] = []
    # #480 PR 7 — receipts for the two ADR-064 bookkeeping ops
    # (`MarkProbeAsked`, `EscalateDenialLevel`), kept off `changes` for exactly
    # the reason `demotions` is: both are acts about what the candidate ruled
    # OUT, and `bool(changes)` is read by four gates that all mean "this turn
    # produced positive, gap-addressing content". An escalation counting as a
    # change would ask the ledger for an upgrade backed by the candidate's own
    # denial sentence (#231/#352, the ADR-059 run-#7 blocker).
    #
    # The committer folds this into `CommitResult.denials`, alongside the
    # receipts its own `record_denials` invariant path produces — the two are
    # the same KIND of receipt and belong on the same channel.
    denials: list[FieldChange] = []
    # #480 PR 2 — receipt metadata only an intake can compute, carried out to
    # the committer so it can land on the `EnrichmentRecord` that intake's write
    # mints. Set exclusively by `ApplyImportMerge` (US161 merge statistics,
    # ADR-041 amended); `None` for every other batch, which is what
    # `EnrichmentRecord.reconciliation` already means ("merge records only").
    reconciliation: dict[str, dict[str, int]] | None = None
    # #615 (ADR-063 amended 2026-08-28, second entry) — the SAME carried-
    # predicate facts `reconciliation` above is derived from, riding the
    # identical path onto the committer's `EnrichmentRecord`. Set exclusively
    # by `ApplyImportMerge`; empty for every other batch.
    not_applied: list[ImportNotApplied] = []
    # #707 — `match_existing` receipts: recognised-as-present, nothing written.
    # Kept OFF `changes` on purpose (see `schemas.profile.MatchReceipt`).
    matched: list[MatchReceipt] = []
    # D-B3V6 — second-source bullets held back as restatements (import only).
    restated: list[RestatedReceipt] = []
    kept_separate: list[KeptSeparateReceipt] = []  # FS-6
    # 783:L41 — the ingest's extraction review outcome; set exclusively by
    # `ApplyImportMerge`, `None` for every other batch.
    extraction_review: ExtractionReview | None = None


@dataclass(frozen=True)
class UserConfirmedEngagement:
    """The candidate's ANSWER to a parked ENGAGEMENT-dupe confirmation.

    Founder ruling V-5 (2026-09-09). Sibling of :class:`UserConfirmedSkill`, and
    deliberately built to its precedent rather than to a new pattern: a
    CAPABILITY on the ``apply_ops`` / ``commit_ops`` call path, supplied by the
    adapter that read the answer out of session state — never a field on an op
    the model can emit (ADR-063 clause 1's governing rule; what this authorises
    is a BYPASS of the #177 near-dupe guard, and one hallucinated key must not
    be able to switch that guard off).

    **The hole it closes.** When ``classify_engagement_dupe`` returned
    AMBIGUOUS, the applier parked a question and left the op's ``ref``
    unmapped — correct, "ask, never guess". But nothing ever applied the
    answer: ``_apply_resolve_confirmation`` is bookkeeping by design and
    ``session._apply_interview_confirmation`` returned early for anything that
    was not a SKILL confirmation ("entity-merge resolution is out of #187's
    scope"). So the candidate answered, the park closed with a receipt saying
    their answer was recorded, and the station, the project or the volunteering
    — plus any bullets carried onto ``context["pending_bullets"]`` — were gone.
    Reproduced before the fix in ``test_confirmation_carried_bullets_are_lost``.

    ``ref`` keys the waiver to ONE op in the batch, for the same reason
    ``UserConfirmedSkill.name`` does: a bare boolean would make the bypass's
    reach depend on what else the caller happened to put in the list.

    ``decision`` is the stable ``option_key`` (#669), never a rendered string —
    the whole point of that build is that the identity is language-independent.
    ``"distinct"`` creates the entry with the guard waived; ``"merge"`` folds it
    into ``target_id``.
    """

    ref: str
    decision: Literal["distinct", "merge"]
    #: The existing entity the candidate said this is the same as. Required for
    #: ``"merge"``; ignored for ``"distinct"``. Carried on the confirmation's
    #: context as ``existing_ids`` by the builders, so the resolution never has
    #: to re-run identity matching on a rendered label.
    target_id: str | None = None


@dataclass(frozen=True)
class UserConfirmedSkill:
    """The candidate's ANSWER to a parked skill-dedupe confirmation (#187).

    #480 PR 7, ADR-063 amended 2026-08-09 (third entry) ruling 5. This is a
    CAPABILITY, not an op: it travels on the ``apply_ops`` / ``commit_ops`` call
    path, supplied by the adapter that read the answer out of session state.

    **Why not a field on ``UpsertSkill``.** The governing rule of the union
    split (ADR-063 clause 1) is *never widen an op the model can emit with a
    more powerful parameter*. What this authorises is a BYPASS of
    ``_apply_upsert_skill``'s stateless containment/near-dupe guard — the guard
    that stops a model from silently collapsing two genuinely distinct skills,
    or renaming an atom into a compound. Spelled as a schema field, one
    hallucinated key would switch that guard off; the model cannot reach a
    function parameter at all, and ``engine._parse_ops`` drops unknown keys.

    **Keyed to one skill, not to the batch.** ``name`` is matched against each
    ``UpsertSkill.name`` in the batch, so one answered confirmation waves
    exactly the skill it was about past the guard and every other op in the same
    batch is adjudicated normally. A bare boolean would have made the bypass's
    reach depend on what else the caller happened to put in the list.

    The bypass itself is not new and its semantics are unchanged: ``"merge"``
    folds the incoming into the matched existing skill, ``"distinct"`` appends
    it as its own. Re-running the guard instead would surface the identical
    question the candidate already answered, forever — the #187 loop.
    """

    name: str
    decision: Literal["merge", "distinct"]


def _norm(value: object) -> str:
    # NFC first: "Café" typed on a Mac (NFD) and "Café" from a CV parser (NFC)
    # are the same word; without normalisation they were two entries
    # (adversarial finding 2026-08-26 — the U+2019 lesson, composition half).
    return unicodedata.normalize("NFC", str(value) if value is not None else "").strip().casefold()


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == []


# A sentinel distinct from None ("don't write — uncoercible") so callers can tell
# "coerced to None" apart from "could not coerce, skip the write".
_SKIP = object()


def _field_annotation(model_or_instance: Any, field_name: str) -> Any:
    """Return the declared annotation for ``field_name`` on a model/instance.

    ``None`` when the field is unknown (the caller should not write).
    """
    # model_fields lives on the class (instance access is deprecated in V2.11).
    model_cls = (
        model_or_instance
        if isinstance(model_or_instance, type)
        else type(model_or_instance)
    )
    fields = getattr(model_cls, "model_fields", None)
    if not isinstance(fields, dict):
        return None
    info = fields.get(field_name)
    return getattr(info, "annotation", None) if info is not None else None


def _scalar_options(annotation: Any) -> list[type]:
    """The concrete scalar types a (possibly Optional/Union) annotation allows.

    ``str | None`` → ``[str]``; ``int | None`` → ``[int]``; ``str`` → ``[str]``.
    Non-scalar members (list, dict, BaseModel, Literal, date, …) are left out —
    we only special-case str/int/float coercion and defer everything else to
    Pydantic's own validation (see ``_coerce_to_field_type``).
    """
    origin = typing.get_origin(annotation)
    if origin in (Union, getattr(types, "UnionType", ())):
        members = typing.get_args(annotation)
    else:
        members = (annotation,)
    return [m for m in members if m in (str, int, float)]


def _coerce_to_field_type(model_or_instance: Any, field_name: str, value: Any) -> Any:
    """Coerce ``value`` to ``field_name``'s declared type, or return ``_SKIP``.

    The reconciler's ``SetField``/``SetPersonalInfo`` ops carry an untyped ``Any``
    value, and ``setattr`` on a Pydantic instance bypasses validation — so a type
    mismatch (an ``int`` into a ``str | None`` field) silently corrupts the
    profile and only blows up on the next ``model_validate`` (the UAT bug).

    Rules:
    - ``None``/empty (``""``, ``[]``) passes through unchanged.
    - target ``str`` ← a number is stringified cleanly (``1800000`` → ``"1800000"``,
      ``1800000.0`` → ``"1800000"``).
    - target ``int`` ← a clean numeric string / ``float`` → ``int``
      (``"6"`` → ``6``, ``6.0`` → ``6``).
    - target ``float`` ← a clean numeric string / ``int`` → ``float``.
    - anything Pydantic already accepts for the field is written as-is.
    - a list-of-text field ← a single string is one item (RULING T-4 a).
    - a genuinely uncoercible value returns ``_SKIP`` (never corrupt the field).
    """
    annotation = _field_annotation(model_or_instance, field_name)
    if annotation is None:
        return _SKIP  # unknown field — never write
    if field_name in TEXT_LIST_FIELDS:
        value = text_list(value)  # RULING T-4 (a) — one string is one item
    # Empty/None stays as-is (callers gate on emptiness separately).
    if value is None or value == "" or value == []:
        return value

    targets = _scalar_options(annotation)

    # str target ← number: stringify cleanly (drop a whole-number float's ".0").
    if str in targets and isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value)

    # int target ← clean numeric string / float.
    if int in targets and str not in targets and not isinstance(value, bool):
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, str):
            s = value.strip()
            try:
                return int(s)
            except ValueError:
                try:
                    f = float(s)
                except ValueError:
                    return _SKIP
                return int(f) if f.is_integer() else _SKIP
        return _SKIP

    # float target ← clean numeric string / int.
    if float in targets and str not in targets and not isinstance(value, bool):
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value.strip())
            except ValueError:
                return _SKIP
        return _SKIP

    # No scalar special-case applied. Defer to Pydantic: if the field's own
    # annotation already accepts this value, write it; otherwise skip rather than
    # corrupt (e.g. a free-text string into a date/Literal field).
    try:
        return TypeAdapter(annotation).validate_python(value)
    except (ValidationError, ValueError, TypeError):
        return _SKIP


#: Upserts that can match a stored entry and write nothing; every other
#: model-emittable op receipts inside its own handler.
_RECEIPTED_UPSERTS = (
    UpsertWork, UpsertProject, UpsertVolunteer, UpsertCertification,
    UpsertLanguage, UpsertEducation, UpsertPublication, UpsertStory,
)


def _append_dedup(existing: list[str], incoming: list[str]) -> list[str]:
    """Case-insensitively append non-dup strings; return the items appended.

    The returned list is falsy when nothing was appended, so ``if
    _append_dedup(...)`` keeps reading as "did the list grow". ADR-063 amended
    2026-10-22 (D-B3V2): a merge receipt carries THESE items — before, it
    carried the whole incoming list, so it claimed a write for items the entry
    already held.
    """
    seen = {_norm(x) for x in existing}
    appended: list[str] = []
    for item in incoming:
        if not isinstance(item, str):
            continue
        key = _norm(item)
        if key and key not in seen:
            existing.append(item)
            seen.add(key)
            appended.append(item)
    return appended


def _section_for(entity: Any) -> str:
    """The profile section an entity belongs to.

    Covers every id-bearing section since 2026-08-31: ``set_field`` can now
    reach the six non-ExperienceBase ones (see ``resolve_any``), and a
    ``FieldChange`` built for one of them would otherwise carry ``section=""``
    — an audit record naming no section is not an audit record.
    """
    if isinstance(entity, WorkEntry):
        return "work_experience"
    if isinstance(entity, ProjectEntry):
        return "projects"
    if isinstance(entity, VolunteerActivity):
        return "volunteer_activities"
    if isinstance(entity, EducationEntry):
        return "education"
    if isinstance(entity, Certification):
        return "certifications"
    if isinstance(entity, Language):
        return "languages"
    if isinstance(entity, Publication):
        return "publications"
    if isinstance(entity, Skill):
        return "skills"
    if isinstance(entity, SignatureStory):
        return "signature_stories"
    return ""


def apply_ops(
    profile: MasterProfileData,
    ops: list[CommitOp],
    source: str,
    *,
    user_confirmed_skill: UserConfirmedSkill | None = None,
    user_confirmed_engagement: UserConfirmedEngagement | None = None,
    turn_text: str = "",
    empty_reason: str | None = None,
) -> ApplyResult:
    """Apply ``ops`` to a deep copy of ``profile`` in order.

    Returns the new profile state plus the field-change trail, flagged conflicts,
    and any pending confirmations. The input profile is never mutated.

    Args:
        user_confirmed_skill: the candidate's answer to a parked skill-dedupe
            confirmation, which waives the stateless containment guard for the
            ONE ``UpsertSkill`` it names (#187). Adapter-supplied and
            deliberately not part of any op schema — see
            :class:`UserConfirmedSkill`.
        user_confirmed_engagement: the same, for a parked WORK / PROJECT /
            VOLUNTEER near-dupe confirmation (founder ruling V-5) — see
            :class:`UserConfirmedEngagement`.
        turn_text: the candidate's own words for this turn (an interview answer,
            a testimony body). Supplied by the doors so the M-1c no-write
            witness can tell "the answer stated something and nothing landed"
            from "the answer only denied, so nothing should land". Empty for
            every batch with no single human utterance behind it (an import
            merge, a resolution turn), which switches the witness off.
        empty_reason: ruling M5.1.4 — the reconciler's own `empty_reason`, which
            selects WHICH no-write receipt copy the candidate reads. `None` (a
            model that did not answer, an intake with no reconcile call behind
            it) keeps the original `no_write` copy.
    """
    new_profile = profile.model_copy(deep=True)
    changes: list[FieldChange] = []
    conflicts: list[Conflict] = []
    pending: list[RequestConfirmation] = []
    demotions: list[FieldChange] = []  # #485 — see ApplyResult.demotions
    denials: list[FieldChange] = []  # #480 PR 7 — see ApplyResult.denials
    reconciliation: dict[str, dict[str, int]] | None = None
    not_applied: list[ImportNotApplied] = []  # #615 — see ApplyResult.not_applied
    # MD-Q5 — entry id → the exact (kind, record) its RecordLeadershipKind op wrote
    # (the last such op for an entry wins).
    kind_answered: dict[str, tuple[Any, Any]] = {}
    # Q8-1 (Sorbet wave 2b) — work-entry merges of this batch, target id → the
    # source ids merged into it; the class guard carries the stored kind.
    # Q8-1 / F6 (adv-2b) — the batch's work-entry merges IN ORDER, (target,
    # source): a chain (w3 into w2, then w2 into w1) is replayed, never read
    # per target from ``before``.
    kind_merged: list[tuple[str, str]] = []
    # Q3-4 — work entries whose "Ersetzt" records an op of this batch changed.
    replace_touched: set[str] = set()
    # Q8-6 — entries whose size-correction records this batch may write: the
    # kind answer that corrected the size, and the person's resolve answer.
    size_touched: set[str] = set()
    extraction_review: ExtractionReview | None = None  # 783:L41
    kept_names: set[tuple[str, str]] = set()  # ADR-110 — wordings the person keeps
    worded: set[tuple[str, str]] = set()  # N-3b — wordings the person set in this batch
    matched: list[MatchReceipt] = []  # #707 — see ApplyResult.matched
    restated: list[RestatedReceipt] = []  # D-B3V6 — see ApplyResult.restated
    kept_separate: list[KeptSeparateReceipt] = []  # FS-6

    # Local ref ("w1") → the entity object created/resolved by an entity op.
    ref_map: dict[str, ExperienceBase] = {}
    # R2-4 — id(entry) → the DatedRoleAlias THIS batch recorded on it, so the
    # same batch's add_bullets for that entry go first and are named on it.
    dated_aliases: dict[int, Any] = {}

    def resolve(handle: str | None) -> ExperienceBase | None:
        """Resolve a target/parent/evidence handle to an entity, or None."""
        if handle is None:
            return None
        if handle in ref_map:
            return ref_map[handle]
        for entry in (
            *new_profile.work_experience,
            *new_profile.projects,
            *new_profile.volunteer_activities,
        ):
            if getattr(entry, "id", None) == handle:
                return entry
        return None

    def resolve_any(handle: str | None) -> Any | None:
        """Resolve a handle against EVERY id-bearing section, not just the three
        ExperienceBase ones (#619 session, 2026-08-31; widened to ``flag_conflict``
        by #633, 2026-09-01).

        ``resolve`` above is deliberately experience-only: it backs ``parent``,
        ``evidence`` and ``add_bullets``, where a language or a certificate is not
        a legal referent (an education entry is, for ``add_bullets`` only: ADR-111). But ``set_field``'s and ``flag_conflict``'s
        target legitimately IS any entity — and pointing either at an education /
        certification / language / publication / skill / signature_story id
        resolved to ``None``, so their handlers returned silently: no change, no
        conflict, no ``rejected_ops`` entry, and the import witness cannot see it
        either (it compares ENTRIES, so a field left unfilled — or a dispute never
        parked — on an entry that IS present passes its arm (a)).

        Measured 2026-08-31: ``set_field(target=<education_id>, field="end_date")``
        produced ``changes=[]`` and left the field ``None``, while the identical
        op on a work entry applied normally. The reconciler does emit such ops on
        real runs (#618's LLM log, record 26: four ``set_field`` on an education
        entry).

        For #633 (the other op carrying an entity ``target``) the failure shape
        differs from ``set_field``'s, and #633's own recorded probe did NOT
        measure it: that probe passed ``value="2006"``, which is not a
        ``FlagConflict`` field — ``existing``/``incoming`` stayed ``None`` and
        ``_apply_flag_conflict``'s absence guard returned before any resolution
        was attempted, so its ``conflicts=[]`` says nothing about this defect
        and reproduces identically after the fix. Re-measured 2026-09-01 with
        the shape the reconciler actually emits (``existing``/``incoming`` both
        populated and differing): pre-fix, a ``Conflict`` WAS appended — with
        ``section=""`` and ``entity_id=None``, because ``resolve`` returned
        ``None``. That is worse than a silent drop: ``_apply_resolve_field``
        then writes nothing while still clearing the dispute from
        ``pending_conflicts``, so the user answers a question and the answer
        goes nowhere. Post-fix the same op records
        ``section='education'`` with the entity id set.
        """
        if handle is None:
            return None
        if handle in ref_map:
            return ref_map[handle]
        for entry in (
            *new_profile.work_experience,
            *new_profile.projects,
            *new_profile.volunteer_activities,
            *new_profile.education,
            *new_profile.certifications,
            *new_profile.languages,
            *new_profile.publications,
            *new_profile.skills,
            *new_profile.signature_stories,
        ):
            if getattr(entry, "id", None) == handle:
                return entry
        return None

    def _trace() -> tuple[int, ...]:
        return tuple(map(len, (changes, conflicts, pending, matched, not_applied, demotions, denials)))

    before_op, previous, entry_of = _trace(), None, None

    def _settle_previous() -> None:
        """RULING T-4 (b) — an upsert that left no trace is a restatement or a receipt."""
        if not isinstance(previous, _RECEIPTED_UPSERTS) or _trace() != before_op:
            return
        entry = ref_map.get(previous.ref) if hasattr(previous, "ref") else entry_of
        item = entry is not None and _op_receipt.unwritten(
            previous, entry, _section_for(entry), _same_filled_fact
        )
        if item:
            not_applied.append(item)

    for op in ops:
        _settle_previous()
        before_op, previous, entry_of = _trace(), op, None
        if isinstance(op, UpsertWork):
            _apply_upsert_work(
                op, new_profile, ref_map, changes, pending, source,
                conflicts, user_confirmed_engagement, matched=matched,
                dated_aliases=dated_aliases,
            )
        elif isinstance(op, UpsertProject):
            _apply_upsert_project(
                op, new_profile, ref_map, resolve, changes, pending,
                conflicts, user_confirmed_engagement,
            )
        elif isinstance(op, UpsertVolunteer):
            _apply_upsert_volunteer(
                op, new_profile, ref_map, changes, pending,
                conflicts, user_confirmed_engagement, matched=matched,
            )
        elif isinstance(op, AddBullets):
            _apply_add_bullets(
                op,
                # ADR-111 — a degree carries bullets too, addressed by its id.
                lambda h: resolve(h) or next((e for e in new_profile.education if e.id == h), None),
                changes, pending, not_applied, dated_aliases=dated_aliases,
            )
        elif isinstance(op, UpsertSkill):
            # #480 PR 7 — the bypass is keyed to the skill the candidate
            # actually answered about, so an answered confirmation can never
            # wave an unrelated skill in the same batch past the guard.
            _apply_upsert_skill(
                op,
                new_profile,
                resolve,
                changes,
                pending,
                user_confirmed=(
                    user_confirmed_skill.decision
                    if user_confirmed_skill is not None
                    and _norm(user_confirmed_skill.name) == _norm(op.name)
                    else None
                ),
                matched=matched,
            )
        elif isinstance(op, DemoteSkill):
            _apply_demote_skill(op, new_profile, demotions)
        elif isinstance(op, UpsertCertification):
            entry_of = _apply_upsert_certification(
                op, new_profile, changes, pending, source, conflicts, user_confirmed_engagement)
        elif isinstance(op, UpsertLanguage):
            entry_of = _apply_upsert_language(op, new_profile, changes, pending, matched, source, conflicts)
        elif isinstance(op, UpsertEducation):
            entry_of = _apply_upsert_education(
                op, new_profile, changes, pending, matched, source, conflicts, user_confirmed_engagement)
        elif isinstance(op, UpsertPublication):
            entry_of = _apply_upsert_publication(
                op, new_profile, changes, pending, source, conflicts, user_confirmed_engagement)
        elif isinstance(op, UpsertStory):
            entry_of = _apply_upsert_story(op, new_profile, resolve, source, changes)
        elif isinstance(op, SetField):
            _apply_set_field(op, resolve_any, changes, not_applied, source=source, conflicts=conflicts)
        elif isinstance(op, SetPersonalInfo):
            _apply_set_personal_info(op, new_profile, source, changes, conflicts, not_applied)
        elif isinstance(op, SetSummary):
            _apply_set_summary(
                op, new_profile, source, changes, conflicts, not_applied
            )
        elif isinstance(op, FlagConflict):
            # #633 — resolve() is deliberately experience-only (parent/evidence/
            # add_bullets referents); flag_conflict's target legitimately IS any
            # id-bearing entity, exactly like set_field's (#619/resolve_any
            # above). Before this, a conflict aimed at an education/
            # certification/language/publication/skill/signature_story id
            # resolved to None: no exception, no conflicts entry, no witness —
            # a silently discarded dispute. See resolve_any's own docstring.
            _apply_flag_conflict(op, resolve_any, source, conflicts, changes, not_applied)
        elif isinstance(op, SetAvailability):
            # D-B3V7 (ADR-063 amended 2026-10-22; rulings 787:L3 + V-4).
            _apply_set_availability(op, new_profile, source, changes)
        elif isinstance(op, DismissAvailabilityReminder):
            # D-B3V7 (ruling V-4) — the server-side close of the reminder card.
            from applire.services.profile.availability import today_utc
            from applire.schemas.profile import Availability

            current = new_profile.availability or Availability()
            new_profile.availability = current.model_copy(
                update={"reminder_dismissed_at": today_utc().isoformat()}
            )
        elif isinstance(op, SeparateMatch):
            # #717 (ADR-063 amended 2026-10-07 cl. 4, ruling V-2) — the
            # candidate's "Nicht dasselbe". Raises when no receipt may be undone.
            _apply_separate_match(op, new_profile, changes)
        elif isinstance(op, ConfirmMatch):
            # FS-6 (ruling V-4 = A) — the candidate's "Ja, dasselbe".
            _apply_confirm_match(op, new_profile, changes)
        elif isinstance(op, (MergeEntries, KeepEntriesSeparate, RecordEntryIdentityVerdicts)):
            # Hazelnut build 5 (U-11 / U-9) — the candidate's entry-merge act and
            # the two entry-identity bookkeeping writes.
            _apply_entry_ops(op, new_profile, changes, conflicts)
            if isinstance(op, MergeEntries) and op.section == "work_experience":
                kind_merged.append((op.target_id, op.source_id))
        elif isinstance(op, WithdrawDenial):
            # G-5 (ADR-059 amended 2026-10-24) — the explicit un-denial act.
            # Receipts on the denial channel, never `changes`.
            _apply_withdraw_denial(op.concept, new_profile, denials)
        elif isinstance(op, RecordNoFigure):
            # #856 (RULING M-5a) — the person's "Dazu habe ich keine Kennzahl".
            _apply_record_no_figure(op, new_profile, changes)
        elif isinstance(op, WithdrawNoFigure):
            # #856 (RULING M-5c) — "Zurücknehmen" on the profile card.
            _apply_withdraw_no_figure(op, new_profile, changes)
        elif isinstance(op, RestoreDenialCheck):
            # GB-22 — "Wiederherstellen" after a confirmed "nie mit X gearbeitet".
            _apply_restore_denial_check(op, new_profile, changes, denials)
        elif isinstance(op, MatchExisting):
            # #707 (ADR-046 amended 2026-09-16) — the model's "already there":
            # a receipt on `matched`, never a change, never a write.
            _apply_match_existing(op, resolve_any, matched, new_profile.skills, not_applied)
        elif isinstance(op, RequestConfirmation):
            pending.append(op)
        elif isinstance(op, ReplaceSection):
            # #480 PR 3 — the manual section edit, as a typed act. Returns a
            # freshly validated profile because a section replace re-shapes a
            # whole branch of the tree (the PATCH intake always round-tripped
            # the dict through `MasterProfileData`; that is unchanged).
            new_profile = _apply_replace_section(op, new_profile, changes, kept_names)
        elif isinstance(op, ResolveField):
            # #480 PR 5 — the AUTHORISED overwrite. Returns a freshly validated
            # profile for the same reason `ReplaceSection` does: the write is
            # performed on the dumped dict (a conflict's `field` is the model's
            # own string and may name no schema slot at all).
            new_profile = _apply_resolve_field(op, new_profile, changes)
        elif isinstance(op, ResolveConfirmation):
            _apply_resolve_confirmation(
                op, new_profile, changes, not_applied, pending, resolve_any,
                denials=denials,
            )
        elif isinstance(op, AddRole):
            # #480 PR 6 — the post-hire act. Un-adjudicated by design: see the
            # op's docstring on why the dupe guard belongs in front of model
            # output and not in front of a human filling in a form.
            _apply_add_role(op, new_profile, ref_map, changes)
        elif isinstance(op, CloseRole):
            # #480 PR 6 — the act of ending a role, and the ONE place the #155
            # tri-state convention is implemented.
            _apply_close_role(op, new_profile, ref_map, changes)
        elif isinstance(op, SetProfileMeta):
            # #480 PR 7 — the `_meta` SIDECAR (#505), never the `metadata`
            # block. The op's key enum is what makes that structural.
            _apply_set_profile_meta(op, new_profile, changes)
        elif isinstance(op, MarkProbeAsked):
            # #480 PR 7 — ADR-064 elicitation bookkeeping. Receipts onto
            # `denials`: "we asked" is not gap-addressing content.
            _apply_mark_probe_asked(op, new_profile, denials)
        elif isinstance(op, EscalateDenialLevel):
            # #480 PR 7 — the monotonic `direct -> partial` bump, routed to
            # `record_denials(level_only=True)` so the no-downgrade rule keeps
            # exactly one implementation.
            _apply_escalate_denial_level(op, new_profile, source, denials)
        elif isinstance(op, ApplyImportMerge):
            # #480 PR 2 — the import's whole-merge act. Deterministic code
            # already decided every field (see the op's docstring for why no op
            # sequence can reproduce an import), so the applier INSTALLS it
            # rather than re-deciding it. Deep-copied, because `apply_ops`
            # promises never to mutate anything it was handed.
            new_profile = op.merged.model_copy(deep=True)
            changes.extend(op.changes)
            matched.extend(op.matched)  # #707 — the intake's bindings ride with it
            restated.extend(op.restated)  # D-B3V6
            kept_separate.extend(op.kept_separate)  # FS-6
            reconciliation = op.reconciliation
            not_applied = list(op.not_applied)
            extraction_review = op.extraction_review
        elif getattr(op, "op", None) == "adopt_not_applied":
            # UAT-3d — "Übernehmen": a not-applied import item taken in.
            _apply_adopt_not_applied(op, new_profile, changes)
        elif getattr(op, "op", None) == "record_leadership_kind":
            # MD-Q5 — the single writer of a role's leadership kind.
            from applire.services.profile.leadership_kind import apply_leadership_kind_op

            written = apply_leadership_kind_op(op, new_profile, changes)
            size_touched.add(str(written.id))
            kind_answered[written.id] = (
                written.leadership_kind, written.leadership_kind_record.model_copy(deep=True),
            )
        elif getattr(op, "op", None) == "resolve_size_correction":
            # Q8-6 — the person's exact answer to the size-correction follow-up.
            from applire.services.profile.size_correction import apply_resolve

            apply_resolve(op, new_profile, changes)
            size_touched.add(str(op.entry_id))
        elif getattr(op, "op", None) in ("replace_bullet", "undo_bullet_replace", "dismiss_bullet_replace"):
            # Q3-4 / Q8-3 — an answer that only adds detail replaces the held
            # bullet; "Rückgängig" / "Ausblenden" on the profile.
            from applire.services.profile import bullet_replace

            {
                "replace_bullet": bullet_replace.apply_replace,
                "undo_bullet_replace": bullet_replace.apply_undo,
                "dismiss_bullet_replace": bullet_replace.apply_dismiss,
            }[op.op](op, new_profile, changes)
            replace_touched.add(str(op.entry_id))
        elif getattr(op, "op", None) in ("record_aspiration_verdicts", "answer_aspiration"):
            # RULING B-1 — "Ist das erreicht?" bookkeeping and the answer.
            from applire.services.profile.aspiration import apply_aspiration_op

            apply_aspiration_op(op, new_profile, changes)
        elif isinstance(op, SwapNameLanguages):
            _apply_swap_name_languages(op, new_profile, changes)
        elif isinstance(op, RemoveNameLanguages):
            entry = next((e for e in getattr(new_profile, op.section) if e.id == op.entry_id), None)
            if entry is not None:  # ``record_removals`` below receipts it
                _names.remove(entry, op.section, op.field)
        elif isinstance(op, SetNameWordings):
            if _apply_set_name_wordings(op, new_profile, changes):
                worded.add((op.entry_id, op.field))
        elif isinstance(op, RecordLanguageHints):
            from applire.services.profile.language_hint import apply_record_hints

            apply_record_hints(op, new_profile, pending)

    _settle_previous()

    # MD-30 (adv-own-1/201, 2026-10-05) — the class guard behind the per-op one
    # in `_apply_set_personal_info`: NO op in this vocabulary may change a field
    # another writer owns. `photo_url` is a storage path the CV render reads and
    # erasure unlinks; its only writers are the photo endpoints
    # (`services/photo.py`), which do not go through `apply_ops`. An import's
    # wholesale `ApplyImportMerge` (the parsed CV IS the merged profile on a
    # first import), a section replace and a dispute resolution are all
    # op-shaped doors the per-op check never sees — so the stored value is
    # carried over here whatever the batch did, and any receipt claiming
    # otherwise is dropped with it.
    new_profile, changes = _restore_user_managed_fields(profile, new_profile, changes)

    # ADR-110 am. 2026-12-26 — a changed name takes the old name's wordings with it,
    # whichever op of the batch changed it.
    for section, entry, field, wording in _names.settle_renames(profile, new_profile, kept_names | worded):
        changes.append(FieldChange(
            section=section, field=field, action="updated", old_value=wording, new_value=getattr(entry, field),
            rationale="This name belonged to the old one and was removed with it.",
            rationale_key="names_wording_removed", entity_id=entry.id,
        ))
    # A wording the person corrected is not one they removed (N-3b).
    changes.extend(c for c in record_removals(profile, new_profile) if (c.entity_id, c.field) not in worded)

    # MD-Q5 (security review of 3808819d) — the same class guard for a role's
    # leadership kind: written ONLY by a `RecordLeadershipKind` op (the
    # person's answer to its own question). Any other op that set it — a
    # model-emitted `set_field`, an `upsert_work`, a dispute resolution, an
    # import merge, a section replace — is undone here, whatever the door.
    new_profile, changes = _restore_leadership_kind(
        profile, new_profile, changes, not_applied, kind_answered, kind_merged,
    )

    # Q3-4 — an "Ersetzt" record ends once its new bullet is no longer a bullet
    # of the entry (an edit or a delete of it, on any door).
    # Only the three adapter-only ops write the records (a model `set_field`,
    # an import merge or any other op that changed them is undone, receipt and
    # all) — the class-guard shape of `_restore_leadership_kind`.
    from applire.services.profile.bullet_replace import (
        prune_replaced_bullets,
        restore_replaced_bullets,
    )

    changes = restore_replaced_bullets(profile, new_profile, changes, replace_touched, kind_merged)
    prune_replaced_bullets(new_profile)
    from applire.services.profile.size_correction import (
        prune_size_corrections,
        restore_size_corrections,
    )

    changes = restore_size_corrections(profile, new_profile, changes, size_touched, kind_merged)
    prune_size_corrections(new_profile)

    # #328 (option 4) / #382 — the quantified role facts are DERIVED
    # PROJECTIONS of the entry's own bullets, so they are recomputed HERE, on
    # the single committer (ADR-063), after every op has landed: the write path
    # is the only place that can guarantee they never drift from the prose they
    # project. Unconditional and idempotent — it must also correct an entry an
    # unrelated op merely touched, and an entry no op touched at all.
    project_profile_role_facts(new_profile)

    # #822 (ADR-063 amended 2026-11-07) — a role is never stored both ended and
    # current. Same seat and same reason as the role-facts projection above:
    # after every op, on the single committer, whatever the batch touched.
    # UX audit round 4 (Emma, Sonnet) — a dispute that only states a role's end
    # (new this batch, or stored by an earlier one) is the fact itself: the end
    # date is written and the role closes just below. Heals stored disputes too.
    settle_role_end_conflicts(new_profile, conflicts, changes)
    close_ended_roles(new_profile, changes)
    # NF-9 (adv/vault re-probe 2) — a size dispute never outlives the size it
    # disputes; same seat as the role-end settling above, whatever the door.
    settle_stale_size_disputes(new_profile, conflicts, changes)

    # Defense in depth (ADR-046): the write-time coercion above is the real fix,
    # but apply_ops must NEVER hand back a profile that won't re-load. Round-trip
    # the result through model_validate; if some future op path still slips a
    # schema-rejecting value through, RAISE rather than persisting (and later
    # 500-ing on) a corrupt profile — or, before ADR-063's 2026-08-28
    # amendment, silently reverting to the untouched input. #597: the silent
    # revert was itself the defect. `changes`/`demotions`/`denials`/
    # `conflicts` above are already populated from the ops this gate is about
    # to discard, and a caller that got the untouched profile back with no
    # other signal could not tell "nothing changed" from "something changed
    # and was silently thrown away" — `commit_ops` used to mint a receipt
    # from them regardless (a phantom "Added French in languages" for a turn
    # whose vault state never moved). Raising makes that structural: no
    # `ApplyResult` can exist for a reverted batch, so no receipt can be
    # built from one either.
    new_profile = _ensure_loadable(
        new_profile,
        stage="apply",
        op_types=[type(op).__name__ for op in ops],
        source=source,
    )

    # ── M-1c — the no-write witness (founder ruling M-1, 2026-09-09) ─────────
    #
    # A turn that STATED something and produced nothing at all: no change, no
    # confirmation, no conflict, no demotion, no denial receipt, and no other
    # not-applied item. Today that turn is invisible — `reconcile()` swallows an
    # empty batch exactly like a transport failure, so the interview UI shows
    # "nothing changed" for an answer the candidate spent a paragraph on
    # (`o3/failure-taxonomy-2026-09-09.md` §3.1: 8 of 11 models on the
    # denial-opening shape). The receipt rides the SAME `not_applied` channel
    # V-6's Health-hub thread already reads, so no new surface is invented.
    #
    # Every other outcome above is a signal the candidate can already see, which
    # is why each of them switches the witness off: the loss is only silent when
    # there is nothing else to show.
    if turn_text and not any(
        (changes, pending, conflicts, demotions, denials, not_applied)
    ):
        # #707 (ADR-046 amended 2026-09-16, clause 4): a turn whose only output
        # is `match_existing` bindings is a restatement the vault already carries
        # — not a landing (so `addressed` stays False upstream), but not the
        # fail-safe "nothing was recorded — say it again" either. The model has
        # told us WHY the batch wrote nothing, in the one vocabulary the receipt
        # already speaks (`already_known`, ruling M5.1.4).
        not_applied.extend(
            compute_no_write(turn_text, "already_known" if matched else empty_reason)
        )

    return ApplyResult(
        profile=new_profile,
        changes=changes,
        conflicts=conflicts,
        pending_confirmations=pending,
        demotions=demotions,
        denials=denials,
        reconciliation=reconciliation,
        not_applied=not_applied,
        matched=matched,
        restated=restated,
        kept_separate=kept_separate,  # FS-6
        extraction_review=extraction_review,
    )


# The operator-facing channel every vault-write-failure log and test already
# watches (commit_ops IS "the vault's one write path" — see commit.py's own
# module docstring) — used here explicitly, not apply.py's own `logger`
# (`applire.services.profile.reconcile.apply`), so the inner gate's failure
# (stage="apply") and the outer gate's failure (stage="commit", raised from
# THIS SAME function via commit_ops's call one layer up) surface on the one
# channel regardless of which of the two call sites tripped it.
_commit_logger = logging.getLogger("applire.services.profile.commit")
_commit_clog = content_logger("applire.services.profile.commit")


class VaultWriteRevertedError(Exception):
    """ADR-063 amended 2026-08-28 (#597): a defence-in-depth reload gate
    (`_ensure_loadable`) caught a schema-rejecting profile and reverted the
    write instead of silently persisting (or returning) something no reader
    asked for. Previously absorbed silently — see the amendment's own
    reproduction: `changes`/`demotions`/`denials`/`conflicts` collected
    before the gate tripped stayed populated even though the profile they
    describe was discarded, so `commit_ops` minted a receipt for a turn
    whose vault state never moved (a phantom "Added French in languages").

    `stage` names WHICH of the two gates tripped — `"apply"` is `apply_ops`'s
    own inner gate, the last line before it would have returned an
    `ApplyResult`; `"commit"` is `commit_ops`'s outer gate, one layer up,
    which re-validates AFTER the enrichment record, skill enrichment and
    denial re-floor have all mutated the profile further. Both raise through
    this ONE exception type from this ONE function, so a caller need not
    know which stage it was to react correctly: nothing was written, full
    stop — defined here (not in `commit.py`) so `apply.py` never has to
    import `commit.py` to raise it; `commit.py` re-exports it next to its
    sibling `StaleEditError`.
    """

    def __init__(
        self,
        *,
        stage: Literal["apply", "commit"],
        op_types: list[str],
        source: str,
        detail: str,
    ) -> None:
        self.stage = stage
        self.op_types = op_types
        self.source = source
        self.detail = detail
        super().__init__(
            f"vault_write_reverted at stage={stage}: op(s) {op_types} from "
            f"source={source!r} failed their load round-trip and were "
            f"discarded — {detail}"
        )


def _ensure_loadable(
    candidate: MasterProfileData,
    *,
    stage: Literal["apply", "commit"],
    op_types: list[str],
    source: str,
) -> MasterProfileData:
    """Return ``candidate`` re-validated through the load path, or raise.

    Mirrors how the profile is reloaded from JSONB (``model_dump(mode="json")`` →
    ``model_validate``). Guarantees the returned profile loads cleanly — or
    that nothing downstream ever mistakes a reverted turn for a successful
    one (ADR-063 amended 2026-08-28, #597: see ``VaultWriteRevertedError``).
    The ONE ``logger.error`` line for both this function's call sites.
    """
    try:
        return MasterProfileData.model_validate(candidate.model_dump(mode="json"))
    except ValidationError as exc:
        detail = str(exc)[:300]
        _commit_logger.error(
            "vault write reverted at stage=%s: op(s) %s from source=%s failed "
            "their load round-trip",
            stage,
            op_types,
            source,
        )
        _commit_clog.debug(
            "vault write reverted at stage=%s: op(s) %s from source=%s failed "
            "their load round-trip — %s",
            stage,
            op_types,
            source,
            detail,
        )
        raise VaultWriteRevertedError(
            stage=stage, op_types=op_types, source=source, detail=detail
        ) from exc


# ── Per-op handlers ───────────────────────────────────────────────────────────


def _fill_empties(entity: Any, fields: dict[str, Any]) -> bool:
    """Fill only currently-empty scalar fields; never overwrite non-empty ones.

    Returns ``True`` iff at least one field was actually set — a real, additive
    change. Callers use this to gate an audit-trail ``FieldChange`` for MATCH
    branches that otherwise merge invisibly (#177 review): a pure-duplicate
    upsert with nothing left to fill stays silent, but a merge that filled a
    date/org/DOI is recorded like every other merge in the trail.
    """
    changed = False
    for name, value in fields.items():
        if value is None:
            continue
        if _is_empty(getattr(entity, name, None)):
            setattr(entity, name, value)
            changed = True
    return changed


def _entity_id_of(entity: Any) -> str | None:
    """The receipt's ``entity_id`` (ADR-063 amended 2026-10-22, D-B3V2)."""
    value = getattr(entity, "id", None)
    return str(value) if value else None


def _added(section: str, field: str, value: Any, *, entity: Any = None) -> FieldChange:
    return FieldChange(
        section=section,
        field=field,
        action="added",
        new_value=value,
        rationale=f"Added {field} to {section} via reconciliation.",
        rationale_key="reconcile_added",
        entity_id=_entity_id_of(entity),
    )


def _merged(
    section: str, field: str, old: Any, new: Any, *, entity: Any = None
) -> FieldChange:
    return FieldChange(
        section=section,
        field=field,
        action="merged",
        old_value=old,
        new_value=new,
        rationale=f"Merged {field} into existing {section} via reconciliation.",
        rationale_key="reconcile_merged",
        entity_id=_entity_id_of(entity),
    )


def _updated(
    section: str, field: str, old: Any, new: Any, *, entity: Any = None
) -> FieldChange:
    return FieldChange(
        section=section,
        field=field,
        action="updated",
        old_value=old,
        new_value=new,
        rationale=f"Filled empty {field} on {section} via reconciliation.",
        rationale_key="reconcile_updated",
        entity_id=_entity_id_of(entity),
    )


# ── ReplaceSection: the manual section edit, diffed per entry ─────────────────
#
# #480 PR 3 / ADR-063 amended 2026-08-09 clause 8. Until now a manual section
# edit left ONE `FieldChange` carrying the whole section before and after — an
# opaque blob. It is why `discarded_later_edits` is unusable and why a deletion
# was invisible in the trail: "work_experience updated" says nothing about which
# role was dropped. The applier therefore diffs the incoming section against the
# current one and records each entry that appeared, changed or DISAPPEARED as
# its own receipt.
#
# The §7.7 ruling is what this implements: deletion is already expressible
# through today's PATCH, so this is the same capability with a per-entry
# receipt, not a new one. Refusing removal-shaped diffs and demanding an
# explicit `RemoveEntry` act is deferred to Finetuner (#507) — cited, not
# re-argued.

#: How an ENTRY of each list section is named in a receipt, and matched across
#: the diff when it carries no stable id. The fields mirror how the existing
#: appliers key entries: skills/certifications by ``name``, languages by
#: ``language``, engagements by their role + org (the same pair
#: `classify_dupe`/`classify_engagement_dupe` compare), stories/publications by
#: ``title``.
_SECTION_ENTRY_LABEL_FIELDS: dict[str, tuple[str, ...]] = {
    "work_experience": ("role", "company"),
    "education": ("degree", "institution"),
    "certifications": ("name",),
    "skills": ("name",),
    "languages": ("language",),
    "publications": ("title",),
    "projects": ("name",),
    "volunteer_activities": ("role", "organization"),
    "signature_stories": ("title",),
}


def _entry_label(section: str, entry: Any) -> str:
    """A human-readable name for one entry, used as the receipt's ``field``."""
    if not isinstance(entry, dict):
        return section
    parts = [
        str(entry[name]).strip()
        for name in _SECTION_ENTRY_LABEL_FIELDS.get(section, ())
        if entry.get(name)
    ]
    return " @ ".join(parts) if parts else section


def _entry_id(entry: Any) -> str | None:
    """The entry's stable id, when it has one (work/project/volunteer/education).

    Skills, languages, certifications and publications carry none — they are
    matched by label, which is exactly how the upsert appliers key them.
    """
    if not isinstance(entry, dict):
        return None
    value = entry.get("id")
    return str(value) if value else None


def _pair_entries(
    section: str, old_entries: list[Any], new_entries: list[Any]
) -> tuple[list[tuple[Any, Any]], list[Any], list[Any]]:
    """Match old entries to new ones: ``(pairs, removed, added)``.

    Two passes, because the two doors supply different shapes. The profile page
    round-trips whole entries and keeps their ids; a hand-built agent payload
    (or a pre-#336 snapshot) may carry none, and an id-less entry is re-minted a
    fresh uuid by the schema's default factory on every load — so matching on
    ids alone would read "same role, edited bullets" as a removal plus an
    addition, inventing a deletion receipt for an edit. Ids first (exact,
    authoritative), then labels for whatever is left, and only then is an entry
    genuinely gone.
    """
    remaining_new = list(new_entries)
    pairs: list[tuple[Any, Any]] = []
    unmatched_old: list[Any] = []

    for old in old_entries:
        old_id = _entry_id(old)
        match = None
        if old_id is not None:
            match = next(
                (n for n in remaining_new if _entry_id(n) == old_id), None
            )
        if match is None:
            unmatched_old.append(old)
            continue
        remaining_new.remove(match)
        pairs.append((old, match))

    still_unmatched_old: list[Any] = []
    for old in unmatched_old:
        key = _norm(_entry_label(section, old))
        match = next(
            (n for n in remaining_new if _norm(_entry_label(section, n)) == key), None
        )
        if match is None:
            still_unmatched_old.append(old)
            continue
        remaining_new.remove(match)
        pairs.append((old, match))

    return pairs, still_unmatched_old, remaining_new


def _section_change(
    section: str, field: str, action: str, old: Any, new: Any
) -> FieldChange:
    verbs = {
        "added": ("Added", "manual_section_added"),
        "updated": ("Updated", "manual_section_updated"),
        "removed": ("Removed", "manual_section_removed"),
    }
    verb, key = verbs[action]
    return FieldChange(
        section=section,
        field=field,
        action=action,  # type: ignore[arg-type]
        old_value=old,
        new_value=new,
        rationale=f"{verb} {field} in {section} (manual section edit).",
        rationale_key=key,
    )


def _diff_list_section(section: str, before: Any, after: Any) -> list[FieldChange]:
    """Per-entry receipts for a wholesale list replace, removals included."""
    old_entries = list(before or [])
    new_entries = list(after or [])
    pairs, removed, added = _pair_entries(section, old_entries, new_entries)

    changes: list[FieldChange] = []
    for old, new in pairs:
        if old != new:
            changes.append(
                _section_change(
                    section, _entry_label(section, new), "updated", old, new
                )
            )
    for entry in removed:
        changes.append(
            _section_change(
                section, _entry_label(section, entry), "removed", entry, None
            )
        )
    for entry in added:
        changes.append(
            _section_change(section, _entry_label(section, entry), "added", None, entry)
        )
    return changes


def _diff_object_section(section: str, before: Any, after: Any) -> list[FieldChange]:
    """Per-KEY receipts for a merge-patched object section (#178).

    An explicit null that clears a field is a removal, not an update: the
    receipt must be able to say "you cleared your phone number", which is the
    same distinction the list diff draws for a dropped entry.
    """
    old_obj = before if isinstance(before, dict) else {}
    new_obj = after if isinstance(after, dict) else {}
    changes: list[FieldChange] = []
    for key in list(old_obj) + [k for k in new_obj if k not in old_obj]:
        old_value = old_obj.get(key)
        new_value = new_obj.get(key)
        if old_value == new_value:
            continue
        if _is_empty(old_value):
            action = "added"
        elif _is_empty(new_value):
            action = "removed"
        else:
            action = "updated"
        changes.append(_section_change(section, key, action, old_value, new_value))
    return changes


#: Natural identity per list section — the fields a human would use to say
#: "the same entry" when a wholesale payload carries no ids (ADR-077 cl. 1).
_ENTRY_NATURAL_KEYS: dict[str, tuple[str, ...]] = {
    "skills": ("name",),
    "certifications": ("name",),
    "languages": ("language",),
    "education": ("institution", "degree"),
    "publications": ("title",),
    "work_experience": ("company", "role"),
    "projects": ("name",),
    "volunteer_activities": ("organization", "role"),
    "signature_stories": ("title",),
}


def _preserve_entry_ids(section: str, before, incoming):
    """Copy existing entry ids onto id-less incoming entries by natural key."""
    keys = _ENTRY_NATURAL_KEYS.get(section)
    if not keys or not isinstance(incoming, list) or not isinstance(before, list):
        return incoming

    def _nat(entry) -> tuple | None:
        if not isinstance(entry, dict):
            return None
        parts = tuple(_norm(entry.get(k) or "") for k in keys)
        return parts if any(parts) else None

    # Id hygiene BEFORE any matching (adversarial blocker 2026-08-26): a
    # blank / non-string id is no id at all, and one id may name at most
    # ONE entry in the list — two entries persisted with the identity ""
    # collided as React keys and made a fact pin addressed by id ambiguous.
    # A duplicated id stays with the entry whose natural key matches the
    # stored entry of that id (else the first carrier); every other carrier
    # loses it and is rescued by natural key or minted afresh below.
    stored_nat_by_id: dict[str, tuple | None] = {
        e["id"]: _nat(e) for e in before if isinstance(e, dict) and e.get("id")
    }
    cleaned: list = []
    for entry in incoming:
        if isinstance(entry, dict) and "id" in entry:
            raw = entry.get("id")
            if not isinstance(raw, str) or not raw.strip():
                entry = {k: v for k, v in entry.items() if k != "id"}
        cleaned.append(entry)
    carriers: dict[str, list[int]] = {}
    for idx, entry in enumerate(cleaned):
        if isinstance(entry, dict) and entry.get("id"):
            carriers.setdefault(entry["id"], []).append(idx)
    for dup_id, idxs in carriers.items():
        if len(idxs) < 2:
            continue
        stored_nat = stored_nat_by_id.get(dup_id)
        keeper = next(
            (i for i in idxs if stored_nat is not None and _nat(cleaned[i]) == stored_nat),
            idxs[0],
        )
        for i in idxs:
            if i != keeper:
                cleaned[i] = {k: v for k, v in cleaned[i].items() if k != "id"}
    incoming = cleaned

    unclaimed: dict[tuple, list[str]] = {}
    for entry in before:
        nat = _nat(entry)
        if nat is not None and isinstance(entry, dict) and entry.get("id"):
            unclaimed.setdefault(nat, []).append(entry["id"])

    before_ids = {
        e.get("id") for e in before if isinstance(e, dict) and e.get("id")
    }
    # An incoming entry that already carries a stored id has CLAIMED it — take
    # it out of the rescue pool first, or a second, id-less entry with the same
    # natural key (a second "Python", a re-certification, a second "German")
    # inherits the very same id and two list entries share one identity
    # (adversarial finding 2026-08-26 — React key collisions, ambiguous
    # fact-pin addressing; ADR-077 clause 1).
    claimed = {
        e.get("id") for e in incoming if isinstance(e, dict) and e.get("id") in before_ids
    }
    for nat, ids in unclaimed.items():
        unclaimed[nat] = [i for i in ids if i not in claimed]
    preserved = []
    for entry in incoming:
        # An id-less entry AND an entry whose id exists nowhere in the stored
        # section (a parse-minted artifact from validating the payload before
        # the op) both inherit the natural-key match's stored id.
        if isinstance(entry, dict) and entry.get("id") not in before_ids:
            nat = _nat(entry)
            ids = unclaimed.get(nat) if nat is not None else None
            if ids:
                entry = {**entry, "id": ids.pop(0)}
        preserved.append(entry)
    return preserved


def _keep_alias_subset(section: str, before: Any, after: Any) -> Any:
    """ADR-046 am. 2026-10-07 cl. 2 — exactly three alias writers; the candidate
    may only REMOVE an alternate name (adversarial finding 8, 2026-10-07). On
    the section door (PATCH, MCP ``update_profile``) each entry's alias lists
    are kept to a SUBSET of what the entry with that id held before: removal and
    an echo of ``get_profile`` work, a new free-text name is dropped (it would
    silently carry a later import's entry of that name at the witness)."""
    alias_fields = set(_aliases.ALIAS_FIELDS.get(section, {}).values())
    if not alias_fields or not isinstance(after, list):
        return after
    held: dict[str, dict[str, set[str]]] = {}
    dated_held: dict[str, set[tuple[str, str]]] = {}
    for entry in before or []:
        if isinstance(entry, dict) and entry.get("id"):
            held[str(entry["id"])] = {
                f: {_norm(a) for a in (entry.get(f) or []) if isinstance(a, str)} for f in alias_fields
            }
            dated_held[str(entry["id"])] = {
                (_norm(d.get("role")), str(d.get("since") or ""))
                for d in (entry.get("dated_role_aliases") or [])
                if isinstance(d, dict)
            }
    result = []
    for entry in after:
        if isinstance(entry, dict):
            entry = dict(entry)
            allowed = held.get(str(entry.get("id") or ""), {})
            for f in alias_fields:
                if f in entry and isinstance(entry[f], list):
                    entry[f] = [
                        a for a in entry[f]
                        if isinstance(a, str) and _norm(a) in allowed.get(f, set())
                    ]
            # R2-4 — a dated role alias is written by the applier only; the
            # section door may drop one (removal), never add or re-date one.
            if section == "work_experience" and isinstance(entry.get("dated_role_aliases"), list):
                held_dated = dated_held.get(str(entry.get("id") or ""), set())
                entry["dated_role_aliases"] = [
                    d for d in entry["dated_role_aliases"]
                    if isinstance(d, dict)
                    and (_norm(d.get("role")), str(d.get("since") or "")) in held_dated
                ]
        result.append(entry)
    return result


#: MD-Q5 — the fields only ``record_leadership_kind`` writes (one constant:
#: the engine's raw-op refusal reads the same tuple, ``reconcile.ops``).
_LEADERSHIP_KIND_FIELDS = LEADERSHIP_KIND_FIELDS


def _keep_leadership_kind(section: str, before: Any, after: Any) -> Any:
    """MD-Q5 — a role's leadership kind is written ONLY from the person's answer
    to the dedicated question. On the section door (PATCH, MCP ``update_profile``)
    each entry keeps what the entry with that id held, whatever the payload says:
    an editor that does not round-trip the field cannot wipe it, and a payload
    cannot set it. A new entry carries none."""
    if section != "work_experience" or not isinstance(after, list):
        return after
    held = {
        str(e["id"]): {f: e.get(f) for f in _LEADERSHIP_KIND_FIELDS}
        for e in before or [] if isinstance(e, dict) and e.get("id")
    }
    result = []
    for entry in after:
        if isinstance(entry, dict):
            entry = dict(entry)
            kept = held.get(str(entry.get("id") or ""), {})
            for f in _LEADERSHIP_KIND_FIELDS:
                if kept.get(f) is not None:
                    entry[f] = kept[f]
                else:
                    entry.pop(f, None)
        result.append(entry)
    return result


def _apply_replace_section(
    op: ReplaceSection, profile: MasterProfileData, changes: list[FieldChange],
    kept_names: set[tuple[str, str]] | None = None,
) -> MasterProfileData:
    """Replace (or merge-patch) one section and receipt the diff.

    The section vocabulary guard lives on the op itself (``ReplaceSection``
    validates ``section`` against ``VAULT_SECTIONS``), so ``metadata`` cannot be
    addressed here at all — belt and braces, this refuses an unknown section
    rather than writing a stray key into the dump.

    Semantics are the PATCH intake's, unchanged: object sections merge-patch
    (#178 — supplied keys win, explicit null clears, omitted keys survive), list
    sections are replaced wholesale. The diff is taken between the section as it
    LOADS before and after, so the receipt describes what actually landed
    (schema defaults included) rather than what the payload happened to spell.
    """
    if op.section not in VAULT_SECTIONS:  # pragma: no cover — op-validated
        raise ValueError(f"Invalid section '{op.section}'")

    dumped = profile.model_dump(mode="json")
    before = dumped.get(op.section)

    if op.is_object_section:
        if not isinstance(op.value, dict):
            raise ValueError(
                f"Section '{op.section}' expects an object; supplied keys are "
                f"merged (an explicit null clears a field)."
            )
        merged = dict(before or {})
        merged.update(op.value)
        dumped[op.section] = merged
    else:
        # ADR-077 clause 1 — id preservation on wholesale replace. Incoming
        # payloads (UI textarea, MCP update_profile) may carry no entry ids;
        # validating them would MINT fresh ones, which (a) receipts every
        # kept entry as spuriously "updated" and (b) mass-stales every fact
        # pin addressing the section (the SF-PIN.8 shape through this door).
        # An id-less incoming entry inherits the id of its natural-key match
        # in the section it replaces; genuinely new entries mint normally.
        dumped[op.section] = _preserve_entry_ids(
            op.section, before, op.value
        )
        dumped[op.section] = _keep_alias_subset(op.section, before, dumped[op.section])
        dumped[op.section] = _names.keep_on_replace(op.section, before, dumped[op.section], kept_names)
        dumped[op.section] = _keep_leadership_kind(op.section, before, dumped[op.section])
        # Q3-4 — the same carry for the "Ersetzt" records (bullet_replace.py).
        from applire.services.profile.bullet_replace import keep_replaced_bullets

        dumped[op.section] = keep_replaced_bullets(op.section, before, dumped[op.section])
        from applire.services.profile.size_correction import keep_size_corrections

        dumped[op.section] = keep_size_corrections(op.section, before, dumped[op.section])

    # The same round-trip the PATCH intake always performed — a payload the
    # schema rejects raises here (pydantic's ValidationError IS a ValueError,
    # which is what both doors already translate into a 422 / invalid_input).
    updated = MasterProfileData.model_validate(dumped)
    after = updated.model_dump(mode="json").get(op.section)

    if op.is_object_section:
        changes.extend(_diff_object_section(op.section, before, after))
    else:
        changes.extend(_diff_list_section(op.section, before, after))
    return updated


# ── ResolveField / ResolveConfirmation: answering what the system asked ───────
#
# #480 PR 5 (design §4.2 / §4.5). Both acts used to live in
# `services/profile/__init__.py` as bespoke `profile_json` assignments — no
# reconcile, no stance guard, no denial floor, no committer (#512). They are ops
# now, which buys three things at once: the committer's invariant set around the
# write, a typed adapter-only vocabulary the model cannot reach, and — for the
# #218 bullet surgery below — code that can be unit-tested without a database.
#
# All the surgery helpers are FACT-LEVEL: locate a named entity, rewrite a named
# string. No similarity matching and no judgement about whether two bullets say
# the same thing — that verdict is the reconciler model's (ADR-062 clause 1) and
# arrives on the `Conflict` record.


def _entry_for_conflict(entries: list, conflict: Conflict) -> dict | None:
    """The list entry a conflict belongs to: by ``entity_id``, else by value.

    #218. Before it, the resolution path could reach a dict section and — for
    ``work_experience`` only — the FIRST entry whose scalar field still equalled
    the old value, so a bullet-level dispute resolved into nothing and the
    rejected variant stayed in the vault.
    """
    if conflict.entity_id:
        for entry in entries:
            if isinstance(entry, dict) and entry.get("id") == conflict.entity_id:
                return entry
        return None
    # Conflicts parked before `entity_id` existed carry no identity — fall back
    # to the pre-#218 behaviour: the first entry still holding the old value.
    old = _norm(conflict.existing_value)
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        current = entry.get(conflict.field)
        if isinstance(current, list):
            if any(_norm(item) == old for item in current):
                return entry
        elif current == conflict.existing_value:
            return entry
    return None


def _rewrite_bullet_list(
    bullets: list, existing: Any, incoming: Any, chosen: Any
) -> list:
    """Leave the chosen wording in place of the contested pair, order preserved.

    Both disputed variants may be stored (the reconciler's bullet dedup is
    exact-string, so two wordings of one fact both survive an import — #453).
    Resolving the dispute must therefore also remove the variant the candidate
    rejected; otherwise the vault keeps serving the figure they just ruled out.
    """
    contested = {_norm(existing), _norm(incoming)} - {""}
    chosen_key = _norm(chosen)
    result: list = []
    placed = False
    for bullet in bullets:
        key = _norm(bullet)
        if key in contested:
            if chosen_key and not placed:
                result.append(chosen)
                placed = True
            continue  # the losing variant is dropped, not left alongside
        if chosen_key and key == chosen_key and placed:
            continue  # never leave the chosen wording twice
        result.append(bullet)
    if chosen_key and not placed and chosen_key not in {_norm(b) for b in result}:
        # The disputed wording is no longer stored (edited away, or the incoming
        # variant was never merged). The candidate's choice still has to land.
        result.append(chosen)
    return result


def _apply_resolution_to_list_section(
    entries: list, conflict: Conflict, chosen: Any
) -> tuple[Any, bool]:
    """Write ``chosen`` onto the entry the conflict names, in place.

    Returns ``(old_value, wrote)`` so the caller can receipt what actually
    changed rather than what the op asked for.
    """
    entry = _entry_for_conflict(entries, conflict)
    if entry is None:
        return None, False
    # A `field` the schema has no slot for needs no guard here: the write lands
    # on the dumped dict and `MasterProfileData.model_validate` drops it
    # (pydantic `extra="ignore"`), so the resolution is a quiet no-op either way.
    current = entry.get(conflict.field)
    if isinstance(current, list):
        entry[conflict.field] = _rewrite_bullet_list(
            current, conflict.existing_value, conflict.incoming_value, chosen
        )
    else:
        entry[conflict.field] = chosen
    return current, True


def _open_conflict_for(
    profile: MasterProfileData, op: ResolveField
) -> Conflict | None:
    """THE guard: the dispute that authorises this overwrite, or ``None``.

    Two conditions, both load-bearing (see ``ResolveField``'s docstring):

    1. the ``conflict_id`` names an **open** conflict on this profile — a
       resolved one is spent authority, and an unknown one is no authority at
       all;
    2. the op describes THAT dispute (same section, field and entity), so one
       open conflict cannot authorise an overwrite somewhere else.

    ``metadata`` is refused outright: a dispute may never become a write to
    ``denied_concepts`` or ``enrichment_history``.
    """
    metadata = profile.metadata
    if metadata is None:
        return None
    if op.section == "metadata":
        return None
    conflict = next(
        (
            c
            for c in metadata.pending_conflicts
            if c.conflict_id == op.conflict_id and not c.resolved
        ),
        None,
    )
    if conflict is None:
        return None
    if (
        (conflict.section or "") != (op.section or "")
        or conflict.field != op.field
        or (conflict.entity_id or None) != (op.target or None)
    ):
        return None
    return conflict


def _apply_resolve_field(
    op: ResolveField, profile: MasterProfileData, changes: list[FieldChange]
) -> MasterProfileData:
    """Write the candidate's decision onto the disputed field and close it."""
    conflict = _open_conflict_for(profile, op)
    if conflict is None:
        logger.info(
            "apply_ops: refused resolve_field for conflict %s — no matching OPEN "
            "conflict on the profile (ADR-063 clause 8(e) / #480 §4.2: the "
            "authority for an authorised overwrite is the dispute itself)",
            op.conflict_id,
        )
        return profile

    # The winning value comes from the DISPUTE for the two non-manual
    # resolutions, so an adapter cannot claim "incoming" and write something
    # else. Only `manual` reads the op's own `value` — the candidate's words.
    if op.resolution == "same" and not size_dispute_is_stale(profile, conflict):
        return _apply_resolve_same_name(op, conflict, profile, changes)
    if op.resolution in ("both", "merge"):
        return _apply_resolve_both_or_merge(op, conflict, profile, changes)
    if op.resolution in ("existing", "incoming", "same") and size_dispute_is_stale(profile, conflict):
        # NF-9 — the person picked a side of values the profile no longer
        # holds ("Bisher 38" while 50 is stored; a name edited since): nothing is written; the
        # dispute stays and ``settle_stale_size_disputes`` re-bases it, so the
        # door asks again with the current values.
        logger.info(
            "apply_ops: resolve_field for conflict %s not applied — its existing value "
            "is no longer stored (NF-9)", op.conflict_id,
        )
        return profile
    if op.resolution == "existing":
        chosen = conflict.existing_value
    elif op.resolution == "incoming":
        chosen = conflict.incoming_value
    else:
        chosen = op.value
    if op.field in BOOL_CONFLICT_FIELDS | DATE_CONFLICT_FIELDS:
        # UX audit round 4 — a dispute stored before typed values (or a typed
        # answer) may hold the model's prose ("false (ended 2024-02)"); the
        # field's own type is written, so the answer never 409s on validation.
        typed = coerce_conflict_value(op.field, chosen)
        if typed is not UNREADABLE:
            chosen = typed

    dumped = profile.model_dump(mode="json")
    section_data = dumped.get(op.section)
    old_value: Any = None
    wrote = False
    if isinstance(section_data, dict):
        old_value = section_data.get(op.field)
        section_data[op.field] = chosen
        dumped[op.section] = section_data
        wrote = True
    elif isinstance(section_data, list):
        # #218 — every entity section (work_experience, projects,
        # volunteer_activities) resolves the same way: find the entry the
        # conflict names, then write the chosen value onto its field —
        # replacing the contested string in place when that field is a list.
        old_value, wrote = _apply_resolution_to_list_section(
            section_data, conflict, chosen
        )
        dumped[op.section] = section_data
    # `section=""` (the applier could not resolve the flagged entity) leaves
    # nowhere to write. The decision is still the candidate's, so the dispute
    # closes below — an unanswerable question must not stay open forever.

    # The same round-trip the resolution intake always performed — a chosen
    # value the schema rejects raises here exactly as it did before (pydantic's
    # ValidationError IS a ValueError, which the REST door maps to a 422), and
    # `apply_ops` round-trips the whole batch again on the way out.
    updated = MasterProfileData.model_validate(dumped)
    if updated.metadata is not None:
        # Closing the dispute is REMOVAL, exactly as before: both resolve paths
        # delete rather than flag, and `_surviving_parked_items` relies on it
        # (a resolved item is not carried forward across import rounds).
        updated.metadata.pending_conflicts = [
            c
            for c in updated.metadata.pending_conflicts
            if c.conflict_id != op.conflict_id
        ]
    # ADR-110 cl. 5 — one degree, whichever wording won: what the second document
    # stated about it still reaches the entry's empty fields.
    _take_incoming_education(conflict, updated, changes)
    if wrote:
        changes.append(
            FieldChange(
                section=op.section,
                field=op.field,
                action="updated",
                # The DISPUTED value, not the raw slot content: for a bullet
                # list the slot holds the whole list, and the receipt is about
                # the two sides the candidate chose between.
                old_value=conflict.existing_value,
                new_value=chosen,
                rationale=f"Resolved a conflict on {op.field} ({op.resolution}).",
                rationale_key="conflict_resolved",
                **_decided_name(conflict, chosen),
            )
        )
    return updated


def _decided_name(conflict: Conflict, chosen: Any) -> dict[str, Any]:
    """Ruling N-1 — an answer about a name says which wordings the person did not take;
    ``second_wording.decided_against`` reads it at the next import."""
    if not conflict.entity_id or not _names.is_name_field(conflict.section, conflict.field):
        return {}
    sides = (conflict.existing_value, conflict.incoming_value)
    return {
        "entity_id": conflict.entity_id,
        "rejected": [v for v in sides if isinstance(v, str) and v.strip() and _norm(v) != _norm(chosen)],
    }


def _take_incoming_education(
    conflict: Conflict, profile: MasterProfileData, changes: list[FieldChange]
) -> None:
    """A degree dispute raised from a second education entry carries that entry
    (``Conflict.incoming_entry``). Once the person says it is the SAME degree, its
    facts fill the stored entry's empty fields and lists; a filled field that
    differs becomes its own dispute (SG-16)."""
    if conflict.section != "education" or not conflict.incoming_entry:
        return
    entry = next((e for e in profile.education if e.id == conflict.entity_id), None)
    if entry is None:
        return
    parked = profile.metadata.pending_conflicts if profile.metadata is not None else None
    take_incoming_degree(conflict, entry, conflict.source, parked, changes)


def take_incoming_degree(
    conflict: Conflict, entry: Any, source: str, parked: list[Conflict] | None, changes: list[FieldChange]
) -> None:
    """The facts of the second document's degree, once it is known to be this one; new
    disputes go to ``parked``. Nothing when the dispute carries no entry."""
    if not conflict.incoming_entry:
        return
    op = UpsertEducation.model_validate(
        {**conflict.incoming_entry, "op": "upsert_education"}
    )
    # SG-16 does not name the thesis; here the person has just said it is one degree.
    _record_merge_divergence(op, entry, "education", {"thesis_title": op.thesis_title}, parked)
    _merge_education_facts(op, entry, source, parked, changes)


def _apply_resolve_same_name(
    op: ResolveField, conflict: Conflict, profile: MasterProfileData, changes: list[FieldChange]
) -> MasterProfileData:
    """ADR-110 (#889) — "Dasselbe, nur in zwei Sprachen": both wordings are kept,
    each for its document language; the stored value stays the field's value.
    Refused (the dispute stays open) on anything that is not a name field."""
    updated = profile.model_copy(deep=True)
    entry = next(
        (e for e in getattr(updated, op.section, None) or [] if getattr(e, "id", None) == conflict.entity_id),
        None,
    ) if _names.is_name_field(op.section, op.field) else None
    existing, incoming = conflict.existing_value, conflict.incoming_value
    if (
        entry is None or not isinstance(existing, str) or not isinstance(incoming, str)
        or not existing.strip() or not incoming.strip()
    ):
        logger.info("apply_ops: refused resolve_field same for %s — not offered on %s.%s",
                    label(op.conflict_id), label(op.section), label(op.field))
        return profile
    # The entry as it stands now: an edited name was asked about again before this
    # point (``size_dispute_is_stale``), a respelled one is taken as it is.
    existing = getattr(entry, op.field, None) or existing
    held = _names.recorded(entry, op.field)
    pair = _names.assign(existing, incoming, conflict.languages or op.languages, held)
    _names.set_names(entry, op.section, op.field, pair, getattr(updated, op.section))
    for wording in _names.left_out(pair, existing, incoming, *held.values()):  # ruling T-2
        _aliases.add_alias(entry, op.field, op.section, wording, siblings=getattr(updated, op.section))
    _close_conflict(updated, op.conflict_id)
    _take_incoming_education(conflict, updated, changes)
    changes.append(FieldChange(
        section=op.section, field=op.field, action="updated",
        old_value=existing, new_value=dict(pair),
        rationale=f"The same {op.field} in two languages: each document uses its own wording.",
        rationale_key="names_two_languages", entity_id=conflict.entity_id,
    ))
    return updated


def _apply_swap_name_languages(op, profile: MasterProfileData, changes: list[FieldChange]) -> None:
    entry = next((e for e in getattr(profile, op.section, None) or [] if e.id == op.entry_id), None)
    before = _names.recorded(entry, op.field) if entry is not None else {}
    if entry is None or not _names.swap(entry, op.field):
        logger.info("apply_ops: swap_name_languages refused — no two recorded wordings")
        return
    changes.append(FieldChange(
        section=op.section, field=op.field, action="updated",
        old_value=before, new_value=_names.recorded(entry, op.field),
        rationale=f"Swapped which wording of {op.field} belongs to which language.",
        rationale_key="names_swapped", entity_id=op.entry_id,
    ))


def _apply_set_name_wordings(op: SetNameWordings, profile: MasterProfileData, changes: list[FieldChange]) -> bool:
    """The pair as given; a wording it replaces goes, with the alias it left. True when
    the entry holds the pair afterwards."""
    entries = getattr(profile, op.section)
    entry = next((e for e in entries if e.id == op.entry_id), None)
    if entry is None:
        logger.info("apply_ops: set_name_wordings refused — no such entry")
        return False
    before = _names.recorded(entry, op.field)
    back = [a for a in op.aliases if _aliases.norm(a) not in {_aliases.norm(v) for v in op.pair.values()}]
    back = [a for a in back if _aliases.add_alias(entry, op.field, op.section, a, siblings=entries)]
    if back:
        changes.append(FieldChange(
            section=op.section, field=_aliases.ALIAS_FIELDS[op.section][op.field], action="added",
            old_value=None, new_value=back, rationale="Names that came back with the old entry.",
            rationale_key="names_back", entity_id=op.entry_id,
        ))
    if op.pair and before != op.pair:
        held = _aliases.ALIAS_FIELDS.get(op.section, {}).get(op.field)
        known = {_aliases.norm(a) for a in getattr(entry, held)} if held else set()
        again = [new for lang, new in op.pair.items() if _aliases.norm(before.get(lang)) in known]
        _names.remove(entry, op.section, op.field)
        for wording in (*op.aliases, *again):  # before the pair: a recorded wording takes none
            _aliases.add_alias(entry, op.field, op.section, wording, siblings=entries)
        _names.set_names(entry, op.section, op.field, op.pair, entries)
        changes.append(FieldChange(
            section=op.section, field=op.field, action="updated" if before else "added",
            old_value=before or None, new_value=dict(op.pair),
            rationale=f"The wording of {op.field} for each language, set by the person.",
            rationale_key="names_set", entity_id=op.entry_id,
        ))
    return bool(op.pair)


#: RULING A1-i1 — the identity fields of a work / volunteer entry on which a
#: dispute may mean two different entries. Mirrors
#: ``services.profile.decisions.ENTRY_IDENTITY_FIELDS`` (the door's outcome
#: set); kept here so the applier needs no service import.
_ENTRY_SPLIT_SECTIONS = frozenset({"work_experience", "volunteer_activities"})
_ENTRY_SPLIT_FIELDS = frozenset({"role", "company", "organization", "start_date", "end_date"})
#: ADR-110 cl. 8 — "Zwei verschiedene Abschlüsse".
_ENTRY_SPLIT_DEGREE = ("education", "degree")


def _close_conflict(profile: MasterProfileData, conflict_id: str) -> None:
    if profile.metadata is not None:
        profile.metadata.pending_conflicts = [
            c for c in profile.metadata.pending_conflicts if c.conflict_id != conflict_id
        ]


def _apply_resolve_both_or_merge(
    op: ResolveField,
    conflict: Conflict,
    profile: MasterProfileData,
    changes: list[FieldChange],
) -> MasterProfileData:
    """ADR-099 cl. 11 — "Beide behalten" and "Zusammenführen".

    Structured outcomes: nothing here reads a free-text answer (the defect
    behind SF-PROFILE.22 was a free-text matcher that heard "beide" and kept
    one). A shape the outcome does not apply to is REFUSED — the dispute
    stays open and nothing is written, so a caller bug can never turn into
    a silent "keep current".
    """
    dumped = profile.model_dump(mode="json")
    section_data = dumped.get(op.section)
    if not isinstance(section_data, list):
        logger.info("apply_ops: refused resolve_field %s for %s — not an entry section",
                    label(op.resolution), label(op.conflict_id))
        return profile
    entry = _entry_for_conflict(section_data, conflict)
    if entry is None:
        logger.info("apply_ops: refused resolve_field %s for %s — entry not found",
                    label(op.resolution), label(op.conflict_id))
        return profile
    current = entry.get(conflict.field)

    if isinstance(current, list):
        existing, incoming = conflict.existing_value, conflict.incoming_value
        if op.resolution == "both":
            bullets = list(current)
            keys = {_norm(b) for b in bullets}
            for value in (existing, incoming):
                if _norm(value) and _norm(value) not in keys:
                    bullets.append(value)
                    keys.add(_norm(value))
            entry[conflict.field] = bullets
            new_value: Any = [existing, incoming]
            rationale = f"Kept both values on {op.field}."
            key = "conflict_resolved"
        else:  # merge
            merged = op.value.strip() if isinstance(op.value, str) else ""
            if not merged:
                logger.info("apply_ops: refused resolve_field merge for %s — empty text",
                            op.conflict_id)
                return profile
            entry[conflict.field] = _rewrite_bullet_list(current, existing, incoming, merged)
            new_value = merged
            rationale = f"Merged two values on {op.field} into one."
            key = "conflict_resolved"
        updated = MasterProfileData.model_validate(dumped)
        _close_conflict(updated, op.conflict_id)
        # One rationale key for every outcome (the catalogs translate
        # ``conflict_resolved``; the English ``rationale`` names which one).
        changes.append(
            FieldChange(
                section=op.section,
                field=op.field,
                action="updated",
                # Both originals stay on the receipt (SF-VAULT.23: what a merge
                # replaced is never lost from the record).
                old_value=[existing, incoming],
                new_value=new_value,
                rationale=rationale,
                rationale_key=key,
            )
        )
        return updated

    # A scalar: only "both" on an entry identity field (RULING A1-i1).
    if (
        op.resolution != "both"
        or not (
            (op.section in _ENTRY_SPLIT_SECTIONS and conflict.field in _ENTRY_SPLIT_FIELDS)
            or (op.section, conflict.field) == _ENTRY_SPLIT_DEGREE
        )
    ):
        logger.info("apply_ops: refused resolve_field %s for %s — not offered on %s.%s",
                    label(op.resolution), label(op.conflict_id), label(op.section), label(conflict.field))
        return profile
    import uuid as _uuid

    if op.section == "education":
        # The document's own second entry when the question came from one; else the
        # degree at the same institution — never the first degree's dates or grade.
        second = dict(conflict.incoming_entry or {"institution": entry.get("institution")})
        second.pop("op", None)
        second["field"] = second.get("field") or ""
    else:
        second = {
            k: ([] if isinstance(v, list) else v)
            for k, v in entry.items()
            if k not in ("id", _names.KEY)
        }
    second["id"] = str(_uuid.uuid4())
    second[conflict.field] = conflict.incoming_value
    section_data.append(second)
    updated = MasterProfileData.model_validate(dumped)
    _close_conflict(updated, op.conflict_id)
    if updated.metadata is not None:
        from applire.schemas.profile import EntryPair

        updated.metadata.separate_entry_pairs.append(
            EntryPair(section=op.section, ids=[entry["id"], second["id"]])
        )
    changes.append(
        FieldChange(
            section=op.section,
            field=f"[{second['id']}]",
            action="added",
            old_value=conflict.existing_value,
            new_value=conflict.incoming_value,
            rationale=f"Kept both values on {op.field} as two separate entries.",
            rationale_key="conflict_resolved",
        )
    )
    return updated


#: MD-4 — what a family-7 answer may write: a held bullet into a work or project
#: entry's own bullet lists, or a held role. Nothing else, whatever the record says.
_POSITION_WRITABLE = frozenset({
    ("bullet", "responsibilities"),
    ("bullet", "achievements"),
    ("role", "role"),
})


def _apply_resolve_confirmation(
    op: ResolveConfirmation,
    profile: MasterProfileData,
    changes: list[FieldChange],
    not_applied: list[ImportNotApplied],
    pending: list[RequestConfirmation],
    resolve_any: Callable[[str | None], Any | None],
    denials: list[FieldChange] | None = None,
) -> None:
    """Record the chosen option, clear the parked ask, and — for the attribution
    family — WRITE what the answer places (design §4.5; ADR-063 am. 2026-09-18).

    Bookkeeping was the whole contract until Bug #723. It is still the whole
    contract for the six entity-dupe families and the two skill families: the
    reconciler already applied its best-effort merge when it raised those, and
    the answer steers a merge of something that is in the vault.

    It was never the right contract for family 4, the attribution guard (#243).
    That guard's mechanism is to pull the content OUT of the op
    (`attribution.enforce_attribution` — `kept` minus `flagged`) and carry it in
    the question's own `context["flagged"]`. Nothing applied it. So the
    bookkeeping-only resolution wrote `metadata|updated|pending_confirmations`
    and nothing else: the candidate answered "move it to Kestrel Biologics", was told
    "Recorded your answer to a confirmation question", and the attested bullet
    existed in no role afterwards — twice in one edge run, `triage:vault-
    integrity`.

    So `move` / `keep_here` / `discard` are resolved here, against the profile
    this function is already editing. **The placement is a PLAN computed by
    `attribution.plan_attribution_resolution`** (pure, no DB, founder ruling
    V-1 / D-6 on cardinality) and executed here, and **no path may leave a
    metadata-only receipt for a decision that names a bullet**: every held item
    ends as a `work_experience`/`projects` change or as an explicit
    `ImportNotApplied` item saying why not.

    It lives in the APPLIER, not beside `session._apply_engagement_confirmation`,
    because `profile.resolve_confirmation` has exactly ONE caller —
    `session._resolve_confirmation_safely` — reached from BOTH resolution routes:
    the in-turn one (`_handle_interview_confirmation_answer`) and the standalone
    profile-review one (`_handle_confirmation_answer`, which #686's "Decide now"
    CTA opens and which is where an ask raised by `submit_testimony`,
    `submit_claims` or a CV import is actually answered), each reachable from the
    browser and from the agent door. Wiring the write into ONE of those handlers
    is precisely the door-parity hole the 2026-09-09 adversarial pass found in
    founder ruling V-5's first build; going through the committer cannot repeat
    it.

    An unknown or already-resolved id is a quiet no-op: `resolve_confirmation`
    raises `LookupError` at the door for a genuinely unknown id, and the
    interview's resume path deliberately tolerates an already-answered one.
    """
    metadata = profile.metadata
    if metadata is None:
        return
    entry = next(
        (
            c
            for c in metadata.pending_confirmations
            if c.confirmation_id == op.confirmation_id and not c.resolved
        ),
        None,
    )
    if entry is None:
        return
    # GB-22 (family 9) — an answer that is neither button writes nothing and
    # leaves the question open (closed-forms rule: a button, else one re-ask at
    # the door; after that the question stays on the profile card).
    from applire.services.profile.reconcile import denial_check as _dc

    if (entry.context or {}).get("kind") == _dc.KIND and _dc.is_code_built(entry) and (
        resolve_option_key(entry.model_dump(), op.chosen_option) not in _dc.OPTION_KEYS
    ):
        logger.info("resolve_confirmation: a denial_check answer names neither button — left open (GB-22)")
        return
    from applire.services.profile import language_hint as _lh

    if (entry.context or {}).get("kind") == _lh.KIND and not (
        _lh.is_code_built(entry) and _lh.chosen_level(entry, op.chosen_option)
    ):
        logger.info("resolve_confirmation: a language_level answer names no option — left open (ADR-111)")
        return
    metadata.pending_confirmations = [
        c
        for c in metadata.pending_confirmations
        if c.confirmation_id != op.confirmation_id
    ]
    changes.append(
        FieldChange(
            section="metadata",
            field="pending_confirmations",
            action="updated",
            old_value=entry.question,
            new_value=op.chosen_option,
            rationale="Recorded your answer to a confirmation question.",
            rationale_key="confirmation_resolved",
        )
    )
    # MD-SG15 — the reply to the merge's "which employer was that?" ask is a
    # fact every later merge reads (``earlier_placements``): a declined
    # placement stays unplaced, a named one keeps its employer. Recorded here
    # because both resolution routes reach this one function.
    from applire.services.profile.reconcile import placement as _placement

    statement = _placement.statement_of(entry)
    if statement is not None and op.chosen_option and op.chosen_option.strip():
        from datetime import datetime as _dt, timezone as _tz

        from applire.schemas.profile import PlacementAnswer

        metadata.placement_answers = [
            *metadata.placement_answers,
            PlacementAnswer(
                statement=statement,
                answer=op.chosen_option.strip(),
                question=entry.question,
                answered_at=_dt.now(_tz.utc).isoformat(),
            ),
        ][-_placement.KEPT:]

    # ── G-5 — the denial-vs-CV item: its answer IS the un-denial act ─────────
    # (ADR-059 amended 2026-10-24.) `cv_holds` — "the CV is right, take my
    # earlier answer back" — withdraws exactly the denial the item names;
    # `denial_holds` writes nothing (the floor already holds). The candidate's
    # explicit choice on a question that names the denial is the confirmation
    # cl. 3 requires; no model and no import ever reaches this branch.
    context = entry.context or {}
    # ── GB-22 family 9 — "Bist Du sicher? Dein Profil nennt X …" ────────────
    if context.get("kind") == _dc.KIND:
        _apply_denial_check_answer(
            entry, op, profile, changes, denials if denials is not None else []
        )
        return
    # ── ADR-111 family 10 — the language level the person chose, or none ─────
    if context.get("kind") == _lh.KIND:
        picked = _lh.level_to_write(entry, str(_lh.chosen_level(entry, op.chosen_option)), profile)
        if picked is not None:
            _apply_upsert_language(
                UpsertLanguage(language=picked[0], level=picked[1]), profile, changes, pending,
            )
        return
    # ── #856 family 8 — "no figure for this work, shall I note that?" ───────
    # (RULINGS M-5d / M-5e.) Only the person's yes writes: one record per work
    # it names (``all`` = every work, each with their own sentence); "Nein" /
    # "Für keine davon" / an answer naming no option writes nothing. Any answer
    # is remembered, so the same answer is never asked about again. MD-4: the
    # proof that the code built the ask is its option keys, which the model
    # cannot emit (`engine.strip_confirmation_extras`).
    if context.get("kind") == "no_figure":
        from applire.services.profile.reconcile import no_figure as _nf

        works_ctx = [str(w) for w in context.get("works") or []]
        if not works_ctx or list(entry.option_keys or []) != _nf.option_keys_for(works_ctx):
            logger.warning(
                "resolve_confirmation: a no_figure ask without the code-built option keys "
                "(model-emitted?) — nothing written (MD-4)"
            )
            return
        chosen_key = resolve_option_key(entry.model_dump(), op.chosen_option)
        entry_id = context.get("entry_id") or _no_figure_entry_from_hint(
            profile, context.get("entry_hint")
        )
        # The switch's fallback ask (MD-GB11 1) may offer lines of several
        # entries: ``entry_ids`` runs parallel to ``works``.
        per_work = context.get("entry_ids") if isinstance(context.get("entry_ids"), list) else []
        for work in _nf.plan_resolution(dict(context), chosen_key):
            i = works_ctx.index(work)
            _apply_record_no_figure(
                RecordNoFigure(
                    entry_id=str(per_work[i]) if i < len(per_work) and per_work[i] else entry_id,
                    works=[work],
                    statement=str(context.get("statement") or ""),
                    question=context.get("question"),
                    source=context.get("door") or "interview",
                    session_id=context.get("session_id"),
                    answer_key=str(context.get("answer_key") or "") or None,
                ),
                profile,
                changes,
            )
        key = str(context.get("answer_key") or "")
        if metadata is not None and key and key not in metadata.no_figure_answered:
            metadata.no_figure_answered.append(key)
        return
    if context.get("kind") == "denial_scope" and context.get("conflict_kind") == "offered_choice":
        # A-1 heal (founder RULING A-1 = B, 2026-11-04) — the question names
        # every concept an offered "not yet in my profile" choice was recorded
        # as denying; "Ja, zurücknehmen" withdraws ALL of them (G-5's act, one
        # receipt each), "Doch, das fehlt mir" keeps them. Either answer is
        # remembered, so the statement is never asked again.
        from applire.services.profile.reconcile import stance as _stance

        chosen = resolve_option_key(entry.model_dump(), op.chosen_option)
        if chosen == _stance.OFFERED_CHOICE_NOT_A_NO and denials is not None:
            for concept in context.get("denial_concepts") or []:
                _apply_withdraw_denial(str(concept or ""), profile, denials)
        if chosen in _stance.OFFERED_CHOICE_OPTION_KEYS:
            _stance.record_denial_scope_answer(profile.metadata, dict(context))
        return
    if context.get("kind") == "denial_scope":
        chosen = resolve_option_key(entry.model_dump(), op.chosen_option)
        if chosen == "cv_holds" and denials is not None:
            _apply_withdraw_denial(str(context.get("denial_concept") or ""), profile, denials)
        elif chosen == "denial_holds":
            # Lead G's writer (feat/hazelnut-b4-g 980d8d11): remember the
            # answered question, so the next import does not park it again —
            # the item itself is gone from pending_confirmations. Looked up by
            # name until both branches meet in the build-4 merge.
            from applire.services.profile.reconcile import stance as _stance

            record_answer = getattr(_stance, "record_denial_scope_answer", None)
            if record_answer is not None:
                record_answer(profile.metadata, dict(context))
        return

    # ── D-8 — family 6: the answer names the project's position ─────────────
    # The candidate's explicit choice on a question that names the project is
    # the act itself (§7.4); it replaces a company string or an older parent.
    if context.get("kind") == "project_parent":
        from applire.services.profile.reconcile.project_parent import plan_project_parent

        chosen_key = resolve_option_key(entry.model_dump(), op.chosen_option)
        if chosen_key == "standalone":
            # RULING Q5-1: the person keeps the project standalone — nothing to write.
            not_applied.append(ImportNotApplied(
                section="projects",
                label=str(context.get("project") or ""),
                reason="confirmation_already_present",
            ))
            return
        placed = plan_project_parent(context, chosen_key, profile)
        if placed is None:
            not_applied.append(ImportNotApplied(
                section="projects",
                label=str(context.get("project") or ""),
                reason="confirmation_unresolvable",
            ))
            return
        project, parent_id = placed
        if project.associated_experience == parent_id:
            not_applied.append(ImportNotApplied(
                section="projects", label=project.name, reason="confirmation_already_present",
            ))
            return
        old_parent = project.associated_experience
        project.associated_experience = parent_id
        changes.append(_updated("projects", "associated_experience", old_parent, parent_id, entity=project))
        return

    # ── #831 / RULING T-1 — family 7: the answer decides title vs. task ──────
    # The held bullet is written with its title on "Ja, das war meine
    # Position", otherwise the task-scoped wording (the bullet without the
    # clause carrying the title). A held role is written only on the yes — as
    # the role of an entry that has none, else as a role alias (ADR-013 Rule 1,
    # the same as an upsert onto an existing entry). Every held item ends as a
    # change or an explicit not-applied item (#723's invariant).
    #
    # MD-4 (security review, 2026-11-13): `context` is model-emittable (prompt
    # rule 6 — "a dict with any helpful keys"), so `kind` alone never proves the
    # code built this ask. The proof is the code-built option keys: the model
    # cannot emit them (`engine.strip_confirmation_extras`). A record without
    # exactly `[title_holds, task_only]` is not family 7 and writes nothing. On
    # a keyed record ANY answer but the yes — free text that names no option
    # included — writes the task wording, the arm that never writes the title
    # (T-1; RULING MD-5). Only the allow-listed fields of a work or project
    # entry are written.
    if context.get("kind") == "position_title":
        from applire.services.profile.reconcile.attribution import _anchor_entries
        from applire.services.profile.reconcile.position_terms import (
            FAMILY_OPTION_KEYS,
            plan_position_resolution,
        )

        if list(entry.option_keys or []) != list(FAMILY_OPTION_KEYS):
            logger.warning(
                "resolve_confirmation: a position_title ask without the code-built "
                "option keys (model-emitted?) — nothing written (MD-4)"
            )
            return
        position_key = resolve_option_key(entry.model_dump(), op.chosen_option)
        for item, text in plan_position_resolution(dict(context), position_key):
            field = str(item.get("field") or "")
            label = _held_label(field, str(item.get("text") or ""))
            if (item.get("item"), field) not in _POSITION_WRITABLE:
                not_applied.append(ImportNotApplied(
                    section="work_experience", label=label, reason="confirmation_unresolvable",
                ))
                continue
            if not text:
                not_applied.append(ImportNotApplied(
                    section="work_experience", label=label, reason="confirmation_discarded",
                ))
                continue
            target = resolve_any(str(item.get("target") or "")) if item.get("target") else None
            if item.get("item") == "role":
                if target is None:
                    found = [
                        w for w in _anchor_entries(str(item.get("company") or ""), profile)
                        if not (w.role or "").strip()
                    ]
                    target = found[0] if len(found) == 1 else None
                if not isinstance(target, WorkEntry):
                    not_applied.append(ImportNotApplied(
                        section="work_experience", label=label, reason="confirmation_unresolvable",
                    ))
                    continue
                if not (target.role or "").strip():
                    old = target.role
                    target.role = text
                    changes.append(_updated("work_experience", "role", old, text, entity=target))
                elif _norm(text) != _norm(target.role) and _norm(text) not in {
                    _norm(a) for a in target.role_aliases
                }:
                    target.role_aliases.append(text)
                    changes.append(
                        _merged("work_experience", "role_aliases", None, text, entity=target)
                    )
                else:
                    not_applied.append(ImportNotApplied(
                        section="work_experience", label=label,
                        reason="confirmation_already_present",
                    ))
                continue
            if not isinstance(target, (WorkEntry, ProjectEntry)):
                not_applied.append(ImportNotApplied(
                    section="work_experience", label=label, reason="confirmation_unresolvable",
                ))
                continue
            if _append_dedup(getattr(target, field), [text]):
                changes.append(_merged(_section_for(target), field, None, [text], entity=target))
            else:
                not_applied.append(ImportNotApplied(
                    section=_section_for(target), label=label,
                    reason="confirmation_already_present",
                ))
        return

    # ── Bug #723 — the attribution family's answer places its held content ───
    plan = plan_attribution_resolution(
        entry.context or {},
        resolve_option_key(entry.model_dump(), op.chosen_option),
        profile,
    )
    if plan is None:
        return  # not family 4, or a record with no stable keys — bookkeeping only

    for section, label, reason in plan.not_applied:
        not_applied.append(
            ImportNotApplied(section=section, label=label, reason=reason)  # type: ignore[arg-type]
        )
    if plan.followup is not None:
        pending.append(plan.followup)

    for entity_id, field, text in plan.placements:
        entity = resolve_any(entity_id)
        if entity is None or not hasattr(entity, field):
            not_applied.append(
                ImportNotApplied(
                    section=_section_for(entity) if entity is not None else None,
                    label=_held_label(field, text),
                    reason="confirmation_unresolvable",
                )
            )
            continue
        if _append_dedup(getattr(entity, field), [text]):
            changes.append(
                _merged(_section_for(entity), field, None, [text], entity=entity)
            )
        else:
            # Already on that entry: the candidate's decision is satisfied and
            # the vault is correct, but `changes` stays silent — so the receipt
            # says it in the one channel that can (#723's invariant: never a
            # metadata-only receipt for a decision that names a bullet).
            not_applied.append(
                ImportNotApplied(
                    section=_section_for(entity),
                    label=_held_label(field, text),
                    reason="confirmation_already_present",
                )
            )

    # Sorbet invite-gate WP-V: a held evidence link follows the bullets. The
    # skill / story was written by the turn that raised the ask; the answer
    # adds the chosen entry to its ``experience_refs``.
    for entity_id, field, name in plan.links:
        section = EVIDENCE_LINK_FIELDS.get(field, "")
        holder = next(
            (
                item for item in getattr(profile, section, None) or []
                if " ".join(str(getattr(item, "name", None) or getattr(item, "title", "") or "").split()).casefold()
                == " ".join((name or "").split()).casefold()
            ),
            None,
        )
        if holder is None or resolve_any(entity_id) is None:
            not_applied.append(
                ImportNotApplied(
                    section=section or None,  # type: ignore[arg-type]
                    label=_held_label(field, name),
                    reason="confirmation_unresolvable",
                )
            )
            continue
        if field == "project_parent":
            # F-5 (adv/vault): the project's parent, an empty slot only — the
            # same refusal a populated scalar gets everywhere else.
            current = getattr(holder, "associated_experience", None)
            if not current:
                holder.associated_experience = entity_id
                changes.append(_updated(
                    "projects", "associated_experience", current, entity_id, entity=holder,
                ))
            else:
                not_applied.append(ImportNotApplied(
                    section="projects",
                    label=_held_label(field, name),
                    reason=(
                        "confirmation_already_present" if str(current) == str(entity_id)
                        else "confirmation_unresolvable"
                    ),
                ))
            continue
        before = list(holder.experience_refs)
        if _append_dedup(holder.experience_refs, [entity_id]):
            changes.append(
                _merged(section, "experience_refs", before, list(holder.experience_refs), entity=holder)
            )
        else:
            not_applied.append(
                ImportNotApplied(
                    section=section,  # type: ignore[arg-type]
                    label=_held_label(field, name),
                    reason="confirmation_already_present",
                )
            )

    for entity_id, field, value in plan.scalars:
        entity = resolve_any(entity_id)
        if entity is None or not hasattr(entity, field):
            not_applied.append(
                ImportNotApplied(
                    section=_section_for(entity) if entity is not None else None,
                    label=_held_label(field, value),
                    reason="confirmation_unresolvable",
                )
            )
            continue
        current = getattr(entity, field)
        if _is_empty(current):
            coerced = _coerce_to_field_type(entity, field, value)
            if coerced is _SKIP:
                not_applied.append(
                    ImportNotApplied(
                        section=_section_for(entity),
                        label=_held_label(field, value),
                        reason="confirmation_unresolvable",
                    )
                )
                continue
            setattr(entity, field, coerced)
            changes.append(
                _updated(_section_for(entity), field, current, coerced, entity=entity)
            )
        else:
            # Same refusal `_apply_set_field` makes: a populated scalar is a
            # dispute, and an attribution answer is not the act that settles it.
            not_applied.append(
                ImportNotApplied(
                    section=_section_for(entity),
                    label=_held_label(field, value),
                    reason=(
                        "confirmation_already_present"
                        if _norm(current) == _norm(value)
                        else "confirmation_unresolvable"
                    ),
                )
            )


def _apply_add_role(
    op: AddRole,
    profile: MasterProfileData,
    ref_map: dict[str, ExperienceBase],
    changes: list[FieldChange],
) -> None:
    """Create the role the candidate just started — at the TOP, un-adjudicated.

    Two properties are the whole reason this op exists rather than an
    ``UpsertWork`` (see the op's docstring for the refutations that produced the
    ruling):

    * **index 0.** Nothing sorts ``work_experience``; the array order is what
      the profile page renders and what the CV generator receives. The newest
      role goes first, as this intake has always placed it.
    * **no dupe classification.** ``classify_engagement_dupe`` guards writes
      whose entity identity the MODEL decided. This one the candidate decided,
      and §7.4 rules that the committer does not re-adjudicate direct user
      input. An internal promotion therefore creates the second role instead of
      parking a confirmation and creating nothing.

    ``is_current=True`` is part of the act (#155). The entry is registered in the
    batch ref-map under its own id so a later op in the same batch can reach it.
    """
    entry = WorkEntry(
        id=op.id,
        company=op.company,
        role=op.role,
        location=op.location,
        start_date=op.start_date,
        end_date=None,
        is_current=True,
        industry_context=op.industry_context,
    )
    profile.work_experience.insert(0, entry)
    ref_map[op.id] = entry
    changes.append(
        FieldChange(
            section="work_experience",
            field=f"[{entry.id}]",
            action="added",
            new_value={
                "company": entry.company,
                "role": entry.role,
                "start_date": entry.start_date,
            },
            rationale="Added the role you have just started.",
            rationale_key="role_added",
        )
    )


def _apply_close_role(
    op: CloseRole,
    profile: MasterProfileData,
    ref_map: dict[str, ExperienceBase],
    changes: list[FieldChange],
) -> None:
    """End a role — and the ONE implementation of the #155 tri-state (§4.3).

    The convention (`is_current`: ``None`` unknown · ``True`` current · ``False``
    known-ended) used to be re-stated by every writer that cared, which is how
    ``role_add`` could set the flag while the reconciler's fill-only
    ``set_field`` could not. Two rules, and the split between them is the point:

    * **the flag is the act** — ``is_current`` is written authoritatively, over a
      populated ``True``. This is the "boolean flip" ADR-063's 2026-07-29
      amendment recorded as inexpressible, and no other op may perform it;
    * **the date is a separate fact** — ``end_date`` is FILL-ONLY, the same rule
      ``_apply_set_field`` enforces everywhere else. An undated close records
      *"ended, date unknown"* and leaves the end-date gap open (only
      ``is_current is True`` suppresses it, `completeness.field_present`), and a
      role that already carries a date keeps it: re-dating an attested fact is a
      correction, which needs `ResolveField`'s authorised overwrite or a human
      section edit.

    Resolves against ``work_experience`` only — see the op's docstring on why the
    reach may not be wider than the act's name, even though ``is_current`` is
    inherited by projects and volunteer activities.
    """
    target: WorkEntry | None = next(
        (w for w in profile.work_experience if w.id == op.target), None
    )
    if target is None:
        candidate = ref_map.get(op.target)
        if isinstance(candidate, WorkEntry):
            target = candidate
    if target is None:
        logger.info(
            "apply_ops: refused close_role — no such work entry "
            "(#480 §4.3: a close names one role, and only a role)"
        )
        clog.debug(
            "apply_ops: refused close_role for target %s — no such work entry "
            "(#480 §4.3: a close names one role, and only a role)",
            op.target,
        )
        return

    rationale = f"Closed this role ({op.reason})."
    if op.end_date is not None and _is_empty(target.end_date):
        old_end = target.end_date
        target.end_date = op.end_date
        changes.append(
            FieldChange(
                section="work_experience",
                field=f"[{target.id}].end_date",
                action="updated",
                old_value=old_end,
                new_value=op.end_date,
                rationale=rationale,
                rationale_key="role_closed",
            )
        )
    if target.is_current is not False:
        old_flag = target.is_current
        target.is_current = False
        changes.append(
            FieldChange(
                section="work_experience",
                field=f"[{target.id}].is_current",
                action="updated",
                old_value=old_flag,
                new_value=False,
                rationale=rationale,
                rationale_key="role_closed",
            )
        )


#: The sections whose entries carry the #155 ``is_current`` tri-state.
_DATED_ENTRY_SECTIONS = ("work_experience", "projects", "volunteer_activities")


def end_date_has_passed(end_date: Any, today: date) -> bool:
    """True when a stated end date lies before ``today``, read at the precision
    it states (ADR-013 amended, 783:L65) — a FACT, ADR-062 cl. 1.

    A full date ends the day before today at the latest; a month ends only once
    the month is over (a role ending this month is still running); a bare year
    only once the year is over. An unparseable value (``"heute"``) or a future
    date (a fixed-term contract) is not an end that has passed.
    """
    norm = normalise_partial_date(end_date)
    if not norm:
        return False
    if len(norm) == 10:
        return norm < today.isoformat()
    if len(norm) == 7:
        return norm < today.strftime("%Y-%m")
    if len(norm) == 4:
        return norm < str(today.year)
    return False


def close_ended_roles(
    profile: MasterProfileData,
    changes: list[FieldChange],
    *,
    today: date | None = None,
) -> None:
    """#822 (ADR-063 amended 2026-11-07) — clear ``is_current`` on every entry
    whose stated end date has passed, with one receipt per entry.

    The contradiction this resolves is already in the stored entry (an end date
    AND "current"); the pass never closes a role without a past end date, and it
    is NOT an "only one current role" rule — a parallel role with no end date
    stays open (ADR-063 amendment 2026-08-09 note). The flag-only write is the
    resolution of a stated date, not the ``CloseRole`` act: no op gains the flip.
    Shared by migration 0087's one-off repair, so the predicate has one home.
    """
    today = today or date.today()
    for section in _DATED_ENTRY_SECTIONS:
        for entry in getattr(profile, section, None) or []:
            if getattr(entry, "is_current", None) is not True:
                continue
            if not end_date_has_passed(getattr(entry, "end_date", None), today):
                continue
            entry.is_current = False
            changes.append(
                FieldChange(
                    section=section,
                    field=f"[{entry.id}].is_current",
                    action="updated",
                    old_value=True,
                    new_value=False,
                    rationale=(
                        f"Its end date ({entry.end_date}) has passed, so this "
                        "is no longer marked as current."
                    ),
                    rationale_key="role_ended_by_date",
                )
            )


def _apply_set_profile_meta(
    op: SetProfileMeta, profile: MasterProfileData, changes: list[FieldChange]
) -> None:
    """Write the ``_meta`` SIDECAR — idempotent append-if-absent (§4.4).

    Absorbs ``routers/profile_enrich.mark_gap_na``'s raw-dict edit. The
    semantics are that writer's, verbatim: append the gap string when it is not
    already listed, and do nothing when it is.

    Two things this deliberately does NOT do:

    * **normalise the value.** The suppression list is matched by the readers
      (``completeness.field_gaps``, ``services/profile/health``) against the
      gap strings the detector produces, byte for byte. Folding case here would
      silently stop suppressing the gap it was written for.
    * **reach ``metadata``.** ``profile.meta`` is
      :class:`~applire.schemas.profile.ProfileMetaBlock` (#505), one letter and
      an entire threat model away from ``profile.metadata``. The op's ``key``
      enum is what makes that structural rather than a convention this function
      happens to follow.

    The block is created on first use — a profile that never had a ``_meta`` key
    grows one only when the candidate actually suppresses something, which is
    what the #505 serializer's "omit an absent block entirely" rule requires.
    A blank value is refused: it would suppress nothing while reading as a real
    act on the "what changed & why" surface.
    """
    value = op.value.strip()
    if not value:
        return
    if profile.meta is None:
        profile.meta = ProfileMetaBlock()
    if value in profile.meta.na_fields:
        return
    profile.meta.na_fields.append(value)
    changes.append(
        FieldChange(
            section="_meta",
            field="na_fields",
            action="added",
            old_value=None,
            new_value=value,
            rationale="Marked this gap as not applicable to you.",
            rationale_key="gap_marked_na",
        )
    )


def _no_figure_entry_from_hint(profile: MasterProfileData, hint: Any) -> str | None:
    """#856 — the entry a no-figure ask on a NEW entity (a local ref at ask
    time) belongs to, found by its employer and role once applied; ``None``
    unless exactly one entry matches."""
    if not isinstance(hint, dict):
        return None
    section = hint.get("section") or "work_experience"
    name = _norm(str(hint.get("company") or ""))
    role = _norm(str(hint.get("role") or ""))
    found = []
    for e in getattr(profile, section, None) or []:
        label = _norm(str(getattr(e, "company", None) or getattr(e, "name", None) or ""))
        if label == name and (not role or _norm(str(e.role or "")) == role):
            found.append(e)
    return str(found[0].id) if len(found) == 1 and getattr(found[0], "id", None) else None


def _apply_record_no_figure(op: RecordNoFigure, profile: MasterProfileData, changes: list[FieldChange]) -> None:
    """#856 — append one ``metadata.unquantified_works`` record; an identical
    live record (same entry, works and sentence) is not written twice."""
    import uuid as _uuid

    from applire.schemas.profile import UnquantifiedWork
    from applire.services.profile.reconcile import no_figure as _nf

    metadata = profile.metadata
    works = [w.strip() for w in op.works if isinstance(w, str) and w.strip()]
    # MD-GB11 (2): a line that itself carries a figure is never "no figure",
    # whichever door sent it (the switch, a confirmed ask).
    carrying = [w for w in works if _nf.carries_figure(w)]
    if carrying:
        logger.info("apply_ops: record_no_figure dropped %d work(s) that carry a figure (MD-GB11)", len(carrying))
        works = [w for w in works if w not in carrying]
    statement = (op.statement or "").strip()
    if metadata is None or not works or not statement:
        return
    key = _nf.answer_key(works, statement)
    if any(
        not r.withdrawn_at and r.entry_id == op.entry_id and _nf.answer_key(r.works, r.statement) == key
        for r in metadata.unquantified_works
    ):
        return
    record = UnquantifiedWork(
        id=_uuid.uuid4().hex[:12],
        entry_id=op.entry_id,
        works=works,
        statement=statement,
        question=op.question,
        source=op.source,
        session_id=op.session_id,
        date=date.today().isoformat(),
        answer_key=op.answer_key,
    )
    metadata.unquantified_works.append(record)
    changes.append(
        FieldChange(
            section="metadata",
            field="unquantified_works",
            action="added",
            old_value=None,
            new_value="; ".join(works),
            rationale="Noted: you have no figure for this work.",
            rationale_key="no_figure_recorded",
        )
    )


def _apply_withdraw_no_figure(op: WithdrawNoFigure, profile: MasterProfileData, changes: list[FieldChange]) -> None:
    """#856 RULING M-5c — mark one live record withdrawn (mark, don't erase)."""
    metadata = profile.metadata
    if metadata is None:
        return
    record = next(
        (r for r in metadata.unquantified_works if r.id == op.id and not r.withdrawn_at), None
    )
    if record is None:
        logger.info("apply_ops: withdraw_no_figure found no live record — no-op (#856)")
        return
    record.withdrawn_at = date.today().isoformat()
    # F-4: the withdraw dialog promises that Applire asks again; the key of the
    # confirmation this record answered leaves the answered list. A "no" has no
    # record, so its key stays.
    if record.answer_key and record.answer_key in metadata.no_figure_answered:
        metadata.no_figure_answered = [k for k in metadata.no_figure_answered if k != record.answer_key]
    changes.append(
        FieldChange(
            section="metadata",
            field="unquantified_works",
            action="removed",
            old_value="; ".join(record.works),
            new_value=None,
            rationale="Taken back: the no-figure note for this work.",
            rationale_key="no_figure_withdrawn",
        )
    )


def _apply_withdraw_denial(
    concept_text: str, profile: MasterProfileData, denials: list[FieldChange]
) -> bool:
    """G-5 — the candidate withdraws ONE denial (ADR-059 amended 2026-10-24,
    building the 2026-07-26 un-denial act, cl. 1–4). See :class:`WithdrawDenial`.

    * **one existing record, matched by ``ats_audit._norm``** (the normaliser
      ``record_denials`` dedupes with); a miss is a no-op that returns False —
      never containment, never a mint;
    * **mark, don't erase:** the record moves verbatim to
      ``metadata.withdrawn_denials`` with ``withdrawn_at``; the history reads
      *denied at T1, withdrawn at T2*;
    * **revoking is not claiming** (ADR-059 2026-07-26 cl. 2; founder ruling
      V-5b = A, 2026-10-24): a vault skill at ``denied`` that the withdrawn
      concept DECLARES (``declared_denial_matches`` — the demotion's own
      emission rule) returns to ``unconfirmed`` — unproven, it backs no claim
      (ADR-061 cl. 3) — unless a REMAINING denial still declares it. The next
      ordinary write that names it re-confirms it through the promote-only
      merge. This is the one exit from ``denied`` (ADR-061 amended
      2026-08-08); the commit's persisted-status floor exempts exactly the
      skills receipted here.

    Receipts land on ``denials`` (a statement about a denial, never
    gap-addressing content — invariant 7)."""
    from datetime import date as _date

    from applire.schemas.profile import WithdrawnDenial
    from applire.services.ats_audit import _norm as ats_norm
    from applire.services.profile.reconcile.stance import declared_denial_matches

    metadata = profile.metadata
    if metadata is None:
        return False
    key = ats_norm(concept_text)
    if not key:
        return False
    entry = next((d for d in metadata.denied_concepts if ats_norm(d.concept) == key), None)
    if entry is None:
        logger.info("apply_ops: withdraw_denial found no denial — no-op (G-5)")
        clog.debug("apply_ops: withdraw_denial found no denial %r — no-op (G-5)", concept_text)
        return False
    today = _date.today().isoformat()
    metadata.denied_concepts = [d for d in metadata.denied_concepts if d is not entry]
    metadata.withdrawn_denials.append(
        WithdrawnDenial(**entry.model_dump(), withdrawn_at=today)
    )
    denials.append(
        FieldChange(
            section="metadata",
            field="denied_concepts",
            action="removed",
            old_value=entry.concept,
            new_value=None,
            rationale=f"Denial of '{entry.concept}' withdrawn by the candidate.",
            rationale_key="denial_withdrawn",
        )
    )
    remaining = [d.concept for d in metadata.denied_concepts if d.concept]
    for skill in profile.skills:
        if skill.status != "denied":
            continue
        if not declared_denial_matches(skill.name, [entry.concept]):
            continue
        if remaining and declared_denial_matches(skill.name, remaining):
            continue
        skill.status = "unconfirmed"
        denials.append(
            FieldChange(
                section="skills",
                field="status",
                action="updated",
                old_value="denied",
                new_value="unconfirmed",
                entity_id=getattr(skill, "id", None),
                rationale=(
                    f"{skill.name} is no longer ruled out: the candidate withdrew the "
                    f"denial of '{entry.concept}'. It counts again once a CV or an "
                    "answer states it."
                ),
                rationale_key="denial_withdrawn_skill",
            )
        )
    return True


def _apply_denial_check_answer(
    entry: Any,
    op: ResolveConfirmation,
    profile: MasterProfileData,
    changes: list[FieldChange],
    denials: list[FieldChange],
) -> None:
    """GB-22 (founder ruling 2026-11-30; ADR-046 amended, family 9) — what the
    person's answer to "Bist Du sicher? Dein Profil nennt X …" writes.

    * ``confirm_no`` — the no stands: recorded (in flight; a contradicted one is
      recorded already), every ``confirmed`` skill that names X marked
      ``denied`` (#485's applier, entry kept), X taken out of every position's
      and project's technologies that name it. One receipt per change.
    * ``worked_with`` — in flight: nothing is written (the no is dropped).
      Contradicted: the stored no is withdrawn (G-5's act) and the skill goes to
      ``confirmed`` (RULING SG-3: the person said they worked with X; the bare
      "Zurücknehmen" stays V-5b, to ``unconfirmed``).

    Either answer is remembered (``denial_check_answered``) and leaves one
    history record (``denial_checks``) that the restore reads. MD-4: without
    the code-built option keys the ask is not family 9 and writes nothing."""
    from datetime import date as _date

    from applire.schemas.profile import DenialCheckRecord, RemovedTechnology
    from applire.services.profile.reconcile import denial_check as dc
    from applire.services.profile.reconcile.stance import demote_ops_for_denials, record_denials

    metadata = profile.metadata
    context = dict(entry.context or {})
    if not dc.is_code_built(entry):
        logger.warning(
            "resolve_confirmation: a denial_check ask without the code-built option keys "
            "(model-emitted?) — nothing written (MD-4)"
        )
        return
    key = resolve_option_key(entry.model_dump(), op.chosen_option)
    concept = str(context.get("concept") or "").strip()
    if not concept or metadata is None:
        return
    state = context.get("state") if context.get("state") in (dc.IN_FLIGHT, dc.CONTRADICTED) else dc.IN_FLIGHT
    today = _date.today().isoformat()
    record = DenialCheckRecord(
        concept=concept,
        state="taken_back",
        asked_as=state,
        door=str(context.get("door") or "interview"),
        statement=str(context.get("statement") or ""),
        quote=str(context.get("quote") or ""),
        asked_at=context.get("asked_at"),
        answered_at=today,
    )
    if key == dc.CONFIRM_NO:
        record.state = "confirmed_no"
        if state == dc.IN_FLIGHT:
            source = context.get("source")
            denials.extend(record_denials(
                metadata, [concept],
                statement=record.statement or concept,
                source=source if source in ("interview", "agent_interview", "testimony") else "interview",
            ))
        before = {s.id: s.status for s in profile.skills}
        for demote in demote_ops_for_denials(profile, [concept]):
            _apply_demote_skill(demote, profile, denials)
        record.demoted_skill_ids = [
            s.id for s in profile.skills if s.status == "denied" and before.get(s.id) != "denied"
        ]
        for item in dc.remove_technologies(profile, concept):
            record.removed_technologies.append(RemovedTechnology(**item))
            changes.append(FieldChange(
                section=item["section"],
                field="technologies",
                action="removed",
                old_value=item["value"],
                new_value=None,
                entity_id=item["entry_id"],
                rationale=(
                    f"{item['value']} taken out of this entry's technologies: the candidate "
                    f"confirmed they never worked with {concept}."
                ),
                rationale_key="denial_check_technology_removed",
            ))
    elif state == dc.CONTRADICTED:
        released_from = len(denials)
        _apply_withdraw_denial(concept, profile, denials)
        released = {
            c.entity_id for c in denials[released_from:]
            if c.section == "skills" and c.rationale_key == "denial_withdrawn_skill" and c.entity_id
        }
        for skill in profile.skills:
            if skill.id in released and skill.status == "unconfirmed":
                skill.status = "confirmed"
                denials.append(FieldChange(
                    section="skills",
                    field="status",
                    action="updated",
                    old_value="unconfirmed",
                    new_value="confirmed",
                    entity_id=skill.id,
                    rationale=(
                        f"{skill.name} counts again: the candidate answered that they did "
                        f"work with {concept} (ruling SG-3)."
                    ),
                    rationale_key="denial_check_worked_with",
                ))
    answered = str(context.get("answer_key") or "")
    if answered and answered not in metadata.denial_check_answered:
        metadata.denial_check_answered.append(answered)
    metadata.denial_checks.append(record)


def _apply_restore_denial_check(
    op: RestoreDenialCheck,
    profile: MasterProfileData,
    changes: list[FieldChange],
    denials: list[FieldChange],
) -> None:
    """GB-22 — undo one confirmed "nie mit X gearbeitet": the denial is withdrawn
    (G-5's act; revoking is not claiming, V-5b: the skill returns to
    ``unconfirmed``) and every removed technology goes back at its index. A
    technology whose entry is gone, or that the entry names again, is skipped
    with a not-applied note in the log; the record is marked ``restored``.
    A record that is not ``confirmed_no`` is a no-op (the door answers 409)."""
    from datetime import date as _date

    from applire.services.profile.reconcile import denial_check as dc

    metadata = profile.metadata
    if metadata is None:
        return
    record = next((r for r in metadata.denial_checks if r.id == op.id), None)
    if record is None or record.state != "confirmed_no":
        logger.info("apply_ops: restore_denial_check found no confirmed record — no-op (GB-22)")
        return
    _apply_withdraw_denial(record.concept, profile, denials)
    restored, skipped = dc.restore_technologies(
        profile, [t.model_dump() for t in record.removed_technologies]
    )
    for item in restored:
        changes.append(FieldChange(
            section=item["section"],
            field="technologies",
            action="added",
            old_value=None,
            new_value=item["value"],
            entity_id=item["entry_id"],
            rationale=f"{item['value']} put back: the candidate restored {record.concept}.",
            rationale_key="denial_check_technology_restored",
        ))
    if skipped:
        logger.info("apply_ops: restore_denial_check skipped %d technology(ies) (entry gone or named again)", len(skipped))
    record.state = "restored"
    record.restored_at = _date.today().isoformat()


def withdrawn_skill_ids(receipts: list[FieldChange]) -> set[str]:
    """The skill ids a WithdrawDenial released in this batch — the ONE input the
    commit's persisted-``denied`` floor exempts (G-5)."""
    return {
        c.entity_id
        for c in receipts
        if c.section == "skills" and c.rationale_key == "denial_withdrawn_skill" and c.entity_id
    }


def _apply_mark_probe_asked(
    op: MarkProbeAsked, profile: MasterProfileData, denials: list[FieldChange]
) -> None:
    """Set ``probe_asked`` on an EXISTING denial — and nothing else (ADR-064).

    Absorbs ``session._mark_probe_asked``, whose fail-safe semantics are
    preserved exactly. The reach is one boolean on one record the candidate's
    own testimony already created:

    * **never mints.** A concept with no durable ``DeniedConcept`` is a quiet
      no-op. The ADR-064 M4 finding-fix made the probe SELECTOR require the
      record to exist, so arriving here without one is a caller contract
      violation — and the safe response to it is still not to invent a denial
      record from bookkeeping alone, which would durably attribute testimony
      the candidate never gave;
    * **never deletes, never downgrades.** ``denial_level``, ``statement``,
      ``source`` and ``date`` are untouched. The flag records *"we asked"*; only
      a genuine candidate denial moves anything that records *"they denied"*;
    * **idempotent.** A flag already ``True`` produces no second receipt — a
      re-issued probe is a bug upstream, not a second fact.

    Addressing uses ``ats_audit._norm``, the SAME normaliser ``record_denials``
    dedupes ``denied_concepts`` with (it folds case and hyphens). The concept
    text reaching this op and the text on the record come from independently
    generated LLM output, so byte-identical spelling cannot be assumed — and if
    the two ever used different normalisers, bookkeeping and testimony could
    disagree about which record they mean.

    The receipt lands on ``denials``, never ``changes`` — see
    :attr:`ApplyResult.denials`.
    """
    from applire.services.ats_audit import _norm as ats_norm

    metadata = profile.metadata
    if metadata is None:
        return
    concept = ats_norm(op.concept)
    if not concept:
        return
    entry = next(
        (d for d in metadata.denied_concepts if ats_norm(d.concept) == concept), None
    )
    if entry is None:
        logger.info(
            "apply_ops: mark_probe_asked found no durable denial — "
            "failing safe rather than minting one (ADR-064 M4 / #480 PR 7)"
        )
        clog.debug(
            "apply_ops: mark_probe_asked found no durable denial for %r — "
            "failing safe rather than minting one (ADR-064 M4 / #480 PR 7)",
            op.concept,
        )
        return
    if entry.probe_asked:
        return
    entry.probe_asked = True
    denials.append(
        FieldChange(
            section="metadata",
            field="denied_concepts",
            action="updated",
            old_value=entry.concept,
            new_value=entry.concept,
            rationale=(
                f"Recorded that the one follow-up about {entry.concept} has been "
                "asked (bookkeeping — your stated limit is unchanged)."
            ),
            rationale_key="denial_probe_asked",
        )
    )


def _apply_escalate_denial_level(
    op: EscalateDenialLevel,
    profile: MasterProfileData,
    source: str,
    denials: list[FieldChange],
) -> None:
    """Move a denial ``direct -> partial``, and only ever that way (ADR-064).

    Absorbs the ``denial_level`` escalation ``services/session.py`` performed
    inline. **This function decides nothing** — it routes to
    ``stance.record_denials(..., level_only=True)``, which has owned the
    monotonic rule since the ADR-064 F1 finding-fix. That is deliberate: a
    second copy of "only ever direct → partial" is a rule that can drift, and
    the op exists to give the act a name in the vocabulary, not to re-implement
    its semantics.

    ``level_only`` carries the three refusals the act needs, so they are stated
    once and inherited here: a concept with no durable record is a no-op (there
    is nothing to escalate FROM — never mints), an already-``partial`` concept
    is a no-op (not a silent no-change "success"), and ``statement``/``source``
    are never written (#348 — the candidate's verbatim testimony is write-once;
    the level is elicitation bookkeeping, not testimony content).

    ``statement`` is passed empty on purpose: under ``level_only`` it is
    unreadable by construction, and passing the turn's text would suggest
    otherwise to the next reader. ``source`` is the batch's own provenance,
    equally unread, and equally honest about where the act came from.

    The receipt lands on ``denials``, never ``changes`` — an escalation is the
    candidate ruling MORE out, and must never read as "gap addressed" to the
    gates that read ``bool(changes)`` (#231/#352).
    """
    from applire.services.profile.reconcile.stance import record_denials

    metadata = profile.metadata
    if metadata is None:
        return
    denials.extend(
        record_denials(
            metadata,
            [op.concept],
            statement="",
            source=source,
            denial_level="partial",
            level_only=True,
        )
    )


def _engagement_waiver(op, confirmed) -> tuple[str, str | None] | None:
    """The candidate's answer for THIS op, or None (founder ruling V-5).

    One implementation for every entity applier (ADR-066): the three engagement ones
    were already three copies of the same near-dupe block, and a resolution turn
    that landed on one of them would have been the #177 asymmetry all over
    again. Keyed on ``entity_answer.waiver_ref`` so one answered confirmation waives exactly the op
    it was about.
    """
    if confirmed is None or confirmed.ref != waiver_ref(op):
        return None
    return confirmed.decision, confirmed.target_id


def _record_merge_divergence(op, entity, section, fields, conflicts) -> None:
    """Founder ruling V-5 — on a candidate-confirmed MERGE, a field where both
    sides are non-empty and DIFFER keeps the existing value and becomes a
    dispute.

    ``_fill_empties`` already keeps the existing value (fill-only, unchanged for
    every other caller). What it does not do is say that something was dropped —
    on the reconciler's own path the model emits ``flag_conflict`` for that, and
    a deterministic resolution turn has no model to do it. So the divergence is
    receipted here, and ONLY here: this runs solely under the waiver, so no
    existing merge path changes behaviour.

    A FACT, not a judgement (ADR-062 clause 1): both sides are non-empty and
    their normalised forms differ. Nothing decides which is right — that is the
    dispute's whole purpose.
    """
    if conflicts is None:
        return
    for name, incoming in fields.items():
        if _is_empty(incoming):
            continue
        existing = getattr(entity, name, None)
        if _is_empty(existing) or _norm(existing) == _norm(incoming):
            continue
        if _names.same_recorded_name(entity, name, existing, incoming):
            continue  # ADR-110 cl. 6
        conflicts.append(
            Conflict(
                section=section,
                field=name,
                entity_id=getattr(entity, "id", None),
                existing_value=existing,
                incoming_value=incoming,
                source="interview",
            )
        )


#: RULING SG-16 (answers V-4) — the document intakes whose differing value for
#: an already filled field becomes a question (the same four sources the merge
#: core retries, ``engine._IMPORT_SOURCES``). A statement intake (interview,
#: testimony, claims) keeps the fill-only rule until the merge prompt is
#: rewritten (GB-28 step 2).
_FILLED_FIELD_DISPUTE_SOURCES = frozenset({"cv_upload", "cv_paste", "linkedin_import", "xing_import"})

#: The fields SG-16 names, per section. Every other field of these entries
#: (a credential id or URL, a publication's patent number) stays fill-only.
FILLED_FIELD_DISPUTES: dict[str, tuple[str, ...]] = {
    "languages": ("level",),
    "certifications": ("issuing_organization", "date_obtained", "expiry_date"),
    "education": ("field", "start_date", "end_date", "grade"),
    "publications": ("venue", "published_date", "doi", "url"),
}

_DATE_FIELDS = frozenset({"date_obtained", "expiry_date", "start_date", "end_date", "published_date"})


def _same_filled_fact(field: str, existing: Any, incoming: Any) -> bool:
    """Are two non-empty values the SAME fact in another form? A FACT test
    (ADR-062 clause 1), never a judgement about which is right:

    * the same text up to case and spacing;
    * a date that only adds or drops precision ("2021" / "2021-05");
    * a language level in the other language ("Muttersprache" / "Native",
      the level table of ``language_names``);
    * a grade with the other decimal mark ("1,7" / "1.7");
    * one value whose words are all in the other ("Verhandlungssicher, C1" /
      "verhandlungssicher"; "B2 (gut)" / "Gut"): one side only says less.

    The last three keep the stored value without a question, as before SG-16,
    also when the document's side is the more detailed one.
    """
    if _norm(existing) == _norm(incoming):
        return True
    a_words, b_words = _words(existing), _words(incoming)
    if a_words and b_words and (a_words <= b_words or b_words <= a_words):
        return True
    if field in _DATE_FIELDS:
        a = normalise_partial_date(existing) or str(existing)
        b = normalise_partial_date(incoming) or str(incoming)
        a, b = str(a).strip(), str(b).strip()
        return bool(a and b) and (a.startswith(b) or b.startswith(a))
    if field == "level":
        from applire.services.profile.language_names import localized_language_level

        return _norm(localized_language_level(existing, "en")) == _norm(localized_language_level(incoming, "en"))
    if field == "grade":
        return _norm(str(existing).replace(",", ".")) == _norm(str(incoming).replace(",", "."))
    return False


def _words(value: Any) -> frozenset[str]:
    """The folded words of a short value (letters and digits; "1,7" stays one word)."""
    return frozenset(re.findall(r"[\w][\w.,/-]*[\w]|[\w]", _norm(value)))


def _record_filled_field_divergence(entity, section, fields, source, conflicts) -> None:
    """RULING SG-16 — on a document import, a field SG-16 names whose stored
    value is non-empty and differs from the document's becomes a dispute on the
    existing channel (``pending_conflicts`` → the profile review →
    ``ResolveField``): keep mine / take the new one. The stored value is kept
    (``_fill_empties`` runs after and fills only empty fields), exactly the act
    V-5's ``_record_merge_divergence`` and the summary's import dispute use.

    Called before ``_fill_empties`` on every MATCH branch of the four appliers
    and by the certificate union (``import_bridge._union_certifications``). One
    import never parks the same dispute twice (same entity, field and incoming
    value); the committer's key dedupes across imports."""
    if conflicts is None or source not in _FILLED_FIELD_DISPUTE_SOURCES:
        return
    named = FILLED_FIELD_DISPUTES.get(section, ())
    entity_id = getattr(entity, "id", None)
    for name, incoming in fields.items():
        if name not in named or _is_empty(incoming):
            continue
        existing = getattr(entity, name, None)
        if _is_empty(existing) or _same_filled_fact(name, existing, incoming):
            continue
        if _names.same_recorded_name(entity, name, existing, incoming):
            continue  # ADR-110 cl. 6
        if any(
            c.section == section and c.field == name and c.entity_id == entity_id
            and _norm(c.incoming_value) == _norm(incoming)
            for c in conflicts
        ):
            continue
        conflicts.append(
            Conflict(
                section=section,
                field=name,
                entity_id=entity_id,
                existing_value=existing,
                incoming_value=incoming,
                source=source,
            )
        )


def _apply_upsert_work(
    op, profile, ref_map, changes, pending, source="",
    conflicts=None, confirmed=None, matched=None, *, dated_aliases=None,
):
    target = None
    if op.target is not None:
        target = next(
            (w for w in profile.work_experience if w.id == op.target), None
        )
    if target is None and op.target is not None and op.target in ref_map:
        candidate = ref_map[op.target]
        if isinstance(candidate, WorkEntry):
            target = candidate

    if target is None:
        # #177: deterministic near-dup guard. The LLM owns identity (ADR-046) and
        # said "new entry" — but an existing engagement at a near-dupe org with the
        # same start month is the same stint (adopt it); a near-dupe org+role with
        # absent/differing dates is ambiguous (ask, never guess). An ambiguous op's
        # ref stays unmapped, so dependent add_bullets skip defensively — the
        # confirmation context carries the payload for the resolution turn.
        # Founder ruling V-5 — the candidate ALREADY answered this one. Their
        # answer outranks the guard that asked the question: `"merge"` targets
        # the entity they named, `"distinct"` creates the entry with the
        # near-dupe guard NOT run (re-running it would re-ask the question they
        # just answered, forever). See `UserConfirmedEngagement`.
        waiver = _engagement_waiver(op, confirmed)
        if waiver is not None:
            _decision, _target_id = waiver
            if _decision == "merge" and _target_id:
                target = next(
                    (e for e in profile.work_experience if getattr(e, "id", None) == _target_id),
                    None,
                )
            # `"distinct"`, or a `"merge"` whose target has since been edited
            # away: fall through to the create branch below with the guard
            # skipped. Creating is the safe direction — the alternative is
            # losing the candidate's answer a second time.
            verdict = DupeVerdict()
        else:
            # ADR-046 amended 2026-10-07 (#716) — a RECORDED other name of one
            # employer, plus the same stated start month, is that stint. Any
            # weaker evidence runs the guard below unchanged (incl. its ask).
            alias_match = _aliases.engagement_alias_entry(
                profile.work_experience, "work_experience", "company",
                op.company, op.start_date,
            )
            verdict = (
                DupeVerdict(match=alias_match) if alias_match is not None
                else classify_engagement_dupe(
                    org=op.company, role=op.role, start_date=op.start_date,
                    existing=profile.work_experience, org_getter=lambda w: w.company,
                )
            )
            if alias_match is not None and matched is not None:
                # ADR-046 am. cl. 7 — an alias-driven match is receipted, so the
                # import summary shows it and "Nicht dasselbe" reaches it
                # (adversarial finding 2, 2026-10-07).
                matched.append(_match_receipt(
                    "work_experience", alias_match,
                    " / ".join(p for p in (op.company, op.role) if p), "alias",
                ))
        if verdict.match is not None:
            target = verdict.match
        elif verdict.ambiguous:
            related = listed_labels("work_experience", verdict.ambiguous)
            # #684 — `role` is optional since ADR-061's 2026-09-08 amendment, so
            # the incoming label must degrade to the employer alone rather than
            # rendering "' at Acme'".
            incoming_label = f"{op.role} at {op.company}" if op.role else op.company
            pending.append(entity_dupe_confirmation(
                section="work_experience",
                incoming_label=incoming_label,
                existing_labels=related,
                context={"section": "work_experience",
                         "incoming": op.model_dump(exclude={"op"}), "existing": related,
                         # V-5 — the answer resolves on an ID, never on a label.
                         "existing_ids": [getattr(w, "id", None) for w in verdict.ambiguous]},
            ))
            return

    if target is None:
        # ADR-061 amended 2026-09-08 (#684, RULING V-0) — the absent-station gate.
        #
        # The ruling: a station named in an answer that has no matching vault
        # entry is created "dateless with only the stated fields, `role` empty
        # when the candidate did not say it", and the existing field-gap
        # follow-up asks for the dates. The prompt teaches it; this is the half
        # that makes the fabrication impossible.
        #
        # Three field-presence tests, so it is a FACT and not a judgement
        # (ADR-062 clause 1) — deterministic code cannot tell whether a phrase
        # was stated AS this person's job title, and the measured invented role
        # proves the point: on the compact absent-station shape the model minted
        # "Manufacturing IT" (3/5) out of words the answer really did contain,
        # so no presence check over the turn text can separate it from a stated
        # title. What CAN be read off the op is the shape the ruling itself
        # names: a brand-new employer, from the candidate SPEAKING, mentioned
        # with no dates at all. A station described fully enough to date is a
        # different shape and keeps its role.
        #
        # Cost, stated rather than hidden: a candidate who states a title but no
        # dates loses the title here and is asked for it by the same field-gap
        # follow-up that is already going to ask for the dates. One extra field
        # in one question, against a fabricated job title in the vault.
        stated_role = op.role or ""
        if (
            source in _STATEMENT_SOURCES
            and stated_role
            and not op.start_date
            and not op.end_date
        ):
            logger.warning(
                "reconcile: cleared the role on a NEW dateless work entry "
                "from a %s intake — a role for a station the candidate mentioned "
                "without dates is not a stated fact (ADR-061 amended "
                "2026-09-08 / RULING V-0); the field-gap follow-up asks.",
                source,
            )
            clog.debug(
                "reconcile: cleared role %r on a NEW dateless work entry (%s) "
                "from a %s intake — a role for a station the candidate mentioned "
                "without dates is not a stated fact (ADR-061 amended "
                "2026-09-08 / RULING V-0); the field-gap follow-up asks.",
                stated_role, op.company, source,
            )
            stated_role = ""
        entry = WorkEntry(
            company=op.company or "",
            role=stated_role,
            start_date=op.start_date,
            end_date=op.end_date,
            is_current=op.is_current,
            location=op.location,
            team_size=op.team_size,
            industry_context=op.industry_context,
            budget_managed=op.budget_managed,
        )
        profile.work_experience.append(entry)
        ref_map[op.ref] = entry
        changes.append(_added("work_experience", "company", entry.company, entity=entry))
        return

    # Merge into existing.
    ref_map[op.ref] = target
    # Founder ruling V-5 — a candidate-confirmed merge receipts what it did not
    # take. `_fill_empties` below keeps the existing value either way; this says
    # so out loud instead of dropping the incoming one in silence.
    if _engagement_waiver(op, confirmed) == ("merge", getattr(target, "id", None)):
        _record_merge_divergence(
            op, target, "work_experience",
            {"start_date": op.start_date, "end_date": op.end_date,
             "location": op.location, "industry_context": op.industry_context},
            conflicts,
        )
    # ADR-013 Rule 1: a differing role becomes a role alias (never overwrite role).
    if (
        op.role
        and _norm(op.role) != _norm(target.role)
        and _norm(op.role) not in {_norm(a) for a in target.role_aliases}
    ):
        target.role_aliases.append(op.role)
        changes.append(
            _merged("work_experience", "role_aliases", None, op.role, entity=target)
        )
        # R2-4 (ADR-013 note 2026-10-24) — an ADDITIONAL role with its own
        # start date (reconcile rule 7, concurrent-role clause): keep WHEN it
        # began, so the profile can say "auch <Rolle> seit <Datum>". A fact
        # read off the op (a date that differs from the entry's own), never a
        # judgement of what the title means (ADR-062 cl. 1).
        since = normalise_partial_date(op.start_date)
        if (
            since
            and since != normalise_partial_date(target.start_date)
            and dated_aliases is not None
        ):
            record = DatedRoleAlias(role=op.role, since=since)
            target.dated_role_aliases.append(record)
            dated_aliases[id(target)] = record
    # ADR-046 amended 2026-10-07 (#716), writer (b) — the employer's other name
    # from a targeted upsert — lives in the IMPORT bridge
    # (`alias_writer.record_targeted_upsert_aliases`), never here: this applier
    # also serves the turn doors, and the op's `company` is the model's text,
    # not the document's (adversarial finding 6, 2026-10-07).
    # #602/#620 — identity is already settled (this IS `target`); prefer a
    # mixed-case employer rendering over an ALL-CAPS one from a layout
    # source. Deliberately BEFORE _fill_empties, which never overwrites a
    # non-empty company — this is the one exception, and only for two
    # spellings of the SAME name (see _prefer_mixed_case_spelling).
    if op.company:
        preferred = _prefer_mixed_case_spelling(target.company, op.company)
        if preferred != target.company:
            changes.append(
                _updated(
                    "work_experience", "company", target.company, preferred, entity=target
                )
            )
            target.company = preferred
    # NF-4 (adv/vault re-probe) — a differing stated size on the populated
    # slot is the person's newer statement: parked as the dispute, exactly as
    # `set_field` does (F-11), never dropped by the fill-only write below.
    if op.team_size is not None:
        _park_stated_dispute(target, "team_size", op.team_size, source, conflicts)
    # Fill only empties for the rest (never overwrite company/role).
    _fill_empties(
        target,
        {
            "company": op.company,
            "role": op.role,
            "start_date": op.start_date,
            "end_date": op.end_date,
            "is_current": op.is_current,  # #155 — None (unknown) is never written
            "location": op.location,
            "team_size": op.team_size,
            "industry_context": op.industry_context,
            "budget_managed": op.budget_managed,
        },
    )


def _apply_upsert_project(
    op, profile, ref_map, resolve, changes, pending,
    conflicts=None, confirmed=None,
):
    parent_id = None
    parent = resolve(op.parent)
    if parent is not None:
        parent_id = getattr(parent, "id", None)

    target = None
    if op.target is not None:
        target = next((p for p in profile.projects if p.id == op.target), None)
        if target is None and op.target in ref_map:
            candidate = ref_map[op.target]
            if isinstance(candidate, ProjectEntry):
                target = candidate

    if target is None:
        # #177: near-dup guard (see _apply_upsert_work). "Website" ⊂ "Website
        # Relaunch" is not identity for open-ended project names, so containment
        # is never auto-merged here.
        # Founder ruling V-5 — the candidate ALREADY answered this one. Their
        # answer outranks the guard that asked the question: `"merge"` targets
        # the entity they named, `"distinct"` creates the entry with the
        # near-dupe guard NOT run (re-running it would re-ask the question they
        # just answered, forever). See `UserConfirmedEngagement`.
        waiver = _engagement_waiver(op, confirmed)
        if waiver is not None:
            _decision, _target_id = waiver
            if _decision == "merge" and _target_id:
                target = next(
                    (e for e in profile.projects if getattr(e, "id", None) == _target_id),
                    None,
                )
            # `"distinct"`, or a `"merge"` whose target has since been edited
            # away: fall through to the create branch below with the guard
            # skipped. Creating is the safe direction — the alternative is
            # losing the candidate's answer a second time.
            verdict = DupeVerdict()
        else:
            verdict = classify_engagement_dupe(
                org=op.name, role=op.role, start_date=op.start_date,
                existing=profile.projects, org_getter=lambda p: p.name,
            )
        if verdict.match is not None:
            target = verdict.match
        elif verdict.ambiguous:
            related = listed_labels("projects", verdict.ambiguous)
            pending.append(entity_dupe_confirmation(
                section="projects",
                incoming_label=f"{op.role} at {op.name}" if op.role else op.name,
                existing_labels=related,
                context={"section": "projects",
                         "incoming": op.model_dump(exclude={"op"}), "existing": related,
                         "existing_ids": [getattr(pr, "id", None) for pr in verdict.ambiguous]},
            ))
            return

    if target is None:
        entry = ProjectEntry(
            name=op.name or "",
            role=op.role or "",
            start_date=op.start_date,
            end_date=op.end_date,
            url=op.url,
            description=op.description,
            associated_experience=parent_id,
        )
        profile.projects.append(entry)
        ref_map[op.ref] = entry
        changes.append(_added("projects", "name", entry.name, entity=entry))
        return

    ref_map[op.ref] = target
    # Adversarial finding (2026-09-09, WP-adv-vault) — the work_experience
    # applier receipts a candidate-confirmed merge's declined field
    # (`_record_merge_divergence`, founder ruling V-5) but this one and
    # `_apply_upsert_volunteer` did not: the exact #177 asymmetry V-5's own
    # commit message warns against ("the three appliers were already three
    # copies of one near-dupe block, and a resolution turn landing on one of
    # them would have been the asymmetry again"), reproduced here for a
    # divergent `start_date` — silently dropped, no conflict, no receipt.
    # `role` is included (unlike work's own list) because ProjectEntry carries
    # no `role_aliases` mechanism — a differing role has no OTHER receipt path.
    if _engagement_waiver(op, confirmed) == ("merge", getattr(target, "id", None)):
        _record_merge_divergence(
            op, target, "projects",
            {"role": op.role, "start_date": op.start_date, "end_date": op.end_date,
             "url": op.url, "description": op.description},
            conflicts,
        )
    _fill_empties(
        target,
        {
            "name": op.name,
            "role": op.role,
            "start_date": op.start_date,
            "end_date": op.end_date,
            "url": op.url,
            "description": op.description,
            "associated_experience": parent_id,
        },
    )
    changes.append(_merged("projects", "name", None, op.name))


def _apply_upsert_volunteer(
    op, profile, ref_map, changes, pending, conflicts=None, confirmed=None, matched=None,
):
    target = None
    if op.target is not None:
        target = next(
            (v for v in profile.volunteer_activities if v.id == op.target), None
        )
        if target is None and op.target in ref_map:
            candidate = ref_map[op.target]
            if isinstance(candidate, VolunteerActivity):
                target = candidate

    if target is None:
        # #177: near-dup guard (see _apply_upsert_work).
        # Founder ruling V-5 — the candidate ALREADY answered this one. Their
        # answer outranks the guard that asked the question: `"merge"` targets
        # the entity they named, `"distinct"` creates the entry with the
        # near-dupe guard NOT run (re-running it would re-ask the question they
        # just answered, forever). See `UserConfirmedEngagement`.
        waiver = _engagement_waiver(op, confirmed)
        if waiver is not None:
            _decision, _target_id = waiver
            if _decision == "merge" and _target_id:
                target = next(
                    (e for e in profile.volunteer_activities if getattr(e, "id", None) == _target_id),
                    None,
                )
            # `"distinct"`, or a `"merge"` whose target has since been edited
            # away: fall through to the create branch below with the guard
            # skipped. Creating is the safe direction — the alternative is
            # losing the candidate's answer a second time.
            verdict = DupeVerdict()
        else:
            alias_match = _aliases.engagement_alias_entry(
                profile.volunteer_activities, "volunteer_activities", "organization",
                op.organization, op.start_date,
            )
            verdict = (
                DupeVerdict(match=alias_match) if alias_match is not None
                else classify_engagement_dupe(
                    org=op.organization, role=op.role, start_date=op.start_date,
                    existing=profile.volunteer_activities, org_getter=lambda v: v.organization,
                )
            )
            if alias_match is not None and matched is not None:
                matched.append(_match_receipt(
                    "volunteer_activities", alias_match,
                    " / ".join(p for p in (op.organization, op.role) if p), "alias",
                ))
        if verdict.match is not None:
            target = verdict.match
        elif verdict.ambiguous:
            related = listed_labels("volunteer_activities", verdict.ambiguous)
            pending.append(entity_dupe_confirmation(
                section="volunteer_activities",
                incoming_label=f"{op.role} at {op.organization}",
                existing_labels=related,
                context={"section": "volunteer_activities",
                         "incoming": op.model_dump(exclude={"op"}), "existing": related,
                         "existing_ids": [getattr(v, "id", None) for v in verdict.ambiguous]},
            ))
            return

    if target is None:
        entry = VolunteerActivity(
            organization=op.organization or "",
            role=op.role or "",
            cause=op.cause,
            start_date=op.start_date,
            end_date=op.end_date,
            description=op.description,
        )
        profile.volunteer_activities.append(entry)
        ref_map[op.ref] = entry
        changes.append(
            _added("volunteer_activities", "organization", entry.organization, entity=entry)
        )
        return

    ref_map[op.ref] = target
    # Writer (b) for `organization_aliases`: import bridge only (finding 6),
    # see `_apply_upsert_work`.
    # VolunteerActivity has no role_aliases — a differing role can only fill an
    # empty role; it is never folded into an alias list (ADR-013 Rule 1 is
    # WorkEntry-specific).
    #
    # Adversarial finding (2026-09-09, WP-adv-vault) — same asymmetry as
    # `_apply_upsert_project`: a candidate-confirmed merge's declined field was
    # silently dropped here with no conflict receipt, unlike the
    # work_experience applier (`_record_merge_divergence`, founder ruling
    # V-5). `role` is included because it has no other receipt path either.
    if _engagement_waiver(op, confirmed) == ("merge", getattr(target, "id", None)):
        _record_merge_divergence(
            op, target, "volunteer_activities",
            {"role": op.role, "cause": op.cause, "start_date": op.start_date,
             "end_date": op.end_date, "description": op.description},
            conflicts,
        )
    _fill_empties(
        target,
        {
            "organization": op.organization,
            "role": op.role,
            "cause": op.cause,
            "start_date": op.start_date,
            "end_date": op.end_date,
            "description": op.description,
        },
    )


#: 783:L7/L60 (ADR-063 amended 2026-10-20) — the label budget of a
#: ``target_unresolved`` receipt; the same bound ``no_write`` uses.
_UNRESOLVED_LABEL_CHARS = 120


def _target_unresolved(op_type: str, text: str) -> ImportNotApplied:
    """The ``target_unresolved`` receipt: an op named a handle no entity
    carries, so its content was written nowhere (ADR-063 amended 2026-10-20).
    ``section`` is unknown by construction; ``label`` names the op and the
    first incoming text so the loss is diagnosable from the receipt alone."""
    label = truncate_at_word(f"{op_type}: {text}", _UNRESOLVED_LABEL_CHARS)
    return ImportNotApplied(section=None, label=label, reason="target_unresolved")


def _apply_add_bullets(op, resolve, changes, pending, not_applied=None, *, dated_aliases=None):
    entity = resolve(op.target)
    if entity is None:
        # #177 review: an AMBIGUOUS upsert in this same batch never populates
        # ref_map (see _apply_upsert_work/_project/_volunteer), so a co-batched
        # AddBullets targeting that op's local ref resolves to None here. The
        # confirmation's context carries the op's own `ref` under "incoming" —
        # if one matches, carry the bullets into the confirmation.
        # Merge (extend), never overwrite: multiple AddBullets ops in one batch
        # may target the same still-unresolved ref.
        #
        # Founder ruling V-5 (2026-09-09) built the reader this carrier was
        # waiting for: `session._apply_engagement_confirmation` rebuilds the
        # parked entity op and re-emits these bullets as an `AddBullets`
        # against the same local ref, so on the interview door they land on
        # whichever entity the candidate's answer produces
        # (`test_confirmation_carried_bullets_are_lost.py` is now the
        # regression). Parked is therefore not lost, and no receipt is written.
        for conf in pending:
            if conf.context.get("incoming", {}).get("ref") == op.target:
                carried = conf.context.setdefault("pending_bullets", {})
                for field, incoming in (
                    ("responsibilities", op.responsibilities),
                    ("achievements", op.achievements),
                    ("technologies", op.technologies),
                ):
                    if incoming:
                        carried.setdefault(field, [])
                        carried[field].extend(incoming)
                if carried:
                    logger.info(
                        "reconcile: %d bullet field(s) parked on an ambiguous "
                        "%s confirmation; the resolution turn re-emits them "
                        "(ruling V-5)",
                        len(carried), conf.context.get("section", "entity"),
                    )
                    clog.debug(
                        "reconcile: %d bullet field(s) parked on an ambiguous "
                        "%s confirmation; the resolution turn re-emits them "
                        "(ruling V-5): %r",
                        len(carried), conf.context.get("section", "entity"), carried,
                    )
                return
        # 783:L7/L60 (ADR-063 amended 2026-10-20): no entity and no carrier —
        # the bullets are written nowhere. Receipt the loss on `not_applied`
        # (a LOSS reason: `merge_status` reads `partial`, the V-6 Health thread
        # shows it) instead of a log line only.
        first = next(
            (t for t in (*op.responsibilities, *op.achievements, *op.technologies) if t),
            "",
        )
        logger.warning(
            "reconcile: add_bullets targeted an unresolvable ref with no "
            "matching confirmation — the bullets are not written; receipted "
            "as not_applied/target_unresolved"
        )
        clog.debug(
            "reconcile: add_bullets targeted an unresolvable ref %r with no "
            "matching confirmation — the bullets are not written; receipted "
            "as not_applied/target_unresolved",
            op.target,
        )
        if not_applied is not None:
            not_applied.append(_target_unresolved("add_bullets", first))
        return
    section = _section_for(entity)
    if isinstance(entity, EducationEntry):
        # ADR-111 — a degree has one list; a model that addresses it by id lands there.
        appended = _append_dedup(entity.bullets, [*op.responsibilities, *op.achievements])
        if appended:
            changes.append(_merged(section, "bullets", None, appended, entity=entity))
        if op.technologies and not_applied is not None:
            not_applied.append(_target_unresolved("add_bullets", op.technologies[0]))
        return
    # R2-4 — the bullets written for a dated role alias recorded in THIS batch
    # go first in the entry ("its bullet first") and are named on the record.
    dated = (dated_aliases or {}).get(id(entity))
    for field, incoming in (
        ("responsibilities", op.responsibilities),
        ("achievements", op.achievements),
        ("technologies", op.technologies),
    ):
        if not incoming:
            continue
        held = getattr(entity, field)
        appended = _append_dedup(held, incoming)
        if appended:
            if dated is not None and field != "technologies":
                rest = held[: len(held) - len(appended)]
                held[:] = [*appended, *rest]
                dated.bullets.extend(appended)
            changes.append(_merged(section, field, None, appended, entity=entity))


def _apply_transcribed_years(existing: Skill, op) -> None:
    """ADR-061 amended 2026-09-08 (#684) — write a TRANSCRIBED span onto a skill.

    One implementation for all four write sites of ``_apply_upsert_skill``
    (ADR-066): the two merge branches and the two append branches. A transcribed
    span WINS over a computed one; a computed one is left in place only where
    the transcription is absent. That is ADR-061 clause 5's ceiling read one
    field to the left — where the candidate speaks they win, where they are
    silent a derivation may fill the gap — and it is why this overwrites even a
    non-null ``years_experience``: the value already there was written by
    ``skill_enrichment``'s date arithmetic, which clause 6 of the same ADR
    already refuses to let decide anything about the candidate's own claim.

    ``source`` moves with the number, never separately: a bare
    ``years_experience`` with a stale ``"computed"`` label would tell every
    downstream reader the opposite of the truth.
    """
    if op.years_experience is None:
        return
    existing.years_experience = op.years_experience
    existing.source = "transcribed"


def _new_skill_kwargs(op, evidence_ids: list[str]) -> dict[str, Any]:
    """The append branches' constructor payload — one place, so a field added to
    ``UpsertSkill`` cannot reach one append site and miss the other."""
    kwargs: dict[str, Any] = {
        "name": op.name, "experience_refs": evidence_ids, "status": op.status,
    }
    if op.category:
        kwargs["category"] = op.category
    if op.proficiency:
        kwargs["proficiency"] = op.proficiency
    if op.years_experience is not None:
        # See _apply_transcribed_years: the number and its provenance move together.
        kwargs["years_experience"] = op.years_experience
        kwargs["source"] = "transcribed"
    return kwargs


def _apply_upsert_skill(
    op, profile, resolve, changes, pending, *, user_confirmed=None, matched=None,
):
    # #172: match on the SHARED near-dupe predicate (ats_audit), not just exact
    # _norm equality — so 'Team Leadership and Mentorship' merges into an existing
    # 'Team Leadership' instead of littering the profile with morphological twins.
    #
    # #407 recon note (not fixed here — no vector pinned): the issue reported two
    # duplicate "SAP" skill rows (years_experience 9 and 15) surviving in the
    # run-12 vault for a profile built from TWO source documents (a CV + a XING
    # export, tests/files/panel_review_case/operations_marcus_de/). Read against
    # this function: an exact-name repeat ("SAP" == "SAP") always reaches
    # `len(near) == 1` below via the Jaccard disjunct in skills_near_dupe
    # (identical single-token names -> Jaccard 1.0), which merges via
    # _append_dedup rather than appending a second row — verified against two
    # independent real-provider extractions of the fixture's two source
    # documents (CV text and XING text), both of which returned the skill name
    # "SAP" (exact, same category) for this profile. `ops.py` defines exactly
    # one op type for skills ("upsert_skill"), always routed through this
    # function — there is no second write path that could bypass the guard.
    # The one available ground-truth snapshot (backend/logs/llm/2026-07-31.jsonl,
    # the gap-analysis prompt embedding the full candidate profile, ts
    # 18:05:42Z) shows exactly ONE "SAP" row (experience_refs already unioning
    # both employers — that IS #407 item 2, the extraction-time misattribution,
    # already fixed via the prompt) — not two. The dev-stack Postgres
    # (master_profiles) had 0 rows at investigation time, so the actual run-12
    # persisted vault could not be inspected directly. The duplicate-row vector
    # itself (as opposed to item 2's misattribution) is UNPINNED: reproducing it
    # needs either the real run-12 profile_json or a live end-to-end two-
    # document import observed through the actual reconcile op stream — do not
    # guess-fix this function on the strength of the code read alone.
    from applire.services.ats_audit import (
        skill_tokens,
        skills_near_dupe,
        skills_single_token_containment,
    )

    evidence_ids: list[str] = []
    for handle in op.evidence:
        ent = resolve(handle)
        if ent is not None:
            ent_id = getattr(ent, "id", None)
            if ent_id:
                evidence_ids.append(ent_id)
        # else: leave unresolved handles out (defensive)

    # RULING V-6 = A (ADR-046 amended 2026-10-08) — the model bound this op to
    # an existing skill by id. Merge into it (the merge branch below) and
    # receipt the pair; the alias is the import bridge's to record (writer b,
    # document text only). A missing/unknown target falls through to today's
    # path, and so does a target when ANOTHER skill already carries the
    # incoming name exactly (a fact: "Java" never folds into JavaScript while
    # "Java" is its own entry).
    targeted = _targeted_skill(op, profile) if user_confirmed is None else None
    # FS-5 (ADR-046 amended 2026-10-24) — the receipt of THIS op's binding, so
    # the refs the merge below adds to the target are recorded on it and
    # "Nicht dasselbe" can take them back.
    binding_receipt: MatchReceipt | None = None
    if targeted is not None:
        if matched is not None and not _same_words(op.name, targeted.name):
            binding_receipt = _match_receipt("skills", targeted, op.name)
            matched.append(binding_receipt)
        near = [targeted]
    else:
        near = [s for s in profile.skills if skills_near_dupe(s.name, op.name)]
    # ADR-046 amended 2026-10-07 (#709) — a RECORDED other name of exactly one
    # skill is that skill (an exact name compare, never fuzzy). Only when the
    # near-dupe instrument found nothing: an alias never overrides a question
    # the instrument would raise about several atoms.
    if not near and user_confirmed is None:
        alias_skill = _aliases.unique_entry_by_names(profile.skills, "skills", {"name": op.name})
        if alias_skill is not None:
            near = [alias_skill]
            if matched is not None:
                binding_receipt = _match_receipt("skills", alias_skill, op.name, "alias")
                matched.append(binding_receipt)

    # #187 — the user has RESOLVED a deferred dedupe confirmation for this skill.
    # Apply their choice directly and never re-emit the confirmation: the guards
    # below are stateless, so re-running them would surface the identical question
    # again and loop forever. ``"merge"`` folds the incoming into the matched
    # existing skill; ``"distinct"`` appends it as its own separate skill.
    if user_confirmed in ("merge", "distinct"):
        merge_targets = near or [
            s for s in profile.skills
            if skills_single_token_containment(s.name, op.name)
        ]
        if user_confirmed == "merge" and merge_targets:
            existing = merge_targets[0]
            _append_dedup(existing.experience_refs, evidence_ids)
            if op.proficiency:
                # ADR-061 clause 5 — ceiling, not floor (see _merge_declared_proficiency).
                existing.proficiency = _merge_declared_proficiency(
                    existing.proficiency, op.proficiency.lower()
                )
            # ADR-061 amended 2026-09-08 (#684) — a transcribed span wins.
            _apply_transcribed_years(existing, op)
            # ADR-061 clause 3 + the 2026-08-08 amendment (#485) — promote-only,
            # and never OUT of `denied`. See _promote_to_confirmed.
            _promote_to_confirmed(existing, op.status)
            # Keep the more-specific/longer name only when the incoming strictly
            # contains the existing tokens (mirrors the near==1 auto-merge below).
            if skill_tokens(op.name) > skill_tokens(existing.name):
                existing.name = op.name
            changes.append(_merged("skills", "name", None, existing.name))
            return
        # "distinct", or "merge" with nothing to merge into: append a new skill.
        profile.skills.append(Skill(**_new_skill_kwargs(op, evidence_ids)))
        changes.append(_added("skills", "name", op.name))
        return

    # An incoming skill that near-dupes MULTIPLE existing skills spans more than one
    # distinct atom. Silently merging would collapse distinct skills or swallow an
    # atom that also exists separately — defer to the user via the confirmations
    # channel (E037 PQ #4) instead of guessing.
    if len(near) >= 2:
        names = [s.name for s in near]
        joined = ", ".join(names)
        pending.append(
            skill_overlap_confirmation(
                incoming_skill=op.name,
                overlapping=names,
                context={"incoming_skill": op.name, "overlapping_skills": names},
            )
        )
        return

    # No auto-merge match. Before appending, check for BARE single-token containment
    # with any existing skill ('React' vs 'React Native', 'Docker' vs 'Docker &
    # Kubernetes'). These are NOT auto-merged (strict predicate, #172) — silently
    # merging swallowed a genuine skill or renamed an atom into a compound. Ask the
    # user instead; carry enough context that answering later loses nothing.
    if not near:
        containment = [
            s for s in profile.skills
            if skills_single_token_containment(s.name, op.name)
        ]
        if containment:
            related = [s.name for s in containment]
            joined = ", ".join(related)
            pending.append(
                skill_containment_confirmation(
                    incoming_skill=op.name,
                    related=related,
                    context={
                        "incoming_skill": op.name,
                        "related_skills": related,
                        "category": op.category,
                        "proficiency": op.proficiency,
                        "evidence_refs": evidence_ids,
                    },
                )
            )
            return

    if len(near) == 1:
        existing = near[0]
        refs_added = _append_dedup(existing.experience_refs, evidence_ids)
        if binding_receipt is not None and binding_receipt.entity_id == getattr(existing, "id", None):
            binding_receipt.refs_added = list(refs_added)
        if op.proficiency:
            # ADR-061 clause 5 — ceiling, not floor (see _merge_declared_proficiency).
            existing.proficiency = _merge_declared_proficiency(
                existing.proficiency, op.proficiency.lower()
            )
        # ADR-061 amended 2026-09-08 (#684) — a transcribed span wins.
        _apply_transcribed_years(existing, op)
        # ADR-061 clause 3 + the 2026-08-08 amendment: promote-only, and never
        # out of `denied` (see _promote_to_confirmed for the full rationale).
        _promote_to_confirmed(existing, op.status)
        # Keep the more-specific/longer name ONLY when the incoming strictly
        # contains the existing tokens; otherwise the existing name stays.
        # (Never on an alias hit: the incoming IS one of the entry's names.)
        if (
            targeted is None
            and skill_tokens(op.name) > skill_tokens(existing.name)
            and not _aliases.alias_hit(existing, "name", "skills", op.name)
        ):
            existing.name = op.name
        changes.append(_merged("skills", "name", None, existing.name))
        return

    profile.skills.append(Skill(**_new_skill_kwargs(op, evidence_ids)))
    changes.append(_added("skills", "name", op.name))


def _targeted_skill(op, profile):
    """The existing skill ``op.target`` names, or ``None`` (V-6). ``None`` also
    when another skill already carries ``op.name`` as its own name or a recorded
    alias — the target never overrides that fact."""
    if not getattr(op, "target", None):
        return None
    target = next((s for s in profile.skills if getattr(s, "id", None) == op.target), None)
    if target is None:
        return None
    if any(
        s is not target and _norm(op.name) in _aliases.names_of(s, "name", "skills")
        for s in profile.skills
    ):
        return None
    # #801 (ADR-046 amended 2026-10-22) — nor a target the op's own `existing`
    # does not name, nor one across technical/soft (facts; binding_guard).
    from applire.services.profile.reconcile.binding_guard import skill_binding_refusal

    if skill_binding_refusal(op.name, op.category, getattr(op, "existing", None), target):
        return None
    return target


def _apply_demote_skill(op, profile, demotions):
    """ADR-063 clause 8(e) / ADR-061 amended 2026-08-08 (#485) — mark the
    retracted skill ``denied``. Mark, DON'T delete: the entry keeps its name,
    category, proficiency and ``experience_refs``; only ``status`` moves, and
    the move is receipted like every other write (ADR-059 clause 1 — negative
    testimony is receipted exactly like positive).

    Matching is EXACT on the normalised name, never the near-dupe predicate the
    upsert path uses: ``op.name`` is copied verbatim off the persisted entry by
    the emitter, so there is nothing to fuzzy-match, and a demotion that
    widened by similarity would assert testimony the candidate never gave
    (the ADR-059 assert/refuse split, #486).

    Idempotent: an entry already ``denied`` is left alone and produces no
    receipt, so a re-retraction does not litter the enrichment history.
    """
    target = _norm(op.name)
    for skill in profile.skills:
        if _norm(skill.name) != target:
            continue
        if skill.status == "denied":
            return
        old = skill.status
        skill.status = "denied"
        demotions.append(
            FieldChange(
                section="skills",
                field="status",
                action="updated",
                old_value=old,
                new_value="denied",
                rationale=(
                    f"Retracted: {skill.name} marked denied — the candidate "
                    f"stated they have no experience with "
                    f"'{op.declared_denial or skill.name}' (their own "
                    "testimony). The entry and its history are kept."
                ),
            )
        )
        return


def _confirmed_verdict(op, confirmed, entries) -> DupeVerdict | None:
    """The person's answer in place of the near-dupe guard, for the entry sections
    without a ``ref``: the entry they named, or no match at all ("different", or an
    entry deleted since: its facts are kept as a new one). ``None``: not answered."""
    waiver = _engagement_waiver(op, confirmed)
    if waiver is None:
        return None
    decision, target_id = waiver
    if decision != "merge":
        return DupeVerdict()
    return DupeVerdict(match=next((e for e in entries if e.id == target_id), None))


def _apply_upsert_certification(op, profile, changes, pending, source="", conflicts=None, confirmed=None):
    answered = _confirmed_verdict(op, confirmed, profile.certifications)
    verdict = answered or classify_certification_dupe(
        name=op.name,
        issuing_organization=op.issuing_organization,
        credential_id=op.credential_id,
        existing=profile.certifications,
        name_getter=lambda c: c.name,
        org_getter=lambda c: c.issuing_organization,
        credential_id_getter=lambda c: c.credential_id,
    )
    if verdict.match is None and answered is None:
        # ADR-110 cl. 6 — the person recorded this wording for one certificate.
        verdict = DupeVerdict(
            match=_names.unique_recorded_entry(profile.certifications, "name", op.name),
            ambiguous=verdict.ambiguous,
        )
    if verdict.match is not None:
        # #177 review: coerce raw op strings onto date-typed fields BEFORE the
        # fill-only setattr — setattr bypasses Pydantic validation, so an
        # unparseable string would otherwise survive until _ensure_loadable's
        # round-trip silently drops it to None.
        fields = {
            "issuing_organization": op.issuing_organization,
            "date_obtained": normalise_partial_date(op.date_obtained),
            "expiry_date": normalise_partial_date(op.expiry_date),
            "credential_id": op.credential_id,
            "credential_url": op.credential_url,
        }
        if answered is not None:  # V-5: what differs becomes a question, never a loss
            _record_merge_divergence(op, verdict.match, "certifications", {"name": op.name, **fields}, conflicts)
        _record_filled_field_divergence(verdict.match, "certifications", fields, source, conflicts)  # SG-16
        changed = _fill_empties(verdict.match, fields)
        # ADR-061 clause 3: a merge only ever PROMOTES to confirmed, never
        # demotes an already-confirmed entry — mirrors the near-dupe skill
        # merge's own one-directional trust rule (see _promote_to_confirmed).
        if _promote_to_confirmed(verdict.match, op.status):
            changed = True
        if changed:
            changes.append(_merged("certifications", "name", None, verdict.match.name))
        return verdict.match
    if verdict.ambiguous:
        related = listed_labels("certifications", verdict.ambiguous)
        pending.append(entity_dupe_confirmation(
            section="certifications",
            incoming_label=op.name,
            existing_labels=related,
            merge_first=False,
            context={"section": "certifications", "incoming": op.model_dump(exclude={"op"}),
                     "existing": related, "existing_ids": [c.id for c in verdict.ambiguous]},
        ))
        return
    profile.certifications.append(Certification(
        name=op.name,
        issuing_organization=op.issuing_organization,
        date_obtained=op.date_obtained,
        expiry_date=op.expiry_date,
        credential_id=op.credential_id,
        credential_url=op.credential_url,
        status=op.status,  # ADR-061 clause 3
    ))
    changes.append(_added("certifications", "name", op.name))


def _language_identity(language: str, entries: list) -> tuple[Any | None, str]:
    """ADR-046 amended 2026-10-07 (#709) — the ONE existing language that is
    ``language`` by a FACT: a recorded alias of it, or the whole-string DE/EN
    name table (``services/profile/language_names``). Returns (entry, basis);
    ``(None, "")`` when no single entry qualifies (two candidates -> none)."""
    alias_entry = _aliases.unique_entry_by_names(entries, "languages", {"language": language})
    if alias_entry is not None:
        return alias_entry, "alias"
    canon = canonical_language(language)
    if canon is None:
        return None, ""
    hits = [
        e for e in entries
        if canonical_language(e.language) == canon
        or any(canonical_language(a) == canon for a in (getattr(e, "aliases", None) or []))
    ]
    if len(hits) == 1:
        return hits[0], "name_table"
    return None, ""


def _apply_upsert_language(op, profile, changes, pending, matched=None, source="", conflicts=None):
    # Languages are a closed domain — 'German' ⊂ 'German (Native)' IS the same
    # language, so containment auto-merges instead of asking (#177).
    verdict = classify_dupe(
        {"language": op.language}, profile.languages,
        {"language": lambda l: l.language}, containment_is_same=True,
    )
    if verdict.match is None and not verdict.ambiguous:  # never over a question (MD2-15)
        entry, basis = _language_identity(op.language, profile.languages)
        if entry is not None:
            verdict = DupeVerdict(match=entry)
            if matched is not None and _norm(entry.language) != _norm(op.language):
                matched.append(_match_receipt("languages", entry, op.language, basis))
    if verdict.match is not None:
        _record_filled_field_divergence(verdict.match, "languages", {"level": op.level}, source, conflicts)  # SG-16
        changed = _fill_empties(verdict.match, {"level": op.level})
        # ADR-061 clause 3: promote-only, same rule as certifications.
        if _promote_to_confirmed(verdict.match, op.status):
            changed = True
        if changed:
            changes.append(_merged("languages", "language", None, verdict.match.language))
        return verdict.match
    profile.languages.append(Language(language=op.language, level=op.level, status=op.status))
    changes.append(_added("languages", "language", op.language))


def _apply_upsert_education(
    op, profile, changes, pending, matched=None, source="", conflicts=None, confirmed=None
):
    # #618 (education half) — was plain classify_dupe on (institution, degree)
    # alone: no institution-alias fold, no date-range signal. A two-source
    # import naming the SAME qualification via a long-legal-form institution
    # name + EN-ish degree phrase on one side, and a short colloquial
    # institution name + the DE qualification name on the other (plus a
    # coarser date precision), produced two rows instead of one. See
    # classify_education_dupe's own docstring for the anchor/escalation
    # policy — an AMBIGUOUS verdict below still routes to the SAME
    # RequestConfirmation this function already raised for classify_dupe's
    # own ambiguous band; nothing downstream of the verdict changed.
    answered = _confirmed_verdict(op, confirmed, profile.education)
    verdict = answered or classify_education_dupe(
        institution=op.institution,
        degree=op.degree,
        start_date=op.start_date,
        end_date=op.end_date,
        existing=profile.education,
        institution_getter=lambda e: e.institution,
        degree_getter=lambda e: e.degree,
        start_date_getter=lambda e: e.start_date,
        end_date_getter=lambda e: e.end_date,
    )
    if verdict.match is None and answered is None:
        named = recorded_education_entry(profile.education, op)
        if named is not None:
            verdict = DupeVerdict(match=named)
    if verdict.match is None and not verdict.ambiguous and answered is None:
        # ADR-046 amended 2026-10-07 (#716) — both names are recorded names of
        # exactly ONE entry (its own value or an alias, at least one an alias).
        # Ruling adv-vault-1 = B (MD2-15): never over the guard's question,
        # never on an empty key, and only with the same stated years.
        alias_entry = _aliases.unique_entry_by_names(
            [e for e in profile.education if _aliases.dates_allow("education", op, e)],
            "education",
            {"institution": op.institution, "degree": op.degree},
        )
        if alias_entry is not None:
            verdict = DupeVerdict(match=alias_entry)
            if matched is not None:
                matched.append(_match_receipt(
                    "education", alias_entry, f"{op.institution} / {op.degree}", "alias",
                ))
    if verdict.match is not None:
        if answered is not None:  # V-5: what differs becomes a question, never a loss
            _record_merge_divergence(op, verdict.match, "education", {
                "institution": op.institution, "degree": op.degree, "field": op.field, "grade": op.grade,
                "start_date": op.start_date, "end_date": op.end_date, "thesis_title": op.thesis_title,
            }, conflicts)
        _merge_education_facts(op, verdict.match, source, conflicts, changes)
        return verdict.match
    if len(verdict.ambiguous) == 1 and conflicts is not None and _is_degree_question(op, verdict.ambiguous[0]):
        _park_degree_dispute(op, verdict.ambiguous[0], source, conflicts)
        return
    if verdict.ambiguous:
        existing = listed_labels("education", verdict.ambiguous)
        pending.append(entity_dupe_confirmation(
            section="education",
            incoming_label=f"{op.degree} — {op.institution}",
            existing_labels=existing,
            context={"section": "education", "incoming": op.model_dump(exclude={"op"}),
                     "existing": existing, "existing_ids": [e.id for e in verdict.ambiguous]},
        ))
        return
    profile.education.append(EducationEntry(
        institution=op.institution,
        degree=op.degree,
        field=op.field or "",
        start_date=op.start_date,
        end_date=op.end_date,
        grade=op.grade,
        thesis_title=op.thesis_title,
        relevant_coursework=list(op.relevant_coursework),
        bullets=list(op.bullets),
    ))
    changes.append(_added("education", "institution", op.institution))


def _answered_degree(entry: Any, degree: Any) -> bool:
    """The person said this wording names this degree: under a language, or (ruling
    T-2) as a third wording beside the recorded two."""
    return _names.is_recorded_name(entry, "degree", degree) or (
        bool(_names.recorded(entry, "degree")) and _aliases.alias_hit(entry, "degree", "education", degree)
    )


def recorded_education_entry(entries: list, incoming: Any) -> Any | None:
    """ADR-110 cl. 6 — the ONE entry at the same institution whose recorded wordings
    hold ``incoming``'s degree, unless both state dates that exclude each other. One
    function for the applier and the import witness (ADR-066)."""
    hits = [
        e for e in entries
        if _answered_degree(e, getattr(incoming, "degree", None))
        and (
            education_institution_is_same(getattr(incoming, "institution", None), e.institution)
            or _norm(getattr(incoming, "institution", None)) in _aliases.names_of(e, "institution", "education")
        )
        and not education_dates_exclude(incoming, e)
    ]
    return hits[0] if len(hits) == 1 else None


def _merge_education_facts(op, entry, source, conflicts, changes) -> None:
    """A second statement of one degree: empty fields filled, list items appended,
    a differing filled field parked (SG-16)."""
    fields = {
        "field": op.field,
        "start_date": op.start_date,
        "end_date": op.end_date,
        "grade": op.grade,
        "thesis_title": op.thesis_title,
    }
    _record_filled_field_divergence(entry, "education", fields, source, conflicts)
    if _fill_empties(entry, fields):
        changes.append(_merged("education", "institution", None, entry.institution))
    for name in ("bullets", "relevant_coursework"):
        appended = _append_dedup(getattr(entry, name), getattr(op, name))
        if appended:
            changes.append(_merged("education", name, None, appended, entity=entry))


def _is_degree_question(op, entry) -> bool:
    """One stored degree at the same institution, under another degree text: the
    question is which wording is right, not whether an entry exists twice."""
    return (
        bool(_norm(op.degree)) and bool(_norm(entry.degree)) and _norm(op.degree) != _norm(entry.degree)
        and education_institution_is_same(op.institution, entry.institution)
    )


def _park_degree_dispute(op, entry, source, conflicts) -> None:
    if any(
        c.section == "education" and c.field == "degree" and c.entity_id == entry.id
        and _norm(c.incoming_value) == _norm(op.degree)
        for c in conflicts
    ):
        return
    conflicts.append(Conflict(
        section="education", field="degree", entity_id=entry.id,
        existing_value=entry.degree, incoming_value=op.degree, source=source,
        incoming_entry=op.model_dump(exclude={"op"}, exclude_none=True),
    ))


def _apply_upsert_publication(op, profile, changes, pending, source="", conflicts=None, confirmed=None):
    # #177: publications had NO reconciler op at all — they rode the import slice
    # group but were silently un-mergeable. Same three-band policy as education.
    answered = _confirmed_verdict(op, confirmed, profile.publications)
    verdict = answered or classify_dupe(
        {"title": op.title}, profile.publications, {"title": lambda p: p.title}
    )
    if verdict.match is not None:
        fields = {
            "venue": op.venue, "published_date": normalise_partial_date(op.published_date),
            "doi": op.doi, "url": op.url, "patent_number": op.patent_number,
        }
        if answered is not None:  # V-5: what differs becomes a question, never a loss
            _record_merge_divergence(op, verdict.match, "publications", {"title": op.title, **fields}, conflicts)
        _record_filled_field_divergence(verdict.match, "publications", fields, source, conflicts)  # SG-16
        changed = _fill_empties(verdict.match, fields)
        if answered is not None and _append_dedup(verdict.match.co_authors, op.co_authors):
            changed = True
        if changed:
            changes.append(_merged("publications", "title", None, verdict.match.title))
        return verdict.match
    if verdict.ambiguous:
        related = listed_labels("publications", verdict.ambiguous)
        pending.append(entity_dupe_confirmation(
            section="publications",
            incoming_label=op.title,
            existing_labels=related,
            context={"section": "publications", "incoming": op.model_dump(exclude={"op"}),
                     "existing": related, "existing_ids": [p.id for p in verdict.ambiguous]},
        ))
        return
    profile.publications.append(Publication(
        title=op.title, type=op.type, venue=op.venue,
        published_date=op.published_date, doi=op.doi, url=op.url,
        patent_number=op.patent_number, co_authors=op.co_authors,
    ))
    changes.append(_added("publications", "title", op.title))


def _apply_upsert_story(op, profile, resolve, source, changes):
    # ADR-055. Identity = normalized-title EQUALITY only; a near-dupe title
    # APPENDS instead of asking — deliberately no RequestConfirmation here:
    # both confirmation-resolution channels are skill-shaped (import
    # resolve_confirmation records-only, the interview path gates on
    # incoming_skill), so a story parked behind a question would be silently
    # dropped. A visible duplicate is recoverable; vanished testimony is not.
    evidence_ids: list[str] = []
    for handle in op.evidence:
        ent = resolve(handle)
        if ent is not None:
            ent_id = getattr(ent, "id", None)
            if ent_id and ent_id not in evidence_ids:
                evidence_ids.append(ent_id)
        # else: leave unresolved handles out (defensive, UpsertSkill parity)
    match = next(
        (s for s in profile.signature_stories if _norm(s.title) == _norm(op.title)),
        None,
    )
    if match is not None:
        filled = _fill_empties(match, {"benchmark": op.benchmark})
        if evidence_ids:
            before_refs = list(match.experience_refs)
            for ref in evidence_ids:
                if ref not in match.experience_refs:
                    match.experience_refs.append(ref)
            filled = filled or match.experience_refs != before_refs
        if filled:
            # Full story prose in new_value: the Oracle attaches ADR-046
            # receipts by blob containment over FieldChange.new_value — a
            # title-only record would leave story units receipt-less.
            changes.append(_merged(
                "signature_stories", match.title, None, match.model_dump(mode="json"),
            ))
        return match
    story = SignatureStory(
        title=op.title, challenge=op.challenge, mechanism=op.mechanism,
        outcome=op.outcome, benchmark=op.benchmark,
        experience_refs=evidence_ids, source=source,
    )
    profile.signature_stories.append(story)
    changes.append(_added(
        "signature_stories", story.title, story.model_dump(mode="json"),
    ))


def _match_receipt(section: str, entity: Any, incoming: str, basis: str = "model") -> MatchReceipt:
    """One `MatchReceipt` naming the existing entry by its own natural-key label
    ("English -> Englisch", "TU Munich / M.Sc. -> TU München / M.Sc.")."""
    fields = _ENTRY_NATURAL_KEYS.get(section, ())
    parts = [str(getattr(entity, f, "") or "").strip() for f in fields]
    existing = " / ".join(p for p in parts if p) or str(getattr(entity, "id", ""))
    return MatchReceipt(
        section=section,
        entity_id=str(getattr(entity, "id", "")),
        incoming=incoming,
        existing=existing,
        basis=basis,
    )


def _apply_match_existing(op, resolve, matched, skills=(), not_applied=None):
    """#707 (ADR-046 amended 2026-09-16, clause 3) — record the model's binding
    of an incoming entry to an existing entity; write nothing.

    ``resolve`` is ``resolve_any`` (every id-bearing section, #633). A target that
    resolves to nothing records nothing: an op that binds to nothing rescues
    nothing, and the import witness keeps the incoming entry on its list. The
    receipt names the existing entry by its own natural-key label
    (``_ENTRY_NATURAL_KEYS``), so the history line reads
    "English → Englisch" / "TU Munich / M.Sc. → TU München / M.Sc.".
    """
    entity = resolve(op.target)
    if entity is None:
        logger.warning(
            "reconcile: match_existing target resolves to no entity — "
            "binding recorded nowhere (#707)"
        )
        clog.debug(
            "reconcile: match_existing target %r resolves to no entity — "
            "binding for %r recorded nowhere (#707)", op.target, op.incoming,
        )
        if not_applied is not None:
            not_applied.append(_target_unresolved("match_existing", op.incoming))
        return
    section = _section_for(entity)
    if section == "skills":
        # #801 (ADR-046 amended 2026-10-22) — the op names the entry it means;
        # an id that names another skill is a slip, not a binding (checks (a)
        # and (c); the op carries no category). The import door has already rewritten
        # such an op (binding_guard.refuse_false_skill_bindings).
        from applire.services.profile.reconcile.binding_guard import skill_binding_refusal

        reason = skill_binding_refusal(op.incoming, None, getattr(op, "existing", None), entity, skills)
        if reason is not None:
            logger.warning(
                "reconcile: match_existing binding refused (%s); no receipt (#801)",
                reason,
            )
            clog.debug(
                "reconcile: match_existing %r -> %r refused (%s); no receipt (#801)",
                op.incoming, getattr(entity, "name", None), reason,
            )
            if not_applied is not None:
                not_applied.append(_op_receipt.receipt(section, "", op.incoming, "op_rejected"))
            return
    receipt = _match_receipt(section, entity, op.incoming)
    receipt.entity_id = str(op.target)
    if _same_words(receipt.incoming, receipt.existing):
        # E2E-3 (b), 2026-10-08 — the model also matches word-for-word
        # restatements (Django -> Django). That is no rename: no receipt, so
        # the import summary never claims one and never offers an undo that
        # would add a second copy. The witness still carries the entry
        # through the op itself (arm (c), sub-clause 3).
        return
    matched.append(receipt)


def _same_words(a: str, b: str) -> bool:
    """Equal after the committer's ``_norm`` with internal whitespace collapsed."""
    return " ".join(_norm(a).split()) == " ".join(_norm(b).split())


_SECTION_MODEL: dict[str, type] = {
    "skills": Skill,
    "languages": Language,
    "certifications": Certification,
    "education": EducationEntry,
    "publications": Publication,
    "signature_stories": SignatureStory,
    "work_experience": WorkEntry,
    "projects": ProjectEntry,
    "volunteer_activities": VolunteerActivity,
}


class MatchNotSeparableError(ValueError):
    """`SeparateMatch` named no receipt it may undo (#717). ``code`` is the
    door's machine-readable reason: ``unknown`` (no such pair, or the record was
    rolled back by ADR-042), ``already_undone``, ``name_table`` (a fact)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _pair_receipts(profile: MasterProfileData, entity_id: str, incoming: str) -> list[MatchReceipt]:
    """Every receipt naming this (entity, incoming name) pair, NEWEST first."""
    history = profile.metadata.enrichment_history if profile.metadata else []
    wanted = _norm(incoming)
    return [
        receipt
        for record in reversed(history)
        for receipt in reversed(record.matched)
        if receipt.entity_id == entity_id and _norm(receipt.incoming) == wanted
    ]


def _separation_entry(receipt: MatchReceipt) -> Any:
    """The entry an undo appends: the receipt's stored ``incoming_entry``, or one
    built from the name alone. A section whose entry the name alone cannot
    build (a signature story needs challenge/mechanism/outcome) is refused as
    ``unknown`` -> 409, never a ValidationError -> 500 (finding 7)."""
    model = _SECTION_MODEL.get(receipt.section)
    if model is None:
        raise MatchNotSeparableError("unknown")
    payload = dict(receipt.incoming_entry or _minimal_entry(receipt.section, receipt.incoming))
    payload.pop("id", None)
    try:
        return model.model_validate(payload)
    except ValueError as exc:  # pydantic's ValidationError is a ValueError
        raise MatchNotSeparableError("unknown") from exc


def find_separable_receipt(profile: MasterProfileData, entity_id: str, incoming: str) -> MatchReceipt:
    """The NEWEST receipt for this pair, when `SeparateMatch` may undo it, or
    raise :class:`MatchNotSeparableError`. Shared by the service's pre-check and
    the applier (one predicate, ADR-066).

    Adversarial pass 2026-10-07: only the NEWEST receipt decides — an undone
    newest receipt answers ``already_undone`` and never walks on to an older
    receipt of the same pair (finding 3: a replay appended a second entry). A
    pair the DE/EN language table names is a fact and never undoable, whatever
    basis its receipt carries (finding 5)."""
    receipts = _pair_receipts(profile, entity_id, incoming)
    if not receipts:
        raise MatchNotSeparableError("unknown")
    newest = receipts[0]
    if newest.basis == "name_table":
        raise MatchNotSeparableError("name_table")
    if newest.section == "languages":
        target = next(
            (e for e in profile.languages if getattr(e, "id", None) == entity_id), None
        )
        if target is not None and same_language(incoming, target.language):
            raise MatchNotSeparableError("name_table")
    if newest.undone_at is not None:
        raise MatchNotSeparableError("already_undone")
    _separation_entry(newest)
    return newest


def _minimal_entry(section: str, incoming: str) -> dict[str, Any]:
    """An entry built from the receipt's `incoming` name alone — for a receipt
    with no `incoming_entry` (persisted before 2026-10-07, or written by a turn
    door). Two-key sections split on the ONE " / " the op format prescribes;
    anything else puts the whole name on the first key field."""
    fields = _ENTRY_NATURAL_KEYS.get(section, ())
    parts = incoming.split(" / ")
    if len(fields) == 2 and len(parts) == 2:
        return {fields[0]: parts[0].strip(), fields[1]: parts[1].strip()}
    entry: dict[str, Any] = {fields[0]: incoming.strip()} if fields else {}
    if section == "education":
        entry.setdefault("degree", "")
    return entry


def _apply_separate_match(op, profile: MasterProfileData, changes: list[FieldChange]) -> None:
    """#717 / ADR-063 amended 2026-10-07 cl. 4 — see :class:`SeparateMatch`.

    Adversarial pass 2026-10-07 (findings 3/4): the alternate names come off
    BY VALUE — every alias of the target that the incoming entry names (its
    ``incoming`` string, any natural-key value of a stored ``incoming_entry``,
    any ``aliases_added`` of any receipt of the pair), so an undo on a match
    made THROUGH an alias takes that alias back too; every receipt of the pair
    is stamped ``undone_at`` in this one commit; and the entry is appended only
    when no entry with exactly its natural key is already there."""
    from datetime import datetime, timezone

    receipt = find_separable_receipt(profile, op.entity_id, op.incoming)
    pair = [r for r in _pair_receipts(profile, op.entity_id, op.incoming) if r.undone_at is None]
    section = receipt.section
    entries = getattr(profile, section, None)
    if entries is None:
        raise MatchNotSeparableError("unknown")
    entry = _separation_entry(receipt)
    keys = _ENTRY_NATURAL_KEYS.get(section, ())
    target = next((e for e in entries if getattr(e, "id", None) == receipt.entity_id), None)
    # (ii) take back every name the incoming entry put on the target
    if target is not None:
        names: set[str] = {_norm(op.incoming)}
        for r in pair:
            names |= {_norm(v) for v in r.aliases_added.values()}
            if r.incoming_entry:
                names |= {_norm(r.incoming_entry.get(f) or "") for f in keys}
        names |= {_norm(getattr(entry, f, "") or "") for f in keys}
        names.discard("")
        for alias_field in _aliases.ALIAS_FIELDS.get(section, {}).values():
            current = list(getattr(target, alias_field, None) or [])
            kept = [a for a in current if _norm(a) not in names]
            for value in (a for a in current if _norm(a) in names):
                changes.append(FieldChange(
                    section=section, field=alias_field, action="removed",
                    old_value=value, new_value=None,
                    rationale=f"Removed {value!r} as another name: the candidate said it is not the same entry.",
                    rationale_key="match_separated",
                ))
            if len(kept) != len(current):
                setattr(target, alias_field, kept)
    # (iii) the incoming entry, as its own entry — no identity instrument runs,
    # but never a second copy of an entry that is already there (finding 4)
    own_key = tuple(_norm(getattr(entry, f, "") or "") for f in keys)
    already_there = any(
        tuple(_norm(getattr(e, f, "") or "") for f in keys) == own_key for e in entries
    )
    label = " / ".join(
        str(getattr(entry, f, "") or "").strip()
        for f in keys
        if str(getattr(entry, f, "") or "").strip()
    ) or receipt.incoming
    # FS-5 (ADR-046 amended 2026-10-24) — the evidence THIS binding merged into
    # the target goes back with the name: off the target (unless another open
    # binding of it also added the ref), onto the separated entry.
    refs_back: list[str] = []
    for r in pair:
        refs_back.extend(x for x in r.refs_added if x not in refs_back)
    if target is not None and refs_back and hasattr(target, "experience_refs"):
        still_claimed = {
            x
            for rec in (profile.metadata.enrichment_history if profile.metadata else [])
            for other in rec.matched
            if other.entity_id == receipt.entity_id and other.undone_at is None
            and all(other is not mine for mine in pair)
            for x in other.refs_added
        }
        taken = [x for x in refs_back if x in target.experience_refs and x not in still_claimed]
        if taken:
            target.experience_refs = [x for x in target.experience_refs if x not in taken]
            changes.append(FieldChange(
                section=section, field="experience_refs", action="removed",
                old_value=list(taken), new_value=None, entity_id=receipt.entity_id,
                rationale="Removed the evidence the false match had added: the candidate said it is not the same entry.",
                rationale_key="match_separated",
            ))
        # onto the separated entry — or onto the entry of that exact name when
        # one is already there (the undo then appends nothing).
        holder = entry
        if already_there:
            holder = next(
                (e for e in entries
                 if tuple(_norm(getattr(e, f, "") or "") for f in keys) == own_key),
                entry,
            )
        if hasattr(holder, "experience_refs"):
            _append_dedup(holder.experience_refs, refs_back)
    if not already_there:
        entries.append(entry)
        changes.append(FieldChange(
            section=section, field=(keys or ("name",))[0],
            action="added", old_value=None, new_value=label,
            rationale=f"Added {label!r} as its own entry: the candidate said it is not {receipt.existing!r}.",
            rationale_key="match_separated",
        ))
    # (iv) every receipt of the pair, so a replay answers already_undone
    now = datetime.now(timezone.utc)
    for r in pair:
        r.undone_at = now


def find_confirmable_receipts(
    profile: MasterProfileData, entity_id: str, incoming: str
) -> list[MatchReceipt]:
    """FS-6 — the receipts of this pair "Ja" may stamp: the NEWEST one decides
    (same rule as :func:`find_separable_receipt`) — it must be neither undone
    nor a language-name-table fact; then every open receipt of the pair."""
    receipts = _pair_receipts(profile, entity_id, incoming)
    if not receipts:
        raise MatchNotSeparableError("unknown")
    newest = receipts[0]
    if newest.undone_at is not None:
        raise MatchNotSeparableError("already_undone")
    if newest.basis == "name_table":
        raise MatchNotSeparableError("name_table")
    return [r for r in receipts if r.undone_at is None and r.confirmed_at is None]


def _apply_confirm_match(op, profile: MasterProfileData, changes: list[FieldChange]) -> None:
    """FS-6 (ruling V-4 = A) — see :class:`ConfirmMatch`. Bookkeeping only: one
    ``metadata`` receipt line so the history says what the candidate answered."""
    from datetime import datetime, timezone

    open_receipts = find_confirmable_receipts(profile, op.entity_id, op.incoming)
    if not open_receipts:
        return  # already confirmed — idempotent
    now = datetime.now(timezone.utc)
    for r in open_receipts:
        r.confirmed_at = now
    changes.append(FieldChange(
        section="metadata", field="matched", action="updated",
        old_value=None, new_value=f"{op.incoming} = {open_receipts[0].existing}",
        rationale=f"The candidate confirmed {op.incoming!r} is the same as {open_receipts[0].existing!r}.",
        rationale_key="match_confirmed",
    ))


#: F-11 (adv/vault) — the populated fields a person's own STATEMENT that
#: differs is never dropped silently on: it becomes the parked dispute, as
#: ``_apply_set_personal_info`` does (#602/#620, "a receipt either way").
#: Measured: after an answered 40, "Mein Team dort sind inzwischen 45
#: Mitarbeitende" came back as ``set_field team_size 45`` in 3 of 5 Luna runs,
#: and 45 was stored nowhere.
_STATEMENT_DISPUTED_SET_FIELDS = frozenset({"team_size"})


def _park_stated_dispute(entity, field, value, source, conflicts) -> None:
    """F-11 / NF-4 (adv/vault): the person's own STATEMENT of a disputed field
    that differs from the populated slot is parked as that dispute — whichever
    op carries it (``set_field``, or ``upsert_work`` on an existing entry; live
    ra t7: "Bei Weberit sind es inzwischen 45 Leute" came back as
    ``upsert_work(team_size=45)`` on an answered 38 and was dropped silently).
    A document intake, an empty slot or the same value raises nothing; one
    statement carried by two ops of the batch is one dispute."""
    if field not in _STATEMENT_DISPUTED_SET_FIELDS or source not in _STATEMENT_SOURCES:
        return
    if conflicts is None:
        return
    current = getattr(entity, field, None)
    if _is_empty(current):
        return
    incoming = _coerce_to_field_type(entity, field, value)
    if incoming is _SKIP or _is_empty(incoming) or _norm(current) == _norm(incoming):
        return
    if _same_dispute_parked(conflicts, entity, field, incoming):
        return
    conflicts.append(Conflict(
        section=_section_for(entity), field=field,
        entity_id=getattr(entity, "id", None),
        existing_value=current, incoming_value=incoming, source=source,
    ))


def _same_dispute_parked(conflicts, entity, field, incoming) -> bool:
    """NF-4: this batch already parked the dispute on ``field`` of ``entity``
    with the same incoming value (another op of the batch said it too)."""
    eid = getattr(entity, "id", None)
    return any(
        c.field == field and c.entity_id == eid and _norm(c.incoming_value) == _norm(incoming)
        for c in conflicts
    )


def _apply_set_field(op, resolve, changes, not_applied=None, *, source=None, conflicts=None):
    entity = resolve(op.target)
    if entity is None:
        # 783:L7 (ADR-063 amended 2026-10-20): the value is written nowhere —
        # receipted, never silent.
        logger.warning(
            "reconcile: set_field targeted an unresolvable ref (field %r) — "
            "receipted as not_applied/target_unresolved", label(op.field),
        )
        clog.debug(
            "reconcile: set_field targeted an unresolvable ref %r (field %r) — "
            "receipted as not_applied/target_unresolved", op.target, op.field,
        )
        if not_applied is not None:
            not_applied.append(_target_unresolved("set_field", f"{op.field} = {op.value}"))
        return
    if _is_empty(op.value):
        return  # nothing stated
    section = _section_for(entity)

    def lost(reason: str) -> None:  # RULING T-4 (b)
        if not_applied is not None:
            not_applied.append(_op_receipt.receipt(
                section, _op_receipt.entry_label(section, entity), f"{op.field} = {op.value}", reason,
            ))

    if not hasattr(entity, op.field):
        lost("op_rejected")
        return
    current = getattr(entity, op.field)
    value = _coerce_to_field_type(entity, op.field, op.value)
    if op.field in TEXT_LIST_FIELDS and value is not _SKIP:
        # RULING T-4 (a) — a list of text grows, whatever it already holds.
        appended = _append_dedup(current, value)
        if appended:
            changes.append(_merged(section, op.field, None, appended, entity=entity))
        return
    if not _is_empty(current):
        # A real change goes through FlagConflict, not SetField — except that
        # the person's own differing statement of a disputed field is parked
        # as that dispute here rather than lost (F-11).
        if _op_receipt.holds(entity, section, op.field, op.value, _same_filled_fact):
            return
        _park_stated_dispute(entity, op.field, op.value, source, conflicts)
        if not _same_dispute_parked(conflicts or [], entity, op.field, op.value):
            lost("field_populated")
        return
    if value is _SKIP:
        lost("op_rejected")  # uncoercible — never setattr a type the schema would reject
        return
    setattr(entity, op.field, value)
    changes.append(
        _updated(_section_for(entity), op.field, current, value, entity=entity)
    )


#: `personal_info` fields another writer OWNS — an import may neither write
#: them nor raise a dispute about them, because the candidate is not the party
#: who would answer it. `photo_url` belongs to the photo endpoints
#: (`services/photo.py`: upload records GDPR consent, delete removes the stored
#: file); a foreign URL there ends up in the CV's `<img src>`, rendered by
#: headless Chromium. The section door refuses it outright with the same
#: reasoning (`services/profile/field_edit.py`, adversarial finding 2026-08-26);
#: this door has always dropped it silently and must keep doing so — a parked
#: "which photo is right?" question is a question about a file the import never
#: saw.
#: ONE constant, two doors (ADR-066 cl. 2, vault collector #674): the set lives in
#: `schemas/profile.py`; the two doors keep their deliberately different
#: BEHAVIOURS — the section door refuses, this one drops silently, because a
#: parked "which photo is right?" question is a question about a file the import
#: never saw.
_USER_MANAGED_PERSONAL_INFO_FIELDS = USER_MANAGED_PERSONAL_INFO_FIELDS


def _restore_user_managed_fields(before, after, changes):
    """Carry every user-managed ``personal_info`` field over from ``before``.

    Returns ``(after, changes)`` — ``after`` with each owned field set back to
    its stored value, and ``changes`` without receipts for those fields. A
    WARNING names the field and the op batch's attempt (never the value: it is
    the attempted path, and the log is not the place to repeat it).
    """
    restored = []
    for field_name in sorted(_USER_MANAGED_PERSONAL_INFO_FIELDS):
        old = getattr(before.personal_info, field_name, None)
        new = getattr(after.personal_info, field_name, None)
        if old != new:
            setattr(after.personal_info, field_name, old)
            restored.append(field_name)
    if not restored:
        return after, changes
    logger.warning(
        "apply_ops: refused a write to user-managed personal_info field(s) %s "
        "(owned by the upload endpoints, MD-30) — stored value kept",
        ", ".join(restored),
    )
    kept = [
        c for c in changes
        if not (
            getattr(c, "section", None) == "personal_info"
            and getattr(c, "field", None) in restored
        )
    ]
    return after, kept


#: The receipts ``leadership_kind.apply_leadership_kind_op`` writes.
_ANSWER_RATIONALE_KEYS = frozenset({"leadership_kind_recorded", "leadership_kind_left_open"})


def _merged_kind(held: dict, target_id: str, source_ids: list[str]) -> tuple[Any, Any]:
    """Q8-1 (founder, Sorbet wave 2b) — the stored ``(kind, record)`` an entry
    merge leaves on its target, computed from what ``before`` held, never from
    the batch: the person's answer for the role carries over. Target unasked →
    the source's answer; both answered with the same kind → the target's; two
    answers naming different kinds (an answer that named none counts as
    different from one that named one) → kind unknown and a ``merge_conflict``
    record, so the person is asked once more (``entries_needing_leadership_kind``)."""
    from applire.schemas.profile import LeadershipKindRecord

    kind, record = held.get(target_id, (None, None))
    for source_id in source_ids:
        s_kind, s_record = held.get(source_id, (None, None))
        if s_record is None:
            continue
        if record is None:
            kind, record = s_kind, s_record
            continue
        conflicted = record.option == "merge_conflict" or s_record.option == "merge_conflict"
        # F-4 (adv/vault): two answers that gave DIFFERENT sizes are no
        # agreement either — the person is asked once more, size included.
        sizes_differ = (
            record.team_size is not None and s_record.team_size is not None
            and record.team_size != s_record.team_size
        )
        if kind == s_kind and not conflicted and not sizes_differ:
            if record.team_size is None and s_record.team_size is not None:
                record = record.model_copy(update={"team_size": s_record.team_size})
            continue
        kind, record = None, LeadershipKindRecord(
            option="merge_conflict", source="entry_merge",
            merged_kinds=[*([kind] if record.option != "merge_conflict" else record.merged_kinds),
                          *([s_kind] if s_record.option != "merge_conflict" else s_record.merged_kinds)],
            # F-4: the size the re-ask puts to the person ("Im Profil stehen N
            # Personen – stimmt das?"): an answered one, target first.
            team_size=record.team_size if record.team_size is not None else s_record.team_size,
        )
    return kind, record


def answered_leadership(entry: Any) -> tuple[Any, Any]:
    """``(kind, record)`` of an entry as a merge carries it. F-4 ripple: an
    answer that gave a size is the person's, and so is any later edit of that
    size (the section door, a settled dispute 40 → 45): the record carries the
    entry's CURRENT size, never the number it was first answered with."""
    kind = getattr(entry, "leadership_kind", None)
    record = getattr(entry, "leadership_kind_record", None)
    size = getattr(entry, "team_size", None)
    if record is not None and record.team_size is not None and size is not None and size != record.team_size:
        record = record.model_copy(update={"team_size": size})
    return kind, record


def carry_answered_size(entry: Any, record: Any) -> bool:
    """F-4 (adv/vault) — an entry merge leaves the merged role holding the size
    the person ANSWERED (``leadership_kind_record.team_size``, Q3-2 / Q8-2), like
    the kind it carries (Q8-1): an imported size of the other entry never wins
    over it. Returns whether it changed ``entry.team_size``."""
    size = getattr(record, "team_size", None) if record is not None else None
    if size is None or getattr(entry, "team_size", None) == size:
        return False
    entry.team_size = size
    return True


def merged_leadership(target: Any, source: Any) -> tuple[Any, Any]:
    """The ``(kind, record)`` a merge of ``source`` into ``target`` leaves — the
    one computation the committer's class guard and the merge preview share."""
    held = {"t": answered_leadership(target), "s": answered_leadership(source)}
    return _merged_kind(held, "t", ["s"])


def _restore_leadership_kind(before, after, changes, not_applied, answered, merged=None):
    """MD-Q5 — at the end of the batch, every work entry holds exactly what the
    one legitimate writer left: for an entry a ``RecordLeadershipKind`` op wrote,
    the exact ``(kind, record)`` that op wrote (``answered``, MD-Q6 R1 — a later op
    in the same batch cannot install another value); for the target of an entry
    merge in this batch, the stored answer the merge carries (``merged``, Q8-1,
    :func:`_merged_kind` — from ``before``, never from the batch); for every other
    entry, what ``before`` held (by entry id; a new entry holds none). Any other
    value for either field is put back, its receipts dropped, and one
    ``not_applied`` item (``leadership_kind_unasked``) left. Returns ``(after, changes)``."""
    held = {
        e.id: (e.leadership_kind, e.leadership_kind_record)
        for e in getattr(before, "work_experience", None) or []
    }
    # F6 (adv-2b) — the merges replayed in batch order on the stored values: a
    # source that is itself the target of an earlier merge in the batch carries
    # its MERGED state (a kind conflict survives the chain, never a silent kind).
    # F-4: with the entry's current size (``answered_leadership``).
    state = {e.id: answered_leadership(e) for e in getattr(before, "work_experience", None) or []}
    targets: list[str] = []
    for target, source in merged or []:
        state[target] = _merged_kind(state, target, [source])
        state.pop(source, None)
        targets = [t for t in targets if t != source]
        if target not in targets:
            targets.append(target)
    carried = {target: state.get(target, (None, None)) for target in targets}
    restored: set[str] = set()
    silent: set[str] = set()  # Q8-1 carried targets: no not_applied, no other op's receipt
    for entry in after.work_experience:
        if entry.id in carried and entry.id not in answered:
            # Q8-1 — the merge's own carry (computed from the stored values):
            # set silently, it is no refused write.
            entry.leadership_kind, entry.leadership_kind_record = carried[entry.id]
            # F-4 (adv/vault) — and the size that answer gave.
            before_size = entry.team_size
            if carry_answered_size(entry, entry.leadership_kind_record):
                changes.append(_updated(
                    "work_experience", "team_size", before_size, entry.team_size, entity=entry,
                ))
            silent.add(entry.id)
            continue
        kind, record = answered.get(entry.id) or held.get(entry.id, (None, None))
        if (entry.leadership_kind, entry.leadership_kind_record) != (kind, record):
            entry.leadership_kind = kind
            entry.leadership_kind_record = record
            restored.add(entry.id)
            not_applied.append(ImportNotApplied(
                section="work_experience",
                label=" / ".join(x for x in (entry.company, entry.role) if x) or entry.id,
                reason="leadership_kind_unasked",
            ))
    # A merged-away source no longer exists in ``after``; a receipt another op
    # wrote on its kind fields in this batch is no write that landed either.
    silent |= {source for _target, source in merged or []}
    if not restored and not silent:
        return after, changes
    if restored:
        logger.warning(
            "apply_ops: refused a write to leadership_kind on %d work entr(y/ies) — "
            "only the person's answer to the kind question writes it (MD-Q5)",
            len(restored),
        )
    kept = [
        c for c in changes
        if not (
            getattr(c, "section", None) == "work_experience"
            and getattr(c, "field", None) in _LEADERSHIP_KIND_FIELDS
            and getattr(c, "entity_id", None) in restored | silent
            # The answer's own receipt stays (MD-Q6 R1); any other op's goes.
            and not (
                getattr(c, "entity_id", None) in answered
                and getattr(c, "rationale_key", None) in _ANSWER_RATIONALE_KEYS
            )
        )
    ]
    return after, kept


def _apply_set_personal_info(op, profile, source, changes, conflicts, not_applied=None):
    # #602/#620 — mirrors _apply_set_summary's exact mechanism (ADR-066: one
    # implementation per capability): an already-populated field that a
    # second write contradicts used to be dropped with NO trace at all (no
    # change, no conflict, not even a log line). The ADR-063 contract is a
    # receipt either way — a real update when the slot was empty, a `Conflict`
    # parked for the candidate when it was not, never silence.
    pi = profile.personal_info

    def lost() -> None:  # RULING T-4 (b)
        if not_applied is not None and not _is_empty(op.value):
            not_applied.append(_op_receipt.receipt("personal_info", "", f"{op.field} = {op.value}", "op_rejected"))

    if not hasattr(pi, op.field):
        lost()
        return
    # MD-30 (adv-own-1, 2026-10-05): the owned-field check runs BEFORE the
    # empty-slot branch. It used to sit inside `if not _is_empty(current)`, so
    # an EMPTY photo slot was filled with whatever path the reconcile model
    # emitted from imported/pasted text — and the CV render then read that
    # path off disk. Not ours to write, empty or not.
    if op.field in _USER_MANAGED_PERSONAL_INFO_FIELDS:
        return  # not ours to write and not ours to dispute — see the constant
    current = getattr(pi, op.field)
    if not _is_empty(current):
        if _is_empty(op.value):
            return  # absence is not an update, and not a conflict either
        if _norm(current) == _norm(op.value):
            return  # a restatement of what is already stored
        conflicts.append(
            Conflict(
                section="personal_info",
                field=op.field,
                existing_value=current,
                incoming_value=op.value,
                source=source,
            )
        )
        return
    value = _coerce_to_field_type(pi, op.field, op.value)
    if value is _SKIP:
        lost()  # uncoercible — never setattr a type the schema would reject
        return
    setattr(pi, op.field, value)
    changes.append(_updated("personal_info", op.field, current, value))


# ADR-063 §5.3.19a's INTAKE axis, as the applier can see it. `source` is the
# durable ``EnrichmentRecord.source`` literal (``CommitProvenance.source``), so
# these three are exactly the Statement intakes: the candidate speaking, through
# either door (ADR-058 — `interview` and `agent_interview` are the same act on
# the REST and MCP channels; `testimony` is the pasted-dossier door).
#
# Everything NOT in this set is treated as a Document intake by
# ``_apply_set_summary``, which is the fail-safe direction: an unknown source
# (``migration``, a future intake) keeps the pre-2026-09-08 behaviour — the
# dispute — rather than silently dropping a value.
_STATEMENT_SOURCES = frozenset({"interview", "agent_interview", "testimony"})


def _apply_set_summary(op, profile, source, changes, conflicts, not_applied):
    # #113(b) / ADR-061. This was the one write in this applier with no
    # "already populated" gate — its SetField and SetPersonalInfo siblings both
    # have one — so a second CV import replaced the stored summary outright.
    # The summary is editable prose (PATCH /api/profile/{section}), so the text
    # being overwritten can be the candidate's own words: a silent loss of user
    # content. It becomes visible state instead.
    #
    # The model cannot raise this itself — FlagConflict is entity-targeted
    # (`target` resolves to a work/project/volunteer entry) and the summary
    # hangs off the profile, not an entity — so the gate belongs here. It is a
    # fact-level test (is the stored value non-empty, and does it differ?), not
    # a judgement about which summary is better; that judgement is the user's,
    # taken on the existing conflict channel: pending_conflicts →
    # ProfileReviewDrawer → POST /api/profile/conflicts/{id}/resolve, whose
    # generic dict-section branch writes straight back into
    # professional_summary[lang]. No new confirmation path is invented.
    #
    # ADR-061 amended 2026-09-08 (#683/#684) — the dispute is scoped by INTAKE.
    # The paragraph above is the DOCUMENT case and is unchanged: two CVs, two
    # self-descriptions, a real either/or the candidate settles.
    #
    # It is wrong as the first line against a STATEMENT intake. Answering one
    # gap question ("do you have experience with pharmaceutical manufacturing in
    # IT?") with a fifteen-year narrative asked the founder, on his own install,
    # "Your profile has two values for professional_summary.en … Which is
    # correct?" — Keep current / Use imported / keep both. The two texts were
    # never alternatives: one is his self-description, the other is a fact about
    # three employers. Every offered branch was wrong, and the facts reached the
    # entries they belong to in none of them.
    #
    # So on a Statement intake the write is DROPPED, with a receipt. Not
    # silence: the drop rides the existing ``not_applied`` fact channel (#370 /
    # #615, ADR-063 amended 2026-08-28) so the door's fact and the hub's count
    # can never disagree about the same turn — ADR-066, one implementation per
    # capability. It is a FACT and not a judgement (ADR-062 clause 1): the slot
    # was non-empty and the incoming text differed. Nothing here decides which
    # text is better.
    old = getattr(profile.professional_summary, op.lang)
    if _is_empty(op.text):
        return  # absence is not an update, and not a conflict either
    if not _is_empty(old):
        if _norm(old) == _norm(op.text):
            return  # a restatement of what is already stored
        if source in _STATEMENT_SOURCES:
            logger.warning(
                "reconcile: dropped set_summary(%s) on a populated slot from a "
                "%s intake — the summary is write-once for machines "
                "(ADR-061 amended 2026-09-08); the answer's facts belong on the "
                "entries it is about. Receipted as not_applied/summary_populated.",
                op.lang, source,
            )
            not_applied.append(
                ImportNotApplied(
                    section="professional_summary",
                    label=op.lang,
                    reason="summary_populated",
                )
            )
            return
        conflicts.append(
            Conflict(
                section="professional_summary",
                field=op.lang,
                existing_value=old,
                incoming_value=op.text,
                source=source,
            )
        )
        return
    setattr(profile.professional_summary, op.lang, op.text)
    changes.append(
        FieldChange(
            section="professional_summary",
            field=op.lang,
            action="added",
            old_value=old,
            new_value=op.text,
            rationale="Set professional summary via reconciliation.",
            rationale_key="reconcile_summary",
        )
    )


def _fill_end_date(entity, section: str, end_date: str, changes: list[FieldChange]) -> None:
    """Write a passed end date into an entry that had none (role_end ``fill_end``)."""
    old = getattr(entity, "end_date", None)
    entity.end_date = end_date
    changes.append(
        FieldChange(
            section=section,
            field=f"[{entity.id}].end_date",
            action="updated",
            old_value=old,
            new_value=end_date,
            rationale=f"The role ended ({end_date}); a source states the end date.",
            rationale_key="role_ended_by_date",
        )
    )


#: NF-18 (adv/vault re-probe 4) — the largest team size a profile stores. Above
#: the largest employer on record (~3 million people), so no true statement is
#: refused; 10^12, a pasted ID or a typo of magnitude is.
MAX_TEAM_SIZE = 10_000_000

#: NF-20 (adv/vault re-probe 5) — a team size as TEXT is digits only: an
#: optional "+", any script's decimal digits (as ``int()`` reads them), leading
#: zeros allowed. ANY separator inside the number is no size: "1.000" is one
#: thousand in German, not 1 — and "45.0", "45,0", "1 000", "1'000" go the
#: same way (re-asked as a reply, refused for ``manual`` and at flag time).
_SIZE_TEXT_RE = re.compile(r"\+?\d+")
#: NF-21 — digits a size can have; a longer digit string is out of range
#: before any conversion (Python refuses ``int()`` past 4,300 digits).
_SIZE_DIGITS = len(str(MAX_TEAM_SIZE))


def readable_size(value: Any) -> int | None:
    """NF-15 / NF-18 / NF-20 / NF-21 — THE team-size reader (flag time, "Neu",
    a typed ``manual`` size, a bare-number review reply): a whole number of
    people from 1 to :data:`MAX_TEAM_SIZE`, given as an int, a JSON float with
    a zero fraction (45.0), or text of digits only ("45", " 45 ", "+45",
    "045"); None for anything else ("1.000", "45.0" as text, "45,0", "ca. 45",
    "1e3", a bool, 0, a negative, above the bound, a digit string of any
    length beyond the bound). A fact about the value; nothing is guessed out of
    prose, nothing raises."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        size = value
    elif isinstance(value, float):
        if not value.is_integer():  # also inf / nan
            return None
        size = int(value)
    elif isinstance(value, str):
        text = unicodedata.normalize("NFC", value).strip()
        if not _SIZE_TEXT_RE.fullmatch(text):
            return None
        digits = text.lstrip("+").lstrip("0") or "0"
        if len(digits) > _SIZE_DIGITS:
            return None  # NF-21: out of range before conversion
        size = int(digits)
    else:
        return None
    return size if 1 <= size <= MAX_TEAM_SIZE else None


def _shown(value: Any, limit: int = 24) -> str:
    """A value as the refusal quotes it: bounded, and never a conversion that
    can raise (an int past Python's digit limit cannot be printed)."""
    if isinstance(value, int) and not isinstance(value, bool) and value.bit_length() > 64:
        return "a number with more digits than any team size"
    text = str(value)
    return text if len(text) <= limit else f"{text[:limit]}…"


def unreadable_size_message(value: Any) -> str:
    """NF-15 / NF-18 / NF-21 — the plain refusal every door shows for a value
    that is no team size (never a validation dump, never Python's own text)."""
    return (
        f"'{_shown(value)}' cannot be stored as a team size, which is a whole number of people "
        f"from 1 to {MAX_TEAM_SIZE:,}, written with digits only. Keep the current value or "
        "answer with the number."
    )


def _receipt_unraised(op, entity, not_applied) -> None:
    """RULING T-4 (b) — a dispute that is not raised still says what it carried,
    unless the entry holds that value already."""
    section = _section_for(entity) if entity is not None else ""
    if not_applied is None or _is_empty(op.incoming) or (
        entity is not None and _op_receipt.holds(entity, section, op.field, op.incoming, _same_filled_fact)
    ):
        return
    not_applied.append(_op_receipt.receipt(
        section, _op_receipt.entry_label(section, entity) if entity is not None else "",
        f"{op.field} = {op.incoming}", "op_rejected",
    ))


def _apply_flag_conflict(op, resolve, source, conflicts, changes=None, not_applied=None):
    existing_value, incoming_value = op.existing, op.incoming
    entity = resolve(op.target)
    if op.field in _STATEMENT_DISPUTED_SET_FIELDS and entity is not None:
        # F-11 (adv/vault): the model reads the size from a bullet ("mit 38
        # Mitarbeitenden") while the answered size is 40; the dispute shows
        # what the profile HOLDS (2 of 5 live runs said "38 → 45").
        stored = getattr(entity, op.field, None)
        if not _is_empty(stored):
            existing_value = stored
        # NF-15 (adv/vault re-probe 3) — "Neu" must be a size the field can
        # take: the coercion `_park_stated_dispute` uses; a value it cannot
        # read ("ca. 45") is not parked (its "Neu" would answer 422 later) and
        # is receipted as a dropped change, never silently.
        if not _is_empty(incoming_value):
            size = readable_size(incoming_value)
            if size is None:
                logger.warning(
                    "apply_ops: flag_conflict on team_size not admitted — the incoming "
                    "value is no whole number (NF-15)"
                )
                if not_applied is not None:
                    not_applied.append(ImportNotApplied(
                        section=None,
                        label=truncate_at_word(
                            f"flag_conflict: {op.field} = {_shown(incoming_value, 60)}",
                            _UNRESOLVED_LABEL_CHARS,
                        ),
                        reason="op_rejected",
                    ))
                return
            incoming_value = size
    if op.field in BOOL_CONFLICT_FIELDS | DATE_CONFLICT_FIELDS:
        # UX audit round 4 — a typed field's dispute holds typed values; the
        # model's prose gloss ("false (ended 2024-02)") is read, never stored.
        existing_value = coerce_conflict_value(op.field, op.existing)
        incoming_value = coerce_conflict_value(op.field, op.incoming)
        if existing_value is UNREADABLE or incoming_value is UNREADABLE:
            logger.warning(
                "apply_ops: flag_conflict on field %s not admitted — a value is not a %s",
                label(op.field),
                "boolean" if op.field in BOOL_CONFLICT_FIELDS else "date",
            )
            clog.debug(
                "apply_ops: flag_conflict on %s.%s not admitted — a value is not a %s "
                "(existing=%r, incoming=%r)",
                op.target, op.field,
                "boolean" if op.field in BOOL_CONFLICT_FIELDS else "date",
                op.existing, op.incoming,
            )
            _receipt_unraised(op, entity, not_applied)
            return
        section = _section_for(entity) if entity is not None else ""
        if section in DATED_ENTRY_SECTIONS:
            verdict = role_end_verdict(
                op.field, getattr(entity, "end_date", None), incoming_value, date.today(),
                getattr(entity, "is_current", None),
            )
            if verdict == "fill_end":
                if changes is not None:
                    _fill_end_date(entity, section, incoming_value, changes)
                return
            if verdict == "settled":
                return  # close_ended_roles clears is_current with its receipt
    # Absence is not a conflict. Only record a conflict when BOTH sides carry
    # competing information (non-empty) AND they actually differ. A None/empty
    # side means "no competing information" — the value should just be filled,
    # not disputed. This is the deterministic guard against false-positive
    # conflicts like ``team_size: '6' vs 'None'``.
    if _is_empty(existing_value) or _is_empty(incoming_value):
        _receipt_unraised(op, entity, not_applied)
        return
    if _norm(existing_value) == _norm(incoming_value):
        return
    if entity is not None and _names.same_recorded_name(entity, op.field, existing_value, incoming_value):
        return  # ADR-110 cl. 6 — answered: one name in two languages
    if (
        op.field in _STATEMENT_DISPUTED_SET_FIELDS and entity is not None
        and _same_dispute_parked(conflicts, entity, op.field, incoming_value)
    ):
        return  # NF-4: another op of this batch parked the same statement
    section = _section_for(entity) if entity is not None else ""
    conflicts.append(
        Conflict(
            section=section,
            field=op.field,
            # #218 — carry the entity identity through, so the resolution
            # endpoint writes back to THIS role's field/bullet rather than
            # guessing at the first entry that still matches. The applier
            # itself never re-decides the dispute (`op.field` may name a
            # bullet list — whether two bullets contradict is the reconciler
            # model's judgement, ADR-062 clause 1); it only routes the verdict.
            entity_id=getattr(entity, "id", None),
            existing_value=existing_value,
            incoming_value=incoming_value,
            source=source,
        )
    )


def settle_role_end_conflicts(
    profile: MasterProfileData,
    conflicts: list[Conflict],
    changes: list[FieldChange],
    *,
    today: date | None = None,
) -> int:
    """Drop every open dispute (new in ``conflicts`` or stored in
    ``pending_conflicts``) that only states a role's end, writing the end date
    where the entry has none (``role_end_verdict``). The end-date fills run
    first so an ``is_current`` dispute on the same entry is then settled.
    Returns the number of disputes dropped."""
    today = today or date.today()
    meta = profile.metadata
    stored = list(meta.pending_conflicts) if meta is not None else []
    entries = {
        getattr(e, "id", None): (section, e)
        for section in DATED_ENTRY_SECTIONS
        for e in (getattr(profile, section, None) or [])
    }
    dropped: set[str] = set()
    for wanted in ("end_date", "is_current"):
        for c in [*conflicts, *stored]:
            if c.resolved or c.field != wanted or c.conflict_id in dropped:
                continue
            hit = entries.get(c.entity_id)
            if hit is None or c.section != hit[0]:
                continue
            incoming = coerce_conflict_value(c.field, c.incoming_value)
            if incoming is UNREADABLE:
                continue
            verdict = role_end_verdict(
                c.field, getattr(hit[1], "end_date", None), incoming, today,
                getattr(hit[1], "is_current", None),
            )
            if verdict is None:
                continue
            if verdict == "fill_end":
                _fill_end_date(hit[1], hit[0], incoming, changes)
            dropped.add(c.conflict_id)
    if dropped:
        conflicts[:] = [c for c in conflicts if c.conflict_id not in dropped]
        if meta is not None:
            meta.pending_conflicts = [c for c in meta.pending_conflicts if c.conflict_id not in dropped]
    return len(dropped)


def _disputed_entry(profile: MasterProfileData, conflict: Conflict) -> Any | None:
    """The entry a size dispute hangs off, or ``None`` when it is gone."""
    if not conflict.entity_id:
        return None
    return next(
        (e for e in (getattr(profile, conflict.section, None) or [])
         if str(getattr(e, "id", "")) == str(conflict.entity_id)),
        None,
    ) if conflict.section else None


def size_dispute_is_stale(profile: MasterProfileData, conflict: Conflict) -> bool:
    """NF-9 — a size dispute whose "Bisher" (``existing_value``) is not what the
    profile stores (a FACT: two normalised values compared). Only the fields a
    statement dispute parks (``_STATEMENT_DISPUTED_SET_FIELDS``): every creator
    of such a dispute — F-11 ``set_field``, NF-4 ``upsert_work``, ``flag_conflict``
    (existing re-read from the profile) and the V-5 merge divergence — writes
    the STORED value as ``existing_value``, so a difference means a later write
    moved the field. Other fields' ``flag_conflict.existing`` is the model's
    reading (collector line) and is not compared.

    A name field (``names.NAME_FIELDS``) is held to the same rule since #889, so its
    question always shows the stored name. Case, spaces and hyphens do not count."""
    is_name = _names.is_name_field(conflict.section, conflict.field)
    if conflict.field not in _STATEMENT_DISPUTED_SET_FIELDS and not is_name:
        return False
    entry = _disputed_entry(profile, conflict)
    if entry is None:
        return False
    current = getattr(entry, conflict.field, None)
    if is_name:
        return not _names.same_spelling(current, conflict.existing_value)
    return _norm(current) != _norm(conflict.existing_value)


def settle_stale_size_disputes(
    profile: MasterProfileData, conflicts: list[Conflict], changes: list[FieldChange]
) -> None:
    """NF-9 (adv/vault re-probe 2) — every open size or name dispute (new in
    ``conflicts`` or stored) is held against the stored size after the batch:

    * its entry is gone (deleted; a merge re-points it first, see
      ``_repoint_entry_references``) → dropped: nothing is left to decide;
    * the stored size IS the stated one → dropped: the person answered it
      (a kind chip, the size chip, a section edit);
    * the stored size is another value → re-based: ``existing_value`` = the
      stored size, under a NEW ``conflict_id``, so a card or review question
      still showing the old "Bisher" can no longer resolve it (the door finds
      no such dispute and writes nothing) — the person is asked again with the
      current values.

    Facts only (ADR-062 cl. 1): presence of the entry and two normalised values
    compared; which value is right stays the person's decision."""
    meta = profile.metadata
    stored = list(meta.pending_conflicts) if meta is not None else []
    dropped: set[str] = set()
    rebased: dict[str, Conflict] = {}
    for c in [*conflicts, *stored]:
        is_name = _names.is_name_field(c.section, c.field)
        if c.resolved or c.conflict_id in dropped or (
            c.field not in _STATEMENT_DISPUTED_SET_FIELDS and not is_name
        ):
            continue
        entry = _disputed_entry(profile, c)
        if is_name:
            current = getattr(entry, c.field, None)
            if _is_empty(current) or not size_dispute_is_stale(profile, c):
                continue
            if _names.same_spelling(current, c.incoming_value):
                # The person typed the other wording: answered, and what its
                # document said about the degree is taken as in any other answer.
                dropped.add(c.conflict_id)
                _take_incoming_education(c, profile, changes)
                continue
            # The tag of the old wording says nothing about the new one.
            rebased[c.conflict_id] = c.model_copy(update={
                "conflict_id": str(uuid.uuid4()), "existing_value": current,
                "languages": {"existing": None, "incoming": (c.languages or {}).get("incoming")},
            })
            continue
        if entry is None:
            if c.entity_id:
                dropped.add(c.conflict_id)
            continue
        current = getattr(entry, c.field, None)
        if not _is_empty(current) and _norm(current) == _norm(c.incoming_value):
            dropped.add(c.conflict_id)
        elif _norm(current) != _norm(c.existing_value):
            rebased[c.conflict_id] = c.model_copy(
                update={"conflict_id": str(uuid.uuid4()), "existing_value": current}
            )
    if not (dropped or rebased):
        return
    logger.info(
        "apply_ops: %d dispute(s) settled, %d re-based on the stored value (NF-9)",
        len(dropped), len(rebased),
    )

    def _settle(items: list[Conflict]) -> list[Conflict]:
        return [rebased.get(c.conflict_id, c) for c in items if c.conflict_id not in dropped]

    conflicts[:] = _settle(conflicts)
    if meta is not None:
        meta.pending_conflicts = _settle(meta.pending_conflicts)


def _apply_set_availability(op, profile, source, changes) -> None:
    """D-B3V7 — the notice period's one writer. Stamps ``recorded_at`` (today,
    UTC) and ``source``; clears a reminder close (a new value is a new state,
    ruling V-4); an empty text clears the value. A write of the same text
    refreshes ``recorded_at`` — re-confirming an unchanged notice period is a
    real act that makes it current again."""
    from applire.schemas.profile import Availability
    from applire.services.profile.availability import today_utc

    text = (op.text or "").strip()
    old = profile.availability.text if profile.availability else None
    if not text and not (old or "").strip():
        # A-7 (fix round): clearing a value that is not there is a no-op — it
        # must not drop a reminder close (``reminder_dismissed_at``) with it.
        return
    if not text:
        if old:
            changes.append(FieldChange(
                section="availability", field="text", action="removed",
                old_value=old, new_value=None, rationale_key="availability_cleared",
            ))
        profile.availability = None
        return
    profile.availability = Availability(
        text=text, recorded_at=today_utc().isoformat(), source=getattr(op, "door", None) or source,
        reminder_dismissed_at=None,
    )
    changes.append(FieldChange(
        section="availability", field="text",
        action="updated" if old else "added",
        old_value=old, new_value=text, rationale_key="availability_recorded",
    ))


# ── Hazelnut build 5 (U-11 / U-9): entry merge + entry-identity bookkeeping ───

_ENTRY_ALIAS_OWN_VALUE = {
    "role_aliases": "role",
    "company_aliases": "company",
    "organization_aliases": "organization",
    "institution_aliases": "institution",
    "degree_aliases": "degree",
}
_ENTRY_DATE_FIELDS = ("start_date", "end_date", "is_current")
_ENTRY_ID_FIELD_SKIP = {"id", "photo_url"}


def fill_empty_scalars(target: Any, source: Any, *, skip: tuple[str, ...] = ()) -> list[str]:
    """Fill ``target``'s EMPTY scalar fields from ``source``; returns the names
    filled. Lists, dicts and ids are never touched here."""
    filled: list[str] = []
    for name in type(target).model_fields:
        if name in _ENTRY_ID_FIELD_SKIP or name in skip:
            continue
        cur, new = getattr(target, name, None), getattr(source, name, None)
        if isinstance(cur, (list, dict)) or isinstance(new, (list, dict)):
            continue
        if _is_empty(cur) and not _is_empty(new):
            setattr(target, name, new)
            filled.append(name)
    return filled


#: What a merge decides elsewhere: the dates in the dialog, the kind of leadership from
#: the person's answers, a name with an alias list by that list, a project's name and a
#: volunteer role as the preview's further name.
_MERGE_DECIDED = frozenset({*_ENTRY_DATE_FIELDS, "leadership_kind", "leadership_kind_record"})


def differing_scalars(target: Any, source: Any) -> list[tuple[str, Any, Any]]:
    """``(field, target's value, source's value)`` where both entries state something
    and one field cannot keep both. The merge asks the person about each (#895); the
    preview names them, from this one function. A fact, never a judgement."""
    section = _section_for(target)
    decided = set(_MERGE_DECIDED | _ENTRY_ID_FIELD_SKIP | set(_ENTRY_ALIAS_OWN_VALUE.values()))
    if section == "projects":
        decided.add("name")
        decided.discard("role")
    if any(getattr(getattr(e, "leadership_kind_record", None), "team_size", None) for e in (target, source)):
        decided.add("team_size")  # an answered size wins (``carry_answered_size``)
    out = []
    for name in type(target).model_fields:
        kept, other = getattr(target, name, None), getattr(source, name, None)
        if name in decided or any(_is_empty(v) or isinstance(v, (list, dict, BaseModel)) for v in (kept, other)):
            continue
        # "Lagerstandorte" and "Lagerstandorte in Bremen" differ here: a merge drops the
        # second value, so the one that says more is asked about. Only a grade has forms.
        same = _same_filled_fact(name, kept, other) if name == "grade" else _norm(kept) == _norm(other)
        if same or _names.same_recorded_name(target, name, kept, other):
            continue
        out.append((name, kept, other))
    return out


#: List fields a merge never unions: the extraction's completeness hint
#: (recomputed, not candidate content).
_MERGE_LIST_SKIP = frozenset({"expected_fields"})


def _list_item_key(value: Any) -> str:
    if isinstance(value, str):
        return _norm(value)
    if isinstance(value, BaseModel):
        return json.dumps(value.model_dump(mode="json"), sort_keys=True, default=str)
    return json.dumps(value, sort_keys=True, default=str)


def union_source_lists(target: Any, source: Any, *, skip: Iterable[str] = ()) -> list[str]:
    """ADV-5 — append every item of every LIST field of ``source`` that
    ``target`` does not already carry; returns the field names that grew.

    Walks the model's fields, so a list field added later is merged without
    anybody remembering to name it (the education merge silently lost
    ``relevant_coursework`` while the list of names was hand-kept). An alias
    list never gains the entry's own value."""
    grew: list[str] = []
    skipped = set(skip) | _MERGE_LIST_SKIP
    for name in type(target).model_fields:
        if name in skipped:
            continue
        new = getattr(source, name, None)
        if not isinstance(new, list) or not new:
            continue
        cur = getattr(target, name, None)
        if cur is None:
            cur = []
        if not isinstance(cur, list):
            continue
        own_attr = _ENTRY_ALIAS_OWN_VALUE.get(name)
        own = _norm(getattr(target, own_attr, "") or "") if own_attr else None
        have = {_list_item_key(v) for v in cur}
        added = False
        for value in new:
            key = _list_item_key(value)
            if key in have or (own is not None and isinstance(value, str) and _norm(value) == own):
                continue
            cur.append(value.model_copy(deep=True) if isinstance(value, BaseModel) else value)
            have.add(key)
            added = True
        if added:
            setattr(target, name, cur)
            grew.append(name)
    return grew


def entry_label(section: str, entry: Any) -> str:
    """One human label for an entry in a receipt."""
    if section == "work_experience":
        parts = (entry.company, entry.role)
    elif section == "volunteer_activities":
        parts = (entry.organization, entry.role)
    elif section == "projects":
        parts = (entry.name,)
    else:
        parts = (entry.institution, entry.degree)
    return " / ".join(p for p in parts if p) or entry.id


def _repoint_id(value: Any, old: str, new: str) -> Any:
    return new if value == old else value


def _repoint_entry_references(profile: MasterProfileData, old: str, new: str) -> None:
    """Every field of the vault that holds an entry id moves from ``old`` to ``new``."""

    def _dedupe(ids: list[str]) -> list[str]:
        seen: list[str] = []
        for i in ids:
            if i not in seen:
                seen.append(i)
        return seen

    for skill in profile.skills:
        if old in skill.experience_refs:
            skill.experience_refs = _dedupe([_repoint_id(r, old, new) for r in skill.experience_refs])
    for story in profile.signature_stories:
        if old in story.experience_refs:
            story.experience_refs = _dedupe([_repoint_id(r, old, new) for r in story.experience_refs])
    for project in profile.projects:
        if project.associated_experience == old:
            project.associated_experience = new
    meta = profile.metadata
    if meta is None:
        return
    for conflict in meta.pending_conflicts:
        if conflict.entity_id == old:
            conflict.entity_id = new
    for confirmation in meta.pending_confirmations:
        for key, val in list(confirmation.context.items()):
            if val == old:
                confirmation.context[key] = new
    for rec in meta.enrichment_history:
        for receipt in (*rec.matched, *rec.restated, *rec.kept_separate):
            if receipt.entity_id == old:
                receipt.entity_id = new
    # ADV-3 (RULING B-1 "ask once") — the aspiration records follow the bullet.
    # A (target, key) twin is harmless: the question is keyed by the bullet text
    # (any positive verdict flags it, any answer settles it).
    for rec in (*meta.aspiration_verdicts, *meta.aspiration_answers):
        if rec.entry_id == old:
            rec.entry_id = new
    for pairs in (meta.separate_entry_pairs, meta.entry_identity_verdicts):
        kept = []
        for pair in pairs:
            if old in pair.ids:
                ids = sorted(_repoint_id(i, old, new) for i in pair.ids)
                if ids[0] == ids[1]:
                    continue  # the pair that was just merged
                pair.ids = ids
            kept.append(pair)
        pairs[:] = kept


def _apply_entry_ops(
    op, profile: MasterProfileData, changes: list[FieldChange], conflicts: list[Conflict]
) -> None:
    if isinstance(op, MergeEntries):
        _apply_merge_entries(op, profile, changes, conflicts)
    elif isinstance(op, KeepEntriesSeparate):
        _apply_keep_entries_separate(op, profile, changes)
    else:
        _apply_record_entry_identity_verdicts(op, profile)


def _apply_merge_entries(
    op, profile: MasterProfileData, changes: list[FieldChange], conflicts: list[Conflict]
) -> None:
    """U-11 — see :class:`MergeEntries`."""
    entries = getattr(profile, op.section)
    target = next((e for e in entries if e.id == op.target_id), None)
    source = next((e for e in entries if e.id == op.source_id), None)
    if target is None or source is None or target is source:
        raise ValueError(f"merge_entries: unknown or identical entries in {op.section!r}")
    src_label, tgt_label = entry_label(op.section, source), entry_label(op.section, target)

    for name, values in op.bullets.items():
        if name in ("responsibilities", "achievements", "technologies") and hasattr(target, name):
            setattr(target, name, list(values))
    for name, values in op.aliases.items():
        if not hasattr(target, name):
            continue
        own = _norm(getattr(target, _ENTRY_ALIAS_OWN_VALUE.get(name, ""), ""))
        current = list(getattr(target, name))
        have = {_norm(v) for v in current}
        for v in values:
            if v and _norm(v) != own and _norm(v) not in have:
                current.append(v)
                have.add(_norm(v))
        setattr(target, name, current)
    if op.section == "work_experience":
        have_roles = {_norm(d.role) for d in target.dated_role_aliases}
        for dated in source.dated_role_aliases:
            if _norm(dated.role) not in have_roles:
                target.dated_role_aliases.append(dated)
                if _norm(dated.role) not in {_norm(r) for r in target.role_aliases}:
                    target.role_aliases.append(dated.role)
    # RULING B-1: a "not reached yet" answer is the candidate's word — it moves
    # with the source's bullets instead of vanishing with the source entry.
    if hasattr(target, "not_yet_reached"):
        for line in getattr(source, "not_yet_reached", None) or []:
            if line not in target.not_yet_reached:
                target.not_yet_reached.append(line)

    # ADV-5 — every other candidate-authored list of the source survives (the
    # bullet lists the door decided are not touched again).
    union_source_lists(target, source, skip=set(op.bullets) | {"dated_role_aliases"})
    _names.carry_merged(target, source, op.section)
    for name, kept, other in differing_scalars(target, source):
        conflicts.append(Conflict(
            section=op.section, field=name, entity_id=target.id,
            existing_value=kept, incoming_value=other, source="manual_edit",
        ))
    fill_empty_scalars(target, source, skip=_ENTRY_DATE_FIELDS if op.dates is not None else ())
    for name, value in (op.dates or {}).items():
        if name in _ENTRY_DATE_FIELDS and hasattr(target, name):
            setattr(target, name, value)

    _repoint_entry_references(profile, op.source_id, op.target_id)
    entries[:] = [e for e in entries if e.id != op.source_id]

    changes.append(FieldChange(
        section=op.section, field="entry", action="merged",
        old_value=src_label, new_value=tgt_label,
        rationale=f"The candidate merged {src_label!r} into {tgt_label!r}.",
        rationale_key="entries_merged", entity_id=op.target_id,
    ))
    changes.append(FieldChange(
        section=op.section, field="entry", action="removed",
        old_value=src_label, new_value=None,
        rationale=f"{src_label!r} was merged into {tgt_label!r}; its content and references moved.",
        rationale_key="entries_merged", entity_id=op.source_id,
    ))


def _ensure_metadata(profile: MasterProfileData):
    from applire.schemas.profile import ProfileMetadata

    if profile.metadata is None:
        profile.metadata = ProfileMetadata()
    return profile.metadata


def _apply_keep_entries_separate(op, profile: MasterProfileData, changes: list[FieldChange]) -> None:
    """U-9 — see :class:`KeepEntriesSeparate`. Idempotent."""
    from applire.schemas.profile import EntryPair
    from applire.services.profile.entry_identity import pair_key

    meta = _ensure_metadata(profile)
    key = pair_key(op.section, op.entry_ids[0], op.entry_ids[1])
    if any(pair_key(p.section, p.ids[0], p.ids[1]) == key for p in meta.separate_entry_pairs):
        return
    meta.separate_entry_pairs.append(EntryPair(section=op.section, ids=list(op.entry_ids)))
    entries = getattr(profile, op.section, None) or []
    labels = {e.id: entry_label(op.section, e) for e in entries}
    a, b = (labels.get(i, i) for i in op.entry_ids)
    changes.append(FieldChange(
        section="metadata", field="separate_entry_pairs", action="added",
        old_value=None, new_value=f"{a} | {b}",
        rationale=f"The candidate keeps {a!r} and {b!r} as separate entries.",
        rationale_key="entries_kept_separate",
    ))


def _apply_record_entry_identity_verdicts(op, profile: MasterProfileData) -> None:
    """U-9 — see :class:`RecordEntryIdentityVerdicts`. No receipt: the verdict is
    the model's judgement, not a change to the candidate's vault."""
    from applire.schemas.profile import EntryIdentityVerdict
    from applire.services.profile.entry_identity import pair_key

    meta = _ensure_metadata(profile)
    judged = {pair_key(v.section, v.ids[0], v.ids[1]) for v in meta.entry_identity_verdicts}
    for item in op.verdicts:
        key = pair_key(item.section, item.ids[0], item.ids[1])
        if key in judged:
            continue
        judged.add(key)
        meta.entry_identity_verdicts.append(
            EntryIdentityVerdict(section=item.section, ids=list(item.ids), verdict=item.verdict)
        )

class NotAppliedNotAdoptableError(ValueError):
    """`AdoptNotApplied` named nothing it may take in. ``code``: ``unknown``
    (no such trail record / item), ``already_adopted``, ``not_adoptable`` (the
    item captured no entry — a receipt from before the capture, or a scalar
    item)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def find_adoptable_item(profile: MasterProfileData, record_id: str, item_key: str):
    """``(record, item)`` for an adoptable receipt item, or raise
    :class:`NotAppliedNotAdoptableError` (one predicate for the service
    pre-check and the applier, ADR-066)."""
    history = profile.metadata.enrichment_history if profile.metadata else []
    record = next((r for r in history if r.id == record_id), None)
    if record is None:
        raise NotAppliedNotAdoptableError("unknown")
    candidates = [i for i in record.not_applied if i.item_key == item_key]
    if not candidates:
        raise NotAppliedNotAdoptableError("unknown")
    open_items = [i for i in candidates if i.adopted_at is None]
    if not open_items:
        raise NotAppliedNotAdoptableError("already_adopted")
    item = open_items[0]
    if not item.entry or item.section not in _SECTION_MODEL or item.already_present_as:
        # D-2: an item already in the vault under another name is a duplicate.
        raise NotAppliedNotAdoptableError("not_adoptable")
    return record, item


def _apply_adopt_not_applied(op, profile: MasterProfileData, changes: list[FieldChange]) -> None:
    """UAT-3d — see :class:`AdoptNotApplied`. Appends the captured entry under a
    fresh id (never a second copy of an entry with the same natural key) and
    stamps the item ``adopted_at``."""
    from datetime import datetime, timezone

    _record, item = find_adoptable_item(profile, op.record_id, op.item_key)
    model = _SECTION_MODEL[item.section]
    payload = dict(item.entry or {})
    payload.pop("id", None)
    try:
        entry = model.model_validate(payload)
    except ValueError as exc:
        raise NotAppliedNotAdoptableError("not_adoptable") from exc
    entries = getattr(profile, item.section)
    keys = _ENTRY_NATURAL_KEYS.get(item.section, ())
    own_key = tuple(_norm(getattr(entry, f, "") or "") for f in keys)
    already_there = any(
        tuple(_norm(getattr(e, f, "") or "") for f in keys) == own_key for e in entries
    )
    if not already_there:
        entries.append(entry)
        changes.append(FieldChange(
            section=item.section, field=(keys or ("name",))[0],
            action="added", old_value=None, new_value=item.label,
            rationale=f"Added {item.label!r}: the candidate adopted it from an import that had not applied it.",
            rationale_key="not_applied_adopted",
        ))
    else:
        changes.append(FieldChange(
            section="metadata", field="not_applied", action="updated",
            old_value=None, new_value=item.label,
            rationale=f"{item.label!r} was already in the profile; the item was marked adopted.",
            rationale_key="not_applied_adopted",
        ))
    stamp = datetime.now(timezone.utc)
    for i in _record.not_applied:
        if i.item_key == op.item_key and i.adopted_at is None:
            i.adopted_at = stamp
