# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The interview's opening question reads a reply that repeats its answer
(gate run 1, 2026-12-01).

Gate run 1 (gpt-6-luna@eu): the question writer's reply for a cluster held the SAME
complete answer twice; the parser raised "second JSON value after the first" and the
web turn answered 503 "not saved" (the person resent, B4-4). The repeat is now read
as the one answer at the parser (``json_reply``), so this call site gets the
question. Seam: the real ``RequestyProvider.aparse_json`` body (transport faked)
under the real ``question_generator_with_profile`` MODE A path. Fixture:
``tests/files/gate1_repeated_reply/interview_question.txt`` (provenance in its README).

Run:
    DATABASE_URL=sqlite+aiosqlite:///:memory: PYTHONPATH=backend \\
      python3 -m pytest tests/unit/test_gate1_interview_question_repeated_reply.py -q
"""
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

_backend = Path(__file__).resolve().parents[2] / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.config import settings  # noqa: E402

_REPLY = (Path(__file__).resolve().parents[1] / "files" / "gate1_repeated_reply" / "interview_question.txt").read_text(
    encoding="utf-8"
)
_ANSWER = json.JSONDecoder().raw_decode(_REPLY)[0]
_APPROVED = json.dumps({"approved": True, "issues": [], "feedback": ""})


def _requesty(monkeypatch, replies):
    monkeypatch.setattr(settings, "requesty_model", "m")
    with patch("openai.AsyncOpenAI"):
        from applire.providers.llm.requesty import RequestyProvider
        p = RequestyProvider(api_key="test-key")
    p._parse_json = AsyncMock(side_effect=list(replies))
    return p


@pytest.mark.asyncio
async def test_the_opening_question_reads_a_repeated_answer(monkeypatch):
    from applire.services.interview_graph import question_generator_with_profile

    cluster = {
        "id": "cluster-pc", "label": "Projektcontrolling", "category": "C",
        "gaps": ["Projektcontrolling", "POC-Bewertung"], "jd_skills": [], "jd_context": "",
    }
    profile = {
        "skills": [],
        "work_experience": [{
            "company": "Beispiel GmbH", "role": "Controllerin", "technologies": [],
            "responsibilities": ["Investitionsrechnungen für Maschinenbeschaffungen."],
            "achievements": [],
        }],
    }
    state = {
        "mode": "targeted", "critical_gaps": ["cluster-pc"], "current_gap_index": 0,
        "messages": [], "gap_clusters_by_id": {"cluster-pc": cluster},
    }
    provider = _requesty(monkeypatch, [_REPLY] + [_APPROVED] * 4)
    out = await question_generator_with_profile(state, profile, provider, gap_category="C", lang="de")
    assert out["question"] == _ANSWER["question"]
