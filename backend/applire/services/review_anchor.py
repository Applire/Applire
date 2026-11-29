# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The final review's anchors (Sorbet GB-16; ADR-102 cl. 3 applied to the final review).

For every blocking issue of the verdict that ends a final review, a separate anchor call
(``prompts/review_anchor``) names the words of the delivered document the issue is about
(``anchor``), or, for an issue saying the document lacks a term, that term (``missing``).
This module reads that answer and computes the one fact about an anchor that code can
compute: is it in the document?

* An ``anchor`` is found when its words are in the document (the product's presence
  reading, :func:`ats_audit.surface_present`, on the same normalisation; punctuation
  and an elided middle ("…") are tolerated).
* A ``missing`` term verifies when NO form of it is in the document: the term itself
  and every form of the keyword-ledger row it names.

A failing anchor goes back to the reviewer once (``services/reviewer``); a point whose
anchor fails again is shown without holding (``point_rules.is_advice``). Never a
judgement: whether the issue is RIGHT about the words it names is the reviewer's.

Why this is not the rejected "is the quoted phrase still there" driver
(``terminal_review_outcome``'s module note, point 3): that measure looked for a quote
the reviewer happened to write, in ANY finding, to decide the row's STATUS after a
rewrite. Only 42 of 181 findings quoted anything, and presence pointed both ways. Here
the anchor is ASKED FOR on every blocking issue, with its polarity, on the verdict the
person decides about, and it decides one point's hold, never the review's status.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Iterable, Sequence

from applire.services.ats_audit import _norm, surface_present

#: Reasons a check can give (the re-ask names them to the reviewer).
NO_ANCHOR = "no_anchor"
NOT_FOUND = "anchor_not_found"
MISSING_PRESENT = "missing_term_present"

_ELISION = re.compile(r"\s*(?:…|\.\.\.)\s*")
_QUOTES = "\"'“”„‚‘’«»‹›"
_WORD = re.compile(r"\w+", re.UNICODE)


def _tokens(text_norm: str) -> str:
    return " ".join(_WORD.findall(text_norm))


def doc_lines(text: str) -> list[frozenset[str]]:
    """The word sets of the document's lines (one field, bullet or paragraph each)."""
    return [frozenset(_WORD.findall(_norm(line))) for line in (text or "").splitlines() if line.strip()]


def anchor_in_text(anchor: str, text_norm: str, lines: Sequence[frozenset[str]] = ()) -> bool:
    """Are ``anchor``'s words in the normalised document text? Every part of an elided
    anchor must be; punctuation never decides it. With ``lines`` (:func:`doc_lines`), a
    part whose words all stand in ONE line of the document is found in any order (G-3:
    "alleinige Gesamtverantwortung als CFO" for the line's "Als CFO alleinige
    Gesamtverantwortung")."""
    parts = [p.strip(_QUOTES + " ") for p in _ELISION.split(anchor.strip().strip(_QUOTES))]
    parts = [p for p in parts if p]
    if not parts:
        return False
    doc_tokens = None
    for part in parts:
        if surface_present(part, text_norm):
            continue
        if doc_tokens is None:
            doc_tokens = f" {_tokens(text_norm)} "
        toks = _tokens(_norm(part))
        if toks and f" {toks} " in doc_tokens:
            continue
        words = frozenset(toks.split())
        if not words or not any(words <= line for line in lines):
            return False
    return True


def ledger_forms(keyword_ledger: Iterable[dict[str, Any]] | None) -> Callable[[str], list[str]]:
    """``term → every form of the ledger rows that name it`` (concept or surface form,
    compared after normalisation)."""
    rows = [r for r in (keyword_ledger or []) if isinstance(r, dict)]

    def forms_of(term: str) -> list[str]:
        t = _norm(term)
        out: list[str] = []
        for r in rows:
            names = [r.get("concept")] + list(r.get("surface_forms") or [])
            names = [n for n in names if isinstance(n, str) and n.strip()]
            if any(_norm(n) == t for n in names):
                out += names
        return out

    return forms_of


def anchor_failure(
    anchor: str | None,
    missing: bool,
    text_norm: str,
    forms_of: Callable[[str], Sequence[str]] | None = None,
    lines: Sequence[frozenset[str]] = (),
) -> str | None:
    """``None`` when the anchor verifies, else the reason (:data:`NO_ANCHOR`,
    :data:`NOT_FOUND`, :data:`MISSING_PRESENT`)."""
    a = (anchor or "").strip().strip(_QUOTES).strip()
    if not a:
        return NO_ANCHOR
    if missing:
        forms = [a] + [f for f in (forms_of(a) if forms_of else ()) if f]
        return MISSING_PRESENT if any(anchor_in_text(f, text_norm, lines) for f in forms) else None
    return None if anchor_in_text(a, text_norm, lines) else NOT_FOUND


#: GB-16, fail closed (main session, G-3 measured): the ONE reason that releases a point
#: and goes back to the reviewer — the words it names are not in the document at all.
#: A "missing" term that IS in the document stays a point: on Luna the anchor call read
#: "… is not in your profile" as "the document lacks it" (2 of 20 right holds lost), so
#: that reason cannot tell a wrong "missing" from a right truth point. No anchor holds too.
RELEASING = frozenset({NOT_FOUND})


def read_anchors(response: Any, count: int) -> list[tuple[str, bool]] | None:
    """The anchor call's answer as ``[(anchor, missing)]`` in the issues' order, or
    ``None`` when it is not one entry per issue (then nothing is checked). ``missing``
    is only JSON true or "true"."""
    rows = response.get("anchors") if isinstance(response, dict) else None
    if not isinstance(rows, list):
        return None
    by_n: dict[int, tuple[str, bool]] = {}
    for pos, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            continue
        n = row.get("n")
        n = n if isinstance(n, int) and not isinstance(n, bool) else pos
        anchor = row.get("anchor")
        missing = row.get("missing")
        by_n[n] = (
            anchor.strip() if isinstance(anchor, str) else "",
            missing is True or (isinstance(missing, str) and missing.strip().lower() == "true"),
        )
    if sorted(by_n) != list(range(1, count + 1)):
        return None
    return [by_n[n] for n in range(1, count + 1)]


def render_anchor_reask(failures: Sequence[tuple[str, str | None, str]]) -> str:
    """The block appended ONCE to the reviewer's prompt: each failing issue, its anchor
    and what code found. ``failures`` = ``(issue text, anchor, reason)``."""
    lines = [
        "CODE CHECK OF YOUR ISSUES — the delivered document was searched for the words "
        "each blocking issue of your verdict is about:",
    ]
    for text, anchor, reason in failures:
        head = text.strip().replace("\n", " ")
        head = head if len(head) <= 120 else head[:119].rstrip() + "…"
        if reason == MISSING_PRESENT:
            what = f'the term it says is missing, "{anchor}", IS in the document'
        elif reason == NO_ANCHOR:
            what = "it names no words of the document"
        else:
            what = f'the words it is about, "{anchor}", are NOT in the document'
        lines.append(f'- "{head}": {what}.')
    lines.append(
        "An issue is about text the delivered document contains. Answer with the same JSON "
        "object for the same document: keep an issue only where the document's own words "
        "carry it — or, for a term it lacks, where no form of that term is in the document — "
        "and name those words in the issue."
    )
    return "\n".join(lines)
