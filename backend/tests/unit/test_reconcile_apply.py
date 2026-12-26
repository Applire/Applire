# Copyright (C) 2024-2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""ADR-046 — deterministic applier acceptance + edge tests."""
from __future__ import annotations

from datetime import date

import pytest

from applire.schemas.profile import (
    Certification,
    EducationEntry,
    Language,
    MasterProfileData,
    Publication,
    Skill,
    WorkEntry,
)
from applire.services.profile.reconcile.apply import ApplyResult, apply_ops
from applire.services.profile.reconcile.ops import (
    AddBullets,
    FlagConflict,
    RequestConfirmation,
    SetField,
    SetPersonalInfo,
    SetSummary,
    UpsertCertification,
    UpsertEducation,
    UpsertLanguage,
    UpsertProject,
    UpsertPublication,
    UpsertSkill,
    UpsertVolunteer,
    UpsertWork,
)

SOURCE = "cv_upload"


def _profile_with_education(institution: str, degree: str) -> MasterProfileData:
    return MasterProfileData(education=[EducationEntry(institution=institution, degree=degree)])


def _profile_with_certification(name: str) -> MasterProfileData:
    return MasterProfileData(certifications=[Certification(name=name)])


def _profile_with_language(language: str) -> MasterProfileData:
    return MasterProfileData(languages=[Language(language=language)])


def _profile_with_work(company: str, role: str, start_date: str | None) -> MasterProfileData:
    return MasterProfileData(
        work_experience=[WorkEntry(company=company, role=role, start_date=start_date)]
    )


def _profile_with_publication(title: str) -> MasterProfileData:
    return MasterProfileData(publications=[Publication(title=title)])


# ── Acceptance fixtures ───────────────────────────────────────────────────────


def test_synonym_role_fold():
    work = WorkEntry(company="Applire", role="Founder & Lead Developer")
    profile = MasterProfileData(work_experience=[work])

    ops = [UpsertWork(ref="w1", target=work.id, company="applire", role="Owner")]
    result = apply_ops(profile, ops, SOURCE)

    assert isinstance(result, ApplyResult)
    assert len(result.profile.work_experience) == 1
    entry = result.profile.work_experience[0]
    assert "Owner" in entry.role_aliases
    # original role preserved (non-empty role never overwritten)
    assert entry.role == "Founder & Lead Developer"
    # company not overwritten by lowercase variant
    assert entry.company == "Applire"
    assert any(c.action == "merged" for c in result.changes)


def test_project_under_position():
    work = WorkEntry(company="NordPharm", role="Associate Director")
    profile = MasterProfileData(work_experience=[work])

    ops = [
        UpsertProject(
            ref="p1",
            target=None,
            name="QC LIMS",
            parent=work.id,
            role="Solution Architect",
        ),
        AddBullets(target="p1", achievements=["Led LIMS validation"]),
    ]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.profile.work_experience) == 1
    assert len(result.profile.projects) == 1
    proj = result.profile.projects[0]
    assert proj.associated_experience == work.id
    assert proj.role == "Solution Architect"
    assert "Led LIMS validation" in proj.achievements


def test_de_en_employer_semantic_match():
    work = WorkEntry(company="Laborverbund")
    profile = MasterProfileData(work_experience=[work])

    ops = [
        UpsertWork(
            ref="w1",
            target=work.id,
            company="Southern lab network",
            role="IT Qualitätsbeauftragter",
        )
    ]
    result = apply_ops(profile, ops, SOURCE)

    # applier trusts the LLM-chosen target — no new entry
    assert len(result.profile.work_experience) == 1
    entry = result.profile.work_experience[0]
    # company was empty? no — it's "Laborverbund", so not overwritten
    assert entry.company == "Laborverbund"
    # role was empty, so the incoming role fills it
    assert entry.role == "IT Qualitätsbeauftragter"


def test_undated_bullets_at_known_employer():
    work = WorkEntry(company="NordPharm", role="Engineer")
    profile = MasterProfileData(work_experience=[work])

    ops = [AddBullets(target=work.id, responsibilities=["Mentored juniors"])]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.profile.work_experience) == 1
    entry = result.profile.work_experience[0]
    assert entry.responsibilities.count("Mentored juniors") == 1


# ── Edge tests ────────────────────────────────────────────────────────────────


def test_local_ref_project_parent():
    profile = MasterProfileData()
    ops = [
        UpsertWork(ref="w1", target=None, company="Acme", role="Dev"),
        UpsertProject(ref="p1", target=None, name="Migration", parent="w1"),
    ]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.profile.work_experience) == 1
    assert len(result.profile.projects) == 1
    new_work_id = result.profile.work_experience[0].id
    assert result.profile.projects[0].associated_experience == new_work_id


def test_standalone_project_parent_none():
    profile = MasterProfileData()
    ops = [UpsertProject(ref="p1", target=None, name="OSS Tool", parent=None)]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.projects[0].associated_experience is None


def test_bullet_dedup_case_insensitive():
    work = WorkEntry(company="Acme", role="Dev", responsibilities=["Built API"])
    profile = MasterProfileData(work_experience=[work])
    ops = [
        AddBullets(target=work.id, responsibilities=["built api", "Built API", "New thing"])
    ]
    result = apply_ops(profile, ops, SOURCE)
    resp = result.profile.work_experience[0].responsibilities
    assert resp.count("Built API") == 1
    assert "built api" not in resp
    assert "New thing" in resp


def test_set_field_fills_empty_end_date():
    work = WorkEntry(company="Acme", role="Dev", end_date=None)
    profile = MasterProfileData(work_experience=[work])
    ops = [SetField(target=work.id, field="end_date", value="2021-06")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.work_experience[0].end_date == "2021-06"
    assert any(c.action == "updated" for c in result.changes)


def test_set_field_ignored_on_non_empty():
    work = WorkEntry(company="Acme", role="Dev", end_date="2019")
    profile = MasterProfileData(work_experience=[work])
    ops = [SetField(target=work.id, field="end_date", value="2021")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.work_experience[0].end_date == "2019"
    assert not any(c.action == "updated" and c.field == "end_date" for c in result.changes)


def test_flag_conflict_no_mutation():
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [
        FlagConflict(target=work.id, field="company", existing="Acme", incoming="Acme Corp")
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.conflicts) == 1
    c = result.conflicts[0]
    assert c.existing_value == "Acme"
    assert c.incoming_value == "Acme Corp"
    assert c.source == SOURCE
    # entity unchanged
    assert result.profile.work_experience[0].company == "Acme"


def test_flag_conflict_absent_side_is_not_a_conflict():
    # Bug 1 regression — absence is not a conflict. A flag_conflict where one
    # side is None/empty must NOT surface as a disputed value (the bogus
    # `team_size: '6' vs 'None'` finding). The value should simply be filled.
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [
        FlagConflict(target=work.id, field="team_size", existing="6", incoming=None),
        FlagConflict(target=work.id, field="team_size", existing=None, incoming="6"),
        FlagConflict(target=work.id, field="team_size", existing="6", incoming=""),
        FlagConflict(target=work.id, field="team_size", existing=[], incoming="x"),
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert result.conflicts == []


def test_flag_conflict_equal_values_is_not_a_conflict():
    # Bug 1 regression — identical values (case/whitespace-insensitive) are not
    # a dispute; only genuinely-differing both-sides values are.
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [FlagConflict(target=work.id, field="company", existing="Acme", incoming=" acme ")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.conflicts == []


def test_flag_conflict_both_sides_differ_still_recorded():
    # Bug 1 regression — the genuine both-present-and-differ case is preserved.
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [
        FlagConflict(target=work.id, field="company", existing="Acme", incoming="Globex")
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.conflicts) == 1
    assert result.conflicts[0].existing_value == "Acme"
    assert result.conflicts[0].incoming_value == "Globex"


# ── #218 — a bullet-level contradiction is visible state, not a silent winner ──
# Two CVs of the same role state the same achievement with different figures.
# Neither is a scalar field, so nothing in the profile is overwritten: one
# variant simply wins (exact-string dedup keeps both, or the model omits one)
# and the candidate never learns the vault holds a stale number. ADR-061: the
# loss becomes visible state. ADR-062 clause 1: whether two bullets contradict
# is a JUDGEMENT and belongs to the reconciler model — the applier only routes
# the verdict it is handed onto the existing conflict channel.

_BULLET_OLD = "Reduced processing time by 60% for individualized cell therapies"
_BULLET_NEW = "Reduced processing time by 80% for individualized cell therapies"


def test_a_bullet_level_contradiction_is_parked_as_a_conflict():
    work = WorkEntry(company="Acme", role="Dev", achievements=[_BULLET_OLD])
    profile = MasterProfileData(work_experience=[work])
    ops = [
        FlagConflict(
            target=work.id,
            field="achievements",
            existing=_BULLET_OLD,
            incoming=_BULLET_NEW,
        )
    ]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.conflicts) == 1
    conflict = result.conflicts[0]
    assert conflict.section == "work_experience"
    assert conflict.field == "achievements"
    assert conflict.existing_value == _BULLET_OLD
    assert conflict.incoming_value == _BULLET_NEW
    assert conflict.source == SOURCE
    # The applier never decides a contested bullet — the stored list is untouched.
    assert result.profile.work_experience[0].achievements == [_BULLET_OLD]
    assert not [c for c in result.changes if c.field == "achievements"]


def test_a_bullet_conflict_names_the_entity_it_belongs_to():
    """Section + field alone cannot address a bullet: ``work_experience`` /
    ``achievements`` is true of every role. Without the entity id the resolution
    endpoint has no way to find the right list, so the conflict would surface and
    then resolve into nothing."""
    other = WorkEntry(company="Globex", role="Dev", achievements=[_BULLET_OLD])
    work = WorkEntry(company="Acme", role="Dev", achievements=[_BULLET_OLD])
    profile = MasterProfileData(work_experience=[other, work])
    ops = [
        FlagConflict(
            target=work.id,
            field="achievements",
            existing=_BULLET_OLD,
            incoming=_BULLET_NEW,
        )
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert result.conflicts[0].entity_id == work.id


def test_a_scalar_conflict_also_names_its_entity():
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [
        FlagConflict(target=work.id, field="company", existing="Acme", incoming="Globex")
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert result.conflicts[0].entity_id == work.id


def test_a_profile_level_conflict_has_no_entity_id():
    profile = MasterProfileData()
    profile.professional_summary.de = "Erfahrener Entwickler."
    result = apply_ops(profile, [SetSummary(lang="de", text="Senior Engineer.")], SOURCE)
    assert result.conflicts[0].entity_id is None


def test_a_reworded_bullet_with_no_changed_claim_is_not_a_conflict():
    """The existing absence/equality guards hold for a bullet field too — a
    verbatim restatement (case/whitespace) is not a dispute."""
    work = WorkEntry(company="Acme", role="Dev", achievements=[_BULLET_OLD])
    profile = MasterProfileData(work_experience=[work])
    ops = [
        FlagConflict(
            target=work.id,
            field="achievements",
            existing=_BULLET_OLD,
            incoming=f"  {_BULLET_OLD.upper()}  ",
        ),
        FlagConflict(
            target=work.id, field="achievements", existing=_BULLET_OLD, incoming=""
        ),
        FlagConflict(
            target=work.id, field="achievements", existing=None, incoming=_BULLET_NEW
        ),
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert result.conflicts == []


def test_request_confirmation_collected():
    profile = MasterProfileData()
    ops = [RequestConfirmation(question="Same employer?", options=["yes", "no"])]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.pending_confirmations) == 1
    assert result.pending_confirmations[0].question == "Same employer?"


def test_input_profile_not_mutated():
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [AddBullets(target=work.id, responsibilities=["New bullet"])]
    result = apply_ops(profile, ops, SOURCE)

    # input untouched
    assert profile.work_experience[0].responsibilities == []
    # returned is a distinct object
    assert result.profile is not profile
    assert result.profile.work_experience[0].responsibilities == ["New bullet"]


def test_unknown_ref_skipped_no_crash():
    profile = MasterProfileData()
    ops = [
        AddBullets(target="does-not-exist", responsibilities=["x"]),
        SetField(target="ghost", field="end_date", value="2020"),
        UpsertProject(ref="p1", target=None, name="P", parent="ghost-work"),
    ]
    result = apply_ops(profile, ops, SOURCE)
    # nothing for the bullets / setfield, project created with parent=None
    assert len(result.profile.projects) == 1
    assert result.profile.projects[0].associated_experience is None


def test_upsert_skill_unions_evidence_but_declared_proficiency_is_a_ceiling():
    """ADR-061 clause 5 (#304/#317): renamed from
    test_upsert_skill_unions_evidence_and_keeps_higher_proficiency — a higher
    incoming proficiency for an already-declared skill no longer wins. The
    existing declared tier is the strongest evidence available and is never
    raised by a later write (this merge path is exactly how #304's "SAP
    (Anwender)" ratchet would recur on a second import even after the
    enrichment-service fix)."""
    work = WorkEntry(company="Acme", role="Dev")
    existing = Skill(name="Python", proficiency="intermediate", experience_refs=["old-ref"])
    profile = MasterProfileData(work_experience=[work], skills=[existing])

    ops = [UpsertSkill(name="python", proficiency="expert", evidence=[work.id])]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.profile.skills) == 1
    sk = result.profile.skills[0]
    assert sk.proficiency == "intermediate"  # declared ceiling — not raised
    assert "old-ref" in sk.experience_refs
    assert work.id in sk.experience_refs


def test_upsert_skill_never_touches_an_already_declared_proficiency():
    """ADR-061 clause 5: this merge no longer 'floors' (never lowers) an
    existing value — it never writes it at all once it is a recognised,
    already-declared tier, in either direction."""
    existing = Skill(name="Python", proficiency="expert")
    profile = MasterProfileData(skills=[existing])
    ops = [UpsertSkill(name="Python", proficiency="basic")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.skills[0].proficiency == "expert"


def test_upsert_skill_fills_an_unrecognised_existing_proficiency():
    """ADR-061 clause 5's gap-filling half: when the existing value carries no
    recognised declared tier at all, the incoming value may fill it — this is
    the "unknown-value rank-1 default" site named in #317; the old code
    treated an unrecognised existing value as at-least-intermediate."""
    from applire.services.profile.reconcile.apply import _merge_declared_proficiency

    assert _merge_declared_proficiency("not-a-real-tier", "expert") == "expert"


def test_sap_anwender_survives_a_second_import_end_to_end():
    """ADR-061 clause 5 (#304/#317, PO follow-up 2026-07-27) — the #304 shape,
    through BOTH layers: the Skill schema normalizes the German declaration
    "Anwender" to "basic" at construction (schemas/profile.py
    _PROFICIENCY_ALIASES), and this module's ceiling merge then refuses to
    raise it even when a second import proposes "expert" for the same skill —
    exactly the "next import" scenario #317's issue named."""
    existing = Skill(name="SAP", proficiency="Anwender", experience_refs=["Weberit"])
    assert existing.proficiency == "basic"  # schema-level German alias
    profile = MasterProfileData(skills=[existing])

    # A second import's op — e.g. the LLM path over-reading "SAP" without the
    # qualifier attached to the token this time.
    ops = [UpsertSkill(name="SAP", proficiency="expert", evidence=[])]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.profile.skills) == 1
    assert result.profile.skills[0].proficiency == "basic"  # declared ceiling — not raised


def test_upsert_skill_new():
    profile = MasterProfileData()
    ops = [UpsertSkill(name="Rust", category="technical", proficiency="advanced")]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.profile.skills) == 1
    assert result.profile.skills[0].name == "Rust"
    assert any(c.action == "added" and c.section == "skills" for c in result.changes)


def test_upsert_skill_freetext_category_does_not_crash():
    """A real-LLM trace emitted category='Cloud Platforms' (not a valid Literal).
    apply_ops must not crash; the category defaults to 'technical'."""
    profile = MasterProfileData()
    ops = [UpsertSkill(name="Azure", category="Cloud Platforms")]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.profile.skills) == 1
    assert result.profile.skills[0].name == "Azure"


# ── #172: near-duplicate skill merge on import ────────────────────────────────


def test_upsert_skill_near_dupe_merges_and_keeps_more_specific_name():
    """Incoming 'Team Leadership and Mentorship' strictly contains existing
    'Team Leadership' → merge (no second skill); the more-specific name wins;
    refs union. ADR-061 clause 5 (#317): the existing declared proficiency is
    a ceiling and is NOT raised by the incoming value, even on a name-merge."""
    work = WorkEntry(company="Acme", role="Lead")
    existing = Skill(name="Team Leadership", proficiency="intermediate",
                     experience_refs=["ref-old"])
    profile = MasterProfileData(work_experience=[work], skills=[existing])
    ops = [UpsertSkill(name="Team Leadership and Mentorship", proficiency="advanced",
                       evidence=[work.id])]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.profile.skills) == 1
    sk = result.profile.skills[0]
    assert sk.name == "Team Leadership and Mentorship"
    assert sk.proficiency == "intermediate"  # declared ceiling — not raised
    assert set(sk.experience_refs) == {"ref-old", work.id}


def test_upsert_skill_near_dupe_keeps_existing_when_incoming_is_less_specific():
    """Incoming 'Team Leadership' is a subset of existing 'Team Leadership and
    Mentorship' → merge but keep the existing (more specific) name. ADR-061
    clause 5: the existing declared "advanced" is a ceiling — the incoming
    "expert" does not raise it."""
    existing = Skill(name="Team Leadership and Mentorship", proficiency="advanced")
    profile = MasterProfileData(skills=[existing])
    ops = [UpsertSkill(name="Team Leadership", proficiency="expert")]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.profile.skills) == 1
    sk = result.profile.skills[0]
    assert sk.name == "Team Leadership and Mentorship"
    assert sk.proficiency == "advanced"  # declared ceiling — not raised


# ── RULING P2-1 (2026-09-11): `UpsertSkill.last_used` is gone ────────────────
#
# #602/#620's three tests pinned a merge that carried a stated last-used date
# from the op onto the vault skill. Step 2b of the M-5 walk-through
# (`o3/prompt-health.md` §2 / §5.8 row 8b) traced every consumer of
# `Skill.last_used` and found none, and the reconcile prompt never asked for
# the field, so the op is removed. `schemas.profile.Skill.last_used` stays —
# three extraction prompts still populate it on the CV-ingestion doors.


def test_upsert_skill_no_longer_carries_last_used():
    """The field is gone from the op, and a model that emits it anyway is not
    rejected over it — pydantic's default `extra="ignore"` drops the key, so a
    stale emission costs the op nothing (the same failure direction every guard
    in this module takes)."""
    assert "last_used" not in UpsertSkill.model_fields
    op = UpsertSkill(name="Rust", last_used="2024-06")
    assert not hasattr(op, "last_used")
    profile = MasterProfileData()
    result = apply_ops(profile, [op], SOURCE)
    assert result.profile.skills[0].name == "Rust"
    assert result.profile.skills[0].last_used is None


def test_an_existing_skills_last_used_survives_a_merge_untouched():
    """The vault field is not erased by a merge — the applier simply no longer
    has a channel that could write it."""
    existing = Skill(name="Python", last_used=date(2024, 1, 1))
    profile = MasterProfileData(skills=[existing])
    result = apply_ops(profile, [UpsertSkill(name="Python")], SOURCE)
    assert result.profile.skills[0].last_used == date(2024, 1, 1)


def test_upsert_skill_compound_over_two_atoms_asks_confirmation():
    """A compound incoming skill that relates to MULTIPLE existing atoms by
    single-token containment must NOT silently merge — it emits a
    RequestConfirmation and leaves the atoms intact."""
    profile = MasterProfileData(skills=[Skill(name="Docker"), Skill(name="Kubernetes")])
    ops = [UpsertSkill(name="Docker & Kubernetes", proficiency="advanced")]
    result = apply_ops(profile, ops, SOURCE)

    # No silent merge: the two atoms are untouched, no compound appended.
    names = {s.name for s in result.profile.skills}
    assert names == {"Docker", "Kubernetes"}
    assert len(result.pending_confirmations) == 1
    conf = result.pending_confirmations[0]
    assert "Docker" in conf.question and "Kubernetes" in conf.question
    assert conf.options  # the user is offered distinct one-tap answers


def test_upsert_skill_single_token_containment_asks_confirmation_no_rename():
    """'Docker' existing + incoming 'Docker & Kubernetes' relate ONLY by
    single-token containment → confirmation, and the existing 'Docker' is NEVER
    renamed into the compound (that was the fabrication bug, #172)."""
    profile = MasterProfileData(skills=[Skill(name="Docker", proficiency="advanced")])
    ops = [UpsertSkill(name="Docker & Kubernetes", proficiency="expert")]
    result = apply_ops(profile, ops, SOURCE)

    names = {s.name for s in result.profile.skills}
    assert names == {"Docker"}  # unchanged: no rename, no compound appended
    assert result.profile.skills[0].proficiency == "advanced"  # untouched
    assert len(result.pending_confirmations) == 1
    conf = result.pending_confirmations[0]
    assert "Docker & Kubernetes" in conf.question
    assert conf.context.get("incoming_skill") == "Docker & Kubernetes"


def test_upsert_skill_react_native_not_merged_into_react():
    """'React' existing + incoming 'React Native' must NOT merge — both survive as
    distinct skills and the user is asked to confirm (#172 strict predicate)."""
    profile = MasterProfileData(skills=[Skill(name="React", proficiency="advanced")])
    ops = [UpsertSkill(name="React Native", category="technical",
                       proficiency="intermediate")]
    result = apply_ops(profile, ops, SOURCE)

    # The existing skill is untouched; nothing silently collapsed.
    assert {s.name for s in result.profile.skills} == {"React"}
    assert result.profile.skills[0].name == "React"
    assert len(result.pending_confirmations) == 1
    conf = result.pending_confirmations[0]
    # Context must carry everything needed to act on the answer later.
    assert conf.context.get("incoming_skill") == "React Native"
    assert conf.context.get("category") == "technical"
    assert conf.context.get("proficiency") == "intermediate"


@pytest.mark.parametrize("existing,incoming", [
    ("AWS", "AWS Lambda"),
    ("Spring", "Spring Boot"),
    ("Vue", "Vue Router"),
    ("Excel", "Excel VBA"),
])
def test_upsert_skill_single_token_containment_pairs_ask_confirmation(existing, incoming):
    """Every bare single-token containment pair defers to a confirmation instead of
    silently merging or renaming."""
    profile = MasterProfileData(skills=[Skill(name=existing)])
    ops = [UpsertSkill(name=incoming)]
    result = apply_ops(profile, ops, SOURCE)

    assert {s.name for s in result.profile.skills} == {existing}
    assert len(result.pending_confirmations) == 1
    assert result.pending_confirmations[0].context.get("incoming_skill") == incoming


def test_upsert_skill_distinct_skill_still_appends():
    """'JavaScript' must not merge into 'Java' — token-level distinctness holds."""
    profile = MasterProfileData(skills=[Skill(name="Java")])
    ops = [UpsertSkill(name="JavaScript")]
    result = apply_ops(profile, ops, SOURCE)
    assert {s.name for s in result.profile.skills} == {"Java", "JavaScript"}
    assert result.pending_confirmations == []
    assert result.profile.skills[0].category == "technical"


def test_upsert_skill_evidence_resolved_via_ref():
    profile = MasterProfileData()
    ops = [
        UpsertWork(ref="w1", target=None, company="Acme", role="Dev"),
        UpsertSkill(name="Go", evidence=["w1"]),
    ]
    result = apply_ops(profile, ops, SOURCE)
    new_id = result.profile.work_experience[0].id
    assert result.profile.skills[0].experience_refs == [new_id]


def test_upsert_volunteer():
    profile = MasterProfileData()
    ops = [
        UpsertVolunteer(
            ref="v1", target=None, organization="Relief Association", role="Helper", cause="Health"
        )
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.profile.volunteer_activities) == 1
    v = result.profile.volunteer_activities[0]
    assert v.organization == "Relief Association"
    assert v.cause == "Health"


def test_project_parent_volunteer_links_via_id():
    # ADR-044/046: a project may hang off a volunteer role. VolunteerActivity now
    # carries an `id`, so the project stores a back-reference to its volunteer parent.
    vol_ref = "v1"
    profile = MasterProfileData()
    ops = [
        UpsertVolunteer(ref=vol_ref, target=None, organization="NGO", role="Vol"),
        UpsertProject(ref="p1", target=None, name="Outreach", parent=vol_ref),
    ]
    result = apply_ops(profile, ops, SOURCE)
    vol = result.profile.volunteer_activities[0]
    assert vol.id
    assert result.profile.projects[0].associated_experience == vol.id


def test_upsert_certification_dedup():
    profile = MasterProfileData()
    ops = [
        UpsertCertification(name="AWS SAA"),
        UpsertCertification(name="aws saa"),  # case-insensitive dup
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.profile.certifications) == 1


def test_upsert_language_dedup():
    profile = MasterProfileData()
    ops = [
        UpsertLanguage(language="German", level="C2"),
        UpsertLanguage(language="german"),
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.profile.languages) == 1


def test_upsert_education_dedup():
    profile = MasterProfileData()
    ops = [
        UpsertEducation(institution="TUM", degree="BSc", field="CS"),
        UpsertEducation(institution="tum", degree="bsc"),
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.profile.education) == 1


def test_upsert_education_near_dupe_merges_and_fills_dates():
    """#177: 'Diplom ×3' — spelling variants of one institution must not stack."""
    profile = _profile_with_education("Konrad-Mertens-Universität Talheim", "Diplom Informatik")
    ops = [UpsertEducation(institution="Universität Talheim", degree="Diplom Informatik",
                           start_date="1998-10", end_date="2004-03")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.education) == 1
    assert result.profile.education[0].start_date == "1998-10"   # empty field filled
    assert not result.pending_confirmations
    # #177 review (finding 1): a merge that actually filled fields must leave an
    # audit trail — exactly one merged FieldChange, not silence.
    merged = [c for c in result.changes if c.action == "merged"]
    assert len(merged) == 1
    assert merged[0].section == "education"


def test_upsert_education_ambiguous_asks_instead_of_appending():
    profile = _profile_with_education("Universität Talheim", "Diplom Informatik")
    ops = [UpsertEducation(institution="Universität Talheim", degree="Diplom")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.education) == 1                    # not appended
    # ADR-110 cl. 8 (#889): one candidate at this school — asked as a degree dispute.
    assert [(c.section, c.field, c.incoming_value) for c in result.conflicts] == [("education", "degree", "Diplom")]


def test_upsert_education_with_two_candidates_asks_which_one():
    profile = _profile_with_education("Universität Talheim", "Diplom Informatik")
    profile.education.append(EducationEntry(institution="Universität Talheim", degree="Master Informatik"))
    result = apply_ops(profile, [UpsertEducation(institution="Universität Talheim", degree="Zertifikat")], source="test")
    assert len(result.profile.education) == 2 and result.conflicts == []
    assert result.pending_confirmations[0].context["section"] == "education"


def test_upsert_certification_near_dupe_merges():
    profile = _profile_with_certification("AWS Certified Solutions Architect")
    ops = [UpsertCertification(name="AWS Certified Solutions Architect – Associate",
                               issuing_organization="AWS")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.certifications) == 1
    assert result.profile.certifications[0].issuing_organization == "AWS"
    # #177 review (finding 1): merge-with-fill leaves exactly one merged change.
    merged = [c for c in result.changes if c.action == "merged"]
    assert len(merged) == 1
    assert merged[0].section == "certifications"


def test_upsert_certification_pure_dupe_near_match_no_fill_is_silent():
    """#177 review (finding 1): a near-dupe MATCH where the incoming op carries
    nothing new to fill must NOT leave a change record (unlike a real merge)."""
    profile = _profile_with_certification("AWS Certified Solutions Architect")
    ops = [UpsertCertification(name="AWS Certified Solutions Architect – Associate")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.certifications) == 1
    assert result.changes == []


def test_upsert_language_variant_auto_merges():
    profile = _profile_with_language("German")
    ops = [UpsertLanguage(language="German (Native)", level="native")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.languages) == 1
    assert result.profile.languages[0].level == "native"
    merged = [c for c in result.changes if c.action == "merged"]
    assert len(merged) == 1
    assert merged[0].section == "languages"


def test_upsert_publication_appends_and_dedupes():
    profile = _profile_with_publication("Model-based Testing of Embedded Systems")
    ops = [UpsertPublication(title="Model-Based Testing of Embedded Systems", venue="ETFA 2019")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.publications) == 1
    assert result.profile.publications[0].venue == "ETFA 2019"   # empty filled
    merged = [c for c in result.changes if c.action == "merged"]
    assert len(merged) == 1
    assert merged[0].section == "publications"


def test_publication_partial_date_keeps_source_precision():
    # ADR-013 amended 2026-10-20 (783:L65): never padded to 1 January.
    p = Publication(title="T", published_date="2019")
    assert p.published_date == "2019"


# ── #177 review (finding 4): raw op date strings must be coerced before fill ──


def test_upsert_certification_match_fill_coerces_partial_date():
    """A near-dupe MATCH that fills date_obtained with a partial 'YYYY' string
    lands normalised at source precision (783:L65), and the profile round-trips."""
    profile = _profile_with_certification("AWS Certified Solutions Architect")
    ops = [UpsertCertification(name="AWS Certified Solutions Architect – Associate",
                               date_obtained="2019")]
    result = apply_ops(profile, ops, source="test")
    entry = result.profile.certifications[0]
    assert entry.date_obtained == "2019"
    _roundtrips(result.profile)


def test_upsert_certification_match_fill_unparseable_date_fills_nothing():
    """An unparseable date string ('Q2 2019') must not corrupt the field — it
    stays None (nothing filled), and the profile still loads cleanly."""
    profile = _profile_with_certification("AWS Certified Solutions Architect")
    ops = [UpsertCertification(name="AWS Certified Solutions Architect – Associate",
                               date_obtained="Q2 2019")]
    result = apply_ops(profile, ops, source="test")
    entry = result.profile.certifications[0]
    assert entry.date_obtained is None
    assert result.changes == []  # nothing was actually filled
    _roundtrips(result.profile)


# ── #239: cross-language / symbol / cognate-stem certification dupes ─────────
# Founder-acceptance F6: a two-source import (CV PDF + LinkedIn PDF) produced
# three EN/DE or symbol/morphological duplicate pairs that the lexical-only
# near-dupe machinery let through as silent new entries (no confirmation ever
# — worse than AMBIGUOUS).


def test_upsert_certification_cross_language_pair_merges():
    """'Expert for Computersystemvalidation' (EN) / 'Experte für
    Computervalidierung' (DE) — disjoint token sets under skill_tokens alone,
    must merge via the certifications-only cross-language fold."""
    profile = _profile_with_certification("Expert for Computersystemvalidation")
    ops = [UpsertCertification(name="Experte für Computervalidierung")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.certifications) == 1
    assert not result.pending_confirmations


def test_upsert_certification_symbol_variant_merges():
    """'ITIL Foundation Level' / 'ITIL® Foundation' — the ® fuses onto the
    adjacent token ('itil®'), pushing the pair below the near-dupe threshold
    unless the trademark symbol is stripped first."""
    profile = _profile_with_certification("ITIL Foundation Level")
    ops = [UpsertCertification(name="ITIL® Foundation")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.certifications) == 1
    assert not result.pending_confirmations


def test_upsert_certification_cognate_stem_variant_merges():
    """'...Software Architect...' / '...Software Architecture...' — a Jaccard
    overlap of 0.71, just under the 0.75 near-dupe threshold, resolved by
    folding the architect/architecture cognate stem."""
    profile = _profile_with_certification(
        "Certified Professional Software Architect Foundation Level"
    )
    ops = [UpsertCertification(
        name="Certified Professional for Software Architecture Foundation Level"
    )]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.certifications) == 1
    assert not result.pending_confirmations


def test_upsert_certification_credential_id_matches_despite_different_names():
    """Same credential_id is a definitive identity anchor — matches even when
    the two sides used completely different display names for it."""
    profile = MasterProfileData(certifications=[
        Certification(name="ITIL Foundation", credential_id="GR123456789")
    ])
    ops = [UpsertCertification(name="Information Technology Infrastructure Library",
                               credential_id="gr123456789")]  # case-insensitive match
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.certifications) == 1
    assert not result.pending_confirmations


def test_upsert_certification_same_issuer_different_cert_does_not_merge():
    """Two genuinely different AWS certifications from the same issuer must
    NOT merge just because the issuer matches (#239 negative case)."""
    profile = MasterProfileData(certifications=[
        Certification(name="AWS Certified Solutions Architect",
                      issuing_organization="Amazon Web Services")
    ])
    ops = [UpsertCertification(name="AWS Certified Developer",
                               issuing_organization="Amazon Web Services")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.certifications) == 2


def test_upsert_certification_itil_foundation_vs_expert_does_not_merge():
    """'ITIL Foundation' and 'ITIL Expert' are different certification levels
    — must not merge (#239 negative case)."""
    profile = _profile_with_certification("ITIL Foundation")
    ops = [UpsertCertification(name="ITIL Expert")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.certifications) == 2


def test_upsert_certification_weak_similarity_asks_instead_of_appending():
    """A bare single-token containment on the folded names, with no shared
    issuer to confirm identity either way, must ask rather than silently
    decide (#239 direction 3: prefer AMBIGUOUS over silent merge AND over
    silent append)."""
    profile = _profile_with_certification("AWS")
    ops = [UpsertCertification(name="AWS Certified Developer")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.certifications) == 1          # not appended
    assert len(result.pending_confirmations) == 1
    assert result.pending_confirmations[0].context["section"] == "certifications"


def test_upsert_publication_match_fill_coerces_partial_date():
    profile = _profile_with_publication("Model-based Testing of Embedded Systems")
    ops = [UpsertPublication(title="Model-Based Testing of Embedded Systems",
                             published_date="2019")]
    result = apply_ops(profile, ops, source="test")
    entry = result.profile.publications[0]
    assert entry.published_date == "2019"
    _roundtrips(result.profile)


def test_upsert_publication_match_fill_unparseable_date_fills_nothing():
    profile = _profile_with_publication("Model-based Testing of Embedded Systems")
    ops = [UpsertPublication(title="Model-Based Testing of Embedded Systems",
                             published_date="Q2 2019")]
    result = apply_ops(profile, ops, source="test")
    entry = result.profile.publications[0]
    assert entry.published_date is None
    assert result.changes == []
    _roundtrips(result.profile)


def test_set_personal_info_fills_empty():
    profile = MasterProfileData()
    ops = [SetPersonalInfo(field="phone", value="+49 123")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.personal_info.phone == "+49 123"


def test_set_personal_info_ignored_when_present():
    profile = MasterProfileData()
    profile.personal_info.phone = "existing"
    ops = [SetPersonalInfo(field="phone", value="new")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.personal_info.phone == "existing"


# ── #602/#620: a mismatching `set_personal_info` gets a receipt, not silence ─
#
# `_apply_set_personal_info` used to drop a differing incoming scalar with NO
# trace at all — no change, no conflict, not even a log line — once the field
# was already populated. Its sibling `_apply_set_summary` faced the identical
# "don't silently overwrite user content" problem (#113(b)) and settled it via
# the ADR-063 `Conflict` channel; this reuses that exact mechanism (ADR-066 —
# one implementation per capability) rather than inventing a second one.


def test_set_personal_info_mismatch_raises_a_conflict_not_a_silent_drop():
    profile = MasterProfileData()
    profile.personal_info.phone = "+49 111"
    ops = [SetPersonalInfo(field="phone", value="+49 222")]
    result = apply_ops(profile, ops, SOURCE)
    # never silently overwritten — same contract as test_set_personal_info_ignored_when_present
    assert result.profile.personal_info.phone == "+49 111"
    assert len(result.conflicts) == 1
    c = result.conflicts[0]
    assert c.section == "personal_info"
    assert c.field == "phone"
    assert c.existing_value == "+49 111"
    assert c.incoming_value == "+49 222"
    assert c.source == SOURCE


def test_set_personal_info_restating_the_same_value_is_not_a_conflict():
    profile = MasterProfileData()
    profile.personal_info.phone = "+49 111"
    ops = [SetPersonalInfo(field="phone", value="+49 111")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.personal_info.phone == "+49 111"
    assert result.conflicts == []


def test_set_personal_info_absent_incoming_value_is_not_a_conflict():
    """Absence is not an update, and not a conflict either (mirrors
    _apply_set_summary's identical guard)."""
    profile = MasterProfileData()
    profile.personal_info.phone = "+49 111"
    ops = [SetPersonalInfo(field="phone", value=None)]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.personal_info.phone == "+49 111"
    assert result.conflicts == []


# #113(b) — a second CV import silently replaced the professional summary the
# user already had, offering no choice. `_apply_set_summary` was the one write
# in this applier with no "already populated" gate, while its `set_field` and
# `set_personal_info` siblings both have one. The summary is editable prose
# (PATCH /api/profile/{section}), so the overwritten text can be the candidate's
# own words. ADR-061: a write that would drop the user's content becomes
# visible state, never a silent loss.


def test_set_summary_fills_an_empty_summary():
    profile = MasterProfileData()
    result = apply_ops(profile, [SetSummary(lang="de", text="neu")], SOURCE)
    assert result.profile.professional_summary.de == "neu"
    assert result.conflicts == []
    assert any(
        c.section == "professional_summary" and c.action == "added" for c in result.changes
    )


def test_set_summary_restating_the_same_text_is_a_no_op():
    profile = MasterProfileData()
    profile.professional_summary.de = "Erfahrener Entwickler."
    ops = [SetSummary(lang="de", text="  Erfahrener Entwickler.  ")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.professional_summary.de == "Erfahrener Entwickler."
    assert result.conflicts == []
    assert result.changes == []


def test_set_summary_never_silently_replaces_an_existing_summary():
    profile = MasterProfileData()
    profile.professional_summary.de = "Erfahrener Entwickler mit 10 Jahren."
    ops = [SetSummary(lang="de", text="Senior Engineer, Plattformteams.")]
    result = apply_ops(profile, ops, SOURCE)

    # The stored text survives the import untouched…
    assert result.profile.professional_summary.de == "Erfahrener Entwickler mit 10 Jahren."
    # …and the incoming text is parked as a decision, not discarded.
    conflict = next(c for c in result.conflicts if c.section == "professional_summary")
    assert conflict.field == "de"
    assert conflict.existing_value == "Erfahrener Entwickler mit 10 Jahren."
    assert conflict.incoming_value == "Senior Engineer, Plattformteams."
    assert conflict.source == SOURCE
    # No change record may claim an update that did not happen.
    assert not [c for c in result.changes if c.section == "professional_summary"]


def test_set_summary_conflicts_are_per_language():
    profile = MasterProfileData()
    profile.professional_summary.de = "Deutsche Fassung."
    ops = [SetSummary(lang="en", text="English version.")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.professional_summary.en == "English version."
    assert result.profile.professional_summary.de == "Deutsche Fassung."
    assert result.conflicts == []


def test_a_summary_conflict_is_shaped_for_the_generic_resolution_channel():
    """`resolve_conflict` writes ``profile_dict[section][field] = chosen`` for
    any dict-shaped section. professional_summary is such a section, so the
    conflict this applier records is resolvable through the existing endpoint
    and the review drawer — no new confirmation path is invented."""
    dumped = MasterProfileData().model_dump(mode="json")
    assert isinstance(dumped["professional_summary"], dict)
    assert {"de", "en"} <= set(dumped["professional_summary"])


def test_upsert_work_new_creates_entry():
    profile = MasterProfileData()
    ops = [UpsertWork(ref="w1", target=None, company="NewCo", role="CTO", start_date="2020")]
    result = apply_ops(profile, ops, SOURCE)
    assert len(result.profile.work_experience) == 1
    assert result.profile.work_experience[0].company == "NewCo"
    assert any(c.action == "added" and c.section == "work_experience" for c in result.changes)


def test_upsert_work_without_target_adopts_same_org_and_start():
    """LLM missed the target: same company (2-token short/legal form) + same
    start month = same stint. #177 review (finding 3): the short form must be
    at least 2 tokens — bare single-token containment is never identity (see
    test_upsert_work_without_target_single_token_org_never_auto_matches)."""
    profile = _profile_with_work(company="Continental Automotive GmbH", role="Software Engineer",
                                 start_date="2015-04-01")
    ops = [UpsertWork(ref="w1", company="Continental Automotive", role="Senior Software Engineer",
                      start_date="2015-04-15")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.work_experience) == 1
    assert "Senior Software Engineer" in result.profile.work_experience[0].role_aliases
    assert not result.pending_confirmations


def test_upsert_work_without_target_single_token_org_never_auto_matches():
    """#177 review (finding 3), ADR-046 strict ruling: bare single-token org
    containment ('Ford' ⊂ 'Ford Foundation') is NEVER identity — two distinct
    employers can share one token. Even with an equal start month, this must
    ask rather than silently merge."""
    profile = _profile_with_work(company="Ford Foundation", role="Program Officer",
                                 start_date="2015-04-01")
    ops = [UpsertWork(ref="w1", company="Ford", role="Engineer", start_date="2015-04-15")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.work_experience) == 1          # nothing merged, nothing appended
    assert len(result.pending_confirmations) == 1


def test_upsert_work_without_target_same_org_no_dates_asks():
    profile = _profile_with_work(company="Continental Automotive GmbH", role="Software Engineer",
                                 start_date=None)
    ops = [UpsertWork(ref="w1", company="Continental", role="Software Engineer")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.work_experience) == 1          # nothing appended
    assert len(result.pending_confirmations) == 1


def test_upsert_work_different_org_still_appends():
    profile = _profile_with_work(company="Continental Automotive GmbH", role="Software Engineer",
                                 start_date="2015-04-01")
    ops = [UpsertWork(ref="w1", company="Bosch", role="Software Engineer", start_date="2019-01-01")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.work_experience) == 2


# ── #602/#620: employer ALL-CAPS from a layout source — prefer mixed case ────


def test_upsert_work_merge_prefers_mixed_case_employer_over_all_caps():
    """A layout-driven extraction (e.g. a table CV) rendered the employer
    ALL-CAPS; a second source states the same employer in ordinary mixed
    case. Identity is already settled (explicit `target`) — this is a
    deterministic preference between two spellings of ONE name, never a
    judgement about whether two names are the same entity."""
    work = WorkEntry(company="WEBERIT KUNSTSTOFFTECHNIK GMBH", role="Engineer")
    profile = MasterProfileData(work_experience=[work])
    ops = [
        UpsertWork(ref="w1", target=work.id, company="Weberit Kunststofftechnik GmbH", role="Engineer"),
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.work_experience[0].company == "Weberit Kunststofftechnik GmbH"


def test_upsert_work_merge_keeps_existing_mixed_case_over_incoming_all_caps():
    """The reverse direction: the vault already has the nicely-cased name — an
    ALL-CAPS incoming rendering must never overwrite it."""
    work = WorkEntry(company="Weberit Kunststofftechnik GmbH", role="Engineer")
    profile = MasterProfileData(work_experience=[work])
    ops = [
        UpsertWork(ref="w1", target=work.id, company="WEBERIT KUNSTSTOFFTECHNIK GMBH", role="Engineer"),
    ]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.work_experience[0].company == "Weberit Kunststofftechnik GmbH"


def test_upsert_work_merge_never_touches_a_genuinely_different_all_caps_name():
    """The preference fires ONLY when the two spellings are the SAME name
    (case aside) — never a judgement about whether two DIFFERENT names name
    the same entity. An unrelated ALL-CAPS incoming company must never
    silently replace the existing one."""
    work = WorkEntry(company="WEBERIT KUNSTSTOFFTECHNIK GMBH", role="Engineer")
    profile = MasterProfileData(work_experience=[work])
    ops = [
        UpsertWork(ref="w1", target=work.id, company="Bosch", role="Engineer"),
    ]
    result = apply_ops(profile, ops, SOURCE)
    # `company` is never overwritten by _fill_empties once non-empty — this
    # merge behaviour is unrelated to and unaffected by the case preference.
    assert result.profile.work_experience[0].company == "WEBERIT KUNSTSTOFFTECHNIK GMBH"


def test_upsert_work_unresolved_target_still_runs_near_dup_guard():
    """#181 pin (item 2): op.target is SET but resolves to nothing — a stale or
    hallucinated id that matches no existing entry and no ref_map ref. `target`
    stays None, so the deterministic near-dup guard still fires rather than blindly
    appending a duplicate. Here the same-org/same-month signal adopts the stint.
    This behavior is deliberate, not only the op.target-is-None case."""
    profile = _profile_with_work(company="Continental Automotive GmbH", role="Software Engineer",
                                 start_date="2015-04-01")
    ops = [UpsertWork(ref="w1", target="ghost-id-not-in-this-profile",
                      company="Continental Automotive", role="Senior Software Engineer",
                      start_date="2015-04-15")]
    result = apply_ops(profile, ops, source="test")
    assert len(result.profile.work_experience) == 1          # adopted, not duplicated
    assert "Senior Software Engineer" in result.profile.work_experience[0].role_aliases


# ── #177 review (finding 2): ambiguous engagement must not drop co-batched bullets ──


def test_ambiguous_work_upsert_addbullets_on_its_ref_carries_into_confirmation():
    """The reconciler emits UpsertWork (goes AMBIGUOUS, no target resolved) then
    AddBullets(target=<same local ref>) in the same batch. ref_map never gets
    populated for an ambiguous op, so the bullets must not be silently dropped —
    they land in the pending confirmation's context for the resolution turn."""
    profile = _profile_with_work(company="Continental Automotive GmbH", role="Software Engineer",
                                 start_date=None)
    ops = [
        UpsertWork(ref="w1", company="Continental", role="Software Engineer"),
        AddBullets(target="w1", responsibilities=["Led migration"], technologies=["Rust"]),
    ]
    result = apply_ops(profile, ops, source="test")

    assert len(result.profile.work_experience) == 1           # nothing appended/merged
    assert len(result.pending_confirmations) == 1
    conf = result.pending_confirmations[0]
    assert conf.context.get("incoming", {}).get("ref") == "w1"
    assert conf.context.get("pending_bullets") == {
        "responsibilities": ["Led migration"],
        "technologies": ["Rust"],
    }


def test_ambiguous_work_upsert_multiple_addbullets_extend_not_overwrite():
    """Two AddBullets ops in the same batch targeting the same unresolved ref
    must extend the carried lists, not overwrite one with the other."""
    profile = _profile_with_work(company="Continental Automotive GmbH", role="Software Engineer",
                                 start_date=None)
    ops = [
        UpsertWork(ref="w1", company="Continental", role="Software Engineer"),
        AddBullets(target="w1", responsibilities=["Led migration"]),
        AddBullets(target="w1", responsibilities=["Mentored juniors"], achievements=["Shipped v2"]),
    ]
    result = apply_ops(profile, ops, source="test")

    conf = result.pending_confirmations[0]
    assert conf.context.get("pending_bullets") == {
        "responsibilities": ["Led migration", "Mentored juniors"],
        "achievements": ["Shipped v2"],
    }


def test_add_bullets_unknown_ref_with_no_pending_confirmation_still_noops():
    """Control: an AddBullets targeting a ref with NO matching pending
    confirmation at all must keep today's silent, defensive skip."""
    profile = MasterProfileData()
    ops = [AddBullets(target="does-not-exist", responsibilities=["x"])]
    result = apply_ops(profile, ops, SOURCE)
    assert result.changes == []
    assert result.pending_confirmations == []


# ── Field-type coercion (data-corruption regression) ──────────────────────────
#
# A reconciler answering an interview budget question honestly emitted
#   set_field(target=<work>, field="budget_managed", value=1800000)  # an int
# WorkEntry.budget_managed is `str | None`. setattr-ing the int produced a
# profile that fails MasterProfileData.model_validate on the next load (500 on
# GET /api/profile, raw Pydantic error in CV gen, UI-unrecoverable). SetField/
# SetPersonalInfo.value are typed `Any`, so they bypass op-parse coercion.
# Coerce the scalar op value to the target field's declared type before writing.


def _roundtrips(profile: MasterProfileData) -> MasterProfileData:
    """The load path: dump → JSON → re-validate. Must never raise."""
    return MasterProfileData.model_validate(profile.model_dump(mode="json"))


def test_set_field_coerces_int_into_str_budget():
    # The exact UAT corruption: an int into a `str | None` field.
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [SetField(target=work.id, field="budget_managed", value=1800000)]
    result = apply_ops(profile, ops, SOURCE)
    entry = result.profile.work_experience[0]
    assert entry.budget_managed == "1800000"
    assert isinstance(entry.budget_managed, str)
    # the resulting profile must round-trip through the load path without error
    _roundtrips(result.profile)


def test_set_field_coerces_float_into_str_budget_cleanly():
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [SetField(target=work.id, field="budget_managed", value=1800000.0)]
    result = apply_ops(profile, ops, SOURCE)
    entry = result.profile.work_experience[0]
    # a whole-number float stringifies without a trailing ".0"
    assert entry.budget_managed == "1800000"
    assert isinstance(entry.budget_managed, str)
    _roundtrips(result.profile)


def test_set_field_coerces_numeric_string_into_int_team_size():
    # The reverse risk: a "6" string into `team_size: int | None`.
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [SetField(target=work.id, field="team_size", value="6")]
    result = apply_ops(profile, ops, SOURCE)
    entry = result.profile.work_experience[0]
    assert entry.team_size == 6
    assert isinstance(entry.team_size, int)
    _roundtrips(result.profile)


def test_set_field_skips_uncoercible_value_without_corruption():
    # A genuinely non-numeric string into `team_size: int | None` must NOT be
    # written (no corruption); the field stays empty and the profile loads.
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [SetField(target=work.id, field="team_size", value="a whole team")]
    result = apply_ops(profile, ops, SOURCE)
    entry = result.profile.work_experience[0]
    assert entry.team_size is None
    _roundtrips(result.profile)


def test_set_personal_info_coerces_to_field_type():
    # SetPersonalInfo.value is `Any` too; a number into `phone: str | None`.
    profile = MasterProfileData()
    ops = [SetPersonalInfo(field="phone", value=491234567)]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.personal_info.phone == "491234567"
    assert isinstance(result.profile.personal_info.phone, str)
    _roundtrips(result.profile)


def test_apply_ops_result_always_revalidates():
    # Defense in depth: whatever the ops, apply_ops must never return a profile
    # that won't load.
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [
        SetField(target=work.id, field="budget_managed", value=1800000),
        SetField(target=work.id, field="team_size", value="6"),
    ]
    result = apply_ops(profile, ops, SOURCE)
    _roundtrips(result.profile)


# ── #155: is_current marker (current-position convergence) ───────────────────


def test_set_field_fills_is_current_marker():
    # "This is my current position" → set_field is_current=true; end_date stays
    # null (the extraction convention), and the fill-only rule is satisfied
    # because None → True fills an empty tri-state field.
    work = WorkEntry(company="Acme", role="Dev", end_date=None)
    profile = MasterProfileData(work_experience=[work])
    ops = [SetField(target=work.id, field="is_current", value=True)]
    result = apply_ops(profile, ops, "interview")
    entry = result.profile.work_experience[0]
    assert entry.is_current is True
    assert entry.end_date is None
    assert any(c.field == "is_current" for c in result.changes)
    _roundtrips(result.profile)


def test_set_field_is_current_fill_only_never_flips_known_false():
    # False = "known ended" is a real value; fill-only means it is never overwritten.
    work = WorkEntry(company="Acme", role="Dev", is_current=False)
    profile = MasterProfileData(work_experience=[work])
    ops = [SetField(target=work.id, field="is_current", value=True)]
    result = apply_ops(profile, ops, "interview")
    assert result.profile.work_experience[0].is_current is False
    assert not any(c.field == "is_current" for c in result.changes)


def test_set_field_coerces_string_true_into_is_current():
    # LLMs sometimes emit "true" as a string; Pydantic lax-bool accepts it.
    work = WorkEntry(company="Acme", role="Dev")
    profile = MasterProfileData(work_experience=[work])
    ops = [SetField(target=work.id, field="is_current", value="true")]
    result = apply_ops(profile, ops, "interview")
    assert result.profile.work_experience[0].is_current is True
    _roundtrips(result.profile)


def test_upsert_work_fills_is_current_on_existing_entry():
    work = WorkEntry(company="Acme", role="Dev", end_date=None)
    profile = MasterProfileData(work_experience=[work])
    ops = [
        UpsertWork(ref="w1", target=work.id, company="Acme", role="Dev", is_current=True)
    ]
    result = apply_ops(profile, ops, SOURCE)
    entry = result.profile.work_experience[0]
    assert entry.is_current is True
    assert entry.end_date is None
    _roundtrips(result.profile)


def test_upsert_work_new_entry_carries_is_current():
    profile = MasterProfileData()
    ops = [UpsertWork(ref="w1", target=None, company="Neu GmbH", role="Lead", is_current=True)]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.work_experience[0].is_current is True
    _roundtrips(result.profile)


def test_a_personal_info_conflict_is_actually_RESOLVABLE_end_to_end():
    """Step 2b — a receipt nobody can act on is not a receipt.

    `_apply_set_personal_info`'s new `Conflict` is only worth writing if the
    existing resolution path can close it. `personal_info` is a profile-level
    dispute with no `entity_id` (the `Conflict` docstring names exactly this
    case), and `_apply_resolve_field` writes dict-shaped sections generically —
    so no new consumer is needed. Pinned rather than assumed, because "the
    adapter looks generic" is how a dead-ended channel gets shipped.
    """
    from applire.schemas.profile import Conflict, ProfileMetadata
    from applire.services.profile.reconcile.ops import ResolveField

    profile = MasterProfileData(metadata=ProfileMetadata())
    profile.personal_info.phone = "+49 111"
    result = apply_ops(profile, [SetPersonalInfo(field="phone", value="+49 222")], SOURCE)
    assert len(result.conflicts) == 1

    # Park the dispute the way the merge path does, then answer it.
    parked = result.profile
    parked.metadata.pending_conflicts = list(result.conflicts)
    conflict: Conflict = parked.metadata.pending_conflicts[0]
    assert conflict.entity_id is None  # profile-level dispute, by design

    answered = apply_ops(
        parked,
        [
            ResolveField(
                conflict_id=conflict.conflict_id,
                target=conflict.entity_id,
                section=conflict.section,
                field=conflict.field,
                value=None,
                resolution="incoming",
            )
        ],
        SOURCE,
    )
    assert answered.profile.personal_info.phone == "+49 222"
    assert answered.profile.metadata.pending_conflicts == []
    assert any(c.section == "personal_info" and c.field == "phone" for c in answered.changes)


def test_set_personal_info_never_disputes_a_field_another_writer_owns():
    """`photo_url` belongs to the photo endpoints, not to an import. The section
    door refuses it outright; this door drops it silently and must keep doing so
    — a parked "which photo is right?" question is a question about a file the
    import never saw, and `tests/unit/test_photo_service.py` pins exactly that.
    Found by running the full gate after the receipt landed: correct where the
    change was made, wrong one hop away."""
    profile = MasterProfileData()
    profile.personal_info.photo_url = "/uploads/my_photo.jpg"
    ops = [SetPersonalInfo(field="photo_url", value="/uploads/other_photo.jpg")]
    result = apply_ops(profile, ops, SOURCE)
    assert result.profile.personal_info.photo_url == "/uploads/my_photo.jpg"
    assert result.conflicts == []
