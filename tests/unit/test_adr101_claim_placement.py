# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-101 (Sorbet gate-blockers, WP-T): a CV's printed employer, role title,
language and language level are compared with the profile at the position the
entry is placed at — by its printed employer, never by an id alone.

Unit level: the folds, the placement, the level rule, the findings and the
report rebuild. The doors (agent render through ``mcp.call_tool``, the web
download, the section-editor re-audit) are in ``test_adr101_field_doors.py``.
"""
from __future__ import annotations

import copy

import pytest

from applire.services import claim_placement as cp

VAULT = {
    "personal_info": {"name": "Jonas Weber"},
    "work_experience": [
        {
            "id": "w-bb", "company": "Brückenbau Fintech GmbH", "role": "Senior Backend Engineer",
            "location": "Leipzig, Deutschland",
            "start_date": "2020-04", "end_date": None, "is_current": True,
            "achievements": [
                "Zahlungsdienste in Python und Go für 40 Partnerbanken entwickelt und betrieben",
                "Die Latenz der Abrechnungs-API um 35 Prozent gesenkt",
            ],
        },
        {
            "id": "w-nl", "company": "Nordlicht Logistik AG", "company_aliases": ["Nordlicht"],
            "role": "Backend Engineer", "role_aliases": ["Softwareentwickler Backend"],
            "start_date": "2016-01", "end_date": "2020-03",
            "achievements": ["Die Tourenplanung auf eine ereignisgesteuerte Architektur mit Kafka umgestellt"],
        },
        {
            "id": "w-nl2", "company": "Nordlicht Logistik AG", "role": "Werkstudentin Softwareentwicklung",
            "start_date": "2014-10", "end_date": "2015-12",
            "achievements": ["Interne Werkzeuge für die Disposition in Python geschrieben"],
        },
        {
            "id": "w-free", "company": "", "role": "Freiberuflicher Entwickler",
            "start_date": "2013-01", "end_date": "2014-09",
            "achievements": ["Webanwendungen für kleine Händler gebaut und gewartet"],
        },
    ],
    "volunteer_activities": [
        {"id": "v1", "organization": "CoderDojo Leipzig", "role": "Mentor", "start_date": "2018-01"},
    ],
    "education": [{"institution": "TU Dresden", "degree": "B.Sc. Informatik"}],
    "languages": [
        {"language": "Deutsch", "level": "Muttersprache"},
        {"language": "Englisch", "level": "C1", "aliases": ["German"]},
        {"language": "Französisch", "level": "Grundkenntnisse (A2, B1 in Vorbereitung)"},
        {"language": "Spanisch", "level": "B1", "status": "unconfirmed"},
    ],
}


def _cv(**over):
    cv = {
        "contact": {"name": "Jonas Weber"},
        "summary": "Backend-Entwickler mit Erfahrung in Zahlungsdiensten und Logistiksoftware.",
        "work_history": [
            {"id": "w-bb", "company": "Brückenbau Fintech GmbH", "role": "Senior Backend Engineer",
             "start_date": "2020-04", "bullets": ["Zahlungsdienste in Python und Go für 40 Partnerbanken entwickelt"]},
            {"id": "w-nl", "company": "Nordlicht Logistik AG", "role": "Backend Engineer",
             "start_date": "2016-01", "end_date": "2020-03", "bullets": ["Die Tourenplanung auf Kafka umgestellt"]},
        ],
        "languages": [{"language": "Deutsch", "level": "Muttersprache"}, {"language": "Englisch", "level": "C1"}],
    }
    cv.update(over)
    return cv


def _keys(findings):
    return [(f.detail_key, f.location) for f in findings]


# ── the employer fold ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("printed", [
    "Brückenbau Fintech", "BRUECKENBAU FINTECH", "Brückenbau  Fintech GmbH", "Brückenbau Fintech GmbH, Leipzig",
    "Brückenbau Fintech (Deutschland)", "Brückenbau Fintech GmbH (Germany)", "Brücken\u200bbau Fintech GmbH",
    "Ｂrückenbau Fintech",
])
def test_the_employer_fold_reads_case_legal_form_recorded_place_and_spelling(printed):
    assert [p[2]["id"] for p in cp.place_work_entry({"company": printed}, VAULT)] == ["w-bb"]


@pytest.mark.parametrize("printed", [
    "Brückenbau Fintech GmbH (a Stripe company)", "Brückenbau Fintech GmbH, Head of Payments Division",
    "Brückenbau Fintech GmbH, Berlin", "Brückenbau Fintech (Stripe)", "Brückenbau Fintech GmbH – Stripe Group",
])
def test_a_tail_that_is_not_a_legal_form_or_a_recorded_place_does_not_place(printed):
    assert cp.place_work_entry({"company": printed}, VAULT) == []


@pytest.mark.parametrize("name,core", [
    ("Foo B.V.", "foo"), ("Foo S.A.", "foo"), ("Foo Sàrl", "foo"), ("Foo GesmbH", "foo"),
    ("Foo UG (haftungsbeschränkt)", "foo"), ("Foo e.K.", "foo"), ("Foo GmbH & Co. KG", "foo"),
    ("Foo KGaA", "foo"), ("Foo A/S", "foo"), ("Acme, Inc.", "acme"), ("Haag", "haag"),
    ("Müller, Schmidt & Partner", "mueller, schmidt & partner"), ("Foo GmbH (a Stripe company)", "foo gmbh (a stripe company)"),
])
def test_the_legal_form_list_is_closed_and_word_bounded(name, core):
    assert cp.employer_fold(name) == core


def test_a_tail_the_recorded_name_carries_places():
    vault = copy.deepcopy(VAULT)
    vault["work_experience"][0]["company_aliases"] = ["Brückenbau Fintech (Payments Division)"]
    assert [p[2]["id"] for p in cp.place_work_entry({"company": "Brückenbau Fintech (Payments Division)"}, vault)] == ["w-bb"]


@pytest.mark.parametrize("other", ["Brückenbau Fintech Deutschland GmbH", "Brückenbau", "Bruckenbau Fintech"])
def test_a_subsidiary_or_a_shortened_name_is_another_employer(other):
    assert cp.place_work_entry({"company": other}, VAULT) == []


# ── placement ─────────────────────────────────────────────────────────────────


def test_an_entry_is_placed_by_its_printed_employer_not_by_its_id():
    printed = {"id": "w-nl", "company": "Brückenbau Fintech", "role": "Senior Backend Engineer"}
    assert [p[2]["id"] for p in cp.place_work_entry(printed, VAULT)] == ["w-bb"]
    assert cp.place_work_entry({"id": "w-bb", "company": "Somewhere Else GmbH"}, VAULT) == []


def test_two_positions_at_one_employer_narrow_by_id_then_month_then_title():
    def ids(e):
        return [p[2]["id"] for p in cp.place_work_entry(e, VAULT)]

    assert ids({"company": "Nordlicht Logistik AG", "id": "w-nl2"}) == ["w-nl2"]
    assert ids({"company": "Nordlicht Logistik", "id": "w-bb", "start_date": "2014-10"}) == ["w-nl2"]
    # an alias recorded for one position only places at that position
    assert ids({"company": "Nordlicht", "start_date": "2014-10"}) == ["w-nl"]
    assert ids({"company": "Nordlicht Logistik AG", "role": "Softwareentwickler Backend"}) == ["w-nl"]
    # nothing narrows: the set at that employer is the placement (a merged promotion)
    assert ids({"company": "Nordlicht Logistik", "role": "Teamlead"}) == ["w-nl", "w-nl2"]


def test_self_employment_and_volunteer_rows_are_placed():
    assert [p[2]["id"] for p in cp.place_work_entry({"company": "Freelance"}, VAULT)] == ["w-free"]
    assert [p[2]["id"] for p in cp.place_work_entry({"company": "Selbstständig"}, VAULT)] == ["w-free"]
    assert [p[2]["id"] for p in cp.place_work_entry({"company": "CoderDojo Leipzig e.V."}, VAULT)] == ["v1"]


@pytest.mark.parametrize("printed,stored", [
    ("Englisch", "Englisch"), ("English", "Englisch"), ("ENGLISCH", "Englisch"), ("Deutsch / German", "Deutsch"),
    ("German (Deutsch)", "Deutsch"), ("French", "Französisch"), ("Französisch", "Französisch"),
])
def test_a_language_is_placed_by_name_table_then_alias(printed, stored):
    hit = cp.place_language(printed, VAULT)
    assert hit is not None and hit[1]["language"] == stored


@pytest.mark.parametrize("printed", ["English / Mandarin", "Englisch (Mandarin)", "Deutsch / English", "Englisch (C1)"])
def test_a_language_name_in_parts_places_only_when_every_part_names_the_same_row(printed):
    assert cp.place_language(printed, VAULT) is None


def test_a_swapped_alias_never_moves_a_language_to_another_row():
    assert cp.place_language("German", VAULT)[1]["language"] == "Deutsch"


# ── the level rule ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("printed,stored,raised", [
    ("C2", "C1", True), ("c2", "C1", True), ("C1/C2", "C1", True), ("C1", "C1", False), ("c1", "C1", False),
    ("Verhandlungssicher (C1)", "C1", False), ("fließend", "C1", False), ("C1", "fließend", True),
    ("B1", "Grundkenntnisse (A2, B1 in Vorbereitung)", True), ("Muttersprache", "C2", True),
    ("Native or bilingual", "Muttersprache", False), ("near-native", "C1", False), ("Native speaker", "C1", True),
    ("B2+", "B2", False), ("", "C1", False), ("C2", "Muttersprache", False), ("C1", "Native", False),
])
def test_a_level_is_raised_by_codes_and_the_native_marker_only(printed, stored, raised):
    assert cp.level_raised(printed, stored) is raised


@pytest.mark.parametrize("printed", [
    "Muttersprache", "muttersprachlich", "Muttersprachler", "Muttersprachlerin", "Muttersprachler(in)",
    "Muttersprachniveau", "C2 / muttersprachlich", "Native", "Native-level", "native level", "Native speaker",
    "Native language", "Mother tongue", "mother-tongue", "Erstsprache", "First language", "Bilingual",
    "Zweisprachig",
])
def test_every_usual_native_form_is_read_as_native(printed):
    """A closed family, read in both directions: printed on a B1 row it raises the
    level; stored, it states every level (a printed "Native" is not raised)."""
    assert cp.level_raised(printed, "B1") is True
    assert cp.level_raised("Native", printed) is False
    assert cp.level_raised("Muttersprache", printed) is False


@pytest.mark.parametrize("form", [
    "verhandlungssicher", "fließend", "near native", "nearly native", "almost native", "near-native",
    "native-like", "nahezu muttersprachlich", "annähernd muttersprachlich", "fast muttersprachlich",
    "muttersprachähnlich", "close to native",
])
def test_a_qualified_or_business_level_is_not_native(form):
    """Not native: stored, a printed "Native" raises it; printed, it is a level word
    without a code and is not compared."""
    assert cp.level_raised("Native", form) is True
    assert cp.level_raised(form, "B1") is False


@pytest.mark.parametrize("text,expect", [
    ("Englisch (Muttersprachlerin), Französisch B1.", [("Englisch", "Muttersprache")]),
    ("Französisch (Muttersprachniveau).", [("Französisch", "Muttersprache")]),
    ("Native-level English and some French.", [("English", "Muttersprache")]),
    ("Near native English.", []),
])
def test_a_prose_native_form_is_read_as_native(text, expect):
    got = [(f.params["language"], f.params["stated"]) for f in
           cp.prose_findings([("summary[0]", text)], _pvault(), same_language=True) if f.detail_key == "levelNotRecorded"]
    assert got == expect


# ── the findings ──────────────────────────────────────────────────────────────


def test_a_cv_whose_fields_are_the_recorded_ones_has_no_finding():
    assert cp.field_findings(_cv(), VAULT, "de") == []


def test_the_four_upgraded_fields_are_found_with_the_recorded_value():
    cv = _cv(
        work_history=[
            {"id": "w-bb", "company": "Brückenbau Fintech", "role": "Head of Platform Engineering",
             "bullets": ["Zahlungsdienste in Python und Go für 40 Partnerbanken entwickelt"]},
            {"id": "w-nl", "company": "Polarstern Payments Europe Ltd", "role": "Backend Engineer",
             "bullets": ["Die Tourenplanung auf Kafka umgestellt"]},
        ],
        languages=[{"language": "Englisch", "level": "C2"}, {"language": "Italienisch", "level": "B2"}],
    )
    found = cp.field_findings(cv, VAULT, "de")
    assert _keys(found) == [
        ("titleNotHeldAtPosition", "work_history[0].role"),
        ("employerNotRecorded", "work_history[1].company"),
        ("levelNotRecorded", "languages[0].level"),
        ("languageNotRecorded", "languages[1].language"),
    ]
    title, employer, level, _lang = found
    assert title.params == {"title": "Head of Platform Engineering", "recorded": "Senior Backend Engineer"}
    assert title.verdict == employer.verdict == "unbacked" and level.verdict == "inflated"
    assert level.text == "Englisch: C2" and level.params["recorded"] == "C1"
    assert employer.params == {"employer": "Polarstern Payments Europe Ltd"}


def test_an_entry_with_content_and_no_employer_is_a_finding():
    vault = copy.deepcopy(VAULT)
    vault["work_experience"] = [w for w in vault["work_experience"] if w["company"]]
    cv = _cv(work_history=[{"company": "", "role": "", "bullets": ["Die Tourenplanung auf Kafka umgestellt"]}])
    assert _keys(cp.field_findings(cv, vault, "de")) == [("employerNotNamed", "work_history[0].company")]


def test_no_employer_places_at_a_position_that_records_none():
    cv = _cv(work_history=[{"company": "", "role": "Freiberuflicher Entwickler", "start_date": "2013-01",
                            "end_date": "2014-09", "bullets": ["Webanwendungen für kleine Händler gebaut"]}])
    assert cp.field_findings(cv, VAULT, "de") == []
    assert [p[2]["id"] for p in cp.place_work_entry(cv["work_history"][0], VAULT)] == ["w-free"]
    empty = _cv(work_history=[{"company": "", "role": "", "bullets": []}])
    assert cp.field_findings(empty, VAULT, "de") == []


@pytest.mark.parametrize("role", [
    "Senior Backend Engineer", "senior backend engineer", "Senior Backend Engineer (m/w/d)",
    "Softwareentwickler Backend", "Softwareentwicklerin Backend",
])
def test_a_held_title_in_any_recorded_or_gendered_form_is_no_finding(role):
    cv = _cv(work_history=[{"company": "Nordlicht", "role": role, "start_date": "2016-01", "end_date": "2020-03"}
                           if role.startswith("Software") else
                           {"company": "Brückenbau Fintech", "role": role}])
    assert cp.field_findings(cv, VAULT, "de") == []


def test_a_title_held_at_another_employer_is_a_finding():
    cv = _cv(work_history=[{"company": "Nordlicht Logistik AG", "role": "Senior Backend Engineer", "start_date": "2016-01",
                            "end_date": "2020-03"}])
    assert _keys(cp.field_findings(cv, VAULT, "de")) == [("titleNotHeldAtPosition", "work_history[0].role")]


def test_a_shortened_title_is_a_finding():
    cv = _cv(work_history=[{"company": "Brückenbau Fintech", "role": "Backend Engineer"}])
    assert _keys(cp.field_findings(cv, VAULT, "de")) == [("titleNotHeldAtPosition", "work_history[0].role")]


def _flagged(findings):
    return [f for f in findings if f.verdict != "not_applicable"]


def test_titles_are_not_compared_in_a_document_in_another_language():
    english = _cv(
        summary="Backend engineer with experience in payment services and logistics software for banks.",
        work_history=[{"company": "Brückenbau Fintech", "role": "Head of Platform Engineering",
                       "bullets": ["Built and ran payment services in Python and Go for 40 partner banks"]}],
    )
    for lang in ("en", "de"):  # pinned English; pinned German but the CV's own text is English
        found = cp.field_findings(english, VAULT, lang)
        assert _flagged(found) == []
        # RULING T-1: the title is relayed as advice with the recorded one
        assert [(f.verdict, f.detail_key, f.params) for f in found] == [(
            "not_applicable", "titleNotCompared",
            {"title": "Head of Platform Engineering", "recorded": "Senior Backend Engineer"})]
    # no pinned language: not compared either
    assert _flagged(cp.field_findings(_cv(work_history=[{"company": "Brückenbau Fintech", "role": "CTO"}]), VAULT, None)) == []


def test_a_held_title_in_another_language_document_is_no_advice():
    english = _cv(summary="Backend engineer for payment services and logistics software for banks.",
                  work_history=[{"company": "Brückenbau Fintech", "role": "Senior Backend Engineer",
                                 "bullets": ["Built and ran payment services for 40 partner banks"]}])
    assert cp.field_findings(english, VAULT, "en") == []


def test_the_advice_row_is_never_a_truth_point():
    from types import SimpleNamespace

    from applire.services import review_signals, review_state

    english = _cv(summary="Backend engineer with experience in payment services and logistics software for banks.",
                  work_history=[{"company": "Brückenbau Fintech", "role": "Head of Platform Engineering",
                                 "bullets": ["Built and ran payment services in Python and Go for 40 partner banks"]}])
    out = cp.with_field_claims(_report([("a", "grounded")]), english, VAULT, "en")
    assert cp.advice_rows(out) == [{"text": "Head of Platform Engineering", "recorded": "Senior Backend Engineer"}]
    assert review_state._flagged_claims(out, []) == []
    assert review_signals.truth_points(SimpleNamespace(truthfulness_report=out, ats_report=None)) == []
    assert out["counts"]["not_applicable"] == 1 and out["unverifiable_dominated"] is False


def test_an_unconfirmed_language_is_not_recorded():
    cv = _cv(languages=[{"language": "Spanisch", "level": "B1"}])
    assert _keys(cp.field_findings(cv, VAULT, "de")) == [("languageNotRecorded", "languages[0].language")]


def test_a_vault_is_never_changed():
    before = copy.deepcopy(VAULT)
    cp.field_findings(_cv(languages=[{"language": "Englisch", "level": "C2"}]), VAULT, "de")
    assert VAULT == before


# ── the report rebuild ────────────────────────────────────────────────────────


def _report(claims):
    from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict, TruthfulnessReport

    return TruthfulnessReport.from_results("cv", [
        ClaimResult(claim=Claim(text=t, location=f"work_history[0].bullets[{i}]", kind="bullet"),
                    verdict=ClaimVerdict(verdict=v, checker="grounding", detail_key=None))
        for i, (t, v) in enumerate(claims)
    ]).model_dump(mode="json")


def test_the_report_gains_flagged_entry_claims_with_counts_and_stamps():
    from applire.schemas.oracle import TruthfulnessReport

    report = _report([("a", "grounded"), ("b", "unverifiable")])
    cv = _cv(languages=[{"language": "Englisch", "level": "C2"}],
             work_history=[{"company": "Polarstern GmbH", "role": "CTO", "bullets": ["x"]}])
    out = cp.with_field_claims(report, cv, VAULT, "de")
    TruthfulnessReport.model_validate(out)
    added = out["claims"][2:]
    assert [(c["claim"]["kind"], c["claim"]["location"], c["verdict"]["verdict"]) for c in added] == [
        ("entry", "work_history[0].company", "unbacked"), ("entry", "languages[0].level", "inflated"),
    ]
    assert out["counts"]["unbacked"] == 1 and out["counts"]["inflated"] == 1 and out["counts"]["grounded"] == 1
    assert out["unverifiable_dominated"] is False
    assert all(c["verdict"]["delivery_class"] and c["verdict"]["resolver"] for c in added)
    assert added[1]["verdict"]["detail_params"] == {"language": "Englisch", "stated": "C2", "recorded": "C1"}
    assert added[1]["verdict"]["evidence"][0]["ref"] == "languages[1].level"
    assert out["generated_at"] == report["generated_at"]


def test_a_clean_cv_leaves_the_report_as_it_is_and_none_stays_none():
    report = _report([("a", "grounded")])
    assert cp.with_field_claims(report, _cv(), VAULT, "de") is report
    assert cp.with_field_claims(None, _cv(languages=[{"language": "Englisch", "level": "C2"}]), VAULT, "de") is None


def test_a_malformed_report_raises_into_the_audit_seam():
    with pytest.raises(Exception):
        cp.with_field_claims({"claims": "nope"}, _cv(languages=[{"language": "Englisch", "level": "C2"}]), VAULT, "de")


def test_the_flagged_field_claims_are_group_one_truth_points():
    from types import SimpleNamespace

    from applire.services import review_signals, review_state

    report = _report([("a", "grounded")])
    cv = _cv(languages=[{"language": "Englisch", "level": "C2"}],
             work_history=[{"company": "Brückenbau Fintech", "role": "Head of Platform Engineering", "bullets": ["x"]}])
    out = cp.with_field_claims(report, cv, VAULT, "de")
    texts = [c["claim"]["text"] for c in review_state._flagged_claims(out, [])]
    assert texts == ["Head of Platform Engineering", "Englisch: C2"]
    points = review_signals.truth_points(SimpleNamespace(truthfulness_report=out, ats_report=None))
    assert [(p["key"], p["text"]) for p in points] == [
        ("oracle.unbacked", "Head of Platform Engineering"), ("oracle.inflated", "Englisch: C2"),
    ]


@pytest.mark.parametrize("lang", ["de", "en"])
def test_every_field_key_has_a_sentence_with_its_params(lang):
    import json
    import re
    from pathlib import Path

    catalog = json.loads((Path(__file__).resolve().parents[2] / "frontend" / "messages" / f"{lang}.json")
                         .read_text(encoding="utf-8"))["oracleDetail"]
    params = {
        "employerNotRecorded": {"employer"}, "employerNotNamed": set(), "titleNotHeldAtPosition": {"title", "recorded"},
        "levelNotRecorded": {"language", "stated", "recorded"}, "languageNotRecorded": {"language"},
    }
    params["titleNotCompared"] = {"title", "recorded"}
    params["datesNotRecorded"] = {"dates", "recorded"}
    params["institutionNotRecorded"] = {"institution", "recorded"}
    assert set(params) == set(cp.FIELD_DETAIL_KEYS) | set(cp.ADVICE_DETAIL_KEYS)
    for key, names in params.items():
        assert set(re.findall(r"\{(\w+)\}", catalog[key])) == names, key


def test_the_feminine_form_of_a_mann_title_is_the_same_title():
    vault = copy.deepcopy(VAULT)
    vault["work_experience"][1]["role"] = "Kaufmann für Büromanagement"
    cv = _cv(work_history=[{"company": "Nordlicht Logistik AG", "role": "Kauffrau für Büromanagement",
                            "start_date": "2016-01", "end_date": "2020-03"}])
    assert cp.field_findings(cv, vault, "de") == []


# ── the bullet placement (audit copy) ─────────────────────────────────────────


def test_an_entry_without_a_matching_id_takes_its_placements_id_in_the_audit_copy():
    cv = _cv(work_history=[
        {"company": "Brückenbau Fintech", "role": "Senior Backend Engineer", "bullets": ["a"]},
        {"id": "w-bb", "company": "Nordlicht Logistik AG", "start_date": "2014-10", "bullets": ["b"]},
        {"id": "w-nl", "company": "Nordlicht Logistik AG", "bullets": ["c"]},
        {"id": "w-bb", "company": "Polarstern GmbH", "bullets": ["d"]},
    ])
    out = cp.with_placed_ids(cv, VAULT)
    assert [e.get("id") for e in out["work_history"]] == ["w-bb", "w-nl2", "w-nl", "w-bb"]
    assert [e.get("id") for e in cv["work_history"]] == [None, "w-bb", "w-nl", "w-bb"]  # the content is untouched


def test_a_volunteer_placement_never_becomes_a_work_id():
    cv = _cv(work_history=[{"company": "CoderDojo Leipzig", "role": "Mentor", "bullets": ["x"]}])
    assert "id" not in cp.with_placed_ids(cv, VAULT)["work_history"][0]


def test_a_posting_title_the_profile_records_as_a_role_alias_is_held():
    from applire.services.oracle.posting_words import posting_title_unheld

    vault = copy.deepcopy(VAULT)
    vault["work_experience"][0]["role_aliases"] = ["Leiter Plattformentwicklung"]
    text = "Leiter Plattformentwicklung mit Erfahrung in Zahlungsdiensten"
    assert posting_title_unheld(text, VAULT, ("Leiter Plattformentwicklung",)) == "leiter plattformentwicklung"
    assert posting_title_unheld(text, vault, ("Leiter Plattformentwicklung",)) is None


# --- ADR-101 cl. 3e: prose --------------------------------------------------

def _prose(text, same=True, vault=None):
    return [(f.location, f.detail_key, f.params) for f in
            cp.prose_findings([("summary[0]", text)], vault or VAULT, same_language=same)]


@pytest.mark.parametrize("text", [
    "Als Head of Platform Engineering bei Brückenbau Fintech habe ich die Zahlungsdienste verantwortet.",
    "Bei der Brückenbau Fintech GmbH als Head of Platform Engineering die Zahlungsdienste verantwortet.",
])
def test_a_rank_no_title_at_the_named_employer_carries_is_a_prose_finding(text):
    assert _prose(text) == [("summary[0].title", "titleNotHeldAtPosition",
                             {"title": "Head of Platform Engineering", "recorded": "Senior Backend Engineer"})]


@pytest.mark.parametrize("text", [
    "Als Senior Backend-Entwickler bei Brückenbau Fintech habe ich Zahlungsdienste gebaut.",
    "Als Entwickler bei Brückenbau Fintech habe ich Zahlungsdienste gebaut.",
    "Als Teil des Teams bei Brückenbau Fintech habe ich Zahlungsdienste gebaut.",
    "Mehr als 10 Jahre bei Brückenbau Fintech.",
    "Als Head of Platform Engineering bei einer Bank würde ich gern arbeiten.",
])
def test_a_title_without_a_new_rank_or_without_a_placed_employer_is_no_prose_finding(text):
    assert _prose(text) == []


def test_a_prose_title_is_not_compared_in_another_language():
    assert _prose("As Head of Platform Engineering at Brückenbau Fintech I ran payments.", same=False) == []


def test_a_rank_held_at_another_employer_is_still_a_finding_here():
    vault = copy.deepcopy(VAULT)
    vault["work_experience"][1]["role"] = "Head of Logistics IT"
    assert [k for _l, k, _p in _prose("Als Head of Platform Engineering bei Brückenbau Fintech tätig.", vault=vault)] \
        == ["titleNotHeldAtPosition"]
    vault["work_experience"][0]["role_aliases"] = ["Teamleiter Plattform"]
    assert _prose("Als Head of Platform Engineering bei Brückenbau Fintech tätig.", vault=vault) == []


@pytest.mark.parametrize("text,expect", [
    ("Englisch auf C2-Niveau und Deutsch als Muttersprache.", [("summary[0].level", "levelNotRecorded",
      {"language": "Englisch", "stated": "C2", "recorded": "C1"})]),
    ("Deutsch (Muttersprache), Englisch (C1).", []),
    ("Deutsch (C2), Englisch verhandlungssicher.", []),
    ("C2-Englisch aus dem Studium.", [("summary[0].level", "levelNotRecorded",
      {"language": "Englisch", "stated": "C2", "recorded": "C1"})]),
    ("English native speaker.", [("summary[0].level", "levelNotRecorded",
      {"language": "English", "stated": "Muttersprache", "recorded": "C1"})]),
    ("Italienisch (B1) für Kundengespräche.", [("summary[0].language", "languageNotRecorded",
      {"language": "Italienisch"})]),
    ("Italienische Kunden und Englisch fließend.", []),
])
def test_a_language_named_with_a_level_in_prose_is_compared_with_its_row(text, expect):
    assert _prose(text) == expect
    assert _prose(text, same=False) == expect  # levels are compared in any language


# --- RULING T-4: dates per placed position, institution a recorded name ----

def _wh(**over):
    e = {"id": "w-nl", "company": "Nordlicht Logistik AG", "role": "Backend Engineer",
         "start_date": "2016-01", "end_date": "2020-03", "bullets": ["Die Tourenplanung auf Kafka umgestellt"]}
    e.update(over)
    return _cv(work_history=[e])


@pytest.mark.parametrize("over", [
    {}, {"start_date": "2016"}, {"end_date": "2020"}, {"start_date": "01/2016", "end_date": "03.2020"},
    {"start_date": "2016-01-15"}, {"end_date": None, "is_current": False}, {"start_date": "", "end_date": ""},
])
def test_dates_held_at_the_precision_both_give_or_unreadable_are_no_finding(over):
    assert [f.detail_key for f in cp.field_findings(_wh(**over), VAULT, "de")] == []


@pytest.mark.parametrize("over,dates", [
    ({"start_date": "2015-01"}, "2015-01 – 2020-03"),
    ({"start_date": "2015"}, "2015 – 2020-03"),
    ({"end_date": "2021-06"}, "2016-01 – 2021-06"),
    ({"end_date": "heute"}, "2016-01 – heute"),
    ({"start_date": "2016-06"}, "2016-06 – 2020-03"),
    ({"start_date": "01/2015"}, "01/2015 – 2020-03"),
    ({"end_date": None, "is_current": True}, "2016-01 – heute"),
])
def test_a_date_the_position_does_not_record_is_a_finding_with_the_recorded_span(over, dates):
    found = cp.field_findings(_wh(**over), VAULT, "de")
    assert [(f.location, f.detail_key, f.params) for f in found] == [
        ("work_history[0].dates", "datesNotRecorded", {"dates": dates, "recorded": "2016-01 – 2020-03"})]


def test_a_current_position_printed_as_ended_is_a_finding_and_as_current_is_not():
    cv = _cv()
    assert cp.field_findings(cv, VAULT, "de") == []
    cv["work_history"][0]["end_date"] = "2024-05"
    assert [(f.detail_key, f.params["recorded"]) for f in cp.field_findings(cv, VAULT, "de")] == [
        ("datesNotRecorded", "2020-04 – heute")]


def test_dates_of_a_set_placement_hold_at_any_position_there():
    vault = copy.deepcopy(VAULT)
    vault["work_experience"].append({"id": "w-nl2", "company": "Nordlicht Logistik AG", "role": "Lead Engineer",
                                     "start_date": "2020-04", "end_date": "2021-12"})
    merged = _wh(id="", role="", start_date="2016-01", end_date="2021-12")
    assert cp.field_findings(merged, vault, "de") == []


@pytest.mark.parametrize("institution,found", [
    ("TU Dresden", []), ("tu dresden", []), ("Technische Universität Dresden", ["institutionNotRecorded"]),
    ("ETH Zürich", ["institutionNotRecorded"]), ("", []),
])
def test_an_institution_must_be_a_recorded_name_or_alias(institution, found):
    cv = _cv(education=[{"institution": institution, "degree": "B.Sc. Informatik"}])
    assert [f.detail_key for f in cp.field_findings(cv, VAULT, "de")] == found
    vault = copy.deepcopy(VAULT)
    vault["education"][0]["institution_aliases"] = ["Technische Universität Dresden"]
    if institution == "Technische Universität Dresden":
        assert cp.field_findings(cv, vault, "de") == []


def test_an_institution_finding_names_it_and_the_recorded_ones():
    cv = _cv(education=[{"institution": "ETH Zürich", "degree": "B.Sc. Informatik"}])
    [f] = cp.field_findings(cv, VAULT, "de")
    assert (f.location, f.verdict, f.params) == (
        "education[0].institution", "unbacked", {"institution": "ETH Zürich", "recorded": "TU Dresden"})


# --- phase-2 adversarial pass -------------------------------------------------

def _pvault():
    v = copy.deepcopy(VAULT)
    v["languages"] = [{"language": "Deutsch", "level": "Muttersprache"}, {"language": "Englisch", "level": "C1"},
                      {"language": "Französisch", "level": "B1"}]
    return v


@pytest.mark.parametrize("text,expect", [
    ("Ich spreche Englisch und Deutsch auf C2-Niveau.", [("Englisch", "C2")]),
    ("Englisch und Deutsch (C2).", [("Englisch", "C2")]),
    ("Ich spreche C1 in Englisch und B1 in Französisch.", []),
    ("Englisch C1 Französisch B1", []),
    ("Französisch B1 Englisch C1 Deutsch Muttersprache", []),
    ("Ich spreche Englisch und bin zweisprachig aufgewachsen.", []),
    ("Ich arbeite täglich mit Englisch mit Native Speakern.", []),
    ("Englisch C2, Französisch B1.", [("Englisch", "C2")]),
    ("Native English speaker.", [("English", "Muttersprache")]),
    ("Englisch als Muttersprache.", [("Englisch", "Muttersprache")]),
])
def test_a_prose_level_belongs_to_the_language_it_is_written_with(text, expect):
    got = [(f.params["language"], f.params["stated"]) for f in
           cp.prose_findings([("summary[0]", text)], _pvault(), same_language=True) if f.detail_key == "levelNotRecorded"]
    assert got == expect


@pytest.mark.parametrize("text,held", [
    ("Als Head of Platform Engineering bei Brückenbau habe ich Zahlungsdienste verantwortet.", False),
    ("Als Lead Engineer bei Nordlicht habe ich die Tourenplanung umgebaut.", False),
    ("Als Senior Backend Engineer bei Brückenbau habe ich Zahlungsdienste gebaut.", True),
])
def test_a_short_form_of_a_recorded_employer_places_a_prose_title(text, held):
    assert (_prose(text) == []) is held


@pytest.mark.parametrize("title", ["Teamleitung", "Entwicklungsleitung", "Leitender Entwickler", "Seniorentwickler",
                                   "Geschäftsleitung"])
def test_german_rank_forms_are_read(title):
    vault = copy.deepcopy(VAULT)
    vault["work_experience"][1]["role"] = "Entwickler"
    assert [f.detail_key for f in cp.prose_findings(
        [("summary[0]", f"Als {title} bei Nordlicht Logistik habe ich die Tourenplanung umgebaut.")], vault,
        same_language=True)] == ["titleNotHeldAtPosition"]


@pytest.mark.parametrize("held,printed", [
    ("Projektmanager", "Project Manager"), ("Geschäftsführer", "Managing Director"),
    ("Bereichsleiter", "Head of Division"), ("Vertriebsleiter", "Sales Manager"),
    ("Teamleiter Plattform", "Senior Engineer"),
])
def test_a_prose_title_of_no_higher_rank_than_one_held_there_is_no_finding(held, printed):
    vault = copy.deepcopy(VAULT)
    vault["work_experience"][1]["role"] = held
    assert cp.prose_findings([("summary[0]", f"Als {printed} bei Nordlicht Logistik habe ich viel gelernt.")], vault,
                             same_language=True) == []


def test_a_current_position_with_a_planned_end_is_current():
    vault = copy.deepcopy(VAULT)
    vault["work_experience"][0]["end_date"] = "2026-12"
    cv = _cv()
    cv["work_history"][0]["end_date"] = "heute"
    assert cp.field_findings(cv, vault, "de") == []
    cv["work_history"][0].pop("end_date")
    cv["work_history"][0]["is_current"] = True
    assert cp.field_findings(cv, vault, "de") == []


@pytest.mark.parametrize("over,found", [
    ({"start_date": "Jan 2016", "end_date": "Mar 2020"}, False),
    ({"start_date": "Januar 2016", "end_date": "März 2020"}, False),
    ({"start_date": "1.1.2016"}, False),
    ({"start_date": "Jan 2010", "end_date": "Mar 2024"}, True),
    ({"start_date": "01.01.2015"}, True),
    ({"end_date": "derzeit"}, True), ({"end_date": "bis dato"}, True), ({"end_date": "to date"}, True),
])
def test_month_names_full_dates_and_more_present_words_are_read(over, found):
    assert bool(cp.field_findings(_wh(**over), VAULT, "de")) is found


@pytest.mark.parametrize("institution", ["TU Dresden, Fakultät Informatik", "TU Dresden (Dresden)"])
def test_an_institution_with_a_faculty_or_place_after_it_is_the_recorded_one(institution):
    cv = _cv(education=[{"institution": institution, "degree": "B.Sc. Informatik"}])
    assert cp.field_findings(cv, VAULT, "de") == []


def test_a_level_a_recorded_language_certificate_states_is_recorded():
    vault = copy.deepcopy(VAULT)
    vault["languages"].append({"language": "Italienisch", "level": "Grundkenntnisse"})
    vault["certifications"] = [{"name": "CILS B1 (Italienisch)", "issuing_organization": "Università per Stranieri"}]
    text = "Ich habe ein CILS-Zertifikat B1 in Italienisch."
    assert cp.prose_findings([("summary[0]", text)], vault, same_language=True) == []
    cv = _cv(languages=[{"language": "Italienisch", "level": "B1"}])
    assert cp.field_findings(cv, vault, "de") == []
    cv = _cv(languages=[{"language": "Italienisch", "level": "B2"}])
    assert [f.detail_key for f in cp.field_findings(cv, vault, "de")] == ["levelNotRecorded"]


# --- fix round: what the CV PRINTS is compared (T-4 HARM), the closed date forms (MD-GB12) ---

@pytest.mark.parametrize("over", [{"end_date": None}, {"end_date": ""}, {}, {"end_date": None, "is_current": None}])
def test_an_ended_position_printed_without_its_end_reads_present_and_is_held(over):
    """The renderers print a missing end on an entry not marked ended as "heute" /
    "Present" (``templates.filters.period``): for a position the profile records as
    ended, that is a finding with the recorded dates."""
    e = {"id": "w-nl", "company": "Nordlicht Logistik AG", "role": "Backend Engineer", "start_date": "2016-01",
         "bullets": ["Die Tourenplanung auf Kafka umgestellt"], **over}
    found = cp.field_findings(_cv(work_history=[e]), VAULT, "de")
    assert [(f.detail_key, f.params) for f in found] == [
        ("datesNotRecorded", {"dates": "2016-01 – heute", "recorded": "2016-01 – 2020-03"})]


def test_a_position_marked_ended_without_an_end_prints_its_start_alone_and_is_not_held():
    assert cp.field_findings(_wh(end_date=None, is_current=False), VAULT, "de") == []


@pytest.mark.parametrize("over", [{"end_date": None}, {"end_date": ""}, {"end_date": None, "is_current": True}])
def test_a_current_position_printed_without_an_end_is_not_held(over):
    cv = _cv()
    cv["work_history"][0].pop("end_date", None)
    cv["work_history"][0].update(over)
    assert cp.field_findings(cv, VAULT, "de") == []


def test_an_end_printed_on_an_entry_marked_current_is_compared_as_printed():
    """The renderer prints the end date itself; that date is what is compared."""
    assert cp.field_findings(_wh(is_current=True), VAULT, "de") == []
    found = cp.field_findings(_wh(end_date="2021-06", is_current=True), VAULT, "de")
    assert [f.params["dates"] for f in found] == ["2016-01 – 2021-06"]


@pytest.mark.parametrize("start", [
    "01/2016", "2016/01", "01-2016", "2016-01", "01.2016", "2016.01", "1/2016", "Jan 2016", "Jan. 2016",
    "Jan-2016", "January 2016", "Januar 2016", "Jänner 2016", "2016 Jan", "15. Januar 2016", "January 15, 2016",
    "Q1 2016", "Q1/2016", "q1-2016", "2016 Q1", "1. Quartal 2016", "H1 2016", "1. Halbjahr 2016", "Winter 2016",
    "Anfang 2016", "early 2016", "beginning of 2016", "2016", "01.01.2016",
])
def test_the_closed_set_of_date_forms_reads_the_recorded_month(start):
    assert cp.field_findings(_wh(start_date=start), VAULT, "de") == []


@pytest.mark.parametrize("end", ["Frühjahr 2020", "Spring 2020", "Q1 2020", "Mar 2020", "März 2020", "03/2020",
                                 "2020/03", "Anfang 2020"])
def test_an_end_in_any_closed_form_reads_the_recorded_month(end):
    assert cp.field_findings(_wh(end_date=end), VAULT, "de") == []


@pytest.mark.parametrize("start", ["Q2 2016", "Sommer 2016", "02/2016", "2016/02", "Ende 2016", "Feb-2016",
                                   "H2 2016", "mid-2016"])
def test_a_closed_form_that_names_another_month_is_held(start):
    assert [f.detail_key for f in cp.field_findings(_wh(start_date=start), VAULT, "de")] == ["datesNotRecorded"]


@pytest.mark.parametrize("start", ["seit Jahren", "01/16", "été 2016", "Wintersemester 2016", "2016–2017", "13/2016"])
def test_a_printed_date_that_cannot_be_read_is_held(start):
    """MD-GB12: an unanswered check holds, never passes — the document's dates
    could not be matched to the recorded ones."""
    found = cp.field_findings(_wh(start_date=start), VAULT, "de")
    assert [(f.detail_key, f.params["recorded"]) for f in found] == [("datesNotRecorded", "2016-01 – 2020-03")]


def test_a_recorded_date_that_cannot_be_read_is_not_compared():
    vault = copy.deepcopy(VAULT)
    vault["work_experience"][1]["start_date"] = "Frühsommer 2016"
    assert cp.field_findings(_wh(start_date="2016-01"), vault, "de") == []


def test_a_profile_entry_marked_current_with_an_end_date_allows_either_printed_end():
    """An imported end date on a role marked current: the composer prints the end
    date; "heute" is the other reading the profile allows. Another end is held."""
    vault = copy.deepcopy(VAULT)
    vault["work_experience"][1]["is_current"] = True
    assert cp.field_findings(_wh(), vault, "de") == []
    assert cp.field_findings(_wh(end_date="heute"), vault, "de") == []
    assert [f.detail_key for f in cp.field_findings(_wh(end_date="2021-06"), vault, "de")] == ["datesNotRecorded"]
