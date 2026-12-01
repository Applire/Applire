# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers delivery finding 7 (RULING I-1): the reply to the
no-example follow-up is stored as given — a yes WITHOUT an example claims the
item. The replies are the two captured delivery turns (synthetic personas
Katrin and Priya) and the siblings the coordinator named.

Two producers: (1) the reconcile model listed the item in ``no_example`` again
(rule 9 now names the follow-up reply; replay record in the i2 run report), and
(2) ``skill_names``' ``answer_about`` exception dropped the skill whenever the
reply carried "ohne"/"without"/"n't" — a reply that OPENS with yes keeps it."""
from __future__ import annotations

import pytest

from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT
from applire.schemas.profile import MasterProfileData
from applire.services.profile.reconcile.ops import UpsertSkill
from applire.services.profile.reconcile.skill_names import enforce_skill_names

PROFILE = MasterProfileData.model_validate({"skills": [{"id": "s1", "name": "SAP", "category": "technical"}]})
KATRIN_ITEM = "Make-or-buy-Entscheidungen"
PRIYA_ITEM = "adult resuscitation event"


def _run(answer, item):
    ni = {"gap": "x", "question": "Hast du damit gearbeitet, auch ohne konkretes Beispiel?",
          "answer": answer, "answer_about": item}
    out = enforce_skill_names([UpsertSkill(name=item, category="technical")], profile=PROFILE,
                              new_info=ni, source="interview")
    return [o.name for o in out]


@pytest.mark.parametrize(("answer", "item"), [
    ("Ja, aber ohne Beispiel.", KATRIN_ITEM),                                    # delivery, web door
    ("Yes, but without a specific example.", PRIYA_ITEM),                       # delivery, agent door
    ("Yes, a couple of times, but I can't recall the details.", PRIYA_ITEM),    # contraction
    ("Ja, aber nicht oft.", KATRIN_ITEM),
    ("Ja, schon.", KATRIN_ITEM),
    ("Yes.", PRIYA_ITEM),
])
def test_a_reply_that_opens_with_yes_keeps_the_item_as_a_skill(answer, item):
    assert _run(answer, item) == [item]


@pytest.mark.parametrize("answer", [
    "Nein, nie.",                     # the true no stays a denial, never a skill
    "Nein, ja wirklich nie.",         # a yes later in the reply does not open it
    "Nie, ohne Ausnahme.",
    "No, I haven't.",
    "Ohne Beispiel kann ich das nicht sagen.",
])
def test_a_reply_that_does_not_open_with_yes_and_negates_stores_no_skill(answer):
    assert _run(answer, KATRIN_ITEM) == []


def test_without_answer_about_an_opening_yes_does_not_name_the_item():
    out = enforce_skill_names([UpsertSkill(name=KATRIN_ITEM, category="technical")], profile=PROFILE,
                              new_info={"gap": "x", "answer": "Ja, aber ohne Beispiel."}, source="interview")
    assert out == []


def test_rule_9_names_the_follow_up_reply_as_a_claim():
    prompt = " ".join(RECONCILE_SYSTEM_PROMPT.split())
    assert 'Their reply comes back with that item as "answer_about"' in prompt
    assert '"ja, aber ohne Beispiel"' in prompt and "CLAIMS the item" in prompt
    assert 'never list it in "no_example" or "denials" again' in prompt
    assert "Have you worked with it, even without a specific example?" in prompt
