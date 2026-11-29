# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sorbet gate-blockers delivery run 3 (WP-T): the delivered sentences, with
synthetic names, as regression fixtures for the Oracle's truth checks."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))

from applire.services.oracle import audit as A  # noqa: E402

NURSE_VAULT = {
    "personal_info": {"name": "Mira Quell", "email": "mira@example.org"},
    "professional_summary": {"en": "Intensive care nurse with seven years of acute-care experience, calm and "
                                   "structured in handovers and in the care of ventilated adult patients."},
    "work_experience": [
        {"id": "w-sa", "company": "St. Aldric's Hospital Trust", "role": "Staff Nurse, Adult Intensive Care Unit",
         "start_date": "2021-03", "is_current": True,
         "achievements": [
             "Care of ventilated patients, invasive monitoring (arterial/CVC), vasoactive infusions and CRRT in a Level 3 ICU.",
             "Structured handovers for one or two level-3 patients at every shift change.",
             "Preceptor for newly qualified nurses.",
             "Member of the deteriorating-patient response team, including NEWS2 escalation on the ward.",
             "Acted as the unit's link nurse for pressure-injury prevention and supported two audit cycles.",
         ]},
        {"id": "w-sw", "company": "St. Aldric's Hospital Trust", "role": "Senior Staff Nurse, Surgical Ward",
         "start_date": "2018-01", "end_date": "2021-02",
         "achievements": ["Post-operative care for general and orthopaedic surgery."]},
    ],
    "skills": [{"name": "CRRT"}],
    "languages": [{"language": "English", "level": "Native"}],
}

LETTER = {
    "body": {"paragraphs": [
        "At St. Aldric's Hospital Trust, as Staff Nurse, Adult Intensive Care Unit, I care for ventilated "
        "patients in a Level 3 ICU, using invasive monitoring, vasoactive infusions and CRRT. I provide "
        "structured handovers for one or two level-3 patients at every shift change. I am also a preceptor "
        "for newly qualified nurses.",
    ]},
}


@pytest.mark.asyncio
async def test_a_letter_naming_a_saints_hospital_keeps_its_employer_for_every_sentence():
    """Delivered letter (St. Aldate's, synthetic here): the splitter broke at "St.",
    the claim began "Aldric's Hospital Trust…" and every later sentence named no
    employer (attributionUnresolved)."""
    rep = await A.audit_document("cover_letter", NURSE_VAULT, letter_data=LETTER, provider=None,
                                 document_language="en", entailment=False)
    texts = [c.claim.text for c in rep.claims]
    assert not any(t.startswith("Aldric") or t.rstrip().endswith("At St.") for t in texts), texts
    assert [c.claim.text[:40] for c in rep.claims if c.verdict.detail_key == "attributionUnresolved"] == []


# ── finding 2: a regulated designation the profile records is not a job title ──

from applire.services.oracle.posting_words import posting_title_unheld, unheld_titles  # noqa: E402

RN_SUMMARY = ("Registered Nurse with 7 years of acute-care experience across India and the UK, "
              "including 4 years in adult intensive care.")
RN_POSTING = ["Registered Nurse — Intensive Care Unit (m/f/d)"]


def _vault(certs=(), degrees=(), headline=None, roles=("Staff Nurse, Adult Intensive Care Unit",)):
    return {
        "personal_info": {"name": "Mira Quell", **({"headline": headline} if headline else {})},
        "work_experience": [{"id": f"w{i}", "company": "St. Aldric's Hospital Trust", "role": r}
                            for i, r in enumerate(roles)],
        "certifications": [{"name": c} for c in certs],
        "education": [{"degree": d} for d in degrees],
    }


@pytest.mark.parametrize("vault", [
    _vault(certs=["NMC Registered Nurse (Adult)"]),
    _vault(certs=["Registered Nurse"]),
    _vault(headline="RN / Registered Nurse — Intensive Care"),
])
def test_a_designation_the_profile_records_as_a_qualification_is_not_a_title_claim(vault):
    """Delivered CV (synthetic here): the summary's "Registered Nurse" was held as a
    title no position holds; the profile records it as a licence (and headline)."""
    assert posting_title_unheld(RN_SUMMARY, vault, RN_POSTING) is None


def test_a_designation_the_profile_does_not_record_is_still_held():
    assert posting_title_unheld(RN_SUMMARY, _vault(certs=["Advanced Life Support (ALS)"]), RN_POSTING) == "registered nurse"


@pytest.mark.parametrize("text,posting,vault", [
    ("Bilanzbuchhalterin mit zehn Jahren Erfahrung im Konzernabschluss.", ["Bilanzbuchhalter (m/w/d)"],
     _vault(certs=["Geprüfte Bilanzbuchhalterin (IHK)"], roles=("Buchhalterin",))),
    ("Industriemeister mit Erfahrung in der Fertigungssteuerung.", ["Industriemeister (m/w/d)"],
     _vault(degrees=["Industriemeister Metall (IHK)"], roles=("Schichtleiter",))),
    ("Staatlich anerkannte Erzieherin mit Leitungserfahrung.", ["Erzieherin (m/w/d)"],
     _vault(degrees=["Staatlich anerkannte Erzieherin"], roles=("Gruppenleitung Kita",))),
])
def test_german_designations_recorded_as_qualifications_are_not_title_claims(text, posting, vault):
    assert posting_title_unheld(text, vault, posting) is None
    bare = {**vault, "certifications": [], "education": []}
    assert posting_title_unheld(text, bare, posting) is not None


@pytest.mark.parametrize("cert,posting", [
    ("Certified Scrum Product Owner (CSPO)", "Product Owner (m/w/d)"),
    ("Professional Scrum Master I", "Scrum Master"),
    ("Projektmanagement-Fachmann (IPMA Level D)", "Projektmanager (m/w/d)"),
])
def test_a_certificate_that_only_contains_a_role_name_does_not_make_it_held(cert, posting):
    """A role name inside a certificate's name is no designation of the person."""
    title = posting.split(" (")[0]
    text = f"{title} mit fünf Jahren Erfahrung in agilen Teams."
    assert posting_title_unheld(text, _vault(certs=[cert], roles=("Softwareentwickler",)), [posting]) is not None


@pytest.mark.parametrize("certs,held", [([{"name": "NMC Registered Nurse (Adult)"}], []), ([], ["titleNotHeld"])])
@pytest.mark.asyncio
async def test_the_composer_summary_naming_the_recorded_licence_is_not_held(certs, held):
    vault = {**NURSE_VAULT, "certifications": certs}
    cv = {"contact": {"name": "Mira Quell"}, "summary": RN_SUMMARY, "skills": [], "languages": [],
          "work_history": [{"id": "w-sa", "company": "St. Aldric's Hospital Trust",
                            "role": "Staff Nurse, Adult Intensive Care Unit", "start_date": "2021-03",
                            "is_current": True, "bullets": []}]}
    rep = await A.audit_document("cv", vault, tailored_data=cv, provider=None, document_language="en",
                                 entailment=False, posting_titles=tuple(RN_POSTING))
    assert [c.verdict.detail_key for c in rep.claims if c.claim.location.startswith("summary")
            and c.verdict.detail_key == "titleNotHeld"] == held


# ── finding 3: a cross-language letter restating the person's own limit and figures ──

import re  # noqa: E402

from applire.prompts.oracle_judgement import ORACLE_JUDGEMENT_SYSTEM_PROMPT  # noqa: E402
from test_q2_scope_question import _scope_row  # noqa: E402

LIMIT_ID = "dauerhafte Spanne von 120"
LIMIT = ("Bei Kalmar verantworte ich seit 2016 zwei Fertigungsbereiche; direkt geführt habe ich 38 "
         "Mitarbeitende über drei Schichtleiter. In Urlaubs- und Krankheitsvertretung des Werkleiters habe "
         "ich mehrfach den Gesamtstandort mit rund 90 Mitarbeitenden geführt, jeweils 2–4 Wochen am Stück. "
         "Ehrlich gesagt: die dauerhafte Spanne von 120 wäre für mich der nächste Schritt – genau deshalb "
         "reizt mich die Stelle.")
PLANT_VAULT = {
    "personal_info": {"name": "Jonas Feldkamp", "email": "jonas@example.org"},
    "metadata": {"denied_concepts": [{"concept": LIMIT_ID, "statement": LIMIT, "source": "interview",
                                      "denial_level": "direct", "date": "2026-11-28"}]},
    "work_experience": [
        {"id": "w-ka", "company": "Kalmar Formteile GmbH", "role": "Produktionsleiter", "start_date": "2016-05",
         "is_current": True, "responsibilities": [
             "Verantwortung für zwei Fertigungsbereiche (Spritzguss, Montage) mit direkter Führung von 38 "
             "Mitarbeitenden über drei Schichtleiter seit 2016 im Dreischichtbetrieb.",
             "Begleitung der jährlichen ISO-9001-Audits als Bereichsverantwortlicher.",
             "Mehrfach Übernahme der Führung des Gesamtstandorts mit rund 90 Mitarbeitenden in Urlaubs- und "
             "Krankheitsvertretung des Werkleiters, jeweils 2–4 Wochen am Stück.",
         ]},
        {"id": "w-bu", "company": "Brandt Umformtechnik GmbH", "role": "Fertigungsmeister / Schichtleiter",
         "start_date": "2010-08", "end_date": "2016-04",
         "responsibilities": ["Führung einer Schicht mit 14 Mitarbeitenden in der Umformung."]},
    ],
}
STEP = "A permanent span of 120 would be the next step for me"
OWN = ("my experience includes leading 38 employees and repeatedly leading the entire site of around 90 "
       "employees for two to four weeks as deputy for the Operations Manager.")
PLANT_LETTER = {
    "recipient": {"company": "Ostwerk Verpackungen GmbH"},
    "body": {"paragraphs": [
        "At Kalmar Formteile GmbH, I lead two production areas with 38 employees through three shift managers.",
        "At Brandt Umformtechnik GmbH, I led a shift of 14 employees in forming.",
        f"Investment decisions are new to me, but my budget responsibility provides a basis for getting up "
        f"to speed quickly. {STEP}; {OWN}",
    ]},
}


class StepJudge:
    """A faithful double of the delivered judgements: ``backing`` grants (or denies)
    on its first unit; ``restatement`` answers true only when every figure of the
    claim stands in an offered unit (the delivered answer with one figure's unit
    was false)."""

    def __init__(self, grant=True):
        self.grant, self.items = grant, []

    async def aparse_json(self, prompt, system=None, **kw):
        if system != ORACLE_JUDGEMENT_SYSTEM_PROMPT:
            return {}
        out = []
        for block in prompt.split("\n\nITEM "):
            m = re.search(r"(\d+) \(mode: (\w+)\):\nCLAIM: ([^\n]*)", block)
            if not m:
                continue
            units = re.findall(r"^  \[\d+\] (.*)$", block, re.M)
            self.items.append((m.group(2), m.group(3), units))
            if m.group(2) == "backing":
                ok = self.grant
            elif m.group(2) == "restatement":
                ok = all(any(n in u for u in units) for n in re.findall(r"\d+", m.group(3)))
            else:
                ok = "uncertain"
            out.append({"index": int(m.group(1)), "corresponds": ok, "vault_quote": units[0] if units else ""})
        return {"items": out}


def _step_ledger(limit_id=LIMIT_ID, statement=LIMIT, source=None):
    limit = {"id": limit_id, "statement": statement, **({"source": source} if source else {})}
    return [_scope_row(limit=limit)]


async def _plant(judge, *, letter=PLANT_LETTER, ledger=None, lang="en", vault=PLANT_VAULT):
    return await A.audit_document("cover_letter", vault, letter_data=letter, provider=judge,
                                  document_language=lang, entailment=False,
                                  keyword_ledger=_step_ledger() if ledger is None else ledger)


def _v(rep, text):
    return next(c.verdict for c in rep.claims if c.claim.text == text)


@pytest.mark.asyncio
async def test_the_persons_limit_restated_in_the_letters_language_is_judged_against_their_statement():
    judge = StepJudge()
    rep = await _plant(judge)
    v = _v(rep, STEP)
    assert (v.verdict, v.detail_key) == ("grounded", "crossLanguageEquivalent")
    offered = [u for mode, claim, u in judge.items if mode == "backing" and claim == STEP]
    assert offered and offered[0] and "nächste Schritt" in offered[0][0]


@pytest.mark.asyncio
async def test_a_denied_translation_of_the_limit_stays_unbacked():
    rep = await _plant(StepJudge(grant=False))
    assert (_v(rep, STEP).verdict, _v(rep, STEP).detail_key) == ("unbacked", "figuresNoEvidence")


@pytest.mark.parametrize("source", [None, "scope_answer"])
@pytest.mark.asyncio
async def test_the_limit_is_offered_whether_bound_to_a_denial_or_to_the_scope_answer(source):
    vault = PLANT_VAULT if source is None else {**PLANT_VAULT, "metadata": {"denied_concepts": []}}
    judge = StepJudge()
    rep = await _plant(judge, vault=vault, ledger=_step_ledger(source=source))
    assert _v(rep, STEP).verdict == "grounded"


@pytest.mark.parametrize("step", [
    "A permanent span of 120 would not be the next step for me",
    "A permanent span of 120 would be nothing new, I already led it",
    "Leading 120 employees is what I do today",
    "A permanent span of 120 would be a step which I know well",
    "Leading 38 employees today, a permanent span of 120 would be the next step for me",
    "A permanent span of 150 would be the next step for me",
])
@pytest.mark.asyncio
async def test_a_sentence_that_turns_the_limit_around_is_never_offered(step):
    letter = {**PLANT_LETTER, "body": {"paragraphs": [*PLANT_LETTER["body"]["paragraphs"][:2], f"{step}."]}}
    judge = StepJudge()
    rep = await _plant(judge, letter=letter)
    assert [c for m, c, _ in judge.items if m == "backing" and re.search(r"\b1[25]0\b", c)] == []
    assert any(c.verdict.verdict == "unbacked" and re.search(r"\b1[25]0\b", c.claim.text) for c in rep.claims)


@pytest.mark.asyncio
async def test_a_same_language_limit_is_left_to_the_persons_own_words():
    """A German statement and a German letter: the rail reads the person's own
    words; nothing is offered to the judge."""
    letter = {**PLANT_LETTER, "body": {"paragraphs": [
        "Die dauerhafte Spanne von 120 wäre für mich der nächste Schritt."]}}
    judge = StepJudge()
    rep = await _plant(judge, letter=letter, lang="de")
    assert rep.claims[0].verdict.verdict == "grounded"
    assert [m for m, c, _ in judge.items if m == "backing"] == []


@pytest.mark.asyncio
async def test_an_unnamed_sentence_with_several_figures_is_judged_against_all_their_evidence():
    judge = StepJudge()
    rep = await _plant(judge)
    v = _v(rep, OWN)
    assert v.detail_key != "restatementBorrowed"
    offered = [u for mode, claim, u in judge.items if mode == "restatement" and claim == OWN]
    assert offered and any("38" in u for u in offered[0]) and any("90" in u for u in offered[0])


@pytest.mark.parametrize("vault,ledger", [
    # the scope answer is the met-bar control, no step of the person's own
    ({**PLANT_VAULT, "metadata": {"denied_concepts": []}},
     _step_ledger(statement="Dauerhaft verantwortet habe ich am Standort rund 120 Mitarbeitende, seit 2021.",
                  source="scope_answer")),
    # the limit's denial is no longer in the profile (another one is)
    ({**PLANT_VAULT, "metadata": {"denied_concepts": [{
        "concept": "IFS", "statement": "Mit IFS oder BRC habe ich keine Erfahrung.", "source": "interview",
        "denial_level": "direct", "date": "2026-11-28"}]}}, _step_ledger()),
    # the statement is in the letter's own language: the person's own words decide
    (PLANT_VAULT, _step_ledger(statement="Honestly, leading 120 people for good would be my next step.",
                               source="scope_answer")),
])
@pytest.mark.asyncio
async def test_no_limit_of_the_persons_own_in_the_other_language_offers_nothing(vault, ledger):
    judge = StepJudge()
    rep = await _plant(judge, vault=vault, ledger=ledger)
    assert [c for m, c, _ in judge.items if m == "backing" and c == STEP] == []
    assert _v(rep, STEP).verdict == "unbacked"


# ── finding 11: the agent's sentence for a held field names what the profile records ──

def _held_field_points(vault=None, **cv_over):
    from types import SimpleNamespace

    from applire.services import claim_placement as cp, review_signals
    from test_adr101_claim_placement import VAULT as FIELD_VAULT, _cv, _report

    out = cp.with_field_claims(_report([("a", "grounded")]), _cv(**cv_over), vault or FIELD_VAULT, "de")
    return review_signals.truth_points(SimpleNamespace(truthfulness_report=out, ats_report=None))


@pytest.mark.parametrize("cv_over,text,recorded", [
    ({"work_history": [{"id": "w-nl", "company": "Nordlicht Logistik AG", "role": "Backend Engineer",
                        "start_date": "2016-01", "end_date": "2019-02", "bullets": ["Die Tourenplanung auf Kafka umgestellt"]}]},
     "2016-01", "2020-03"),
    ({"languages": [{"language": "Englisch", "level": "C2"}]}, "C2", "C1"),
])
def test_a_held_field_line_names_the_value_the_profile_records(cv_over, text, recorded):
    points = _held_field_points(**cv_over)
    assert points, "the field is held"
    plain = next(p["plain"] for p in points if text in p["text"])
    assert recorded in plain and "the profile records" in plain


def test_a_held_line_without_a_recorded_value_keeps_its_sentence():
    points = _held_field_points(work_history=[{"id": "w-pz", "company": "Polarstern GmbH", "role": "CTO", "bullets": ["x"]}])
    assert points and all("records" not in p["plain"] for p in points)


def test_a_level_the_profile_does_not_record_names_no_value():
    from test_adr101_claim_placement import VAULT as FIELD_VAULT

    vault = {**FIELD_VAULT, "languages": [*FIELD_VAULT.get("languages", []), {"language": "Italienisch"}]}
    points = _held_field_points(vault, languages=[{"language": "Italienisch", "level": "B2"}])
    assert points and all("the profile records" not in p["plain"] for p in points)


# ── delivery re-probe (5): a list of the credentials the profile records ─────

CRED_VAULT = {
    **NURSE_VAULT,
    "certifications": [{"name": "Advanced Life Support (ALS)"}, {"name": "NMC Registered Nurse (Adult)"},
                       {"name": "Goethe-Zertifikat B1 (German)"}, {"name": "Defizitbescheid"}],
    "education": [{"degree": "B.Sc. Nursing", "institution": "Coastal College of Nursing"}],
}
CRED_LIST = ("I hold Advanced Life Support certification, NMC Registered Nurse (Adult) registration, "
             "a Goethe-Zertifikat B1")


async def _one_sentence(text, vault=CRED_VAULT):
    letter = {"recipient": {"company": "Rheinau Klinikum"}, "body": {"paragraphs": [text]}}
    rep = await A.audit_document("cover_letter", vault, letter_data=letter, provider=None,
                                 document_language="en", entailment=False)
    return [(c.claim.text, c.verdict.verdict) for c in rep.claims]


@pytest.mark.parametrize("text", [
    CRED_LIST + ".",
    CRED_LIST + ", and am progressing German nursing qualification recognition after receiving a Defizitbescheid.",
    "I also hold a B.Sc. Nursing and the Advanced Life Support certificate.",
    "Ich besitze das Goethe-Zertifikat B1 und die Zertifizierung Advanced Life Support.",
])
@pytest.mark.asyncio
async def test_a_list_of_recorded_credentials_grounds_on_the_credential_entries(text):
    rows = await _one_sentence(text)
    assert rows[0][1] == "grounded", rows


@pytest.mark.parametrize("text", [
    CRED_LIST + ", a PRINCE2 Practitioner certificate.",          # an item the profile does not record
    "I hold Advanced Life Support certification, a Goethe-Zertifikat C1.",  # a level it does not record
    "I hold Advanced Life Support certification and led the resuscitation team.",
    "I am working towards Advanced Life Support certification, NMC Registered Nurse (Adult) registration.",
    "I do not hold Advanced Life Support certification, NMC Registered Nurse (Adult) registration.",
    "I hold Advanced Life Support instructor certification, NMC Registered Nurse (Adult) registration.",
    "I hold Advanced Life Support certification, a licence.",                 # an item that names nothing
    "I hold Advanced Life Support certification, a preceptor for newly qualified nurses.",  # a position's line
])
@pytest.mark.asyncio
async def test_a_credential_list_with_anything_the_profile_does_not_record_is_not_grounded(text):
    rows = await _one_sentence(text)
    assert rows[0][1] != "grounded", rows
