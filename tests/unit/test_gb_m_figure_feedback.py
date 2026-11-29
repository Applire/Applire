# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 (ADR-071 amended 2026-11-27): the truth round tells the writer to keep a
line whose figure sits on another work and move the figure, never the line."""
from applire.services.attribution_round import build_truth_feedback, truth_findings

REPORT = {"claims": [{
    "claim": {"text": "Connected the MES with the lab systems; turnaround cut by 30%.",
              "location": "work_history[0].bullets[4]", "source_experience_id": "w1", "kind": "bullet"},
    "verdict": {"verdict": "misattributed", "checker": "figure_placement_judgement",
                "detail_key": "figureOnOtherWork",
                "evidence": [{"kind": "profile_path", "ref": "work_experience[0].achievements[0]"}]},
}]}
PROFILE = {"work_experience": [{"id": "w1", "company": "Beispiel GmbH", "role": "Leiterin"}]}


def test_a_figure_finding_asks_to_move_the_figure_not_the_line():
    for doc in ("cv", "cover_letter"):
        text = build_truth_feedback(truth_findings(REPORT, document=doc), PROFILE, document=doc)
        assert "FIGURE PLACEMENT" in text and "never move the line" in text
        assert "ROLE OWNERSHIP" not in text
        assert "turnaround cut by 30%" in text


def test_the_result_and_its_figure_leave_the_line_as_one_unit():
    """MD-GB9 (M-7): the real run's letter fix round deleted only "by 30%" and
    delivered "…; this shortened sample-to-result turnaround time", a moved
    result no check can see. The feedback names the result and its figure as
    one unit and never offers "leave the figure out" on its own."""
    for doc in ("cv", "cover_letter"):
        text = build_truth_feedback(truth_findings(REPORT, document=doc), PROFILE, document=doc)
        assert "The result together with its figure" in text
        assert "never delete only the number and leave the effect standing" in text
        # M-7 re-run (letter 2fcfbad8): kept "as its own sentence", the corrector wrote
        # "This shortened … by 30%." — the anaphora carries the move into the next sentence.
        assert "the way the statement holding it does" in text
        assert 'never pointing back at this line\'s work (no "this", "which" or "thereby")' in text
        assert "or leave it out of this line" not in text


def test_a_cv_keeps_the_result_as_a_bullet_of_its_own_a_letter_as_a_sentence():
    """MD-GB19: in a CV a second sentence of the same bullet still reads as that
    bullet's result (the placement judge holds it again), so the CV remedy is a
    bullet of its own in the same entry; the stored rounds deleted the true result
    4 of 5 times under the sentence remedy. The letter keeps its sentence remedy."""
    cv = build_truth_feedback(truth_findings(REPORT, document="cv"), PROFILE, document="cv")
    assert "write it as a bullet of its own in the same entry, right after this line" in cv
    assert "a second sentence inside this line still reads as this line's result" in cv
    assert "write it only as its own sentence" not in cv
    letter = build_truth_feedback(truth_findings(REPORT, document="cover_letter"), PROFILE, document="cover_letter")
    assert "write it only as its own sentence that states it the way the statement holding it does" in letter
    assert "bullet of its own" not in letter
