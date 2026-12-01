# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-090 clause 6 — review decisions persisted per generated document.

``review_state`` (a nullable JSON column on ``generated_cvs`` and
``generated_cover_letters``, migration 0069) has exactly this shape::

    {"walked_at": ts | null,
     "decisions": [{"finding_key", "label", "action": "added"|"taken_out"|"edited",
                    "at", "undo": {"sections": [{"section_id", "before"}]} | null}]}

**A decision never hides a finding.** Every count derives from the LIVE report:
a finding the current report lists is open, whatever ``review_state`` says; a
decision only LABELS a finding the report no longer lists; a decision whose
finding reappears is open again (:func:`derive_review`, SF-REVIEW.9). The
browser-local walked bit (ADR-081 clause 5a) is retired in favour of
``walked_at``.

``finding_key`` = ``"<producer>:<_norm_quote(term or claim text)>"`` with producer
``ats`` or ``oracle`` — WITHOUT the list index the frontend key carried
(``term-${i}-…``), which shifts when an earlier finding clears. An ADR-081 clause 2
merged row (an Oracle claim folding into an ATS term) is rendered under ``ats:``;
the backend accepts either producer for it, because identity is the normalised
text (two findings that normalise equal are one finding, ADR-081 clause 2).

Group 1 is computed here the way the review surface computes it
(``frontend/lib/review-groups.ts`` ``buildGroup1`` + ``truthfulness-display.ts``
``flaggedClaims``): ATS ``present_unsupported`` terms first, then every Oracle
claim with a flag verdict that is not a "related" skill claim, folded into the
term it normalises equal to.
"""
from __future__ import annotations

import asyncio
import copy
import uuid
import weakref
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from applire.services.scope_requirements import _norm_quote

Producer = Literal["ats", "oracle", "critic", "send", "page"]
Action = Literal[
    "added", "taken_out", "edited", "kept", "supported", "moved", "as_goal", "translated", "no_change",
    "shortened",
]

#: ``send`` (ADR-099 cl. 9, WP-C): a document-level send check — today only the
#: failed ``document-language`` check ("Diese Stellen übersetzen"), keyed
#: ``send:document-language``. Never a group-1 row; its decision carries the undo
#: text of the translation.
PRODUCERS: tuple[str, ...] = ("ats", "oracle", "critic", "send", "page")
#: ADR-090 cl. 6's group-1 producers. `critic` (#702, ADR-060 amended 2026-10-07) keys a
#: CROSS-DOCUMENT item (`critic:<norm letter sentence>`): its decisions live in the same
#: state but never count toward group 1's "k of n decided", and never collide with a
#: group-1 decision whose fold happens to be equal.
GROUP_ONE_PRODUCERS: tuple[str, ...] = ("ats", "oracle")
# #702: `kept` — the candidate decided a cross-document item stays as it is.
# ADR-099 (WP-C): `moved` ("Wohin gehört das?" → a station), `as_goal` ("Ist das
# erreicht?" → Nein), `translated` ("Diese Stellen übersetzen") carry undo text;
# `no_change` marks a "Stimmt das?" answer whose testimony changed nothing — the
# finding stays OPEN and the card offers only "Entfernen" (cl. 6).
ACTIONS: tuple[str, ...] = (
    "added", "taken_out", "edited", "kept", "supported", "moved", "as_goal", "translated", "no_change",
    # ADR-099 cl. 7 (INTERFACE B-2): the letter's page-length card — `shortened`
    # (corrector, undoable) / `kept` under the key `page:page-overflow`.
    "shortened",
)
#: Actions that never LABEL a finding as decided: `no_change` is a state of an
#: open finding, not an outcome (a finding gone for another reason is not
#: "decided" by it).
NON_DECIDING: frozenset[str] = frozenset({"no_change"})
#: ADR-099 cl. 6 (UAT-2, WP-C): "Stimmt" without a vault change no longer closes
#: a row. Bug #797's D2-5 label closure (`supported` closing a finding the live
#: report still lists) is retired: every count derives from the live report.
CLOSES_LISTED: frozenset[str] = frozenset()
# frontend lib/truthfulness-display.ts FLAG_VERDICTS
FLAG_VERDICTS: frozenset[str] = frozenset({"inflated", "misattributed", "unbacked"})


def norm_quote(s: str | None) -> str:
    """ADR-077 / ADR-070 clause 1 fold (``scope_requirements._norm_quote``)."""
    return _norm_quote(s or "")


def finding_key(producer: str, text: str) -> str:
    if producer not in PRODUCERS:
        raise ValueError(f"unknown producer {producer!r}")
    return f"{producer}:{norm_quote(text)}"


def split_key(key: str) -> tuple[str, str]:
    """``"ats:foo"`` → ``("ats", "foo")``. Raises ValueError on a malformed key.

    The text half is re-folded, so a key sent un-normalised still resolves."""
    if not isinstance(key, str) or ":" not in key:
        raise ValueError(f"malformed finding_key {key!r}")
    producer, _, text = key.partition(":")
    if producer not in PRODUCERS or not norm_quote(text):
        raise ValueError(f"malformed finding_key {key!r}")
    return producer, norm_quote(text)


@dataclass
class GroupOneFinding:
    """One rendered group-1 row."""

    key: str
    producer: str
    norm: str
    label: str
    #: ATS term: the matched forms from the report (ADR-090 cl. 2); ``None`` when
    #: the report predates the field. Oracle-only row: ``None``.
    matches: list[dict[str, Any]] | None = None
    #: The Oracle claim folded into this row (or the row's own claim).
    claim_text: str | None = None
    claim_location: str | None = None
    #: RULING E-1 / NOTE A-3: the figures the folded/own Oracle claim's verdict
    #: names (``ClaimVerdict.figures``) — empty when the verdict names none.
    claim_figures: list[str] = field(default_factory=list)
    #: #856: the folded/own Oracle claim's ``detail_key`` (``figureOnOtherWork`` …).
    claim_detail_key: str | None = None
    #: Build-2 delivery F2 (SF-REVIEW.18): the candidate's recorded denials that
    #: cover this ATS term (``keywords.present_unsupported_denials``) — the
    #: add-evidence door refuses such a finding. Empty for Oracle-only rows.
    denials: list[str] = field(default_factory=list)
    #: #803 (T-2 = B; reopened build 7): the ATS term sits only where the letter
    #: speaks about the employer (``keywords.present_unsupported_employer_sentence``)
    #: and no Oracle claim folds into the row — listed (take-out, edit), never
    #: counted, and the add-evidence / supported doors refuse it. The review
    #: surface's ``employerSentence`` (review-groups.ts) reads the same two facts.
    employer_sentence: bool = False

    def wording(self) -> list[str]:
        """The document wording this finding stands on — what *take it out*
        removes and *show me where* searches: the matched forms of an ATS term
        (the term itself for a legacy report without matches), plus the folded
        claim's text; an Oracle-only row's claim text."""
        out: list[str] = []
        if self.producer == "ats":
            if self.matches:
                out.extend(m.get("form", "") for m in self.matches if m.get("form"))
            else:
                out.append(self.label)
        if self.claim_text:
            out.append(self.claim_text)
        seen: set[str] = set()
        uniq: list[str] = []
        for w in out:
            n = norm_quote(w)
            if n and n not in seen:
                seen.add(n)
                uniq.append(w)
        return uniq


def _keywords(ats_report: dict | None) -> dict:
    return (ats_report or {}).get("keywords") or {}


def _flagged_claims(truth_report: dict | None, claimable_concepts: list[str]) -> list[dict]:
    claimable = {str(c).strip().lower() for c in claimable_concepts or []}
    out = []
    for c in (truth_report or {}).get("claims") or []:
        verdict = ((c or {}).get("verdict") or {}).get("verdict")
        claim = (c or {}).get("claim") or {}
        if verdict not in FLAG_VERDICTS:
            continue
        # #249 / ADR-052 §3 "related": a claimable ledger concept softens a WORD
        # comparison's miss on a skill chip. ADR-103 (GB-27, SG-13): the statement
        # check read the whole profile and the person's limits, and decides; its
        # "not backed" is a point whatever the ledger calls claimable.
        related = (
            verdict == "unbacked"
            and claim.get("kind") == "skill"
            and str(claim.get("text") or "").strip().lower() in claimable
            and ((c or {}).get("verdict") or {}).get("checker") != "statement_check"
        )
        if not related:
            out.append(c)
    return out


#: #856 (ADR-101 figure placement): the verdicts whose figures are true but stand on
#: the wrong work — taking out the figure alone would leave the moved result.
FIGURE_PLACEMENT_KEYS: frozenset[str] = frozenset(
    {"figureOnOtherWork", "figureOnUnquantifiedWork", "figureOnOtherResult"})


def _verdict_detail_key(claim_result: dict) -> str | None:
    k = ((claim_result or {}).get("verdict") or {}).get("detail_key")
    return k if isinstance(k, str) and k else None


def _verdict_figures(claim_result: dict) -> list[str]:
    figs = ((claim_result or {}).get("verdict") or {}).get("figures") or []
    return [f for f in figs if isinstance(f, str) and f.strip()]


def call_decided(truth_report: dict | None) -> bool:
    """ADR-103: did the statement call judge this report's statements (a report
    written since wave 2, by a caller with a provider)? Read from the verdicts."""
    for c in (truth_report or {}).get("claims") or []:
        v = (c or {}).get("verdict") or {}
        if v.get("checker") == "statement_check" or "statement_check" in (v.get("detail_params") or {}):
            return True
    return False


def group_one_findings(ats_report: dict | None, truth_report: dict | None) -> list[GroupOneFinding]:
    """Group 1 exactly as the review surface renders it (see module docstring)."""
    kw = _keywords(ats_report)
    terms: list[str] = list(kw.get("present_unsupported") or [])
    if call_decided(truth_report):
        # ADR-103 cl. 5e (SG-13): the posting-term list is a fact the statement call
        # read; the call's verdict on the sentence is the point, never the bare term.
        terms = []
    matches_map = kw.get("present_unsupported_matches")
    denials_map = kw.get("present_unsupported_denials")
    if not isinstance(denials_map, dict):
        denials_map = {}
    employer_sentence = {
        k for k in (kw.get("present_unsupported_employer_sentence") or []) if isinstance(k, str)
    }
    claims = _flagged_claims(truth_report, list(kw.get("claimable_concepts") or []))
    claims_by_norm: dict[str, int] = {}
    for i, c in enumerate(claims):
        n = norm_quote(((c.get("claim") or {}).get("text")))
        claims_by_norm.setdefault(n, i)
    consumed: set[int] = set()
    rows: list[GroupOneFinding] = []
    seen_norms: set[str] = set()
    for term in terms:
        n = norm_quote(term)
        if not n or n in seen_norms:
            continue
        seen_norms.add(n)
        ci = claims_by_norm.get(n)
        claim = None
        figs: list[str] = []
        dkey: str | None = None
        if ci is not None and ci not in consumed:
            consumed.add(ci)
            claim = claims[ci].get("claim") or {}
            figs = _verdict_figures(claims[ci])
            dkey = _verdict_detail_key(claims[ci])
        ms = matches_map.get(term) if isinstance(matches_map, dict) else None
        rows.append(GroupOneFinding(
            key=f"ats:{n}", producer="ats", norm=n, label=term,
            matches=[dict(m) for m in ms] if isinstance(ms, list) else None,
            claim_text=(claim or {}).get("text"), claim_location=(claim or {}).get("location"),
            claim_figures=figs,
            claim_detail_key=dkey,
            denials=[d for d in (denials_map.get(term) or []) if isinstance(d, str) and d],
            employer_sentence=term in employer_sentence and claim is None,
        ))
    for i, c in enumerate(claims):
        if i in consumed:
            continue
        claim = c.get("claim") or {}
        n = norm_quote(claim.get("text"))
        if not n or n in seen_norms:
            continue
        seen_norms.add(n)
        rows.append(GroupOneFinding(
            key=f"oracle:{n}", producer="oracle", norm=n, label=str(claim.get("text") or ""),
            claim_text=claim.get("text"), claim_location=claim.get("location"),
            claim_figures=_verdict_figures(c),
            claim_detail_key=_verdict_detail_key(c),
        ))
    return rows


def find_listed(findings: list[GroupOneFinding], key: str) -> GroupOneFinding | None:
    """The listed finding for ``key`` — matched on the normalised text, either
    producer (a merged row is accepted under ``ats:`` or ``oracle:``)."""
    producer, n = split_key(key)
    if producer not in GROUP_ONE_PRODUCERS:
        return None  # #702: a `critic:` key never names a group-1 row
    for f in findings:
        if f.norm == n:
            return f
    return None


# ── the stored state ─────────────────────────────────────────────────────────


def load_state(raw: Any) -> dict:
    """A normalised COPY of the stored value (NULL/garbage → empty state)."""
    state = {"walked_at": None, "decisions": []}
    if isinstance(raw, dict):
        state["walked_at"] = raw.get("walked_at")
        # ADR-099 cl. 5 (WP-C): "Doch, stimmt – wo?" answers on the removal
        # line, keyed by the removal's fold — {fold: {"status", "at"}}.
        answers = raw.get("removal_answers")
        if isinstance(answers, dict) and answers:
            state["removal_answers"] = {
                str(k): dict(v) for k, v in answers.items() if isinstance(v, dict)
            }
        for d in raw.get("decisions") or []:
            if isinstance(d, dict) and d.get("action") in ACTIONS and d.get("finding_key"):
                state["decisions"].append(copy.deepcopy(d))
    return state


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _same_finding(a: tuple[str, str], b: tuple[str, str]) -> bool:
    """Two keys name one finding when their folds are equal AND they belong to the
    same surface: a group-1 row may be recorded under either of its producers
    (ADR-081 cl. 2's merge), a cross-document item (#702) only under `critic`,
    a send check (ADR-099) only under `send`."""
    if a[1] != b[1]:
        return False
    if a[0] in GROUP_ONE_PRODUCERS and b[0] in GROUP_ONE_PRODUCERS:
        return True
    return a[0] == b[0]


def get_decision(state: dict, key: str) -> dict | None:
    k = split_key(key)
    for d in state.get("decisions") or []:
        try:
            if _same_finding(split_key(d["finding_key"]), k):
                return d
        except ValueError:
            continue
    return None


def without_decision(state: dict, key: str) -> dict:
    k = split_key(key)
    out = load_state(state)
    kept = []
    for d in out["decisions"]:
        try:
            same = _same_finding(split_key(d["finding_key"]), k)
        except ValueError:
            same = False
        if not same:
            kept.append(d)
    out["decisions"] = kept
    return out


def with_decision(
    state: dict,
    key: str,
    label: str,
    action: str,
    undo_sections: list[dict] | None = None,
    at: str | None = None,
    receipt: list[dict] | None = None,
    found: bool | None = None,
    basis: str | None = None,
    with_basis: bool = False,
) -> dict:
    """Record ``action`` on ``key``, REPLACING any earlier decision on the same
    finding (its ``undo.before`` is superseded by the new action's, cl. 6).
    ``receipt`` (``supported`` only): the profile lines that hold the wording.
    ``found`` (``no_change`` only, U-13): the reconciler found the answer's fact
    already in the profile — the card then says the profile names it in other
    words, never "nicht gefunden"."""
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}")
    split_key(key)
    out = without_decision(state, key)
    entry = {
        "finding_key": key,
        "label": label,
        "action": action,
        "at": at or _now(),
        "undo": (
            {"sections": [{"section_id": s["section_id"], "before": s["before"]} for s in undo_sections]}
            if undo_sections else None
        ),
    }
    if receipt:
        entry["receipt"] = [{"path": r.get("path"), "text": r.get("text")} for r in receipt]
    if found is not None:
        entry["found"] = bool(found)
    if with_basis:
        # R-2b: "Passt so" on ``send:terminal-review`` — the hash of the delta the
        # user read (None for a legacy check without one). Counts only while it
        # equals the check's CURRENT ``unreviewed_changes_hash``. Rows without the
        # field (every older decision) stay readable.
        entry["basis"] = basis
    out["decisions"].append(entry)
    return out


def with_removal_answer(
    state: dict, removal_fold: str, status: str, at: str | None = None, *, backed: bool | None = None
) -> dict:
    """ADR-099 cl. 5 (WP-C): record the testimony outcome of a "Doch, stimmt –
    wo?" answer on one item of the removal line (keyed by the removal's fold).
    ``backed`` (D-9): the removal's PRODUCER, re-asked after the answer — does
    the profile now back the claim? ``None`` = not re-asked (not a skill)."""
    out = load_state(state)
    answers = dict(out.get("removal_answers") or {})
    answers[removal_fold] = {"status": status, "at": at or _now()}
    if backed is not None:
        answers[removal_fold]["backed"] = backed
    out["removal_answers"] = answers
    return out


def with_walked(state: dict, at: str | None = None) -> dict:
    out = load_state(state)
    out["walked_at"] = at or _now()
    return out


# ── the live derivation (SF-REVIEW.9) ────────────────────────────────────────


def derive_review(state: Any, ats_report: dict | None, truth_report: dict | None) -> dict:
    """What the surface shows, derived from the LIVE report.

    ``open`` = every group-1 finding the report lists (a decision on it is
    ignored). ADR-099 cl. 6 retired the D2-5 label closure: ``supported`` no
    longer closes a finding the live report still lists (``CLOSES_LISTED`` is
    empty; the branch below stays for a future, registry-declared residual).
    A ``no_change`` marker never labels anything decided.
    ``decided`` = the decisions whose finding the report no longer lists, plus
    those. ``unknown_producers`` names a producer whose report is missing
    (ADR-081 cl. 9): no figure reads as complete while it is non-empty.
    """
    st = load_state(state)
    findings = group_one_findings(ats_report, truth_report)
    listed_norms = {f.norm for f in findings}
    closed_norms: set[str] = set()
    decided = []
    for d in st["decisions"]:
        try:
            producer, n = split_key(d["finding_key"])
        except ValueError:
            continue
        if producer not in GROUP_ONE_PRODUCERS:
            continue  # #702: a cross-document decision is not a group-1 row
        if d.get("action") in NON_DECIDING:
            continue  # ADR-099: a state of an open finding, never a decided label
        if n not in listed_norms:
            decided.append({k: d.get(k) for k in ("finding_key", "label", "action", "at")})
        elif d.get("action") in CLOSES_LISTED:
            closed_norms.add(n)
            row = {k: d.get(k) for k in ("finding_key", "label", "action", "at")}
            row["still_listed"] = True
            decided.append(row)
    findings = [f for f in findings if f.norm not in closed_norms]
    unknown = [p for p, r in (("ats", ats_report), ("oracle", truth_report)) if r is None]
    return {
        "open": [{"finding_key": f.key, "label": f.label} for f in findings],
        "decided": decided,
        "open_count": len(findings),
        "decided_count": len(decided),
        "total": len(findings) + len(decided),
        "unknown_producers": unknown,
    }


# ── write serialisation ──────────────────────────────────────────────────────

# Weak values: a lock lives exactly as long as some coroutine holds or awaits it.
_LOCKS: "weakref.WeakValueDictionary[tuple[str, uuid.UUID], asyncio.Lock]" = (
    weakref.WeakValueDictionary()
)


def document_lock(kind: str, document_id: uuid.UUID) -> asyncio.Lock:
    """One asyncio lock per generated document, shared by the review actions and
    the background post-edit re-audit (``_update_ats_report_by_id`` /
    ``_update_ats_report_letter_by_id``), so a background re-audit of an earlier
    section save can never interleave with a review action's save → re-audit →
    decision write and persist a report computed from older content after it.

    Process-local: correct for the single-worker uvicorn the Community Edition
    ships; a multi-worker deployment needs a database-level lock instead (named
    on the backend collector)."""
    k = (kind, uuid.UUID(str(document_id)))
    lock = _LOCKS.get(k)
    if lock is None:
        lock = asyncio.Lock()
        _LOCKS[k] = lock
    return lock
