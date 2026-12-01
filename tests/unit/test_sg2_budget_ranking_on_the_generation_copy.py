# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The `cv.role_budget` finding keeps its candidates on the profile copy that generation
really hands the v2 checks.

`_render_cv_background` rebuilds `work_experience` with `WorkEntry.model_dump()`, so a role
that holds a provenance record (a replaced bullet, a size correction, a leadership-kind
record) carries a `datetime`. The #856 result predicate serialised that copy with a bare
`json.dumps` and raised TypeError: the ranking's error path caught it and the finding went
out without candidates (gate runs 2026-11-30: 26 + 5 ERROR lines; every stored profile of
both runs has such a record). Synthetic data.
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

_here = Path(__file__).parent
for p in (_here, _here.parent.parent / "backend"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from test_e068_cv_pipeline_v2 import W1, W2, _budget, _by_check, _checks, _prose, _vault  # noqa: E402

from applire.schemas.profile import WorkEntry  # noqa: E402

RESULT = "Senkte die Ausschussquote um 18 Prozent."
KVP = "Moderierte die KVP-Workshops der Montage."
PLAIN = "Pflegte die Schichtpläne."


def _generation_copy(vault: dict) -> dict:
    """What `_render_cv_background` hands on: each role through `WorkEntry.model_dump()`."""
    vault = dict(vault)
    vault["work_experience"] = [WorkEntry.model_validate(e).model_dump() for e in vault["work_experience"]]
    return vault


def _vault_with_a_record() -> dict:
    vault = _vault()
    vault["work_experience"][0]["responsibilities"] = [
        "Leitete die Fertigung mit zwölf Mitarbeitenden.", "Senkte die Ausschussquote um 18 Prozent.", KVP, PLAIN,
    ]
    vault["work_experience"][0]["replaced_bullets"] = [{
        "text": "Pflegte die Schichtpläne.", "replaced": "Pflegte Schichtpläne.",
        "recorded_at": "2026-11-30T09:00:00+00:00",
    }]
    return vault


def test_the_fixture_copy_really_carries_a_datetime():
    copy = _generation_copy(_vault_with_a_record())
    assert isinstance(copy["work_experience"][0]["replaced_bullets"][0]["recorded_at"], datetime)
    assert copy["work_experience"][0]["replaced_bullets"][0]["recorded_at"].tzinfo == timezone.utc


def test_the_role_budget_finding_keeps_its_candidates_on_the_generation_copy(caplog):
    vault = _generation_copy(_vault_with_a_record())
    prose = _prose()
    prose["work"][0]["bullets"] = [RESULT, KVP, PLAIN]
    with caplog.at_level(logging.ERROR, logger="applire.services.cv_v2"):
        text = _by_check(_checks(prose, vault=vault, budget=_budget(**{W1: 2, W2: 3})))["cv.role_budget"].text
    assert not [r for r in caplog.records if "ranking failed" in r.getMessage()]
    assert "Lowest-ranked by the budget ranking" in text
    cands = text.split("Lowest-ranked by the budget ranking")[1]
    assert PLAIN in cands
