# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""Letter pipeline v2 (ADR-094 clause L, US369 / #779): the model writes, code checks.

Everything here is a FACT computed by code (ADR-062 clause 1) or a field whose
truth is a vault / user / system fact. Nothing in this module rewrites a sentence
the model wrote.

* :func:`letter_pipeline` — the ``LETTER_PIPELINE`` switch (``v2`` default since
  ruling W3-7, 2026-10-18; ``v1`` opts out, documented in ``.env.example``).
* :func:`letter_language_fact` — which body sentences are not written in the
  document's language. THE per-item predicate is
  ``utils.language_detection.item_language_mismatch`` (ADR-066: the same one the
  CV's ``document-language`` check reads); this module only enumerates the
  letter's sentences for it.

  Why it exists (E066 baseline 2026-10-12, provider-less per-round attribution):
  ``ministral-8b`` wrote 17 of 18 English-target letters in German from the
  writer's FIRST draft, every later round kept it, and in the 18th the writer
  wrote English and the pre-verdict condense switched it to German. The letter
  pipeline had no language control at all, and the writer's system prompt opened
  "(German cover letter)". The prompt half of the fix lives in
  ``prompts/cover_letter.build_system_prompt``; this is the check half.
* :func:`letter_language_reviewer_prompt_fn` / :func:`letter_language_issues_fn`
  — the fact handed to the reviewer every round and, as blocking issues, to the
  corrector (ADR-076 clause 5's transport). Neither changes text.
* :func:`code_owned_fields` — the letter fields that are facts, not prose:
  the sender header from the vault's ``personal_info``. On the same baseline the
  weak tier invented a street address ("Musterstraße 123, 70563 Stuttgart") in
  5/32 letters and misspelled the candidate's name in 9/32 — fields the model was
  asked to copy and should never have been asked for.
* :func:`recorded_name_forms` / :func:`render_recorded_name_forms_block` — #709 /
  #716 letter half, RULING W1-2: the recorded alternate names of the candidate's
  own employers, titles, institutions and degrees, as source material, so the
  model can pick the recorded form that fits the document language. An alias does
  not record its language, so the pick is the model's judgement; WHICH forms are
  recorded is a fact.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Callable

#: The switch's environment variable (declared in ``settings_registry``).
LETTER_PIPELINE_ENV = "LETTER_PIPELINE"

#: How the document language is named to the model. Written in English like the
#: rest of the prompt, with the language's own name beside it.
LANGUAGE_NAMES: dict[str, str] = {
    "de": "GERMAN (Deutsch)",
    "en": "ENGLISH",
}


def letter_pipeline() -> str:
    """``"v1"`` when ``LETTER_PIPELINE=v1``, else ``"v2"`` (default; any other value).

    v2 is the default since ruling W3-7 (founder 2026-10-18); v1 stays the
    one-setting opt-out until its tails are deleted. Read per call, not at import:
    the bench and the tests set it per run, and a generation reads it exactly once
    (``_render_cover_letter_body``)."""
    raw = os.environ.get("LETTER_PIPELINE", "v2")
    return "v1" if (raw or "").strip().lower() == "v1" else "v2"


def language_name(language: str | None) -> str:
    code = (language or "").strip().lower()
    return LANGUAGE_NAMES.get(code, code.upper() or "GERMAN (Deutsch)")


# ── the letter-language fact ─────────────────────────────────────────────────


@dataclass(frozen=True)
class ForeignSentence:
    """One body sentence not written in the document language."""

    paragraph_index: int
    sentence: str


@dataclass(frozen=True)
class LetterLanguageFact:
    """Which body sentences are written in another language than the document's.

    ``checked`` counts only the sentences the predicate is willing to classify
    (``item_language_mismatch``'s evidence floor: ≥ 4 words), so a salutation or a
    two-word line is neither foreign nor counted."""

    language: str
    checked: int
    foreign: tuple[ForeignSentence, ...]

    @property
    def clean(self) -> bool:
        return not self.foreign

    @property
    def majority_foreign(self) -> bool:
        """More than half of the classifiable sentences are foreign — the letter
        as a whole is in the wrong language, not a stray sentence in it."""
        return bool(self.checked) and 2 * len(self.foreign) > self.checked


def _body_paragraphs(letter_data: dict[str, Any] | None) -> list[Any]:
    body = (letter_data or {}).get("body") if isinstance(letter_data, dict) else None
    paragraphs = body.get("paragraphs") if isinstance(body, dict) else None
    return paragraphs if isinstance(paragraphs, list) else []


def letter_language_fact(letter_data: dict[str, Any] | None, language: str | None) -> LetterLanguageFact:
    """Enumerate the letter's body sentences for THE per-item language predicate.

    Pure, deterministic, tolerant of malformed shapes (an unreadable body is
    "nothing checked", never a finding). DE/EN only, like the detector."""
    from applire.services.limit_grounding import split_sentences
    from applire.utils.language_detection import (
        ITEM_LANGUAGE_MIN_WORDS,
        _ITEM_WORD_RE,
        item_language_mismatch,
    )

    lang = (language or "").strip().lower()
    if lang not in LANGUAGE_NAMES:
        return LetterLanguageFact(language=lang, checked=0, foreign=())
    checked = 0
    foreign: list[ForeignSentence] = []
    for index, paragraph in enumerate(_body_paragraphs(letter_data)):
        if not isinstance(paragraph, str):
            continue
        for sentence in split_sentences(paragraph):
            text = sentence.strip()
            if len(_ITEM_WORD_RE.findall(text)) < ITEM_LANGUAGE_MIN_WORDS:
                continue
            checked += 1
            if item_language_mismatch(text, lang):
                foreign.append(ForeignSentence(paragraph_index=index, sentence=text))
    return LetterLanguageFact(language=lang, checked=checked, foreign=tuple(foreign))


#: How many foreign sentences one block / one round quotes. The count is always
#: stated in full; the quotes are bounded so a whole-letter mismatch does not
#: re-print the letter into the reviewer prompt.
_QUOTE_LIMIT = 3


def render_letter_language_block(fact: LetterLanguageFact) -> str:
    """The reviewer-facing fact. ``""`` when the letter is clean (silence over a
    block that says "all fine" — the convention of every other letter wrapper)."""
    if fact.clean:
        return ""
    name = language_name(fact.language)
    lines = [
        "LETTER LANGUAGE CHECK (computed by code on the draft under review — a fact, "
        f"not an opinion): the document language is {name}. "
        f"{len(fact.foreign)} of {fact.checked} body sentences are NOT written in {name}.",
    ]
    if fact.majority_foreign:
        lines.append(
            f"The letter as a whole is written in the wrong language. That is a "
            f"blocking issue: set approved=false and ask for the whole letter in {name}, "
            "same facts, same structure."
        )
    else:
        lines.append(
            f"Each of these sentences is a blocking issue: ask for it in {name}, "
            "same facts. Names (employers, titles, products, certifications) are not "
            "sentences and are never part of this finding."
        )
    for f in fact.foreign[:_QUOTE_LIMIT]:
        lines.append(f'  - "{f.sentence}"')
    if len(fact.foreign) > _QUOTE_LIMIT:
        lines.append(f"  (+{len(fact.foreign) - _QUOTE_LIMIT} more)")
    return "\n".join(lines)


def letter_language_reviewer_prompt_fn(base_fn: Callable[[str, dict], str], language: str | None):
    """Compose the language fact onto a reviewer prompt fn ``(source, draft) -> str``.

    Same composition as the letter's other deterministic reviewer wrappers
    (coverage, word floor, figure ownership): computed on the draft THIS round
    reviews, appended after the base prompt, no LLM call, no new pass."""

    def fn(source: str, draft: dict) -> str:
        prompt = base_fn(source, draft)
        block = render_letter_language_block(letter_language_fact(draft, language))
        return f"{prompt}\n\n{block}" if block else prompt

    return fn


def letter_language_issues_fn(
    language: str | None,
    compose_fn: Callable[[dict], dict] | None = None,
):
    """Bind the language fact to ``review_and_refine``'s ``signal_issues_fn``.

    Each round's own draft (composed first when ``compose_fn`` is given, so the
    terminal mount reads the delivered artefact) yields ONE blocking issue when
    any sentence is foreign — one issue, not one per sentence: a whole-letter
    mismatch is one defect with one remedy, and an unbounded deterministic demand
    is exhaustion fuel (the reason ``limit_signal_issues_fn`` caps itself)."""
    from applire.prompts.review_severity import SEVERITY_BLOCKING
    from applire.services.review_issues import ReviewIssue

    def fn(draft: dict) -> list:
        subject = compose_fn(draft) if compose_fn is not None else draft
        fact = letter_language_fact(subject, language)
        if fact.clean:
            return []
        name = language_name(fact.language)
        quotes = " ".join(f'"{f.sentence}"' for f in fact.foreign[:_QUOTE_LIMIT])
        scope = (
            f"The whole letter is not written in {name}: rewrite every sentence in {name}, "
            "keeping every fact, figure and paragraph."
            if fact.majority_foreign
            else f"Rewrite these sentence(s) in {name}, same facts: {quotes}"
        )
        return [
            ReviewIssue(
                text=(
                    f"Letter language (computed by code): {len(fact.foreign)} of "
                    f"{fact.checked} body sentences are not in {name}. {scope}"
                ),
                severity=SEVERITY_BLOCKING,
            )
        ]

    return fn


def combine_signal_fns(*fns):
    """One ``signal_issues_fn`` from several (``review_and_refine`` takes one).

    ``None`` entries are skipped; with nothing left the result is ``None`` so the
    call site's default behaviour is unchanged."""
    live = [f for f in fns if f is not None]
    if not live:
        return None
    if len(live) == 1:
        return live[0]

    def fn(draft: dict) -> list:
        out: list = []
        for f in live:
            out.extend(f(draft))
        return out

    return fn


# ── code-owned fields ────────────────────────────────────────────────────────


def vault_sender(profile_json: dict[str, Any] | None, cv_data: dict[str, Any] | None) -> dict[str, Any]:
    """The sender header, from the vault (``personal_info``), falling back to the
    tailored CV's ``contact`` field by field. The address line is the vault's
    postal address when it records one, else its location — never invented.

    A FACT: field reads only. Missing stays ``None`` (the template omits it)."""
    pi = (profile_json or {}).get("personal_info") if isinstance(profile_json, dict) else None
    pi = pi if isinstance(pi, dict) else {}
    contact = (cv_data or {}).get("contact") if isinstance(cv_data, dict) else None
    contact = contact if isinstance(contact, dict) else {}

    def pick(*values: Any) -> str | None:
        for v in values:
            if isinstance(v, str) and v.strip():
                return v.strip()
        return None

    return {
        "name": pick(pi.get("name"), contact.get("name")),
        "address": pick(pi.get("address"), pi.get("location"), contact.get("location")),
        "phone": pick(pi.get("phone"), contact.get("phone")),
        "email": pick(pi.get("email"), contact.get("email")),
    }


# Country names a recorded location may end with ("Frankfurt am Main, Germany").
# The DIN 5008 ``Ort, Datum`` line names the place only.
_COUNTRY_SEGMENTS = frozenset({
    "germany", "deutschland", "de", "austria", "österreich", "oesterreich", "at",
    "switzerland", "schweiz", "suisse", "svizzera", "ch", "liechtenstein", "li",
})
#: Dateline (build 5 run 5, 4/4 panelists): "Kassel, Hessen, Deutschland"
#: was dated "Hessen, 29 October 2026" — the last non-country segment was
#: the STATE. A closed list of DACH states/regions that are no city (the city-states
#: Berlin, Hamburg, Bremen, Wien and cantons named like their capital — Zürich,
#: Bern, Basel, Luzern, Salzburg … — are deliberately absent: they ARE places).
_REGION_SEGMENTS = frozenset({
    # Germany (DE + EN spellings, common abbreviations)
    "baden-württemberg", "baden-wuerttemberg", "bw", "bayern", "bavaria", "by",
    "brandenburg", "hessen", "hesse", "mecklenburg-vorpommern",
    "mecklenburg-western pomerania", "mv", "niedersachsen", "lower saxony", "nds",
    "nordrhein-westfalen", "north rhine-westphalia", "nrw", "rheinland-pfalz",
    "rhineland-palatinate", "rlp", "saarland", "sachsen", "saxony", "sachsen-anhalt",
    "saxony-anhalt", "schleswig-holstein", "sh", "thüringen", "thueringen", "thuringia",
    # Austria
    "niederösterreich", "niederoesterreich", "lower austria", "oberösterreich",
    "oberoesterreich", "upper austria", "steiermark", "styria", "tirol", "tyrol",
    "kärnten", "kaernten", "carinthia", "vorarlberg", "burgenland",
    # Switzerland (cantons not named like a city)
    "aargau", "thurgau", "graubünden", "graubuenden", "grisons", "wallis", "valais",
    "tessin", "ticino", "waadt", "vaud", "obwalden", "nidwalden", "basel-landschaft",
    "basel-land", "appenzell ausserrhoden", "appenzell innerrhoden",
})
#: A segment naming an area, not a place ("Rhein-Main-Gebiet", "Greater Munich
#: Metropolitan Area", "Metropolregion Nürnberg").
_REGION_WORDS = re.compile(r"\b(?:region|metropolregion|gebiet|area|bezirk|landkreis|kreis|kanton|canton|county|state|bundesland)\b", re.IGNORECASE)
_POSTCODE = re.compile(r"^(?:[A-Z]{1,2}-)?\d{4,5}\s+")


def _not_a_place(segment: str) -> bool:
    folded = segment.casefold()
    return (
        folded in _COUNTRY_SEGMENTS or folded in _REGION_SEGMENTS
        or bool(_REGION_WORDS.search(segment))
    )


def date_line_place(location: str | None) -> str | None:
    """The place of a DIN 5008 ``Ort, Datum`` line from a recorded location: the
    last comma segment that is not a country, a state or an area, without a
    leading postcode ("Kassel, Hessen, Deutschland" → "Kassel"; a location
    naming no city → ``None``, the line is the date alone) —
    "Frankfurt am Main, Germany" → "Frankfurt am Main", "Maximilianstraße 12,
    80539 München" → "München". A cut of the recorded string, never a lookup;
    ``None`` when nothing is left. Shared by the letter's date line and the CV's
    closing line so both documents of one application name the same place
    (bench 2026-10-22: "Frankfurt am Main, Germany, 22. Oktober 2026")."""
    if not isinstance(location, str):
        return None
    segments = [seg.strip() for seg in location.split(",") if seg.strip()]
    # Dateline (build 5 run 5): a country, a state or an area is never the place
    # of the line — when the recorded location names no city the line is the date
    # alone (FACT: a closed-list cut of the recorded string, never a lookup).
    while segments and _not_a_place(_POSTCODE.sub("", segments[-1]).strip()):
        segments.pop()
    if not segments:
        return None
    place = _POSTCODE.sub("", segments[-1]).strip()
    return place or None


def sender_location(profile_json: dict[str, Any] | None, cv_data: dict[str, Any] | None) -> str | None:
    """The sender's recorded place for the date line (ADR-094 cl. L2 amended
    2026-10-22): the vault's ``personal_info.location``, else the tailored CV's
    ``contact.location`` — the same value the CV's own ``Ort, Datum`` line prints.
    A field read; ``None`` when neither records one (the line then has no place)."""
    pi = (profile_json or {}).get("personal_info") if isinstance(profile_json, dict) else None
    pi = pi if isinstance(pi, dict) else {}
    contact = (cv_data or {}).get("contact") if isinstance(cv_data, dict) else None
    contact = contact if isinstance(contact, dict) else {}
    for v in (pi.get("location"), contact.get("location")):
        if isinstance(v, str) and v.strip():
            return date_line_place(v)
    return None


def apply_code_owned_fields(
    letter_data: dict[str, Any],
    *,
    profile_json: dict[str, Any] | None,
    cv_data: dict[str, Any] | None,
) -> dict[str, Any]:
    """Set the v2 code-owned SENDER fields on a draft (returns a new dict).

    ``header`` and ``signature.name`` are the candidate's own record. The other
    code-owned fields (date, sign-off label, the recipient the user typed) are
    already set by the composition site's existing steps; this adds the one the
    v1 pipeline left to the model. Applied to the writer's draft BEFORE the first
    review round and again at every composition, so the reviewer reads the header
    that ships and a corrector cannot re-type it."""
    import copy

    data = copy.deepcopy(letter_data) if isinstance(letter_data, dict) else {}
    sender = vault_sender(profile_json, cv_data)
    # Code-owned means the model's value is never used — a phone the vault does
    # not record is absent, not whatever the model typed.
    header = data.get("header")
    header = dict(header) if isinstance(header, dict) else {}
    header.update(sender)
    # The letter schema types ``header.name`` / ``header.address`` and
    # ``signature.name`` as strings with "" meaning "no line" (``LetterHeader`` /
    # ``LetterSignature``); phone and email are Optional. A vault without a name
    # composed ``None`` and failed ``LetterData`` validation in the .docx export and
    # its ATS audit (W3-7 flip test, 2026-10-18). Missing stays missing — the empty
    # string, never a name the model typed.
    for key in ("name", "address"):
        if header.get(key) is None:
            header[key] = ""
    data["header"] = header
    signature = data.get("signature")
    signature = dict(signature) if isinstance(signature, dict) else {}
    # Hazelnut build 3 (784 polish (b), ADR-094 cl. L2 amended): the sign-off
    # name in display casing — a vault name transcribed in capitals from a CV
    # header ("DANIEL KOVAČ") is signed "Daniel Kovač". Casing only.
    from applire.utils.person_name import display_name

    signature["name"] = display_name(sender.get("name") or "")
    data["signature"] = signature
    return data


# ── recorded name forms (#709 / #716 letter half, RULING W1-2) ────────────────


@dataclass(frozen=True)
class NameForms:
    """One recorded name and its recorded alternate forms."""

    kind: str  # "role" | "company" | "organization" | "institution" | "degree"
    stored: str
    aliases: tuple[str, ...]
    owner: str  # the entity a reader recognises it by ("" for the employer itself)


def _aliases(entry: dict, key: str, stored: str) -> tuple[str, ...]:
    out: list[str] = []
    for a in entry.get(key) or []:
        if isinstance(a, str) and a.strip() and a.strip() != stored and a.strip() not in out:
            out.append(a.strip())
    return tuple(out)


def recorded_name_forms(profile_json: dict[str, Any] | None) -> list[NameForms]:
    """Every recorded name that HAS at least one recorded alternate form.

    Work (role, company), volunteering (role, organization), education
    (institution, degree). A name with no alias contributes nothing — there is no
    choice to make, and the existing rules already say "use the recorded name".
    Pure field reads (ADR-062: a FACT)."""
    if not isinstance(profile_json, dict):
        return []
    out: list[NameForms] = []
    for section, org_key, org_alias_key in (
        ("work_experience", "company", "company_aliases"),
        ("volunteer_activities", "organization", "organization_aliases"),
    ):
        for entry in profile_json.get(section) or []:
            if not isinstance(entry, dict):
                continue
            org = (entry.get(org_key) or "").strip()
            role = (entry.get("role") or "").strip()
            if org:
                aliases = _aliases(entry, org_alias_key, org)
                if aliases:
                    out.append(NameForms(org_key, org, aliases, ""))
            if role:
                aliases = _aliases(entry, "role_aliases", role)
                if aliases:
                    out.append(NameForms("role", role, aliases, org))
    for entry in profile_json.get("education") or []:
        if not isinstance(entry, dict):
            continue
        inst = (entry.get("institution") or "").strip()
        degree = (entry.get("degree") or "").strip()
        if inst:
            aliases = _aliases(entry, "institution_aliases", inst)
            if aliases:
                out.append(NameForms("institution", inst, aliases, ""))
        if degree:
            aliases = _aliases(entry, "degree_aliases", degree)
            if aliases:
                out.append(NameForms("degree", degree, aliases, inst))
    return out


_KIND_LABEL = {
    "role": "job title",
    "company": "employer",
    "organization": "organisation",
    "institution": "institution",
    "degree": "degree",
}


def render_recorded_name_forms_block(forms: list[NameForms], language: str | None) -> str:
    """The RECORDED NAME FORMS block for the writer, reviewer and corrector.

    ``""`` when the vault records no alternate form (most vaults: the block then
    changes no prompt at all)."""
    if not forms:
        return ""
    name = language_name(language)
    lines = [
        "RECORDED NAME FORMS (the candidate's own record — ground truth). Each name "
        "below is recorded in more than one form. When the letter names it, use ONE "
        f"of its recorded forms, exactly as written, choosing the form written in {name} "
        "where one exists. Never translate a name yourself and never use a form that is "
        "not listed:",
    ]
    for f in forms:
        where = f" (at {f.owner})" if f.owner else ""
        forms_txt = " | ".join(f'"{x}"' for x in (f.stored, *f.aliases))
        lines.append(f"  - {_KIND_LABEL.get(f.kind, f.kind)}{where}: {forms_txt}")
    return "\n".join(lines)


# ── W2-3: recorded-name membership for employer / institution spans ─────────
#: Leading tokens that never identify ONE institution (the Oracle's company list
#: already covers "Gruppe", "Group", …).
_GENERIC_INSTITUTION_TOKENS = frozenset({
    "university", "universität", "universitaet", "hochschule", "fachhochschule",
    "college", "school", "schule", "institute", "institut", "technische",
    "technical", "academy", "akademie", "the",
})


@dataclass(frozen=True)
class NameMembership:
    """A located employer/institution span that is not a recorded name (W2-3)."""

    kind: str  # "company" | "institution"
    span: str
    stored: str
    aliases: tuple[str, ...]

    def text(self, rule_set: Any = None) -> str:
        # ADR-104 cl. 4 (bundle L-A, family 6): the rule sentence is the ``titles.names``
        # entry's ``block:name_finding``; the fact (span, recorded forms) stays here.
        from applire.rules import block_text

        options = " or one of " + ", ".join(f'"{a}"' for a in self.aliases) if self.aliases else ""
        rule = block_text("titles.names", "block:name_finding", rule_set=rule_set, kind="letter")
        return (
            f'"{self.span}" is not a name the candidate recorded for {self.stored}; '
            f'use "{self.stored}"{options}. {rule}'
        ).rstrip()


def letter_name_findings(
    letter_data: dict[str, Any] | None, profile_json: dict[str, Any] | None
) -> list[NameMembership]:
    """RULING W2-3: an employer or institution named in the letter body must be a
    recorded name (the stored name or one of its aliases). Spans are located by the
    Oracle's anchor machinery (``oracle.extract``: exact name, legal-form-stripped
    core name, distinctive leading token) — exact surface forms only, no title-span
    guessing; roles and degrees are not located in prose. A span located only by
    the looser passes is checked with W1's ``pick_recorded``; a non-member is a
    finding. Pure string facts (ADR-062 cl. 1); nothing is rewritten."""
    from applire.services.cv_v2 import norm_name, pick_recorded, recorded_names
    from applire.services.oracle.extract import (
        _GENERIC_COMPANY_TOKENS,
        _core_company_name,
        _distinctive_token_candidates,
        _normalize_punct,
    )

    if not isinstance(profile_json, dict):
        return []
    body = (letter_data or {}).get("body") or {}
    paragraphs = body.get("paragraphs") if isinstance(body, dict) else None
    if not isinstance(paragraphs, list):
        return []
    text = _normalize_punct(" \n ".join(p for p in paragraphs if isinstance(p, str)))
    if not text.strip():
        return []

    # (kind, entity id, stored, aliases) per recorded entity
    entities: list[tuple[str, str, str, list[str]]] = []
    for section, key, alias_key, kind in (
        ("work_experience", "company", "company_aliases", "company"),
        ("education", "institution", "institution_aliases", "institution"),
    ):
        by_name: dict[str, tuple[str, str, str, list[str]]] = {}
        for e in profile_json.get(section) or []:
            if not isinstance(e, dict):
                continue
            stored = (e.get(key) or "").strip()
            if not stored:
                continue
            aliases = [a for a in (e.get(alias_key) or []) if isinstance(a, str)] if isinstance(e.get(alias_key), list) else []
            # several roles at ONE employer are one entity (else the Oracle's
            # distinctive-token pass would drop the shared token as ambiguous)
            k = norm_name(stored)
            if k in by_name:
                by_name[k][3].extend(a for a in aliases if a not in by_name[k][3])
            else:
                by_name[k] = (kind, f"{kind}:{len(by_name)}", stored, list(aliases))
        entities.extend(by_name.values())

    def _find(form: str, *, proper_noun: bool = False) -> str | None:
        flags = 0 if proper_noun else re.IGNORECASE
        m = re.search(r"\b" + re.escape(_normalize_punct(form)) + r"\b", text, flags)
        return m.group(0) if m else None

    loose = [(_core_company_name(s), eid) for _k, eid, s, _a in entities]
    tokens = dict(
        (eid, tok) for tok, eid in _distinctive_token_candidates(loose)
        if tok.casefold() not in _GENERIC_INSTITUTION_TOKENS
        and tok.casefold() not in _GENERIC_COMPANY_TOKENS
    )
    out: list[NameMembership] = []
    seen: set[tuple[str, str]] = set()
    for kind, eid, stored, aliases in entities:
        if any(_find(n) for n in recorded_names(stored, aliases)):
            continue  # a recorded form is named — member
        core = _core_company_name(stored)
        span = _find(core) if core != stored else None
        if span is None and eid in tokens and tokens[eid][:1].isupper():
            # A single token is a NAME only as the capitalised proper noun: the
            # Oracle's anchor tolerates "kleine" (fail-open for attribution), but
            # here a hit is a blocking finding — an ordinary word must not be one
            # (measured: "kleine Gruppe (…)" fired on 3 of 28 v2 letters).
            span = _find(tokens[eid], proper_noun=True)
        if span is None:
            continue
        _name, member = pick_recorded(span, stored, aliases)
        if not member:
            # RULING W2-5: a recorded name WITHOUT its legal form is the same name —
            # the Oracle's own legal-form handling (one implementation, ADR-066)
            # strips both sides before W1's membership comparison.
            # (the located span never carries a legal form: a span that did
            # would contain the stored name itself, located as a member above)
            _name, member = pick_recorded(
                span,
                _core_company_name(stored),
                [_core_company_name(a) for a in recorded_names(stored, aliases)[1:]],
            )
        if member or (eid, span.casefold()) in seen:
            continue
        seen.add((eid, span.casefold()))
        out.append(NameMembership(kind, span, stored, tuple(
            a for a in recorded_names(stored, aliases) if a != stored
        )))
    return out


# ── 784:L31 (Hazelnut build 2): availability the candidate never gave ────────
#
# A letter may state when the candidate could start — a notice period, a start
# date, "available immediately" — ONLY from an input: the availability the user
# typed on the generate request, or the vault's availability testimony
# (``cover_letter_positioning.find_availability_testimony``). Without either such
# a sentence is an invented candidate fact.
#
# Measured before (free, v2 gate corpus 5c2f056b, no fixture carries an
# availability input): 34 of 41 Ministral and 3 of 69 Luna delivered letters
# state one ("Meine Kündigungsfrist ermöglicht einen reibungslosen Übergang");
# 14 already in the writer's first draft, 21 introduced by the corrector or the
# condense after the reviewer demanded "availability folded in" (40 of 169
# Ministral letter-reviewer responses). The prompt half removes the demand; this
# is the named check (a finding into the loop, never a rewrite — ADR-094 cl. 1).
#
# The vocabulary is a closed phrase list (ADR-062 cl. 1: token presence). It is
# deliberately NARROWER than the vault-side ``_AVAILABILITY_PATTERNS``: those find
# testimony to thread in (a miss is safe), these open a corrector round (a false
# hit costs a round), so a bare "availability" — "a 99.9 % availability target" —
# and an offer to talk ("stehe für ein Gespräch zur Verfügung") are not hits.

#: Nouns and phrases that only ever mean "when I could start" — a hit wherever they appear.
_AVAILABILITY_NOUN_RE = re.compile(
    r"\b(?:notice\s+periods?|k[üu]ndigungs(?:frist|termin)\w*|eintritts(?:termin|datum)\w*|"
    r"start(?:ing)?\s+date|fr[üu]hestm[öo]glich\w*\s+(?:eintritt|start|beginn)\w*|"
    r"sofortige\s+verf[üu]gbarkeit|available\s+to\s+(?:start|commence|join|begin)|"
    r"(?:start|begin|join)\s+immediately|eager\s+to\s+start|commence\s+employment)\b",
    re.IGNORECASE,
)
#: Start-availability phrases — a hit unless the sentence is an offer to talk
#: ("available for an interview", "ab sofort für ein Gespräch verfügbar").
_AVAILABILITY_PHRASE_RE = re.compile(
    r"\b(?:available\s+(?:immediately|from|as\s+of|starting|at\s+short\s+notice)|"
    r"(?:immediately|readily)\s+available|"
    r"ab\s+sofort\s+(?:f[üu]r\s+eine\s+(?:einstellung|einarbeitung|t[äa]tigkeit|mitarbeit)\s+)?"
    r"(?:verf[üu]gbar|einsatzbereit|beginnen|starten)|"
    r"kurzfristig\s+(?:verf[üu]gbar|einsatzbereit|beginnen|starten|wechseln)|"
    r"meine\s+verf[üu]gbarkeit)\b",
    re.IGNORECASE,
)
_TALK_OFFER_RE = re.compile(
    r"\b(?:interview|gespr[äa]ch\w*|vorstellungsgespr[äa]ch\w*|conversation|call|meeting)\b",
    re.IGNORECASE,
)
_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")


def availability_sentences(letter_data: dict[str, Any] | None) -> list[str]:
    """The body sentences that state the candidate's availability, notice period or
    start date (a FACT: phrase presence). Salutation and sign-off lines included —
    the template never prints such a sentence itself."""
    out: list[str] = []
    for para in _body_paragraphs(letter_data):
        if not isinstance(para, str):
            continue
        for sentence in _SENTENCE_RE.split(para.strip()):
            s = sentence.strip()
            if not s:
                continue
            if _AVAILABILITY_NOUN_RE.search(s) or (
                _AVAILABILITY_PHRASE_RE.search(s) and not _TALK_OFFER_RE.search(s)
            ):
                out.append(s)
    return out


def availability_finding_text(sentences: list[str], rule_set: Any = None) -> str:
    # ADR-104 cl. 4 (bundle L-A, family 8): the rule sentence is the
    # ``availability.input`` entry's ``block:availability_finding``; the fact stays here.
    from applire.rules import block_text

    quotes = " ".join(f'"{s}"' for s in sentences[:_QUOTE_LIMIT])
    rule = block_text("availability.input", "block:availability_finding", rule_set=rule_set, kind="letter")
    return (
        "States when the candidate could start (availability, notice period or start date), "
        "but the candidate gave no availability for this letter (computed by code): "
        f"{quotes} {rule}"
    ).rstrip()


# ── R-3 (founder, 2026-11-04): the TOOL DURATIONS fact ──────────────────────
#
# Letter #784 (11-04 E2E, synthetic LIMS twin): the letter stated "over 12 years"
# of Python/SQL and "over 7 years of MuleSoft". Under R-3 both figures are TRUE —
# a duration is the union of the date ranges of the positions that reference the
# tool, in their technologies OR a bullet, and a technologies tag counts — but the
# delivered CV showed MuleSoft under no position and Python/SQL only under the
# earlier one, so both blind reviewers read the letter as inflated against its own
# CV. The writer's first draft (luna, 4/4) stated no duration at all: the figures
# entered through the review loop's vault view, whose hedge offered every computed
# span as "over N years" with no word about the CV.
#
# So this is the ONE channel a letter gets a duration from (ADR-066): computed per
# tool from the same join that stores the vault's ``computed`` value and that the
# Oracle's duration check reads (``skill_enrichment.evidenced_positions``), worded
# by the same hedge (``prompt_view.span_hedges``), plus the second fact R-3 makes
# the condition: under WHICH of those positions the CV shows the tool (whole-token
# presence of the tool's name in that CV entry — a fact about the document).
# Option A (WP3-1): a duration is stated only when the CV shows the tool under
# every position it is counted from; otherwise the letter names the tool without
# a duration. With no CV (the letter's no-CV branch) there is nothing to be
# consistent with, and the R-3 figure stands.

#: Categories whose span is a tenure; a language level is a tier, not a duration.
_DURATION_CATEGORIES = frozenset({"technical", "soft", "domain"})

#: At most this many lines — the block lists only the tools the posting asks for
#: first, then the rest by span; a writer prompt is not the place for every tag.
TOOL_DURATIONS_MAX = 12


@dataclass(frozen=True)
class ToolDuration:
    """One tool's computed duration and the positions it is counted from."""

    tool: str
    years: float
    since: str  # the earliest counted start, "MM/YYYY"
    positions: tuple[tuple[str, str], ...]  # (experience id, label), in vault order
    cv_positions: tuple[str, ...]  # ids of those positions the CV shows the tool under
    has_cv: bool
    #: R4-1 (founder 2026-11-07, amends R-3): the figure the candidate states for
    #: this tool in their own text (``VaultIndex.stated_skill_tenures`` — the
    #: Oracle's #747 reader) or as a ``transcribed`` skill duration; ``None`` = none.
    stated_years: float | None = None
    #: where they state it — a profile path and the sentence ("" for the skills list)
    stated_source: str = ""
    stated_quote: str = ""
    #: RULING W-2 (founder 2026-11-10, amends R-3 for the letter): the candidate's
    #: own career figure (``prompt_view.own_career_ceiling`` — one producer with the
    #: CV); ``None`` = they state none, and there is no ceiling. A computed span AT OR
    #: ABOVE it gets no duration (``prompt_view.span_above_career``, one comparison).
    ceiling_years: float | None = None
    #: SF-WRITE.113 (ADR-078 amended 2026-11-13, Sorbet WP-T): the start the person
    #: states for this tool in their own words ("seit 2021" → ``"2021"``, "seit
    #: 04/2021" → ``"04/2021"``), tightly linked to it
    #: (``skill_enrichment.stated_skill_starts``); it replaces the computed span.
    #: ``None`` = none, or the person's own N-years figure wins (R4-1).
    stated_start: str | None = None
    start_source: str = ""
    start_quote: str = ""
    #: The person's own sentence names this tool AND a start, outside the subject
    #: window: whose start it is cannot be told, so the computed span is withheld.
    start_conflict: bool = False

    @property
    def over_ceiling(self) -> bool:
        """W-2: the RAW computed span lies at or above the candidate's own career
        figure (8.6 computed beside their own "8 years" — no "über 8 Jahre" either,
        and none for exactly 8.0, W-2c). Never true for the candidate's own tool
        figure (R4-1)."""
        from applire.services.prompt_view import span_above_career

        if self.stated_years is not None or self.stated_start is not None:
            return False
        return span_above_career(self.years, self.ceiling_years)

    @property
    def stateable(self) -> bool:
        """R-3 consistency: the CV shows the tool under EVERY counted position (or
        there is no CV to be consistent with)."""
        if not self.has_cv:
            return True
        return bool(self.positions) and all(pid in self.cv_positions for pid, _ in self.positions)

    def allowed_wordings(self, language: str | None) -> list[str]:
        """The ONE answer to "how may the letter state this tool's duration" — the
        TOOL DURATIONS line and the critic's numeric finding both read it.
        R4-1 "Eigene Zahl schlägt Rechnung": the candidate's own figure, as they
        state it; otherwise R-3's hedge of the computed span when the CV is
        consistent with it; otherwise ``[]`` (no duration)."""
        from applire.services.prompt_view import span_hedges

        lang = "de" if (language or "").strip().lower() == "de" else "en"
        if self.stated_years is not None:
            n = self.stated_years
            num = str(int(n)) if float(n).is_integer() else f"{n:g}".replace(".", "," if lang == "de" else ".")
            if lang == "de":
                return [f"{num} Jahr" if num == "1" else f"{num} Jahre"]
            return [f"{num} year" if num == "1" else f"{num} years"]
        if self.stated_start is not None:
            # SF-WRITE.113: "Eigener Beginn schlägt Rechnung" — the start as stated.
            return [f"seit {self.stated_start}" if lang == "de" else f"since {self.stated_start}"]
        hedge = span_hedges(self.years)
        if hedge is None or not self.stateable or self.over_ceiling or self.start_conflict:
            return []
        return list(hedge[lang])


def _cv_entry_texts(cv_data: dict[str, Any] | None) -> dict[str, str]:
    """Normalised text per CV work entry, by id: role + bullets + nested project
    names and bullets — what a reader sees under that position."""
    from applire.services.ats_audit import _norm

    out: dict[str, str] = {}
    for w in (cv_data or {}).get("work_history") or []:
        if not isinstance(w, dict) or not w.get("id"):
            continue
        parts: list[str] = [str(w.get("role") or "")]
        parts += [str(b) for b in w.get("bullets") or [] if isinstance(b, str)]
        for p in w.get("projects") or []:
            if isinstance(p, dict):
                parts.append(str(p.get("name") or ""))
                parts += [str(b) for b in p.get("bullets") or [] if isinstance(b, str)]
        out[str(w["id"])] = _norm(" \n ".join(parts))
    return out


_SENTENCE_END_RE = re.compile(r"(?<=[.!?])\s+")


def _person_stated_tool_years(profile_json: dict[str, Any]) -> dict[str, tuple[float, str, str]]:
    """R4-1: per skill (casefolded name) the figure the candidate's OWN record
    states — ``(years, source path, sentence)``. One producer with the Oracle: the
    vault index's #747 reader (``stated_skill_tenures``: a duration in the
    candidate's own evidence text with the skill as its subject) and the
    ``transcribed`` skill durations; the larger wins, as on the Oracle's escape.
    System-authored text (ledger evidence, gap reasons, this block) is no vault
    unit and never a source. Fail-open: ``{}``."""
    try:
        from applire.services.oracle.matchers.vault import build_vault_index
        from applire.services.profile.reconcile.stance import exclude_unconfirmed

        # 790:61 (Lead O, build 8): an unconfirmed skill's transcribed duration is
        # not the candidate's word yet — it never becomes a stated tenure.
        idx = build_vault_index(exclude_unconfirmed(profile_json))
    except Exception:  # noqa: BLE001 — a prompt input must never fail generation
        return {}
    out: dict[str, tuple[float, str, str]] = {}
    for name, years in idx.stated_skill_tenures.items():
        path, text = idx.stated_skill_tenure_sources.get(name, ("", ""))
        sentence = next(
            (x for x in _SENTENCE_END_RE.split(text or "") if name.casefold() in x.casefold()),
            text or "",
        )
        out[name.casefold()] = (float(years), path, sentence.strip()[:200])
    for name, years in idx.transcribed_skill_years.items():
        if years and float(years) > out.get(name.casefold(), (0.0, "", ""))[0]:
            out[name.casefold()] = (float(years), "skills", "")
    return out


def _source_label(path: str) -> str:
    head = (path or "").split(".", 1)[0].split("[", 1)[0]
    return {
        "professional_summary": "their profile summary",
        "work_experience": "a position in their profile",
        "projects": "a project in their profile",
        "signature_stories": "a story in their profile",
        "skills": "their skills list",
        "metadata": "their stated limits",
    }.get(head, "their profile")


def tool_duration_facts(
    profile_json: dict[str, Any] | None,
    cv_data: dict[str, Any] | None,
    *,
    priority: list[str] | None = None,
    ceiling_years: float | None = None,
) -> list[ToolDuration]:
    """Per tool: the R-3 duration, the positions it is counted from, and under which
    of them the CV shows it. Facts only (ADR-062 cl. 1): whole-token name presence and
    date arithmetic. ``cv_data=None`` = no CV exists. ``priority`` (e.g. the ledger's
    claimable concepts) orders matching tools first. ``ceiling_years`` (RULING W-2):
    ``prompt_view.own_career_ceiling`` of the same profile, carried on every fact.
    Fail-open: ``[]``."""
    if not isinstance(profile_json, dict):
        return []
    try:
        from applire.schemas.profile import MasterProfileData
        from applire.services.skill_enrichment import _demonstrates, evidenced_positions

        model = MasterProfileData.model_validate(profile_json)
    except Exception:  # noqa: BLE001 — a prompt input must never fail generation
        return []
    names: list[str] = []
    seen: set[str] = set()

    def _add(n: object) -> None:
        if isinstance(n, str) and n.strip() and n.strip().casefold() not in seen:
            seen.add(n.strip().casefold())
            names.append(n.strip())

    for s in profile_json.get("skills") or []:
        if isinstance(s, dict) and s.get("category") in _DURATION_CATEGORIES:
            _add(s.get("name"))
    for w in profile_json.get("work_experience") or []:
        if isinstance(w, dict):
            for t in w.get("technologies") or []:
                _add(t)
    cv_texts = _cv_entry_texts(cv_data) if cv_data is not None else {}
    stated = _person_stated_tool_years(profile_json)
    # SF-WRITE.113 (ADR-078 amended 2026-11-13): the person's own stated starts.
    from applire.services.skill_enrichment import stated_skill_starts

    starts = stated_skill_starts(profile_json, names)
    facts: list[ToolDuration] = []
    for name in names:
        own = stated.get(name.casefold())
        start = starts.get(name.casefold()) if own is None else None
        start_fields: dict[str, Any] = {}
        if start is not None and start.tight and start.usable:
            start_fields = {
                "stated_start": start.label, "start_source": start.path,
                "start_quote": start.sentence[:200],
            }
        elif start is not None:
            start_fields = {"start_conflict": True}
        try:
            got = evidenced_positions(model, name, bound="floor")
        except Exception:  # noqa: BLE001
            got = None
        if got is None or got[0] < 1:
            if own is None and "stated_start" not in start_fields:
                continue
            # R4-1: the candidate's own figure (or own start) stands without a
            # computed span.
            facts.append(ToolDuration(
                tool=name, years=0.0, since="", positions=(), cv_positions=(),
                has_cv=cv_data is not None, stated_years=own[0] if own else None,
                stated_source=own[1] if own else "", stated_quote=own[2] if own else "",
                ceiling_years=ceiling_years, **start_fields,
            ))
            continue
        years, rows = got
        positions: list[tuple[str, str]] = []
        for entry, _s, _e in rows:
            pid = str(getattr(entry, "id", "") or "")
            label = entry.org_label() or ""
            if (pid, label) not in positions:
                positions.append((pid, label))
        since = min(s for _, s, _ in rows)
        cv_positions = tuple(
            pid for pid, _ in positions if pid and pid in cv_texts and _demonstrates(name, cv_texts[pid])
        )
        facts.append(ToolDuration(
            tool=name, years=years, since=f"{since.month:02d}/{since.year}",
            positions=tuple(positions), cv_positions=cv_positions,
            has_cv=cv_data is not None,
            stated_years=own[0] if own else None,
            stated_source=own[1] if own else "", stated_quote=own[2] if own else "",
            ceiling_years=ceiling_years, **start_fields,
        ))
    wanted = [p.casefold() for p in priority or [] if isinstance(p, str)]
    facts.sort(key=lambda f: (f.tool.casefold() not in wanted, -max(f.years, f.stated_years or 0.0)))
    return facts[:TOOL_DURATIONS_MAX]


def render_tool_durations_block(facts: list[ToolDuration], language: str | None) -> str:
    """The TOOL DURATIONS block — writer user prompt and the review loop's source.
    The obligation travels with the block (a task that belongs to one input block
    goes in that block). ``""`` when no tool has a span of a year or more."""
    if not facts:
        return ""
    lang = "de" if (language or "").strip().lower() == "de" else "en"
    lines = [
        "TOOL DURATIONS (per tool: the candidate's OWN figure where their profile states "
        "one, otherwise the span computed by the system from their dated positions; a "
        "reference for durations only — it never asks for a tool to be named, and how it "
        "was found is never described in the letter):"
    ]
    for f in facts:
        allowed = f.allowed_wordings(lang)
        quoted = " or ".join(f'"{h}"' for h in allowed)
        if f.stated_years is not None:
            # R4-1 (founder 2026-11-07): "Eigene Zahl schlägt Rechnung".
            where = _source_label(f.stated_source)
            said = f': "{f.stated_quote.rstrip('.!?')}"' if f.stated_quote else ""
            line = (
                f"  - {f.tool} — the candidate's own figure, from {where}{said}. "
                f"State it as {quoted} or state no duration — never a larger figure, never "
                "\"over\" or \"almost\" another number, whatever their positions add up to."
            )
            lines.append(line)
            continue
        if f.stated_start is not None:
            # SF-WRITE.113 (ADR-078 amended 2026-11-13): the person's own start.
            where = _source_label(f.start_source)
            said = f': "{f.start_quote.rstrip('.!?')}"' if f.start_quote else ""
            lines.append(
                f"  - {f.tool} — the candidate's own start, from {where}{said}. "
                f"State it as {quoted} or state no duration — never a number of years, "
                "never \"over\" or \"almost\" a number, whatever their positions add up to."
            )
            continue
        from applire.services.prompt_view import span_hedges

        if span_hedges(f.years) is None:
            continue
        counted = ", ".join(label for _, label in f.positions)
        line = f"  - {f.tool} — since {f.since}, counted from: {counted}. "
        if allowed:
            line += "May be stated as " + quoted + "."
        elif f.start_conflict:
            # SF-WRITE.113: the person's own sentence dates it differently.
            line += (
                f"A sentence of the candidate's own names {f.tool} together with a start "
                f"date: state NO duration for {f.tool}."
            )
        elif f.over_ceiling:
            # W-2: the reason is the candidate's own figure, not the CV.
            ceiling = f"{f.ceiling_years:g}"
            line += (
                f"That is not shorter than the {ceiling} years the candidate states for "
                f"their career: state NO duration for {f.tool}."
            )
        else:
            shown = [label for pid, label in f.positions if pid in f.cv_positions]
            where = ("only under " + ", ".join(shown)) if shown else "under none of them"
            line += (
                f"The CV shows {f.tool} {where}: state NO duration for {f.tool}."
            )
        lines.append(line)
    if len(lines) == 1:
        return ""
    lines.append(
        "How long the candidate has worked with a tool, skill or technology is stated ONLY "
        "as its line above allows, in one of the wordings given — never another figure, "
        "never rounded up, never a span you add up across positions yourself, and never a "
        "figure from a ledger evidence text or a summary other than the candidate's own "
        "sentence quoted above. A tool with no line here gets no duration."
    )
    return "\n".join(lines)


# ── 784:128 (Hazelnut build 8, WP-L): a duration only as the candidate states it ──
# "ten years … in laboratory diagnostics" against ~7.6 recorded years — a summary-level
# span the tool channel (R-3/R4-1) never covered. W's span design (786:190) and RULING
# W-2: a letter's durations come from ONE of two channels, the candidate's own duration
# statements (``prompt_view.own_duration_statements``) or a TOOL DURATIONS wording
# (``ToolDuration.allowed_wordings``, the career ceiling applied). ADR-062 cl. 1: the
# fact is the NUMBER — a duration in the letter whose value neither channel carries.
# Whether a matching number is said of the same subject is a judgement and stays the
# reviewer's (no code computes "which roles count toward lab diagnostics").
_WORDING_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?|\bone\b|\bein\b", re.IGNORECASE)


def _wording_numbers(wordings: list[str]) -> set[float]:
    out: set[float] = set()
    for w in wordings:
        for m in _WORDING_NUMBER_RE.finditer(w):
            tok = m.group(0).lower()
            out.add(1.0 if tok in ("one", "ein") else float(tok.replace(",", ".")))
    return out


#: The profile collections whose entries carry their own dates (ADV-1).
_DATED_COLLECTIONS = ("work_experience", "education", "projects", "volunteer_activities")


def _dated_entry_years(view: dict[str, Any]) -> set[float]:
    """The durations the profile's own DATES carry (ADV-1, build 8 adversarial pass):
    for ONE dated entry — a position, a project (also one nested under a position),
    a training, a volunteer activity — the readings of its span that
    ``prompt_view.span_hedges`` allows (3.6 years: 3, and 4 as "knapp vier"). Never
    a sum across entries: "never add up positions" stays the rule, so the career
    total has no number here. An entry with no start, or with neither an end nor
    ``is_current``, carries none. Date arithmetic only (ADR-062 cl. 1)."""
    from datetime import date

    from applire.services.prompt_view import span_hedges
    from applire.services.skill_enrichment import _parse_partial_date, _parse_partial_date_end

    def _entries():
        for key in _DATED_COLLECTIONS:
            for entry in view.get(key) or []:
                if isinstance(entry, dict):
                    yield entry
                    for nested in entry.get("projects") or []:
                        if isinstance(nested, dict):
                            yield nested

    out: set[float] = set()
    for entry in _entries():
        try:
            start_raw, end_raw = entry.get("start_date"), entry.get("end_date")
            if not isinstance(start_raw, str) or not start_raw.strip():
                continue
            start = _parse_partial_date(start_raw)
            if isinstance(end_raw, str) and end_raw.strip():
                end = _parse_partial_date_end(end_raw)
            elif entry.get("is_current"):
                end = date.today()
            else:
                continue
            hedge = span_hedges((end - start).days / 365.25)
        except Exception:  # noqa: BLE001 — an unreadable date carries no duration
            continue
        if hedge is None:
            continue
        out.add(float(hedge["at_least"]))
        if hedge["below"]:
            out.add(float(hedge["below"]))
    return out


def unbacked_letter_durations(
    letter_data: dict[str, Any] | None, profile_json: dict[str, Any] | None,
    *, sources_text: str | None = None,
) -> list[dict[str, Any]]:
    """Every duration (one year or more) in the letter body whose number is neither
    one of the candidate's own duration statements nor a number a TOOL DURATIONS
    line allows: ``[{"raw", "years", "sentence"}]``, one per (value, sentence).
    The Oracle's tenure extractor reads both sides (ADR-066). Fail-open ``[]``.

    ADV-1 (build 8 adversarial pass): two more sources carry a duration, and a
    number they carry is not "unbacked". (1) ``sources_text`` — text outside the
    vault the letter may quote (the caller passes the posting excerpt and the
    candidate's inputs for this application, never the CV or the ledger): "seit über
    30 Jahren am Markt" is the employer's age and "mindestens 2 Jahre" the posting's
    bar, not a duration the candidate made up. (2) The profile's own dates
    (:func:`_dated_entry_years`): "dreijährige Ausbildung" for a training dated
    08/2018–07/2021. Whether a matching number is said of the right subject stays
    the reviewer's (unchanged). Residual, stated: a posting's "10 years" lets a
    letter's "ten years" pass this check.

    Measured before building (captured logs, 448 reviewed letters, synthetic
    personas): 336 durations, 6 fire — all Ministral ("six years of SAP CO/FI"
    against own 2 and 9; a "sechsjährige Spezialisierung" against own 4 and 7);
    every luna and Sonnet duration matched a channel."""
    try:
        from applire.services.oracle.matchers.figures import extract_tenure_claims
        from applire.services.profile.reconcile.stance import exclude_unconfirmed
        from applire.services.prompt_view import own_career_ceiling, own_duration_statements

        view = exclude_unconfirmed(profile_json or {})
        allowed = {float(o["years"]) for o in own_duration_statements(view)}
        ceiling = own_career_ceiling(view)
        for f in tool_duration_facts(view, None, ceiling_years=ceiling):
            allowed |= _wording_numbers(f.allowed_wordings("en"))
        allowed |= _dated_entry_years(view)
        if isinstance(sources_text, str) and sources_text:
            allowed |= {float(t.years) for t in extract_tenure_claims(sources_text)}
        body = (letter_data or {}).get("body") or {}
        paragraphs = body.get("paragraphs") if isinstance(body, dict) else None
    except Exception:  # noqa: BLE001 — a check never breaks generation
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[float, str]] = set()
    for para in paragraphs or []:
        if not isinstance(para, str):
            continue
        for sentence in _SENTENCE_END_RE.split(para):
            for t in extract_tenure_claims(sentence):
                years = float(t.years)
                if years < 1 or years in allowed or (years, sentence) in seen:
                    continue
                seen.add((years, sentence))
                out.append({"raw": t.raw.strip(), "years": years, "sentence": sentence.strip()})
    return out


def duration_finding_text(found: list[dict[str, Any]], profile_json: dict[str, Any] | None) -> str:
    """The corrector-facing fact + remedy for :func:`unbacked_letter_durations`."""
    from applire.services.prompt_view import own_duration_statements

    own = own_duration_statements(profile_json or {})[:3]
    said = "; ".join(f'"{o["raw"]}" ("{o["sentence"][:120]}")' for o in own) or "none"
    quoted = "; ".join(f'"{f["raw"]}" in "{f["sentence"][:160]}"' for f in found[:3])
    return (
        f"{len(found)} duration(s) in this letter are neither a duration the candidate "
        "states, nor the length of one dated position or training in their profile, nor "
        "a duration the job posting states, nor a TOOL DURATIONS wording (computed by "
        f"code): {quoted}. The candidate's own durations: {said}. State a duration only "
        "as the candidate states it, for the same subject, or as its TOOL DURATIONS line "
        "allows; otherwise state none. Never add up positions."
    )
