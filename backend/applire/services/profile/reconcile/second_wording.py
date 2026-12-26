# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING R2-12 (ADR-110 am. 2026-12-26, #889) — a person's CV in the other language
names the same entry in that language, and Applire keeps that wording by itself.

The merge model often treats the second wording as known and says nothing, so this
step does not depend on its ops. Two things must hold, else the question or a receipt
stays:

* FACTS (code): the document's entry fits exactly one stored entry, and that one no
  other entry of the document (:func:`matched_entries`);
* the small call says "the same name in the other language", one side German and one
  English (``decisions.judge_second_wordings``).

An alias this import wrote is a name the writers see, so it needs that yes too
(ruling N-1): on a "no" it goes and the person is asked, without a clear reply it goes
and a receipt names it. A question the person answered is not asked again.

Only name fields. A recorded wording never moves. What the person removed is not
added again. Everything lands in the import's one write, so its undo covers it."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from applire.schemas.profile import Conflict, FieldChange, ImportNotApplied, MasterProfileData
from applire.services.profile import names as _names
from applire.services.profile.reconcile import aliases as _aliases
from applire.services.profile.reconcile.dedupe import education_institution_is_same
from applire.services.profile.reconcile.op_receipt import entry_label, receipt

#: The receipt of a wording kept without a question; the import summary reads it.
KEPT = "names_second_kept"
#: The receipt of a mapping that went while the name stayed: the person's no.
REMOVED = "names_removed"

#: section -> the field that says WHERE; both sides must name the same place.
_PLACE = {
    "work_experience": "company",
    "volunteer_activities": "organization",
    "education": "institution",
    "certifications": "issuing_organization",
}


@dataclass
class Wording:
    section: str
    entry: Any
    field: str
    incoming: str
    source: Any  # the document's entry; None = not one the facts identify


def _text(entry: Any, field: str) -> str:
    return str(getattr(entry, field, None) or "").strip()


def _same_place(section: str, stored: Any, incoming: Any) -> bool:
    field = _PLACE[section]
    a, b = _text(stored, field), _text(incoming, field)
    return bool(a and b) and (
        _aliases.norm(b) in _aliases.names_of(stored, field, section) or education_institution_is_same(a, b)
    )


def _years_agree(stored: Any, incoming: Any) -> bool:
    pairs = [(_text(stored, f)[:4], _text(incoming, f)[:4]) for f in ("start_date", "end_date")]
    both = [(a, b) for a, b in pairs if a and b]
    return bool(both) and all(a == b for a, b in both)


def _same_entry(section: str, stored: Any, incoming: Any) -> bool:
    if section == "certifications":
        a, b = _text(stored, "credential_id"), _text(incoming, "credential_id")
        if a and b:
            return _aliases.norm(a) == _aliases.norm(b)
        a, b = _text(stored, "date_obtained"), _text(incoming, "date_obtained")
        return bool(a and b) and a[:4] == b[:4] and _same_place(section, stored, incoming)
    if not _same_place(section, stored, incoming):
        return False
    if section == "education":
        return _years_agree(stored, incoming)
    a, b = _text(stored, "start_date")[:7], _text(incoming, "start_date")[:7]
    return bool(a) and a == b


def matched_entries(
    existing: MasterProfileData, merged: MasterProfileData, incoming: MasterProfileData
) -> list[tuple[str, Any, Any]]:
    """``(section, stored entry in merged, document's entry)``: exactly one on each side,
    and the merge did not add the document's entry as one of its own."""
    out = []
    for section in _PLACE:
        held_ids = {e.id for e in getattr(existing, section)}
        stored = [e for e in getattr(merged, section) if e.id in held_ids]
        added = [e for e in getattr(merged, section) if e.id not in held_ids]
        theirs = list(getattr(incoming, section))
        for entry in theirs:
            fits = [s for s in stored if _same_entry(section, s, entry)]
            if (
                len(fits) == 1
                and sum(_same_entry(section, fits[0], other) for other in theirs) == 1
                and not any(_same_entry(section, a, entry) for a in added)
            ):
                out.append((section, fits[0], entry))
    return out


def refused_wording(profile: MasterProfileData, entity_id: str, field: str, wording: str) -> bool:
    """The person removed this wording from this name before, or decided against it:
    no import brings it back, neither as a language's name nor as an alias
    (``alias_writer``)."""
    history = profile.metadata.enrichment_history if profile.metadata else []
    return decided_against(profile, entity_id, field, wording) or any(
        c.rationale_key == REMOVED and c.entity_id == entity_id and c.field == field
        and isinstance(c.old_value, dict)
        and _aliases.norm(wording) in {_aliases.norm(v) for v in c.old_value.values()}
        for record in history for c in record.changes
    )


def decided_against(profile: MasterProfileData, entity_id: str, field: str, wording: str) -> bool:
    """The person answered a question about this name and did not take ``wording``, and
    the name they chose still stands (an edited name is asked about again)."""
    now = next(
        (getattr(e, field, None) for s, f in _names.NAME_FIELDS.items() if field in f
         for e in getattr(profile, s) if e.id == entity_id), None,
    )
    history = profile.metadata.enrichment_history if profile.metadata else []
    return any(
        c.entity_id == entity_id and c.field == field and c.rejected
        and _aliases.norm(c.new_value) == _aliases.norm(now)
        and _aliases.norm(wording) in {_aliases.norm(v) for v in c.rejected}
        for record in history for c in record.changes
    )


def _two_entries(profile: MasterProfileData, section: str, entity_id: str, field: str, wording: str) -> bool:
    """The person said this wording is ANOTHER entry of their own."""
    pairs = profile.metadata.separate_entry_pairs if profile.metadata else []
    others = {i for p in pairs if p.section == section and entity_id in p.ids for i in p.ids} - {entity_id}
    return any(
        e.id in others and _aliases.norm(getattr(e, field, None)) == _aliases.norm(wording)
        for e in getattr(profile, section)
    )


def _drop_answered(existing: MasterProfileData, applied: Any, source: str) -> None:
    """A name question the person has answered is not asked again; the document's other
    facts about that degree still arrive."""
    from applire.services.profile.reconcile.apply import take_incoming_degree

    queue, kept = list(applied.conflicts), []
    while queue:
        c = queue.pop(0)
        entry = None
        if _names.is_name_field(c.section, c.field) and isinstance(c.incoming_value, str):
            entry = next((e for e in getattr(applied.profile, c.section) if e.id == c.entity_id), None)
        if entry is None:
            kept.append(c)
        elif decided_against(existing, entry.id, c.field, c.incoming_value):
            take_incoming_degree(c, entry, source, queue, applied.changes)
        elif not _two_entries(existing, c.section, entry.id, c.field, c.incoming_value):
            kept.append(c)
    applied.conflicts[:] = kept


def same_place_name(field: str, section: str, stored: str, wording: str) -> bool:
    """Another way to write the same place ("Cargonaut" / "Cargonaut GmbH")."""
    return field == _PLACE.get(section) and education_institution_is_same(stored, wording)


def _new_aliases(existing: MasterProfileData, merged: MasterProfileData) -> list[Wording]:
    """The aliases THIS import wrote on a name of a stored entry. A role with its own
    start date is a further role of the position, not a name of this one."""
    out = []
    for section, fields in _aliases.ALIAS_FIELDS.items():
        if section not in _PLACE:
            continue
        held = {e.id: e for e in getattr(existing, section)}
        for entry in getattr(merged, section):
            old = held.get(entry.id)
            for field in fields if old is not None else ():
                before = {_aliases.norm(a) for a in getattr(old, fields[field]) or []}
                before |= {_aliases.norm(d.role) for d in getattr(entry, "dated_role_aliases", None) or []}
                out += [Wording(section, entry, field, a, None)
                        for a in getattr(entry, fields[field]) or [] if _aliases.norm(a) not in before]
    return out


def _take_alias_back(w: Wording, applied: Any) -> None:
    alias_field = _aliases.ALIAS_FIELDS[w.section][w.field]
    gone = _aliases.norm(w.incoming)
    setattr(w.entry, alias_field, [a for a in getattr(w.entry, alias_field) if _aliases.norm(a) != gone])
    applied.changes[:] = [
        c for c in applied.changes
        if not (c.section == w.section and c.field == alias_field and _aliases.norm(c.new_value) == gone)
    ]
    for m in applied.matched:
        if m.entity_id == w.entry.id and _aliases.norm(m.aliases_added.get(alias_field)) == gone:
            del m.aliases_added[alias_field]


def _question(w: Wording, verdict: dict[str, Any], source: str) -> Conflict:
    """Ruling N-1 — the dispute every other name question uses. A degree carries the
    document's entry, so each of its four answers writes what it says."""
    from applire.services.profile.reconcile.ops import UpsertEducation

    tags = {"existing": verdict.get("a"), "incoming": verdict.get("b")}
    whole = None
    if (w.section, w.field) == ("education", "degree") and w.source is not None:
        whole = {f: v for f in UpsertEducation.model_fields if (v := getattr(w.source, f, None))}
    return Conflict(
        section=w.section, field=w.field, entity_id=w.entry.id, existing_value=_text(w.entry, w.field),
        incoming_value=w.incoming, source=source, incoming_entry=whole,
        languages=tags if set(tags.values()) <= set(_names.LANGS) else None,
    )


def open_wordings(
    existing: MasterProfileData, merged: MasterProfileData, incoming: MasterProfileData
) -> list[Wording]:
    """Every name the document writes differently for an entry the facts identify.
    A wording that says no more than the stored one ("Master" / "Master Informatik")
    is nothing new."""
    from applire.services.profile.reconcile.apply import _words

    out = []
    for section, stored, entry in matched_entries(existing, merged, incoming):
        for field in _names.NAME_FIELDS[section]:
            ours, theirs = _text(stored, field), _text(entry, field)
            if not ours or not theirs or _words(theirs) <= _words(ours) or _names.same_spelling(ours, theirs):
                continue
            w = Wording(section, stored, field, theirs, entry)
            if not _names.is_recorded_name(stored, field, theirs) and not refused_wording(existing, stored.id, field, theirs):
                out.append(w)
    return out


def _same_name(verdict: dict[str, Any] | None) -> bool:
    """A clear yes: the same name, one side German and one English."""
    return bool(verdict) and verdict.get("same") is True and {verdict.get("a"), verdict.get("b")} == set(_names.LANGS)


def _pair(w: Wording, verdict: dict[str, Any] | None) -> dict[str, str] | None:
    """The mapping to store, or ``None``: not the same name, not one German and one
    English side, or a recorded wording would have to move."""
    if not _same_name(verdict):
        return None
    ours_in, theirs_in = verdict.get("a"), verdict.get("b")
    want = {ours_in: _text(w.entry, w.field), theirs_in: w.incoming}
    held = _names.recorded(w.entry, w.field)
    if any(_aliases.norm(want[k]) != _aliases.norm(v) for k, v in held.items()):
        return None
    return want


def _only_about_the_name(conflict: Conflict, entry: Any, settled: set[str]) -> bool:
    """A degree question may carry the document's whole entry. It goes only when nothing
    else in it differs: another date, grade or name is still for the person."""
    from applire.services.profile.reconcile.apply import _is_empty, _norm

    for field, value in (conflict.incoming_entry or {}).items():
        held = getattr(entry, field, None)
        if field in settled or isinstance(value, list) or _is_empty(value) or _is_empty(held):
            continue
        if _norm(value) != _norm(held):
            return False
    return True


async def keep_second_wordings(
    existing: MasterProfileData, incoming: MasterProfileData, applied: Any, provider: Any, source: str
) -> list[tuple[ImportNotApplied, Wording]]:
    """Mutates ``applied`` (profile, changes, conflicts); returns the receipts of the
    wordings that were neither kept nor asked about, each with its wording."""
    from applire.services.profile.decisions import judge_second_wordings
    from applire.services.profile.reconcile.apply import _words, take_incoming_degree

    _drop_answered(existing, applied, source)

    def key(w: Wording) -> tuple:
        return w.entry.id, w.field, _aliases.norm(w.incoming)

    found = open_wordings(existing, applied.profile, incoming)
    keepable = {key(w) for w in found}
    written = {key(w): w for w in _new_aliases(existing, applied.profile)}
    for k, w in written.items():
        ours = _text(w.entry, w.field)
        if refused_wording(existing, w.entry.id, w.field, w.incoming) or _two_entries(
            existing, w.section, w.entry.id, w.field, w.incoming
        ):
            _take_alias_back(w, applied)
        elif k in keepable or _names.same_spelling(ours, w.incoming) or _names.is_recorded_name(w.entry, w.field, w.incoming):
            continue
        elif w.field != _PLACE[w.section] and _words(w.incoming) <= _words(ours):
            _take_alias_back(w, applied)  # "Stationsleitung" beside "Stellvertretende Stationsleitung"
        elif not same_place_name(w.field, w.section, ours, w.incoming):
            found.append(w)
    if not found:
        return []
    verdicts = await judge_second_wordings(
        provider, [(w.section, w.field, _text(w.entry, w.field), w.incoming) for w in found]
    )
    pairs = [_pair(w, verdicts.get(i)) if key(w) in keepable else None for i, w in enumerate(found)]
    parked = applied.profile.metadata.pending_conflicts if applied.profile.metadata else []
    receipts = []
    for i, (w, pair) in enumerate(zip(found, pairs)):
        asked = [
            c for c in (*applied.conflicts, *parked)
            if not c.resolved and c.entity_id == w.entry.id and c.field == w.field
            and _aliases.norm(c.incoming_value) == _aliases.norm(w.incoming)
        ]
        settled = {o.field for o, p in zip(found, pairs) if p and o.entry is w.entry}
        if pair is None or not all(_only_about_the_name(c, w.entry, settled) for c in asked):
            # RULING N-1: without a clear yes no writer may see it as a name of this entry.
            unsure = key(w) in written and not _same_name(verdicts.get(i)) and not same_place_name(
                w.field, w.section, _text(w.entry, w.field), w.incoming
            )
            if unsure:
                _take_alias_back(w, applied)
            if asked:
                continue
            if unsure and (verdicts.get(i) or {}).get("same") is False:
                applied.conflicts.append(_question(w, verdicts[i], source))
                continue
            known = _aliases.alias_hit(w.entry, w.field, w.section, w.incoming)
            # A place that now stands nowhere is named by ``name_receipts``.
            if not known and w.field != _PLACE[w.section]:
                item = receipt(w.section, entry_label(w.section, w.entry), w.incoming, "field_populated")
                receipts.append((item, w))
            continue
        stored = _text(w.entry, w.field)
        _names.set_names(w.entry, w.section, w.field, pair, getattr(applied.profile, w.section))
        applied.changes.append(FieldChange(
            section=w.section, field=w.field, action="updated", old_value=stored, new_value=dict(pair),
            rationale=f"The same {w.field} in the other language, taken from the second CV.",
            rationale_key=KEPT, entity_id=w.entry.id,
        ))
        answered = {c.conflict_id for c in asked}
        for items in (applied.conflicts, parked):
            items[:] = [c for c in items if c.conflict_id not in answered]
        for c in asked:
            take_incoming_degree(c, w.entry, source, applied.conflicts, applied.changes)
    return receipts


def _said(item: ImportNotApplied) -> tuple:
    """Section, stored entry and the wording itself ("degree = X" says X)."""
    return item.section, item.entry_label, _aliases.norm(item.label.split(" = ", 1)[-1])


def drop_taken(
    items: list[ImportNotApplied], changes: list[FieldChange], profile: MasterProfileData
) -> list[ImportNotApplied]:
    """An op's receipt for a wording that was kept after all says nothing any more."""
    labels = {(s, e.id): entry_label(s, e) for s in _PLACE for e in getattr(profile, s)}
    kept = {
        (c.section, labels.get((c.section, c.entity_id)), _aliases.norm(v))
        for c in changes if c.rationale_key == KEPT for v in c.new_value.values()
    }
    return [i for i in items if i.reason != "field_populated" or _said(i) not in kept]


def not_said(
    unkept: list[tuple[ImportNotApplied, Wording]], op_receipts: list[ImportNotApplied], listed: list[ImportNotApplied]
) -> list[ImportNotApplied]:
    """The receipts no op already left for the same stored entry, and whose document
    entry the witness does not list by this very name."""
    from applire.services.profile.reconcile.import_witness import WITNESS_KEYS, _format_label

    said = {_said(i) for i in op_receipts}
    whole = {(i.section, i.label) for i in listed}
    return [
        i for i, w in unkept
        if _said(i) not in said
        and not (
            w.source is not None and w.field in WITNESS_KEYS[w.section]
            and (w.section, _format_label(w.source, WITNESS_KEYS[w.section])) in whole
        )
    ]


def record_removals(before: MasterProfileData, after: MasterProfileData) -> list[FieldChange]:
    """The last step of a batch: a wording that is gone while its name stayed was taken
    away by the person. :func:`open_wordings` reads this receipt at the next import."""
    out = []
    for section, fields in _names.NAME_FIELDS.items():
        held = {e.id: e for e in getattr(before, section, None) or []}
        for entry in getattr(after, section, None) or []:
            old = held.get(entry.id)
            for field in fields if old is not None else ():
                if getattr(old, field, None) != getattr(entry, field, None):
                    continue  # a rename; ``settle_renames`` receipts it
                now = _names.recorded(entry, field).values()
                gone = {k: v for k, v in _names.recorded(old, field).items()
                        if _aliases.norm(v) not in {_aliases.norm(n) for n in now}}
                if gone:
                    out.append(FieldChange(
                        section=section, field=field, action="removed", old_value=gone, new_value=None,
                        rationale="The name in the other language was removed.",
                        rationale_key=REMOVED, entity_id=entry.id,
                    ))
    return out
