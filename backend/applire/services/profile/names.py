# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One wording per document language — ADR-110 (#889).

A person's two CVs name one thing in German and in English. An *alias*
(``reconcile/aliases.py``) records a second name without a language; the mapping
here, ``names_by_language`` on an entry, records which wording belongs in which
document. Only the person sets it: by answering a dispute with "the same, just in
two languages" (``ResolveField(resolution="same")``), by swapping it, or in the
certificate editor. No model op can write it.

Three things live here because every reader must agree on them (ADR-066):

* :data:`NAME_FIELDS` — the fields that hold a name, a title or a degree. A date,
  a figure, a level or a bullet is never in it, so "the same" is never offered there.
* :func:`is_recorded_name` — the test at every place that raises a dispute; the
  reason a question answered once does not come back.
* :func:`for_document` — the writers' view of the profile: a mapped field holds the
  wording of the document's language, and the other language's wording is not in view.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Iterable, Mapping, Sequence

from applire.content_log import content_logger
from applire.services.profile.reconcile import aliases as _aliases

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

LANGS: tuple[str, str] = ("de", "en")
KEY = "names_by_language"
#: On the :func:`for_document` view only, never stored and never in a prompt
#: (``prompt_view.PROMPT_EXCLUDED_TOP_LEVEL_KEYS``): ``{entry id: [fields]}`` whose
#: value IS the person's wording for this language, so nobody translates it.
WORDINGS = "wordings_for_document"

#: section -> its fields that hold a name, a title or a degree.
NAME_FIELDS: dict[str, tuple[str, ...]] = {
    "work_experience": ("role", "company"),
    "volunteer_activities": ("role", "organization"),
    "projects": ("name", "role"),
    "education": ("degree", "field", "institution", "thesis_title"),  # thesis: ruling D-1
    "certifications": ("name", "issuing_organization"),
}


def is_name_field(section: str | None, field: str | None) -> bool:
    return (field or "") in NAME_FIELDS.get(section or "", ())


def _get(entry: Any, key: str) -> Any:
    return entry.get(key) if isinstance(entry, Mapping) else getattr(entry, key, None)


def recorded(entry: Any, field: str) -> dict[str, str]:
    """``{"de": …, "en": …}`` (either may be missing) of one field."""
    by_field = _get(entry, KEY)
    pair = by_field.get(field) if isinstance(by_field, Mapping) else None
    if not isinstance(pair, Mapping):
        return {}
    return {k: v for k, v in pair.items() if k in LANGS and isinstance(v, str) and v.strip()}


def is_recorded_name(entry: Any, field: str, value: object) -> bool:
    """``value`` is a wording the person recorded for this field, in any language."""
    wanted = _aliases.norm(value)
    return bool(wanted) and wanted in {_aliases.norm(v) for v in recorded(entry, field).values()}


def same_recorded_name(entry: Any, field: str, a: object, b: object) -> bool:
    """Both values are wordings of ONE recorded name — so they are no dispute."""
    if not recorded(entry, field):
        return False
    names = {_aliases.norm(v) for v in recorded(entry, field).values()}
    names.add(_aliases.norm(_get(entry, field)))
    return _aliases.norm(a) in names and _aliases.norm(b) in names


def unique_recorded_entry(entries: Sequence[Any], field: str, value: object) -> Any | None:
    """The ONE entry whose recorded wordings hold ``value`` (exactly-one rule)."""
    hits = [e for e in entries if is_recorded_name(e, field, value)]
    return hits[0] if len(hits) == 1 else None


def assign(
    existing: str, incoming: str, languages: Mapping[str, Any] | None, held: Mapping[str, str] | None = None
) -> dict[str, str]:
    """The stored value and the new one, each under its language.

    ``languages`` is the proposal stored on the dispute (``{"existing": "de",
    "incoming": "en"}``). One known side decides the other; with none known, or both
    the same, the stored value is taken as German — the saved card shows the
    assignment and offers the swap (ADR-110 cl. 4).

    ``held`` is what the person recorded before: it outranks the proposal, and a
    wording in it is only replaced by one of its own language. A third wording that
    has no free language is in neither slot (ruling T-2); see :func:`left_out`."""
    known = languages if isinstance(languages, Mapping) else {}
    tags = {side: known.get(side) if known.get(side) in LANGS else None for side in ("existing", "incoming")}
    existing, incoming = str(existing).strip(), str(incoming).strip()
    other = {"de": "en", "en": "de"}
    pair = {k: v for k, v in (held or {}).items() if k in LANGS and v}
    if not pair:
        ex = tags["existing"] or other.get(tags["incoming"] or "") or "de"
        return {ex: existing, other[ex]: incoming}
    at = {_aliases.norm(v): k for k, v in pair.items()}
    free = next((k for k in LANGS if k not in pair), None)
    ex = at.get(_aliases.norm(existing))
    if ex is None and free:
        ex, free = free, None
        pair[ex] = existing
    if _aliases.norm(incoming) not in at:
        inc = free or tags["incoming"]
        if inc and inc != (ex or tags["existing"]):
            pair[inc] = incoming
    return pair


def left_out(pair: Mapping[str, str], *wordings: str) -> list[str]:
    """The ``wordings`` that stand in neither slot of ``pair``."""
    placed = {_aliases.norm(v) for v in pair.values()}
    return [w for w in dict.fromkeys(str(w).strip() for w in wordings) if w and _aliases.norm(w) not in placed]


def set_names(entry: Any, section: str, field: str, pair: Mapping[str, str], siblings: Iterable[Any] = ()) -> None:
    """Record ``pair`` on a loaded entry; a wording that is not the field's own value
    also becomes an alias, so every reader of recorded names knows it."""
    by_field = dict(getattr(entry, KEY) or {})
    by_field[field] = {k: v for k, v in pair.items() if k in LANGS and v}
    setattr(entry, KEY, by_field)
    for value in by_field[field].values():
        _aliases.add_alias(entry, field, section, value, siblings=list(siblings))


def swap(entry: Any, field: str) -> bool:
    pair = recorded(entry, field)
    if len(pair) != 2:
        return False
    by_field = dict(getattr(entry, KEY) or {})
    by_field[field] = {"de": pair["en"], "en": pair["de"]}
    setattr(entry, KEY, by_field)
    return True


def remove(entry: Any, section: str, field: str) -> bool:
    """The mapping of one name goes, with the alias its other wording left."""
    pair = recorded(entry, field)
    if not pair:
        return False
    setattr(entry, KEY, {f: p for f, p in (getattr(entry, KEY) or {}).items() if f != field})
    _drop_wording_aliases(entry, section, field, pair.values())
    return True


#: Payload only, never stored: the fields of an entry whose recorded wording the person
#: keeps although the name changes (a typo in the name).
KEEP = "keep_names"


def keep_on_replace(section: str, before: Any, after: Any, kept: set[tuple[str, str]] | None = None) -> Any:
    """The section door (PATCH, MCP ``update_profile``) and the mapping.

    A payload without the key keeps what the entry held (an editor that does not
    know the field cannot wipe it). A certificate's mapping may be written here (its
    editor input); any other section may only drop one — which wording belongs to
    which language is the person's answer to the question that shows both. What a
    changed name does to it is :func:`settle_renames`; the fields named under
    ``KEEP`` are collected in ``kept`` for it."""
    if section not in NAME_FIELDS or not isinstance(after, list):
        return after
    held = {
        str(e["id"]): e for e in before or [] if isinstance(e, dict) and e.get("id")
    }
    still = {str(e.get("id") or "") for e in after if isinstance(e, dict)}
    dropped = [e for i, e in held.items() if i not in still]
    out = []
    for entry in after:
        if not isinstance(entry, dict):
            out.append(entry)
            continue
        entry = dict(entry)
        old = held.get(str(entry.get("id") or "")) or {}
        keep = entry.pop(KEEP, None)
        keep = {f for f in keep if f in NAME_FIELDS[section]} if isinstance(keep, list) else set()
        if kept is not None and old:
            kept |= {(str(old["id"]), f) for f in keep}
        old_map = old.get(KEY) if isinstance(old.get(KEY), dict) else {}
        given = entry.get(KEY, old_map)
        given = given if isinstance(given, dict) else {}
        if not old:  # sent without its id: a repeated wording of an entry that is gone
            given = {f: {k: v for k, v in recorded({KEY: given}, f).items()
                         if f in keep or not any(is_recorded_name(g, f, v) for g in dropped)}
                     for f in given if isinstance(f, str)}
        names: dict[str, dict[str, str]] = {}
        for field in NAME_FIELDS[section]:
            pair = recorded({KEY: given}, field)
            if not pair:
                continue
            if section != "certifications" and pair != recorded(old, field):
                pair = recorded(old, field)
                if not pair:
                    continue
            alias_field = _aliases.ALIAS_FIELDS.get(section, {}).get(field)
            if alias_field and alias_field in entry:
                was = {_aliases.norm(a) for a in old.get(alias_field) or []}
                now = {_aliases.norm(a) for a in entry.get(alias_field) or []}
                if any(_aliases.norm(v) in was - now for v in pair.values()):
                    continue  # the person took that wording away
            names[field] = pair
        if names:
            entry[KEY] = names
        else:
            entry.pop(KEY, None)
        out.append(entry)
    return out


def for_document(profile_json: Mapping[str, Any] | None, language: str | None) -> dict[str, Any]:
    """A COPY of the profile for a document in ``language`` (ADR-110 cl. 7): every
    field with a wording for that language holds it, the wording of the other language
    is not among its aliases, and the mapping itself is left out. Everything else is
    shared, not copied. The checks read the full profile, never this view."""
    out = dict(profile_json or {})
    own: dict[str, list[str]] = {}
    lang = (language or "").strip().lower()[:2]
    for section, fields in NAME_FIELDS.items():
        entries = out.get(section)
        if not isinstance(entries, list) or not any(isinstance(e, dict) and e.get(KEY) for e in entries):
            continue
        view = []
        for entry in entries:
            if isinstance(entry, dict) and entry.get(KEY):
                changed = {k: v for k, v in entry.items() if k != KEY}
                for field in fields:
                    wording = recorded(entry, field).get(lang)
                    if not wording:
                        continue
                    changed[field] = wording
                    own.setdefault(str(entry.get("id") or ""), []).append(field)
                    alias_field = _aliases.ALIAS_FIELDS.get(section, {}).get(field)
                    if alias_field and changed.get(alias_field):
                        # Only the wordings of this one name leave: any other alias is
                        # a further name or role (ruling T-6), like every dated role.
                        same = {_aliases.norm(v) for v in recorded(entry, field).values()}
                        changed[alias_field] = [a for a in changed[alias_field] if _aliases.norm(a) not in same]
                entry = changed
            view.append(entry)
        out[section] = view
    if own:
        out[WORDINGS] = own
    return out


def is_document_wording(view: Mapping[str, Any] | None, entry_id: Any, field: str) -> bool:
    """On a :func:`for_document` view: this field holds the person's own wording for
    the document's language."""
    by_entry = (view or {}).get(WORDINGS)
    return isinstance(by_entry, Mapping) and field in (by_entry.get(str(entry_id or "")) or ())


async def propose_languages(provider: Any, conflicts: Sequence[Any]) -> None:
    """One small model call: which language each side of an open name dispute is
    written in. Writes ``Conflict.languages``; on any failure nothing is written and
    the card shows no tag (ADR-110 cl. 4)."""
    asked = [
        c for c in conflicts
        if not c.resolved and c.languages is None and c.entity_id and is_name_field(c.section, c.field)
        and isinstance(c.existing_value, str) and isinstance(c.incoming_value, str)
    ]
    if not asked or provider is None:
        return
    from applire.services.profile.decisions import judge_name_languages

    read = await judge_name_languages(
        provider, [(c.conflict_id, c.existing_value, c.incoming_value) for c in asked]
    )
    for c in asked:
        if c.conflict_id in read:
            c.languages = read[c.conflict_id]


async def swap_name_languages(
    db: Any, *, section: str, entry_id: str, field: str, user_id: Any = None, remove: bool = False
):
    """"Vertauschen", or "Entfernen" with ``remove``. ``LookupError`` for an entry or
    field without two recorded wordings."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile import _get_latest, _to_response
    from applire.services.profile.commit import CommitProvenance, commit_ops
    from applire.services.profile.reconcile.ops import RemoveNameLanguages, SwapNameLanguages

    record = await _get_latest(db, user_id)
    if not record:
        raise LookupError("No profile found")
    profile = MasterProfileData.model_validate(record.profile_json)
    entries = getattr(profile, section, None) if section in NAME_FIELDS else None
    entry = next((e for e in entries or [] if e.id == entry_id), None)
    if entry is None or len(recorded(entry, field)) != 2:
        raise LookupError("names_not_recorded")
    result = await commit_ops(
        db,
        [(RemoveNameLanguages if remove else SwapNameLanguages)(section=section, entry_id=entry_id, field=field)],
        CommitProvenance(
            source="manual_edit", intake="name_languages_remove" if remove else "name_languages_swap",
            actor="candidate",
        ),
        record=record, grounding=None, snapshot=None, llm_provider=None,
    )
    await db.commit()
    await db.refresh(result.record)
    return _to_response(result.record)


def same_spelling(a: object, b: object) -> bool:
    """One name written two ways: only case, spaces or hyphens differ."""
    def flat(value: object) -> str:
        return re.sub(r"[\s\-\u2010-\u2015]+", "", _aliases.norm(value))

    return flat(a) == flat(b)


def settle_renames(before: Any, after: Any, kept: Iterable[tuple[str, str]] = ()) -> list[tuple[str, Any, str, str]]:
    """The last step of every batch (ADR-110 am. 2026-12-26): a name that was changed
    takes the wordings recorded for the OLD name with it, whatever op changed it.

    A wording stays when it is new in this batch, when the new name is itself one of
    the recorded wordings (nothing was renamed), or when the person kept it (``kept``,
    ``(entry id, field)``). A wording that WAS the old name follows a kept or merely
    respelled name. Writes ``after``; returns ``(section, entry, field, wording)`` per
    wording removed."""
    kept, gone = set(kept), []
    for section, fields in NAME_FIELDS.items():
        held = {e.id: e for e in getattr(before, section, None) or []}
        for entry in getattr(after, section, None) or []:
            old = held.get(entry.id)
            if old is None:
                continue
            for field in fields:
                was, now = getattr(old, field, None), getattr(entry, field, None)
                old_pair, pair = recorded(old, field), recorded(entry, field)
                if was == now or not old_pair or not pair:
                    continue
                stated = {k: v for k, v in pair.items() if _aliases.norm(v) != _aliases.norm(old_pair.get(k))}
                same = {k: v for k, v in pair.items() if k not in stated}
                if same_spelling(was, now) or (entry.id, field) in kept:
                    same = {k: now if _aliases.norm(v) == _aliases.norm(was) else v for k, v in same.items()}
                elif not is_recorded_name(old, field, now):
                    gone += [(section, entry, field, v) for v in same.values()]
                    _drop_wording_aliases(entry, section, field, old_pair.values())
                    same = {}
                by_field = {f: p for f, p in getattr(entry, KEY).items() if f != field}
                if stated or same:
                    by_field[field] = {**same, **stated}
                setattr(entry, KEY, by_field)
    return gone


def _drop_wording_aliases(entry: Any, section: str, field: str, wordings: Iterable[str]) -> None:
    """``set_names`` also recorded each wording as an alias; it goes with the wording,
    or the writer and the checks would still know the old name through it."""
    alias_field = _aliases.ALIAS_FIELDS.get(section, {}).get(field)
    if not alias_field:
        return
    out = {_aliases.norm(w) for w in wordings}
    setattr(entry, alias_field, [a for a in getattr(entry, alias_field) if _aliases.norm(a) not in out])


def carry_merged(target: Any, source: Any, section: str) -> None:
    """Two entries become one: a mapping only the source has moves along when it
    names the kept entry too; the target's own mapping always stands."""
    for field in NAME_FIELDS.get(section, ()):
        pair = recorded(source, field)
        if pair and not recorded(target, field) and is_recorded_name(source, field, getattr(target, field, None)):
            set_names(target, section, field, pair)
