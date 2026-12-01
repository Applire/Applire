# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MD-SG25 (re-probe V-9): the merge keeps a limit the person states on their OWN
part in shared work, in the same bullet as the fact.

Re-probe on 4b566b3d: „Seit 2023 erstelle ich darin die konsolidierten Quartalszahlen
mit. Verantwortlich zeichnet unsere Leiterin Rechnungswesen; ich bin dafür die
operative Nummer zwei." was stored as „Seit 2023 Erstellung der konsolidierten
Quartalszahlen." Neither merge prompt had a rule for it (#860's sentence covers a
RESULT given to someone else). Measured on gpt-6-luna@eu (report-md-sg25.md): the
two persisted calls LOST 0/10 each (shipped 8/20 and 6/10), eight constructed
limits kept 9-10/10 each, no limit invented on plain own work (0/40) and no lead
turned into a share (0/20). This pins the sentence where it was measured: in
add_bullets, right after the #860 owner sentence.

Run:
    LLM_PROVIDER=mistral DATABASE_URL=sqlite+aiosqlite:///:memory: PYTHONPATH=backend \\
      python3 -m pytest tests/unit/test_md_sg25_part_limit_prompt.py -q
"""
import sys
from pathlib import Path

_backend = Path(__file__).resolve().parents[2] / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT  # noqa: E402

_PART = "The same holds for the person's own PART in a task"
_OWNER = "never written as the person's own achievement."


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_part_limit_sentence_is_in_the_merge_prompt_once():
    flat = _flat(RECONCILE_SYSTEM_PROMPT)
    assert flat.count(_PART) == 1
    for words in ("someone else is responsible or signs off", "they deputise, assist,",
                  "work under someone's lead or do it with others", "their share of a larger whole",
                  "stays in the bullet with the fact"):
        assert words in flat, words


def test_it_follows_the_owner_sentence_inside_add_bullets():
    flat = _flat(RECONCILE_SYSTEM_PROMPT)
    owner = flat.index(_OWNER)
    part = flat.index(_PART)
    assert owner < part < owner + len(_OWNER) + 5
    # still inside the add_bullets op description (before the next op's heading)
    assert flat.rfind("add_bullets", 0, part) > flat.rfind("set_summary", 0, part)


_LANG = "A bullet is written in the language of the answer it comes from"


def test_a_bullet_is_written_in_the_language_of_its_answer():
    """MD-SG25 round 2: live line 3688 (a German answer) was stored as English
    bullets; with this sentence 0/20 (the text before it 9/40). An import keeps
    the document's language; a term quoted in another language stays as said."""
    flat = _flat(RECONCILE_SYSTEM_PROMPT)
    assert flat.count(_LANG) == 1
    for words in ("from an imported document, the document's language",
                  "a term the answer quotes in another language kept as said"):
        assert words in flat, words
    # it follows the part-limit sentence, still inside add_bullets
    part = flat.index(_PART)
    lang = flat.index(_LANG)
    assert part < lang < flat.index("NOT A SECOND TIME", part)
