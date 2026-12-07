# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

"""#563 part D — the terminal review's own outcome becomes a reported ADR-039 check.

ADR-076 clause 2 requires every migrated SIGNAL to name an exhaustion disposition, and
clause 3's terminal review declares its own: *ship-and-report — never a delivery gate*
(``services/cv.py``'s own comment). The **ship** half was built; the **report** half was
not. Positive set exhausted on 2026-09-04: the only readers of ``REVIEW_EXHAUSTED``,
``REVIEW_CYCLE_DETECTED``, ``REVIEW_MINOR_ONLY`` and ``REVIEW_CALL_FAILED`` anywhere in
``backend/``, ``frontend/``, ``tests/``, ``scripts/`` or ``.github/`` were their own
producer in ``providers/llm/debug_log.py`` and the unit tests pinning that producer's log
format. No router, no column, no frontend surface, no alert. So a CV could ship with its
terminal reviewer's blocking finding open — #563: *"the project bullet for LucaNet …
omits the profile's explicit limitation that the candidate is operational number two"* —
and every door the user or their agent can reach said nothing at all.

This module is the mapping from ``review_and_refine``'s settle report
(``services/review_issues.ReviewSettle``) onto the vocabulary ADR-039 already has. Three
design points, each answering a question that has a wrong-looking easy answer:

1. **No fourth status.** ``ATSCheck.status`` is
   ``Literal["pass", "fail", "not_applicable"]``, read by two REST routes, two MCP tools,
   the ATS panel and E058's group 4, and constrained by a persisted-report back-compat
   contract. A ``warn`` value would make every existing reader's exhaustiveness
   assumption wrong for a distinction the three values already express: *the findings are
   open* (``fail``), *the loop settled clean* (``pass``), *the question could not be
   evaluated* (``not_applicable``).

2. **``not_applicable`` means "unknown", and it is never absent.** ADR-079 clause 4 and
   ADR-081 clause 9 both say a producer that did not run renders as *unknown, never 0*,
   and ``schemas/ats.py`` records why an absent check is worse than an explicit one: it
   is invisible to both counters and reads as a clean, complete audit of something that
   was never examined (the #634 class). :func:`build_terminal_review_check` therefore
   ALWAYS returns a check.

3a. **A finding is only "open" against the document it was raised against** (F-4,
   founder UAT 2026-09-20). ``review_and_refine`` reviews draft N, and when the verdict
   carries a blocking finding the CORRECTOR runs in the same iteration and produces
   draft N+1 — which the ``exhausted`` return then delivers, un-re-reviewed
   (``services/reviewer.py:1011-1018``; ``CV_TERMINAL_REVIEW_MAX_RETRIES`` is 1, so
   there is no later reviewer iteration inside one invocation). Measured over the
   captured real-provider terminal reviews of 2026-08-16…2026-09-19: in **46 of 46**
   documents whose last verdict was un-approved with blocking findings, the corrector
   ran after that verdict. Reporting those findings as "open" and the document as
   "delivered unreviewed" is therefore a FALSE ALARM — and a control's false positive is
   its own failure mode: the founder was told to distrust a document in which all four
   named findings had in fact been corrected.

   The discriminator is DRAFT IDENTITY, not text presence. "Is the finding's quoted
   phrase still in the document" was measured and rejected as a status driver: of 181
   blocking findings in those last rounds only 42 quote any phrase at all (139 carry
   none), and where it is measurable it points BOTH ways — a coverage finding ("the
   claimable keyword \"Performance-Optimierung\" is absent") is RESOLVED when its quote
   becomes present, while an overstatement finding's quoted noun phrase legitimately
   survives the rewrite. ``services/review_compliance.py``'s own docstring names that
   one-sidedness. So the status asks the one question that is 100 % decidable — *was the
   delivered draft the draft this verdict read?* — via the shared
   ``services.subject_identity.subject_hash`` (ADR-066, one hash for both mounts), and
   the per-finding detail comes from the instrument that ALREADY measures this exact
   adjacency every round, ``review_compliance.measure_corrector_compliance`` (#537),
   with its ``unmeasurable`` bucket reported so the number's scope is never overstated.

4. **A minor-only settle is a ``pass`` that still names its observations.** The ADR-021
   severity gate settling a round on minor issues is a legitimate ship, so the status is
   ``pass``. But ADR-076 clause 9's whole-document checks are visibility-only precisely
   *because* this check gives ``minor`` findings a reader — before it, ``minor`` meant
   discarded. Dropping them from ``details`` would take that reader away again and make
   the clause-9 severity decision indefensible.

Never an LLM call. Reads a settle report and returns a report row; changes no draft.
"""
from __future__ import annotations

from contextvars import ContextVar

import json
import re

import logging
from dataclasses import dataclass, field, replace
from typing import Any, Iterable, Sequence

from applire.schemas.ats import ATSCheck
from applire.services.review_issues import ReviewSettle
from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

#: Stable machine id. Frontend labels are keyed by check id (``schemas/ats.py``).
TERMINAL_REVIEW_CHECK_ID = "terminal-review"

#: Bound on ``details``. A reviewer verdict is capped at ``REVIEW_VERDICT_MAX_TOKENS``
#: (2048) and can legitimately enumerate several findings; the persisted report is read
#: by a panel, a tool payload and a `.docx` twin, so the diagnostic is bounded here
#: rather than at each door. Chosen to hold ~3 full findings; overflow is counted, never
#: silently dropped.
_DETAILS_MAX_CHARS = 1200

#: Settle paths that ship a draft whose last verdict still carried BLOCKING findings.
#: `exhausted` is #563's own case; `cycle_detected` is the likeliest exit for a demand
#: the corrector structurally cannot satisfy (ADR-076 clause 2's 2026-08-15 amendment
#: says so explicitly); `generator_call_failed` means the corrector never even ran.
#: `review_malformed` (#688) is a reviewer or corrector call that returned malformed
#: (non-truncated) JSON — treated like exhaustion rather than `reviewer_call_failed`'s
#: "unknown" bucket below, because unlike a truncation/timeout on attempt 1 this can
#: also happen on the CORRECTOR call, after a verdict already raised a real blocking
#: finding that never got acted on — the same shape `generator_call_failed` reports.
_FAIL_PATHS = frozenset(
    {"exhausted", "cycle_detected", "generator_call_failed", "review_malformed",
     # RULING W3-3a (letter v2): the post-condense review-only round — blocking
     # findings open against the very draft that ships (no corrector ran).
     "review_only"}
)

#: Settle paths where the loop ended without an outstanding blocking finding.
_PASS_PATHS = frozenset({"approved", "minor_only"})


#: The loop ran and could not obtain a verdict at all — "unknown", not "clean" and not
#: "broken document". A reviewer call that truncates or times out on attempt 1 leaves no
#: verdict to report, and `review_and_refine`'s own contract is to ship the draft
#: un-reviewed rather than crash.
_UNKNOWN_PATHS = frozenset({"reviewer_call_failed"})

#: F-4: the ONE blocking-settle path on which the delivered draft is provably NOT the
#: draft the reported findings were raised against, even when a producer has not wired
#: :class:`CorrectionFacts`. ``review_and_refine`` reaches its ``exhausted`` return only
#: after the corrector call in the last iteration RETURNED A NEW DRAFT: a failed or
#: malformed corrector call returns under its own path, and a corrector that reproduced
#: an earlier draft returns ``cycle_detected``. Every other blocking path stays ``fail``
#: without the measurement — `generator_call_failed` proves the corrector produced
#: nothing, `cycle_detected` means it reproduced a draft already seen (possibly the
#: reviewed one), and `review_malformed` cannot say which of its two call sites raised —
#: which is the fail-safe direction for a reporting layer. A producer that DOES supply
#: :class:`CorrectionFacts` overrides this table with the measured fact.
_CORRECTED_AFTER_VERDICT_PATHS = frozenset({"exhausted"})


@dataclass(frozen=True)
class CorrectionFacts:
    """What the delivery did with the last verdict's findings. Facts, never judgements.

    Produced by :func:`settle_to_outcome` when the caller can name the draft the last
    verdict was rendered over (``reviewed_draft``). Optional by design: a chain that has
    not wired it keeps byte-identical behaviour through
    :data:`_CORRECTED_AFTER_VERDICT_PATHS`.
    """

    #: Is the DELIVERED draft the draft the last verdict read? ``True`` means the
    #: findings stand against the delivered document; ``False`` means a correction
    #: landed after the verdict and was never re-reviewed — UNVERIFIED, not confirmed.
    delivered_is_reviewed: bool
    #: Per-finding outcomes of ``review_compliance.measure_corrector_compliance`` over
    #: the reviewed→delivered adjacency. ``unmeasurable`` is first-class: the other
    #: three counts describe only the findings whose SHAPE this instrument recognises.
    implemented: int = 0
    not_implemented: int = 0
    indeterminate: int = 0
    unmeasurable: int = 0

    @property
    def measured(self) -> int:
        """Findings whose shape the compliance instrument could recognise."""
        return self.implemented + self.not_implemented + self.indeterminate


#: #703 — a term the loop demanded in at least this many rounds of ONE delivery is
#: reported to the candidate. Two is the smallest number that is a repetition.
REPEATED_DEMAND_MIN_ROUNDS = 2


@dataclass(frozen=True)
class RepeatedDemand:
    """#703 (ADR-076 amended 2026-10-07) — one term the writing loop asked for again and
    again. Facts only: how many rounds demanded it, out of how many, and whether the
    DELIVERED document now carries it (the shared presence predicate,
    ``ats_audit.surface_present``, over the term's ledger forms).

    ``weight``: ``open`` — still absent from the delivered document after repeated
    demands (the posting asks for it, the profile backs it, the writer could not fit
    it); ``landed`` — it arrived, late, and the sentence it landed in deserves a re-read
    (2026-09-13: the late arrivals sit in a keyword-dump sentence the HR panelist called
    "eine reine ATS-Schlagwortliste").
    """

    term: str
    rounds: int
    total_rounds: int
    in_document: bool

    @property
    def weight(self) -> str:
        return "landed" if self.in_document else "open"

    def as_signal(self) -> dict[str, Any]:
        return {
            "kind": "repeated_demand",
            "term": self.term,
            "rounds": self.rounds,
            "total_rounds": self.total_rounds,
            "in_document": self.in_document,
            "weight": self.weight,
        }


#: Adv-review finding 12 (2026-10-07): the round a reviewer prompt just recorded,
#: until the reviewer ANSWERS it. ``on_demand`` fires while the prompt is built,
#: before the provider call; a call that then times out, truncates or returns
#: malformed JSON ships the draft un-reviewed, and that round was never answered —
#: it must not count toward "N× nachgefordert". ``review_and_refine`` opens each
#: reviewer call with ``reviewer_round_begins`` and calls ``reviewer_round_unanswered``
#: on its un-reviewed exits; a parsed verdict needs no hook (the next call's
#: ``begins`` clears the mark). Outside a reviewer call both are no-ops.
_OPEN_ROUND: ContextVar["DemandRecord | None"] = ContextVar("demand_record_open_round", default=None)


def reviewer_round_begins() -> None:
    """A reviewer call is about to build its prompt: nothing is open yet."""
    _OPEN_ROUND.set(None)


def reviewer_round_unanswered() -> None:
    """The reviewer call failed: drop the round its prompt recorded, if any."""
    record = _OPEN_ROUND.get()
    _OPEN_ROUND.set(None)
    if record is not None:
        record.drop_last_round()


class DemandRecord:
    """#703 — the per-delivery record of what each reviewer round DEMANDED.

    Fed by ``keyword_ledger.coverage_reviewer_prompt_fn(on_demand=…)`` — the
    deterministic VERIFIED COVERAGE block's own report of the entries one round puts in
    front of the reviewer, after the rank gate and the per-round bound (#415). One call
    = one round (``on_demand`` fires on every evaluation, the empty one included, so a
    round that demanded nothing is still counted).

    **This is not reviewer memory** (ADR-021 cl. 6, 2026-07-26): nothing here reaches a
    prompt. It is deterministic Python over the loop's own rounds, read once after
    delivery to build the report — "the record says", never "you said" (ADR-021
    amended 2026-08-14, clause 7). No verdict text is parsed.
    """

    def __init__(self) -> None:
        self._rounds: list[tuple[str, ...]] = []
        self._forms: dict[str, tuple[str, ...]] = {}

    def record_round(self, entries: Iterable[dict[str, Any]] | None) -> None:
        """``on_demand`` callback: append one round with the concepts it demanded."""
        concepts: list[str] = []
        for entry in entries or ():
            if not isinstance(entry, dict):
                continue
            concept = str(entry.get("concept") or "").strip()
            if not concept:
                continue
            concepts.append(concept)
            forms = [f for f in (entry.get("surface_forms") or []) if f]
            self._forms.setdefault(concept, tuple(dict.fromkeys([*forms, concept])))
        self._rounds.append(tuple(dict.fromkeys(concepts)))
        _OPEN_ROUND.set(self)

    def drop_last_round(self) -> None:
        """Forget the most recent round (its reviewer never answered it)."""
        if self._rounds:
            self._rounds.pop()

    @property
    def rounds(self) -> tuple[tuple[str, ...], ...]:
        return tuple(self._rounds)

    def forms(self, term: str) -> tuple[str, ...]:
        return self._forms.get(term, (term,))

    def repeated(self, delivered_draft: dict | None) -> tuple[RepeatedDemand, ...]:
        """Every term demanded in ≥ ``REPEATED_DEMAND_MIN_ROUNDS`` rounds, with its
        presence on ``delivered_draft``. Never raises (a reporting layer, ADR-039)."""
        try:
            return detect_repeated_demands(
                self._rounds,
                present=_presence_on(delivered_draft, self.forms),
            )
        except Exception as _exc:  # pragma: no cover - fail-safe
            logger.error("terminal_review_outcome: repeated-demand detection failed (%s)", type(_exc).__name__)
            clog.debug("terminal_review_outcome: repeated-demand detection failed", exc_info=True)
            return ()


def _presence_on(delivered_draft: dict | None, forms_of):
    """The shared presence predicate (``ats_audit.surface_present`` — the one the ATS
    panel and the coverage block grade with) over the delivered draft's strings."""
    from applire.services.ats_audit import _norm, surface_present
    from applire.services.keyword_ledger import _draft_strings

    text = _norm(" \n ".join(_draft_strings(delivered_draft or {}))) if delivered_draft else ""

    def present(term: str) -> bool:
        return bool(text) and any(surface_present(f, text) for f in forms_of(term))

    return present


def detect_repeated_demands(
    rounds: Sequence[Sequence[str]],
    *,
    present,
    min_rounds: int = REPEATED_DEMAND_MIN_ROUNDS,
) -> tuple[RepeatedDemand, ...]:
    """#703 — the repeat detector. Pure.

    ``rounds`` is the demand record in round order (one sequence of demanded terms per
    reviewer round); ``present(term) -> bool`` answers whether the delivered document
    carries the term. A term counts once per round however often a round lists it.
    Ordered: open before landed, then most rounds first, then first-demanded first.
    """
    counts: dict[str, int] = {}
    first_seen: dict[str, int] = {}
    for index, demanded in enumerate(rounds):
        for term in dict.fromkeys(t for t in demanded if t):
            counts[term] = counts.get(term, 0) + 1
            first_seen.setdefault(term, index)
    total = len(rounds)
    found = [
        RepeatedDemand(term=t, rounds=n, total_rounds=total, in_document=bool(present(t)))
        for t, n in counts.items()
        if n >= min_rounds
    ]
    found.sort(key=lambda d: (d.in_document, -d.rounds, first_seen[d.term]))
    return tuple(found)


def with_repeated_demands(
    outcome: "TerminalReviewOutcome | None",
    record: DemandRecord | None,
    delivered_draft: dict | None,
) -> "TerminalReviewOutcome | None":
    """Attach the delivery's repeated demands to its folded terminal outcome, measured
    against the draft that is ABOUT TO BE AUDITED (the delivered one). ``None`` in, the
    same out: a review layer that did not run reports ``not_applicable`` and no signal."""
    if outcome is None or record is None:
        return outcome
    return replace(outcome, repeated_demands=record.repeated(delivered_draft))


def with_missing_terms_note(
    outcome: "TerminalReviewOutcome | None",
    *,
    key: str,
    document: dict | None,
    keyword_ledger: list[dict] | None,
) -> "TerminalReviewOutcome | None":
    """GB-26 (founder ruling 2026-11-30, ADR-048 am. 2026-11-30 decision 4): ``outcome``
    with ONE optional note (``kind: note``, ``key`` = ``cv.missing_terms`` /
    ``letter.missing_terms``) naming the posting terms the profile backs that the
    DELIVERED ``document`` does not show (``keyword_ledger.backed_terms_not_shown`` —
    the same scan that used to demand them). A note holds nothing and counts nothing.

    ``None`` in, ``None`` out (no final review ran: the keyword panel still lists the
    terms). A previous note of the same key is replaced, so a re-entry measures the
    document that ships. Never raises."""
    if outcome is None:
        return None
    try:
        from applire.services.keyword_ledger import backed_terms_not_shown

        terms = backed_terms_not_shown(document, keyword_ledger)
    except Exception as _exc:  # noqa: BLE001 — a report line never fails a delivery
        logger.warning("GB-26 missing-terms note skipped (%s)", type(_exc).__name__)
        return outcome
    kept = tuple(n for n in outcome.notes if not (isinstance(n, TerminalNote) and n.key == key))
    if not terms:
        return replace(outcome, notes=kept) if len(kept) != len(outcome.notes) else outcome
    doc = "letter" if key.startswith("letter.") else "CV"
    note = TerminalNote(
        kind="note",
        key=key,
        text=(
            f"Optional: job-posting terms the profile backs that the delivered {doc} does "
            "not use word for word (never a finding): " + ", ".join(terms) + "."
        ),
        subjects=tuple(terms),
    )
    return replace(outcome, notes=kept + (note,))


@dataclass(frozen=True)
class TerminalNote:
    """R2-5 (founder ruling 2026-10-24, Hazelnut build 4) — a structured note on
    the terminal-review row, the data twin of a ``notes`` string.

    ``kind`` / ``key`` / ``subjects`` follow :class:`applire.schemas.ats.CheckNote`:
    ``code`` = a deterministic check open on the delivered document (``key`` = the
    check id, ``subjects`` = the names it is about); ``note`` = something the
    delivery pipeline did (``letter.limit_cut`` …); ``finding`` = a reviewer's
    point carried as a note (the shortened letter's advisory round). ``text`` is
    the EN diagnostic the ``details`` string and the agent door keep."""

    kind: str
    key: str | None
    text: str
    subjects: tuple[str, ...] = ()
    #: T-1 = A: the reviewer's plain note for the candidate (``finding`` only).
    plain: str | None = None
    #: DH-1b: the class of a ``finding`` (truth | coverage | form) from services/point_class.
    tag: str | None = None


def note_text(note: "str | TerminalNote") -> str:
    return note.text if isinstance(note, TerminalNote) else note


def finding_fold_key(text: str | None) -> str:
    """The form of a finding text the class fold compares: the review state's quote
    fold (``review_state.norm_quote``: Unicode NFKC, quote and dash forms, whitespace
    runs, case), so two class answers for the same finding written with a different
    space, case or quote mark are ONE finding (ADR-066: one normaliser)."""
    from applire.services.review_state import norm_quote

    return norm_quote(text)


def _fold_point_tags(*seqs: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    """MD-G32 (X-5): the classes of two folded outcomes. One entry per finding — two
    texts are the same finding when :func:`finding_fold_key` reads them alike; a finding
    classed differently by the class calls is ``truth`` (a conflict never releases a
    point, whichever invocation is kept). The first spelling seen is the one kept."""
    out: dict[str, tuple[str, str]] = {}
    for seq in seqs:
        for text, cls in seq:
            k = finding_fold_key(text)
            prev = out.get(k)
            if prev is None:
                out[k] = (text, cls)
            elif prev[1] != cls:
                out[k] = (prev[0], "truth")
    return tuple(out.values())


def point_tag_for(point_tags: tuple[tuple[str, str], ...], text: str) -> str | None:
    """The class recorded for ``text`` (compared by :func:`finding_fold_key`), else None."""
    k = finding_fold_key(text)
    for t, cls in point_tags:
        if finding_fold_key(t) == k:
            return cls
    return None


def _fold_check_issues(*seqs: tuple[tuple[str, str], ...]) -> tuple[tuple[str, str], ...]:
    """The producer-declared code facts of two folded outcomes (text → check key)."""
    out: dict[str, str] = {}
    for seq in seqs:
        for text, key in seq:
            out.setdefault(text, key)
    return tuple(out.items())


def _fold_notes(*seqs: tuple) -> tuple:
    """MD-G32 (X-5): the notes of two folded outcomes, deduped, order kept. Two
    ``finding`` notes that differ only by their class are ONE note, classed ``truth``
    when the classes conflict."""
    out: dict[Any, Any] = {}
    for seq in seqs:
        for n in seq:
            if isinstance(n, TerminalNote):
                # a finding note's text is compared in its fold form (finding_fold_key)
                sig = replace(n, tag=None, text=finding_fold_key(n.text)) if n.kind == "finding" else replace(n, tag=None)
                prev = out.get(sig)
                if prev is not None and prev.tag != n.tag:
                    out[sig] = replace(n, tag="truth")
                elif prev is None:
                    out[sig] = n
            else:
                out.setdefault(n, n)
    return tuple(out.values())


@dataclass(frozen=True)
class TerminalReviewOutcome:
    """A terminal review's settle, reduced to what the report needs.

    Deliberately a separate type from :class:`ReviewSettle`: the settle carries the
    delivered draft (large, and none of the report's business), and a terminal review
    may be entered SEVERAL times per delivery — the ADR-076 clause-3 re-entry loop and,
    on the letter, the ADR-076 2026-08-29 final-length-floor round. :meth:`worse_of`
    is how those fold into one reported outcome.
    """

    chain_id: str
    path: str | None
    approved: bool
    blocking_issues: tuple[str, ...]
    minor_issues: tuple[str, ...]
    rounds: int
    #: #664 / ADR-075 amended 2026-09-11 — statements about what the DELIVERY
    #: PIPELINE did to this document after the verdict, not about what a reviewer
    #: found: today, the settle-time cut of a sentence carrying a limit the
    #: candidate never stated. Never affects :attr:`status` (a cut is the
    #: remedy, not the finding), always reaches ``details`` so the candidate is
    #: told what was removed from their letter and why. Defaults to empty, so
    #: every existing producer and the whole CV side stay byte-identical.
    #: R2-5 (build 4): a note may be a :class:`TerminalNote` — the same statement
    #: as data, so the review surface can say it in the user's language.
    notes: tuple["str | TerminalNote", ...] = ()
    #: F-4 — the measured facts about what the DELIVERY did with this verdict's
    #: findings. ``None`` = not measured by this producer; the status then falls back to
    #: :data:`_CORRECTED_AFTER_VERDICT_PATHS`, so every existing producer keeps working.
    correction: CorrectionFacts | None = None
    #: R2-5 (T-1 = A): ``(issue text, plain note)`` from the last verdict — the
    #: reviewer's own one-sentence note for the candidate. Read by the card only.
    plain_notes: tuple[tuple[str, str], ...] = ()
    #: DH-1b: ``(issue text, class)`` for the open findings, from services/point_class
    #: (a separate call after the review) — read by the delivery hold only.
    point_tags: tuple[tuple[str, str], ...] = ()
    #: ``(issue text, check key)`` for the blocking issues a deterministic CHECK put on
    #: this outcome (``ReviewSettle.check_keys``, set by the producer). Only these are
    #: code facts; every other blocking issue is the reviewer's finding, whatever its
    #: text looks like — a finding is routed by who produced it, never by its wording.
    check_issues: tuple[tuple[str, str], ...] = ()
    #: #703 — terms the delivery's loop demanded in ≥ 2 rounds (see :class:`DemandRecord`).
    #: A statement about the delivery, never about one verdict: it never affects
    #: :attr:`status`, and :meth:`worse_of` keeps whichever side carries it.
    repeated_demands: tuple[RepeatedDemand, ...] = field(default=())
    #: R-2 — the document the LAST verdict of this outcome was rendered over, in the
    #: producer's composed shape (CV: the raw ``TailoredCVData`` compose of the reviewed
    #: draft; letter: the composed letter dict). Carried through :meth:`worse_of` with
    #: the verdict it belongs to. A measurement input only: never compared, never
    #: persisted, never rendered.
    reviewed_subject: Any = field(default=None, compare=False, repr=False)
    #: R-2 — what changed between ``reviewed_subject`` and the delivered document
    #: (``review_delta``), set at the producer's hand-off to the audit. ``None`` = not
    #: measured. Read by :func:`build_terminal_review_check` when the outcome's findings
    #: do not stand against the delivered draft.
    unreviewed_changes: list[dict] | None = field(default=None, compare=False)
    #: GB-16: ``(issue text, anchor, found)`` from the final verdict's anchor check
    #: (``ReviewSettle.anchor_facts``). A finding with ``found=False`` named words the
    #: delivered document does not contain, also after one re-ask: its note carries
    #: ``anchor_found: False`` and it holds nothing (``point_rules.is_advice``).
    anchor_facts: tuple[tuple[str, str, bool], ...] = ()
    #: GB-26: the final verdict's blocking issues anchored as "a posting term the profile
    #: backs is absent" (``ReviewSettle.coverage_points``) — tagged ``coverage`` on the
    #: card, never a point, never sent to the class call.
    coverage_points: tuple[str, ...] = ()

    @property
    def findings_stand_against_delivered(self) -> bool:
        """Were this outcome's findings raised against the DELIVERED draft? (F-4)

        A finding is only *open* against the document it was read from. When a
        correction landed after the verdict and was never re-reviewed, the honest word
        is UNVERIFIED — see the module docstring's design point 3a and the 46-of-46
        measurement behind it.
        """
        if self.correction is not None:
            return self.correction.delivered_is_reviewed
        return (self.path or "") not in _CORRECTED_AFTER_VERDICT_PATHS

    @property
    def verdict_was_clean(self) -> bool:
        """The last verdict raised no blocking finding: it approved, or it raised
        only minor observations (WP-FR, F3). Only meaningful once a verdict exists
        (``rounds`` ≥ 1)."""
        return (
            self.rounds >= 1
            and not self.blocking_issues
            and (self.approved or bool(self.minor_issues))
        )

    @property
    def verdict_named_nothing(self) -> bool:
        """The last verdict rejected the draft without naming any issue at all."""
        return (
            self.rounds >= 1
            and not self.approved
            and not self.blocking_issues
            and not self.minor_issues
        )

    @property
    def status(self) -> str:
        """The ADR-039 check status this outcome maps to.

        Adversarial finding (Nougat UAT-fixes batch, 2026-09-20) generalised the
        F-4 draft-identity gate from `fail` paths to EVERY path: a `pass` is only
        honest when the delivered draft is the one the approving verdict actually
        read. Before this, a `_PASS_PATHS` settle reported `pass` unconditionally,
        so a post-verdict rewrite nobody reviewed (the letter's final-length-floor
        recondense, `cover_letter.py`) still shipped as a clean `terminal-review`
        check — the exact false-positive-control failure mode F-4 was built to
        catch, just on the approved side rather than the exhausted one. For every
        producer that has not wired ``correction`` (unchanged: `cv.py`, and any
        letter invocation before this fix), ``findings_stand_against_delivered``
        already defaults to ``True`` outside :data:`_CORRECTED_AFTER_VERDICT_PATHS`,
        so this generalisation is byte-identical there.
        """
        if self.path is None:
            return "not_applicable"
        if self.path in _UNKNOWN_PATHS:
            return "not_applicable"
        if not self.findings_stand_against_delivered:
            # The delivered draft is provably NOT the draft this outcome's last
            # verdict was rendered over — a correction (or, on the letter, a bare
            # post-verdict recondense) landed afterward and nobody re-reviewed
            # it. Neither "open" nor "clean" is honest; report unknown/unverified,
            # whichever path this was.
            return "not_applicable"
        if self.path in _FAIL_PATHS:
            # WP-FR (Hazelnut build 3, delivery F3): the status follows the VERDICT.
            # A fail path is reached with no blocking finding when the last verdict
            # approved (or raised only minor notes) and a deterministic CHECK
            # reopened the round (E068 `checks_fn`, which opens a corrector round
            # even after an approval) — then the corrector cycled, failed or was
            # malformed. The reviewer found nothing to fix; the check reports
            # itself (its own ATS row, or the delivered-draft note). Reporting
            # "findings still open … (the verdict named no issue text)" said "not
            # ready" with nothing to fix (Daniel's letter, 2026-10-22).
            if self.verdict_was_clean:
                return "pass"
            # No verdict was obtained at all (a malformed first answer): no review
            # read the delivered draft — incomplete, held as such (MD-G9).
            if self.rounds < 1 and not self.blocking_issues:
                return "not_applicable"
            # GARH step 3: a rejection that named nothing, also after the loop asked
            # the reviewer once for its reason (``reviewer.UNNAMED_REJECTION_REASK``),
            # is ONE open point the person decides (:data:`UNNAMED_REJECTION_KEY`).
            # Fail-safe in the reporting direction: an unrecognised blocking-path
            # settle with no issues recorded is still not evidence of a clean review.
            return "fail"
        if self.path in _PASS_PATHS:
            return "pass"
        # A settle path this module has not been taught. Never claim it was clean.
        return "not_applicable"

    def after(self, earlier: "TerminalReviewOutcome | None") -> "TerminalReviewOutcome":
        """WP-C (GARH): fold an EARLIER invocation of this delivery's terminal review
        into this LATER one.

        When this invocation's last verdict read the draft it delivered (the measured
        F-4 fact), that verdict is the statement about the delivered document — open
        findings and clean alike — and it supersedes every earlier invocation's verdict,
        which read a draft that no longer ships. Rounds are summed and notes kept (a note
        describes something that happened to the document). Otherwise this is
        :meth:`worse_of` unchanged. The CV terminal review calls it, and since RULING G-2
        the letter's re-entry fold (``cover_letter``); the letter's fold of one
        invocation's settles keeps :meth:`worse_of`.
        """
        if earlier is None:
            return self
        if (
            self.rounds >= 1
            and self.correction is not None
            and self.correction.delivered_is_reviewed
        ):
            import dataclasses

            return dataclasses.replace(
                self,
                rounds=self.rounds + earlier.rounds,
                notes=_fold_notes(self.notes, earlier.notes),
                repeated_demands=self.repeated_demands or earlier.repeated_demands,
                # MD-G36 (X-5c): the later verdict supersedes the earlier one's
                # FINDINGS, never its classes — a text an earlier call classed
                # differently is truth (``_fold_point_tags``).
                point_tags=_fold_point_tags(self.point_tags, earlier.point_tags),
                check_issues=_fold_check_issues(self.check_issues, earlier.check_issues),
            )
        return self.worse_of(earlier)

    def worse_of(self, other: "TerminalReviewOutcome | None") -> "TerminalReviewOutcome":
        """Fold a second invocation of the same delivery's terminal review into this
        one, keeping the WORSE status and summing the rounds.

        A delivery can invoke the terminal loop more than once (clause 3's re-entry;
        the letter's final-length-floor round). Reporting only the last one would let a
        clean final round erase an earlier exhaustion that shipped content — the
        "seam evidence is not delivery evidence" failure in the reporting layer.
        """
        if other is None:
            return self
        # F-4: an APPROVED verdict rendered over the DELIVERED draft supersedes every
        # earlier outcome of this delivery. The clause-3 re-entry loop exists precisely
        # to re-review an earlier round's correction; when that re-review approved the
        # delivered document, reporting the earlier round's finding — as open OR as
        # unverified — is the same false alarm one level up. Only ever on the MEASURED
        # fact: without `correction` nothing is superseded and the fold below is
        # byte-identical to its pre-F-4 behaviour for every unwired producer.
        for winner, loser in ((self, other), (other, self)):
            if (
                winner.approved
                and winner.status == "pass"
                and winner.correction is not None
                and winner.correction.delivered_is_reviewed
            ):
                return TerminalReviewOutcome(
                    chain_id=winner.chain_id,
                    path=winner.path,
                    approved=True,
                    blocking_issues=winner.blocking_issues,
                    minor_issues=winner.minor_issues,
                    rounds=self.rounds + other.rounds,
                    notes=_fold_notes(winner.notes, loser.notes),
                    correction=winner.correction,
                    repeated_demands=self.repeated_demands or other.repeated_demands,
                    plain_notes=tuple(dict.fromkeys(winner.plain_notes + loser.plain_notes)),
                    point_tags=_fold_point_tags(winner.point_tags, loser.point_tags),
                    check_issues=_fold_check_issues(winner.check_issues, loser.check_issues),
                    reviewed_subject=winner.reviewed_subject,
                    anchor_facts=winner.anchor_facts,
                    coverage_points=winner.coverage_points,
                )
        order = {"fail": 2, "not_applicable": 1, "pass": 0}

        def _rank(o: "TerminalReviewOutcome") -> tuple[int, int]:
            # Adversarial finding, 2026-09-20: once `status` (above) can demote
            # a `pass`-path outcome to `not_applicable` on the draft-identity
            # fact, two outcomes can tie on status while one still carries a
            # real earlier finding the other does not (e.g. a genuine
            # exhaustion vs. an approved-but-now-unverified later round). A
            # bare status tie must not silently drop that finding's text, so
            # the tie-break's second key prefers the outcome that still names
            # one.
            return (order[o.status], 1 if o.blocking_issues else 0)

        keep, drop = (self, other) if _rank(self) >= _rank(other) else (other, self)
        return TerminalReviewOutcome(
            chain_id=keep.chain_id,
            path=keep.path,
            approved=keep.approved,
            blocking_issues=keep.blocking_issues,
            minor_issues=keep.minor_issues,
            rounds=self.rounds + other.rounds,
            # A note describes something that HAPPENED to the document, so unlike
            # the verdict fields it is never dropped by the fold — both
            # invocations' notes survive, deduped, order kept.
            notes=_fold_notes(keep.notes, drop.notes),
            correction=keep.correction,
            repeated_demands=self.repeated_demands or other.repeated_demands,
            plain_notes=tuple(dict.fromkeys(keep.plain_notes + drop.plain_notes)),
            point_tags=_fold_point_tags(keep.point_tags, drop.point_tags),
            check_issues=_fold_check_issues(keep.check_issues, drop.check_issues),
            reviewed_subject=keep.reviewed_subject,
            # the facts belong to the verdict whose findings are kept
            anchor_facts=keep.anchor_facts,
            coverage_points=keep.coverage_points,
        )


def measure_correction(
    settle: ReviewSettle,
    reviewed_draft: dict[str, Any],
    *,
    structured_output: bool = False,
    delivered_draft: dict[str, Any] | None = None,
) -> CorrectionFacts:
    """The F-4 facts about this settle: was the delivered draft the reviewed one, and
    what did the existing corrector-compliance instrument make of each finding?

    Pure, never an LLM call. ``reviewed_draft`` is the draft the LAST verdict was
    rendered over — the caller inside the chain is the only code that knows it, because
    ``review_and_refine`` hands the reviewer prompt function that draft and keeps no
    record of it afterwards.

    ``delivered_draft`` (adversarial finding, Nougat UAT-fixes batch, 2026-09-20):
    the ACTUAL final delivered draft, when the caller can supply one that is not
    ``settle.settled`` — the letter's final-length-floor recondense
    (``cover_letter.py``) is a bare rewrite that reassigns the delivered content
    AFTER this settle already happened, so ``settle.settled`` alone is stale by
    the time the report is built. ``None`` (the default) keeps the pre-existing
    behaviour of comparing against ``settle.settled`` exactly, so every producer
    that has not wired this (``cv.py``, and the letter before this fix) is
    byte-identical.

    Two shared instruments, no new ones (ADR-066):
    ``services.subject_identity.subject_hash`` — the SAME canonicalisation the #538/#539
    subject-identity instrument already uses on both mounts — and
    ``services.review_compliance.measure_corrector_compliance`` (#537), which already
    runs on exactly this reviewed→corrected adjacency every round and is already
    polarity-aware (see its docstring on one-sided shapes). ``blocking_issues`` carries
    texts, so the ``ReviewIssue`` objects are rebuilt at blocking severity — the only
    severity ``measure_corrector_compliance`` measures.
    """
    from applire.prompts.review_severity import SEVERITY_BLOCKING
    from applire.services.load_bearing import stringify_draft
    from applire.services.review_compliance import (
        ComplianceOutcome,
        measure_corrector_compliance,
    )
    from applire.services.review_issues import ReviewIssue
    from applire.services.subject_identity import subject_hash

    if delivered_draft is not None:
        delivered = delivered_draft if isinstance(delivered_draft, dict) else {}
    else:
        delivered = settle.settled if isinstance(settle.settled, dict) else {}
    same = subject_hash(delivered) == subject_hash(reviewed_draft)
    counts: dict[ComplianceOutcome, int] = {o: 0 for o in ComplianceOutcome}
    if not same and settle.blocking_issues:
        verdicts = measure_corrector_compliance(
            [ReviewIssue(text=t, severity=SEVERITY_BLOCKING) for t in settle.blocking_issues],
            stringify_draft(reviewed_draft),
            stringify_draft(delivered),
            structured_output=structured_output,
        )
        for verdict in verdicts:
            counts[verdict.outcome] += 1
    return CorrectionFacts(
        delivered_is_reviewed=same,
        implemented=counts[ComplianceOutcome.IMPLEMENTED],
        not_implemented=counts[ComplianceOutcome.NOT_IMPLEMENTED],
        indeterminate=counts[ComplianceOutcome.INDETERMINATE],
        unmeasurable=counts[ComplianceOutcome.UNMEASURABLE],
    )


def settle_to_outcome(
    settle: ReviewSettle,
    *,
    chain_id: str,
    reviewed_draft: dict[str, Any] | None = None,
    structured_output: bool = False,
    delivered_draft: dict[str, Any] | None = None,
    reviewed_subject: Any = None,
) -> TerminalReviewOutcome:
    """Project a loop settle onto the reportable outcome. Pure.

    ``reviewed_draft`` (F-4) is the draft the LAST verdict of this invocation was
    rendered over. Supplying it turns the "are these findings open against the DELIVERED
    document" question from a settle-path inference into a measured fact; omitting it
    keeps the pre-F-4 behaviour exactly (see :data:`_CORRECTED_AFTER_VERDICT_PATHS`), so
    a chain can wire it independently of every other chain. A measurement that raises is
    never allowed to cost the report: this is a reporting layer, and it may not become a
    new way for generation to fail (ADR-039).

    ``delivered_draft`` (adversarial finding, 2026-09-20) overrides ``settle.settled``
    as the "delivered" side of :func:`measure_correction`'s identity check — see that
    function's docstring. ``None`` keeps this call byte-identical to before.
    """
    correction: CorrectionFacts | None = None
    if reviewed_draft is not None:
        try:
            correction = measure_correction(
                settle,
                reviewed_draft,
                structured_output=structured_output,
                delivered_draft=delivered_draft,
            )
        except Exception as _exc:  # pragma: no cover - fail-safe, logged by the caller's chain
            logger.error(
                "terminal_review_outcome: correction measurement failed for chain=%s "
                "path=%s; reporting from the settle path alone (%s)",
                chain_id,
                settle.path, type(_exc).__name__,
            )
            clog.debug(
                "terminal_review_outcome: correction measurement failed for chain=%s "
                "path=%s; reporting from the settle path alone",
                chain_id,
                settle.path, exc_info=True,
            )
            correction = None
    return TerminalReviewOutcome(
        chain_id=chain_id,
        path=settle.path,
        approved=settle.approved,
        blocking_issues=settle.blocking_issues,
        minor_issues=settle.minor_issues,
        rounds=settle.rounds,
        correction=correction,
        plain_notes=tuple(getattr(settle, "plain_notes", ()) or ()),
        check_issues=tuple(getattr(settle, "check_keys", ()) or ()),
        reviewed_subject=reviewed_subject,
        anchor_facts=tuple(getattr(settle, "anchor_facts", ()) or ()),
        coverage_points=tuple(getattr(settle, "coverage_points", ()) or ()),
    )


def _truncate(text: str) -> str:
    if len(text) <= _DETAILS_MAX_CHARS:
        return text
    return text[: _DETAILS_MAX_CHARS - 1].rstrip() + "…"


#: Below this many characters, naming a finding by a first-chars excerpt stops
#: being useful — the finding is counted in a trailing "(+k more)" marker
#: instead of shown as an unreadable fragment (adversarial finding, blind
#: Kaile probe on the integrated tree, 2026-09-20: a 4-finding `not_applicable`
#: report's whole-string `_truncate` at `_DETAILS_MAX_CHARS` cut off mid-word
#: and silently dropped 2 of the 4 raised findings — the fact report's own
#: contract, do-not #1, is that every finding is still named).
_MIN_FINDING_EXCERPT_CHARS = 60


def _findings_budget(outcome: "TerminalReviewOutcome", preamble: str) -> int:
    """How many characters :func:`_join_findings_bounded` may spend on the
    findings list, so the FULLY ASSEMBLED details string (preamble + findings
    + notes) stays within `_DETAILS_MAX_CHARS` without the whole-string
    `_truncate` (still the backstop for a pathological case this cannot
    foresee, e.g. an unusually long note — never removed) needing to cut into
    the findings text at all under realistic report sizes.

    ``preamble`` is everything the caller has already composed for THIS body
    (the head sentence, the compliance sentence when present, and the
    findings-list label) — reserved in full, because dropping or truncating
    the mechanism sentence would make the report unreadable, never the
    findings. ``outcome.notes`` (#664) are reserved too: `_details` appends
    them AFTER this body returns, so they must be budgeted for here or the
    outer `_truncate` could still cut a finding to make room for them.
    """
    notes_text = " ".join(_all_notes(outcome))
    reserved = len(preamble) + (len(notes_text) + 1 if notes_text else 0)
    return max(_DETAILS_MAX_CHARS - reserved, _MIN_FINDING_EXCERPT_CHARS)


def _join_findings_bounded(findings: tuple[str, ...], *, budget: int) -> str:
    """Every finding named, within `budget` characters — never a whole-string
    truncation that silently drops the findings nearer the end of the join.

    Each finding gets an EQUAL share of `budget` first (typically well over
    the fix brief's own floor of "~150 chars" for a realistic finding count
    and budget). When even `_MIN_FINDING_EXCERPT_CHARS` per finding will not
    fit ALL of them, later findings are dropped from the TEXT and counted in
    a trailing "(+k more)" marker instead — the report's "every finding named"
    contract (do-not #1) is then satisfied by the COUNT, never by silence.
    """
    if not findings:
        return "(the verdict named no issue text)"
    sep = "; "
    joined = sep.join(findings)
    budget = max(budget, 0)
    if len(joined) <= budget:
        return joined
    total = len(findings)
    n = total
    while n > 1:
        tail = "" if n == total else f" (+{total - n} more)"
        available = budget - len(tail) - len(sep) * (n - 1)
        if available // n >= _MIN_FINDING_EXCERPT_CHARS:
            break
        n -= 1
    tail = "" if n == total else f" (+{total - n} more)"
    available = max(budget - len(tail) - len(sep) * max(n - 1, 0), n)
    share = max(available // n, 1)
    parts = []
    for text in findings[:n]:
        if len(text) <= share:
            parts.append(text)
        else:
            cut = max(share - 1, 1)
            parts.append(text[:cut].rstrip() + "…")
    return sep.join(parts) + tail


def _details(outcome: TerminalReviewOutcome) -> str:
    """The EN diagnostic. Names the mechanism AND the open findings — a status
    without the finding tells the user something is wrong and not what.

    ``notes`` (#664) are appended on EVERY status: a sentence the delivery
    pipeline removed from the letter is something the candidate must be told
    regardless of how the verdict itself settled."""
    return _truncate(_with_notes(_body(outcome), _all_notes(outcome)))


def _repeated_demand_sentence(outcome: TerminalReviewOutcome) -> str:
    """#703 — the EN sentence naming every repeated demand with its count. Locale-
    neutral data rides ``signals``; this sentence is the agent door's / legacy
    reader's fallback, like every ``details``."""
    demands = outcome.repeated_demands
    if not demands:
        return ""
    parts = []
    for d in demands:
        where = "now in the document" if d.in_document else "not in the document"
        parts.append(f"{d.term} ({d.rounds} of {d.total_rounds} rounds, {where})")
    return "Asked for again and again while writing: " + "; ".join(parts) + "."


#: R2-5: the EN sentence a group of structured notes reads as in ``details`` —
#: the strings these producers wrote before the notes became data.
_CODE_NOTES_HEAD = {
    "cv": "Code checks still open on the delivered CV (shipped and reported): ",
    "letter": (
        "Checks the review could not resolve before delivery (nothing was removed or "
        "rewritten for you): "
    ),
}
_POST_CONDENSE_HEAD = (
    "The reviewer's notes on the shortened letter — check these (advisory, not "
    "verified; the letter was not revised after shortening): "
)


def _note_texts(notes: tuple["str | TerminalNote", ...]) -> tuple[str, ...]:
    """The EN form of ``notes`` for ``details``: plain strings as written; the
    structured notes folded into the sentences they always read as."""
    out: list[str] = []
    cv_code: list[TerminalNote] = []
    letter_code: list[TerminalNote] = []
    post: list[TerminalNote] = []
    post_at: int | None = None
    for n in notes:
        if isinstance(n, TerminalNote) and n.kind == "code":
            (letter_code if (n.key or "").startswith("letter.") else cv_code).append(n)
        elif isinstance(n, TerminalNote) and n.key == "letter.post_condense":
            if post_at is None:
                post_at = len(out)  # the group reads where it first appeared
                out.append("")
            post.append(n)
        else:
            out.append(note_text(n))
    if post_at is not None:
        out[post_at] = _POST_CONDENSE_HEAD + " | ".join(n.text for n in post)
    if cv_code:
        out.append(
            _CODE_NOTES_HEAD["cv"]
            + "; ".join(f"{n.key}: {n.text[:140]}" for n in cv_code[:4])
            + (f" (+{len(cv_code) - 4} more)" if len(cv_code) > 4 else "")
        )
    if letter_code:
        out.append(_CODE_NOTES_HEAD["letter"] + " ".join(
            f"[{(n.key or '').removeprefix('letter.')}] {n.text}" for n in letter_code
        ))
    return tuple(out)


def _all_notes(outcome: TerminalReviewOutcome) -> tuple[str, ...]:
    sentence = _repeated_demand_sentence(outcome)
    return _note_texts(outcome.notes) + ((sentence,) if sentence else ())


def _with_notes(body: str, notes: tuple[str, ...]) -> str:
    if not notes:
        return body
    return f"{body} " + " ".join(notes)


def _compliance_sentence(outcome: TerminalReviewOutcome) -> str:
    """What the deterministic corrector-compliance instrument could and could not say.

    Its scope is stated in the same breath as its numbers: a compliance count computed
    over the findings whose SHAPE is mechanically checkable must never read as covering
    the whole round (``review_compliance``'s own contract, and the
    "instrument silence is scoped to what it examines" rule).
    """
    facts = outcome.correction
    total = len(outcome.blocking_issues)
    if facts is None or not total:
        return ""
    if facts.measured == 0:
        return (
            f"None of the {total} finding(s) has a mechanically checkable shape, so "
            "whether the correction addressed them cannot be decided deterministically "
            "— read them against the document yourself."
        )
    return (
        f"A deterministic check of the correction could decide {facts.measured} of "
        f"{total} finding(s) mechanically ({facts.implemented} implemented, "
        f"{facts.not_implemented} not implemented, {facts.indeterminate} inconclusive); "
        f"{facts.unmeasurable} carry no mechanically checkable shape."
    )


def _unverified_body(outcome: TerminalReviewOutcome) -> str:
    """F-4: the document changed after the last verdict and the revision was never
    re-reviewed. Neither open nor clean is honest, so this is UNVERIFIED.

    Two shapes (adversarial finding, 2026-09-20 generalised :meth:`TerminalReviewOutcome.
    status` from fail paths to every path): a blocking verdict whose corrector-revised
    draft was never re-reviewed (the original F-4 shape, findings named) — or an
    APPROVED verdict whose delivered draft is a LATER, unreviewed rewrite (the letter's
    final-length-floor recondense: no findings to name, but the "clean" verdict itself
    no longer describes what shipped)."""
    if not outcome.blocking_issues:
        return (
            f"The terminal review settled after {outcome.rounds} round(s) with no "
            "blocking finding, but the document changed again after that verdict — a "
            "later rewrite (e.g. the letter's final-length-floor re-condense) revised "
            "it and that revision was never reviewed. This document's review status is "
            "UNVERIFIED against what was actually delivered — not confirmed clean."
        )
    head = (
        f"The terminal review settled after {outcome.rounds} round(s) with "
        f"{len(outcome.blocking_issues)} finding(s) raised against the draft it last "
        "read. The corrector then revised the document and that revision was not "
        "re-reviewed, so these findings are UNVERIFIED against the delivered document "
        "— not confirmed."
    )
    parts = [head]
    sentence = _compliance_sentence(outcome)
    if sentence:
        parts.append(sentence)
    label = "Unverified findings: "
    preamble = " ".join(parts) + " " + label
    budget = _findings_budget(outcome, preamble)
    body = _join_findings_bounded(outcome.blocking_issues, budget=budget)
    parts.append(f"{label}{body}")
    return " ".join(parts)


def _body(outcome: TerminalReviewOutcome) -> str:
    status = outcome.status
    if status == "not_applicable":
        if outcome.path is None:
            return (
                "The terminal review did not run for this document, so its verdict is "
                "unknown — not clean."
            )
        if not outcome.findings_stand_against_delivered:
            # Adversarial finding, 2026-09-20: was scoped to `_FAIL_PATHS` only —
            # widened so a `_PASS_PATHS` settle demoted by the generalised
            # `status` property (a clean verdict over a draft that is not the
            # delivered one) gets the same honest UNVERIFIED wording, not the
            # generic "result is unknown" fallback below.
            return _unverified_body(outcome)
        if outcome.path in _FAIL_PATHS and outcome.verdict_named_nothing:
            return (
                f"The terminal review rejected the draft after {outcome.rounds} "
                "round(s) without naming an issue, and the correction loop stopped "
                f"({outcome.path}); its result is unknown — not clean, and nothing is "
                "named to fix."
            )
        return (
            "The terminal review ran but no verdict could be obtained "
            f"(settle path: {outcome.path}); its result is unknown, not clean."
        )
    if status == "pass" and _truth_code_points(outcome):
        return (
            "The terminal review raised no blocking finding, but a code check found "
            f"{_truth_code_points(outcome)} statement(s) on the delivered document that "
            "the profile does not back; each is an open point the person decides."
        )
    if status == "pass" and outcome.path in _FAIL_PATHS:
        # WP-FR (F3): the verdict was clean; a deterministic code check reopened
        # the round and the correction loop stopped. Name both halves.
        head = (
            "The terminal review raised no blocking finding. A code check reopened "
            f"the draft and the correction loop stopped ({outcome.path}); that code "
            "check reports its own result separately."
        )
        if outcome.minor_issues:
            return (
                f"{head} Observations recorded for your judgement (never acted on "
                "automatically): " + "; ".join(outcome.minor_issues)
            )
        return head
    if status == "fail":
        head = {
            "exhausted": (
                "The terminal review exhausted its retries with findings still open, and "
                "the document was delivered unreviewed"
            ),
            "cycle_detected": (
                "The terminal review stopped early because the corrector reproduced an "
                "earlier draft (a cycle), with findings still open"
            ),
            "generator_call_failed": (
                "The terminal review's correction call failed, so its findings were never "
                "acted on"
            ),
            "review_malformed": (
                "The terminal review's reviewer or correction call returned malformed "
                "output that could not be parsed, so the document was delivered without "
                "a completed review"
            ),
        }.get(outcome.path or "", "The terminal review settled with findings still open")
        if not outcome.blocking_issues:
            return (
                f"{head} after {outcome.rounds} round(s). The last verdict rejected the "
                "delivered document without naming an issue, also when asked once for "
                "its reason; that rejection is one open point the person decides."
            )
        label = "Open findings: "
        preamble = f"{head} after {outcome.rounds} round(s). {label}"
        budget = _findings_budget(outcome, preamble)
        body = _join_findings_bounded(outcome.blocking_issues, budget=budget)
        return f"{head} after {outcome.rounds} round(s). {label}{body}"
    # pass
    if outcome.minor_issues:
        return (
            "The terminal review raised no blocking finding. Observations recorded for "
            "your judgement (never acted on automatically): "
            + "; ".join(outcome.minor_issues)
        )
    return (
        "The terminal review approved the delivered document with no findings."
        if outcome.approved
        else "The terminal review settled with no blocking finding."
    )


def open_points_hash(outcome: "TerminalReviewOutcome", *, state: str | None = None) -> str:
    """WP-C (GARH): the basis of the person's decision on an open terminal review —
    sha256 (first 16 hex) over the last verdict's blocking findings and the open code
    facts on the delivered draft, order-independent. A fact, never a judgement."""
    import hashlib

    code = sorted(
        f"{n.key}|{n.text}" for n in outcome.notes
        if isinstance(n, TerminalNote) and n.kind == "code"
    )
    body: dict[str, Any] = {"blocking": sorted(outcome.blocking_issues), "code": code}
    if state is not None:  # a held state other than open points (MD-G9)
        body["state"] = state
    payload = json.dumps(body, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def unreviewed_changes_hash(changes: list) -> str:
    """Ruling P-1: the first 16 hex chars of sha256 over the canonical JSON of the
    persisted delta — what a later "Passt so" decision binds to."""
    import hashlib

    dumped = [c.model_dump() if hasattr(c, "model_dump") else c for c in changes]
    canonical = json.dumps(dumped, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _persistable_changes(
    outcome: "TerminalReviewOutcome", explicit: list[dict] | None
) -> list[dict] | None:
    """R-2: the delta is only a statement when the delivered draft is NOT the one the
    last verdict read; otherwise (reviewed delivery) and when empty, ``None`` — an
    empty list is never persisted."""
    if outcome.findings_stand_against_delivered:
        return None
    changes = explicit if explicit is not None else outcome.unreviewed_changes
    return list(changes) if changes else None


def build_terminal_review_check(
    outcome: TerminalReviewOutcome | None,
    *,
    previous: dict | None = None,
    document: str = "cv",
    unreviewed_changes: list[dict] | None = None,
) -> ATSCheck:
    """The ADR-039 check for this document's terminal review. NEVER returns ``None``.

    ``outcome`` is the fresh settle from THIS invocation's terminal review; ``previous``
    is the ``terminal-review`` check dict from the report already persisted on the row,
    when there is one.

    **Carry-forward.** The audit-and-persist seam is also reached by the section-editor
    re-audit and the agent-authored re-audit, where no terminal review ran in that
    invocation. Recomputing ``not_applicable`` there would let any later edit launder a
    document that shipped on an exhausted review into one that reads as cleanly audited
    (the #634 class again, from the other side). So a fresh outcome always wins, and in
    its absence the previously persisted check is re-emitted verbatim. This is the one
    place an ADR-039 report deliberately carries a row it did not compute in this
    invocation — the check is a statement about the review that produced the document,
    not about the text as it now stands, and the ADR-039 amendment of 2026-09-04 records
    the exception rather than leaving it to be discovered.
    """
    del document  # both documents share the id and the vocabulary; kept for call-site clarity
    if outcome is not None:
        key, count = _state_key(outcome)
        changes = _persistable_changes(outcome, unreviewed_changes)
        return ATSCheck(
            unreviewed_changes=changes,
            unreviewed_changes_hash=unreviewed_changes_hash(changes) if changes else None,
            # MD-G9: every held state carries the basis a "Passt so" binds to — the
            # open points, or (incomplete: no verdict read the delivered draft) the
            # state itself. The unverified states bind to `unreviewed_changes_hash`.
            open_points_hash=(
                open_points_hash(outcome, state=UNNAMED_REJECTION_KEY) if _is_unnamed_open(outcome)
                else open_points_hash(outcome) if key == "terminal-review-open"
                else open_points_hash(outcome, state=key) if key == "terminal-review-incomplete"
                else None
            ),
            id=TERMINAL_REVIEW_CHECK_ID,
            status=outcome.status,
            details=_details(outcome),
            details_key=key,
            details_params={"count": count},
            notes=_check_notes(outcome),
            **_repeated_demand_fields(outcome),
        )
    if previous:
        try:
            carried = ATSCheck.model_validate(previous)
        except Exception:
            carried = None
        if carried is not None and carried.id == TERMINAL_REVIEW_CHECK_ID:
            return carried
    return ATSCheck(
        id=TERMINAL_REVIEW_CHECK_ID,
        status="not_applicable",
        details=(
            "No terminal-review outcome is recorded for this document, so its verdict is "
            "unknown — not clean."
        ),
        details_key="terminal-review-not-run",
        details_params={"count": 0},
        notes=[],
    )


# ── R2-5 (founder ruling 2026-10-24): the card in the user's words ───────────
#
# The EN ``details`` above is the agent door's and the legacy reader's text and
# stays as it is. The review surface reads the state key, a count and the items
# below, and says them in the UI language — no round count, check id, UUID or
# field path reaches it (ux-audit-2 B-2: marcus-059/061, felix-018/055).

#: One lead sentence per state; the frontend catalog holds the words
#: (``ats.checkDetails.<key>``), this module only decides which one applies.
TERMINAL_REVIEW_DETAIL_KEYS = frozenset({
    "terminal-review-unverified",
    "terminal-review-unverified-clean",
    "terminal-review-open",
    "terminal-review-unnamed",
    "terminal-review-incomplete",
    "terminal-review-not-run",
    "terminal-review-clean-code-open",
    "terminal-review-observations",
    "terminal-review-clean",
    # DH-1: served only (review_signals.advice_check) — never persisted by this module.
    "terminal-review-advice",
})

#: The text form a deterministic check's issue is written in ("[cv.role_budget] …",
#: ``reviewer.CheckFinding.as_issue``). Used only to SHOW a producer-declared code fact
#: without its prefix — never to decide that an issue is a code fact
#: (``TerminalReviewOutcome.check_issues`` decides that).
_CHECK_ISSUE_RE = re.compile(
    r"^\[(?P<key>[a-z]+\.[a-z_]+)\]\s*(?:\(judge it: act only if it holds\)\s*)?(?P<text>.*)$",
    re.DOTALL,
)

#: Bounds on the card's lists — the ``details`` string has its own bound.
_NOTES_MAX_PER_KIND = 6
_NOTE_TEXT_MAX = 400


def _truth_code_points(outcome: TerminalReviewOutcome) -> int:
    """How many of the outcome's code facts are points the person decides (a truth key
    or an unknown one, :func:`point_rules.is_point`) — never advice."""
    from applire.services import point_rules

    return sum(
        1 for n in outcome.notes
        if isinstance(n, TerminalNote) and n.kind == "code"
        and point_rules.is_point({"kind": "code", "key": n.key})
    )


def _state_key(outcome: TerminalReviewOutcome) -> tuple[str, int]:
    """Which lead sentence the card opens with, and the count it names. Mirrors the
    branches of :func:`_body` one to one."""
    status = outcome.status
    blocking = len(outcome.blocking_issues)
    if status == "not_applicable":
        if outcome.path is None:
            return "terminal-review-not-run", 0
        if not outcome.findings_stand_against_delivered:
            if blocking:
                return "terminal-review-unverified", blocking
            return "terminal-review-unverified-clean", 0
        if outcome.path in _FAIL_PATHS and outcome.verdict_named_nothing:
            return "terminal-review-unnamed", 0
        return "terminal-review-incomplete", 0
    code_open = sum(1 for n in outcome.notes if isinstance(n, TerminalNote) and n.kind == "code")
    truth_code = _truth_code_points(outcome)
    if status == "pass" and truth_code:
        # DH-1 ("truth points hold"): a clean verdict does not clear a code fact that
        # says the page states what the profile does not (``point_rules.TRUTH_CODE_KEYS``,
        # an unknown key alike) — the card is open on those lines.
        return "terminal-review-open", truth_code
    if status == "pass" and (outcome.path in _FAIL_PATHS or code_open):
        return "terminal-review-clean-code-open", code_open
    if status == "fail":
        if not outcome.blocking_issues:
            # GARH step 3: the nameless rejection is one point (``_check_notes``).
            return "terminal-review-open", 1
        # MD-G9 (adv/holds H-1): a failed or malformed CORRECTOR call after a blocking
        # verdict leaves that verdict's findings open on the very draft it read and
        # that ships (status `fail` = they stand against the delivered draft) — the
        # reviewed final draft with open points, whatever path ended the loop.
        return "terminal-review-open", blocking
    if outcome.minor_issues:
        return "terminal-review-observations", len(outcome.minor_issues)
    return "terminal-review-clean", 0


#: GARH step 3: the card line for a final verdict that rejected the document and named
#: no reason, also when asked once. A ``review.`` key, so it is always a point
#: (``point_rules.POINT_KEY_PREFIXES``); the web card says it from
#: ``ats.terminalReview.code.review-unnamed``, the agent relays ``plain``.
UNNAMED_REJECTION_KEY = "review.unnamed"
UNNAMED_REJECTION_TEXT = (
    "The final review rejected this version without naming a reason, also when asked "
    "once for it."
)
UNNAMED_REJECTION_PLAIN = (
    "Our final check rejected this version without naming a reason, even when asked. "
    "Read the document once yourself, then decide."
)


def _is_unnamed_open(outcome: TerminalReviewOutcome) -> bool:
    """The final verdict rejected the delivered draft and nothing names a reason: no
    finding of the reviewer and no code fact its producer folded into the list (a
    declared fact is the reason, as a blocking check is for the loop's re-ask)."""
    return outcome.status == "fail" and not outcome.blocking_issues


def _finding_note(
    text: str,
    plain: dict[str, str],
    point_tags: tuple[tuple[str, str], ...] = (),
    checks: dict[str, str] | None = None,
    anchors: dict[str, tuple[str, bool]] | None = None,
) -> dict[str, Any]:
    key = (checks or {}).get(text)
    if key:
        m = _CHECK_ISSUE_RE.match(text.strip())
        shown = m.group("text") if m and m.group("key") == key else text
        return {"kind": "code", "key": key, "text": shown[:_NOTE_TEXT_MAX]}
    note = (plain.get(text) or "").strip()
    out = {"kind": "finding", "text": text[:_NOTE_TEXT_MAX], "plain": note[:_NOTE_TEXT_MAX] or None}
    tag = point_tag_for(point_tags, text)
    if tag:
        # DH-1: the finding's class (services/point_class) — the delivery hold reads it (review_signals).
        out["tag"] = tag
    anchor = (anchors or {}).get(text)
    if anchor is not None:
        # GB-16: the words of the delivered document the finding names; not found there
        # (after one re-ask) = shown, never held.
        out["anchor"] = anchor[0][:_NOTE_TEXT_MAX]
        if not anchor[1]:
            out["anchor_found"] = False
    return out


def _check_notes(outcome: TerminalReviewOutcome) -> list[dict[str, Any]]:
    """The card's items: the verdict's findings (the blocking ones; the minor ones
    when nothing blocked), then the pipeline's notes. Repeated demands are not
    repeated here — they ride ``signals`` and have their own rows (#703)."""
    from_minor = not outcome.blocking_issues and outcome.status == "pass"
    raw = outcome.blocking_issues or (outcome.minor_issues if from_minor else ())
    plain = dict(outcome.plain_notes)
    checks = dict(outcome.check_issues)
    anchors = {t: (a, bool(found)) for t, a, found in (outcome.anchor_facts or ())}
    findings = [_finding_note(t, plain, outcome.point_tags, checks, anchors) for t in raw if t and t.strip()]
    if from_minor:
        # #871 (ADR-107 cl. 3): the reviewer's own severity — a clean verdict's minor
        # note never reaches the class call; marked so it reads as advice, not a point.
        for x in findings:
            if x["kind"] == "finding":
                x["severity"] = "minor"
    pipeline: list[dict[str, Any]] = []
    for n in outcome.notes:
        if isinstance(n, TerminalNote):
            pipeline.append({
                "kind": n.kind if n.kind in ("finding", "code", "note") else "note",
                "key": n.key,
                "subjects": list(n.subjects),
                "text": n.text[:_NOTE_TEXT_MAX],
                "plain": (n.plain or "")[:_NOTE_TEXT_MAX] or None,
                **({"tag": n.tag} if n.tag else {}),
            })
        elif n and n.strip():
            # A producer that still writes a plain string: shown as a generic
            # note (the UI never prints its English text in another language).
            pipeline.append({"kind": "note", "key": None, "text": n[:_NOTE_TEXT_MAX]})
    # A code fact the loop raised AND the delivered-draft check still reports is
    # one item: the delivered draft's (it carries the subjects and is the truth
    # about what ships).
    delivered_keys = {x["key"] for x in pipeline if x["kind"] == "code"}
    findings = [x for x in findings if not (x["kind"] == "code" and x.get("key") in delivered_keys)]
    from applire.services import point_rules

    # GB-16 (class rule): a reviewer finding that restates an ADVISORY code fact — it names
    # that fact's subjects — keeps the fact's class. The fact is computed (the profile
    # records it; the page shows it or not); the reviewer's rewording does not make it a
    # truth point (re-probe efc9890c: "the summary names MES … no bullet shows it").
    for x in findings:
        if x["kind"] == "finding" and x.get("anchor_found") is not False:
            cls = point_rules.advisory_class_restated(x["text"], pipeline, x.get("anchor") or "")
            if cls:
                x["tag"] = cls
    # GB-26 (ADR-048 am. 2026-11-30, decision 3(b)): a finding the anchor check read as
    # "a posting term the profile backs is absent" is coverage — never a point (DH-1).
    coverage = {t[:_NOTE_TEXT_MAX] for t in (outcome.coverage_points or ()) if t}
    for x in findings:
        if x["kind"] == "finding" and x.get("text") in coverage:
            x["tag"] = "coverage"

    if _is_unnamed_open(outcome):
        pipeline.insert(0, {
            "kind": "code", "key": UNNAMED_REJECTION_KEY, "subjects": [],
            "text": UNNAMED_REJECTION_TEXT, "plain": UNNAMED_REJECTION_PLAIN,
        })
    out: list[dict[str, Any]] = []
    for kind in ("finding", "code", "note"):
        group = [x for x in findings + pipeline if x["kind"] == kind]
        if kind == "note":
            out.extend(group[:_NOTES_MAX_PER_KIND])
            if len(group) > _NOTES_MAX_PER_KIND:
                out.append({"kind": kind, "key": "more", "count": len(group) - _NOTES_MAX_PER_KIND})
            continue
        # MD-G32 (X-4): a POINT is never hidden behind "… and N more" — the person can
        # read every point they decide. Only advice is capped, and its "more" line is
        # marked advice so it counts nothing.
        points = [x for x in group if point_rules.is_point(x)]
        advice = [x for x in group if not point_rules.is_point(x)]
        out.extend(points)
        out.extend(advice[:_NOTES_MAX_PER_KIND])
        if len(advice) > _NOTES_MAX_PER_KIND:
            out.append({"kind": kind, "key": "more", "count": len(advice) - _NOTES_MAX_PER_KIND, "advice": True})
    return out


def _repeated_demand_fields(outcome: TerminalReviewOutcome) -> dict[str, Any]:
    """#703 — the machine-readable half: ``driver`` counts (the existing slot, read the
    key, never assume the single one) and the structured ``signals`` list when the
    schema carries it. Empty when nothing repeated, so every pre-#703 report shape is
    byte-identical."""
    demands = outcome.repeated_demands
    if not demands:
        return {}
    fields: dict[str, Any] = {
        "driver": {
            "repeated_demands": len(demands),
            "open": sum(1 for d in demands if not d.in_document),
        }
    }
    if "signals" in ATSCheck.model_fields:
        fields["signals"] = [d.as_signal() for d in demands]
    return fields


def previous_check(report: dict | None, check_id: str) -> dict | None:
    """The named check out of a previously persisted ``ats_report`` dict, or ``None``.

    Tolerant by design: a persisted report predating a check, a malformed blob and a
    NULL column must all read as "nothing to carry forward", never as an exception on
    the audit path (ADR-039: an audit failure may never fail or alter generation).
    """
    if not isinstance(report, dict):
        return None
    checks = report.get("checks")
    if not isinstance(checks, list):
        return None
    for check in checks:
        if isinstance(check, dict) and check.get("id") == check_id:
            return check
    return None
