# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#871 (ADR-107 cl. 3): a clean verdict's minor note is stored ``severity: "minor"`` and is
advice, never a point. The class is read from the reviewer's own severity — an untagged
finding without it, or one the class call tagged, keeps its old meaning. Synthetic only."""
from applire.services import point_rules
from applire.services.terminal_review_outcome import TerminalReviewOutcome, _check_notes


def _outcome(**kw):
    base = dict(chain_id="cv_terminal_review", path="approved", approved=True,
                blocking_issues=(), minor_issues=(), rounds=1)
    base.update(kw)
    return TerminalReviewOutcome(**base)


def test_an_untagged_finding_with_severity_minor_is_advice_and_nothing_else_is_inferred():
    assert point_rules.is_advice({"kind": "finding", "severity": "minor"}) is True
    # never inferred from its absence: a finding without severity stays a point
    assert point_rules.is_advice({"kind": "finding"}) is False
    # a class the class call gave wins over the reviewer's severity (truth stays a point)
    assert point_rules.is_advice({"kind": "finding", "tag": "truth", "severity": "minor"}) is False
    assert point_rules.is_advice({"kind": "finding", "tag": "coverage"}) is True


def test_a_clean_verdicts_minor_issue_is_stored_with_severity_minor_and_a_blocking_one_is_not():
    clean = _outcome(minor_issues=("The closing line could be warmer.",))
    assert clean.status == "pass"
    [finding] = [n for n in _check_notes(clean) if n["kind"] == "finding"]
    assert finding["severity"] == "minor"
    assert point_rules.is_advice(finding) is True

    blocking = _outcome(path="exhausted", approved=False,
                        blocking_issues=("A claim the profile does not back.",),
                        minor_issues=("The closing line could be warmer.",))
    findings = [n for n in _check_notes(blocking) if n["kind"] == "finding"]
    assert [f["text"] for f in findings] == ["A claim the profile does not back."]
    assert all("severity" not in f for f in findings)


def test_the_served_base_open_row_reads_fail_even_when_it_was_persisted_pass():
    """#871: a clean verdict with truth code facts is persisted ``pass`` +
    ``terminal-review-open``; every reader is served it as ``fail``."""
    from types import SimpleNamespace

    from applire.services import review_signals

    row = {"id": "terminal-review", "status": "pass", "details_key": "terminal-review-open",
           "details_params": {"count": 1}, "open_points_hash": "a" * 16}
    rec = SimpleNamespace(ats_report={"checks": [row]}, review_state=None)
    served = review_signals.open_points_check(rec)
    assert served is not None and served["status"] == "fail"
