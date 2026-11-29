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

"""#856 RULING M-6 / M-8 — the figure card ("Hat genau diese Tätigkeit das Ergebnis
gebracht?") is a registered answer card with a clearing exit per kind on the web
card and at the agent door:

* "Ja, passt so" is the document's open-points "Passt so" with the basis the
  person read (M-8 = B); a stale basis is refused (GB-6) and the card re-reads;
* "Nein, Zahl herausnehmen" takes the result clause out with its figure (never
  the number alone), post-checked: the figure is gone, no new number appears;
* "Entfernen" takes the line out — the figure-placement take-out is never
  figures-only (the moved result would stay);
* at the agent door the point carries the ruled question, "Passt so" is
  decide_open_points, and a re-render without the result clause is not held.

Synthetic vault; the placement judge and the editor are doubles; no Docker."""
from __future__ import annotations

import copy
import json
import re
import sys
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from tests.support.mcp_door import mcp_signing_secret  # noqa: E402,F401 — autouse
from test_adr101_clearing_exits import _client, _vault, seeded  # noqa: E402,F401
from test_mcp_render_document import _cv_patches, _db_cm, db  # noqa: E402,F401

KINDS = ("figureOnOtherWork", "figureOnUnquantifiedWork", "figureOnOtherResult")
WID = "w-lab"
MES_DE = "Fertigungsleitsystem an die Laborsysteme gekoppelt, sodass Chargendaten automatisch übernommen werden."
MAINT_DE = "Wartungsplanung für die Analysegeräte eingeführt."
VAULT = {
    "personal_info": {"name": "Test Person", "email": "test@example.de"},
    "work_experience": [{
        "id": WID, "role": "Leiterin Labor-IT", "company": "Beispiel Diagnostik GmbH",
        "start_date": "2019-04", "is_current": True,
        "responsibilities": [MES_DE, MAINT_DE],
        "achievements": ["Durchlaufzeit von der Probe bis zum Befund um 30 % verkürzt.",
                         "Ausfallzeiten der Analysegeräte um 25 % gesenkt."],
    }],
    "skills": [{"name": "MES"}],
    "languages": [{"language": "Deutsch", "level": "Muttersprache"}],
}
MES_EN = ("Connected the production MES with the laboratory systems so that batch data is "
          "transferred automatically; this shortened sample-to-result turnaround by 30%.")
MES_EN_WORK = "Connected the production MES with the laboratory systems so that batch data is transferred automatically."
MAINT_EN = "Introduced maintenance planning for the analysers, which cut their downtime by 25%."


def _content(*bullets):
    return {
        "contact": {"name": "Test Person", "email": "test@example.de", "location": "Leipzig"},
        "summary": "",
        "work_history": [{"id": WID, "company": "Beispiel Diagnostik GmbH", "role": "Leiterin Labor-IT",
                          "start_date": "2019-04", "bullets": list(bullets)}],
        "skills": ["MES"],
        "education": [],
        "languages": [{"language": "Deutsch", "level": "Muttersprache"}],
        "show_photo": False,
    }


class Judge:
    """The placement judge: credits each figure to the unit naming the line's work.
    With ``no_figure`` the MES coupling is the person's no-figure record. With
    ``other_result`` (RULING M-12) no unit states the MES line's result."""

    other_result = False

    async def aparse_json(self, prompt, **kw):
        if "which piece of work is the FIGURE" not in (kw.get("system") or ""):
            # Every other judgement gets an answering provider (T-5: a translated
            # line goes to the backing judge; an unanswered call would hold the
            # CV as "not re-checked", the precedent of e5de8e29 / 6bad3bdd).
            from applire.providers.llm.mock import MockLLMProvider

            return await MockLLMProvider().aparse_json(prompt, **kw)
        units = dict(re.findall(r"^(U\d+): (.*)$", prompt, re.MULTILINE))
        items = []
        for line in prompt.splitlines():
            m = re.match(r'^\{"id": "(I\d+)".*"statement": "([^"]*)"', line)
            if not m:
                continue
            s = m.group(2)
            if "MES" in s:
                us = [u for u, t in units.items() if "Fertigungsleitsystem" in t]
                items.append({"id": m.group(1), "works": [{"words": "production MES", "units": us}],
                              "result_words": "sample-to-result turnaround",
                              "result_units": [] if Judge.other_result else list(units)})
            elif "maintenance" in s:
                us = [u for u, t in units.items() if "Wartungsplanung" in t]
                items.append({"id": m.group(1), "works": [{"words": "maintenance planning", "units": us}], "result_units": list(units)})
            else:
                items.append({"id": m.group(1), "works": [], "result_units": list(units)})
        return {"items": items}

    async def acomplete(self, prompt, **kw):
        return ""


class Editor:
    """The delivery editor double: DROP RESULT returns the line without its result;
    the take-out reviewer (M-13) answers ``review``."""

    def __init__(self, out=None, review="SAME_MINUS_RESULT"):
        self.out, self.prompts, self.review, self.reviews = out, [], review, []

    async def aparse_json(self, prompt, **kw):
        self.reviews.append((prompt, kw))
        return {"verdict": self.review}

    async def acomplete(self, prompt, **kw):
        self.prompts.append(prompt)
        if self.out is not None:
            return self.out
        sentence = prompt.rsplit("SENTENCE:\n", 1)[1]
        if "MES" in sentence:
            return MES_EN_WORK
        return "Introduced maintenance planning for the analysers."


def _vault_for(kind):
    Judge.other_result = kind == "figureOnOtherResult"
    v = copy.deepcopy(VAULT)
    if kind == "figureOnUnquantifiedWork":
        v["metadata"] = {"unquantified_works": [{
            "id": "nf1", "entry_id": WID, "works": [MES_DE],
            "statement": "Eine Kennzahl dazu habe ich nicht.", "question": "Was hat es gebracht?",
            "source": "interview", "date": "2026-11-25",
        }]}
    return v


async def _web_cv(seeded, content):  # noqa: F811
    from sqlalchemy import select

    from applire.models.cv import GeneratedCV
    from applire.models.profile import MasterProfile
    from applire.schemas.cv import TailoredCVData
    from applire.services import cv as cv_svc
    from applire.services.cv_section_editor import build_content_snapshot

    db_ = seeded["db"]
    profile = (await db_.execute(select(MasterProfile).where(MasterProfile.deleted_at.is_(None)))).scalars().first()
    record = GeneratedCV(
        id=uuid.uuid4(), job_analysis_id=seeded["job_id"], profile_id=profile.id, user_id=profile.user_id,
        status="ready", origin="pipeline", document_language="en", tailored_data=content,
        content_snapshot=build_content_snapshot(TailoredCVData.model_validate(content)),
    )
    db_.add(record)
    await db_.commit()
    _p1, p2, p3, p4 = _cv_patches(db_)
    with p2, p3, p4, patch("applire.services.cv.get_provider", return_value=Judge()):
        await cv_svc._update_ats_report(record, db_)
    await db_.commit()
    return record


def _figure_rows(record):
    return {
        c["claim"]["text"]: (c["verdict"].get("detail_key"), c["verdict"].get("delivery_class"),
                             c["verdict"].get("resolver"))
        for c in (record.truthfulness_report or {}).get("claims") or []
        if c["verdict"].get("detail_key") in KINDS
    }


def _post(seeded, path, body, provider=None):
    import applire.routers.review as review_router

    client = _client(seeded["db"])
    if provider is not None:
        client.app.dependency_overrides[review_router._get_provider] = lambda: provider
    _p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p2, p3, p4, patch("applire.services.cv.get_provider", return_value=Judge()):
        return client.post(path, json=body)


def _key(record, text):
    from applire.services import review_actions as ra

    f = next(f for f in ra.findings_of(record) if f.claim_text == text)
    return f.key


# ── the registry ───────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _judge_mode():
    Judge.other_result = False
    yield
    Judge.other_result = False


def test_every_figure_kind_is_a_registered_answer_card():
    from applire.services.finding_registry import REGISTRY, RESOLVERS, rendered_class

    assert "ask_figure_source" in RESOLVERS
    for kind in KINDS:
        assert rendered_class(REGISTRY[f"oracle:{kind}"]) == ("A", "ask_figure_source")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_the_card_is_stamped_with_its_own_resolver(seeded, kind):
    await _vault(seeded["db"], _vault_for(kind))
    record = await _web_cv(seeded, _content(MES_EN))
    assert _figure_rows(record) == {MES_EN: (kind, "A", "ask_figure_source")}, _figure_rows(record)


# ── web card: the three answers ────────────────────────────────────────────────


def _apply(seeded, record, proposal, key, **over):
    body = {"finding_key": key, "line": proposal["after"], "basis": proposal["basis"], **over}
    return _post(seeded, f"/api/cv/{record.id}/review/figure-out-apply", body)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_no_take_the_figure_out_proposes_first_and_applies_on_accept(seeded, kind):
    """RULING M-13: step 1 shows the line as it would read and changes nothing;
    step 2 ([Übernehmen]) writes exactly that line and clears the card."""
    await _vault(seeded["db"], _vault_for(kind))
    record = await _web_cv(seeded, _content(MES_EN))
    key = _key(record, MES_EN)
    state_before, rows_before = copy.deepcopy(record.review_state), _figure_rows(record)
    editor = Editor()
    r = _post(seeded, f"/api/cv/{record.id}/review/figure-out", {"finding_key": key}, editor)
    assert r.status_code == 200, r.text
    proposal = r.json()
    assert proposal["offered"] is True and proposal["after"] == MES_EN_WORK and proposal["before"] == MES_EN
    assert "DROP RESULT" in editor.prompts[0] and "FIGURE: 30%" in editor.prompts[0]
    assert len(editor.reviews) == 1, "one reviewer call per take-out"
    await seeded["db"].refresh(record)
    assert _figure_rows(record) == rows_before and record.review_state == state_before, "nothing written"

    r = _apply(seeded, record, proposal, key)
    assert r.status_code == 200, r.text
    assert r.json()["still_listed"] is False
    await seeded["db"].refresh(record)
    assert _figure_rows(record) == {}
    assert MES_EN_WORK in json.dumps(record.section_overrides or {}, ensure_ascii=False)


@pytest.mark.asyncio
async def test_the_mock_provider_walks_the_two_step_take_out(seeded):
    """The mock stack (IQ / OQ / PQ) offers the take-out: the mock edit passes the
    figure-gone and only-deleted checks, the mock reviewer says SAME_MINUS_RESULT,
    and the proposed line applies."""
    from applire.providers.llm.mock import MockLLMProvider

    await _vault(seeded["db"], _vault_for("figureOnOtherWork"))
    record = await _web_cv(seeded, _content(MES_EN))
    key = _key(record, MES_EN)
    r = _post(seeded, f"/api/cv/{record.id}/review/figure-out", {"finding_key": key}, MockLLMProvider())
    assert r.status_code == 200, r.text
    proposal = r.json()
    assert proposal["offered"] is True and "30" not in proposal["after"], proposal
    r = _apply(seeded, record, proposal, key)
    assert r.status_code == 200, r.text
    assert r.json()["still_listed"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("out", [MES_EN_WORK[:-1] + "; turnaround fell by 30%.",
                                 MES_EN_WORK[:-1] + " for 12 laboratories.",
                                 "Connected the laboratory systems with the production MES.",
                                 "<EMPTY>",
                                 MES_EN.replace("sample-to-result ", "")],
                         ids=["figure-kept", "new-number", "reordered", "nothing-left", "figure-kept-by-deletion"])
async def test_a_take_out_the_code_refuses_is_not_offered_and_the_reviewer_is_not_asked(seeded, out):
    await _vault(seeded["db"], _vault_for("figureOnOtherWork"))
    record = await _web_cv(seeded, _content(MES_EN))
    editor = Editor(out)
    r = _post(seeded, f"/api/cv/{record.id}/review/figure-out", {"finding_key": _key(record, MES_EN)}, editor)
    assert r.status_code == 200, r.text
    assert r.json()["offered"] is False and r.json()["after"] is None and r.json()["basis"] is None
    assert editor.reviews == []
    await seeded["db"].refresh(record)
    assert MES_EN in _figure_rows(record), "nothing was written"


@pytest.mark.asyncio
@pytest.mark.parametrize("review", ["LOST_FACT", "SAYS_NEW", "NOT_A_SENTENCE", "maybe"])
async def test_a_take_out_the_reviewer_objects_to_is_not_offered(seeded, review):
    await _vault(seeded["db"], _vault_for("figureOnOtherWork"))
    record = await _web_cv(seeded, _content(MES_EN))
    editor = Editor(review=review)
    r = _post(seeded, f"/api/cv/{record.id}/review/figure-out", {"finding_key": _key(record, MES_EN)}, editor)
    assert r.json()["offered"] is False, r.text
    prompt, kw = editor.reviews[0]
    assert "ORIGINAL:\n" + MES_EN in prompt and "EDITED:\n" + MES_EN_WORK in prompt
    assert kw["temperature"] == 0.1


@pytest.mark.asyncio
async def test_the_reviewer_call_carries_its_own_stage_label(seeded):
    from applire.providers.llm import debug_log

    seen = []

    class Labelled(Editor):
        async def aparse_json(self, prompt, **kw):
            seen.append(debug_log.current_call_labels() if hasattr(debug_log, "current_call_labels")
                        else (debug_log._stage.get(), debug_log._review_role.get()))
            return await super().aparse_json(prompt, **kw)

    await _vault(seeded["db"], _vault_for("figureOnOtherWork"))
    record = await _web_cv(seeded, _content(MES_EN))
    _post(seeded, f"/api/cv/{record.id}/review/figure-out", {"finding_key": _key(record, MES_EN)}, Labelled())
    assert seen and seen[0][0] == "review_figure_out" and seen[0][1] == "reviewer", seen


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", ["line", "basis", "line-changed"])
async def test_a_stale_or_foreign_proposal_is_refused_with_no_state(seeded, tamper):
    """GB-6 for the take-out: the apply step re-derives the basis from the line as it
    stands; another line, another basis, or a line edited meanwhile writes nothing."""
    await _vault(seeded["db"], _vault_for("figureOnOtherWork"))
    record = await _web_cv(seeded, _content(MES_EN))
    key = _key(record, MES_EN)
    proposal = _post(seeded, f"/api/cv/{record.id}/review/figure-out", {"finding_key": key}, Editor()).json()
    over = {}
    if tamper == "line":
        over = {"line": "Connected the production MES."}
    elif tamper == "basis":
        over = {"basis": "f" * 32}
    else:
        stale = await _web_cv(seeded, _content(MES_EN.replace("automatically", "nightly")))
        record, key = stale, _key(stale, MES_EN.replace("automatically", "nightly"))
    state_before = copy.deepcopy(record.review_state)
    r = _apply(seeded, record, proposal, key, **over)
    assert r.status_code == 409 and r.json()["detail"]["error"] == "proposal_stale", r.text
    assert set(r.json()["detail"]) == {"error", "message"}
    await seeded["db"].refresh(record)
    assert record.review_state == state_before and _figure_rows(record), "nothing written"


@pytest.mark.asyncio
async def test_take_the_figure_out_answers_only_a_figure_card(seeded):
    from applire.services import delivery_actions as da

    await _vault(seeded["db"], _vault_for("figureOnOtherWork"))
    record = await _web_cv(seeded, _content(MES_EN))
    verdict = {"detail_key": "figureOnOtherWork", "figures": ["30%"]}
    assert da.result_dropped(verdict, MES_EN_WORK)
    assert not da.result_dropped(verdict, MES_EN)
    assert not da.result_dropped(verdict, "")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_remove_takes_the_line_out_never_only_the_number(seeded, kind):
    """The seam: a figure-placement verdict names its figure, and the take-out
    used to remove ONLY that figure — the moved result stayed. It is a whole-claim
    take-out now."""
    from applire.services import review_actions as ra

    await _vault(seeded["db"], _vault_for(kind))
    record = await _web_cv(seeded, _content(MES_EN, "Led the laboratory IT team."))
    seen = {}

    async def rewrite(kind_, record_, section_id, text, forms, provider, *, language, figures_only=False, **kw):
        from applire.services.review_rewrite import RemovalRewrite

        seen.update(forms=forms, figures_only=figures_only)
        return RemovalRewrite(section_id, text, text.replace(MES_EN, "").strip(), True, 1)

    with patch.object(ra, "_rewriter", return_value=rewrite):
        r = _post(seeded, f"/api/cv/{record.id}/review/take-out", {"finding_key": _key(record, MES_EN)}, object())
    assert r.status_code == 200, r.text
    assert seen["figures_only"] is False and MES_EN in seen["forms"], seen
    await seeded["db"].refresh(record)
    assert _figure_rows(record) == {}


@pytest.mark.asyncio
async def test_a_figures_no_evidence_take_out_stays_figures_only(seeded):
    """E-1 is unchanged for a figure the profile does not state at all."""
    from applire.services import review_state as rs

    f = rs.GroupOneFinding(key="oracle:x", producer="oracle", norm="x", label="x",
                           claim_figures=["40%"], claim_detail_key="figuresNoEvidence")
    assert f.claim_detail_key not in rs.FIGURE_PLACEMENT_KEYS


# ── "Ja, passt so" = the document's Passt so, with the count on the card ──────


async def _open_points(record):
    from applire.services import review_signals

    check = review_signals.open_points_pending(record)
    return check, review_signals.open_points_count(check) if check else 0


@pytest.mark.asyncio
async def test_keep_follows_the_card_one_two_and_after_one_was_taken_out(seeded):
    from applire.services import review_signals

    await _vault(seeded["db"], _vault_for("figureOnOtherWork"))
    one = await _web_cv(seeded, _content(MES_EN, "Led the laboratory IT team."))
    check, n = await _open_points(one)
    assert n == 1, check

    two = await _web_cv(seeded, _content(MES_EN, MAINT_EN))
    check, n = await _open_points(two)
    assert n == 2, check
    stale = review_signals.decision_basis(check)
    assert [p["key"] for p in check["notes"] if p.get("key") == "oracle.figure_placement"] == [
        "oracle.figure_placement"] * 2

    key = _key(two, MAINT_EN)
    proposal = _post(seeded, f"/api/cv/{two.id}/review/figure-out", {"finding_key": key}, Editor()).json()
    r = _apply(seeded, two, proposal, key)
    assert r.status_code == 200, r.text
    await seeded["db"].refresh(two)
    check, n = await _open_points(two)
    assert n == 1, check
    # GB-6: a "Passt so" on the card read before the take-out is refused, carrying no state
    r = _post(seeded, f"/api/cv/{two.id}/review/kept", {
        "finding_key": review_signals.TERMINAL_REVIEW_KEY, "keep": True, "basis": stale})
    assert r.status_code == 409 and r.json()["detail"]["error"] == "open_points_changed", r.text
    assert set(r.json()["detail"]) == {"error", "message", "reread"}
    await seeded["db"].refresh(two)
    assert review_signals.open_points_pending(two) is not None
    r = _post(seeded, f"/api/cv/{two.id}/review/kept", {
        "finding_key": review_signals.TERMINAL_REVIEW_KEY, "keep": True,
        "basis": review_signals.decision_basis(check)})
    assert r.status_code == 200, r.text
    await seeded["db"].refresh(two)
    assert review_signals.open_points_pending(two) is None


# ── the agent door ─────────────────────────────────────────────────────────────


async def _render(seeded, content):  # noqa: F811
    from applire.mcp.server import mcp

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p1, p2, p3, p4, patch("applire.services.cv.get_provider", return_value=Judge()), \
         patch("applire.auth.links.sign_document_url", side_effect=lambda k, i, u, v: v):
        out = await mcp.call_tool("render_document", {
            "document_kind": "cv", "content": content, "job_id": str(seeded["job_id"]), "format": "pdf",
        })
    blocks = out[0] if isinstance(out, tuple) else out
    return json.loads(blocks[0].text)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_agent_door_passt_so_releases_the_held_cv(seeded, kind):
    from applire.mcp.server import decide_open_points
    from applire.models.cv import GeneratedCV
    from applire.services import review_signals

    await _vault(seeded["db"], _vault_for(kind))
    result = await _render(seeded, _content(MES_EN))
    assert result["open_points"]["decided"] is False, result.get("open_points")
    record = await seeded["db"].get(GeneratedCV, uuid.UUID(result["document_id"]))
    notes = review_signals.open_points_check(record)["notes"]
    note_key, question = (("oracle.figure_result", "Does the figure measure exactly this result?")
                          if kind == "figureOnOtherResult"
                          else ("oracle.figure_placement", "Did exactly this work produce that result?"))
    plain = [n["plain"] for n in notes if n.get("key") == note_key]
    assert plain and plain[0].endswith(question), notes
    with patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])):
        out = await decide_open_points(cv_id=result["document_id"], keep=True, basis=result["open_points"]["basis"])
    assert out["open_points"]["decided"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_agent_door_a_re_render_without_the_result_is_not_held(seeded, kind):
    await _vault(seeded["db"], _vault_for(kind))
    held = await _render(seeded, _content(MES_EN))
    assert held["open_points"]["decided"] is False
    result = await _render(seeded, _content(MES_EN_WORK))
    assert not any(c["verdict"].get("detail_key") in KINDS for c in result["truthfulness_report"]["claims"])
    assert (result.get("open_points") or {}).get("decided", True) is True, result.get("open_points")


# ── the agent door: take the figure out, in two steps (RULING M-13) ────────────


async def _tool(seeded, name, provider=None, **args):
    """Call one figure take-out tool as the agent door does (doubles: the
    placement judge, the editor, the render patches)."""
    import applire.mcp.server as server

    p1, p2, p3, p4 = _cv_patches(seeded["db"])
    with p1, p2, p3, p4, patch("applire.services.cv.get_provider", return_value=Judge()), \
         patch("applire.mcp.server.get_provider", return_value=provider or Editor()), \
         patch("applire.mcp.server.get_db", return_value=_db_cm(seeded["db"])):
        return await getattr(server, name)(**args)


async def _held(seeded, kind, content=None):
    from applire.models.cv import GeneratedCV

    await _vault(seeded["db"], _vault_for(kind))
    result = await _render(seeded, content or _content(MES_EN))
    record = await seeded["db"].get(GeneratedCV, uuid.UUID(result["document_id"]))
    return result["document_id"], record


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_agent_door_propose_shows_the_line_and_changes_nothing(seeded, kind):
    cv_id, record = await _held(seeded, kind)
    state_before, rows_before = copy.deepcopy(record.review_state), _figure_rows(record)
    out = await _tool(seeded, "propose_figure_out", cv_id=cv_id, text=MES_EN)
    assert out["offered"] is True and out["line"] == MES_EN_WORK and out["before"] == MES_EN
    assert out["basis"] and "apply_figure_out" in out["next"]
    await seeded["db"].refresh(record)
    assert record.review_state == state_before and _figure_rows(record) == rows_before


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", KINDS)
async def test_agent_door_apply_with_the_proposed_basis_clears_the_point(seeded, kind):
    cv_id, record = await _held(seeded, kind)
    proposal = await _tool(seeded, "propose_figure_out", cv_id=cv_id, text=MES_EN)
    out = await _tool(seeded, "apply_figure_out", cv_id=cv_id, text=MES_EN,
                      line=proposal["line"], basis=proposal["basis"])
    assert out["cv_id"] == cv_id and out["still_listed"] is False
    await seeded["db"].refresh(record)
    assert _figure_rows(record) == {}
    assert MES_EN_WORK in json.dumps(record.section_overrides or {}, ensure_ascii=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", ["line", "basis", "line-changed"])
async def test_agent_door_a_stale_or_foreign_apply_is_refused_with_no_state(seeded, tamper):
    from applire.mcp.errors import McpError  # noqa: F401 — the refusal type

    cv_id, record = await _held(seeded, "figureOnOtherWork")
    proposal = await _tool(seeded, "propose_figure_out", cv_id=cv_id, text=MES_EN)
    args = {"cv_id": cv_id, "text": MES_EN, "line": proposal["line"], "basis": proposal["basis"]}
    if tamper == "line":
        args["line"] = "Connected the production MES."
    elif tamper == "basis":
        args["basis"] = "f" * 32
    else:
        changed = MES_EN.replace("automatically", "nightly")
        cv_id2, record = await _held(seeded, "figureOnOtherWork", _content(changed))
        args["cv_id"] = cv_id2
    state_before = copy.deepcopy(record.review_state)
    with pytest.raises(Exception) as exc:
        await _tool(seeded, "apply_figure_out", **args)
    msg = str(exc.value)
    assert "propose_figure_out again" in msg
    assert MES_EN not in msg and MES_EN_WORK not in msg, "the refusal carries no state of the line"
    await seeded["db"].refresh(record)
    assert record.review_state == state_before and _figure_rows(record), "nothing written"


@pytest.mark.asyncio
async def test_agent_door_a_refused_edit_is_not_offered(seeded):
    cv_id, record = await _held(seeded, "figureOnOtherWork")
    out = await _tool(seeded, "propose_figure_out",
                      Editor(MES_EN_WORK[:-1] + "; turnaround fell by 30%."), cv_id=cv_id, text=MES_EN)
    assert out["offered"] is False and out["line"] is None and out["basis"] is None
    assert out["plain"] == "The figure could not be taken out cleanly."
    assert "decide_open_points" in out["next"]
    await seeded["db"].refresh(record)
    assert MES_EN in _figure_rows(record)


@pytest.mark.asyncio
async def test_agent_door_propose_resolves_only_a_listed_figure_point_by_its_text(seeded):
    cv_id, _record = await _held(seeded, "figureOnOtherWork", _content(MES_EN, "Led the laboratory IT team."))
    for text in ("Led the laboratory IT team.", "not a line of this document", ""):
        with pytest.raises(Exception) as exc:
            await _tool(seeded, "propose_figure_out", cv_id=cv_id, text=text)
        assert "figure point" in str(exc.value)
    with pytest.raises(Exception, match="exactly one"):
        await _tool(seeded, "propose_figure_out", text=MES_EN)
