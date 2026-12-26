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
Agent-channel journey test ("agent PQ") — the Kaile equivalent of the UI PQ tier.

Where OQ/PQ drive the *browser*, this drives the *MCP server* end-to-end over the
real stdio JSON-RPC transport, against the live CI stack (real PostgreSQL, mock
LLM). It is the only tier that executes ``applire/mcp/server.py`` against a real
database — unit tests mock the session, and no browser tier touches the agent
channel at all.

What it proves that lower tiers cannot:
  * cross-call flow state persisted in the DB + ``flow_id`` recovery (an agent
    reconnecting and re-reading state)
  * the **black-box invariant**: ``import_cv`` returns only an extraction summary,
    never raw profile PII — while ``get_profile`` (deliberately) does expose it
  * the MCP glue layer (base64/size handling, error-code mapping, user resolution)
    against a real, Pydantic-validating stack

This is a PROTOTYPE for the tier (single canonical journey). The full spec will
fan it out across personas and error branches.

Run: requires the Docker CI stack with LLM_PROVIDER=mock (brought up by the
session-scoped ``docker_environment`` fixture in tests/conftest.py).
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).parent.parent

# Talk to the same Docker daemon the developer's CLI uses (mirrors conftest.py).
_uid = os.getuid()
_rootless_sock = Path(f"/run/user/{_uid}/docker.sock")
_DOCKER_ENV = {
    **os.environ,
    "DOCKER_HOST": (
        f"unix://{_rootless_sock}" if _rootless_sock.exists() else "unix:///var/run/docker.sock"
    ),
}

# A short CV / JD — content is irrelevant under the mock provider (it returns a
# canned "Anna Bauer" profile and a canned JobAnalysis), but we send realistic
# text so the journey reads like a real agent hand-off.
_CV_TEXT = (
    "Anna Bauer — Senior Software Engineer, Munich. "
    "TechVision GmbH (2021–present): Python, FastAPI, PostgreSQL, Docker. "
    "Built REST APIs for 50k DAU; introduced CI/CD."
)
_JD_TEXT = (
    "Senior Software Engineer (m/w/d). Requirements: 5+ years Python, FastAPI, "
    "PostgreSQL, Docker, CI/CD. German B2 or fluent English."
)

# Keys the black-box summary is allowed to expose. Anything beyond this set —
# names, emails, work_history, contact — would be a privacy regression.
_ALLOWED_SUMMARY_KEYS = {
    "profile_id",
    "positions",
    "skills_count",
    "completeness",
    "merge_conflicts",
    # #861 (F-7): per parked dispute its kind (`summary` / `other`) and section —
    # never a value — and the one fixed sentence naming the profile review.
    "merge_conflicts_waiting",
    "merge_conflicts_next_step",
    # #615 (ADR-063 amended 2026-08-28, second entry; ADR-058 door parity): the
    # merge's own honesty fact — `merge_status: applied | partial` and the
    # `not_applied` list of entries of the document the caller JUST submitted
    # that the merge carried into no op and no vault entry (section + label +
    # reason). These are facts about the caller's own input, never the stored
    # vault, so the black-box property below (no names, contact, work history)
    # still holds — the PII sweep runs over the whole summary regardless.
    "merge_status",
    "not_applied",
    # #674 line 72 (#707/#708, ADR-063 door parity): the other half of the same
    # merge's honesty — which entries of the caller's OWN submission the
    # reconciler recognised as already present under another surface form, so a
    # translated second CV does not read as pure loss. Section + the caller's
    # own `incoming` label only; the vault's own wording (`existing`) and the
    # entity id stay off this payload, for the same reason the `name_divergence`
    # names do — an agent that needs them reads `get_profile_health()`.
    "matched",
    # #889 (ADR-110, ruling R2-12): the names kept from the CV the caller just
    # submitted: section, field, that CV's wording and its language. The stored
    # entry's own name stays off this payload (test_r2_second_wording_t5.py).
    "second_names",
    # #367 (ADR-054 amended 2026-09-13): the ingest's OUTCOME, stated on every
    # call so a caller branches on a field rather than on the absence of one.
    # `merged`/`gated` ride every response; `staged_id`/`hold_reason` appear
    # only on a HOLD, and carry no names — the two names behind a
    # `name_divergence` hold stay off this payload precisely so the black-box
    # property below survives the gate reaching this door. An agent putting the
    # identity question to the human reads `get_profile_health().held_merges[]`.
    "merged",
    "gated",
    "staged_id",
    "hold_reason",
    # Build-2 adversarial F-F: how much of an over-long source was read
    # (character counts only, no content).
    "source_truncated",
}


class MCPToolError(RuntimeError):
    """A tool call returned a JSON-RPC error or an isError result."""


class MCPSession:
    """Persistent stdio MCP client: one subprocess, handshake once, thread calls.

    A fresh-per-call approach would also work (state lives in PostgreSQL), but a
    single held connection is the genuine shape of an agent driving a journey —
    and it avoids the EOF-vs-tool-execution race that batched stdin hits.
    """

    def __init__(self) -> None:
        self._id = 0
        self._proc = subprocess.Popen(
            ["docker", "compose", "exec", "-iT", "backend", "python", "-m", "applire.mcp"],
            cwd=PROJECT_ROOT,
            env=_DOCKER_ENV,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self._handshake()

    def _send(self, obj: dict) -> None:
        self._proc.stdin.write(json.dumps(obj) + "\n")
        self._proc.stdin.flush()

    def _read_for(self, want_id: int) -> dict:
        for line in self._proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("id") == want_id:
                return msg
        raise MCPToolError(f"stream closed before response to id={want_id}")

    def _handshake(self) -> None:
        self._id += 1
        self._send({
            "jsonrpc": "2.0", "id": self._id, "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "agent-pq", "version": "0.1"},
            },
        })
        init = self._read_for(self._id)
        assert "result" in init, f"initialize failed: {init}"
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call(self, tool: str, **arguments):
        """Invoke a tool; return its parsed JSON result, or raise MCPToolError."""
        self._id += 1
        self._send({
            "jsonrpc": "2.0", "id": self._id, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        })
        resp = self._read_for(self._id)
        if "error" in resp:
            raise MCPToolError(f"{tool}: JSON-RPC error {resp['error']}")
        result = resp["result"]
        blocks = result.get("content") or []
        text = next((b["text"] for b in blocks if b.get("type") == "text"), None)
        if result.get("isError"):
            raise MCPToolError(f"{tool}: {text}")
        # FastMCP puts dict returns directly in structuredContent, but wraps
        # list/scalar returns as {"result": <value>} (content[0] is only the
        # first item, so we must not rely on it for list-returning tools).
        sc = result.get("structuredContent")
        if isinstance(sc, dict):
            return sc["result"] if set(sc) == {"result"} else sc
        return json.loads(text) if text is not None else result

    def close(self) -> None:
        try:
            self._proc.stdin.close()
        finally:
            self._proc.terminate()


@pytest.fixture()
def agent():
    session = MCPSession()
    yield session
    session.close()


def test_kaile_agent_journey(agent):
    """End-to-end agent journey through the MCP channel (CV generation excluded —
    see test_mcp_generate_cv_over_stdio for the known break)."""

    # 1. Ingest a CV. The return is a black-box summary, never the raw profile.
    summary = agent.call("import_cv", text=_CV_TEXT)
    assert set(summary).issubset(_ALLOWED_SUMMARY_KEYS), (
        f"import_cv leaked non-summary keys: {set(summary) - _ALLOWED_SUMMARY_KEYS}"
    )
    assert summary.get("profile_id"), "summary must reference the created profile"
    # #367 — this door now runs the US167 pre-merge gate, so the outcome is part
    # of the contract on the real stdio channel and not only in-process. A clean
    # CV merges: `gated` false, and no hold fields at all. (The gate BRANCHES are
    # proven at the unit tier with mutation kills — this tier cannot reach them,
    # because the mock provider returns the same extraction whatever text it is
    # given, so neither `not_a_cv` nor a divergent name is constructible here.)
    assert summary.get("merged") is True, f"clean import not reported as merged: {summary}"
    assert summary.get("gated") is False, f"clean import reported as gated: {summary}"
    assert "staged_id" not in summary and "hold_reason" not in summary, (
        "the hold fields must be absent when nothing was held"
    )
    leaked = json.dumps(summary).lower()
    for pii in ("anna", "bauer", "@", "munich", "work_history", "contact"):
        assert pii not in leaked, f"black-box violation: {pii!r} present in summary"

    # Contrast: the raw profile resource DOES expose the full structure — proving
    # the summary withholds it deliberately, not because the data is absent.
    raw = agent.call("get_profile")
    assert "profile" in raw, "get_profile should expose the full MasterProfile structure"
    assert len(json.dumps(raw)) > 3 * len(json.dumps(summary)), (
        "raw profile should be substantially richer than the black-box summary"
    )

    # 2. Analyse a JD → job_id.
    job = agent.call("analyze_jd", text=_JD_TEXT)
    job_id = job["id"]

    # 3. Open a flow session — flow_id is the stable recovery handle.
    flow = agent.call("start_flow", job_id=job_id)
    flow_id = flow["flow_id"]
    assert flow["user_type"] in ("new", "returning")

    # 4. Gap analysis → advance the flow with the gap artifact.
    gaps = agent.call("analyze_gaps", job_id=job_id)
    gap_id = gaps["id"]
    agent.call("advance_flow", flow_id=flow_id, step="gap_analysis", artifact_id=gap_id)

    # ADR-100 M-3 / #788 — every ledger row publishes its verified backing quote
    # (the candidate's own profile text) or null; the key is never stripped.
    for row in gaps.get("keyword_ledger") or []:
        assert "backing" in row, row
        assert row["backing"] is None or isinstance(row["backing"].get("quote"), str), row

    # ADR-089 — every cluster reaches the agent with its per-gap record: `gaps`
    # are its OPEN members only, `outcome` counts what any door already asked,
    # `coverage` is the derived status, `budget_remaining` what is left.
    _coverages = {"open", "partly_covered", "covered", "declined"}
    for cluster in gaps.get("gap_clusters") or []:
        assert cluster.get("coverage") in _coverages, cluster
        assert isinstance(cluster.get("outcome"), dict), cluster
        assert isinstance(cluster.get("budget_remaining"), int), cluster

    # 4b. ADR-089 clause 7 — resolve ONE gap over the stateless agent door. The
    #     result carries the gap's coverage, open requirements and remaining
    #     budget; a follow-up, when one is asked, arrives as
    #     `follow_up_question` (answered by calling resolve_gap again). A
    #     pending follow-up is retired by the full interview started below, so
    #     the journey stays linear.
    askable = [
        c for c in (gaps.get("gap_clusters") or [])
        if c.get("coverage") not in ("covered", "declined") and c.get("budget_remaining", 0) > 0
    ]
    if askable:
        resolved = agent.call(
            "resolve_gap",
            job_id=job_id,
            gap_id=askable[0]["id"],
            answer="I built and ran this in production at TechVision for two years.",
        )
        assert resolved["gap_id"] == askable[0]["id"]
        assert resolved["status"] in {
            "addressed", "partly_covered", "denial_recorded", "no_change",
            "needs_confirmation",
        }, resolved
        assert resolved["coverage"] in _coverages, resolved
        assert isinstance(resolved["open_concepts"], list), resolved
        assert isinstance(resolved["budget_remaining"], int), resolved
        if "follow_up_question" in resolved:
            assert resolved["follow_up_question"].strip(), resolved

    # 5. Interview: start, link to flow, answer one question.
    interview = agent.call("run_interview", job_id=job_id)
    session_id = interview["session_id"]
    assert interview.get("first_question"), "interview must return a first question"
    agent.call("advance_flow", flow_id=flow_id, step="interview", artifact_id=session_id)
    reply = agent.call(
        "send_message",
        session_id=session_id,
        message="I have 8 years of Python, 5 with FastAPI in production microservices.",
    )
    assert isinstance(reply, dict)  # next question or {complete: true}

    # 5b. #856 RULING M-5a — "no figure for this work" over the real channel:
    #     on a gap question the switch is accepted and the receipt says what was
    #     noted; what was noted is on the profile under
    #     metadata.unquantified_works. On any other turn it is refused.
    if not reply.get("complete") and reply.get("no_figure_allowed"):
        nf = agent.call(
            "send_message",
            session_id=session_id,
            message="I connected the release pipeline to the integration test lab.",
            no_figure=True,
        )
        receipt = nf["no_figure_recorded"]
        assert isinstance(receipt["recorded"], bool), nf
        if receipt["recorded"]:
            prof = agent.call("get_profile")
            noted = [w for r in prof["profile"]["metadata"]["unquantified_works"] for w in r["works"]]
            assert set(receipt["works"]) <= set(noted), (receipt, noted)
        else:
            assert receipt["reason"], nf
        reply = nf
    if not reply.get("complete") and reply.get("no_figure_allowed") is False:
        with pytest.raises(MCPToolError, match="gap question only"):
            agent.call("send_message", session_id=session_id, message="Yes", no_figure=True)

    # 6. Recovery: a cold state read returns the step we advanced to.
    state = agent.call("get_flow_state", flow_id=flow_id)
    assert state["current_step"] == "interview", (
        f"flow recovery returned wrong step: {state['current_step']}"
    )

    # 7. Generate the tailored CV. Over the agent channel this renders inline,
    #    so the status is terminal on the first poll.
    cv = agent.call("generate_cv", job_id=job_id)
    cv_id = cv["cv_id"]
    assert cv_id, "generate_cv must return a cv_id"
    status = agent.call("get_cv_status", cv_id=cv_id)
    assert status["status"] == "ready", f"CV not ready over MCP: {status}"
    # ADR-107 (DL-1): a ready CV's links are always given; open points inform. When the
    # envelope is there it always carries audit_pending and tell_person_before_sending.
    assert status.get("html_url"), f"a ready CV's links are always given: {status}"
    op = status.get("open_points")
    if op is not None:
        assert isinstance(op["audit_pending"], bool) and isinstance(op["tell_person_before_sending"], bool), op
    # 7b. #856 RULING M-13 — a figure point answered "no" over the real channel is
    #     two steps: propose shows the line and changes nothing, apply writes it
    #     with the basis propose returned. Only when this run's CV carries one.
    figure_points = [
        f for f in ((status.get("open_points") or {}).get("findings") or [])
        if f.get("key") in ("oracle.figure_placement", "oracle.figure_result")
    ]
    if figure_points:
        proposal = agent.call("propose_figure_out", cv_id=cv_id, text=figure_points[0]["text"])
        if proposal["offered"]:
            assert proposal["line"] and proposal["basis"], proposal
            applied = agent.call(
                "apply_figure_out", cv_id=cv_id, text=figure_points[0]["text"],
                line=proposal["line"], basis=proposal["basis"],
            )
            assert applied["cv_id"] == cv_id and "still_listed" in applied, applied
        else:
            assert proposal["line"] is None and proposal["next"], proposal
    agent.call("advance_flow", flow_id=flow_id, step="cv_generation")
    agent.call("advance_flow", flow_id=flow_id, step="complete", artifact_id=cv_id)

    # 8. Generate a cover letter for the same job (#170). Like generate_cv, the
    #    agent channel renders inline (no BackgroundTasks) — terminal status is
    #    expected on the first poll, not after retries.
    cl = agent.call("generate_cover_letter", job_id=job_id)
    cl_id = cl["cover_letter_id"]
    assert cl_id, "generate_cover_letter must return a cover_letter_id"
    cl_status = agent.call("get_cover_letter_status", cover_letter_id=cl_id)
    assert cl_status["status"] == "ready", f"Cover letter not ready over MCP: {cl_status}"
    ats = agent.call("get_cover_letter_ats_report", cover_letter_id=cl_id)
    assert ats["document_id"] == cl_id
    assert ats["status"] == "ready"
    # Sorbet F-8: the read door states whether a saved edit's re-check is running;
    # nothing was edited here, so it is false (always present).
    assert ats["audit_pending"] is False
    # E057/ADR-079 clause 4 groundwork (#629, story #637): the not_applicable
    # counter must reach the agent over the real stdio channel. This journey
    # runs the REAL audit engine with no producer wired in yet (that is a
    # separate, pending decision), so it can only prove the field survives
    # the full MCP round-trip — never None here, since _finish() (this
    # worktree's schema) always populates it once the report is computed.
    # The "excluded from passed/failed" property itself is proven with a
    # synthetic not_applicable check at the unit tier
    # (tests/unit/test_mcp_render_document.py), which this Docker-gated tier
    # cannot construct without a real producer.
    # Hazelnut build 2 (ruling D2-1) wired a real producer: a cross-language
    # keyword miss is a `keyword-other-language` not_applicable row. The
    # counter must reach the agent AND agree with the rows it counts, and
    # only a known producer may emit one.
    na_rows = [c for c in ats["report"]["checks"] if c["status"] == "not_applicable"]
    assert ats["report"]["not_applicable"] == len(na_rows)
    assert {c["id"] for c in na_rows} <= {"keyword-other-language", "page-length"}
    # ADR-058 amended 2026-09-26 (ruling A-1, Agent #676 F-12): the Oracle's
    # verdict summary rides the same envelope over the real stdio channel.
    # Shape only — the verdicts themselves depend on the mock provider's text.
    assert set(ats["truthfulness"]) == {
        "available", "counts", "flagged", "stop_and_fix", "unverifiable_dominated",
    }
    if ats["truthfulness"]["available"]:
        assert isinstance(ats["truthfulness"]["stop_and_fix"], bool)
    else:
        assert ats["truthfulness"]["stop_and_fix"] is None

    # 9. Log the application to the pipeline and confirm it is listed.
    app = agent.call("create_application", job_id=job_id)
    app_id = app["id"]
    pipeline = agent.call("list_applications")
    assert any(item["id"] == app_id for item in pipeline), "application not in pipeline"

    # 10. Final recovery read: the flow has reached completion.
    final = agent.call("get_flow_state", flow_id=flow_id)
    assert final["current_step"] == "complete", (
        f"flow did not reach completion: {final['current_step']}"
    )
