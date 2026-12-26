# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared by tests/unit/test_859_*.py: a small profile, ledger rows, a stored comparison and a
provider that answers the new-evidence call."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from applire.services import ledger_new_evidence as ne

_WORK = "11111111-1111-1111-1111-111111111111"
_OLD = "Backend services built in Python."
_REAL = "Wrote the settlement service in Rust and ran it in production."
_TRAP = "Handed finished containers to the platform team, which runs them on Kubernetes."


def _profile(*bullets: str, skills=(), denied=()) -> dict:
    return {
        "personal_info": {"name": "Test Person", "email": "t@example.com", "location": "Berlin"},
        "professional_summary": {"en": "", "de": ""},
        "work_experience": [{
            "id": _WORK, "company": "Example GmbH", "role": "Software Engineer", "start_date": "2020-01",
            "end_date": None, "is_current": True, "responsibilities": [_OLD, *bullets],
            "achievements": [], "technologies": [],
        }],
        "education": [], "languages": [], "certifications": [],
        "skills": [{"name": s, "status": "confirmed"} for s in skills],
        "metadata": {"denied_concepts": [
            {"concept": d, "statement": f"I never used {d}.", "source": "interview", "date": "2026-12-01",
             "denial_level": "direct"} for d in denied]},
    }


def _row(concept: str, status: str = "gap", **kw) -> dict:
    return {"concept": concept, "surface_forms": [concept], "sources": ["required"], "fit_weight": 1.0,
            "status": status, "evidence": "", "claimable": status in ("direct", "partial"), **kw}


class _Provider:
    """Answers the new-evidence call: requirement -> (kind, a piece of the entry text)."""

    def __init__(self, verdicts=None, *, raises=None, reply=None, during=None):
        self.verdicts, self.raises, self.reply, self.during = verdicts or {}, raises, reply, during
        self.calls: list[tuple[list[dict], list[str]]] = []

    async def aparse_json(self, prompt, **kw):
        from applire.prompts.new_evidence import NEW_EVIDENCE_SYSTEM_PROMPT

        assert kw.get("system") == NEW_EVIDENCE_SYSTEM_PROMPT
        dec = json.JSONDecoder()
        entries = dec.raw_decode(prompt, prompt.index("["))[0]
        at = prompt.index("[", prompt.index("OPEN REQUIREMENTS"))
        reqs = dec.raw_decode(prompt, prompt.index('[\n "', at))[0]
        self.calls.append((entries, reqs))
        if self.during:
            await self.during()
        if self.raises:
            raise self.raises
        if self.reply is not None:
            return self.reply
        out = []
        for r in reqs:
            kind, text = self.verdicts.get(r, ("none", None))
            entry = next((e["id"] for e in entries if text and text in e["text"]), None)
            out.append({"requirement": r, "kind": kind, **({"entry": entry} if entry else {})})
        return {"verdicts": out}


class _TurnProvider(_Provider):
    """The new-evidence call as above; any other call is the gap classifier's denial check."""

    def __init__(self, verdicts=None, *, classifications=(), **kw):
        super().__init__(verdicts, **kw)
        self.classifications, self.other = list(classifications), []

    async def aparse_json(self, prompt, **kw):
        from applire.prompts.new_evidence import NEW_EVIDENCE_SYSTEM_PROMPT

        if kw.get("system") == NEW_EVIDENCE_SYSTEM_PROMPT:
            return await super().aparse_json(prompt, **kw)
        self.other.append(prompt)
        return {"classifications": self.classifications}


def new_evidence_reply(prompt, system, *, done=None):
    """What a provider double answers to the new-evidence call: "done" for a requirement an
    entry IS (a listed skill), or for those in *done* on the first entry. None for any other
    call."""
    from applire.prompts.new_evidence import NEW_EVIDENCE_SYSTEM_PROMPT

    if system != NEW_EVIDENCE_SYSTEM_PROMPT:
        return None
    dec = json.JSONDecoder()
    entries = dec.raw_decode(prompt, prompt.index("["))[0]
    reqs = dec.raw_decode(prompt, prompt.index('[\n "', prompt.index("OPEN REQUIREMENTS")))[0]
    by_text = {e["text"].casefold(): e["id"] for e in entries}
    hit = {r: by_text.get(r.casefold()) or (entries[0]["id"] if r in (done or ()) else None) for r in reqs}
    return {"verdicts": [{"requirement": r, "kind": "done" if e else "none", **({"entry": e} if e else {})}
                         for r, e in hit.items()]}


@pytest_asyncio.fixture
async def db():
    from applire.db.session import Base
    import applire.main  # noqa: F401 - every model is registered

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


_SEEN = object()


async def _seed(db, ledger, *, read=None, now=None, seen=_SEEN, **gap_kw):
    """A comparison that read *read*; the profile stands at *now*."""
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from tests.support.profile_factory import make_master_profile

    read = read or _profile()
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    job = JobAnalysis(id=uuid.uuid4(), raw_text_hash=uuid.uuid4().hex, raw_text="job", role_title="Engineer",
                      required_skills=[r["concept"] for r in ledger], nice_to_have_skills=[], keywords=[],
                      seniority_level="mid", company_culture_signals=[], language_requirement="en")
    profile = make_master_profile(id=uuid.uuid4(), profile_json=now or read, created_at=t, updated_at=t)
    gap = GapAnalysis(id=uuid.uuid4(), job_analysis_id=job.id, profile_id=profile.id, match_score=0.0,
                      critical_gaps=[], minor_gaps=[], strengths=[], keyword_gaps=[], category_a=[], category_b=[],
                      category_c=[], keyword_ledger=ledger, gap_clusters=[], requirement_breakdown=[], created_at=t,
                      evidence_seen=ne.evidence_fingerprints(read) if seen is _SEEN else seen, **gap_kw)
    db.add_all([job, profile, gap])
    await db.commit()
    return job, profile, gap


async def _stored(db, gap):
    await db.refresh(gap)
    return gap


def _status(ledger):
    return {r["concept"]: r["status"] for r in ledger}
