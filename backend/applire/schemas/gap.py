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

import logging
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from applire.schemas.gap_cluster import GapClusterSchema
from applire.content_log import content_logger
from applire.content_log import label

logger = logging.getLogger(__name__)
clog = content_logger(__name__)


class RequirementBreakdownItem(BaseModel):
    requirement: str
    source: str  # "required" | "nice_to_have"
    status: str  # "direct" | "partial" | "gap" (=unknown) | "denied" (ADR-048 am. 2026-07-27)
    slot: float
    earned: float
    reason: str = ""


class LedgerBacking(BaseModel):
    """ADR-100 cl. 4 — the verbatim profile span a claimable row stands on.

    ``quote`` is the candidate's OWN profile text, copied character for
    character by the gap classifier and verified by the floor
    (``citation.quote_in_vault``); ``unit_path`` is the vault unit it resolves
    in at the last floor run; ``instrument`` names the arm that stamped it.
    """

    quote: str
    unit_path: str | None = None
    instrument: str | None = None


class KeywordLedgerEntry(BaseModel):
    """One JD expectation in the Keyword Ledger (ADR-048, E037)."""

    concept: str
    surface_forms: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)  # required | nice_to_have | keyword
    fit_weight: float  # 1.0 required / 0.5 nice_to_have / 0.0 keyword-only
    status: str  # "direct" | "partial" | "gap" (=unknown) | "denied" (ADR-048 am. 2026-07-27)
    evidence: str = ""
    claimable: bool
    # #260 — pre-generation keyword-liability check: is this concept
    # substantiated by a NARRATIVE somewhere in the vault (a work/project
    # bullet, an achievement, a signature story) — never just the bare
    # skills list. Defaults True so a legacy row persisted before #260 (no
    # key at all) is never mistaken for a liability.
    narrative_backed: bool = True
    # ADR-064 — mirrors DeniedConcept.denial_level (the durable home is
    # ProfileMetadata.denied_concepts; this is the ledger's read-only mirror,
    # rewritten by _enforce_denial_stance on every rebuild). None whenever
    # status != "denied": a direct/partial/gap entry was never denied at any
    # level. Never independently settable to a meaningful value on a
    # non-denied entry — see the invariant enforced below.
    denial_level: Literal["direct", "partial"] | None = None
    # ADR-048 amended 2026-07-27 / 2026-08-13 — WHAT makes this entry `partial`:
    # the profile's own name for the DIFFERENT capability standing in for the JD's
    # term (the posting asks for TOGAF, the profile has arc42). Present iff the
    # row is claimable AND status == "partial" (the lifecycle invariant; see
    # keyword_ledger.is_positioning_only).
    #
    # Added to this schema 2026-08-13, and it is a fix, not an extension:
    # `services/gap.py`'s `_LEDGER_PUBLISHABLE_KEYS` has listed the field as
    # publishable since ADR-048, but this model declared neither the field nor
    # `extra="allow"` — so `GapAnalysisResponse.model_validate(...)` silently
    # stripped it from EVERY API response, on every status. An allowlist a schema
    # below it defeats is a control that cannot fire; the agent channel and the
    # frontend have never once seen the field the ledger works to compute.
    adjacent_evidence: str | None = None
    # ADR-069 — the bar facet of a quantified scope requirement (team size,
    # budget): {kind, value, value_max, comparator, quote, level,
    # candidate_values, cited_entry, attested}. ``attested`` (ADR-070) is the
    # code-verified {entry, quote, unit} citation of vault prose bearing on the
    # bar — the only material render_scope_positioning_block delivers to the
    # writers. None on every ordinary concept entry.
    # A bar-carrying entry is EXEMPT from all coverage machinery by predicate
    # (keyword_ledger.is_scope_entry) and its status moves only via the
    # gap-analysis judgement seam or elicited testimony — never via literal
    # corpus presence.
    bar: dict | None = None
    # #525 — the position(s) whose vault evidence carries this concept, as
    # employer names in the profile's own work-experience order. A deterministic
    # vault lookup (keyword_ledger.annotate_evidence_owners), the term twin of
    # letter_figure_guard's FIGURE ownership facts. Absent/empty means no
    # position in particular owns it (summary, skills, education) or the vault
    # does not carry it — never "the owner is unknown".
    #
    # Declared here for the reason the `adjacent_evidence` comment above
    # records: an undeclared key is silently stripped from every API response
    # by `GapAnalysisResponse.model_validate`, so an ownership fact the ledger
    # computes would never reach the agent channel or the frontend.
    evidence_owners: list[str] = Field(default_factory=list)
    # #415 (Nougat build 3, ADR-048 amended 2026-09-13, ruling W-4b) — the
    # posting's own qualifying sentence for a coarse concept, verbatim from the
    # JD text (keyword_ledger.build_keyword_ledger, jd_text=…), so the writer's
    # input view names WHICH evidence answers the requirement. Absent when the
    # posting carries no sentence containing the concept verbatim.
    #
    # Declared here for the reason the `adjacent_evidence` comment records —
    # the 2026-09-13 delivery run persisted it on 21 of 42 entries and the API
    # published it on 0 of 42, because an undeclared key is stripped by
    # `GapAnalysisResponse.model_validate` on every response.
    jd_phrase: str | None = None
    # R2-8 (ADR-089 cl. 5 amended 2026-12-26): the grade this row had until its old grade,
    # set by a word match, failed its check. Gone at the next comparison.
    regraded_from: Literal["direct", "partial"] | None = None
    # G-4 (founder, Hazelnut build 4; ADR-095: additive) — DERIVED, never read
    # from a stored row: True on a row the ADR-059 containment floor wrote
    # (keyword_ledger.is_denial_floored). Surfaces count it in the declined
    # bucket ("ruled out by your answer"), never as an open requirement; the
    # floor itself (no credit, never claimed) is unchanged.
    floored_by_denial: bool = False
    # ADR-100 M-3 / Agent #788 — the row's verified backing quote (the person's
    # own profile text) and the unit it resolves in. Declared for the reason the
    # `adjacent_evidence` comment records: an undeclared key is stripped by
    # `GapAnalysisResponse.model_validate`, so the 11-04 E2E run's agent saw no
    # `backing` on any row while the DB carried it on every claimable one.
    # ``None`` on a row the floor did not back by a verifiable quote.
    backing: LedgerBacking | None = None

    @field_validator("backing", mode="before")
    @classmethod
    def _malformed_backing_reads_absent(cls, value: object) -> object:
        """A persisted-read path (like ``denial_level`` below): a stored
        ``backing`` without a usable quote reads as absent, never as a 500."""
        if value is None:
            return None
        if not isinstance(value, dict):
            return None
        quote = value.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            return None
        return {
            "quote": quote,
            "unit_path": value.get("unit_path") if isinstance(value.get("unit_path"), str) else None,
            "instrument": value.get("instrument") if isinstance(value.get("instrument"), str) else None,
        }

    @model_validator(mode="after")
    def _publish_only_a_floor_verified_backing(self) -> "KeywordLedgerEntry":
        """Only the floor's stamp is evidence: a claimable row whose quote resolved
        (``unit_path`` set by ``_stamp_backing``). An unclaimable row (an aim-only
        row keeps the classifier's raw, unverified quote) or a pathless one reads
        as ``None`` — never handed to an agent as the person's evidence."""
        if self.backing is not None and (not self.claimable or not self.backing.unit_path):
            self.backing = None
        return self

    @model_validator(mode="after")
    def _derive_floored_by_denial(self) -> "KeywordLedgerEntry":
        from applire.services.keyword_ledger import is_denial_floored

        self.floored_by_denial = is_denial_floored(
            {"status": self.status, "evidence": self.evidence}
        )
        return self

    @model_validator(mode="after")
    def _denial_level_only_when_denied(self) -> "KeywordLedgerEntry":
        """M2 finding-fix (2026-07-29): a raising validator on a
        PERSISTED-READ path (this schema validates `GapAnalysis.keyword_ledger`
        rows coming back OUT of the database) means any future write path that
        ever produces this inconsistency takes down every GET of that gap
        analysis with a 500 — no production path does today, but every OTHER
        back-compat concern in this schema degrades instead (`narrative_backed`
        defaults True for a legacy row with no key at all). Match that: drop
        the inconsistent `denial_level` and log a warning so the anomaly is
        observable without taking the endpoint down.
        """
        if self.denial_level is not None and self.status != "denied":
            logger.warning(
                "KeywordLedgerEntry: dropping inconsistent denial_level=%r — "
                "status=%r is not 'denied' (denial_level may only "
                "be set alongside status == 'denied')",
                label(self.denial_level), label(self.status),
            )
            clog.debug(
                "KeywordLedgerEntry: dropping inconsistent denial_level=%r on "
                "concept=%r — status=%r is not 'denied' (denial_level may only "
                "be set alongside status == 'denied')",
                self.denial_level, self.concept, self.status,
            )
            self.denial_level = None
        return self


def _asked_cluster_concepts(clusters) -> set[str]:
    """R2-6 (5): the concepts (casefolded) of every gap cluster the interview asked
    about (``outcome.asked > 0``) or recorded a decline on — its open members, its
    JD skills, and what it covered or declined."""
    out: set[str] = set()
    for c in clusters or []:
        outcome = getattr(c, "outcome", None)
        if outcome is None:
            continue
        declined = list(getattr(outcome, "declined", None) or [])
        if not (getattr(outcome, "asked", 0) or 0) and not declined:
            continue
        for name in [
            *(getattr(c, "gaps", None) or []),
            *(getattr(c, "jd_skills", None) or []),
            *(getattr(outcome, "covered", None) or []),
            *declined,
        ]:
            if isinstance(name, str) and name.strip():
                out.add(name.strip().casefold())
    return out


class GapAnalysisResponse(BaseModel):
    id: uuid.UUID
    job_analysis_id: uuid.UUID
    profile_id: uuid.UUID
    match_score: float | None = Field(default=None, ge=0.0, le=1.0)
    critical_gaps: list[str]
    minor_gaps: list[str]
    strengths: list[str]
    keyword_gaps: list[str]
    category_a: list[str] = Field(default_factory=list)
    category_b: list[str] = Field(default_factory=list)
    category_c: list[str] = Field(default_factory=list)
    keyword_ledger: list[KeywordLedgerEntry] = Field(default_factory=list)
    gap_clusters: list[GapClusterSchema] = Field(default_factory=list)
    requirement_breakdown: list[RequirementBreakdownItem] = Field(default_factory=list)
    # #260 — derived, never independently settable: every keyword_ledger entry
    # that is a JD hard requirement, claimable (will be echoed by the
    # generator), but carries no narrative evidence anywhere in the vault.
    # Populated by `_derive_keyword_liabilities` below from `keyword_ledger`
    # itself, so it can never drift from the ledger it summarises — one
    # source, read on the SAME response the gaps page and the `analyze_gaps`
    # MCP tool already return (no new endpoint/tool for agent-door parity).
    keyword_liabilities: list[KeywordLedgerEntry] = Field(default_factory=list)
    # ADR-074 (#526) — derived, never independently settable: every JD HARD
    # requirement Applire holds nothing on and never asked the candidate about
    # (not claimable, no evidence, no adjacent capability, no stated limit).
    # Such a requirement has no truthful expression in a cover letter, so it is
    # excluded from generation and told to the CANDIDATE instead — as a fact
    # about US ("you were never asked"), never as a deficiency in them.
    #
    # Scoped per APPLICATION and DERIVED rather than snapshotted onto a
    # generated document: the state belongs to the (job, gap analysis) pair and
    # exists before any document does. Deriving it here means it cannot drift
    # past a post-interview recompute, and it disappears by itself once the
    # candidate is asked and answers. Same #260 `keyword_liabilities` pattern —
    # one source, read on the SAME response the gaps page and the `analyze_gaps`
    # MCP tool already return, so no new endpoint and no new tool (ADR-056 §4).
    unasked_requirements: list[KeywordLedgerEntry] = Field(default_factory=list)
    # ADR-090 clause 8 — derived at response time, never persisted: the
    # profile's gap-relevant part changed after this analysis was computed.
    # The gap analysis never re-runs by itself on such a change; the gap view
    # shows "your profile changed since this check" with a re-check instead.
    # Always False on a response that was just computed (analyze_gaps, the
    # refresh door): the computation IS the check. Set by the read route
    # (GET /api/job/{id}/gaps) through services.gap.stored_analysis_inputs_changed.
    inputs_changed: bool = False
    # R2-8 — derived from ``regraded_from``: the requirements this comparison lowered because
    # nothing showed them. The gap view names them, so a lower score is explained.
    regraded_requirements: list[str] = Field(default_factory=list)
    created_at: datetime

    model_config = {"from_attributes": True}

    @field_validator("keyword_ledger", mode="before")
    @classmethod
    def _ledger_none_to_empty(cls, v):
        # Legacy gap_analyses rows (pre-E037) have NULL keyword_ledger.
        return v or []

    @model_validator(mode="after")
    def _derive_keyword_liabilities(self) -> "GapAnalysisResponse":
        # Local import: services/keyword_ledger.py has no reverse dependency
        # on schemas/gap.py, but keeping the import local mirrors this
        # codebase's established cycle-avoidance convention elsewhere.
        from applire.services.keyword_ledger import keyword_liabilities as _compute
        from applire.services.keyword_ledger import unasked_hard_requirements

        entries = [e.model_dump() for e in self.keyword_ledger]
        from applire.services.ledger_regrade import regraded_requirements

        self.regraded_requirements = regraded_requirements(entries)
        self.keyword_liabilities = [
            KeywordLedgerEntry(**e) for e in _compute(entries)
        ]
        # ADR-074 — same derivation discipline, same single source.
        # R2-6 (5) (founder ruling 2026-10-24, build 4): "never asked" is a claim
        # about US, so it is checked against what the interview actually did. A
        # row a gap cluster ASKED about or recorded a decline on is not "never
        # asked" (Felix, round 2: "Payment settlement" listed as never asked after
        # two questions on the "Payment Settlement & Payouts" gap). A row a stated
        # limit covers already leaves the set by the ledger floor itself
        # (``is_unasked_requirement`` needs ``evidence == ""``; the floor writes
        # ``DENIAL_FLOOR_EVIDENCE``). The letter's own Restfall (ADR-074) keeps
        # the ledger predicate — this filter is the candidate-facing notice only.
        asked = _asked_cluster_concepts(self.gap_clusters)
        # 790:78 — and every ledger row an asked member speaks for (the member's
        # own rows, else whole-word rows): since G-1 (#821) a row related to a
        # recorded "no" is no longer floored by containment, so the name-only
        # comparison above is not enough to keep it off "never asked".
        from applire.services.gap_coverage import asked_requirement_concepts

        asked |= asked_requirement_concepts(
            [c.model_dump() if hasattr(c, "model_dump") else c for c in self.gap_clusters or []],
            entries,
        )
        self.unasked_requirements = [
            KeywordLedgerEntry(**e)
            for e in unasked_hard_requirements(entries)
            if (e.get("concept") or "").strip().casefold() not in asked
        ]
        return self

    @model_validator(mode="after")
    def _derive_cluster_record_views(self) -> "GapAnalysisResponse":
        """ADR-089 — the derived, never-persisted views of each cluster's
        record, computed from THIS row's own ledger by the one implementation
        in ``gap_coverage``:

        * ``coverage`` for a cluster persisted before the per-gap record
          existed (``derive_coverage``). A cluster that carries a coverage
          keeps it: the record is written by the session turn and the
          recompute, never re-judged on read;
        * ``member_statuses`` for every cluster (ruling C-1,
          ``member_statuses``) — the chip colours of the gaps page;
        * ``requirement_topic`` (R2-10) — False for a cluster with no counted
          requirement among its members.
        """
        if not self.gap_clusters:
            return self
        from applire.services.gap_coverage import (
            derive_coverage,
            is_requirement_topic,
            member_statuses,
        )

        from applire.schemas.gap_cluster import GapClusterMemberStatus

        ledger = [e.model_dump() for e in self.keyword_ledger]
        for cluster in self.gap_clusters:
            raw = cluster.model_dump(
                exclude={"budget_remaining", "member_statuses", "requirement_topic"}
            )
            if cluster.coverage is None:
                cluster.coverage = derive_coverage(raw, ledger)
            cluster.member_statuses = [
                GapClusterMemberStatus(**item) for item in member_statuses(raw, ledger)
            ]
            # R2-10: a topic of posting terms only is not a topic.
            cluster.requirement_topic = is_requirement_topic(raw, ledger)
        return self


class KeywordLiabilityDowngradeRequest(BaseModel):
    """Body for POST /api/job/{job_id}/gaps/liabilities/downgrade (#260
    exit b) — the candidate's own choice to drop a keyword-liability
    concept rather than tell its story via resolve_gap (exit a)."""

    concept: str


class GapLeftOpenRequest(BaseModel):
    """Body for POST /api/job/{job_id}/gaps/{cluster_id}/left-open (ruling
    K-1, ADR-089 amended 2026-09-27) — the gaps page's "Leave this gap open"
    (``true``) and "Pick it up again" (``false``)."""

    left_open: bool


_GAP_JOB_STATUS = Literal["pending", "processing", "ready", "failed", "expired"]


class GapJobResponse(BaseModel):
    """Response for POST /api/job/{job_id}/gap-jobs — the async gap-analysis handle.

    The kick-off returns immediately; the heavy LLM analysis runs in a background task
    (so the gaps screen can't block ~2 min or 504 fragilely). Poll
    GET /api/job/{job_id}/gap-jobs/{gap_job_id} until status is ``ready`` or ``failed``.
    """

    gap_job_id: uuid.UUID
    status: _GAP_JOB_STATUS
    #: ADR-109: it is ``pending`` because the person's files are not all read, or
    #: one of them waits for an answer (``GET /api/profile/import-status``).
    waits_for_files: bool = False


class GapJobStatusResponse(BaseModel):
    """Response for GET /api/job/{job_id}/gap-jobs/{gap_job_id} (async gap-analysis poll).

    ``result`` carries the same GapAnalysisResponse the synchronous path returned,
    populated when status == ``ready``. On ``failed``, ``error_code`` is a stable machine
    code the frontend localizes — the raw provider text is never surfaced.
    """

    gap_job_id: uuid.UUID
    status: _GAP_JOB_STATUS
    waits_for_files: bool = False
    error_code: str | None = None
    result: GapAnalysisResponse | None = None
