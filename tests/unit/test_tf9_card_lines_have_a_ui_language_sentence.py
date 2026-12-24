# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""TF-9 (2026-12-23): the notes of the open points were English in a German UI.

Every key the backend gives a card line a sentence for (the agent door's EN words in
``point_rules`` and ``review_signals``) has a catalog sentence in BOTH UI languages, so
the web card, the yellow box and the pre-download notice say it in the person's
language. Before TF-9 five code keys and one note key had none: the web fell back to
the backend's English diagnostic. A new key without its two catalog lines fails here.
"""

import json
from pathlib import Path

from applire.services import point_rules, review_signals

_ROOT = Path(__file__).resolve().parents[2] / "frontend" / "messages"


def _catalog(lang: str) -> dict:
    return json.loads((_ROOT / f"{lang}.json").read_text(encoding="utf-8"))["ats"]["terminalReview"]


def _web_key(key: str) -> str:
    return key.replace(".", "-")


def test_every_code_sentence_has_a_line_in_both_ui_languages():
    keys = (
        set(point_rules.CODE_SENTENCES)
        | set(point_rules.TRUTH_CODE_KEYS)
        | set(review_signals._TRUTH_POINT_SENTENCES)
    )
    for lang in ("de", "en"):
        code = _catalog(lang)["code"]
        missing = sorted(k for k in keys if not str(code.get(_web_key(k), "")).strip())
        assert missing == [], (lang, missing)


def test_every_note_sentence_has_a_line_in_both_ui_languages():
    for lang in ("de", "en"):
        note = _catalog(lang)["note"]
        missing = sorted(k for k in point_rules.NOTE_SENTENCES if not str(note.get(_web_key(k), "")).strip())
        assert missing == [], (lang, missing)


def test_the_new_lines_say_the_agent_doors_words_in_english():
    """MD-G32 (X-9): the agent relays the same words the EN card shows."""
    code = _catalog("en")["code"]
    for key in ("cv.language_mixed", "cv.language_shape", "cv.skills_cap_held", "letter.language", "letter.critic_numeric"):
        assert code[_web_key(key)] == point_rules.CODE_SENTENCES[key], key
    assert _catalog("en")["note"]["cv-skill_twin_left_out"] == point_rules.NOTE_SENTENCES["cv.skill_twin_left_out"]
