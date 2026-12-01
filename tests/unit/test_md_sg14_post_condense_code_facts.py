# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""MD-SG14 fix: the review-only round after the shortening pass keeps the code facts
of the letter it reviewed.

The round that W3-3c built stored every BLOCKING check finding still open on the
shortened letter as a code fact of the delivered letter's final review
(``check_keys``): the page length, the language, and the truth families of
``_letter_v2_findings``. MD-SG14 moved that round onto the shared review-only round,
which at first stored only the reviewer's verdict. These tests pin, family by family,
that the card, the agent door and the hold state are what they were before MD-SG14, and
that the complement is unchanged.

The families are enumerated from the code (``_v2_checks_fn``, ``_letter_v2_findings``,
``_V2_ADVISORY_FAMILIES`` and the two checks of ``_terminal_review_letter``). A test
fails when a family is added there and not here.

Real render path, REAL ``review_and_refine`` on the terminal chain, scripted provider,
synthetic persona, no provider calls."""
from __future__ import annotations

import inspect
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))
sys.path.insert(0, str(Path(__file__).parent))

import test_md_sg14_post_condense_review as md  # noqa: E402
from test_gb_h2_letter_final_review import _held, _row  # noqa: E402
from test_letter_v2 import _site_prompt_without_the_shared_context, db, v2  # noqa: E402,F401

#: Every BLOCKING code fact the post-shortening round stored before MD-SG14, from the
#: code: ``_v2_checks_fn`` (the language fact, and each ``_letter_v2_findings`` family
#: outside ``_V2_ADVISORY_FAMILIES``) and ``_terminal_review_letter``'s page and
#: new-figure checks. Value: the hold count and the agent door's point keys before
#: MD-SG14 (measured on the base commit, real loop). A page or language fact is shown
#: as advice and holds nothing; a truth family is one point.
BLOCKING = {
    "letter.language": (None, []),
    "letter.limit_held": (1, ["letter.limit_held"]),
    "letter.names": (1, ["letter.names"]),
    "letter.identifier": (1, ["letter.identifier"]),
    "letter.duration": (1, ["letter.duration"]),
    "letter.availability": (1, ["letter.availability"]),
    "letter.new_figure": (1, ["letter.new_figure"]),
}
#: Advisory check findings: never stored as a code fact of the round.
ADVISORY = ("letter.figure", "letter.limit")


def _families_in_source() -> set[str]:
    from applire.services import cover_letter as cl

    src = inspect.getsource(cl._letter_v2_findings)
    return set(re.findall(r'LetterFinding\(\s*"([a-z_]+)"', src))


def test_the_enumerated_families_are_the_codes_families():
    from applire.services import cover_letter as cl

    families = _families_in_source()
    assert {f"letter.{f}" for f in families} == (set(BLOCKING) - {"letter.language", "letter.new_figure"}) | set(ADVISORY)
    assert {f"letter.{f}" for f in cl._V2_ADVISORY_FAMILIES} == set(ADVISORY)
    assert 'check="letter.language"' in inspect.getsource(cl._v2_checks_fn)
    terminal = inspect.getsource(cl._terminal_review_letter)
    assert set(re.findall(r'check="(letter\.[a-z_]+)"', terminal)) == {"letter.page_length", "letter.new_figure"}


def _inject(key: str):
    """One open check finding of ``key`` on every draft the letter's checks read."""
    import applire.services.cover_letter as cl
    from applire.services.reviewer import CheckFinding

    real = cl._v2_checks_fn

    def factory(*a, **kw):
        fn = real(*a, **kw)
        return lambda d: [*fn(d), CheckFinding(check=key, text=f"Open fact {key}.", blocking=key not in ADVISORY)]

    return patch.object(cl, "_v2_checks_fn", factory)


def _agent(row) -> dict | None:
    from applire.mcp.server import _open_points_envelope

    rec = SimpleNamespace(ats_report={"checks": [row]}, truthfulness_report=None, review_state=None,
                          audit_state=None, letter_data={"body": {"paragraphs": ["x"]}}, id="x")
    env = _open_points_envelope(rec)
    return env and {"count": env["count"], "points": [f["key"] for f in env["findings"]],
                    "advice": len(env.get("advice") or [])}


def _code_keys(rec) -> list[str]:
    return [k for _, k in rec["audit"]["terminal_review"].check_issues]


@pytest.mark.asyncio
@pytest.mark.parametrize("key", sorted(BLOCKING))
async def test_each_blocking_code_fact_after_the_shortening_is_stored_shown_and_holds_as_before(db, v2, key):  # noqa: F811
    held, points = BLOCKING[key]
    with _inject(key):
        rec = await md._run(db, post_verdicts=[md._APPROVE])
    assert _code_keys(rec) == [key]
    row = _row(rec)
    assert row["details_key"] == "terminal-review-open"
    assert [(n.get("kind"), n.get("key")) for n in row["notes"]] == [("code", key)]
    assert _held(row) == held
    agent = _agent(row)
    assert agent["points"] == points and agent["count"] == len(points)
    assert md._post_calls(rec, "correct") == []  # W3-3a: nothing rewrites the shortened letter


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ADVISORY)
async def test_an_advisory_check_finding_after_the_shortening_is_no_code_fact(db, v2, key):  # noqa: F811
    with _inject(key):
        rec = await md._run(db, post_verdicts=[md._APPROVE])
    assert _code_keys(rec) == []
    row = _row(rec)
    assert row["details_key"] == "terminal-review-clean" and _held(row) is None


# ── the case the stand-alone gate caught: still over the page norm after the shortening ──

@pytest.mark.asyncio
@pytest.mark.parametrize(("verdicts", "classes", "held", "points", "advice", "findings"), [
    # (the reviewer's answers after the shortening, their classes,
    #  hold, agent points, agent advice lines, the reviewer's own finding notes)
    ([md._APPROVE], None, None, [], 1, 0),
    ([md._reject(md.TRUTH)], ["truth"], 1, ["finding"], 1, 1),
    ([md._reject(md.FORM)], ["form"], None, [], 2, 1),
    # a rejection that names nothing while a code fact is open: the fact is its reason
    # (``_is_unnamed_open``), as before MD-SG14 — no unnamed point
    ([md._NAMELESS, md._NAMELESS], None, None, [], 1, 0),
], ids=["approve", "truth", "form", "nameless"])
async def test_a_letter_still_over_the_page_norm_keeps_its_page_fact(
    db, v2, verdicts, classes, held, points, advice, findings,  # noqa: F811
):
    rec = await md._run(db, post_verdicts=verdicts, classes=classes, post_pages=2)
    assert _code_keys(rec) == ["letter.page_length"]
    row = _row(rec)
    assert row["details_key"] == "terminal-review-open"
    kinds = [(n.get("kind"), n.get("key")) for n in row["notes"]]
    assert kinds.count(("code", "letter.page_length")) == 1
    assert sum(1 for k, _ in kinds if k == "finding") == findings
    assert _held(row) == held
    assert _agent(row) == {"count": len(points), "points": points, "advice": advice}
    assert md._post_calls(rec, "correct") == []


@pytest.mark.asyncio
async def test_the_page_fact_never_reaches_the_class_call(db, v2):  # noqa: F811
    rec = await md._run(db, post_verdicts=[md._reject(md.TRUTH)], classes=["truth"], post_pages=2)
    class_prompts = md._post_calls(rec, "class")
    assert class_prompts and all("letter.page_length" not in p for p in class_prompts)


# ── the complement: nothing changes where no code fact is open ─────────────────────────

@pytest.mark.asyncio
async def test_a_clean_letter_within_the_norm_is_not_held_and_gains_no_point(db, v2):  # noqa: F811
    rec = await md._run(db, post_verdicts=[md._APPROVE])
    assert _code_keys(rec) == []
    row = _row(rec)
    assert row["details_key"] == "terminal-review-clean"
    assert row.get("notes", []) == [] and _held(row) is None and _agent(row) is None


@pytest.mark.asyncio
async def test_a_nameless_rejection_without_an_open_fact_is_still_the_one_open_point(db, v2):  # noqa: F811
    from applire.services.terminal_review_outcome import UNNAMED_REJECTION_KEY

    rec = await md._run(db, post_verdicts=[md._NAMELESS, md._NAMELESS])
    assert _code_keys(rec) == []
    row = _row(rec)
    assert [(n.get("kind"), n.get("key")) for n in row["notes"]] == [("code", UNNAMED_REJECTION_KEY)]
    assert _held(row) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("post_pages", [1, 2])
async def test_a_round_without_a_verdict_folds_no_code_fact_in(db, v2, post_pages):  # noqa: F811
    """The reviewer call after the shortening times out: unknown stays unknown, and the
    stored final review is the one stored before MD-SG14 for that case (measured on the
    base commit: the earlier round's outcome, no code fact of this round)."""
    from applire.exceptions import LLMTimeoutError

    rec = await md._run(db, post_verdicts=[LLMTimeoutError("timed out")], post_pages=post_pages)
    assert _code_keys(rec) == []
    row = _row(rec)
    assert row["details_key"] == "terminal-review-clean-code-open"
    assert row.get("notes", []) == [] and _held(row) is None
