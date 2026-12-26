# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""New profile text and the requirements still open (ADR-048 amended 2026-12-25, issue 859).

A comparison (``gap_analyses`` row) stores the fingerprints of the profile entries it read
(``evidence_seen``). An entry of today's profile whose fingerprint is not in that list is
NEW, whichever door wrote it: an added or edited line, an import, an interview answer, an
agent. That is a fact about strings. What the new entry SHOWS about an open requirement is
a judgement, so one small model call makes it (``prompts/new_evidence.py``). Before, a
word found in the profile decided it.

Four callers hold a provider: CV generation, letter generation, the start of the follow-up
questions (all through ``keyword_ledger.refresh_persist_and_rescore``) and the interview turn
(``session._judge_turn``, ruling R2-5), the only one that also sends partly met rows.

* No new entry, or no open requirement: no call.
* A failed, refused or unreadable call: nothing is raised, nothing is marked as read, the
  caller goes on, and the next of the four points tries again.
* ``evidence_seen`` NULL (a comparison from before migration 0099): it is unknown what that
  comparison read. Nothing is raised and nothing is sent. When its inputs are unchanged the
  list is filled from today's profile. When they changed, the gap view already says so
  (``inputs_changed``) and offers the new comparison, which grades everything. The interview
  turn is the exception: it knows which entries its own answers wrote (:func:`seen_before`).

This module has no database access; the caller locks the row and writes it.
"""
from __future__ import annotations

import asyncio
import collections
import hashlib
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

STAGE = "ledger_new_evidence"
TIMEOUT_S = 60.0

_SECTION = re.compile(r"^(\w+)(?:\[(\d+)\])?")
_KIND = {
    "skills": "listed skill", "certifications": "listed certificate", "languages": "listed language",
    "education": "education", "publications": "publication", "signature_stories": "story",
    "professional_summary": "profile summary",
}


def _units(profile_json: dict[str, Any] | None) -> list[Any]:
    """The claimable evidence units, without contact data and date lines."""
    from applire.services.citation import _NON_EVIDENCE_PATH_MARKERS
    from applire.services.oracle.matchers.vault import build_vault_index
    from applire.services.profile.reconcile.stance import exclude_unconfirmed

    units = build_vault_index(exclude_unconfirmed(profile_json) or {}).units
    return [u for u in units if not any(m in u.path for m in _NON_EVIDENCE_PATH_MARKERS)]


def _fingerprint(text: str) -> str:
    from applire.services.citation import normalize_citation

    return hashlib.sha256(normalize_citation(text).encode("utf-8")).hexdigest()[:16]


def evidence_fingerprints(profile_json: dict[str, Any] | None) -> list[str] | None:
    """What a comparison stores as read. ``None`` when the profile cannot be indexed."""
    try:
        return sorted({_fingerprint(u.text) for u in _units(profile_json)})
    except Exception as exc:  # noqa: BLE001 - unknown is NULL, never "nothing read"
        logger.warning("evidence fingerprints: the profile could not be indexed (%s)", type(exc).__name__)
        return None


@dataclass
class Judgement:
    """One call's outcome, not yet applied. ``read`` = fingerprints of the entries it read."""

    verdicts: dict[str, tuple[str, str]] = field(default_factory=dict)
    entries: dict[str, Any] = field(default_factory=dict)  # entry id -> evidence unit
    read: list[str] = field(default_factory=list)


def _place(path: str, profile: dict[str, Any]) -> dict[str, str]:
    """Where an entry stands: its kind, and for a line of a position that position."""
    m = _SECTION.match(path)
    section, idx = (m.group(1), m.group(2)) if m else ("", None)
    if section in _KIND or idx is None:
        return {"kind": _KIND.get(section, "profile text")}
    rows = profile.get(section) or []
    entry = rows[int(idx)] if int(idx) < len(rows) and isinstance(rows[int(idx)], dict) else {}
    name = ", ".join(
        str(entry[k]) for k in ("role", "company", "organization", "name") if isinstance(entry.get(k), str) and entry[k]
    )
    span = f"{entry.get('start_date') or '?'} to {entry.get('end_date') or 'today'}"
    kind = "listed technology" if ".technologies[" in path else "line of a project" if section == "projects" else "line of a position"
    return {"kind": kind, "position": f"{name} ({span})"}


def seen_before(profile_json: dict[str, Any] | None, session_id: str) -> list[str]:
    """Fingerprints of the entries that no answer of this interview wrote (a fact: the
    entry's enrichment receipts name the session)."""
    history = ((profile_json or {}).get("metadata") or {}).get("enrichment_history") or []
    answered = {
        str(r.get("id")) for r in history
        if isinstance(r, dict) and r.get("id") and r.get("source") in ("interview", "agent_interview")
        and str(r.get("source_session_id") or "") == str(session_id)
    }
    return sorted({
        _fingerprint(u.text) for u in _units(profile_json)
        if not answered.intersection(getattr(u, "receipt_ids", None) or ())
    })


_RANK = {"direct": 2, "partial": 1}


def open_rows(
    ledger: list[dict[str, Any]] | None, profile_json: dict[str, Any] | None, *, partly: bool = False
) -> list[dict[str, Any]]:
    """The rows a new entry may raise: ``gap`` (with *partly* also ``partial``), not a scope
    bar (ADR-069), not floored by a denial, and named by no recorded denial (ADR-059)."""
    from applire.services.keyword_ledger import (
        _denied_concept_entries,
        is_denial_floored,
        is_scope_entry,
    )
    from applire.services.profile.reconcile.stance import declared_denial_matches

    meta = (profile_json or {}).get("metadata") or {}
    denials = [c for c, _level in _denied_concept_entries(meta.get("denied_concepts"))]
    out = []
    for row in ledger or []:
        if not isinstance(row, dict):
            continue
        is_partly = partly and row.get("status") == "partial" and row.get("claimable")
        if not is_partly and (row.get("status") != "gap" or row.get("claimable")):
            continue
        concept = row.get("concept")
        if not isinstance(concept, str) or not concept.strip() or is_scope_entry(row) or is_denial_floored(row):
            continue
        names = [concept, *(f for f in row.get("surface_forms") or [] if isinstance(f, str) and f.strip())]
        if denials and any(declared_denial_matches(n, denials) for n in names):
            continue
        out.append(row)
    return out


def new_units(seen: Any, profile_json: dict[str, Any] | None) -> list[Any]:
    """Today's entries the comparison has not read, one per distinct text."""
    known, out = set(seen or []), []
    for unit in _units(profile_json):
        fp = _fingerprint(unit.text)
        if fp not in known:
            known.add(fp)
            out.append(unit)
    return out


async def ask(
    entries: list[dict[str, str]], requirements: list[str], provider: Any, *, stage: str
) -> dict[str, tuple[str, str]]:
    """The model call itself: ``{folded requirement: (kind, entry id)}``. Raises on a failed
    or unreadable call; the callers decide what a failure means."""
    from applire.prompts import new_evidence as ne
    from applire.providers.llm.debug_log import llm_log_stage
    from applire.providers.llm.usage import current_attribution, llm_usage_context

    prompt = ne.build_new_evidence_prompt(entries=entries, requirements=requirements)
    att = current_attribution()
    with llm_usage_context(stage=stage, document_kind=att.document_kind, document_id=att.document_id,
                           application_id=att.application_id, user_id=att.user_id), llm_log_stage(stage):
        reply = await asyncio.wait_for(
            provider.aparse_json(prompt, system=ne.NEW_EVIDENCE_SYSTEM_PROMPT, temperature=0.0,
                                 max_tokens=ne.max_tokens_for(len(requirements)), disable_thinking=True),
            timeout=TIMEOUT_S,
        )
    verdicts = ne.read_verdicts(reply)
    if verdicts is None:
        raise ValueError("no verdict list")
    return verdicts


async def judge_new_evidence(
    ledger: list[dict[str, Any]] | None,
    seen: Any,
    profile_json: dict[str, Any] | None,
    provider: Any,
    *,
    seam: str,
    partly: bool = False,
) -> Judgement | None:
    """The one call, or None when there is nothing to judge or the call failed. Never raises."""
    from applire.prompts import new_evidence as ne
    from applire.services.profile.reconcile.stance import exclude_unconfirmed

    try:
        fresh = new_units(seen, profile_json)
        if not fresh:
            return None
        read = [_fingerprint(u.text) for u in fresh]
        rows = open_rows(ledger, profile_json, partly=partly)
        if not rows:
            return None
        requirements = list(dict.fromkeys(r["concept"].strip() for r in rows))
        profile = exclude_unconfirmed(profile_json) or {}
        entries = {f"N{i}": u for i, u in enumerate(fresh, 1)}
        verdicts = await ask(
            [{"id": k, **_place(u.path, profile), "text": u.text} for k, u in entries.items()],
            requirements, provider, stage=STAGE,
        )
    except Exception as exc:  # noqa: BLE001 - a failed call raises nothing and blocks nothing
        logger.warning("LEDGER_NEW_EVIDENCE seam=%s failed (%s): no requirement raised, tried again next time",
                       seam, type(exc).__name__)
        clog.debug("LEDGER_NEW_EVIDENCE seam=%s failed: %s", seam, exc)
        return None
    logger.info("LEDGER_NEW_EVIDENCE seam=%s entries=%d open=%d verdicts=%s", seam, len(entries),
                len(requirements), dict(collections.Counter(k for k, _e in verdicts.values())))
    # A requirement the reply left out was not judged: the entries stay unread, so the next
    # point asks again.
    if any(ne.fold(r) not in verdicts for r in requirements):
        read = []
    return Judgement(verdicts=verdicts, entries=entries, read=read)


def apply_judgement(
    ledger: list[dict[str, Any]] | None, judgement: Judgement, profile_json: dict[str, Any] | None,
    *, partly: bool = False,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Raise the rows the verdicts allow, never lower one. Pure; returns ``(ledger, raised concepts)``.

    Code checks the facts: the row is still open, the verdict names an entry of the input,
    and that entry names neither a denied thing nor an aim (``_verified_backing_path``)."""
    from applire.prompts.new_evidence import RAISING_KINDS, fold
    from applire.services.keyword_ledger import (
        _annotate_narrative_backed,
        _denied_concept_entries,
        _list_entry_labels,
        _norm,
        _verified_backing_path,
        annotate_evidence_owners,
    )
    from applire.services.profile.reconcile.stance import denial_release_corpus, exclude_unconfirmed
    from applire.services.prompt_view import aim_and_other_lines

    meta = (profile_json or {}).get("metadata") or {}
    context = {
        "denials": [c for c, _level in _denied_concept_entries(meta.get("denied_concepts"))],
        "corpus": denial_release_corpus(profile_json) or None,
        "aims": aim_and_other_lines(profile_json)[0],
    }
    labels = _list_entry_labels(exclude_unconfirmed(profile_json) or {})
    allowed = {id(r) for r in open_rows(ledger, profile_json, partly=partly)}
    out: list[dict[str, Any]] = []
    raised: list[str] = []
    for row in ledger or []:
        kind, entry_id = judgement.verdicts.get(fold(row.get("concept")), ("", "")) if id(row) in allowed else ("", "")
        unit = judgement.entries.get(entry_id)
        if (
            kind not in RAISING_KINDS or unit is None
            or _RANK[RAISING_KINDS[kind]] <= _RANK.get(row.get("status"), 0)
        ):
            out.append(row)
            continue
        new = {
            **row, "status": RAISING_KINDS[kind], "claimable": True, "evidence": unit.text,
            "backing": {"quote": unit.text, "unit_path": unit.path, "instrument": "quote"},
            "listed_only": _norm(unit.text) in labels,
        }
        for stale in ("unbacked", "adjacent_evidence"):
            new.pop(stale, None)

        class _One:
            units = [unit]

        if _verified_backing_path(new, _One, **context) is None:
            out.append(row)
            continue
        new = _annotate_narrative_backed([new], profile_json)[0]
        out.append(annotate_evidence_owners([new], profile_json)[0])
        raised.append(row["concept"])
    return out, raised
