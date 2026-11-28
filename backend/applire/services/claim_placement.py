# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-101: a CV's structured fields are checked where they are placed.

A printed work entry is placed at the vault position(s) its PRINTED employer
names (cl. 2a); a printed languages row at the stored language it names (cl. 2c).
At that placement the employer, the role title and the language level must be
the ones the profile records (cl. 3). Facts only (ADR-062 cl. 1):

* names compare under a closed mechanical fold (NFKC, zero-width characters,
  case, whitespace, umlaut transliteration, a trailing legal form, a trailing
  ", <place>" or "(<country>)");
* titles compare modulo case and gender markers (the Q7-1 normaliser) plus the
  -mann/-frau pair, only where the document is in the vault's own language
  (a translated title is ruled behaviour, R-2 / Q3-1);
* levels compare by their CEFR codes and the native marker.

The comparisons read the claimable vault (``exclude_unconfirmed``), like every
Oracle grading. Each finding becomes a flagged ``entry`` claim of the
truthfulness report (:func:`with_field_claims`), so the existing hold, review
card and agent door carry it; a finding never grounds anything.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "FieldFinding",
    "FIELD_DETAIL_KEYS",
    "ADVICE_DETAIL_KEYS",
    "advice_rows",
    "employer_fold",
    "place_work_entry",
    "place_language",
    "held_titles",
    "title_fold",
    "level_raised",
    "field_findings",
    "with_field_claims",
    "prose_findings",
    "prose_claim_results",
    "field_claim_results",
    "with_placed_ids",
]

#: The detail keys the comparisons emit (registered in ``finding_registry``; DE/EN
#: sentences in ``oracleDetail.*``).
FIELD_DETAIL_KEYS = (
    "employerNotRecorded", "employerNotNamed", "titleNotHeldAtPosition", "levelNotRecorded", "languageNotRecorded",
    "datesNotRecorded", "institutionNotRecorded",
)
#: The advice-only key (RULING T-1): a title not compared across languages.
ADVICE_DETAIL_KEYS = ("titleNotCompared",)

_ZERO_WIDTH = re.compile("[­​-‏⁠﻿]")
_UMLAUT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
# A trailing legal form (after the fold: lower case, umlauts transliterated).
_LEGAL_FORM = re.compile(
    r"[\s,]+(?:"
    r"gmbh\s*&\s*co\.?\s*(?:kgaa|kg|ohg)|ag\s*&\s*co\.?\s*(?:kgaa|kg)|ggmbh|gesmbh|gmbh|mbh"
    r"|ug\s*\(haftungsbeschraenkt\)|ug|kgaa|ag|se|kg|ohg|gbr|e\.\s?k\.?|e\.\s?v\.?|eg"
    r"|partg\s*mbb|partg|b\.\s?v\.?|bv|n\.\s?v\.?|nv|s\.\s?a\.\s?s\.?|sas|s\.\s?a\.?|sa"
    r"|s\.\s?a\.\s?r\.\s?l\.?|s[aà]rl|s\.\s?p\.\s?a\.?|spa|s\.\s?r\.\s?l\.?|srl|a/s|ab|oy"
    r"|ltd\.?|limited|llc|inc\.?|incorporated|corp\.?|corporation|plc|llp|co\.?"
    r")\.?\s*$"
)
_PAREN_TAIL = re.compile(r"\s*\(([^()]*)\)\s*$")
_COMMA_TAIL = re.compile(r"\s*,\s*([^,]+)$")
#: Country names a printed employer may carry as a tail ("Foo GmbH (Schweiz)"): a
#: closed source, like the entry's own recorded ``location``.
_COUNTRIES = frozenset({
    "deutschland", "germany", "oesterreich", "austria", "schweiz", "switzerland", "suisse", "svizzera",
    "liechtenstein", "luxemburg", "luxembourg", "niederlande", "netherlands", "belgien", "belgium",
    "frankreich", "france", "italien", "italy", "spanien", "spain", "polen", "poland", "uk",
    "united kingdom", "grossbritannien", "irland", "ireland", "usa", "dach", "eu",
})
#: A printed self-employment, placed at a vault entry with no company or one of these.
_SELF_EMPLOYED = frozenset({
    "selbststaendig", "selbstaendig", "freiberuflich", "freiberufler", "freiberuflerin",
    "freelance", "freelancer", "self-employed", "self employed", "independent",
    "independent consultant", "freie mitarbeit", "freier mitarbeiter", "freie mitarbeiterin",
})
_ALTERNATIVES = re.compile(r"\s+/\s+|\s*;\s*|\s+\|\s+")
# The native family, one closed form per stem: every "muttersprach…" word
# (Muttersprache, muttersprachlich, Muttersprachler(in), Muttersprachniveau) but
# "…ähnlich"; "native" alone or with level / speaker / language / proficiency, never
# "native-like"; mother tongue, first language, Erstsprache, bilingual, zweisprachig.
# A form qualified by "near", "almost", "nahezu", … is not native (``_native_matches``).
_NATIVE = re.compile(
    r"(?<![\w-])(?:native(?:[\s-](?:level|speaker|language|proficiency))?(?![\w-])"
    r"|mother[\s-]tongue(?![\w-])|first\s+language(?![\w-])|erstsprache(?![\w-])"
    r"|bilingual(?![\w-])|zweisprachig(?![\w-])|muttersprach(?!\w*ähnlich)\w*)",
    re.IGNORECASE,
)
_NATIVE_QUALIFIED = re.compile(
    r"(?<!\w)(?:near(?:ly)?|almost|close\s+to|nahezu|annähernd|beinahe|fast|quasi)[\s-]*$", re.IGNORECASE
)


def _native_matches(text: str) -> list[re.Match]:
    """The native markers of ``text`` that no "near" / "nahezu" / … qualifies."""
    return [m for m in _NATIVE.finditer(text) if not _NATIVE_QUALIFIED.search(text[: m.start()])]
_CEFR = re.compile(r"(?<![A-Za-z0-9])([ABC][12])(?![A-Za-z0-9])")


@dataclass(frozen=True)
class FieldFinding:
    """One printed field the profile does not record at its placement."""

    location: str
    text: str
    verdict: str
    detail_key: str
    detail: str
    params: dict[str, str] = field(default_factory=dict)
    evidence: tuple[tuple[str, str], ...] = ()


def _name_fold(value: object) -> str:
    """NFKC, zero-width characters, case, whitespace, surrounding punctuation."""
    if not isinstance(value, str):
        return ""
    s = _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", value)).casefold()
    return re.sub(r"\s+", " ", s).strip(" .,;:-–—")


def _base_fold(value: object) -> str:
    return _name_fold(value).translate(_UMLAUT)


def _strip_legal_forms(s: str) -> str:
    for _ in range(3):
        before = s
        s = _LEGAL_FORM.sub("", s).strip(" .,;:-–—")
        if s == before:
            break
    return s


def employer_fold(value: object, places: frozenset[str] = frozenset()) -> str:
    """The closed mechanical employer fold (ADR-101 cl. 2a): NFKC, zero-width
    characters, case, whitespace, umlauts, a trailing legal form, and a trailing
    "(…)" or ", …" ONLY when it names a place of *places* or a country. Any other
    tail stays part of the name ("(a Stripe company)" is a claim, not a place).
    Nothing semantic: a subsidiary, a group or a renamed company stays a different
    name."""
    s = _strip_legal_forms(_base_fold(value))
    for _ in range(3):
        m = _PAREN_TAIL.search(s) or _COMMA_TAIL.search(s)
        if not m or _base_fold(m.group(1)) not in (places | _COUNTRIES):
            break
        s = _strip_legal_forms(s[: m.start()].strip(" .,;:-–—"))
    return s or _base_fold(value)


def _places(entry: dict) -> frozenset[str]:
    """The places one vault entry records: each comma part of its ``location``."""
    loc = entry.get("location")
    if not isinstance(loc, str):
        return frozenset()
    return frozenset(p for p in (_base_fold(x) for x in loc.split(",")) if p)


def _names(stored: object, aliases: object) -> list[str]:
    out = [stored] if isinstance(stored, str) and stored.strip() else []
    out += [a for a in (aliases if isinstance(aliases, list) else []) if isinstance(a, str) and a.strip()]
    return out


def _positions(profile_json: dict) -> list[tuple[str, int, dict]]:
    rows = [("work_experience", i, w) for i, w in enumerate(profile_json.get("work_experience") or []) if isinstance(w, dict)]
    rows += [("volunteer_activities", i, v) for i, v in enumerate(profile_json.get("volunteer_activities") or []) if isinstance(v, dict)]
    return rows


def _employer_forms(section: str, entry: dict) -> set[str]:
    if section == "volunteer_activities":
        names = _names(entry.get("organization"), entry.get("organization_aliases"))
    else:
        names = _names(entry.get("company"), entry.get("company_aliases"))
    places = _places(entry)
    forms = {employer_fold(n, places) for n in names} - {""}
    if not forms or forms & _SELF_EMPLOYED:
        forms |= {"\x00self"}
    return forms


def _printed_forms(company: str, entry: dict) -> set[str]:
    """A printed employer's forms; no employer, or a self-employment word, places at
    a vault entry that records no company (or a self-employment name)."""
    f = employer_fold(company, _places(entry)) if _base_fold(company) else ""
    return {f, "\x00self"} if (not f or f in _SELF_EMPLOYED) else {f}


def title_fold(value: object) -> str:
    """The Q7-1 title normaliser (case, gender markers) over NFKC, plus -frau/-mann."""
    from applire.services.oracle.posting_words import _title_norm

    s = _title_norm(_ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", str(value or ""))))
    return re.sub(r"(\w)frau\b", r"\1mann", s)


def held_titles(entry: dict) -> set[str]:
    """Every title one vault entry holds: its role, each recorded alias (which carry
    the dated roles, ADR-013 rule 1), and each part of a title written as
    alternatives (" / ", ";", " | ")."""
    out: set[str] = set()
    for name in _names(entry.get("role"), entry.get("role_aliases")):
        for cand in [name, *_ALTERNATIVES.split(name)]:
            t = title_fold(cand)
            if t:
                out.add(t)
    return out


def _month(value: object) -> str:
    m = re.match(r"^\s*(\d{4})-(\d{1,2})", str(value or ""))
    if m:
        return f"{m.group(1)}-{m.group(2).zfill(2)}"
    m = re.match(r"^\s*(\d{1,2})[/.](\d{4})\s*$", str(value or ""))
    return f"{m.group(2)}-{m.group(1).zfill(2)}" if m else ""


_OPEN = frozenset({"heute", "bis heute", "present", "current", "aktuell", "today", "now", "laufend", "ongoing", "jetzt",
                   "derzeit", "bis dato", "gegenwärtig", "gegenwaertig", "to date", "bis jetzt", "currently", "dato"})
_MONTHS = {
    "jan": 1, "januar": 1, "january": 1, "jän": 1, "jänner": 1, "feb": 2, "februar": 2, "february": 2,
    "mär": 3, "mrz": 3, "märz": 3, "mar": 3, "march": 3, "apr": 4, "april": 4, "mai": 5, "may": 5,
    "jun": 6, "juni": 6, "june": 6, "jul": 7, "juli": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "okt": 10, "oct": 10, "oktober": 10, "october": 10,
    "nov": 11, "november": 11, "dez": 12, "dec": 12, "dezember": 12, "december": 12,
}


_SPAN_WORDS = {
    # seasons, quarters' and halves' German/English words → their month range
    "frühjahr": (3, 4, 5), "frühling": (3, 4, 5), "spring": (3, 4, 5), "sommer": (6, 7, 8),
    "summer": (6, 7, 8), "herbst": (9, 10, 11), "autumn": (9, 10, 11), "fall": (9, 10, 11),
    "winter": (1, 2, 12), "anfang": (1, 2, 3, 4), "beginn": (1, 2, 3, 4), "early": (1, 2, 3, 4),
    "beginning of": (1, 2, 3, 4), "mitte": (4, 5, 6, 7, 8, 9), "mid": (4, 5, 6, 7, 8, 9),
    "ende": (9, 10, 11, 12), "late": (9, 10, 11, 12), "end of": (9, 10, 11, 12),
}
_QUARTER = {"1": (1, 2, 3), "2": (4, 5, 6), "3": (7, 8, 9), "4": (10, 11, 12)}
_HALF = {"1": tuple(range(1, 7)), "2": tuple(range(7, 13))}
_SEP = r"[\s,./-]*"


def _when(value: object, current: bool = False) -> object:
    """RULING T-4 / MD-GB12: a date as ``(year, months)`` — ``months`` ``None`` for a
    bare year, else the frozenset of months it can mean (one for a month; three for
    a quarter or a season; a half, "Anfang/Mitte/Ende 2019") — ``"open"`` (current,
    or the entry is marked current), ``None`` (not given) or ``"?"`` (given but
    unreadable). The closed set read: YYYY; numeric month and year in both orders
    with ``/ - .`` (``02/2021``, ``2021/02``, ``02-2021``, ``2021-02(-DD)``,
    ``DD.MM.YYYY``); German and English month names and abbreviations before or
    after the year ("Feb-2021", "März 2020", "15. März 2020", "March 15, 2020");
    "Q1 2019", "2019 Q1", "1. Quartal 2019", "H2 2019", "2. Halbjahr 2019";
    seasons ("Frühjahr 2019", "Summer 2018"); "Anfang/Mitte/Ende 2019", "early /
    mid / late 2019"; and the present words. A two-digit year is not read."""
    raw = " ".join(str(value or "").split())
    if current:
        return "open"
    if not raw:
        return None
    low = raw.casefold().strip(" .")
    if low in _OPEN:
        return "open"

    def ym(year: str, months) -> tuple[str, frozenset | None]:
        return year, (frozenset(months) if months is not None else None)

    if m := re.fullmatch(r"\d{4}", low):
        return ym(low, None)
    if m := re.fullmatch(r"(\d{4})[-/.](\d{1,2})(?:[-/.]\d{1,2})?", low):
        mo = int(m.group(2))
        return ym(m.group(1), (mo,)) if 1 <= mo <= 12 else "?"
    if m := re.fullmatch(r"(?:\d{1,2}\.\s?)?(\d{1,2})[-/.]\s?(\d{4})", low):
        mo = int(m.group(1))
        return ym(m.group(2), (mo,)) if 1 <= mo <= 12 else "?"
    if (m := re.fullmatch(rf"(?:\d{{1,2}}\.?\s*)?([a-zäöü]+)\.?{_SEP}(?:\d{{1,2}},?\s+)?(\d{{4}})", low)) \
            and m.group(1) in _MONTHS:
        return ym(m.group(2), (_MONTHS[m.group(1)],))
    if (m := re.fullmatch(rf"(\d{{4}}){_SEP}([a-zäöü]+)\.?", low)) and m.group(2) in _MONTHS:
        return ym(m.group(1), (_MONTHS[m.group(2)],))
    if m := (re.fullmatch(rf"q([1-4]){_SEP}(\d{{4}})", low) or re.fullmatch(rf"([1-4])\.\s*quartal{_SEP}(\d{{4}})", low)):
        return ym(m.group(2), _QUARTER[m.group(1)])
    if m := re.fullmatch(rf"(\d{{4}}){_SEP}q([1-4])", low):
        return ym(m.group(1), _QUARTER[m.group(2)])
    if m := (re.fullmatch(rf"h([12]){_SEP}(\d{{4}})", low) or re.fullmatch(rf"([12])\.\s*halbjahr{_SEP}(\d{{4}})", low)):
        return ym(m.group(2), _HALF[m.group(1)])
    if m := re.fullmatch(rf"([a-zäöü]+(?: of)?){_SEP}(\d{{4}})", low):
        if m.group(1) in _SPAN_WORDS:
            return ym(m.group(2), _SPAN_WORDS[m.group(1)])
    return "?"


def _same_when(printed: object, recorded: object) -> bool:
    """The printed date against one recorded date, at the precision both give.
    Nothing printed states nothing; an unreadable PRINTED date cannot be matched
    to the recorded one and is a mismatch (MD-GB12: an unanswered check holds);
    an unreadable or missing RECORDED date is the person's own and is not
    compared."""
    if printed is None or recorded in (None, "?"):
        return True
    if printed == "?":
        return False
    if printed == "open" or recorded == "open":
        return printed == recorded
    (py, pm), (ry, rm) = printed, recorded
    return py == ry and (pm is None or rm is None or bool(pm & rm))


_PRINTED_PRESENT = "\x00present"


def _printed_dates(entry: dict) -> tuple[object, object, str, str]:
    """What the CV will PRINT for an entry's dates — the renderers' one rule,
    ``templates.filters.period`` — read back as ``(start, end)`` ``_when`` values
    plus their text: an entry without an end that is not marked ended prints
    "heute"/"Present"; one marked ended prints its start alone (nothing said about
    the end); an end date prints as itself."""
    from applire.templates.filters import period

    shown = period(entry, _PRINTED_PRESENT)
    raw_start = " ".join(str(entry.get("start_date") or "").split())
    raw_end = " ".join(str(entry.get("end_date") or "").split())
    ps = _when(raw_start)  # a start always prints as itself (``month_year``)
    if shown["end"] == _PRINTED_PRESENT:
        pe, end_text = "open", "heute"
    elif shown["end"]:
        pe, end_text = _when(raw_end), raw_end
    else:
        pe, end_text = None, "–"
    return ps, pe, (raw_start or "–"), end_text


def _recorded_ends(entry: dict) -> tuple[object, ...]:
    """The end a profile entry records, in every reading it allows: a stored end
    date (as the CV prints it), and "open" when the entry is marked current — a
    profile can hold both (an imported end date on a role marked current), and
    either printed reading is the person's own. No end and not marked current
    records nothing (``None``: not compared)."""
    end = _when(entry.get("end_date"))
    current = entry.get("is_current") is True
    if current and end not in (None, "open"):
        return end, "open"
    return ("open",) if current else (end,)


def _span(start: object, end: object, current: bool = False) -> str:
    def one(v, cur=False):
        w = _when(v, cur)
        return "heute" if w == "open" else (str(v or "").strip() or "–")
    return f"{one(start)} – {one(end, current)}"


def date_finding(i: int, printed: dict, placement: list[tuple[str, int, dict]]) -> FieldFinding | None:
    """RULING T-4: the printed start / end of a placed entry, compared at the
    precision both sides give with any position of the placement (start and end
    each at some position there)."""
    ps, pe, start_text, end_text = _printed_dates(printed)
    start_ok = any(_same_when(ps, _when(p[2].get("start_date"))) for p in placement)
    end_ok = any(_same_when(pe, r) for p in placement for r in _recorded_ends(p[2]))
    if start_ok and end_ok:
        return None
    section, idx, entry = placement[0]
    recorded = _span(entry.get("start_date"), entry.get("end_date"), entry.get("is_current") is True)
    dates = f"{start_text} – {end_text}"
    return FieldFinding(
        location=f"work_history[{i}].dates", text=dates, verdict="unbacked", detail_key="datesNotRecorded",
        detail=f'Gives "{dates}" for this position; your profile records "{recorded}".',
        params={"dates": dates, "recorded": recorded},
        evidence=((f"{section}[{idx}].start_date", recorded),),
    )


def institution_findings(tailored: dict, vault: dict) -> list[FieldFinding]:
    """RULING T-4: a printed education row's institution is a recorded name or alias
    (the name before a faculty or a place — "TU Dresden, Fakultät Informatik" — too)."""
    rows = [r for r in vault.get("education") or [] if isinstance(r, dict)]
    known = {employer_fold(n) for r in rows for n in _names(r.get("institution"), r.get("institution_aliases"))}
    recorded = ", ".join(str(r.get("institution") or "") for r in rows if r.get("institution")) or "–"
    out = []
    for i, e in enumerate(tailored.get("education") or []):
        inst = str((e or {}).get("institution") or "").strip() if isinstance(e, dict) else ""
        heads = {employer_fold(inst), employer_fold(re.split(r"\s*[,(]", inst, maxsplit=1)[0])}
        if inst and not heads & known:
            out.append(FieldFinding(
                location=f"education[{i}].institution", text=inst, verdict="unbacked",
                detail_key="institutionNotRecorded",
                detail=f'Names the institution "{inst}", which your profile does not record.',
                params={"institution": inst, "recorded": recorded},
            ))
    return out


def place_work_entry(printed: dict, profile_json: dict) -> list[tuple[str, int, dict]]:
    """ADR-101 cl. 2a: the vault positions a printed entry stands for, by its
    PRINTED employer (no employer places only at an entry that records none);
    several at that employer narrow by the printed id (only when it is one of
    them), then the start month, then a held title. A set of positions at one
    employer is a placement. The id never places on its own."""
    company = str(printed.get("company") or "")
    hit = [p for p in _positions(profile_json) if _employer_forms(p[0], p[2]) & _printed_forms(company, p[2])]
    pid = str(printed.get("id") or "")
    for narrow in (
        lambda p: bool(pid) and str(p[2].get("id") or "") == pid,
        lambda p: bool(_month(printed.get("start_date"))) and _month(p[2].get("start_date")) == _month(printed.get("start_date")),
        lambda p: bool(str(printed.get("role") or "").strip()) and title_fold(printed.get("role")) in held_titles(p[2]),
    ):
        if len(hit) > 1:
            hit = [p for p in hit if narrow(p)] or hit
    return hit


def _language_rows(profile_json: dict) -> list[tuple[int, dict]]:
    return [(i, r) for i, r in enumerate(profile_json.get("languages") or []) if isinstance(r, dict)]


def place_language(printed_name: object, profile_json: dict) -> tuple[int, dict] | None:
    """ADR-101 cl. 2c: the stored languages row a printed name stands for — the
    stored name, then the closed DE/EN name table, then the row's aliases (in that
    order: a vault's swapped alias must not move a name to another language). A
    name written in parts ("Deutsch / German", "Englisch (English)") places only
    when EVERY part names the same stored row; "English / Mandarin" does not."""
    from applire.services.profile.language_names import LANGUAGE_NAME_DE_EN

    def one(part: str) -> tuple[int, dict] | None:
        name = _name_fold(part)
        if not name:
            return None
        canon = LANGUAGE_NAME_DE_EN.get(name, name)
        for pick in (
            lambda r: _name_fold(r.get("language")) == name,
            lambda r: LANGUAGE_NAME_DE_EN.get(_name_fold(r.get("language")), _name_fold(r.get("language"))) == canon,
            lambda r: name in {_name_fold(a) for a in (r.get("aliases") or []) if isinstance(a, str)},
        ):
            for i, r in rows:
                if pick(r):
                    return i, r
        return None

    raw = str(printed_name or "")
    rows = _language_rows(profile_json)
    whole = one(raw)
    if whole is not None:
        return whole
    parts = [p for p in re.split(r"\s*/\s*|\s*[()]\s*", raw) if p.strip()]
    if len(parts) < 2:
        return None
    hits = [one(p) for p in parts]
    if any(h is None for h in hits) or len({h[0] for h in hits}) != 1:
        return None
    return hits[0]


def level_raised(printed: object, stored: object) -> bool:
    """ADR-101 cl. 3d: the printed level states MORE than the stored one — a CEFR
    code the stored level does not carry, a code-bearing level that drops one of
    the stored codes ("A2, B1 exam planned" printed "B1": the composer's own
    precedent), or a native level the stored one does not state. A stored native
    level is never exceeded. Level words without codes are not compared
    ("fließend" for "C1")."""
    p, s = str(printed or ""), str(stored or "")
    if _native_matches(s):
        return False  # a native level states every level
    got, have = set(_CEFR.findall(p.upper())), set(_CEFR.findall(s.upper()))
    if got - have or (got and have - got):
        return True
    return bool(_native_matches(p))


def _level_raised_at(printed: object, row: dict, vault: dict) -> bool:
    """``level_raised`` against the stored row, unless a recorded certificate that
    names the language states the printed level ("Goethe-Zertifikat B1 (German)"
    backs "German B1" beside a stored "Learning")."""
    if not level_raised(printed, row.get("level")):
        return False
    from applire.services.profile.language_names import LANGUAGE_NAME_DE_EN

    names = {_name_fold(n) for n in _names(row.get("language"), row.get("aliases")) if _name_fold(n)}
    de_en = {**LANGUAGE_NAME_DE_EN, **{v: k for k, v in LANGUAGE_NAME_DE_EN.items()}}
    names |= {de_en[n] for n in list(names) if n in de_en}
    for cert in vault.get("certifications") or []:
        if not isinstance(cert, dict):
            continue
        label = _name_fold(f"{cert.get('name') or ''} {cert.get('issuing_organization') or ''}")
        if any(re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", label) for n in names):
            codes = " ".join(_CEFR.findall(str(cert.get("name") or "").upper()))
            if codes and not level_raised(printed, codes):
                return False
    return True


def _text_language(tailored: dict) -> str | None:
    from applire.utils.language_detection import detect_language, language_scores

    parts = [str(tailored.get("summary") or "")]
    for e in tailored.get("work_history") or []:
        if isinstance(e, dict):
            parts += [b for b in (e.get("bullets") or []) if isinstance(b, str)]
    text = " ".join(p for p in parts if p.strip())
    if not text or sum(language_scores(text)) == 0:
        return None
    return detect_language(text)


def _titles_compared(tailored: dict, profile_json: dict, document_language: str | None) -> bool:
    """Same-language document (ADR-101 cl. 3b): the Q7-1 pair predicate (the
    document's language is the vault's, and the vault holds no other language)
    AND the CV's own text reads in that language when it is readable at all."""
    from applire.services.oracle.matchers.vault import build_vault_index, holds_other_language

    if not document_language:
        return False
    if holds_other_language(build_vault_index(profile_json), document_language):
        return False
    lang = _text_language(tailored)
    return lang is None or lang == document_language


def _claimable(profile_json: dict) -> dict:
    from applire.services.profile.reconcile.stance import exclude_unconfirmed

    return exclude_unconfirmed(profile_json)


def field_findings(tailored: Any, profile_json: Any, document_language: str | None) -> list[FieldFinding]:
    """Every structured field of a CV the profile does not record at its placement
    (ADR-101 cl. 3). Empty when every field holds."""
    if not isinstance(tailored, dict) or not isinstance(profile_json, dict):
        return []
    vault = _claimable(profile_json)
    same_language = _titles_compared(tailored, vault, document_language)
    out: list[FieldFinding] = []
    for i, e in enumerate(tailored.get("work_history") or []):
        if not isinstance(e, dict):
            continue
        company = str(e.get("company") or "").strip()
        role = str(e.get("role") or "").strip()
        has_content = bool(role) or any(isinstance(b, str) and b.strip() for b in e.get("bullets") or [])
        if not company and not has_content:
            continue
        placement = place_work_entry(e, vault)
        if not placement:
            out.append(FieldFinding(
                location=f"work_history[{i}].company", text=company or role or f"work_history[{i}]",
                verdict="unbacked", detail_key="employerNotRecorded" if company else "employerNotNamed",
                detail=(f'Names the employer "{company}", which no position in your profile records.'
                        if company else "Names no employer your profile records for this position."),
                params={"employer": company} if company else {},
            ))
            continue
        # T-4: dates hold at any position of the printed employer (an entry may
        # merge the positions there; narrowing already read the start month).
        dated = date_finding(i, e, place_work_entry({"company": company}, vault) or placement)
        if dated is not None:
            out.append(dated)
        if not role:
            continue
        if any(title_fold(role) in held_titles(p[2]) for p in placement):
            continue
        section, idx, entry = placement[0]
        recorded = str(entry.get("role") or "")
        if not same_language:
            # RULING T-1: a title in a document in another language is the writer's
            # translation (R-2 / Q3-1) — not compared; the agent door relays it as
            # advice with the recorded title (never a point, never holding).
            out.append(FieldFinding(
                location=f"work_history[{i}].role", text=role, verdict="not_applicable",
                detail_key="titleNotCompared",
                detail=(f'Prints "{role}" for this position in another language than your profile, '
                        f'which records "{recorded}"; a translated title is not compared — check it says the same.'),
                params={"title": role, "recorded": recorded},
                evidence=((f"{section}[{idx}].role", recorded),),
            ))
            continue
        out.append(FieldFinding(
            location=f"work_history[{i}].role", text=role, verdict="unbacked", detail_key="titleNotHeldAtPosition",
            detail=(f'States the title "{role}" for this position; your profile records "{recorded}" '
                    "— a title is yours only where you hold or held it."),
            params={"title": role, "recorded": recorded},
            evidence=((f"{section}[{idx}].role", recorded),),
        ))
    for i, row in enumerate(tailored.get("languages") or []):
        if not isinstance(row, dict) or not str(row.get("language") or "").strip():
            continue
        lang = str(row.get("language")).strip()
        hit = place_language(lang, vault)
        if hit is None:
            out.append(FieldFinding(
                location=f"languages[{i}].language", text=lang, verdict="unbacked",
                detail_key="languageNotRecorded",
                detail=f'Names the language "{lang}", which your profile does not record.',
                params={"language": lang},
            ))
            continue
        level = str(row.get("level") or "").strip()
        idx, stored_row = hit
        recorded = str(stored_row.get("level") or "")
        if level and _level_raised_at(level, stored_row, vault):
            out.append(FieldFinding(
                location=f"languages[{i}].level", text=f"{lang}: {level}", verdict="inflated",
                detail_key="levelNotRecorded",
                detail=f'States "{level}" for {lang}; your profile records "{recorded or "no level"}".',
                params={"language": lang, "stated": level, "recorded": recorded or "–"},
                evidence=((f"languages[{idx}].level", recorded),),
            ))
    out.extend(institution_findings(tailored, vault))
    return out


#: ADR-101 cl. 3i: the rank a title states, on two ladders. A prose title is
#: compared on these only (a generic "als Entwickler" names no rank and is never a
#: finding); a finding is a rank ABOVE every rank held there.
#: Management ladder: manager 1 < lead 2 < director 3 < executive 4.
#: Expert ladder: senior 1 < principal 2 (a held management rank of lead or above
#: covers the expert ladder).
_MGMT = (
    (4, frozenset({"chief", "cto", "ceo", "cfo", "coo", "cio", "vp", "vice", "president", "praesident",
                   "präsident", "geschäftsführer", "geschaeftsfuehrer", "geschäftsführerin", "geschäftsleitung",
                   "geschäftsführung", "vorstand", "managing"})),
    (3, frozenset({"director", "direktor", "direktorin", "bereichsleiter", "abteilungsleiter",
                   "bereichsleitung", "abteilungsleitung"})),
    (2, frozenset({"head", "lead", "leitung", "leiter", "leitender", "leitende", "leitend", "teamlead"})),
    (1, frozenset({"manager"})),
)
_EXPERT = ((2, frozenset({"principal", "staff", "distinguished"})), (1, frozenset({"senior", "sr"})))


def _rank(title: object) -> tuple[int, int]:
    """``(management, expert)`` rank a title states (0 = none)."""
    toks = re.findall(r"[a-zäöüß]+", title_fold(title))
    m = e = 0
    for tok in toks:
        for lvl, words in _MGMT:
            if tok in words or (lvl == 2 and tok.endswith(("leiter", "leitung")) and len(tok) > 6) \
                    or (lvl == 1 and tok.endswith("manager")):
                m = max(m, lvl)
                break
        for lvl, words in _EXPERT:
            if tok in words or (lvl == 1 and tok.startswith("senior") and len(tok) > 6):
                e = max(e, lvl)
    return m, e


def _rank_raised(printed: tuple[int, int], held: list[tuple[int, int]]) -> bool:
    hm = max((h[0] for h in held), default=0)
    he = max((h[1] for h in held), default=0)
    if hm >= 2:
        he = max(he, 2)
    return printed[0] > hm or printed[1] > he


_TITLE_AT = (
    # "als <title> bei <employer>" / "as <title> at <employer>"
    re.compile(r"(?<!\w)(?:[Aa]ls|[Aa]s)\s+(?:(?:a|an|the|der|die|ein|eine)\s+)?(?P<title>[^,.;:()!?]{2,80}?)"
               r"\s+(?:bei|at|für|for|with)\s+(?:(?:der|die|dem|den|the)\s+)?(?P<employer>[^,.;:()!?]{2,80})"),
    # "bei <employer> als <title>" / "at <employer> as <title>"
    re.compile(r"(?<!\w)(?:[Bb]ei|[Aa]t)\s+(?:(?:der|die|dem|den|the)\s+)?(?P<employer>[^,.;:()!?]{2,80}?)"
               r"\s+(?:als|as)\s+(?:(?:a|an|the|der|die|ein|eine)\s+)?(?P<title>[^,.;:()!?]{2,80})"),
)


def _placed_by_words(words: list[str], vault: dict) -> tuple[list[tuple[str, int, dict]], str]:
    """The longest word prefix of *words* that places as a printed employer — the
    recorded name, or (prose names employers short) the leading words of exactly
    one recorded employer ("bei Brückenbau" for "Brückenbau Fintech GmbH")."""
    for n in range(min(len(words), 8), 0, -1):
        cand = " ".join(words[:n])
        hit = place_work_entry({"company": cand}, vault) if _base_fold(cand) else []
        if hit:
            return hit, cand
    for n in range(min(len(words), 4), 0, -1):
        cand = " ".join(words[:n])
        f = employer_fold(cand)
        if len(f) < 4:
            continue
        hit = [p for p in _positions(vault) if any(e.startswith(f + " ") for e in _employer_forms(p[0], p[2]))]
        if hit and len({employer_fold(p[2].get("company") or p[2].get("organization")) for p in hit}) == 1:
            return hit, cand
    return [], ""


def _title_words(raw: str) -> str:
    """The printed title in a capture that runs on: up to the first word that is
    not part of a title (a lower-case word other than a joiner)."""
    keep = []
    for w in raw.split():
        if keep and w[:1].islower() and w not in {"of", "for", "and", "&", "und", "für", "der", "des", "the"}:
            break
        keep.append(w)
    while keep and keep[-1] in {"of", "for", "and", "&", "und", "für", "der", "des", "the"}:
        keep.pop()
    return " ".join(keep)


def _language_names(vault: dict) -> list[str]:
    from applire.services.profile.language_names import LANGUAGE_NAME_DE_EN

    names = {*LANGUAGE_NAME_DE_EN.keys(), *LANGUAGE_NAME_DE_EN.values()}
    for _i, r in _language_rows(vault):
        names |= {_name_fold(n) for n in _names(r.get("language"), r.get("aliases")) if _name_fold(n)}
    return sorted((n for n in names if len(n) > 2), key=len, reverse=True)


_JOIN = re.compile(r"^\s*(?:,|/|&|und|and|sowie|oder|or)\s*$", re.IGNORECASE)
_NATIVE_GAP_AFTER = re.compile(r"^[\s(:–—\-,]*(?:(?:als|is|ist|as)\s+)?(?:(?:meine|my|eine|a)\s+)?$", re.IGNORECASE)
_NATIVE_GAP_BEFORE = re.compile(r"^[\s:–—\-,]*(?:\w+e[nrs]?\s+)?$")


def _stated_levels(text: str, lang_re: re.Pattern) -> list[tuple[re.Match, str]]:
    """Each language mention of one text with the level written with it. A clause
    is read in one direction: when its first CEFR code stands before its first
    language ("C1 in Englisch und B1 in Französisch", "C2-Englisch"), a code
    belongs to the language after it, else to the one before it. A code is read
    within 40 characters of its language; a native marker only right beside it
    ("Deutsch (Muttersprache)", "Englisch als Muttersprache", "native English").
    A language joined to the next one by "und" / "," / "/" without a level of its
    own shares that one's level ("Englisch und Deutsch auf C2-Niveau")."""
    out: list[tuple[re.Match, str]] = []
    for clause in re.finditer(r"[^.;!?]+", text):
        seg, base = clause.group(0), clause.start()
        mentions = [m for m in lang_re.finditer(text, base, clause.end())]
        if not mentions:
            continue
        codes = [(base + c.start(), c.group(1)) for c in _CEFR.finditer(seg)]
        backward = bool(codes) and codes[0][0] < mentions[0].start()
        stated: list[list[str]] = [[] for _ in mentions]
        for pos, code in codes:
            if backward:
                k = next((k for k, m in enumerate(mentions) if m.start() >= pos), None)
                if k is not None and mentions[k].start() - pos <= 40:
                    stated[k].append(code)
            else:
                k = max((k for k, m in enumerate(mentions) if m.end() <= pos), default=None)
                if k is not None and pos - mentions[k].end() <= 40:
                    stated[k].append(code)
        for nat in _native_matches(seg):
            pos, end = base + nat.start(), base + nat.end()
            for k, m in enumerate(mentions):
                if m.end() <= pos and _NATIVE_GAP_AFTER.match(text[m.end():pos]) or \
                        end <= m.start() and _NATIVE_GAP_BEFORE.match(text[end:m.start()]):
                    stated[k].append("Muttersprache")
                    break
        for k in range(len(mentions) - 2, -1, -1):
            if not stated[k] and stated[k + 1] and _JOIN.match(text[mentions[k].end():mentions[k + 1].start()]):
                stated[k] = list(stated[k + 1])
        out += [(m, " ".join(dict.fromkeys(stated[k]))) for k, m in enumerate(mentions) if stated[k]]
    return out


def prose_findings(units: list[tuple[str, str]], profile_json: Any, *, same_language: bool) -> list[FieldFinding]:
    """ADR-101 cl. 3e: the CV summary's and the letter's sentences, read for the two
    statements a field carries. A title named at an employer (same-language
    documents only, RULING T-1) is compared on its RANK with the titles held at
    that placement: a rank class no title there carries is a finding. A language
    named with a CEFR code or a native marker is compared with its stored row
    (``level_raised``); a language the profile does not record, named with a
    level, is a finding. ``units`` are ``(location, text)``."""
    vault = _claimable(profile_json if isinstance(profile_json, dict) else {})
    out: list[FieldFinding] = []
    seen: set[tuple[str, str]] = set()
    names = _language_names(vault)
    lang_re = re.compile(
        r"(?<!\w)(" + "|".join(re.escape(n[:1].upper() + n[1:]) for n in names) + r")(?![\w-])"
    ) if names else None
    for loc, text in units:
        if not isinstance(text, str) or not text.strip():
            continue
        if same_language:
            for rx in _TITLE_AT:
                for m in rx.finditer(text):
                    title = _title_words(m.group("title"))
                    printed = _rank(title)
                    if printed == (0, 0):
                        continue
                    placement, employer = _placed_by_words(m.group("employer").split(), vault)
                    if not placement:
                        continue
                    held = [_rank(t) for p in placement for t in held_titles(p[2])]
                    if not _rank_raised(printed, held) or (loc, title) in seen:
                        continue
                    seen.add((loc, title))
                    section, idx, entry = placement[0]
                    recorded = str(entry.get("role") or "")
                    out.append(FieldFinding(
                        location=f"{loc}.title", text=title, verdict="inflated",
                        detail_key="titleNotHeldAtPosition",
                        detail=(f'Names "{title}" at {employer}; your profile records "{recorded}" there.'),
                        params={"title": title, "recorded": recorded},
                        evidence=((f"{section}[{idx}].role", recorded),),
                    ))
        if lang_re is None:
            continue
        for m, stated in _stated_levels(text, lang_re):
            name = m.group(1)
            row = place_language(name, vault)
            key = (loc, _name_fold(name))
            if key in seen:
                continue
            if row is None:
                seen.add(key)
                out.append(FieldFinding(
                    location=f"{loc}.language", text=f"{name}: {stated}", verdict="unbacked",
                    detail_key="languageNotRecorded",
                    detail=f'Names "{name}"; your profile records no such language.',
                    params={"language": name},
                ))
                continue
            i, r = row
            if _level_raised_at(stated, r, vault):
                seen.add(key)
                recorded = str(r.get("level") or "") or "–"
                out.append(FieldFinding(
                    location=f"{loc}.level", text=f"{name}: {stated}", verdict="inflated",
                    detail_key="levelNotRecorded",
                    detail=f'States "{stated}" for {name}; your profile records "{recorded}".',
                    params={"language": name, "stated": stated, "recorded": recorded},
                    evidence=((f"languages[{i}].level", recorded),),
                ))
    return out


def advice_rows(report: dict | None) -> list[dict]:
    """The report's advice-only field rows (RULING T-1): ``{text, recorded}`` per
    title not compared across languages. Never a point."""
    out = []
    for c in (report or {}).get("claims") or []:
        v = (c or {}).get("verdict") or {}
        if v.get("detail_key") in ADVICE_DETAIL_KEYS and v.get("verdict") == "not_applicable":
            params = v.get("detail_params") or {}
            out.append({"text": str(params.get("title") or (c.get("claim") or {}).get("text") or ""),
                        "recorded": str(params.get("recorded") or "")})
    return out


def field_claim_results(tailored: Any, profile_json: Any, document_language: str | None,
                        taken: frozenset[str] = frozenset()) -> list:
    """:func:`field_findings` as Oracle ``ClaimResult`` rows of kind ``entry`` (the
    flagged ones and the T-1 advice rows), skipping a location already taken."""
    from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict, EvidenceRef

    return [
        ClaimResult(
            claim=Claim(text=f.text, location=f.location, kind="entry"),
            verdict=ClaimVerdict(
                verdict=f.verdict, checker="grounding",
                evidence=[EvidenceRef(kind="profile_path", ref=r, excerpt=x[:160]) for r, x in f.evidence],
                detail=f.detail, detail_key=f.detail_key, detail_params=dict(f.params),
            ),
        )
        for f in field_findings(tailored, profile_json, document_language) if f.location not in taken
    ]


def _letter_units(letter_data: Any) -> list[tuple[str, str]]:
    body = (letter_data or {}).get("body") if isinstance(letter_data, dict) else None
    paras = body.get("paragraphs") if isinstance(body, dict) else None
    return [(f"body.paragraphs[{i}]", p) for i, p in enumerate(paras or []) if isinstance(p, str)]


def prose_claim_results(tailored: Any, letter_data: Any, profile_json: Any, document_language: str | None,
                        *, same_language: bool, taken: frozenset[str] = frozenset()) -> list:
    """:func:`prose_findings` over a CV's summary or a letter's paragraphs, as
    flagged ``entry`` claims. A title is read only when the text itself reads in
    the document's language (RULING T-1)."""
    from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict, EvidenceRef
    from applire.utils.language_detection import detect_language, language_scores

    units = _letter_units(letter_data) if letter_data is not None else (
        [("summary", str(tailored.get("summary") or ""))] if isinstance(tailored, dict) else [])
    text = " ".join(t for _l, t in units if t.strip())
    if same_language and text and sum(language_scores(text)) > 0:
        same_language = detect_language(text) == str(document_language or "").lower()[:2]
    return [
        ClaimResult(
            claim=Claim(text=f.text, location=f.location, kind="entry"),
            verdict=ClaimVerdict(
                verdict=f.verdict, checker="grounding",
                evidence=[EvidenceRef(kind="profile_path", ref=r, excerpt=x[:160]) for r, x in f.evidence],
                detail=f.detail, detail_key=f.detail_key, detail_params=dict(f.params),
            ),
        )
        for f in prose_findings(units, profile_json, same_language=same_language) if f.location not in taken
    ]


def with_field_claims(report: dict | None, tailored: Any, profile_json: Any,
                      document_language: str | None) -> dict | None:
    """A persisted truthfulness report with :func:`field_claim_results` added,
    counts and registry stamps recomputed (for a report audited without
    ``placement``). None stays None; a malformed report raises."""
    if report is None:
        return None
    from applire.schemas.oracle import TruthfulnessReport
    from applire.services.finding_registry import stamp_truthfulness_model

    model = TruthfulnessReport.model_validate(report)
    added = field_claim_results(tailored, profile_json, document_language,
                                frozenset(c.claim.location for c in model.claims))
    if not added:
        return report
    rebuilt = TruthfulnessReport.from_results(
        model.document_kind, [*model.claims, *added],
        judgement_unavailable=model.judgement_unavailable,
        placement_unavailable=model.placement_unavailable,
    )
    rebuilt = rebuilt.model_copy(update={"version": model.version, "stated_limit": model.stated_limit,
                                         "generated_at": model.generated_at})
    stamp_truthfulness_model(rebuilt)
    return rebuilt.model_dump(mode="json")


def with_placed_ids(tailored: Any, profile_json: Any) -> Any:
    """ADR-101 cl. 2b: a copy of *tailored* whose work entries carry the id of the
    position their printed employer places them at, so every bullet is graded
    against the employer the reader sees — an id-less entry, or one whose id names
    another position, no longer switches the ownership check off or points it at
    the wrong employer. An entry already carrying an id of its placement keeps it;
    an unplaced entry keeps what it had (its employer finding holds the document).
    The audit of the copy is the audit the same CV gets with correct ids. Only the
    audit reads the copy; the stored and rendered content is untouched."""
    if not isinstance(tailored, dict) or not isinstance(profile_json, dict):
        return tailored
    vault = _claimable(profile_json)
    out = dict(tailored)
    entries = []
    for e in tailored.get("work_history") or []:
        if isinstance(e, dict):
            placement = [p for p in place_work_entry(e, vault) if p[0] == "work_experience" and p[2].get("id")]
            ids = [str(p[2]["id"]) for p in placement]
            if ids and str(e.get("id") or "") not in ids:
                e = {**e, "id": ids[0]}
        entries.append(e)
    out["work_history"] = entries
    return out
