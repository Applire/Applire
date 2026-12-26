# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The answer to "is this the same entry as one you already have?" (ask family 1).

``EXECUTORS`` is the one list of sections whose answer is written: the park-time guard
(``engine._guard_engagement_ask``), the session's executor and the close check
(``profile.resolve_confirmation``) all read it. A section that can raise the question
and is missing here fails ``test_every_section_that_can_ask_has_an_executor``."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from applire.services.profile.reconcile import ops as _ops


@dataclass(frozen=True)
class Executor:
    op_cls: type
    #: the entry as the question lists it; finds the candidate of an ask parked
    #: before the ids travelled with it
    label: Callable[[Any], str]

    @property
    def op_name(self) -> str:
        return self.op_cls.model_fields["op"].default


EXECUTORS: dict[str, Executor] = {
    "work_experience": Executor(_ops.UpsertWork, lambda e: f"{e.role} at {e.company}" if e.role else e.company),
    "projects": Executor(_ops.UpsertProject, lambda e: f"{e.role} at {e.name}"),
    "volunteer_activities": Executor(_ops.UpsertVolunteer, lambda e: f"{e.role} at {e.organization}"),
    "education": Executor(_ops.UpsertEducation, lambda e: f"{e.degree} — {e.institution}"),
    "certifications": Executor(_ops.UpsertCertification, lambda e: e.name),
    "publications": Executor(_ops.UpsertPublication, lambda e: e.title),
}


def listed_labels(section: str, entries: list[Any]) -> list[str]:
    """How the question lists stored entries. Entries that read alike get what tells
    them apart (issuer, venue, dates), else their position: each is a button of its own."""
    labels = [EXECUTORS[section].label(e) for e in entries]
    if len(set(labels)) == len(labels):
        return labels
    out = []
    for label, e in zip(labels, entries):
        dates = [d for d in (getattr(e, "start_date", None), getattr(e, "end_date", None)) if d]
        detail = [getattr(e, f, None) for f in ("issuing_organization", "venue", "date_obtained", "published_date")]
        detail = ", ".join([str(d) for d in detail if d] + (["–".join(map(str, dates))] if dates else []))
        out.append(f"{label} ({detail})" if labels.count(label) > 1 and detail else label)
    return [f"{t} ({n})" if out.count(t) > 1 else t for n, t in enumerate(out, 1)]


#: Sections whose op carries a ``ref`` other ops of the batch can point at.
REF_SECTIONS = frozenset({"work_experience", "projects", "volunteer_activities"})

_MERGE = "merge"
_MERGE_INTO = "merge:"


def is_entity_ask(confirmation: dict) -> bool:
    """An ask that carries the entry its answer writes."""
    context = (confirmation or {}).get("context") or {}
    return context.get("section") in EXECUTORS and isinstance(context.get("incoming"), dict)


def merge_key(entry_id: str) -> str:
    return f"{_MERGE_INTO}{entry_id}"


def is_merge(option_key: str | None) -> bool:
    return option_key == _MERGE or str(option_key or "").startswith(_MERGE_INTO)


def waiver_ref(op: Any) -> str:
    """What a candidate's answer is keyed to: the op's ``ref``, or for the ops without
    one the entry's own name, so it waives the guard for exactly that entry."""
    ref = getattr(op, "ref", None)
    if ref:
        return str(ref)
    names = [getattr(op, f, None) for f in ("institution", "degree", "name", "title", "issuing_organization")]
    return "|".join([op.op, *(str(n).strip().casefold() for n in names if n)])


def candidate_ids(context: dict, profile: Any) -> list[str]:
    """The entries the question listed: by the ids it carries, else (an ask from
    before the ids travelled) by their labels."""
    ids = [str(i) for i in context.get("existing_ids") or [] if i]
    if ids:
        return ids
    label = EXECUTORS[context["section"]].label
    listed = {str(text) for text in context.get("existing") or []}
    return [e.id for e in getattr(profile, context["section"]) if label(e) in listed]


def with_named_candidates(ask: dict, profile: Any) -> dict:
    """An ask as it can be answered: one "same" over several entries becomes one per
    entry, and options without a readable meaning become the standard ones. Every other
    ask comes back unchanged."""
    if not is_entity_ask(ask):
        return ask
    from applire.services.profile.reconcile.confirmations import entity_option_meaning, entity_options

    keys = list(ask.get("option_keys") or [])
    readable = keys or [entity_option_meaning(str(o)) for o in ask.get("options") or []]

    context = ask["context"]
    section, ids = context["section"], candidate_ids(context, profile)
    held = {e.id: e for e in getattr(profile, section)}
    ids = [i for i in ids if i in held]
    answerable = "distinct" in readable and any(is_merge(k) for k in readable)
    if answerable and (len(ids) < 2 or _MERGE not in readable):
        return ask
    pairs = entity_options(section, listed_labels(section, [held[i] for i in ids]), ids,
                           merge_first=readable[:1] != ["distinct"])
    return {**ask, "context": {**context, "existing_ids": ids}, "options": [p["en"] for p, _ in pairs],
            "options_i18n": [dict(p) for p, _ in pairs], "option_keys": [k for _, k in pairs]}


def merge_target(context: dict, option_key: str | None, profile: Any) -> tuple[bool, str | None]:
    """``(determined, id)`` of the entry a "same" answer means. Not determined: the
    question listed several entries and the answer names none of them. No entry left
    (deleted since): determined, no id, and the applier keeps the facts as a new entry."""
    if str(option_key or "").startswith(_MERGE_INTO):
        return True, str(option_key)[len(_MERGE_INTO):]
    ids = candidate_ids(context, profile)
    if len(ids) > 1:
        return False, None
    return True, ids[0] if ids else None
