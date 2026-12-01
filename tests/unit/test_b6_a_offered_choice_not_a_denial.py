# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

"""G-3 (Hazelnut build 6, ADR-064 / ADR-059 amended 2026-11-04) — a clicked
"…, aber zu X steht in meinem Profil noch nichts" choice is never the
candidate's no.

Founder UAT 2026-11-04: one pre-formulated R2-2 chip became one ``direct``
DeniedConcept per concept its clause named, and the letter's stated-limits rail
carried all of them as the candidate's own limits. The chip had DECLARED those
concepts in ``denied_terms`` ("named WITHOUT claiming"); the declaration never
reached the turn that answered it.

Layers pinned here, each where it can silently break:

1. ``choice_grounding.record_offered_choices`` / ``offered_choices_in_answer`` —
   the fact carried from the question to the answer (containment, not equality;
   a denial-level choice carries nothing; an edited chip matches nothing).
2. ``stance.offered_choice_gate`` — a denial named only inside the offered text
   is dropped; one the candidate typed is kept; the offered names stay vetoes.
3. One seam test per call site: the generator's two choice branches (MODE A and
   the transfer probe), ``session._send_message_turn``, the bridge's
   NEW INFORMATION, ``engine.reconcile`` (denials + the stance veto) and the
   real committer (nothing reaches ``metadata.denied_concepts``).

Synthetic data only (invented employers and names).
"""

import copy
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from tests.support.profile_factory import make_master_profile, retire_live_profiles  # noqa: E402

TERMS = ["Boomi", "Kafka", "AWS", "iPaaS", "ESB", "Referenzarchitekturen"]
CHIP = (
    "Bei der Veltrup Diagnostik habe ich die Anbindung der Labor-LIMS an SAP S/4HANA verantwortet "
    "und die Schnittstellenstrategie sowie die Integrations-Governance festgelegt, aber zu Boomi, "
    "Kafka, AWS, iPaaS, ESB und Referenzarchitekturen steht in meinem Profil noch nichts."
)
CHIP_EN = (
    "At Veltrup Diagnostik I owned the connection of the lab LIMS to SAP S/4HANA and set the "
    "interface strategy and the integration governance, but my profile does not yet document "
    "Boomi, Kafka, AWS, iPaaS, ESB or reference architectures."
)
OTHER = "Ich habe die Anbindung der Labor-LIMS an SAP S/4HANA über REST-Schnittstellen umgesetzt."


def _offered():
    return {
        CHIP: {"level": "partial", "names_without_claiming": list(TERMS)},
        OTHER: {"level": "direct", "names_without_claiming": []},
    }


def _new_info(answer, offered=None):
    from applire.services.choice_grounding import offered_choices_in_answer

    info = {"gap": "Integrationsplattform", "question": "Welche Erfahrung hast du?", "answer": answer}
    chosen = offered_choices_in_answer(answer, offered if offered is not None else _offered())
    if chosen:
        info["offered_choices"] = chosen
    return info


# ---------------------------------------------------------------------------
# 1. The fact: record_offered_choices / offered_choices_in_answer
# ---------------------------------------------------------------------------


def test_record_keeps_each_delivered_choice_with_its_own_declaration():
    from applire.services.choice_grounding import record_offered_choices

    state: dict = {}
    drafted = [
        {"text": CHIP, "level": "partial", "denied_terms": TERMS},
        {"text": OTHER, "level": "direct", "denied_terms": []},
        {"text": "A dropped overclaim", "level": "direct", "denied_terms": []},
    ]
    record_offered_choices(state, drafted, [CHIP, OTHER])
    # UAT-2b: the record also carries the button's `ask` (None when not drafted).
    assert state["offered_choice_terms"] == {
        CHIP: {"level": "partial", "names_without_claiming": TERMS, "ask": None},
        OTHER: {"level": "direct", "names_without_claiming": [], "ask": None},
    }, "only DELIVERED choices are remembered, each with the generator's own declaration"


def test_record_is_bounded_newest_last_and_a_no_op_without_a_delivery():
    from applire.services.choice_grounding import OFFERED_CHOICE_KEEP, record_offered_choices

    state: dict = {}
    record_offered_choices(state, [], None)
    record_offered_choices(state, [], [])
    assert "offered_choice_terms" not in state
    for i in range(OFFERED_CHOICE_KEEP + 3):
        record_offered_choices(state, [], [f"choice {i}"])
    record_offered_choices(state, [], ["choice 5"])  # re-offered: moves to the end
    keys = list(state["offered_choice_terms"])
    assert len(keys) == OFFERED_CHOICE_KEEP
    assert keys[-1] == "choice 5" and "choice 0" not in keys


def test_the_answer_contains_the_chip_even_when_the_candidate_extends_it():
    from applire.services.choice_grounding import offered_choices_in_answer

    extended = CHIP[:-1] + ", und Kafka kenne ich nur vom Namen."
    for answer in (CHIP, CHIP + " Mit Kafka habe ich nie gearbeitet.", extended, "  " + CHIP.upper()):
        got = offered_choices_in_answer(answer, _offered())
        assert [c["text"] for c in got] == [CHIP], answer
        assert got[0]["names_without_claiming"] == TERMS


_DIRECT = "Bei der Veltrup Diagnostik habe ich die Anbindung der Labor-LIMS an SAP S/4HANA verantwortet."


def _with_prefix_chip():
    """The R2-2 shape invites it: a DIRECT chip that is the PARTIAL chip's
    affirmed half (adversarial G3-1)."""
    assert CHIP.startswith(_DIRECT[:-1])
    return {_DIRECT: {"level": "direct", "names_without_claiming": []}, **_offered()}


def test_a_chip_found_only_inside_a_longer_selected_chip_was_not_selected():
    from applire.services.choice_grounding import offered_choices_in_answer

    assert [c["text"] for c in offered_choices_in_answer(CHIP, _with_prefix_chip())] == [CHIP]
    both = _DIRECT + " " + CHIP
    assert sorted(c["text"] for c in offered_choices_in_answer(both, _with_prefix_chip())) == sorted(
        [_DIRECT, CHIP]
    ), "a shorter chip ALSO selected on its own is still found"


def test_a_prefix_chip_does_not_disarm_the_gate():
    from applire.services.choice_grounding import offered_choices_in_answer
    from applire.services.profile.reconcile.stance import offered_choice_gate

    offered = _with_prefix_chip()
    info = {"answer": CHIP, "offered_choices": offered_choices_in_answer(CHIP, offered)}
    assert offered_choice_gate(list(TERMS), info, "interview")[0] == []
    # Even when a caller hands both texts over, the longest is cut first.
    info["offered_choices"] = [{"text": _DIRECT, "names_without_claiming": []}] + info["offered_choices"]
    assert offered_choice_gate(list(TERMS), info, "interview")[0] == []


def test_a_quote_variant_is_cut_by_the_same_normaliser_that_found_it():
    """Adversarial G3-2: an agent sends the chip with straight apostrophes."""
    from applire.services.profile.reconcile.stance import offered_choice_gate

    curly = CHIP_EN.replace("does not yet document", "doesn’t yet document").replace("I owned", "I’ve owned")
    offered = {curly: {"level": "partial", "names_without_claiming": ["Boomi", "Kafka"]}}
    info = _new_info(curly.replace("’", "'"), offered)
    assert info.get("offered_choices"), "containment found it"
    assert offered_choice_gate(["Boomi", "Kafka"], info, "interview")[0] == []
    # ... and the reverse: a phone keyboard curls the apostrophes of a chip
    # Applire delivered straight.
    straight = curly.replace("’", "'")
    offered = {straight: {"level": "partial", "names_without_claiming": ["Boomi", "Kafka"]}}
    info = _new_info(curly, offered)
    assert info.get("offered_choices"), "containment found it"
    assert offered_choice_gate(["Boomi", "Kafka"], info, "interview")[0] == []


def test_an_edited_chip_or_a_typed_answer_carries_no_fact():
    from applire.services.choice_grounding import offered_choices_in_answer

    edited = CHIP.replace("Bei der Veltrup Diagnostik", "Bei Veltrup")
    assert offered_choices_in_answer(edited, _offered()) == []
    assert offered_choices_in_answer("Mit Boomi habe ich nicht gearbeitet.", _offered()) == []
    assert offered_choices_in_answer(CHIP, {}) == []
    assert offered_choices_in_answer(CHIP, None) == []


def test_a_denial_level_choice_is_the_candidates_own_no_and_states_it():
    # UAT-2 (2026-11-08, amends B6-A): a sent honest bridge IS the candidate's
    # no — it travels as `states_no_to` (recorded as a denial, L-2 reads it),
    # never as a name-without-claiming veto.
    from applire.services.choice_grounding import offered_choices_in_answer

    restated = "Mit Boomi habe ich nicht gearbeitet, wie gesagt."
    offered = {restated: {"level": "denial", "names_without_claiming": ["Boomi"]}}
    assert offered_choices_in_answer(restated, offered) == [
        {"text": restated, "names_without_claiming": [], "states_no_to": ["Boomi"]}
    ]


# ---------------------------------------------------------------------------
# 2. The gate: stance.offered_choice_gate
# ---------------------------------------------------------------------------


def test_the_founder_shape_every_clause_denial_is_dropped():
    """The as-built gpt-6-luna replay output for the chip (2/10 turns): every
    clause concept in `denials`. None of them is the candidate's own word."""
    from applire.services.profile.reconcile.stance import offered_choice_gate

    kept, dropped, unclaimed = offered_choice_gate(list(TERMS), _new_info(CHIP), "interview")
    assert kept == []
    assert dropped == TERMS
    assert unclaimed == TERMS


def test_with_any_typed_word_every_denial_is_kept_the_reconciler_decides():
    """MD6-7 (main default after adversarial G3-3): beside typed words the gate
    keeps every denial — which of them the typed words state is a judgement
    the reconciler makes (rule 9 + the fact; measured on both models)."""
    from applire.services.profile.reconcile.stance import offered_choice_gate

    answer = CHIP + " Mit Kafka habe ich wirklich nie gearbeitet."
    kept, dropped, unclaimed = offered_choice_gate(list(TERMS), _new_info(answer), "interview")
    assert kept == TERMS and dropped == []
    assert "Kafka" not in unclaimed, "a name the candidate typed is theirs to claim or deny"
    assert sorted(unclaimed) == sorted(t for t in TERMS if t != "Kafka"), "the veto stays"


@pytest.mark.parametrize(
    ("typed", "denials"),
    [
        (" Und das stimmt auch: mit keinem davon habe ich je gearbeitet.", TERMS),  # reference back
        (" I have honestly never used Kafka.", ["Kafka"]),  # another language
        (" Amazon Web Services habe ich nie benutzt.", ["AWS"]),  # a synonym
    ],
)
def test_a_typed_no_the_gate_cannot_see_is_kept(typed, denials):
    """Adversarial G3-3 (2026-11-04): each of these is the candidate's real no,
    and none names the concept in the clause's own wording."""
    from applire.services.profile.reconcile.stance import offered_choice_gate

    kept, dropped, _ = offered_choice_gate(list(denials), _new_info(CHIP + typed), "interview")
    assert kept == list(denials) and dropped == []


def test_a_typed_denial_without_any_chip_is_the_identity():
    from applire.services.profile.reconcile.stance import offered_choice_gate

    typed = "Mit Boomi habe ich nicht gearbeitet; die Schnittstellenstrategie habe ich festgelegt."
    assert offered_choice_gate(["Boomi"], _new_info(typed), "interview") == (["Boomi"], [], [])


def test_a_denial_string_naming_a_clause_concept_is_dropped_too():
    from applire.services.profile.reconcile.stance import offered_choice_gate

    kept, dropped, _ = offered_choice_gate(
        ["hands-on Boomi", "AWS cloud"], _new_info(CHIP), "interview"
    )
    assert kept == [] and dropped == ["hands-on Boomi", "AWS cloud"]


def test_a_denial_of_the_chips_affirmed_half_is_dropped():
    """The chip states no limit by construction (R2-2): a denial of something
    only its affirmed half names has no source in the candidate's words."""
    from applire.services.profile.reconcile.stance import offered_choice_gate

    kept, dropped, _ = offered_choice_gate(["SAP S/4HANA"], _new_info(CHIP), "interview")
    assert kept == [] and dropped == ["SAP S/4HANA"]


def test_a_chip_only_answer_drops_a_denial_in_another_language_too():
    """Offline replay of the as-built gpt-6-luna run on the EN vault: the
    reconciler wrote the chip's "Referenzarchitekturen" as "reference
    architectures". Nothing was typed beside the chip, so no denial of the turn
    is the candidate's own."""
    from applire.services.profile.reconcile.stance import offered_choice_gate

    raw = ["Boomi", "Kafka", "AWS", "iPaaS", "ESB", "reference architectures"]
    kept, dropped, _ = offered_choice_gate(raw, _new_info(CHIP), "interview")
    assert kept == [] and dropped == raw


def test_with_typed_words_beside_the_chip_an_unmatched_denial_is_kept():
    """The control for the arm above: once the candidate typed something, a
    denial no offered name covers may be theirs and is kept."""
    from applire.services.profile.reconcile.stance import offered_choice_gate

    answer = CHIP + " Kubernetes habe ich nie betrieben."
    kept, _, _ = offered_choice_gate(["reference architectures", "Kubernetes"], _new_info(answer), "interview")
    assert kept == ["reference architectures", "Kubernetes"]


def test_an_unrelated_denial_is_kept_only_when_the_candidate_typed_words():
    from applire.services.profile.reconcile.stance import offered_choice_gate

    typed = _new_info(CHIP + " Kubernetes habe ich nie betrieben.")
    assert offered_choice_gate(["Kubernetes"], typed, "interview")[0] == ["Kubernetes"]
    assert offered_choice_gate(["Kubernetes"], _new_info(CHIP), "interview")[0] == [], (
        "a chip-only answer carries no word of the candidate's own"
    )


def test_the_english_chip_shape_is_gated_the_same_way():
    from applire.services.profile.reconcile.stance import offered_choice_gate

    en_terms = ["Boomi", "Kafka", "AWS", "iPaaS", "ESB", "reference architectures"]
    offered = {CHIP_EN: {"level": "partial", "names_without_claiming": en_terms}}
    kept, dropped, _ = offered_choice_gate(list(en_terms), _new_info(CHIP_EN, offered), "interview")
    assert kept == [] and dropped == en_terms


@pytest.mark.parametrize("source", ["agent_interview", "cv_import", "testimony", "import"])
def test_off_the_built_in_interview_door_it_is_the_identity(source):
    """Only Applire's own interview turn carries Applire-written choice text; a
    claimant-authored `offered_choices` key on another door exempts nothing."""
    from applire.services.profile.reconcile.stance import offered_choice_gate

    assert offered_choice_gate(list(TERMS), _new_info(CHIP), source) == (TERMS, [], [])


def test_malformed_offered_choices_are_ignored():
    from applire.services.profile.reconcile.stance import offered_choice_gate

    info = {"answer": CHIP, "offered_choices": ["not a dict", {"text": 3}, None]}
    assert offered_choice_gate(["Boomi"], info, "interview") == (["Boomi"], [], [])
    assert offered_choice_gate(["Boomi"], {"answer": CHIP, "offered_choices": "x"}, "interview") == (
        ["Boomi"], [], [],
    )


# ---------------------------------------------------------------------------
# 3a. Seam — engine.reconcile (denials, stance veto, prompt input)
# ---------------------------------------------------------------------------


_PROFILE = {
    "personal_info": {"name": "Lena Marquardt", "email": "lena@example.org"},
    "skills": [{"name": "Python", "category": "technical", "status": "confirmed"}],
    "work_experience": [{
        "id": "w-veltrup", "company": "Veltrup Diagnostik GmbH", "role": "Leiterin Labor-IT",
        "start_date": "2019-04", "is_current": True,
        "responsibilities": ["Leitung der Labor-IT mit einem Team von sechs Mitarbeitenden."],
    }],
    "metadata": {},
}


class _Reply:
    """A provider whose reconcile reply denies every clause concept and also
    claims one of them as a skill — the worst-case model output."""

    def __init__(self, denials=None, ops=None):
        self.payload = {"ops": ops or [], "ambiguities": [], "denials": list(denials or [])}
        self.prompts: list[str] = []

    async def aparse_json(self, prompt, **kw):
        if "profile reconciler" not in (kw.get("system") or ""):
            return {"verdict": "unconfirmed"}  # the stance adjudicator, not under test
        self.prompts.append(prompt)
        return copy.deepcopy(self.payload)

    async def acomplete(self, prompt, **kw):
        return ""


@pytest.mark.asyncio
async def test_engine_drops_the_clause_denials_and_vetoes_a_claim_on_them():
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.engine import reconcile

    skill = {"op": "upsert_skill", "name": "Kafka", "category": "technical"}
    provider = _Reply(denials=TERMS, ops=[skill])
    result = await reconcile(
        MasterProfileData.model_validate(_PROFILE), _new_info(CHIP), "interview", provider, "de"
    )
    assert result.denials == []
    assert not any(getattr(o, "name", None) == "Kafka" for o in result.ops), (
        "Applire's text names Kafka WITHOUT claiming it — it cannot ground a claim"
    )
    assert '"offered_choices"' in provider.prompts[0], "the fact reaches the model's input"
    assert '"names_without_claiming"' in provider.prompts[0]


@pytest.mark.asyncio
async def test_engine_without_the_fact_keeps_the_models_denials():
    """The control: an edited chip carries no offered-choice fact, so G-3 has
    nothing to stand on. Since delivery run 3 the clause rule refuses the items
    whose clause holds no negation ("aber zu Boomi, Kafka, AWS, iPaaS"); the
    last clause "ESB und Referenzarchitekturen steht … noch nichts" holds one,
    so only rule 9 protects those two (measured on real providers)."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.engine import reconcile

    edited = CHIP.replace("Bei der Veltrup Diagnostik", "Bei Veltrup")
    result = await reconcile(
        MasterProfileData.model_validate(_PROFILE), _new_info(edited), "interview",
        _Reply(denials=TERMS), "de",
    )
    assert result.denials == ["ESB", "Referenzarchitekturen"]
    assert result.refused_denials == ["Boomi", "Kafka", "AWS", "iPaaS"]


@pytest.mark.asyncio
async def test_engine_keeps_a_typed_denial_of_an_unheld_skill_beside_the_chip():
    """The measured model output for the mixed arm (both models, 10/10):
    the typed Kafka only. Beside typed words the gate passes it through.
    Kafka is a typed denial of a skill the profile does NOT hold here; for a
    held one see the test below."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.engine import reconcile

    answer = CHIP + " Mit Kafka habe ich wirklich nie gearbeitet."
    result = await reconcile(
        MasterProfileData.model_validate(copy.deepcopy(_PROFILE)), _new_info(answer), "interview",
        _Reply(denials=["Kafka"]), "de",
    )
    assert result.denials == ["Kafka"]


@pytest.mark.asyncio
async def test_a_typed_denial_of_a_held_skill_beside_the_chip_is_asked_on_it():
    """GB-22 (founder ruling 2026-11-30; was #485 / MD-GB20): a retraction of a
    CONFIRMED skill stated beside the chip is not stored and demotes nothing on
    that turn; it is asked, once, as a code-built family-9 question. The chip
    itself still is no denial."""
    from applire.schemas.profile import MasterProfileData
    from applire.services.profile.reconcile.engine import reconcile
    from applire.services.profile.reconcile.ops import RequestConfirmation

    prof = copy.deepcopy(_PROFILE)
    prof["skills"].append({"name": "Kafka", "category": "technical", "status": "confirmed"})
    answer = CHIP + " Mit Kafka habe ich wirklich nie gearbeitet."
    result = await reconcile(
        MasterProfileData.model_validate(prof), _new_info(answer), "interview",
        _Reply(denials=["Kafka"]), "de",
    )
    assert result.denials == []
    assert [o.name for o in result.ops if type(o).__name__ == "DemoteSkill"] == []
    asks = [o for o in result.ops if isinstance(o, RequestConfirmation)]
    assert [(a.context["kind"], a.context["concept"]) for a in asks] == [("denial_check", "Kafka")]


def test_the_offered_choices_never_become_grounding_text():
    """`stance._raw_grounding_text` reads the string fields only: the list key
    cannot turn Applire's choice text into testimony a second time."""
    from applire.services.profile.reconcile.stance import _raw_grounding_text

    info = _new_info(CHIP + " Danach mehr.")
    raw = _raw_grounding_text(info, "interview")
    assert raw.count("Referenzarchitekturen") == 1, "once, from the answer itself"


def test_reconcile_rule_9_names_the_profile_silence_clause_and_the_fact():
    """Prompt contract, not a wording test: the rule and the input key it
    explains must agree on the key's name."""
    from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT as P
    from applire.services.profile.reconcile.stance import OFFERED_CHOICES_KEY

    assert f'"{OFFERED_CHOICES_KEY}"' in P
    assert '"names_without_claiming"' in P
    # Wave-3 rewrite: the profile-silence clause is one entry of rule 8's
    # "Not a denial" list, stated without the two measured phrasings.
    assert "a clause saying the profile does not yet show something" in " ".join(P.split())


# ---------------------------------------------------------------------------
# 3b. Seam — the bridge against the REAL committer
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def db():
    from applire.db.session import Base
    import applire.models.application  # noqa: F401
    import applire.models.color_profile  # noqa: F401
    import applire.models.company  # noqa: F401
    import applire.models.cover_letter  # noqa: F401
    import applire.models.cv  # noqa: F401
    import applire.models.flow  # noqa: F401
    import applire.models.gap  # noqa: F401
    import applire.models.job  # noqa: F401
    import applire.models.profile  # noqa: F401
    import applire.models.session  # noqa: F401
    import applire.models.user  # noqa: F401
    import applire.models.user_settings  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


async def _bridge_turn(db, answer, offered_choices):
    from applire.services.profile.reconcile.interview_bridge import reconcile_interview_turn

    await retire_live_profiles(db)
    record = make_master_profile(profile_json=copy.deepcopy(_PROFILE))
    db.add(record)
    await db.commit()
    provider = _Reply(denials=TERMS)
    out = await reconcile_interview_turn(
        db, profile_record=record, gap="Integrationsplattform", question="Welche Erfahrung hast du?",
        answer=answer, provider=provider, session_id="s-g3", lang="de",
        offered_choices=offered_choices,
    )
    await db.commit()
    return out, provider


@pytest.mark.asyncio
async def test_bridge_a_clicked_chip_records_no_denial(db):
    from applire.services.choice_grounding import offered_choices_in_answer

    out, provider = await _bridge_turn(db, CHIP, offered_choices_in_answer(CHIP, _offered()))
    assert out.denial_recorded is False
    assert out.denied_concepts == []
    assert (out.profile_dict.get("metadata") or {}).get("denied_concepts", []) == []
    assert '"offered_choices"' in provider.prompts[0]


@pytest.mark.asyncio
async def test_bridge_without_offered_choices_is_unchanged(db):
    """The control the seam test needs: the same reply WITHOUT the fact records
    the six denials (the as-built behaviour), and the NEW INFORMATION carries
    no `offered_choices` key at all."""
    out, provider = await _bridge_turn(db, CHIP, None)
    # delivery run 3: the clause rule refuses the four whose clause holds no
    # negation; rule 9 owns the last clause's two
    kept = ["ESB", "Referenzarchitekturen"]
    assert sorted(out.denied_concepts) == sorted(kept)
    recorded = [d["concept"] for d in out.profile_dict["metadata"]["denied_concepts"]]
    assert sorted(recorded) == sorted(kept)
    assert '"offered_choices"' not in provider.prompts[0]


# ---------------------------------------------------------------------------
# 3c. Seam — session._send_message_turn hands the fact to the bridge
# ---------------------------------------------------------------------------


def _session_state(job_id, profile_id, offered):
    return {
        "mode": "targeted", "job_id": str(job_id), "gap_analysis_id": None,
        "profile_id": str(profile_id),
        "critical_gaps": ["Integrationsplattform", "Teamführung"],
        "gap_categories": {"Integrationsplattform": "C", "Teamführung": "C"},
        "gap_clusters_by_id": {
            g: {"id": g, "label": g, "gaps": [g], "jd_skills": [], "jd_context": ""}
            for g in ("Integrationsplattform", "Teamführung")
        },
        "addressed_gaps": [], "current_gap_index": 0,
        "current_question": "Welche Erfahrung hast du?",
        "current_choices": list(offered),
        "offered_choice_terms": offered,
        "messages": [{"role": "assistant", "content": "Welche Erfahrung hast du?"}],
        "questions_asked": 1, "hard_ceiling": 12, "questions_per_gap": {},
        "skipped_gaps": [], "full_gaps": [],
    }


async def _send(db, answer, offered, *, full=False):
    from applire.models.job import JobAnalysis
    from applire.models.session import InterviewSession
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult
    from applire.services.session import send_message

    await retire_live_profiles(db)
    job = JobAnalysis(
        raw_text_hash=uuid.uuid4().hex, raw_text="Head of Integration Platform.",
        role_title="Head of Integration Platform", required_skills=["Boomi"],
        nice_to_have_skills=[], keywords=[], seniority_level="Senior",
        company_culture_signals=[], language_requirement="German", jd_language="de",
    )
    profile = make_master_profile(profile_json=copy.deepcopy(_PROFILE))
    db.add_all([job, profile])
    await db.flush()
    record = InterviewSession(
        job_analysis_id=job.id, gap_analysis_id=None, profile_id=profile.id, mode="targeted",
        status="active", state=_session_state(job.id, profile.id, offered), hard_ceiling=12,
        questions_asked=1, expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    db.add(record)
    await db.commit()

    bridge = AsyncMock(return_value=InterviewTurnResult(
        profile_dict=copy.deepcopy(_PROFILE), changes=[], addressed=False,
    ))
    provider = MagicMock()
    provider.acomplete = AsyncMock(return_value="unused")
    provider.aparse_json = AsyncMock(return_value={"question": "Weiter?", "choices": None})
    with (
        patch("applire.services.session.reconcile_interview_turn", new=bridge),
        patch(
            "applire.services.session.question_generator_with_profile",
            new=AsyncMock(return_value={"question": "Weiter?", "choices": None}),
        ),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        await send_message(record.id, answer, db, provider)
    return dict(bridge.await_args.kwargs) if full else bridge.await_args.kwargs["offered_choices"]


@pytest.mark.asyncio
async def test_session_turn_passes_the_selected_chip_to_the_bridge(db):
    got = await _send(db, CHIP + " Mehr dazu gern im Gespräch.", _offered())
    assert got == [{"text": CHIP, "names_without_claiming": TERMS, "states_no_to": []}]


@pytest.mark.asyncio
async def test_session_turn_passes_nothing_for_a_typed_answer(db):
    got = await _send(db, "Mit Boomi habe ich nicht gearbeitet.", _offered())
    assert got == []


# ---------------------------------------------------------------------------
# 3d. Seam — the generator records the fact on BOTH choice branches
# ---------------------------------------------------------------------------


_GEN_PROFILE = {
    "skills": [{"name": "SAP S/4HANA", "category": "technical"}],
    "work_experience": [{
        "company": "Veltrup Diagnostik GmbH", "role": "Leiterin Labor-IT",
        "responsibilities": ["Anbindung der Labor-LIMS an SAP S/4HANA verantwortet"],
        "technologies": ["SAP S/4HANA"],
    }],
}
_GEN_CLUSTER = {"id": "c-int", "label": "Integrationsplattform", "gaps": ["Boomi"],
                "jd_skills": ["Boomi"], "jd_context": ""}
# MD-Q7 F5 (2026-11-15): a partial-level (bridge) chip's text is BUILT by code
# from its named concept + anchor; the model's own bridge text is never
# delivered (the R2-2 sentence this fixture used to carry would now be dropped).
_GEN_CHIP = "Zu Boomi bei Leiterin Labor-IT:"


def _gen_state():
    return {
        "mode": "targeted", "critical_gaps": ["c-int"], "current_gap_index": 0,
        "gap_clusters_by_id": {"c-int": _GEN_CLUSTER}, "messages": [],
    }


def _gen_provider():
    provider = AsyncMock()
    provider.aparse_json.return_value = {
        "question": "Welche Integrationsplattform hast du betrieben?",
        "choices": [{"text": "", "level": "partial", "denied_terms": ["Boomi"],
                     "concept": "Boomi", "anchor": "Leiterin Labor-IT"}],
    }
    return provider


@pytest.mark.asyncio
async def test_mode_a_records_the_delivered_choice_and_its_declaration():
    from applire.services import interview_graph as g

    state = _gen_state()
    with patch.object(g, "_review_question_language", new=AsyncMock(side_effect=lambda d, *a, **k: d)):
        out = await g.question_generator_with_profile(
            state, _GEN_PROFILE, _gen_provider(), gap_category="C", lang="de"
        )
    assert out["choices"] == [_GEN_CHIP], "the API contract stays list[str]"
    assert state["offered_choice_terms"] == {
        _GEN_CHIP: {"level": "partial", "names_without_claiming": ["Boomi"], "ask": None,
                    "concept": "Boomi"}  # MD-Q11 F8: an opening keeps its concept
    }


@pytest.mark.asyncio
async def test_the_transfer_probe_branch_records_it_too():
    from applire.services import interview_graph as g

    state = _gen_state()
    with patch.object(g, "_review_question_language", new=AsyncMock(side_effect=lambda d, *a, **k: d)):
        out = await g.question_generator_with_profile(
            state, _GEN_PROFILE, _gen_provider(), gap_category="C", lang="de",
            follow_up_hint="Boomi", denial_probe=True,
        )
    assert out["choices"] == [_GEN_CHIP]
    assert state["offered_choice_terms"][_GEN_CHIP]["names_without_claiming"] == ["Boomi"]


# ---------------------------------------------------------------------------
# UAT-2b/2c — the turn response carries the asks and the lead-in list
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_turn_response_carries_the_asks_and_the_unmentioned_list(db):
    """The generator records the delivered choices with their asks and the
    producer's literal list; ``send_message`` returns them index-aligned with
    ``choices`` (additive fields, ADR-095)."""
    from applire.models.job import JobAnalysis
    from applire.models.session import InterviewSession
    from applire.services.choice_grounding import record_offered_choices
    from applire.services.profile.reconcile.interview_bridge import InterviewTurnResult
    from applire.services.session import send_message

    bridge_text = "Bei der Labor-IT habe ich die Anbindung auch über Boomi geplant."
    plain_text = "Ich habe die Labor-IT mit sechs Mitarbeitenden geleitet."
    drafted = [
        {"text": bridge_text, "ask": "Hast du die Anbindung auch über Boomi geplant?", "level": "partial"},
        {"text": plain_text, "level": "direct"},
    ]

    async def generator(state, *args, **kwargs):
        record_offered_choices(state, drafted, [bridge_text, plain_text], unmentioned=["Boomi"])
        return {"question": "Weiter?", "choices": [bridge_text, plain_text]}

    await retire_live_profiles(db)
    job = JobAnalysis(
        raw_text_hash=uuid.uuid4().hex, raw_text="Head of Integration Platform.",
        role_title="Head of Integration Platform", required_skills=["Boomi"],
        nice_to_have_skills=[], keywords=[], seniority_level="Senior",
        company_culture_signals=[], language_requirement="German", jd_language="de",
    )
    profile = make_master_profile(profile_json=copy.deepcopy(_PROFILE))
    db.add_all([job, profile])
    await db.flush()
    record = InterviewSession(
        job_analysis_id=job.id, gap_analysis_id=None, profile_id=profile.id, mode="targeted",
        status="active", state=_session_state(job.id, profile.id, _offered()), hard_ceiling=12,
        questions_asked=1, expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    db.add(record)
    await db.commit()
    bridge = AsyncMock(return_value=InterviewTurnResult(
        profile_dict=copy.deepcopy(_PROFILE), changes=[], addressed=True,
    ))
    provider = MagicMock()
    provider.acomplete = AsyncMock(return_value="unused")
    with (
        patch("applire.services.session.reconcile_interview_turn", new=bridge),
        patch("applire.services.session.question_generator_with_profile", new=AsyncMock(side_effect=generator)),
        patch("applire.services.session.analyze_gaps", new=AsyncMock()),
    ):
        out = await send_message(record.id, "Ich habe eine Integrationsplattform aufgebaut.", db, provider)
    assert out.choices == [bridge_text, plain_text]
    assert out.choice_asks == ["Hast du die Anbindung auch über Boomi geplant?", None]
    assert out.choice_unmentioned == ["Boomi"]
    dumped = out.model_dump()
    assert "choice_asks" in dumped and "choice_unmentioned" in dumped, "MCP returns model_dump"
