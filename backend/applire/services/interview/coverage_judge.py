# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recorded no closes the open requirements it rules out (787:167, ADR-089 cl. 2 amended
2026-11-07; closing only since 2026-12-26, ADR-100 cl. 9, ruling R2-5).

After a turn that recorded a denial, ONE call of the gap classifier (the gap analysis's own
``SYSTEM_PROMPT`` + ``build_user_prompt``, ADR-066), with the requirement lists and the
job-analysis block narrowed to the topic's open members and no scope bars. It binds a
requirement to a recorded denial (``denied_by``, a Judgment over the statement; the ledger
floor verified the id is a live record), so a stated no is not asked again under the
posting's other name for it. Never by string containment (G-1, #821).

It raises nothing: what an answer SHOWS is judged by ``services/ledger_new_evidence.py``. The
classifier did both until 2026-12-26; measured on 39 entries whose word is there and whose
experience is not, it raised 251 of 390 on ``gpt-6-luna@eu``. A failed call closes nothing.
"""
from __future__ import annotations

import copy
import logging
from typing import Any

from applire.services import gap_coverage
from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

#: The prompt-context site — the gap analysis's own (same prompt, same arm).
SITE = "gap_analysis:writer"

#: The ledger lists, strongest source first: a row named by several lists is
#: re-judged under the strongest (the rules differ per list).
_LISTS = (("required", "required_skills"), ("nice_to_have", "nice_to_have_skills"), ("keyword", "keywords"))


def _targets(
    ledger: list[dict[str, Any]], members: list[str], denied_records: list[dict[str, Any]]
) -> list[int]:
    """Indices of the rows to re-judge: the deciding rows of every member the
    record reads ``open``, that are not already ``direct``, not denied, and not
    a scope bar — a bar has its own floor and a quote cannot show its figure
    (adversarial pass 2026-11-04)."""
    from applire.services.keyword_ledger import is_denial_floored, is_scope_entry

    facts = gap_coverage.classify_members(members, ledger, denied_records)
    picked: list[int] = []
    for member, fact in facts.items():
        if fact != "open":
            continue
        rows = gap_coverage._rows_for(member, ledger)
        for row in gap_coverage._deciding_rows(member, rows):
            if (
                row.get("status") in ("denied", "direct")
                or is_denial_floored(row)
                or is_scope_entry(row)
            ):
                continue
            idx = next(i for i, r in enumerate(ledger) if r is row)
            if idx not in picked:
                picked.append(idx)
    return picked


def _is_recorded_denial(fresh: dict[str, Any], denials: list[str]) -> bool:
    """A fresh row the ledger floor wrote as the candidate's recorded "no":
    ``status == "denied"`` and its ``denied_by`` names a live record (a fact:
    normalised equality against today's ``denied_concepts``)."""
    from applire.services.keyword_ledger import DENIED_BY_KEY

    record = fresh.get(DENIED_BY_KEY)
    return (
        fresh.get("status") == "denied"
        and isinstance(record, str)
        and gap_coverage._norm(record) in {gap_coverage._norm(d) for d in denials}
    )


def _narrowed_job(job_inputs: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    job = copy.deepcopy(job_inputs)
    lists: dict[str, list[str]] = {key: [] for _src, key in _LISTS}
    for row in rows:
        sources = row.get("sources") or []
        key = next((k for src, k in _LISTS if src in sources), "required_skills")
        lists[key].append(row.get("concept", ""))
    job.update(lists)
    job["scope_requirements"] = []
    return job


async def close_ruled_out_members(
    ledger: list[dict[str, Any]],
    members: list[str],
    *,
    job_inputs: dict[str, Any],
    profile_json: dict[str, Any],
    provider: Any,
    elsewhere: list[str] | None = None,
    by: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Close those of ``members`` (one topic's) that a recorded no rules out. ``elsewhere``
    (RULING RP-1): the open members of the other topics, read in the SAME call and closed
    only when the classifier binds them to one of ``by``, the nos this turn stored. Returns
    ``(ledger, closed_concepts)``, a NEW list; unchanged and ``[]`` when nothing was open,
    nothing is recorded, or the call failed."""
    from applire.prompts import preamble as _prompt_context
    from applire.constants import GAP_ANALYSIS_MAX_TOKENS
    from applire.prompts.gap_analysis import SYSTEM_PROMPT, build_user_prompt
    from applire.services.gap_inference import experience_facts
    from applire.services.keyword_ledger import (
        DENIED_BY_KEY,
        _denied_concept_entries,
        _denied_row,
        build_keyword_ledger,
    )
    from applire.services.profile.reconcile.stance import exclude_unconfirmed

    rows = [r for r in ledger or [] if isinstance(r, dict)]
    denied_records = [
        d
        for d in ((profile_json or {}).get("metadata") or {}).get("denied_concepts") or []
        if isinstance(d, dict) and d.get("concept")
    ]
    if not denied_records:
        return list(ledger or []), []
    target_idx = _targets(rows, [m for m in members if m], denied_records)
    here = set(target_idx)
    said = {gap_coverage._norm(c) for c in by or []}
    if said:
        target_idx += [
            i for i in _targets(rows, [m for m in elsewhere or [] if m], denied_records) if i not in here
        ]
    if not target_idx:
        return list(ledger or []), []
    targets = [rows[i] for i in target_idx]

    job = _narrowed_job(job_inputs, targets)
    claimable_vault = exclude_unconfirmed(profile_json)
    try:
        facts = experience_facts(job, profile_json)
        prompt = build_user_prompt(job, claimable_vault, facts, None)
        data = await _prompt_context.aparse_json(
            provider, SITE, prompt,
            system=SYSTEM_PROMPT,
            temperature=0.1,
            max_tokens=GAP_ANALYSIS_MAX_TOKENS,
        )
        from applire.services.gap import ledger_input_from_classification

        classifications = (data or {}).get("classifications") or []
        fresh_ledger = build_keyword_ledger(
            [ledger_input_from_classification(c) for c in classifications if isinstance(c, dict)],
            list(job["required_skills"]),
            list(job["nice_to_have_skills"]),
            list(job["keywords"]),
            denied_concepts=denied_records,
            profile_json=profile_json,
        )
    except Exception as exc:  # noqa: BLE001 — nothing is closed
        logger.warning("interview denial check failed (%s): no row closed", type(exc).__name__)
        clog.debug("interview denial check failed (%s: %s): no row closed", type(exc).__name__, exc)
        return list(ledger or []), []

    denials = [c for c, _lvl in _denied_concept_entries(denied_records)]
    fresh_by_concept = {
        gap_coverage._norm(r.get("concept", "")): r for r in fresh_ledger if isinstance(r, dict)
    }

    out = list(ledger or [])
    closed: list[str] = []
    for i in target_idx:
        existing = rows[i]
        fresh = fresh_by_concept.get(gap_coverage._norm(existing.get("concept", "")))
        if not fresh or not _is_recorded_denial(fresh, denials):
            continue
        if i not in here and gap_coverage._norm(str(fresh.get(DENIED_BY_KEY) or "")) not in said:
            continue
        pos = next(j for j, r in enumerate(out) if r is existing)
        out[pos] = _denied_row(
            {k: v for k, v in existing.items() if k not in ("unbacked",)},
            fresh.get("denial_level") if fresh.get("denial_level") in ("direct", "partial") else "direct",
            fresh.get(DENIED_BY_KEY),
        )
        closed.append(existing.get("concept", ""))
    if closed:
        logger.info("interview denial check closed %d row(s)", len(closed))
        clog.debug("interview denial check closed %s", closed)
    return out, closed
