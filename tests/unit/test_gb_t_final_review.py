# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers, founder ruling GB-16: the final review's points are about text the
delivered document contains.

Fixtures are the delivered points of the gate-blockers delivery re-probe, with synthetic
names (the personas are synthetic already).
"""
from __future__ import annotations

from applire.services.keyword_ledger import render_ledger_reviewer_block

HELM_QUOTE = (
    "Own the AWS deployment and GitLab CI/CD pipelines for four services; containerised the "
    "remaining services and introduced Helm charts and ArgoCD GitOps for the desired state."
)


def _iac_row() -> dict:
    return {
        "concept": "Infrastructure as code",
        "status": "direct",
        "claimable": True,
        "surface_forms": ["Infrastructure as code", "Infrastructure-as-code", "IaC"],
        "backing": {"quote": HELM_QUOTE, "unit_path": "work_experience[0].responsibilities[1]",
                    "instrument": "quote"},
        "evidence": HELM_QUOTE,
    }


# --- 1. the view: a posting term is never presented as something the draft claims ------

def test_the_claimable_list_header_is_unchanged():
    # GB-16 step 1, measured: a header sentence "the draft claims a term only where its own
    # text says it" cost the right SRE point on Luna (0/3 vs 3/6) — the task sentence alone
    # carries the rule.
    block = render_ledger_reviewer_block([_iac_row()])
    head = block.split("CLAIMABLE KEYWORDS", 1)[1].split("\n", 1)[0]
    assert head.startswith(" (the candidate truthfully supports these). Reference list for")


def test_the_quote_check_asks_only_about_terms_the_drafts_text_states():
    block = render_ledger_reviewer_block([_iac_row()])
    task = block.split("QUOTE CHECK (task)", 1)[1].split("\n\n", 1)[0]
    assert "For each quoted concept the draft claims" not in task
    assert "For each quoted term the draft's own text states" in task
    assert "A term the draft's text does not contain is no claim of the draft: raise nothing about it." in task


# --- 2. the anchor: the words of the delivered document a point is about --------------

import asyncio  # noqa: E402

import pytest  # noqa: E402

from applire.prompts import review_cover_letter as letter_prompts  # noqa: E402
from applire.prompts import review_cv_tailoring as cv_prompts  # noqa: E402
from applire.prompts.review_anchor import ANCHOR_SYSTEM_PROMPT, render_anchor_prompt  # noqa: E402
from applire.services import point_rules  # noqa: E402
from applire.services.ats_audit import _norm  # noqa: E402
from applire.services.review_anchor import (  # noqa: E402
    MISSING_PRESENT,
    NO_ANCHOR,
    NOT_FOUND,
    RELEASING,
    doc_lines,
    anchor_failure,
    anchor_in_text,
    ledger_forms,
    read_anchors,
    render_anchor_reask,
)
from applire.services.review_issues import ReviewSettle  # noqa: E402
from applire.services.reviewer import review_and_refine  # noqa: E402
from applire.services.terminal_review_outcome import _check_notes, settle_to_outcome  # noqa: E402

#: the delivered bullet of re-probe CV cee43b61 (synthetic persona)
CEE_BULLET = (
    "Led the migration of 12 services from ECS to Kubernetes on EKS over 9 months; "
    "introduced Helm charts and ArgoCD GitOps for the desired state."
)
#: re-probe CV 1a58ff83, the right point's words and the wrongly "missing" term
SRE_BULLET = (
    "Definition von SLOs, Fehlerbudgets und einem Verfügbarkeitsziel von 99,9 % im SRE-Kontext."
)
KAFKA_BULLET = "Konzeption und Betrieb ereignisgesteuerter Verarbeitungsketten auf Apache Kafka."


def test_the_reviewers_prompts_carry_no_anchor_field():
    # measured (step 2): the field inside the reviewer's schema moved its verdicts
    for door in (cv_prompts.V2_TERMINAL_REVIEW_SYSTEM_PROMPT, letter_prompts.V2_TERMINAL_REVIEW_SYSTEM_PROMPT,
                 cv_prompts.TERMINAL_REVIEW_SYSTEM_PROMPT, letter_prompts.TERMINAL_REVIEW_SYSTEM_PROMPT):
        assert '"anchor"' not in door


def test_the_anchor_prompt_numbers_the_issues_after_the_document():
    p = render_anchor_prompt(f"  {CEE_BULLET} ", ["first issue ", "second issue"])
    assert p == f"DELIVERED DOCUMENT:\n{CEE_BULLET}\n\nISSUES:\n1. first issue\n2. second issue"
    assert "never search" in ANCHOR_SYSTEM_PROMPT and '"missing": true only when the issue says the DOCUMENT lacks' in ANCHOR_SYSTEM_PROMPT
    assert 'An issue\n  that says the PROFILE lacks something' in ANCHOR_SYSTEM_PROMPT


def test_the_anchor_answer_is_read_one_entry_per_issue_or_not_at_all():
    ok = {"anchors": [{"n": 2, "anchor": " B ", "missing": "true"}, {"n": 1, "anchor": "A", "missing": False}]}
    assert read_anchors(ok, 2) == [("A", False), ("B", True)]
    assert read_anchors({"anchors": [{"anchor": "A"}, {"anchor": "B", "missing": "yes"}]}, 2) == [("A", False), ("B", False)]
    assert read_anchors({"anchors": [{"n": 1, "anchor": "A"}]}, 2) is None       # one short
    # a bool is no index: True is read by position (here 2), so issue 1 has no answer
    assert read_anchors({"anchors": [{"n": 2, "anchor": "B"}, {"n": True, "anchor": "A"}]}, 2) is None
    assert read_anchors({"issues": []}, 1) is None and read_anchors(None, 1) is None


@pytest.mark.parametrize("anchor,ok", [
    ("im SRE-Kontext", True),
    ("Verfügbarkeitsziel von 99,9 % im SRE Kontext", True),       # dash folded
    ("Definition von SLOs … im SRE-Kontext", True),              # an elided middle
    ("Definition von SLOs, Fehlerbudgets und einem", True),       # punctuation tolerated
    ("Definition von SLOs Fehlerbudgets und einem", True),        # … also when the anchor drops it
    ("„im SRE-Kontext“", True),                                   # quote marks stripped
    ("im Site-Reliability-Kontext", False),
    ("Definition von SLOs … als SRE-Lead", False),                # every part must be there
])
def test_an_anchor_is_found_only_when_its_words_are_in_the_document(anchor, ok):
    assert anchor_in_text(anchor, _norm(SRE_BULLET)) is ok


def test_the_re_probe_anchors_verify_as_measured():
    cee, de = _norm(CEE_BULLET), _norm(SRE_BULLET + "\n" + KAFKA_BULLET)
    # cee43b61: the point named words the CV does not contain
    assert anchor_failure("infrastructure-as-code", False, cee) == NOT_FOUND
    assert anchor_failure("introduced Helm charts and ArgoCD GitOps", False, cee) is None
    # 1a58ff83: the right point verifies, and so does the term a "missing" point names
    assert anchor_failure("im SRE-Kontext", False, de) is None
    assert anchor_failure("", False, de) == NO_ANCHOR


def test_a_missing_term_verifies_only_when_no_form_of_its_ledger_row_is_in_the_document():
    ledger = [{"concept": "Multi-shift operation", "surface_forms": ["Multi-shift operation", "three-shift operation"]}]
    forms_of = ledger_forms(ledger)
    doc = _norm("Lead two production areas with 38 employees in three-shift operations.")
    assert anchor_failure("Multi-shift operation", True, doc, forms_of) == MISSING_PRESENT
    assert anchor_failure("Multi-shift operation", True, doc) is None  # no ledger: the term alone
    assert anchor_failure("Budget planning", True, doc, forms_of) is None


def test_the_reask_names_each_failing_issue_with_what_code_found():
    block = render_anchor_reask([
        ("The entry describes infrastructure-as-code.", "infrastructure-as-code", NOT_FOUND),
        ("Multi-shift operation is missing.", "Multi-shift operation", MISSING_PRESENT),
        ("A point with no anchor.", "", NO_ANCHOR),
    ])
    assert block.startswith("CODE CHECK OF YOUR ISSUES")
    assert 'the words it is about, "infrastructure-as-code", are NOT in the document' in block
    assert 'the term it says is missing, "Multi-shift operation", IS in the document' in block
    assert "it names no words of the document" in block
    assert "Answer with the same JSON object for the same document" in block


# the loop: a scripted provider (no Docker, no LLM). Issues are (text, anchor, missing):
# the reviewer's verdict carries the text; the anchor call answers the anchor + missing.

def _verdict(*issues):
    return {"approved": False, "feedback": "fix",
            "issues": [{"severity": "blocking", "issue": t} for t, _, _ in issues]}


class _Scripted:
    def __init__(self, verdicts, *, reask_exc=None, anchor_exc=None, anchor_garbled=False):
        self.verdicts = list(verdicts)
        self.anchor_of = {t: (a, m) for v in self.verdicts if not isinstance(v, dict) for t, a, m in v}
        self.reviewed: list[str] = []
        self.anchor_calls: list[str] = []
        self.corrections = 0
        self.reask_exc, self.anchor_exc, self.anchor_garbled = reask_exc, anchor_exc, anchor_garbled

    async def aparse_json(self, prompt, system=None, **_kw):
        if system == ANCHOR_SYSTEM_PROMPT:
            self.anchor_calls.append(prompt)
            if self.anchor_exc:
                raise self.anchor_exc
            if self.anchor_garbled:
                return {"anchors": []}
            issues = [ln.split(". ", 1)[1] for ln in prompt.split("ISSUES:\n", 1)[1].splitlines()]
            return {"anchors": [{"n": n, "anchor": self.anchor_of[t][0], "missing": self.anchor_of[t][1]}
                                for n, t in enumerate(issues, start=1)]}
        if system == "rev":
            self.reviewed.append(prompt)
            if self.reask_exc and "CODE CHECK OF YOUR ISSUES" in prompt:
                raise self.reask_exc
            v = self.verdicts.pop(0)
            return v if isinstance(v, dict) else _verdict(*v)
        self.corrections += 1
        return {"summary": f"{CEE_BULLET} Revision {self.corrections}."}


def _loop(provider, *, max_retries=0, final_review=True, ledger=None, anchored=True):
    seen: list[ReviewSettle] = []
    asyncio.run(review_and_refine(
        source="src", draft={"summary": CEE_BULLET},
        generator_prompt_fn=lambda d, f, s: "correct", generator_system="gen",
        reviewer_prompt_fn=lambda s, d: d["summary"], reviewer_system="rev",
        provider=provider, max_retries=max_retries, on_settle=seen.append,
        final_review=final_review, anchor_ledger=ledger,
        anchor_text=(lambda d: d["summary"]) if anchored else None,
    ))
    return seen[-1]


IAC = ("The entry describes infrastructure-as-code through Helm charts.", "infrastructure-as-code", False)
HELM = ("The entry claims Helm charts the profile does not record.", "introduced Helm charts", False)
APPROVED = {"approved": True, "feedback": "", "issues": []}


def _reasks(p) -> int:
    return sum("CODE CHECK OF YOUR ISSUES" in r for r in p.reviewed)


def test_a_point_whose_anchor_verifies_holds_at_the_cost_of_one_anchor_call():
    p = _Scripted([[HELM]])
    settle = _loop(p)
    assert _reasks(p) == 0 and len(p.anchor_calls) == 1
    assert p.anchor_calls[0].startswith(f"DELIVERED DOCUMENT:\n{CEE_BULLET}")
    assert settle.anchor_facts == ((HELM[0], HELM[1], True),)


def test_a_failing_anchor_goes_back_once_and_the_answer_is_the_verdict():
    p = _Scripted([[IAC, HELM], [HELM]])
    settle = _loop(p)
    assert _reasks(p) == 1 and len(p.anchor_calls) == 2
    assert '"infrastructure-as-code", are NOT in the document' in p.reviewed[-1]
    assert p.reviewed[-1].startswith(CEE_BULLET)
    assert settle.blocking_issues == (HELM[0],)
    assert settle.anchor_facts == ((HELM[0], HELM[1], True),)


def test_a_point_failing_again_is_reported_not_found_never_dropped():
    p = _Scripted([[IAC], [IAC]])
    settle = _loop(p)
    assert _reasks(p) == 1
    assert settle.blocking_issues == (IAC[0],)
    assert settle.anchor_facts == ((IAC[0], IAC[1], False),)


def test_a_reask_that_approves_settles_approved():
    p = _Scripted([[IAC], APPROVED])
    settle = _loop(p)
    assert settle.path == "approved" and settle.blocking_issues == () and len(p.anchor_calls) == 1


def test_a_failed_reask_keeps_the_verdict_and_its_points_hold():
    p = _Scripted([[IAC]], reask_exc=RuntimeError("down"))
    settle = _loop(p)
    assert settle.blocking_issues == (IAC[0],) and settle.anchor_facts == ()


@pytest.mark.parametrize("kw", [{"anchor_exc": RuntimeError("down")}, {"anchor_garbled": True}])
def test_an_anchor_call_without_an_answer_checks_nothing_and_the_points_hold(kw):
    p = _Scripted([[IAC]], **kw)
    settle = _loop(p)
    assert _reasks(p) == 0 and settle.blocking_issues == (IAC[0],) and settle.anchor_facts == ()


def test_only_the_verdict_that_ends_a_final_review_is_checked():
    # a drafting round's verdict goes to the corrector unchecked; the final one is checked
    p = _Scripted([[IAC], [IAC], [IAC]])
    settle = _loop(p, max_retries=1)
    assert _reasks(p) == 1 and p.corrections == 1
    assert settle.anchor_facts == ((IAC[0], IAC[1], False),)
    # a loop without the final review is never checked
    p2 = _Scripted([[IAC]])
    settle2 = _loop(p2, max_retries=1, final_review=False)
    assert _reasks(p2) == 0 and not p2.anchor_calls and settle2.anchor_facts == ()
    # nor a door that gives no anchor text (v1)
    p3 = _Scripted([[IAC]])
    settle3 = _loop(p3, anchored=False)
    assert _reasks(p3) == 0 and not p3.anchor_calls and settle3.anchor_facts == ()
    # nor an approved final verdict: no call at all
    p4 = _Scripted([APPROVED])
    _loop(p4)
    assert not p4.anchor_calls


def test_a_missing_term_that_is_there_keeps_holding_without_a_reask():
    # fail closed (G-3): Luna read "French C2 … is not in your profile" as missing — a
    # present "missing" term cannot tell a wrong ask from a right truth point
    ledger = [{"concept": "GitOps", "surface_forms": ["GitOps", "ArgoCD GitOps"]}]
    gone = ("The CV does not show GitOps.", "GitOps", True)
    p = _Scripted([[gone]])
    settle = _loop(p, ledger=ledger)
    assert _reasks(p) == 0 and len(p.anchor_calls) == 1
    assert settle.blocking_issues == (gone[0],) and settle.anchor_facts == ((gone[0], "GitOps", True),)


def test_a_point_without_an_anchor_keeps_holding_without_a_reask():
    bare = ("The entry overstates the role.", "", False)
    p = _Scripted([[bare]])
    settle = _loop(p)
    assert _reasks(p) == 0 and settle.anchor_facts == ((bare[0], "", True),)


def test_only_a_not_found_anchor_releases():
    assert RELEASING == frozenset({NOT_FOUND})


def test_an_anchor_whose_words_stand_in_one_line_is_found_in_any_order():
    text = "Schwarzwald Präzision GmbH\nAls CFO alleinige Gesamtverantwortung für den Monatsabschluss."
    lines = doc_lines(text)
    assert anchor_in_text("alleinige Gesamtverantwortung als CFO", _norm(text), lines)
    assert not anchor_in_text("alleinige Gesamtverantwortung als CFO", _norm(text))       # without lines
    # words spread over two lines are not one anchor
    assert not anchor_in_text("Präzision Monatsabschluss GmbH", _norm(text), lines)
    # short words too: no content word to share, every word in one line
    erp = "Schnittstellen zwischen SAP und MES betreut."
    assert anchor_in_text("MES und SAP", _norm(erp), doc_lines(erp))


#: gate-blockers G-2 measurement (ii), two delivered CV bullets (synthetic personas) whose right
#: truth points the anchor call named with a noun or another form of the bullet's verb
KPI_BULLET = (
    "Shopfloor-Management und KVP-Routinen eingeführt und die Ausschussquote von 4,1 % auf 0,9 % gesenkt."
)
ONCALL_BULLET = (
    "Led the production on-call rotation as engineering manager of a 10-person team and wrote the "
    "team's incident runbook."
)
KAFKA_TOPICS = (
    "Entwarf und betrieb eine Apache-Kafka-Ereignispipeline mit etwa 1,2 Mio. Ereignissen pro Tag "
    "über sechs Themen."
)


def _found(anchor: str, text: str) -> bool:
    return anchor_failure(anchor, False, _norm(text), lines=doc_lines(text)) is None


@pytest.mark.parametrize("anchor,text", [
    ("Senkung der Ausschussquote von 4,1 % auf 0,9 %", KPI_BULLET),
    ("leading the production on-call rotation as engineering manager of a 10-person team", ONCALL_BULLET),
])
def test_the_delivered_anchors_of_a_right_point_are_found_by_their_figures(anchor, text):
    doc = f"Weberit Kunststofftechnik GmbH\n{text}\nSprachen: Deutsch, Englisch"
    assert _found(anchor, doc)
    # the words alone are not the line's: the old lookup released both
    assert anchor_failure(anchor, False, _norm(doc)) == NOT_FOUND


def test_every_figure_of_the_anchor_must_stand_in_one_line():
    assert not _found("Senkung von 4,1 % auf 0,5 %", KPI_BULLET)                  # one figure is not there
    split = "Ausschussquote 2023: 4,1 %\nAusschussquote 2024: 0,9 %"
    assert not _found("Senkung von 4,1 % auf 0,9 %", split)                       # two lines


def test_an_anchor_without_figures_is_found_by_its_folded_words():
    assert _found("mentoring two engineers", "Mentored two mid-level engineers on code review.")
    assert _found("leading the production on-call rotation", ONCALL_BULLET)      # three of four words
    assert not _found("sechs Topics", KAFKA_TOPICS)                                # one of two words
    assert not _found("infrastructure-as-code", CEE_BULLET)                        # the re-probe's wrong point
    assert not _found("Präzision Monatsabschluss GmbH",
                      "Schwarzwald Präzision GmbH\nAls CFO alleinige Gesamtverantwortung für den Monatsabschluss.")


@pytest.mark.parametrize("anchor,text", [
    ("Audits und Zertifizierungen der Standorte", "Audits der Standorte und Zertifizierung nach ISO"),  # plural pair
    ("Kafka mit ereignisgesteuerte Verarbeitungsketten", KAFKA_BULLET),                              # declension
    ("Betrieb über Apache Kafka durch ereignisgesteuerte Verarbeitungsketten", KAFKA_BULLET),         # function words
    ("also wrote this incident runbook", ONCALL_BULLET),                                              # narrative words
])
def test_folded_content_words_of_one_line_find_the_anchor(anchor, text):
    assert _found(anchor, text)


def test_short_words_never_count_toward_the_share():
    assert _found("Helm charts and ArgoCD by the SRE team", CEE_BULLET)  # three of four content words


def test_a_line_that_holds_the_words_finds_the_anchor_whatever_its_figures():
    # fail closed: a point whose anchor misquotes a figure of a line it names keeps holding
    assert _found("migration of 15 services to Kubernetes", CEE_BULLET)


def test_a_point_not_found_is_shown_on_the_card_and_holds_nothing():
    settle = ReviewSettle(
        path="review_only", approved=False, blocking_issues=(IAC[0], HELM[0]), minor_issues=(),
        rounds=1, settled={}, anchor_facts=((IAC[0], IAC[1], False), (HELM[0], HELM[1], True)),
    )
    notes = _check_notes(settle_to_outcome(settle, chain_id="c"))
    iac = next(n for n in notes if n["text"] == IAC[0])
    helm = next(n for n in notes if n["text"] == HELM[0])
    assert iac["anchor_found"] is False and iac["anchor"] == "infrastructure-as-code"
    assert point_rules.is_advice(iac) and not point_rules.is_point(iac)
    assert "anchor_found" not in helm and point_rules.is_point(helm)


# --- 3. the class rule: a finding that restates an advisory code fact keeps its class --

from applire.services.terminal_review_outcome import TerminalNote  # noqa: E402

#: re-probe CV efc9890c's shape (synthetic employer)
MES_FINDING = ("The summary names MES, API strategy, and integration governance, but "
               "work_history[0] at Nordlicht Diagnostik GmbH does not provide bullet evidence for those claims.")
SKILL_FACT = TerminalNote(
    kind="code", key="cv.skill_without_bullet", subjects=("MES", "API strategy", "Integration governance"),
    text="the summary names “MES”, and no bullet shows it — the profile records it under w1 (Nordlicht Diagnostik GmbH)",
)


def _card(findings, notes=(SKILL_FACT,), anchors=()):
    settle = ReviewSettle(path="review_only", approved=False, blocking_issues=tuple(findings),
                          minor_issues=(), rounds=1, settled={}, anchor_facts=tuple(anchors))
    import dataclasses
    outcome = dataclasses.replace(settle_to_outcome(settle, chain_id="cv_terminal_review"), notes=tuple(notes))
    return {n["text"]: n for n in _check_notes(outcome) if n["kind"] == "finding"}


def test_a_finding_restating_an_advisory_skill_fact_keeps_the_facts_class():
    card = _card([MES_FINDING], anchors=[(MES_FINDING, "MES", True)])
    assert card[MES_FINDING]["tag"] == "coverage" and point_rules.is_advice(card[MES_FINDING])
    # no anchor named: the subjects alone decide
    assert _card([MES_FINDING])[MES_FINDING]["tag"] == "coverage"


def test_a_finding_anchored_on_other_words_keeps_its_own_class():
    level = "The bullet states expert MES ownership the profile records only as one coupling project."
    card = _card([level], anchors=[(level, "owned the MES landscape as expert", True)])
    assert card[level].get("tag") != "coverage" and point_rules.is_point(card[level])


def test_no_advisory_fact_named_no_class_change():
    title = "The CV calls the candidate Head of Integration, a title the profile does not record."
    card = _card([title], anchors=[(title, "Head of Integration", True)])
    assert "tag" not in card[title] and point_rules.is_point(card[title])
    # a fact whose subjects are not terms (an employer) restates nothing
    budget = TerminalNote(kind="code", key="cv.role_budget", subjects=("Nordlicht Diagnostik GmbH",), text="x")
    emp = "The Nordlicht Diagnostik GmbH entry claims a platform the profile does not record."
    assert "tag" not in _card([emp], notes=(budget,))[emp]


def test_a_truth_code_fact_never_lends_its_subjects():
    truth = TerminalNote(kind="code", key="cv.skill_posting_term", subjects=("MES",), text="x")
    assert "tag" not in _card([MES_FINDING], notes=(truth,))[MES_FINDING]


def test_a_finding_restating_a_form_fact_is_form():
    spell = TerminalNote(kind="code", key="cv.skill_spelling", subjects=("REST-API-Design",), text="x")
    f = "Der Skill REST-API-Design verändert die im Profil aufgezeichnete Bezeichnung REST API design."
    assert _card([f], notes=(spell,), anchors=[(f, "REST-API-Design", True)])[f]["tag"] == "form"


# --- 4. the presence producers across word endings and languages ---------------------

from applire.services.ats_audit import surface_present  # noqa: E402
from applire.services.cv_v2 import vault_sentence_restated  # noqa: E402


@pytest.mark.parametrize("form,text", [
    ("ereignisgesteuerte Verarbeitungsketten", KAFKA_BULLET),            # re-probe 1a58ff83
    ("verteilte Systeme", "Betrieb verteilter Systeme mit Kafka."),
    ("datengetriebene Entscheidungen", "Grundlage datengetriebener Entscheidungen."),
])
def test_a_declined_participle_in_front_of_its_noun_is_the_same_term(form, text):
    assert surface_present(form, _norm(text))


@pytest.mark.parametrize("form,text", [
    ("geplante Wartung", "geplanter Urlaub und spontane Wartung"),  # the noun must follow
    ("Projekte Liste", "Projekter Liste"),                          # a short noun is no participle
])
def test_the_participle_fold_stays_closed(form, text):
    assert not surface_present(form, _norm(text))


def test_a_german_vault_sentence_in_an_english_bullet_counts_as_restated():
    # re-probe CV efc9890c (synthetic copy): the role states it in the document language
    vault = ("Das Fertigungsleitsystem der Reagenzienproduktion an die Laborsysteme gekoppelt, "
             "sodass Chargendaten automatisch übernommen werden.")
    bullet = ("Connected the reagent-production manufacturing execution system to the laboratory "
              "systems, enabling automatic transfer of batch data.")
    assert vault_sentence_restated(vault, [bullet])
    # German function words are no content: they neither count nor carry the share
    assert not vault_sentence_restated(vault, ["Das wurde an die Teams so übergeben, werden wir sehen."])


def test_a_short_subject_is_named_only_as_a_whole_token():
    cap = TerminalNote(kind="code", key="cv.skills_cap", subjects=("S3",), text="x")
    said = "Die Skills-Liste liegt über der Obergrenze; der Cap-Check nennt S3 als den zu entfernenden Eintrag."
    assert _card([said], notes=(cap,))[said]["tag"] == "form"
    inside = "The S3x bucket policy claims a hardening the profile does not record."
    assert "tag" not in _card([inside], notes=(cap,))[inside]


# --- 5. a limit the candidate stated with "nie" grounds the letter's sentence ---------

from applire.services.limit_grounding import ungrounded_limits  # noqa: E402


def test_a_limit_stated_with_nie_is_read_as_a_denial_on_both_sides():
    ledger = [{"concept": "Integration platforms",
               "surface_forms": ["Integration platforms", "Integrationsplattformen"]}]
    denied = [{"concept": "Referenzarchitektur", "statement":
               "Referenzdesigns für Integrationsplattformen habe ich nie erstellt; die zentrale "
               "Schnittstellenplattform habe ich betrieben."}]
    letter = {"body": {"paragraphs": ["I have not created reference designs for integration platforms."]}}
    assert ungrounded_limits(letter, ledger, denied) == []
    # the same sentence without that statement is still an invented limit
    assert [f.concept for f in ungrounded_limits(letter, ledger, [])] == ["Integration platforms"]
    # and a letter's own "nie" is read as a denial too
    de = {"body": {"paragraphs": ["Integrationsplattformen habe ich nie aufgebaut."]}}
    assert [f.concept for f in ungrounded_limits(de, ledger, [])] == ["Integration platforms"]


def test_the_class_call_is_not_asked_about_a_point_not_found():
    from applire.services.point_class import _open_findings

    settle = ReviewSettle(path="review_only", approved=False, blocking_issues=(IAC[0], HELM[0]),
                          minor_issues=(), rounds=1, settled={},
                          anchor_facts=((IAC[0], IAC[1], False), (HELM[0], HELM[1], True)))
    texts, _ = _open_findings(settle_to_outcome(settle, chain_id="cv_terminal_review"))
    assert texts == [HELM[0]]


def test_in_the_loop_a_reordered_anchor_of_one_line_holds_without_a_reask():
    reordered = ("The bullet claims Helm charts and ArgoCD.", "ArgoCD GitOps and Helm charts introduced", False)
    p = _Scripted([[reordered]])
    settle = _loop(p)
    assert _reasks(p) == 0 and settle.anchor_facts == ((reordered[0], reordered[1], True),)


def test_in_the_loop_an_anchor_holding_the_lines_figure_holds_without_a_reask():
    other_form = ("The bullet inflates the migration.", "leading the migration of 12 services to Kubernetes", False)
    p = _Scripted([[other_form]])
    settle = _loop(p)
    assert _reasks(p) == 0 and settle.anchor_facts == ((other_form[0], other_form[1], True),)


def test_an_anchor_listing_several_subjects_restates_the_fact():
    # the re-probe point as the replayed anchor call names it
    card = _card([MES_FINDING], anchors=[(MES_FINDING, "MES, API strategy, and integration governance", True)])
    assert card[MES_FINDING]["tag"] == "coverage"
    # one word beyond the subjects and the joiners: the finding is about those words
    more = _card([MES_FINDING], anchors=[(MES_FINDING, "MES, API strategy and expert integration governance", True)])
    assert more[MES_FINDING].get("tag") != "coverage"
