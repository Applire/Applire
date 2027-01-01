# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several old CVs become one record: nothing twice, nothing run together, nothing lost."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import typst

from applire.compare import Comparison, sort_out
from applire.ingest import read
from applire.llm import LLMError
from applire.models import Certificate, Evidence, Fact, LanguageSkill, Profile, Source, Station
from applire.record import Patch, apply_patch, lost_numbers, merge, resolve
from applire.talk import AnswerOut

from .conftest import CV_TEXT, Client, Script

FONTS = Path(__file__).parent.parent / "applire" / "render" / "fonts"

MERGED = "Rezeptverwaltung vereinheitlicht, mehr als 40 Rezeptordner in eine Sammlung übernommen"
REDUCED = "One recipe collection: 13 shared menus instead of 52 local ones"
FILES = [
    Source(id="q1", person="x", name="2023.txt", text=f"{MERGED}. Team von 34. Speiseabfälle gemessen und um 28 % gesenkt. Sicherheitskurs, TÜV Nord, 2018"),
    Source(id="q2", person="x", name="2024.txt", text=f"{REDUCED}. Led a team of 34. Restlos: food waste down 28 %, weighed plates on 8 wards. Sicherheitskurs, DEKRA, 2023"),
]  # fmt: skip


def told(text: str, source: str = "q1") -> list[Evidence]:
    return [Evidence(source=source, quote=text)]


def kitchen() -> Profile:
    job = Station(
        id="p1", title="Küchenleiterin", organisation="Klinikküchen", start="2020-02", end="now",
        facts=[
            Fact(id="f1", text=MERGED, evidence=told(MERGED)),
            Fact(id="f2", text=REDUCED, evidence=told(REDUCED, "q2")),
            Fact(id="f3", text="Team von 34 geführt", evidence=told("Team von 34")),
            Fact(id="f4", text="Led a team of 34", evidence=told("Led a team of 34", "q2")),
            Fact(id="f5", text="Speiseabfälle gemessen und um 28 % gesenkt", evidence=told("um 28 % gesenkt")),
        ],
    )  # fmt: skip
    project = Station(
        id="p2", kind="project", title="Restlos", start="2022", end="2023",
        facts=[
            Fact(id="f6", text="Food waste down 28 %", evidence=told("food waste down 28 %", "q2")),
            Fact(id="f7", text="Weighed plates on 8 wards", evidence=told("weighed plates on 8 wards", "q2")),
        ],
    )  # fmt: skip
    return Profile(stations=[job, project], next_id=20)


def look(profile: Profile, **found: Any) -> Any:
    return sort_out(profile, Comparison.model_validate(found), FILES, "de")


def group(*ids: str, text: str = "", question: str = "Dasselbe?") -> dict[str, Any]:
    return {"ids": list(ids), "text": text, "question": question}


# --- Twice ---------------------------------------------------------------------------------------


def test_the_same_thing_in_two_languages_is_joined_without_a_question() -> None:
    profile = kitchen()
    look(profile, same=[group("f3", "f4", text="Team von 34 geführt")])
    assert not profile.conflicts
    kept = profile.facts()["f4"][0]
    assert kept.id == "f3" and kept.text == "Team von 34 geführt"
    assert {e.source for e in kept.evidence} == {"q1", "q2"}


def test_other_numbers_for_the_same_thing_are_a_question_and_both_survive() -> None:
    both = "Rezeptverwaltung vereinheitlicht: mehr als 40 Ordner übernommen, 13 gemeinsame Speisepläne statt 52"
    for proposal in (both, "Rezeptverwaltung vereinheitlicht", both + ", 90 % schneller"):
        profile = kitchen()
        look(profile, same=[group("f1", "f2", text=proposal)])
        (question,) = profile.conflicts
        assert question.field == "same" and len(profile.stations[0].facts) == 5
        assert resolve(profile, question.id, question.options[0].value)
        text = profile.facts()["f2"][0].text
        assert all(n in text for n in ("40", "52", "13")) and "90" not in text
        assert (text == both) is (proposal == both), "a proposal that loses or adds is not used"


def test_a_no_is_remembered() -> None:
    profile = kitchen()
    look(profile, same=[group("f1", "f2")])
    assert resolve(profile, profile.conflicts[0].id, "")
    look(profile, same=[group("f2", "f1")], questions=[
        {"target": "f1", "field": "same", "question": "?", "options": [{"value": "f2"}, {"value": ""}]}
    ])  # fmt: skip
    assert not profile.conflicts and len(profile.stations[0].facts) == 5


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("Zentrale Liste eingeführt", "Zentrale Liste geplant, Einführung ruht"),
        ("Central list introduced", "Central list, work in progress"),
        ("Umzug der Küche geleitet", "Umzug der Küche unterstützt"),
        ("Led the kitchen move", "Assisted with the kitchen move"),
    ],
)
def test_done_or_planned_and_led_or_helped_are_not_chosen_silently(one: str, other: str) -> None:
    profile = kitchen()
    profile.stations[0].facts = [Fact(id="f1", text=one), Fact(id="f2", text=other)]
    look(profile, same=[group("f1", "f2", text=one)])
    assert len(profile.conflicts) == 1 and len(profile.stations[0].facts) == 2


def test_a_project_that_is_also_a_task_is_one_question_and_keeps_everything() -> None:
    profile = kitchen()
    look(profile, same=[
        group("f5", "f6", text="Speiseabfälle gemessen und um 28 % gesenkt"),
        group("p2", "f5", question="Ist „Restlos“ dasselbe wie das Messen der Speiseabfälle?"),
    ])  # fmt: skip
    (question,) = profile.conflicts
    assert "Restlos" in question.question and question.target == "p2"
    before = profile.model_copy(deep=True)

    assert resolve(profile, question.id, question.options[0].value)
    assert [s.id for s in profile.stations] == ["p1"]
    assert "f6" not in [f.id for f in profile.stations[0].facts], "told once is enough"
    assert profile.facts()["f5"][0].text.count("28 %") == 1
    everything = " ".join(f.text for f in profile.stations[0].facts)
    assert all(x in everything for x in ("Restlos", "2022", "2023", "28 %", "8 wards"))
    assert profile.facts()["f6"][0].id == "f5", "a document that cites it keeps its proof"

    assert resolve(before, question.id, "")
    assert len(before.stations) == 2 and len(before.facts()) == 7


def test_the_name_of_a_project_survives_wherever_the_model_put_it() -> None:
    for title, organisation in (("Project lead", "Restlos"), ("Restlos", "Klinikküchen")):
        profile = kitchen()
        project = profile.stations[1]
        project.title, project.organisation = title, organisation
        assert merge(profile, "p2", "f5")
        text = profile.facts()["f5"][0].text
        assert "Restlos" in text and title in text and "Klinikküchen" not in text


def test_yes_to_the_project_also_joins_what_it_tells_with_other_numbers() -> None:
    profile = kitchen()
    look(profile, same=[group("p2", "f5"), group("f5", "f7")])
    (question,) = profile.conflicts
    assert resolve(profile, question.id, "f5")
    text = profile.facts()["f7"][0].text
    assert profile.facts()["f7"][0].id == "f5" and "28 %" in text and "8 wards" in text


def test_a_number_that_only_the_quote_still_has_is_put_back() -> None:
    def put_back(text: str) -> tuple[str, dict[str, Any]]:
        profile = kitchen()
        facts = profile.stations[0].facts
        facts[1].evidence += told(MERGED)
        del facts[0]
        assert lost_numbers(profile) == {"f2": [40]}
        look(profile, completed=[{"id": "f2", "text": text}])
        return facts[0].text, lost_numbers(profile)

    whole = REDUCED + ", took in more than 40 folders"
    assert put_back(whole) == (whole, {})
    for wrong in ("Took in more than 40 folders", whole + " in 90 days", whole + " with SAP"):
        assert put_back(wrong)[0] == REDUCED


def test_the_same_words_at_two_employers_stay_two_things() -> None:
    profile = kitchen()
    profile.stations[1].kind = "work"
    done = look(profile, same=[group("f5", "f6"), group("f1", "nope"), group("p1", "f1")])
    assert not profile.conflicts and not done.joined and len(profile.facts()) == 7


def test_word_for_word_needs_no_model() -> None:
    profile = kitchen()
    profile.stations[0].facts.append(Fact(id="f9", text="team von 34 geführt."))
    assert look(profile).joined == 1
    assert profile.facts()["f9"][0].id == "f3"


def test_of_three_versions_only_the_doubtful_one_is_asked_about() -> None:
    profile = kitchen()
    profile.stations[0].facts.append(Fact(id="f8", text="40 Rezeptordner übernommen"))
    look(profile, same=[group("f1", "f8", "f2", question="Sind alle drei dasselbe?")])
    (question,) = profile.conflicts
    assert question.target == "f2" and "f8" not in [f.id for f in profile.stations[0].facts]
    assert MERGED in question.question and "52" in question.question


def test_languages_and_certificates_in_two_languages_become_one() -> None:
    profile = Profile(
        languages=[LanguageSkill(id="s1", name="Englisch"), LanguageSkill(id="s2", name="English", level="B2")],
        certificates=[
            Certificate(id="c3", name="Küchenmeisterin", issuer="IHK Oldenburg", date="2019"),
            Certificate(id="c4", name="Master Chef", issuer="IHK", date="2019-05"),
            Certificate(id="c5", name="Master Chef", issuer="IHK", date="2009"),
        ],
        next_id=9,
    )  # fmt: skip
    look(profile, same=[group("s1", "s2"), group("c3", "c4"), group("c3", "c5")])
    assert [(x.name, x.level) for x in profile.languages] == [("Englisch", "B2")]
    assert [(c.id, c.issuer, c.date) for c in profile.certificates] == [
        ("c3", "IHK Oldenburg", "2019-05"), ("c5", "IHK", "2009"),
    ]  # fmt: skip
    assert [c.target for c in profile.conflicts] == ["c5"], "ten years apart is worth a question"


def test_an_open_question_moves_along() -> None:
    profile = kitchen()
    ask = {"target": "f4", "field": "text", "question": "34 oder 28?", "options": [{"value": "Led a team of 34"}, {"value": "Led a team of 28"}]}  # fmt: skip
    look(profile, questions=[ask, ask])
    assert len(profile.conflicts) == 1
    look(profile, same=[group("f3", "f4")])
    assert len(profile.facts()) == 7, "first the answer, then the joining"
    assert merge(profile, "f4", "f3")
    assert {c.target for c in profile.conflicts if c.field == "text"} == {"f3"}


def test_a_number_too_many_costs_the_wording_not_the_fact() -> None:
    profile = Profile()
    quote = [{"source": "q1", "quote": "Speiseabfälle gemessen und um 28 % gesenkt"}]
    patch = {"added_facts": [
        {"text": "Speiseabfälle um 28 % gesenkt (Lebenslauf von 1999)", "evidence": quote},
        {"text": "Umsatz um 90 % gesteigert", "evidence": [{"source": "q1", "quote": "Umsatz um 90 % gesteigert"}]},
    ]}  # fmt: skip
    done = apply_patch(profile, Patch.model_validate(patch), FILES)
    assert [f.text for f in profile.general] == ["Speiseabfälle gemessen und um 28 % gesenkt"]
    assert done.dropped == ["Umsatz um 90 % gesteigert"]


def test_a_later_file_makes_dates_more_precise_but_does_not_change_them() -> None:
    profile = kitchen()
    profile.stations[0].start, profile.stations[0].end = "2016", "2020"
    more = {
        "id": "p1",
        "start": "04/2016",
        "end": "2021-01",
        "location": "Norddeich",
        "aliases": ["Head of Kitchen"],
    }
    apply_patch(profile, Patch.model_validate({"refined_stations": [more]}), FILES)
    job = profile.stations[0]
    assert (job.start, job.end, job.location) == ("2016-04", "2020", "Norddeich")
    assert job.aliases == ["Head of Kitchen"]


# --- Two titles for one job -------------------------------------------------------------------------

DEPUTY, LEADS = "Stellvertretende Stationsleitung", "Head Nurse"


def ward(title: str, *aliases: str, known: str = "") -> dict[str, Any]:
    """What a model returns for one job, as new or as more about one in the record."""
    if known:
        return {"refined_stations": [{"id": known, "aliases": [title, *aliases]}]}
    return {"new_stations": [{
        "ref": "a", "kind": "work", "title": title, "aliases": list(aliases),
        "organisation": "Klinik Heidesee", "start": "2019", "end": "now", "facts": [],
    }]}  # fmt: skip


def old_files(profile: Profile, patch: dict[str, Any], *lines: str) -> None:
    files = [
        Source(id=f"q{n}", person="x", name=f"{n}.txt", text=line) for n, line in enumerate(lines)
    ]
    apply_patch(profile, Patch.model_validate(patch), files)


@pytest.mark.parametrize("together", [True, False], ids=["one import", "two imports"])
@pytest.mark.parametrize("first", [DEPUTY, LEADS])
@pytest.mark.parametrize("right", [DEPUTY, LEADS])
def test_files_that_name_a_deputy_and_a_leader_are_asked_about_once(
    together: bool, first: str, right: str
) -> None:
    profile = Profile()
    later = LEADS if first == DEPUTY else DEPUTY
    if together:
        old_files(profile, ward(first, later), first, later)
    else:
        old_files(profile, ward(first), first)
        old_files(profile, ward(later, known="p1"), later)
    old_files(profile, ward(later, known="p1"), later)  # the same file again, before the answer
    (job,), (question,) = profile.stations, profile.conflicts
    assert (job.title, job.aliases) == (first, [])
    assert [o.value for o in question.options] == [first, later]
    assert all(o.source for o in question.options if o.value == later)

    assert resolve(profile, question.id, right)
    own = {"conflicts": [{"target": "p1", "field": "title", "question": "?", "options": [
        {"value": x, "source": "q0"} for x in (DEPUTY, LEADS)]}]}  # fmt: skip
    wrong = LEADS if right == DEPUTY else DEPUTY
    other = "Stationsleitung" if right == DEPUTY else "Deputy Head Nurse"
    old_files(profile, ward(wrong, other, known="p1") | own, wrong, other)
    assert (job.title, job.aliases, profile.conflicts) == (right, [], [])


def test_the_answer_also_clears_what_was_stored_beside_the_title() -> None:
    profile = Profile()
    names = ("Stationsleitung", LEADS, DEPUTY, "Deputy Head Nurse")
    patch = ward(*names)
    patch["conflicts"] = [{"target": "a", "field": "title", "question": "Which?", "options": [
        {"value": x, "source": "q0"} for x in names[::2]]}]  # fmt: skip
    old_files(profile, patch, *names)
    assert profile.stations[0].aliases == [LEADS]
    (question,) = profile.conflicts  # not one for each name, and none more from the model
    assert resolve(profile, question.id, DEPUTY)
    assert profile.stations[0].aliases == []


@pytest.mark.parametrize("right", [DEPUTY, LEADS])
@pytest.mark.parametrize("new_first", [True, False])
def test_an_entry_joined_after_the_import_does_not_reopen_the_answer(
    right: str, new_first: bool
) -> None:
    profile = Profile()
    old_files(profile, ward(DEPUTY, LEADS), DEPUTY, LEADS)
    assert resolve(profile, profile.conflicts[0].id, right)
    patch = ward(LEADS if right == DEPUTY else DEPUTY)
    patch["new_stations"][0]["start"] = "2019-04"  # so it is not seen as the same job at once
    old_files(profile, patch, LEADS, DEPUTY)
    assert len(profile.stations) == 2
    gone, kept = ("p1", profile.stations[1].id) if new_first else (profile.stations[1].id, "p1")
    assert merge(profile, gone, kept, by_person=False)
    (job,) = profile.stations
    assert (job.title, job.aliases, profile.conflicts) == (right, [], [])
    asks = {"target": job.id, "field": "title", "question": "Which?", "options": [
        {"value": x, "source": "q1"} for x in (DEPUTY, LEADS)]}  # fmt: skip
    sort_out(profile, Comparison.model_validate({"questions": [asks]}), FILES, "de")
    assert not profile.conflicts


@pytest.mark.parametrize("start", ["2019", "2019-04"])
def test_the_second_title_can_come_with_an_entry_of_its_own(start: str) -> None:
    profile, patch = Profile(), ward(LEADS)
    patch["new_stations"][0]["start"] = start
    old_files(profile, ward(DEPUTY), DEPUTY)
    old_files(profile, patch, LEADS)
    if len(profile.stations) == 2:
        assert merge(profile, profile.stations[1].id, "p1", by_person=False)
    (job,), (question,) = profile.stations, profile.conflicts
    assert (job.title, job.aliases) == (DEPUTY, [])
    assert [o.value for o in question.options] == [DEPUTY, LEADS]


def test_a_title_turned_down_is_gone_even_if_it_was_stored() -> None:
    profile = Profile()
    names = ("Senior Nurse", "Deputy Head Nurse", LEADS)
    old_files(profile, ward(*names), *names)
    (question,) = profile.conflicts
    assert [o.value for o in question.options] == list(names)
    assert resolve(profile, question.id, "Senior Nurse")
    old_files(profile, ward(*names, known="p1"), *names)
    assert (profile.stations[0].title, profile.stations[0].aliases) == ("Senior Nurse", [])


def test_the_title_of_a_model_is_neither_stored_nor_asked_about() -> None:
    profile = Profile()
    names = (DEPUTY, LEADS, "Stationsleitung", "Deputy Head Nurse")
    old_files(profile, ward(*names), DEPUTY)
    assert profile.stations[0].aliases == ["Deputy Head Nurse"] and not profile.conflicts


@pytest.mark.parametrize(
    ("title", "other"),
    [
        ("Assistentin der Geschäftsführung", "Executive Assistant"),
        ("Assistentin der Geschäftsführung", "Assistant to the Managing Director"),
        ("Assistentin der Geschäftsführung", "PA to the CEO"),
        ("Assistentin des Vorstands", "Vorstandsassistentin"),
        ("Personalreferentin", "HR Manager"),
        ("Köchin", "Chef"),
        ("Seniorberaterin", "Lead Consultant"),
        ("Softwareentwickler", "Lead Developer"),
    ],
)
def test_two_names_for_one_job_are_kept_without_a_question(title: str, other: str) -> None:
    for first, later in ((title, other), (other, title)):
        profile = Profile()
        old_files(profile, ward(first, later), first, later)
        assert profile.stations[0].aliases == [later] and not profile.conflicts


# --- Run together ----------------------------------------------------------------------------------


def certificate(name: str, issuer: str, date: str, *quotes: tuple[str, str]) -> dict[str, Any]:
    evidence = [{"source": s, "quote": q} for s, q in quotes]
    return {"name": name, "issuer": issuer, "date": date, "evidence": evidence}


def test_certificates_need_a_source_and_one_name_can_be_two() -> None:
    profile = Profile()
    done = apply_patch(profile, Patch.model_validate({"certificates": [
        certificate("Sicherheitskurs", "TÜV Nord", "2018", ("q1", "Sicherheitskurs, TÜV Nord, 2018")),
        certificate("Sicherheitskurs", "DEKRA", "2023", ("q2", "Sicherheitskurs, DEKRA, 2023")),
        certificate("Sicherheitskurs", "Harvard", "1999", ("q2", "Sicherheitskurs")),
        certificate("Diplom in Weinkunde", "IHK", "2015"),
    ]}), FILES)  # fmt: skip
    assert [(c.issuer, c.date) for c in profile.certificates] == [
        ("TÜV Nord", "2018"), ("DEKRA", "2023"),
    ]  # fmt: skip
    assert done.dropped == ["Diplom in Weinkunde"]


def test_a_certificate_made_of_two_is_taken_apart() -> None:
    quotes = [("q1", "Sicherheitskurs, TÜV Nord, 2018"), ("q2", "Sicherheitskurs, DEKRA, 2023")]
    parts = [
        {"text": "Sicherheitskurs", "issuer": issuer, "date": date, "evidence": [{"source": s, "quote": q}]}
        for (s, q), issuer, date in zip(quotes, ("TÜV Nord", "DEKRA"), ("2018", "2023"), strict=True)
    ]  # fmt: skip

    def mixed() -> Profile:
        evidence = [Evidence(source=s, quote=q) for s, q in quotes]
        one = Certificate(
            id="c1", name="Sicherheitskurs", issuer="TÜV Nord", date="2023", evidence=evidence
        )
        return Profile(certificates=[one], next_id=5)

    profile = mixed()
    look(profile, mixed=[{"id": "c1", "parts": parts}])
    assert [(c.issuer, c.date) for c in profile.certificates] == [
        ("TÜV Nord", "2018"), ("DEKRA", "2023"),
    ]  # fmt: skip
    for wrong in ({"issuer": "Harvard"}, {"date": "1999"}, {"evidence": []}):
        profile = mixed()
        done = look(profile, mixed=[{"id": "c1", "parts": [parts[0] | wrong, parts[1]]}])
        assert len(profile.certificates) == 1 and done.left == ["c1"], wrong


def test_a_fact_made_of_two_is_taken_apart_and_loses_no_number() -> None:
    def split(*texts: str) -> list[str]:
        profile = kitchen()
        profile.stations[0].facts = [
            Fact(id="f1", text="Team von 34 und Speiseabfälle um 28 % gesenkt")
        ]
        quotes = ("Team von 34", "Speiseabfälle gemessen und um 28 % gesenkt")
        parts = [
            {"text": t, "evidence": [{"source": "q1", "quote": q}]}
            for t, q in zip(texts, quotes, strict=True)
        ]
        look(profile, mixed=[{"id": "f1", "parts": parts}])
        return [f.text for f in profile.stations[0].facts]  # fmt: skip

    assert len(split("Team von 34 geführt", "Speiseabfälle um 28 % gesenkt")) == 2
    assert len(split("Team geführt", "Speiseabfälle um 28 % gesenkt")) == 1
    assert len(split("Team von 340 und 34 geführt", "Speiseabfälle um 28 % gesenkt")) == 1


# --- Columns -----------------------------------------------------------------------------------------


def pdf(body: str) -> str:
    source = f'#set text(font: "Source Sans 3", size: 10pt)\n#text(18pt)[Milena Kastrup]\n\n{body}'
    return read("cv.pdf", typst.compile(source.encode(), font_paths=[str(FONTS)])).text


def grid(columns: str, *cells: str) -> str:
    return f"#grid(columns: {columns}, column-gutter: 1cm, row-gutter: 0.6em, {', '.join(f'[{c}]' for c in cells)})"


def test_columns_are_read_one_after_the_other() -> None:
    text = pdf("#v(1em) Zertifikate und Kurse im Überblick #v(1em)" + grid(
        "(1fr, 1fr)",
        "Diätetisch geschulte Köchin", "Hygienebeauftragte Küche",
        "Verband der Köche, 2021", "TÜV Rheinland, 2023",
    ) + "#v(2em) Sprachen und alles andere, was sonst noch in diesen Lebenslauf gehört")  # fmt: skip
    flat = re.sub(r"\s+", " ", text)
    assert "Diätetisch geschulte Köchin Verband der Köche, 2021" in flat
    assert "Hygienebeauftragte Küche TÜV Rheinland, 2023 Sprachen" in flat


def test_dates_and_levels_stay_with_what_they_belong_to() -> None:
    rows = [
        ("02/2020 – heute", "Küchenleiterin, Klinikküchen Emsland gGmbH"),
        ("04/2016 – 01/2020", "Souschefin, Hotel Tidenhof in Norddeich"),
        ("seit März 2012", "Köchin, Gasthaus Alte Schleuse in Emden"),
    ]
    left = pdf(grid("(5cm, 1fr)", *(c for row in rows for c in row)))
    right = pdf(grid("(1fr, 5cm)", *(c for row in rows for c in reversed(row))))
    for date, job in rows:
        assert f"{date} {job}" in left and f"{job} {date}" in right
    levels = pdf(
        grid("(5cm, 1fr)", "Deutsch", "Muttersprache", "Englisch", "B2", "Dänisch", "A2")
        + "#v(1em) Und noch ein Satz, damit genug auf der Seite steht."
    )
    assert "Deutsch Muttersprache" in levels and "Dänisch A2" in levels


# --- Answers that contradict the record ---------------------------------------------------------------


def answer(said: str, **correction: Any) -> tuple[Profile, Any]:
    profile = kitchen()
    source = Source(id="a1", person="x", kind="answer", text=said)
    out = {
        "heard": "",
        "corrections": [{"evidence": [{"source": "a1", "quote": said}]} | correction],
    }
    return profile, apply_patch(profile, AnswerOut.model_validate(out), [source])


def test_what_is_on_hold_is_no_longer_told_as_done() -> None:
    true = "Rezeptverwaltung vereinheitlicht, mehr als 40 Rezeptordner durchgesehen, Rest ruht"
    profile, done = answer(
        "Nee, durchgesehen sind sie, der Rest ruht", id="f1", field="text", value=true
    )
    fact = profile.facts()["f1"][0]
    assert done.corrected == 1 and fact.text == true
    assert [e.source for e in fact.evidence] == ["q1", "a1"]
    old = Patch.model_validate({"refined_facts": [{"id": "f1", "text": MERGED + ", Team von 34",
        "evidence": [{"source": "q1", "quote": MERGED}]}]})  # fmt: skip
    apply_patch(profile, old, FILES)
    assert fact.text == true, "the next old file does not finish it again"
    news = "Rezeptverwaltung vereinheitlicht, mehr als 40 Rezeptordner in eine Sammlung übernommen, jetzt fertig"
    done_now = Patch.model_validate({"refined_facts": [{"id": "f1", "text": news,
        "evidence": [{"source": "a2", "quote": "Das ist jetzt fertig"}]}]})  # fmt: skip
    said = Source(id="a2", person="x", kind="answer", text="Das ist jetzt fertig")
    apply_patch(profile, done_now, [said])
    assert fact.text == news, "but the person can"


def test_a_number_is_corrected_only_with_the_words_to_show_for_it() -> None:
    profile, _ = answer(
        "Das waren 12, nicht 40", id="f1", field="text", value=MERGED.replace("40", "12")
    )
    assert "12" in profile.facts()["f1"][0].text
    for value in (MERGED.replace("40", "70"), "Rezeptverwaltung pausiert"):
        profile, done = answer(
            "Das ist pausiert", id="f1", field="text", value=value, question="Was stimmt?"
        )
        assert profile.facts()["f1"][0].text == MERGED and not done.corrected
        assert {o.value for o in profile.conflicts[0].options} == {value, MERGED}


@pytest.mark.parametrize(
    ("said", "field", "value", "becomes"),
    [
        ("Ich bin da seit Juni 2024 weg", "end", "2024-06", "2024-06"),
        ("Ich bin da nicht mehr", "end", "2024-06", "now"),
        ("Das war bis 2015", "end", "2015", "now"),
        ("Angefangen hab ich schon im Januar", "start", "2020-01", "2020-01"),
    ],
)
def test_dates_are_corrected_if_they_were_said(
    said: str, field: str, value: str, becomes: str
) -> None:
    profile, _ = answer(said, id="p1", field=field, value=value)
    assert getattr(profile.stations[0], field) == becomes


def test_a_correction_in_the_conversation_reaches_the_profile(client: Client, llm: Script) -> None:
    person, app = client.with_application()
    said = "Zendesk ist noch nicht eingeführt, das ist nur geplant"
    llm.replies["answer"] = lambda call: {
        "heard": "Zendesk ist erst geplant.",
        "corrections": [{
            "id": "f4", "field": "text", "value": "Einführung von Zendesk begleitet, noch nicht eingeführt, nur geplant",
            "evidence": [{"source": call.user.split('<source id="')[1].split('"')[0], "quote": said}],
        }],
    }  # fmt: skip
    question = client.ok("GET", f"/applications/{app}")["match"]["questions"][0]["id"]
    body = {"question": question, "text": said}
    client.finish(client.ok("POST", f"/applications/{app}/answer", json=body)["task"])
    facts = client.ok("GET", f"/people/{person}")["profile"]["stations"][0]["facts"]
    assert "geplant" in next(f for f in facts if f["id"] == "f4")["text"]


# --- The whole way ---------------------------------------------------------------------------------------


def test_an_import_takes_a_second_look(client: Client, llm: Script) -> None:
    llm.replies["compare"] = {
        "same": [group("f2", "f3", question="Sind die 40 und die drei dasselbe?")]
    }
    person = client.with_profile()
    call = next(c for c in llm.calls if c.task == "compare")
    assert "cv.txt" in call.user and '"Drei Auszubildende angeleitet"' in call.user
    profile = client.ok("GET", f"/people/{person}")["profile"]
    assert len(profile["conflicts"]) == 1

    body = {"conflict": profile["conflicts"][0]["id"], "value": ""}
    client.ok("POST", f"/people/{person}/conflicts", json=body)
    files = [("files", ("cv2.txt", CV_TEXT.encode()))]
    client.finish(client.ok("POST", f"/people/{person}/files", files=files)["task"])
    assert "f3 and f2: two things" in llm.calls[-1].user
    assert not client.ok("GET", f"/people/{person}")["profile"]["conflicts"]


def test_without_the_second_look_the_import_still_counts(client: Client, llm: Script) -> None:
    llm.replies["compare"] = LLMError("busy")
    person = client.with_profile()
    assert client.ok("GET", f"/people/{person}")["profile"]["stations"]
