# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The synthetic application of the #894 tests: a profile with six certificates, an
English posting, and the CV background task on a scripted certificate call."""
from __future__ import annotations

import re
import uuid
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from tests.support.profile_factory import HARNESS_USER_ID
from tests.support.r2_profile_doors import EDU, JOB, _profile

NAMES = {
    "fork": ("Staplerschein", "2015"), "adr": ("Gefahrgutbeauftragte", "2020"),
    "cscp": ("Certified Supply Chain Professional", "2023"), "aid": ("Ersthelferin im Betrieb", "2021"),
    "excel": ("Excel für Fortgeschrittene", "2016"), "fire": ("Brandschutzhelferin", "2019"),
}
ID = {k: f"8000000{i}-0000-4000-8000-000000000000" for i, k in enumerate(NAMES)}
KEY = {v: k for k, v in ID.items()}
ADR_EN = "Dangerous Goods Safety Adviser"
POSTING = "Warehouse lead wanted. You hold a forklift licence and know dangerous goods rules."

#: The scripted judgement: verdict, the posting's words, the name's language.
VERDICTS = {
    "fork": ("asked", "a forklift licence", "de"), "adr": ("fits", "", "de"), "cscp": ("fits", "", "en"),
    "aid": ("other", "", "de"), "excel": ("other", "", "de"), "fire": ("other", "", "de"),
}


def profile_with(*keys: str, **over) -> dict:
    certs = [{"id": ID[k], "name": NAMES[k][0], "date_obtained": NAMES[k][1]} for k in keys or NAMES]
    for c in certs:
        if c["id"] == ID["adr"]:
            c["names_by_language"] = {"name": {"en": ADR_EN}}
    return _profile(certifications=certs, **over)


class CertificateProvider:
    """Answers the certificate call by name; every other call approves."""

    def __init__(self, verdicts=None, *, raises=None, reply=None):
        self.verdicts, self.raises, self.reply = verdicts or VERDICTS, raises, reply
        self.prompts: list[str] = []

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.certificate_choice import CERTIFICATE_CHOICE_SYSTEM_PROMPT

        if system != CERTIFICATE_CHOICE_SYSTEM_PROMPT:
            return {"approved": True, "issues": []}
        self.prompts.append(prompt)
        if self.raises:
            raise self.raises
        if self.reply is not None:
            return self.reply
        by_name = {n: k for k, (n, _y) in NAMES.items()}
        rows = []
        for handle, name in re.findall(r'"id": "(C\d+)",\s+"name": "([^"]+)"', prompt):
            verdict, words, language = self.verdicts[by_name[name]]
            rows.append({"id": handle, "verdict": verdict, "posting": words, "language": language,
                         "name": "An invented title"})
        return {"certificates": rows}

    async def acomplete(self, prompt, **kw):
        return ""


async def seed(db, profile_json: dict, *, ledger=(), pins=()):
    """User, profile, posting, comparison and application; returns the ids the doors take."""
    from applire.models.application import Application
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from applire.models.user import User
    from tests.support.profile_factory import make_master_profile

    profile = make_master_profile(profile_json=profile_json)
    if (await db.execute(select(User).where(User.id == HARNESS_USER_ID))).scalar_one_or_none() is None:
        db.add(User(id=HARNESS_USER_ID, email=f"r2-{uuid.uuid4().hex[:6]}@test.com"))
    job = JobAnalysis(
        id=uuid.uuid4(), raw_text_hash=uuid.uuid4().hex, raw_text=POSTING, role_title="Warehouse Lead",
        company_name="Nordfracht AG", required_skills=[], nice_to_have_skills=[], keywords=[], seniority_level="",
        company_culture_signals=[], language_requirement="", jd_language="en")
    db.add_all([job, profile])
    await db.flush()
    db.add(GapAnalysis(job_analysis_id=job.id, profile_id=profile.id, user_id=profile.user_id, match_score=60,
                       keyword_ledger=list(ledger)))
    app = Application(user_id=profile.user_id, job_analysis_id=job.id, pinned_facts=list(pins) or None)
    db.add(app)
    await db.commit()
    return profile, job, app


async def generate(db, profile, job, provider, *, lang="en", loop=None, pages=2):
    """One CV through the real background task; the writer and the render are scripted."""
    import applire.services.cv as svc
    from applire.models.cv import GeneratedCV

    cv = GeneratedCV(job_analysis_id=job.id, profile_id=profile.id, user_id=profile.user_id, template="classic_german",
                     document_language=lang, tailored_data={}, status="pending")
    db.add(cv)
    await db.commit()

    async def writer(*a, **kw):
        return {"summary": "s", "skills": [],
                "work": [{"id": JOB, "role": "Leiterin Logistik", "company": "Cargonaut GmbH", "bullets": ["b"]}],
                "education": [{"id": EDU, "degree": "x", "institution": "TU Musterstadt", "field": "Logistik"}]}

    async def refine(**kw):
        if loop:
            loop.append(str(kw.get("source") or ""))
        return kw["draft"]

    with patch.object(svc, "AsyncSessionLocal") as sl, patch.object(svc, "get_provider", return_value=provider), \
            patch.object(svc, "_tailor_cv_with_fallback", side_effect=writer), \
            patch.object(svc, "review_and_refine", new=AsyncMock(side_effect=refine)), render(pages):
        sl.return_value.__aenter__.return_value = db
        await svc._render_cv_background(cv.id, job.id, profile.id, "classic_german", user_id=profile.user_id)
    await db.refresh(cv)
    assert cv.status == "ready", cv.error_message
    return cv


def render(pages):
    """No browser: every render measures ``pages`` (a number, or a function of the HTML)."""
    import contextlib

    import applire.services.ats_audit as ats
    import applire.services.cv as svc

    async def pdf(html, **_kw):
        return html

    stack = contextlib.ExitStack()
    stack.enter_context(patch.object(svc, "_html_to_pdf", new=pdf))
    stack.enter_context(patch.object(
        ats, "extract_text_and_pages", new=lambda html: ("", pages(html) if callable(pages) else pages)))
    return stack


def printed(cv) -> list[str]:
    return [KEY[c["id"]] for c in cv.tailored_data["certifications"]]


def pin(key: str, **over) -> dict:
    return {"pin_id": str(uuid.uuid4()), "entry_type": "certification", "entry_id": ID[key], "quote": NAMES[key][0],
            "targets": ["cv", "letter"], **over}


def no_audit():
    """The panel's acts without the model audit (its own tests cover it)."""
    import applire.services.cv as svc

    return patch.object(svc, "_update_ats_report", new=AsyncMock())


