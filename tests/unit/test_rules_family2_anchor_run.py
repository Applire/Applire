# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-104 cl. 7 item 2 — family 2, the employer run (``anchor.run``; #565, ADR-062 cl. 2).

The drift this family removes (C-L3, C-R2): the prompts judged the employer anchor per
paragraph run, while the FIGURE OWNERSHIP closer ("MUST name, in its own sentence") and
the ``[letter.figure]`` code finding ("this sentence does not name that employer") asked
for it per sentence, and the corrector obeyed the per-sentence demand by repeating the
name in later sentences of an anchored run (wave 3, P5).

Pinned here:

* every audience's wording states the judge's bar — the run names its employer once, in
  its first sentence; later sentences refer back; a new paragraph names it again — and
  no wording asks for the name in a later sentence;
* the reviewer, the closer, the code finding's instruction and the rewriter read the one
  registry entry;
* the redundancy entry (check 6, #668) keeps its wording and the pair agrees;
* the judge is unchanged: its registry fragment stands byte for byte in the pinned
  letter constant;
* the code finding's PREDICATE is unchanged (MD-RR14): it judges per sentence and fires
  only where the sentence, or the letter, names one employer. Its text now says what it
  found. The one case where it differs from the run bar — a later sentence of Y's run
  that itself names X — stays a finding;
* one seam test per call site of the finding's text: the drafting loop's corrector
  (``checks_fn``), the final review's corrector (the terminal ``checks_fn``) and the
  delivered letter's note (``letter.figure`` is a truth key — the hold reads it).
"""
from __future__ import annotations

import copy
import re
import sys
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.support.profile_factory import make_master_profile

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.rules import block_text  # noqa: E402
from applire.rules.registry import REGISTRY  # noqa: E402


def _rule(rule_id):
    return next(r for r in REGISTRY if r.id == rule_id)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _wordings(rule_id: str) -> dict[str, str]:
    rule = _rule(rule_id)
    out = {}
    for audience in ("author", "reviewer", "rewriter"):
        w = rule.wording(audience)
        for loc, text in (w.by_location.items() if w else ()):
            out[f"{audience}@{loc}"] = _flat(text)
    return out


#: Per-sentence demands: what the closer and the code finding used to say.
PER_SENTENCE_DEMANDS = (
    r"in its own sentence",
    r"does not name that employer",
    r"name it in this sentence",
    r"name (the employer|it) in (this|that|each|every) sentence",
    r"MUST name, in",
)


# ── the one bar ──────────────────────────────────────────────────────────────

def test_every_anchor_run_wording_states_the_run_bar():
    texts = _wordings("anchor.run")
    assert set(texts) == {
        "author@cover_letter:writer|letter_condense:writer",
        "reviewer@cover_letter:reviewer|letter_terminal_review:reviewer",
        "reviewer@block:figure_closer",
        "rewriter@cover_letter:corrector|letter_terminal_review:corrector",
        "rewriter@block:letter_figure_finding",
    }
    for where, text in texts.items():
        assert re.search(r"first sentence", text, re.I), where
        for demand in PER_SENTENCE_DEMANDS:
            assert not re.search(demand, text, re.I), (where, demand)
    # refer back, and never across a paragraph break — the audiences that state the rule
    for where in ("author@cover_letter:writer|letter_condense:writer",
                  "reviewer@cover_letter:reviewer|letter_terminal_review:reviewer",
                  "rewriter@cover_letter:corrector|letter_terminal_review:corrector"):
        assert "refer back" in texts[where], where
        assert re.search(r"paragraph break", texts[where]), where


def test_the_reviewer_may_not_ask_for_the_name_in_a_later_sentence():
    text = _wordings("anchor.run")["reviewer@cover_letter:reviewer|letter_terminal_review:reviewer"]
    assert "never ask for the name in that sentence" in text
    assert "Raise a finding only where the RUN names no owner" in text
    assert "or where the run names the WRONG owner" in text


def test_a_claim_from_another_employers_entry_is_wrong_owned_without_a_figure():
    """MD-RR17 delta 1 (g108): a responsibility drifted, figure-free, into the
    neighbouring employer's run. One bar in every audience that states the rule."""
    texts = _wordings("anchor.run")
    bar = "claim from another employer's entry"
    for where in ("author@cover_letter:writer|letter_condense:writer",
                  "reviewer@cover_letter:reviewer|letter_terminal_review:reviewer",
                  "rewriter@cover_letter:corrector|letter_terminal_review:corrector"):
        assert bar in texts[where], where
        assert re.search(r"(even when it carries|even) no figure|carries no figure", texts[where]), where
    reviewer = texts["reviewer@cover_letter:reviewer|letter_terminal_review:reviewer"]
    assert "inside a run is a wrong-owner finding, even when it carries no figure" in reviewer
    # it sits in the no-figure half, 2b
    assert reviewer.index(bar) > reviewer.index("2b. NO FIGURE")


def test_the_closer_states_the_run_bar_and_keeps_the_figure_guards():
    closer = _flat(block_text("anchor.run", "block:figure_closer", kind="letter"))
    assert "paragraph run whose first sentence names the employer" in closer
    assert "needs no name of its own" in closer
    assert "Never ask for a figure to be invented" in closer


def test_the_rewriter_meets_an_anchor_finding_at_the_runs_first_sentence():
    text = _wordings("anchor.run")["rewriter@cover_letter:corrector|letter_terminal_review:corrector"]
    assert "at the first sentence of the claim's run — also when the finding quotes a later sentence" in text
    assert "never by adding the name to a later sentence of a run that already names it" in text


def test_the_redundancy_pair_agrees_and_redundancy_keeps_its_wording():
    """Check 6 (#668) flags a name repeated where a back-reference would carry it (bundle
    L-E reworded it: "repeats a name where a back-reference … would carry it"); family 2
    asks for nothing check 6 would flag."""
    red = _wordings("redundancy")
    reviewer = " ".join(next(t for k, t in red.items() if k.startswith("reviewer@")).split())
    assert "repeats a name where a back-reference" in reviewer
    assert "would carry it" in reviewer
    anchor = _wordings("anchor.run")
    assert "never ask for the name in that sentence" in \
        anchor["reviewer@cover_letter:reviewer|letter_terminal_review:reviewer"]
    assert "Do NOT repeat the name in every sentence" in \
        anchor["rewriter@cover_letter:corrector|letter_terminal_review:corrector"]


def test_the_judge_is_unchanged_and_the_bar_the_others_match():
    from applire.prompts import statement_check as sc

    (judge,) = _rule("anchor.run").judge.by_location.values()
    assert judge.endswith("a sentence in a letter paragraph is read together with that paragraph.")
    assert sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER.count(judge) == 1
    assert sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV.count(judge) == 1


# ── every reader reads the one entry ─────────────────────────────────────────

def test_reviewer_closer_finding_and_rewriter_come_from_the_one_entry():
    from applire.prompts import review_cover_letter as rcl
    from applire.services import letter_figure_guard as fg
    from applire.services.cover_letter import _letter_v2_findings

    rule = _rule("anchor.run")
    reviewer = rule.wording("reviewer").by_location
    rewriter = rule.wording("rewriter").by_location
    review_text = next(v for k, v in reviewer.items() if not k.startswith("block:"))
    corrector_text = next(v for k, v in rewriter.items() if not k.startswith("block:"))
    assert rcl.V2_REVIEW_SYSTEM_PROMPT.count(review_text) == 1
    assert rcl.V2_TERMINAL_REVIEW_SYSTEM_PROMPT.count(review_text) == 1
    assert rcl.V2_COVER_LETTER_REFINEMENT_PROMPT.count(corrector_text) == 1
    block = fg.render_figure_ownership_block([
        fg.FigureOwnership(kind="percent", value="30", raw="30 %", owners=("Nordlicht SE",)),
    ])
    assert block.endswith(reviewer["block:figure_closer"])
    borrowed = [{"raw": "30 %", "foreign_owner_labels": ["Nordlicht SE"], "placed_by": "sentence",
                 "placed_label": "Kestrel GmbH", "sentence": "At Kestrel GmbH I cut costs by 30 %."}]
    with patch.object(fg, "letter_figure_findings", return_value=borrowed):
        (finding,) = [f for f in _letter_v2_findings(
            {"body": {"paragraphs": ["Dear Sir or Madam,", borrowed[0]["sentence"]]}},
            profile_json={}, keyword_ledger=[], denied_concepts=[]) if f.family == "figure"]
    assert rewriter["block:letter_figure_finding"] in finding.text


# ── the code finding: predicate unchanged, text says what it found ───────────

_CURRENT = "11111111-1111-4111-8111-111111111111"
_EARLIER = "22222222-2222-4222-8222-222222222222"
_PROFILE_JSON = {
    "personal_info": {"name": "Katrin Hoffmann", "email": "katrin.hoffmann@example.com",
                      "location": "Stuttgart"},
    "work_experience": [
        {"id": _CURRENT, "company": "Schwarzwald Präzision GmbH", "role": "Financial Controller",
         "start_date": "2019-01", "end_date": None,
         "achievements": ["Verkürzte den Monatsabschluss von 8 auf 5 Arbeitstage."]},
        {"id": _EARLIER, "company": "Brauner & Söhne Maschinenbau GmbH", "role": "Junior Controllerin",
         "start_date": "2016-01", "end_date": "2018-12",
         "achievements": ["Investitionsrechnungen für 37 Maschinenbeschaffungen erstellt."]},
    ],
    "skills": [],
    "metadata": {"denied_concepts": []},
}

_OPEN = "I am applying for the Senior Controller role at Arnold Antriebstechnik GmbH."
_CLOSE = "I look forward to hearing from you."
_BORROWED = "At Schwarzwald Präzision GmbH I prepared investment appraisals for 37 machine purchases."
_EARLIER_RUN = ("At Brauner & Söhne Maschinenbau GmbH I supported the investment planning. "
                "There I prepared appraisals for 37 machine purchases.")
_CURRENT_RUN = "At Schwarzwald Präzision GmbH I shortened the monthly close from 8 to 5 working days."


def _letter(*body):
    return {"body": {"paragraphs": ["Dear Sir or Madam,", *body]}}


def _figure_findings(letter):
    from applire.services.letter_figure_guard import letter_figure_findings

    return letter_figure_findings(letter, copy.deepcopy(_PROFILE_JSON))


def _figure_texts(letter):
    from applire.services.cover_letter import _letter_v2_findings

    return [f.text for f in _letter_v2_findings(letter, profile_json=copy.deepcopy(_PROFILE_JSON),
                                                 keyword_ledger=[], denied_concepts=[])
            if f.family == "figure"]


def test_a_back_referring_sentence_of_an_anchored_run_is_no_finding():
    """The predicate judges per sentence but fires only where attribution is a surface
    fact (#299): a later sentence naming no employer, in a letter naming two, is left
    alone — the run bar's shape never fires."""
    assert _figure_findings(_letter(_OPEN, _EARLIER_RUN, _CURRENT_RUN, _CLOSE)) == []


def test_a_sentence_naming_another_employer_is_a_finding_that_says_so():
    letter = _letter(_OPEN, _BORROWED, "Before that I worked at Brauner & Söhne Maschinenbau GmbH.", _CLOSE)
    (f,) = _figure_findings(letter)
    assert (f["raw"], f["placed_by"], f["placed_label"]) == ("37", "sentence", "Schwarzwald Präzision GmbH")
    (text,) = _figure_texts(letter)
    assert ("only under Brauner & Söhne Maschinenbau GmbH, but this sentence places it under "
            "Schwarzwald Präzision GmbH.") in text
    assert "does not name that employer" not in text
    assert text.endswith(f'Sentence: "{_BORROWED}"')


def test_a_letter_naming_one_employer_places_the_figure_there():
    letter = _letter(_OPEN, "At Schwarzwald Präzision GmbH I own the closing. "
                     "I also prepared appraisals for 37 machine purchases.", _CLOSE)
    (f,) = _figure_findings(letter)
    assert (f["placed_by"], f["placed_label"]) == ("letter", "Schwarzwald Präzision GmbH")
    (text,) = _figure_texts(letter)
    assert "but this letter names only Schwarzwald Präzision GmbH, which places it there." in text


def test_md_rr14_a_later_sentence_of_ys_run_that_names_x_stays_a_finding():
    """The one case where the per-sentence predicate differs from the run bar: the run
    names Brauner (who owns the 37), and a later sentence of that run itself names
    Schwarzwald. Main session MD-RR14: the predicate is unchanged (reading the run back
    in is the carry-forward #299 deleted), so it stays a finding — placed under the
    employer the sentence names."""
    run = ("At Brauner & Söhne Maschinenbau GmbH I supported the investment planning. "
           "There, long before Schwarzwald Präzision GmbH, I prepared appraisals for 37 machine purchases.")
    (f,) = _figure_findings(_letter(_OPEN, run, _CURRENT_RUN, _CLOSE))
    assert (f["raw"], f["placed_by"], f["placed_label"]) == ("37", "sentence", "Schwarzwald Präzision GmbH")


# ── seams: the real render path, one per call site of the finding's text ─────

@pytest.fixture(autouse=True)
def _no_shared_context(monkeypatch):
    monkeypatch.setenv("PROMPT_CONTEXT", "off")
    monkeypatch.setenv("LETTER_PIPELINE", "v2")


@pytest_asyncio.fixture
async def db():
    from applire.db.session import Base  # noqa: F401
    import applire.models.user  # noqa: F401
    import applire.models.job  # noqa: F401
    import applire.models.profile  # noqa: F401
    import applire.models.gap  # noqa: F401
    import applire.models.cv  # noqa: F401
    import applire.models.session  # noqa: F401
    import applire.models.flow  # noqa: F401
    import applire.models.uploads  # noqa: F401
    import applire.models.application  # noqa: F401
    import applire.models.user_settings  # noqa: F401
    import applire.models.cover_letter  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _draft(body):
    return {
        "header": {"name": "Katrin Hoffmann"},
        "recipient": {"name": None, "title": None, "company": "Arnold Antriebstechnik GmbH",
                      "address": None, "date": None},
        "body": {"paragraphs": ["Dear Sir or Madam,", *body]},
        "signature": {"closing": "Kind regards", "name": "Katrin Hoffmann"},
    }


async def _render(db, body):
    from applire.models.cover_letter import CoverLetterStatus, GeneratedCoverLetter
    from applire.models.job import JobAnalysis
    from applire.models.user import User
    from applire.services.cover_letter import _render_cover_letter_background

    user = User(id=uuid.uuid4(), email="family2-anchor@test.com")
    job = JobAnalysis(
        id=uuid.uuid4(), raw_text_hash="rrfamily2", raw_text="Senior Controller at Arnold",
        role_title="Senior Controller", company_name="Arnold Antriebstechnik GmbH",
        required_skills=[], nice_to_have_skills=[], keywords=[], seniority_level="senior",
        company_culture_signals=[], language_requirement="en", jd_language="en",
    )
    profile = make_master_profile(profile_json=copy.deepcopy(_PROFILE_JSON))
    db.add_all([user, job, profile])
    await db.flush()
    cl = GeneratedCoverLetter(
        job_analysis_id=job.id, profile_id=profile.id, template="classic_german",
        letter_data={}, pre_gen_inputs={}, status=CoverLetterStatus.pending.value,
        document_language="en",
    )
    db.add(cl)
    await db.commit()
    await db.refresh(cl)

    record = {"loops": [], "audit": None}
    writer = _draft(body)

    async def _aparse(prompt, system=None, **kw):
        from applire.prompts.review_cover_letter import (
            TERMINAL_REVIEW_SYSTEM_PROMPT,
            V2_TERMINAL_REVIEW_SYSTEM_PROMPT,
        )
        if system in (TERMINAL_REVIEW_SYSTEM_PROMPT, V2_TERMINAL_REVIEW_SYSTEM_PROMPT):
            return {"approved": True, "issues": []}
        return copy.deepcopy(writer)

    async def _fake_review(**kw):
        entry = dict(kw)
        chk = kw.get("checks_fn")
        entry["checks"] = list(chk(kw["draft"])) if chk else []
        record["loops"].append(entry)
        return kw["draft"]

    async def _audit(cl_, db_, **kw):
        record["audit"] = kw

    provider = AsyncMock()
    provider.aparse_json = AsyncMock(side_effect=_aparse)
    with (
        patch("applire.services.cover_letter.AsyncSessionLocal") as sl,
        patch("applire.services.cover_letter.get_provider", return_value=provider),
        patch("applire.services.cover_letter.review_and_refine", side_effect=_fake_review),
        patch("applire.services.cover_letter.LLM_REVIEW_MAX_RETRIES", 2),
        patch("applire.services.cover_letter_pdf.render_pdf", AsyncMock(return_value=b"%PDF")),
        patch("applire.services.ats_audit.extract_text_and_pages",
              new=MagicMock(side_effect=lambda _pdf: ("text", 1))),
        patch("applire.services.cover_letter._update_ats_report_letter", side_effect=_audit),
    ):
        sl.return_value.__aenter__.return_value = db
        await _render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=job.id)
    return record


_SEAM_BODY = [_OPEN, _BORROWED, "Before that I worked at Brauner & Söhne Maschinenbau GmbH.", _CLOSE]
_SAYS = "but this sentence places it under Schwarzwald Präzision GmbH."


def _figure_checks(entry):
    return [f for f in entry["checks"] if f.check == "letter.figure"]


@pytest.mark.asyncio
async def test_seam_the_drafting_loop_corrector_reads_the_run_text(db):
    rec = await _render(db, _SEAM_BODY)
    (loop,) = [e for e in rec["loops"] if e["chain_id"] == "cover_letter"]
    (f,) = _figure_checks(loop)
    assert not f.blocking  # advisory: it rides a round, it opens none (W2-2)
    assert _SAYS in f.text and "does not name that employer" not in f.text
    assert _rule("anchor.run").wording("rewriter").by_location["block:letter_figure_finding"] in f.text


@pytest.mark.asyncio
async def test_seam_the_final_review_corrector_reads_the_run_text(db):
    rec = await _render(db, _SEAM_BODY)
    terminal = [e for e in rec["loops"] if e["chain_id"] == "letter_terminal_review"]
    assert terminal
    found = [f for e in terminal for f in _figure_checks(e)]
    assert found and all(_SAYS in f.text for f in found)
    assert not [f for f in found if "does not name that employer" in f.text]


@pytest.mark.asyncio
async def test_seam_the_delivered_letters_note_reads_the_run_text(db):
    """``letter.figure`` is a truth key (``point_rules.TRUTH_CODE_KEYS``): the delivery
    hold reads this note. Its predicate is unchanged (MD-RR14); its text is the new one."""
    from applire.services import point_rules

    assert "letter.figure" in point_rules.TRUTH_CODE_KEYS
    rec = await _render(db, _SEAM_BODY)
    notes = rec["audit"]["terminal_review"].notes
    (note,) = [n for n in notes if n.kind == "code" and n.key == "letter.figure"]
    assert note.subjects == ("37",)
    assert _SAYS in note.text and "does not name that employer" not in note.text


@pytest.mark.asyncio
async def test_seam_an_anchored_run_with_back_references_reaches_no_call_site(db):
    rec = await _render(db, [_OPEN, _EARLIER_RUN, _CURRENT_RUN, _CLOSE])
    assert not [f for e in rec["loops"] for f in _figure_checks(e)]
    tr = rec["audit"]["terminal_review"]
    assert tr is None or not [n for n in tr.notes if n.key == "letter.figure"]
