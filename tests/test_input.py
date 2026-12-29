# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files, web pages and models as they are in the wild."""

from __future__ import annotations

import io

import docx
import httpx2
import pytest
from PIL import Image
from pydantic import BaseModel

from applire import web
from applire.ingest import UnreadableFile, read
from applire.job import cut, locate, read_ad
from applire.llm.base import LLM, Call, LLMError, Usage, extract_json, strict_schema
from applire.llm.providers import suggest_model

from .conftest import JOB, Script


def test_word_with_table_and_header() -> None:
    document = docx.Document()
    document.sections[0].header.paragraphs[0].text = "Lena Brandt"
    table = document.add_table(1, 2)
    table.cell(0, 0).text, table.cell(0, 1).text = "03/2019", "Kundenberaterin"
    document.add_paragraph("Reklamationen")
    out = io.BytesIO()
    document.save(out)
    text = read("cv.docx", out.getvalue()).text
    assert all(x in text for x in ("Lena Brandt", "03/2019", "Kundenberaterin", "Reklamationen"))


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("alt.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600, "old_word"),
        ("leer.txt", b"  \n ", "empty"),
        ("film.mp4", b"\0\0\0\x18ftypmp42" + b"\0" * 100, "unreadable"),
        ("kaputt.pdf", b"%PDF-1.7 broken", "unreadable"),
    ],
)
def test_files_that_cannot_be_read_say_why(name: str, content: bytes, code: str) -> None:
    with pytest.raises(UnreadableFile) as error:
        read(name, content)
    assert error.value.code == code


def test_encodings_and_photos() -> None:
    assert read("a.txt", "Größe".encode("cp1252")).text == "Größe"
    out = io.BytesIO()
    Image.new("RGB", (900, 1200), "white").save(out, "JPEG")
    assert read("scan.jpg", out.getvalue()).scans


ABOUT = "Wir sind eine Genossenschaft und mögen Menschen. " * 9
PAGE = f"""<html><head><meta name="theme-color" content="#0a7d4f">
<script type="application/ld+json">{{"@type":"JobPosting","title":"Teamleitung","hiringOrganization":{{"name":"Lichtblau"}},
"description":"<p>Du führst ein Team.</p><p>{ABOUT}</p><ul><li>Beschwerden</li></ul>"}}</script></head>
<body><nav>Menü</nav><main><h1>Teamleitung</h1><p>Text</p></main></body></html>"""


def test_job_page_with_structured_data() -> None:
    text = web.ad_from_html(PAGE)
    assert "Du führst ein Team." in text and "Beschwerden" in text and "Lichtblau" in text
    assert "Menü" not in text


NOISE = [
    "Diese Seite nutzt Cookies", "Akzeptieren", "", "Einloggen", "Passwort vergessen?", "",
]  # fmt: skip
AD = [
    "Head of Data", "Nordwind Personal", "", "Our client, a fintech company, is looking for you.",
    "You lead a team of data engineers across Europe and own the budget. " + "It is a new team. " * 9, "",
    "Experience with Snowflake is essential. " + "We care about people. " * 8,
]  # fmt: skip
OTHERS = ["", "Similar jobs", "SAP Consultant", "Kubernetes Engineer"]


def board(**changes: object) -> dict[str, object]:
    asked = {"label": "Snowflake", "text": "Snowflake", "must": True, "keywords": ["Snowflake"]}
    first = len(NOISE) + 1
    return JOB | {
        "ad": [{"first": first, "last": first + len(AD) - 1}],
        "company": "Nordwind Personal",
        "client": "a fintech company",
        "language": "en",
        "requirements": [asked | {"quote": f"{first + 6}| Experience with Snowflake is essential"}],
    } | changes  # fmt: skip


async def test_the_ad_is_cut_out_of_the_page_word_for_word() -> None:
    llm = Script()
    llm.replies["job"] = board()
    job, ad = await read_ad(llm, "\n".join(NOISE + AD + OTHERS), "de")
    assert ad == "\n".join(AD).strip()
    assert job.requirements[0].quote == "Experience with Snowflake is essential"
    assert "7| Head of Data" in llm.calls[0].user
    twice = [*NOISE[:5], "Head of Data", "", *AD]
    assert cut("\n".join(twice), [{"first": 6, "last": 99}]) == ad.replace("Data\n", "Data\n\n", 1)


@pytest.mark.parametrize(
    "ad", [[], [{"first": 900, "last": 950}], [{"first": 1, "last": 2}], [{"first": 7, "last": 11}]]
)
async def test_a_wrong_cut_leaves_the_page_as_it_was(ad: list[dict[str, int]]) -> None:
    llm = Script()
    llm.replies["job"] = board(ad=ad)
    page = "\n".join(NOISE + AD + OTHERS)
    assert (await read_ad(llm, page, "de"))[1] == page


def test_menus_and_footers_go_before_anyone_reads_the_page() -> None:
    ad = f"<h1>Teamleitung</h1><p>{ABOUT}</p>"
    text = web.ad_from_html(f"<body><nav>Menü</nav>{ad}<footer>Impressum</footer></body>")
    assert "Teamleitung" in text and "Menü" not in text and "Impressum" not in text
    assert "Teamleitung" in web.ad_from_html(f"<body><nav>{ad}</nav></body>")


def test_company_colours() -> None:
    assert "#0a7d4f" in web.colours_in(PAGE)
    assert not web.is_colourful("#ffffff") and not web.is_colourful("#333333")


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/x",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://10.0.0.8/",
        "http://169.254.169.254/latest",
        "file:///etc/passwd",
        "http://example.org:8080/",
    ],
)
async def test_the_home_network_is_out_of_reach(url: str) -> None:
    with pytest.raises(web.Unreachable):
        await web.fetch(url)


async def test_a_redirect_into_the_home_network_is_refused() -> None:
    def answer(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(302, headers={"location": "http://127.0.0.1/admin"})

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer)) as client:
        with pytest.raises(web.Unreachable):
            await web.fetch("https://93.184.215.14/", client)


@pytest.mark.parametrize(
    ("status", "code"), [(403, "blocked"), (429, "blocked"), (503, "blocked"), (404, "gone")]
)
async def test_turned_away_is_not_the_same_as_gone(status: int, code: str) -> None:
    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda _: httpx2.Response(status))
    ) as client:
        with pytest.raises(web.Unreachable, match=code):
            await web.fetch("https://93.184.215.14/", client)


def test_a_quote_is_found_in_the_ad_even_if_it_is_not_exact() -> None:
    ad = "Du bringst mit:\n– Erste Führungs-\nerfahrung, gern als Stellvertretung"
    assert locate("Erste Führungserfahrung", ad) in ("", "Erste Führungs-\nerfahrung")
    assert locate("gern als  stellvertretung", ad) == "gern als Stellvertretung"
    assert locate("etwas ganz anderes", ad) == ""


# --- models ---------------------------------------------------------------------------------------


class Reply(BaseModel):
    text: str = ""
    count: int


class Canned(LLM):
    model = "canned"

    def __init__(self, *replies: str) -> None:
        super().__init__()
        self.replies, self.hints = list(replies), []

    async def _stream(self, call, schema, on_text, hint):  # type: ignore[no-untyped-def]
        self.hints.append(hint)
        return self.replies.pop(0), Usage()


CALL = Call("t", "", "", Reply)


async def test_a_wrong_shape_is_explained_and_asked_again() -> None:
    llm = Canned('{"text": "x"}', 'Gern:\n```json\n{"text": "x", "count": 2}\n```')
    assert (await llm.ask(CALL, Reply)).count == 2
    assert "count" in llm.hints[1]
    with pytest.raises(LLMError, match="invalid"):
        await Canned("nein", "nein").ask(CALL, Reply)


async def test_a_reply_that_is_cut_off_gets_more_room() -> None:
    class Wordy(Canned):
        async def _stream(self, call, schema, on_text, hint):  # type: ignore[no-untyped-def]
            self.hints.append(call.max_tokens)
            if len(self.hints) == 1:
                raise LLMError("length")
            return '{"text": "", "count": 1}', Usage()

    llm = Wordy()
    assert (await llm.ask(CALL, Reply)).count == 1
    assert llm.hints[1] == 2 * llm.hints[0]


def test_json_is_found_in_chatter() -> None:
    assert extract_json('Klar! {"a": 1} Viel Erfolg') == '{"a": 1}'


def test_the_schema_is_strict() -> None:
    schema = strict_schema(Reply)
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["text", "count"]
    assert "default" not in schema["properties"]["text"]


@pytest.mark.parametrize(
    ("provider", "offered", "suggested"),
    [
        (
            "anthropic",
            ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-sonnet-5-6"],
            "claude-sonnet-5-6",
        ),
        (
            "anthropic",
            ["claude-opus-5-6", "claude-sonnet-5-20260901", "claude-sonnet-5-5"],
            "claude-sonnet-5-5",
        ),
        (
            "openrouter",
            ["anthropic/claude-sonnet-5.6", "anthropic/claude-sonnet-5.6:thinking"],
            "anthropic/claude-sonnet-5.6",
        ),
        (
            "mistral",
            ["mistral-large-latest", "mistral-5-0-flash", "mistral-5-0-nano", "mistral-medium-3"],
            "mistral-5-0-flash",
        ),
        (
            "mistral",
            ["mistral-large-2512", "mistral-large-latest", "mistral-small-latest"],
            "mistral-large-latest",
        ),
        (
            "requesty",
            ["mistral/mistral-large-2512", "mistral/mistral-large-4-0"],
            "mistral/mistral-large-4-0",
        ),
        # A gateway names the cloud and the region. Whoever picks an EU provider means the EU.
        (
            "requesty",
            [
                "anthropic/claude-sonnet-5-6",
                "azure/decision-1@francecentral",
                "bedrock/claude-sonnet-4-5-v2@eu-central-1",
                "bedrock/claude-sonnet-5-5@eu-central-1",
                "bedrock/claude-sonnet-5-6@us-east-1",
                "bedrock/claude-sonnet-5-6@eu-west-2",
            ],
            "bedrock/claude-sonnet-5-5@eu-central-1",
        ),
        (
            "requesty",
            ["bedrock/claude-sonnet-5-5@eu-central-1", "claude-sonnet-5-5@eu"],
            "claude-sonnet-5-5@eu",
        ),
        ("requesty", ["anthropic/claude-sonnet-5-6", "azure/mistral-large-4-0@eastus"], ""),
        # Nothing we know: say nothing, instead of praising the first of the alphabet.
        ("requesty", ["azure/decision-1@francecentral"], ""),
        ("ollama", ["llama9:8b"], "llama9:8b"),
        ("anthropic", [], ""),
    ],
)
def test_suggestions_come_from_what_the_provider_offers(
    provider: str, offered: list[str], suggested: str
) -> None:
    assert suggest_model(provider, offered) == suggested
