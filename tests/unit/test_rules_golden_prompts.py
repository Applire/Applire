# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-104 cl. 7, step 0a — THE PROOF: every assembled system and user prompt of the
fixture documents equals the pre-step prompt byte for byte.

The golden prompts in ``tests/fixtures/rules_golden/`` were captured from the
pre-step code (6eb5d908, v0.47.0-beta) by this same module with
``RULES_GOLDEN_CAPTURE=1``, before the first code change of the rule registry:

    RULES_GOLDEN_CAPTURE=1 LLM_PROVIDER=mistral DATABASE_URL=sqlite+aiosqlite:///:memory: \\
        PYTHONPATH=backend python3 -m pytest tests/unit/test_rules_golden_prompts.py -p no:cacheprovider

A capture run writes the files and passes; every other run compares. The driver
(``_rules_golden_chains``) runs the v2 letter and CV chains in-process with a
recording provider (real ``review_and_refine`` on every loop, the truth round, the
condense, the terminal review) and the delivery-edit builders directly. Each call is
stored as the SHA-256 and length of its system and user prompt; the texts are stored
once each, so a failure prints the first differing call and its diff.
Synthetic personas; no provider call leaves the process.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_here = Path(__file__).parent
_backend = _here.parent.parent / "backend"
for p in (str(_backend), str(_here)):
    if p not in sys.path:
        sys.path.insert(0, p)

import _rules_golden_chains as chains  # noqa: E402

GOLDEN_DIR = _here.parent / "fixtures" / "rules_golden"
CAPTURE = os.environ.get("RULES_GOLDEN_CAPTURE") == "1"

SCENARIOS = ("letter_en", "letter_de_availability", "cv_en", "cv_de", "builders", "blocks",
             "cv_segmented_en", "cv_language_de")

#: ``blocks`` was added after the first wiring commit and captured from an archive of
#: the pre-step tree (``git archive d0c22e84``: the code of 6eb5d908 plus this driver).
CAPTURED_FROM = {
    # ADR-104 cl. 7 (bundle C-A, CV claims): the first CV re-capture.
    "cv_en": "6eb5d908 (v0.47.0-beta), before ADR-104 step 0a; re-captured at bundle C-A (CV claims): the writer system (the achievement sentence at GB-31's bar), both reviewer systems (FOREIGN CAUSE, INVENTED LIMIT), both corrector systems (fix, figure, agency); every user prompt byte-identical; at bundle C-B (MD-RR28): both reviewer systems (the framing remedy at GB-31's bar, the ';' join sentence); at bundle C-B part 2: the writer system (rule 7's backing sentence) and both reviewer systems (skills list, listed-only); at TF-12 (2026-12-23): the writer system (rule 5, a summary figure names its employer) and both corrector systems (no remark about the profile); re-captured at #895 (2026-12-25): the education bullets in the writer's and the corrector's text",
    "cv_de": "6eb5d908 (v0.47.0-beta), before ADR-104 step 0a; re-captured at bundle C-A (CV claims): the writer system (the achievement sentence at GB-31's bar), both reviewer systems (FOREIGN CAUSE, INVENTED LIMIT), both corrector systems (fix, figure, agency); every user prompt byte-identical; at bundle C-B (MD-RR28): both reviewer systems (the framing remedy at GB-31's bar, the ';' join sentence); at bundle C-B part 2: the writer system (rule 7's backing sentence) and both reviewer systems (skills list, listed-only); at TF-12 (2026-12-23): the writer system (rule 5, a summary figure names its employer) and both corrector systems (no remark about the profile); re-captured at #895 (2026-12-25): the education bullets in the writer's and the corrector's text",
    # ADR-104 cl. 7 item 2 (family 2, the employer run): the figure-ownership block (its
    # closer) and the letter-figure finding re-captured; every other block byte-identical.
    "builders": "6eb5d908 (v0.47.0-beta), before ADR-104 step 0a; at family P the class call's two "
                "system prompts (plain, with profile) were added, captured from 938689ea's code before "
                "the move (git archive + this driver)",
    # MD-RR31 (delivery tier): captured from fc6ca8b7's code (git archive + this driver)
    # BEFORE the segmented writer, the CV pinned facts and the language rounds' sites
    # read the registry — the proof that the move changed no byte.
    "cv_segmented_en": "fc6ca8b7 code (git archive + this driver), before the segmented writer's rules moved into the registry (MD-RR31); at TF-12 (2026-12-23): the segmented summary system (a summary figure names its employer) and both corrector systems (no remark about the profile); re-captured at #895 (2026-12-25): the education bullets in the writer's and the corrector's text",
    "cv_language_de": "fc6ca8b7 code (git archive + this driver): the cv_language corrector and the #759 recheck (reviewer, corrector) (MD-RR31); at TF-12 (2026-12-23): the writer system (rule 5, a summary figure names its employer) and both corrector systems (no remark about the profile); re-captured at #895 (2026-12-25): the education bullets in the writer's and the corrector's text",
    "blocks": "6eb5d908 code (git archive of d0c22e84 + this driver), before ADR-104 step 0a; "
              "re-captured at family 2 (employer run): block:figure_ownership, "
              "block:letter_figure_finding; at bundle L-A (family 6): block:role_titles; at bundle "
              "L-B (family 4): block:coverage_retention (the letter's soft list); the CV pinned-facts "
              "blocks (block:pinned_cv_*) added at MD-RR31, captured from fc6ca8b7's code (git archive "
              "+ this driver) before they read the registry",
    # ADR-104 cl. 7 item 1 (family 1, the letter's length) and item 2 (family 2, the employer
    # run): re-captured; every other call of these scenarios is byte-identical to the
    # 6eb5d908 capture.
    "letter_en": "6eb5d908, re-captured at family 1 (length): writer system+user, both reviewers "
                 "system+user, condense system; at family 2 (employer run): both reviewers "
                 "system+user (check 2, the figure closer), every corrector system (drafting, "
                 "final review, truth round); at the family-2 re-measure (MD-RR17): the writer and condense "
                 "systems, both reviewer systems (check 2b), every corrector system"
                 "; at bundle L-A (families 6, 8, 11, 13): both reviewer systems (titles, availability, ended station), every corrector system (titles, availability, ended station, employer facts), every reviewer and corrector user prompt (the RECORDED JOB TITLES block)"
                 "; at bundle L-B (families 4, 9, 10): both reviewer systems (listed-only), every corrector system (DO NOT CLAIM), every corrector user prompt (the keep list)"
                 "; at bundle L-C (family 7): the writer user prompt, every reviewer and corrector user prompt (the gap ladder's sentence rule), every corrector system (PRESERVE)"
                 "; at bundle L-D (families 3, 14): the writer and condense systems (the cause rule at GB-31's bar), both reviewer systems (FOREIGN CAUSE, WHAT IT COUNTS), every corrector system (A FINDING IS MET BY FIXING THE CLAIM)"
                 "; at bundle L-E (redundancy, pinned, scope, L18): the writer and condense systems (one fact, one place; the names sentence), both reviewer systems (REDUNDANCY back-reference, THE DOCUMENT LANGUAGE (L18)), every corrector system and the corrector user prompt (REDUNDANCY FINDING, the names sentence); pinned and scope blocks, editors and the delivery edit byte-identical",
    "letter_de_availability": "6eb5d908, re-captured at family 1 (length): writer system+user, both "
                              "reviewers system+user, condense system; at family 2 (employer run): "
                              "both reviewers system+user (check 2, the figure closer), every "
                              "corrector system (drafting, final review, truth round); at the family-2 "
                              "re-measure (MD-RR17): the writer and condense systems, both reviewer "
                              "systems (check 2b), every corrector system"
                              "; at bundle L-A (families 6, 8, 11, 13): both reviewer systems (titles, availability, ended station), every corrector system (titles, availability, ended station, employer facts), every reviewer and corrector user prompt (the RECORDED JOB TITLES block)"
                 "; at bundle L-B (families 4, 9, 10): both reviewer systems (listed-only), every corrector system (DO NOT CLAIM), every corrector user prompt (the keep list)"
                 "; at bundle L-C (family 7): the writer user prompt, every reviewer and corrector user prompt (the gap ladder's sentence rule), every corrector system (PRESERVE)"
                 "; at bundle L-D (families 3, 14): the writer and condense systems (the cause rule at GB-31's bar), both reviewer systems (FOREIGN CAUSE, WHAT IT COUNTS), every corrector system (A FINDING IS MET BY FIXING THE CLAIM)"
                 "; at bundle L-E (redundancy, pinned, scope, L18): the writer and condense systems (one fact, one place; the names sentence), both reviewer systems (REDUNDANCY back-reference, THE DOCUMENT LANGUAGE (L18)), every corrector system and the corrector user prompt (REDUNDANCY FINDING, the names sentence); pinned and scope blocks, editors and the delivery edit byte-identical",
}


@pytest.fixture(autouse=True)
def _v2_with_the_shared_context(monkeypatch):
    """The production shape: both pipelines v2, the shared context at its default arm c."""
    monkeypatch.setenv("LETTER_PIPELINE", "v2")
    monkeypatch.setenv("CV_PIPELINE", "v2")
    monkeypatch.setenv("PROMPT_CONTEXT", "c")


@pytest_asyncio.fixture
async def db():
    from applire.db.session import Base
    import applire.models  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def run_scenario(name: str, db) -> list[dict]:
    if name == "letter_en":
        return await chains.capture_letter(db, language="en", pre_gen={})
    if name == "letter_de_availability":
        return await chains.capture_letter(
            db, language="de",
            pre_gen={"availability": "3 Monate Kündigungsfrist",
                     "motivation": "Die Integrationsplattform der Nordlicht Therapeutics SE reizt mich."})
    if name == "cv_en":
        return await chains.capture_cv(db, language="en")
    if name == "cv_de":
        return await chains.capture_cv(db, language="de")
    if name == "cv_segmented_en":
        return await chains.capture_cv(db, language="en", segmented=True)
    if name == "cv_language_de":
        return await chains.capture_cv(db, language="de", language_rounds=True)
    if name == "builders":
        return chains.capture_builders()
    if name == "blocks":
        return chains.capture_blocks()
    raise KeyError(name)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def serialise(name: str, calls: list[dict]) -> dict:
    texts: dict[str, str] = {}
    rows = []
    for c in calls:
        row = {"kind": c["kind"], "site": c["site"]}
        for part in ("system", "prompt"):
            h = _sha(c[part])
            texts[h] = c[part]
            row[f"{part}_sha256"] = h
            row[f"{part}_chars"] = len(c[part])
        rows.append(row)
    captured_from = CAPTURED_FROM.get(name, "6eb5d908 (v0.47.0-beta), before ADR-104 step 0a")
    return {"scenario": name, "captured_from": captured_from,
            "calls": rows, "texts": texts}


def load(name: str) -> dict:
    return json.loads((GOLDEN_DIR / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.asyncio
@pytest.mark.parametrize("name", SCENARIOS)
async def test_every_assembled_prompt_is_byte_identical_to_the_pre_step_prompt(name, db):
    calls = await run_scenario(name, db)
    got = serialise(name, calls)
    path = GOLDEN_DIR / f"{name}.json"
    if CAPTURE:
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8")
        return
    want = load(name)
    assert len(got["calls"]) == len(want["calls"]), (
        f"{name}: {len(got['calls'])} calls now, {len(want['calls'])} before — "
        f"sites now {[c['site'] for c in got['calls']]}"
    )
    for i, (g, w) in enumerate(zip(got["calls"], want["calls"])):
        assert g["site"] == w["site"], f"{name} call {i}: site {g['site']} != {w['site']}"
        for part in ("system", "prompt"):
            if g[f"{part}_sha256"] != w[f"{part}_sha256"]:
                diff = "\n".join(difflib.unified_diff(
                    want["texts"][w[f"{part}_sha256"]].splitlines(),
                    got["texts"][g[f"{part}_sha256"]].splitlines(),
                    "pre-step", "now", lineterm="", n=2))
                pytest.fail(f"{name} call {i} ({g['site']}): the {part} prompt changed\n{diff[:6000]}")


@pytest.mark.parametrize("name", SCENARIOS)
def test_the_golden_capture_reaches_every_contributing_call(name):
    """The fixture is a proof only of what it exercised: name the calls it holds."""
    if CAPTURE:
        pytest.skip("capture run")
    sites = {c["site"] for c in load(name)["calls"]}
    expected = {
        "letter_en": {"cover_letter:writer", "cover_letter:reviewer", "cover_letter:corrector",
                      "letter_terminal_review:reviewer", "letter_terminal_review:corrector",
                      "letter_condense:writer", None},
        "letter_de_availability": {"cover_letter:writer", "cover_letter:reviewer",
                                   "cover_letter:corrector", "letter_terminal_review:reviewer",
                                   "letter_terminal_review:corrector", "letter_condense:writer", None},
        "cv_en": {"cv:writer", "cv_tailoring:reviewer", "cv_tailoring:corrector",
                  "cv_terminal_review:reviewer", "cv_terminal_review:corrector"},
        "cv_de": {"cv:writer", "cv_tailoring:reviewer", "cv_tailoring:corrector",
                  "cv_terminal_review:reviewer", "cv_terminal_review:corrector"},
        "cv_segmented_en": {"cv_segmented:outline", "cv_segmented:work", "cv_segmented:summary",
                            "cv_segmented:skills", "cv_segmented:projects", "cv_tailoring:reviewer",
                            "cv_tailoring:corrector", "cv_terminal_review:reviewer",
                            "cv_terminal_review:corrector"},
        "cv_language_de": {"cv:writer", "cv_language:reviewer", "cv_language:corrector",
                           "cv_language_recheck:reviewer", "cv_language_recheck:corrector",
                           "cv_terminal_review:reviewer", "cv_terminal_review:corrector"},
        "builders": {"terminal_point_class:plain", "terminal_point_class:profile"},
        "blocks": {"block:word_floor", "block:role_titles", "block:employer_record:True",
                   "block:employer_record:False", "block:figure_ownership",
                   "block:ledger_writer:letter", "block:ledger_writer:cv", "block:ledger_reviewer",
                   "block:coverage_retention", "block:letter_figure_finding",
                   "block:cv_gap_hint:None:False:False", "block:cv_gap_hint:None:True:True",
                   "block:cv_gap_hint:Kestrel Logistik GmbH:False:False",
                   "block:pinned_cv_writer:en", "block:pinned_cv_writer:de",
                   "block:pinned_cv_corrector", "block:pinned_cv_check"},
    }[name]
    missing = expected - sites
    assert not missing, f"{name}: the capture never reached {missing}"
