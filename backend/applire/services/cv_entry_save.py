# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A certificate or degree edited in a CV and saved to the profile too (RULING N-3,
ADR-110 am. 2026-12-26). Pure: :func:`plan` says what the profile entry becomes, all of
the edit or nothing.

The CV shows one wording of a name; the entry may record two. So a changed name is read
together with what else changed:

* still a recorded wording: the name stays, the other fields are saved;
* only the name: a correction of the wording in the CV's language, the other one stays;
* the name AND a field that says which certificate or degree it is (issuer, school,
  dates): another one. The entry is replaced and nothing of the old one stays that the
  edited text does not hold (:data:`DETAILS`, the old names; RULING N-3c). A replaced
  certificate gets an id of its own, so no pin and no other CV takes it for the old one.

Every save starts from the entry as it was before this CV's earlier saves of it
(:func:`_take_back`, read from the profile's own history). So the order of two saves
does not matter, and entering the generated text again restores everything.

That holds while nobody else changed the entry (RULING N-3d). Once somebody did, on the
profile page, from another CV or by an import, the entry as stored is the base, and only
what differs from the text this CV saved last is applied. An entry that was replaced
elsewhere is not the one in this text any more: nothing is written.
"""
from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field as dc_field
from typing import Any, Sequence

from applire.schemas.profile import normalise_partial_date
from applire.services.profile import names as _names
from applire.services.profile.names import KEEP, KEY, LANGS, same_spelling
from applire.services.profile.reconcile import aliases as _aliases
from applire.services.profile.reconcile.ops import ReplaceSection, SetNameWordings

SECTION = {"certification": "certifications", "education": "education"}
#: Beside the name: what tells one certificate or degree from another.
IDENTITY = {
    "certification": ("issuing_organization", "date_obtained"),
    "education": ("institution", "start_date", "end_date"),
}
#: Beside the fields of the edited line: what describes the entry and goes with it when
#: it is replaced. A field of the model that is in neither place is named, with the
#: reason, in ``test_r2_section_save_names_n3.py``.
DETAILS = {
    "certification": ("expiry_date", "credential_id", "credential_url"),
    "education": ("grade", "thesis_title", "relevant_coursework", "bullets"),
}
#: In :attr:`EntrySave.removed`: the old name's other wordings and aliases.
OTHER_NAMES = "other_names"
_DATES = frozenset({"start_date", "end_date", "date_obtained", "expiry_date"})


@dataclass(frozen=True)
class EntrySave:
    #: saved | unchanged | no_entry | no_name
    status: str
    section: str = ""
    rows: list[dict[str, Any]] = dc_field(default_factory=list)
    #: Applied after ``rows`` in the same write.
    ops: list[Any] = dc_field(default_factory=list)
    #: Another certificate or degree took the entry's place.
    replaced: bool = False
    #: What went with the old one, for the person: names of ``DETAILS``, ``OTHER_NAMES``.
    removed: list[str] = dc_field(default_factory=list)
    #: Changed elsewhere since this CV's last save and left so, though the text differs.
    newer: list[str] = dc_field(default_factory=list)


def save_key(cv_id: object, kind: str, index: int, entry_id: str | None) -> str:
    """What the profile's history calls the saves of one entry of one CV. A certificate's
    position moves when another one is added or taken back; its id does not."""
    return f"{cv_id}:{kind}:{entry_id or index}"


def _lost(old: object, new: object) -> bool:
    """Something of ``old`` is not in ``new`` any more."""
    if isinstance(old, list):
        return any(x not in (new or []) for x in old)
    return bool(old) and not new


def _same(a: object, b: object) -> bool:
    return _aliases.norm(a) == _aliases.norm(b)


def _map_after(record: Any, new: dict[str, Any], field: str) -> dict[str, str]:
    """The wordings of ``field`` once ``record`` was written. The entry in the record is
    the one before the batch's last step, which its other changes tell."""
    pair = _names.recorded(new, field)
    for c in record.changes:
        if c.entity_id != new.get("id") or c.field != field:
            continue
        if c.rationale_key == "names_set":
            pair = dict(c.new_value or {})
        elif c.rationale_key == "names_wording_removed":
            pair = {k: v for k, v in pair.items() if not _same(v, c.old_value)}
        elif c.rationale_key == "names_removed":
            pair = {k: v for k, v in pair.items() if k not in (c.old_value or {})}
    return pair


@dataclass(frozen=True)
class _Save:
    """One earlier save of this entry from this CV: the entry before and after it."""

    record: Any
    old: dict[str, Any]
    new: dict[str, Any]
    #: False: only a wording was corrected; such a record names no other field, so the
    #: rest of ``old`` and ``new`` comes from its neighbours, without the aliases.
    full: bool = True

    def worded(self, field: str) -> bool:
        return any(c.field == field and c.rationale_key == "names_set" for c in self.record.changes)

    def changed(self, field: str) -> bool:
        return not _equal(field, self.old.get(field), self.new.get(field)) or (
            _names.recorded(self.new, field) != _names.recorded(self.old, field)
        )


def _settled(record: Any, new: dict[str, Any], section: str) -> dict[str, Any]:
    """``new`` with the wordings the entry really had once ``record`` was written."""
    return {**new, KEY: {f: p for f in _names.NAME_FIELDS[section] if (p := _map_after(record, new, f))}}


def _states(record: Any, section: str, side: str) -> list[dict[str, Any]]:
    """The entries of ``section`` a record holds whole, ``old_value`` or ``new_value``."""
    values = [getattr(c, side) for c in record.changes if c.section == section and not c.entity_id]
    return [v for v in values if isinstance(v, dict) and v.get("id")]


def _our_saves(history: Sequence[Any], key: str, section: str) -> list[_Save]:
    """Every save under ``key``, oldest first."""
    out = []
    for at, record in enumerate(history):
        if record.source_session_id != key:
            continue
        old, new = (next(iter(_states(record, section, side)), None) for side in ("old_value", "new_value"))
        if old and new:
            out.append(_Save(record, old, _settled(record, new, section)))
            continue
        names = [c for c in record.changes if c.section == section and c.rationale_key == "names_set"]
        if not names:
            continue
        entry_id = names[0].entity_id
        near = [*(s for r in history[at + 1:] for s in _states(r, section, "old_value")),
                *(_settled(r, s, section) for r in reversed(history[:at]) for s in _states(r, section, "new_value"))]
        rest = next((s for s in near if s["id"] == entry_id), {"id": entry_id})
        rest = {k: v for k, v in rest.items() if k not in _aliases.ALIAS_FIELDS.get(section, {}).values()}
        old, new = ({**rest, KEY: {**(rest.get(KEY) or {}), **{c.field: dict(getattr(c, side) or {}) for c in names}}}
                    for side in ("old_value", "new_value"))
        out.append(_Save(record, old, new, full=False))
    return out


def _equal(field: str, a: object, b: object) -> bool:
    """One stored value and another; an empty field may be left out of an entry."""
    if field in _DATES:
        a, b = (normalise_partial_date(x) or x for x in (a, b))
    return (a or None) == (b or None)


def _wordings(entry: dict[str, Any], field: str) -> list[str]:
    return [w for w in (entry.get(field), *_names.recorded(entry, field).values()) if w]


def _another(kind: str, a: dict[str, Any], b: dict[str, Any]) -> bool:
    """The rule of a replacement, between two states of one stored entry: no name in
    common, and the issuer, school or a date is another one too."""
    section = SECTION[kind]

    def differs(f: str) -> bool:
        if f in _DATES:
            return not _equal(f, a.get(f), b.get(f))
        left, right = _wordings(a, f), _wordings(b, f)
        return bool(left or right) and not any(same_spelling(x, y) for x in left for y in right)

    return differs(_names.NAME_FIELDS[section][0]) and any(differs(f) for f in IDENTITY[kind])


def _left_as(save: _Save, row: dict[str, Any], held: dict[str, list[str]], section: str) -> bool:
    """``row`` is exactly what ``save`` left: every field, wording and alias."""
    old, new = save.old, save.new
    names = [f for f in _names.NAME_FIELDS[section] if f in new or save.worded(f)]
    if any(not _equal(f, row.get(f), new.get(f)) for f in {*new, *old} - {"id", KEY, *held}):
        return False
    said = {_aliases.norm(w) for e in (old, new) for f in names for w in _wordings(e, f)}
    for f in names:
        after, now = ({k: _aliases.norm(v) for k, v in p.items()} for p in (_names.recorded(new, f), _names.recorded(row, f)))
        if after != now:
            return False
    for a, values in held.items() if save.full else ():
        left = {_aliases.norm(x) for x in new.get(a) or []}
        # A wording comes and goes as an alias with its name; that is the same save.
        if (left ^ {_aliases.norm(x) for x in values}) - said:
            return False
    return True


def _take_back(row: dict[str, Any], saves: list[_Save], kind: str, all_bullets: bool) -> tuple[dict[str, list[str]], int]:
    """Take this CV's saves out of ``row``, latest first, each as a whole or not at all
    (RULING N-3d): the first one that is not as it was left stays, with every earlier one.
    Returns the aliases that come back, per name field, and how many saves stay.
    Without ``all_bullets`` the bullets a save added to this same entry stay in it."""
    section = SECTION[kind]
    alias_fields = _aliases.ALIAS_FIELDS.get(section, {})
    held = {a: list(row.get(a) or []) for a in alias_fields.values()}
    bullets: list[str] | None = None
    stay = len(saves)
    while stay and _left_as(saves[stay - 1], row, held, section):
        stay -= 1
        old, new = saves[stay].old, saves[stay].new
        if _another(kind, old, new):
            bullets = None  # they came with the other entry and go with it
        elif not all_bullets and bullets is None and new.get("bullets"):
            bullets = list(new["bullets"])
        for f in {*new, *old} - {"id", KEY, *held}:
            if f in old:
                row[f] = old[f]
            else:
                row.pop(f)
        if saves[stay].full:
            held = {a: list(old.get(a) or []) for a in held}
        row["id"] = old["id"]
        row[KEY] = {f: p for f in _names.NAME_FIELDS[section]
                    if (p := _names.recorded(old if f in old or saves[stay].worded(f) else row, f))}
    if bullets is not None:
        row["bullets"] = bullets
    back = {f: [x for x in held[a] if x not in (row.get(a) or [])] for f, a in alias_fields.items()}
    return {f: v for f, v in back.items() if v}, stay


def _unchanged(field: str, typed: object, text: object) -> bool:
    return _equal(field, typed, text) if field in _DATES else _same(typed, text) and str(typed or "") == str(text or "")


def _state_of(history: Sequence[Any], section: str, entry_id: str, text: dict[str, Any]) -> dict[str, Any] | None:
    """The last recorded state of the entry that still had the name in ``text``."""
    primary = _names.NAME_FIELDS[section][0]
    states = (s for r in reversed(history) for s in _states(r, section, "old_value") if s["id"] == entry_id)
    return next((s for s in states if any(_same(text.get(primary), w) for w in _wordings(s, primary))), None)


def _said_last(
    saves: list[_Save], fields: Sequence[str], before: dict[str, Any], lang: str
) -> dict[str, list[Any]]:
    """What this CV's text said after its last save, per field. Where the record does not
    tell the wording apart, every one it may have been: none of them counts as typed."""
    out: dict[str, list[Any]] = {f: [before.get(f) or ""] for f in fields}
    for f in fields if saves else ():
        left = saves[-1].new
        if saves[-1].changed(f):
            out[f] = [_names.recorded(left, f).get(lang) or left.get(f) or ""]
        elif any(s.changed(f) for s in saves):
            out[f] = _wordings(left, f) or [""]
        else:
            out[f] += _wordings(left, f)
    return out


def _corrected(main: str, pair: dict[str, str], lang: str, wording: str) -> tuple[str, dict[str, str]]:
    """The name in ``lang`` becomes ``wording``; the other language's stays."""
    other = LANGS[1 - LANGS.index(lang)]
    shown = pair.get(lang)
    is_main = _same(shown, main) if shown else not _same(main, pair.get(other))
    out = {**pair, lang: wording}
    if other not in out and not is_main:
        out[other] = main
    return (wording if is_main else main), out


def plan(
    kind: str,
    fields: dict[str, Any],
    before: dict[str, Any],
    *,
    rows: list[dict[str, Any]],
    target_id: str | None,
    lang: str,
    history: Sequence[Any] = (),
    key: str = "",
) -> EntrySave:
    """``fields``: the entry as typed; ``before``: as this CV printed it at first;
    ``rows``: the profile's section as stored; ``target_id``: the entry it came from."""
    section = SECTION[kind]
    primary, name_fields = _names.NAME_FIELDS[section][0], _names.NAME_FIELDS[section]
    saves = _our_saves(history, key, section) if key else []
    current_id = saves[-1].new.get("id") if saves else target_id
    at = next((i for i, r in enumerate(rows) if current_id and r.get("id") == current_id), None)
    if at is None:
        return EntrySave("no_entry")
    if not fields.get(primary):
        return EntrySave("no_name")
    lang = lang if lang in LANGS else "de"
    stored = rows[at]
    row = copy.deepcopy(stored)
    line_fields = [f for f in fields if f != "bullets"]
    row[KEY] = dict(row.get(KEY) or {})
    # One line without a line break leaves the bullets alone, unless it is the generated
    # text again (``cv_section_editor.parse_entry_line``).
    aliases, stay = _take_back(row, saves, kind, "bullets" in fields or fields == before)
    mapping = dict(row[KEY])
    same_name = any(_same(fields[primary], w) for w in _wordings(row, primary))
    last = _said_last(saves[:stay], line_fields, before, lang)
    said_bullets, own_bullets = list(before.get("bullets") or []), []
    for save in saves[:stay]:
        now = save.new.get("bullets") or []
        said_bullets += now
        own_bullets += [b for b in now if b not in (save.old.get("bullets") or [])]
    left = saves[stay - 1].new if stay else None if saves else _state_of(history, section, stored["id"], before)
    if left and not same_name and _another(kind, left, row):
        return EntrySave("no_entry")

    changed = {f: fields[f] for f in line_fields if f in row and not any(_unchanged(f, fields[f], t) for t in last[f])}
    if same_name:  # a fact the stored entry holds already makes it no other entry
        changed = {f: v for f, v in changed.items() if not _unchanged(f, v, row.get(f))}
    for f in list(changed):  # still one of the recorded wordings: the name stays
        if mapping.get(f) and any(_same(changed[f], w) for w in (row.get(f), *mapping[f].values())):
            del changed[f]
    respelled = {f for f in changed if f in name_fields and same_spelling(changed[f], last[f][0])}
    telling = [f for f in IDENTITY[kind] if f in changed and f not in respelled]
    renamed = primary in changed and primary not in respelled
    if renamed and telling:
        telling.append(primary)
    # Two facts that say which one it is, a name among them: another certificate or degree.
    replaced = len(telling) > 1 and any(f in name_fields for f in telling)
    if replaced and renamed:  # another one: every field is the text's
        changed |= {f: fields[f] for f in line_fields if f in row and f not in changed
                    and not any(_unchanged(f, fields[f], w) for w in _wordings(row, f) or [""])}
    kept: list[str] = []
    for f, value in changed.items():
        pair = mapping.get(f) if f in name_fields else None
        another = f not in respelled and any(o != f for o in telling)
        if not pair or not value or another:
            row[f] = value or None if f in _DATES else value
            if pair:
                mapping.pop(f)
                aliases.pop(f, None)
        else:
            row[f], mapping[f] = _corrected(str(row.get(f) or ""), pair, lang, value)
    if kind == "certification" and renamed and replaced:
        row["id"] = stored["id"] if stored["id"] != row["id"] else str(uuid.uuid4())

    alias_fields = {f: a for f, a in _aliases.ALIAS_FIELDS.get(section, {}).items() if row.get(a) or aliases.get(f)}
    if replaced:
        for f in DETAILS[kind]:  # what the edited text holds is the person's word
            typed = fields.get(f) or None
            if f == "bullets":
                row.pop(f, None)
                if typed:
                    row[f] = list(typed)
            else:
                row[f] = [] if isinstance(row.get(f), list) else typed
            mapping.pop(f, None)
        for f in {*telling, *(changed if renamed else ())}:
            aliases.pop(f, None)
            if f in alias_fields:
                row.pop(alias_fields.pop(f), None)
    elif kind == "education":  # added, never replaced: the CV shows only some of them
        typed = fields.get("bullets")
        held = [b for b in row.get("bullets") or [] if typed is None or b in typed or b not in own_bullets]
        new = [b for b in typed or [] if b not in said_bullets and b not in held]
        if new or "bullets" in row:
            row["bullets"] = [*held, *new]

    for f, a in alias_fields.items():
        row[a] = [*(row.get(a) or []), *(x for x in aliases.get(f, []) if x not in (row.get(a) or []))]

    ops = []
    stored_map = stored.get(KEY) or {}
    same_entry = row["id"] == stored["id"]
    for f in name_fields:
        pair = mapping.get(f)
        if aliases.get(f) and not pair:
            ops.append(SetNameWordings(section=section, entry_id=row["id"], field=f, aliases=aliases[f]))
        if pair:
            kept.append(f)
            if len(pair) == 2 and not same_spelling(*pair.values()) and (
                pair != _names.recorded(stored, f) or not _same(row.get(f), stored.get(f))
            ):
                ops.append(SetNameWordings(section=section, entry_id=row["id"], field=f, pair=pair, aliases=aliases.get(f, [])))
        elif same_entry and stored_map.get(f):
            mapping[f] = stored_map[f]  # goes with the old name, receipted (names.settle_renames)
    row[KEY] = mapping
    if not mapping:
        row.pop(KEY)
    newer = [
        f for f in line_fields if stay and f in row
        and not any(_unchanged(f, fields[f], w) for w in (_wordings({**row, KEY: mapping}, f) or [""]))
    ]
    ours = [b for save in saves[:stay] for b in save.new.get("bullets") or []]
    if not replaced and any(b in ours and b not in (row.get("bullets") or []) for b in fields.get("bullets") or []):
        newer.append("bullets")
    if row == stored:
        return EntrySave("unchanged", newer=newer)
    removed = [f for f in DETAILS[kind] if _lost(stored.get(f), row.get(f))] if replaced else []
    if replaced and (
        any(_lost(stored.get(a), row.get(a)) for a in _aliases.ALIAS_FIELDS.get(section, {}).values())
        or any(f in stored_map and f not in kept and f not in DETAILS[kind] for f in name_fields)
    ):
        removed.append(OTHER_NAMES)
    if kept:
        row[KEEP] = kept
    done = [*rows[:at], row, *rows[at + 1:]]
    if same_entry:
        return EntrySave("saved", section, done, ops, replaced, removed, newer)
    # Out first, then in: in one step the section door would give an entry of the same
    # name the old id back, and with it the old wordings and every pin.
    return EntrySave("saved", section, [*rows[:at], *rows[at + 1:]], [ReplaceSection(section=section, value=done), *ops], replaced, removed)
