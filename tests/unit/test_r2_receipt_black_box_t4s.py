# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#895 — a not-applied item names the stored entry in a field of its own, and the
agent's import doors, which do not reveal the profile, leave it out."""
from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, patch

import pytest

from tests.support.mcp_door import mcp_signing_secret  # noqa: F401 — autouse
from tests.support.r2_profile_doors import (  # noqa: F401 — db is a fixture
    DE, EDU, EN, JOB, Provider, _import, _mcp, _profile, _seed, _vault, db,
)

ROLE, COMPANY = "Leiterin Logistik", "Cargonaut GmbH"
CERT, CERT_NAME = "74444444-4444-4444-8444-444444444444", "Fachkraft für Arbeitssicherheit"
STORED = [ROLE, COMPANY, DE, "TU Musterstadt", CERT_NAME, "Bremen"]
#: One op per handler that receipts with a stored entry at hand.
OPS = [
    {"op": "set_field", "target": JOB, "field": "location", "value": "Kiel"},
    {"op": "set_field", "target": EDU, "field": "focus", "value": "Statistik"},
    {"op": "set_field", "target": CERT, "field": "level", "value": "Stufe 2"},
    {"op": "flag_conflict", "target": EDU, "field": "grade", "existing": None, "incoming": "1,3"},
    {"op": "upsert_work", "ref": "w1", "target": JOB, "company": COMPANY, "location": "Rostock"},
    {"op": "match_existing", "target": "nowhere", "incoming": "Segeln"},
]
SAID = ["Kiel", "Statistik", "Stufe 2", "1,3", "Rostock", "Segeln"]


async def _merged(db):
    """A real import's result, with every op of ``OPS`` receipted."""
    pj = _profile()
    pj["work_experience"][0]["location"] = "Bremen"
    await _seed(db, pj)
    outcome = await _import(db, Provider(OPS))
    # the English degree of the document has a receipt of its own (R2-12), no op of ``OPS``
    items = [i for i in outcome.not_applied if i.reason != "no_op_carried_entry" and i.label != EN]
    assert len(items) == len(OPS) and sum(bool(i.entry_label) for i in items) == 5
    return items


@pytest.mark.asyncio
async def test_the_label_holds_only_what_the_document_said(db):
    items = await _merged(db)
    for item, said in zip(items, SAID):
        assert said in item.label and not any(s in item.label for s in STORED), item
    assert [i.entry_label for i in items[:3]] == [f"{ROLE} at {COMPANY}", f"{DE} — TU Musterstadt", CERT_NAME]


@pytest.mark.asyncio
async def test_import_cv_names_no_stored_role_company_or_degree(db):
    from datetime import datetime, timezone

    from applire.schemas.profile import MasterProfileData, ProfileImportResponse

    items, now = await _merged(db), datetime.now(timezone.utc)
    response = ProfileImportResponse(
        id=uuid.uuid4(), profile=MasterProfileData.model_validate(await _vault(db)), completeness=0.5,
        created_at=now, updated_at=now, merge_status="partial", not_applied=items,
    )
    with patch("applire.mcp.server.profile_svc.import_from_text", AsyncMock(return_value=response)), \
            patch("applire.mcp.server.get_storage"):
        out = await _mcp("import_cv", {"text": "Lebenslauf"}, db, Provider())
    blob = json.dumps(out, ensure_ascii=False)
    assert not [s for s in STORED if s in blob]
    assert all(s in blob for s in SAID)
    assert {frozenset(i) for i in out["not_applied"]} == {frozenset({"section", "label", "reason"})}


@pytest.mark.asyncio
async def test_resolve_held_merge_leaves_the_stored_entry_out_too(db):
    from applire.schemas.profile import StagedResolveResponse

    staged = uuid.uuid4()
    result = StagedResolveResponse(staged_id=staged, action="merge", not_applied=await _merged(db))
    with patch("applire.mcp.server.profile_svc.resolve_staged_extraction", AsyncMock(return_value=result)), \
            patch("applire.mcp.server._owned", AsyncMock()):
        out = await _mcp("resolve_held_merge", {"staged_id": str(staged), "decision": "merge"}, db, Provider())
    blob = json.dumps(out["not_applied"], ensure_ascii=False)
    assert len(out["not_applied"]) == len(OPS) and not [s for s in STORED if s in blob]


@pytest.mark.asyncio
async def test_the_persons_own_surfaces_name_the_entry(db):
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.health import assess_health

    await _merged(db)
    health = assess_health(MasterProfileData.model_validate(await _vault(db)))
    issue = next(i for i in health.issues if i.thread == "not_applied")
    assert f"{ROLE} at {COMPANY}: location = Kiel" in {
        f"{i.entry_label}: {i.label}" for i in issue.not_applied_items}
    assert any(COMPANY in label or DE in label for label in issue.not_applied_labels)

    out = await _mcp("submit_testimony", {"text": "Ich habe in Kiel gearbeitet."}, db, Provider(OPS[:1]))
    assert [i["span"] for i in out["not_applied"]] == [f"{ROLE} at {COMPANY}: location = Kiel"]
