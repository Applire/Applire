# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wishes: they happen, or the person hears that they did not."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import docx
import pypdfium2 as pdfium
import pytest

from applire.config import Config
from applire.models import Contact, Evidence, Fact, Station
from applire.record import merge
from applire.report import hide, write_report
from applire.store import Store

from .conftest import Client, Script

NOTHING: dict[str, Any] = {
    "learned": [], "edits": [], "additions": [], "skills_place": "as_it_is", "most_pages": 0, "reply": "Erledigt.",
}  # fmt: skip


def news(kind: str, text: str, about: str = "", level: str = "") -> dict[str, str]:
    return {"kind": kind, "text": text, "about": about, "level": level}


def edit(id_: str, text: str, *facts: str) -> dict[str, Any]:
    return {"id": id_, "text": text, "facts": list(facts)}


class Desk:
    """An application with documents, and someone who wants something changed."""

    def __init__(self, client: Client, llm: Script) -> None:
        self.client, self.llm = client, llm
        self.person, self.app = client.with_documents()
        self.applire = client.app.state.applire  # type: ignore[attr-defined]

    def wish(
        self, text: str, *replies: dict[str, Any], line: str = "", doc: str = "cv"
    ) -> dict[str, Any]:
        queue = [NOTHING | r for r in replies]
        self.llm.replies["revise"] = lambda _: queue.pop(0)
        body = {"request": text, "line": line}
        task = self.client.ok("POST", f"/applications/{self.app}/{doc}/revise", json=body)["task"]
        view = self.client.finish(task)
        assert view["state"] == "done", view
        assert not queue, "it should have been asked again"
        return view["live"]

    @property
    def cv(self) -> Any:
        return self.applire.application(self.app).cv

    @property
    def record(self) -> Any:
        return self.applire.person(self.person).profile

    @property
    def asked(self) -> list[str]:
        return [c.user for c in self.llm.calls if c.task == "revise"]


@pytest.fixture
def desk(client: Client, llm: Script) -> Desk:
    return Desk(client, llm)


def test_a_skill_the_person_names_gets_onto_the_page_and_into_the_record(desk: Desk) -> None:
    done = desk.wish("Nimm Jira und Scrum auf", {
        "learned": [news("skill", "Jira"), news("skill", "Scrum")],
        "additions": [{"after": "skills", "text": "Methoden: Jira, Scrum", "facts": ["told"]}],
    })  # fmt: skip
    assert desk.cv.skills[-1].items == ["Jira", "Scrum"]
    assert {"Jira", "Scrum"} <= {s.name for s in desk.record.skills}
    assert done["changed"] == 1 and not done["missed"]


def test_moving_the_skills_loses_none(desk: Desk) -> None:
    before = [g.model_dump() for g in desk.cv.skills]
    desk.wish("Kenntnisse nach oben", {"skills_place": "before_career"})
    assert desk.cv.skills_first and [g.model_dump() for g in desk.cv.skills] == before


@pytest.mark.parametrize("template", ["klar", "kante", "seite", "satz", "word"])
def test_every_template_can_put_the_skills_first(desk: Desk, template: str) -> None:
    def reading() -> str:
        kind = "docx" if template == "word" else "pdf"
        data = desk.client.get(f"/api/applications/{desk.app}/download/cv.{kind}").content
        if kind == "pdf":
            return "".join(p.get_textpage().get_text_bounded() for p in pdfium.PdfDocument(data))
        return "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)

    if template != "word":
        desk.client.ok("PATCH", f"/applications/{desk.app}", json={"style": {"template": template}})
    skill = desk.cv.skills[0].items[0]
    job = desk.cv.stations[0].lines[0].text[:12]
    if template != "seite":  # its skills are at the side, which is read first anyway
        assert reading().index(job) < reading().index(skill)
    desk.wish("Kenntnisse nach oben", {"skills_place": "before_career"})
    assert reading().index(skill) < reading().index(job)


def test_a_wish_for_one_page_is_kept(desk: Desk) -> None:
    lines = [
        f"Aufgabe Nummer {'abcdefghij'[n % 10] * 9} erledigt und danach dokumentiert"
        for n in range(70)
    ]
    station = desk.cv.stations[0].station
    with desk.applire.editing(desk.app) as app:
        first = app.cv.stations[0]
        first.lines += [
            first.lines[0].model_copy(
                update={"id": f"l{100 + n}", "text": x, "weight": 1, "by": "user"}
            )
            for n, x in enumerate(lines)
        ]
    assert len(desk.applire.paper(desk.app, "cv").pages) > 1
    desk.wish("Eine Seite", {"most_pages": 1})
    assert len(desk.applire.paper(desk.app, "cv").pages) == 1
    assert desk.cv.stations[0].station == station and desk.cv.stations[0].lines


def test_a_station_can_go_and_its_heading_with_it(desk: Desk) -> None:
    gone = desk.cv.stations[-1].station
    desk.wish("Die letzte Station raus", {"edits": [edit(gone, "")]})
    assert gone not in [s.station for s in desk.cv.stations]
    assert desk.record.station(gone), "it stays in the record for the next application"


def test_a_correction_changes_the_record_and_the_page(desk: Desk) -> None:
    desk.wish(
        "Ich spreche Englisch auf B1", {"learned": [news("language", "Englisch", level="B1")]}
    )
    own = next(x for x in desk.record.languages if x.name == "Englisch")
    desk.wish("Englisch ist C1", {"learned": [news("language", "Englisch", own.id, "C1")]})
    assert [(x.name, x.level) for x in desk.cv.languages if x.id == own.id] == [("Englisch", "C1")]
    assert [x.level for x in desk.record.languages if x.name == "Englisch"] == ["C1"]


def test_what_was_refused_is_tried_again_and_nothing_is_lost_meanwhile(desk: Desk) -> None:
    row = desk.cv.skills[0]
    done = desk.wish(
        "Mehr Technik",
        {"edits": [edit(row.id, "")], "additions": [{"after": "skills", "text": "Technik: Kubernetes", "facts": []}]},
        {"reply": "Kubernetes steht nicht in deinem Profil. Kennst du es?"},
    )  # fmt: skip
    assert "Kubernetes" in desk.asked[1].split("<refused>")[1]
    assert desk.cv.skills[0].items == row.items
    assert done["changed"] == 0 and done["reply"].startswith("Kubernetes steht nicht")


def test_if_it_fails_twice_nothing_is_removed_and_the_person_is_told(desk: Desk) -> None:
    row = desk.cv.skills[0]
    broken = {
        "edits": [edit(row.id, "")],
        "additions": [{"after": "nowhere", "text": "x", "facts": ["f1"]}],
    }
    done = desk.wish("Anders", broken, broken)
    assert desk.cv.skills[0].items == row.items
    assert done["missed"]


def test_the_model_does_not_put_words_into_the_mouth(desk: Desk) -> None:
    line = desk.cv.stations[0].lines[0].id
    desk.wish(
        "Klingt zu brav",
        {"learned": [news("fact", "Leitet 60 Leute")], "edits": [edit(line, "60 Leute geleitet", "told")]},
        {},
    )  # fmt: skip
    assert "60 Leute" not in desk.cv.model_dump_json() + desk.record.model_dump_json()


def test_the_conversation_goes_on(desk: Desk) -> None:
    desk.wish("Nenn mich Leiterin", {"reply": "Bist du das offiziell, und seit wann?"})
    station = desk.cv.stations[0].station
    desk.wish("Ja, seit Mai", {
        "learned": [news("title", "Leiterin Kundenservice", station)],
        "edits": [edit(station, "Leiterin Kundenservice")],
    })  # fmt: skip
    assert "Bist du das offiziell" in desk.asked[1] and "Nenn mich Leiterin" in desk.asked[1]
    assert desk.cv.stations[0].title == "Leiterin Kundenservice"


def test_nobody_is_promoted_without_saying_so(desk: Desk) -> None:
    station = desk.cv.stations[0]
    desk.wish("Klingt zu klein", {"edits": [edit(station.station, "Direktorin")]}, {})
    assert "higher rank" in desk.asked[1]
    assert desk.cv.stations[0].title == station.title


def test_a_higher_title_nobody_said_is_not_learned(desk: Desk) -> None:
    station = desk.cv.stations[0]
    learned = {"learned": [news("title", "Head of Service", station.station)]}
    desk.wish("Übersetz meine Berufsbezeichnung", learned, {})
    assert "higher rank" in desk.asked[1]
    assert not desk.record.stations[0].aliases


def twice(desk: Desk) -> tuple[str, str]:
    """The same work, once in the job and once as a project under another name."""
    quote = [Evidence(source="q1", quote="Reklamationen")]
    with desk.applire.editing_person(desk.person) as person:
        job = person.profile.stations[0]
        job.facts.append(Fact(id="f90", text="Beschwerde-Radar aufgebaut", evidence=quote))
        facts = [Fact(id="f91", text="Monatlichen Bericht eingeführt", evidence=quote)]
        project = Station(id="p90", kind="project", title="Reklamations-Analyse", facts=facts)
        person.profile.stations.append(project)
    with desk.applire.editing(desk.app) as app:
        first = app.cv.stations[0]
        extra = first.model_copy(
            deep=True, update={"station": "p90", "title": "Reklamations-Analyse"}
        )
        extra.lines = [
            first.lines[0].model_copy(
                update={"id": "l90", "facts": ["f91"], "text": "Monatlichen Bericht eingeführt"}
            )
        ]
        app.cv.stations.append(extra)
    return job.id, "p90"


def test_one_thing_under_two_names_becomes_one(desk: Desk) -> None:
    job, project = twice(desk)
    desk.wish("Die Analyse und der Radar sind dasselbe", {
        "learned": [news("same", "f90", project)],
        "edits": [edit("l90", "")],
        "additions": [{"after": job, "text": "Monatlichen Bericht eingeführt", "facts": ["f91"]}],
    })  # fmt: skip
    assert project not in [s.station for s in desk.cv.stations]
    assert desk.cv.stations[0].lines[0].text == "Monatlichen Bericht eingeführt"
    assert not desk.record.station(project), "or it would be back in the next application"
    assert {"f90", "f91"} <= {f.id for f in desk.record.station(job).facts}


def test_uniting_two_facts_loses_neither_what_they_say_nor_who_cites_them(desk: Desk) -> None:
    profile = desk.record
    facts = profile.stations[0].facts
    first, second, third = facts[:3]
    second.text = first.text + "."
    assert merge(profile, second.id, first.id) and ";" not in first.text
    assert merge(profile, third.id, first.id)
    assert third.text in first.text
    for old in (second, third):
        proof = profile.facts()[old.id][0]
        assert proof is first, "a document that cites it must not lose its proof"


def test_things_that_do_not_fit_together_stay_apart(desk: Desk) -> None:
    job, project = twice(desk)
    profile = desk.record
    before = profile.model_dump()
    for gone, kept in ((job, "f90"), ("f91", project), (project, "nope"), ("nope", job)):
        if (gone, kept) != ("f91", project):
            assert not merge(profile, gone, kept)
            assert profile.model_dump() == before


# --- The report --------------------------------------------------------------------------------------


def test_the_report_tells_what_happened_but_not_to_whom(
    desk: Desk, config: Config, tmp_path: Path
) -> None:
    with desk.applire.editing_person(desk.person) as person:
        person.profile.contact.phone = "0171 2345678"
        person.profile.contact.email = "lena@example.org"
    desk.applire.store.set_setting(
        "llm", {"provider": "openai", "key": "sk-geheim-123", "model": "m"}
    )
    desk.wish(
        "Lena Brandt will Jira, ruf an: +49 171/2345678\nLena Brandt, CV_LenaBrandt.pdf",
        {"reply": "Kennst du Jira?"},
    )
    told = write_report(config, tmp_path)
    path = next(tmp_path.glob("applire-report-*.zip"))
    assert str(path) in told
    with zipfile.ZipFile(path) as bundle:
        files = {n: bundle.read(n).decode() for n in bundle.namelist()}
    everything = "\\n".join(files.values())
    for private in ("Lena", "Brandt", "2345678", "lena@example.org", "sk-geheim-123"):
        assert private not in everything
    journal = json.loads(files["person-1/journal.json"])
    wish = next(e for e in journal if e["what"] == "wish")
    assert wish["data"]["reply"] == "Kennst du Jira?" and "[name]" in wish["data"]["wish"]
    assert {"reply", "done"} <= {e["what"] for e in journal}
    assert json.loads(files["person-1/application-1.json"])["cv"]


def test_a_report_about_one_person_leaves_the_others_out(client: Client) -> None:
    mine, other = client.with_profile(), client.with_profile()
    client.ok("PATCH", f"/people/{other}/contact", json={"name": "Ottokar Fremd"})
    client.ok("POST", f"/people/{other}/facts", json={"station": "", "text": "Imkerei Wabenglück"})
    client.ok("POST", f"/people/{mine}/facts", json={"station": "", "text": "Chor Morgenrot"})
    response = client.get(f"/api/people/{mine}/report")
    assert "applire-report-" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
        names = bundle.namelist()
        everything = "".join(bundle.read(n).decode() for n in names)
    assert "Morgenrot" in everything
    assert "Wabenglück" not in everything and "Fremd" not in everything
    assert not any(n.startswith("person-2") for n in names)
    assert client.get("/api/people/nobody/report").status_code == 404


def test_birthdays_and_files_named_after_people_are_hidden(desk: Desk) -> None:
    contact = desk.record.contact.model_copy(
        update={
            "name": "Anna-Lena Groß",
            "birth_date": "1985-03-09",
            "street": "Am Ring 5",
            "city": "50667 Köln",
        }
    )
    text = "CV_Anna-Lena_Groß.pdf, geb. 9.3.1985 (09.03.1985, 9. März 1985), Am Ring 5, 50667 Köln, Messe Köln, Großkunden, Annahme"
    assert hide(text, contact) == (
        "CV_[name].pdf, geb. [birthday] ([birthday], [birthday]), [street], [city], Messe Köln, Großkunden, Annahme"
    )


@pytest.mark.parametrize(
    ("text", "left"),
    [
        ("a@b, kundenpost77@example.or\ng, x", "a@b, [mail], x"),
        ("kunden-\npost77@example.org", "[mail]"),
        ("www.netz.example/in/lena-\nbrandt-7", "[link]"),
        ("Am Lin-\ndenring 5", "[street]"),
        ("0171 234\n5678", "[phone]"),
        ("0171\n2345678", "[phone]"),
        ("+49 (0)171-\n2345678", "[phone]"),
        ("0171.234.5678", "[phone]"),
        ("2019\n0171 2345678", "2019\n[phone]"),
    ],
)
def test_a_line_break_does_not_give_the_address_away(text: str, left: str) -> None:
    contact = Contact(
        name="Lena Brandt",
        email="kundenpost77@example.org",
        phone="+49 171 2345678",
        street="Am Lindenring 5",
        links=["www.netz.example/in/lena-brandt-7"],
    )
    assert hide(text, contact) == left


def test_the_journal_goes_when_the_person_or_the_application_goes(
    desk: Desk, config: Config
) -> None:
    desk.wish("Anders", {})
    store: Store = desk.applire.store
    assert any(e["application"] == desk.app for e in store.journal(desk.person))
    desk.client.ok("DELETE", f"/applications/{desk.app}")
    left = store.journal(desk.person)
    assert left and not any(e["application"] for e in left)
    desk.client.ok("DELETE", f"/people/{desk.person}")
    assert store._one("SELECT COUNT(*) AS n FROM journal WHERE person IS NOT NULL")["n"] == 0


def test_a_failure_is_in_the_journal(desk: Desk) -> None:
    desk.llm.replies["revise"] = lambda _: {"unusable": True}
    task = desk.client.ok(
        "POST", f"/applications/{desk.app}/cv/revise", json={"request": "x", "line": ""}
    )
    assert desk.client.finish(task["task"])["state"] == "failed"
    last = desk.applire.store.journal(desk.person)[-1]
    assert (last["what"], last["data"]["step"]) == ("failed", "revise")


def test_the_address_above_the_letter_can_be_changed_in_the_chat(desk: Desk) -> None:
    before = desk.applire.application(desk.app).job.company
    lines = f"{before}\nHafenstraße 12\n48153 Münster"
    done = desk.wish(
        "Die Adresse fehlt: Hafenstraße 12, 48153 Münster", {"recipient": lines}, doc="letter"
    )
    assert desk.applire.application(desk.app).job.recipient == lines
    assert done["changed"] == 1
    assert before in desk.asked[-1].split("<recipient>")[1]


def test_nobody_makes_up_a_street(desk: Desk) -> None:
    made_up = {"recipient": "Lichtblau\nHafenstraße 99\n48153 Münster"}
    done = desk.wish("Ergänze die Adresse der Firma", made_up, {}, doc="letter")
    assert desk.applire.application(desk.app).job.recipient == ""
    assert done["changed"] == 0
