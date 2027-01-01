# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""From a document to paper: content in, pages out, and where each line landed."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Any

import typst

from ..models import CV, Application, Job, Letter, Line, Profile, Station, Style
from ..record import in_order
from . import colour

HERE = Path(__file__).parent
FONTS = typst.Fonts(
    include_system_fonts=False, include_embedded_fonts=False, font_paths=[HERE / "fonts"]
)
FAMILIES = {"sans": "Source Sans 3", "plex": "IBM Plex Sans", "serif": "Source Serif 4"}
HOME_FONT = {"klar": "sans", "kante": "plex", "seite": "sans", "satz": "serif"}
PAGE_HEIGHT = 841.89

LABELS = {
    "de": {
        "work": "Berufserfahrung",
        "project": "Projekte",
        "education": "Ausbildung",
        "volunteer": "Ehrenamt",
        "other": "Weitere Stationen",
        "skills": "Kenntnisse",
        "languages": "Sprachen",
        "certificates": "Weiterbildung",
        "contact": "Kontakt",
        "born": "geb. am {date}",
        "born_in": "geb. am {date} in {place}",
        "now": "heute",
        "ongoing": "laufend",
        "since": "seit {date}",
        "cv": "Lebenslauf",
        "letter": "Anschreiben",
    },
    "en": {
        "work": "Experience",
        "project": "Projects",
        "education": "Education",
        "volunteer": "Volunteering",
        "other": "Other",
        "skills": "Skills",
        "languages": "Languages",
        "certificates": "Training and certificates",
        "contact": "Contact",
        "born": "born {date}",
        "born_in": "born {date} in {place}",
        "now": "present",
        "ongoing": "ongoing",
        "since": "since {date}",
        "cv": "CV",
        "letter": "Cover letter",
    },
}
_MONTHS = {
    "de": "Januar Februar März April Mai Juni Juli August September Oktober November Dezember",
    "en": "January February March April May June July August September October November December",
}


@dataclass(frozen=True)
class Box:
    """Where a line is on paper, as fractions of the page."""

    id: str
    page: int
    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class Paper:
    pages: list[str]  # SVG
    boxes: list[Box]
    data: dict[str, Any]
    template: str
    photo: bytes | None
    key: str


# --- Words and dates ----------------------------------------------------------------------------


def short_date(value: str) -> str:
    year, _, month = value.partition("-")
    return f"{month}/{year}" if month else year


def long_date(day: date, language: str) -> str:
    month = _MONTHS[language].split()[day.month - 1]
    return f"{day.day}. {month} {day.year}" if language == "de" else f"{day.day} {month} {day.year}"


def full_date(value: str) -> str:
    """1984-03-14 as 14.03.1984. Anything else stays the way the person wrote it."""
    parts = value.split("-")
    return (
        ".".join(reversed(parts)) if len(parts) == 3 and all(p.isdigit() for p in parts) else value
    )


def period(start: str, end: str, language: str) -> str:
    labels = LABELS[language]
    if end == "now":
        return f"{short_date(start)} – {labels['now']}" if start else labels["ongoing"]
    ends = [short_date(x) for x in (start, end) if x]
    return " – ".join(dict.fromkeys(ends))


# --- Content --------------------------------------------------------------------------------------


# A number stays with its unit: no line ends in "83" with the next one starting in "%".
# Nor does one end in "z." with the next one starting in "B."
_UNIT = re.compile(
    r"(?<=\d) (?=[%€$£]|(?:Mio|Mrd|Tsd|Millionen|Uhr|km|kg)\b)"
    r"|(?<=Mio\.|Mrd\.|Tsd\.) (?=[€$£])|(?<=\b[a-z]\.) (?=\w\.)"
)


def _line(line: Line) -> dict[str, str]:
    return {"id": line.id, "text": _UNIT.sub("\u00a0", line.text)}


def _contact(profile: Profile, language: str, with_birth: bool) -> list[dict[str, str]]:
    c = profile.contact
    place = ", ".join(x for x in (c.street, c.city) if x)
    parts = [{"text": place, "url": ""}, {"text": _phone(c.phone), "url": ""}]
    parts.append({"text": c.email, "url": f"mailto:{c.email}" if c.email else ""})
    for link in c.links:
        bare = link.removeprefix("https://").removeprefix("http://").rstrip("/")
        parts.append({"text": bare, "url": f"https://{bare}"})
    if with_birth and c.birth_date and language == "de":
        key = "born_in" if c.birth_place else "born"
        text = LABELS[language][key].format(date=full_date(c.birth_date), place=c.birth_place)
        parts.append({"text": text, "url": ""})
    return [p for p in parts if p["text"]]


def _phone(number: str) -> str:
    """+491701234567 is hard to dial from paper."""
    if found := re.fullmatch(r"(\+49|0)(1[5-7]\d)(\d{6,9})", number.strip()):
        country, network, rest = found.groups()
        return f"0{network} {rest}" if country == "0" else f"+49 {network} {rest}"
    return number


# LinkedIn writes "Mainz, Rheinland-Pfalz, Deutschland", in every language of the CV.
STATES = (
    "Baden-Württemberg|Bayern|Brandenburg|Hessen|Mecklenburg-Vorpommern|Niedersachsen|"
    "Nordrhein-Westfalen|Rheinland-Pfalz|Saarland|Sachsen|Sachsen-Anhalt|Schleswig-Holstein|Thüringen"
)


def _place(station: Station, language: str) -> str:
    where = re.sub(rf",\s*(?:{STATES})(?=,|$)", "", station.location)
    where = re.sub(r"(^|,\s*)Deutschland$", r"\1Germany", where)
    if language == "de":  # nobody in Germany needs to be told where Bonn is
        where = re.sub(r",\s*Germany$", "", where)
        where = re.sub(r"^Germany$", "Deutschland", where)
    if where and where.split(",")[0].casefold() in station.organisation.casefold():
        where = ""
    return ", ".join(x for x in (station.organisation, where) if x)


def cv_data(cv: CV, profile: Profile) -> dict[str, Any]:
    language = cv.language
    chosen = {s.station: s for s in cv.stations}
    kept = {x.id for x in [*profile.languages, *profile.certificates]}
    groups: dict[str, list[dict[str, Any]]] = {}
    for station in in_order(profile.stations):
        if pick := chosen.get(station.id):
            groups.setdefault(station.kind, []).append(
                {
                    "id": station.id,
                    "title": pick.title or station.title,
                    "place": _place(station, language),
                    "dates": period(station.start, station.end, language),
                    "lines": [_line(x) for x in pick.lines],
                }
            )
    return {
        "doc": "cv",
        "headline": _line(cv.headline),
        "summary": _line(cv.summary),
        "sections": [
            {"title": LABELS[language][kind], "entries": groups[kind]}
            for kind in ("work", "project", "education", "volunteer", "other")
            if kind in groups
        ],
        "skills": [g.model_dump() for g in cv.skills if g.items],
        "skills_first": cv.skills_first,
        "languages": [
            f"{x.name} ({x.level})" if x.level else x.name for x in cv.languages if x.id in kept
        ],
        "certificates": [
            {
                "id": c.id,
                "text": ", ".join(x for x in (c.name, c.issuer) if x),
                "date": short_date(c.date),
            }
            for c in cv.certificates
            if c.id in kept
        ],
        "contact": _contact(profile, language, with_birth=True),
    }


def recipient(job: Job) -> list[str]:
    """The lines above the letter: as the person wrote them, or what the ad gives away."""
    if job.recipient:
        return job.recipient.splitlines()
    person = " ".join(x for x in (job.contact.salutation, job.contact.name) if x)
    address = [x.strip() for x in job.company_address.replace("\n", ",").split(",") if x.strip()]
    return [x for x in (job.company, person, *address) if x]


def letter_data(letter: Letter, app: Application, profile: Profile, day: date) -> dict[str, Any]:
    city = profile.contact.city.lstrip("0123456789 ")
    when = long_date(day, letter.language)
    return {
        "doc": "letter",
        "contact": _contact(profile, letter.language, with_birth=False),
        "letter": {
            "recipient": recipient(app.job),
            "date": f"{city}, {when}" if city else when,
            "subject": _line(letter.subject),
            "salutation": _line(letter.salutation),
            "paragraphs": [_line(p) for p in letter.paragraphs],
            "closing": letter.closing,
            "enclosures": enclosures(letter.language, len(app.attachments)),
        },
    }


def enclosures(language: str, attachments: int) -> list[str]:
    """Only for certificates: that the CV comes with the letter, everybody can see."""
    if not attachments:
        return []
    return [
        "Anlagen: Lebenslauf, Zeugnisse" if language == "de" else "Enclosures: CV, certificates"
    ]


# --- Setting ----------------------------------------------------------------------------------------


class _Press:
    """One document on the press. Tries type sizes and spacing without touching the content."""

    def __init__(self, data: dict[str, Any], template: str, photo: bytes | None) -> None:
        self._folder = tempfile.TemporaryDirectory(prefix="applire-")
        root = Path(self._folder.name)
        shutil.copy(HERE / "templates" / "kit.typ", root)
        shutil.copy(HERE / "templates" / f"{template}.typ", root / "main.typ")
        if photo:
            (root / "photo.jpg").write_bytes(photo)
        self.data = data
        self._compiler = typst.Compiler(root / "main.typ", root=root, font_paths=FONTS)

    def __enter__(self) -> _Press:
        return self

    def __exit__(self, *_: object) -> None:
        self._folder.cleanup()

    def set(self, scale: float, air: float) -> tuple[int, float]:
        """Pages used, and how full the last one is."""
        self.data |= {"scale": scale, "air": air, "air_line": min(1.12, max(0.9, air**0.4))}
        self._inputs = {"data": json.dumps(self.data, ensure_ascii=False)}
        self._compiler.compile(format="svg", sys_inputs=self._inputs)
        end = self._query("<end>")[-1]
        return end["page"], (end["y"] / PAGE_HEIGHT)

    def _query(self, selector: str) -> list[dict[str, Any]]:
        """Asks the pages as they were last set."""
        return json.loads(self._compiler.query(selector, field="value"))

    def gaps(self) -> dict[str, float]:
        """How much of a page stays empty because the station after it began a new one."""
        ends = {i["id"]: i["y"] + i["h"] for i in self._query("<item>")}
        found: dict[str, float] = {}
        page, y = 1, ends.get(self.data["summary"]["id"], 0.0)
        for mark in self._query("<station>"):
            if not mark["end"] and mark["page"] > page:
                found[mark["id"]] = 1 - BOTTOM - y / PAGE_HEIGHT
            page, y = mark["page"], mark["y"]
        for entry in (e for s in self.data["sections"] for e in s["entries"] if e["lines"]):
            if ends[entry["lines"][-1]["id"]] > PAGE_HEIGHT * (1.01 - BOTTOM):
                found[entry["id"]] = 1.0  # taller than a page: it runs off the end
        return found

    def pages(self) -> list[str]:
        made = self._compiler.compile(format="svg", sys_inputs=self._inputs)
        return [p.decode() for p in (made if isinstance(made, list) else [made]) if p]

    def boxes(self) -> list[Box]:
        return [
            Box(
                i["id"],
                i["page"],
                i["x"] / 595.28,
                i["y"] / PAGE_HEIGHT,
                i["w"] / 595.28,
                i["h"] / PAGE_HEIGHT,
            )
            for i in self._query("<item>")
        ]

    def pdf(self) -> bytes:
        choices: list[list[Any]] = [["ua-1"], []]
        for standards in choices:  # tagged and accessible; plain only if that fails
            try:
                made = self._compiler.compile(
                    format="pdf", sys_inputs=self._inputs, pdf_standards=standards
                )
            except typst.TypstError:
                continue
            if isinstance(made, bytes):
                return made
        raise RuntimeError("typst made no PDF")


TIGHTER = [(1.0, 0.88), (0.98, 0.8), (0.96, 0.74), (0.94, 0.68), (0.92, 0.62), (0.9, 0.56)]
LOOSER = [1.3, 1.22, 1.14, 1.07]
SMALL_GAP, BIG_GAP = 0.08, 0.25  # of a page
BOTTOM = 0.057  # the margin, about the same in all templates
CV_PAGES = 2  # what trim makes room for, unless the person asks for something else


def _fit(press: _Press, most_pages: int) -> int:
    """Settle on sizes that end a page where a page should end, which is never within a station.

    A station that would leave a big hole or cost a page is the exception: it may be split.
    """
    entries = {e["id"]: e for s in press.data.get("sections", []) for e in s["entries"]}
    long = {id for id, e in entries.items() if len(e["lines"]) >= 4}
    for id in long:
        entries[id]["split"] = True
    least, _ = _sizes(press, most_pages)
    if least == 1:
        return least
    for id in long:
        entries[id]["split"] = False
    while True:
        pages, _ = _sizes(press, most_pages)
        gaps = {id: gap for id, gap in press.gaps().items() if id in long}
        if not gaps or (pages <= least and max(gaps.values()) <= BIG_GAP):
            break
        widest = max(gaps, key=lambda id: gaps[id])
        entries[widest]["split"] = True
        long.remove(widest)
    if pages > least:
        for id in long:
            entries[id]["split"] = True
        pages, _ = _sizes(press, most_pages)
    return pages


def _sizes(press: _Press, most_pages: int) -> tuple[int, float]:
    pages, fill = press.set(1, 1)
    wanted = pages
    if pages > most_pages:
        wanted = most_pages
    elif pages > 1 and fill < 0.34:
        wanted = pages - 1  # a few orphaned lines: pull them back
    if wanted < pages:
        # Pulling back a few lines is worth a little density. Obeying a page limit is worth more.
        for scale, air in TIGHTER if pages > most_pages else TIGHTER[:3]:
            now, now_fill = press.set(scale, air)
            if now <= wanted:
                return now, now_fill
        if pages > most_pages:
            return press.set(*TIGHTER[-1])
    # Room to breathe comes first, then what lets a station end on the page it began on.
    sizes = [(1.0, air) for air in LOOSER] if fill < 0.86 else []
    best, least = (1.0, 1.0), 1.0
    for size in [*sizes, (1.0, 1.0), *TIGHTER[:2]]:
        now, now_fill = press.set(*size)
        if now != pages or (size in sizes and now_fill >= 0.93):
            continue
        gap = max(press.gaps().values(), default=0.0)
        if gap < least:
            best, least = size, gap
        if gap <= SMALL_GAP:
            break
    return press.set(*best)


_BLANK: dict[str, Any] = {
    "headline": {"id": "", "text": ""},
    "summary": {"id": "", "text": ""},
    "sections": [],
    "skills": [],
    "skills_first": False,
    "languages": [],
    "certificates": [],
    "protected": "Applire",
}


def _protected(profile: Profile, extra: str) -> str:
    """A pattern for names that must not be hyphenated: people, companies, places, OpenAI."""
    c = profile.contact
    names = [c.name, c.city, extra, *(f"{s.organisation} {s.location}" for s in profile.stations)]
    words = {w for w in re.findall(r"\w{4,}", " ".join(names))}
    return "|".join([*sorted(map(re.escape, words), key=len, reverse=True), r"\w*\p{Ll}\p{Lu}\w*"])


def _prepare(
    data: dict[str, Any], profile: Profile, language: str, style: Style, photo: bytes | None
) -> dict[str, Any]:
    accent = style.accent
    return (
        _BLANK
        | data
        | {
            "lang": language,
            "name": profile.contact.name or "…",
            "title": f"{LABELS[language][data['doc']]} {profile.contact.name}".strip(),
            "labels": LABELS[language],
            "font": FAMILIES[style.font or HOME_FONT[style.template]],
            "accent": accent,
            "accent_text": colour.readable(accent),
            "on_accent": colour.ink_on(accent),
            "tint": colour.tint(accent),
            "photo": photo is not None,
        }
    )


_CACHE: OrderedDict[str, Paper] = OrderedDict()


def lay_out(
    doc: CV | Letter,
    app: Application,
    profile: Profile,
    photo: bytes | None = None,
    day: date | None = None,
) -> Paper:
    """Set a document. Same content, same paper: results are kept for a while."""
    style = app.style
    if isinstance(doc, CV):
        data = cv_data(doc, profile)
        most = doc.pages or CV_PAGES
        roomy = 3 if not doc.pages and len(profile.stations) > 9 else most
        shown = photo if style.photo else None
    else:
        data, most, shown = letter_data(doc, app, profile, day or date.today()), 1, None
        roomy = most
    data = _prepare(data, profile, doc.language, style, shown)
    data["protected"] = _protected(profile, app.job.company)
    seed = json.dumps(data, sort_keys=True) + f"{style.template} {most} {roomy}"
    key = sha256(seed.encode() + (shown or b"")).hexdigest()[:20]
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    with _Press(data, style.template, shown) as press:
        # Many stations may take a third page, but only for what does not fit on two. Two pages
        # that come about by themselves stay as they are, and are not set any smaller.
        if _fit(press, roomy) > most and roomy > most and _fit(press, most) > most:
            _fit(press, roomy)
        paper = Paper(press.pages(), press.boxes(), dict(press.data), style.template, shown, key)
    _CACHE[key] = paper
    if len(_CACHE) > 60:
        _CACHE.popitem(last=False)
    return paper


def cached(key: str) -> Paper | None:
    return _CACHE.get(key)


def to_pdf(paper: Paper) -> bytes:
    data = dict(paper.data)
    with _Press(data, paper.template, paper.photo) as press:
        press.set(data["scale"], data["air"])
        return press.pdf()


def trim(
    cv: CV, app: Application, profile: Profile, photo: bytes | None, most: int = CV_PAGES
) -> CV:
    """If it cannot fit even when set tightly, let go of what matters least, oldest first."""
    style = app.style
    for _ in range(40):
        shown = photo if style.photo else None
        data = _prepare(cv_data(cv, profile), profile, cv.language, style, shown)
        for entry in (e for s in data["sections"] for e in s["entries"]):
            entry["split"] = True  # nothing is dropped only to keep a station on one page
        with _Press(data, style.template, shown) as press:
            pages, _fill = press.set(*TIGHTER[3])
        if pages <= most:
            break
        old_first = [s for s in reversed(cv.stations) if s.lines]
        candidates = [
            (line.weight, n, s, line) for n, s in enumerate(old_first) for line in s.lines
        ]
        if not candidates:
            break
        _, _, station, line = min(candidates, key=lambda c: (c[0], c[1]))
        station.lines.remove(line)
    return cv
