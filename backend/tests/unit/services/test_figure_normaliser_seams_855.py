# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""#855 — one seam test per CALL SITE of the figure normaliser.

``extract_figures`` / ``canonical_number`` / ``normalise_figure_text`` are the
ONE normaliser (ADR-066); ``test_oracle_figure_notation_855`` pins the helper.
This file pins that every consumer of it actually goes through it: each test
drives the REAL service function at one call site and asserts on the artefact
that function produces, with an input whose outcome depends on the normaliser
(a document figure written in one notation, the evidence in another).
All data is synthetic.
"""
import pytest

from applire.schemas.oracle import Claim
from applire.services.oracle import verify_claim
from applire.services.oracle.matchers import build_vault_index
from applire.services.oracle.matchers.figures import extract_figures
from applire.services.oracle.matchers.grounding import match_figures
from applire.services.oracle.matchers.vault import extend_vault_index

NBSP = " "


def _profile(*responsibilities, **extra):
    return {
        "personal_info": {"name": "Daniel Kovač"},
        "work_experience": [{
            "id": "w1", "company": "Cargonaut Logistics GmbH", "role": "Backend Engineer",
            "start_date": "2019-01", "end_date": None,
            "responsibilities": list(responsibilities),
        }],
        **extra,
    }


# ── 1. oracle/matchers/vault.py ───────────────────────────────────────────

def test_seam_vault_build_vault_index_keys_vault_units_canonically():
    idx = build_vault_index(_profile(
        "Cut p95 latency from 1,8 s to 240 ms.",
        f"Served 40{NBSP}000 daily users.",
    ))
    assert ("duration", "1800") in idx.figure_map
    assert ("number", "40000") in idx.figure_map


def test_seam_vault_extend_vault_index_keys_added_evidence_canonically():
    base = build_vault_index(_profile("Maintained the quote service."))
    ext = extend_vault_index(base, [("session.answer", f"Latenz von 1,8 s, 40{NBSP}000 Nutzer")])
    assert ("duration", "1800") in ext.figure_map
    assert ("number", "40000") in ext.figure_map
    assert ("duration", "1800") not in base.figure_map


# ── 2. oracle/matchers/grounding.py ───────────────────────────────────────

def test_seam_grounding_match_figures_german_seconds_vs_english_vault():
    idx = build_vault_index(_profile("Cut p95 latency from 1.8s to 240ms."))
    res = match_figures(extract_figures("senkte die Latenz von 1,8 s auf 240 ms"), idx)
    assert res.unmatched == []
    assert len(res.matched) == 2


# ── 3. oracle/audit.py _verify_claim_unchecked step 1 (via verify_claim) ──

@pytest.mark.asyncio
async def test_seam_audit_verify_claim_numbers_check_accepts_other_notation():
    profile = _profile("Cut p95 latency of the quote calculation from 1.8s to 240ms.")
    backed = await verify_claim(
        Claim(text="senkte die p95-Latenz von 1,8 s auf 240 ms", location="body[0]"), profile)
    assert backed.detail_key != "figuresNoEvidence"
    assert backed.verdict != "unbacked"
    control = await verify_claim(
        Claim(text="senkte die p95-Latenz von 2,5 s auf 240 ms", location="body[1]"), profile)
    assert control.verdict == "unbacked"
    assert control.checker == "numbers"


# ── 4. oracle/audit.py _denial_statement_backing ──────────────────────────

@pytest.mark.asyncio
async def test_seam_audit_denial_statement_backing_other_notation():
    profile = _profile(
        "Führung von 38 Mitarbeitenden im Dreischichtbetrieb.",
        metadata={"denied_concepts": [{
            "concept": "dauerhafte Spanne von 40000",
            "statement": (
                "Direkt geführt habe ich 38 Mitarbeitende. Ehrlich gesagt: eine "
                f"dauerhafte Führungsspanne von 40{NBSP}000 Mitarbeitenden wäre für "
                "mich der nächste Schritt."
            ),
            "source": "interview", "date": "2026-08-02", "denial_level": "direct",
        }]},
    )
    verdict = await verify_claim(
        Claim(
            text="Eine dauerhafte Führungsspanne von 40000 Mitarbeitenden wäre für mich der nächste Schritt.",
            location="body.paragraphs[2][1]",
        ),
        profile,
    )
    assert verdict.verdict == "grounded"
    assert verdict.checker == "numbers"
    assert "metadata.denied_concepts[0].statement" in {e.ref for e in verdict.evidence}


# ── 5. oracle/audit.py _scope_step_backing ────────────────────────────────

def test_seam_audit_scope_step_backing_no_break_space_figure():
    from applire.services.oracle.audit import ScopeStep, _scope_step_backing

    statement = (
        "Direkt geführt habe ich 38 Mitarbeitende. Ehrlich gesagt: die dauerhafte "
        "Spanne von 1200 Mitarbeitenden wäre für mich der nächste Schritt."
    )
    idx = build_vault_index({
        "personal_info": {"name": "Daniel Kovač"},
        "metadata": {"denied_concepts": [{
            "concept": "dauerhafte Führung von 1200 Mitarbeitenden",
            "statement": statement,
            "source": "interview", "date": "2026-08-02", "denial_level": "direct",
        }]},
    })
    step = ScopeStep(
        figures=frozenset({"1200"}), statement=statement,
        limit_id="dauerhafte Führung von 1200 Mitarbeitenden", kind="team_size",
    )
    claim = f"Eine dauerhafte Spanne von 1{NBSP}200 Mitarbeitenden wäre für mich der nächste Schritt."
    backing = _scope_step_backing(claim, extract_figures(claim), idx, [step])
    assert backing is not None
    assert [u.path for u in backing] == ["metadata.denied_concepts[0].statement"]
    # control: the figure the bar does not name stays unbacked
    other = claim.replace(f"1{NBSP}200", f"2{NBSP}200")
    assert _scope_step_backing(other, extract_figures(other), idx, [step]) is None


# ── 6. oracle/audit.py build_letter_form_index / _form_facts_hold ─────────

@pytest.mark.asyncio
async def test_seam_audit_form_facts_hold_letter_form_answer_other_notation():
    from applire.services.oracle.audit import build_letter_form_index

    form = build_letter_form_index({
        "motivation": (
            "Ich habe die Antwortzeit der Preisberechnung von 1.8s auf 240ms gesenkt "
            "und möchte dieselbe Leistung für Ihre Kunden erreichen."
        ),
    })
    profile = _profile("Pflege des Angebotsdienstes.")
    tail = " gesenkt und möchte dieselbe Leistung für Ihre Kunden erreichen."
    own = await verify_claim(
        Claim(text="Ich habe die Antwortzeit der Preisberechnung von 1,8 s auf 240 ms" + tail,
              location="body.paragraphs[0][0]"),
        profile, form_index=form,
    )
    assert own.verdict == "not_applicable"
    assert own.checker == "letter_form_input"
    # control: a figure the form never stated is not covered by the form
    other = await verify_claim(
        Claim(text="Ich habe die Antwortzeit der Preisberechnung von 2,5 s auf 240 ms" + tail,
              location="body.paragraphs[0][1]"),
        profile, form_index=form,
    )
    assert other.verdict == "unbacked"


# ── 7. services/cv.py _figure_amounts / _figures_preserved ────────────────

def test_seam_cv_figure_amounts_and_figures_preserved():
    from applire.services.cv import _figure_amounts, _figures_preserved

    assert _figure_amounts("von 1,8 s auf 240 ms") == ["1800", "240"]
    assert _figure_amounts(f"Budget 40{NBSP}000 €") == ["40000"]
    # the translated budget line keeps its figures in the other notation
    assert _figures_preserved("cut latency from 1.8s to 240ms", "Latenz von 1,8 s auf 240 ms gesenkt")
    assert _figures_preserved("Budget 40.000 €", f"Budget 40{NBSP}000 €")
    assert not _figures_preserved("cut latency from 1.8s to 240ms", "Latenz von 2,5 s auf 240 ms gesenkt")


# ── 8. services/cv_v2.py _scale_values / _scope_evidence_findings ─────────

def test_seam_cv_v2_scale_values_team_and_budget():
    from applire.services.cv_v2 import _scale_values

    assert _scale_values(f"rund 1{NBSP}200 Mitarbeitende", "team_size") == {1200.0}
    assert _scale_values(f"ein Budget von 40{NBSP}000 €", "budget") == {40000.0}


def test_seam_cv_v2_scope_evidence_findings_cv_bullet_in_other_notation():
    from types import SimpleNamespace

    from applire.services.cv_v2 import V2CheckContext, _scope_evidence_findings

    quote = f"rund 1{NBSP}200 Mitarbeitende am Standort geführt"
    profile = {"work_experience": [{
        "id": "w1", "company": "Weberit GmbH", "role": "Betriebsleiter",
        "responsibilities": [quote],
    }]}
    ledger = [{
        "status": "partial",
        "bar": {"kind": "team_size", "attested": {"quote": quote, "entry": "Weberit GmbH"}},
    }]
    ctx = V2CheckContext(profile_json=profile, keyword_ledger=ledger, job_dict={}, language="de")

    def composed(bullet):
        return SimpleNamespace(work_history=[SimpleNamespace(
            id="w1", company="Weberit GmbH", bullets=[bullet], projects=[],
        )])

    stated = _scope_evidence_findings(composed("Führte rund 1.200 Mitarbeitende am Standort."), ctx, "d1")
    assert stated == []
    missing = _scope_evidence_findings(composed("Führte rund 1.300 Mitarbeitende am Standort."), ctx, "d2")
    assert [f.check for f in missing] == ["cv.scope_evidence_missing"]


# ── 9. services/load_bearing.py ───────────────────────────────────────────

def test_seam_load_bearing_figures_present_and_retained_in_other_notation():
    from applire.services.load_bearing import (
        bullet_carries_figure,
        figures_present,
        is_load_bearing,
        load_bearing_universe_from_ledger,
        retained_load_bearing_figures,
    )

    entry = {"claimable": True, "status": "direct", "evidence": "Budgetverantwortung 40.000 €"}
    assert is_load_bearing(entry)
    universe = load_bearing_universe_from_ledger([entry])
    assert universe == frozenset({"currency:40000"})
    assert figures_present(f"Budget von 40{NBSP}000 €") == frozenset({"currency:40000"})
    assert retained_load_bearing_figures(f"Budget von 40{NBSP}000 €", universe) == universe
    assert retained_load_bearing_figures("Budget von 41.000 €", universe) == frozenset()
    assert bullet_carries_figure(f"Bearbeitete 1{NBSP}000 Fälle pro Tag")


# ── 10. services/story_reach.py ───────────────────────────────────────────

def test_seam_story_reach_story_figures_and_figures_missing_from():
    from applire.services.story_reach import figures_missing_from, story_figures

    profile = {
        "work_experience": [{"id": "w1", "company": "Weberit GmbH", "role": "Leiter"}],
        "signature_stories": [{
            "id": "s1", "title": "Ausschuss", "experience_refs": ["w1"],
            "outcome": f"Ausschuss um 12,50 % gesenkt, Einsparung 40{NBSP}000 €.",
        }],
    }
    figures = story_figures(profile)
    assert {(f.kind, f.value) for f in figures} == {("percent", "12.5"), ("currency", "40000")}
    carried = {"bullets": ["Ausschussquote um 12,5 % gesenkt", "Einsparung von 40.000 € pro Jahr"]}
    assert figures_missing_from(figures, carried) == []
    dropped = {"bullets": ["Ausschussquote um 12,5 % gesenkt", "Einsparung von 41.000 € pro Jahr"]}
    assert [f.kind for f in figures_missing_from(figures, dropped)] == ["currency"]


# ── 11. services/review_rewrite.py figure_present ─────────────────────────

def test_seam_review_rewrite_figure_present_other_notation():
    from applire.services.review_rewrite import figure_present

    assert figure_present(f"40{NBSP}000 €", "Einsparung von 40.000 € pro Jahr")
    assert figure_present("12,50 %", "Quote um 12,5 % gesenkt")
    assert not figure_present(f"40{NBSP}000 €", "Einsparung von 41.000 € pro Jahr")


# ── 12. services/profile/reconcile/restatement.py blocking_check ──────────

def test_seam_restatement_blocking_check_figure_in_other_notation():
    from applire.services.profile.reconcile.restatement import blocking_check

    assert blocking_check("Served 40,000 users", f"Served 40{NBSP}000 users") is None
    # control: same words, the percent figure became a count of tons
    assert blocking_check("Cut waste by 30 %", "Cut waste by 30 tons") == "figure"


# ── 13. services/profile/replace_loop.py check_proposal ───────────────────

def test_seam_replace_loop_check_proposal_figures_other_notation():
    from applire.services.profile.replace_loop import check_proposal

    def kinds(held, new, proposal):
        return {f.kind for f in check_proposal(held, new, proposal)}

    # figure_unbacked: the held bullet states it in one notation, the proposal in another
    k = kinds(f"Betreuung von 40{NBSP}000 Nutzern", "Betrieb der Plattform",
              "Betrieb der Plattform und Betreuung von 40.000 Nutzern")
    assert "figure_unbacked" not in k
    assert "figure_unbacked" in kinds(f"Betreuung von 40{NBSP}000 Nutzern", "Betrieb der Plattform",
                                      "Betrieb der Plattform und Betreuung von 41.000 Nutzern")
    # figure_conflict: one figure, two notations, is NOT two different values
    k = kinds("Plattformbetrieb für 40.000 Nutzer", f"Betreuung von 40{NBSP}000 Nutzern im Schichtbetrieb",
              "Plattformbetrieb und Betreuung von 40,000 Nutzern im Schichtbetrieb")
    assert "figure_conflict" not in k
    assert "figure_conflict" in kinds("Plattformbetrieb für 40.000 Nutzer", "Betreuung von 41.000 Nutzern im Schichtbetrieb",
                                      "Plattformbetrieb und Betreuung von 40.000 Nutzern im Schichtbetrieb")


# ── 14. services/profile/role_facts.py ────────────────────────────────────

def test_seam_role_facts_project_budget_corroborated_in_other_notation():
    from applire.schemas.profile import WorkEntry
    from applire.services.profile.role_facts import _project_budget, _prose

    def entry(budget):
        return WorkEntry(
            id="w1", company="Weberit GmbH", role="Leiter", start_date="2019-01",
            budget_managed=budget,
            responsibilities=["Verantwortung für ein Jahresbudget von 40.000 €."],
        )

    e = entry(f"40{NBSP}000 €")
    assert _project_budget(e, _prose(e)).provenance == "derived"
    e = entry(f"41{NBSP}000 €")
    assert _project_budget(e, _prose(e)).provenance == "uncorroborated"


# ── 15. services/interview/scope_question.py ──────────────────────────────

def test_seam_scope_question_figure_facts_and_value_number():
    from applire.services.interview.scope_question import _figure_facts, _value_number

    assert _figure_facts("team_size", 1200, f"ca. 1{NBSP}200 Mitarbeitende")["verified"] is True
    assert _figure_facts("team_size", 1300, f"ca. 1{NBSP}200 Mitarbeitende")["verified"] is False
    assert _value_number(f"40{NBSP}000 €") == 40000.0


# ── 16. services/scope_requirements.py ────────────────────────────────────

def test_seam_scope_requirements_names_bar_figure_other_notation():
    from applire.services.scope_requirements import names_bar_figure, names_bar_figure_with_unit

    team = {"kind": "team_size", "value": 1200}
    text = f"Spanne von 1{NBSP}200 Mitarbeitenden"
    assert names_bar_figure(text, team)
    assert names_bar_figure_with_unit(text, team)
    assert not names_bar_figure(f"Spanne von 1{NBSP}300 Mitarbeitenden", team)
    budget = {"kind": "budget", "value": 40000}
    assert names_bar_figure_with_unit(f"Budget von 40{NBSP}000 €", budget)


# ── 17. services/interview_quant.py ───────────────────────────────────────

def test_seam_interview_quant_detect_unquantified_concepts_reads_other_notation():
    from applire.services.interview_quant import detect_unquantified_concepts

    def profile(bullet):
        return {"work_experience": [{"responsibilities": [bullet]}]}

    cluster = {"gaps": ["Routing"]}
    # "1 000" (no-break space) is one figure only to a reader that joins the groups.
    assert detect_unquantified_concepts(cluster, profile(f"Routing für 1{NBSP}000 Touren")) == []
    assert detect_unquantified_concepts(cluster, profile("Routing für alle Touren")) == ["Routing"]


# ── 18. services/choice_grounding.py ──────────────────────────────────────

def test_seam_choice_grounding_without_figures_and_bridge_anchor():
    from applire.services.choice_grounding import _bridge_anchor, _without_figures

    assert _without_figures("1,8 s").strip() == ""
    profile = {"work_experience": [{
        "id": "w1", "company": "Cargonaut GmbH", "role": "Entwickler",
        "responsibilities": ["Latenz von 1,8 s auf 240 ms gesenkt."],
    }]}
    # an anchor that is only a figure names no role, project or activity
    assert _bridge_anchor({"anchor": "1,8 s"}, profile) is None
    assert _bridge_anchor({"anchor": "Latenz von 1,8 s"}, profile) == "Latenz von 1,8 s"


# ── 19. services/review_compliance.py _check_anchor_shape ─────────────────

def test_seam_review_compliance_check_anchor_shape_figure_other_notation():
    from applire.services.review_compliance import ComplianceOutcome, _check_anchor_shape

    issue = "The figure 1,8 s is not anchored to Cargonaut GmbH."
    bare = _check_anchor_shape(issue, "Latenz von 1.8s gesenkt.")
    assert bare.outcome == ComplianceOutcome.NOT_IMPLEMENTED
    anchored = _check_anchor_shape(issue, "Bei Cargonaut GmbH Latenz von 1.8s gesenkt.")
    assert anchored.outcome == ComplianceOutcome.IMPLEMENTED
