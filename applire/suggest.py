# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Corrections an agent prepares and the person takes over, or not.

A suggestion lies beside the profile, never in it. It may say only what the record or the person's
words say. They come from the agent as well, so they prove nothing yet: the person reads them next to
before and after, and their click makes them a source. What they were shown is what happens, or
nothing does.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from itertools import combinations

from .check import disagree, mentions
from .grounds import affirmed, nod, overstated
from .models import (
    Certificate,
    Evidence,
    Fact,
    LanguageSkill,
    Limit,
    Person,
    Profile,
    Shown,
    Skill,
    Station,
    Suggestion,
    Values,
)
from .record import (
    Thing,
    change,
    clean_date,
    dropped,
    find,
    heard_right,
    label,
    merge,
    remove,
    same_date,
    same_name,
    settled,
)

MOST = 30  # waiting at once; nobody reads more, and what nobody reads nobody has agreed to
LONGEST = 500
DATES = ("start", "end", "date")
_NOW = re.compile(
    r"\b(?:heute|noch|aktuell|derzeit|momentan|laufend|now|still|today|present|current(?:ly)?)\b",
    re.IGNORECASE,
)
_MONTHS = (
    "jan", "feb", "mär|maer|mar", "apr", "mai|may", "jun", "jul", "aug", "sep", "okt|oct", "nov", "dez|dec",
)  # fmt: skip


class Unfounded(Exception):
    """Why a suggestion cannot be passed on, in words an agent can act on."""


# --- Taking a suggestion in ------------------------------------------------------------------------


def suggest(person: Person, new: Suggestion) -> list[Suggestion]:
    """Lay it beside the profile. Returns the older ones it takes the place of."""
    profile = person.profile
    new.words = _clean(new.words)
    new.values = Values(**{k: _clean(v) for k, v in new.values})
    if not new.words:
        raise Unfounded("Pass on what the person said. Without their words there is no basis.")
    if any(len(v) > LONGEST for _, v in new.values):
        raise Unfounded(f"Keep it under {LONGEST} characters.")
    new.entries = [t.id if (t := find(profile, i)) else i for i in new.entries]
    if any(_same(new, old) for old in person.declined):
        raise Unfounded("The person has turned this down. Leave it, unless they bring it up again.")
    _preview(profile, new)
    kept = waiting(person)
    replaced = [old for old in kept if _collide(profile, old, new)]
    kept = [old for old in kept if old not in replaced]
    if len(kept) >= MOST:
        raise Unfounded(f"{MOST} suggestions are waiting. Let the person look at them first.")
    person.suggestions = [*kept, new]
    return replaced


def waiting(person: Person) -> list[Suggestion]:
    """Those that would still do exactly what they show."""
    return [s for s in person.suggestions if _holds(person.profile, s)]


def accept(person: Person, suggestion: Suggestion, source: str) -> None:
    """Only for the person's own click. `source` is where their words are kept."""
    _carry_out(person.profile, suggestion, source)


def decline(person: Person, suggestion: Suggestion) -> None:
    person.declined = [*person.declined, suggestion][-50:]
    if suggestion.change == "merge":  # the import need not ask either
        first, *others = suggestion.entries
        person.profile.apart += [[other, first] for other in others]


def _clean(text: str) -> str:
    """Nothing in it that cannot be seen: the person has to know what they agree to."""
    text = "".join(c for c in unicodedata.normalize("NFC", text) if unicodedata.category(c) != "Cf")
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _same(a: Suggestion, b: Suggestion) -> bool:
    if a.change != b.change or set(a.entries) != set(b.entries):
        return False
    return a.change in ("merge", "remove") or (a.kind, a.values) == (b.kind, b.values)


def _collide(profile: Profile, a: Suggestion, b: Suggestion) -> bool:
    """Would one change what the other shows? Then the later one counts."""
    if a.change == b.change == "add":
        return _same(a, b)
    return not _touched(profile, a).isdisjoint(_touched(profile, b))


def _touched(profile: Profile, suggestion: Suggestion) -> set[str]:
    if suggestion.change == "add":
        return {f"in {i}" for i in suggestion.entries}
    ids = set(suggestion.entries)
    if suggestion.change != "reword":
        for station in filter(None, map(profile.station, suggestion.entries)):
            ids |= {f"in {station.id}", *(f.id for f in station.facts)}
    return ids


# --- What it would do ------------------------------------------------------------------------------


def _holds(profile: Profile, suggestion: Suggestion) -> bool:
    again = suggestion.model_copy()
    try:
        _preview(profile, again)
    except Unfounded:
        return False
    return again.model_copy(update={"place": suggestion.place}) == suggestion


def _preview(profile: Profile, suggestion: Suggestion) -> None:
    """Fill in what the person will be shown. Tried on a copy."""
    copy = profile.model_copy(deep=True)
    whole = suggestion.change != "reword"
    things = [find(copy, i) for i in suggestion.entries] if suggestion.change != "add" else []
    suggestion.before = [_shown(t, whole) for t in things if t]
    home = copy.facts().get(suggestion.entries[0], (None, None))[1] if things else None
    if suggestion.change == "add" and suggestion.entries:
        home = copy.station(suggestion.entries[0])
    suggestion.place = label(home) if home else ""
    suggestion.own = []
    result = _carry_out(copy, suggestion, "")
    suggestion.after = [_shown(result, whole)] if result else []


def _shown(thing: Thing, whole: bool) -> Shown:
    if isinstance(thing, Station):
        text = ", ".join(x for x in (thing.title, thing.organisation, thing.location) if x)
        lines = [f.text for f in thing.facts] if whole else []
        return Shown(text=text, start=thing.start, end=thing.end, lines=lines)
    if isinstance(thing, Certificate):
        text = ", ".join(x for x in (thing.name, thing.issuer) if x)
        return Shown(text=text, start=thing.date)
    if isinstance(thing, LanguageSkill):
        return Shown(text=", ".join(x for x in (thing.name, thing.level) if x))
    return Shown(text=label(thing))


def _carry_out(profile: Profile, s: Suggestion, source: str) -> Thing | None:
    """Raises before it is done if the grounds do not carry it. Always tried on a copy first."""
    if s.change == "add":
        result = _add(profile, s)
    else:
        things = [_entry(profile, i) for i in s.entries]
        if len({t.id for t in things}) != len(things):
            raise Unfounded("That is the same entry twice.")
        if s.change == "merge":
            result = _merge(profile, things, s)
        elif len(things) != 1:
            raise Unfounded("Name exactly one entry.")
        elif s.change == "remove":
            remove(profile, things[0].id)
            return None
        else:
            _reword(profile, things[0], s)
            result = things[0]
    if source and isinstance(result, Fact | Skill | LanguageSkill | Certificate):
        result.evidence = [*result.evidence, Evidence(source=source, quote=s.words)]
    return result


def _entry(profile: Profile, thing_id: str) -> Thing:
    if thing := find(profile, thing_id):
        return thing
    raise Unfounded(f"There is no entry “{thing_id}”. Ids are in applire_read_profile.")


def _fields(thing: Thing, values: Values) -> dict[str, str]:
    given = {name: value for name, value in values if value}
    fit = (
        set()
        if isinstance(thing, Limit)
        else set(type(thing).model_fields) & set(Values.model_fields)
    )
    if wrong := set(given) - fit:
        raise Unfounded(f"This entry has no {', '.join(sorted(wrong))}. It has: {', '.join(sorted(fit)) or 'nothing to reword'}.")  # fmt: skip
    for name in DATES:
        if name in given:
            given[name] = clean_date(given[name])
            if not given[name] or (name, given[name]) == ("date", "now"):
                raise Unfounded(
                    f"Write {name} as 2021-04 or 2021, or for an end that is open: now."
                )
    return given


def _reword(profile: Profile, thing: Thing, s: Suggestion) -> None:
    old = thing.model_copy(deep=True)
    given = {k: v for k, v in _fields(thing, s.values).items() if v != getattr(thing, k)}
    if not given:
        raise Unfounded("That is what it says already. Put what is to be different into `values`.")
    _set(profile, thing, given)
    _check(profile, thing, given, [old], s, _around(profile, old))


def _merge(profile: Profile, things: Sequence[Thing], s: Suggestion) -> Thing:
    if len(things) < 2:
        raise Unfounded("Name the entries that are one, the one that stays first.")
    if any(set(pair) == {a.id, b.id} for pair in profile.apart for a, b in combinations(things, 2)):
        raise Unfounded("The person has said that these are two things.")
    kept, *others = things
    homes = profile.facts()
    jobs = {
        home.id
        for t in things
        if (home := t if isinstance(t, Station) else homes.get(t.id, (None, None))[1])
        and home.kind != "project"
    }
    alike = len({t.kind if isinstance(t, Station) else type(t) for t in things}) == 1
    if len(jobs) > 1 and not (alike and isinstance(kept, Station)):
        raise Unfounded("These belong to two stations. Only the person can move something there.")
    if isinstance(kept, Station) and kept.kind == "project" and jobs:
        raise Unfounded(
            "A project becomes part of a job, not the other way round. Name the job first."
        )
    old = [t.model_copy(deep=True) for t in things]
    around = _around(profile, kept)
    given = _fields(kept, s.values)
    if given and isinstance(kept, Fact) and any(isinstance(t, Station) for t in others):
        raise Unfounded(
            "Suggest joining them without values. The wording can follow once that is done."
        )
    if not given and isinstance(kept, Fact):
        for a, b in combinations([t for t in old if isinstance(t, Fact)], 2):
            if disagree(a.text, b.text):
                raise Unfounded(
                    f"They differ: “{a.text}” and “{b.text}”. Ask the person which is right, and pass "
                    "the joint wording as values.text."
                )
    for other in others:
        if not merge(profile, other.id, kept.id, given.get("text", "")):
            raise Unfounded("These are different kinds of entries. They cannot be one.")
    if alike and not isinstance(kept, Fact):
        for name in ("organisation", "location", "issuer", "level", *DATES):
            given.setdefault(name, "")
            _agreed(old, name, given[name], s.words)
    given = {k: v for k, v in given.items() if v}
    _set(profile, kept, given)
    _check(profile, kept, given, old, s, around)
    return kept


def _agreed(things: Iterable[Thing], name: str, chosen: str, words: str) -> None:
    """What the entries say differently must not be settled by leaving one version out."""
    values = [v for t in things if (v := getattr(t, name, ""))]
    same = same_date if name in DATES else same_name
    if all(same(a, b) for a, b in combinations(values, 2)):
        return
    if not chosen:
        raise Unfounded(
            f"They differ in {name}: {' / '.join(dict.fromkeys(values))}. Ask the person which is "
            f"right, and pass it as values.{name}."
        )
    said = affirmed(words)
    if not (_date_said(chosen, "", said) if name in DATES else not overstated(chosen, "", words)):
        raise Unfounded(f"The person's words do not say which {name} is right.")


def _add(profile: Profile, s: Suggestion) -> Thing:
    station = _entry(profile, s.entries[0]) if s.entries else None
    if len(s.entries) > 1 or (station and not isinstance(station, Station)):
        raise Unfounded("Name the one station this belongs to, or none.")
    if station and s.kind != "fact":
        raise Unfounded("Only facts belong to a station.")
    new: Thing = {
        "fact": Fact(id="", text=""),
        "skill": Skill(id="", name=""),
        "language": LanguageSkill(id="", name=""),
        "certificate": Certificate(id="", name=""),
    }[s.kind]
    given = _fields(new, s.values)
    main = "text" if s.kind == "fact" else "name"
    if not given.get(main):
        raise Unfounded(f"Pass what to add as values.{main}.")
    for name, value in given.items():
        setattr(new, name, value)
    pool: list[Thing] = {
        "fact": station.facts if isinstance(station, Station) else profile.general,
        "skill": profile.skills,
        "language": profile.languages,
        "certificate": profile.certificates,
    }[s.kind]  # type: ignore[assignment]
    for known in pool:
        if _shown(known, False).text.casefold() == _shown(new, False).text.casefold():
            raise Unfounded(f"That is there already ({known.id}).")
    around = _head(station) if isinstance(station, Station) else ""
    if nod(s.words):
        raise Unfounded("A yes is not what they said. Ask the person to tell it, and pass that on.")
    _check(profile, new, given, [], s, around)
    new.id = profile.new_id(
        {"fact": "f", "skill": "k", "language": "s", "certificate": "c"}[s.kind]
    )
    pool.append(new)
    return new


# --- Does it have grounds? ---------------------------------------------------------------------------


def _set(profile: Profile, thing: Thing, given: dict[str, str]) -> None:
    change(profile, thing.id, given)
    for name in given:
        settled(profile, thing.id, name)


def _head(station: Station) -> str:
    return "\n".join([station.title, *station.aliases, station.organisation, station.location])


def _around(profile: Profile, thing: Thing) -> str:
    """What may be named without being claimed: where it was, and what else the entry says."""
    if isinstance(thing, Fact):
        home = profile.facts()[thing.id][1]
        return _head(home) if home else ""
    if isinstance(thing, Station):
        return "\n".join([thing.organisation, thing.location, *thing.aliases])
    return "\n".join([label(thing), getattr(thing, "issuer", ""), _quotes([thing])])


def _quotes(things: Iterable[Thing]) -> str:
    return "\n".join(e.quote for t in things for e in getattr(t, "evidence", []))


def _check(
    profile: Profile,
    thing: Thing,
    given: dict[str, str],
    old: Sequence[Thing],
    s: Suggestion,
    around: str,
) -> None:
    words, own = s.words, list[str]()
    for name, value in given.items():
        before = "\n".join(v for t in old if (v := str(getattr(t, name, "") or "")))
        if name in DATES:
            fits = heard_right(thing, name, before[:7], value, affirmed(words))
            if not (fits and _date_said(value, before, affirmed(words))):
                raise Unfounded(f"The person's words do not say {name} {value}, or it does not fit the other dates.")  # fmt: skip
            continue
        for limit in profile.limits:
            if mentions(value, limit.text) and not mentions(before, limit.text):
                raise Unfounded(
                    f"The person has ruled this out: “{limit.text}” ({limit.id}). If that is wrong, "
                    "suggest removing it first."
                )
        texts = before
        if isinstance(thing, Fact):
            before = f"{before}\n{_quotes(old)}"
        if reason := overstated(
            value, before, words, around, own if isinstance(thing, Fact) else None
        ):
            raise Unfounded(
                f"Neither the record nor the person's words say this: {reason}. Stay with their words, "
                "or ask them."
            )
        if isinstance(thing, Fact) and (lost := dropped(texts, value, words)):
            raise Unfounded(f"This would get lost: {', '.join(lost)}. Keep it, or ask the person whether it is wrong.")  # fmt: skip
    s.own = own


def _date_said(value: str, before: str, said: str) -> bool:
    if value == "now":
        return bool(_NOW.search(said))
    year, _, month = value.partition("-")
    known = [x for x in before.split("\n") if x[:4] == year]
    if not known and not re.search(rf"\b{year}\b|['’/.]{year[2:]}\b", said):
        return False
    if not month or any(x[5:7] == month for x in before.split("\n")):
        return True
    number = int(month)
    written = rf"\b0?{number}\s?[./-]\s?(?:\d{{4}}|\d\d)\b|\b\d{{4}}-{month}\b|\b(?:{_MONTHS[number - 1]})"
    return bool(re.search(written, said, re.IGNORECASE))
