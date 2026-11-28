# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 delivery finding 9: a session resumed while it waits on the no-figure
confirmation returned the confirmation's options only as ``choices``, so the page
rendered them as editable answer ideas after a reload. The resumed session now
carries the waiting confirmation, with its context (the family) and keys."""
import uuid
from types import SimpleNamespace

from applire.services.session import _resumed_response

Q = "Für „die Stammdatenbereinigung“ hast du keine Kennzahl – so festhalten?"


def _session(**state):
    base = {"critical_gaps": ["c1", "c2"], "current_gap_index": 1, "addressed_gaps": ["c1"],
            "messages": [], "questions_asked": 4, "current_question": Q,
            "current_choices": ["Ja, festhalten", "Nein"]}
    return SimpleNamespace(id=uuid.uuid4(), mode="targeted", hard_ceiling=12, questions_asked=4,
                           state={**base, **state})


PARKED = {"confirmation_id": "x", "question": "You have no figure for …", "options": ["Yes, note it", "No"],
          "context": {"kind": "no_figure", "works": ["die Stammdatenbereinigung"]}, "option_keys": ["yes", "no"]}


def test_a_session_waiting_on_a_confirmation_resumes_with_it():
    r = _resumed_response(_session(resolving_confirmation=True, pending_interview_confirmation=PARKED))
    assert r.pending_confirmations is not None and len(r.pending_confirmations) == 1
    c = r.pending_confirmations[0]
    assert (c.question, c.options) == (Q, ["Ja, festhalten", "Nein"])  # as it was asked, in its language
    assert c.context["kind"] == "no_figure" and c.option_keys == ["yes", "no"]
    assert r.model_dump()["pending_confirmations"][0]["context"]["kind"] == "no_figure"


def test_a_session_not_waiting_on_one_resumes_without():
    assert _resumed_response(_session()).pending_confirmations is None
    assert _resumed_response(_session(resolving_confirmation=False,
                                      pending_interview_confirmation=PARKED)).pending_confirmations is None
