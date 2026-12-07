# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers (WP-H): which limit in a letter the candidate stated.

* A limit the candidate stated in their own words is grounded wherever they said it: a
  form of the concept inside a DENIAL clause of any of their statements (also under
  another record's label). A concept named only in the rest of a statement (a strength
  that transfers) grounds nothing.
* A clause that denies one compound object ("IFRS financial statements") is grounded
  when a part of it is a limit they stated.
* A concept named after a clause's exception word ("beyond the MES project") is what
  the candidate did, not what the clause denies.
* A kept sentence denying what the person never stated is a ``letter.limit`` truth point
  that holds the download (v1 path; the v2 check already writes that key).

Synthetic persona; no real LLM."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))
sys.path.insert(0, str(Path(__file__).parent))

from applire.services.limit_grounding import ungrounded_limits  # noqa: E402

LEDGER = [
    {"concept": "IFRS", "surface_forms": ["IFRS", "International Financial Reporting Standards"], "status": "direct"},
    {"concept": "Financial statements", "surface_forms": ["Financial statements", "Jahresabschluss"], "status": "direct"},
    {"concept": "Projektcontrolling", "surface_forms": ["Projektcontrolling"], "status": "partial"},
    {"concept": "MES", "surface_forms": ["MES", "Manufacturing Execution System"], "status": "direct"},
    {"concept": "Investitionsplanung", "surface_forms": ["Investitionsplanung", "investment planning"], "status": "partial"},
    {"concept": "Konzernkonsolidierung", "surface_forms": ["Konzernkonsolidierung"], "status": "direct"},
]
#: The IFRS limit is stated inside the statement filed under another label.
DENIED = [
    {"concept": "US-GAAP", "statement": (
        "Konzernkonsolidierung mache ich seit 2021 im Werk Lahr. Zu IFRS: ich habe den "
        "Zertifikatskurs 2025 absolviert; IFRS-Abschlüsse in Hauptverantwortung habe ich "
        "nicht erstellt. Mit US-GAAP habe ich keine Erfahrung.")},
    {"concept": "eigene Investitionsplanung", "statement": (
        "Das MES-Projekt habe ich von der Auswahl bis zum Rollout geleitet. Eine eigene "
        "Investitionsplanung außerhalb davon habe ich nicht verantwortet.")},
]


def _concepts(*sentences: str) -> list[str]:
    return [f.concept for f in ungrounded_limits({"body": {"paragraphs": list(sentences)}}, LEDGER, DENIED)]


@pytest.mark.parametrize("sentence", [
    "IFRS-Abschlüsse in Hauptverantwortung habe ich nicht erstellt.",
    "Hauptverantwortlich erstellte IFRS-Abschlüsse habe ich nicht;",
    "Zu US-GAAP oder IFRS-Abschlüssen in Hauptverantwortung habe ich keine Erfahrung, doch ich bringe HGB mit.",
])
def test_a_limit_stated_under_another_records_label_is_grounded(sentence):
    assert _concepts(sentence) == []


def test_a_compound_whose_part_the_candidate_denied_is_grounded():
    assert _concepts("I have not prepared IFRS financial statements with primary responsibility.") == []


def test_a_compound_alone_is_not_grounded_by_its_partner():
    """Without the stated part, the compound's other concept is still a limit she never stated."""
    assert _concepts("I have not prepared financial statements on my own.") == ["Financial statements"]


def test_a_concept_named_after_the_exception_word_is_not_denied():
    assert _concepts(
        "I have not independently owned investment planning beyond this MES project, but I bring the rollout."
    ) == []


def test_a_strength_named_in_a_statement_grounds_nothing():
    """Konzernkonsolidierung is in the statement as what she does — never a denial."""
    assert _concepts("Konzernkonsolidierung habe ich nicht verantwortet.") == ["Konzernkonsolidierung"]


def test_a_short_form_is_read_as_a_whole_word():
    """"IT" sits inside "with": the clause denies Copilots, not IT."""
    ledger = LEDGER + [{"concept": "IT", "surface_forms": ["IT"], "status": "direct"}]
    body = {"body": {"paragraphs": ["I have no experience with Copilots, but I bring Python."]}}
    assert [f.concept for f in ungrounded_limits(body, ledger, DENIED)] == []
    body = {"body": {"paragraphs": ["I have no experience in IT, but I bring Python."]}}
    assert [f.concept for f in ungrounded_limits(body, ledger, DENIED)] == ["IT"]


def test_an_invented_limit_is_still_found():
    assert _concepts("Obwohl ich keine direkte Erfahrung mit Projektcontrolling habe, bringe ich Großprojekte mit.") == [
        "Projektcontrolling"]


# ── a kept invented limit holds (v1 settle) ──────────────────────────────────
from test_664_letter_limit_catch import _UNGROUNDED, _invoke, _measure, cl  # noqa: E402,F401
from test_cv_docx_endpoint import db  # noqa: E402,F401


@pytest.mark.asyncio
async def test_a_kept_invented_limit_is_a_truth_point_that_holds(db, cl):  # noqa: F811
    from applire.schemas.ats import ATSReport
    from applire.services import review_signals
    from applire.services.terminal_review_outcome import build_terminal_review_check

    draft = {"header": {"name": "Stefan Brandt"}, "recipient": {}, "signature": {},
             "body": {"paragraphs": [_UNGROUNDED]}}
    cl.letter_data = draft
    await db.commit()
    from applire.services.review_issues import ReviewSettle

    def approve(d):  # the terminal reviewer approves the draft it read
        captured[-1]["on_settle"](ReviewSettle(path="approved", approved=True, blocking_issues=(), minor_issues=(), rounds=1, settled=d, verdict_draft=d))
        return d

    captured: list = []
    result = await _invoke(db, cl, draft=draft, script=[approve], measures=[_measure(1)],
                           measured_seed=_measure(1), final_floor=False, condense_spent=True,
                           captured=captured)
    assert _UNGROUNDED in " ".join(cl.letter_data["body"]["paragraphs"]), "the cut would empty it: kept"
    check = build_terminal_review_check(result.outcome, document="letter").model_dump(mode="json", exclude_none=True)
    assert [(n["kind"], n["key"]) for n in check["notes"]] == [("code", "letter.limit")]
    assert check["notes"][0]["subjects"] == ["Qualitätsmanagement"]
    ats = {"version": 1, "document": "cover_letter", "passed": 0, "failed": 1, "not_applicable": 0,
           "checks": [check], "keywords": {"present": [], "missing": [], "present_unsupported": []}}
    stored = json.loads(json.dumps(ATSReport.model_validate(ats).model_dump(mode="json")))
    rec = SimpleNamespace(ats_report=stored, review_state=None, truthfulness_report=None,
                          origin="pipeline", audit_state=None)
    served = review_signals.open_points_check(rec)
    assert served is not None, (check["status"], check.get("details_key"), check.get("details_params"))
    assert served["details_params"]["count"] == 1


# ── a truth code fact holds on a clean verdict; advice does not ──────────────
from test_cv_docx_endpoint import client, ready_cv  # noqa: E402,F401
from test_dh1_reviewer_tags import _call  # noqa: E402


def _clean_with(*keys):
    from applire.services.terminal_review_outcome import TerminalNote, TerminalReviewOutcome

    return TerminalReviewOutcome(
        chain_id="letter_terminal_review", path="approved", approved=True, blocking_issues=(),
        minor_issues=(), rounds=1,
        notes=tuple(TerminalNote(kind="code", key=k, text=f"{k} fact", subjects=("Q",)) for k in keys),
    )


def _stored(outcome, document="cv") -> dict:
    from applire.schemas.ats import ATSReport
    from applire.services.terminal_review_outcome import build_terminal_review_check

    check = build_terminal_review_check(outcome).model_dump(mode="json", exclude_none=True)
    ats = {"version": 1, "document": document, "passed": 0, "failed": 1, "not_applicable": 0,
           "checks": [check], "keywords": {"present": [], "missing": [], "present_unsupported": []}}
    return json.loads(json.dumps(ATSReport.model_validate(ats).model_dump(mode="json")))


def _served(outcome):
    from applire.services import review_signals

    rec = SimpleNamespace(ats_report=_stored(outcome), review_state=None, truthfulness_report=None,
                          origin="pipeline", audit_state=None)
    return review_signals.open_points_check(rec)


@pytest.mark.parametrize("key", ["letter.limit", "letter.names", "cv.identifier_not_in_profile", "cv.some_new_check"])
def test_a_truth_code_fact_on_a_clean_verdict_holds(key):
    served = _served(_clean_with(key, "cv.page_length"))
    assert served is not None and served["details_key"] == "terminal-review-open"
    assert served["details_params"]["count"] == 1


def test_advice_code_facts_on_a_clean_verdict_still_do_not_hold():
    from applire.services.terminal_review_outcome import build_terminal_review_check

    o = _clean_with("cv.page_length", "cv.role_budget")
    assert build_terminal_review_check(o).details_key == "terminal-review-clean-code-open"
    assert _served(o) is None


@pytest.mark.asyncio
async def test_a_truth_code_fact_on_a_clean_verdict_is_a_point_on_every_door(client, db, ready_cv):  # noqa: F811
    from applire.services import review_signals

    ready_cv.ats_report = _stored(_clean_with("cv.identifier_not_in_profile"))
    await db.commit()
    r = await client.get(f"/api/cv/{ready_cv.id}/docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"  # ADR-107: served; the person is told
    await db.refresh(ready_cv)
    assert review_signals.open_points_count(review_signals.open_points_pending(ready_cv)) == 1
    status = json.loads((await _call(db, "get_cv_status", {"cv_id": str(ready_cv.id)}))[0].text)
    op = status["open_points"]
    assert op["count"] == 1 and op["decided"] is False
    await _call(db, "decide_open_points", {"cv_id": str(ready_cv.id), "keep": True, "basis": op["basis"]})
    assert (await client.get(f"/api/cv/{ready_cv.id}/docx")).status_code == 200
