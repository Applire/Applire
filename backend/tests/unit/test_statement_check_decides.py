# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-103 "the call decides" (SG-13, SG-15): the call in the Oracle, the 3-of-5 rule,
the comparisons as facts, the two rules that stay, the view, the splitter."""
from __future__ import annotations

import asyncio

import pytest

from applire.prompts import statement_check as sc
from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict, TruthfulnessReport
from applire.services.oracle import incomplete_reason
from applire.services.oracle import statement_check as stc
from applire.services.oracle.audit import audit_document
from applire.services.oracle.extract import split_sentences


class ScriptedProvider:
    """A faithful double of the provider's ``aparse_json``: replies per statement text,
    in order; ``"timeout"`` raises; every call is recorded."""

    model = "double"

    def __init__(self, script: dict[str, list[str]], default: str = "backed") -> None:
        self.script = {k: list(v) for k, v in script.items()}
        self.default = default
        self.calls: list[str] = []

    async def aparse_json(self, prompt, *, system=None, temperature=0.1, max_tokens=4096, disable_thinking=None, json_schema=None):
        assert sc.is_statement_check_system(system) and temperature == 0.0 and disable_thinking is True
        statement = prompt.split("STATEMENT:", 1)[-1].split("\n", 2)[1] if "STATEMENT:" in prompt else prompt
        key = next((k for k in self.script if k in prompt), None)
        self.calls.append(key or statement[:40])
        reply = self.script[key].pop(0) if key and self.script[key] else self.default
        if reply == "timeout":
            raise asyncio.TimeoutError()
        if reply == "garbage":
            return {"mock": True}
        return {"analysis": f"double says {reply}", "verdict": reply, "profile_entry": "Python"}


@pytest.fixture(autouse=True)
def _fresh_cache():
    stc._CACHE.clear()
    yield
    stc._CACHE.clear()


def _result(text: str, verdict: str = "unverifiable", key: str | None = "noCloseEvidence", checker: str = "grounding",
            location: str = "summary[0]") -> ClaimResult:
    return ClaimResult(claim=Claim(text=text, location=location, kind="sentence"),
                       verdict=ClaimVerdict(verdict=verdict, checker=checker, detail_key=key))


PROFILE = {
    "work_experience": [{"id": "w1", "role": "Backend Engineer", "company": "Cargonaut", "start_date": "2021-03",
                         "responsibilities": ["Built Python services."], "technologies": ["Python"]}],
    "skills": [{"name": "Python"}],
    "metadata": {"denied_concepts": [
        {"concept": "full German documentation", "date": "2026-11-30", "source": "interview",
         "statement": "My recognition application is filed; I received the Defizitbescheid in May."},
        {"concept": "Kubernetes", "date": "2026-11-30", "source": "interview", "statement": "No."},
    ]},
}


# ── the 3-of-5 rule ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("replies,outcome", [
    (["backed"], "backed"),
    (["not_backed"], None),                       # a single "not backed" never holds
    (["not_backed", "backed", "backed", "backed", "backed"], "backed"),
    (["not_backed", "not_backed", "backed", "not_backed", "backed"], "not_backed"),
    (["not_backed", "not_backed", "backed", "backed", "backed"], "backed"),
    (["cannot_tell", "cannot_tell", "cannot_tell", "backed", "backed"], "cannot_tell"),
    (["not_backed", None, None, None, "not_backed"], None),   # fewer than 3 readable replies
    (["not_backed", None, "not_backed", None, "not_backed"], "not_backed"),
])
def test_three_of_five_decides(replies, outcome):
    assert stc.decide_replies(replies) == outcome


def test_a_first_backed_reply_is_one_call_and_a_doubt_is_asked_four_more_times():
    prov = ScriptedProvider({"Built services": ["backed"], "Led the team": ["not_backed", "backed", "backed", "not_backed", "backed"]})
    results = [_result("Built services in Python."), _result("Led the team of twelve.")]
    out, unchecked = asyncio.run(stc.apply_statement_check(
        results, document_kind="cv", document_language="en", profile=PROFILE, provider=prov, tailored_data={}))
    assert unchecked == 0
    assert prov.calls.count("Built services") == 1
    assert prov.calls.count("Led the team") == 5
    assert out[0].verdict.verdict == "grounded" and out[0].verdict.detail_key == "statementBacked"
    assert out[1].verdict.verdict == "grounded"      # 2 of 5 not backed: released
    assert out[1].verdict.detail_params["statement_check_replies"] == "not_backed,backed,backed,not_backed,backed"


def test_three_not_backed_replies_hold_with_the_calls_analysis():
    prov = ScriptedProvider({"Led the team": ["not_backed", "not_backed", "backed", "not_backed", "backed"]})
    out, unchecked = asyncio.run(stc.apply_statement_check(
        [_result("Led the team of twelve.")], document_kind="cv", document_language="en", profile=PROFILE, provider=prov,
        tailored_data={}))
    v = out[0].verdict
    assert unchecked == 0
    assert (v.verdict, v.detail_key, v.checker) == ("unbacked", "statementNotBacked", "statement_check")
    # SG-18: the fixed sentence, then the analysis of the first "not backed" reply
    assert v.detail == "Your profile does not back this statement as written. double says not_backed"
    assert (v.detail_params["reason"], v.detail_params["reason_known"]) == ("double says not_backed", "yes")
    assert v.detail_params["profile_entry"] == "Python" and v.evidence == []


def test_fewer_than_three_readable_replies_leave_the_statement_unchecked_and_the_audit_incomplete():
    prov = ScriptedProvider({"Led the team": ["not_backed"] + ["timeout"] * 8})
    out, unchecked = asyncio.run(stc.apply_statement_check(
        [_result("Led the team of twelve.")], document_kind="cv", document_language="en", profile=PROFILE, provider=prov,
        tailored_data={}))
    assert unchecked == 1
    assert out[0].verdict.detail_key == "noCloseEvidence"      # its verdict is kept, never "backed"


def test_a_reply_in_the_wrong_shape_is_no_reply():
    prov = ScriptedProvider({"Led the team": ["garbage"] * 10})
    out, unchecked = asyncio.run(stc.apply_statement_check(
        [_result("Led the team of twelve.")], document_kind="cv", document_language="en", profile=PROFILE, provider=prov,
        tailored_data={}))
    assert unchecked == 1


def test_the_bound_counts_first_replies_and_reasks_and_past_it_a_statement_is_unchecked(monkeypatch):
    monkeypatch.setattr(stc, "STATEMENT_CHECK_MAX_CALLS", 6)
    prov = ScriptedProvider({}, default="not_backed")
    results = [_result(f"Statement number {i} here.") for i in range(3)]
    out, unchecked = asyncio.run(stc.apply_statement_check(
        results, document_kind="cv", document_language="en", profile=PROFILE, provider=prov, tailored_data={}))
    assert len(prov.calls) <= 6
    assert unchecked >= 1


def test_without_a_provider_nothing_is_asked_and_nothing_changes():
    results = [_result("Led the team of twelve.")]
    out, unchecked = asyncio.run(stc.apply_statement_check(
        results, document_kind="cv", document_language="en", profile=PROFILE, provider=None, tailored_data={}))
    assert out == results and unchecked == 0


def test_a_verdict_is_reused_while_nothing_it_reads_changed():
    prov = ScriptedProvider({"Led the team": ["not_backed"] * 5})
    for _ in range(2):
        asyncio.run(stc.apply_statement_check(
            [_result("Led the team of twelve.")], document_kind="cv", document_language="en", profile=PROFILE,
            provider=prov, tailored_data={}))
    assert prov.calls.count("Led the team") == 5


# ── the five comparisons are facts; the rules that stay hold ────────────────

def test_a_comparison_flag_is_released_by_a_backed_answer_and_kept_as_the_cards_key_when_held():
    chip = _result("Python", verdict="unbacked", key="skillNoEvidence", location="skills[0]")
    prov = ScriptedProvider({"Python": ["backed"]})
    out, _ = asyncio.run(stc.apply_statement_check(
        [chip], document_kind="cv", document_language="en", profile=PROFILE, provider=prov, tailored_data={}))
    assert (out[0].verdict.verdict, out[0].verdict.detail_key) == ("grounded", "statementBacked")
    assert out[0].verdict.detail_params["comparison"] == "skillNoEvidence"
    stc._CACHE.clear()
    prov = ScriptedProvider({"Python": ["not_backed"] * 5})
    out, _ = asyncio.run(stc.apply_statement_check(
        [chip], document_kind="cv", document_language="en", profile=PROFILE, provider=prov, tailored_data={}))
    assert (out[0].verdict.verdict, out[0].verdict.detail_key, out[0].verdict.checker) == (
        "unbacked", "skillNoEvidence", "statement_check")


@pytest.mark.parametrize("key", ["figureOnUnquantifiedWork", "figuresNoEvidence", "deniedTermNamed", "datesNotRecorded"])
def test_a_rule_that_stays_holds_and_is_not_asked(key):
    held = _result("Cut turnaround by 30%.", verdict="unbacked" if key != "figureOnUnquantifiedWork" else "misattributed",
                   key=key, checker="numbers")
    prov = ScriptedProvider({}, default="backed")
    out, _ = asyncio.run(stc.apply_statement_check(
        [held], document_kind="cv", document_language="en", profile=PROFILE, provider=prov, tailored_data={}))
    assert prov.calls == []
    assert out[0].verdict == held.verdict


def test_a_not_applicable_statement_is_not_asked():
    na = _result("Dear Hiring Manager,", verdict="not_applicable", key="triageLetterForm")
    prov = ScriptedProvider({}, default="not_backed")
    out, _ = asyncio.run(stc.apply_statement_check(
        [na], document_kind="cover_letter", document_language="en", profile=PROFILE, provider=prov, letter_data={}))
    assert prov.calls == [] and out == [na]


LEDGER = [{"status": "denied", "concept": "Kubernetes", "surface_forms": ["K8s"]},
          {"status": "gap", "concept": "Helm"}]


def test_a_denied_posting_term_named_as_the_persons_holds():
    out = stc.apply_denied_term_rule([_result("Operated kubernetes clusters in production.", verdict="grounded", key=None)], LEDGER)
    assert (out[0].verdict.verdict, out[0].verdict.detail_key) == ("unbacked", "deniedTermNamed")
    out = stc.apply_denied_term_rule([_result("Ran workloads on K8s.", verdict="grounded", key=None)], LEDGER)
    assert out[0].verdict.detail_key == "deniedTermNamed"


@pytest.mark.parametrize("text,verdict,key", [
    ("I have not worked with Kubernetes, but I ran Docker.", "grounded", None),       # its own denial segment
    ("Kubernetes is new to me; I will learn it.", "not_applicable", "triageCandidateLimit"),  # a stated limit, not read
    ("Dear Kubernetes team,", "not_applicable", "triageLetterForm"),
    ("Built Kubernetesque tooling.", "grounded", None),                                 # not a whole token
    ("Used Helm charts.", "grounded", None),                                            # not denied
    ("I bring Docker experience and will get up to speed on Kubernetes quickly.", "grounded", None),  # will learn it
    ("I will get up to speed on Helm and Kubernetes.", "grounded", None),               # a coordinated object
    ("I would like to become familiar with Kubernetes.", "grounded", None),
    ("Ich habe Docker betrieben und werde mich in Kubernetes schnell einarbeiten.", "grounded", None),
    ("Ich werde mich in den Betrieb mit Kubernetes einarbeiten.", "grounded", None),       # inside the object
])
def test_the_denied_term_rule_leaves_these(text, verdict, key):
    r = _result(text, verdict=verdict, key=key)
    assert stc.apply_denied_term_rule([r], LEDGER) == [r]


# MD-RR21 (2026-12-06): the gap ladder's own taught forms are the person's denial or a
# learning clause — "X is new to me" (12 of 13 deniedTermNamed verdicts in 180 measured
# letter chains) and the einarbeiten examples with the object first.
@pytest.mark.parametrize("text", [
    "Kubernetes is new to me, but I ran Docker in production for three years.",
    "Kubernetes and Helm are new to me, but I ran Docker.",
    "Kubernetes is still new to me; Docker I ran for years.",
    "Kubernetes is new to my experience, but the platform work I did carries over.",
    "Kubernetes ist neu für mich, aber Docker habe ich drei Jahre betrieben.",
    "Kubernetes ist für mich neu; Docker betreibe ich seit Jahren.",
    "Mit Kubernetes habe ich noch nicht gearbeitet; in Kubernetes werde ich mich schnell einarbeiten.",
    "Mit Kubernetes habe ich noch nicht gearbeitet; in Kubernetes arbeite ich mich schnell ein.",
    "Mit Helm habe ich gearbeitet, und in Kubernetes werde ich mich zügig einarbeiten.",
    "Docker habe ich betrieben, und in Kubernetes arbeite ich mich gerne ein.",
])
def test_the_denied_term_rule_leaves_the_taught_gap_forms(text):
    r = _result(text, verdict="grounded", key=None)
    assert stc.apply_denied_term_rule([r], LEDGER) == [r]


@pytest.mark.parametrize("text", [
    "Kubernetes is new to me, but I ran Kubernetes for three years.",       # the second occurrence claims it
    "Kubernetes is new to the team, and I led its rollout.",                 # "new to" someone else
    "Kubernetes ist im Team neu, und ich habe die Einführung geleitet.",     # "neu" without "für mich"
    "Kubernetes ist neu für mich, aber Kubernetes-Cluster habe ich betrieben.",
    "In Kubernetes habe ich Cluster betrieben und werde mich schnell einarbeiten.",  # the object holds a claim
    "In Kubernetes werde ich mich schnell einarbeiten, nachdem ich Kubernetes betrieben habe.",
])
def test_the_denied_term_rule_still_holds_the_term_named_as_the_persons_own(text):
    out = stc.apply_denied_term_rule([_result(text, verdict="grounded", key=None)], LEDGER)
    assert (out[0].verdict.verdict, out[0].verdict.detail_key) == ("unbacked", "deniedTermNamed")


# ── the audit: incomplete when unchecked; the new keys cross the schema ─────

CV = {"summary": "Backend engineer building Python services.", "work_history": [
    {"id": "w1", "role": "Backend Engineer", "company": "Cargonaut", "start_date": "2021-03",
     "bullets": ["Led the team of twelve engineers."]}], "skills": ["Python"]}


def test_the_audit_holds_a_not_backed_statement_class_a_and_the_report_round_trips():
    prov = ScriptedProvider({"Led the team": ["not_backed"] * 5})
    rep = asyncio.run(audit_document("cv", PROFILE, tailored_data=CV, provider=prov, document_language=None,
                                     statement_check=True))
    held = [c for c in rep.claims if c.verdict.detail_key == "statementNotBacked"]
    assert [c.claim.text for c in held] == ["Led the team of twelve engineers."]
    assert held[0].verdict.delivery_class in ("A", "F")
    assert incomplete_reason(rep) is None
    again = TruthfulnessReport.model_validate(rep.model_dump(mode="json"))
    assert again.claims[0].verdict.checker in ("statement_check", "grounding", "numbers")
    assert [c.verdict.detail_key for c in again.claims if c.verdict.checker == "statement_check"]


def test_the_audit_is_incomplete_when_a_statement_could_not_be_checked():
    prov = ScriptedProvider({"Led the team": ["timeout"] * 10})
    rep = asyncio.run(audit_document("cv", PROFILE, tailored_data=CV, provider=prov, document_language=None,
                                     statement_check=True))
    assert rep.statement_check_unavailable == 1
    assert incomplete_reason(rep) == "placement_unavailable"


def test_the_audit_without_the_switch_asks_nothing():
    prov = ScriptedProvider({}, default="not_backed")
    asyncio.run(audit_document("cv", PROFILE, tailored_data=CV, provider=prov, document_language="en"))
    assert prov.calls == []


# ── the view (SG-15 (2)) and the splitter (SG-15 (4)) ───────────────────────

def test_the_view_carries_what_the_person_said_with_a_limit():
    view = sc.render_statement_check_profile(PROFILE)
    assert "The candidate stated they do NOT have: full German documentation; Kubernetes" in view
    assert "The candidate said (about full German documentation): «My recognition application is filed; " \
           "I received the Defizitbescheid in May.»" in view
    assert "«No.»" not in view


def test_the_view_leaves_out_a_withdrawn_limit_statement():
    p = {"metadata": {"denied_concepts": [{"concept": "X", "statement": "I never did X at all.", "withdrawn_at": "2026-11-01"}]}}
    assert "I never did X" not in sc.render_statement_check_profile(p)


@pytest.mark.parametrize("text,n", [
    ("Bei St. Aldate's NHS Trust betreue ich zwei Patienten. Danach mehr.", 2),
    ("Erfahrung z. B. mit SAP und u. a. Excel. Weiter.", 2),
    ("Budget ca. 6 Mio. € verantwortet. Weiter.", 2),
])
def test_the_splitter_does_not_split_after_an_abbreviation(text, n):
    assert len(split_sentences(text)) == n


# ── the card's reason (SG-18) and the cannot-tell line (O-3 option B) ────────

class _Replies(ScriptedProvider):
    """Replies with a given analysis per call, in order."""

    def __init__(self, replies: list[tuple[str, str]]) -> None:
        super().__init__({})
        self.replies = list(replies)

    async def aparse_json(self, prompt, **kw):
        self.calls.append("x")
        verdict, analysis = self.replies.pop(0)
        return {"analysis": analysis, "verdict": verdict, "profile_entry": ""}


def _held(replies):
    out, _ = asyncio.run(stc.apply_statement_check(
        [_result("Led the team of twelve.")], document_kind="cv", document_language="en", profile=PROFILE,
        provider=_Replies(replies), tailored_data={}))
    return out[0].verdict


def test_the_reason_is_the_first_not_backed_replys_analysis():
    v = _held([("backed", "first"), ("not_backed", "second"), ("not_backed", "third"), ("backed", "x"),
               ("not_backed", "fifth")])
    # the first reply was backed: no re-ask at all, so this set is released
    assert v.verdict == "grounded"
    stc._CACHE.clear()
    v = _held([("not_backed", "one"), ("backed", "b"), ("not_backed", "three"), ("not_backed", "four"), ("backed", "c")])
    assert v.detail_params["reason"] == "one"


def test_no_analysis_shows_the_fixed_sentence_alone():
    v = _held([("not_backed", "")] * 5)
    assert v.detail == stc.NOT_BACKED_LINE
    assert (v.detail_params["reason"], v.detail_params["reason_known"]) == ("", "no")


def test_the_reason_is_plain_and_bounded():
    long = "word " * 200
    v = _held([("not_backed", "line\none\x00 <b>bold</b>\u202e " + long)] * 5)
    r = v.detail_params["reason"]
    assert len(r) <= stc.REASON_MAX_CHARS and r.endswith("\u2026")
    assert "\n" not in r and "\x00" not in r and "\u202e" not in r
    assert r.startswith("line one <b>bold</b>")   # kept as text; the surfaces never render it as markup


def test_cannot_tell_has_its_own_line_and_no_reason():
    v = _held([("cannot_tell", "unsure")] * 5)
    assert (v.verdict, v.detail_key, v.detail) == ("unverifiable", "statementCannotTell", stc.CANNOT_TELL_LINE)
    assert "reason" not in v.detail_params


def test_a_held_comparison_keeps_its_own_line_and_carries_no_reason():
    chip = _result("Python", verdict="unbacked", key="skillNoEvidence", location="skills[0]")
    chip.verdict.detail = "comparison line"
    out, _ = asyncio.run(stc.apply_statement_check(
        [chip], document_kind="cv", document_language="en", profile=PROFILE,
        provider=_Replies([("not_backed", "model text")] * 5), tailored_data={}))
    assert out[0].verdict.detail == "comparison line" and "reason" not in out[0].verdict.detail_params


# ── C-8: a language line whose level is written differently is a statement ────

LANG_PROFILE = {"languages": [{"language": "Englisch", "level": "C1"}, {"language": "Französisch", "level": "Grundkenntnisse"}]}


def test_a_language_level_in_other_words_is_asked_and_held_at_three_of_five():
    cv = {"languages": [{"language": "Englisch", "level": "C1"}, {"language": "Französisch", "level": "sehr gut"}]}
    prov = ScriptedProvider({"Französisch: sehr gut": ["not_backed"] * 5})
    out, unchecked = asyncio.run(stc.apply_statement_check(
        [], document_kind="cv", document_language="de", profile=LANG_PROFILE, provider=prov, tailored_data=cv))
    assert unchecked == 0 and prov.calls.count("Französisch: sehr gut") == 5
    assert [(r.claim.location, r.verdict.verdict, r.verdict.detail_key) for r in out] == [
        ("languages[1].level", "unbacked", "statementNotBacked")]


def test_a_language_line_with_the_stored_level_or_already_flagged_is_not_added():
    cv = {"languages": [{"language": "englisch", "level": "c1"}, {"language": "Französisch", "level": "C2"}]}
    flagged = _result("Französisch: C2", verdict="inflated", key="levelNotRecorded", location="languages[1].level")
    prov = ScriptedProvider({}, default="backed")
    out, _ = asyncio.run(stc.apply_statement_check(
        [flagged], document_kind="cv", document_language="de", profile=LANG_PROFILE, provider=prov, tailored_data=cv))
    assert [r.claim.location for r in out] == ["languages[1].level"]
    out, _ = asyncio.run(stc.apply_statement_check(
        [], document_kind="cover_letter", document_language="de", profile=LANG_PROFILE, provider=prov,
        tailored_data=cv, letter_data={}))
    assert out == []


@pytest.mark.parametrize("text", [
    "I ran Kubernetes clusters and will learn Helm.",                   # the claim comes before the promise
    "Ich werde Teams führen und habe Kubernetes betrieben.",             # a new claim after the opener
    "Built Kubernetes operators, which I will keep doing.",              # the promise is another clause
    "I will bring my Kubernetes experience to your team.",               # a bare "will" is no learning verb
    "Building up on my Kubernetes work, I will lead the platform.",      # nor is "build up"
    "I am learning how my Kubernetes clusters scale.",                   # the verb does not govern the term
    "I will learn Helm and have run Kubernetes clusters for years.",     # the list ends at a new claim
    "I will get up to speed on Kubernetes; I ran Kubernetes clusters before.",  # a second occurrence claims it
    "I have no Kubernetes experience, but I operated Kubernetes clusters.",     # the second occurrence claims it
    "Ich werde mich in die Plattform einarbeiten, die ich mit Kubernetes betrieben habe.",  # outside the object
])
def test_a_denied_term_named_as_the_persons_own_beside_a_promise_still_holds(text):
    out = stc.apply_denied_term_rule([_result(text, verdict="grounded", key=None)], LEDGER)
    assert out[0].verdict.detail_key == "deniedTermNamed"


# ── MD-RR23: a statement that is only the einarbeiten clause is not asked ──────

@pytest.mark.parametrize("text", [
    "I will get up to speed on it quickly.",
    "I am ready to get up to speed on Storyline quickly.",
    "and I will get up to speed on roadmap and delivery planning quickly.",
    "I get up to speed on Power BI quickly.",
    "in Business Cases für Investitionsentscheidungen arbeite ich mich schnell ein.",
    "In HL7 werde ich mich schnell einarbeiten.",
    "Ich werde mich in die Validierung nach DIN EN ISO einarbeiten.",
    "…; in Replenishment Planning werde ich mich zügig einarbeiten.",
])
def test_a_lone_learning_clause_is_not_applicable_and_not_asked(text):
    prov = ScriptedProvider({}, default="not_backed")
    out, unchecked = asyncio.run(stc.apply_statement_check(
        [_result(text, verdict="grounded", key=None, location="body.paragraphs[2]")], document_kind="cover_letter",
        document_language="en", profile=PROFILE, provider=prov, letter_data={}))
    assert prov.calls == [] and unchecked == 0
    assert out[0].verdict.verdict == "not_applicable" and out[0].verdict.detail_key == "learningClause"


@pytest.mark.parametrize("text", [
    "I will get up to speed on X; I led X for 2 years.",             # a second clause claims it
    "I will get up to speed on Kubernetes, which I ran for two years.",
    "I will get up to speed on the 3 platforms quickly.",             # a figure
    "I led the rollout and will get up to speed on Helm quickly.",   # a claim before the clause
    "My Rise courses give me a foundation from which I will get up to speed on Storyline.",
    "I am a fast learner.",                                          # no learning verb with an object
    "Mit HL7 habe ich nicht gearbeitet; darin werde ich mich schnell einarbeiten.",  # the gap too
    "In Kubernetes habe ich Cluster betrieben und werde mich schnell einarbeiten.",
    "Ich werde mich in die Plattform einarbeiten, die ich betrieben habe.",
    "Kubernetes habe ich betrieben und in Helm werde ich mich schnell einarbeiten.",  # a claim before it
    "I will get up to speed on the platform I built.",               # a claim inside the object
])
def test_a_learning_clause_beside_a_claim_still_goes_to_the_judge(text):
    assert not stc.is_lone_learning_clause(text)
    prov = ScriptedProvider({}, default="not_backed")
    out, _ = asyncio.run(stc.apply_statement_check(
        [_result(text, verdict="grounded", key=None, location="body.paragraphs[2]")], document_kind="cover_letter",
        document_language="en", profile=PROFILE, provider=prov, letter_data={}))
    assert prov.calls and out[0].verdict.verdict == "unbacked"
