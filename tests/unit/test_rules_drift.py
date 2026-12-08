# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-104 cl. 5 — the drift controls (a), (c), (d) and (e), as far as they can be
stated on the step-0a legacy wordings. Control (b), the private-copy lint, is
``test_rules_no_private_copies.py``.

A part that only holds once a family's per-site wordings are collapsed (step 0b) is
written now and marked ``xfail(strict=True)`` with the family that turns it green, so
the day it passes the marker has to go.

(a) PROVENANCE — the letter and CV chains run in-process (the golden driver,
    ``_rules_golden_chains``) under ``applire.rules.recording()``:
    every render of one document carries ONE digest; every contributing call's system
    prompt carries every system part of its own site's render; no system prompt carries
    another audience's system part; no author or rewriter call carries a reviewer
    span anywhere in its prompts (system, user, the shared ``source``) — except the
    legacy cases listed in ``LEGACY_REVIEWER_SPANS`` (cl. 9's incident shape, open
    until the families move them).
(c) ONE BAR FROM ONE SOURCE — numbers equal the norm registry for every region; the
    reviewer's bar names the author's case.
(d) JUDGE PARITY — the letter judge's SHA-256 pin (cl. 8) and the four shared fragments
    byte for byte in BOTH pinned constants; every registry judge wording too.
(e) THE CLASS IS A FACT THE LOOP OBEYS — for every entry, a recording reviewer raising a
    finding of that rule.
"""
from __future__ import annotations

import hashlib
import re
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

from applire.norms import REGION_NORMS  # noqa: E402
from applire.prompts import statement_check as sc  # noqa: E402
from applire.rules import (  # noqa: E402
    AUDIENCES,
    DocumentFacts,
    compile_rules,
    default_rule_set,
    recording,
    render_for_site,
)
from applire.rules.model import ROUND_PATTERN, is_system_slot, parse_location  # noqa: E402
from applire.rules.registry import REGISTRY  # noqa: E402
from applire.rules.render import fill  # noqa: E402
from applire.rules.sites import site_audience  # noqa: E402

#: The letter's truth round has no site: it is the drafting corrector's mount
#: (rules/sites.py). The CV chain's site-less calls are outside the document rules.
SITE_OF_CALL = {"letter": {None: "cover_letter:corrector"}, "cv": {}}


@pytest.fixture(autouse=True)
def _v2_with_the_shared_context(monkeypatch):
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


async def _run(kind: str, db):
    chains.import_applire()  # module constants render at import, outside the recorded run
    with recording() as events:
        if kind == "letter":
            calls = await chains.capture_letter(
                db, language="de",
                pre_gen={"availability": "3 Monate Kündigungsfrist",
                         "motivation": "Die Integrationsplattform der Nordlicht Therapeutics SE reizt mich."})
        else:
            calls = await chains.capture_cv(db, language="en")
    return calls, events


def _texts(rule_set, audience: str, *, system_only: bool) -> dict[str, str]:
    """``{rule id at location: text}`` of every wording of ``audience`` in the set, with
    the facts filled and a per-round block cut at its first round placeholder."""
    out: dict[str, str] = {}
    for r in rule_set.rules:
        w = r.wording(audience)
        if w is None:
            continue
        for loc, text in w.by_location.items():
            sites, slot = parse_location(loc)
            if system_only and (sites[0].startswith("block:") or not is_system_slot(slot)):
                continue
            t = fill(text, rule_set)
            m = ROUND_PATTERN.search(t)
            out[f"{r.id}@{loc}"] = t[: m.start()] if m else t
    return out


# ── (a) provenance ───────────────────────────────────────────────────────────

#: Reviewer-audience spans an author or rewriter call carries TODAY (cl. 9's incident
#: shape): the reviewer's RECORDED JOB TITLES and KEYWORD LEDGER blocks are folded into
#: the loop's shared ``source``, which the corrector reads too. The list may only shrink.
LEGACY_REVIEWER_SPANS = {
    ("letter", "rewriter", "ledger.do_not_claim@block:ledger_reviewer#dnc"),
    ("letter", "rewriter", "ledger.missing_term@block:ledger_reviewer"),
    ("letter", "rewriter", "titles.names@block:role_titles"),
    ("letter", "rewriter", "titles.names@block:role_titles#both"),
    ("cv", "rewriter", "ledger.do_not_claim@block:ledger_reviewer#dnc"),
    ("cv", "rewriter", "ledger.missing_term@block:ledger_reviewer"),
}


def _provenance(kind: str, calls, events):
    rule_set = default_rule_set(kind)
    digests = {e.digest for e in events}
    sites_rendered = {e.site for e in events if e.kind == "site"}
    reviewer_spans = _texts(rule_set, "reviewer", system_only=False)
    system_parts = {a: _texts(rule_set, a, system_only=True) for a in AUDIENCES}
    missing, foreign, leaked = [], [], set()
    for c in calls:
        site = SITE_OF_CALL[kind].get(c["site"], c["site"])
        audience = site_audience(site) if site else None
        if audience is None:
            continue
        own = render_for_site(rule_set, site)
        for key, part in own.parts.items():
            slot = key.split("#", 1)[1] if "#" in key else None
            if is_system_slot(slot) and part not in c["system"]:
                missing.append((c["site"], key))
        for other in AUDIENCES:
            if other == audience:
                continue
            for key, text in system_parts[other].items():
                if text in c["system"] and text not in own.parts.values():
                    foreign.append((c["site"], key))
        if audience in ("author", "rewriter"):
            for key, text in reviewer_spans.items():
                if text and (text in c["system"] or text in c["prompt"]):
                    leaked.add((kind, audience, key))
    return digests, sites_rendered, missing, foreign, leaked


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["letter", "cv"])
async def test_a_every_call_of_one_document_reads_one_rule_set_in_its_own_audience(kind, db):
    calls, events = await _run(kind, db)
    digests, sites_rendered, missing, foreign, leaked = _provenance(kind, calls, events)
    assert len(digests) == 1, f"{kind}: renders from {len(digests)} rule sets in one document"
    assert digests == {default_rule_set(kind).digest}
    called = {SITE_OF_CALL[kind].get(c["site"], c["site"]) for c in calls}
    with_audience = {s for s in called if s and site_audience(s)}
    unrendered = {s for s in with_audience - sites_rendered
                  if render_for_site(default_rule_set(kind), s).parts}
    assert not unrendered, f"{kind}: calls with rules whose site never rendered: {unrendered}"
    assert not missing, f"{kind}: a call lacks a part of its own render: {missing[:5]}"
    assert not foreign, f"{kind}: a call carries another audience's system part: {foreign[:5]}"
    assert leaked <= LEGACY_REVIEWER_SPANS, f"new reviewer spans in author/rewriter calls: {leaked - LEGACY_REVIEWER_SPANS}"
    stale = {x for x in LEGACY_REVIEWER_SPANS if x[0] == kind} - leaked
    assert not stale, f"LEGACY_REVIEWER_SPANS lists spans that no longer leak — remove them: {stale}"


@pytest.mark.xfail(strict=True, reason="ledger family (missing posting term, DO NOT CLAIM) and names "
                   "family: the reviewer's ledger and RECORDED JOB TITLES blocks ride in the shared "
                   "`source` the corrector reads (cl. 9's incident shape)")
@pytest.mark.asyncio
async def test_a_no_author_or_rewriter_call_carries_a_reviewer_span(db):
    for kind in ("letter", "cv"):
        calls, events = await _run(kind, db)
        assert not _provenance(kind, calls, events)[4]


def test_a_the_site_table_names_an_audience_for_every_document_site():
    from applire.prompts.preamble import SITES

    for key, site in SITES.items():
        if site.doc in ("cv", "letter"):
            assert site.audience in ("author", "reviewer", "rewriter"), key
            want = {"writer": "author", "reviewer": "reviewer", "corrector": "rewriter"}.get(site.role)
            if key == "letter_condense:writer":
                want = "author"  # step 0a: the condense reads the writer's system prompt
            elif site.role == "editor":
                want = "rewriter"
            assert site.audience == want, key
        else:
            assert site.audience is None, key


@pytest.mark.xfail(strict=True, reason="ADR-104 cl. 2 names the condense a rewriter; it reads the "
                   "writer's system prompt until then. Not family 1: its brief keeps the condense's "
                   "trigger, page measure and prompt, only its word target reads the upper bound")
def test_a_the_condense_is_a_rewriter_site():
    assert site_audience("letter_condense:writer") == "rewriter"


# ── (c) one bar from one source ──────────────────────────────────────────────

def _numbers(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"\b\d+\b", text)]


#: An operator's range (SF-RULES.8: the one-bar test runs with an override set). Both
#: numbers differ from every region's norm, so a number read from anywhere else shows.
_OVERRIDE = {"letter_body_min_words": 180, "letter_body_max_words": 260}


@pytest.fixture(params=[None, "override"], ids=["norm", "override"])
def word_range(request):
    """``None`` = the region norm; ``"override"`` = the operator's range, set through
    the ADR-093 admin overlay (the path a panel write takes)."""
    from applire import config as app_config

    if request.param is None:
        yield None
        return
    app_config.set_overlay_latest(_OVERRIDE)
    try:
        yield (_OVERRIDE["letter_body_min_words"], _OVERRIDE["letter_body_max_words"])
    finally:
        app_config.set_overlay_latest({})


def _length_text(rs, audience: str) -> str:
    w = next(r for r in rs.rules if r.id == "letter.length").wording(audience)
    return " ".join(fill(t, rs) for t in w.by_location.values())


@pytest.mark.parametrize("region", sorted(REGION_NORMS))
def test_c_the_length_numbers_are_the_norm_registrys_for_every_region(region, word_range):
    facts = DocumentFacts.for_document("letter", language="en", pipeline="v2", market=region)
    rs = compile_rules("letter", facts)
    norm = REGION_NORMS[region]
    lo, hi = word_range or (norm.letter_body_word_floor, norm.letter_body_word_budget)
    assert (facts.word_floor, facts.word_budget) == (lo, hi)
    author = render_for_site(rs, "cover_letter:writer").facts_block
    assert _numbers(author) == [lo, hi, norm.letter_pages]
    for site in ("cover_letter:reviewer", "letter_terminal_review:reviewer"):
        part = " ".join(v for k, v in render_for_site(rs, site).parts.items()
                        if k.split("#")[0] == "letter.length")
        assert _numbers(part) == [lo, hi], site
    assert _numbers(_length_text(rs, "rewriter")) == [hi]
    # no wording carries a number of its own: every digit comes from a fact
    for a in AUDIENCES:
        w = next(r for r in REGISTRY if r.id == "letter.length").wording(a)
        for text in (w.by_location.values() if w else ()):
            assert not re.findall(r"\d", re.sub(r"\{\{fact:[a-z_]+\}\}", "", text)), a


def test_c_author_reviewer_and_rewriter_state_the_same_range(word_range):
    """Family 1 (SG-25): the author and the reviewer state the same range, the rewriter
    (the corrector's RENDER MEASURE) and the condense the same upper bound — one fact."""
    from applire.prompts.cover_letter import build_condense_prompt, render_measure_block

    rs = default_rule_set("letter")
    author = set(_numbers(render_for_site(rs, "cover_letter:writer").facts_block))
    reviewer = set(_numbers(_length_text(rs, "reviewer")))
    measure = render_measure_block(word_count=0, word_budget=rs.facts.word_budget, page_count=None,
                                   letter_pages=rs.facts.letter_pages, rule_set=rs)
    rewriter = set(_numbers(next(ln for ln in measure.splitlines() if "patch must not lengthen" in ln)))
    assert set(_numbers(measure.splitlines()[0])) == {0, rs.facts.word_budget}  # the measure line
    condense = build_condense_prompt({"body": {"paragraphs": ["x"]}}, rs.facts.word_budget, 2,
                                     letter_pages=rs.facts.letter_pages)
    want = {rs.facts.word_floor, rs.facts.word_budget}
    if word_range:
        assert want == set(word_range)
    assert want <= author and want <= reviewer
    assert rewriter == {rs.facts.word_budget}
    assert f"AT MOST {rs.facts.word_budget} words" in condense


#: SF-RULES.8: the only readers of the norm's word numbers. ``config`` checks the
#: operator's environment range at startup, before the registry can be imported.
_NORM_WORD_READERS = {"norms.py", "config.py"}


def test_c_no_module_reads_the_norms_word_numbers_but_the_registry():
    import ast

    root = _backend / "applire"
    hits = []
    for path in root.rglob("*.py"):
        rel = path.relative_to(root).as_posix()
        if rel in _NORM_WORD_READERS or rel.startswith("rules/"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and node.attr in (
                    "letter_body_word_budget", "letter_body_word_floor"):
                hits.append(f"{rel}:{node.lineno}")
    assert not hits, f"read the word range from DocumentFacts (rules.facts), not the norm: {hits}"


_BOUND_PATTERNS = (r"(\d+) to (\d+) words", r"at or under (\d+) words", r"AT MOST (\d+) words",
                   r"word budget (\d+)", r"WORD BUDGET: at most (\d+)")


@pytest.mark.asyncio
async def test_c_one_bar_reaches_every_call_of_a_generation_with_an_override_set(db, monkeypatch):
    """SF-RULES.8: with the operator's range set (the admin overlay), every word bound any
    call of one real letter generation states is that range — none is the norm's."""
    from applire import config as app_config

    app_config.set_overlay_latest(_OVERRIDE)
    try:
        calls, _ = await _run("letter", db)
    finally:
        app_config.set_overlay_latest({})
    seen: dict[str, set[int]] = {}
    for c in calls:
        text = f"{c['system']}\n{c['prompt']}"
        for pat in _BOUND_PATTERNS:
            for m in re.finditer(pat, text):
                seen.setdefault(c["site"], set()).update(int(g) for g in m.groups())
    assert seen, "no call stated a word bound"
    assert set().union(*seen.values()) == {180, 260}, seen
    assert {"cover_letter:writer", "cover_letter:reviewer", "letter_terminal_review:reviewer",
            "letter_condense:writer"} <= set(seen), sorted(seen)


#: (rule, the case the author's instruction names, the same case in the reviewer's bar),
#: case-insensitive regexes over each audience's whole wording.
SAME_CASE = [
    ("anchor.run", r"paragraph", r"paragraph"),
    ("availability.input", r"notice period", r"notice period"),
    ("gap.ladder", r"einarbeiten", r"einarbeiten"),
    ("withheld.detail", r"kann\s+ich nicht\s+nennen", r"kann ich nicht nennen"),
    ("limits.stated", r"STATED LIMITS", r"STATED LIMITS"),
    ("titles.names", r"title is a name", r"Titles are names"),
    ("employer.facts_source", r"JOB DESCRIPTION", r"job_description"),
    ("employer.ended_station", r"present-tense", r"present tense"),
    ("redundancy", r"same fact", r"same fact"),
    ("pinned.verbatim", r"never extend", r"never extended"),  # bundle L-E
    ("scope.positioning", r"posting's own figure", r"posting's own figure"),  # bundle L-E
    ("language.document", r"recorded form", r"recorded form"),  # bundle L-E (L18, SG-24)  # bundle L-E: the writer states the reviewer's bar
    ("ledger.do_not_claim", r"has, has done, or knows", r"has, has done, or knows"),
    ("ledger.listed_only", r"list of tools or methods", r"list of tools or methods"),
    ("figure.cause", r"caused the result", r"caused the result"),  # bundle L-D (family 3)
    ("cv.figure_subject", r"14 Jahren Führungserfahrung", r"14 Jahren Führungserfahrung"),
    ("cv.agency", r"ORGANISATION-SCALE", r"ORGANISATION-SCALE"),
    ("cv.limits", r"EXPLICITLY DENIED", r"denial never grounds"),
    # bundle C-B (SG-24 rows entered with their reviewer wordings)
    ("cv.skills_list", r"Every skill you name in a bullet", r"a skill a bullet names is also in the list"),
    ("cv.role_budget", r"ROLE BULLET BUDGETS", r"ROLE BULLET BUDGETS"),
    ("cv.redundancy", r"nested bullets ONCE|nested project", r"nested under it"),
    ("cv.language", r"copied exactly, never translated", r"stay unchanged|copied verbatim"),
    ("cv.pinned", r"WORD-FOR-WORD", r"word-for-word"),  # MD-RR31: the CV's pinned facts
]


def _whole(rule, audience: str) -> str:
    w = rule.wording(audience)
    return "\n".join(w.by_location.values()) if w else ""


@pytest.mark.parametrize("rule_id,author_case,reviewer_case", SAME_CASE, ids=[s[0] for s in SAME_CASE])
def test_c_the_reviewers_bar_names_the_authors_case(rule_id, author_case, reviewer_case):
    rule = next(r for r in REGISTRY if r.id == rule_id)
    assert re.search(author_case, _whole(rule, "author"), re.I), f"{rule_id}: author"
    assert re.search(reviewer_case, _whole(rule, "reviewer"), re.I), f"{rule_id}: reviewer"


def test_c_every_entry_with_an_author_and_a_reviewer_wording_has_a_same_case_row():
    both = {r.id for r in REGISTRY if r.author is not None and r.reviewer is not None}
    assert both == {s[0] for s in SAME_CASE} | {"letter.length", "ledger.missing_term"}


@pytest.mark.xfail(strict=True, reason="figure and cause family (GB-31): the judge's cue list is the "
                   "canonical text; the CV writer and reviewer do not carry it yet")
def test_c_the_cause_cue_list_reaches_the_author_and_the_reviewer():
    rule = next(r for r in REGISTRY if r.id == "cv.figure_subject")
    for cue in ("thereby", "dadurch", "wodurch", "so dass"):
        assert cue in _whole(rule, "author") and cue in _whole(rule, "reviewer"), cue


@pytest.mark.xfail(strict=True, reason="every family (step 0b): a legacy entry still has one wording "
                   "per site; cl. 7 collapses each to one wording per audience")
def test_c_each_audience_has_one_wording():
    for r in REGISTRY:
        for a in AUDIENCES:
            w = r.wording(a)
            assert w is None or len(w.by_location) == 1, (r.id, a, w.locations)


# ── (d) judge parity ─────────────────────────────────────────────────────────

#: cl. 8: the letter judge's bytes on main 6eb5d908 (``v4+employer-rule``). The CV pin is
#: ``test_sg20_job_context.py::CV_SYSTEM_SHA256`` and is not touched here.
LETTER_SYSTEM_SHA256 = "b92b24e26b57ce84356569822b36481b34c7de1bc3117e6928aed6fd9953aeb8"

FRAGMENTS = {
    "cause": "Results and work: a result the profile records for a role or project may stand in the same "
             "sentence as other work of that same role or project;",
    "said-not-have": "or claims something the person said they do not have.",
    "placement": "Where the statement stands is part of what it says:",
    "figure equality": "makes a figure, level, scope or result different or larger",
}


def test_d_the_letter_judge_prompt_is_pinned_byte_for_byte():
    got = hashlib.sha256(sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER.encode("utf-8")).hexdigest()
    assert got == LETTER_SYSTEM_SHA256, (
        "STATEMENT_CHECK_SYSTEM_PROMPT_LETTER changed: a judge change goes through ADR-103's "
        "measurement (the 82 stored documents) before this pin moves")
    assert sc.STATEMENT_CHECK_PROMPT_VERSIONS["letter"] == "v4+employer-rule"


@pytest.mark.parametrize("name", sorted(FRAGMENTS))
def test_d_the_four_shared_fragments_stand_in_both_pinned_constants(name):
    frag = FRAGMENTS[name]
    assert sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV.count(frag) == 1, name
    assert sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER.count(frag) == 1, name


def test_d_every_registry_judge_wording_is_verbatim_in_both_pinned_constants():
    judged = [r for r in REGISTRY if r.judge is not None]
    # bundle L-D (family 3): figure.cause and figure.whole_career entered with their judge
    # fragments (the cause rule and the placement clause, verbatim in both constants).
    assert {r.id for r in judged} == {"anchor.run", "limits.stated", "figure.equality", "cv.figure_subject",
                                      "figure.cause", "figure.whole_career",
                                      "cv.skills_list"}  # bundle C-B: the skill-backing sentence
    # bundle C-A: a wording at the CV judge alone (cv.figure_subject's no-figure line, O-8)
    # stands in the CV constant (v4+C1); every other judge wording in both constants.
    from applire.rules.model import parse_location

    for r in judged:
        for loc, text in r.judge.by_location.items():
            sites, _slot = parse_location(loc)
            if "statement_check:cv" in sites:
                assert text in sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV, r.id
            if "statement_check:letter" in sites:
                assert text in sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER, r.id
    for name, frag in FRAGMENTS.items():
        assert any(frag in t or t in frag for r in judged for t in r.judge.by_location.values()), name


def test_d_every_judge_wording_names_every_pinned_constant_it_stands_in():
    """MD-RR31 (delivery tier): the check above runs one way only — a wording must stand
    in the constants it names. figure.cause and figure.whole_career named the letter's
    alone, though their text stands in both: a CV judge change would not have listed them."""
    from applire.rules.model import parse_location

    constants = {"statement_check:letter": sc.STATEMENT_CHECK_SYSTEM_PROMPT_LETTER,
                 "statement_check:cv": sc.STATEMENT_CHECK_SYSTEM_PROMPT_CV}
    for r in REGISTRY:
        if r.judge is None:
            continue
        for loc, text in r.judge.by_location.items():
            sites, _slot = parse_location(loc)
            holds = {site for site, prompt in constants.items() if text in prompt}
            assert set(sites) == holds, f"{r.id} at {loc!r}: stands in {sorted(holds)}"


# ── (e) the class is a fact the loop obeys ───────────────────────────────────

class _Scripted:
    """Reviewer calls answer from a script; corrector calls return numbered drafts."""

    def __init__(self, verdicts):
        self.verdicts = list(verdicts)
        self.corrector_calls = 0

    async def aparse_json(self, prompt, system=None, **_kw):
        if system == "rev":
            return self.verdicts.pop(0) if self.verdicts else {"approved": True, "feedback": "", "issues": []}
        self.corrector_calls += 1
        return {"summary": f"d{self.corrector_calls}"}


async def _rounds_for_a_finding_of(rule_id: str, severity: str) -> int:
    from applire.services.reviewer import review_and_refine

    finding = {"approved": False, "feedback": f"[{rule_id}] fix it",
               "issues": [{"severity": severity, "check": rule_id, "issue": f"[{rule_id}] raised"}]}
    provider = _Scripted([finding])
    await review_and_refine(
        source="src", draft={"summary": "d0"},
        generator_prompt_fn=lambda d, f, s: f"correct {d['summary']}", generator_system="gen",
        reviewer_prompt_fn=lambda s, d: d["summary"], reviewer_system="rev",
        provider=provider, max_retries=2,
    )
    return provider.corrector_calls


_BLOCKING = [r.id for r in REGISTRY if r.blocks == "blocking"]


@pytest.mark.asyncio
@pytest.mark.parametrize("rule_id", _BLOCKING)
async def test_e_a_blocking_entrys_finding_opens_a_round(rule_id):
    assert await _rounds_for_a_finding_of(rule_id, "blocking") == 1


def test_e_every_entry_has_a_class_the_loop_knows():
    assert {r.blocks for r in REGISTRY} <= {"blocking", "advice", "never"}
    # family P: the class rule raises no finding of its own
    assert [r.id for r in REGISTRY if r.blocks == "never"] == ["ledger.missing_term", "point.class"]
    assert [r.id for r in REGISTRY if r.blocks == "advice"] == ["letter.length"]  # family 1, SG-24


#: Q-F2 (main session, family 1): a test-only second ``advice`` entry must behave like
#: ``letter.length`` — the loop reads the class from the registry, never the one id.
_TEST_ADVICE = None


def _test_advice_rule():
    from applire.rules.model import Rule, Wording

    return Rule(
        id="test.advice", documents=frozenset({"letter"}), owner="TEST (family 1, Q-F2)", needs=(),
        author=None,
        reviewer=Wording({"block:test_advice": "A test-only point, never blocking."}),
        rewriter=None, judge=None, blocks="advice", key_terms=(), legacy=False,
    )


def _rule_set_with_test_advice():
    return compile_rules("letter", DocumentFacts.for_document("letter", language="en", pipeline="v2"),
                         registry=(*REGISTRY, _test_advice_rule()), registry_token="test:family1")


def test_e_the_advice_tags_are_every_advice_entry_of_the_compiled_set():
    assert default_rule_set("letter").advice_tags() == ("[letter.length]",)
    assert set(_rule_set_with_test_advice().advice_tags()) == {"[letter.length]", "[test.advice]"}


async def _rounds_with_advice(rule_id: str, severity: str, tags) -> tuple[int, list]:
    """Every verdict of a 3-round budget raises a point of ``rule_id``; returns the
    corrector calls and the settle report."""
    from applire.services.reviewer import review_and_refine

    point = {"severity": severity, "issue": f"[{rule_id}] the body has 142 words; the range is 200 to 300"}
    provider = _Scripted([{"approved": False, "feedback": "length", "issues": [point]}] * 3)
    settles: list = []
    await review_and_refine(
        source="src", draft={"summary": "d0"},
        generator_prompt_fn=lambda d, f, s: f"correct {d['summary']}", generator_system="gen",
        reviewer_prompt_fn=lambda s, d: d["summary"], reviewer_system="rev",
        provider=provider, max_retries=2, advice_tags=tags, on_settle=settles.append,
    )
    return provider.corrector_calls, settles


@pytest.mark.asyncio
@pytest.mark.parametrize("rule_id", ["letter.length", "test.advice"])
@pytest.mark.parametrize("severity", ["blocking", "major", "minor"])
async def test_e_an_advice_entrys_point_opens_no_round_and_is_reported_as_advice(rule_id, severity):
    rounds, settles = await _rounds_with_advice(rule_id, severity, _rule_set_with_test_advice().advice_tags())
    assert rounds == 0
    (settle,) = settles
    assert settle.blocking_issues == ()
    assert [t for t in settle.minor_issues if t.startswith(f"[{rule_id}]")]


@pytest.mark.asyncio
async def test_e_an_approval_listing_only_an_advice_point_stays_an_approval():
    """adv/holds N-1 reads an approval that lists a blocking issue as a rejection; an
    advice-tagged point is not such an issue, whatever severity the model wrote."""
    from applire.services.reviewer import review_and_refine

    point = {"severity": "blocking", "issue": "[letter.length] the body has 142 words"}
    provider = _Scripted([{"approved": True, "feedback": "", "issues": [point]}])
    settles: list = []
    await review_and_refine(
        source="src", draft={"summary": "d0"},
        generator_prompt_fn=lambda d, f, s: "x", generator_system="gen",
        reviewer_prompt_fn=lambda s, d: d["summary"], reviewer_system="rev",
        provider=provider, max_retries=2, advice_tags=default_rule_set("letter").advice_tags(),
        on_settle=settles.append,
    )
    (settle,) = settles
    assert (settle.path, settle.approved, provider.corrector_calls) == ("approved", True, 0)
    assert settle.minor_issues == (point["issue"],)


@pytest.mark.asyncio
async def test_e_without_the_tags_the_same_point_opens_a_round():
    """The control of the test above: the demotion is the tags', not the script's."""
    rounds, _ = await _rounds_with_advice("letter.length", "blocking", ())
    assert rounds == 2  # every verdict re-raises it, to the budget


@pytest.mark.asyncio
@pytest.mark.parametrize("with_test_entry", [False, True], ids=["registry", "registry+test.advice"])
async def test_e_a_length_point_on_every_round_of_a_real_generation_changes_no_round(
        monkeypatch, with_test_entry):
    """(e) on the real chain: both letter reviewers raise a length point (severity
    blocking) on EVERY verdict, and with the test entry its point as well. The round
    count of every loop equals the run without them, and the points reach the stored
    final-review report as non-blocking observations (ADR-099)."""
    import applire.rules.registry as registry_mod
    from applire.services import terminal_review_outcome as tro

    if with_test_entry:
        monkeypatch.setattr(registry_mod, "REGISTRY", (*REGISTRY, _test_advice_rule()))
    points = ["[letter.length] the body has 142 words; the range is 200 to 300"]
    if with_test_entry:
        points.append("[test.advice] a test-only point")

    async def run(add_points: bool):
        outcomes: list = []
        real_provider = chains._letter_provider
        real_with = tro.with_repeated_demands

        def provider_with_points(rec, language):
            provider = real_provider(rec, language)
            inner = provider.aparse_json.side_effect

            async def aparse(prompt, system=None, **kw):
                out = await inner(prompt, system=system, **kw)
                site = rec.calls[-1]["site"]
                if add_points and site in ("cover_letter:reviewer", "letter_terminal_review:reviewer"):
                    out = {**out, "issues": [*out.get("issues", []),
                                             *({"severity": "blocking", "issue": p} for p in points)]}
                return out

            provider.aparse_json.side_effect = aparse
            return provider

        def recording_with(outcome, record, delivered):
            got = real_with(outcome, record, delivered)
            outcomes.append(got)
            return got

        from applire.db.session import Base

        engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                with monkeypatch.context() as m:
                    m.setattr(chains, "_letter_provider", provider_with_points)
                    m.setattr(tro, "with_repeated_demands", recording_with)
                    calls, _ = await _run("letter", db)
        finally:
            await engine.dispose()
        counts: dict[str, int] = {}
        for c in calls:
            counts[c["site"] or "none"] = counts.get(c["site"] or "none", 0) + 1
        return counts, outcomes

    base, _ = await run(False)
    with_points, outcomes = await run(True)
    assert with_points == base
    outcome = next(o for o in outcomes if o is not None)
    assert not [t for t in outcome.blocking_issues if t.startswith("[")]
    for p in points:
        assert p in outcome.minor_issues
    check = tro.build_terminal_review_check(outcome, document="cover_letter")
    assert check.status != "fail"


@pytest.mark.xfail(strict=True, reason="the loop obeys a tagged `advice` finding since family 1 "
                   "(advice_tags); a `never` entry's finding still opens a round until its family "
                   "renders the class into its reviewer wording and the loop reads it")
@pytest.mark.asyncio
async def test_e_a_never_entrys_finding_opens_no_round():
    assert await _rounds_for_a_finding_of("ledger.missing_term", "blocking") == 0


# ── the step-0a inventory ────────────────────────────────────────────────────

INVENTORY = {
    "letter.length": {"letter"}, "anchor.run": {"letter"}, "titles.names": {"letter"},
    "availability.input": {"letter"}, "redundancy": {"letter"}, "employer.facts_source": {"letter"},
    "employer.ended_station": {"letter"}, "limits.stated": {"letter"}, "withheld.detail": {"letter"},
    "gap.ladder": {"letter"}, "pinned.verbatim": {"letter"}, "scope.positioning": {"letter", "cv"},
    "language.document": {"letter"},  # bundle L-E (L18, SG-24)
    "figure.equality": {"letter", "cv"}, "fix.keeps_claim": {"letter", "cv"},  # bundle L-D (Q-R2)
    "figure.cause": {"letter"}, "figure.whole_career": {"letter"},  # bundle L-D (family 3, SG-24)
    "ledger.missing_term": {"letter", "cv"}, "ledger.do_not_claim": {"letter", "cv"},
    "ledger.listed_only": {"letter", "cv"},  # bundle L-B (family 9): L8 entered; bundle C-B: V7 joins
    "cv.figure_subject": {"cv"}, "cv.agency": {"cv"}, "cv.limits": {"cv"},
    "cv.skills_list": {"cv"}, "cv.role_budget": {"cv"}, "cv.redundancy": {"cv"}, "cv.language": {"cv"},  # bundle C-B
    "point.class": {"letter", "cv"},  # family P (MD-SG28): the class call's audience
    "cv.pinned": {"cv"},  # MD-RR31 (delivery tier): the CV's pinned facts (pin_reach)
}


def test_the_registry_holds_the_step_0a_inventory():
    assert {r.id: set(r.documents) for r in REGISTRY} == INVENTORY


def test_every_left_out_row_names_its_reason_and_is_not_in_the_registry():
    from applire.rules.registry import RULES_LEFT_OUT

    ids = {r.id for r in REGISTRY}
    assert len(RULES_LEFT_OUT) == 2  # L-B: L8 entered; L-D: L3, L4; L-E: L18; C-B: V4, V5, V7, V8
    for row, reason in RULES_LEFT_OUT.items():
        assert reason.strip(), row
        assert row.split()[1] not in ids, row
    # bundle C-B: the last SG-24 rows (V4, V5, V7) entered with reviewer wordings; V8 is wired
    assert not [row for row, reason in RULES_LEFT_OUT.items() if "SG-24" in reason]
