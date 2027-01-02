# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a program can know for certain about a document. Everything else is left to judgement.

These checks never talk to the person. They give the proofreader something to resolve, and
they decide which lines may not leave the house at all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cache

NUMBER_WORDS = {
    "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9,
    "zehn": 10, "elf": 11, "zwölf": 12, "fünfzehn": 15, "zwanzig": 20, "dreißig": 30,
    "vierzig": 40, "fünfzig": 50, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
}  # fmt: skip
_COMPOUND = r"(?:köpfig|jährig|monatig|wöchig|tägig|stellig|stufig|sprachig|fach|mal|er-team)"
_SCALE = {
    "tsd": 1e3, "tausend": 1e3, "thousand": 1e3, "k": 1e3, "t€": 1e3, "teur": 1e3,
    "mio": 1e6, "million": 1e6, "millionen": 1e6, "m": 1e6, "mn": 1e6,
    "mrd": 1e9, "milliarde": 1e9, "milliarden": 1e9, "billion": 1e9, "bn": 1e9,
}  # fmt: skip
_NUMBER = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[.,'’\u00a0\u202f ]\d{3})+(?!\d)(?:[.,]\d+)?|\d+(?:[.,]\d+)?)"
    r"(?:\s?(tsd|tausend|thousand|teur|t€|k|mio|millionen|million|mrd|milliarden|milliarde|billion|bn|mn|m)(?![a-zäöüß]))?",
    re.IGNORECASE,
)


@cache
def numbers(text: str) -> frozenset[float]:
    """All quantities in a text as plain values: '2,5 Mio. €', '1.200', 'achtköpfig', 'twelve'."""
    found: set[float] = set()
    for digits, scale in _NUMBER.findall(text):
        found.add(_value(digits) * _SCALE.get(scale.casefold(), 1))
    lower = text.casefold()
    for word, value in NUMBER_WORDS.items():
        if re.search(rf"\b{word}(?:{_COMPOUND}\w*)?\b", lower):
            found.add(float(value))
    return frozenset(found)


def _value(digits: str) -> float:
    digits = re.sub(r"['’\s\u00a0\u202f]", "", digits)
    if re.fullmatch(r"[1-9]\d{0,2}(?:[.,]\d{3})+", digits):
        return float(re.sub(r"[.,]", "", digits))
    head, sep, tail = digits.replace(",", ".").rpartition(".")
    return float(f"{head.replace('.', '')}.{tail}") if sep else float(digits)


# --- Do two texts disagree? ------------------------------------------------------------------------

UNFINISHED = re.compile(
    r"\b(?:geplant|planung läuft|pausier\w*|ruht|unterbrochen|in arbeit|laufend\w*|läuft"
    r"|noch nicht|noch offen|angefangen|begonnen|vorgesehen|unfertig|nicht (?:fertig|abgeschlossen)"
    r"|planned|paused?|on hold|in progress|not yet|ongoing|unfinished|under way|underway"
    r"|not (?:finished|complete\w*)|started to)\b",
    re.IGNORECASE,
)
HELPED = re.compile(
    r"unterstütz|begleitet|mitgewirkt|mitgearbeitet|mitgeholfen|beteiligt|mitarbeit\b|zugearbeitet"
    r"|\b(?:support(?:ed|ing)|assist|contribut|helped|participat|took part)",
    re.IGNORECASE,
)
LED = re.compile(
    r"geleitet|\bleitung|verantwort|geführt|\bführung|\b(?:led|lead|headed|managed|responsible|in charge)\b",
    re.IGNORECASE,
)


def unfinished(text: str) -> bool:
    """Says that something is planned, under way or on hold, not done."""
    return bool(UNFINISHED.search(text))


# --- Whose figure is it? ---------------------------------------------------------------------------

_OTHERS = re.compile(
    r"\w*(?:team|abteilung|firma|unternehmen|betrieb|standort|konzern|kolleg|vorgänger|instandhaltung)\w*"
    r"|\b(?:\w*werk(?:s|es)?|bereich(?:s|es)?|chef(?:in)?|\w+schicht|plant|company|department|site|division"
    r"|colleagues?|predecessor|boss|manager|maintenance)\b",
    re.IGNORECASE,
)
_BY_ITSELF = re.compile(
    r"\b(?:sank|sanken|gesunken|stieg|stiegen|gestiegen|fiel|fielen|gefallen|wuchs|gewachsen|runter|ging"
    r"|went|fell|dropped|rose|grew|sunk|fallen|risen|grown|increased|decreased)\b",
    re.IGNORECASE,
)
_SELF = re.compile(r"\b(?:ich|i)\b", re.IGNORECASE)


def whose(text: str, said: str) -> str:
    """The sentence a figure comes from, if it was someone else's and the text no longer says so.

    "The team cut lead time from 9 to 4 days" must not become "Cut lead time from 9 to 4 days".
    A sentence with an "I" in it is left to the model. "" if nothing got lost.
    """
    for sentence in re.split(r"(?<=[.!?])\s+|\n", said):
        if not numbers(text) & numbers(sentence) or _SELF.search(sentence):
            continue
        for sign in (_OTHERS, _BY_ITSELF):
            if sign.search(sentence) and not (_OTHERS.search(text) or _BY_ITSELF.search(text)):
                return sentence.strip()
    return ""


# --- How high is a job title? ----------------------------------------------------------------------

_RANK = re.compile(
    r"\b(?:head|lead|director|chief|c[etfio]o|principal|vp|president|partner)\b"
    r"|manager(?:in)?\b|leit(?:er|ung|end)|führer|führung|chef|vorstand|vorständ|direktor|prokurist|meister",
    re.IGNORECASE,
)
_TOP = re.compile(
    r"\b(?:(?<!in-)(?<!in )chief|c[etfio]o|managing director|(?<!vice )(?<!vice-)president)\b"
    r"|geschäftsführ|vorstand|vorständ",
    re.IGNORECASE,
)
_BELOW = re.compile(  # before the rank: "Deputy Head", but not "Leiter Interim Management"
    r"vertret|\bvize|\bdeputy\b|\bvice[ -](?!president)|\bacting\b|\binterim|\bassist|\bsous",
    re.IGNORECASE,
)
_BELOW_ANYWHERE = re.compile(
    r"stellv|\bstv\b|kommissar|\bi\.\s?V\b|(?:leitungs|führungs)assist"
    r"|\b(?:vertretungsweise|(?:in |zur |als )?vertretung|deputy|acting|interim\w*|assistant)\W*$",
    re.IGNORECASE,
)
_ONLY_BELOW = re.compile(
    r"\W*(?:stellv\w*|stv|kommissarisch\w*|i\.\s?V|vertretungsweise|(?:in |zur |als )?vertretung|deputy|acting"
    r"|ad interim|interim\w*|assistant)\W*",
    re.IGNORECASE,
)


def rank(title: str) -> int:
    """0 for no rank, 1 for a deputy, an assistant or a senior, 2 for who leads, 3 for the very top.

    Of several titles in one, "Kundenberaterin, stellv. Teamleitung", the highest counts. What only
    says deputy, as in "Teamleiter (stellv.)", belongs to the title before it.
    """
    parts: list[str] = []
    for part in re.split(r"[,;/|&()\n]|(?<!-) und |(?<!-) and ", title):
        if parts and _ONLY_BELOW.fullmatch(part):
            parts[-1] += f" {part.strip()}"
        elif part.strip():
            parts.append(part)

    def one(part: str) -> int:
        if lead := _RANK.search(part) or _TOP.search(part):
            below = _BELOW.search(part)
            if (below and below.start() < lead.start()) or _BELOW_ANYWHERE.search(part):
                return 1
            return 3 if _TOP.search(part) else 2
        return int(bool(re.search(r"\bsenior", part, re.IGNORECASE)))

    return max(map(one, parts), default=0)


# They work for whoever leads, and their titles name them: "Vorstandsassistentin", "PA to the CEO".
_FOR_A_LEADER = re.compile(r"assist|sekret|secretar|\bpa\b|referent|\boffice\b", re.IGNORECASE)


def at_odds(a: str, b: str) -> bool:
    """One is the title of a deputy or an assistant, the other of whoever leads. Not both are right."""

    def deputy(title: str) -> bool:
        return rank(title) == 1 and bool(_RANK.search(title) or _TOP.search(title))

    def leads(title: str) -> bool:
        return rank(title) > 1 and not _FOR_A_LEADER.search(title)

    return (deputy(a) and leads(b)) or (deputy(b) and leads(a))


def disagree(a: str, b: str) -> bool:
    """Two accounts of one thing that cannot both be told without asking.

    Each has a number the other does not know, one says done and the other does not, or one led
    where the other helped. More detail on one side only is no disagreement.
    """
    if numbers(a) - numbers(b) and numbers(b) - numbers(a):
        return True
    if unfinished(a) != unfinished(b):
        return True
    helped, led = (bool(p.search(a)) - bool(p.search(b)) for p in (HELPED, LED))
    return helped * led < 0


# --- Phrases that give a text away ----------------------------------------------------------------

_CLICHES = {
    "de": (
        r"mit großem interesse", r"hiermit bewerbe ich", r"sofort angesprochen", r"hoch ?motiviert",
        r"leidenschaft\w*", r"brenne für", r"ideale? (?:voraussetzung|ergänzung|kandidat)\w*",
        r"bestens geeignet", r"gehört für mich", r"heißt für mich", r"spannende\w* (?:herausforderung|aufgabe|umfeld)\w*",
        r"dynamische\w* (?:umfeld|team|unternehmen)\w*", r"umfangreiche\w* erfahrung\w*",
        r"umfassende\w* (?:erfahrung|kenntnis)\w*", r"fundierte\w* (?:kenntnis|erfahrung|wissen)\w*",
        r"ausgeprägte\w*", r"lösungsorientiert\w*", r"an der schnittstelle", r"nicht nur\b.*\bsondern auch",
        r"überzeuge ich sie gerne", r"würde mich (?:sehr )?freuen", r"maßgeblich", r"hands-on",
        r"stelle ich mich gerne", r"passt (?:perfekt|ideal)", r"perfekt\w*",
    ),
    "en": (
        r"i am writing to", r"excited (?:to|about)", r"thrilled", r"passion\w*",
        r"proven track record", r"results[- ]driven", r"dynamic", r"fast[- ]paced", r"leverag\w+",
        r"spearhead\w*", r"cutting[- ]edge", r"at the intersection", r"not only\b.*\bbut also",
        r"perfect (?:fit|match)", r"i believe (?:my|that)", r"welcome the opportunity", r"delve\w*",
        r"seamless\w*", r"extensive experience", r"deeply",
    ),
}  # fmt: skip


def cliches(text: str, language: str) -> list[str]:
    hits = (re.search(rf"\b{p}\b", text, re.IGNORECASE) for p in _CLICHES[language])
    return [hit.group(0) for hit in hits if hit]


# --- Lines against facts ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Statement:
    """A line with everything it is allowed to know."""

    id: str
    text: str
    support: str  # text of the cited facts and of the station they belong to
    cited: bool = True
    foreign: str = ""  # facts cited from another employer
    spans: frozenset[float] = frozenset()  # durations that follow from the dates
    bullet: bool = False


@dataclass(frozen=True)
class Remark:
    line: str
    text: str
    hard: bool = False  # may not leave the house unless resolved


@dataclass
class Yardstick:
    language: str
    record: str
    keywords: list[str] = field(default_factory=list)


def _terms(text: str) -> set[str]:
    """Names of tools, norms and systems: anything with a capital inside, or all capitals."""
    found = [t.strip(".,-/") for t in re.findall(r"\w[\w.+#/-]*[\w+#]", text)]
    names = {
        t
        for t in found
        if re.search(r"[a-zäöüß\d][A-ZÄÖÜ]|^[A-ZÄÖÜ][A-ZÄÖÜ\d./+-]+$|[a-zA-Z][#+]+$", t)
        or re.fullmatch(r"[a-z]{3,}\d+", t)  # auth0
    }
    # In "SCRUM-Einführung" the name is SCRUM. Shorter ones, as in "IT-Leitung", are mostly words.
    rest = (part for t in found if t not in names for part in t.split("-") if "-" in t)
    return names | {part for part in rest if re.fullmatch(r"[A-ZÄÖÜ][A-ZÄÖÜ\d]{3,}", part)}


def _contains(haystack: str, term: str) -> bool:
    if len(term) < 4:  # “PM” must not be found in “development”
        alone = rf"(?<![^\W_]){re.escape(term)}(?![^\W_])"
        return term in haystack or bool(re.search(alone, haystack, re.IGNORECASE))
    return re.sub(r"[\W_]+", "", term.casefold()) in re.sub(r"[\W_]+", "", haystack.casefold())


def alternatives(term: str) -> list[str]:
    """ "chemical / biotechnology": the ad is content with either."""
    return [x.strip() for x in term.split(" / ") if x.strip()]


def bare(text: str) -> str:
    """Without spaces, hyphens and case, so that a word broken at a line end still counts."""
    return re.sub(r"[\W_]+", "", text.replace("\ufffe", "").casefold())


def _found(word: str, words: set[str]) -> bool:
    """Endings may differ, and a long word may be part of a compound. ERP and 22 are what they are."""
    word = word.casefold()
    if len(word) < 5 or not word.isalpha():
        return not {word, word.removesuffix("s"), f"{word}s"}.isdisjoint(words)
    stem = re.sub(r"(en|er|es|em|e|n|s)$", "", word)
    return any(x.startswith(stem) or (len(stem) > 5 and stem in x) for x in words)


def mentions(text: str, term: str) -> bool:
    """Is this keyword in there, give or take an ending? Its words must stand close together."""
    if len(bare(term)) > 7 and bare(term) in bare(text):
        return True
    parts = [w for w in re.findall(r"[^\W_]+", term) if w not in _SMALL]
    size = len(parts) + 4 if len(parts) > 1 else 1
    for joint in ("", " "):  # a line end may have split a word, or stand between two
        words = re.findall(r"[^\W_]+", re.sub("[\x02\xad\ufffe]\\s*", joint, text).casefold())
        if not parts or not all(_found(p, set(words)) for p in parts):
            continue
        windows = (set(words[i : i + size]) for i in range(len(words)))
        if any(all(_found(p, w) for p in parts) for w in windows):
            return True
    return False


_SMALL = {"und", "von", "für", "in", "der", "die", "das", "and", "of", "for", "the", "to", "with"}


# The same thing in the other language, not a new claim.
_TRANSLATED = {"KI": "AI", "AI": "KI", "DSGVO": "GDPR", "GDPR": "DSGVO"}


def unknown_terms(text: str, support: str) -> list[str]:
    """Names in a text that its support does not know. FMEA/IQ/OQ is three names, not one."""

    def known(name: str) -> bool:
        parts = {name, *name.split("-")}
        parts |= {_TRANSLATED[x] for x in parts if x in _TRANSLATED}
        return any(_contains(support, part) for part in parts)

    return sorted(
        term
        for term in _terms(text)
        if not known(term) and not all(map(known, filter(None, term.split("/"))))
    )


def examine(statement: Statement, rule: Yardstick) -> list[Remark]:
    remarks: list[Remark] = []

    def remark(text: str, hard: bool = False) -> None:
        remarks.append(Remark(statement.id, text, hard))

    if not statement.cited:
        remark("names no fact it rests on", hard=True)
    if statement.foreign:
        remark(f"rests on facts from another station: {statement.foreign}", hard=True)
    loose = numbers(statement.text) - numbers(statement.support) - statement.spans
    if loose:
        listed = ", ".join(f"{n:g}" for n in sorted(loose))
        # Small counts can follow from listed facts; measured quantities cannot.
        hard = any(n > 12 or n != int(n) for n in loose) or "%" in statement.text
        remark(f"number not in its facts: {listed}", hard)
    for term in unknown_terms(statement.text, statement.support):
        known = _contains(rule.record, term)
        remark(
            f"“{term}” is not in its facts"
            + (" (but elsewhere in the record)" if known else " and nowhere in the record"),
            hard=not known,
        )
    for word in rule.keywords:
        if (
            len(word) > 2
            and _contains(statement.text, word)
            and not _contains(statement.support, word)
            and not _contains(rule.record, word)
        ):
            remark(f"uses the ad's term “{word}”, which the record does not contain")
    if found := cliches(statement.text, rule.language):
        remark("stock phrase: " + ", ".join(f"“{x}”" for x in found))
    if re.search(r"\[[^\]]*\]|\bX{2,}\b|\{\{", statement.text):
        remark("contains a placeholder", hard=True)
    if statement.bullet and len(statement.text) > 230:
        remark(f"{len(statement.text)} characters long, should be under 180")
    return remarks


def repeated(lines: list[tuple[str, str]]) -> list[Remark]:
    """Lines that say almost the same thing twice."""
    sets = [(i, {w for w in re.findall(r"\w{4,}", t.casefold())}) for i, t in lines]
    remarks = []
    for index, (line, words) in enumerate(sets):
        for other, before in sets[:index]:
            if len(words) > 3 and len(words & before) / len(words | before) > 0.6:
                remarks.append(Remark(line, f"repeats line {other}"))
                break
    return remarks
