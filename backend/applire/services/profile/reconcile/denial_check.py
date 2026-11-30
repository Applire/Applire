# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GB-22 (founder ruling 2026-11-30; ADR-046 amended, family 9) — a "no" to
something the profile holds is asked once, with the profile's own words.

A person's "no" (a denial that passed the clause gate) can name an item the
same profile holds as theirs: a claimable skill, or a technology of a position
or project. Which side is true is not code's to decide (ADR-062 cl. 1); the
person is asked, once, with two buttons:

    Bist Du sicher? Dein Profil nennt X: „<the profile's own words>". Hast Du mit X gearbeitet?
    [Stimmt, nie mit X gearbeitet]  [Doch, ich habe mit X gearbeitet]

Two moments raise it, one family:

* **in flight** — a turn's denial names a held item. The denial is not recorded
  and nothing is demoted on that turn (it still vetoes a claim of X on the same
  turn); the question is parked and asked next (:func:`split_held_denials`).
* **contradicted** — a recorded denial the profile already contradicts
  (``denial_contradiction.contradicted_denials``), parked after every commit and
  by data migration 0095 (:func:`park_contradicted`).

What each answer writes is planned here and executed by the applier
(``apply._apply_resolve_confirmation``): only a confirmed no changes the profile
(the denial recorded, the skill marked ``denied``, X taken out of every
technology list that names it, with a history record the restore reads).
Lines of work (bullets) are never read and never changed (MD-GB22).

Deterministic and pure: every function reads the profile, none mutates it except
the two named writers (:func:`remove_technologies`, :func:`restore_technologies`)
that the applier and the restore call.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

KIND = "denial_check"
CONFIRM_NO = "confirm_no"
WORKED_WITH = "worked_with"
OPTION_KEYS = [CONFIRM_NO, WORKED_WITH]
IN_FLIGHT = "in_flight"
CONTRADICTED = "contradicted"

#: The turn sources whose "no" is the person's own sentence (an import's
#: denials are never recorded, so nothing is held back there).
TURN_SOURCES = frozenset({"interview", "agent_interview", "testimony"})
_DOOR = {"interview": "interview", "agent_interview": "claims", "testimony": "testimony"}

_SECTIONS = ("work_experience", "projects")


def _as_json(profile: Any) -> dict[str, Any]:
    if isinstance(profile, dict):
        return profile
    dump = getattr(profile, "model_dump", None)
    return dump(mode="json") if dump is not None else {}


def _fold(text: Any) -> str:
    from applire.services.ats_audit import _norm

    return _norm(str(text or ""))


def answer_key(concept: str, statement: str = "", state: str = IN_FLIGHT) -> str:
    """The key an answered question is remembered by. A contradicted record is
    keyed by its concept alone: the same contradiction is asked once."""
    if state == CONTRADICTED:
        return f"{KIND}|{_fold(concept)}|{CONTRADICTED}"
    digest = hashlib.sha256(" ".join(str(statement or "").split()).encode("utf-8")).hexdigest()[:16]
    return f"{KIND}|{_fold(concept)}|{digest}"


def _entry_label(section: str, entry: dict[str, Any]) -> str:
    if section == "work_experience":
        parts = [str(entry.get(k) or "").strip() for k in ("role", "company")]
        return ", ".join(p for p in parts if p)
    return str(entry.get("name") or "").strip()


def held_places(profile: Any, concept: str) -> list[dict[str, Any]]:
    """Every place the profile holds ``concept`` as the person's own, in profile
    order: technologies of positions, then of projects, then claimable skills.
    The matcher is the contradiction fact's own (``declared_denial_matches``)."""
    from applire.services.profile.reconcile.stance import (
        declared_denial_matches,
        entry_is_claimable,
    )

    pj = _as_json(profile)
    concept = str(concept or "").strip()
    if not concept:
        return []
    out: list[dict[str, Any]] = []
    for section in _SECTIONS:
        for entry in pj.get(section) or []:
            if not isinstance(entry, dict):
                continue
            for value in entry.get("technologies") or []:
                if isinstance(value, str) and declared_denial_matches(value, [concept]):
                    out.append({
                        "section": section,
                        "entry_id": str(entry.get("id") or ""),
                        "label": _entry_label(section, entry),
                        "value": value,
                    })
    for skill in pj.get("skills") or []:
        if not isinstance(skill, dict) or not entry_is_claimable(skill):
            continue
        name = skill.get("name")
        if isinstance(name, str) and declared_denial_matches(name, [concept]):
            out.append({
                "section": "skills", "entry_id": str(skill.get("id") or ""),
                "label": name, "value": name,
            })
    return out


def quote_for(profile: Any, places: list[dict[str, Any]]) -> tuple[str, str]:
    """The profile's own words, one place (``(quote, quote_at)``): the first
    position whose technologies name X, else the first project, else the skill."""
    pj = _as_json(profile)
    for place in places:
        section = place["section"]
        if section == "skills":
            continue
        entry = next(
            (e for e in pj.get(section) or [] if isinstance(e, dict) and str(e.get("id") or "") == place["entry_id"]),
            None,
        )
        if entry is None:
            continue
        techs = ", ".join(t for t in entry.get("technologies") or [] if isinstance(t, str))
        label = place["label"]
        return (f"{label}: {techs}" if label else techs), f"{section}:{place['entry_id']}"
    for place in places:
        if place["section"] == "skills":
            return place["value"], f"skills:{place['entry_id']}"
    return "", ""


def _context(
    profile: Any,
    concept: str,
    places: list[dict[str, Any]],
    *,
    state: str,
    statement: str = "",
    question: str = "",
    source: str = "",
) -> dict[str, Any]:
    quote, quote_at = quote_for(profile, places)
    return {
        "kind": KIND,
        "state": state,
        "concept": concept,
        "quote": quote,
        "quote_at": quote_at,
        "held_at": [dict(p) for p in places],
        "statement": statement if state == IN_FLIGHT else "",
        "question_asked": question if state == IN_FLIGHT else "",
        "source": source,
        "door": _DOOR.get(source, "profile" if state == CONTRADICTED else source or "interview"),
        "session_id": None,
        "asked_at": datetime.now(timezone.utc).date().isoformat(),
        "answer_key": answer_key(concept, statement, state),
    }


def _known_keys(metadata: Any) -> set[str]:
    if metadata is None:
        return set()
    keys = set(getattr(metadata, "denial_check_answered", None) or [])
    for c in getattr(metadata, "pending_confirmations", None) or []:
        ctx = getattr(c, "context", None) or {}
        if ctx.get("kind") == KIND and not getattr(c, "resolved", False):
            keys.add(str(ctx.get("answer_key") or ""))
    return keys


def split_held_denials(
    profile: Any, denials: list[str], new_info: Any, source: str
) -> tuple[list[str], list[dict[str, Any]]]:
    """``(denials to record, question contexts)`` for one turn.

    A denial that names an item the profile holds is held back and becomes ONE
    question (per concept); every other denial is recorded as before. Outside the
    turn sources nothing is held back."""
    if source not in TURN_SOURCES or not denials:
        return list(denials), []
    info = new_info if isinstance(new_info, dict) else {}
    statement = str(info.get("answer") or "").strip()
    question = str(info.get("question") or "").strip()
    known = _known_keys(getattr(profile, "metadata", None))
    keep: list[str] = []
    contexts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for concept in denials:
        places = held_places(profile, concept)
        if not places:
            keep.append(concept)
            continue
        folded = _fold(concept)
        if folded in seen:
            continue
        seen.add(folded)
        ctx = _context(profile, concept, places, state=IN_FLIGHT,
                       statement=statement, question=question, source=source)
        if ctx["answer_key"] in known:
            # Answered (or open) already: the same sentence is not asked twice,
            # and its "no" is not recorded behind the person's back either.
            continue
        contexts.append(ctx)
    return keep, contexts


def contradicted_contexts(profile: Any) -> list[dict[str, Any]]:
    """One question context per recorded denial the profile contradicts and that
    was never asked (open or answered)."""
    from applire.services.denial_contradiction import contradicted_denials

    pj = _as_json(profile)
    metadata = getattr(profile, "metadata", None)
    known = _known_keys(metadata) if metadata is not None else _known_keys_json(pj)
    # G-5's own question ("Stimmt deine frühere Angabe noch?") already open for
    # the same denial asks the same thing: not asked twice.
    meta = pj.get("metadata") if isinstance(pj.get("metadata"), dict) else {}
    scope_open = {
        _fold(((c or {}).get("context") or {}).get("denial_concept"))
        for c in meta.get("pending_confirmations") or []
        if ((c or {}).get("context") or {}).get("kind") == "denial_scope" and not (c or {}).get("resolved")
    }
    out: list[dict[str, Any]] = []
    for c in contradicted_denials(pj):
        key = answer_key(c.concept, "", CONTRADICTED)
        if key in known or _fold(c.concept) in scope_open:
            continue
        places = held_places(pj, c.concept)
        if not places:
            continue
        out.append(_context(pj, c.concept, places, state=CONTRADICTED, source="profile"))
    return out


def _known_keys_json(pj: dict[str, Any]) -> set[str]:
    meta = pj.get("metadata") if isinstance(pj.get("metadata"), dict) else {}
    keys = set(meta.get("denial_check_answered") or [])
    for c in meta.get("pending_confirmations") or []:
        ctx = (c or {}).get("context") or {}
        if ctx.get("kind") == KIND and not (c or {}).get("resolved"):
            keys.add(str(ctx.get("answer_key") or ""))
    return keys


def park_contradicted(metadata: Any, profile: Any, *, source: str = "profile") -> int:
    """Park the contradicted-denial questions on ``metadata.pending_confirmations``
    (after every commit, and at upgrade by migration 0095). Returns how many."""
    from applire.schemas.profile import PendingConfirmation
    from applire.services.profile.reconcile.confirmations import denial_check_confirmation

    if metadata is None:
        return 0
    parked = 0
    for ctx in contradicted_contexts(profile):
        rc = denial_check_confirmation(context=ctx)
        metadata.pending_confirmations.append(
            PendingConfirmation(
                question=rc.question,
                options=list(rc.options),
                context=dict(rc.context),
                source=source,
                question_i18n=rc.question_i18n,
                options_i18n=rc.options_i18n,
                option_keys=list(rc.option_keys),
            )
        )
        parked += 1
    return parked


def remove_technologies(profile: Any, concept: str) -> list[dict[str, Any]]:
    """Take ``concept`` out of every position's and project's technologies that
    name it. Returns ``[{section, entry_id, index, value}]`` (what the restore
    puts back), in profile order. Mutates ``profile`` (a ``MasterProfileData``)."""
    from applire.services.profile.reconcile.stance import declared_denial_matches

    removed: list[dict[str, Any]] = []
    for section in _SECTIONS:
        for entry in getattr(profile, section, None) or []:
            techs = list(getattr(entry, "technologies", None) or [])
            kept: list[str] = []
            for i, value in enumerate(techs):
                if isinstance(value, str) and declared_denial_matches(value, [concept]):
                    removed.append({"section": section, "entry_id": str(entry.id), "index": i, "value": value})
                else:
                    kept.append(value)
            if len(kept) != len(techs):
                entry.technologies = kept
    return removed


def restore_technologies(profile: Any, removed: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Put removed technologies back at their index (``(restored, skipped)``).
    Skipped: the entry is gone, or it names the value again already."""
    restored: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for item in sorted(removed, key=lambda r: (r["section"], r["entry_id"], r["index"])):
        entries = getattr(profile, item["section"], None) or []
        entry = next((e for e in entries if str(e.id) == item["entry_id"]), None)
        if entry is None:
            skipped.append(item)
            continue
        techs = list(getattr(entry, "technologies", None) or [])
        if any(_fold(t) == _fold(item["value"]) for t in techs if isinstance(t, str)):
            skipped.append(item)
            continue
        techs.insert(min(int(item["index"]), len(techs)), item["value"])
        entry.technologies = techs
        restored.append(item)
    return restored, skipped


def is_code_built(entry: Any) -> bool:
    """MD-4: the code-built option keys are the proof this ask is family 9."""
    keys = list(getattr(entry, "option_keys", None) or (entry.get("option_keys") if isinstance(entry, dict) else []) or [])
    return keys == OPTION_KEYS
