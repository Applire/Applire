# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-103 "the call decides" at every door that audits a delivered document.

The real Oracle and the real statement call run. Only the provider is a double:
statement-check prompts are answered from a script, and every other model call goes
to the app's mock provider. Rendering is stubbed. The doors:

* the agent's ``render_document`` through ``mcp.call_tool`` (CV and letter);
* the web download of a generated CV (``_update_ats_report`` → ``get_cv_docx``);
* edit and re-check (``review_actions.reaudit``, including a re-check of unchanged
  content whose call failed);
* "Passt so" (``decide_open_points(keep=True)``);
* the agent's ``audit_document`` of a stored document.

At every door the new key ``statementNotBacked`` and its reason cross the real
response schema.
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse: the door signs its links
from test_mcp_render_document import _cv_patches, _db_cm, db  # noqa: E402,F401
from test_adr101_field_doors import _content, seeded  # noqa: E402,F401

HELD = "Ich habe den Betriebsrat in den Tarifverhandlungen vertreten"
REASON = "The profile names no team the candidate led."


class _Provider:
    """Statement-check calls answer from ``verdict_for``; every other call goes to
    the app's mock provider. ``"fail"`` raises (a provider error)."""

    model = "double"

    def __init__(self, verdict_for: dict[str, str] | None = None, default: str = "backed") -> None:
        from applire.providers.llm.mock import MockLLMProvider

        self.mock = MockLLMProvider()
        self.verdict_for = verdict_for or {}
        self.default = default
        self.asked: list[str] = []

    def __getattr__(self, name):
        return getattr(self.mock, name)

    async def aparse_json(self, prompt, *, system=None, **kw):
        from applire.prompts.statement_check import is_statement_check_system

        if not is_statement_check_system(system):
            return await self.mock.aparse_json(prompt, system=system, **kw)
        statement = prompt.split("STATEMENT", 1)[-1]
        verdict = next((v for k, v in self.verdict_for.items() if k in statement), self.default)
        self.asked.append(verdict)
        if verdict == "fail":
            raise RuntimeError("provider down")
        return {"analysis": REASON if verdict == "not_backed" else "ok", "verdict": verdict, "profile_entry": ""}


@pytest.fixture(autouse=True)
def _fresh_verdicts():
    from applire.services.oracle import statement_check as stc

    stc._CACHE.clear()
    yield
    stc._CACHE.clear()


def _with_held_bullet():
    content = _content(company="Nordlicht Logistik")
    content["work_history"][0]["bullets"] = content["work_history"][0]["bullets"] + [HELD]
    return content


async def _render(seeded, content, provider, kind="cv"):  # noqa: F811
    from applire.mcp.server import mcp

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p1, p2, p3, p4, \
         patch("applire.services.cv.get_provider", return_value=provider), \
         patch("applire.services.cover_letter.get_provider", return_value=provider), \
         patch("applire.services.cover_letter_pdf.render_pdf", new=AsyncMock(return_value=b"%PDF")), \
         patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v):
        out = await mcp.call_tool("render_document", {
            "document_kind": kind, "content": content, "job_id": str(seeded["job_id"]), "format": "pdf",
        })
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


def _held_claims(report):
    return [c for c in report["claims"] if c["verdict"].get("detail_key") == "statementNotBacked"]


# ── the agent's render ───────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_the_agent_cv_names_a_statement_the_call_does_not_back_and_is_served(seeded):  # noqa: F811
    result = await _render(seeded, _with_held_bullet(), _Provider({"Betriebsrat": "not_backed"}))
    assert result.get("html_url") and result["open_points"]["decided"] is False  # ADR-107: link beside the point
    assert result["open_points"]["tell_person_before_sending"] is True
    [held] = _held_claims(result["truthfulness_report"])
    v = held["verdict"]
    assert (v["verdict"], v["checker"], v["detail_params"]["reason"]) == ("unbacked", "statement_check", REASON)
    assert v["detail_params"]["statement_check_replies"] == "not_backed,not_backed,not_backed,not_backed,not_backed"
    plain = next(f["plain"] for f in result["open_points"]["findings"] if f["text"] == HELD)
    assert plain == f"“{HELD}” — Your profile does not back this statement as written. {REASON}"
    marked = result["untrusted_generated_content"]
    assert marked["kind"] == "generated_document"
    assert "truthfulness_report.claims[].verdict.detail_params.reason" in marked["fields"]


@pytest.mark.asyncio
async def test_a_single_not_backed_reply_is_not_a_point_on_the_agent_cv(seeded):  # noqa: F811
    class _Once(_Provider):
        async def aparse_json(self, prompt, *, system=None, **kw):
            from applire.prompts.statement_check import is_statement_check_system

            if is_statement_check_system(system) and "Betriebsrat" in prompt.split("STATEMENT", 1)[-1]:
                self.mine.append("x")
                v = "not_backed" if len(self.mine) == 1 else "backed"
                return {"analysis": REASON, "verdict": v, "profile_entry": ""}
            return await super().aparse_json(prompt, system=system, **kw)

    prov = _Once()
    prov.mine = []
    result = await _render(seeded, _with_held_bullet(), prov)
    assert len(prov.mine) == 5
    assert not _held_claims(result["truthfulness_report"])
    assert result.get("html_url"), result.get("open_points")
    assert "untrusted_generated_content" not in result


@pytest.mark.asyncio
async def test_an_unanswered_call_is_a_not_re_checked_point_on_the_agent_cv(seeded):  # noqa: F811
    result = await _render(seeded, _with_held_bullet(), _Provider({"Betriebsrat": "fail"}))
    assert result.get("html_url")
    assert result["open_points"]["tell_person_before_sending"] is True
    assert result["truthfulness_report"]["statement_check_unavailable"] == 1


@pytest.mark.asyncio
async def test_the_agent_letter_names_a_statement_the_call_does_not_back_and_is_served(seeded):  # noqa: F811
    letter = {"body": {"paragraphs": [
        "Seit 2020 entwickle ich bei Brückenbau Fintech Zahlungsdienste in Python und Go für unsere Partnerbanken.",
        HELD + ".",
        "Ich freue mich auf das Gespräch mit Ihnen.",
    ]}}
    result = await _render(seeded, letter, _Provider({"Betriebsrat": "not_backed"}), kind="cover_letter")
    assert result.get("html_url") and result["open_points"]["tell_person_before_sending"] is True
    [held] = _held_claims(result["truthfulness_report"])
    assert held["verdict"]["detail_params"]["reason"] == REASON


# ── "Passt so" and the agent's audit of the stored document ─────────────────

@pytest.mark.asyncio
async def test_passt_so_decides_an_open_statement(seeded):  # noqa: F811
    from applire.mcp.server import decide_open_points

    result = await _render(seeded, _with_held_bullet(), _Provider({"Betriebsrat": "not_backed"}))
    basis = result["open_points"]["basis"]
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])):
        out = await decide_open_points(cv_id=result["document_id"], keep=True, basis=basis)
    assert out["open_points"]["decided"] is True


@pytest.mark.asyncio
async def test_the_agents_audit_of_the_stored_cv_marks_the_reason(seeded):  # noqa: F811
    from applire.mcp.server import audit_document as mcp_audit
    from applire.models.cv import GeneratedCV

    prov = _Provider({"Betriebsrat": "not_backed"})
    result = await _render(seeded, _with_held_bullet(), prov)
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])):
        stored = await mcp_audit(document_id=result["document_id"])
    assert "claims[].verdict.detail_params.reason" in stored["untrusted_generated_content"]["fields"]
    row = await seeded["db"].get(GeneratedCV, uuid.UUID(result["document_id"]))
    row.truthfulness_report = None
    await seeded["db"].commit()
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])), \
         patch("applire.mcp.server.get_provider", return_value=prov):
        fresh = await mcp_audit(document_id=result["document_id"])
    assert _held_claims(fresh)[0]["verdict"]["detail_params"]["reason"] == REASON


# ── the web: delivered report, edit and re-check ────────────────────────────

async def _generated_cv(seeded, content):  # noqa: F811
    from sqlalchemy import select

    from applire.models.cv import GeneratedCV
    from applire.models.profile import MasterProfile

    db_ = seeded["db"]
    profile = (await db_.execute(select(MasterProfile))).scalars().first()
    record = GeneratedCV(
        id=uuid.uuid4(), job_analysis_id=seeded["job_id"], profile_id=profile.id, user_id=profile.user_id,
        status="ready", origin="pipeline", document_language="de", tailored_data=content,
    )
    db_.add(record)
    await db_.commit()
    return record


@pytest.mark.asyncio
async def test_the_web_download_is_served_with_the_point_and_a_re_check_after_an_edit_clears_it(seeded):  # noqa: F811
    from applire.services import cv as cv_svc
    from applire.services.review_actions import reaudit
    from applire.services import review_signals

    db_ = seeded["db"]
    record = await _generated_cv(seeded, _with_held_bullet())
    p1, p2, p3, p4 = _cv_patches(db_)
    with p2, p3, p4, patch("applire.services.cv.get_provider", return_value=_Provider({"Betriebsrat": "not_backed"})):
        await cv_svc._update_ats_report(record, db_)
    await db_.commit()
    assert _held_claims(record.truthfulness_report)
    assert review_signals.open_points_pending(record) is not None  # the person is told
    with p2, p3, p4, patch("applire.services.cv.get_cv_html", new=AsyncMock(return_value="<html></html>")):
        assert (await cv_svc.get_cv_docx(record.id, db_, user_id=record.user_id))[:2] == b"PK"  # ADR-107: served
    # the person edits the bullet out; the re-check runs the call on the new content
    record.tailored_data = _content(company="Nordlicht Logistik")
    with p2, p3, p4, patch("applire.services.cv.get_provider", return_value=_Provider({"Betriebsrat": "not_backed"})):
        await reaudit("cv", record, db_, user_id=record.user_id)
    assert not _held_claims(record.truthfulness_report)
    assert review_signals.open_points_pending(record) is None
    with p2, p3, p4, patch("applire.services.cv.get_cv_html", new=AsyncMock(return_value="<html></html>")):
        assert await cv_svc.get_cv_docx(record.id, db_, user_id=record.user_id)


@pytest.mark.asyncio
async def test_a_re_check_of_unchanged_content_whose_call_failed_is_a_not_re_checked_point(seeded):  # noqa: F811
    from applire.services import audit_state
    from applire.services.oracle import statement_check as stc
    from applire.services.review_actions import reaudit

    db_ = seeded["db"]
    record = await _generated_cv(seeded, _with_held_bullet())
    p1, p2, p3, p4 = _cv_patches(db_)
    with p2, p3, p4, patch("applire.services.cv.get_provider", return_value=_Provider()):
        await cv_svc_update(record, db_)
    stc._CACHE.clear()  # a restart: the stored verdict is not reused from memory
    with p2, p3, p4, patch("applire.services.cv.get_provider", return_value=_Provider({"Betriebsrat": "fail"})):
        await reaudit("cv", record, db_, user_id=record.user_id, keep_reports_on_failure=True)
    assert record.truthfulness_report["statement_check_unavailable"] == 1
    assert audit_state.unchecked(record) is not None


async def cv_svc_update(record, db_):
    from applire.services import cv as cv_svc

    await cv_svc._update_ats_report(record, db_)
    await db_.commit()
