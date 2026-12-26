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
"""RULING F-2 (2026-12-26): the interview summary and the dossier's hint count and
name what the profile holds NOW, not what a turn once wrote."""
from __future__ import annotations

import copy
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

from test_890_closed_answers import (  # noqa: E402, F401 — db is a fixture
    _Q_API,
    _Q_BOTH,
    _Q_ONE,
    _door_patches,
    _provider,
    _start_fp,
    db,
)
from test_tf6_other_facts import _app  # noqa: E402

from applire.models.profile import authorized_profile_write  # noqa: E402
from applire.schemas.profile import (  # noqa: E402
    EnrichmentRecord,
    FieldChange,
    MasterProfileData,
    ProfileMetadata,
    SignatureStory,
    WorkEntry,
)
from applire.services.profile.receipts import summarize_session_receipts  # noqa: E402
from applire.services.profile_freshness import profile_updated_since  # noqa: E402


class _Doors:
    """The real routes of one person: session, summary, withdrawal."""

    def __init__(self, ac, sid):
        self.ac, self.base, self.sid = ac, f"/api/session/{sid}", sid

    async def click(self, answer="does_not_apply"):
        r = await self.ac.post(f"{self.base}/message", json={"closed_answer": answer})
        assert r.status_code == 200, r.text
        return r.json()

    async def back(self, concept):
        r = await self.ac.post(f"{self.base}/take-back-no", json={"concept": concept})
        assert r.status_code == 200, r.text
        return r.json()

    async def summary(self):
        r = await self.ac.get("/api/profile/changes/summary", params={"session_id": str(self.sid)})
        assert r.status_code == 200, r.text
        s = r.json()
        assert s["facts_total"] == len(s["facts"]) == sum(g["count"] for g in s["groups"])
        return [f["text"] for f in s["facts"]]


async def _doors(db, stack, *questions):  # noqa: F811
    from applire.routers import profile as profile_router

    job, profile, row, created, writer = await _start_fp(db, *questions)
    for p in _door_patches(writer):
        stack.enter_context(p)
    app = _app(db, _provider())
    app.include_router(profile_router.router)
    ac = await stack.enter_async_context(
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test"))
    return _Doors(ac, created.session_id), profile


@pytest_asyncio.fixture
async def stack():
    from contextlib import AsyncExitStack

    async with AsyncExitStack() as s:
        yield s


@pytest.mark.asyncio
async def test_a_no_taken_back_leaves_the_summary_and_the_answer_count(db, stack):  # noqa: F811
    doors, _ = await _doors(db, stack, _Q_ONE, _Q_API)
    await doors.click()
    assert await doors.summary() == ["Kubernetes"]
    await doors.back("Kubernetes")
    assert await doors.summary() == []
    # and given again when the question comes back
    await doors.click("skip")
    done = await doors.click()
    assert done["complete"] is True and done["questions_asked"] == 1
    assert await doors.summary() == ["Kubernetes"]
    # taken back after the end: the reopened summary follows
    await doors.back("Kubernetes")
    assert await doors.summary() == []


@pytest.mark.asyncio
async def test_a_question_taken_back_and_skipped_is_not_answered(db, stack):  # noqa: F811
    doors, _ = await _doors(db, stack, _Q_ONE, _Q_API)
    await doors.click()
    await doors.back("Kubernetes")
    await doors.click("skip")
    done = await doors.click("skip")
    assert done["complete"] is True and done["questions_asked"] == 0


@pytest.mark.asyncio
async def test_one_of_two_taken_back_the_other_is_named(db, stack):  # noqa: F811
    doors, _ = await _doors(db, stack, _Q_BOTH, _Q_API)
    await doors.click()
    assert await doors.summary() == ["Kubernetes", "Terraform"]
    await doors.back("Kubernetes")
    assert await doors.summary() == ["Terraform"]


@pytest.mark.asyncio
async def test_a_no_withdrawn_on_the_profile_page_is_gone_too(db, stack):  # noqa: F811
    from applire.services.interview.closed_answer_undo import _withdraw

    doors, profile = await _doors(db, stack, _Q_ONE, _Q_API)
    await doors.click()
    await db.refresh(profile)
    await _withdraw(db, profile, "Kubernetes")
    await db.commit()
    assert await doors.summary() == []


@pytest.mark.asyncio
async def test_an_answer_whose_entry_is_gone_is_not_a_new_entry(db, stack):  # noqa: F811
    """The same record, typed and then removed from the profile: a skill, a line."""
    doors, profile = await _doors(db, stack, _Q_ONE, _Q_API)
    now = datetime.now(timezone.utc)

    async def store(skills):
        await db.refresh(profile)
        pj = copy.deepcopy(profile.profile_json)
        pj["skills"] = skills
        pj["metadata"]["enrichment_history"] = [EnrichmentRecord(
            timestamp=now, source="interview", source_session_id=str(doors.sid),
            changes=[FieldChange(section="skills", field="name", action="added", new_value="Helm"),
                     FieldChange(section="skills", field="name", action="added", new_value="Python")],
        ).model_dump(mode="json")]
        with authorized_profile_write():
            profile.profile_json = pj
        await db.commit()

    await store([{"name": "Python"}, {"name": "Helm"}])
    assert await doors.summary() == ["Helm", "Python"]
    await store([{"name": "Python"}])
    assert await doors.summary() == ["Python"]


def _changes(*changes, **profile):
    return MasterProfileData(**profile, metadata=ProfileMetadata(enrichment_history=[EnrichmentRecord(
        timestamp=datetime.now(timezone.utc), source="interview", source_session_id="s", changes=list(changes))]))


def test_every_kind_is_looked_up_where_it_is_stored():
    entry = WorkEntry(company="Acme", role="Lead", responsibilities=["Ran the team."], team_size=14)
    story = SignatureStory(title="Set-up times", challenge="c", mechanism="m", outcome="o")
    kept = [
        FieldChange(section="work_experience", field="company", action="added", new_value="Acme", entity_id=entry.id),
        FieldChange(section="work_experience", field="responsibilities", action="merged",
                    new_value=["ran the team.", "Hired four."], entity_id=entry.id),
        FieldChange(section="work_experience", field="team_size", action="updated", new_value=14, entity_id=entry.id),
        FieldChange(section="signature_stories", field="title", action="added", new_value={"title": "Set-up times"}),
        FieldChange(section="signature_stories", field="title", action="added", new_value={"title": "Gone"}),
        FieldChange(section="work_experience", field="company", action="added", new_value="Other Ltd", entity_id="x"),
    ]
    s = summarize_session_receipts(_changes(*kept, work_experience=[entry], signature_stories=[story]), "s")
    assert [f.text for f in s.facts] == ["Lead @ Acme", "ran the team.", "14", "Set-up times"]
    assert [f.text for f in s.top] == ["Set-up times", "Lead @ Acme", "ran the team."]


# ── the dossier's hint and the document strips ───────────────────────────────


_CREATED = datetime(2026, 12, 26, 9, tzinfo=timezone.utc)


def _trail(*steps):
    return {"metadata": {"enrichment_history": [{
        "timestamp": (_CREATED + timedelta(hours=h)).isoformat(), "source": "interview",
        "changes": [{"section": "metadata", "field": "denied_concepts", "action": a,
                     ("old_value" if a == "removed" else "new_value"): "Kubernetes"}],
    } for h, a in steps]}}


@pytest.mark.parametrize("steps,behind", [
    ([(1, "added")], True),
    ([(1, "added"), (2, "removed")], False),
    ([(1, "added"), (2, "removed"), (3, "added")], True),
    ([(-1, "added"), (2, "removed")], True),
    ([(-1, "added"), (2, "removed"), (3, "added")], False),
])
def test_a_document_is_behind_only_when_the_limit_stands_differently(steps, behind):
    assert profile_updated_since(_CREATED, _trail(*steps)) is behind
