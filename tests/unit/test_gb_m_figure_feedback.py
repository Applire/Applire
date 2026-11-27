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
        assert "FIGURE PLACEMENT" in text and "Never move the line" in text
        assert "ROLE OWNERSHIP" not in text
        assert "turnaround cut by 30%" in text
