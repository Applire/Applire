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

_WORDS = {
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
    for word, value in _WORDS.items():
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

_UNFINISHED = re.compile(
    r"\b(?:geplant|planung läuft|pausier\w*|ruht|unterbrochen|in arbeit|laufend\w*|läuft"
    r"|noch nicht|noch offen|angefangen|begonnen|vorgesehen|unfertig|nicht (?:fertig|abgeschlossen)"
    r"|planned|paused?|on hold|in progress|not yet|ongoing|unfinished|under way|underway"
    r"|not (?:finished|complete\w*)|started to)\b",
    re.IGNORECASE,
)
_HELPED = re.compile(
    r"unterstütz|begleitet|mitgewirkt|mitgearbeitet|mitgeholfen|beteiligt|mitarbeit\b|zugearbeitet"
    r"|\b(?:support(?:ed|ing)|assist|contribut|helped|participat|took part)",
    re.IGNORECASE,
)
_LED = re.compile(
    r"geleitet|\bleitung|verantwort|geführt|\bführung|\b(?:led|lead|headed|managed|responsible|in charge)\b",
    re.IGNORECASE,
)


def unfinished(text: str) -> bool:
    """Says that something is planned, under way or on hold, not done."""
    return bool(_UNFINISHED.search(text))


def disagree(a: str, b: str) -> bool:
    """Two accounts of one thing that cannot both be told without asking.

    Each has a number the other does not know, one says done and the other does not, or one led
    where the other helped. More detail on one side only is no disagreement.
    """
    if numbers(a) - numbers(b) and numbers(b) - numbers(a):
        return True
    if unfinished(a) != unfinished(b):
        return True
    helped, led = (bool(p.search(a)) - bool(p.search(b)) for p in (_HELPED, _LED))
    return helped * led < 0


# --- Is it all there? -----------------------------------------------------------------------------
#
# For texts nobody has looked at yet, brought by someone who may want to please. Stricter than the
# checks on a document: there a proofreader follows, here only the person's click does.

_NOT = re.compile(
    r"\b(?:nicht|kein\w*|nie|niemals|ohne|weder|nein|not|no|never|without|neither|nor|\w+n[’']t)\b(?! (?:nur|only)\b)",
    re.IGNORECASE,
)
_CLAUSE = re.compile(r"[.;:!?,–—]\s+|\s[–—-]\s|\n|\b(?:aber|sondern|but|instead)\b", re.IGNORECASE)
_DID_LEAD = re.compile(
    r"geleitet|verantwort|geführt|\b(?:led|headed|managed|responsible|in charge)\b", re.IGNORECASE
)
_DEPUTY = re.compile(
    r"vertret(?:en|ung)|in vertretung|eingesprungen|\b(?:deput|stood in|filled in|filling in|covered for|covering for|acting)",
    re.IGNORECASE,
)
_LITTLE = re.compile(
    r"\b(?:bisschen|wenig|kaum|grundkenntnisse|grundlagen|nur einmal|ein einziges mal|basics?|a bit|a little|only once|hardly|barely)\b",
    re.IGNORECASE,
)
_ALONE = re.compile(
    r"\b(?:allein\w*|selbst|selbstständig|selbständig|eigenständig|alone|myself|on my own)\b",
    re.IGNORECASE,
)
_DONE = re.compile(
    r"\b(?:fertig\w*|abgeschlossen|beendet|finished|completed|done)\b", re.IGNORECASE
)
_LINKS = frozenset(
    re.findall(
        r"\w+",
        """
    ab als am an auch auf aus bei beim bis da dabei damit dann das dass dem den der des dessen die dies diese
    diesem diesen dieser dieses durch ein eine einem einen einer eines er es für gegen habe haben hat hatte
    ich ihr ihre im in ins ist ja mein meine meinem meinen meiner meines mich mir mit nach nicht noch nur ob
    oder seit sie sich sind so sowie über um und uns unser unsere unter vom von vor war waren was wegen wenn
    werden wie wir wird wo worden wurde wurden zu zum zur zwischen während kein keine keinen keiner
    a about after also am an and are as at be been before between by did do for from had has have he her his
    i in into is it its me my not of on or our she since so that the their them then there these they this
    those through to under until was we were when where which while who with within
    """,
    )
)
# Endings that turn a word into the same word. "-er" is not one: who worked in a team did not lead it.
_ENDINGS = frozenset(
    ["", "e", "en", "es", "em", "n", "s", "t", "te", "ten", "et", "ete", "eten", "end", "ende", "enden",
     "ung", "ungen", "ed", "d", "ing", "ion", "ions", "ation", "ations"]
)  # fmt: skip


def _clauses(text: str) -> list[str]:
    return [x for x in _CLAUSE.split(text) if x.strip()]


def affirmed(text: str) -> str:
    """Without the clauses that say no. Whoever says "I never used SAP" has not shown SAP."""
    return "\n".join(x for x in _clauses(text) if not _NOT.search(x))


def _plain_words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+", text)


def _akin(word: str, known: str) -> bool:
    """Bearbeitung and bearbeitet, Kunden and Kundenberatung. Not Leiter and Leitung."""
    a, b = word.casefold(), known.casefold()
    if a == b:
        return True
    if len(a) >= 4 and (b.startswith(a) and len(b) - len(a) >= 5):
        return True  # the first part of a compound
    if len(a) >= 5 and b.endswith(a) and len(b) - len(a) >= 4:
        return True  # and the last
    # angelegt, anlegen: the participle has a "ge" that the verb has not
    pairs = [(x, y) for x in {a, a.replace("ge", "", 1)} for y in {b, b.replace("ge", "", 1)}]
    for x, y in pairs:
        same = next((i for i, (p, q) in enumerate(zip(x, y, strict=False)) if p != q), None)
        same = min(len(x), len(y)) if same is None else same
        ends = {x[same:], y[same:]}
        if same >= min(4, len(x)) and same >= 3 and ends <= _ENDINGS:
            return True
        # An adjective may end in "-er". A noun that does is somebody's role.
        if same >= 4 and word.islower() and ends <= {"er", "e", "en", "es", "em"}:
            return True
    return False


def loose_words(text: str, support: str) -> list[str]:
    """Words in a text that nothing in its support says, whatever their ending."""
    known = {w for w in _plain_words(support)}
    return list(
        dict.fromkeys(
            w
            for w in _plain_words(text)
            if w.casefold() not in _LINKS
            and w.casefold() not in _WORDS
            and not any(_akin(w, k) for k in known)
        )
    )


def _denials(clause: str) -> list[str]:
    return sorted(re.sub(r"^kein\w*", "kein", x.casefold()) for x in _NOT.findall(clause))


def _beyond(clause: str, said: str) -> str:
    if new := numbers(clause) - numbers(said):
        return "the number " + ", ".join(f"{n:g}" for n in sorted(new))
    if new := unknown_terms(clause, said) or loose_words(clause, said):
        return ", ".join(f"“{w}”" for w in new)
    if signs := [c for c in "%€$£" if c in clause and c not in said]:
        return ", ".join(f"“{c}”" for c in signs)
    for sign in (_LED, _DID_LEAD):  # reporting to "die Leitung" is not having led
        if (led := sign.search(clause)) and not sign.search(said):
            return f"“{led[0]}”"
    return ""


def overstated(text: str, before: str, words: str, around: str = "") -> str:
    """What the text claims beyond its grounds, for whoever proposed it. "" if nothing.

    `before` is what the entry said and was quoted for, `words` what the person says now, which may
    correct it. `around` can be named too: the employer, or the other fields of a certificate.
    """
    grounds = f"{before}\n{words}\n{around}"
    sure = affirmed(grounds)
    for clause in _clauses(text):
        reason = _beyond(clause, sure)
        if reason and (no := _denials(clause)):
            # Only a "not" can rest on a "not", and only on the very same one.
            denied = (c for c in _clauses(grounds) if _denials(c) == no)
            if any(not _beyond(clause, f"{sure}\n{c}") for c in denied):
                reason = ""
        if reason:
            return reason
    # The person's words that this is about. Another sentence may well speak of helping elsewhere.
    mine = [w for w in _plain_words(text) if w.casefold() not in _LINKS]
    near = "\n".join(
        c for c in _clauses(words) if any(_akin(m, w) for m in mine for w in _plain_words(c))
    )
    for sign, undone in (
        (_HELPED, (_LED, _ALONE)),
        (_DEPUTY, (_ALONE,)),
        (_LITTLE, ()),
        (_UNFINISHED, (_DONE,)),
    ):
        if sign.search(text):
            continue
        settled = any(p.search(affirmed(words)) for p in undone)
        if (found := sign.search(near)) or ((found := sign.search(before)) and not settled):
            return f"more than was said: “{found[0]}” is missing"
    return ""


# --- Phrases that give a text away ----------------------------------------------------------------

_CLICHES = {
    "de": (
        r"mit großem interesse", r"hiermit bewerbe ich", r"sofort angesprochen", r"hoch ?motiviert",
        r"leidenschaft\w*", r"brenne für", r"ideale? (?:voraussetzung|ergänzung|kandidat)\w*",
        r"bestens geeignet", r"spannende\w* (?:herausforderung|aufgabe|umfeld)\w*",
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
    found = (t.strip(".,-/") for t in re.findall(r"\w[\w.+#/-]*[\w+#]", text))
    return {
        t
        for t in found
        if re.search(r"[a-zäöüß\d][A-ZÄÖÜ]|^[A-ZÄÖÜ][A-ZÄÖÜ\d./+-]+$|[a-zA-Z][#+]+$", t)
    }


def _contains(haystack: str, term: str) -> bool:
    if len(term) < 4:  # “PM” must not be found in “development”
        alone = rf"(?<![^\W_]){re.escape(term)}(?![^\W_])"
        return term in haystack or bool(re.search(alone, haystack, re.IGNORECASE))
    return re.sub(r"[\W_]+", "", term.casefold()) in re.sub(r"[\W_]+", "", haystack.casefold())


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
_TRANSLATED = {"KI": "AI", "AI": "KI"}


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
