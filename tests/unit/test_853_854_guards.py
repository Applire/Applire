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

"""#853 / #854 guards — pure-function tests (synthetic data only)."""
import pytest

from applire.services.interview import no_example as ne
from applire.services.profile.reconcile import restatement, skill_names
from applire.services.profile.reconcile.conflict_values import (
    _keeps_value,
    refuse_spoken_conflicts,
    rewrite_spoken_conflicts,
    spoken_incoming,
    unchecked_reason,
)
from applire.services.profile.reconcile.denial_grounding import (
    STATEMENT_SOURCES,
    answer_has_negation,
    answer_names_item,
    split_no_example,
    unsaid_denial_gate,
)
from applire.services.profile.reconcile.negation import NEGATORS
from applire.services.profile.reconcile.ops import FlagConflict

W = "44444444-4444-4444-8444-444444444444"


def _c(existing, incoming, values, field="responsibilities"):
    return FlagConflict(target=W, field=field, existing=existing, incoming=incoming, values=values)


# ---- 1. one negator set -------------------------------------------------

def test_negators_is_one_set():
    assert restatement._NEGATORS is NEGATORS
    assert skill_names._NEGATORS is NEGATORS


# ---- 2. denial grounding -------------------------------------------------

@pytest.mark.parametrize("item, answer", [
    ("Python", "Ich habe mit Python gearbeitet"),
    ("Microservices", "Wir hatten eine Microservice-Architektur im Einsatz"),
    ("Make-or-buy-Entscheidungen", "Bei Make-or-buy-Entscheidung war ich dabei"),
    ("Lebensmittelindustrie", "Meine Lebensmittelkunden waren gross"),
])
def test_answer_names_item_true(item, answer):
    assert answer_names_item(item, answer)


def test_answer_names_item_contentless_item_counts_as_named():
    assert answer_names_item("das", "Python und FastAPI")


def test_answer_names_item_unmentioned_is_false():
    assert not answer_names_item("Kubernetes", "Ich habe mit Python und FastAPI gearbeitet")


@pytest.mark.parametrize("answer", [
    "Das habe ich nie gemacht", "Dafür hatte ich keine Zeit", "Keinerlei Erfahrung",
    "I never used it", "I don't know it", "I didn’t do that", "Nein, leider",
])
def test_answer_has_negation_true(answer):
    assert answer_has_negation(answer)


def test_answer_has_negation_affirmative_false():
    assert not answer_has_negation("Ich habe mit Python und FastAPI gearbeitet")


ANSWER = {"answer": "Ich habe mit Python und FastAPI gearbeitet"}


def test_gate_off_statement_door_is_identity():
    assert "cv_upload" not in STATEMENT_SOURCES
    assert unsaid_denial_gate(["Kubernetes"], ANSWER, "cv_upload") == (["Kubernetes"], [])


def test_gate_empty_answer_is_identity():
    src = sorted(STATEMENT_SOURCES)[0]
    assert unsaid_denial_gate(["Kubernetes"], {"answer": "  "}, src) == (["Kubernetes"], [])


def test_gate_negation_keeps_the_named_item_only():
    # The negation hole (2026-11-28): a negation about Kubernetes no longer
    # carries a denial of Rust, which the answer never names.
    src = sorted(STATEMENT_SOURCES)[0]
    info = {"answer": "Mit Kubernetes nie gearbeitet"}
    assert unsaid_denial_gate(["Kubernetes", "Rust"], info, src) == (["Kubernetes"], ["Rust"])


def test_gate_bare_negation_keeps_all():
    src = sorted(STATEMENT_SOURCES)[0]
    info = {"answer": "Nein, nie gearbeitet"}
    assert unsaid_denial_gate(["Kubernetes", "Rust"], info, src) == (["Kubernetes", "Rust"], [])


def test_gate_refuses_the_unnamed_item_and_a_named_one_without_a_lack():
    # Delivery run 3 (naming is not denying): "Ich habe mit Python … gearbeitet"
    # names Python and AFFIRMS it, so its denial is refused too; the old rule
    # kept every named item.
    for src in sorted(STATEMENT_SOURCES):
        kept, refused = unsaid_denial_gate(["Kubernetes", "Python"], ANSWER, src)
        assert kept == []
        assert refused == ["Kubernetes", "Python"]


def test_gate_interview_source_is_a_statement_source():
    assert "interview" in STATEMENT_SOURCES


def test_split_no_example_removes_item_from_denials():
    denials, items = split_no_example(
        ["Make-or-buy", "Kubernetes"], ["Make-or-buy"], ANSWER, "interview")
    assert denials == ["Kubernetes"]
    assert items == ["Make-or-buy"]


def test_split_no_example_keeps_true_denial():
    denials, items = split_no_example(["Kubernetes"], ["Make-or-buy"], ANSWER, "interview")
    assert denials == ["Kubernetes"]
    assert items == ["Make-or-buy"]


def test_split_no_example_ignored_off_statement_door():
    assert split_no_example(["X"], ["X"], ANSWER, "cv_upload") == (["X"], [])


# ---- 3. conflict values (#854) -------------------------------------------

def test_unchecked_same_bullet():
    s = "Leitung von zwei Teams, davon eines in Wien."
    assert unchecked_reason(_c(s, s, ["zwei Teams", "eines in Wien"])) == "same_bullet"


OLD = "Fachliche Anleitung von zwei Werkstudierenden."
NEW = ("Fachliche Führung von drei Mitarbeitenden: zwei Werkstudierenden seit zwei "
       "Jahren sowie einer Junior-Controllerin.")


def test_unchecked_old_value_kept():
    c = _c(OLD, NEW, ["zwei Werkstudierende", "drei Mitarbeitenden"])
    assert unchecked_reason(c) == "old_value_kept"


def test_real_conflict_parks():
    c = _c("Führung einer Schicht mit 14 Mitarbeitenden in der Blechumformung.",
           "Führung einer Schicht mit 12 Mitarbeitenden in der Blechumformung.",
           ["14", "12"])
    assert unchecked_reason(c) is None


def test_one_word_old_value_parks():
    c = _c("Monatsabschlüsse am dritten Arbeitstag fertig",
           "Monatsabschlüsse mit dem Ziel, am dritten Arbeitstag fertig zu sein",
           ["fertig", "mit dem Ziel, am dritten Arbeitstag fertig zu sein"])
    assert unchecked_reason(c) is None


def test_negation_in_incoming_parks():
    c = _c("Anleitung von zwei Werkstudierenden im Controlling.",
           "Nicht zwei Werkstudierende im Controlling, sondern drei Mitarbeitende.",
           ["zwei Werkstudierenden", "drei Mitarbeitende"])
    assert unchecked_reason(c) is None


def test_keeps_value_direct():
    assert _keeps_value("zwei Werkstudierende", NEW)
    assert not _keeps_value("zwei Werkstudierende", "Nicht zwei Werkstudierende, sondern drei")
    assert not _keeps_value("fertig", "am Ziel fertig zu sein")


SPOKEN = "Kleine Korrektur: Es sind zwei Werkstudierende und eine Junior-Controllerin, nicht drei Werkstudierende."
ANS = SPOKEN + " Das war in der Zeit nach dem Umbau so."
HELD = "Fachliche Anleitung von drei Werkstudierenden."


def _spoken_conflict():
    return _c(HELD, SPOKEN, ["drei Werkstudierenden", "zwei Werkstudierende"])


def test_spoken_incoming_true():
    assert spoken_incoming(_spoken_conflict(), ANS)


def test_spoken_incoming_short_false():
    op = _c(HELD, "Zwei Werkstudierende hier", ["drei Werkstudierenden", "Zwei Werkstudierende"])
    assert not spoken_incoming(op, "Zwei Werkstudierende hier und mehr")


def test_spoken_incoming_no_answer_false():
    assert not spoken_incoming(_spoken_conflict(), None)


def test_refuse_spoken_conflicts_interview():
    spoken = _spoken_conflict()
    written = _c(HELD, "Fachliche Anleitung von zwei Werkstudierenden im Controlling.",
                 ["drei Werkstudierenden", "zwei Werkstudierenden"])
    kept, refused = refuse_spoken_conflicts([spoken, written], {"answer": ANS}, "interview")
    assert refused == [spoken]
    assert kept == [written]


def test_refuse_spoken_conflicts_identity_off_door():
    spoken = _spoken_conflict()
    kept, refused = refuse_spoken_conflicts([spoken], {"answer": ANS}, "cv_upload")
    assert kept == [spoken] and refused == []


class _P:
    def __init__(self, result=None, exc=None):
        self.result, self.exc = result, exc

    async def aparse_json(self, prompt, system=None, **kw):
        if self.exc:
            raise self.exc
        return self.result


async def _rewrite(result=None, exc=None):
    return await rewrite_spoken_conflicts(
        [_spoken_conflict()], {"answer": ANS}, "interview", _P(result, exc))


@pytest.mark.asyncio
async def test_rewrite_clean_bullet_is_rewritten():
    bullet = "Fachliche Anleitung von zwei Werkstudierenden und einer Junior-Controllerin."
    rewritten, still = await _rewrite({"bullet": bullet})
    assert still == []
    assert [r.incoming for r in rewritten] == [bullet]


@pytest.mark.asyncio
async def test_rewrite_repeating_spoken_sentence_still_refused():
    rewritten, still = await _rewrite({"bullet": SPOKEN})
    assert rewritten == [] and len(still) == 1


@pytest.mark.asyncio
async def test_rewrite_missing_new_value_still_refused():
    rewritten, still = await _rewrite({"bullet": "Fachliche Anleitung von Nachwuchskräften im Team."})
    assert rewritten == [] and len(still) == 1


@pytest.mark.asyncio
async def test_rewrite_provider_raises_still_refused():
    rewritten, still = await _rewrite(exc=RuntimeError("boom"))
    assert rewritten == [] and len(still) == 1


# ---- 4. no_example ------------------------------------------------------

def test_follow_up_lines():
    assert ne.follow_up_line("de") == "Hast du damit gearbeitet, auch ohne konkretes Beispiel?"
    assert ne.follow_up_line("en") == "Have you worked with it, even without a specific example?"
    assert ne.follow_up_line("fr") == ne.follow_up_line("en")


def test_next_item_skips_asked_folded():
    state = {ne.ASKED_KEY: ["make-or-buy"]}
    assert ne.next_item(state, ["  Make-or-BUY ", "Lieferantenaudit"]) == "Lieferantenaudit"
    assert ne.next_item(state, ["Make-or-buy"]) is None


def test_mark_asked_then_take_pending_once():
    state = {}
    ne.mark_asked(state, "g1", "Make-or-buy")
    assert ne.take_pending(state, "g1") == "Make-or-buy"
    assert ne.take_pending(state, "g1") is None


def test_take_pending_other_gap_leaves_pending():
    state = {}
    ne.mark_asked(state, "g1", "Make-or-buy")
    assert ne.take_pending(state, "g2") is None
    assert ne.PENDING_KEY in state
    assert ne.take_pending(state, "g1") == "Make-or-buy"


def test_agent_follow_ups_dedupes():
    out = ne.agent_follow_ups(["A", "A", "B"], "de")
    assert [o["item"] for o in out] == ["A", "B"]
    assert [o["question"] for o in out] == [
        "Zu A: Hast du damit gearbeitet, auch ohne konkretes Beispiel?",
        "Zu B: Hast du damit gearbeitet, auch ohne konkretes Beispiel?",
    ]


@pytest.mark.parametrize(("item", "lang", "line"), [
    ("Make-or-buy-Entscheidungen", "de",
     "Zu Make-or-buy-Entscheidungen: Hast du damit gearbeitet, auch ohne konkretes Beispiel?"),
    ("adult  resuscitation\nevent", "en",
     "About adult resuscitation event: have you worked with it, even without a specific example?"),
    ("x" * 60, "en", "About " + "x" * 60 + ": have you worked with it, even without a specific example?"),
    ("x" * 61, "en", "Have you worked with it, even without a specific example?"),   # too long: plain
    ("   ", "de", "Hast du damit gearbeitet, auch ohne konkretes Beispiel?"),      # empty: plain
    (None, "de", "Hast du damit gearbeitet, auch ohne konkretes Beispiel?"),
    ("SBAR", "fr", "About SBAR: have you worked with it, even without a specific example?"),
])
def test_i6_the_item_stands_in_front_of_the_ruled_line(item, lang, line):
    assert ne.follow_up_line(lang, item) == line
