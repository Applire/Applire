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
  and an elided middle ("…") are tolerated), or when ONE line of the document holds
  every figure of it ("Senkung … von 4,1 % auf 0,9 %" for "… von 4,1 % auf 0,9 %
  gesenkt"), or most of its content words under the product's inflection folds
  ("mentoring" for "Mentored"). Only an anchor no line holds is not found.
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
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

from applire.services.ats_audit import (
    _adjective_declensions,
    _norm,
    _suffix_pair_variants,
    _verb_stem,
    skill_tokens,
    surface_present,
)
from applire.utils.figure_notation import NUMBER_TOKEN_PATTERN, canonical_number, normalise_figure_text

#: Reasons a check can give (the re-ask names them to the reviewer).
NO_ANCHOR = "no_anchor"
NOT_FOUND = "anchor_not_found"
MISSING_PRESENT = "missing_term_present"

_ELISION = re.compile(r"\s*(?:…|\.\.\.)\s*")
_QUOTES = "\"'“”„‚‘’«»‹›"
_WORD = re.compile(r"\w+", re.UNICODE)


def _tokens(text_norm: str) -> str:
    return " ".join(_WORD.findall(text_norm))


#: The share of an anchor's content words ONE line must hold when its figures do not decide
#: it. Re-decided on every recorded anchor answer (G-3 sets, G-2 (i)/(ii), the population):
#: 0.5 finds the re-probe's wrong "sechs Topics" by one of its two words, 0.6 an anchor
#: whose words stand two in one line and one in the next; 0.75 loses no right point.
ANCHOR_WORD_SHARE = 0.75
#: A content word has at least this many letters (shorter ones are articles and joiners).
_CONTENT_MIN_LETTERS = 4


@dataclass(frozen=True)
class DocLine:
    """One line of the document (a field, bullet or paragraph) as the lookup reads it."""

    tokens: frozenset[str]   # every word token, unfolded
    figures: frozenset[str]  # every number, canonical (``figure_notation``)
    forms: frozenset[str]    # every folded form of its content words


def _figures(text: str) -> frozenset[str]:
    """The numbers of ``text`` as the product's figure reading resolves them."""
    return frozenset(canonical_number(f) for f in re.findall(NUMBER_TOKEN_PATTERN, normalise_figure_text(text or "")))


def _content_words(text: str) -> list[str]:
    """The content words of ``text``: its skill tokens (``ats_audit.skill_tokens``) without
    the narrative and German function words, alphabetic, at least four letters."""
    from applire.services.cv_v2 import _GERMAN_FUNCTION_WORDS
    from applire.services.oracle.matchers.grounding import _NARRATIVE_STOPWORDS

    return sorted(t for t in skill_tokens(text) - _NARRATIVE_STOPWORDS - _GERMAN_FUNCTION_WORDS
                  if t.isalpha() and len(t) >= _CONTENT_MIN_LETTERS)


def _word_forms(word: str) -> frozenset[str]:
    """``word`` and its forms under the product's inflection folds (``ats_audit``): the
    verb-form stem, the closed suffix pairs, the adjective declensions."""
    forms = {word, _verb_stem(word)}
    forms.update(_verb_stem(v) for v in _suffix_pair_variants(word))
    forms.update(_adjective_declensions(word))
    return frozenset(forms)


def doc_lines(text: str) -> list[DocLine]:
    """The document's lines (one field, bullet or paragraph each), as the lookup reads them."""
    out = []
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        forms: set[str] = set()
        for w in _content_words(line):
            forms |= _word_forms(w)
        out.append(DocLine(frozenset(_WORD.findall(_norm(line))), _figures(line), frozenset(forms)))
    return out


def _one_line_holds(anchor: str, lines: Sequence[DocLine]) -> bool:
    """The anchor is about ONE line of the document: that line holds every figure of the
    anchor (whatever its words), or at least :data:`ANCHOR_WORD_SHARE` of its content
    words under the folds of :func:`_word_forms`. An anchor with neither is not found here."""
    figures = _figures(anchor)
    words = [_word_forms(w) for w in _content_words(anchor)]
    if not figures and not words:
        return False
    for line in lines:
        if figures and figures <= line.figures:
            return True
        if words and sum(1 for w in words if w & line.forms) / len(words) >= ANCHOR_WORD_SHARE:
            return True
    return False


def anchor_in_text(anchor: str, text_norm: str, lines: Sequence[DocLine] = ()) -> bool:
    """Is ``anchor`` about text of the document? Every part of an elided anchor is in the
    normalised text, or its words all stand in ONE line in any order (G-3: "alleinige
    Gesamtverantwortung als CFO" for the line's "Als CFO alleinige Gesamtverantwortung");
    punctuation never decides it. Else, with ``lines`` (:func:`doc_lines`), the whole
    anchor is found when one line holds it by :func:`_one_line_holds` (G-2 (ii): "Senkung
    der Ausschussquote von 4,1 % auf 0,9 %" for the line's "… von 4,1 % auf 0,9 %
    gesenkt"). Only an anchor no line holds is not found."""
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
        if not words or not any(words <= line.tokens for line in lines):
            return _one_line_holds(anchor, lines)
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
    lines: Sequence[DocLine] = (),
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


def backed_terms(keyword_ledger: Iterable[dict[str, Any]] | None) -> Callable[[str], bool]:
    """GB-26 (ADR-048 am. 2026-11-30, decision 3(b)): ``term → is it a posting term the
    profile backs?`` — a CLAIMABLE ledger row names it (concept or surface form, compared
    after normalisation, the :func:`ledger_forms` lookup). A scope row, an aim-only row and
    a positioning-only row (an adjacent partial: the candidate does NOT hold the term) are
    not backed. A FACT (ADR-062 cl. 1): the ledger's own classification.

    The final review reads an issue the anchor call marks ``missing`` on such a term as a
    COVERAGE point — "a backed term the document does not show" is never a truth point and
    never holds (RULING GB-26, DH-1). A term with no claimable row (a gap, a denial, no
    row) is not covered by this and keeps the fail-closed rule of :data:`RELEASING`."""
    from applire.services.keyword_ledger import is_aim_only, is_positioning_only, is_scope_entry

    names: set[str] = set()
    for r in keyword_ledger or []:
        if not isinstance(r, dict) or not r.get("claimable"):
            continue
        try:
            if is_scope_entry(r) or is_aim_only(r) or is_positioning_only(r):
                continue
        except Exception:  # noqa: BLE001 — an unreadable row backs nothing (fail closed)
            continue
        for n in [r.get("concept"), *(r.get("surface_forms") or [])]:
            if isinstance(n, str) and n.strip():
                names.add(_norm(n))

    def is_backed(term: str) -> bool:
        t = _norm((term or "").strip().strip(_QUOTES).strip())
        return bool(t) and t in names

    return is_backed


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
