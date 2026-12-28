# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Does a wording an agent brings rest on what is known and what the person said?

Three answers. What a program can compare is refused if it is new: numbers, names, tools, titles, a
bigger part than was told, a "not yet" that got lost. What it cannot compare, a synonym or a
translation, may pass, but as the agent's own word, and the person is shown which words those are.
Everything else is theirs already. In doubt a word counts as a name: refusing costs the agent
another try, a tool nobody has used costs the person an interview.
"""

from __future__ import annotations

import re
import unicodedata

from .check import HELPED, LED, NUMBER_WORDS, UNFINISHED, numbers, unknown_terms

_NOT = re.compile(
    r"\b(?:nicht|kein\w*|nie|niemals|ohne|weder|nein|nee|not|no|never|without|neither|nor|\w+n[’']t)\b"
    r"(?! (?:nur|only)\b)",
    re.IGNORECASE,
)
_CLAUSE = re.compile(r"[.;:!?,–—]\s+|\s[–—-]\s|\n|\b(?:aber|sondern|but|instead)\b", re.IGNORECASE)

# --- How big a part it was, in both languages ---

_DID_LEAD = re.compile(
    r"geleitet|verantwort|geführt|\b(?:led|headed|managed|responsible|in charge)\b", re.IGNORECASE
)
_IN_CHARGE = re.compile(
    r"gesteuert|federführ|maßgeblich|beaufsichtig|vorgesetzt|\b(?:leitend|führend|direct(?:ed|ing)\b|overs(?:aw|ee)"
    r"|supervis|spearhead|own(?:ed|ing)\b|ran\b|running\b|chaired|heading\b|promot|beförder)",
    re.IGNORECASE,
)
_COORDINATED = re.compile(r"[ck]oordin", re.IGNORECASE)
_AIDED = re.compile(
    rf"{HELPED.pattern}|geholfen|mithilf|\bhilfe\b|zugeschaut|zugesehen|hospitiert|\b(?:aided|involved in|watched"
    r"|observed|shadowed)\b",
    re.IGNORECASE,
)
_DEPUTY = re.compile(
    r"vertret(?:en|ung)|eingesprungen|\b(?:deput|stood in|standing in|filled in|filling in|cover(?:ed|ing) for|acting"
    r"|substitut)",
    re.IGNORECASE,
)
_LITTLE = re.compile(
    r"\b(?:bisschen|wenig|kaum|grundkenntnisse|grundlagen|nur einmal|ein einziges mal|selten|gelegentlich|manchmal"
    r"|basics?|a bit|a little|only once|hardly|barely|rarely|occasional(?:ly)?|sometimes)\b",
    re.IGNORECASE,
)
_ALONE = re.compile(
    r"\b(?:allein\w*|selbst|selbstständig|selbständig|eigenständig|alone|myself|on my own)\b",
    re.IGNORECASE,
)
_DONE = re.compile(
    r"\b(?:fertig\w*|abgeschlossen|beendet|finished|completed|done)\b", re.IGNORECASE
)

# --- Which words carry no claim, and which are surely no name ---

_GERMAN = frozenset(
    """
    ab als am an auch auf aus bei beim bis da dabei damit dann das dass dem den der des dessen die dies diese
    diesem diesen dieser dieses durch ein eine einem einen einer eines er es für gegen habe haben hat hatte
    ich ihr ihre im in ins ist ja mein meine meinem meinen meiner meines mich mir mit nach nicht noch nur ob
    oder seit sie sich sind so sowie über um und uns unser unsere unter vom von vor war waren was wegen wenn
    werden wie wir wird wo worden wurde wurden zu zum zur zwischen während kein keine keinen keiner
    """.split()  # noqa: SIM905
)
_ENGLISH = frozenset(
    """
    a about after also am an and are as at be been before between by did do for from had has have he her his
    i in into is it its me my not of on or our she since so that the their them then there these they this
    those through to under until was we were when where which while who with within
    """.split()  # noqa: SIM905
)
_LINKS = _GERMAN | _ENGLISH
_NOD = frozenset(
    """
    ja jo jep genau stimmt richtig korrekt okay ok passt klar gerne gut klingt mach bitte danke eben
    yes yeah yep right correct exactly sure fine good sounds true please thanks great
    """.split()  # noqa: SIM905
)
_QUANTITY = re.compile(
    r"\w*(?:zehn|zig|ßig|hundert|tausend|million|milliard)\w*|\w*dutzend\w*|\w*(?:halb|doppel|dreifach|vierfach)\w*"
    r"|hälfte|drittel|viertel|zweimal|dreimal|half|halv\w+|doubl\w+|tripl\w+|quadrupl\w+|twice|thrice|dozens?"
    r"|hundreds?|thousands?|\w+(?:teen|ty)fold|(?:thir|four|fif|six|seven|eigh|nine)teen|(?:six|seven|eigh|nine)ty"
    r"|januar|februar|märz|april|juni|juli|august|september|oktober|november|dezember"
    r"|january|february|march|june|july|october|december",
    re.IGNORECASE,
)
_TITLE = re.compile(
    r"\w*(?:leiter(?:in|innen)?|leitung|chef(?:in)?|manager(?:in)?|direktor(?:in)?|vorstand|meister(?:in)?|expert\w*"
    r"|spezialist\w*|specialist\w*|berater(?:in)?|consultant|ingenieur\w*|engineer|architekt\w*|architect|director"
    r"|supervisor|leader|head|lead|president|officer|professor\w*|doktor\w*|bachelor|master|diplom\w*|magister"
    r"|promotion|studium|studiert|studied|degree|graduat\w*|absolvent\w*|abschluss|zertifi\w*|certifi\w*|lizen[sz]\w*"
    r"|licen[sc]e\w*|universität\w*|university|hochschul\w*|college|ministeri\w*|ministry|bundes\w+|landes\w+)",
    re.IGNORECASE,
)
# Tools and firms that would pass for ordinary words, by their spelling or their ending
_KNOWN_NAMES = frozenset(
    """
    access agile airtable ansible asana atlassian autocad azure blender boeing catia citrix cobol confluence datev
    django docker excel figma fortran git github gitlab golang google hubspot illustrator indesign java javascript
    jenkins jira kanban keynote kotlin kubernetes lean lexware linux looker matlab maven microsoft miro mongodb mysql
    navision node notion numpy office oracle outlook pandas photoshop postgres postgresql powerpoint prince puppet
    python pytorch rails react redis revit ruby rust salesforce samsung scala scrum selenium sharepoint shopify siemens
    sigma simulink slack snowflake solidworks spark spring sql stata swift tableau teams tensorflow terraform trello
    typescript unity unix visio vue windows wordpress workday zapier zendesk zoom
    """.split()  # noqa: SIM905
)
# What a noun that is no name may end in, or a word that stands first and is therefore a capital
_NOUN = re.compile(
    r"\w*(?:\w{3}(?:ung|ungen|heit|heiten|keit|keiten|schaft|schaften|tion|tionen|ität|itäten|nisse?|tions?|ments?|ness)"
    r"|(?:quote|rate|zahl|zeit|kost|preis|umsatz|umsätz|gewinn|ergebnis|erfolg|ziel|bild|plan|plän|konzept|entwurf|entwürf"
    r"|modell|prozess|verfahren|ablauf|abläuf|projekt|aufgabe|arbeit|bereich|abteilung|gruppe|team|kunde|kund|gast|gäst"
    r"|patient|mitarbeiter|mitarbeitend|kolleg|azubi|auszubildend|nutzer|anwender|lieferant|partner|produkt|ware|waren"
    r"|lager|bestand|beständ|bestellung|auftrag|aufträg|anfrage|frage|antwort|gespräch|termin|bericht|text|dokument|unterlage"
    r"|datei|daten|system|anwendung|programm|werkzeug|gerät|maschine|anlage|technik|methode|standard|regel|qualität|fehler"
    r"|mangel|mängel|problem|lösung|schritt|stufe|phase|beginn|anfang|ende|woche|monat|jahr|tag|stunde|menge|anzahl|teil"
    r"|platz|plätz|raum|räum|ort|stelle|weg|markt|märkt|verkauf|einkauf|vertrieb|service|betrieb|büro|lohn|geld|budget"
    r"|schulung|kurs|thema|themen|inhalt|idee|grundlage|übersicht|liste|tabelle|vorlage|konto|konten|rechnung|vertrag"
    r"|verträg|aufbau|umbau|abbau|ausbau|umzug|wechsel|einsatz|einsätz|zugang|umgang|hilfe|pflege|garten|gärt)"
    r"(?:e|en|er|ern|n|s|es|innen|in)?"
    r"|(?:concept|plan|process|project|customer|client|team|result|cost|rate|error|report|system|platform|application"
    r"|approach|design|solution|model|strategy|rollout|workflow|goal|target|work|task|staff|user|product|service|order)s?)",
    re.IGNORECASE,
)
_FIRST = re.compile(
    r"\w{2,}(?:ed|ing|ly)|(?:ge|be|ver|ent|er|zer|ab|an|auf|aus|ein|um|vor|zu|mit|über|unter)\w*"
    r"(?:iert|ickelt|stellt|beitet|führt|setzt|baut|bracht|legt|plant|nommen|schrieben|holfen|macht|senkt|bessert|kauft)"
    r"|\w+(?:iert|lich|isch|weise|sam)|(?:erfolg|umfang|zahl)reich|built|wrote|made|set|cut|kept|gave|took|held|taught|sold"
    r"|bought|grew|brought|drew|new|sehr|gute?|neue?|viele|mehrere|regelmäßig\w*|täglich\w*",
    re.IGNORECASE,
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


# --- Is it all there? -----------------------------------------------------------------------------


def _loose(text: str, support: str) -> list[str]:
    """Words that nothing in the support says, whatever their ending."""
    known = set(_plain_words(support))
    return [
        w
        for w in dict.fromkeys(_plain_words(text))
        if w.casefold() not in _LINKS | NUMBER_WORDS.keys() and not any(_akin(w, k) for k in known)
    ]


def _ordinary(word: str, first: bool) -> bool:
    """Surely no name, number or title. A German noun is a capital too, so its form has to say it."""
    if any(not unicodedata.name(c, "").startswith("LATIN") for c in word):
        return False  # a letter that only looks like one of ours
    if _QUANTITY.fullmatch(word) or _TITLE.fullmatch(word) or word.casefold() in _KNOWN_NAMES:
        return False
    if word.islower() or _NOUN.fullmatch(word):
        return True
    return first and bool(_FIRST.fullmatch(word))


def _denials(clause: str) -> list[str]:
    return sorted(re.sub(r"^kein\w*", "kein", x.casefold()) for x in _NOT.findall(clause))


def _content(text: str) -> list[str]:
    return [
        w for w in _plain_words(text) if w.casefold() not in _LINKS | _NOD | NUMBER_WORDS.keys()
    ]


def _language(text: str) -> str:
    words = [w.casefold() for w in _plain_words(text)]
    german, english = (sum(w in x for w in words) for x in (_GERMAN - _ENGLISH, _ENGLISH - _GERMAN))
    return "" if german == english else "de" if german > english else "en"


def _beyond(clause: str, said: str, denied: str, first: set[str], own: list[str] | None) -> str:
    """Why not, or "". With `own`, ordinary words that are new are collected there instead."""
    if new := numbers(clause) - numbers(said):
        return "the number " + ", ".join(f"{n:g}" for n in sorted(new))
    if new := unknown_terms(clause, said):
        return _listed(new)
    if signs := [c for c in "%€$£" if c in clause and c not in said]:
        return _listed(signs)
    for sign, enough in (
        (LED, LED),
        (_DID_LEAD, _DID_LEAD),  # reporting to "die Leitung" is not having led
        (_IN_CHARGE, _DID_LEAD),
        (_COORDINATED, _DID_LEAD),
    ):
        if (big := sign.search(clause)) and not (sign.search(said) or enough.search(said)):
            return _listed([big[0]])
    loose = _loose(clause, said)
    if own is None:
        return _listed(loose)
    no = [w for w in loose if any(_akin(w, d) for d in _plain_words(denied))]
    if no:
        return f"{_listed(no)}, which the person denied"
    if strange := [w for w in loose if not (LED.search(w) or _ordinary(w, w in first))]:
        return f"{_listed(strange)}, which may be a name, a title or an amount"
    own += [w for w in loose if w not in own]
    return ""


def _listed(words: list[str]) -> str:
    return ", ".join(f"“{w}”" for w in words)


def overstated(
    text: str, before: str, words: str, around: str = "", own: list[str] | None = None
) -> str:
    """What the text claims beyond its grounds, for whoever proposed it. "" if nothing.

    `before` is what the entry said and was quoted for, `words` what the person says now, which may
    correct it. `around` can be named too: the employer, or the other fields of a certificate.
    `own` takes the words that are neither, if such words may pass at all. Names of skills,
    certificates and stations leave it out: there every word is the claim.
    """
    grounds = f"{before}\n{words}\n{around}"
    sure, no = affirmed(grounds), [c for c in _clauses(grounds) if _NOT.search(c)]
    first = set(re.findall(r"(?:^|[.;:!?(]\s*)([^\W\d_]+)", text))
    for clause in _clauses(text):
        # Only a "not" can rest on a "not", and only on the very same one. "Paused" on a "not yet".
        same = [c for c in no if _denials(clause) and _denials(c) == _denials(clause)]
        if UNFINISHED.search(clause):
            same += [c for c in no if UNFINISHED.search(c)]
        reason = ""
        for more in ["", *same]:
            found: list[str] | None = None if own is None else []
            rest = "\n".join(c for c in no if c != more)
            reason = _beyond(clause, f"{sure}\n{more}", rest, first, found)
            if not reason:
                if own is not None and found:
                    own += [w for w in found if w not in own]
                break
        if reason:
            return reason
    return _understood(text, before, words, bool(own))


def _understood(text: str, before: str, words: str, foreign: bool) -> str:
    """What was said to make it smaller, and is gone. `foreign`: the text has words of its own."""
    # Another sentence may well speak of helping elsewhere. In other words, nobody can tell.
    mine = _content(text)
    near = "\n".join(
        c for c in _clauses(words) if foreign or any(_akin(m, w) for m in mine for w in _content(c))
    )
    for sign, undone in (
        (_AIDED, (LED, _ALONE)),
        (_DEPUTY, (_ALONE,)),
        (_LITTLE, ()),
        (UNFINISHED, (_DONE,)),
    ):
        if sign.search(text):
            continue
        settled = any(p.search(affirmed(words)) for p in undone)
        if (found := sign.search(near)) or ((found := sign.search(before)) and not settled):
            return f"more than was said: “{found[0]}” is missing"
    if foreign and not _NOT.search(text) and _language(text) != _language(words):
        # A no in one language and a claim in the other: they may well be about the same thing.
        for clause in _clauses(words):
            if _NOT.search(clause) and not UNFINISHED.search(clause) and _content(clause):
                return f"the person said “{clause.strip()}”, and it is not clear that this is about something else"
    return ""


def nod(words: str) -> bool:
    """Only a yes. It says nothing by itself."""
    return not _content(words) and not numbers(words)
