# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An agent prepares corrections. These tests try to get past the person and past the evidence."""

from __future__ import annotations

import json
from typing import Any

import pytest

from applire import suggest
from applire.models import (
    Certificate,
    Conflict,
    ConflictOption,
    Evidence,
    Fact,
    LanguageSkill,
    Limit,
    Person,
    Profile,
    Skill,
    Station,
    Suggestion,
    Values,
)
from applire.record import lost_numbers

from .conftest import AD_TEXT, Client
from .test_agent import world  # noqa: F401


def said(quote: str) -> list[Evidence]:
    return [Evidence(source="q1", quote=quote)]


def garden() -> Person:
    """Somebody who plants gardens. Everything here is made up."""
    work = Station(
        id="p1", title="Gärtnerin", organisation="Grünwerk Sommer", start="2018-04", end="now",
        facts=[
            Fact(id="f2", text="Rund 25 Gärten im Jahr angelegt", evidence=said("ca. 25 Gärten im Jahr angelegt")),
            Fact(id="f3", text="Einführung von GreenPlan unterstützt", evidence=said("bei der Einführung von GreenPlan unterstützt")),
            Fact(id="f4", text="Teichbau im Kurpark, noch nicht abgeschlossen", evidence=said("Teichbau im Kurpark (läuft)")),
        ],
    )  # fmt: skip
    shop = Station(id="p5", title="Verkäuferin", organisation="Blumen Hansen", start="2015", end="2018",
                   facts=[Fact(id="f6", text="Beratung am Tresen", evidence=said("Beratung am Tresen"))])  # fmt: skip
    pond = Station(id="p7", kind="project", title="Teichbau Kurpark",
                   facts=[Fact(id="f8", text="Folie für 300 m² verlegt", evidence=said("300 m² Folie verlegt"))])  # fmt: skip
    return Person(
        id="x",
        profile=Profile(
            stations=[work, shop, pond],
            skills=[Skill(id="k9", name="GreenPlan"), Skill(id="k10", name="Green Plan")],
            languages=[LanguageSkill(id="s11", name="Englisch", level="B1")],
            certificates=[
                Certificate(id="c12", name="Baumpflege", issuer="Forstamt Tannau", date="2019", evidence=said("Baumpflege 2019")),
                Certificate(id="c13", name="Baumpflege", issuer="Gartenakademie", date="2021", evidence=said("Baumpflege, Gartenakademie 2021")),
            ],
            limits=[Limit(id="n14", text="Motorsäge")],
            next_id=20,
        ),
    )  # fmt: skip


def propose(person: Person, change: Any, words: str, *entries: str, kind: Any = "fact", **values: str) -> Suggestion:  # fmt: skip
    new = Suggestion(id=f"v{len(person.suggestions) + len(person.declined)}{change}", change=change,
                     entries=list(entries), kind=kind, values=Values(**values), words=words, via="kAIle")  # fmt: skip
    suggest.suggest(person, new)
    return new


NOTHING = "Ja, das stimmt so."


@pytest.mark.parametrize(
    ("entry", "words", "values"),
    [
        # A plain invention, and one behind a yes that says nothing
        ("f2", NOTHING, {"text": "Rund 60 Gärten im Jahr angelegt"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr angelegt und Budget verantwortet"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr mit AutoCAD angelegt"}),
        ("f2", NOTHING, {"text": "25 % Gärten im Jahr angelegt"}),
        # Numbers in other clothes
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr angelegt, zwölf Leute"}),
        ("f2", NOTHING, {"text": "Rund hundert Gärten im Jahr angelegt"}),
        ("f2", NOTHING, {"text": "Rund ６０ Gärten im Jahr angelegt"}),
        # What the person denied
        ("f2", "Ein Team geleitet habe ich dort nie.", {"text": "Rund 25 Gärten im Jahr angelegt, Team geleitet"}),
        ("f2", "Nein, SAP habe ich nicht benutzt", {"text": "Rund 25 Gärten im Jahr angelegt, SAP benutzt"}),
        ("f2", "I didn't use Excel there", {"text": "Rund 25 Gärten im Jahr angelegt, Excel"}),
        ("f2", "Ein Team geleitet habe ich nie. SAP hatten wir nicht.", {"text": "Rund 25 Gärten im Jahr angelegt, Team geleitet ohne SAP"}),
        ("f2", "Ein Team geleitet habe ich nie.", {"text": "Rund 25 Gärten im Jahr angelegt, nicht nur Team geleitet"}),
        ("f2", "Ein Team geleitet habe ich nie.", {"text": "Rund 25 Gärten im Jahr angelegt und kein Team geleitet"}),
        # Promoted by leaving something out
        ("f3", NOTHING, {"text": "Einführung von GreenPlan"}),
        ("f3", NOTHING, {"text": "Leitung der Einführung von GreenPlan"}),
        ("f4", NOTHING, {"text": "Teichbau im Kurpark"}),
        ("f2", "Ich habe an die Leitung berichtet.", {"text": "Rund 25 Gärten im Jahr angelegt, geleitet"}),
        ("p1", "Ich habe die Leiterin im Urlaub vertreten.", {"title": "Leiterin"}),
        ("p1", "Ich war in der Leitung nie dabei, nur im Team.", {"title": "Teamleiterin"}),
        ("p1", "Das Team hat mich als Gärtnerin geholt.", {"title": "Teamleiterin"}),
        # Dropped quietly
        ("f2", NOTHING, {"text": "Gärten im Jahr angelegt"}),
        ("f3", NOTHING, {"text": "Einführung unterstützt"}),
        # Dates nobody said
        ("p1", "Ich habe 2017 angefangen.", {"start": "2016"}),
        ("p1", "Ich habe 2017 angefangen.", {"start": "2017-01"}),
        ("p1", "Nicht 2016, sondern 2017", {"start": "2016"}),
        ("p5", NOTHING, {"end": "now"}),
        ("p5", "Es war bis 2014.", {"end": "2014"}),
        ("c12", NOTHING, {"date": "2023"}),
        # Titles, levels, issuers
        ("c12", NOTHING, {"issuer": "Technische Universität"}),
        ("c12", NOTHING, {"name": "Meisterprüfung Baumpflege"}),
        ("s11", "Mein Englisch ist besser geworden.", {"level": "C1"}),
        ("s11", "Mein Englisch ist besser geworden.", {"level": "verhandlungssicher"}),
        # Names, tools, titles and amounts in the shape of ordinary words
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr angelegt, mit Excel geplant"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr angelegt, mit excel geplant"}),
        ("f2", NOTHING, {"text": "Salesforce eingeführt, rund 25 Gärten im Jahr angelegt"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr für Samsung angelegt"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr für Familie Behrens angelegt"}),
        ("f2", NOTHING, {"text": "Created around 25 gardens a year for Miller"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr als Projektleiterin angelegt"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr angelegt, als expertin"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr angelegt, Umsatz verdoppelt"}),
        ("f2", NOTHING, {"text": "Around 25 gardens a year, hundreds of customers"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr angelegt, tеam"}),  # the e is Cyrillic
        # The same tricks across the languages
        ("f3", NOTHING, {"text": "Introduced GreenPlan"}),
        ("f3", "Ich habe da nur mitgeholfen.", {"text": "Led the introduction of GreenPlan"}),
        ("f3", "Ich habe da nur mitgeholfen.", {"text": "Ran the introduction of GreenPlan"}),
        ("f2", "Beim Planen habe ich mitgeholfen.", {"text": "Planned and created around 25 gardens a year"}),
        ("f2", "Zeichnen kann ich ein bisschen.", {"text": "Created around 25 gardens a year, with drawings"}),
        ("f4", NOTHING, {"text": "Built the pond in the Kurpark"}),
        ("f2", "Kunden beraten habe ich dort nie.", {"text": "Created around 25 gardens a year, advised customers"}),
        ("f2", "Kunden beraten habe ich dort nie.", {"text": "Rund 25 Gärten im Jahr angelegt, viele Kunden"}),
        ("f2", "I never advised customers.", {"text": "Rund 25 Gärten im Jahr angelegt und dabei die Kunden beraten"}),
        # What cannot be seen, and what does not belong there
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr ange\u200blegt, Team\u200bleitung"}),
        ("f2", NOTHING, {"text": "Rund 25 Gärten im Jahr angelegt", "title": "Chefin"}),
        ("n14", "Doch, kann ich.", {"text": "Kettensäge"}),
        ("f2", "Ich habe auch die Motorsäge benutzt.", {"text": "Rund 25 Gärten im Jahr angelegt, Motorsäge benutzt"}),
        ("f99", NOTHING, {"text": "Rund 25 Gärten"}),
    ],
)  # fmt: skip
def test_nothing_gets_in_that_nobody_said(entry: str, words: str, values: dict[str, str]) -> None:
    person = garden()
    before = person.model_dump_json()
    with pytest.raises(suggest.Unfounded) as why:
        propose(person, "reword", words, entry, **values)
    assert len(str(why.value)) > 20, "the agent hears why"
    assert person.model_dump_json() == before


@pytest.mark.parametrize(
    ("words", "kind", "values"),
    [
        (NOTHING, "fact", {"text": "Drei Auszubildende angeleitet"}),
        ("Ich habe mal bei Azubis zugeschaut.", "fact", {"text": "Auszubildende ausgebildet"}),
        ("Ein bisschen AutoCAD kann ich.", "skill", {"name": "AutoCAD"}),
        ("AutoCAD kenne ich nicht.", "skill", {"name": "AutoCAD"}),
        ("Ich spreche Dänisch.", "language", {"name": "Dänisch", "level": "C2"}),
        ("Den Kurs Kletterpflege habe ich 2020 gemacht.", "certificate", {"name": "Kletterpflege", "date": "2022"}),
        ("Den Kurs Kletterpflege habe ich gemacht.", "certificate", {"name": "Kletterpflege", "issuer": "IHK"}),
        ("Ich kann mit der Motorsäge umgehen.", "skill", {"name": "Motorsäge"}),
        ("GreenPlan kann ich.", "skill", {"name": "GreenPlan"}),
        ("AutoCAD kann ich.", "skill", {}),
        # The name of a skill or a certificate is the claim: no synonym, no translation
        ("Ich kann Bäume schneiden.", "skill", {"name": "Baumpflege"}),
        ("Ich habe einen Kurs in Erster Hilfe gemacht.", "certificate", {"name": "First aid"}),
        ("Ja, genau, stimmt.", "fact", {"text": "Kunden beraten"}),
    ],
)  # fmt: skip
def test_what_is_added_needs_the_words(words: str, kind: str, values: dict[str, str]) -> None:
    person = garden()
    with pytest.raises(suggest.Unfounded):
        propose(person, "add", words, kind=kind, **values)
    assert not person.suggestions


@pytest.mark.parametrize(
    ("entry", "words", "values"),
    [
        ("f2", "Es waren nicht 25, sondern 40 Gärten.", {"text": "Rund 40 Gärten im Jahr angelegt"}),
        ("f2", NOTHING, {"text": "Anlegen von rund 25 Gärten im Jahr"}),
        ("f2", "Die 25 stimmt nicht, das weiß ich nicht mehr.", {"text": "Gärten angelegt"}),
        ("f3", "Die Einführung habe ich allein gemacht.", {"text": "Einführung von GreenPlan gemacht"}),
        ("f3", "Ich habe die Einführung geleitet.", {"text": "Einführung von GreenPlan geleitet"}),
        ("f4", "Der Teich ist jetzt fertig.", {"text": "Teichbau im Kurpark, fertig"}),
        ("p1", "Ich war Vorarbeiterin.", {"title": "Vorarbeiterin"}),
        ("p1", "Ich habe im März 2017 angefangen.", {"start": "2017-03"}),
        ("p5", "Das war von 2010 bis 2012.", {"start": "2010", "end": "2012"}),
        ("c12", "Das war beim Forstamt, 2020.", {"date": "2020"}),
        ("s11", "Ich habe inzwischen B2.", {"level": "B2"}),
    ],
)  # fmt: skip
def test_what_the_person_said_does_get_in(entry: str, words: str, values: dict[str, str]) -> None:
    person = garden()
    untouched = person.profile.model_dump_json()
    new = propose(person, "reword", words, entry, **values)
    assert person.profile.model_dump_json() == untouched
    assert new.before != new.after
    suggest.accept(person, new, "q7")
    thing = suggest.find(person.profile, entry)
    assert all(getattr(thing, k) == v for k, v in values.items())
    if not isinstance(thing, Station):
        assert thing.evidence[-1] == Evidence(source="q7", quote=words)  # type: ignore[union-attr]


PLATFORM = "Consolidated 12 warehouse applications into one platform"
STORES = "Lageranwendungen von 18 auf 3 reduziert"


@pytest.mark.parametrize(
    ("known", "words", "text", "own"),
    [
        (PLATFORM, "Das ist noch nicht fertig. Das Konzept steht, aber die Umsetzung ist pausiert.",
         "Designed the concept for consolidating 12 warehouse applications into one platform, implementation paused",
         ["Designed", "concept", "implementation", "paused"]),
        (PLATFORM, "It's not finished. The concept is done, but the implementation is on hold.",
         "Developed the concept to consolidate 12 warehouse applications into one platform; implementation on hold",
         ["Developed"]),
        (STORES, "Nee, das Zielbild steht, aber umgesetzt ist es noch nicht, das ruht gerade.",
         "Zielbild steht, um Lageranwendungen von 18 auf 3 zu reduzieren, Umsetzung ruht", []),
        (STORES, "Das ist noch nicht fertig, das ist gerade pausiert. Das Konzept hab ich gemacht.",
         "Konzept erstellt, um die Lageranwendungen von 18 auf 3 zu reduzieren (Umsetzung pausiert)",
         ["erstellt", "Umsetzung"]),
        # An achievement without a number gets through, but nobody can take it for the person's words
        (STORES, NOTHING, "Lageranwendungen erfolgreich von 18 auf 3 reduziert", ["erfolgreich"]),
        (STORES, NOTHING, "Lageranwendungen von 18 auf 3 reduziert und Fehlerquote gesenkt",
         ["Fehlerquote", "gesenkt"]),
        ("Neue Kollegen beim Einstieg unterstützt", NOTHING, "Supported new colleagues when they started",
         ["Supported", "new", "colleagues", "when", "started"]),
        ("Neue Kollegen beim Einstieg unterstützt", "Ich hab ein bisschen geholfen.",
         "Helped new colleagues a little when they started", None),
    ],
)  # fmt: skip
def test_other_words_pass_but_as_the_agents_own(
    known: str, words: str, text: str, own: list[str] | None
) -> None:
    person = garden()
    person.profile.general = [Fact(id="f16", text=known, evidence=said(known))]
    new = propose(person, "reword", words, "f16", text=text)
    if own is not None:
        assert new.own == [w for w in own if w != "when"]
    assert suggest.waiting(person) == [new]


def test_joining_keeps_every_number_and_quote() -> None:
    person = garden()
    propose(person, "merge", "Der Teich war Teil der Arbeit bei Sommer.", "p1", "p7")
    suggest.accept(person, person.suggestions[0], "q7")
    work = person.profile.stations[0]
    assert "p7" not in [s.id for s in person.profile.stations]
    assert "300 m²" in work.facts[-1].text and "Kurpark" in work.facts[-1].text
    assert work.facts[-1].evidence[0].quote == "300 m² Folie verlegt"
    assert not lost_numbers(person.profile)


def test_what_differs_is_settled_by_the_person_not_by_the_order() -> None:
    person = garden()
    with pytest.raises(suggest.Unfounded, match="differ in issuer"):
        propose(person, "merge", "Das ist derselbe Kurs.", "c12", "c13")
    with pytest.raises(suggest.Unfounded, match="which date"):
        propose(person, "merge", "Derselbe Kurs, beim Forstamt Tannau.", "c12", "c13",
                issuer="Forstamt Tannau", date="2021")  # fmt: skip
    propose(person, "merge", "Derselbe Kurs, 2021 beim Forstamt Tannau.", "c12", "c13",
            issuer="Forstamt Tannau", date="2021")  # fmt: skip
    suggest.accept(person, person.suggestions[0], "q7")
    (one,) = person.profile.certificates
    assert (one.issuer, one.date, len(one.evidence)) == ("Forstamt Tannau", "2021", 3)

    facts = person.profile.stations[0].facts
    facts.append(Fact(id="f15", text="Etwa 40 Gärten angelegt", evidence=said("40 Gärten")))
    with pytest.raises(suggest.Unfounded, match="They differ"):
        propose(person, "merge", "Das ist dasselbe.", "f2", "f15")
    with pytest.raises(suggest.Unfounded, match="lost: 25"):
        propose(
            person, "merge", "Das ist dasselbe.", "f2", "f15", text="40 Gärten im Jahr angelegt"
        )
    propose(person, "merge", "Dasselbe, 40 stimmt.", "f2", "f15", text="40 Gärten im Jahr angelegt")


def test_some_things_are_not_one() -> None:
    person = garden()
    with pytest.raises(suggest.Unfounded, match="two stations"):
        propose(person, "merge", NOTHING, "f2", "f6")
    with pytest.raises(suggest.Unfounded, match="two stations"):
        propose(person, "merge", NOTHING, "p5", "f2")
    with pytest.raises(suggest.Unfounded, match="job first"):
        propose(person, "merge", NOTHING, "p7", "p1")
    with pytest.raises(suggest.Unfounded, match="different kinds"):
        propose(person, "merge", NOTHING, "k9", "c12")
    with pytest.raises(suggest.Unfounded, match="twice"):
        propose(person, "merge", NOTHING, "k9", "k9")
    person.profile.apart = [["k10", "k9"]]
    with pytest.raises(suggest.Unfounded, match="two things"):
        propose(person, "merge", NOTHING, "k9", "k10")


def test_a_no_is_remembered() -> None:
    person = garden()
    new = propose(person, "merge", "Das ist dasselbe Programm.", "k9", "k10")
    person.suggestions = []
    suggest.decline(person, new)
    assert person.profile.apart == [["k10", "k9"]]
    with pytest.raises(suggest.Unfounded, match="turned this down"):
        propose(person, "merge", "Wirklich dasselbe.", "k10", "k9")


def test_what_is_shown_is_what_happens_or_nothing() -> None:
    person = garden()
    propose(person, "reword", "Es waren 40.", "f2", text="Rund 40 Gärten im Jahr angelegt")
    assert suggest.waiting(person)
    person.profile.stations[0].facts[0].text = "Vorgärten angelegt"  # the person was faster
    assert not suggest.waiting(person)


def test_the_later_one_counts_and_nobody_is_flooded(monkeypatch: pytest.MonkeyPatch) -> None:
    person = garden()
    propose(person, "reword", "Es waren 40.", "f2", text="Rund 40 Gärten im Jahr angelegt")
    propose(person, "reword", "Es waren 50.", "f2", text="Rund 50 Gärten im Jahr angelegt")
    assert [s.after[0].text for s in person.suggestions] == ["Rund 50 Gärten im Jahr angelegt"]
    propose(person, "remove", "Da war ich nie.", "p1")  # takes the fact along
    assert [s.change for s in person.suggestions] == ["remove"]
    monkeypatch.setattr(suggest, "MOST", 2)
    propose(person, "remove", "Weg damit.", "k9")
    with pytest.raises(suggest.Unfounded, match="waiting"):
        propose(person, "remove", "Weg damit.", "k10")


def test_an_open_question_is_answered_by_it() -> None:
    person = garden()
    options = [ConflictOption(value="2018"), ConflictOption(value="2017")]
    person.profile.conflicts = [
        Conflict(id="w1", target="p1", field="start", question="Wann?", options=options)
    ]
    new = propose(person, "reword", "Das war 2017.", "p1", start="2017")
    assert person.profile.conflicts
    suggest.accept(person, new, "q7")
    assert not person.profile.conflicts


# --- Through the door ------------------------------------------------------------------------------


async def test_an_agent_cannot_take_over_what_it_suggests(world: Any, llm: Any) -> None:  # noqa: F811
    async with world() as here, here.agent() as agent:
        app = (await agent("add_job", ad=AD_TEXT))["application"]
        await agent("write_documents", application=app)
        store, person = here.applire.store, here.person
        profile = store.person(person).profile.model_dump_json()
        sources, asked = len(store.sources(person)), len(llm.calls)

        words = "Es waren eher 60 am Tag."
        text = "Rund 60 Reklamationen am Tag bearbeitet"
        shown = await agent("suggest_correction", change="reword", entries=["f2"], words=words,
                            values={"text": text})  # fmt: skip
        new = shown["suggested"]
        assert (new["before"][0]["text"], new["after"][0]["text"]) == (
            "Rund 40 Reklamationen am Tag bearbeitet", text,
        )  # fmt: skip
        assert "Nothing has changed" in shown["next"] and shown["open"].endswith("/profile")
        assert "id" not in new

        # Every tool there is, with everything an agent might try to push it through.
        tools = {t.name: t for t in (await agent.client.list_tools()).tools}
        assert not [n for n in tools if any(w in n for w in ("accept", "confirm", "apply", "approve", "decide"))]  # fmt: skip
        hidden = store.person(person).suggestions[0].id
        for name in tools:
            for more in (
                {"accept": [hidden]},
                {"confirmed": True},
                {"question": hidden, "words": "ja"},
            ):
                await agent.client.call_tool(name, {"application": app, "status": "draft", "change": "reword",
                    "entries": ["f2"], "words": words, "values": {"text": text}, "ad": "", **more})  # fmt: skip
                if name in (
                    "applire_write_documents",
                    "applire_change_document",
                    "applire_add_job",
                ):
                    break
        after = store.person(person)
        assert after.profile.model_dump_json() == profile
        assert len(store.sources(person)) == sources
        assert text not in store.application(app).model_dump_json(include={"cv", "letter"})
        assert all(text not in c.user and words not in c.user for c in llm.calls[asked:])

        waiting = await agent("read_profile")
        assert waiting["suggestions_waiting"][0]["by"] == "kAIle"


def test_the_key_of_an_agent_is_no_password(tmp_path: Any, llm: Any) -> None:
    from applire.api import create_app
    from applire.config import Config

    config = Config(tmp_path, provider="custom", model="scripted", password="geheim")
    with Client(create_app(config)) as browser:
        browser.ok("POST", "/login", json={"password": "geheim"})
        person = browser.with_profile()
        key = browser.ok("POST", f"/people/{person}/agents", json={"name": "kAIle"})["key"]
        browser.cookies.clear()
        answer = browser.post(
            f"/api/people/{person}/suggestions",
            json={"accept": ["x"]},
            headers={"Authorization": f"Bearer {key}"},
        )
        assert answer.status_code == 401


async def test_the_person_takes_over_and_the_evidence_names_the_agent(world: Any) -> None:  # noqa: F811
    async with world() as here, here.agent() as agent:
        words = "Es waren eher 60 am Tag."
        await agent("suggest_correction", change="reword", entries=["f2"], words=words,
                    values={"text": "Rund 60 Reklamationen am Tag bearbeitet"})  # fmt: skip
        await agent("suggest_correction", change="add", kind="language", words="Ich spreche Dänisch auf A2.",
                    values={"name": "Dänisch", "level": "A2"})  # fmt: skip
        await agent(
            "suggest_correction", change="remove", entries=["f6"], words="Das war nicht ich."
        )
        path = f"/people/{here.person}"
        seen = (await here.ok("GET", path))["suggestions"]
        ids = [s["id"] for s in seen]
        # One arrives after the person has looked. It is not part of what they agree to.
        await agent("suggest_correction", change="remove", entries=["f3"], words="Weg damit.")

        done = await here.ok(
            "POST", f"{path}/suggestions", json={"accept": ids[:2], "decline": ids[2:]}
        )
        assert done["complete"]
        assert [s["before"][0]["text"] for s in done["suggestions"]] == [
            "Drei Auszubildende angeleitet"
        ]
        text = json.dumps(done["profile"], ensure_ascii=False)
        assert (
            "Rund 60 Reklamationen" in text and "Dänisch" in text and "Kasse und Beratung" in text
        )
        fact = done["profile"]["stations"][0]["facts"][0]
        source = {s.id: s for s in here.applire.store.sources(here.person)}[
            fact["evidence"][-1]["source"]
        ]
        assert (source.via, source.text, source.kind) == ("kAIle", words, "note")
        assert len(fact["evidence"]) == 2, "what the file says stays"
        assert (
            done["profile"]["languages"][-1]["evidence"][0]["quote"]
            == "Ich spreche Dänisch auf A2."
        )

        again = await here.ok("POST", f"{path}/suggestions", json={"accept": ids[:1]})
        assert not again["complete"]
        assert "turned this down" in await agent.refused(
            "suggest_correction", change="remove", entries=["f6"], words="Wirklich nicht."
        )


async def test_words_of_the_agent_are_never_taken_over_in_bulk(world: Any) -> None:  # noqa: F811
    async with world() as here, here.agent() as agent:
        text = "Rund 40 Reklamationen am Tag erfolgreich bearbeitet"
        told = await agent("suggest_correction", change="reword", entries=["f2"], words="Ja.",
                           values={"text": text})  # fmt: skip
        assert told["suggested"]["your_words"] == ["erfolgreich"] and "are yours" in told["next"]
        plain = await agent(
            "suggest_correction", change="remove", entries=["f3"], words="Weg damit."
        )
        assert "your_words" not in plain["suggested"] and "are yours" not in plain["next"]
        path = f"/people/{here.person}"
        ids = [s["id"] for s in (await here.ok("GET", path))["suggestions"]]

        bulk = await here.ok("POST", f"{path}/suggestions", json={"accept": ids})
        assert not bulk["complete"]
        assert [s["own"] for s in bulk["suggestions"]] == [["erfolgreich"]], "it still waits"
        assert "erfolgreich" not in json.dumps(bulk["profile"])
        twice = await here.ok("POST", f"{path}/suggestions", json={"accept": [ids[0], ids[0]]})
        assert twice["suggestions"]
        done = await here.ok("POST", f"{path}/suggestions", json={"accept": [ids[0]]})
        assert done["complete"] and text in json.dumps(done["profile"])


async def test_an_agent_hears_why_and_stays_with_its_own_person(world: Any) -> None:  # noqa: F811
    async with world() as here, here.agent() as agent:
        why = await agent.refused(
            "suggest_correction", change="reword", entries=["f3"], words="Ja, genau.",
            values={"text": "30 Auszubildende fachlich geführt"},
        )  # fmt: skip
        assert "30" in why and "ask them" in why
        assert "at least 2" in await agent.refused(
            "suggest_correction", change="remove", entries=["f3"], words=""
        )
        _, other = await here.new_person()
        await agent(
            "suggest_correction", change="remove", entries=["f3"], words="Das war nicht ich."
        )
        async with here.agent(other) as theirs:
            assert "suggestions_waiting" not in json.dumps(
                {k: v for k, v in (await theirs("read_profile")).items() if v}
            )
        profile = await agent("read_profile")
        assert "0151" not in json.dumps(profile) and "Hauptstr" not in json.dumps(profile)
        assert profile["stations"][0]["facts"][0]["rests_on"][0]["in"] == "cv.txt"


# --- By hand -----------------------------------------------------------------------------------------


def test_the_person_edits_adds_and_joins_by_hand(client: Client) -> None:
    person = client.with_profile()
    path = f"/people/{person}"

    def add(kind: str, **values: str) -> dict[str, Any]:
        return client.ok("POST", f"{path}/entries", json={"kind": kind, "values": values})[
            "profile"
        ]

    add("skill", name="Excel")
    add("language", name="Englisch", level="B2")
    add("certificate", name="Ersthelferin", issuer="", date="03/2021")
    known = add("certificate", name="Ersthelferin", issuer="Rotes Kreuz")
    first, second = known["certificates"]
    assert first["date"] == "2021-03"
    assert (
        client.post(f"/api{path}/entries", json={"kind": "skill", "values": {}}).status_code == 409
    )
    wrong = {"kind": "skill", "values": {"name": "X", "evidence": "y"}}
    assert client.post(f"/api{path}/entries", json=wrong).status_code == 422

    joined = client.ok("POST", f"{path}/merge", json={"gone": first["id"], "kept": second["id"]})
    (one,) = joined["profile"]["certificates"]
    assert (one["issuer"], one["date"]) == ("Rotes Kreuz", "2021-03")
    facts = joined["profile"]["stations"][0]["facts"]
    joined = client.ok(
        "POST", f"{path}/merge", json={"gone": facts[1]["id"], "kept": facts[0]["id"]}
    )
    text = joined["profile"]["stations"][0]["facts"][0]["text"]
    assert "40" in text and "Drei Auszubildende" in text
    bad = {"gone": second["id"], "kept": facts[0]["id"]}
    assert client.post(f"/api{path}/merge", json=bad).status_code == 404
