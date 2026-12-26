# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""RULING N-2 (ADR-110 am. 2026-12-26, #889) — no name of a second CV is lost silently.

The merge model often treats an entry as known although code cannot confirm it by facts
(a translated school, another end year). Nothing is kept by itself there. But a name of
that entry that now stands nowhere, neither as a name nor in a question nor in a
receipt, gets a receipt. Strings are compared, nothing is judged."""
from __future__ import annotations

import re
from typing import Any, Iterable, Sequence

from applire.schemas.profile import Conflict, ImportNotApplied, MasterProfileData
from applire.services.profile import names as _names
from applire.services.profile.reconcile import aliases as _aliases
from applire.services.profile.reconcile.dedupe import (
    classify_certification_dupe,
    classify_education_dupe,
    classify_engagement_dupe,
)
from applire.services.profile.reconcile.op_receipt import entry_label, receipt
from applire.services.profile.reconcile.second_wording import (
    _PLACE,
    _said,
    _same_entry,
    _text,
    _years_agree,
    refused_wording,
    same_place_name,
)


def _start(entry: Any) -> str:
    return _text(entry, "start_date")[:7]


def _is_added(section: str, entry: Any, added: Sequence[Any], theirs: Sequence[Any]) -> bool:
    """The merge added this document entry as its own: its name, or its place and dates
    when no other entry of the document is the one that was added there."""
    def shares(a: Any, b: Any, fields: Iterable[str]) -> bool:
        return any(_text(a, f) and _aliases.norm(_text(a, f)) == _aliases.norm(_text(b, f)) for f in fields)

    if section in ("projects", "certifications"):
        return any(shares(entry, a, ("name",)) for a in added)
    place = _PLACE[section]
    own = [f for f in _names.NAME_FIELDS[section] if f != place]
    return any(
        (_years_agree(a, entry) or _start(a) == _start(entry))
        and (shares(entry, a, own)
             or (shares(entry, a, (place,)) and not any(shares(o, a, own) for o in theirs if o is not entry)))
        for a in added
    )


def _by_name(section: str, entry: Any, stored: list[Any]) -> Any | None:
    """The merge's own near-duplicate instruments, as its applier uses them."""
    def get(field: str):
        return lambda e: getattr(e, field, None)

    if section == "education":
        return classify_education_dupe(
            institution=entry.institution, degree=entry.degree, start_date=entry.start_date, end_date=entry.end_date,
            existing=stored, institution_getter=get("institution"), degree_getter=get("degree"),
            start_date_getter=get("start_date"), end_date_getter=get("end_date"),
        ).match
    if section == "certifications":
        return classify_certification_dupe(
            name=entry.name, issuing_organization=entry.issuing_organization, credential_id=entry.credential_id,
            existing=stored, name_getter=get("name"), org_getter=get("issuing_organization"),
            credential_id_getter=get("credential_id"),
        ).match
    org = _PLACE.get(section, "name")
    return classify_engagement_dupe(
        org=getattr(entry, org), role=entry.role, start_date=entry.start_date, existing=stored, org_getter=get(org),
    ).match


def _carrier(section: str, entry: Any, stored: list[Any], theirs: list[Any], ops: Sequence[Any]) -> Any | None:
    """The stored entry the merge took ``entry`` for; ``None`` when that is not certain."""
    from applire.services.profile.reconcile.import_witness import match_existing_bindings

    for own in stored:  # one that holds every name of it, among two the person keeps apart
        if all(_aliases.norm(_text(entry, f)) in {"", *_aliases.names_of(own, f, section)}
               for f in _names.NAME_FIELDS[section]) and _start(own) == _start(entry):
            return own
    if section in _PLACE:
        fits = [s for s in stored if _same_entry(section, s, entry)]
        if len(fits) == 1 and sum(_same_entry(section, fits[0], o) for o in theirs) == 1:
            return fits[0]
    for _op, target, bound in match_existing_bindings(section, theirs, stored, ops):
        if bound is entry:
            return target
    by_id = {e.id: e for e in stored}
    for op in ops:
        target = by_id.get(getattr(op, "target", None))
        if target is not None and _start(op) in ("", _start(entry)) and any(
            _text(entry, f) and _aliases.norm(getattr(op, f, None)) == _aliases.norm(_text(entry, f))
            for f in _names.NAME_FIELDS[section]
        ):
            return target
    return _by_name(section, entry, stored)


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield _aliases.norm(value)
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def _stands(section: str, entry: Any, field: str, wording: str) -> bool:
    """``entry`` holds this name, or one that says at least as much. A degree and its
    subject count together ("Master Informatik" split into two fields). A certificate's
    name that only stands in brackets behind the stored one ("Reanimation (Advanced Life
    Support)") is a name of its own: no document prints it alone."""
    from applire.services.profile.reconcile.apply import _words

    names = _aliases.names_of(entry, field, section)
    if section == "certifications":
        names = {re.sub(r"\s*\([^)]*\)", "", n) if "(" in n and not _names.same_spelling(n, wording) else n for n in names}
    if section == "education" and field in ("degree", "field"):
        names = names | {f"{_text(entry, 'degree')} {_text(entry, 'field')}"}
    return any(
        _words(wording) <= _words(n) or _names.same_spelling(n, wording) or same_place_name(field, section, n, wording)
        for n in names
    )


def names_left_out(
    existing: MasterProfileData, merged: MasterProfileData, incoming: MasterProfileData, ops: Sequence[Any],
    receipts: list[ImportNotApplied], conflicts: Sequence[Conflict], confirmations: Sequence[Any],
) -> list[ImportNotApplied]:
    from applire.services.profile.reconcile.import_witness import WITNESS_KEYS, _format_label

    meta = merged.metadata
    open_conflicts = [c for c in (*conflicts, *(meta.pending_conflicts if meta else ())) if not c.resolved]
    asked = {
        s for c in (*confirmations, *(meta.pending_confirmations if meta else ()))
        if not c.resolved for s in _strings(c.context)
    }
    said = {_said(i) for i in receipts}
    whole = {(i.section, i.label) for i in receipts if i.reason == "no_op_carried_entry"}

    def in_question(section: str, carrier: Any, field: str, wording: str) -> bool:
        wanted = _aliases.norm(wording)
        return wanted in asked or any(
            c.section == section and (carrier is None or c.entity_id == carrier.id)
            and ((c.field == field and _aliases.norm(c.incoming_value) == wanted)
                 or _aliases.norm((c.incoming_entry or {}).get(field)) == wanted)
            for c in open_conflicts
        )

    out: list[ImportNotApplied] = []
    for section, fields in _names.NAME_FIELDS.items():
        held = {e.id for e in getattr(existing, section)}
        stored = [e for e in getattr(merged, section) if e.id in held]
        added = [e for e in getattr(merged, section) if e.id not in held]
        theirs = list(getattr(incoming, section))
        keys = WITNESS_KEYS[section]
        for entry in theirs if stored else ():
            if _is_added(section, entry, added, theirs):
                continue
            listed = (section, _format_label(entry, keys)) in whole
            carrier = _carrier(section, entry, stored, theirs, ops)
            if carrier is None and listed:
                continue  # named as a whole, and taken for no stored entry
            for field in fields:
                wording = _text(entry, field)
                if (
                    not wording or (listed and field in keys)
                    or any(_stands(section, e, field, wording) for e in ([carrier] if carrier else [*stored, *added]))
                    or (carrier is not None and refused_wording(existing, carrier.id, field, wording))
                    or in_question(section, carrier, field, wording)
                ):
                    continue
                item = receipt(section, entry_label(section, carrier) if carrier else "", wording, "field_populated")
                if _said(item) not in said:
                    said.add(_said(item))
                    out.append(item)
    return out
