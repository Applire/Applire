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

"""ADR-104 cl. 7, bundle L-E — form: redundancy, pinned facts, scope positioning and the
document language (L18).

Redundancy states one bar to every audience; the pinned and scope blocks read their rule
text from the registry byte for byte (which facts stays code); language.document enters
with a reviewer wording (SG-24) and the code check's predicate is unchanged."""

from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.rules import block_text  # noqa: E402
from applire.rules.registry import REGISTRY, RULES_LEFT_OUT  # noqa: E402


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _letter_prompts():
    from applire.prompts import review_cover_letter as rcl
    from applire.prompts.cover_letter import build_system_prompt

    return {
        "writer": build_system_prompt("en", pipeline="v2"),
        "condense": build_system_prompt("en", pipeline="v2", site="letter_condense:writer"),
        "reviewer": rcl.V2_REVIEW_SYSTEM_PROMPT,
        "terminal": rcl.V2_TERMINAL_REVIEW_SYSTEM_PROMPT,
        "corrector": rcl.V2_COVER_LETTER_REFINEMENT_PROMPT,
        "corrector_final": rcl.v2_corrector_system_prompt(site="letter_terminal_review:corrector"),
    }


# ── redundancy (#668) ────────────────────────────────────────────────────────

def test_redundancy_states_one_bar_and_the_back_reference_to_every_audience():
    p = _letter_prompts()
    for name in ("writer", "condense"):
        assert "state the same fact, achievement or figure twice, in two paragraphs or twice in one" in _flat(p[name]), name
    for name in ("reviewer", "terminal"):
        flat = _flat(p[name])
        assert "A back-reference to something already stated is the remedy, never a finding." in flat, name
        assert "re-state content another paragraph" not in flat, name
    for name in ("corrector", "corrector_final"):
        text = p[name]
        assert text.count("- A REDUNDANCY FINDING (#668)") == 1, name
        assert text.index("- A REDUNDANCY FINDING (#668)") < text.index("- A FIGURE KEEPS WHAT IT COUNTS (784:134)")
    for name, text in p.items():
        assert '"there", "dort", "in that role"' in _flat(text), name


def test_v1_keeps_its_redundancy_wording():
    from applire.prompts import review_cover_letter as rcl
    from applire.prompts.cover_letter import SYSTEM_PROMPT

    assert "one fact, one paragraph" in _flat(SYSTEM_PROMPT)
    assert "back-reference to something already stated" not in _flat(rcl.REVIEW_SYSTEM_PROMPT)


# ── pinned.verbatim (ADR-077) ────────────────────────────────────────────────

_OLD_PIN_EN = (
    "PINNED FACTS (user-selected, REQUIRED):\n"
    "The candidate pinned these facts — each MUST appear in the letter, woven naturally, quoting "
    "the fact's own wording as closely as the sentence allows. State only what the quote states; "
    "never extend or inflate it.")
_OLD_PIN_DE = (
    "PINNED FACTS (vom Kandidaten angeheftet, VERPFLICHTEND):\n"
    "Der Kandidat hat diese Fakten angeheftet — jeder MUSS im Anschreiben erscheinen, natürlich "
    "eingewoben, so nah am Wortlaut des Zitats wie der Satz erlaubt. Nur wiedergeben, was das "
    "Zitat aussagt; niemals erweitern oder aufblähen.")


def test_the_pinned_blocks_read_their_rule_text_from_the_entry_byte_for_byte():
    from applire.schemas.application import FactPin
    from applire.services.pin_reach import pinned_facts_positioning_entry

    assert block_text("pinned.verbatim", "block:pinned_writer#en", kind="letter") == _OLD_PIN_EN
    assert block_text("pinned.verbatim", "block:pinned_writer#de", kind="letter") == _OLD_PIN_DE
    pin = FactPin(entry_type="work", entry_id="w1", quote="Cut scrap from 4.1 % to 2.3 %", targets=["letter"])
    entry = pinned_facts_positioning_entry([pin])
    assert entry["instruction"] == (
        "The candidate PINNED these facts — each must appear in the letter, woven naturally, never "
        'extended: "Cut scrap from 4.1 % to 2.3 %"')


def test_the_condense_keeps_its_pinned_line():
    from applire.prompts.cover_letter import build_condense_prompt

    letter = {"body": {"paragraphs": ["Dear team,", "One.", "Two."]}}
    text = build_condense_prompt(letter, 300, 2, 1, pinned_quotes=["A", "B"], language="en")
    assert ("- The candidate's PINNED FACTS — each of these user-pinned quotes must remain stated "
            '(verbatim in substance): "A"; "B"') in text


# ── scope.positioning (ADR-070) ──────────────────────────────────────────────

def test_the_scope_block_is_byte_identical_and_serves_both_documents():
    from applire.services.scope_requirements import render_scope_positioning_block

    led = [{"concept": "team", "status": "partial", "bar": {
        "kind": "team_scope", "candidate_values": [{"value": 38, "entry": "Weberit", "semantics": "direct reports"}],
        "attested": {"quote": "rund 90 Mitarbeitende", "entry": "Weberit", "unit": "people"}}}]
    block = render_scope_positioning_block(led, "de")
    assert hashlib.sha256(block.encode()).hexdigest() == (
        "79d25f00014ec62b8d5d61057567223be5199612213a4db5bf8fdcc1aef9b1ba")  # 7d348f9f
    assert render_scope_positioning_block([], "de") == ""
    rule = next(r for r in REGISTRY if r.id == "scope.positioning")
    assert rule.documents == frozenset({"letter", "cv"})


# ── language.document (L18) ──────────────────────────────────────────────────

_NAMES = "keeps its recorded form in every language"


def test_l18_enters_and_every_audience_states_the_names_bar():
    assert not any(k.startswith("L18 ") for k in RULES_LEFT_OUT)
    p = _letter_prompts()
    for name in ("writer", "condense", "reviewer", "terminal"):
        assert _NAMES in _flat(p[name]), name
    for name in ("reviewer", "terminal"):
        assert _flat(p[name]).count("THE DOCUMENT LANGUAGE (L18).") == 1, name
    doc = block_text("language.document", "block:document_language", kind="letter", values={"name": "ENGLISH"})
    assert doc.startswith("DOCUMENT LANGUAGE: ENGLISH. Every sentence of the letter body you return is written in ENGLISH. ")
    assert _NAMES in doc


def test_the_code_checks_sentences_and_predicate_are_unchanged():
    from applire.services.letter_v2 import letter_language_fact, letter_language_issues_fn, render_letter_language_block

    letter = {"body": {"paragraphs": ["Sehr geehrte Damen und Herren,",
                                      "I have led the production planning team for six years now.",
                                      "Ich leite seit sechs Jahren die Produktionsplanung in unserem Werk."]}}
    fact = letter_language_fact(letter, "de")
    assert len(fact.foreign) == 1
    block = render_letter_language_block(fact)
    assert block.endswith(
        "Each of these sentences is a blocking issue: ask for it in GERMAN (Deutsch), same facts. Names "
        "(employers, titles, products, certifications) are not sentences and are never part of this finding.\n"
        '  - "I have led the production planning team for six years now."')
    issue = letter_language_issues_fn("de")(letter)[0].text
    assert issue.endswith('Rewrite these sentence(s) in GERMAN (Deutsch), same facts: '
                          '"I have led the production planning team for six years now."')


def test_the_edit_and_editor_prompts_are_byte_identical():
    from applire.prompts import review_rewrite as rr

    for name, digest in (
        ("REVIEW_REWRITE_SYSTEM_PROMPT", "0d2f2e93cf2b56ef3b9a6845cc863003c9380d826f4cfd8d6cf814f35cd0b162"),
        ("REVIEW_FIGURE_REWRITE_SYSTEM_PROMPT", "8f85800e2f789a5b7fe8cc9f218102200b3314436444ed741cb851a7b491c578"),
        ("DELIVERY_EDIT_SYSTEM_PROMPT", "cb98c40378633d49509fd21371c10cd0d6eb9097c1da7b202f1c550ccfeeb54c"),
    ):
        assert hashlib.sha256(getattr(rr, name).encode()).hexdigest() == digest, name


def test_the_v1_writer_opens_as_before():
    from applire.prompts.cover_letter import SYSTEM_PROMPT, build_system_prompt

    assert build_system_prompt("de", pipeline="v1") == SYSTEM_PROMPT
    assert _NAMES not in SYSTEM_PROMPT
