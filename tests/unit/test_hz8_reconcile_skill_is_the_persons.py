# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""787:192 / 787:176 / 787:179 (Hazelnut build 8, WP-I): the reconcile prompt's upsert_skill
definition. A skill is what the person THEMSELVES works with; a tool others used belongs to
that work; the name is the answer's own word (no expansion, translation, wider category, or
re-spelled gap label). Evidence lives in the build-8 WP-I report (held-out answers on persisted
synthetic reconcile inputs); this pins the wording the measurement was made on."""
from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT


def _skill_op() -> str:
    # Wave-3 rewrite (Sorbet security-and-gate-2): the op line points at
    # rule 6 (WHAT A SKILL IS); both are read together.
    start = RECONCILE_SYSTEM_PROMPT.index("- upsert_skill:")
    op = RECONCILE_SYSTEM_PROMPT[start:RECONCILE_SYSTEM_PROMPT.index("- upsert_certification", start)]
    i = RECONCILE_SYSTEM_PROMPT.index("6. WHAT A SKILL IS.")
    rule = RECONCILE_SYSTEM_PROMPT[i:RECONCILE_SYSTEM_PROMPT.index("7. TITLES AND POSITIONS.", i)]
    return " ".join((op + " " + rule).split())


def test_a_tool_others_used_is_not_the_persons_skill():
    op = _skill_op()
    assert "A capability the person THEMSELVES has" in op
    assert "a tool the new information says others used (it goes to that work's technologies)" in op
    assert "a duty the answer describes" in op


def test_the_name_is_the_answers_own_word():
    op = _skill_op()
    assert "never an expansion, translation or wider category" in op
    assert "When the answer names no capability of its own, record none." in op
    # the earlier limits stay (the gap label is no longer rendered at all:
    # prompts/reconcile.UNRENDERED_NEW_INFO_KEYS)
    assert "never a term only the question uses" in op
    assert "never counted from dates" in op
