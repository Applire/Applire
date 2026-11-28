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

"""#853 (negation hole, adversarial pass 2026-11-28) — a negation keeps a
denial of an unnamed item only when the answer is a bare denial.

The shape-1 gate kept EVERY denial once the answer held any negation word,
whatever the negation was about: "Wir haben Docker-Container betrieben, aber
nicht nur lokal …" stored "no Kubernetes" (Luna 7/7 through the real engine).
Now an unnamed item's denial is kept only when the answer is a BARE denial — a
negation and no content word beside the asked words (question, gap label,
``answer_about``), function words and the denial frame ("damit", "gearbeitet",
"yet") — or, on a reply about ONE concept (``answer_about``), when the reply
opens with a no ("nein, aber …", rule 9). Everything else is refused like any
unsaid denial: noted on the turn, the topic stays open.

Measured basis (I2 step 1, 0 calls): 1,420 captured denials, 19 kept by the old
negation branch for an unnamed item; two blind readers: 14 true, 2 wrong, 3
unclear; 40 of 40 bare answers read as true denials. Synthetic data only.
"""

import pytest

from applire.services.profile.reconcile.denial_grounding import (
    REFUSED_ELSEWHERE,
    REFUSED_UNSAID,
    answer_is_bare_denial,
    refusal_reason,
    unsaid_denial_gate,
)

KQ = "Hast du Erfahrung mit Kubernetes?"
EQ = "Have you worked with Kubernetes?"
FOLLOW_UP = "Hast du damit gearbeitet, auch ohne konkretes Beispiel?"


def _info(answer, question=KQ, **extra):
    return {"gap": "Kubernetes", "question": question, "answer": answer, **extra}


# ---- the hole: a negation about something else ---------------------------

@pytest.mark.parametrize("question, answer", [
    # the adversarial pass's sentences (Luna, real engine, denial stored before)
    (KQ, "Wir haben Docker-Container betrieben, aber nicht nur lokal, sondern auch in der Cloud."),
    (KQ, "Wir haben Docker-Container betrieben, nicht nur in der Entwicklung, sondern auch im Laborbetrieb."),
    (KQ, "Mein Team hat die Container nie manuell gestartet, sondern über Skripte."),
    (KQ, "Ich habe Docker und Compose eingesetzt, und das ist nicht ganz einfach gewesen."),
    # English siblings
    (EQ, "We ran Docker containers, but not only locally, also in the cloud."),
    (EQ, "My team never started the containers by hand, we used scripts."),
    (EQ, "I used Docker and Compose, and it wasn't always easy."),
])
def test_a_negation_about_something_else_refuses_the_unnamed_denial(question, answer):
    for src in ("interview", "agent_interview", "testimony"):
        kept, refused = unsaid_denial_gate(["Kubernetes"], _info(answer, question), src)
        assert kept == [] and refused == ["Kubernetes"], (src, answer)


def test_the_refusal_names_why():
    assert refusal_reason("Mein Team hat die Container nie manuell gestartet.") == REFUSED_ELSEWHERE
    assert refusal_reason("Ich habe ISO-9001-Audits begleitet.") == REFUSED_UNSAID


# ---- bare denials still store ----------------------------------------------

@pytest.mark.parametrize("answer", [
    "Nein.", "Nein, nie.", "Damit habe ich nie gearbeitet.", "Nein, damit habe ich nicht gearbeitet.",
    "Leider noch nicht.", "Bisher nicht.", "Nö, nie benutzt.", "Nein, damit hatte ich noch keinen Kontakt.",
    "No, never.", "Not yet.", "No, I haven't.", "I've never used it.", "Nope.", "No, sorry.",
])
def test_a_bare_denial_stores_the_asked_item(answer):
    for question in (KQ, EQ):
        assert answer_is_bare_denial(answer, _info(answer, question))
        assert unsaid_denial_gate(["Kubernetes"], _info(answer, question), "interview") == (["Kubernetes"], [])


def test_echoing_the_question_keeps_the_answer_bare():
    q = "Hast du als Leiterin der Labor-IT schon mit Kubernetes gearbeitet?"
    a = "Nein, in der Labor-IT nicht."
    assert answer_is_bare_denial(a, _info(a, q))
    assert unsaid_denial_gate(["Kubernetes"], _info(a, q), "interview") == (["Kubernetes"], [])


@pytest.mark.parametrize("answer", [
    "Nein, damit habe ich nicht gearbeitet. Bei Weberit sind es übrigens inzwischen 45 Leute.",
    "No. I ran the Docker hosts at Acme for three years.",
])
def test_one_bare_sentence_beside_other_content_is_a_bare_denial(answer):
    assert answer_is_bare_denial(answer, _info(answer))
    assert unsaid_denial_gate(["Kubernetes"], _info(answer), "interview") == (["Kubernetes"], [])


def test_a_bare_sentence_may_not_lean_on_asked_words():
    # one sentence that only echoes the question is not bare on its own beside
    # other content: a long question's echo would make anything "bare"
    q = "Hast du die Audits bei Acme mit Kubernetes automatisiert?"
    a = "Die Audits bei Acme habe ich nicht automatisiert. Wir hatten ein Ticketsystem."
    assert not answer_is_bare_denial(a, _info(a, q))


def test_a_bare_denial_without_a_question_testimony_door():
    a = "Damit habe ich nie gearbeitet."
    assert unsaid_denial_gate(["Kubernetes"], {"answer": a}, "testimony") == (["Kubernetes"], [])


@pytest.mark.parametrize("answer", [
    # a content word beside the negation is NOT bare — the line the readers drew:
    # "Nein, wir haben nur Docker benutzt." reads as a true denial (2/2) but names
    # another tool, so it falls on the refused side (RULING I-4 pending: the
    # recommended option A accepts it being asked again).
    "Nein, wir haben nur Docker benutzt.",
    "No, we only used Docker.",
    "Nein, aber Docker Compose kenne ich gut.",
    "Kann ich so nicht sagen.",
    "Nicht in Produktion, nur im Kurs.",
    "Nein, das hat 2023 ein Dienstleister gemacht.",
])
def test_a_negation_beside_other_content_is_not_bare(answer):
    assert not answer_is_bare_denial(answer, _info(answer))
    assert unsaid_denial_gate(["Kubernetes"], _info(answer), "interview") == ([], ["Kubernetes"])


def test_an_affirmative_answer_is_never_bare():
    assert not answer_is_bare_denial("Ja.", _info("Ja."))
    assert not answer_is_bare_denial("Damit habe ich gearbeitet.", _info("Damit habe ich gearbeitet."))


# ---- the named half is unchanged -------------------------------------------

def test_a_named_item_is_kept_and_only_the_unnamed_one_is_judged():
    a = "Mit Kubernetes habe ich nie gearbeitet, wir hatten nur Docker."
    assert unsaid_denial_gate(["Kubernetes", "Helm"], _info(a), "interview") == (["Kubernetes"], ["Helm"])


def test_a_cross_language_denial_with_other_content_is_asked_again():
    # captured (Stefan, 14 of the 19): a true denial in another language beside
    # other content is refused — the measured cost of the safe direction.
    a = ("No, I have no IFS or BRC experience, that is an honest gap, and I have never produced "
         "directly for food customers. I know hygiene and documentation discipline from manufacturing "
         "cosmetics packaging in the clean-room area at Weberit since 2021.")
    q = "Have you gained experience in either the packaging industry or the food industry?"
    kept, refused = unsaid_denial_gate(["IFS", "direkte Produktion für Lebensmittelkunden"], _info(a, q), "interview")
    assert kept == ["IFS"] and refused == ["direkte Produktion für Lebensmittelkunden"]


# ---- a reply about ONE concept (answer_about) -------------------------------

@pytest.mark.parametrize("answer", ["Nein, nie.", "Nein.", "Nein, aber im Werkzeugbau haben wir Scrum gemacht."])
def test_a_reply_about_one_concept_that_opens_with_no_denies_it(answer):
    info = _info(answer, FOLLOW_UP, answer_about="Make-or-buy-Entscheidungen")
    assert unsaid_denial_gate(["Make-or-buy-Entscheidungen"], info, "interview") == (["Make-or-buy-Entscheidungen"], [])


@pytest.mark.parametrize("answer", [
    "Ja, aber nicht ich allein, sondern das ganze Team.",
    "Kann ich so nicht sagen.",
    "Yes, I supported a couple of them, but I can't recall the details.",
])
def test_a_reply_about_one_concept_with_a_negation_elsewhere_is_refused(answer):
    info = _info(answer, FOLLOW_UP, answer_about="Make-or-buy-Entscheidungen")
    assert unsaid_denial_gate(["Make-or-buy-Entscheidungen"], info, "interview") == ([], ["Make-or-buy-Entscheidungen"])


def test_opening_no_only_keeps_the_about_concept_not_another():
    a = "Nein, aber im Werkzeugbau haben wir Scrum gemacht."
    info = _info(a, FOLLOW_UP, answer_about="Kanban")
    assert unsaid_denial_gate(["Kanban", "Lean"], info, "interview") == (["Kanban"], ["Lean"])
