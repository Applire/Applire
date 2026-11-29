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



# --- MD-GB21 (2026-11-29; MD-GB20 withdrawn): a denial of an item the profile
# holds is decided by the clause rule like any other named denial, so a stated
# retraction ("Actually scratch that, I have never touched Kubernetes.")
# demotes on its turn as #485 rules. What MD-GB20 was meant for is closed in
# the clause rule: a negation that does not deny is no lack marker. ---

from applire.services.profile.reconcile.negation import NON_DENYING  # noqa: E402


@pytest.mark.parametrize("answer, item", [
    ("Django haben wir nicht nur im Backend eingesetzt.", "Django"),
    ("We used not only Kafka but also RabbitMQ.", "Kafka"),
    ("Kafka nicht nur lokal, sondern auch in der Cloud.", "Kafka"),
    ("Kein Wunder, dass wir Django so lange behalten haben.", "Django"),
    ("No wonder we kept Django for so long.", "Django"),
    ("I can't say enough about Django.", "Django"),
    ("I cannot say enough about Django.", "Django"),
    ("I can\u2019t say enough about Django.", "Django"),
    ("Kafka was not just a queue for us.", "Kafka"),
    ("Mit Django arbeite ich nicht bloß nebenbei.", "Django"),
], ids=["nicht_nur", "not_only", "nicht_nur_sondern", "kein_wunder", "no_wonder",
        "cant_say_enough", "cannot_say_enough", "cant_say_enough_typographic", "not_just", "nicht_bloss"])
def test_a_negation_that_does_not_deny_is_no_lack(answer, item):
    assert not clause_states_lack(item, answer)
    assert _gate([item], answer, question="Tell us more.") == ([], [item])


@pytest.mark.parametrize("answer, item", [
    ("Django habe ich nicht nur nicht benutzt, ich kenne es gar nicht.", "Django"),
    ("Not only have I never used Kafka, I have never seen it.", "Kafka"),
    ("Kein Wunder: Django habe ich nie benutzt.", "Django"),
])
def test_a_real_negation_beside_a_non_denying_one_still_denies(answer, item):
    assert clause_states_lack(item, answer)


def test_the_non_denying_forms_are_a_closed_set():
    assert NON_DENYING == frozenset({
        "nicht nur", "nicht bloß", "not only", "not just", "kein wunder", "no wonder",
        "can't say enough", "cannot say enough",
    })


@pytest.mark.parametrize("answer", [
    "Scratch the Kubernetes one — I have never touched it.",
    "Kubernetes? Damit habe ich nie gearbeitet.",
    "Actually scratch that, I have never touched Kubernetes.",
    "Correction: I have never actually worked with Kubernetes.",
    "Zu Kubernetes: nie benutzt.",
])
def test_a_retraction_keeps_its_denial(answer):
    assert _gate(["Kubernetes"], answer, question="Tell us more.") == (["Kubernetes"], [])


def test_a_bare_clause_after_the_item_denies_it_and_a_contentful_one_does_not():
    # the clause after the item's own is a bare denial ("I have never touched it")
    assert clause_states_lack("Kubernetes", "Scratch the Kubernetes one — I have never touched it.")
    # ... but not when that clause has content of its own
    assert not clause_states_lack("Kubernetes", "Kubernetes runs here, we never touched Helm.")
    # ... and only the clause right after: a bare one two clauses later is about something else
    assert not clause_states_lack("Kubernetes", "Kubernetes läuft bei uns, Helm auch, nie selbst.")
    # the delivered Django answer stays refused
    assert not clause_states_lack("Django", DELIVERED)


@pytest.mark.parametrize("answer", [
    "Mit Kafka habe ich wirklich nie gearbeitet, das war ein anderes Team.",
    "I'm familiar with least-privilege IAM on AWS but have never used Kafka.",
])
def test_a_stated_retraction_of_a_held_skill_inside_a_longer_answer_is_kept(answer):
    """#485: a retraction stated in a sentence demotes on its turn: the gate no
    longer reads the profile (MD-GB20 withdrawn)."""
    assert _gate(["Kafka"], answer, question="Tell us more.") == (["Kafka"], [])


def test_the_phrase_is_matched_on_word_boundaries_and_a_non_denying_clause_after_the_item_is_none():
    # "cannot only": "not only" inside "cannot" is no phrase; the negation stands
    assert clause_states_lack("Kafka", "I cannot only guess about Kafka.")
    # a bare-looking clause after the item whose only negation is non-denying
    assert not clause_states_lack("Kafka", "Kafka im Einsatz, nicht nur.")
