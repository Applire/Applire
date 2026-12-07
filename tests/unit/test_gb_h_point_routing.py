# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers (WP-H): which open finding of the final review is a code fact,
how two class answers for one finding fold, and what the class call reads.

* A blocking issue is a code fact only when the producer that put it there says so
  (``ReviewSettle.check_keys`` → ``TerminalReviewOutcome.check_issues``). A reviewer's
  finding is the reviewer's whatever its first characters look like: it goes to the
  class call like every other finding, and a failed class call leaves it truth.
* The class fold compares findings in the review state's quote fold (case, spaces,
  quote marks, Unicode form): two spellings of one finding are one finding, and a
  disagreement between their classes is truth.
* With the profile given, the class call reads what the profile records.

Every hold is read through the real report schema (``ATSReport`` round trip) and on
both doors: the REST download and the agent's ``get_cv_status`` / ``decide_open_points``."""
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

from applire.schemas.ats import ATSReport  # noqa: E402
from applire.services import review_signals  # noqa: E402
from applire.services.point_class import classify_open_points  # noqa: E402
from applire.services.terminal_review_outcome import (  # noqa: E402
    CorrectionFacts,
    TerminalReviewOutcome,
    build_terminal_review_check,
    settle_to_outcome,
)
from test_cv_docx_endpoint import client, db, ready_cv  # noqa: E402,F401
from test_dh1_reviewer_tags import _call  # noqa: E402

#: A reviewer finding written as if it were a check's line, about a truth problem; the key
#: is on the advice list.
PREFIXED = "[cv.skill_spelling] The summary says 10 years at Siemens; the profile records 6 years at Nordwind."


class _Provider:
    def __init__(self, answer=None, exc=None):
        self.answer, self.exc, self.calls = answer, exc, []

    async def aparse_json(self, prompt, *, system=None, **kw):
        self.calls.append((prompt, system))
        if self.exc:
            raise self.exc
        return self.answer


def _cls(*classes):
    return _Provider({"classes": [{"index": i, "class": c} for i, c in enumerate(classes)]})


def _outcome(blocking, *, checks=(), path="cycle_detected", superseding=False, notes=()):
    return TerminalReviewOutcome(
        chain_id="cv_terminal_review", path=path, approved=False,
        blocking_issues=tuple(blocking), minor_issues=(), rounds=2, notes=tuple(notes),
        check_issues=tuple(checks),
        correction=CorrectionFacts(delivered_is_reviewed=True) if superseding else None,
    )


def _stored_report(outcome) -> dict:
    check = build_terminal_review_check(outcome).model_dump(mode="json", exclude_none=True)
    ats = {"version": 1, "document": "cv", "passed": 0, "failed": 1, "not_applicable": 0,
           "checks": [check], "keywords": {"present": [], "missing": [], "present_unsupported": []}}
    return json.loads(json.dumps(ATSReport.model_validate(ats).model_dump(mode="json")))


def _held(outcome) -> int:
    rec = SimpleNamespace(ats_report=_stored_report(outcome), review_state=None, truthfulness_report=None,
                          origin="pipeline", audit_state=None)
    served = review_signals.open_points_check(rec)
    return 0 if served is None else served["details_params"]["count"]


# ── a finding is routed by its producer ──────────────────────────────────────


@pytest.mark.asyncio
async def test_a_reviewer_finding_that_opens_with_a_check_key_goes_to_the_class_call():
    provider = _cls("truth")
    got = await classify_open_points(_outcome([PREFIXED]), document={"summary": "x"}, provider=provider)
    (prompt, _system), = provider.calls
    assert f"[0] {PREFIXED}" in prompt
    assert dict(got.point_tags) == {PREFIXED: "truth"}
    notes = build_terminal_review_check(got).notes
    assert [(n.kind, n.key, n.tag) for n in notes] == [("finding", None, "truth")]
    assert _held(got) == 1


@pytest.mark.asyncio
async def test_a_reviewer_finding_that_opens_with_a_check_key_holds_when_the_class_call_fails():
    got = await classify_open_points(
        _outcome([PREFIXED]), document=None, provider=_Provider(exc=RuntimeError("scripted")),
    )
    assert _held(got) == 1


@pytest.mark.asyncio
async def test_a_reviewer_finding_that_opens_with_a_check_key_is_advice_only_when_classed_so():
    got = await classify_open_points(_outcome([PREFIXED]), document=None, provider=_cls("form"))
    assert _held(got) == 0


@pytest.mark.asyncio
async def test_a_check_issue_the_producer_declares_stays_a_code_fact_and_skips_the_class_call():
    text = "[letter.page_length] The letter renders on 2 pages; the norm is 1."
    provider = _cls("truth")
    out = _outcome([text], checks=((text, "letter.page_length"),))
    assert await classify_open_points(out, document=None, provider=provider) is out
    assert provider.calls == []
    notes = build_terminal_review_check(out).notes
    assert [(n.kind, n.key, n.text) for n in notes] == [
        ("code", "letter.page_length", "The letter renders on 2 pages; the norm is 1.")
    ]
    assert _held(out) == 0  # a form key: advice


def test_the_producer_keys_cross_the_settle():
    from applire.services.review_issues import ReviewSettle

    text = "[letter.names] “Stripe” is not a recorded name."
    settle = ReviewSettle(path="review_only", approved=False, blocking_issues=(text,), minor_issues=(),
                          rounds=1, settled={}, check_keys=((text, "letter.names"),))
    outcome = settle_to_outcome(settle, chain_id="letter_terminal_review")
    assert outcome.check_issues == ((text, "letter.names"),)
    # and a fold keeps them
    other = _outcome(["A reviewer point."])
    assert (text, "letter.names") in outcome.worse_of(other).check_issues
    assert (text, "letter.names") in other.after(outcome).check_issues


@pytest.mark.asyncio
async def test_a_prefixed_reviewer_finding_is_a_point_on_every_door_until_the_person_decides(client, db, ready_cv):  # noqa: F811
    got = await classify_open_points(_outcome([PREFIXED]), document=None, provider=_cls("truth"))
    ready_cv.ats_report = _stored_report(got)
    await db.commit()
    r = await client.get(f"/api/cv/{ready_cv.id}/docx")
    assert r.status_code == 200 and r.content[:2] == b"PK"  # ADR-107: served; the person is told
    await db.refresh(ready_cv)
    assert review_signals.open_points_count(review_signals.open_points_pending(ready_cv)) == 1

    status = json.loads((await _call(db, "get_cv_status", {"cv_id": str(ready_cv.id)}))[0].text)
    op = status["open_points"]
    assert op["count"] == 1 and op["decided"] is False and not op.get("advice")
    assert status.get("html_url")  # ADR-107: the link is always given
    assert op["tell_person_before_sending"] is True

    await _call(db, "decide_open_points", {"cv_id": str(ready_cv.id), "keep": True, "basis": op["basis"]})
    r = await client.get(f"/api/cv/{ready_cv.id}/docx")
    assert r.status_code == 200


# ── the class fold compares the finding in its fold form ─────────────────────

VARIANTS = [
    ("The CV omits SAP PM.", "The CV omits SAP PM. "),
    ("The CV omits SAP PM.", "the cv omits sap pm."),
    ("The CV omits SAP PM.", "The CV  omits SAP PM."),
    ("The CV omits “SAP PM”.", 'The CV omits "SAP PM".'),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("earlier_text,later_text", VARIANTS)
@pytest.mark.parametrize("fold", ["worse_of", "after"])
async def test_a_spelling_variant_of_a_truth_finding_never_releases_it(earlier_text, later_text, fold):
    earlier = await classify_open_points(_outcome([earlier_text]), document=None, provider=_cls("truth"))
    later = await classify_open_points(_outcome([later_text], superseding=True), document=None,
                                       provider=_cls("coverage"))
    folded = later.worse_of(earlier) if fold == "worse_of" else later.after(earlier)
    assert _held(folded) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("earlier_text,later_text", VARIANTS)
async def test_a_spelling_variant_of_an_agreeing_advice_finding_stays_advice(earlier_text, later_text):
    earlier = await classify_open_points(_outcome([earlier_text]), document=None, provider=_cls("coverage"))
    later = await classify_open_points(_outcome([later_text], superseding=True), document=None,
                                       provider=_cls("coverage"))
    assert _held(later.after(earlier)) == 0
    assert _held(later.worse_of(earlier)) == 0


@pytest.mark.asyncio
async def test_two_advice_classes_that_disagree_fold_to_truth_as_ruled():
    """MD-G36: advice only when every class call agreed (coverage against form → truth)."""
    earlier = await classify_open_points(_outcome(["The CV omits SAP PM."]), document=None, provider=_cls("form"))
    later = await classify_open_points(_outcome(["the CV omits SAP PM."], superseding=True), document=None,
                                       provider=_cls("coverage"))
    assert _held(later.after(earlier)) == 1


def test_finding_notes_that_differ_in_spelling_and_class_are_one_truth_note():
    from applire.services.terminal_review_outcome import TerminalNote, _fold_notes

    a = TerminalNote(kind="finding", key="letter.post_condense", text="The list is long.", tag="form")
    b = TerminalNote(kind="finding", key="letter.post_condense", text="the list is long. ", tag="coverage")
    (only,) = _fold_notes((a,), (b,))
    assert only.tag == "truth"


# ── the class call reads what the profile records ────────────────────────────

PROFILE = {
    "work_experience": [{"role": "Backend Engineer", "company": "Nordwind Logistik GmbH", "start_date": "2021-03",
                         "end_date": None, "team_size": 4, "responsibilities": ["Own the CI pipelines."],
                         "achievements": ["Cut build time by 20 %."]}],
    "education": [{"degree": "B.Sc.", "field": "Informatik", "institution": "TU Dresden", "end_date": "2016"}],
    "certifications": [{"name": "AWS Solutions Architect", "issuing_organization": "AWS", "date_obtained": "2022"}],
    "languages": [{"language": "English", "level": "C1"}],
    "skills": [{"name": "Python", "proficiency": "expert"}],
    "metadata": {"denied_concepts": [{"concept": "Terraform"}]},
    "personal_info": {"name": "Dario Beispiel", "email": "dario@example.org"},
}


@pytest.mark.asyncio
async def test_with_the_profile_the_class_call_reads_its_record_and_the_surface_rule():
    from applire.prompts.point_class import POINT_CLASS_SYSTEM_PROMPT, POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT

    provider = _cls("truth")
    await classify_open_points(_outcome(["Make the CKA more visible."]), document={"summary": "x"},
                               provider=provider, profile=PROFILE)
    (prompt, system), = provider.calls
    assert system == POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT != POINT_CLASS_SYSTEM_PROMPT
    assert "surface a claim" in system
    record = prompt.split("CANDIDATE'S PROFILE", 1)[1].split("FINDINGS:", 1)[0]
    for fact in ("Backend Engineer, Nordwind Logistik GmbH, 2021-03 to present; team size 4",
                 "  - Cut build time by 20 %.", "Degree: B.Sc. Informatik, TU Dresden",
                 "Certification: AWS Solutions Architect, AWS, 2022", "Languages: English C1",
                 "Skills: Python (expert)", "do NOT have: Terraform"):
        assert fact in record, fact
    assert "dario@example.org" not in prompt and "Dario Beispiel" not in prompt
    assert prompt.index("DOCUMENT") < prompt.index("CANDIDATE'S PROFILE") < prompt.index("FINDINGS:")


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", [None, {}])
async def test_without_a_profile_the_class_call_is_the_shipped_one(profile):
    from applire.prompts.point_class import POINT_CLASS_SYSTEM_PROMPT

    provider = _cls("coverage")
    await classify_open_points(_outcome(["The CV omits SAP PM."]), document={"summary": "x"},
                               provider=provider, profile=profile)
    (prompt, system), = provider.calls
    assert system == POINT_CLASS_SYSTEM_PROMPT and "CANDIDATE'S PROFILE" not in prompt


def test_a_large_profile_record_is_cut_at_a_line_and_says_so():
    from applire.prompts.point_class import _RECORD_MAX_CHARS, render_profile_record

    big = {"work_experience": [{"role": f"Role {i}", "company": "X", "achievements": ["a" * 300]} for i in range(80)]}
    out = render_profile_record(big)
    assert len(out) <= _RECORD_MAX_CHARS + 60 and out.endswith("(… the profile records more; not shown)")


@pytest.mark.asyncio
async def test_an_agreeing_class_recorded_under_another_spelling_is_read_for_the_shipped_text():
    """The fold keeps the first spelling it saw; the card reads the class for the text it
    shows in fold form, so agreeing advice is not turned into a point by a spelling."""
    import dataclasses

    out = dataclasses.replace(_outcome(["The CV omits SAP PM."]), point_tags=(("the cv  omits sap pm.", "coverage"),))
    got = await classify_open_points(out, document=None, provider=_cls("coverage"))
    assert [t for t, _ in got.point_tags] == ["the cv  omits sap pm."]
    assert _held(got) == 0
