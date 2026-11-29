# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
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

"""#856 (ADR-101 amended 2026-11-27; RULINGS M-5b, M-5d, M-5e) — "no figure"
said in free text.

The reconciler lists, in its top-level ``no_figure`` slot (prompt rule 14),
each piece of work the answer says has no figure, quoted word for word, with
the person's sentence. Nothing is written from it: after the code check below
(every quoted work and the sentence are verbatim in the answer; the target is
an entry this turn writes or the profile holds) the person is asked once —
one work: „Für „{work}" hast du keine Kennzahl – so festhalten?" [Ja,
festhalten | Nein]; several: „Für welche dieser Tätigkeiten …?" [each work |
Für alle genannten | Für keine davon]. Only their yes writes a record
(:class:`~applire.services.profile.reconcile.ops.RecordNoFigure`, executed by
``apply._apply_resolve_confirmation``); any answer is remembered
(``metadata.no_figure_answered``), so the same answer is never asked again.

Also here: :func:`is_missing_figure_item`, the closed reading of a
``no_example`` item that names the missing figure instead of an item (Lead I's
note on #853: "Kennzahl als Ergebnis"); such an item never gets the
no-example follow-up.
"""
from __future__ import annotations

import contextvars
import hashlib
import logging
import re
import unicodedata
from typing import Any

from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

KIND = "no_figure"
#: Set for the length of a turn the person sent with the switch on: the switch
#: is their yes, so the same answer's free-text slot asks nothing more.
SWITCH_TURN: contextvars.ContextVar[bool] = contextvars.ContextVar("no_figure_switch_turn", default=False)
YES, NO, ALL, NONE = "yes", "no", "all", "none"
#: The ruled cut for a work quoted in the question (M-5e: "about 80 characters").
WORK_CUT = 80
#: The doors whose new information is the person's own answer.
_DOOR = {"interview": "interview", "agent_interview": "agent", "testimony": "agent"}


def fold(text: Any) -> str:
    text = unicodedata.normalize("NFKC", str(text or ""))
    for a, b in (("„", '"'), ("“", '"'), ("”", '"'), ("‚", "'"), ("‘", "'"), ("’", "'")):
        text = text.replace(a, b)
    return " ".join(text.casefold().split())


def _bare(text: Any) -> str:
    return fold(text).strip(" .;:,!?\"'()")


def answer_key(works: list[str], statement: str) -> str:
    """The identity of one free-text no-figure question (M-5e: never asked twice)."""
    raw = "|".join([_bare(statement), *sorted(_bare(w) for w in works)])
    return "nf:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def carries_figure(text: Any) -> bool:
    """MD-GB11 (2) — a line that itself states a figure (the Oracle's figure
    extractor; a year is not a result figure) is never a "no figure" work. A fact."""
    from applire.services.oracle.matchers.figures import extract_figures

    return any(f.kind != "year" for f in extract_figures(str(text or "")))


def names_concept(line: Any, concept: Any) -> bool:
    """A concept named as a whole word of the line, never as a substring of
    another word ("MES" is not in "Messung"). A fact."""
    c = fold(concept).strip()
    if not c:
        return False
    return re.search(r"(?<!\w)" + re.escape(c) + r"(?!\w)", fold(line)) is not None


#: At most this many held lines per entry are offered in one switch question.
SWITCH_CANDIDATES_MAX = 5


#: A held line the answer restates (MD-GB11 fallback across languages): the
#: answer holds at least this share of the line's words AND at least this many
#: of them (words of four or more letters, folded, matched at a word start as
#: ``work_still_held`` reads them). Measured on the stored turns of the delivery
#: re-probe (89 answers, 12 sessions): 0–3 lines per answer qualify; the
#: delivered restatement holds 0.82 / 9 and 0.78 / 7 of its two lines.
RESTATE_SHARE = 0.7
RESTATE_WORDS = 5


def restates(answer: Any, line: Any) -> bool:
    """Whether *answer* restates *line* (a fact: shared words, above)."""
    words = list(dict.fromkeys(_WORK_WORD.findall(fold(line))))
    said = fold(answer)
    if not words or not said:
        return False
    hit = sum(1 for w in words if re.search(r"(?<!\w)" + re.escape(w), said))
    return hit >= RESTATE_WORDS and hit >= RESTATE_SHARE * len(words)


def switch_candidates(profile_json: Any, concepts: list[Any], answer: str = "") -> dict[str, list[str]]:
    """MD-GB11 (1) — the held lines a switched answer that wrote none may be
    about: lines of a work or project entry that carry no figure and either
    name one of the gap's concepts as a whole word or are restated by the
    answer itself (``restates``: a German line under an English gap concept),
    per entry. They are only OFFERED (the ``no_figure`` confirmation); the
    person's choice writes. The gap cluster names no position, so every entry
    is searched."""
    pj = profile_json if isinstance(profile_json, dict) else {}
    out: dict[str, list[str]] = {}
    for section in ("work_experience", "projects"):
        for entry in pj.get(section) or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                continue
            for line in [*(entry.get("responsibilities") or []), *(entry.get("achievements") or [])]:
                if not isinstance(line, str) or not line.strip() or carries_figure(line):
                    continue
                if any(names_concept(line, c) for c in concepts) or restates(answer, line):
                    lines = out.setdefault(str(entry["id"]), [])
                    if line not in lines and len(lines) < SWITCH_CANDIDATES_MAX:
                        lines.append(line)
    return out


_WORK_WORD = re.compile(r"[^\W\d_]{4,}")


def work_still_held(record: Any, profile_json: Any) -> bool:
    """F-5 — whether a record's work is still in its entry: the entry exists
    and, for every work, one line of the entry holds each of the work's words
    of four or more letters (a quote "das MES an die Laborsysteme gekoppelt"
    still finds "MES an die Laborsysteme gekoppelt"; a reworded or removed line
    does not). A fact."""
    rec = record if isinstance(record, dict) else {}
    pj = profile_json if isinstance(profile_json, dict) else {}
    entry = next(
        (e for section in ("work_experience", "projects") for e in pj.get(section) or []
         if isinstance(e, dict) and str(e.get("id")) == str(rec.get("entry_id"))),
        None,
    )
    if entry is None:
        return False
    lines = [fold(x) for x in [*(entry.get("responsibilities") or []), *(entry.get("achievements") or [])]
             if isinstance(x, str)]
    for work in rec.get("works") or []:
        words = _WORK_WORD.findall(fold(work))
        if words and not any(all(re.search(r"(?<!\w)" + re.escape(w), line) for w in words) for line in lines):
            return False
    return True


def parse_items(raw: Any) -> list[dict[str, Any]]:
    """The model's ``no_figure`` slot, defensively typed."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        works = [w.strip() for w in item.get("works") or [] if isinstance(w, str) and w.strip()]
        words = item.get("words")
        if not works or not isinstance(words, str) or not words.strip():
            continue
        target = item.get("target")
        out.append({
            "target": target.strip() if isinstance(target, str) and target.strip() else None,
            "works": list(dict.fromkeys(works)),
            "words": words.strip(),
        })
    return out


def _entry_hint(target: str | None, ops: list[Any], profile: Any) -> tuple[str | None, dict[str, str] | None]:
    """``(entry_id, hint)`` for the work the record belongs to: an existing
    work / project id, or — for a local ref of an entity this batch creates —
    the employer and role that identify it once applied. ``(None, None)`` = the
    target is neither (the check fails)."""
    if not target:
        return None, None
    for section in ("work_experience", "projects"):
        for e in getattr(profile, section, None) or []:
            if getattr(e, "id", None) == target:
                return target, None
    for op in ops:
        if getattr(op, "ref", None) == target and getattr(op, "op", "") in ("upsert_work", "upsert_project"):
            if getattr(op, "target", None):
                return str(op.target), None
            return None, {
                "section": "work_experience" if op.op == "upsert_work" else "projects",
                "company": str(getattr(op, "company", "") or getattr(op, "name", "") or ""),
                "role": str(getattr(op, "role", "") or ""),
            }
    return None, None


def check_items(
    items: list[dict[str, Any]],
    *,
    new_info: Any,
    source: str,
    profile: Any,
    ops: list[Any],
    answered: set[str],
) -> list[dict[str, Any]]:
    """The code check (RULING M-5d): every quoted work and the sentence occur
    verbatim (case- and space-folded) in the person's answer, and the target
    is an entry this turn writes or the profile holds. An item that fails is
    dropped (logged); one the person already answered is not asked again.
    Returns the confirmation contexts."""
    from applire.services.profile.reconcile.denial_grounding import statement_answer

    answer = statement_answer(new_info, source)
    if not answer or not items or source not in _DOOR:
        return []
    said = fold(answer)
    contexts: list[dict[str, Any]] = []
    for item in items:
        words_ok = _bare(item["words"]) and _bare(item["words"]) in said
        works_ok = all(_bare(w) and _bare(w) in said for w in item["works"])
        # MD-GB11 (2): a work that itself states a figure is never asked about.
        item = {**item, "works": [w for w in item["works"] if not carries_figure(w)]}
        works_ok = works_ok and bool(item["works"])
        entry_id, hint = _entry_hint(item["target"], ops, profile)
        if not (words_ok and works_ok and (entry_id or hint)):
            logger.info(
                "reconcile no_figure: an item failed the code check (words=%s works=%s "
                "target=%s) — not asked (RULING M-5d)", bool(words_ok), bool(works_ok),
                bool(entry_id or hint),
            )
            clog.debug("reconcile no_figure: dropped %r", item)
            continue
        key = answer_key(item["works"], item["words"])
        if key in answered:
            continue
        answered.add(key)
        question = new_info.get("question") if isinstance(new_info, dict) else None
        contexts.append({
            "kind": KIND,
            "answer_key": key,
            "works": item["works"],
            "statement": item["words"],
            "entry_id": entry_id,
            "entry_hint": hint,
            "question": question if isinstance(question, str) and question.strip() else None,
            "door": _DOOR[source],
            "session_id": new_info.get("session_id") if isinstance(new_info, dict) else None,
        })
    return contexts


def cut(work: str) -> str:
    from applire.services.profile.label_text import truncate_at_word

    return truncate_at_word(work, WORK_CUT)


def work_key(i: int) -> str:
    return f"work:{i}"


def option_keys_for(works: list[str]) -> list[str]:
    return [YES, NO] if len(works) == 1 else [*(work_key(i) for i in range(len(works))), ALL, NONE]


def plan_resolution(context: dict[str, Any], option_key: str | None) -> list[str]:
    """The works the person's answer records: ``yes`` → the one work; a work's
    key → that work; ``all`` → every work; anything else (``no``, ``none``, an
    unmatched answer) → nothing. Pure."""
    works = [w for w in context.get("works") or [] if isinstance(w, str) and w.strip()]
    if not works or option_key is None:
        return []
    if option_key == YES and len(works) == 1:
        return works
    if option_key == ALL and len(works) > 1:
        return works
    m = re.fullmatch(r"work:(\d+)", option_key)
    if m and len(works) > 1 and int(m.group(1)) < len(works):
        return [works[int(m.group(1))]]
    return []


#: Lead I's note on #853 (rule 9's ``no_example``): the model sometimes lists
#: the missing evidence itself ("Kennzahl als Ergebnis", "messbares Ergebnis")
#: as the item. Such an item names a missing FIGURE, not an item one can ask
#: "have you worked with it?" about. Closed and whole-item: every word of the
#: item is a figure word or a filler, and one is a figure word — so a real item
#: that contains one ("Kennzahlensysteme", "KPI-Reporting") is still an item.
_FIGURE_CORE = frozenset({
    "kennzahl", "kennzahlen", "zahl", "zahlen", "messbar", "messbare", "messbares", "messbarer",
    "messwert", "messwerte", "figure", "figures", "number", "numbers", "metric", "metrics",
    "kpi", "kpis", "measured", "measurable",
})
_FIGURE_FILLER = frozenset({
    "als", "zum", "zur", "dazu", "ein", "eine", "einen", "einer", "konkrete", "konkreter",
    "konkretes", "eigene", "eigenen", "genaue", "genauen", "ergebnis", "ergebnisse", "wert",
    "a", "an", "the", "as", "of", "for", "result", "results", "outcome", "outcomes", "own",
    "specific", "exact", "concrete",
})


def is_missing_figure_item(item: Any) -> bool:
    words = re.findall(r"\w+", fold(item))
    return bool(words) and all(w in _FIGURE_CORE or w in _FIGURE_FILLER for w in words) and any(
        w in _FIGURE_CORE for w in words
    )
