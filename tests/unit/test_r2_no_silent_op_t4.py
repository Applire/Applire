# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#895 — a line for a degree that the model sends as one string is added, and no
reconciler op ends without a write or a receipt, on every door and in both languages."""
from __future__ import annotations

import pytest

from applire.schemas.profile import MasterProfileData
from applire.services.profile.reconcile.apply import apply_ops
from applire.services.profile.reconcile.engine import _bullet_fields_as_add_bullets, _parse_ops
from tests.support.r2_profile_doors import (  # noqa: F401
    DE, EDU, JOB, Provider, _entry, _import, _mcp, _profile, _seed, _vault, db,
)

LINES = ["Masterarbeit auf Englisch über Lagerstandorte", "Semester abroad in Leeds"]
CERT = "74444444-4444-4444-8444-444444444444"


def _held(**edu) -> MasterProfileData:
    pj = _profile()
    pj["education"][0].update(edu)
    pj["work_experience"][0].update({"location": "Bremen", "achievements": ["Lager neu aufgebaut"]})
    pj["publications"] = [{"id": "p1", "title": "Lagerplanung", "venue": "Logistik heute", "co_authors": ["A. Muster"]}]
    pj["languages"] = [{"id": "l1", "language": "Englisch", "level": "C1"}]
    return MasterProfileData.model_validate(pj)


def _run(profile, *raw, source="cv_upload"):
    rejected: list[str] = []
    ops = _bullet_fields_as_add_bullets(_parse_ops(list(raw), rejected=rejected))
    assert not rejected
    return apply_ops(profile, ops, source)


# ── (a) one string is one item ───────────────────────────────────────────────

@pytest.mark.parametrize("line", LINES)
@pytest.mark.parametrize("held", [[], ["Tutorin für Statistik"]])
def test_a_single_string_is_added_to_the_degree(line, held):
    out = _run(_held(bullets=held), {"op": "set_field", "target": EDU, "field": "bullets", "value": line})
    assert out.profile.education[0].bullets == [*held, line]
    assert out.changes and not out.not_applied


@pytest.mark.parametrize("target,section,field", [
    (JOB, "work_experience", "achievements"), (JOB, "work_experience", "responsibilities"),
    (JOB, "work_experience", "technologies"), (EDU, "education", "relevant_coursework"),
    ("p1", "publications", "co_authors"),
])
def test_every_list_of_text_takes_a_string_and_keeps_what_it_held(target, section, field):
    profile = _held()
    before = list(getattr(getattr(profile, section)[0], field))
    out = _run(profile, {"op": "set_field", "target": target, "field": field, "value": "Operations Research"})
    assert getattr(getattr(out.profile, section)[0], field) == [*before, "Operations Research"]


@pytest.mark.parametrize("target,section,field", [
    (EDU, "education", "bullets"), (JOB, "work_experience", "achievements"),
])
def test_the_applier_reads_a_string_as_one_item_without_the_engine_too(target, section, field):
    from applire.services.profile.reconcile.ops import SetField

    out = apply_ops(_held(), [SetField(target=target, field=field, value="Neue Zeile")], "manual_edit")
    assert getattr(getattr(out.profile, section)[0], field)[-1] == "Neue Zeile"


@pytest.mark.parametrize("op", [
    {"op": "add_bullets", "target": JOB, "achievements": "Kosten gesenkt"},
    {"op": "upsert_education", "institution": "TU Musterstadt", "degree": DE, "bullets": "Kosten gesenkt"},
])
def test_an_op_with_a_string_for_a_list_is_not_dropped_whole(op):
    out = _run(_held(), op).profile
    assert "Kosten gesenkt" in [*out.work_experience[0].achievements, *out.education[0].bullets]


def test_a_repeated_line_is_neither_written_twice_nor_reported():
    out = _run(_held(bullets=[LINES[0]]), {"op": "set_field", "target": EDU, "field": "bullets", "value": LINES[0]})
    assert out.profile.education[0].bullets == [LINES[0]] and not out.changes and not out.not_applied


# ── (b) a write or a receipt ─────────────────────────────────────────────────

@pytest.mark.parametrize("op,reason,named", [
    ({"op": "set_field", "target": EDU, "field": "focus", "value": "Statistik"}, "op_rejected", "Statistik"),
    ({"op": "set_field", "target": JOB, "field": "team_size", "value": "ein paar"}, "op_rejected", "ein paar"),
    ({"op": "set_field", "target": JOB, "field": "location", "value": "Kiel"}, "field_populated", "Kiel"),
    ({"op": "set_personal_info", "field": "hobby", "value": "Segeln"}, "op_rejected", "Segeln"),
    ({"op": "flag_conflict", "target": JOB, "field": "end_date", "existing": "2020-01", "incoming": "später"},
     "op_rejected", "später"),
    ({"op": "flag_conflict", "target": EDU, "field": "grade", "existing": None, "incoming": "1,3"},
     "op_rejected", "1,3"),
    ({"op": "match_existing", "target": "nowhere", "incoming": "Statistik"}, "target_unresolved", "Statistik"),
    ({"op": "add_bullets", "target": EDU, "technologies": ["SAP"]}, "target_unresolved", "SAP"),
    ({"op": "upsert_work", "ref": "w1", "target": JOB, "company": "Cargonaut GmbH", "location": "Kiel"},
     "field_populated", "Kiel"),
    ({"op": "upsert_publication", "title": "Lagerplanung", "co_authors": ["B. Beispiel"]},
     "field_populated", "B. Beispiel"),
    ({"op": "upsert_certification", "name": "Fachkraft für Arbeitssicherheit"}, None, ""),
    ({"op": "upsert_language", "language": "English", "level": "C1"}, None, ""),
    ({"op": "upsert_work", "ref": "w1", "target": JOB, "company": "Cargonaut GmbH", "role": "Leiterin Logistik"},
     None, ""),
    ({"op": "set_field", "target": JOB, "field": "location", "value": "bremen"}, None, ""),
    ({"op": "set_field", "target": EDU, "field": "grade", "value": ""}, None, ""),
])
def test_an_op_that_wrote_nothing_says_so_unless_it_only_repeats(op, reason, named):
    out = _run(_held(), op, source="interview")
    assert not [c for c in out.changes] and not out.conflicts
    assert [i.reason for i in out.not_applied] == ([reason] if reason else [])
    if reason:
        assert named in out.not_applied[0].label


def test_the_last_and_the_first_op_of_a_batch_are_both_receipted():
    op = lambda place: {"op": "upsert_work", "ref": place, "target": JOB, "company": "Cargonaut GmbH", "location": place}
    out = _run(_held(), op("Kiel"), {"op": "set_field", "target": EDU, "field": "grade", "value": "1,3"}, op("Bonn"))
    assert [("Kiel" in i.label, "Bonn" in i.label) for i in out.not_applied] == [(True, False), (False, True)]
    assert out.profile.education[0].grade == "1,3"


# ── the doors ────────────────────────────────────────────────────────────────

LOST = {"op": "set_field", "target": JOB, "field": "location", "value": "Kiel"}


@pytest.mark.asyncio
@pytest.mark.parametrize("line", LINES)
async def test_the_import_adds_the_line(db, line):
    await _seed(db, _profile())
    await _import(db, Provider([{"op": "set_field", "target": EDU, "field": "bullets", "value": line}]))
    assert _entry(await _vault(db), "education", EDU)["bullets"] == [line]


@pytest.mark.asyncio
@pytest.mark.parametrize("batched", [False, True])
async def test_the_import_says_what_an_op_did_not_write(db, batched, monkeypatch):
    from applire.exceptions import LLMTruncatedError
    from applire.services.profile.reconcile import import_bridge

    if batched:
        real, seen = import_bridge.reconcile, []

        async def first_truncates(*a, **k):
            seen.append(1)
            if len(seen) == 1:
                raise LLMTruncatedError("cut")
            return await real(*a, **k)

        monkeypatch.setattr(import_bridge, "reconcile", first_truncates)
    pj = _profile()
    pj["work_experience"][0]["location"] = "Bremen"
    await _seed(db, pj)
    out = await _import(db, Provider([LOST]))
    mine = [i for i in out.not_applied if i.reason == "field_populated"]
    assert mine and "Kiel" in mine[0].label and out.merge_status == "partial"
    stored = (await _vault(db))["metadata"]["enrichment_history"][-1]["not_applied"]
    assert [i["reason"] for i in stored].count("field_populated") == len(mine)


@pytest.mark.asyncio
async def test_the_agent_and_the_testimony_door_say_it_too(db):
    pj = _profile()
    pj["work_experience"][0]["location"] = "Bremen"
    await _seed(db, pj)
    out = await _mcp("submit_testimony", {"text": "Bei Cargonaut habe ich in Kiel gearbeitet."}, db, Provider([LOST]))
    assert [(i["reason"], "Kiel" in i["span"]) for i in out["not_applied"]] == [("not_written", True)]


def test_an_interview_turn_that_wrote_nothing_is_still_told_so():
    from applire.services.profile.reconcile.interview_bridge import no_write_receipt_of

    items = _run(_held(), LOST, source="interview").not_applied
    assert no_write_receipt_of(items, nothing_else=True) == "no_write"
    assert no_write_receipt_of(items) is None


def test_the_prompt_names_the_op_for_a_new_line_on_a_stored_degree():
    from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT

    text = " ".join(RECONCILE_SYSTEM_PROMPT.split())
    assert "A new line for a degree the profile already holds: repeat its institution and degree here" in text
