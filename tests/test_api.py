# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The whole road, from a pile of files to a download, as the browser walks it."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import docx
import pypdfium2 as pdfium
import pytest
from pypdf import PdfReader, PdfWriter

from applire import service
from applire.api import create_app
from applire.config import Config
from applire.llm import LLMError
from applire.render.pdf import label
from applire.store import Store
from applire.web import Unreachable

from .conftest import AD_TEXT, CV_TEXT, JOB, MATCH, Client, Script


def pdf_text(data: bytes) -> str:
    return "\n".join(page.get_textpage().get_text_bounded() for page in pdfium.PdfDocument(data))


def test_files_become_a_record_with_evidence(client: Client) -> None:
    person = client.ok("GET", f"/people/{client.with_profile()}")
    assert person["name"] == "Lena Brandt"
    current = person["profile"]["stations"][0]
    assert current["organisation"] == "Rheinstrom AG"
    texts = [f["text"] for f in current["facts"]]
    assert "Drei Auszubildende angeleitet" in texts
    assert not any("30 %" in t for t in texts), "a quote that is in no file must not become a fact"


def test_from_ad_to_download(client: Client, llm: Script) -> None:
    person, app = client.with_application()
    view = client.ok("GET", f"/applications/{app}")
    assert view["job"]["company"] == "Lichtblau Energie eG"
    first, second, *personal = view["match"]["questions"]
    assert [q["kind"] for q in personal] == ["motivation"]

    client.ok("POST", f"/applications/{app}/answer", json={"question": first["id"], "way": "no"})
    said = {
        "question": second["id"],
        "text": "Ja, ich habe die Teamleiterin im Urlaub vertreten.",
        "way": "say",
    }
    client.finish(client.ok("POST", f"/applications/{app}/answer", json=said)["task"])
    client.ok(
        "POST",
        f"/applications/{app}/answer",
        json={"question": personal[0]["id"], "text": "Die Genossenschaft", "way": "say"},
    )
    view = client.ok("GET", f"/applications/{app}")
    assert [v["status"] for v in view["match"]["verdicts"]] == ["yes", "yes", "no"]
    assert view["motivation"] == "Die Genossenschaft"
    record = client.ok("GET", f"/people/{person}")["profile"]
    assert record["limits"], "what was ruled out is remembered for the next application"

    done = client.finish(client.ok("POST", f"/applications/{app}/write")["task"])
    assert done["state"] == "done", done
    text = pdf_text(client.get(f"/api/applications/{app}/download/cv.pdf").content)
    assert "Lena Brandt" in text and "Rund 40 Reklamationen" in text and "SAP" not in text
    info = PdfReader(io.BytesIO(client.get(f"/api/applications/{app}/download/cv.pdf").content))
    assert b"pdfuaid:part" in info.trailer["/Root"]["/Metadata"].get_data()
    bundle = client.get(f"/api/applications/{app}/download/bundle.pdf")
    assert "Hallo Lars Overbeck" in pdf_text(bundle.content)
    assert "filename" in bundle.headers["content-disposition"]
    word = client.get(f"/api/applications/{app}/download/letter.docx").content
    assert (
        "Hallo Lars Overbeck"
        in zipfile.ZipFile(io.BytesIO(word)).read("word/document.xml").decode()
    )
    assert client.get(f"/api/applications/{app}/download/letter.txt").text.startswith("Hallo Lars")
    report = client.ok("GET", f"/applications/{app}/report")
    assert report["readable"] and report["own"] == 0
    assert {t["word"]: t["state"] for t in report["terms"]}["SAP IS-U"] == "lacking"
    assert not report["other_language"]


@pytest.mark.parametrize(
    ("language", "line"),
    [("de", "Anlagen: Lebenslauf, Zeugnisse"), ("en", "Enclosures: CV, certificates")],
)
def test_a_letter_lists_enclosures_only_with_certificates(
    client: Client, language: str, line: str
) -> None:
    person, app = client.with_documents()

    def endings() -> list[str]:
        base = f"/api/applications/{app}/download/letter"
        word = docx.Document(io.BytesIO(client.get(f"{base}.docx").content))
        texts = (
            pdf_text(client.get(f"{base}.pdf").content),
            "\n".join(p.text for p in word.paragraphs),
        )
        return [t.strip().splitlines()[-1].strip() for t in texts]

    # The language of the letter is its own. Writing it again is what changes it.
    client.ok("PATCH", f"/applications/{app}", json={"language": language})
    client.finish(client.ok("POST", f"/applications/{app}/write")["task"])
    assert endings() == ["Lena Brandt"] * 2
    certificate = PdfWriter()
    certificate.add_blank_page(595, 842)
    content = io.BytesIO()
    certificate.write(content)
    files = {"file": ("Zeugnis.pdf", content.getvalue())}
    added = client.ok("POST", f"/people/{person}/attachments", files=files)["id"]
    client.ok("PATCH", f"/applications/{app}", json={"attachments": [added]})
    assert endings() == [line] * 2


def test_the_address_of_the_ad_can_be_added_later(client: Client) -> None:
    _, app = client.with_application()
    path = f"/applications/{app}"
    assert client.ok("GET", path)["url"] == ""
    for typed, kept in [
        (" https://jobs.example.org/a?id=7 ", "https://jobs.example.org/a?id=7"),
        ("www.example.org/a", "https://www.example.org/a"),
        ("", ""),
        ("http://example.org:8080/a", "http://example.org:8080/a"),
    ]:
        assert client.ok("PATCH", path, json={"url": typed})["url"] == kept
    for typed in (
        "javascript:alert(1)", "javascript://example.org/%0aalert(1)", "data:text/html,x", "file:///etc",
        "ftp://example.org", "example", "zwei Wörter.de", "https://[", "https://example.org:x",
    ):  # fmt: skip
        answer = client.patch(f"/api{path}", json={"url": typed, "note": "x"})
        assert (answer.status_code, answer.json()["error"]) == (409, "bad_url"), typed
    view = client.ok("GET", path)
    assert (view["url"], view["note"]) == ("http://example.org:8080/a", "")


def test_the_address_of_the_employer_can_be_written_by_hand(client: Client) -> None:
    _, app = client.with_documents()
    base = f"/applications/{app}/letter"

    def shown() -> dict[str, Any]:
        paper = client.ok("GET", f"{base}/paper")
        assert "recipient" in {b["id"] for b in paper["boxes"]}
        return paper["lines"]["recipient"]

    assert (shown()["text"], shown()["by"]) == ("Lichtblau Energie eG\nHerr Lars Overbeck", "ai")
    typed = "Lichtblau Energie eG \n\n Hafenweg 3\n48155 Münster"
    client.ok("POST", f"{base}/preview", json={"line": "recipient", "text": typed})
    assert shown()["by"] == "ai", "a preview changes nothing"
    client.ok("PATCH", f"{base}/line", json={"line": "recipient", "text": typed})
    assert (shown()["text"], shown()["by"]) == (
        "Lichtblau Energie eG\nHafenweg 3\n48155 Münster",
        "user",
    )
    pdf = client.get(f"/api/applications/{app}/download/letter.pdf").content
    assert "Hafenweg 3" in pdfium.PdfDocument(pdf)[0].get_textpage().get_text_bounded()
    client.ok("PATCH", f"{base}/line", json={"line": "recipient", "text": ""})
    assert shown()["text"] == "Lichtblau Energie eG\nHerr Lars Overbeck"


def test_lines_can_be_changed_moved_dropped_and_brought_back(client: Client) -> None:
    _, app = client.with_documents()
    base = f"/applications/{app}/cv"
    lines = client.ok("GET", f"{base}/paper")["lines"]
    line = next(i for i, x in lines.items() if x["text"].startswith("Rund 40"))
    assert (
        lines[line]["facts"][0]["quotes"][0]["quote"] == "Reklamationen bearbeitet, rund 40 am Tag"
    )

    tried = client.ok("POST", f"{base}/preview", json={"line": line, "text": "Nur ein Versuch"})
    assert client.get(f"/api/paper/{tried['key']}/1.svg").text.startswith("<svg")
    assert client.ok("GET", f"{base}/paper")["lines"][line]["text"].startswith("Rund 40")

    client.ok("PATCH", f"{base}/line", json={"line": line, "text": "Von mir"})
    after = client.ok("GET", f"{base}/paper")["lines"][line]
    assert (after["text"], after["by"]) == ("Von mir", "user")
    assert client.ok("GET", f"/applications/{app}/report")["own"] == 1
    client.ok("POST", f"{base}/move", json={"line": line, "by": 1})
    client.ok("PATCH", f"{base}/line", json={"line": line, "text": ""})
    assert line not in client.ok("GET", f"{base}/paper")["lines"]
    for _ in range(3):
        client.ok("POST", f"{base}/undo")
    assert client.ok("GET", f"{base}/paper")["lines"] == lines
    assert client.post(f"/api{base}/undo").status_code == 409


def test_unused_facts_can_be_added(client: Client) -> None:
    _, app = client.with_documents()
    unused = client.ok("GET", f"/applications/{app}/cv/paper")["unused"]
    station = next(s for s in unused if s["facts"])
    client.ok(
        "POST",
        f"/applications/{app}/cv/add",
        json={"station": station["station"], "fact": station["facts"][0]["id"]},
    )
    texts = [x["text"] for x in client.ok("GET", f"/applications/{app}/cv/paper")["lines"].values()]
    assert station["facts"][0]["text"] in texts


def test_a_wish_changes_the_document(client: Client, llm: Script) -> None:
    _, app = client.with_documents()
    line = next(
        i
        for i, x in client.ok("GET", f"/applications/{app}/letter/paper")["lines"].items()
        if "Team führen" in x["text"]
    )
    llm.replies["revise"] = {
        "edits": [{"id": line, "text": "Bei Lichtblau will ich ein Team führen.", "facts": ["motivation"]}],
        "additions": [], "learned": [], "skills_place": "as_it_is", "most_pages": 0, "reply": "Entschlossener formuliert.",
    }  # fmt: skip
    view = client.finish(
        client.ok(
            "POST", f"/applications/{app}/letter/revise", json={"request": "Direkter", "line": ""}
        )["task"]
    )
    assert view["live"]["reply"] == "Entschlossener formuliert."
    assert client.ok("GET", f"/applications/{app}/letter/paper")["lines"][line]["text"].startswith(
        "Bei Lichtblau will"
    )


@pytest.mark.parametrize("template", ["klar", "kante", "seite", "satz"])
def test_every_template_sets_both_documents(client: Client, template: str) -> None:
    _, app = client.with_documents()
    client.ok(
        "PATCH", f"/applications/{app}", json={"style": {"template": template, "accent": "#ffee00"}}
    )
    for doc in ("cv", "letter"):
        paper = client.ok("GET", f"/applications/{app}/{doc}/paper")
        assert paper["pages"] == 1
        assert {b["id"] for b in paper["boxes"]} >= set(paper["lines"])
        assert all(
            b["x"] >= 0 and b["x"] + b["w"] <= 1.001 and b["y"] + b["h"] <= 1
            for b in paper["boxes"]
        )
    assert client.ok("GET", f"/applications/{app}/report")["readable"]


def test_what_was_sent_stays_as_it_was(client: Client) -> None:
    person, app = client.with_documents()
    sent = client.ok("PATCH", f"/applications/{app}", json={"status": "sent"})
    file = client.get(f"/api/files/{sent['sent_files'][0]['id']}").content
    line = next(iter(client.ok("GET", f"/applications/{app}/cv/paper")["lines"]))
    client.ok(
        "PATCH", f"/applications/{app}/cv/line", json={"line": line, "text": "Später geändert"}
    )
    again = client.get(f"/api/files/{sent['sent_files'][0]['id']}").content
    assert file == again and "Später" not in pdf_text(again)
    assert client.ok("GET", f"/people/{person}/applications")[0]["status"] == "sent"


def test_a_failing_provider_is_explained_and_can_be_tried_again(
    client: Client, llm: Script
) -> None:
    person = client.with_profile()
    llm.replies["job"] = LLMError("credit")
    app = client.ok("POST", f"/people/{person}/applications", data={"text": AD_TEXT})
    assert client.finish(app["task"])["error"] == "credit"
    assert client.ok("GET", f"/applications/{app['id']}")["task"] == ""
    llm.replies["job"] = Script().replies["job"]
    again = client.ok("POST", f"/applications/{app['id']}/prepare", json={"text": ""})
    assert client.finish(again["task"])["state"] == "done"


def test_a_failed_letter_leaves_the_cv(client: Client, llm: Script) -> None:
    _, app = client.with_application()
    llm.replies["letter"] = LLMError("busy")
    assert client.finish(client.ok("POST", f"/applications/{app}/write")["task"])["error"] == "busy"
    assert client.ok("GET", f"/applications/{app}")["has"] == {"cv": True, "letter": False}


def test_profile_can_be_edited_and_deleted(client: Client) -> None:
    person, app = client.with_application()
    base = f"/people/{person}"
    station = client.ok("GET", base)["profile"]["stations"][0]
    client.ok(
        "PATCH",
        f"{base}/record",
        json={
            "id": station["id"],
            "values": {"title": "Beraterin", "start": "04/2019", "aliases": ["Advisor"]},
        },
    )
    client.ok(
        "POST", f"{base}/facts", json={"station": station["id"], "text": "Dienstpläne geschrieben"}
    )
    client.ok("DELETE", f"{base}/record/{station['facts'][0]['id']}")
    client.ok("PATCH", f"{base}/contact", json={"name": "Lena Brandt-Kaya"})
    changed = client.ok("GET", base)
    top = changed["profile"]["stations"][0]
    assert top["aliases"] == ["Advisor"]
    assert (top["title"], top["start"], changed["name"]) == (
        "Beraterin",
        "2019-04",
        "Lena Brandt-Kaya",
    )
    assert [f["text"] for f in top["facts"]][-1] == "Dienstpläne geschrieben"
    assert (
        client.request(
            "PATCH", f"/api{base}/record", json={"id": station["id"], "values": {"id": "x"}}
        ).status_code
        == 422
    )
    exported = client.ok("GET", f"{base}/export")
    assert exported["person"]["name"] == "Lena Brandt-Kaya" and exported["applications"]
    client.ok("DELETE", base)
    assert client.get(f"/api/applications/{app}").status_code == 404
    assert client.get(f"/api{base}").status_code == 404


def test_a_restart_leaves_nothing_hanging(client: Client, config: Config) -> None:
    person, app = client.with_application()
    store = Store(config.data_dir / "applire.db")
    stuck = store.application(app)
    owner = store.person(person)
    assert stuck and owner
    stuck.task, stuck.match.questions[0].state, owner.task = "gone", "working", "gone"
    store.save_application(stuck)
    store.save_person(owner)
    with Client(create_app(config)) as fresh:
        view = fresh.ok("GET", f"/applications/{app}")
        assert (view["task"], view["match"]["questions"][0]["state"]) == ("", "failed")
        assert fresh.ok("GET", "/state")["people"][0]["task"] == ""


def test_the_label_claims_only_what_is_so() -> None:
    page = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    writer.write(page)
    info = PdfReader(io.BytesIO(label(page.getvalue()))).trailer["/Root"]["/Metadata"].get_data()
    assert b"aiGenerated>true" in info
    assert b"pdfuaid" not in info


def test_from_a_link_only_the_ad_is_kept(
    client: Client, llm: Script, monkeypatch: pytest.MonkeyPatch
) -> None:
    ad = ["Teamleitung Kundenservice", "Erste Führungserfahrung", "Wir mögen Menschen. " * 20]
    page = "<p>".join(["Cookies akzeptieren", *ad, "Ähnliche Stellen: Koch"])

    async def fetch(url: str) -> tuple[str, str]:
        return page, url

    async def colours(_: str) -> list[str]:
        raise AssertionError("a recruiter's colours are not wanted")

    monkeypatch.setattr(service, "fetch", fetch)
    monkeypatch.setattr(service, "company_colours", colours)
    llm.replies["job"] = JOB | {
        "ad": [{"first": 2, "last": 4}], "client": "ein Stadtwerk", "website": "x.example",
    }  # fmt: skip
    url = f"/people/{client.with_profile()}/applications"
    app = client.ok("POST", url, data={"text": "https://jobs.example/1"})
    view = client.finish(app["task"])
    assert view["state"] == "done", view
    app = client.ok("GET", f"/applications/{app['id']}")
    assert app["job_text"].startswith("Teamleitung") and "Führungserfahrung" in app["job_text"]
    assert app["job_text"] == view["live"]["ad"]
    assert "Cookies" not in app["job_text"] and "Koch" not in app["job_text"]
    assert app["job"]["client"] == "ein Stadtwerk"


def test_a_page_that_turns_us_away_is_no_dead_end(
    client: Client, llm: Script, monkeypatch: pytest.MonkeyPatch
) -> None:
    pages = {"https://open.example/1": "<p>" + "Teamleitung Kundenservice. " * 30}

    async def fetch(url: str) -> tuple[str, str]:
        if url not in pages:
            raise Unreachable("blocked")
        return pages[url], url

    monkeypatch.setattr(service, "fetch", fetch)
    path = f"/people/{client.with_profile()}/applications"
    app = client.ok("POST", path, data={"text": "https://www.closed.example/view?id=1"})
    assert client.finish(app["task"])["error"] == "blocked"
    [card] = client.ok("GET", path)
    assert (card["title"], card["task"], card["stuck"], card["problem"]) == (
        "",
        "",
        True,
        "blocked",
    )
    assert client.ok("GET", f"/applications/{app['id']}")["problem"] == "blocked"

    # The box takes a link as well, so a link in it is opened and not read as if it were the ad.
    again = {"text": " https://open.example/1 "}
    view = client.finish(
        client.ok("POST", f"/applications/{app['id']}/prepare", json=again)["task"]
    )
    assert view["state"] == "done", view
    [card] = client.ok("GET", path)
    assert card["title"] and not card["stuck"] and not card["problem"]
    assert card["url"] == "https://open.example/1"


def test_what_was_taken_out_is_reported_on_paper_and_stays_out(client: Client) -> None:
    person, app = client.with_documents()
    assert client.ok("GET", f"/applications/{app}")["unbacked"] == []
    profile = client.ok("GET", f"/people/{person}")["profile"]
    job = profile["stations"][0]
    fact = next(f for f in job["facts"] if f["text"].startswith("Rund 40"))
    client.ok("DELETE", f"/people/{person}/record/{fact['id']}")
    client.ok("DELETE", f"/people/{person}/record/{profile['skills'][0]['id']}")
    unbacked = client.ok("GET", f"/applications/{app}")["unbacked"]
    assert any("40 Reklamationen" in x for x in unbacked), unbacked

    files = [("files", ("alt.txt", CV_TEXT.encode(), "text/plain"))]
    client.finish(client.ok("POST", f"/people/{person}/files", files=files)["task"])
    again = client.ok("GET", f"/people/{person}")["profile"]
    assert not any(f["text"] == fact["text"] for s in again["stations"] for f in s["facts"])
    assert not again["skills"], "the old file must not bring it back"

    line = next(
        i
        for i, x in client.ok("GET", f"/applications/{app}/cv/paper")["lines"].items()
        if "40 Reklamationen" in x["text"]
    )
    client.ok("PATCH", f"/applications/{app}/cv/line", json={"line": line, "text": ""})
    left = client.ok("GET", f"/applications/{app}")["unbacked"]
    assert len(left) < len(unbacked)


def test_a_removal_can_be_taken_back_until_something_else_changes(client: Client) -> None:
    person, _ = client.with_documents()
    path = f"/people/{person}"
    profile = client.ok("GET", path)["profile"]
    one, two = profile["stations"][:2]
    client.ok("DELETE", f"{path}/record/{one['id']}")
    assert client.ok("POST", f"{path}/restore")["profile"] == profile
    assert client.post(f"/api{path}/restore").status_code >= 400, "only once"
    client.ok("DELETE", f"{path}/record/{one['id']}")
    client.ok("PATCH", f"{path}/record", json={"id": two["id"], "values": {"title": "Neu"}})
    assert client.post(f"/api{path}/restore").status_code >= 400
    assert client.ok("GET", path)["profile"]["stations"][0]["title"] == "Neu"


def test_a_date_nobody_can_read_leaves_the_old_one(client: Client) -> None:
    person, _ = client.with_documents()
    path = f"/people/{person}"
    station = client.ok("GET", path)["profile"]["stations"][0]
    body = {"id": station["id"], "values": {"title": "Neu", "start": "irgendwann"}}
    answer = client.patch(f"/api{path}/record", json=body)
    assert answer.status_code >= 400 and "bad_date" in answer.text
    assert client.ok("GET", path)["profile"]["stations"][0] == station


def test_a_station_taken_out_leaves_the_page_without_an_alarm(client: Client) -> None:
    person, app = client.with_documents()
    stations = client.ok("GET", f"/people/{person}")["profile"]["stations"]
    client.ok("DELETE", f"/people/{person}/record/{stations[1]['id']}")
    text = pdf_text(client.get(f"/api/applications/{app}/download/cv.pdf").content)
    assert stations[1]["organisation"] not in text
    assert client.ok("GET", f"/applications/{app}/report")["readable"]


def test_the_cost_is_only_told_if_it_is_known(client: Client) -> None:
    store = client.app.state.applire.store  # type: ignore[attr-defined]
    store.log_usage("cv", "m", 1, 1, 0.5)
    assert store.usage()["cost"] == 0.5
    store.log_usage("cv", "m", 1, 1, None)
    assert store.usage()["cost"] is None


def test_what_a_practical_answer_says_about_the_person_is_remembered(
    client: Client, llm: Script
) -> None:
    ask = {
        "kind": "practical",
        "text": "Wie gut ist dein Deutsch?",
        "requirements": [],
        "starters": [],
    }
    why = "Du leitest heute ein Team. Was reizt dich an einer Stelle ohne?"
    llm.replies["match"] = MATCH | {"questions": [ask], "why": why}
    llm.replies["job"] = JOB | {"papers": "Ein Anschreiben ist nicht nötig."}
    person, app = client.with_application()
    view = client.ok("GET", f"/applications/{app}")
    first, motivation = view["match"]["questions"]
    assert motivation["text"] == why and view["job"]["papers"] == "Ein Anschreiben ist nicht nötig."

    with client.app.state.applire.editing_person(person) as someone:  # type: ignore[attr-defined]
        someone.profile.languages[0].level = ""
    llm.replies["answer"] = {
        "languages": [{"name": "Deutsch", "level": "C2"}],
        "heard": "Du sprichst C2.",
    }
    said = {"question": first["id"], "text": "C2, jeden Tag"}
    client.finish(client.ok("POST", f"/applications/{app}/answer", json=said)["task"])
    assert client.ok("GET", f"/people/{person}")["profile"]["languages"][0]["level"] == "C2"
    assert "C2" in client.ok("GET", f"/applications/{app}")["terms"], "the letter needs it, too"
