# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The decision trail without the names the profile does not carry (ruling N-1s).

The trail keeps a wording the person declined (``FieldChange.rejected``), one an import
could not place (``not_applied``) and the document's own label of a matched entry
(``matched``), so that a question is not asked twice and a receipt can be shown. That is
bookkeeping, never evidence: a title the person said no to must not back a claim. Every
reader that turns the trail into evidence or into prompt text reads it through
:func:`evidence_trail`. A name the profile does carry is on its live entry.
"""
from __future__ import annotations

from typing import Any, Iterable

from applire.services.profile.names import NAME_FIELDS
from applire.services.profile.reconcile.aliases import norm

#: ``rationale_key`` of a mapping the person removed (``second_wording.REMOVED``).
_REMOVED = "names_removed"


def _changes(history: Iterable[Any] | None) -> Iterable[dict[str, Any]]:
    for record in history or []:
        found = record.get("changes") if isinstance(record, dict) else None
        yield from (c for c in (found if isinstance(found, list) else []) if isinstance(c, dict))


def declined_names(history: Iterable[Any] | None) -> set[str]:
    """Every wording the person did not take when asked, normalised (``aliases.norm``)."""
    return {
        norm(v) for c in _changes(history) if isinstance(c.get("rejected"), list)
        for v in c["rejected"] if isinstance(v, str) and v.strip()
    }


def _without(value: Any, declined: set[str]) -> Any:
    if isinstance(value, str):
        return None if norm(value) in declined else value
    if isinstance(value, dict):
        return {k: _without(v, declined) for k, v in value.items()}
    if isinstance(value, list):
        return [_without(v, declined) for v in value]
    return value


def evidence_trail(history: Any) -> Any:
    """A copy of ``metadata.enrichment_history`` (as JSON) that holds no declined name.
    Only sections with name fields are touched; anything malformed passes through."""
    if not isinstance(history, list):
        return history
    declined = declined_names(history)
    out: list[Any] = []
    for record in history:
        if not isinstance(record, dict):
            out.append(record)
            continue
        record = dict(record)
        for key in ("matched", "not_applied"):
            if isinstance(record.get(key), list):
                record[key] = [
                    r for r in record[key]
                    # no section = an op that never reached an entry; its label names one
                    if not (isinstance(r, dict) and (r.get("section") is None or r["section"] in NAME_FIELDS))
                ]
        if isinstance(record.get("changes"), list):
            kept = []
            for c in record["changes"]:
                if isinstance(c, dict) and c.get("section") in NAME_FIELDS:
                    if c.get("rationale_key") == _REMOVED:
                        continue
                    c = {k: v for k, v in c.items() if k != "rejected"}
                    if declined:
                        c.update({k: _without(c.get(k), declined) for k in ("old_value", "new_value") if k in c})
                kept.append(c)
            record["changes"] = kept
        out.append(record)
    return out
