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

import uuid
from typing import Literal, Optional

from pydantic import BaseModel, Field


# ADR-099 cl. 2 — the four delivery classes (see services.finding_registry).
DeliveryClass = Literal["F", "A", "U", "S"]


class CheckSignal(BaseModel):
    """#703 (ADR-076 amended 2026-10-07) — one structured, locale-neutral signal a
    check carries beside its EN ``details``. Today only ``repeated_demand`` on the
    ``terminal-review`` check: a job term the writing loop demanded in ``rounds`` of
    ``total_rounds`` reviewer rounds; ``in_document`` / ``weight`` (``open`` |
    ``landed``) say whether the delivered document now carries it."""

    kind: Literal["repeated_demand"]
    term: str
    rounds: int
    total_rounds: int
    in_document: bool
    weight: Literal["open", "landed"]


class CheckNote(BaseModel):
    """R2-5 (founder ruling 2026-10-24, Hazelnut build 4; ADR-081 cl. 4 / ADR-052
    amended) — one item the ``terminal-review`` card lists, as DATA the UI says in
    its own language. ``details`` keeps the EN diagnostic for the agent door and
    legacy readers; the review surface reads these instead, so no check id, UUID,
    round count or English reaches the DE UI.

    * ``finding`` — a point the final reviewer raised (``text`` = its words;
      ``plain`` = the reviewer's own one-sentence note for the candidate, in the
      document's language, when it supplied one).
    * ``code`` — a deterministic check still open on the delivered document;
      ``key`` is the check id (``cv.role_budget``, ``letter.figure`` …) and
      ``subjects`` the names it is about (an employer, a skill) — never prose.
    * ``note`` — something the delivery pipeline did or found (``key``:
      ``letter.limit_cut``, ``letter.limit_kept``, ``letter.missing_terms``).
    """

    kind: Literal["finding", "code", "note"]
    key: Optional[str] = None
    subjects: list[str] = []
    count: Optional[int] = None
    text: str = ""
    # ADR-099 cl. 2 / S11.2 (WP-B): the delivery class + resolver of THIS note's
    # kind (``terminal:<key>`` for a code line, ``terminal:finding`` /
    # ``terminal:note:<key>`` otherwise). None on reports persisted before it.
    delivery_class: Optional[DeliveryClass] = None
    resolver: Optional[str] = None
    plain: Optional[str] = None
    # The class of a reviewer finding (``truth`` | ``coverage`` | ``form``), set by the
    # ``terminal_point_class`` stage. None on a finding nothing classed and on reports
    # persisted before the class existed; the hold reads None (and any unknown value)
    # as truth, so a note without it holds.
    tag: Optional[str] = None
    # GB-16 (ADR-102 cl. 3 applied to the final review): the delivered document's own
    # words a reviewer finding is about, and ``False`` when they are not in it — also
    # after one re-ask. Such a finding is shown and holds nothing (``point_rules``).
    # None on a finding no anchor check read and on reports persisted before it.
    anchor: Optional[str] = None
    anchor_found: Optional[bool] = None
    # #871 (ADR-107 cl. 3): ``"minor"`` on a finding taken from a CLEAN verdict's minor
    # issues (``terminal_review_outcome._check_notes``). The class call never reads
    # those, so such a finding is untagged; untagged and minor, it is advice, not a
    # point (``point_rules.is_advice``). None on every other finding and on reports
    # persisted before the field — never inferred from the row's status.
    severity: Optional[str] = None
    # Set when the report is served (``review_signals.with_open_points_check``):
    # ``point`` = this line is one of the points the person decides (the one count is
    # the number of such lines); ``advice`` = a coverage or form remark that holds
    # nothing. None on a report served without the open-points check. ``advice`` is also
    # STORED on a "… and N more" line that hides advice only (MD-G32 X-4: a point is
    # never hidden, so such a line counts nothing).
    point: Optional[bool] = None
    advice: Optional[bool] = None
    # The group-1 row a truth line of the card IS (``oracle:…`` / ``ats:…``), set when
    # served, so the review headline counts that statement once — in the card, not again
    # as its question (DH item 2; MD-G32 X-2: it was dropped on the wire).
    finding_key: Optional[str] = None


class DeliveryRemoval(BaseModel):
    """ADR-099 cl. 5 — one claim the generation loop removed or narrowed
    because the profile does not back it. Listed in ONE collapsed, uncounted
    line on the review surface; each item's single exit is testimony
    ("Doch, stimmt – wo?"). ``pinned`` = the removal hit a pinned fact
    (ADR-077 cl. 2: always shown expanded)."""

    text: str                        # the removed / narrowed wording as delivered before the fix
    section: Optional[str] = None    # document section key the claim stood in
    kind: str                        # registry kind that drove the removal (e.g. "oracle:unbacked")
    finding_key: Optional[str] = None  # producer + _norm_quote key (ADR-090 cl. 6)
    narrowed_to: Optional[str] = None  # replacement wording when narrowed, None when removed
    pinned: bool = False


class BucketDelivery(BaseModel):
    """ADR-099 cl. 2 — a keyword bucket's registry class + resolver."""

    delivery_class: DeliveryClass
    resolver: Optional[str] = None


class DeliveryState(BaseModel):
    """ADR-099 cl. 4(d)/5 — what the generation loop did for delivery.
    ``loop_clean`` = the loop ran and ``review_degradation == []``: only then
    may class-F kinds stay hidden. ``None`` = no loop ran (agent-door render,
    legacy row) → class-F kinds render as their class-A/U fallback."""

    loop_clean: Optional[bool] = None
    removals: list[DeliveryRemoval] = Field(default_factory=list)
    # WP-B (additive): registry kinds the generation loop raised in some round
    # and that are absent from the delivered report — what the passed line
    # "N Prüfungen bestanden" counts beside the passed checks (ADR-099 cl. 3).
    fixed: list[str] = Field(default_factory=list)
    # RULING D-AG1 (founder, Hazelnut build 5; additive): the document was authored
    # by the user's OWN agent (``origin == "agent"``, MCP ``render_document``), not
    # by Applire's writer — so no Applire loop or final review was ever meant to
    # run on it, and the terminal-review "not run" row is silent (class S).
    authored_by_agent: bool = False


class SectionChangeModel(BaseModel):
    """One section's text before and after a change — the shape the review router
    returns for a take-out and the terminal-review check persists for the
    reviewed-to-delivered delta (R-2)."""

    section_id: str
    before: str
    after: str


class ATSCheck(BaseModel):
    id: str                      # stable machine id, e.g. "contact-name", "work-2", "reading-order"
    # E057/ADR-079 clause 4: a THIRD status, `not_applicable`, for a check that
    # genuinely cannot be evaluated on the artefact (e.g. the page-length band
    # on a `.docx` export, which has no fixed pagination until a renderer lays
    # it out). Counted in its own bucket by `_finish()` — never folded into
    # `passed`/`failed`, and never silently absent, which is worse: an absent
    # check is invisible to both counters and reads as a clean, complete audit
    # of something that was never examined (the #634 failure class).
    # Producers, in the order they arrived: `_page_band_not_applicable` on the
    # `.docx` export (E057, the widening's original reason), and — since
    # ADR-039 amended 2026-09-04 (#563 part D / #542) — `terminal-review` and
    # `narrative-evidence` on the PRIMARY report, which is the first time the
    # PDF-side report can carry this status at all. A renderer that only ever
    # met it on the `.docx` report must be re-read.
    status: Literal["pass", "fail", "not_applicable"]
    details: Optional[str] = None  # human-readable EN diagnostic; frontend translates labels by id
    # E042 follow-up (ADR-038 chrome discipline): machine-readable variant of `details`
    # for user-facing bands the frontend localises (currently the page-length band).
    # `details` stays populated as the EN fallback — persisted legacy reports and the
    # agent channel read it. Both None for pure EN diagnostics.
    details_key: Optional[str] = None
    details_params: Optional[dict[str, int | str]] = None
    # E056/ADR-077 clause 5: structured driver for a fail band — machine-
    # readable on every door (an agent reading only pass/fail must not be the
    # design assumption). Two keys exist: {"pinned_facts": N} on page-length,
    # and {"concepts": N} on `narrative-evidence` (ADR-039 amended 2026-09-04).
    # Read the key, never assume the single one.
    driver: Optional[dict[str, int]] = None
    # #703: structured signals (see CheckSignal). None on every check that has none —
    # every pre-#703 report shape is unchanged.
    signals: Optional[list[CheckSignal]] = None
    # R2-5 (build 4): the terminal-review card's items as data (see CheckNote).
    # None on every other check and on every report persisted before it.
    notes: Optional[list[CheckNote]] = None
    # ADR-099 cl. 2 (UAT-2 fix round): the delivery class of this check's kind
    # from the one finding registry (`services.finding_registry`) — "F" fixed
    # before delivery (not rendered), "A" one action, "U" producer did not run,
    # "S" silent (report only). `resolver` names the one action a class-A/U row
    # offers (registry vocabulary). Both None on reports persisted before it:
    # a renderer treats None as "unclassified", never as "S".
    delivery_class: Optional[DeliveryClass] = None
    resolver: Optional[str] = None
    # R-2 (UAT-3 review cards): on the terminal-review check, the passages that
    # changed AFTER the last review verdict and were never re-reviewed — what the
    # "earlier draft" card shows. `None` = not measured (every legacy report, every
    # reviewed delivery); `[]` is never persisted.
    unreviewed_changes: Optional[list[SectionChangeModel]] = None
    # Ruling P-1: first 16 hex chars of sha256 over the canonical JSON of the list
    # above — the basis a later "Passt so" decision binds to. Set together with the
    # list; both None when not measured.
    unreviewed_changes_hash: Optional[str] = None
    # WP-C (GARH, Sorbet invite gate): on a terminal review whose last verdict READ the
    # delivered document and left findings open (``terminal-review-open``), the first
    # 16 hex chars of sha256 over those open points — the basis the person's "Passt
    # so" binds to. A different set of open points voids that decision. None on every
    # other state and on reports persisted before it.
    open_points_hash: Optional[str] = None


class KeywordMatch(BaseModel):
    """ADR-090 clause 2 — one form from ``keyword_present``'s search set that
    passed ``surface_present`` on the audited document: the keyword literal, an
    owning Keyword Ledger entry's ``surface_forms`` entry, or its ``concept``.
    ``stem`` is True when the form hit ONLY through the token-stem fallback
    (``_verb_form_present``), i.e. the document carries another word form of it
    and no substring of the form itself."""

    form: str
    stem: bool = False


class ATSKeywordCoverage(BaseModel):
    present: list[str] = []
    missing: list[str] = []  # back-compat: the full missing list (claimable + honest-gap)
    # US203 (ADR-048): a missing keyword the candidate HAS per the Keyword Ledger
    # (should have been surfaced) vs one they genuinely lack (an honest gap — never
    # something to fabricate). When no ledger is available all missing default to honest-gap.
    missing_claimable: list[str] = []
    missing_honest_gap: list[str] = []
    # ADR-048 amended 2026-07-03 (#117), the fourth quadrant: a keyword PRESENT in the
    # document but NOT claimable per the ledger — an unsupported claim (e.g. typed in
    # via the section editor). Surfaced as a truthfulness warning, never silently
    # counted as ordinary coverage. Empty when no ledger is available (cannot judge).
    present_unsupported: list[str] = []
    # F-8 (founder UAT 2026-09-20, #672 line 125): a keyword PRESENT in the document
    # whose owning Keyword Ledger row the candidate DENIED (`status == "denied"` —
    # they were asked and said they do not have it). A FACT about the row, never a
    # verdict on the sentence: ADR-048/059 amended 2026-07-27 deliberately keeps this
    # layer out of judging negation ("a denied concept named in an honest negation is
    # not an unsupported claim… the direction-aware check lives with the Oracle"), so
    # folding these into `present_unsupported` would be exactly the judgement this
    # layer may not make. Its own bucket instead, so the coverage list cannot read as
    # an ATS win for something the candidate told us they lack. `present` and both
    # counters are unchanged by construction. Empty when no ledger is available
    # (cannot judge); absent on a report that predates the field (never measured).
    present_denied: list[str] = []
    # E048/US266 (#249 option b): EVERY claimable ledger entry's surface forms
    # (concept name included), regardless of whether the term is present or
    # missing in the document — unlike `missing_claimable`, which only covers
    # the absent subset. Lets the frontend join the Truthfulness Oracle's
    # per-skill "unbacked" verdict against the Keyword Ledger's (possibly
    # adjacency-only) claimable classification, without a new endpoint or any
    # change to the Oracle's own verdict taxonomy. Empty when no ledger is
    # available (legacy back-compat).
    claimable_concepts: list[str] = []
    # #260 — pre-generation keyword-liability check (agent-door + report
    # parity): the concept names of every Keyword Ledger entry that is a JD
    # HARD REQUIREMENT, claimable (WILL be echoed by the generator), but
    # carries no narrative evidence anywhere in the vault (bare skills-list
    # entry only). Distinct axis from `claimable_concepts`/#249's "related"
    # state — literal vault presence vs narrative depth — and additive: a
    # concept may appear in both lists without contradiction. Empty when no
    # ledger is available, or the ledger predates #260 (no `narrative_backed`
    # key — back-compat default is "backed", so nothing is flagged).
    keyword_liability_concepts: list[str] = []
    # ADR-090 clause 2 (WP-A, 2026-09-23): for each keyword in
    # `present_unsupported` / `present_denied`, the forms that made it present on
    # THIS document — recorded at the moment `keyword_present` decides, so the
    # review surface can locate the actual wording ("AI governance") rather than
    # the JD label ("IT Data & AI Governance"). Additive: the two list fields
    # keep their shape and meaning (their readers gate on them). `None` = the
    # report predates the field (never measured) — a reader treats a missing
    # key as "could not be marked", never as "no match".
    present_unsupported_matches: Optional[dict[str, list[KeywordMatch]]] = None
    # #790 line L10 (founder ruling D2-1 = A): a keyword that would have been
    # `present_unsupported`, on a pair whose vault may state its evidence in
    # another language (`oracle.matchers.vault.holds_other_language`). Not a
    # group-1 finding: the review surface shows the `keyword-other-language`
    # not_applicable check row instead. Additive, `[]` = none / legacy.
    present_other_language: list[str] = []
    present_denied_matches: Optional[dict[str, list[KeywordMatch]]] = None
    # Build-2 delivery F2 (SF-REVIEW.18): for a `present_unsupported` term that one
    # of the candidate's OWN recorded denials covers (`stance.denials_covering` —
    # the ledger floor's predicate), those denials' concepts. A fact about the
    # vault, not a verdict on the sentence: the term stays a group-1 finding, but
    # the review surface does not offer to add it to the profile and shows the
    # denial instead; the add-evidence door refuses it (409 `finding_denied`).
    # Additive, `{}` = none / legacy report.
    present_unsupported_denials: dict[str, list[str]] = {}
    # #803 belt (founder ruling T-2 = B, build 4): LETTER ``present_unsupported``
    # terms whose every occurrence sits in a sentence naming the employer. Still
    # listed (take-out + edit stay); the review shows them neutral — no add exit,
    # not counted in the group-1 headline. Empty on CVs and older reports.
    present_unsupported_employer_sentence: list[str] = []
    # UX audit 4 (b): LETTER terms held only in sentences the Oracle marked as
    # built from the letter form (``fromLetterForm``, ruling B3-10: the
    # candidate's own statement for this letter, shown in the review's neutral
    # "Aus Deiner Eingabe im Formular" section, FO-1 = A). Moved OUT of
    # ``present_unsupported`` (class S, no card). Empty on CVs / older reports.
    present_unsupported_form_input: list[str] = []
    # D-4c(a) (Hazelnut build 5): per ``present_unsupported`` term, the normalised
    # sentences (the audit's ``_norm`` fold of the delivered text, unmasked) that
    # still carry a claim-text match after the title/employer/org-unit masks. The
    # review surface counts and locates only these. Additive, `{}` = legacy.
    present_unsupported_sentences: dict[str, list[str]] = {}
    # D-4c(b) (ruling D-4c-b): LETTER terms a recorded denial covers whose every
    # claim sentence also names a ledger-denied term — the candidate stating their
    # own limit. Moved OUT of ``present_unsupported`` (class S, no card).
    present_unsupported_in_denial: list[str] = []
    # ADR-099 cl. 2 (WP-B): bucket field name → its delivery class + resolver
    # (registry kinds ``keyword:<bucket>``), for every bucket the review surface
    # reads: ``present_unsupported``, ``present_unsupported_employer_sentence``,
    # ``present_denied``, ``missing_claimable``, ``missing_honest_gap``,
    # ``present_other_language``. A term listed in a narrower bucket (employer
    # sentence, covered by a denial) takes THAT bucket's class. None on reports
    # persisted before it = unclassified.
    delivery: Optional[dict[str, "BucketDelivery"]] = None


class PinnedFactReportEntry(BaseModel):
    """E056/ADR-077 clauses 3+5 — one fact pin's measured fate on this
    document. `present` is the normalized-containment FACT scoped to the
    pinned entry's tailored twin (never document-wide); a stale pin is
    surfaced here with present=False, never silently dropped."""

    pin_id: str
    entry_type: str
    quote: str
    present: bool
    stale: bool = False
    # ADR-077 clause 2 / SF-PIN.6: a truth floor (letter_figure_guard et al.)
    # deleted the carrier — correct by hierarchy (truth > pin), never silent.
    removed_by_truth_floor: bool = False
    # ADR-077 amended 2026-08-26 (#580): the Keyword Ledger's DO-NOT-CLAIM concepts
    # the pinned quote carries as whole tokens — a FACT about the quote (the same
    # fact that keeps the reviewer from demanding it), never a statement about
    # why the pin is absent. `[]` = measured, no conflict (or no ledger);
    # `None` = the report predates the field and was never measured — a legacy
    # report must not read as "genuinely clean" (adversarial pass 2026-08-26).
    ledger_conflict: list[str] | None = None


class ATSReport(BaseModel):
    version: int = 1
    document: Literal["cv", "cover_letter"]
    checks: list[ATSCheck]
    keywords: ATSKeywordCoverage
    # convenience counts — NOT a score (ADR-039/ADR-035): the UI shows the list, never a percentage
    # E057/ADR-079 clause 4: both EXCLUDE not_applicable checks by construction
    # (_finish sums on status equality) — a not_applicable check is neither a
    # pass nor a fail, at this layer or any layer that reports a total.
    passed: int
    failed: int
    # E057/ADR-079 clause 4: the not_applicable bucket, counted separately —
    # same back-compat shape as `PinnedFactReportEntry.ledger_conflict` below,
    # deliberately not the same shape as `passed`/`failed` (plain, required
    # `int`). Those two are safe as required fields because every report ever
    # persisted was computed by a version of `_finish()` that populated them;
    # `not_applicable` did not exist before this field, so a persisted report
    # from before this change has no key for it at all.
    #   * `None` = the report predates this field — audited under the old
    #     two-value pass/fail vocabulary, where `not_applicable` could not
    #     have been assigned to any check. Never read as "confirmed zero";
    #     the schema never gave that report the chance to say so.
    #   * an int (including `0`) = computed by `_finish()` under the current
    #     three-value schema. `_finish` populates this on every call, so any
    #     report produced from here on always carries a real, measured count
    #     — `0` genuinely means "audited, and nothing came back not_applicable".
    not_applicable: Optional[int] = None
    # E056/ADR-077: per-pin presence measurement (ship-and-report, never a
    # gate). None = audited without pin context (legacy reports, no pins).
    pinned_facts: Optional[list[PinnedFactReportEntry]] = None
    # ADR-099 cl. 4–5: None on reports persisted before the field.
    delivery: Optional[DeliveryState] = None
    # ADR-100 am. (Sorbet gate blockers, T-7): the letter sentences that state a lack
    # of an item the profile holds (``code``/``letter.limit_held`` notes), computed by
    # EVERY audit door on the delivered text and profile. ``[]`` = audited, none; None
    # = a report persisted before the field (or a CV), never read as "none found".
    held_item_limits: Optional[list[CheckNote]] = None


class TruthfulnessSummary(BaseModel):
    """ADR-058 amended 2026-09-26 (ruling A-1): the Oracle's verdict on the
    report the guided pipeline polls. Computed ONCE, by
    ``services.truthfulness_summary.summarize``, from the row's PERSISTED
    truthfulness report — never a new audit, never an LLM call.

    Unknown is never clean: when no report is persisted (pending, audit error,
    legacy row) or the stored one does not validate, ``available`` is False and
    ``flagged`` / ``stop_and_fix`` are ``None`` — never ``0`` / ``False``.
    """

    available: bool
    # Verdict -> count, exactly the persisted report's ``counts`` ({} when unavailable).
    counts: dict[str, int] = Field(default_factory=dict)
    # Every row the review panel lists in group 1 (``review_state.group_one_findings``):
    # ATS ``present_unsupported`` terms AND flagged Oracle claims, folded as the
    # panel folds them (ruling A-1b).
    flagged: Optional[int] = None
    # True when group 1 holds at least one row — the agent must not send the
    # document before reading and fixing or backing each one.
    stop_and_fix: Optional[bool] = None
    unverifiable_dominated: Optional[bool] = None


class ATSReportResponse(BaseModel):
    document_id: uuid.UUID
    status: str                  # generation status of the underlying document
    report: Optional[ATSReport] = None   # null while pending/failed or when the audit engine errored
    # ADR-090 clause 6 (additive): the user's review decisions on this document —
    # {"walked_at", "decisions": [...]}. Labels only: every count derives from
    # `report` (a decision never hides a finding the report lists).
    review_state: Optional[dict] = None
    # ADR-058 amended 2026-09-26 (ruling A-1, additive): the truthfulness verdict
    # summary of the same row, so an agent on the guided pipeline sees a red
    # verdict where it already looks. ``None`` only when the producer did not
    # compute it (a caller that builds this envelope without a row).
    truthfulness: Optional[TruthfulnessSummary] = None
    # Sorbet F-8 (MD-G9 D-4, read side): the saved version's re-check is queued or
    # running (``audit_state.pending``) — ``report`` still describes the previous
    # text; the download doors serve the saved text meanwhile (ADR-107). Always present;
    # a client re-reads while it is true and never shows "ready" meanwhile.
    audit_pending: bool = False
