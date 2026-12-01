# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-103: the statement-check prompt's pure helpers (input rendering, reply reading)."""
from applire.prompts import statement_check as sc

PROFILE = {
    "work_experience": [
        {"id": "w1", "role": "Leiterin Labor-IT", "company": "Veltrup Diagnostik GmbH", "start_date": "2019-04",
         "achievements": ["Durchlaufzeit von der Probe bis zum Befund um 30 % verkürzt."]},
    ],
    "projects": [{"id": "p1", "name": "LIMS-Anbindung", "description": "LIMS an SAP angebunden"}],
    "skills": [{"name": "Python"}],
    "metadata": {
        "unquantified_works": [
            {"entry_id": "w1", "works": ["LIMS an SAP angebunden"], "statement": "Eine Kennzahl dazu habe ich nicht."},
            {"entry_id": "w1", "works": ["Tests aufgebaut"], "statement": "Keine Zahl.", "withdrawn_at": "2026-11-01"},
            {"entry_id": "p1", "works": [], "statement": "  "},
            {"entry_id": "p1", "works": ["Schnittstelle"], "statement": "Dazu gibt es keine Zahl."},
        ],
        "denied_concepts": [{"concept": "Kubernetes"}],
    },
}


def test_no_figure_records_name_the_role_and_skip_withdrawn_and_empty_records():
    lines = sc.render_no_figure_records(PROFILE)
    assert len(lines) == 2
    assert lines[0].startswith("Leiterin Labor-IT, Veltrup Diagnostik GmbH: work «LIMS an SAP angebunden»")
    assert "Eine Kennzahl dazu habe ich nicht." in lines[0]
    assert lines[1].startswith("project LIMS-Anbindung: work «Schnittstelle»")
    assert not any("Tests aufgebaut" in x for x in lines)
    assert sc.render_no_figure_records(None) == []


def test_denied_posting_terms_lists_only_denied_ledger_entries_once_with_the_persons_words():
    ledger = [
        {"status": "denied", "concept": "BaFin", "denied_by": "BaFin supervision"},
        {"status": "denied", "concept": "BaFin", "denied_by": "BaFin supervision"},
        {"status": "denied", "concept": "IFS", "denied_by": "ifs"},
        {"status": "gap", "concept": "HL7"},
        {"status": "denied", "concept": ""},
        "not a dict",
    ]
    assert sc.denied_posting_terms(ledger) == ["BaFin (the person's words: «BaFin supervision»)", "IFS"]
    assert sc.denied_posting_terms(None) == []


def test_comparison_facts_are_rendered_as_neutral_sentences():
    skill = sc.render_comparison_fact({"verdict": "unbacked", "detail_key": "skillNoEvidence", "detail_params": {"skill": "IFRS"}})
    assert skill.startswith("Name comparison: the name «IFRS» is not written in the profile in these words")
    placed = sc.render_comparison_fact({
        "verdict": "misattributed", "detail_key": "figureOnOtherWork",
        "detail_params": {"figure": "30 %", "work": "LIMS", "recorded": "Durchlaufzeit um 30 % verkürzt."},
    })
    assert placed == ("Figure placement: the figure 30 % is written in the profile line «Durchlaufzeit um 30 % verkürzt.»; "
                      "the statement writes it next to other work: «LIMS».")
    bare = sc.render_comparison_fact({"verdict": "misattributed", "detail_key": "figureOnUnquantifiedWork", "detail_params": {}})
    assert bare == "Figure placement: the statement writes the figure as the result of work the person said has no figure."
    trace = sc.render_comparison_fact({"verdict": "grounded", "detail_key": "figuresTrace",
                                       "evidence": [{"excerpt": "a"}, {"excerpt": "b"}, {"excerpt": "c"}]})
    assert trace == "Figure trace: every figure of the statement is written in the profile, in «a»; «b»."
    terms = sc.render_comparison_fact({"kind": "posting_term_unsupported", "terms": ["Implantate"]})
    assert "«Implantate»" in terms
    assert sc.render_comparison_fact({"kind": "posting_term_unsupported", "terms": []}) is None
    assert sc.render_comparison_fact({"verdict": "something_else"}) is None


def test_prompt_carries_every_input_block_only_when_present():
    p = sc.build_statement_check_prompt(
        statement="Verkürzte die Durchlaufzeit um 30 %.", where="Leiterin Labor-IT, Veltrup", document_kind="cv",
        language="de", profile=PROFILE, denied_terms=["BaFin", "BaFin", ""],
        facts=[{"verdict": "grounded", "detail_key": "figuresTrace"}, {"verdict": "grounded", "detail_key": "figuresTrace"}],
    )
    assert p.startswith("Document: CV, written in German.")
    assert "Profile:\nRole: Leiterin Labor-IT, Veltrup Diagnostik GmbH" in p
    assert "The candidate stated they do NOT have: Kubernetes" in p
    assert "Work the person said has no figure:\n- Leiterin Labor-IT" in p
    assert p.count("- BaFin") == 1
    assert p.count("Figure trace:") == 1
    assert p.endswith("Question: " + sc.GENERAL_QUESTION)
    bare = sc.build_statement_check_prompt(statement="x", where="y", document_kind="letter", language=None, profile=None,
                                           paragraph="Absatz.")
    assert "Document: cover letter, written in unknown." in bare
    assert "The whole paragraph: Absatz." in bare
    assert "Profile:\n(none)" in bare
    for block in ("Work the person said has no figure", "Posting terms the person said", "word-by-word comparisons found"):
        assert block not in bare


def test_reply_reading_accepts_only_the_three_verdicts():
    assert sc.read_verdict({"analysis": " a ", "verdict": "Not_Backed ", "profile_entry": "x"}) == ("not_backed", "x", "a")
    assert sc.read_verdict({"verdict": "maybe"}) is None
    assert sc.read_verdict({"analysis": "no verdict"}) is None
    assert sc.read_verdict(["backed"]) is None
    assert sc.read_verdict(None) is None


def test_profile_view_carries_technologies_project_roles_stories_summary_and_denials():
    profile = {
        "work_experience": [{"id": "w1", "role": "Engineer", "company": "Finleap", "start_date": "2019",
                             "responsibilities": ["Built REST APIs."], "technologies": ["Python", "Flask", ""]}],
        "projects": [{"name": "Migration", "role": "Lead", "associated_experience": "w1", "description": "ECS to EKS",
                      "technologies": ["Helm"]}],
        "signature_stories": [{"title": "Faster deploys", "challenge": "Deploys took 45 minutes.", "outcome": "8 minutes.",
                               "experience_refs": ["w1"]}],
        "volunteer_activities": [{"role": "Coach", "organization": "Club", "description": ""}],
        "publications": [{"title": "Paper", "venue": "Journal", "published_date": "2020"}],
        "professional_summary": {"en": "Backend engineer.", "de": None},
        "metadata": {"denied_concepts": [{"concept": "Kubernetes"}, {"concept": "Kubernetes"}]},
    }
    view = sc.render_statement_check_profile(profile).split("\n")
    assert view[0] == "Role: Engineer, Finleap, 2019 to present"
    assert "  - Technologies used: Python, Flask" in view
    assert "Project: Migration (Lead,  to present; in the role Engineer, Finleap): ECS to EKS" in view
    assert "  - Technologies used: Helm" in view
    assert "Volunteer: Coach, Club" in view
    assert "Story: Faster deploys (in the role Engineer, Finleap): situation: Deploys took 45 minutes.; outcome: 8 minutes." in view
    assert "Publication: Paper, Journal, 2020" in view
    assert "Summary the person wrote: Backend engineer." in view
    assert view[-1] == "The candidate stated they do NOT have: Kubernetes"
    assert sc.render_statement_check_profile(None) == ""


def test_profile_view_is_cut_at_a_line_and_says_so():
    profile = {"work_experience": [{"role": "R", "company": "C", "responsibilities": ["x" * 900] * 40}]}
    view = sc.render_statement_check_profile(profile)
    assert len(view) <= sc._PROFILE_MAX_CHARS + 60
    assert view.endswith("(… the profile records more; not shown)")


def test_a_word_match_fact_does_not_claim_the_whole_statement_matches():
    fact = {"verdict": "grounded", "detail_key": "grounded",
            "evidence": [{"kind": "profile_path", "ref": "work_experience[0].achievements[1]", "excerpt": "LIMS an SAP angebunden."}]}
    line = sc.render_comparison_fact(fact)
    assert line == ("Word comparison: most of the statement's words are also in «LIMS an SAP angebunden.»; "
                    "the words it does not share were not compared.")
