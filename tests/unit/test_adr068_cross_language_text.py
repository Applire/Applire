# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

"""ADR-068 cl. 2a, the text attachment (RULING T-5).

A CV bullet, summary sentence or letter sentence that translates a profile line
is offered to the ``backing`` judge with its own position's units. The check is
grant-only, and an unanswered judgement leaves the audit incomplete (MD-G13).
The seam is switched on after the founder's false-grant measurement; each test
states the switch it needs, and the doors are tested switched on.
"""
from __future__ import annotations

import json
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))
sys.path.insert(0, str(Path(__file__).parent))

from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse: the door signs its links
import applire.services.oracle.audit as A  # noqa: E402
from applire.prompts.oracle_judgement import ORACLE_JUDGEMENT_SYSTEM_PROMPT  # noqa: E402
from applire.services.oracle import PLACEMENT_UNAVAILABLE, incomplete_reason  # noqa: E402
from test_oracle_entry_claims import _render_patches, db  # noqa: E402,F401

VAULT = {
    "personal_info": {"name": "Lena Beispiel", "email": "lena@example.org"},
    "professional_summary": "Leiterin Labor-IT mit zehn Jahren Erfahrung in der Integration von Labor- und Unternehmenssoftware.",
    "work_experience": [
        {
            "id": "w-vd", "company": "Veltrup Diagnostik GmbH", "role": "Leiterin Labor-IT",
            "start_date": "2019-01", "is_current": True,
            "achievements": [
                "Leitung der Labor-IT mit einem Team von sechs Mitarbeitenden an drei Standorten.",
                "Automatisierte End-to-End-Tests für alle Systemkopplungen aufgebaut, die vor jedem Release laufen.",
            ],
        },
        {
            "id": "w-hk", "company": "Hansekontor Logistik AG", "role": "Systemintegratorin",
            "start_date": "2015-01", "end_date": "2018-12",
            "achievements": ["Python- und SQL-Datenstrecken zwischen Lagerverwaltung und Buchhaltung entwickelt."],
        },
    ],
    "skills": [{"name": "Python", "status": "confirmed"}, {"name": "SQL", "status": "confirmed"}],
    "languages": [{"language": "Deutsch", "level": "Muttersprache"}, {"language": "Englisch", "level": "C1"}],
}

TEST_BULLET = "Built automated end-to-end tests for all system couplings, executed before every release."
CV = {
    "contact": {"name": "Lena Beispiel"},
    "summary": "",
    "skills": ["Python", "SQL"],
    "work_history": [
        {"id": "w-vd", "company": "Veltrup Diagnostik GmbH", "role": "Leiterin Labor-IT",
         "start_date": "2019-01", "end_date": "heute", "bullets": [TEST_BULLET]},
        {"id": "w-hk", "company": "Hansekontor Logistik AG", "role": "Systemintegratorin",
         "start_date": "2015-01", "end_date": "2018-12",
         "bullets": ["Developed Python and SQL data pipelines between warehouse management and accounting."]},
    ],
    "education": [], "certifications": [], "languages": [],
}


class Judge:
    """Answers each judgement item: ``answer`` is "grant" (quotes the first
    offered unit), "deny", "invented" (a quote no offered unit holds) or "raise"."""

    name = "fake"

    def __init__(self, answer: str = "grant"):
        self.answer, self.items = answer, []

    async def aparse_json(self, prompt, system=None, **kw):
        if system != ORACLE_JUDGEMENT_SYSTEM_PROMPT:
            return {}
        if self.answer == "raise":
            raise RuntimeError("provider down")
        out = []
        for block in prompt.split("\n\nITEM ")[0:]:
            m = re.search(r"(\d+) \(mode: (\w+)\):\nCLAIM: ([^\n]*)", block)
            if not m:
                continue
            units = re.findall(r"^  \[\d+\] (.*)$", block, re.M)
            self.items.append((m.group(2), m.group(3), units))
            if m.group(2) != "backing":
                out.append({"index": int(m.group(1)), "corresponds": "uncertain", "vault_quote": units[0] if units else ""})
                continue
            quote = units[0] if self.answer == "grant" else "steht so nirgends im Profil"
            out.append({"index": int(m.group(1)), "corresponds": self.answer != "deny", "vault_quote": quote})
        return {"items": out}

    def backing(self):
        return [i for i in self.items if i[0] == "backing"]


@pytest.fixture
def seam_on(monkeypatch):
    monkeypatch.setattr(A, "CROSS_LANGUAGE_TEXT_SEAM_ON", True)


def _row(report, text):
    claims = report.claims if hasattr(report, "claims") else report["claims"]
    for c in claims:
        claim, verdict = (c.claim, c.verdict) if hasattr(c, "claim") else (c["claim"], c["verdict"])
        if (claim.text if hasattr(claim, "text") else claim["text"]) == text:
            return verdict if isinstance(verdict, dict) else verdict.model_dump()
    raise AssertionError(text)


async def _audit(judge, *, data=CV, lang="en", vault=VAULT):
    return await A.audit_document("cv", vault, tailored_data=data, provider=judge, document_language=lang,
                                  entailment=False)


@pytest.fixture
def seam_off(monkeypatch):
    monkeypatch.setattr(A, "CROSS_LANGUAGE_TEXT_SEAM_ON", False)


def test_the_seam_ships_switched_on():
    assert A.CROSS_LANGUAGE_TEXT_SEAM_ON is True


@pytest.mark.asyncio
async def test_switched_off_a_translated_bullet_is_never_offered(seam_off):
    judge = Judge()
    rep = await _audit(judge)
    assert judge.backing() == []
    assert _row(rep, TEST_BULLET)["detail_key"] == "noCloseEvidence"


@pytest.mark.asyncio
async def test_a_translated_bullet_is_granted_on_its_own_positions_units(seam_on):
    judge = Judge()
    rep = await _audit(judge)
    v = _row(rep, TEST_BULLET)
    assert (v["verdict"], v["checker"], v["detail_key"]) == ("grounded", "cross_language_judgement", "crossLanguageEquivalent")
    offered = next(u for _m, c, u in judge.backing() if c == TEST_BULLET)
    assert offered and all("Python- und SQL" not in u for u in offered)  # never another position's unit
    assert all(len(u.split()) >= 3 for u in offered)  # role, employer and dates are labels, not evidence
    assert incomplete_reason(rep) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["deny", "invented"])
async def test_a_no_or_an_unverified_quote_keeps_the_honest_verdict(seam_on, answer):
    rep = await _audit(Judge(answer))
    assert _row(rep, TEST_BULLET)["verdict"] == "unverifiable"


@pytest.mark.asyncio
async def test_a_dropped_citation_or_an_outage_leaves_the_audit_incomplete(seam_on):
    for answer in ("invented", "raise"):
        rep = await _audit(Judge(answer))
        assert _row(rep, TEST_BULLET)["verdict"] == "unverifiable"
        assert incomplete_reason(rep) == PLACEMENT_UNAVAILABLE


@pytest.mark.asyncio
async def test_a_denied_judgement_is_a_complete_audit(seam_on):
    assert incomplete_reason(await _audit(Judge("deny"))) is None


@pytest.mark.asyncio
async def test_a_same_language_document_never_opens_the_seam(seam_on):
    judge = Judge()
    await _audit(judge, lang="de")
    assert judge.backing() == []


@pytest.mark.asyncio
async def test_a_count_the_offered_units_do_not_state_is_never_offered(seam_on):
    data = json.loads(json.dumps(CV))
    raised = "Managed laboratory IT with a team of twelve employees across three sites."
    data["work_history"][0]["bullets"] = [raised]
    judge = Judge()
    rep = await _audit(judge, data=data)
    assert all(c != raised for _m, c, _u in judge.backing())
    assert _row(rep, raised)["verdict"] != "grounded"


@pytest.mark.asyncio
async def test_a_summary_sentence_is_offered_the_whole_profile(seam_on):
    data = json.loads(json.dumps(CV))
    data["summary"] = "Many years spent joining lab and business software together."
    judge = Judge()
    await _audit(judge, data=data)
    offered = next(u for _m, c, u in judge.backing() if c.startswith("Many years"))
    assert any("Python- und SQL" in u for u in offered) and any("Leitung der Labor-IT" in u for u in offered)


# ── the doors ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [False, True], ids=["generation-loop", "delivered-report"])
async def test_door_cv_truth_audit(seam_on, fields):
    from applire.services.cv import _truth_audit

    with patch("applire.services.cv.get_provider", return_value=Judge()):
        rep = await _truth_audit(VAULT, CV, document_language="en", keyword_ledger=None, fields=fields)
    assert _row(rep, TEST_BULLET)["detail_key"] == "crossLanguageEquivalent"


@pytest.mark.asyncio
async def test_door_letter_truth_audit(seam_on):
    from applire.services.cover_letter import _letter_truth_audit

    sentence = "At Veltrup Diagnostik GmbH I set up automated release checks for every coupling between our systems."
    letter = {"greeting": "Dear Hiring Manager,", "body": {"paragraphs": [sentence]}, "closing": "Kind regards"}
    judge = Judge()
    with patch("applire.services.cover_letter.get_provider", return_value=judge):
        rep = await _letter_truth_audit(VAULT, letter, form_inputs=None, document_language="en")
    granted = [c for c in rep["claims"] if c["verdict"].get("detail_key") == "crossLanguageEquivalent"]
    assert granted and judge.backing()


@pytest_asyncio.fixture
async def seeded(db):  # noqa: F811
    from applire.models.job import JobAnalysis
    from tests.support.owners_3c import link_job
    from tests.support.profile_factory import make_master_profile

    job_id, profile_id = uuid.uuid4(), uuid.uuid4()
    db.add_all([
        JobAnalysis(
            id=job_id, raw_text_hash=f"xl-{job_id}", raw_text="Integration Lead Laboratory Systems",
            role_title="Integration Lead", required_skills=["Python"], nice_to_have_skills=[],
            keywords=["Python"], seniority_level="senior", company_culture_signals=[],
            language_requirement="en", jd_language="en",
        ),
        make_master_profile(
            id=profile_id, profile_json=VAULT,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ),
    ])
    await db.flush()
    await link_job(db, job_id)
    await db.commit()
    return {"db": db, "job_id": job_id, "profile_id": profile_id}


@pytest.mark.asyncio
async def test_door_agent_render_and_section_edit_reaudit(seam_on, seeded):
    from fastapi import BackgroundTasks

    from applire.services.cv import render_agent_cv
    from applire.services.cv_section_editor import patch_cv_section

    db = seeded["db"]
    p1, p2, p3 = _render_patches()
    with p1, p2, p3, patch("applire.services.cv.get_provider", return_value=Judge()):
        record = await render_agent_cv(json.loads(json.dumps(CV)), seeded["job_id"], db)
        assert _row(record.truthfulness_report, TEST_BULLET)["detail_key"] == "crossLanguageEquivalent"
        record.truthfulness_report = None
        await db.commit()
        bg = BackgroundTasks()
        await patch_cv_section(record.id, "introduction", "Leads laboratory IT.", False, db, bg)
        with patch("applire.services.cv.AsyncSessionLocal") as local:
            local.return_value.__aenter__.return_value = db
            await bg.tasks[0]()
    await db.refresh(record)
    assert _row(record.truthfulness_report, TEST_BULLET)["detail_key"] == "crossLanguageEquivalent"


@pytest.mark.asyncio
async def test_door_mcp_audit_document(seam_on, seeded):
    from applire.mcp.server import mcp
    from applire.models.cv import GeneratedCV

    db = seeded["db"]
    cv_id = uuid.uuid4()
    db.add(GeneratedCV(
        id=cv_id, job_analysis_id=seeded["job_id"], profile_id=seeded["profile_id"],
        tailored_data=CV, template="classic_german", status="ready", truthfulness_report=None,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        expires_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
    ))
    await db.commit()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=db)
    cm.__aexit__ = AsyncMock(return_value=False)
    with patch("applire.mcp.server.get_db", return_value=cm), \
         patch("applire.mcp.server.get_provider", return_value=Judge()):
        out = await mcp.call_tool("audit_document", {"document_id": str(cv_id)})
    blocks = out[0] if isinstance(out, tuple) else out
    assert _row(json.loads(blocks[0].text), TEST_BULLET)["detail_key"] == "crossLanguageEquivalent"


@pytest.mark.asyncio
@pytest.mark.parametrize("tail", ["\n      (position: Leiterin Labor-IT, Veltrup Diagnostik GmbH)", "\n      (pos", ""])
async def test_a_quote_that_copies_the_rendered_position_line_is_the_units_own_text(seam_on, tail):
    class Copying(Judge):
        async def aparse_json(self, prompt, system=None, **kw):
            out = await super().aparse_json(prompt, system=system, **kw)
            for it in out.get("items", []):
                if it.get("corresponds") is True:
                    it["vault_quote"] = "[3] " + it["vault_quote"] + tail
            return out

    rep = await _audit(Copying())
    assert _row(rep, TEST_BULLET)["detail_key"] == "crossLanguageEquivalent"
    assert incomplete_reason(rep) is None


@pytest.mark.asyncio
async def test_another_positions_statement_is_never_offered_and_cannot_be_cited(seam_on):
    """A fact (ids): Hansekontor's pipeline work printed under Veltrup is offered
    Veltrup's units only; a judge quoting Hansekontor's unit is a dropped citation."""
    moved = "Developed Python and SQL data pipelines between warehouse management and accounting."
    data = json.loads(json.dumps(CV))
    data["work_history"][0]["bullets"] = [moved]
    data["work_history"][1]["bullets"] = []
    foreign = VAULT["work_experience"][1]["achievements"][0]

    class Foreign(Judge):
        async def aparse_json(self, prompt, system=None, **kw):
            out = await super().aparse_json(prompt, system=system, **kw)
            for it in out.get("items", []):
                if it.get("corresponds") is True:
                    it["vault_quote"] = foreign
            return out

    judge = Foreign()
    rep = await _audit(judge, data=data)
    offered = [u for _m, c, u in judge.backing() if c == moved]
    assert offered and all(foreign not in u for u in offered[0])
    assert _row(rep, moved)["verdict"] != "grounded"


@pytest.mark.asyncio
async def test_a_cv_bullet_is_offered_its_own_entry_not_a_same_employer_sibling(seam_on):
    """A fact (ids, FIG-3): on a CV bullet the rendered entry is explicit, so the
    statement of an earlier role at the SAME company is not offered under the later
    one. Earlier role's statement under its own entry: offered and granted."""
    sibling = "Laborinformationssystem für die Mikrobiologie eingeführt und die Anwender geschult."
    vault = json.loads(json.dumps(VAULT))
    vault["work_experience"].insert(1, {
        "id": "w-vd0", "company": "Veltrup Diagnostik GmbH", "role": "Laborinformatikerin",
        "start_date": "2016-01", "end_date": "2018-12", "achievements": [sibling],
    })
    moved = "Introduced a laboratory information system for microbiology and trained its users."
    data = json.loads(json.dumps(CV))
    data["work_history"][0]["bullets"] = [moved]
    data["work_history"][1]["bullets"] = []
    class QuotesSibling(Judge):
        async def aparse_json(self, prompt, system=None, **kw):
            out = await super().aparse_json(prompt, system=system, **kw)
            for it in out.get("items", []):
                if it.get("corresponds") is True:
                    it["vault_quote"] = sibling
            return out

    judge = QuotesSibling()
    rep = await _audit(judge, data=data, vault=vault)
    assert all(sibling not in u for _m, c, us in judge.backing() if c == moved for u in us)
    assert _row(rep, moved)["verdict"] != "grounded"

    data["work_history"].insert(1, {"id": "w-vd0", "company": "Veltrup Diagnostik GmbH",
                                    "role": "Laborinformatikerin", "start_date": "2016-01",
                                    "end_date": "2018-12", "bullets": [moved]})
    data["work_history"][0]["bullets"] = []
    judge = Judge()
    rep = await _audit(judge, data=data, vault=vault)
    assert _row(rep, moved)["verdict"] == "grounded"
