# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-111 (#895) — bullets on an education entry, from every door into the CV, and
the question a foreign-language thesis raises (never a level)."""
from __future__ import annotations

import copy

import pytest

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    DE, EDU, JOB, Provider as _Base, _import, _mcp, _profile, _seed, _vault, db,
)

THESIS = "Diplomarbeit auf Englisch über Lagerstandorte in Nordeuropa"
OPTIONS = ["A1", "A2", "B1", "B2", "C1", "C2", "Muttersprache", "Nicht eintragen"]


class Provider(_Base):
    """Reads a hint from every text that says "auf Englisch"."""

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts import profile_decisions as pd

        if system == pd.LANGUAGE_HINT_SYSTEM:
            self.calls.append("hints")
            hits = [i for i, line in enumerate(prompt.splitlines()[1:-1], 1) if "auf Englisch" in line]
            return {"hints": [{"text": i, "language": "English", "kind": "thesis", "quote": "auf Englisch"} for i in hits]}
        return await super().aparse_json(prompt, system, **kw)


GERMAN = {"op": "upsert_education", "institution": "TU Musterstadt", "degree": DE, "field": "Logistik",
          "start_date": "2008-10", "end_date": "2014-03", "bullets": [THESIS]}


def _open(pj):
    return [c for c in pj["metadata"].get("pending_confirmations") or [] if not c.get("resolved")]


def _levels(pj):
    return [(x["language"], x["level"]) for x in pj.get("languages") or []]


# ── the four doors ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_import_adds_bullets_to_the_stored_degree_once(db):
    await _seed(db, _profile())
    await _import(db, Provider([GERMAN]), GERMAN)
    await _import(db, Provider([GERMAN]), GERMAN)
    pj = await _vault(db)
    assert [e.get("bullets") for e in pj["education"]] == [[THESIS]]


@pytest.mark.parametrize("ops", [
    [{**GERMAN}],
    [{"op": "add_bullets", "target": EDU, "responsibilities": [THESIS]}],
])
def test_an_answer_or_an_agent_adds_them(ops):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile import engine
    from applire.services.profile.reconcile.apply import apply_ops

    rejected: list[str] = []
    parsed = engine._parse_ops(ops, rejected=rejected)
    assert not rejected
    out = apply_ops(MasterProfileData.model_validate(_profile()), parsed, "interview")
    assert out.profile.education[0].bullets == [THESIS] and not out.not_applied
    assert "bullets" in {c.field for c in out.changes}


@pytest.mark.asyncio
async def test_the_editor_saves_them_and_the_hint_is_asked(db):
    from applire.services.profile import patch_profile_section

    await _seed(db, _profile())
    rows = copy.deepcopy((await _vault(db))["education"])
    rows[0]["bullets"] = [THESIS]
    provider = Provider()
    await patch_profile_section("education", rows, db, user_id=HARNESS_USER_ID, provider=provider)
    pj = await _vault(db)
    assert pj["education"][0]["bullets"] == [THESIS]
    assert [c["context"]["kind"] for c in _open(pj)] == ["language_level"]
    # an unchanged save reads nothing again
    await patch_profile_section("education", copy.deepcopy(pj["education"]), db, user_id=HARNESS_USER_ID, provider=provider)
    assert provider.calls.count("hints") == 1 and len(_open(await _vault(db))) == 1


@pytest.mark.asyncio
async def test_a_failing_hint_call_never_fails_the_save(db):
    from applire.services.profile import patch_profile_section

    class Broken(Provider):
        async def aparse_json(self, prompt, system=None, **kw):
            raise RuntimeError("provider down")

    await _seed(db, _profile())
    rows = copy.deepcopy((await _vault(db))["education"])
    rows[0]["bullets"] = [THESIS]
    await patch_profile_section("education", rows, db, user_id=HARNESS_USER_ID, provider=Broken())
    pj = await _vault(db)
    assert pj["education"][0]["bullets"] == [THESIS]
    assert not pj["metadata"].get("language_hints_read") and not _open(pj)


# ── the level is the person's ──────────────────────────────────────────────


async def _asked(db, **over):
    await _seed(db, _profile(**over))
    provider = Provider([GERMAN])
    await _import(db, provider, GERMAN)
    return provider


@pytest.mark.asyncio
async def test_a_thesis_in_english_asks_and_writes_no_level(db):
    await _asked(db)
    pj = await _vault(db)
    (q,) = _open(pj)
    assert q["question_i18n"]["de"] == (
        "Du hast deine Diplomarbeit auf Englisch geschrieben. In deinem Profil steht noch kein "
        "Englischniveau. Wie gut ist dein Englisch heute?")
    assert q["question_i18n"]["en"] == (
        "You wrote your thesis in English. Your profile has no English level yet. How good is your English today?")
    assert [o["de"] for o in q["options_i18n"]] == OPTIONS
    assert _levels(pj) == []


@pytest.mark.asyncio
async def test_no_question_when_the_profile_has_a_level(db):
    await _asked(db, languages=[{"language": "Englisch", "level": "B2"}])
    pj = await _vault(db)
    assert _open(pj) == [] and _levels(pj) == [("Englisch", "B2")]


@pytest.mark.asyncio
@pytest.mark.parametrize("answer,written", [
    ("C1", [("Englisch", "C1")]), ("Muttersprache", [("Englisch", "Muttersprache")]), ("Nicht eintragen", []),
])
async def test_only_the_chosen_option_is_written_and_it_is_asked_once(db, answer, written):
    provider = await _asked(db)
    started = await _mcp("run_interview", {}, db, provider)
    assert started["review_item"]["kind"] == "language_level"
    assert started["review_item"]["option_keys"] == ["A1", "A2", "B1", "B2", "C1", "C2", "native", "none"]
    label = started["choices"][OPTIONS.index(answer)]
    await _mcp("send_message", {"session_id": started["session_id"], "message": label}, db, provider)
    pj = await _vault(db)
    assert _open(pj) == []
    assert [lv for _n, lv in _levels(pj)] == [lv if lv != "Muttersprache" else lv for _n, lv in written]
    # the same CV again: not asked again, whatever the answer was
    await _import(db, provider, GERMAN)
    pj = await _vault(db)
    assert _open(pj) == [] and len(_levels(pj)) == len(written)


@pytest.mark.asyncio
@pytest.mark.parametrize("typed", ["ziemlich gut, würde ich sagen", "fließend", "C1 oder C2"])
async def test_a_typed_answer_that_names_no_option_writes_nothing_and_asks_again(db, typed):
    provider = await _asked(db)
    started = await _mcp("run_interview", {}, db, provider)
    turn = await _mcp("send_message", {"session_id": started["session_id"], "message": typed}, db, provider)
    pj = await _vault(db)
    assert _levels(pj) == [] and len(_open(pj)) == 1 and turn["complete"] is False


def test_a_model_cannot_raise_or_answer_the_question():
    """A model-built confirmation of this kind loses its option keys at the engine, and
    an answer to a question without them writes no level."""
    from applire.schemas.profile import MasterProfileData, PendingConfirmation
    from applire.services.profile.language_hint import is_code_built

    fake = PendingConfirmation(question="?", options=["C2"], context={"kind": "language_level", "language": "English"},
                               source="cv_upload")
    assert not is_code_built(fake) and not MasterProfileData().languages


# ── into the documents ─────────────────────────────────────────────────────


def _vault_with(material=True) -> dict:
    p = _profile()
    if material:
        p["education"][0].update(bullets=[THESIS, "Auslandssemester in Göteborg"], thesis_title="Lagerstandorte in Nordeuropa")
    return p


def _compose(pj, edu):
    from applire.services.cv_v2 import compose_v2

    prose = {"summary": "s", "skills": [], "work": [{"id": JOB, "bullets": ["b"]}], "education": edu}
    return compose_v2(prose, pj)


def test_the_cv_prints_what_the_writer_chose_and_never_the_vault_list_as_is():
    row = {"id": EDU, "degree": DE, "institution": "TU Musterstadt", "field": "Logistik"}
    assert _compose(_vault_with(), [{**row, "bullets": [THESIS]}]).education[0].bullets == [THESIS]
    assert _compose(_vault_with(), [row]).education[0].bullets == []
    assert _compose(_vault_with(), []).education[0].bullets == []
    # nothing in the profile to rest on: an invented bullet is not printed
    assert _compose(_vault_with(material=False), [{**row, "bullets": ["Thesis on AI"]}]).education[0].bullets == []
    assert len(_compose(_vault_with(), [{**row, "bullets": list("abcdef")}]).education[0].bullets) == 3


def test_each_bullet_is_a_checked_claim_with_its_place():
    from applire.services.oracle.extract import extract_claims_from_tailored
    from applire.services.oracle.statement_check import statement_place

    cv = _compose(_vault_with(), [{"id": EDU, "bullets": [THESIS]}]).model_dump()
    claims = {c.location: c for c in extract_claims_from_tailored(cv)}
    claim = claims["education[0].bullets[0]"]
    assert (claim.text, claim.kind) == (THESIS, "bullet")
    assert DE in statement_place(claim.location, tailored_data=cv, letter_data=None)[0]


def test_the_checks_read_the_entry_material_as_evidence():
    from applire.prompts.statement_check import render_statement_check_profile
    from applire.services.oracle.matchers.vault import build_vault_index

    view = render_statement_check_profile(_vault_with())
    assert THESIS in view and "Thesis: Lagerstandorte in Nordeuropa" in view
    assert THESIS in {u.text for u in build_vault_index(_vault_with()).units}


@pytest.mark.parametrize("template", ["academic", "creative_sidebar", "compact_pro", "executive", "modern_swiss",
                                      "classic_german", "tech_developer"])
def test_every_template_prints_them_and_is_unchanged_without(template):
    from applire.services.color_detection import _default_context
    from applire.services.cv import _TEMPLATE_FILES, _jinja_env
    from applire.templates.labels import cv_labels

    def html(cv):
        return _jinja_env.get_template(_TEMPLATE_FILES[template]).render(
            cv=cv, color=_default_context(), labels=cv_labels("de"), photo_url=None, lang="de")

    with_b = _compose(_vault_with(), [{"id": EDU, "bullets": [THESIS]}])
    without = with_b.model_copy(deep=True)
    without.education[0].bullets = []
    assert THESIS in html(with_b) and THESIS not in html(without)
    assert html(without).count("<ul") == html(with_b).count("<ul") - 1


def test_the_word_export_prints_them():
    import io

    from docx import Document

    from applire.services.office_export.cv_docx import render_cv_docx

    data = render_cv_docx(_compose(_vault_with(), [{"id": EDU, "bullets": [THESIS]}]), lang="de", accent_color="#12233E")
    assert THESIS in [p.text for p in Document(io.BytesIO(data)).paragraphs]


def test_the_page_ladder_takes_education_bullets_before_a_degree_and_puts_them_back():
    from applire.services.cv_page_ladder import EDUCATION_BULLETS, OLDEST_EDUCATION, ladder_steps

    data = {"work_history": [], "education": [
        {"degree": f"D{y}", "institution": "TU", "end_date": str(y), "bullets": [f"b{y}"]} for y in (2020, 2014, 2005)]}
    steps = list(ladder_steps(data))
    assert [s.cut.kind for s in steps] == [EDUCATION_BULLETS] * 3 + [OLDEST_EDUCATION]
    assert steps[0].cut.items == ("b2005",)


def test_the_section_editor_round_trips_them():
    from applire.services.cv_section_editor import entry_line, parse_entry_line

    e = {"degree": DE, "field": "Logistik", "institution": "TU", "start_date": "2008", "end_date": "2014", "bullets": [THESIS, "x"]}
    line = entry_line("education", e)
    assert parse_entry_line("education", line) == e
    first = line.split("\n")[0]
    assert "bullets" not in parse_entry_line("education", first)
    assert parse_entry_line("education", first + "\n")["bullets"] == []


def test_saving_a_cv_edit_to_the_profile_never_drops_bullets_or_overwrites_a_wording():
    from applire.schemas.profile import MasterProfileData
    from applire.services import cv_section_editor as ed

    raw = _vault_with()
    raw["education"][0]["names_by_language"] = {"degree": {"de": DE, "en": "Graduate Industrial Engineer"}}
    raw["education"][0]["degree_aliases"] = ["Graduate Industrial Engineer"]
    profile = MasterProfileData.model_validate(raw)
    printed = {"degree": "Graduate Industrial Engineer", "field": "Logistics", "institution": "TU Musterstadt",
               "start_date": "2008-10", "end_date": "2014-03", "bullets": ["Thesis written in English"]}
    snapshot = {"education": [ed.entry_line("education", printed)]}
    edited = ed.entry_line("education", {**printed, "end_date": "2014-04",
                                         "bullets": ["Thesis written in English", "Choir treasurer"]})
    section, rows = ed.build_section_field_edit(
        "education::0", edited, profile_data=profile, content_snapshot=snapshot, lang="en")
    assert section == "education"
    assert rows[0]["degree"] == DE and rows[0]["field"] == "Logistik" and rows[0]["end_date"] == "2014-04"
    assert rows[0]["bullets"] == [THESIS, "Auslandssemester in Göteborg", "Choir treasurer"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [
    {"text": 1, "language": "English", "kind": "thesis", "quote": "written entirely in English"},  # not in the text
    {"text": 1, "language": "English", "kind": "thesis", "quote": ""},
    {"text": 1, "language": "Logistik", "kind": "study", "quote": "Logistik"},  # no language
    {"text": 9, "language": "English", "kind": "thesis", "quote": "Schwerpunkt"},
])
async def test_a_hint_whose_quote_or_language_does_not_check_out_is_dropped(reply):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.language_hint import language_hint_ops

    class Fixed(Provider):
        async def aparse_json(self, prompt, system=None, **kw):
            return {"hints": [reply]}

    raw = _profile()
    raw["education"][0]["bullets"] = ["Schwerpunkt Logistik"]
    (op,) = await language_hint_ops(MasterProfileData.model_validate(raw), Fixed())
    assert op.hints == [] and len(op.read) == 1


@pytest.mark.asyncio
async def test_the_rest_door_writes_no_level_for_a_text_that_names_no_option(db):
    from applire.services.profile import resolve_confirmation

    await _asked(db)
    (q,) = _open(await _vault(db))
    try:
        await resolve_confirmation(q["confirmation_id"], "fließend", db, user_id=HARNESS_USER_ID)
    except (ValueError, LookupError):
        pass  # a refusal is as good as an open question
    pj = await _vault(db)
    assert _levels(pj) == [] and len(_open(pj)) == 1
    await resolve_confirmation(q["confirmation_id"], "B2", db, user_id=HARNESS_USER_ID)
    pj = await _vault(db)
    assert [lv for _n, lv in _levels(pj)] == ["B2"] and _open(pj) == []


@pytest.mark.asyncio
async def test_a_second_text_about_the_same_language_is_not_asked_again_after_dont_add_it(db):
    from applire.services.profile import patch_profile_section, resolve_confirmation

    provider = await _asked(db)
    (q,) = _open(await _vault(db))
    await resolve_confirmation(q["confirmation_id"], "Nicht eintragen", db, user_id=HARNESS_USER_ID)
    rows = copy.deepcopy((await _vault(db))["education"])
    rows[0]["bullets"].append("Seminararbeit auf Englisch")
    await patch_profile_section("education", rows, db, user_id=HARNESS_USER_ID, provider=provider)
    pj = await _vault(db)
    assert provider.calls.count("hints") == 2 and _open(pj) == [] and _levels(pj) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("breaks", ["call", "write"])
async def test_a_failed_hint_leaves_the_doors_rows_readable(db, breaks, monkeypatch):
    """The door answers from its own rows after the hint: a rollback that expired them
    turned a stored interview answer into an error."""
    from sqlalchemy import select

    from applire.models.profile import MasterProfile
    from applire.services.profile import commit, language_hint

    async def boom(*_a, **_k):
        raise RuntimeError("no")

    async def one_op(*_a, **_k):
        return [object()]

    await _seed(db, _profile())
    row = (await db.execute(select(MasterProfile))).scalars().first()
    monkeypatch.setattr(language_hint, "language_hint_ops", boom if breaks == "call" else one_op)
    monkeypatch.setattr(commit, "commit_ops", boom)
    assert await language_hint.raise_after_write(db, object(), HARNESS_USER_ID) is False
    assert row.profile_json["education"]  # no lazy load outside the session's greenlet
