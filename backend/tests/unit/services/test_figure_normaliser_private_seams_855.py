# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 seam tests: one test per CALL SITE of the four formerly private figure
comparisons that now read the Oracle's ONE normaliser
(``oracle.matchers.figures``: ``normalise_figure_text`` / ``canonical_number`` /
``NUMBER_TOKEN_PATTERN``). Each drives the REAL service function that calls the
comparison and asserts on the artefact it produces; the input is a notation
variant ("40 000" / "40.000" / "12,50" / "12,5" / "1,8" / "1.8") whose outcome
differs between the pre-#855 private regexes and the shared normaliser.

Synthetic data only; the model call and the re-audit are doubled."""
from __future__ import annotations

from unittest.mock import patch

import pytest

import applire.services.delivery_actions as da
import applire.services.review_actions as ra
from applire.schemas.cv import TailoredCVData
from applire.schemas.outcome_critic import CriticAdvisory
from applire.services.ats_audit import redundant_bullet_pairs
from applire.services.letter_figure_guard import (
    guard_letter_figures,
    introduced_unsourced_figures,
    letter_figure_findings,
)
from applire.services.outcome_critic import group_cross_document
from tests.unit.test_adr099_review_resolvers import _lang_report, _letter_pages
from tests.unit.test_review_endpoints import FakeReaudit, db, seed_letter  # noqa: F401

NBSP = "\u00a0"  # no-break space
NNBSP = "\u202f"  # narrow no-break space (SI / Swiss thousands separator)


# ── 1. delivery_actions._numbers ─────────────────────────────────────────────

_EN = "I led the warehouse team through the system migration and sorted 40,000 parcels at 12,50 euros each."
_DE_OK = "Ich führte das Lagerteam durch die Systemumstellung und sortierte 40\u202f000 Pakete zu 12,5 Euro je Stück."
_DE_NEW = "Ich führte das Lagerteam durch die Systemumstellung und sortierte 50\u202f000 Pakete zu 12,5 Euro je Stück."
_LEAD = "Sehr gerne bewerbe ich mich bei Ihnen auf die ausgeschriebene Stelle als Teamleiter."


async def _translate(db, new_text: str):
    cl_id = await seed_letter(db, paragraphs=[_LEAD, _EN], ats_report=_lang_report("cover_letter", True))

    async def fake_edit(provider, record, kind, mode, sentence, *, language, **kw):
        return new_text

    with patch.object(da, "_edit", new=fake_edit), \
            patch.object(ra, "reaudit", new=FakeReaudit([(_lang_report("cover_letter", False), None)])):
        return cl_id, await da.translate_spans("cover_letter", cl_id, db, object())


@pytest.mark.asyncio
async def test_seam_delivery_actions_translate_spans_same_numbers_read_by_value(db):
    """site ~313 (`_same_numbers(full[start:end], new)`): the English "40,000"/"12,50"
    come back as "40 000"/"12,5" — the same two figures, so the translation is KEPT."""
    cl_id, result = await _translate(db, _DE_OK)
    record = await ra.load_document("cover_letter", cl_id, db)
    assert _DE_OK in record.section_overrides["body"]
    assert result.still_listed is False


@pytest.mark.asyncio
async def test_seam_delivery_actions_translate_spans_a_changed_figure_is_still_refused(db):
    """control for site ~313: 50 000 for 40 000 is another number — nothing is written."""
    from applire.services.delivery_actions import RewriteFailed

    with pytest.raises(RewriteFailed):
        await _translate(db, _DE_NEW)


def _condense_patch(after_paragraphs):
    async def condense(provider, prompt, **kw):
        return {"body": {"paragraphs": after_paragraphs}}

    return patch("applire.services.cover_letter._condense_call", new=condense)


@pytest.mark.asyncio
async def test_seam_delivery_actions_shorten_letter_no_new_numbers_read_by_value(db):
    """site ~368 (`_no_new_numbers(before, after)`): the condense rewrites "40.000" as
    "40'000" and "12,50" as "12,5" — no new number, so the shortening is applied."""
    before = ["Ich sortierte 40.000 Pakete zu 12,50 Euro je Stück und führte das Lager.", "Zweiter, sehr langer Absatz."]
    after = ["Ich sortierte 40'000 Pakete zu 12,5 Euro und führte das Lager."]
    cl_id = await seed_letter(db, paragraphs=before, ats_report=_letter_pages(True))
    with _condense_patch(after), \
            patch.object(ra, "reaudit", new=FakeReaudit([(_letter_pages(False), None)])):
        await da.shorten_letter("cover_letter", cl_id, db, object())
    record = await ra.load_document("cover_letter", cl_id, db)
    assert record.section_overrides["body"] == after[0]


@pytest.mark.asyncio
async def test_seam_delivery_actions_shorten_letter_a_new_number_is_still_refused(db):
    """control for site ~368: a figure the letter never had refuses the shortening."""
    from applire.services.delivery_actions import RewriteFailed

    before = ["Ich sortierte 40.000 Pakete zu 12,50 Euro je Stück und führte das Lager.", "Zweiter, sehr langer Absatz."]
    after = ["Ich sortierte 40'000 Pakete zu 99 Euro und führte das Lager."]
    cl_id = await seed_letter(db, paragraphs=before, ats_report=_letter_pages(True))
    with _condense_patch(after), \
            patch.object(ra, "reaudit", new=FakeReaudit([(_letter_pages(False), None)])), \
            pytest.raises(RewriteFailed):
        await da.shorten_letter("cover_letter", cl_id, db, object())


async def _edit_with(model_answer: str, sentence: str, mode: str = "translate"):
    async def acomplete(provider, name, prompt, **kw):
        return model_answer

    with patch("applire.prompts.preamble.acomplete", new=acomplete):
        return await da._edit(object(), None, "cover_letter", mode, sentence, language="de")


@pytest.mark.asyncio
@pytest.mark.parametrize("sentence,answer", [
    ("Der Server antwortet in 1,8 s bei 1.200 Anfragen.", "Der Server antwortet in 1.8 s bei 1200 Anfragen."),
    ("Der Preis liegt bei 12,50 Euro für 40.000 Stück.", f"Der Preis liegt bei 12,5 Euro für 40{NNBSP}000 Stück."),
])
async def test_seam_delivery_actions_edit_accepts_a_renotated_figure(sentence, answer):
    """site ~540 (`_edit`: `_no_new_numbers(source, out)`): a notation-only rewrite is returned."""
    assert await _edit_with(answer, sentence) == answer


@pytest.mark.asyncio
async def test_seam_delivery_actions_edit_still_refuses_a_new_number():
    """control for site ~540."""
    out = await _edit_with(f"Der Preis liegt bei 12,5 Euro für 50{NNBSP}000 Stück.", "Der Preis liegt bei 12,50 Euro für 40.000 Stück.")
    assert out is None


# ── 2. letter_figure_guard (_digit_figures / _canon / _LOOSE_DIGITS_RE) ──────

_PROFILE = {
    "personal_info": {"name": "Anna Bauer"},
    "professional_summary": {"en": "Operations leader across DACH."},
    "work_experience": [
        {"id": "w-datacore", "company": "DataCore Systems", "role": "Platform Lead",
         "achievements": ["Sorted 40,000 parcels per day in the hub.", "Cut scrap by 12,50 % through process control."]},
        {"id": "w-vector", "company": "Vector Analytics", "role": "Backend Engineer",
         "achievements": ["Delivered a 70% reduction in checkout latency."]},
    ],
}


def _letter(*paragraphs):
    return {"header": {}, "recipient": {}, "body": {"paragraphs": list(paragraphs)}, "signature": {}}


@pytest.mark.parametrize("sentence", [
    f"At Vector Analytics, I handled 40{NBSP}000 parcels per day.",
    f"At Vector Analytics, I handled 40{NNBSP}000 parcels per day.",
    "At Vector Analytics, I handled 40'000 parcels per day.",
    "At Vector Analytics, I cut scrap by 12,5 % through process control.",
])
def test_seam_letter_figure_guard_guard_letter_figures_reads_the_notation(sentence):
    """site ~925: the sentence's figure is backed only by DataCore under another
    notation ("40,000", "12,50 %"); the guard now recognises it and drops the sentence."""
    letter = _letter("Dear Hiring Team,", sentence, "Sincerely,")
    result = guard_letter_figures(letter, _PROFILE)
    assert sentence not in result["body"]["paragraphs"]
    assert "Dear Hiring Team," in result["body"]["paragraphs"]


def test_seam_letter_figure_guard_guard_letter_figures_unbacked_figure_is_kept():
    """control: a figure the vault never states is nobody's — the sentence stays."""
    letter = _letter("At Vector Analytics, I handled 90 000 parcels per day.")
    assert guard_letter_figures(letter, _PROFILE) is letter


@pytest.mark.parametrize("sentence,raw", [
    (f"At Vector Analytics, I handled 40{NBSP}000 parcels per day.", f"40{NBSP}000"),
    (f"At Vector Analytics, I handled 40{NNBSP}000 parcels per day.", f"40{NNBSP}000"),
    ("At Vector Analytics, I handled 40'000 parcels per day.", "40'000"),
])
def test_seam_letter_figure_guard_letter_figure_findings_quotes_the_letters_own_raw(sentence, raw):
    """site ~990: one finding, one figure; ``raw`` is the letter's own substring
    (typographic space kept), not the normalised text."""
    findings = letter_figure_findings(_letter(sentence), _PROFILE)
    assert [f["raw"] for f in findings] == [raw]
    assert findings[0]["raw"] in sentence
    assert findings[0]["foreign_owner_labels"]


def test_seam_letter_figure_guard_letter_figure_findings_percent_notation():
    """site ~990, percent: "12,5 %" in the letter vs "12,50 %" in the vault unit."""
    findings = letter_figure_findings(_letter("At Vector Analytics, I cut scrap by 12,5 % through process control."), _PROFILE)
    assert [f["raw"].strip() for f in findings] == ["12,5 %"]


@pytest.mark.parametrize("draft,source", [
    (f"rund 40{NBSP}000 Kunden", "serving 40,000 customers"),
    (f"rund 40{NNBSP}000 Kunden", "serving 40.000 customers"),
    ("rund 40'000 Kunden", "serving 40,000 customers"),
    ("Stückpreis 12,5 Euro", "unit price 12,50 EUR"),
    ("Antwortzeit 1,8 s", "latency: 1.8s"),
])
def test_seam_letter_figure_guard_introduced_unsourced_figures_notation_is_sourced(draft, source):
    """site ~1080 (the `letter.new_figure` finding): the source states the figure
    in another notation, so nothing is minted."""
    assert introduced_unsourced_figures(_letter(""), _letter(draft), [source]) == []


def test_seam_letter_figure_guard_introduced_unsourced_figures_new_figure_is_found():
    """control: 50 000 is not in the source; ``raw`` is the draft's own substring."""
    draft = f"rund 50{NBSP}000 Kunden"
    found = introduced_unsourced_figures(_letter(""), _letter(draft), ["serving 40,000 customers"])
    assert [f["raw"] for f in found] == [f"50{NBSP}000"]
    assert found[0]["raw"] in draft


# ── 3. ats_audit._distinct_by_stated_facts via redundant_bullet_pairs ────────

_STEM = "Den Ausschuss in der Fertigung durch Prozessoptimierung und statistische Prozesskontrolle bei Halder Maschinenbau"


def _cv_two_bullets(a: str, b: str) -> TailoredCVData:
    return TailoredCVData.model_validate({
        "contact": {"name": "Lena Vogt"}, "summary": "Controllerin.", "skills": [], "projects": [],
        "work_history": [{"company": "Halder Maschinenbau GmbH", "role": "Controllerin",
                          "start_date": "2018-01", "bullets": [a, b], "projects": []}],
    })


@pytest.mark.parametrize("pct_a,pct_b", [("12,0 %", "12 Prozent"), ("12,50 %", "12,5 percent")])
def test_seam_ats_audit_redundant_bullet_pairs_same_percentage_is_one_fact(pct_a, pct_b):
    """site ~1080: the two bullets state the SAME percentage in two notations, so
    ``_distinct_by_stated_facts`` is False and the pair is reported."""
    a, b = f"{_STEM} um {pct_a} gesenkt.", f"{_STEM} um {pct_b} gesenkt."
    pairs = redundant_bullet_pairs(_cv_two_bullets(a, b))
    assert [(p[1], p[3]) for p in pairs] == [(a, b)]


def test_seam_ats_audit_redundant_bullet_pairs_different_percentages_stay_distinct():
    """control: 12 % vs 30 % are two facts, however alike the words."""
    assert redundant_bullet_pairs(_cv_two_bullets(f"{_STEM} um 12 % gesenkt.", f"{_STEM} um 30 % gesenkt.")) == []


# ── 4. outcome_critic._specific_tokens via group_cross_document ──────────────

def _item(letter_sentence: str, cv_span: str):
    (item,) = group_cross_document([
        CriticAdvisory(kind="letter_only", concept="Antwortzeit",
                       cv_state="not mentioned in the CV", letter_state=letter_sentence),
        CriticAdvisory(kind="letter_richer", concept="Performance", cv_state=cv_span, letter_state=letter_sentence),
    ])
    return item


@pytest.mark.parametrize("letter,cv", [
    ("Die Antwortzeit sank auf 1,8 s im Mittel.", "Antwortzeit auf 1.8 s gesenkt"),
    ("Wir bedienen 40.000 Kunden täglich.", f"serving 40{NNBSP}000 customers"),
    ("Der Stückpreis lag bei 12,50 Euro.", "unit price 12,5 EUR"),
])
def test_seam_outcome_critic_group_cross_document_a_renotated_figure_is_not_specific(letter, cv):
    """site ~600: the CV span carries the same VALUE in another notation, so the
    letter-only sentence has no specific figure and the item stays normal."""
    item = _item(letter, cv)
    assert item.weight == "normal", item.figures
    assert item.figures == []


def test_seam_outcome_critic_group_cross_document_value_not_substring():
    """site ~600: "38" is not in "138" as a VALUE — the figure is specific, weight high."""
    item = _item("Bei Weberit führte ich 38 Mitarbeitende.", "Führung von 138 Mitarbeitenden")
    assert item.weight == "high"
    assert item.figures == ["38"]


@pytest.mark.parametrize("text, value", [
    ("mit einem Budget 40.000 Euro", "40000"),
    ("Kunden 1.200 betreut", "1200"),
    ("Kunden 1.200.000 betreut", "1200000"),
])
def test_seam_letter_figure_guard_version_label_does_not_swallow_thousands(text, value):
    """#855 (same family, letter side): ``_VERSION_RE`` read "Budget 40.000" as a
    version label like "Industrie 4.0", so the guard never checked the figure."""
    from applire.services.letter_figure_guard import _extract_letter_figures

    assert [f.value for f in _extract_letter_figures(text)] == [value]


@pytest.mark.parametrize("text", ["Industrie 4.0 Projekte", "Web 2.0 Technologien", "Version 1.25 ausgerollt"])
def test_seam_letter_figure_guard_version_labels_stay_labels(text):
    from applire.services.letter_figure_guard import _extract_letter_figures

    assert _extract_letter_figures(text) == []
