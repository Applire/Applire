# Copyright (C) 2024-2026 Tobias Rosenbaum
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

"""
E047 / ADR-056 — Agent-usage guide & honesty contract.

Covers US262 (one canonical guide served through four layers) and US263's
CI drift guard + always-on surface budget.

Run:
    pytest tests/unit/test_mcp_agent_guide.py -v
"""
import asyncio
import json

import pytest

# ADR-056 §4 target ≈ 3.5k tokens for the serialized tool surface. Budget in
# chars (≈ tokens * 4) with headroom so an added tool doesn't instantly trip
# it, while still catching a slide back toward the 17.5k-char baseline.
# A genuinely new tool has irreducible always-on cost (name + params + schema);
# the ceiling tracks the tool count. 15,000 (25 tools) → 16,000 when resolve_gap
# (ADR-054, the 26th tool) landed at a lean ~595 chars → 17,500 when the three
# Master-Profile-Health tools landed (#58, ADR-054 amended 2026-09-11: 27 → 30
# tools at 365 / 329 / 524 chars, measured total 15,951 → 17,169). Prose bloat on
# EXISTING tools must still be reclaimed into the guide, not absorbed by raising
# this — which is why the per-tool ceiling below is asserted alongside the total.
# L-4 (founder 2026-10-22): raised from 17,500 for the six letter inputs that
# mirror the web form (788:L1); the overshoot is input schema, not prose.
# Sorbet WP-Q10 (2026-11-17): raised from 17,800 for the 32nd tool,
# `confirm_posting_terms` (ruling Q10-6), and generate_cv's one-sentence
# `needs_confirmation` contract; the honesty guidance lives in the guide.
# Sorbet WP-C (2026-11-23): raised from 18,300 for the 33rd tool,
# `decide_open_points` (423 chars; C-1 recommendation B, the agent relays the
# person's answer on the open points that hold a CV's download).
# Sorbet MD-G9 fix round (2026-11-23): raised from 18,750 for decide_open_points'
# `basis` parameter (D-9: the agent relays the basis the human saw; the description
# was shortened to keep the raise to the parameter itself).
# Sorbet gate-blockers WP-M (2026-11-28): raised from 18,850 for send_message's
# optional `no_figure` parameter (#856, RULING M-5a); the description is
# unchanged, the guidance lives in the guide.
# #856 RULING M-13 (agent door): raised from 18,900 for the two new tools
# propose_figure_out / apply_figure_out (one-line descriptions, ~1,000 chars of
# schema); the guidance lives in the guide.
# Sorbet SG2-F (2026-11-30): raised from 19,900 for the 36th tool, take_out_point
# (469 chars: the web card's "Entfernen" at the agent door, a one-line description);
# the guidance lives in the guide.
# ADR-107 (2026-12-07): open_points named in three tool descriptions (measured 20,333 ->
# 20,503 chars, +170); raised from 20,400 by that delta plus 30.
# TF-6 (ADR-099 cl. 11 am. 2026-12-23): raised from 20,600 for the tool
# answer_other_facts (471 chars, a one-line description; measured 20,548 ->
# 21,019); the guidance lives in the guide.
# ADR-109 (#888, 2026-12-25): raised from 21,070 for the two tools get_import_status
# (292 chars) and settle_import_file (325 chars), both with one-line descriptions
# (measured 21,019 -> 21,636); the guidance lives in the guide.
# ADR-110 (#889, 2026-12-25): raised from 21,070 for the tool swap_name_languages and
# send_message's `outcome` parameter (measured 21,019 -> 21,578 chars, one-line texts);
# the guidance lives in the guide.
# Both together (release 2): 21,019 + 617 + 559 = 22,195 measured.
# ADR-112 (#894, 2026-12-26): raised for the tool change_cv_certificate (one description
# of two lines, measured 22,195 -> 22,775); the guidance lives in the guide.
TOOL_SURFACE_CHAR_BUDGET = 22_830

# No single tool may cost more than this. `update_application` (2,053 chars) is
# the grandfathered exception and the reason the rule exists: the budget went
# 99.7 % full in Nougat build 1 (Agent collector #676) because one fat tool ate
# the headroom of every future one. New tools are lean or they do not land.
PER_TOOL_CHAR_CEILING = 1_100
_GRANDFATHERED_FAT_TOOLS = {"update_application"}


def _guide() -> str:
    from applire.mcp.server import _load_guide

    return _load_guide()


# ---------------------------------------------------------------------------
# US262 — the canonical guide and its four delivery layers
# ---------------------------------------------------------------------------


def test_guide_loads_and_carries_the_mandated_sections():
    """ADR-056 §2 content contract: path choice, honesty contract (both
    halves), story-selection contract, gotchas, helper framing."""
    guide = _guide()
    assert len(guide) > 2000  # substantive, not a stub
    lowered = guide.lower()
    for marker in (
        "honesty",           # the contract itself
        "get_guide",         # self-reference so agents can re-fetch
        "submit_claims",     # à-la-carte door
        "render_document",
        "audit_document",
        "schema://",         # read-before-call pattern
        "create_application",  # UI-visibility gotcha
        "never fabricate",   # the expected-of-the-agent core rule
        "story",             # BYOI story-selection contract (ADR-055 ruling)
    ):
        assert marker in lowered, f"guide is missing mandated content: {marker!r}"


def test_guide_describes_the_parking_import_cv_now_performs():
    """#367 (rulings A-4 / V-2) — the inverse of the pin this test used to hold.

    Until 2026-09-13 `evaluate_merge_gate` had exactly ONE call site
    (`upload_cv`), so `import_cv` always auto-merged and the guide was required
    to SCOPE the held-merge section away from this channel ("always merges",
    "never parks", open Bug #367). The ingest is now one function behind all
    three doors, so both of those sentences became false the moment the gate
    moved — and a guide that still said them would talk an agent out of reading
    the very field that tells it nothing was merged.

    The test is inverted rather than deleted, because the failure mode is
    symmetric: the guide must describe the outcome the tool actually has.
    """
    guide = _guide()
    lowered = guide.lower()

    # The retired promise must be gone, in both of its old spellings.
    assert "always merges" not in lowered, (
        "the guide still tells agents import_cv always merges — it can park"
    )
    assert "never parks" not in lowered

    # And the live contract must be stated where an agent will meet it.
    assert "#367" in guide
    for marker in ("gated", "staged_id", "hold_reason", "resolve_held_merge"):
        assert marker in lowered, f"guide does not name the hold's {marker!r}"
    assert "held_merges" in lowered, (
        "the guide must point at the read that carries the two names — they are "
        "deliberately absent from import_cv's own reply (black-box invariant)"
    )


def test_guide_states_uniform_90d_ttl_and_no_24h_fiction():
    """The 2026-07-19 adversarial fact-check refuted the '24h agent TTL' —
    the guide must state the real, uniform TTL from constants.py and must
    not resurrect the fiction."""
    from applire.constants import GENERATED_DOCUMENTS_TTL_DAYS

    guide = _guide()
    assert str(GENERATED_DOCUMENTS_TTL_DAYS) in guide
    lowered = guide.lower()
    assert "24h" not in lowered and "24 hours" not in lowered


@pytest.mark.asyncio
async def test_get_guide_tool_returns_guide_and_version():
    from applire.mcp.server import GUIDE_VERSION, get_guide

    result = await get_guide()
    assert result["guide"] == _guide()
    assert result["version"] == GUIDE_VERSION
    assert GUIDE_VERSION  # non-empty, date-stamped revision


@pytest.mark.asyncio
async def test_guide_resource_serves_identical_content():
    from applire.mcp.server import resource_guide_usage

    assert await resource_guide_usage() == _guide()


@pytest.mark.asyncio
async def test_guide_prompt_registered_and_serves_identical_content():
    from applire.mcp.server import mcp, prompt_how_to_use_applire

    prompts = await mcp.list_prompts()
    assert "how-to-use-applire" in {p.name for p in prompts}
    assert await prompt_how_to_use_applire() == _guide()


def test_server_instructions_carry_pointer_and_honesty_core():
    """ADR-056 §1(d): the initialize-handshake instructions reach even a
    guide-skipping agent — identity, get_guide pointer, honesty core."""
    from applire.mcp.server import mcp

    instructions = mcp.instructions
    assert instructions and "get_guide" in instructions
    assert "fabricate" in instructions.lower()
    # short by design (~120 tokens): always-on context where injected
    assert len(instructions) < 800


def test_get_guide_description_obeys_the_slim_convention():
    """The guidance tool itself must not be fat (E047 trap #3)."""
    from applire.mcp.server import mcp

    tools = asyncio.run(mcp.list_tools())
    desc = next(t.description for t in tools if t.name == "get_guide")
    assert "guide" in desc.lower()
    assert len(desc) < 300


# ---------------------------------------------------------------------------
# US263 — drift guard + always-on surface budget
# ---------------------------------------------------------------------------


def test_every_registered_tool_appears_in_the_guide():
    """ADR-056 §5: a new tool cannot ship guide-invisible."""
    from applire.mcp.server import mcp

    tools = asyncio.run(mcp.list_tools())
    guide = _guide()
    missing = [t.name for t in tools if t.name not in guide]
    assert not missing, f"tools missing from AGENT_GUIDE.md: {missing}"


def test_serialized_tool_surface_stays_under_budget():
    """ADR-056 §4: the always-on cost target. Baseline before slimming was
    17,477 chars across 24 tools (measured 2026-07-19)."""
    from applire.mcp.server import mcp

    tools = asyncio.run(mcp.list_tools())
    total = sum(
        len(json.dumps({"name": t.name, "description": t.description, "inputSchema": t.inputSchema}))
        for t in tools
    )
    assert total < TOOL_SURFACE_CHAR_BUDGET, (
        f"serialized tool surface is {total} chars (budget {TOOL_SURFACE_CHAR_BUDGET}); "
        "move guidance prose into AGENT_GUIDE.md instead of tool descriptions (ADR-056 §4)"
    )


def test_no_single_tool_eats_the_shared_headroom():
    """Agent collector #676: the surface went 99.7 % full because one tool's
    description grew unchecked, and the next addition then had to pay for it by
    trimming an unrelated tool's prose — a behaviour change no test measured.
    The total budget alone cannot catch that; this per-tool ceiling can."""
    from applire.mcp.server import mcp

    tools = asyncio.run(mcp.list_tools())
    fat = {
        t.name: len(
            json.dumps(
                {"name": t.name, "description": t.description, "inputSchema": t.inputSchema}
            )
        )
        for t in tools
        if t.name not in _GRANDFATHERED_FAT_TOOLS
    }
    over = {n: c for n, c in fat.items() if c > PER_TOOL_CHAR_CEILING}
    assert not over, (
        f"these tools exceed the per-tool ceiling of {PER_TOOL_CHAR_CEILING} chars: {over}; "
        "the contract belongs in the description, the guidance in AGENT_GUIDE.md (ADR-056 §4)"
    )


# ---------------------------------------------------------------------------
# Letter collector #673 line 46 / Agent collector #676 line 35 — the guide says
# WHICH artifact id goes with WHICH step, and that the letter is not a step
# ---------------------------------------------------------------------------


def test_guide_names_every_artifact_recording_step_and_its_field():
    """#673 line 46: the guide said "steps that produce artifacts need the
    matching artifact_id" and never said which id goes where — so an agent
    following it passed the CV id at `cv_generation` (#676 line 35) and, before
    the fix, watched it vanish. The mapping is now stated, and this pins it to
    the orchestrator's own map so the two cannot drift (#603's lesson)."""
    from applire.services.flow.orchestrator import _ARTIFACT_FIELD

    guide = _guide()
    for step, field in _ARTIFACT_FIELD.items():
        assert step in guide, f"guide never names the recording step {step!r}"
        assert field in guide, f"guide never names {step!r}'s field {field!r}"


def test_guide_states_that_the_cover_letter_is_not_a_flow_step():
    """#673 line 46: `VALID_TRANSITIONS` has no `cover_letter` step — the letter
    links ITSELF to the flow inside `generate_cover_letter`
    (`services/cover_letter.py`). An agent that does not know this looks for a
    step to advance to, or assumes the letter is unlinked."""
    from applire.services.flow.orchestrator import VALID_TRANSITIONS

    assert "cover_letter" not in VALID_TRANSITIONS, (
        "a cover_letter step would make this guide paragraph wrong; adding one "
        "is a flow-model change, not a guide edit"
    )
    guide = _guide()
    assert "no `cover_letter`\nstep" in guide or "no `cover_letter` step" in guide, (
        "the guide must state that there is no cover_letter step"
    )
    assert "generate_cover_letter` links the letter to the flow itself" in guide


def test_guide_states_that_cv_generation_does_not_require_the_id():
    """The asymmetry is the whole point of #676 line 35's fix: `cv_generation`
    RECORDS the id but does not REQUIRE it, because the step is entered in
    order to produce the CV. An agent told only "required" would wait."""
    from applire.services.flow.orchestrator import _ARTIFACT_REQUIRED

    assert "cv_generation" not in _ARTIFACT_REQUIRED
    guide = _guide()
    assert 'advance_flow(step="cv_generation", artifact_id=<cv_id>)' in guide


# ---------------------------------------------------------------------------
# Agent collector #676 (F-12, ADR-058 amended 2026-09-26, ruling A-1): the
# guided pipeline must be told where the red verdict is and what to do with it
# ---------------------------------------------------------------------------


def test_guide_tells_the_guided_pipeline_to_stop_on_a_red_verdict():
    """The founder's edge UAT (2026-09-20, F-12): an agent that followed the
    guided pipeline never saw a `misattributed` verdict the human saw. The
    envelope now carries `truthfulness`; the guide must name the field, the
    stop, the tool that lists the claims, and that `available: false` is not
    clean — in the guided-pipeline section, where the agent reads its path."""
    guide = _guide()
    start = guide.index("**Guided pipeline**")
    end = guide.index("**Which artifact id goes with which step.**")
    section = guide[start:end]
    for needle in (
        "truthfulness",
        "stop_and_fix: true",
        "Do not send the document",
        "audit_document(document_id=...)",
        "available: false",
        "never read the\n  missing verdict as clean",
        # ruling A-1b: the count covers the keyword rows too, and the agent
        # must read them before acting — they can be false positives
        "the same rows the human sees",
        "present_unsupported",
        "false positives",
        "Do not send the document until each row is resolved",
    ):
        assert needle in section, needle


def test_guide_points_large_imports_at_the_async_door_not_the_sync_upload():
    """Vault #674 line (c), agent half: the sync `/upload` door is cut by nginx
    at 300 s while the ingest keeps writing."""
    guide = _guide()
    assert "POST /api/profile/import-jobs" in guide
    assert "/api/profile/upload" not in guide


# ---------------------------------------------------------------------------
# Hazelnut build 2 (WP-A) — guide session: one GUIDE_VERSION bump, these lines
# ---------------------------------------------------------------------------


def test_guide_says_ready_is_not_clean_and_names_every_terminal_review_state():
    """788:L12/L31: a blind probe met `status: ready` WITH `terminal-review:
    fail` on 4 of 5 generations and invented its own policy. The guide must say
    ready ≠ clean, name the check, its three states, and when to stop looping."""
    guide = _guide()
    assert "`ready` means delivered, not clean" in guide
    assert "`terminal-review`" in guide
    for state in ("- `pass` —", "- `fail` —", "- `not_applicable` —"):
        assert state in guide, state
    assert "UNVERIFIED" in guide
    assert "at most once" in guide  # the regeneration bound


def test_guide_says_a_la_carte_calls_do_not_move_the_flow():
    """788:L14: "cv_generation does not refuse" read as "never refuses"."""
    guide = _guide()
    assert "never moves the flow" in guide
    assert "still\nrefused out of order" in guide or "still refused out of order" in guide.replace("\n", " ")


def test_guide_reads_not_found_on_get_profile_as_an_empty_vault():
    """788:L33: the guide opens with "call get_profile first", which errors on a
    brand-new vault."""
    guide = _guide()
    assert "**empty vault**" in guide
    assert "import_cv" in guide


def test_guide_routes_parked_questions_to_the_profile_review():
    """Ruling A-1 (788:L13/L20/L23/L29/L37): the guide names the door and keeps
    the field-gap walk agent-authored (ADR-058 note 2026-09-11)."""
    guide = _guide()
    assert "`run_interview()` without" in guide
    assert 'thread: "confirmation"' in guide and 'thread: "conflict"' in guide
    assert "Applire does not ask these questions for you" in guide


def test_guide_tells_a_letter_writer_to_name_the_employer_per_sentence():
    """790:L11: the letter check grounds each sentence on its own."""
    assert "names its employer" in _guide()


def test_guide_documents_the_cv_readback_and_its_marker_kind():
    """788:L22: `tailored_data` on get_cv_status, marked `generated_document`."""
    guide = _guide()
    assert "`tailored_data` on `get_cv_status`" in guide
    assert '"kind": "generated_document"' in guide
