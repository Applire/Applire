# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers, delivery run 3: a recorded denial the same profile contradicts.

The vault held the denial "Django" (from an answer saying the Django monolith remains) AND
Django as a technology of the current position. Every writer acted on the denial: the letter
said "Django is new to me", the CV left Django out. Fixtures are the delivered rows with
synthetic names (the persona is synthetic already).

Covered: the fact (:mod:`services.denial_contradiction`), the writers' view at every call
site that reads the persisted denials (prompt view, CV generation, letter generation, the
gap classifier's prompt and the ledger floor, the agent's ``analyze_gaps``), and the delivery
check that holds a sentence stating a lack of an item the profile holds.
"""
from __future__ import annotations

import copy
import json
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

DJANGO_STATEMENT = (
    "I migrated two internal Cargonaut services from Flask to FastAPI in 2024: async endpoints "
    "for webhook fan-out, with pydantic models shared with the consumer contract tests. Not the "
    "whole platform, the Django monolith remains, but I've shipped and operated FastAPI in production."
)
PSD2_STATEMENT = (
    "My payments exposure is the Stripe checkout integration at Finleap: PSP integration, webhooks, "
    "reconciliation of payouts against invoices. I have not worked under a PSD2 licence or with BaFin "
    "supervision."
)


RETRACTION = ("Retracted: Django marked denied — the candidate stated they have no experience with "
              "'Django' (their own testimony). The entry and its history are kept.")


def _denial(concept, statement):
    return {"date": "2026-11-29", "source": "interview", "concept": concept, "statement": statement,
            "probe_asked": False, "denial_level": "direct"}


def profile() -> dict:
    """daniel5's vault as delivered (synthetic names)."""
    return {
        "personal_info": {"first_name": "Daniel", "last_name": "Beispiel", "email": "db@example.com"},
        "professional_summary": {"en": "Backend engineer with 8 years of Python services."},
        "skills": [
            {"name": "Python", "status": "confirmed", "category": "technical", "source": "computed"},
            {"name": "Django", "status": "denied", "category": "technical", "source": "computed"},
            {"name": "Flask", "status": "confirmed", "category": "technical", "source": "computed"},
        ],
        "work_experience": [
            {"id": "w1", "company": "Cargonaut Logistics GmbH", "role": "Senior Backend Engineer",
             "start_date": "2021-03", "is_current": True,
             "responsibilities": ["Own the tracking API and its four services."],
             "achievements": ["Migrated two services from Flask to FastAPI."],
             "technologies": ["Python", "Django", "PostgreSQL", "AWS ECS", "Apache Kafka"]},
            {"id": "w2", "company": "Finleap Build GmbH", "role": "Backend Engineer",
             "start_date": "2018-01", "end_date": "2021-02",
             "responsibilities": ["Integrated Stripe checkout and payout reconciliation."],
             "technologies": ["Python", "Flask", "Stripe"]},
        ],
        "education": [], "languages": [], "certifications": [],
        "metadata": {
            "denied_concepts": [_denial("PSD2 licence", PSD2_STATEMENT), _denial("Django", DJANGO_STATEMENT)],
            # the trail the interview wrote with the denial (the delivered rows' shapes)
            "enrichment_history": [{
                "id": "a3753fd1-e170-4aa0-9a03-9fd4544b2b89", "source": "interview",
                "timestamp": "2026-11-29T14:11:56.518343Z", "changes": [
                {"field": "denied_concepts", "action": "added", "section": "metadata", "entity_id": None,
                 "new_value": "Django", "old_value": None, "rationale_key": "denial_noted",
                 "rationale": "Noted limit: no hands-on Django (candidate's own testimony)"},
                {"field": "status", "action": "updated", "section": "skills", "entity_id": None,
                 "new_value": "denied", "old_value": "confirmed", "rationale_key": None, "rationale": RETRACTION},
            ]}],
        },
    }


def _row(concept, status, *, claimable=False, w=1.0, **kw):
    r = {"concept": concept, "surface_forms": [concept], "status": status, "claimable": claimable,
         "fit_weight": w, "sources": ["required" if w >= 1.0 else "nice_to_have"]}
    r.update(kw)
    return r


#: the delivered gap row's ledger (e955cb0a), the rows the two denials floored
LEDGER = [
    _row("FastAPI / Django", "denied", denied_by="Django", denial_level="direct",
         evidence="Candidate explicitly stated a limit here (interview)."),
    _row("Django", "denied", w=0.5, denied_by="Django", denial_level="direct",
         evidence="Candidate explicitly stated a limit here (interview)."),
    _row("PSD2", "denied", denied_by="PSD2 licence", denial_level="direct",
         evidence="Candidate explicitly stated a limit here (interview)."),
    _row("Python", "direct", claimable=True, evidence="8 years of Python services",
         backing={"quote": "Backend engineer with 8 years of Python services.",
                  "unit_path": "professional_summary.en", "instrument": "quote"}),
]
#: the delivered letter 64ec6ac9's two limit sentences
DJANGO_SENTENCE = ("Django is new to me, but the Cargonaut migration of two internal services from "
                   "Flask to FastAPI gives me relevant API migration experience.")
PSD2_SENTENCE = ("I have not worked under a PSD2 licence, but at Finleap Build GmbH I integrated "
                 "Stripe checkout.")
LETTER = {"body": {"paragraphs": ["Dear Hiring Manager,", f"I own the tracking API. {DJANGO_SENTENCE}",
                                  PSD2_SENTENCE, "I look forward to talking with you.", "Kind regards"]}}


# --------------------------------------------------------------------------- the fact

def test_the_delivered_denial_is_contradicted_by_the_positions_technology():
    from applire.services.denial_contradiction import Contradiction, contradicted_denials

    assert contradicted_denials(profile()) == [Contradiction("Django", ("work_experience[0].technologies[1]",))]


def test_a_skill_marked_denied_is_the_denials_trace_not_a_holding():
    from applire.services.denial_contradiction import contradicted_denials

    p = profile()
    p["work_experience"][0]["technologies"].remove("Django")
    assert contradicted_denials(p) == []
    p["skills"][1]["status"] = "unconfirmed"
    assert contradicted_denials(p) == []
    p["skills"][1]["status"] = "confirmed"
    assert [c.held_at for c in contradicted_denials(p)] == [("skills[1]",)]
    p["skills"][1] = "Django"                              # a legacy bare-string skill
    assert [c.held_at for c in contradicted_denials(p)] == [("skills[1]",)]


def test_a_projects_technology_holds_the_item_and_a_line_of_work_does_not():
    """A line of work is prose: it can name what the person says was a colleague's work,
    and then the denial keeps acting (ruling B-1, the founder-UAT fixture's shape)."""
    from applire.services.denial_contradiction import contradicted_denials

    p = profile()
    p["work_experience"][0]["technologies"].remove("Django")
    p["work_experience"][0]["responsibilities"].append("Ran the Django build pipeline.")
    p["work_experience"][0]["achievements"].append({"text": "Shipped the Django admin."})
    assert contradicted_denials(p) == []
    p["projects"] = [{"name": "Side", "technologies": ["Django"]}]
    assert contradicted_denials(p)[0].held_at == ("projects[0].technologies[0]",)


def test_a_denied_term_is_read_as_a_word_not_as_letters_inside_an_item():
    from applire.services.denial_contradiction import contradicted_denials

    p = profile()
    p["work_experience"][0]["technologies"].remove("Django")
    p["work_experience"][0]["technologies"].append("MongoDB")
    p["metadata"]["denied_concepts"].append(_denial("Go", "I have not written Go."))
    p["skills"].append({"name": "Django", "status": "confirmed"})
    assert [c.concept for c in contradicted_denials(p)] == ["Django"]   # never "Go" in Django/MongoDB


def test_a_narrower_denial_is_never_contradicted_by_a_broader_item():
    from applire.services.denial_contradiction import contradicted_denials

    p = profile()
    p["skills"].append({"name": "PSD2", "status": "confirmed"})
    assert [c.concept for c in contradicted_denials(p)] == ["Django"]


def test_the_writers_view_keeps_every_other_denial_and_never_changes_the_profile():
    from applire.services.denial_contradiction import writer_denials, writer_profile

    p = profile()
    before = copy.deepcopy(p)
    assert [d["concept"] for d in writer_denials(p)] == ["PSD2 licence"]
    view = writer_profile(p)
    assert [d["concept"] for d in view["metadata"]["denied_concepts"]] == ["PSD2 licence"]
    assert p == before
    clean = profile()
    clean["work_experience"][0]["technologies"].remove("Django")
    assert writer_profile(clean) == clean


def test_the_writers_ledger_reopens_the_rows_of_a_contradicted_denial_only():
    from applire.services.denial_contradiction import writer_ledger

    led = copy.deepcopy(LEDGER)
    stored = {"skills": profile()["skills"], "metadata": profile()["metadata"], **profile()}  # the row's key order
    out = {r["concept"]: r for r in writer_ledger(led, stored)}
    assert led == LEDGER                                   # never the caller's rows
    assert out["PSD2"]["status"] == "denied"
    # an open row again: the vault check decides it (here it lifts it on FastAPI)
    assert out["FastAPI / Django"]["status"] != "denied" and "denied_by" not in out["FastAPI / Django"]
    assert out["Django"]["claimable"] is True              # the vault backs it: lifted
    assert out["Django"]["evidence"] == "Django"            # the position's technology
    assert "Retracted" not in json.dumps(out, ensure_ascii=False)
    assert (out["Python"]["status"], out["Python"]["claimable"]) == ("direct", True)
    clean = profile()
    clean["work_experience"][0]["technologies"].remove("Django")
    assert writer_ledger(led, clean) == led                # nothing contradicted: the same rows


def test_a_skills_retraction_receipt_is_denial_text_never_vault_content():
    from applire.services.keyword_ledger import _strip_denial_text

    stripped = _strip_denial_text(profile())
    changes = stripped["metadata"]["enrichment_history"][0]["changes"]
    assert changes == []
    kept = {"field": "status", "action": "updated", "section": "skills", "new_value": "confirmed",
            "old_value": "unconfirmed", "rationale": "Confirmed Django."}
    p = profile()
    p["metadata"]["enrichment_history"][0]["changes"].append(kept)
    assert _strip_denial_text(p)["metadata"]["enrichment_history"][0]["changes"] == [kept]


def test_a_denied_row_whose_own_term_the_profile_holds_is_open_again():
    """The delivered CV 566af849: the classifier bound "Payment settlement" to the denial
    "PSD2 licence" (its statement says "I can't give you a concrete example of payment
    settlement"); the follow-up's yes stored the skill. A row whose term no held item
    names stays denied ("Settlement rails" beside the skill "payment settlement")."""
    from applire.services.denial_contradiction import writer_ledger

    p = profile()
    p["work_experience"][0]["technologies"].remove("Django")   # no contradicted denial
    p["skills"].append({"name": "payment settlement", "status": "confirmed", "source": "transcribed"})
    p["metadata"]["denied_concepts"].append(_denial("settlement rails on chain", "I haven't worked with settlement rails on chain."))
    led = [_row("Payment settlement", "denied", denied_by="PSD2 licence", denial_level="direct"),
           _row("Settlement rails", "denied", denied_by="settlement rails on chain", denial_level="direct"),
           _row("PSD2", "denied", denied_by="PSD2 licence", denial_level="direct")]
    out = {r["concept"]: r for r in writer_ledger(led, p)}
    assert (out["Payment settlement"]["status"], out["Payment settlement"]["claimable"]) != ("denied", False)
    assert out["Payment settlement"]["evidence"] == "payment settlement"
    assert out["Settlement rails"]["status"] == "denied" and out["PSD2"]["status"] == "denied"


# --------------------------------------------------------------------------- prompt-facing sites

def test_SEAM_prompt_view_carries_no_contradicted_denial():
    from applire.services.prompt_view import prompt_profile_view

    view = prompt_profile_view(profile())
    assert [d["concept"] for d in view["metadata"]["denied_concepts"]] == ["PSD2 licence"]
    assert "Django" in view["work_experience"][0]["technologies"]


def test_SEAM_gap_classifier_prompt_lists_no_contradicted_denial():
    from applire.prompts.gap_analysis import recorded_denials_view

    assert [d["id"] for d in recorded_denials_view(profile())] == ["PSD2 licence"]


# --------------------------------------------------------------------------- the delivery check

def test_a_sentence_stating_a_lack_of_a_held_item_is_found():
    from applire.services.limit_grounding import held_item_limits

    found = held_item_limits(LETTER, profile())
    assert [(f.item, f.held_at, f.paragraph_index) for f in found] == [
        ("Django", ("work_experience[0].technologies[1]",), 1)]
    assert found[0].sentence == DJANGO_SENTENCE


@pytest.mark.parametrize("sentence", [
    "Django is new to me, but I bring FastAPI.",
    "Django ist neu für mich, aber FastAPI betreibe ich in Produktion.",
    "Mit Django habe ich nicht gearbeitet.",
    "I have not worked with Django.",
])
def test_the_forms_of_a_stated_lack_are_read(sentence):
    from applire.services.limit_grounding import held_item_limits

    assert [f.item for f in held_item_limits({"body": {"paragraphs": [sentence]}}, profile())] == ["Django"]


def test_a_lack_the_person_stated_without_contradiction_is_theirs():
    from applire.services.limit_grounding import held_item_limits

    p = profile()
    p["skills"].append({"name": "Kubernetes", "status": "confirmed"})
    p["metadata"]["denied_concepts"].append(_denial(
        "Kubernetes in production", "I have not run Kubernetes in production; only local clusters."))
    letter = {"body": {"paragraphs": ["I have not run Kubernetes in production yet."]}}
    assert held_item_limits(letter, p) == []


def test_an_item_named_as_the_exception_or_not_held_is_no_finding():
    from applire.services.limit_grounding import held_item_limits

    for s in ("I have no experience beyond Django.", "I have not worked with Rails.",
              "I have not worked under a PSD2 licence."):
        assert held_item_limits({"body": {"paragraphs": [s]}}, profile()) == [], s


def test_a_longer_held_item_covers_the_shorter_one():
    from applire.services.limit_grounding import held_item_limits

    p = profile()
    p["skills"].append({"name": "AWS", "status": "confirmed"})
    found = held_item_limits({"body": {"paragraphs": ["I have not run AWS ECS myself."]}}, p)
    assert [f.item for f in found] == ["AWS ECS"]


def test_the_v2_letter_check_holds_the_delivered_sentence():
    from applire.services.cover_letter import _letter_v2_findings

    out = _letter_v2_findings(LETTER, profile_json=profile(), keyword_ledger=LEDGER,
                              denied_concepts=profile()["metadata"]["denied_concepts"])
    held = [f for f in out if f.family == "limit_held"]
    assert len(held) == 1 and held[0].subjects == ("Django",)
    assert "Django" in held[0].text and "technolog" in held[0].text
    # the person did state the denial: never the "you never told us" fact
    assert not [f for f in out if f.family == "limit"]


def test_a_stated_lack_of_a_held_item_is_a_truth_point_that_holds():
    from applire.services import point_rules

    note = {"kind": "code", "key": "letter.limit_held", "subjects": ["Django"]}
    assert "letter.limit_held" in point_rules.TRUTH_CODE_KEYS
    assert point_rules.is_point(note) and not point_rules.is_advice(note)
    s = point_rules.plain_sentence(note)
    assert "Django" in s and "profile" in s


def test_the_card_line_is_in_both_catalogs():
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "messages"
    for lang in ("de", "en"):
        cat = json.loads((root / f"{lang}.json").read_text())
        flat = json.dumps(cat, ensure_ascii=False)
        assert '"letter-limit_held"' in flat, lang


# --------------------------------------------------------------------------- generation seams

@pytest_asyncio.fixture
async def db():
    from applire.db.session import Base
    import applire.models  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


JD = ("Senior Backend Engineer, Payments Platform. 5+ years of backend engineering with Python "
      "(FastAPI or Django). Experience under a PSD2 licence is a plus.")


async def _seed_job(db, ledger):
    from tests.support.profile_factory import make_master_profile
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from applire.models.user import User

    prof = make_master_profile(profile_json=profile())
    db.add(User(id=prof.user_id, email=f"t-{uuid.uuid4().hex[:6]}@test.com"))
    job = JobAnalysis(
        id=uuid.uuid4(), raw_text_hash=uuid.uuid4().hex, raw_text=JD,
        role_title="Senior Backend Engineer", company_name="Payments Platform GmbH",
        required_skills=["FastAPI / Django"], nice_to_have_skills=["Django", "PSD2"], keywords=[],
        seniority_level="senior", company_culture_signals=[], language_requirement="en",
    )
    db.add_all([job, prof])
    await db.flush()
    if ledger is not None:
        db.add(GapAnalysis(job_analysis_id=job.id, profile_id=prof.id, user_id=prof.user_id,
                           match_score=60, keyword_ledger=ledger))
    await db.commit()
    return job, prof


@pytest.mark.asyncio
async def test_SEAM_letter_generation_names_no_contradicted_denial(db, monkeypatch):
    import applire.services.cover_letter as svc
    from applire.models.cover_letter import CoverLetterStatus, GeneratedCoverLetter

    monkeypatch.delenv("LETTER_PIPELINE", raising=False)
    job, prof = await _seed_job(db, copy.deepcopy(LEDGER))
    cl = GeneratedCoverLetter(job_analysis_id=job.id, profile_id=prof.id, template="classic_german",
                              letter_data={}, pre_gen_inputs={}, status=CoverLetterStatus.pending.value)
    db.add(cl)
    await db.commit()
    captured: dict = {}

    async def fake_loop(**kw):
        captured.setdefault("sources", []).append(kw.get("source"))
        return kw["draft"]

    def fake_writer_prompt(**kw):
        captured["writer"] = kw
        return "PROMPT"

    async def fake_refresh(gap, profile_json, db_, seam=None, **_kw):
        return copy.deepcopy(LEDGER)

    provider = MagicMock()
    provider.aparse_json = AsyncMock(return_value={"body": {"paragraphs": [
        "Dear Hiring Manager,", "x", "Kind regards"]}})
    with patch("applire.services.cover_letter.AsyncSessionLocal") as sl, \
         patch("applire.services.cover_letter.get_provider", return_value=provider), \
         patch("applire.services.cover_letter.build_cover_letter_prompt", side_effect=fake_writer_prompt), \
         patch("applire.services.cover_letter.review_and_refine", new=AsyncMock(side_effect=fake_loop)), \
         patch("applire.services.keyword_ledger.refresh_persist_and_rescore", new=fake_refresh), \
         patch("applire.services.cover_letter_pdf.render_pdf",
               new=AsyncMock(side_effect=RuntimeError("no browser in unit test"))):
        sl.return_value.__aenter__.return_value = db
        await svc._render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=job.id)

    w = captured["writer"]
    named = (w.get("gap_ladder_block") or "").split("NAME IN THE LETTER:")[-1]
    assert "PSD2" in named and "Django" not in named
    assert DJANGO_STATEMENT not in (w.get("stated_limits_block") or "")
    sources = "\n".join(s for s in captured.get("sources", []) if s)
    assert DJANGO_STATEMENT not in sources        # the review loop's source and profile view
    assert PSD2_STATEMENT in sources


@pytest.mark.asyncio
async def test_SEAM_cv_generation_is_not_told_to_leave_the_item_out(db):
    from applire.models.cv import GeneratedCV
    from applire.services.cv import _render_cv_background

    job, prof = await _seed_job(db, copy.deepcopy(LEDGER))
    cv = GeneratedCV(job_analysis_id=job.id, profile_id=prof.id, user_id=prof.user_id,
                     template="classic_german", tailored_data={}, status="pending",
                     created_at=datetime.now(timezone.utc),
                     expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc))
    db.add(cv)
    await db.commit()
    provider = AsyncMock()
    provider.aparse_json.return_value = {
        "summary": "Backend engineer.", "work": [{"id": "w1", "bullets": ["Own the tracking API."]}],
        "skills": ["Python"]}
    from contextlib import ExitStack

    with patch("applire.services.cv.AsyncSessionLocal") as sl, ExitStack() as stack:
        sl.return_value.__aenter__.return_value = db
        stack.enter_context(patch("applire.services.cv.get_provider", return_value=provider))
        stack.enter_context(patch("applire.services.cv.LLM_REVIEW_MAX_RETRIES", 0))
        stack.enter_context(patch("applire.services.cv.get_cv_html", new=AsyncMock(return_value="<html></html>")))
        stack.enter_context(patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"pdf")))
        stack.enter_context(patch("applire.services.ats_audit.extract_text_and_pages",
                                  new=MagicMock(side_effect=lambda pdf: ("text", 1))))
        stack.enter_context(patch("applire.services.keyword_ledger.refresh_persist_and_rescore",
                                  new=AsyncMock(side_effect=lambda *a, **k: copy.deepcopy(LEDGER))))
        await _render_cv_background(cv.id, job.id, prof.id, "classic_german")
    prompts = [c.args[0] if c.args else c.kwargs.get("prompt", "") for c in provider.aparse_json.await_args_list]
    assert prompts, "the CV writer never ran"
    writer = prompts[0]
    assert DJANGO_STATEMENT not in writer and PSD2_STATEMENT in writer
    denied = writer.split("EXPLICITLY DENIED BY THE CANDIDATE", 1)[-1].split("\n\n", 1)[0]
    assert "PSD2" in denied and "Django" not in denied


class _GapProvider:
    """The gap classifier answers Django as backed; every other call goes to the mock."""

    def __init__(self):
        from applire.providers.llm.mock import MockLLMProvider

        self.inner, self.prompts = MockLLMProvider(), []

    async def aparse_json(self, prompt, **kw):
        if "three-category gap analysis" in (kw.get("system") or "").lower():
            self.prompts.append(prompt)
            return {"classifications": [
                {"requirement": "Django", "status": "direct", "surface_forms": ["Django"],
                 "reason": "Django is a technology of the Cargonaut position."},
                {"requirement": "PSD2", "status": "gap", "surface_forms": ["PSD2"], "reason": "not recorded",
                 "denied_by": "PSD2 licence"},
                {"requirement": "Payment settlement", "status": "gap", "surface_forms": ["Payment settlement"],
                 "reason": "the statement says no concrete example", "denied_by": "PSD2 licence"}],
                "strengths": ["Django"], "keyword_gaps": ["Django", "PSD2"]}
        return await self.inner.aparse_json(prompt, **kw)

    def __getattr__(self, name):
        return getattr(self.inner, name)


async def _seed_gap(db):
    from applire.models.flow import FlowSession

    job, prof = await _seed_job(db, None)
    job.required_skills, job.nice_to_have_skills = ["Django", "Payment settlement"], ["PSD2"]
    from tests.support.profile_factory import set_profile_json

    pj = profile()
    pj["skills"].append({"name": "payment settlement", "status": "confirmed", "source": "transcribed",
                         "category": "domain"})
    set_profile_json(prof, pj)
    db.add(FlowSession(user_id=prof.user_id, job_id=job.id, current_step="gap_analysis", user_type="new",
                       available_actions={"next": "interview", "skip": "cv_generation"}))
    await db.commit()
    return job, prof


@pytest.mark.asyncio
async def test_SEAM_gap_analysis_does_not_floor_a_held_item(db):
    from applire.services.gap import analyze_gaps
    from applire.ownership import owner_context

    job, prof = await _seed_gap(db)
    provider = _GapProvider()
    with owner_context(prof.user_id):
        r = await analyze_gaps(job.id, db, provider)
    by = {e.concept: e for e in r.keyword_ledger}
    assert by["Django"].status != "denied" and by["Django"].claimable is True
    # the classifier's own reading stands (the floor never ran on it), not a re-lift
    assert by["Django"].evidence == "Django is a technology of the Cargonaut position."
    assert by["PSD2"].status == "denied"
    assert by["Payment settlement"].status != "denied" and by["Payment settlement"].claimable is True
    assert provider.prompts and '"id": "Django"' not in provider.prompts[0]


async def _agent_gaps(db):
    from applire.mcp.server import mcp

    job, prof = await _seed_gap(db)
    provider = _GapProvider()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    from applire.ownership import owner_context

    with owner_context(prof.user_id), \
         patch("applire.mcp.server.get_db", return_value=cm), \
         patch("applire.mcp.server.get_provider", return_value=provider), \
         patch("applire.mcp.server._owned_job", AsyncMock(return_value=None)):
        out = await mcp.call_tool("analyze_gaps", {"job_id": str(job.id)})
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


@pytest.mark.asyncio
async def test_SEAM_agent_analyze_gaps_does_not_floor_a_held_item(db):
    payload = await _agent_gaps(db)
    status = {b["requirement"]: b["status"] for b in payload["requirement_breakdown"]}
    assert status["Django"] != "denied" and status["PSD2"] == "denied"
    assert status["Payment settlement"] != "denied"


@pytest.mark.asyncio
async def test_SEAM_agent_analyze_gaps_lists_no_held_item_as_a_keyword_gap(db):
    """The reader the re-probe caught: ``keyword_gaps`` (the model's list) said "Django"
    is missing while the ledger row is direct and claimable."""
    payload = await _agent_gaps(db)
    django = [r for r in payload["keyword_ledger"] if r["concept"] == "Django"]
    assert django and django[0]["claimable"] is True
    assert payload["keyword_gaps"] == ["PSD2"]


# --------------------------------------------------------------------------- every door holds it

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

_sys.path.insert(0, str(_Path(__file__).parent))
from test_sorbet_l_letter_open_points import red_letter  # noqa: E402,F401

def _held_outcome():
    """The delivered letter's clean verdict with the code facts the v2 check writes on it."""
    from applire.services.cover_letter import _letter_v2_findings, _v2_delivery_notes
    from applire.services.terminal_review_outcome import TerminalReviewOutcome

    findings = _letter_v2_findings(LETTER, profile_json=profile(), keyword_ledger=LEDGER,
                                   denied_concepts=profile()["metadata"]["denied_concepts"])
    return TerminalReviewOutcome(
        chain_id="letter_terminal_review", path="approved", approved=True, blocking_issues=(),
        minor_issues=(), rounds=1, notes=_v2_delivery_notes([f for f in findings if f.family == "limit_held"]))


def _letter_ats(outcome) -> dict:
    from applire.schemas.ats import ATSReport
    from applire.services.terminal_review_outcome import build_terminal_review_check

    check = build_terminal_review_check(outcome, document="letter").model_dump(mode="json", exclude_none=True)
    ats = {"version": 1, "document": "cover_letter", "passed": 0, "failed": 1, "not_applicable": 0,
           "checks": [check], "keywords": {"present": [], "missing": [], "present_unsupported": []}}
    return json.loads(json.dumps(ATSReport.model_validate(ats).model_dump(mode="json")))


def test_the_delivered_letter_with_a_clean_verdict_is_held():
    from types import SimpleNamespace

    from applire.services import review_signals

    ats = _letter_ats(_held_outcome())
    notes = ats["checks"][0]["notes"]
    assert [(n["key"], n["subjects"]) for n in notes] == [("letter.limit_held", ["Django"])]
    rec = SimpleNamespace(ats_report=ats, review_state=None, truthfulness_report=None,
                          origin="pipeline", audit_state=None)
    served = review_signals.open_points_check(rec)
    assert served is not None and served["details_params"]["count"] == 1


@pytest.mark.asyncio
async def test_the_agent_door_holds_the_delivered_letter_through_call_tool(db, red_letter):  # noqa: F811
    from applire.mcp.server import mcp
    from test_dh1_reviewer_tags import _db_cm
    from test_sorbet_l_letter_open_points import _claim, _truth

    red_letter.ats_report = _letter_ats(_held_outcome())
    red_letter.truthfulness_report = _truth(_claim("Python", "grounded"))
    await db.commit()
    with patch("applire.mcp.server.get_db", return_value=_db_cm(db)), \
         patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v):
        out = await mcp.call_tool("get_cover_letter_status", {"cover_letter_id": str(red_letter.id)})
    blocks = out[0] if isinstance(out, tuple) else out
    payload = json.loads(blocks[0].text)
    op = payload["open_points"]
    assert op["count"] == 1 and op["decided"] is False
    with patch("applire.mcp.server.get_db", return_value=_db_cm(db)):
        out = await mcp.call_tool("get_cover_letter_ats_report", {"cover_letter_id": str(red_letter.id)})
    blocks = out[0] if isinstance(out, tuple) else out
    notes = json.loads(blocks[0].text)["report"]["checks"][0]["notes"]
    assert [(n["key"], n["subjects"], n["point"]) for n in notes] == [("letter.limit_held", ["Django"], True)]
    assert "technology of a position" in notes[0]["text"]
