# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""TF-6: a further fact is a cut of the person's sentence and can lose its "ich".

Real-provider run 2026-12-24 (15 of 15): "Außerdem habe ich 2016 promoviert und
war von 2019 bis 2024 Geschäftsführerin bei Siemens" was offered as two facts.
Confirmed, the second one stored the employer without the role and asked "your
answer does not name this position", which it does. The title check now reads the
sentences the facts were cut from, under the same rule as an ordinary answer.
"""
from __future__ import annotations

import pytest

from applire.schemas.profile import MasterProfileData
from applire.services.profile.reconcile.ops import RequestConfirmation, UpsertWork
from applire.services.profile.reconcile.position_terms import enforce_position_terms, sentences_with

DEGREE = "2016 an der Universität Heidelberg promoviert (Dr. rer. pol.)"
TITLE = "von 2019 bis 2024 Geschäftsführerin bei Siemens"
REPLY = f"Der bisherige Wert stimmt. Außerdem habe ich {DEGREE} und war {TITLE}."


def _role_after(facts: list[str], reply: str | None) -> tuple[str, int]:
    op = UpsertWork(ref="w1", company="Siemens", role="Geschäftsführerin", start_date="2019", end_date="2024")
    out = enforce_position_terms(
        [op], profile=MasterProfileData(), source="interview",
        new_info={"gap": "", "question": "", "answer": " ".join(facts)},
        spoken=sentences_with(facts, reply) if reply else None,
    )
    work = next(o for o in out if isinstance(o, UpsertWork))
    return work.role, sum(isinstance(o, RequestConfirmation) for o in out)


def test_the_role_the_person_named_is_written_without_a_question():
    assert _role_after([DEGREE, TITLE], REPLY) == ("Geschäftsführerin", 0)


def test_the_control_without_the_sentence_is_held():
    """What the run showed: the cut alone names nobody."""
    assert _role_after([DEGREE, TITLE], None) == ("", 1)


@pytest.mark.parametrize("reply", [
    "Der Wert stimmt. Meine Kollegin Petra war von 2019 bis 2024 Geschäftsführerin bei Siemens.",
    # The "ich" stands in another sentence than the title.
    "Ich habe den Wert geprüft. Petra war von 2019 bis 2024 Geschäftsführerin bei Siemens.",
    "Ich kenne Dr. Petra Roth. Petra war von 2019 bis 2024 Geschäftsführerin bei Siemens.",
])
def test_somebody_elses_title_is_still_asked(reply):
    assert _role_after([TITLE], reply) == ("", 1)


def test_only_the_sentences_of_the_facts_are_read():
    assert sentences_with([TITLE], "Ich bin Controllerin. Petra war " + TITLE + ".") == "Petra war " + TITLE + "."
    assert sentences_with(["steht nicht da"], REPLY) == ""


def test_the_dots_of_a_degree_end_no_sentence_and_a_full_stop_still_does():
    assert "habe ich" in sentences_with([TITLE], REPLY)
    assert sentences_with(["Zwei"], "Eins ist da. Zwei auch.") == "Zwei auch."
