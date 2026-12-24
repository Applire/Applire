# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""TF-9 (founder ruling 2026-12-23) — the position a question
is about, set by code and shown above the question on every door.

A person completing their profile was asked how many people they led without
seeing which position was meant; they answered for another position, and the
team size was saved on the position the system meant. Now every question that
targets ONE work entry carries that entry as a structured ``position``
(``entry_id``, ``role``, ``company``, ``start_date``, ``end_date``,
``is_current``), read from the vault by the producer — never from the model's
wording. The web client renders it as a fixed line above the question; the
agent door returns the same object on the same response.

After the answer, the receipt names the work entries the turn's changes were
written onto (``saved_to``), read from the committer's own change list
(``FieldChange.entity_id``) — so a write that landed on another position shows
that position, not the one the question meant.

The binding between a question and its position is the question TEXT, kept in
the session state (:data:`STATE_KEY`): a response shows the position only when
the question it carries is the one the position was recorded for, so a
confirmation or a conflict asked in between never borrows it.

Pure module: no I/O, no LLM.
"""

from __future__ import annotations

from typing import Any

#: Session-state key: ``{"question": str, "position": dict}`` of the last
#: position-bound question the generator produced.
STATE_KEY = "question_position"


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _work_entries(profile_json: Any) -> list[dict[str, Any]]:
    if not isinstance(profile_json, dict):
        return []
    return [e for e in profile_json.get("work_experience") or [] if isinstance(e, dict)]


def _from_entry(entry: dict[str, Any], entry_id: str | None = None) -> dict[str, Any]:
    is_current = entry.get("is_current")
    return {
        "entry_id": str(entry.get("id") or entry_id or "") or None,
        "role": _text(entry.get("role") or entry.get("title")),
        "company": _text(entry.get("company")),
        "start_date": _text(entry.get("start_date")) or None,
        "end_date": _text(entry.get("end_date")) or None,
        "is_current": is_current if isinstance(is_current, bool) else None,
    }


def position_of(
    profile_json: Any,
    entry_id: Any = None,
    *,
    company: Any = "",
    role: Any = "",
) -> dict[str, Any] | None:
    """The position as the vault holds it NOW: the work entry ``entry_id``
    names; else the ONE entry whose company and role match (an entry stored
    without an id); else what the caller knows (company/role, no dates).
    ``None`` when nothing names a position."""
    eid = _text(entry_id)
    entries = _work_entries(profile_json)
    if eid:
        for e in entries:
            if _text(e.get("id")) == eid:
                return _from_entry(e)
    want_company, want_role = _text(company).casefold(), _text(role).casefold()
    if want_company or want_role:
        matches = [
            e for e in entries
            if _text(e.get("company")).casefold() == want_company
            and _text(e.get("role") or e.get("title")).casefold() == want_role
        ]
        if len(matches) == 1:
            return _from_entry(matches[0], eid or None)
    if not (want_company or want_role):
        return None
    return {
        "entry_id": eid or None,
        "role": _text(role),
        "company": _text(company),
        "start_date": None,
        "end_date": None,
        "is_current": None,
    }


#: Changes that only note a decision and store nothing of the answer: "no kind
#: of leadership named" and "the bullet stays as it is". They are part of the
#: change history, never of a "saved to" receipt.
_NOTES_ONLY = frozenset({"leadership_kind_left_open", "team_size_bullet_kept"})


def written_entity_ids(changes: Any) -> list[Any]:
    """The ``entity_id`` of every change that stored something from the answer."""
    return [
        getattr(c, "entity_id", None)
        for c in changes or []
        if getattr(c, "rationale_key", None) not in _NOTES_ONLY
    ]


def positions_written(profile_json: Any, entity_ids: Any) -> list[dict[str, Any]]:
    """The work entries among ``entity_ids`` (the committed changes' own
    ``entity_id``), in first-written order, each once. Ids of other sections
    (a skill, a project) and ids no longer in the vault are left out."""
    by_id = {_text(e.get("id")): e for e in _work_entries(profile_json) if _text(e.get("id"))}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in entity_ids or []:
        eid = _text(raw)
        if eid and eid in by_id and eid not in seen:
            seen.add(eid)
            out.append(_from_entry(by_id[eid]))
    return out


def record_question_position(state: Any, question: Any, position: dict[str, Any] | None) -> None:
    """Bind ``position`` to the question text in ``state`` (mutated in place);
    a question with no position clears the binding."""
    if not isinstance(state, dict):
        return
    text = str(question or "").strip()
    if position and text:
        state[STATE_KEY] = {"question": text, "position": dict(position)}
    else:
        state.pop(STATE_KEY, None)


def bound_position(state: Any, question: Any) -> dict[str, Any] | None:
    """The position recorded for exactly this question text, else ``None``."""
    if not isinstance(state, dict):
        return None
    held = state.get(STATE_KEY)
    text = str(question or "").strip()
    if not isinstance(held, dict) or not text or held.get("question") != text:
        return None
    position = held.get("position")
    return dict(position) if isinstance(position, dict) else None


def role_at_company(position: dict[str, Any] | None, lang: str) -> str:
    """"als Teamleiter bei Beispiel GmbH" / "as Team Lead at Example Ltd" — the
    phrase the text-only question names the position with (an agent that
    relays only the question text still sees it). ``""`` when neither is known."""
    if not position:
        return ""
    role, company = _text(position.get("role")), _text(position.get("company"))
    de = str(lang or "").lower().startswith("de")
    if role and company:
        return f"als {role} bei {company}" if de else f"as {role} at {company}"
    if company:
        return f"bei {company}" if de else f"at {company}"
    if role:
        return f"als {role}" if de else f"as {role}"
    return ""
