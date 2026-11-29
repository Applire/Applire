# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#856 task 2: the placement check also reads WHAT the figure measures.

Case A: two profile statements hold the same figure value; a document credits
one statement's work with the other statement's result. The work's statement
holds the figure, so a check on the work alone passes it. Rule: a figure is
placed only when ONE of its homes (with that home's own story link) states the
same result, the same measured thing in the same direction, AND, when the
statement names a work, that work. The judge's second answer per item lists
the units that state the same result; code intersects it with the homes (a
fact). The judgement is stubbed here; synthetic persona only."""
from __future__ import annotations

import json
import re

import pytest

from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict
from applire.services.figure_placement import resolve_figure_placements
from applire.services.oracle.audit import _claimable_index

WID = "11111111-1111-1111-1111-111111111111"
TURNAROUND = "Reduced turnaround time from sample to result by 30 %."
APPROVAL = "Introduced an approval process for new interfaces; interface incidents fell by 30 %."


def _vault(achievements, responsibilities=(), stories=None):
    return {
        "personal_info": {"name": "Test Person"},
        "work_experience": [{"id": WID, "role": "Head of IT", "company": "Example Labs Ltd", "start_date": "2019-04",
                             "is_current": True, "achievements": list(achievements),
                             "responsibilities": list(responsibilities)}],
        "signature_stories": stories or [],
    }


TWO_HOMES = _vault([APPROVAL, TURNAROUND], ["Led a team of six employees."])


def _results(text):
    return [ClaimResult(
        claim=Claim(text=text, location="work_history[0].bullets[0]", kind="bullet", source_experience_id=WID),
        verdict=ClaimVerdict(verdict="grounded", checker="numbers", detail="All figures trace to vault evidence.",
                             detail_key="figuresTrace"),
    )]


class Judge:
    """Answers every item: the work = units containing *work*; the result =
    units containing *result* (``None`` leaves the second answer out)."""

    def __init__(self, work=None, result=None, raw_result=None, result_words="the result"):
        self.work, self.result, self.raw_result, self.result_words = work, result, raw_result, result_words
        self.calls, self.prompts, self.kw = 0, [], []

    async def aparse_json(self, prompt, **kw):
        self.calls += 1
        self.prompts.append(prompt)
        self.kw.append(kw)
        units = dict(re.findall(r"^(U\d+): (.*)$", prompt, re.MULTILINE))
        ids = re.findall(r'^\{"id": "(I\d+)"', prompt, re.MULTILINE)
        works = [{"words": "the work", "units": [u for u, t in units.items() if self.work in t]}] if self.work else []
        items = []
        for i in ids:
            a = {"id": i, "works": works}
            if self.raw_result is not None:
                a["result_units"] = self.raw_result
            elif self.result is not None:
                a["result_words"] = self.result_words
                a["result_units"] = [u for u, t in units.items() if self.result in t]
            items.append(a)
        return {"items": items}


async def _run(text, judge, vault=TWO_HOMES):
    out, unavailable = await resolve_figure_placements(_results(text), _claimable_index(vault), vault, judge)
    return out[0].verdict, unavailable


# ── case A ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_case_a_another_statements_result_on_this_work_is_held():
    v, unavailable = await _run("Introduced an approval process for new interfaces, which reduced turnaround by 30 %.",
                                Judge(work="approval process", result="turnaround"))
    assert unavailable == 0
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"
    assert v.detail_params["recorded"] == TURNAROUND, "the card names the statement that holds this result"


@pytest.mark.asyncio
async def test_case_a_the_works_own_result_is_placed():
    v, unavailable = await _run("Introduced an approval process for new interfaces, cutting interface incidents by 30 %.",
                                Judge(work="approval process", result="approval process"))
    assert unavailable == 0 and v.verdict == "grounded"


@pytest.mark.asyncio
async def test_case_a_a_bare_result_one_home_states_is_placed():
    v, _ = await _run("Cut sample-to-result turnaround by 30 %.", Judge(work=None, result="turnaround"))
    assert v.verdict == "grounded"


@pytest.mark.asyncio
async def test_case_a_a_bare_result_no_home_states_is_held():
    v, _ = await _run("Raised laboratory throughput by 30 %.", Judge(work=None, result="no unit says this"))
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult"


@pytest.mark.asyncio
@pytest.mark.parametrize("judge", [Judge(work="approval process"), Judge(work="approval process", raw_result=["U99"]),
                                   Judge(work="approval process", raw_result="U1")],
                         ids=["missing", "unknown-id", "not-a-list"])
async def test_case_a_an_unanswered_result_is_incomplete_never_clean(judge):
    v, unavailable = await _run("Introduced an approval process for new interfaces, which reduced turnaround by 30 %.",
                                judge)
    assert unavailable == 1 and v.verdict == "grounded"


@pytest.mark.asyncio
async def test_case_a_a_result_unit_that_is_no_home_does_not_place():
    """The result may be stated only by a home: a unit without the figure that
    names the same measured thing places nothing."""
    vault = _vault([TURNAROUND, APPROVAL], ["Ran the approval process for new interfaces and monitored turnaround weekly."])
    v, _ = await _run("Introduced an approval process for new interfaces, which reduced turnaround by 30 %.",
                      Judge(work="approval process", result="monitored turnaround"), vault=vault)
    assert v.verdict == "misattributed"


@pytest.mark.asyncio
async def test_case_a_a_story_links_its_own_home_only():
    """A story home's work counts for that home's result, never for another home."""
    story = {"title": "Turnaround", "challenge": "Results came late.",
             "mechanism": "Connected the production MES to the laboratory systems.",
             "outcome": "Turnaround time from sample to result fell by 30 %.", "experience_refs": [WID]}
    vault = _vault([APPROVAL], stories=[story])
    text = "Connected the production MES to the laboratory systems, which reduced turnaround by 30 %."
    placed, _ = await _run(text, Judge(work="Connected the production MES", result="Turnaround time"), vault=vault)
    assert placed.verdict == "grounded"
    held, _ = await _run(text, Judge(work="Connected the production MES", result="interface incidents"), vault=vault)
    assert held.verdict == "misattributed"


@pytest.mark.asyncio
async def test_the_second_question_rides_in_the_same_call():
    judge = Judge(work="approval process", result="approval process")
    await _run("Introduced an approval process for new interfaces, cutting interface incidents by 30 %.", judge)
    assert judge.calls == 1
    assert "result_units" in judge.kw[0]["system"]
    assert json.loads([ln for ln in judge.prompts[0].splitlines() if ln.startswith('{"id"')][0])["figure"] == "30 %"


# ── case B (RULING M-12): a bare result with another quantity or direction ───

ONE_HOME = _vault([TURNAROUND, "Introduced automated end-to-end tests for all system couplings."],
                  ["Led a team of six employees."])


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["Cut the error rate of the interfaces by 30 %.",
                                  "Lengthened turnaround time from sample to result by 30 %."],
                         ids=["other-quantity", "other-direction"])
async def test_case_b_a_bare_result_the_home_does_not_state_is_held_with_its_own_card(text):
    words = text.split(" by ")[0]
    v, unavailable = await _run(text, Judge(work=None, result="no unit says this", result_words=words), vault=ONE_HOME)
    assert unavailable == 0
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult"
    assert v.detail_params == {"figure": "30 %", "result": words, "recorded": TURNAROUND}


@pytest.mark.asyncio
async def test_case_b_the_same_result_reworded_is_placed():
    v, _ = await _run("Shortened the time from sample to result by 30 %.",
                      Judge(work=None, result="turnaround"), vault=ONE_HOME)
    assert v.verdict == "grounded"


@pytest.mark.asyncio
async def test_case_b_result_words_that_are_not_the_statements_own_fall_back_to_the_statement():
    text = "Cut the error rate of the interfaces by 30 %."
    v, _ = await _run(text, Judge(work=None, result="nothing", result_words="Fehlerquote"), vault=ONE_HOME)
    assert v.detail_params["result"] == text


@pytest.mark.asyncio
async def test_case_b_a_single_home_without_the_result_answer_is_incomplete():
    v, unavailable = await _run("Cut the error rate of the interfaces by 30 %.", Judge(work=None), vault=ONE_HOME)
    assert unavailable == 1 and v.verdict == "grounded"


@pytest.mark.asyncio
async def test_the_mock_provider_never_holds_and_never_leaves_the_seam_incomplete():
    from applire.providers.llm.mock import MockLLMProvider

    for vault, text in ((ONE_HOME, "Cut the error rate of the interfaces by 30 %."),
                        (TWO_HOMES, "Introduced an approval process for new interfaces, which reduced turnaround by 30 %.")):
        out, unavailable = await resolve_figure_placements(_results(text), _claimable_index(vault), vault,
                                                           MockLLMProvider())
        assert unavailable == 0 and out[0].verdict.verdict == "grounded"


# ── RULING M-12b: case B only for a figure that states a change ──────────────
# The delivery run's wrong holds: "… rose from 61% to 73% within 18 months." (the
# period 18), "Industry 4.0", "14 injection moulding machines". The figure's kind
# decides (the extractor's kinds; a percent, or a from-to pair), never the judge.

from applire.services.figure_placement import change_figures  # noqa: E402

PERIOD = "Raised OEE in injection moulding from 61 % to 73 % within 18 months."
MACHINES = "Introduced machine data acquisition at 14 injection moulding machines."
B_VAULT = _vault(["OEE im Spritzguss innerhalb von 18 Monaten von 61 % auf 73 % gesteigert.",
                  "MES-System mit Betriebsdatenerfassung an 14 Spritzgussmaschinen eingeführt.",
                  "Unfallrate (LTIF) im eigenen Bereich von 8,2 auf 3,1 gesenkt."])


@pytest.mark.parametrize("text,changes", [
    (PERIOD, {"61 %", "73 %"}),
    ("Cut p95 latency from 1.8s to 240ms.", {"1.8s", "240ms"}),
    ("Deploy time went from 45 to 8 minutes.", {"45", "8 minutes"}),
    ("Unfallrate von 8,2 auf 3,1 gesenkt.", {"8,2", "3,1"}),
    ("Reduced turnaround from 10 to 7 days.", {"10", "7"}),
    ("Led the migration: 12 services over 9 months.", set()),
    (MACHINES, set()),
    ("Co-developed the Industry 4.0 roadmap.", set()),
    ("Managed a budget of €6 million.", set()),
], ids=["percent-pair+period", "duration-pair", "number-then-unit", "number-pair-de", "small-bare-pair", "two-counts", "count",
        "name", "size"])
def test_a_change_is_a_percent_or_a_from_to_pair_by_the_extractors_kinds(text, changes):
    assert {r.rstrip(".") for r in change_figures(text)} == changes


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["Rolled out the MES pilot line within 18 months.", MACHINES], ids=["period", "count"])
async def test_case_b_never_holds_a_figure_that_states_no_change(text):
    """The judge names no unit for the result; for a period or a count that is
    no "other result": the work rule decides (no work named → placed)."""
    v, unavailable = await _run(text, Judge(work=None, result="no unit says this"), vault=B_VAULT)
    assert unavailable == 0 and v.verdict == "grounded", (v.verdict, v.detail_key)


@pytest.mark.asyncio
async def test_case_b_still_holds_a_from_to_pair_for_another_result():
    v, _ = await _run("Cut the scrap rate from 8.2 to 3.1.", Judge(work=None, result="no unit says this"), vault=B_VAULT)
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult"


@pytest.mark.asyncio
async def test_case_a_keeps_its_per_unit_rule_for_a_figure_that_states_no_change():
    """Two statements hold the count 14: case A still asks which one this is,
    for every figure (M-12b scopes case B only)."""
    vault = _vault(["Led a shift of 14 employees.", "MES-System an 14 Spritzgussmaschinen eingeführt."])
    held, unavailable = await _run(MACHINES, Judge(work=None, result="no unit says this"), vault=vault)
    assert unavailable == 0 and held.verdict == "misattributed" and held.detail_key == "figureOnOtherResult"
    placed, _ = await _run(MACHINES, Judge(work=None, result="Spritzgussmaschinen"), vault=vault)
    assert placed.verdict == "grounded"


@pytest.mark.asyncio
async def test_case_b_asks_no_result_for_a_figure_that_states_no_change():
    """A single home and no result answer: a count is never incomplete for a
    missing second answer (the result question is asked only for a change)."""
    v, unavailable = await _run(MACHINES, Judge(work=None), vault=B_VAULT)
    assert unavailable == 0 and v.verdict == "grounded"
    v, unavailable = await _run("Cut the scrap rate from 8.2 to 3.1.", Judge(work=None), vault=B_VAULT)
    assert unavailable == 1, "a change without the second answer stays incomplete"


# ── MD-GB14: the same statement stored twice is ONE home ─────────────────────
# Shape of the delivery run's c7d0ff51 / 72ca2acd: a project achievement and its
# signature-story mirror hold the same text (synthetic wording here). Identity is
# a fact: equal after the Oracle's figure normalisation and the line comparison's
# own casefold; a pair that differs in a word or a figure stays two homes.

MIRROR = "Rüstzeiten an der Stanzlinie innerhalb von 14 Monaten von 52 auf 31 Minuten gesenkt."


def _mirror_vault(outcome=MIRROR, achievement=MIRROR):
    v = _vault(["Led a team of six employees."])
    v["projects"] = [{"name": "Rüstzeit-Projekt", "achievements": [achievement]}]
    v["signature_stories"] = [{"title": "Rüstzeit", "challenge": "Das Rüsten dauerte zu lange.",
                               "mechanism": "SMED-Workshops an der Stanzlinie geleitet.", "outcome": outcome,
                               "experience_refs": [WID]}]
    return v


PERIOD_LINE = "Introduced SMED workshops at the stamping line within 14 months."


@pytest.mark.asyncio
async def test_a_statement_and_its_story_mirror_are_one_home_for_a_period():
    """Two units with the same text: one home, so the period 14 is case B and
    asks no result question (the judge naming no unit holds nothing)."""
    v, unavailable = await _run(PERIOD_LINE, Judge(work=None, result="no unit says this"), vault=_mirror_vault())
    assert unavailable == 0 and v.verdict == "grounded", (v.verdict, v.detail_key)


@pytest.mark.asyncio
async def test_a_mirrored_home_counts_when_the_judge_names_either_copy():
    """A change figure on the mirrored statement: the judge naming only the
    story copy as the result places it, and a work named in the story's own
    parts is that home's work."""
    text = "Led SMED workshops at the stamping line, cutting changeover time from 52 to 31 minutes."
    v, _ = await _run(text, Judge(work="SMED-Workshops an der Stanzlinie", result="Rüstzeiten an der Stanzlinie"),
                      vault=_mirror_vault())
    assert v.verdict == "grounded", (v.verdict, v.detail_key)
    held, _ = await _run(text, Judge(work=None, result="no unit says this"), vault=_mirror_vault())
    assert held.verdict == "misattributed" and held.detail_key == "figureOnOtherResult"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", [MIRROR.replace("gesenkt", "verkürzt"), MIRROR.replace("31 Minuten", "33 Minuten")],
                         ids=["differs-in-a-word", "differs-in-a-figure"])
async def test_a_near_identical_pair_stays_two_homes(outcome):
    v, _ = await _run(PERIOD_LINE, Judge(work=None, result="no unit says this"), vault=_mirror_vault(outcome=outcome))
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult", "case A: two homes"


@pytest.mark.asyncio
async def test_letter_case_does_not_split_one_statement_into_two_homes():
    v, _ = await _run(PERIOD_LINE, Judge(work=None, result="no unit says this"),
                      vault=_mirror_vault(outcome=MIRROR.replace("Rüstzeiten", "RÜSTZEITEN")))
    assert v.verdict == "grounded"


class _OneCopy(Judge):
    """Names only the *pick*-th unit holding the mirrored text as the result."""

    def __init__(self, pick):
        super().__init__(work=None)
        self.pick = pick

    async def aparse_json(self, prompt, **kw):
        units = [u for u, t in re.findall(r"^(U\d+): (.*)$", prompt, re.MULTILINE) if t == MIRROR]
        ids = re.findall(r'^\{"id": "(I\d+)"', prompt, re.MULTILINE)
        assert len(units) == 2, "the judge is shown both copies, as today"
        return {"items": [{"id": i, "works": [], "result_words": "Rüstzeiten", "result_units": [units[self.pick]]}
                          for i in ids]}


@pytest.mark.asyncio
@pytest.mark.parametrize("pick", [0, 1], ids=["first-copy", "second-copy"])
async def test_naming_either_copy_of_one_statement_states_the_result(pick):
    text = "Cut changeover time at the stamping line from 52 to 31 minutes."
    v, unavailable = await _run(text, _OneCopy(pick), vault=_mirror_vault())
    assert unavailable == 0 and v.verdict == "grounded", (v.verdict, v.detail_key)


# ── MD-GB15: a number that is part of a name gets no placement item ──────────
# One implementation: the letter guard's identifier reading (which calls the
# Oracle's standard-identifier exclusion and adds designations and versions).

from applire.services.figure_placement import collect_items  # noqa: E402
from applire.services.oracle.matchers.vault import build_vault_index  # noqa: E402

LABEL_VAULT = _vault(["Erarbeitete die Industrie-4.0-Roadmap mit der Geschäftsführung.",
                      "Industrie-4.0-Roadmap in 18 Monaten umgesetzt, Ausschuss um 12 % gesenkt."])
LABEL_VAULT["skills"] = [{"name": "Industrie 4.0"}, {"name": "SAP PP"}]


def _figures_judged(text, vault=LABEL_VAULT):
    return [it.figure_raw for it in collect_items(_results(text), _claimable_index(vault), vault)]


@pytest.mark.parametrize("text", [
    "Meine Einführung der Fertigungsdaten und die Industrie-4.0-Roadmap bilden dafür eine tragfähige Grundlage.",
    "Schwerpunkte: Industrie 4.0 und SAP PP.",
    "Co-developed the Industry 4.0 roadmap with management.",
], ids=["a3-sentence", "label-as-skill", "english-label"])
def test_a_version_label_gets_no_placement_item(text):
    assert _figures_judged(text) == []


def test_a_real_figure_next_to_a_label_keeps_its_items():
    got = _figures_judged("Industrie-4.0-Roadmap in 18 Monaten umgesetzt und den Ausschuss um 12 % gesenkt.")
    assert "12 %" in got and "4.0" not in got and "4" not in got, got
    assert any(f.startswith("18") for f in got), got


@pytest.mark.asyncio
async def test_the_label_line_is_never_held_whatever_the_judge_answers():
    text = "Meine Einführung der Fertigungsdaten und die Industrie-4.0-Roadmap bilden dafür eine tragfähige Grundlage."
    judge = Judge(work="Erarbeitete", result="SAP PP")
    v, unavailable = await _run(text, judge, vault=LABEL_VAULT)
    assert judge.calls == 0 and unavailable == 0 and v.verdict == "grounded"


def test_a_label_in_a_profile_entry_is_no_home_for_a_real_figure():
    vault = _vault(["Audit-Score der Lieferanten von 3.2 auf 4.0 verbessert."])
    vault["skills"] = [{"name": "Industrie 4.0"}]
    items = collect_items(_results("Raised the supplier audit score from 3.2 to 4.0."), _claimable_index(vault), vault)
    homes = {it.figure_raw: [u.text for u in it.home] for it in items}
    assert homes.get("4.0") == ["Audit-Score der Lieferanten von 3.2 auf 4.0 verbessert."], homes


def test_a_figure_written_both_as_a_label_and_as_a_measure_keeps_its_item():
    got = _figures_judged("Die Industrie-4.0-Roadmap umgesetzt; Kundenbewertung von 3.1 auf 4.0 gesteigert.",
                          vault=_vault(["Kundenbewertung von 3.1 auf 4.0 gesteigert."]))
    assert "4.0" in got, got


def test_a_label_in_the_line_gets_no_item_even_when_a_profile_entry_measures_that_number():
    got = _figures_judged("Schwerpunkt auf der Industrie-4.0-Roadmap.",
                          vault=_vault(["Kundenbewertung von 3.1 auf 4.0 gesteigert."]))
    assert got == [], got


# ── MD-GB16: a companion figure is placed with its clause's change ───────────
# Shape of the delivery re-probe's cf536bfd (synthetic wording): an achievement of
# two clauses and its story outcome repeating the second one; the letter line
# restates that clause. The judge places the from-to pair on both homes and names
# no home for the period. Fact: ONE profile statement holds every figure of the
# line's clause, and the clause's change is placed on that statement, so the
# period (or a count) of the same clause is placed there too.

OEE_ACH = ("Echtzeittransparenz der OEE am Shopfloor-Board geschaffen; "
           "OEE im Spritzguss innerhalb von 18 Monaten von 61 % auf 73 % gesteigert.")
OEE_OUTCOME = "OEE im Spritzguss innerhalb von 18 Monaten von 61 % auf 73 % gesteigert."
SCRAP = "Ausschussquote an der Montagelinie von 4,1 % auf 2,3 % gesenkt."


def _oee_vault(extra=()):
    v = _vault([OEE_ACH, SCRAP, *extra])
    v["signature_stories"] = [{"title": "OEE", "challenge": "Die OEE war niedrig.",
                               "mechanism": "Shopfloor-Board mit Echtzeitdaten eingeführt.", "outcome": OEE_OUTCOME,
                               "experience_refs": [WID]}]
    return v


class _PerFigure(Judge):
    """Answers each item by its figure: *results* maps a figure's leading digits to
    the text the result units contain (``None`` = no unit)."""

    def __init__(self, results, works=None):
        super().__init__()
        self.results, self.works = results, works or {}

    async def aparse_json(self, prompt, **kw):
        self.calls += 1
        units = dict(re.findall(r"^(U\d+): (.*)$", prompt, re.MULTILINE))
        items = []
        for raw in re.findall(r'^(\{"id": "I\d+".*\})$', prompt, re.MULTILINE):
            it = json.loads(raw)
            want = next((t for k, t in self.results.items() if it["figure"].startswith(k)), None)
            work = next((t for k, t in self.works.items() if it["figure"].startswith(k)), None)
            works = [{"words": "the work", "units": [u for u, t in units.items() if work in t]}] if work else []
            if want == "MALFORMED":
                works = [{"words": "the work", "units": ["U999"]}]
            items.append({"id": it["id"], "works": works, "result_words": "the result",
                          "result_units": [u for u, t in units.items() if want and want in t]})
        return {"items": items}


OEE_LINE = "OEE in injection moulding rose from 61% to 73% within 18 months."


@pytest.mark.asyncio
async def test_a_period_in_the_clause_of_a_placed_change_is_placed_with_it():
    """cf536bfd: the pair placed on the statement that also holds the period; the
    judge names no home for the period. One statement holds 61, 73 and 18."""
    v, unavailable = await _run(OEE_LINE, _PerFigure({"61": "von 61 % auf 73 %", "73": "von 61 % auf 73 %", "18": None}),
                                vault=_oee_vault())
    assert unavailable == 0 and v.verdict == "grounded", (v.verdict, v.detail_key, v.detail)


@pytest.mark.asyncio
async def test_a_period_moved_next_to_another_change_is_still_held():
    """The profile gives "18 months" for the OEE rise; the line puts it on the
    scrap-rate cut. No statement holds 4.1, 2.3 and 18 together: the period keeps
    its own result question (two homes, case A) and is held."""
    line = "Cut the scrap rate at the assembly line from 4.1% to 2.3% within 18 months."
    v, _ = await _run(line, _PerFigure({"4": "Ausschussquote", "2": "Ausschussquote", "18": None}), vault=_oee_vault())
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult" and "18" in v.detail


@pytest.mark.asyncio
async def test_a_period_in_another_clause_than_the_change_is_still_held():
    """The pair and the period in two clauses: the period is no companion of the
    change; a moved period stays held."""
    line = "Raised OEE in injection moulding from 61% to 73%; delivered the shopfloor board within 18 months."
    v, _ = await _run(line, _PerFigure({"61": "von 61 % auf 73 %", "73": "von 61 % auf 73 %", "18": None}),
                      vault=_oee_vault())
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult" and "18" in v.detail


@pytest.mark.asyncio
async def test_a_period_is_placed_only_where_the_change_is_placed():
    """Another statement states the same change without the period, and the judge
    places the pair there only: the statement holding all three figures is not
    where the change was placed, so the period is not rescued."""
    other = "Kennzahlen-Review eingeführt; OEE von 61 % auf 73 % gesteigert."
    v, _ = await _run(OEE_LINE, _PerFigure({"61": "Kennzahlen-Review", "73": "Kennzahlen-Review", "18": None}),
                      vault=_oee_vault([other]))
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult" and "18" in v.detail


@pytest.mark.asyncio
async def test_a_companion_is_not_placed_when_its_change_is_held():
    """The pair itself is given for another result: the line stays held (the
    companion rule never clears a line whose change is held)."""
    v, _ = await _run(OEE_LINE, _PerFigure({"61": "nothing says this", "73": "nothing says this", "18": None}),
                      vault=_oee_vault())
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult"


@pytest.mark.asyncio
async def test_a_figure_of_the_clause_from_another_statement_leaves_the_period_its_own_question():
    """The clause also carries a count no OEE statement holds (it comes from
    another statement): no ONE statement holds every figure of the clause, so
    the period keeps its own result question and is held."""
    line = "Raised OEE on 14 injection moulding machines from 61% to 73% within 18 months."
    v, _ = await _run(line, _PerFigure({"61": "von 61 % auf 73 %", "73": "von 61 % auf 73 %", "18": None, "14": "14 Spritzguss"}),
                      vault=_oee_vault(["Wartungsplan für 14 Spritzgussmaschinen eingeführt."]))
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult" and "18" in v.detail


@pytest.mark.asyncio
async def test_one_end_of_a_change_is_never_placed_by_the_other_end():
    """Only a figure that states no change is a companion: the judge naming no
    home for 61 % is not cured by 73 % being placed."""
    v, _ = await _run(OEE_LINE, _PerFigure({"61": None, "73": "von 61 % auf 73 %", "18": "von 61 % auf 73 %"}),
                      vault=_oee_vault())
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult" and "61" in v.detail


@pytest.mark.asyncio
async def test_a_change_credited_to_another_work_holds_the_line_with_its_own_card():
    """The period comes first in the line and the change is credited to work
    the OEE statement does not state: the line is held for that work, and the
    period (placed with its change) does not put its own card in front."""
    line = "Within 18 months, OEE in injection moulding rose from 61% to 73% through the scrap-rate programme."
    v, _ = await _run(line, _PerFigure({"61": "von 61 % auf 73 %", "73": "von 61 % auf 73 %", "18": None},
                                       works={"61": "Ausschussquote", "73": "Ausschussquote"}),
                      vault=_oee_vault())
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork", (v.detail_key, v.detail)


@pytest.mark.asyncio
async def test_a_change_without_a_usable_answer_places_no_companion():
    """The judge's answer for the change is unusable (a unit id it was never
    shown): the period is not placed on the change's behalf."""
    v, _ = await _run(OEE_LINE, _PerFigure({"61": "MALFORMED", "73": "MALFORMED", "18": None}), vault=_oee_vault())
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherResult" and "18" in v.detail


# ── MD-GB17: scope facts of one role listed together ─────────────────────────
# Shape of the re-probe's 19296052 summary line (synthetic wording): two scope
# facts of the role joined by "and"; the judge credits the budget to the other
# scope fact. Fact (the schema's own record): the role's scope facts are its
# `role_fact_projections` (the structured field and the entry line its quote
# names). A scope figure of the role beside another scope fact of the same role
# is that role's scope; a scope figure credited to a piece of work, or a result
# credited to a scope fact, is still held.

AREAS = "Verantwortung für zwei Fertigungsbereiche mit 38 Mitarbeitenden im Dreischichtbetrieb."
BUDGET = "Budgetverantwortung ca. 6 Mio. € (Personal, Instandhaltung, Material-Gemeinkosten)."
MES = "MES-Rollout an der Pilotlinie geleitet."


def _scope_vault(projections=True):
    v = _vault([BUDGET, OEE_OUTCOME], [AREAS, MES])
    w = v["work_experience"][0]
    w["budget_managed"] = "ca. 6 Mio. €"
    if projections:
        w["role_fact_projections"] = {
            "team_size": {"unit": None, "quote": AREAS, "value": "38", "provenance": "derived"},
            "budget_managed": {"unit": "€", "quote": BUDGET, "value": "ca. 6 Mio. €", "provenance": "derived"},
        }
    return v


_SCOPE_RESULTS = {"€6": "6 Mio", "38": "38 Mitarbeitenden"}


@pytest.mark.asyncio
@pytest.mark.parametrize("line,works", [
    ("Responsible for two production areas and an approximately €6 million budget.", {"€6": "zwei Fertigungsbereiche"}),
    ("Led 38 people in three shifts and a budget of about €6 million.",
     {"€6": "zwei Fertigungsbereiche", "38": "zwei Fertigungsbereiche"}),
    ("Managed an approximately €6 million budget and 38 employees.", {"38": "Budgetverantwortung"}),
], ids=["budget-beside-areas", "budget-beside-headcount", "headcount-beside-budget"])
async def test_a_scope_figure_beside_another_scope_fact_of_the_role_is_placed(line, works):
    v, unavailable = await _run(line, _PerFigure(_SCOPE_RESULTS, works=works), vault=_scope_vault())
    assert unavailable == 0 and v.verdict == "grounded", (v.verdict, v.detail_key, v.detail)


@pytest.mark.asyncio
async def test_a_scope_figure_credited_to_a_piece_of_work_is_still_held():
    """The whole department's head count written as the size of one project."""
    v, _ = await _run("Led a team of 38 on the MES rollout at the pilot line.", Judge(work="MES-Rollout", result="38 Mitarbeitenden"),
                      vault=_scope_vault())
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"


@pytest.mark.asyncio
async def test_a_result_credited_to_a_scope_fact_is_still_held():
    """A result figure (its home is no scope fact) credited to the role's areas."""
    v, _ = await _run("Responsible for two production areas, raising OEE from 61% to 73% within 18 months.",
                      Judge(work="zwei Fertigungsbereiche", result="von 61 % auf 73 %"), vault=_scope_vault())
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"


@pytest.mark.asyncio
async def test_without_the_roles_scope_record_the_budget_beside_the_areas_is_held():
    """No projection records which lines are the role's scope: no fact, today's rule."""
    v, _ = await _run("Responsible for two production areas and an approximately €6 million budget.",
                      Judge(work="zwei Fertigungsbereiche", result="6 Mio"), vault=_scope_vault(projections=False))
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"


@pytest.mark.asyncio
async def test_a_figure_the_judge_places_on_a_statement_that_is_no_scope_fact_gets_no_scope_credit():
    """The count 38 is held by the role's head-count line AND by a maintenance
    line; the judge says the line's 38 is the maintenance one and credits it to
    the production areas: the scope rule only applies when the stated home is a
    scope fact."""
    vault = _scope_vault()
    vault["work_experience"][0]["achievements"].append("Wartungsplan für 38 Spritzgussmaschinen eingeführt.")
    v, _ = await _run("Responsible for two production areas with 38 injection moulding machines under a maintenance plan.",
                      Judge(work="zwei Fertigungsbereiche", result="Wartungsplan"), vault=vault)
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"


@pytest.mark.asyncio
async def test_a_count_whose_home_is_no_scope_fact_credited_to_the_areas_is_still_held():
    """14 machines belong to the MES line (no scope fact): crediting them to the
    production areas is a moved count, whatever the role's scope record says."""
    vault = _scope_vault()
    vault["work_experience"][0]["achievements"].append("MES an 14 Spritzgussmaschinen eingeführt.")
    v, _ = await _run("Responsible for two production areas with 14 injection moulding machines.",
                      Judge(work="zwei Fertigungsbereiche", result="14 Spritzguss"), vault=vault)
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"


@pytest.mark.asyncio
async def test_the_structured_scope_field_alone_makes_the_budget_a_scope_fact():
    """The budget is recorded only as the role's structured field (its projection
    names no line): the field is the scope fact."""
    vault = _scope_vault()
    w = vault["work_experience"][0]
    w["achievements"] = [OEE_OUTCOME]
    w["role_fact_projections"]["budget_managed"]["quote"] = None
    v, unavailable = await _run("Responsible for two production areas and an approximately €6 million budget.",
                                Judge(work="zwei Fertigungsbereiche", result="6 Mio"), vault=vault)
    assert unavailable == 0 and v.verdict == "grounded", (v.verdict, v.detail_key)


@pytest.mark.asyncio
async def test_another_roles_identical_line_is_not_this_roles_scope():
    """An earlier role holds the same words as this role's scope quote (and a 6 Mio.
    € figure of its own, so its lines are shown to the judge); the judge credits
    this role's budget to that earlier role's line: a figure moved across roles."""
    vault = _scope_vault()
    vault["work_experience"].append({"id": "22222222-2222-2222-2222-222222222222", "role": "Schichtleiter",
                                     "company": "Example Plastics GmbH", "start_date": "2012-01", "end_date": "2017-03",
                                     "achievements": ["Ersatzteillager mit 6 Mio. € Bestand aufgebaut."],
                                     "responsibilities": [AREAS.upper()]})
    v, _ = await _run("Responsible for two production areas and an approximately €6 million budget.",
                      Judge(work="VERANTWORTUNG", result="Budgetverantwortung"), vault=vault)
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"


# MD-GB19 (main session, 2026-11-29): a judged "work" that is the figure's own
# result sentence (it carries the figure, names no unit, and its words are that
# whole sentence) is no work. It reads as the answer the judge prompt asks for
# in that position: a sentence with nothing written before it presents the
# figure by itself (no work: placed); a bare result written after work in the
# same bullet or paragraph is credited to the work it follows (held, as today).
TESTS_LINE = "Built automated end-to-end tests for all system connections, running before every release."
TURNAROUND_DE = "Durchlaufzeit von der Probe bis zum Befund um 30 % verkürzt."
RESULT_SENTENCE = "Reduced turnaround time from sample to result by 30%."
LAB = _vault([TURNAROUND_DE], ["Automatisierte End-to-End-Tests für alle Systemkopplungen aufgebaut; sie laufen vor jedem Release."])


class SelfJudge:
    """Names *words* as the figure's work with no unit (the stored answer shape)
    and the units holding *result* as the same result."""

    def __init__(self, words, result="Durchlaufzeit"):
        self.words, self.result = words, result

    async def aparse_json(self, prompt, **kw):
        units = dict(re.findall(r"^(U\d+): (.*)$", prompt, re.MULTILINE))
        ids = re.findall(r'^\{"id": "(I\d+)"', prompt, re.MULTILINE)
        return {"items": [{"id": i, "works": [{"words": self.words, "units": []}], "result_words": "turnaround time",
                           "result_units": [u for u, t in units.items() if self.result in t]} for i in ids]}


@pytest.mark.asyncio
@pytest.mark.parametrize("words", [RESULT_SENTENCE, "reduced turnaround time from sample to result by 30%"])
async def test_a_result_sentence_named_as_its_own_work_is_no_work(words):
    v, unavailable = await _run(RESULT_SENTENCE, SelfJudge(words), LAB)
    assert v.verdict == "grounded" and unavailable == 0


@pytest.mark.asyncio
async def test_the_delivered_second_sentence_result_is_still_credited_to_the_work_it_follows():
    """The delivered bullet: the result is its own sentence AFTER the testing work
    in the same bullet; a reader takes it as that work's outcome (judge rule)."""
    v, _ = await _run(f"{TESTS_LINE} {RESULT_SENTENCE}", SelfJudge(RESULT_SENTENCE), LAB)
    assert v.verdict == "misattributed" and v.detail_key == "figureOnOtherWork"


@pytest.mark.asyncio
async def test_a_result_joined_by_a_semicolon_stays_held():
    """The 11-28 shape: the result clause after ';' is not the figure's whole sentence."""
    line = TESTS_LINE[:-1] + "; reduced turnaround time from sample to result by 30%."
    v, _ = await _run(line, SelfJudge("reduced turnaround time from sample to result by 30%"), LAB)
    assert v.verdict == "misattributed"


@pytest.mark.asyncio
async def test_part_of_the_result_sentence_is_still_a_work():
    v, _ = await _run(RESULT_SENTENCE, SelfJudge("turnaround time from sample to result"), LAB)
    assert v.verdict == "misattributed"


@pytest.mark.asyncio
async def test_a_work_with_a_unit_is_read_as_before_even_with_the_sentences_words():
    class UnitJudge(SelfJudge):
        async def aparse_json(self, prompt, **kw):
            out = await super().aparse_json(prompt, **kw)
            units = dict(re.findall(r"^(U\d+): (.*)$", prompt, re.MULTILINE))
            tests = [u for u, t in units.items() if "End-to-End" in t]
            for a in out["items"]:
                a["works"][0]["units"] = tests
            return out
    v, _ = await _run(RESULT_SENTENCE, UnitJudge(RESULT_SENTENCE), LAB)
    assert v.verdict == "misattributed"


def _letter(paragraph_sentences, sentence):
    letter = {"body": {"paragraphs": [" ".join(paragraph_sentences)]}}
    res = [ClaimResult(
        claim=Claim(text=sentence, location="body.paragraphs[0]", kind="sentence", source_experience_id=None),
        verdict=ClaimVerdict(verdict="grounded", checker="numbers", detail="x", detail_key="figuresTrace"))]
    return res, letter


@pytest.mark.asyncio
@pytest.mark.parametrize("first, held", [(True, False), (False, True)])
async def test_a_letter_result_sentence_is_no_work_only_when_nothing_comes_before_it(first, held):
    work = "I built automated end-to-end tests for all system connections."
    sents = [RESULT_SENTENCE, work] if first else [work, RESULT_SENTENCE]
    res, letter = _letter(sents, RESULT_SENTENCE)
    out, _ = await resolve_figure_placements(res, _claimable_index(LAB), LAB, SelfJudge(RESULT_SENTENCE), letter_data=letter)
    assert (out[0].verdict.verdict == "misattributed") is held
