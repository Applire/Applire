# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-110 (#889) — every writer door reads the per-language view: the real CV and
letter background tasks, driven once per language, capturing what the models get."""
from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.support.r2_profile_doors import DE, EDU, EN, JOB, _profile, db  # noqa: F401 — fixture

ROLE_DE, ROLE_EN = "Leiterin Logistik", "Head of Logistics"
#: a further role in the same position, no wording of the title
LATER = "Teamleiterin Lager"


def _mapped() -> dict:
    p = _profile()
    p["education"][0].update(names_by_language={"degree": {"de": DE, "en": EN}}, degree_aliases=[EN])
    p["work_experience"][0].update(
        names_by_language={"role": {"de": ROLE_DE, "en": ROLE_EN}}, role_aliases=[ROLE_EN, ROLE_DE.upper(), LATER], is_current=True,
        dated_role_aliases=[{"role": LATER, "since": "2021-08", "bullets": []}],
        responsibilities=["Budgetverantwortung für 6 Mio. EUR im Zentrallager"])
    return p


def _job(lang):
    jd = {"de": "Wir suchen eine Leitung Logistik mit Budgetverantwortung für unser Zentrallager.",
          "en": "We are looking for a logistics lead with budget responsibility for our central warehouse."}[lang]
    return dict(raw_text=jd, role_title="Logistics Lead", company_name="Nordfracht AG",
                required_skills=["Budgetverantwortung"], nice_to_have_skills=[], keywords=[], seniority_level="",
                company_culture_signals=[], language_requirement="", jd_language=lang)


LEDGER = [{"concept": "Budgetverantwortung", "surface_forms": ["Budgetverantwortung"], "claimable": True,
           "status": "direct", "sources": ["required"], "fit_weight": 1.0, "evidence": "x"}]
#: requirements whose strongest evidence IS the degree and the title
LEDGER += [{**LEDGER[0], "concept": c, "surface_forms": f} for c, f in (
    ("Wirtschaftsingenieurwesen", [DE, "Industrial Engineer"]), ("Logistikleitung", [ROLE_DE, ROLE_EN]))]


def _only(lang, text):
    """The language's wordings are there and the other language's are not."""
    mine, other = ((DE, ROLE_DE), (EN, ROLE_EN)) if lang == "de" else ((EN, ROLE_EN), (DE, ROLE_DE))
    for w in mine:
        assert w in text, w
    for w in other:
        assert w not in text, w


def _items(block):
    """The quoted evidence, without the requirement each item answers."""
    out = [line.split("] ", 1)[1] for line in block.splitlines() if line.startswith("  - [")]  # letter
    return "\n".join(out + [line for line in block.splitlines() if line.startswith("      “")])  # CV


async def _seed(db, lang, record):
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from applire.models.user import User
    from tests.support.profile_factory import make_master_profile

    profile = make_master_profile(profile_json=_mapped())
    db.add(User(id=profile.user_id, email=f"r2-{uuid.uuid4().hex[:6]}@test.com"))
    job = JobAnalysis(id=uuid.uuid4(), raw_text_hash=uuid.uuid4().hex, **_job(lang))
    db.add_all([job, profile])
    await db.flush()
    db.add(GapAnalysis(job_analysis_id=job.id, profile_id=profile.id, user_id=profile.user_id,
                       match_score=60, keyword_ledger=LEDGER))
    row = record(job, profile)
    db.add(row)
    await db.commit()
    return job, profile, row


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["de", "en"])
async def test_SEAM_the_cv_writer_and_its_review_read_the_documents_wording(db, lang):  # noqa: F811
    import applire.services.cv as svc
    from applire.models.cv import GeneratedCV

    job, profile, cv = await _seed(db, lang, lambda j, p: GeneratedCV(
        job_analysis_id=j.id, profile_id=p.id, user_id=p.user_id, template="classic_german", document_language=lang,
        tailored_data={}, status="pending"))
    seen: dict = {"sources": []}

    async def writer(job_dict, prompt_profile, *a, **kw):
        seen["evidence"] = kw["vault_evidence_block"]
        seen["profile"], seen["fields"] = json.dumps(prompt_profile, ensure_ascii=False), kw["v2_fields_block"]
        # a model that copies the other language's wording
        return {"summary": "s", "skills": [], "work": [{"id": JOB, "role": ROLE_DE, "company": "Cargonaut GmbH", "bullets": ["b"]}],
                "education": [{"id": EDU, "degree": DE, "institution": "TU Musterstadt", "field": "Logistik"}]}

    async def loop(**kw):
        seen["sources"].append(str(kw.get("source") or ""))
        return kw["draft"]

    provider = MagicMock()
    provider.aparse_json = AsyncMock(return_value={"approved": True, "issues": []})
    provider.acomplete = AsyncMock(return_value="")
    with patch.object(svc, "AsyncSessionLocal") as sl, patch.object(svc, "get_provider", return_value=provider), \
            patch.object(svc, "_tailor_cv_with_fallback", side_effect=writer), \
            patch.object(svc, "review_and_refine", new=AsyncMock(side_effect=loop)), \
            patch.object(svc, "_html_to_pdf", new=AsyncMock(side_effect=RuntimeError("no browser in a unit test"))):
        sl.return_value.__aenter__.return_value = db
        await svc._render_cv_background(cv.id, job.id, profile.id, "classic_german")
    _only(lang, seen["profile"])
    _only(lang, seen["fields"])
    _only(lang, _items(seen["evidence"]))
    # a further role keeps its place, with its date (T-6)
    view = json.loads(seen["profile"])["work_experience"][0]
    assert view["role_aliases"] == [LATER] and view["dated_role_aliases"][0]["since"].startswith("2021-08")
    assert LATER in seen["fields"]
    # the person's own wording is a name to copy, never a title to translate
    assert "recorded in one form only" not in seen["fields"]
    assert seen["sources"]
    # the profile in front of the source; the posting's own terms follow it
    _only(lang, json.dumps(json.JSONDecoder().raw_decode(seen["sources"][0])[0], ensure_ascii=False))


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["de", "en"])
async def test_SEAM_the_letter_writer_and_its_review_read_the_documents_wording(db, lang, monkeypatch):  # noqa: F811
    import applire.services.cover_letter as svc
    from applire.models.cover_letter import CoverLetterStatus, GeneratedCoverLetter

    monkeypatch.delenv("LETTER_PIPELINE", raising=False)
    job, _p, cl = await _seed(db, lang, lambda j, p: GeneratedCoverLetter(
        job_analysis_id=j.id, profile_id=p.id, template="classic_german", letter_data={}, pre_gen_inputs={},
        document_language=lang, status=CoverLetterStatus.pending.value))
    seen: dict = {"sources": []}

    def prompt(**kw):
        seen["writer"] = kw
        return "PROMPT"

    async def loop(**kw):
        seen["sources"].append(str(kw.get("source") or ""))
        return kw["draft"]

    async def refresh(gap, profile_json, db_, *, seam, provider=None, job=None):
        return LEDGER

    provider = MagicMock()
    provider.aparse_json = AsyncMock(return_value={"body": {"paragraphs": ["a", "b", "c"]}})
    with patch.object(svc, "AsyncSessionLocal") as sl, patch.object(svc, "get_provider", return_value=provider), \
            patch.object(svc, "build_cover_letter_prompt", side_effect=prompt), \
            patch.object(svc, "review_and_refine", new=AsyncMock(side_effect=loop)), \
            patch("applire.services.keyword_ledger.refresh_persist_and_rescore", new=refresh), \
            patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(side_effect=RuntimeError("no browser"))):
        sl.return_value.__aenter__.return_value = db
        await svc._render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=job.id)
    _only(lang, json.dumps(seen["writer"]["cv_data"], ensure_ascii=False))
    _only(lang, _items(seen["writer"]["vault_evidence_block"]))
    # the title's other wording is not offered as a recorded form, the further role is
    forms = seen["writer"]["recorded_name_forms_block"]
    mine, other = (ROLE_DE, ROLE_EN) if lang == "de" else (ROLE_EN, ROLE_DE)
    assert f'"{mine}" | "{LATER}"' in forms and other not in forms and DE not in forms and EN not in forms
    source = seen["sources"][0]
    profile_view = json.JSONDecoder().raw_decode(source)[0]["profile"]
    _only(lang, json.dumps(profile_view, ensure_ascii=False))
