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

"""ADR-063 — `commit_ops`, the single assigner of `master_profiles.profile_json`.

Every intake that wants to change the vault expresses the change as a list of
typed `CommitOp`s and hands them here. The committer owns the invariant set, so
each invariant is declared ONCE instead of being re-implemented (or forgotten)
by each of the eleven writers the 2026-07 inventory found.

**The invariants this module owns** (design §2 on #480, as amended
2026-08-09):

1. the ops are applied through `apply_ops` — the only path from intent to state;
2. the **persisted-denial re-floor** runs after the ops land: a write that
   re-introduces a skill the candidate retracted is taken back at the seam,
   whatever door it came through (`_refloor_persisted_denials`);
3. the enrichment trail is **unconditional** (this is what closes the
   `if receipt_changes:` holes the testimony and agent bridges shipped: a turn
   that changed nothing left no trace that it happened);
4. the completeness recompute is **universal** (it was import-only, so the
   stored score drifted after every testimony/interview/agent write);
5. `metadata.last_updated` and `record.updated_at` both move;
6. deterministic skill enrichment is the default (`EnrichPolicy.DETERMINISTIC`;
   `SKIP` exists for the import writers, whose merge already enriched) — within
   it, the deterministic half never depends on whether the caller happened to
   pass an LLM provider (ADR-058 clause 2: the same edit may not behave
   differently by door);
7. **receipt separation** — demotions, denials and re-floorings are
   receipted into the `EnrichmentRecord` but NEVER enter `bool(changes)`. A
   retraction must not read as "gap addressed" or request a ledger upgrade
   (#231/#352);
8. the `_ensure_loadable` round-trip is the last gate before assignment —
   it RAISES `VaultWriteRevertedError` (ADR-063 amended 2026-08-28) rather
   than silently reverting, so nothing after it (the ADR-042 snapshot, the
   `profile_json` assignment, the flush, the fact-pin sweep) can ever run
   for a turn whose write was discarded.

**Flush, not commit** (ADR-063 amended 2026-08-09 clause 6). `commit_ops` ends
with `await db.flush()` and never calls `commit()`/`rollback()`/`refresh()`:
`services/session.py` writes `session.state` in the same transaction as the
profile write, and a committer that split that could desync "gap addressed"
from the vault. Every caller keeps its own `db.commit()` — a forgotten one is a
silent no-write, which is why each migrated writer lands with a door-level
integration test asserting the write survives the request.

**What this module deliberately does NOT do yet:**

* RELEASE a denial on its own — only the candidate's explicit un-denial act
  does (ADR-059 amended 2026-10-24, G-5): a `WithdrawDenial` batch through
  :data:`UN_DENIAL_INTAKE`, or the `cv_holds` answer to a parked item; every
  other write keeps every floor;
* snapshot coverage beyond the two import writers — `snapshot=MERGE` is real
  since PR 2, but widening it to any other intake stays BLOCKED (ADR-063
  amendment (5) / #339);
* persisting `ops` on the `EnrichmentRecord` — §7.8 ruling: the replayable op
  log is deferred to the Finetuner release (#508), explicit as a scheduled goal
  rather than an implied property of the system;
* owning the embedding — §7.2 ruling: a parameter now, an ownership decision
  once there is run data.
"""
from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from applire.models.profile import MasterProfile, authorized_profile_write
from applire.schemas.profile import (
    Conflict,
    EnrichmentRecord,
    FieldChange,
    MasterProfileData,
    PendingConfirmation,
    ProfileMetadata,
    RefusedConflict,
    RefusedDenial,
    RestatedReceipt,
)
from applire.services.profile.reconcile.apply import (
    UserConfirmedEngagement,
    UserConfirmedSkill,
    _ensure_loadable,
    apply_ops,
)
from applire.services.profile.reconcile.denial_grounding import refusal_reason
from applire.services.profile.reconcile.import_bridge import _to_pending_confirmation
from applire.services.profile.import_guard import refuse_if_erased, refuse_if_importing
from applire.services.profile.reconcile.ops import ApplyImportMerge, CommitOp, RequestConfirmation
from applire.services.profile.reconcile.stance import (
    park_denial_scope_confirmations,
    park_offered_choice_confirmations,
    record_denials,
)
from applire.services.skill_enrichment import enrich_skills, enrich_skills_deterministic
from applire.content_log import content_logger

if TYPE_CHECKING:  # pragma: no cover — import cost only
    from applire.providers.embedding.base import EmbeddingProvider
    from applire.providers.llm.base import LLMProvider

logger = logging.getLogger(__name__)
clog = content_logger(__name__)


class SnapshotClass(str, Enum):
    """ADR-042 snapshot classes.

    Only `MERGE` exists today — the class the import writers capture, and since
    #480 PR 2 the one the committer captures on their behalf. Universal
    snapshot coverage is BLOCKED by decision (ADR-063 amendment (5)): with
    `SNAPSHOT_MAX_PER_PROFILE = 10` pruned by recency, snapshotting every write
    lets one 10-turn interview evict the import snapshot, degrading the
    guarantee for the case it exists to protect. It is additionally blocked
    behind #339 (nothing calls `undo-last-merge` on either channel yet).

    So `snapshot` is a per-intake PARAMETER and not an invariant: the two import
    writers pass `MERGE`, every other intake passes `None`, and `None` is an
    honest no-op rather than a silent omission.
    """

    MERGE = "merge"


class EnrichPolicy(str, Enum):
    """Which half of the skill enrichment the commit runs (ADR-058 clause 2)."""

    #: Phase 1 always; phase 2 (the LLM duration estimate) only when the caller
    #: also supplies `llm_provider`. The default, and the deterministic half is
    #: unconditional: provenance and computed durations are not optional, and
    #: must never depend on how the caller happened to be wired (#337).
    DETERMINISTIC = "deterministic"
    #: For callers that have already enriched the profile they hand over (the
    #: import path runs `enrich_skills` with a provider before reaching here).
    SKIP = "skip"


@dataclass(frozen=True)
class TurnGrounding:
    """The turn text a grounded intake reconciled — §7.4's clause-5 parameter.

    The PO's framing, recorded as the rationale: there are two control families.
    **Type-1** stops LLM output becoming an unguarded write — stance and
    attribution over turn text, which run inside `reconcile()` before the ops
    land. **Type-2** checks final document status. Grounding is type-1's input,
    so it applies to turn-grounded intakes only; the committer never
    re-adjudicates direct user input.

    `grounding=None` therefore means *a direct act* → `confirmed` (ADR-061
    clause 2's pathway map as amended 2026-08-08), matching
    `stance._resolve_token`'s existing `corpus is None → "confirmed"` shape. A
    `FieldEdit` has no turn text, and requiring one would put an LLM
    adjudication in front of every manual edit.

    `denials` travels with the text because it IS a verdict about that text —
    the reconciler's own atomic denial declarations for this turn. Recording
    them is the committer's job (invariant 7's receipt separation applies to
    them exactly as it does to demotions).
    """

    text: str
    question: str | None = None
    gap: str | None = None
    denials: list[str] = field(default_factory=list)
    #: #853 shape 1 — the reconciler's denials of this text that were refused
    #: (``ReconcileResult.refused_denials``): never recorded, written on the
    #: turn's ``EnrichmentRecord.refused_denials`` so the refusal has a trace.
    refused_denials: list[str] = field(default_factory=list)
    #: #854 — the bullet conflicts of this text not parked because their
    #: incoming bullet is the answer as spoken (``ReconcileResult.refused_conflicts``).
    refused_conflicts: list[Any] = field(default_factory=list)


@dataclass(frozen=True)
class CommitProvenance:
    """Who is writing, through which door, on whose behalf.

    `source` is the durable `EnrichmentRecord.source` literal (it reaches the
    candidate's "what changed & why" surface); `intake` names the adapter for
    logs and future receipts.
    """

    source: str
    intake: str
    session_id: str | None = None
    actor: str | None = None
    #: A-5 (MD7-10): the generated document whose own surface made this write
    #: (``EnrichmentRecord.document_id`` / ``document_kind``); ``None`` for every
    #: write that did not come from a document.
    document_id: str | None = None
    document_kind: str | None = None


@dataclass
class CommitResult:
    """Everything the caller needs to answer its door honestly.

    The three receipt-only lists (`denials`, `demotions`, `refloored`) are kept
    OFF `changes` on purpose — see invariant 7. `enrichment_record.changes` is
    their union, which is what the candidate sees.
    """

    record: MasterProfile
    profile: MasterProfileData
    #: Positive, gap-addressing content. The ONLY list an `addressed`/upgrade
    #: gate may read.
    changes: list[FieldChange]
    #: #231 — receipts for denials this turn recorded. Since #480 PR 7 this also
    #: carries the two ADR-064 bookkeeping acts (`MarkProbeAsked`,
    #: `EscalateDenialLevel`): they are receipts ABOUT a denial and belong on
    #: the same channel, never on `changes`.
    denials: list[FieldChange]
    #: #485 — receipts for `demote_skill` ops.
    demotions: list[FieldChange]
    #: Receipts for the persisted-denial re-floor (invariant 2).
    refloored: list[FieldChange]
    conflicts: list[Conflict]
    pending_confirmations: list[PendingConfirmation]
    enrichment_record: EnrichmentRecord
    completeness: float


_embedding_staleness_logged = False


def reset_embedding_staleness_log() -> None:
    """Test hook — the "logged once" flag is process-global by design."""
    global _embedding_staleness_logged
    _embedding_staleness_logged = False


def _log_embedding_staleness_once() -> None:
    global _embedding_staleness_logged
    if _embedding_staleness_logged:
        return
    _embedding_staleness_logged = True
    logger.info(
        "commit_ops: no embedding_provider supplied — master_profiles.embedding "
        "is left STALE for this and every subsequent untethered write, so "
        "similarity scoring drifts from the vault (ADR-063 amended 2026-08-09 "
        "clause 3 / #480 §7.2). Logged once per process, not per write."
    )


#: The intake of the ADR-059 explicit un-denial correction act (2026-07-26
#: amendment, #506; BUILT 2026-10-24, G-5). It carries `WithdrawDenial` ops and
#: nothing else, and a `WithdrawDenial` travels through no other intake — so
#: nobody routes a release through an ordinary commit.
UN_DENIAL_INTAKE = "un_denial"

#: A clicked "Trifft nicht zu" (ADR-089 am. 2026-12-26): its denials name exactly
#: what they rule out (``DeniedConcept.named_only``, RULING F-3).
CLOSED_NO_INTAKE = "closed_no"


async def create_profile_record(
    db: AsyncSession, user_id: uuid.UUID | None = None
) -> MasterProfile:
    """Create the vault's row — the ONLY constructor of a `MasterProfile`.

    #480 PR 8. Three sites used to build the first profile themselves with
    `MasterProfile(profile_json=…)`, and a keyword argument is invisible to the
    `profile_json =` grep — which is how the ADR-063 write-surface inventory
    came out at 16 writers when there were 19. The clause-6 setter *does* see
    them (it fires on construction), so with these three unrouted, PR 9's strict
    guard would have refused to let anyone create a profile at all.

    The row is born EMPTY and stays that way here. Content can only arrive as
    ops, through :func:`commit_ops` — this primitive has no payload parameter
    on purpose, so "create a profile with this content in it" is not something
    a caller can express outside the invariant set.

    Two callers, by design:

    * :func:`commit_ops` itself, when `record` resolves to nothing — an intake
      that brings a profile (the two import writers) creates and fills the row
      in one act, and the fill carries every invariant;
    * the Mode-B guided interview, which genuinely has nothing to write yet.
      It needs a row so a session has a `profile_id` to point at, and `{}` is
      what it has always stored and what its readers (`profile_json or {}`)
      index. Minting a metadata block and an enrichment record for it would
      claim a change to a vault where nothing has happened — the first
      interview turn is the first real write, and that goes through
      `commit_ops` like every other turn.

    **Flushed, not committed** (ADR-063 amended clause 6), like everything else
    in this module: the caller owns the transaction, and needs the flush for the
    generated id.

    **The owner (ADR-092 cl. 2, Strawberry W2):** the row is born owned by
    ``user_id`` (else the user owner context; neither → ``OwnerContextMissing``).
    ``uq_master_profiles_user_live`` allows one live row per owner, and two
    check-then-insert doors (the first import, the Mode-B stub) can race to
    create it: the INSERT runs in a **savepoint**, and on the unique violation
    the loser rolls back only the savepoint and re-reads the winner's row — so
    both requests end up on the same vault instead of one failing.
    """
    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from applire.services.profile.owner import resolve_owner

    owner = resolve_owner(user_id)
    # The flush stays INSIDE the token span. Today the construction alone is
    # enough — the setter records its verdict on the instance and `before_flush`
    # pops it at flush time — so this is behaviour-identical. It is written this
    # way because a write site whose flush lands outside its own authorisation
    # only works by accident, and the next mechanism added to this guard has no
    # reason to keep the accident working.
    try:
        async with db.begin_nested():
            with authorized_profile_write():
                record = MasterProfile(profile_json={}, user_id=owner)
                db.add(record)
                await db.flush()
    except IntegrityError:
        winner = (
            await db.execute(
                select(MasterProfile).where(
                    MasterProfile.user_id == owner, MasterProfile.deleted_at.is_(None)
                )
            )
        ).scalar_one_or_none()
        if winner is None:
            raise
        logger.info(
            "create_profile_record: a concurrent request created %s's live profile "
            "first (id=%s) — re-read the winner (ADR-092 cl. 2)",
            owner,
            winner.id,
        )
        return winner
    logger.info(
        "commit_ops: created the first MasterProfile row (id=%s) — empty until "
        "the ops that accompany it land (ADR-063 clause 6 / #480 PR 8)",
        record.id,
    )
    return record


def _refloor_persisted_denials(profile: MasterProfileData) -> list[FieldChange]:
    """Invariant 2 — take back any vault skill a PERSISTED denial retracts.

    ADR-059 amended 2026-08-08 step 2; home ADR-063 clause 8(d). Until this, the
    floor only ever saw the denials the CURRENT turn declared
    (`enforce_stance`), so any later write through any door could re-introduce a
    skill the candidate had retracted, and nothing caught it before the next
    ledger rebuild — if one ever ran.

    **One instrument, not a second one** (design §3.2). `demote_ops_for_denials`
    is parameter-shaped and stays the single emission rule; the only change is
    that this caller feeds it the PERSISTED list off `metadata.denied_concepts`
    instead of the same-turn declarations its other caller passes. That input
    swap IS step 2, and it is what makes the ADR-059 #486 amendment clause (b)
    lockstep constraint hold by construction rather than by review.

    Its scope is INHERITED, never re-decided here: `confirmed` **skills** only
    (certifications and languages have no demote emission path — the
    reconciler's `denials` array carries no entity kind; recorded on #504).

    **The never-upgrade half stays read-side** (§3.3). The emitter matches
    declared-exact, longest-first — never the compound-containment branch — so a
    denial of "Tailwind CSS" never writes `denied` on the vault's bare "CSS".
    Containment still refuses the CLAIM at the ledger; it may not fabricate
    testimony in the vault. A fourth "floored-but-not-asserted" vault status was
    considered and rejected: a state with no testimony behind it is #486's own
    error one level down.

    **Release: none here** (§3.4). Nothing here deletes a `DeniedConcept`,
    un-demotes or consults an affirmation predicate. The one release is the
    candidate's `WithdrawDenial` (:data:`UN_DENIAL_INTAKE`, G-5), which removes
    the record BEFORE this runs.

    Mutates `profile` in place (through the shared applier) and returns the
    receipts, which the caller keeps OFF `changes` per invariant 7.
    """
    from applire.services.profile.reconcile.apply import _apply_demote_skill
    from applire.services.profile.reconcile.stance import demote_ops_for_denials

    metadata = profile.metadata
    persisted = [d.concept for d in (metadata.denied_concepts if metadata else []) if d.concept]
    if not persisted:
        return []

    refloored: list[FieldChange] = []
    for op in demote_ops_for_denials(profile, persisted):
        # THE shared applier, so a re-flooring and a `demote_skill` op write
        # byte-identically — including the idempotent skip on an entry that is
        # already `denied`, which is what keeps a repeated save from littering
        # the enrichment history.
        _apply_demote_skill(op, profile, refloored)
    if refloored:
        logger.info(
            "commit_ops: re-floored %d vault skill(s) against %d persisted "
            "denial(s) (ADR-059 step 2 / #480 invariant 2)",
            len(refloored),
            len(persisted),
        )
    return refloored


# Re-exported so a caller already importing this module's exception
# vocabulary (StaleEditError) gets both without reaching into
# reconcile.apply directly (ADR-063 amended 2026-08-28, #597). Defined in
# apply.py, not here — apply.py must not import commit.py, and commit.py
# already imports FROM apply.py (apply_ops, _ensure_loadable), so this is
# the cycle-free direction.
from applire.services.profile.reconcile.apply import VaultWriteRevertedError  # noqa: F401


class StaleEditError(Exception):
    """ADR-063 amended 2026-08-25 (E055 / JF-F-H1.6): an op carried the
    `updated_at` it was composed against and the profile has moved since.
    Raised BEFORE any op is applied — no receipt, no sweep, no change. Doors
    translate it (REST 409 with the current profile; MCP invalid_input)."""

    def __init__(self, current_updated_at: datetime, basis_updated_at: datetime) -> None:
        self.current_updated_at = current_updated_at
        self.basis_updated_at = basis_updated_at
        super().__init__(
            "stale_edit: the profile changed at "
            f"{current_updated_at.isoformat()} (edit was based on "
            f"{basis_updated_at.isoformat()}); re-read and retry"
        )


def _as_utc_instant(value: datetime) -> datetime:
    # SQLite hands back naive datetimes for a timezone=True column; the JSON
    # basis is aware. Compare instants, not representations.
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


class ProfileMovedDuringImportError(Exception):
    """ADR-063 amended 2026-12-23 (TF-5): an import's install found the profile
    changed since the import read it — a write that was already in flight when
    the import guard was entered. Raised BEFORE any op is applied; the import
    re-reads and merges once more (``services/profile._apply_merge``)."""

    error_code = "profile_changed"

    def __init__(self, profile_id: object | None = None) -> None:
        #: The row the import was merging into; ``None`` on a first import.
        #: The re-run must find the same row, or the profile was erased.
        self.profile_id = profile_id
        super().__init__(
            "profile_changed: the profile changed while the import was being merged"
        )


class ProfileErasedDuringImportError(Exception):
    """TF-5: the profile an import was merging into was deleted or tombstoned
    meanwhile (erasure, retention). NOT retried: a re-run would find no profile
    and create one from the file — the erased data back."""

    error_code = "profile_erased"

    def __init__(self) -> None:
        super().__init__("profile_erased: the profile was deleted while the import ran")


async def _fresh_state(db: AsyncSession, record: MasterProfile) -> datetime | None:
    """The row's ``updated_at`` as stored now; ``None`` when the row is gone or
    tombstoned. A column select, not the ORM row: the session's cached row is
    stale by construction (`expire_on_commit=False`, and a re-select returns the
    identity-mapped instance without refreshing it)."""
    row = (
        await db.execute(
            select(MasterProfile.updated_at, MasterProfile.deleted_at).where(
                MasterProfile.id == record.id
            )
        )
    ).one_or_none()
    if row is None or row.deleted_at is not None:
        return None
    return _as_utc_instant(row.updated_at)


async def _fresh_updated_at(db: AsyncSession, record: MasterProfile) -> datetime | None:
    return await _fresh_state(db, record)


async def _refuse_stale_basis(
    db: AsyncSession, ops: Sequence[CommitOp], record: MasterProfile
) -> None:
    """The lost-update check, opt-in per op: only ops that carry a basis are
    compared; `None` is every pre-E055 caller and stays last-write-wins.
    Compared with a FRESH read of the row (ADR-063 amended 2026-12-23)."""
    bases = [b for b in (getattr(op, "basis_updated_at", None) for op in ops if not isinstance(op, ApplyImportMerge)) if b is not None]
    if not bases:
        return
    current = await _fresh_updated_at(db, record)
    if current is None:
        # Fail closed: the row is gone or tombstoned since the door read it.
        raise LookupError("No profile found")
    for basis in bases:
        if current != _as_utc_instant(basis):
            raise StaleEditError(current, _as_utc_instant(basis))


async def _refuse_moved_import_basis(
    db: AsyncSession, ops: Sequence[CommitOp], record: MasterProfile | None
) -> None:
    """ADR-063 amended 2026-12-23 (TF-5): an import installs a profile merged
    from the state it read. If the row moved since (or appeared, on a first
    import), installing it would overwrite that change."""
    if any(isinstance(op, ApplyImportMerge) for op in ops):
        await refuse_if_erased(db)
    for op in ops:
        if not isinstance(op, ApplyImportMerge):
            continue
        if op.expects_no_profile:
            if record is not None:
                raise ProfileMovedDuringImportError()
        elif op.basis_updated_at is not None:
            fresh = await _fresh_state(db, record) if record is not None else None
            if fresh is None:
                raise ProfileErasedDuringImportError()
            if fresh != _as_utc_instant(op.basis_updated_at):
                raise ProfileMovedDuringImportError(record.id)


def _refloor_persisted_denied_status(
    profile: MasterProfileData,
    record: MasterProfile,
    released: set[str] | frozenset[str] = frozenset(),
) -> list[FieldChange]:
    """Invariant 2, second half (E055 / JF-F-H2.1, adversarial finding
    2026-08-26): a vault skill that is PERSISTED as ``denied`` stays denied
    through any section write — whether or not a ``DeniedConcept`` records
    why. `_refloor_persisted_denials` floors on `metadata.denied_concepts`;
    a skill whose ``status`` was set to ``denied`` by any other writer (a
    seeded profile, an import, a future un-denial reversal) had no floor at
    all, so a raw PATCH or an agent `update_profile` could re-confirm it
    with zero resistance. ADR-061: never-claim outranks claim; the only way
    out of ``denied`` is an explicit un-denial act (#506), never a section
    replace. Matched by id first, then by case-folded name; removal is still
    allowed (nothing to floor). Receipted, kept OFF ``changes`` (invariant 7).
    """
    before = (record.profile_json or {}).get("skills") or []
    denied_ids = {s.get("id") for s in before if isinstance(s, dict) and s.get("status") == "denied" and s.get("id")}
    denied_names = {
        (s.get("name") or "").casefold().strip()
        for s in before
        if isinstance(s, dict) and s.get("status") == "denied" and s.get("name")
    }
    if not denied_ids and not denied_names:
        return []
    receipts: list[FieldChange] = []
    for skill in profile.skills:
        if skill.status == "denied":
            continue
        if skill.id in released:
            # G-5 (ADR-059 amended 2026-10-24) — released by THIS batch's
            # explicit un-denial act (`WithdrawDenial`), the one exit.
            continue
        if skill.id in denied_ids or skill.name.casefold().strip() in denied_names:
            # Per ENTRY, not via the name-keyed demote applier: that one
            # returns after the first name match, so a namesake added next to
            # the floored entry would slip through. Same receipt shape.
            old = skill.status
            skill.status = "denied"
            receipts.append(
                FieldChange(
                    section="skills",
                    field="status",
                    action="updated",
                    old_value=old,
                    new_value="denied",
                    rationale=(
                        f"Retracted: {skill.name} stays denied — its persisted status was "
                        "denied and a section write may not lift a denial (ADR-061; "
                        "un-denial is an explicit act). The entry and its history are kept."
                    ),
                )
            )
    if receipts:
        logger.info(
            "commit_ops: re-floored %d skill(s) whose PERSISTED status was denied (invariant 2b)",
            len(receipts),
        )
    return receipts


def _parked_identity(value: object) -> str:
    """A stable, hashable identity string for an arbitrary parked-item value.

    Conflict values are `Any` (str, dict, list), so they cannot go straight into
    a set. JSON with sorted keys is order-insensitive for dicts and cheap."""
    return json.dumps(value, sort_keys=True, default=str)


def _confirmation_key(confirmation: PendingConfirmation) -> tuple:
    return (confirmation.question.strip().casefold(), tuple(confirmation.options))


def _conflict_key(conflict: Conflict) -> tuple:
    return (
        conflict.section,
        conflict.field,
        _parked_identity(conflict.existing_value),
        _parked_identity(conflict.incoming_value),
    )



async def commit_ops(
    db: AsyncSession,
    ops: Sequence[CommitOp],
    provenance: CommitProvenance,
    *,
    record: MasterProfile | None = None,
    grounding: TurnGrounding | None = None,
    snapshot: SnapshotClass | None = None,
    ambiguities: Sequence[RequestConfirmation] = (),
    enrichment: EnrichPolicy = EnrichPolicy.DETERMINISTIC,
    user_confirmed_skill: UserConfirmedSkill | None = None,
    user_confirmed_engagement: UserConfirmedEngagement | None = None,
    turn_text: str = "",
    empty_reason: str | None = None,
    llm_provider: "LLMProvider | None" = None,
    embedding_provider: "EmbeddingProvider | None" = None,
    user_id: uuid.UUID | None = None,
    restated: Sequence[RestatedReceipt] = (),
) -> CommitResult:
    """Apply `ops` to the Master Profile and persist the result. One write path.

    Args:
        db: the session. **Flushed, never committed** — the caller owns the
            transaction.
        ops: the typed intent. Model-emittable ops (`ReconcileOp`) and
            adapter-only ops (`DecisionOp`) both belong here; the union split
            lives in `reconcile/ops.py`.
        provenance: source / intake / session / actor for the receipt.
        record: the profile row to write. `None` resolves the latest, and
            CREATES the first one if the vault is empty (#480 PR 8 — the
            contract used to be `LookupError`). Every door that wants "refuse
            when there is no profile" keeps its own check before calling, which
            is where that refusal has always lived and what the doors' own
            `LookupError` messages still say.
        grounding: the turn text and its denial verdict, for turn-based
            intakes. `None` = a direct act (§7.4).
        snapshot: ADR-042 snapshot class. `MERGE` captures the pre-op
            `profile_json` keyed to this write's enrichment record — import
            intakes only. `None` (every other intake) is a no-op; widening is
            blocked (ADR-063 amendment (5) / #339).
        ambiguities: engine-level `RequestConfirmation`s parked alongside the
            applier's own. Parking is UNCONDITIONAL since #480 PR 5 — see the
            note at the park site.
        enrichment: which half of the skill enrichment to run.
        turn_text: founder ruling M-1c — the candidate's own words behind this
            batch, threaded to `apply_ops` for the no-write witness. Empty for a
            batch with no single human utterance behind it (an import merge, a
            resolution turn), which switches the witness off.
        empty_reason: ruling M5.1.4 — `ReconcileResult.empty_reason`, threaded to
            `apply_ops` so the no-write receipt carries the model's own reason.
            `None` for every intake without a reconcile call behind it, and for
            a model that did not answer: both fall back to the `no_write` copy.
        user_confirmed_engagement: founder ruling V-5 — the same capability for
            a parked WORK / PROJECT / VOLUNTEER near-dupe confirmation. See
            :class:`UserConfirmedEngagement`.
        user_confirmed_skill: #480 PR 7 — the candidate's answer to a parked
            skill-dedupe confirmation, waiving the stateless containment guard
            for the ONE `UpsertSkill` it names (#187). A CALL-PATH capability
            rather than an op field, so the model cannot reach it: never widen
            an op the model emits with a more powerful parameter (ADR-063
            clause 1). See `apply.UserConfirmedSkill`.
        llm_provider: when supplied (and `enrichment` is `DETERMINISTIC`), the
            phase-2 LLM duration estimate is layered ON TOP of the deterministic
            pass for skills no dated role could date. `None` runs the
            deterministic half alone — never nothing. This is the #337 split
            expressed as one parameter: the deterministic half is an invariant,
            the LLM half is an enhancement, and no door may lose the former by
            omitting a provider.
        embedding_provider: `None` leaves `master_profiles.embedding` stale and
            says so once (§7.2).
        restated: D-17 (Hazelnut build 5) — new bullets a turn-based door held
            back BEFORE this call because they restate a held one
            (``restatement.hold_back_restatements``). They wrote nothing; the
            receipts ride on the enrichment record next to the import's own.

    Raises:
        NotImplementedError: an unhandled `SnapshotClass`, or an
            `UN_DENIAL_INTAKE` batch that is not purely `WithdrawDenial`, or a
            `WithdrawDenial` outside that intake (G-5, ADR-059 amended 2026-10-24).
    """
    # Lazy: applire.services.profile imports this package's siblings.
    from applire.services.profile import _compute_embedding, _get_latest
    from applire.services.profile.snapshots import capture_pre_merge_snapshot
    from applire.services.profile.owner import resolve_owner

    # G-5 (ADR-059 amended 2026-10-24) — the reserved seam is OPEN, for exactly
    # one act: the un-denial intake carries `WithdrawDenial` ops and nothing
    # else, and a `WithdrawDenial` arrives through no other intake. Refused
    # before anything is read or written, so no half of a mixed batch lands.
    # (The second sanctioned route — the candidate's `cv_holds` answer to a
    # parked "Stimmt deine frühere Angabe noch?" item — runs inside the
    # adapter-only `ResolveConfirmation` and never reaches this check.)
    # GB-22: the restore of a confirmed "nie mit X gearbeitet" is the same act
    # (the G-5 withdrawal plus the technologies the answer took out) and rides
    # the same intake, and no other.
    from applire.services.profile.reconcile.ops import RestoreDenialCheck, WithdrawDenial

    withdraws = [op for op in ops if isinstance(op, (WithdrawDenial, RestoreDenialCheck))]
    if provenance.intake == UN_DENIAL_INTAKE:
        if not ops or len(withdraws) != len(ops) or grounding is not None:
            raise NotImplementedError(
                "the un-denial intake carries WithdrawDenial ops only (ADR-059 "
                "amended 2026-10-24, building #506's explicit correction act); "
                "an ordinary write may never ride it."
            )
    elif withdraws:
        raise NotImplementedError(
            "WithdrawDenial is the candidate's explicit un-denial act and travels "
            "only through the un-denial intake (ADR-059 amended 2026-10-24)."
        )

    if snapshot is not None and snapshot is not SnapshotClass.MERGE:  # pragma: no cover
        raise NotImplementedError(
            f"commit_ops captures no {snapshot!r} snapshot — `MERGE` is the only "
            "class, and widening coverage beyond the import writers stays "
            "blocked behind #339 (ADR-063 amendment (5)). Failing loudly rather "
            "than silently not capturing."
        )

    if record is None:
        record = await _get_latest(db, user_id)
    # ADR-063 amended 2026-12-23 (TF-5): no other write to a profile while an
    # import runs for it. Before anything is read into the batch or written.
    refuse_if_importing(record.user_id if record is not None else resolve_owner(user_id))
    await _refuse_moved_import_basis(db, ops, record)
    if record is not None:
        await _refuse_stale_basis(db, ops, record)
    if record is None:
        # #480 PR 8 — CREATION is the committer's act too. The three sites that
        # used to construct the row themselves (both first-import writers and
        # the Mode-B stub) are why the clause-6 guard could not go strict: a
        # keyword-argument constructor fires the setter, unauthorised. Creating
        # it here means a first import is an ordinary write of the invariant
        # set — the trail, the completeness recompute, both clocks and the
        # write token — instead of a hand-rolled one that happened to look
        # similar. Doors that must REFUSE an empty vault keep their own check
        # before calling; none of them reaches this line.
        record = await create_profile_record(db, user_id)

    # The exact bytes an ADR-042 undo restores: the profile as it stands BEFORE
    # any op is applied. Bound here, at the top, so nothing downstream can
    # quietly redefine what "pre-merge" means; the DB row is only written at the
    # very end, so this reference stays the pre-op state throughout. On a
    # creation it is `{}` — and no creation intake passes `snapshot`, because a
    # restore point to an empty vault restores nothing.
    pre_op_json = record.profile_json

    current = MasterProfileData.model_validate(record.profile_json)
    if current.metadata is None:
        current.metadata = ProfileMetadata(
            completeness_score=current.calculate_completeness()
        )

    # ── Invariant 1 — apply_ops is the only path from intent to state ────────
    applied = apply_ops(
        current,
        list(ops),
        provenance.source,
        user_confirmed_skill=user_confirmed_skill,
        user_confirmed_engagement=user_confirmed_engagement,
        turn_text=turn_text,
        empty_reason=empty_reason,
    )
    profile = applied.profile
    if profile.metadata is None:  # apply never strips metadata; belt & braces
        profile.metadata = ProfileMetadata()

    now = datetime.now(timezone.utc)

    # Parked asks and disputes land on the vault's own channels. Order matches
    # the bridges': engine ambiguities first, then the applier's own.
    confirmations = [
        _to_pending_confirmation(a, source=provenance.source)
        for a in list(ambiguities) + list(applied.pending_confirmations)
    ]
    # UNCONDITIONAL since #480 PR 5. It was briefly a `park_confirmations`
    # parameter, because a durable park is only safe where a durable CLEAR
    # exists: the interview resolves its own asks in session state (#187) and
    # touched no metadata, so parking an interview turn's asks would have let a
    # LATER session re-ask something the candidate had already answered.
    # `ResolveConfirmation` is that clear, and the interview's in-session path
    # now goes through it — so park and clear are one lifecycle again, and an
    # ask outliving the session that raised it is the POINT rather than a bug.
    # 788:L29 (A-4, Hazelnut build 2) — a RETRY of the same turn (an agent
    # re-sending `submit_claims`/`submit_testimony`/`resolve_gap`, an interview
    # answer re-posted after a timeout) parked the same question a second time:
    # this used to extend unconditionally, while the import doors already
    # dedupe through `_surviving_parked_items`. Same key, same rule: an incoming
    # item equal to an UNRESOLVED parked one is the same open question and is
    # not parked twice. A resolved one does not block a fresh ask. A
    # paraphrased re-ask has another key and is still parked (a judgement,
    # ADR-062 — collector line).
    open_confirmations = {
        _confirmation_key(c)
        for c in profile.metadata.pending_confirmations
        if not getattr(c, "resolved", False)
    }
    for c in confirmations:
        key = _confirmation_key(c)
        if key in open_confirmations:
            continue
        open_confirmations.add(key)
        profile.metadata.pending_confirmations.append(c)
    # Disputes park the same way; `ResolveField` closes them.
    open_conflicts = {
        _conflict_key(c) for c in profile.metadata.pending_conflicts if not c.resolved
    }
    for c in applied.conflicts:
        key = _conflict_key(c)
        if key in open_conflicts:
            continue
        open_conflicts.add(key)
        profile.metadata.pending_conflicts.append(c)

    # ADR-059 — the reconciler's own denial verdict is persisted whether or not
    # the turn also applied real ops. A denial-only turn must not go unrecorded.
    #
    # #480 PR 7 — the applier's own denial-channel receipts (the two ADR-064
    # bookkeeping acts) join them here rather than on `changes`. Both are
    # statements ABOUT a denial, so they share `record_denials`' receipt
    # channel and invariant 7's separation applies to them identically.
    denial_changes: list[FieldChange] = list(applied.denials)
    if grounding is not None and grounding.denials:
        denial_changes.extend(
            record_denials(
                profile.metadata,
                list(grounding.denials),
                statement=grounding.text,
                source=provenance.source,
                when=now,
                named_only=provenance.intake == CLOSED_NO_INTAKE,
            )
        )
    # FS-7 / G-5 (ADR-059 amended 2026-10-24) — a recorded denial the candidate's
    # own CV contradicts (head-noun scope or the literal term) parks ONE Health
    # question, never twice. Every intake: a new denial meets the CV here, and a
    # new import meets the old denials here. No vault write besides the question.
    post_op_json = profile.model_dump(mode="json")
    park_denial_scope_confirmations(profile.metadata, post_op_json, pre_op_json, when=now)
    # A-1 heal (RULING A-1 = B / A-2 = A, 2026-11-04) — a denial an offered
    # "not yet in my profile" choice minted before G-3 parks ONE question per
    # statement; the 0086 data migration parks the same item at upgrade.
    park_offered_choice_confirmations(profile.metadata, post_op_json, denial_changes)

    # ── Invariant 2 — the persisted-denial re-floor ──────────────────────────
    # It runs HERE, after the ops land and before the assignment, so it sees the
    # post-op profile including the denial `record_denials` just wrote above.
    refloored = _refloor_persisted_denials(profile)
    # G-5 — the one exit from `denied`: a skill this batch's WithdrawDenial
    # released (receipted on the denial channel) is exempt from the
    # persisted-status floor; every other skill is floored as before.
    from applire.services.profile.reconcile.apply import withdrawn_skill_ids

    refloored += _refloor_persisted_denied_status(
        profile, record, released=withdrawn_skill_ids(denial_changes)
    )

    # GB-22 (family 9) — a recorded "no" the same profile contradicts (a
    # claimable skill or a technology names it) parks ONE "Bist Du sicher?"
    # question, never twice (after the floors, so it reads the skills as they
    # land); migration 0095 parks the same item at upgrade.
    from applire.services.profile.reconcile.denial_check import park_contradicted

    park_contradicted(profile.metadata, profile, source=provenance.source)

    # ── Invariant 6 — deterministic skill enrichment (policy-gated) ──────────
    # `enrich_skills` IS the deterministic pass plus the LLM estimate for the
    # skills it could not date, so a provider layers phase 2 on top rather than
    # replacing phase 1 — the property #337 fixed and ADR-058 clause 2 requires.
    if enrichment is EnrichPolicy.DETERMINISTIC:
        metadata = profile.metadata
        if llm_provider is not None:
            profile = await enrich_skills(profile, llm_provider)
        else:
            profile = enrich_skills_deterministic(profile)
        profile.metadata = metadata

    # ── Invariant 3 + 7 — the trail is unconditional; the receipt is separate ─
    receipt_changes = (
        list(applied.changes) + denial_changes + list(applied.demotions) + refloored
    )
    enrichment_record = EnrichmentRecord(
        timestamp=now,
        source=provenance.source,
        source_session_id=provenance.session_id,
        document_id=provenance.document_id,
        document_kind=provenance.document_kind,
        changes=receipt_changes,
        # US161 (ADR-041 amended) — merge statistics ride out of the applier
        # because only an import intake can compute them (`ApplyImportMerge`);
        # `None` for every other batch, which is what the field already means.
        reconciliation=applied.reconciliation,
        # #615 (ADR-063 amended 2026-08-28, second entry) — the SAME merge's
        # carried-predicate facts, riding the identical path as `reconciliation`
        # above; empty for every non-import batch.
        not_applied=applied.not_applied,
        # #707 (ADR-046/ADR-063 amended 2026-09-16) — the `match_existing`
        # bindings of the same batch; a receipt for something that did NOT
        # write, kept off `changes` on purpose (see `MatchReceipt`).
        matched=applied.matched,
        restated=[*applied.restated, *restated],  # D-B3V6, D-17
        kept_separate=applied.kept_separate,  # FS-6
        # 783:L41 (ADR-021/ADR-063 amended 2026-10-20) — the import's
        # extraction review outcome; `None` for every non-import batch.
        extraction_review=applied.extraction_review,
        # #853 shape 1 (GARH) — a refused denial leaves its trace on the turn.
        refused_denials=[
            RefusedDenial(concept=c.strip(), reason=refusal_reason(grounding.text))
            for c in dict.fromkeys(grounding.refused_denials if grounding is not None else ())
            if isinstance(c, str) and c.strip()
        ],
        # #854 — a refused bullet conflict leaves its trace on the turn.
        refused_conflicts=[
            RefusedConflict(
                entity_id=getattr(c, "target", None),
                field=str(getattr(c, "field", "")),
                existing=str(getattr(c, "existing", "") or ""),
                incoming=str(getattr(c, "incoming", "") or ""),
            )
            for c in (grounding.refused_conflicts if grounding is not None else ())
        ],
    )
    profile.metadata.enrichment_history.append(enrichment_record)

    # ── Invariants 4 + 5 — completeness and the clocks ───────────────────────
    completeness = profile.calculate_completeness()
    profile.metadata.completeness_score = completeness
    profile.metadata.last_updated = now

    # ── Invariant 8 — the last gate before assignment ────────────────────────
    # `apply_ops` already round-trips its own output; everything above mutates
    # metadata afterwards, so the guarantee is re-established here. ADR-063
    # amended 2026-08-28 (#597): this now RAISES `VaultWriteRevertedError`
    # rather than silently falling back to `applied.profile` — the silent
    # fallback was itself the defect (the enrichment record two blocks up,
    # the denial re-floor, the receipt lists were all already built from the
    # ops this gate is about to discard, and nothing downstream re-checked
    # them). A raise here — like `apply_ops`'s own inner gate one stage
    # down — GUARANTEES the snapshot below, the `record.profile_json`
    # assignment, the flush and the fact-pin sweep can never run for a
    # reverted turn; a caller re-deriving "did this actually revert?" from a
    # sentinel comparison could not offer that guarantee.
    final = _ensure_loadable(
        profile,
        stage="commit",
        op_types=[type(op).__name__ for op in ops],
        source=provenance.source,
    )

    # ── The ADR-042 pre-merge snapshot (import intakes only) ─────────────────
    # Captured BEFORE the row is overwritten and keyed to THIS write's
    # enrichment record, so `undo_last_merge` can both restore the pre-import
    # state and tell whether that merge is still the profile's head. Same
    # coverage and same class as the import writers captured inline before PR 2
    # — the omission everywhere else is now a parameter that says so.
    if snapshot is SnapshotClass.MERGE:
        await capture_pre_merge_snapshot(
            db,
            profile_id=record.id,
            profile_json=pre_op_json,
            enrichment_record_id=enrichment_record.id,
        )

    payload = final.model_dump(mode="json")
    with authorized_profile_write():
        record.profile_json = payload
        record.updated_at = now
        if embedding_provider is not None:
            record.embedding = await _compute_embedding(payload, embedding_provider)
        else:
            _log_embedding_staleness_once()
        # Flush, NOT commit — the caller owns the transaction.
        await db.flush()

    # ── ADR-077 clause 7 / SF-PIN.4: the fact-pin staleness sweep ────────────
    # Same seam as the denial re-floor: every vault write re-verifies the fact
    # pins immediately, whatever door it came through. A pin whose quote no
    # longer resolves (or whose entry lost claimability) is marked stale on
    # the application row IN THIS TRANSACTION — excluded and surfaced, never
    # deleted. Only the vault owner's applications (ADR-092 cl. 1).
    await _sweep_fact_pins(db, final, owner_id=record.user_id)

    logger.debug(
        "commit_ops: %d op(s) via %s/%s (grounded=%s) → %d change(s), %d denial(s), "
        "%d demotion(s), %d re-floored",
        len(ops),
        provenance.source,
        provenance.intake,
        grounding is not None,
        len(applied.changes),
        len(denial_changes),
        len(applied.demotions),
        len(refloored),
    )

    return CommitResult(
        record=record,
        profile=final,
        changes=list(applied.changes),
        denials=denial_changes,
        demotions=list(applied.demotions),
        refloored=refloored,
        conflicts=list(applied.conflicts),
        pending_confirmations=confirmations,
        enrichment_record=enrichment_record,
        completeness=completeness,
    )


# ─── ADR-077 clause 1: one-time entry-id backfill ────────────────────────────
# The five previously id-less vault types (Skill, Certification,
# EducationEntry, Language, Publication) mint ids via default_factory — which
# regenerates on every parse until the value is WRITTEN BACK (SF-PIN.8). This
# is that write: it lives here because commit.py is the single authorized
# vault write path (the deleted migrate.py runner is the precedent for why a
# standalone script is not allowed to do this). Idempotent — a profile whose
# entries all carry ids is never rewritten; `updated_at` is deliberately NOT
# moved (a mechanical backfill must not reset the GDPR inactivity clock).

_ID_BACKFILL_SECTIONS: tuple[str, ...] = (
    "skills",
    "certifications",
    "education",
    "languages",
    "publications",
)


def _needs_entry_id_backfill(blob: object) -> bool:
    if not isinstance(blob, dict):
        return False
    for section in _ID_BACKFILL_SECTIONS:
        for entry in blob.get(section) or []:
            if isinstance(entry, dict) and not entry.get("id"):
                return True
    return False


async def backfill_entry_ids(db: AsyncSession) -> int:
    """Write minted entry ids back into every profile that lacks them.

    Returns the number of profiles rewritten. Flush, not commit — the caller
    (the startup hook) owns the transaction, like every commit_ops caller.
    """
    from sqlalchemy import select

    result = await db.execute(
        select(MasterProfile).where(MasterProfile.deleted_at.is_(None))
    )
    rewritten = 0
    for record in result.scalars():
        if not _needs_entry_id_backfill(record.profile_json):
            continue
        # model_validate mints ids only where the blob has none and keeps
        # existing ones verbatim; the dump persists exactly those values.
        profile = MasterProfileData.model_validate(record.profile_json)
        with authorized_profile_write():
            record.profile_json = profile.model_dump(mode="json")
            await db.flush()
        rewritten += 1
        logger.info(
            "backfill_entry_ids (ADR-077): wrote persisted entry ids for "
            "profile %s",
            record.id,
        )
    return rewritten


async def _sweep_fact_pins(
    db: AsyncSession, profile: MasterProfileData, *, owner_id: uuid.UUID | None = None
) -> None:
    """Re-verify every application's fact pins against the just-written vault.

    Fail-safe: the vault write is this transaction's purpose — a sweep failure
    (e.g. a partial test schema without the applications table) is logged and
    swallowed, never allowed to fail the write. The degraded path is honest:
    generation-start re-verification (ADR-077 clause 7) recomputes staleness
    before any pin reaches a document.
    """
    from sqlalchemy import select

    from applire.models.application import Application
    from applire.services.fact_pins import load_pins, refresh_pin_staleness

    try:
        # SAVEPOINT, not a bare try: on PostgreSQL a failed statement aborts
        # the whole transaction — a swallowed error without the savepoint
        # would silently lose the vault write this transaction exists for.
        async with db.begin_nested():
            result = await db.execute(
                select(Application).where(
                    # ADR-092 cl. 1 / ADR-063: only the vault OWNER's pins are
                    # re-verified against this vault — another user's pins
                    # point at another vault.
                    Application.user_id == owner_id,
                    Application.deleted_at.is_(None),
                    Application.pinned_facts.isnot(None),
                )
            )
            for app_row in result.scalars():
                pins = load_pins(app_row)
                if not pins:
                    continue
                refreshed, changed = refresh_pin_staleness(pins, profile)
                if changed:
                    app_row.pinned_facts = [
                        p.model_dump(mode="json") for p in refreshed
                    ]
                    await db.flush()
                    logger.info(
                        "fact-pin sweep (ADR-077): staleness moved on "
                        "application %s (%d stale of %d)",
                        app_row.id,
                        sum(1 for p in refreshed if p.stale),
                        len(refreshed),
                    )
    except Exception as exc:
        logger.error(
            "fact-pin sweep skipped — query/write failed (ADR-077 fail-safe; "
            "generation-start re-verify remains the backstop): %s",
            type(exc).__name__,
        )
        clog.debug(
            "fact-pin sweep skipped — query/write failed (ADR-077 fail-safe; "
            "generation-start re-verify remains the backstop)",
            exc_info=True,
        )
