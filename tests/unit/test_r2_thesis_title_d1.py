# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ruling D-1 (#889, #895): a thesis title is a name. It has one wording per document
language, and a printed thesis line quotes it, never translates it."""
from __future__ import annotations

import json

import pytest

from applire.services.cv_v2 import compose_v2
from applire.services.profile.names import for_document
from applire.services.thesis_line import quote_thesis_title
from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    DE, EDU, SILENT, Reader, _card_client, _entry, _held, _mcp, _names, _open_disputes, _second_cv, _seed, _vault, db,
)

TITLE_DE = "Frühmobilisation beatmeter Patienten, eine Versorgungsevaluation"
TITLE_EN = "Early mobilisation of mechanically ventilated patients, a service evaluation"
PAIR = {"thesis_title": {"de": TITLE_DE, "en": TITLE_EN}}
KNOWN = [*SILENT, {"op": "match_existing", "target": EDU, "incoming": f"TU Musterstadt / {DE}", "existing": "x"}]


def _reply(same):
    return lambda a, b: (same if TITLE_EN in (a, b) else True, "en" if a == TITLE_EN else "de", "de" if a == TITLE_EN else "en")


async def _import(db, provider, title=TITLE_EN):
    return await _second_cv(db, provider, edu={"degree": DE, "thesis_title": title})


@pytest.mark.asyncio
@pytest.mark.parametrize("stored,incoming", [(TITLE_DE, TITLE_EN), (TITLE_EN, TITLE_DE)])
async def test_the_second_cvs_title_is_kept_told_swapped_and_removed(db, stored, incoming):
    await _seed(db, _held(thesis_title=stored))
    outcome = await _import(db, Reader(KNOWN, verdict=_reply(True)), incoming)
    pj = await _vault(db)
    assert _names(pj, "education", EDU) == PAIR and _entry(pj, "education", EDU)["thesis_title"] == stored
    assert "thesis_title" in {n.field for n in outcome.second_names} and not outcome.not_applied
    for lang, title in (("de", TITLE_DE), ("en", TITLE_EN)):
        assert for_document(pj, lang)["education"][0]["thesis_title"] == title
    body = {"section": "education", "entry_id": EDU, "field": "thesis_title"}
    async with await _card_client(db) as ac:
        assert (await ac.post("/api/profile/names/swap", json=body)).status_code == 200
        assert _names(await _vault(db), "education", EDU)["thesis_title"] == {"de": TITLE_EN, "en": TITLE_DE}
        assert (await ac.post("/api/profile/names/remove", json=body)).status_code == 200
    again = await _import(db, Reader(KNOWN, verdict=_reply(True)), incoming)
    pj = await _vault(db)
    assert not _names(pj, "education", EDU) and incoming not in json.dumps(_entry(pj, "education", EDU), ensure_ascii=False)
    assert again.not_applied_loss_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", [_reply(False), None])
async def test_another_title_is_not_stored_and_is_told(db, verdict):
    await _seed(db, _held(thesis_title=TITLE_DE))
    outcome = await _import(db, Reader(KNOWN, verdict=verdict))
    assert "thesis_title" not in _names(await _vault(db), "education", EDU)
    assert TITLE_EN in [i.label for i in outcome.not_applied]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["same_two_languages", "keep_current", "take_new"])
async def test_a_question_about_the_title_offers_the_same_answers_and_is_asked_once(db, answer):
    ask = {"op": "flag_conflict", "target": EDU, "field": "thesis_title", "existing": TITLE_DE, "incoming": TITLE_EN}
    await _seed(db, _held(thesis_title=TITLE_DE))
    await _import(db, Reader([*KNOWN, ask], verdict=_reply(False)))
    started = await _mcp("run_interview", {}, db, Reader())
    assert started["current_conflict"]["outcomes"] == ["same_two_languages", "keep_current", "take_new"]
    turn = await _mcp("send_message", {"session_id": started["session_id"], "outcome": answer}, db, Reader())
    assert turn["interpreted"]["outcome"] == answer
    entry = _entry(await _vault(db), "education", EDU)
    assert entry["thesis_title"] == (TITLE_EN if answer == "take_new" else TITLE_DE)
    assert (entry.get("names_by_language") == PAIR) is (answer == "same_two_languages")
    again = await _import(db, Reader([*KNOWN, ask], verdict=_reply(False)))
    assert not _open_disputes(await _vault(db)) and again.not_applied_loss_count == 0


# ── the printed line (D-1, D-1b) ───────────────────────────────────────────

def _entry_row(n, title, bullets=(), degree="Master of Science", pair=None, **more):
    return {"id": f"e-{n}", "institution": "University of Leeds", "degree": degree, "field": "Critical Care", "thesis_title": title,
            "bullets": list(bullets), **({"names_by_language": pair} if pair else {}), **more}


def _cv(rows, language):
    """``rows``: (stored entry, the writer's lines)."""
    pj = for_document({"personal_info": {"name": "Jana Beispiel"}, "work_experience": [], "education": [e for e, _l in rows],
                       "skills": [], "languages": [], "certifications": []}, language)
    prose = [{"id": e["id"], "degree": e["degree"], "institution": e["institution"], "field": e["field"], "bullets": ls} for e, ls in rows]
    cv = compose_v2({"summary": "", "skills": [], "work": [], "education": prose}, pj, document_language=language)
    return [e.bullets for e in cv.education]


def _printed(lines, language="en", title=TITLE_DE, **entry):
    return _cv([(_entry_row(0, title, **entry), lines)], language)[0]


SITE, SITE_EN = "Standortplanung im Lager", "Warehouse Location Planning"


@pytest.mark.parametrize("label", [
    "Thesis", "Master's thesis", "Master’s Thesis", "MSc thesis", "M.Sc. thesis", "Dissertation", "Final thesis",
    "Abschlussarbeit", "Masterarbeit", "Master-Arbeit", "Masterthesis",
])
@pytest.mark.parametrize("language,pair,want", [("en", PAIR, TITLE_EN), ("de", PAIR, TITLE_DE), ("en", None, TITLE_DE)])
def test_a_thesis_line_quotes_the_recorded_title(label, language, pair, want):
    invented = "Care evaluation of early mobilisation for ventilated patients"
    assert _printed([f"{label}: {invented}"], language, pair=pair) == [f"{label}: {want}"]


@pytest.mark.parametrize("line", [
    "Thesis: Pressure ulcer risk assessment in adult intensive care patients",
    "Thesis – Pressure ulcer risk assessment in adult intensive care patients",
    "Thesis “Pressure ulcer risk assessment in adult intensive care patients”",
])
@pytest.mark.parametrize("bullets", [(), ("Auslandssemester in Göteborg",)])
def test_a_translated_title_goes_back_to_the_recorded_one(line, bullets):
    title = "Dekubitus-Risikoeinschätzung bei erwachsenen Intensivpatienten"
    assert _printed([line], title=title, bullets=bullets) == [f"Thesis: {title}"]


# language, the entry's bullets, the writer's line: nothing here is about the recorded title alone
KEPT = [
    # the re-probe's four, each with its German mirror
    ("en", ["Beförderung zur Haupttutorin im dritten Semester"], "Promotion to head tutor in the third semester"),
    ("en", ["Beförderung zur Haupttutorin im dritten Semester"], "Promotion: head tutor in the third semester"),
    ("de", ["Promotion to head tutor"], "Promotion: Haupttutorin im dritten Semester"),
    ("en", ["Bachelorarbeit: Lagerkosten"], "Bachelor's thesis: Storage costs"),
    ("de", ["Bachelor's thesis: Storage costs"], "Bachelorarbeit: Lagerkosten"),
    ("en", ["Dissertationspreis der Fakultät"], "Dissertation prize of the faculty"),
    ("de", ["Dissertation prize of the faculty"], "Dissertationspreis der Fakultät"),
    ("en", ["Abschlussarbeit auf Englisch verfasst"], "Thesis: written in English"),
    ("en", ["Auf Englisch verfasst"], "Thesis: written in English"),
    ("de", ["Written in English"], "Masterarbeit: auf Englisch verfasst"),
    # no separator, no rewrite
    ("en", [], "Thesis on early mobilisation of ventilated patients"),
    ("en", ["Abschlussarbeit bei Airbus, sechs Monate vor Ort"], "Master's thesis with Airbus, six months on site"),
    ("en", [], "Thesis-based degree with a research semester"),
    # the bullet names a thesis in another place, or a paper a translator calls one
    ("en", ["Preis der Fakultät für die Masterarbeit"], "Master's thesis: faculty prize"),
    ("en", ["Studienarbeit: Lagerkosten"], "Thesis: Storage costs"),
    ("de", ["Student research project on storage costs"], "Studienarbeit: Lagerkosten"),
    # another degree's thesis, also when no bullet says so
    ("en", [], "Bachelor's thesis: Storage costs"),
    ("en", [], "PhD thesis: Storage costs"),
    # the line carries something besides a title
    ("en", [], "Thesis: Warehouse sites (distinction)"),
    ("en", [], "Thesis: Warehouse sites, graded 1.3"),
    ("en", ["Praxisphase bei Airbus"], "Thesis: Warehouse sites at Airbus"),
    ("en", ["Mit dem Fakultätspreis ausgezeichnet"], "Thesis: Warehouse sites, awarded the faculty prize"),
    ("en", ["Mit Auszeichnung"], "Thesis “Warehouse sites” with distinction"),
    ("en", [], "Exchange semester in Gothenburg"),
]


@pytest.mark.parametrize("language,bullets,line", KEPT)
def test_a_line_that_may_say_something_else_stays_as_the_writer_wrote_it(language, bullets, line):
    title = SITE if language == "en" else SITE_EN
    assert _printed([line], language, title=title, bullets=bullets) == [line]


@pytest.mark.parametrize("language,bullet,other,line,want", [
    ("en", "Bachelorarbeit: Lagerkosten", "Bachelor's thesis: Storage costs", "Master's thesis: Location planning", f"Master's thesis: {SITE}"),
    ("de", "Bachelor's thesis: Storage costs", "Bachelorarbeit: Lagerkosten", "Masterarbeit: Standorte", f"Masterarbeit: {SITE_EN}"),
])
def test_only_the_line_of_this_degrees_level_is_set(language, bullet, other, line, want):
    title = SITE if language == "en" else SITE_EN
    assert _printed([other, line], language, title=title, bullets=[bullet]) == [other, want]
    # a bullet about a thesis of the same or no level leaves the line alone
    for unclear in ("Masterarbeit bei Airbus", "Abschlussarbeit bei Airbus"):
        assert _printed([line], language, title=title, bullets=[bullet, unclear]) == [line]


@pytest.mark.parametrize("language,lines,want", [
    ("en", ["Master's thesis: Location planning", "Bachelor's thesis: Storage costs"], [f"Master's thesis: {SITE}", "Bachelor's thesis: Lagerkosten"]),
    ("de", ["Masterarbeit: Standorte", "Bachelorarbeit: Kosten"], [f"Masterarbeit: {SITE}", "Bachelorarbeit: Lagerkosten"]),
])
def test_two_degrees_print_their_own_thesis_each(language, lines, want):
    rows = [(_entry_row(1, SITE), [lines[0]]), (_entry_row(2, "Lagerkosten", degree="Bachelor Informatik"), [lines[1]])]
    assert _cv(rows, language) == [[want[0]], [want[1]]]


@pytest.mark.parametrize("language,degree,rewritten", [
    ("de", "Dr. rer. nat.", True), ("de", "Promotion", True), ("de", "Master of Science", False), ("de", "", False), ("en", "PhD", False),
])
def test_promotion_is_a_thesis_word_only_for_a_german_doctorate(language, degree, rewritten):
    line = "Promotion: Lagerplanung"
    assert _printed([line], language, title=SITE_EN, degree=degree) == ([f"Promotion: {SITE_EN}"] if rewritten else [line])
    assert _printed(["Promotion zur Lagerplanung"], language, title=SITE_EN, degree=degree) == ["Promotion zur Lagerplanung"]


def test_a_longer_translation_is_still_only_a_title_when_the_entry_states_nothing_else():
    line = "Thesis: Warehouse sites, an analysis"
    assert _printed([line], title=SITE) == [f"Thesis: {SITE}"]
    assert _printed([line], title=SITE, relevant_coursework=["Statistics"]) == [line]
    assert _printed([f"Thesis: “{SITE}”"], title=SITE) == [f"Thesis: “{SITE}”"]


@pytest.mark.parametrize("lines,want", [
    (["Thesis: A", "Thesis: B"], [f"Thesis: {SITE}"]),
    (["Thesis: Site planning", f"Thesis: “{SITE}” (distinction)"], [f"Thesis: “{SITE}” (distinction)"]),
    ([f"Thesis: “{SITE}” (distinction)", "Thesis: Site planning"], [f"Thesis: “{SITE}” (distinction)"]),
    ([f"Thesis: {SITE}", f"Master's thesis: {SITE}"], [f"Thesis: {SITE}"]),
])
def test_the_title_stands_once(lines, want):
    assert _printed(lines, title=SITE) == want


def test_the_persons_own_line_and_the_quoted_title_are_printed_as_they_are():
    told = "Diplomarbeit: auf Englisch verfasst"
    assert _printed([told, f"Thesis: {SITE}"], "de", title=SITE, bullets=[told]) == [told, f"Thesis: {SITE}"]
    for title in ("", " ", None):
        assert quote_thesis_title(["Thesis: anything", "Thesis: x"], {"thesis_title": title}) == ["Thesis: anything", "Thesis: x"]
