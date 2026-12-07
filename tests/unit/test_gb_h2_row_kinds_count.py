# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gate-blockers, Lead H2 (delivery re-probe 2): the count of every row kind the review
card can show, pinned on both sides of the wire.

ADR-099 (amended 2026-11-26, "the one count as it is now defined"): the open-points
card counts its POINTS, and the undecided count the status answers carry (ADR-107: it
was the 409 ``open_points_undecided`` until DL-1, no door refuses now), the documents
list, the agent's ``open_points.count``, the download hint and the draft badge name
exactly that number. The review headline, the tab badge and the card's "n von m" add to it the rows
the person should look at that do not hold the download (cl. 3: class A and U rows).

This test builds one document per row kind through the producers and the registry
stamp, serves it through ``get_cv_ats_report`` / ``get_cover_letter_ats_report`` and
records the three server counts (list, ``http409`` = the undecided count, agent) next to the served response in
``frontend/lib/__tests__/fixtures/served-row-kinds.json``. The frontend half
(``review-row-kinds-count.test.ts``) reads THAT file and holds every surface of the
web against the server's number, row kind by row kind. The file fails when it no
longer equals what the server serves; ``APPLIRE_UPDATE_SERVED_FIXTURES=1`` rewrites it.
Personas synthetic."""
from __future__ import annotations

import copy
import json
import os
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.schemas.ats import ATSReport, ATSReportResponse  # noqa: E402
from applire.services import finding_registry, review_signals  # noqa: E402
from applire.services import review_state as rs  # noqa: E402
from applire.services.terminal_review_outcome import (  # noqa: E402
    TerminalNote,
    TerminalReviewOutcome,
    build_terminal_review_check,
)

_FIXTURE = (Path(__file__).parent.parent.parent / "frontend" / "lib" / "__tests__" / "fixtures"
            / "served-row-kinds.json")

UNBACKED_1 = "I led a team of 120 people at Nordhafen Logistik."
UNBACKED_2 = "I cut changeover time by 30 percent at Lindenau Fördertechnik."
GROUNDED = "I mentor two junior engineers."
TERM = "Maintenance"
F_TRUTH = "w1: the bullet claims a budget of 2 Mio EUR the profile never states."
F_COVER = "The CV does not show the posting's SAP PM requirement."
F_FORM = "The summary repeats the first bullet word for word."


def _claim(text, verdict, location="w1.b1"):
    return {"claim": {"text": text, "location": location, "kind": "sentence"},
            "verdict": {"verdict": verdict, "checker": "grounding"}}


def _truth(kind="cv", *, unbacked=0, unjudged=0):
    claims = [_claim(GROUNDED, "grounded", "summary"), _claim("I run weekly reviews.", "grounded", "w1.b2")]
    claims += [_claim(t, "unbacked", f"w{i + 1}.b1") for i, t in enumerate((UNBACKED_1, UNBACKED_2)[:unbacked])]
    counts = {k: 0 for k in ("grounded", "inflated", "misattributed", "unbacked", "unverifiable")}
    for c in claims:
        counts[c["verdict"]["verdict"]] += 1
    report = {"version": "2", "document_kind": kind, "claims": claims, "counts": counts}
    if unjudged:
        report["judgement_unavailable"] = unjudged
    finding_registry.annotate_truthfulness(report)
    return report


def _outcome(path, blocking=(), *, notes=(), tags=(), rounds=3, approved=False):
    return TerminalReviewOutcome(
        chain_id="cv_terminal_review", path=path, approved=approved, blocking_issues=tuple(blocking),
        minor_issues=(), rounds=rounds, notes=tuple(notes),
        plain_notes=tuple((b, b) for b in blocking), point_tags=tuple(tags))


# ADR-103: cv.skill_untied is a fact for the statement call; an identifier still holds.
_TRUTH_CODE = TerminalNote(kind="code", key="cv.identifier_not_in_profile", text="An identifier the profile never states …",
                           subjects=("ISO 9999",))
_ADVICE_CODE = TerminalNote(kind="code", key="cv.skills_cap", text="The skills list is over …", subjects=("S3",))
_CHANGES = [{"section_id": "work_experience[0]", "before": "Led the line.", "after": "Led the line team."},
            {"section_id": "summary", "before": "Engineer.", "after": "Maintenance engineer."}]


def _terminal(state):
    if state == "clean":
        return build_terminal_review_check(_outcome("approved", approved=True, rounds=1))
    if state == "not-run":
        return build_terminal_review_check(None)
    if state == "open":
        return build_terminal_review_check(_outcome(
            "cycle_detected", (F_TRUTH, F_COVER), notes=(_TRUTH_CODE, _ADVICE_CODE),
            tags=((F_TRUTH, "truth"), (F_COVER, "coverage"))))
    if state == "advice":
        return build_terminal_review_check(_outcome(
            "cycle_detected", (F_COVER, F_FORM), notes=(_ADVICE_CODE,),
            tags=((F_COVER, "coverage"), (F_FORM, "form"))))
    if state == "incomplete":
        return build_terminal_review_check(_outcome("reviewer_call_failed", ("Claim A is unsupported.",), rounds=2))
    if state == "unverified":
        return build_terminal_review_check(
            _outcome("exhausted", (F_TRUTH, F_COVER, F_FORM)), unreviewed_changes=_CHANGES)
    if state == "unverified-clean":
        return build_terminal_review_check(_outcome("exhausted", ()), unreviewed_changes=_CHANGES[:1])
    if state in ("review-only-unanchored", "review-only-one-anchored"):
        # GB-16 (Lead T) on the G-2 review-only verdict: a point whose words the anchor
        # check did not find in the delivered letter is shown and holds nothing.
        from applire.services.terminal_review_outcome import CorrectionFacts

        second = "The third paragraph claims a team of 30 the profile never records."
        found_first = state == "review-only-one-anchored"
        outcome = TerminalReviewOutcome(
            chain_id="letter_terminal_review", path="review_only", approved=False,
            blocking_issues=(F_TRUTH, second), minor_issues=(), rounds=1,
            plain_notes=((F_TRUTH, F_TRUTH), (second, second)),
            point_tags=((F_TRUTH, "truth"), (second, "truth")),
            anchor_facts=((F_TRUTH, "the second paragraph", found_first),
                          (second, "a team of 30", False)),
            correction=CorrectionFacts(delivered_is_reviewed=True))
        return build_terminal_review_check(outcome, document="cover_letter")
    if state in ("review-only-truth", "review-only-coverage", "review-only-minor"):
        # RULING G-2: the letter's review-only call read the delivered letter (settle path
        # ``review_only``, the measured identity fact says it is the delivered draft).
        from applire.services.terminal_review_outcome import CorrectionFacts

        findings = {"review-only-truth": ((F_TRUTH, "truth"),), "review-only-coverage": ((F_COVER, "coverage"),),
                    "review-only-minor": ()}[state]
        outcome = TerminalReviewOutcome(
            chain_id="letter_terminal_review", path="review_only" if findings else "minor_only",
            approved=not findings, blocking_issues=tuple(f for f, _ in findings),
            minor_issues=() if findings else (F_FORM,), rounds=1,
            plain_notes=tuple((f, f) for f, _ in findings), point_tags=findings,
            correction=CorrectionFacts(delivered_is_reviewed=True))
        return build_terminal_review_check(outcome, document="cover_letter")
    raise AssertionError(state)


_LANGUAGE = {"id": "document-language", "status": "fail", "details": "11 items are not in German.",
             "details_key": "document-language-mixed", "details_params": {"count": 11}}
_RESIDUE = {"id": "duplicate-bullets", "label": "Duplicate bullets", "status": "fail", "severity": "warning",
            "details": "bullets that state the same achievement twice: …", "details_key": "duplicate-bullets",
            "details_params": {"pairs": "„A“ ~ „A.“", "count": 1}}
_LETTER_LENGTH = {"id": "page-length", "status": "fail", "details": "The letter renders to 2 pages.",
                  "details_key": "page-length-letter", "details_params": {"pages": 2, "target": 1}}


def _report(kind, *, terminal="clean", extra=(), origin="pipeline", degradation=(), keywords=None,
            legacy=False):
    checks = [{"id": "contact-name", "status": "pass"},
              _terminal(terminal).model_dump(mode="json", exclude_none=True)]
    checks += [copy.deepcopy(c) for c in extra]
    raw = {"version": 1, "document": kind, "passed": 1, "failed": 0, "not_applicable": 0, "checks": checks,
           "keywords": keywords or {"present": [], "missing": [], "present_unsupported": []}}
    if legacy:
        stamped = raw  # a report persisted before the registry stamped classes
    else:
        stamped = finding_registry.apply_delivery(
            raw, review_degradation=list(degradation) if degradation is not None else None, origin=origin)
    return json.loads(json.dumps(ATSReport.model_validate(stamped).model_dump(mode="json")))


def _kinds():
    """Row kind → the document's stored rows. Each kind adds ONE row to a clean CV;
    two kinds combine rows the delivery re-probe met together."""
    kw_term = {"present": [], "missing": [], "present_unsupported": [TERM]}
    kw_employer = {"present": [], "missing": [], "present_unsupported": [TERM],
                   "present_unsupported_employer_sentence": [TERM]}
    kw_both = {"present": [], "missing": [], "present_unsupported": [TERM, "Instandhaltung"],
               "present_unsupported_employer_sentence": ["Instandhaltung"]}
    return {
        "clean": dict(),
        "agent-clean": dict(origin="agent", terminal="not-run", degradation=None),
        "truth-points-agent": dict(origin="agent", terminal="not-run", degradation=None, unbacked=2),
        "truth-points-agent+language": dict(origin="agent", terminal="not-run", degradation=None, unbacked=2,
                                            extra=(_LANGUAGE,)),
        "posting-term": dict(keywords=kw_term),
        "employer-sentence": dict(keywords=kw_employer),
        "posting-term+employer-sentence": dict(keywords=kw_both),
        "language": dict(extra=(_LANGUAGE,)),
        "language-agent": dict(origin="agent", terminal="not-run", degradation=None, extra=(_LANGUAGE,)),
        "open-card": dict(terminal="open"),
        "open-card+truth-points": dict(terminal="open", unbacked=2),
        "open-card-kept": dict(terminal="open", kept=True),
        "advice-only": dict(terminal="advice"),
        "incomplete": dict(terminal="incomplete"),
        "unverified": dict(terminal="unverified"),
        "unverified-clean": dict(terminal="unverified-clean"),
        "unverified+truth-points": dict(terminal="unverified", unbacked=2),
        "not-run": dict(terminal="not-run"),
        "residue-regenerate": dict(extra=(_RESIDUE,), degradation=None),
        "residue-regenerate-agent": dict(origin="agent", terminal="not-run", degradation=None, extra=(_RESIDUE,)),
        "legacy-failed-check": dict(extra=(_LANGUAGE,), legacy=True),
        "oracle-not-run": dict(truth=None),
        "oracle-partial": dict(unjudged=1),
        "ats-not-run": dict(ats=None),
        "letter-page-length": dict(doc="cover_letter", extra=(_LETTER_LENGTH,)),
        "letter-review-only-truth": dict(doc="cover_letter", terminal="review-only-truth"),
        "letter-review-only-coverage": dict(doc="cover_letter", terminal="review-only-coverage"),
        "letter-review-only-minor": dict(doc="cover_letter", terminal="review-only-minor"),
        "letter-review-only-unanchored": dict(doc="cover_letter", terminal="review-only-unanchored"),
        "letter-review-only-one-anchored": dict(doc="cover_letter", terminal="review-only-one-anchored"),
    }


def _record(spec: dict):
    spec = dict(spec)
    doc = spec.pop("doc", "cv")
    unbacked, unjudged, kept = spec.pop("unbacked", 0), spec.pop("unjudged", 0), spec.pop("kept", False)
    truth = spec.pop("truth", "default")
    ats = spec.pop("ats", "default")
    origin = spec.get("origin", "pipeline")
    rec = SimpleNamespace(
        id=uuid.UUID(int=0xC0FFEE), status="ready", origin=origin, review_state=None, audit_state=None,
        deleted_at=None,
        ats_report=_report(doc, **spec) if ats == "default" else ats,
        truthfulness_report=_truth(doc, unbacked=unbacked, unjudged=unjudged) if truth == "default" else truth,
    )
    if doc == "cover_letter":
        rec.letter_data = {"body": {"paragraphs": ["x"]}}
    if kept:
        check = review_signals.open_points_check(rec)
        rec.review_state = rs.with_decision(rs.load_state(None), review_signals.TERMINAL_REVIEW_KEY, "kept",
                                            "kept", at="2026-11-29T00:00:00+00:00",
                                            basis=review_signals.decision_basis(check), with_basis=True)
    return doc, rec


def _server_counts(rec) -> dict:
    from applire.mcp.server import _open_points_envelope
    from applire.services.documents import _open_points

    # ADR-107: no 409 exists; the key ``http409`` stays in the fixture (the frontend's type
    # reads it) and carries the undecided count the status answers and notices name.
    pending = review_signals.open_points_pending(rec)
    held = review_signals.open_points_count(pending) if pending is not None else None
    env = _open_points_envelope(rec)
    agent = env["count"] if env and env.get("decided") is False else None
    return {"list": _open_points(rec), "http409": held, "agent": agent}


async def _served(doc, rec) -> dict:
    if doc == "cv":
        from applire.services import cv as svc

        with patch.object(svc, "_load_cv", AsyncMock(return_value=rec)):
            resp = await svc.get_cv_ats_report(rec.id, AsyncMock(), user_id=uuid.uuid4())
    else:
        from applire.services import cover_letter as svc

        with patch.object(svc, "owned_row", AsyncMock(return_value=rec)), \
                patch.object(svc, "resolve_user_id", lambda u, site=None: u):
            resp = await svc.get_cover_letter_ats_report(rec.id, AsyncMock(), user_id=uuid.uuid4())
    assert isinstance(resp, ATSReportResponse)
    return json.loads(resp.model_dump_json())


async def _all() -> dict:
    out = {}
    for name, spec in _kinds().items():
        doc, rec = _record(spec)
        wire = await _served(doc, rec)
        out[name] = {"document": doc, "ats": wire, "truth": rec.truthfulness_report, "server": _server_counts(rec)}
    return out


#: The server's ONE count per row kind (list = undecided count = agent); None = no open point.
SERVER_HOLD = {
    "clean": None,
    "agent-clean": None,
    "truth-points-agent": 2,
    "truth-points-agent+language": 2,
    "posting-term": 1,
    "employer-sentence": None,
    "posting-term+employer-sentence": 1,
    "language": None,
    "language-agent": None,
    "open-card": 2,
    "open-card+truth-points": 4,
    "open-card-kept": None,
    "advice-only": None,
    "incomplete": 2,
    "unverified": 3,
    "unverified-clean": 1,
    "unverified+truth-points": 6,
    "not-run": None,
    "residue-regenerate": None,
    "residue-regenerate-agent": None,
    "legacy-failed-check": None,
    "oracle-not-run": None,
    "oracle-partial": None,
    "ats-not-run": None,
    "letter-page-length": None,
    "letter-review-only-truth": 1,
    "letter-review-only-coverage": None,
    "letter-review-only-minor": None,
    "letter-review-only-unanchored": None,
    "letter-review-only-one-anchored": 1,
}


@pytest.mark.asyncio
async def test_every_server_door_names_one_count_per_row_kind():
    served = await _all()
    assert set(served) == set(SERVER_HOLD)
    got = {k: v["server"] for k, v in served.items()}
    want = {k: {"list": n, "http409": n, "agent": n} for k, n in SERVER_HOLD.items()}
    assert got == want


@pytest.mark.asyncio
async def test_the_frontend_fixture_is_the_served_response():
    served = await _all()
    text = json.dumps(served, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if os.environ.get("APPLIRE_UPDATE_SERVED_FIXTURES") == "1":
        _FIXTURE.write_text(text, encoding="utf-8")
    if not _FIXTURE.parent.is_dir():
        pytest.skip("frontend tree not checked out")
    assert _FIXTURE.read_text(encoding="utf-8") == text, (
        "the served response changed — rerun with APPLIRE_UPDATE_SERVED_FIXTURES=1 and "
        "check the frontend row-kind test still holds")
