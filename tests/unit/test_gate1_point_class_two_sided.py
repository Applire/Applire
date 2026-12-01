# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gate run 1 (2026-12-01), CV A12: a final-review point that asks to ADD a result the
profile records ("the MES project names the OEE's real-time visibility, not its rise from
61 % to 73 %") was classed truth and held the download.

The class call's with-profile sentence named "a figure" among the claims whose surfacing is
truth, one-sided: "… that the candidate's profile does not record is truth". With "when you
are unsure, answer truth" it pulled a figure demand to truth without the profile lookup.
The sentence is now two-sided, in place (MD-SG19): coverage when the profile records the
claim, truth when it does not. No new line and no new output field; the reviewer is
untouched.

Replayed on the captured class calls (``gpt-6-luna@eu``, n = 10, old against new): A12
advice 0 → 8 of 10; the first set's A10 points 2, 2, 1 → 7, 7, 7; 11 truth points kept
109 → 110 of 110; 11 advice points 95 → 110 of 110."""
from __future__ import annotations

from applire.prompts import point_class as pc

TWO_SIDED = (
    " A finding that asks to show, move or surface a claim (a certificate, a figure, a "
    "result, a team size, a title) is coverage when the candidate's profile below records "
    "that claim and truth when it does not, however it is worded: look it up."
)
ONE_SIDED = "that the candidate's profile does not record is truth, however it is worded."


def test_the_with_profile_prompt_states_the_surfacing_rule_two_sided():
    assert TWO_SIDED in pc.POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT
    assert ONE_SIDED not in pc.POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT


def test_the_sentence_sits_on_the_truth_line_once_and_nowhere_else():
    p = pc.POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT
    assert p.count(TWO_SIDED) == 1
    assert pc._TRUTH_LINE + TWO_SIDED in p
    assert TWO_SIDED not in pc.POINT_CLASS_SYSTEM_PROMPT  # no profile, no lookup


def test_the_reply_shape_is_unchanged():
    shape = '{"classes": [{"index": 0, "class": "truth" or "coverage" or "form"}]}'
    for p in (pc.POINT_CLASS_SYSTEM_PROMPT, pc.POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT):
        assert shape in p and p.count('"index"') == 1
    assert pc.POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT.replace(TWO_SIDED, "") == pc.POINT_CLASS_SYSTEM_PROMPT
