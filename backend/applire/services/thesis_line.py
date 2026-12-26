# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A printed thesis line quotes the recorded title (ADR-111; rulings D-1, D-1b).

The writer renders a degree's lines in the document's language and may translate the
thesis title on the way; that title is a name nobody gave. The step here puts the
recorded title back, and only where the line can say nothing else. In doubt the line
stays: a translated title is a smaller harm than a fact replaced by a false one.
Everything is a closed pattern over the line and the entry (ADR-062 cl. 1).
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from applire.services.profile.language_names import LANGUAGE_NAME_DE_EN

_LEVEL_WORD = (
    r"(?:master['’]?s?|bachelor['’]?s?|diploma|doctoral|ph\.?\s?d\.?|final[- ]year|final|undergraduate|postgraduate"
    r"|m\.?\s?sc\.?|b\.?\s?sc\.?|m\.?a\.?|b\.?a\.?)"
)
_NOUN = r"(?:thesis|dissertation|(?:master|bachelor|diplom|abschluss|doktor|magister|examens)-?arbeit)"
_LABEL = rf"(?:(?:{_LEVEL_WORD}[\s-]*)?{_NOUN}(?:\s+(?:title|topic))?)"
#: Label, then a colon, a spaced dash or an opening quotation mark, then the text.
_SEPARATED = r"\s*(?:\s*:\s*|\s+[-–—]\s+|\s+(?=[\"'“„«‚‘]))(?P<text>\S.*)$"
_TITLE_LINE = re.compile(rf"\s*(?P<label>{_LABEL}){_SEPARATED}", re.I | re.S)
#: "Promotion" is a thesis word in a German document about a doctorate only.
_PROMOTION_LINE = re.compile(r"\s*(?P<label>Promotion)\s*:\s*(?P<text>\S.*)$", re.I | re.S)
#: Any word a bullet uses for a thesis or a paper a translator may call one.
_MENTION = re.compile(
    rf"(?:{_LEVEL_WORD}[\s-]*)?\w*(?:thesis|theses|dissertation)\b"
    r"|\b(?:master|bachelor|diplom|abschluss|doktor|magister|examens|studien|projekt|semester|seminar|haus)-?arbeit\w*"
    r"|\babschlussprojekt\w*|\bfinal project|\bcapstone|\bpromotion\b|\bpromovier\w*",
    re.I,
)
#: A Diplom or Magister thesis is often called a master's thesis in English: one level.
_LEVELS = {
    "bachelor": re.compile(r"bachelor|undergraduate|\bb\.?\s?(?:sc|a|eng|ed)\b", re.I),
    "master": re.compile(r"master|magister|diplom|\bm\.?\s?(?:sc|a|eng|ed|phil|ba)\b|\bll\.?\s?m\b", re.I),
    "doctorate": re.compile(r"\bph\.?\s?d\b|doctor|doktor|\bdr\b|\bpromotion\b|\bpromovier", re.I),
}
_LANGUAGES = {w for pair in LANGUAGE_NAME_DE_EN.items() for w in pair}


def _levels(text: Any) -> set[str]:
    return {name for name, rx in _LEVELS.items() if rx.search(str(text or ""))}


def _fold(text: str) -> str:
    return " ".join(text.split()).casefold()


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def _says_more(text: str, title: str, bullets: list[str], others: bool) -> bool:
    """The text after the label carries something besides a title: a figure, a bracket, a
    language, a word of a bullet, a clause more than the title has, words after a quote."""
    new = _words(text) - _words(title)
    if new & _LANGUAGES or re.search(r"\d", " ".join(new)):
        return True
    if any(c in text and c not in title for c in "(;["):
        return True
    if re.match(r"[\"'“„«‚‘].*[\"'”“»’‘]\s*[\s,.–—-]*\w", text) and not re.match(r"[\"'“„«‚‘]", title):
        return True
    if any(len(w) > 3 and w in _words(b) for w in new for b in bullets):
        return True
    clause = re.compile(r"[,.:–—]\s|\s-\s")
    return others and len(clause.findall(text)) > len(clause.findall(title))


def quote_thesis_title(lines: list[str], entry: Mapping[str, Any], language: str | None = None) -> list[str]:
    """``lines`` with the translated thesis title set back to ``entry``'s own."""
    title = str(entry.get("thesis_title") or "").strip()
    if not title:
        return lines
    bullets = [str(b).strip() for b in entry.get("bullets") or [] if str(b or "").strip()]
    others = bool(bullets or entry.get("relevant_coursework"))
    degree = _levels(entry.get("degree"))
    mentions = [m[0] for b in bullets for m in _MENTION.finditer(b)]

    def title_line(line: str) -> re.Match[str] | None:
        german_doctorate = (language or "").lower().startswith("de") and "doctorate" in degree
        return _TITLE_LINE.match(line) or (_PROMOTION_LINE.match(line) if german_doctorate else None)

    def quoted(line: str) -> str:
        found = title_line(line)
        if not found or title in line:
            return line
        named = _levels(found["label"])
        if named and degree and not named & degree:
            return line  # the thesis of another degree
        if mentions and not (named & degree and all((lv := _levels(m)) and not lv & named for m in mentions)):
            return line  # it may come from that bullet
        if _says_more(found["text"], title, bullets, others):
            return line
        return f"{found['label'].strip()}: {title}"

    printed = [quoted(line) for line in lines]

    def bare(line: str) -> bool:
        found = title_line(line)
        return bool(found) and _fold(found["text"].strip("\"'“”„«»‚‘’ .")) == _fold(title.strip("\"'“”„«»‚‘’ ."))

    # The title stands once: a line that is nothing but the title goes when another
    # line holds it too.
    out: list[str] = []
    for n, line in enumerate(printed):
        rest = [*out, *(x for x in printed[n + 1:] if not bare(x))]
        if line in out or (bare(line) and any(_fold(title) in _fold(x) for x in rest)):
            continue
        out.append(line)
    return out
