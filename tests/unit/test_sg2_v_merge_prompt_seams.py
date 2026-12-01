# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""Sorbet security-and-gate-2, wave 3: the merge prompt as shipped (the old text
plus the wave-3 sentences) and the merge input without the gap label reach the
model at every call site.

One seam test per call site of the merge (``reconcile``): the interview turn,
the testimony door, the agent's claims door, and the document import. Each runs
the real bridge against SQLite with a provider double that records what the
model would have been sent, and asserts:

* the system prompt is ``RECONCILE_SYSTEM_PROMPT``, carrying the wave-3
  sentences (#860 owner, #861 summary, placement);
* the rendered NEW INFORMATION carries no ``"gap"`` key and not the label's
  text (item 5: the label named skills the answer never named, old 15 vs 4 in
  the replay of 10 captured turns), while the answer itself is there;
* on the interview turn the label still reaches the code that reads it (the
  stance guards' turn context), so dropping it from the view drops nothing else.

Synthetic persona only.
"""
import json
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from tests.support.profile_factory import HARNESS_USER_ID, make_master_profile  # noqa: E402

W = "45555555-5555-4555-8555-555555555555"
LABEL = "Qualitätsmanagement nach Branchenstandard"
ANSWER = "Bei Acme habe ich die internen Audits nach ISO 9001 jedes Jahr geleitet."
MARK = "NEW INFORMATION to reconcile into the profile:\n"


@pytest_asyncio.fixture
async def db():
    import importlib
    import pkgutil

    import applire.models  # noqa: F401

    for _m in pkgutil.iter_modules(applire.models.__path__):
        importlib.import_module(f"applire.models.{_m.name}")
    from applire.db.session import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _seed(db):
    record = make_master_profile(profile_json={
        "personal_info": {"name": "Mara Test", "email": "mara@example.de"},
        "professional_summary": {"de": "Qualitätsleiterin mit zehn Jahren Erfahrung."},
        "skills": [{"name": "Python", "category": "technical"}],
        "work_experience": [{"id": W, "company": "Acme GmbH", "role": "Quality Lead",
                             "start_date": "2020-01", "responsibilities": ["Lieferantenaudits geplant."]}],
    })
    db.add(record)
    await db.commit()
    return record


class _Recorder:
    """Records every merge call; replies with an empty batch."""

    def __init__(self):
        self.merge: list[tuple[str, str | None]] = []

    async def aparse_json(self, prompt, system=None, **kw):
        from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

        if system == RECONCILE_SYSTEM_PROMPT:
            self.merge.append((prompt, system))
        return {"ops": [], "ambiguities": [], "denials": [], "empty_reason": "nothing_actionable"}

    async def acomplete(self, prompt, **kw):
        raise AssertionError("unexpected acomplete call")


def _the_one_merge_call(provider) -> dict | str:
    from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

    assert len(provider.merge) == 1, provider.merge
    prompt, system = provider.merge[0]
    assert system is RECONCILE_SYSTEM_PROMPT or system == RECONCILE_SYSTEM_PROMPT
    flat = " ".join(system.split())
    assert "A bullet keeps WHOSE the fact is." in flat  # #860
    assert "also when the profile's slot is already filled" in flat  # #861
    assert '"earlier_placements" lists statements the person was asked to place before' in flat
    body = prompt.split(MARK, 1)[1].rsplit("\n\nEmit the JSON op batch now", 1)[0]
    return json.loads(body)


@pytest.mark.asyncio
async def test_the_interview_turn_sends_the_new_prompt_and_no_gap_label(db, monkeypatch):
    from applire.services.profile.reconcile import interview_bridge
    from applire.services.profile.reconcile.interview_bridge import reconcile_interview_turn

    seen_turns = []
    real = interview_bridge.reconcile

    async def _spy(existing, new_info, *a, **kw):
        seen_turns.append(dict(new_info) if isinstance(new_info, dict) else new_info)
        return await real(existing, new_info, *a, **kw)

    monkeypatch.setattr(interview_bridge, "reconcile", _spy)
    record = await _seed(db)
    provider = _Recorder()
    await reconcile_interview_turn(
        db, profile_record=record, gap=LABEL, question="Wie hast du Audits durchgeführt?",
        answer=ANSWER, provider=provider, session_id="seam-w3",
    )
    ni = _the_one_merge_call(provider)
    assert ni["answer"] == ANSWER and "gap" not in ni
    assert LABEL not in provider.merge[0][0]
    # the code that reads the label (the stance guards) still gets it
    assert seen_turns and seen_turns[0].get("gap") == LABEL


@pytest.mark.asyncio
async def test_the_testimony_door_sends_the_new_prompt(db):
    from applire.services.profile.reconcile.testimony_bridge import submit_testimony

    await _seed(db)
    provider = _Recorder()
    await submit_testimony(ANSWER, db, provider, user_id=HARNESS_USER_ID)
    ni = _the_one_merge_call(provider)
    assert ni["answer"] == ANSWER and "gap" not in ni


@pytest.mark.asyncio
async def test_the_agent_claims_door_sends_the_new_prompt_and_no_gap_label(db):
    from applire.schemas.claims import ClaimItem, ClaimsSubmission
    from applire.services.profile.reconcile.agent_bridge import submit_agent_claims

    await _seed(db)
    provider = _Recorder()
    await submit_agent_claims(
        ClaimsSubmission(claims=[ClaimItem(statement=ANSWER, question="Wie hast du Audits durchgeführt?")]),
        None, db, provider, user_id=HARNESS_USER_ID,
    )
    ni = _the_one_merge_call(provider)
    assert ANSWER in json.dumps(ni, ensure_ascii=False) and "gap" not in ni


@pytest.mark.asyncio
async def test_the_document_import_sends_the_new_prompt(db):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.import_bridge import reconcile_import

    record = await _seed(db)
    existing = MasterProfileData.model_validate(record.profile_json)
    incoming = MasterProfileData.model_validate({
        "personal_info": {"name": "Mara Test"},
        "professional_summary": {"de": "Qualitätsleiterin, Schwerpunkt Lieferantenaudits."},
        "work_experience": [{"company": "Acme GmbH", "role": "Quality Lead", "start_date": "2020-01",
                             "responsibilities": ["Interne Audits nach ISO 9001 geleitet."]}],
    })
    provider = _Recorder()
    result = await reconcile_import(existing, incoming, "cv_upload", provider, "de")
    ni = _the_one_merge_call(provider)
    assert ni["work_experience"][0]["company"] == "Acme GmbH"
    # #861: the batch held no set_summary, the document's differing summary is asked anyway
    assert [(c.existing_value, c.incoming_value) for c in result.conflicts
            if c.section == "professional_summary"] == [
        ("Qualitätsleiterin mit zehn Jahren Erfahrung.", "Qualitätsleiterin, Schwerpunkt Lieferantenaudits."),
    ]
