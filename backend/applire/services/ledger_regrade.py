# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Old grades without proof (ADR-089 cl. 5 amended 2026-12-26, issue 859, ruling R2-8).

A new comparison keeps a higher old grade outside the topics worked on, so that one model
verdict cannot take away what the person has shown. Until 2026-12-26 it also kept grades
that a word match had set: at a document, at the start of the follow-up questions, or in an
interview turn whose answer contained the requirement's name.

Which rows are concerned is a fact read from the row (:func:`source_of`): no verified quote,
and its evidence is an entry of the profile or word for word an interview answer. Whether
such a row is wrong is NOT a fact: right and wrong ones carry the same fields. So a concerned
row that the fresh comparison grades lower is checked once with the new-evidence call on its
own evidence, an answer together with its question. It is lowered only when both judgements
agree. A failed call keeps the old grade and is tried again at the next check.

Everything else keeps its protection: rows with a quote, an agent's statement, the wording of
comparisons from before 2026-11-04.
"""
from __future__ import annotations

import logging
from typing import Any

from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

STAGE = "ledger_regrade"

#: Set on a row that passed the check: never checked again.
CHECKED_KEY = "evidence_checked"
#: The grade a lowered row had; the gap view names these rows until the next comparison.
REGRADED_KEY = "regraded_from"

KEEP, PARTLY, DROP = "keep", "partly", "drop"
_VERDICT = {"done": KEEP, "less": PARTLY}


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def answers_of(sessions: list[Any]) -> dict[str, str]:
    """``{answer text: the question before it}`` of the given interview states."""
    out: dict[str, str] = {}
    for state in sessions:
        question = ""
        for m in (state or {}).get("messages") or []:
            if not isinstance(m, dict):
                continue
            if m.get("role") == "assistant":
                question = _text(m.get("content"))
            elif m.get("role") == "user" and _text(m.get("content")):
                out[_text(m.get("content"))] = question
    return out


def lacks_proof(row: Any) -> bool:
    """A raised row without a verified quote and without a passed check (cheap first look)."""
    from applire.services.keyword_ledger import is_scope_entry

    return (
        isinstance(row, dict) and row.get("status") in ("direct", "partial") and bool(row.get("claimable"))
        and not isinstance(row.get("backing"), dict) and not row.get(CHECKED_KEY) and not is_scope_entry(row)
    )


def source_of(row: Any, profile_json: dict[str, Any] | None, answers: dict[str, str]) -> str | None:
    """``"stamp"`` (the word match's own ``listed_only`` key), ``"answer"``, ``"entry"``, or
    None when the row keeps its protection."""
    from applire.services.keyword_ledger import _held_item_texts, _norm
    from applire.services.ledger_new_evidence import evidence_fingerprints, _fingerprint

    if not lacks_proof(row):
        return None
    evidence = _text(row.get("evidence"))
    if not evidence:
        return None
    names = {_norm(n) for n in [row.get("concept"), *(row.get("surface_forms") or [])] if isinstance(n, str)}
    if _norm(evidence) in names and _norm(evidence) in {_norm(t) for t in _held_item_texts(profile_json)}:
        return None  # a listed item that IS the requirement
    if "listed_only" in row:
        return "stamp"
    if evidence in answers:
        return "answer"
    if _fingerprint(evidence) in set(evidence_fingerprints(profile_json) or []):
        return "entry"
    return None


def owes_a_check(ledger: list[Any] | None, profile_json: dict[str, Any] | None, answers: dict[str, str]) -> bool:
    """Does a check asked for on an unchanged profile have to run once (cl. 5 point 4)?"""
    return any(source_of(r, profile_json, answers) in ("stamp", "answer") for r in ledger or [])


async def check_old_grades(
    rows: dict[int, dict[str, Any]],
    profile_json: dict[str, Any] | None,
    answers: dict[str, str],
    provider: Any,
) -> dict[int, str]:
    """*rows*: previous rows (by index) that the merge would carry over a lower fresh grade.
    Returns ``{index: keep | partly | drop}`` for the concerned ones; an index that is not in
    the result keeps its old grade as before. Never raises."""
    from applire.prompts.new_evidence import fold
    from applire.services.ledger_new_evidence import ask

    concerned = {j: src for j, r in rows.items() if (src := source_of(r, profile_json, answers))}
    if not concerned:
        return {}
    ids: dict[str, str] = {}
    entries: list[dict[str, str]] = []
    for j, src in concerned.items():
        text = _text(rows[j].get("evidence"))
        if text in ids:
            continue
        ids[text] = f"N{len(ids) + 1}"
        entry = {"id": ids[text], "kind": "answer in an interview" if src == "answer" else "profile text"}
        if src == "answer" and answers.get(text):
            entry["question"] = answers[text]
        entries.append({**entry, "text": text})
    requirements = list(dict.fromkeys(_text(rows[j].get("concept")) for j in concerned))
    try:
        verdicts = await ask(entries, requirements, provider, stage=STAGE)
    except Exception as exc:  # noqa: BLE001 - no judgement: the old grades stay
        logger.warning("LEDGER_REGRADE failed (%s): %d old grade(s) kept, tried again at the next check",
                       type(exc).__name__, len(concerned))
        clog.debug("LEDGER_REGRADE failed: %s", exc)
        return {}
    out: dict[int, str] = {}
    for j in concerned:
        verdict = verdicts.get(fold(rows[j].get("concept")))
        if verdict is not None:
            out[j] = _VERDICT.get(verdict[0], DROP)
    logger.info("LEDGER_REGRADE checked=%d kept=%d partly=%d dropped=%d", len(concerned),
                *(list(out.values()).count(k) for k in (KEEP, PARTLY, DROP)))
    clog.debug("LEDGER_REGRADE %s", {rows[j].get("concept"): v for j, v in out.items()})
    return out


def regraded_requirements(ledger: list[Any] | None) -> list[str]:
    """The requirements that stand lower than before because their old grade had no proof."""
    rank = {"direct": 2, "partial": 1}
    return [
        r["concept"] for r in ledger or []
        if isinstance(r, dict) and r.get("concept") and r.get("status") != "denied"
        and rank.get(r.get(REGRADED_KEY), 0) > rank.get(r.get("status"), 0)
    ]
