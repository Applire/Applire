# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""#853 (naming is not denying, delivery run 3, 2026-11-29): a NAMED denial is
kept only when the clause that names the item states a lack.

The delivered shape (agent door, synthetic names): the question asked about
Django, the answer described a FastAPI migration and named Django only as
context ("Not the whole platform, the Django monolith remains"). The reconciler
emitted ``denials: ["Django"]`` (Luna 5/5 on the stored call, 5/5 with each of
two rule-9 wordings) and the old gate kept it because the answer names the item.
"""
from __future__ import annotations

import pytest

from applire.services.profile.reconcile.denial_grounding import (
    REFUSED_ELSEWHERE,
    REFUSED_UNSAID,
    clause_states_lack,
    refusal_reason,
    unsaid_denial_gate,
)

DJANGO_Q = (
    "Could you describe a concrete example of your experience building and testing Python "
    "backend services with Django, including the employer or project, your responsibilities, "
    "when it happened, and any measurable outcome?"
)
DELIVERED = (
    "I migrated two internal Frachtwerk services from Flask to FastAPI in 2024: async endpoints "
    "for webhook fan-out, with pydantic models shared with the consumer contract tests. Not the "
    "whole platform, the Django monolith remains, but I've shipped and operated FastAPI in production."
)


def _gate(denials, answer, question=DJANGO_Q, source="interview", about=None):
    ni = {"gap": "Backend Engineering", "question": question, "answer": answer}
    if about is not None:
        ni["answer_about"] = about
    return unsaid_denial_gate(list(denials), ni, source)


@pytest.mark.parametrize("source", ["interview", "agent_interview", "testimony"])
@pytest.mark.parametrize("item", ["Django", "Django for the migrated services"])
def test_the_delivered_answer_names_django_and_denies_nothing(source, item):
    assert _gate([item], DELIVERED, source=source) == ([], [item])
    assert refusal_reason(DELIVERED) == REFUSED_ELSEWHERE


def test_a_named_item_with_no_negation_at_all_is_refused():
    answer = "Bei Weberit habe ich Shopfloor-Management eingeführt. Zur OEE-Steuerung sage ich gleich mehr."
    assert _gate(["OEE-Steuerung"], answer, question="Lean und OEE?") == ([], ["OEE-Steuerung"])
    assert refusal_reason(answer) == REFUSED_UNSAID


@pytest.mark.parametrize("answer, denials", [
    # the same session's true denials, verbatim shapes
    ("At Frachtwerk I design and operate the tracking backend in Python and Django on PostgreSQL. "
     "I have not used FastAPI.", ["FastAPI"]),
    ("The codified part was the Helm charts per service and the GitOps repository. "
     "I have not used Terraform or another provisioning tool.", ["Terraform", "provisioning tools"]),
    ("Ich habe die Migration auf Kubernetes geleitet. Terraform habe ich nicht eingesetzt.", ["Terraform"]),
    ("I'm familiar with least-privilege IAM on AWS but have no formal security certification.",
     ["formal security certification"]),
    ("On crypto: No — I have no blockchain or crypto experience at all. That's an honest gap; "
     "I haven't worked with settlement rails on chain.", ["blockchain", "crypto", "settlement rails on chain"]),
    ("Nein, mit IFS oder BRC habe ich keine Erfahrung – das ist eine ehrliche Lücke.", ["IFS", "BRC"]),
    ("Referenzdesigns für Integrationsplattformen habe ich nie erstellt. Was ich erarbeitet habe, "
     "ist die Schnittstellenstrategie.", ["Referenzdesigns für Integrationsplattformen"]),
    ("I can't say I know SAP MM.", ["SAP MM"]),
])
def test_a_lack_in_the_clause_that_names_the_item_keeps_it(answer, denials):
    assert _gate(denials, answer, question="Tell us more.") == (denials, [])


# Each clause break separates the named item from a negation that is about
# something else: without the break the item's clause would hold the negation.
@pytest.mark.parametrize("answer", [
    "Confluence nutzen wir täglich, Jira nicht.",
    "Confluence nutzen wir täglich; Jira nicht.",
    "Confluence nutzen wir täglich: Jira nicht.",
    "Confluence nutzen wir täglich — Jira nicht.",
    "Confluence nutzen wir täglich – Jira nicht.",
    "Confluence nutzen wir täglich - Jira nicht.",
    "Confluence nutzen wir täglich. Jira nicht.",
    "Confluence nutzen wir täglich! Jira nicht.",
    "Confluence nutzen wir täglich aber Jira nicht.",
    "Confluence nutzen wir täglich sondern Jira nicht.",
    "We use Confluence daily but never Jira.",
    "We use Confluence daily however never Jira.",
])
def test_each_clause_break_keeps_the_negation_on_its_own_side(answer):
    assert _gate(["Confluence", "Jira"], answer, question="Tools?") == (["Jira"], ["Confluence"])


def test_a_hyphenated_compound_and_a_decimal_point_do_not_break_a_clause():
    assert clause_states_lack("Kubernetes", "Kubernetes-Erfahrung habe ich keine.")
    assert clause_states_lack("Python", "Python 3.12 habe ich nicht benutzt.")


def test_the_bare_and_answer_about_exits_are_unchanged():
    # a bare no denies the asked item, named or not
    assert _gate(["Django"], "No.") == (["Django"], [])
    assert _gate(["Django"], "Django? Nein.") == (["Django"], [])
    # a reply about ONE concept that opens with a no
    assert _gate(["Django"], "Nein, aber Flask schon.", about="Django") == (["Django"], [])
    # the same opening no without answer_about names nothing of Django
    assert _gate(["Django"], "Nein, aber Flask schon.") == ([], ["Django"])


# --- MD-GB20 (main-session default, 2026-11-29): a denial of an item the
# profile HOLDS (a skill, a technology, a bullet) is kept only as a plain no to
# a question: the bare-denial or ``answer_about``-opens-no exit. A kept one of
# a confirmed skill also demotes it (#485), so a wrong one takes a true skill
# out of the profile. Anything else is refused and RULING I-5 asks it again. ---

from applire.schemas.profile import MasterProfileData  # noqa: E402
from applire.services.profile.reconcile.denial_grounding import profile_holds  # noqa: E402


def _profile(*, skills=(), technologies=(), bullets=(), project_tech=()):
    return MasterProfileData.model_validate({
        "skills": [{"name": s, "category": "technical", "status": "confirmed"} for s in skills],
        "work_experience": [{"company": "Frachtwerk GmbH", "role": "Backend Engineer",
                             "start_date": "2019-01", "technologies": list(technologies),
                             "responsibilities": list(bullets)}],
        "projects": [{"name": "Tracking", "technologies": list(project_tech)}],
    })


DJANGO_HELD = _profile(skills=["Django", "Python"])
HELD_NOT_ONLY = "Django haben wir nicht nur im Monolithen eingesetzt."


def _held_gate(denials, answer, profile=DJANGO_HELD, about=None, question=DJANGO_Q):
    ni = {"gap": "Backend Engineering", "question": question, "answer": answer}
    if about is not None:
        ni["answer_about"] = about
    return unsaid_denial_gate(list(denials), ni, "interview", profile=profile)


@pytest.mark.parametrize("profile", [
    _profile(skills=["Django"]),
    _profile(technologies=["Django"]),
    _profile(bullets=["Maintained the Django monolith for shipment tracking."]),
    _profile(project_tech=["Django"]),
], ids=["skill", "technology", "bullet", "project_technology"])
def test_each_place_the_profile_holds_an_item(profile):
    assert profile_holds("Django", profile)
    assert profile_holds("django", profile)
    # the demotion matcher: a wider item does not declare the held name
    assert not profile_holds("Django for the migrated services", profile)
    assert not profile_holds("Investitionen außer Django", profile)
    assert not profile_holds("FastAPI", profile)
    # a lack in the item's own clause that is not a plain no: refused
    assert _held_gate(["Django"], HELD_NOT_ONLY, profile=profile) == ([], ["Django"])


def test_the_delivered_answer_against_a_profile_that_lists_django():
    assert _held_gate(["Django"], DELIVERED) == ([], ["Django"])


def test_a_held_item_with_a_lack_in_its_own_clause_is_refused_unheld_it_is_kept():
    assert _held_gate(["Django"], HELD_NOT_ONLY) == ([], ["Django"])
    assert _held_gate(["Django"], HELD_NOT_ONLY, profile=None) == (["Django"], [])
    assert _held_gate(["Django"], HELD_NOT_ONLY, profile=_profile(skills=["Flask"])) == (["Django"], [])


@pytest.mark.parametrize("answer", ["Nein.", "No.", "Django? Nein.", "Damit habe ich nie gearbeitet."])
def test_a_plain_no_to_a_question_about_a_held_item_is_kept(answer):
    assert _held_gate(["Django"], answer) == (["Django"], [])


def test_an_opening_no_about_the_held_item_is_kept_and_the_unheld_co_denial_follows_the_clause_rule():
    kept, refused = _held_gate(["Django", "FastAPI"], "Nein, FastAPI habe ich nie benutzt.", about="Django")
    assert kept == ["Django", "FastAPI"] and refused == []


def test_an_unheld_item_under_the_clause_rule_is_kept_beside_a_refused_held_one():
    answer = "I have not used FastAPI. Django is not the whole story, we also ran Flask."
    assert _held_gate(["FastAPI", "Django"], answer) == (["FastAPI"], ["Django"])
