# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING T-4 (b) — no reconciler op ends without a write or a receipt.

``apply_ops`` calls :func:`unwritten` after an op that left no trace of its own.
What the op states and its entry now holds is a restatement and stays quiet;
everything else becomes one ``not_applied`` receipt. FACTS only (ADR-062 cl. 1):
a value is compared with the stored one, never judged."""
from __future__ import annotations

from typing import Any, Callable

from applire.schemas.profile import ImportNotApplied
from applire.services.profile.reconcile import aliases as _aliases
from applire.services.profile.label_text import truncate_at_word

#: What an op says about itself, its target or its trust, never about the person.
_NOT_CONTENT = frozenset({"op", "ref", "target", "parent", "existing", "said", "evidence", "status", "type"})

#: The reasons an op itself ends with (the rest of the vocabulary is about a turn,
#: an import entry or an answer).
OP_RECEIPT_REASONS = frozenset({"op_rejected", "target_unresolved", "field_populated"})

_LABEL_CHARS = 120


def receipt(section: str | None, entry_label: str, text: str, reason: str) -> ImportNotApplied:
    """``label`` is what the op said; the stored entry's name has its own field, so a
    door that does not reveal the profile can leave it out (ruling T-4s)."""
    return ImportNotApplied(
        section=section or None, label=truncate_at_word(text, _LABEL_CHARS), reason=reason,
        entry_label=entry_label or None,
    )


def with_entry(item: ImportNotApplied) -> str:
    """The item for the person's own surfaces: the entry it was aimed at, then the text."""
    return f"{item.entry_label}: {item.label}" if item.entry_label else item.label


def names_entry(item: ImportNotApplied, listed: ImportNotApplied) -> bool:
    """``item``'s text IS the listed entry's label, in the same section. A target nobody
    holds has no section: its text is then compared without the op's name. Whole labels
    only: "SAP" says nothing about "SAP CO"."""
    text = _aliases.norm(item.label)
    if item.reason == "target_unresolved" and item.section is None:
        text = _aliases.norm(item.label.removeprefix("match_existing: "))
    elif item.section != listed.section:
        return False
    return bool(text) and text == _aliases.norm(listed.label)


def entry_label(section: str, entry: Any) -> str:
    from applire.services.profile.reconcile.entity_answer import EXECUTORS

    if section in EXECUTORS:
        return EXECUTORS[section].label(entry)
    return str(next((getattr(entry, f) for f in ("name", "language", "title") if getattr(entry, f, None)), ""))


def holds(entry: Any, section: str, field: str, value: Any, same: Callable[[str, Any, Any], bool]) -> bool:
    current = getattr(entry, field, None)
    if current is None or current == "":
        return False
    return same(field, current, value) or _aliases.norm(value) in _aliases.names_of(entry, field, section)


def unwritten(op: Any, entry: Any, section: str, same: Callable[[str, Any, Any], bool]) -> ImportNotApplied | None:
    """The receipt for the values ``op`` states and ``entry`` does not hold, or
    ``None`` when the op only repeats the entry."""
    lost: list[str] = []
    for field, value in op.model_dump(exclude=set(_NOT_CONTENT), exclude_none=True).items():
        if value in ("", []) or not hasattr(entry, field):
            continue
        if isinstance(value, list):
            have = {_aliases.norm(v) for v in getattr(entry, field) or []}
            lost += [str(v) for v in value if _aliases.norm(v) not in have]
        elif not holds(entry, section, field, value, same):
            lost.append(f"{field} = {value}" if isinstance(value, (bool, int, float)) else str(value))
    if not lost:
        return None
    return receipt(section, entry_label(section, entry), ", ".join(lost), "field_populated")
