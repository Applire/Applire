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

"""ADR-063 amended 2026-08-09 clause 1 / #480 PR 1 — the two op unions, split
by EMITTER, and the live hole the split closes.

`DemoteSkill` shipped inside `ReconcileOp` (#485) while its own docstring says
the reconciler LLM never emits it — and `engine._parse_ops` validates *raw model
JSON* against that union. So a hallucinated ``{"op": "demote_skill", "name":
"Kubernetes"}`` in the model's output passed validation and demoted a real,
attested vault skill to ``denied``: a negative statement about the candidate
that nobody testified to. Proposed FMEA row SF-VAULT.10.

The split:

* ``ReconcileOp``  — the union raw model output is validated against. No
  ``DemoteSkill``.
* ``DecisionOp``   — adapter-only ops, constructed as typed objects by
  deterministic code. Today: ``DemoteSkill``.
* ``CommitOp``     — ``ReconcileOp | DecisionOp``; what ``apply_ops`` and
  ``commit_ops`` accept.

Governing rule (ADR-063 amended, clause 1): *never widen an op the model can
emit with a more powerful parameter* — and never leave an adapter-only op in
the model's own vocabulary.
"""
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from applire.services.profile.reconcile.ops import (
    CommitOp,
    DemoteSkill,
    ReconcileOp,
    UpsertSkill,
)

_HALLUCINATED_DEMOTE: dict[str, Any] = {
    "op": "demote_skill",
    "name": "Kubernetes",
    "declared_denial": "Kubernetes",
}


class _Provider:
    """Returns one canned reconcile payload; no network, no credits."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload

    async def aparse_json(self, prompt: str, **kwargs: Any) -> Any:
        return self.payload


def _profile_with_confirmed_skill(name: str = "Kubernetes"):
    from applire.schemas.profile import MasterProfileData

    return MasterProfileData.model_validate(
        {
            "personal_info": {"full_name": "Daniel Kovač"},
            "skills": [{"name": name, "category": "technical", "status": "confirmed"}],
            "metadata": {},
        }
    )


# ── The unions themselves ─────────────────────────────────────────────────────


def test_reconcile_op_union_refuses_demote_skill():
    """The model-emittable union no longer carries the adapter-only op."""
    adapter: TypeAdapter = TypeAdapter(ReconcileOp)
    with pytest.raises(ValidationError):
        adapter.validate_python(_HALLUCINATED_DEMOTE)


def test_commit_op_union_accepts_demote_skill():
    """The committer's union still carries it — deterministic emission is the
    only way in, and it must survive the trip to ``apply_ops``."""
    adapter: TypeAdapter = TypeAdapter(CommitOp)
    parsed = adapter.validate_python(_HALLUCINATED_DEMOTE)
    assert isinstance(parsed, DemoteSkill)


def test_commit_op_union_still_accepts_every_model_emittable_op():
    """The split is behaviour-identical for all other ops."""
    adapter: TypeAdapter = TypeAdapter(CommitOp)
    reconcile_adapter: TypeAdapter = TypeAdapter(ReconcileOp)
    samples: list[dict[str, Any]] = [
        {"op": "upsert_work", "ref": "w1", "company": "X", "role": "Y"},
        {"op": "upsert_project", "ref": "p1", "name": "N"},
        {"op": "upsert_volunteer", "ref": "v1", "organization": "O", "role": "R"},
        {"op": "add_bullets", "target": "w1"},
        {"op": "upsert_skill", "name": "Python"},
        {"op": "upsert_certification", "name": "AWS"},
        {"op": "upsert_language", "language": "German"},
        {"op": "upsert_education", "institution": "TUM", "degree": "BSc"},
        {"op": "upsert_publication", "title": "T"},
        {
            "op": "upsert_story",
            "title": "T",
            "challenge": "c",
            "mechanism": "m",
            "outcome": "o",
        },
        {"op": "set_field", "target": "w1", "field": "end_date", "value": "2020"},
        {"op": "set_personal_info", "field": "name", "value": "Max"},
        {"op": "set_summary", "lang": "de", "text": "Hallo"},
        {
            "op": "flag_conflict",
            "target": "w1",
            "field": "company",
            "existing": "A",
            "incoming": "B",
        },
        {"op": "request_confirmation", "question": "Which one?"},
        {"op": "match_existing", "target": "w1", "incoming": "X"},  # #707
    ]
    for sample in samples:
        assert type(adapter.validate_python(sample)) is type(
            reconcile_adapter.validate_python(sample)
        )


def test_upsert_skill_still_cannot_carry_denied_status():
    """The parametrised form ADR-063 leaves open stays shut: `denied` is not in
    the model's vocabulary through ANY door."""
    adapter: TypeAdapter = TypeAdapter(CommitOp)
    with pytest.raises(ValidationError):
        adapter.validate_python({"op": "upsert_skill", "name": "Go", "status": "denied"})


# ── The live hole, at the parse seam ──────────────────────────────────────────


def test_hallucinated_demote_skill_in_model_output_is_dropped():
    """SF-VAULT.10 regression. Raw model JSON claiming a demotion never reaches
    the applier."""
    from applire.services.profile.reconcile.engine import _parse_ops

    ops = _parse_ops(
        [
            _HALLUCINATED_DEMOTE,
            {"op": "upsert_skill", "name": "Go", "category": "technical"},
        ]
    )

    assert [type(o) for o in ops] == [UpsertSkill]
    assert not any(isinstance(o, DemoteSkill) for o in ops)


def test_dropped_hallucination_is_logged(caplog):
    from applire.services.profile.reconcile.engine import _parse_ops

    with caplog.at_level("DEBUG", logger="applire.services.profile.reconcile.engine"):
        _parse_ops([_HALLUCINATED_DEMOTE])

    assert any("demote_skill" in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_reconcile_drops_hallucinated_demotion_end_to_end():
    """Through the whole engine: a model that emits `demote_skill` for a skill
    the candidate never retracted leaves that skill alone."""
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.engine import reconcile

    profile = _profile_with_confirmed_skill()
    provider = _Provider({"ops": [_HALLUCINATED_DEMOTE], "ambiguities": [], "denials": []})

    result = await reconcile(profile, {"answer": "I love Kubernetes."}, "testimony", provider)

    assert [o for o in result.ops if isinstance(o, DemoteSkill)] == []
    applied = apply_ops(profile, list(result.ops), "testimony")
    assert applied.profile.skills[0].status == "confirmed"
    assert applied.demotions == []


# ── The deterministic emission path is unaffected ─────────────────────────────


@pytest.mark.asyncio
async def test_deterministic_demotion_path_asks_then_applies():
    """The retraction the candidate ACTUALLY made still demotes — after they
    confirm it (GB-22, founder ruling 2026-11-30): the core emits a code-built
    family-9 ask (never a model op, never across the parse seam), and the
    answer „Stimmt, nie mit X gearbeitet" applies the typed `DemoteSkill`."""
    from applire.schemas.profile import ProfileMetadata
    from applire.services.profile.commit import _to_pending_confirmation
    from applire.services.profile.reconcile import denial_check as dc
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.engine import reconcile
    from applire.services.profile.reconcile.ops import RequestConfirmation, ResolveConfirmation

    profile = _profile_with_confirmed_skill()
    profile.metadata = ProfileMetadata()
    provider = _Provider({"ops": [], "ambiguities": [], "denials": ["Kubernetes"]})

    result = await reconcile(
        profile,
        {"answer": "Scratch that — I have never touched Kubernetes."},
        "testimony",
        provider,
    )

    assert [type(o) for o in result.ops] == [RequestConfirmation]
    assert result.ops[0].option_keys == dc.OPTION_KEYS
    asked = apply_ops(profile, list(result.ops), "testimony")
    assert asked.profile.skills[0].status == "confirmed"
    asked.profile.metadata.pending_confirmations = [
        _to_pending_confirmation(a, source="testimony") for a in asked.pending_confirmations
    ]
    answered = apply_ops(
        asked.profile,
        [ResolveConfirmation(
            confirmation_id=asked.profile.metadata.pending_confirmations[0].confirmation_id,
            chosen_option=dc.CONFIRM_NO,
        )],
        "manual_edit",
    )
    assert answered.profile.skills[0].status == "denied"


# ── #480 PR 2: `ApplyImportMerge`, the second adapter-only op ─────────────────
#
# The import writers are not op-expressible (ADR-063 amended 2026-08-09, second
# entry, clause 1): `reconcile_import` returns a finished merged profile, and
# two of its deterministic post-passes write computed provenance the
# model-emittable `UpsertSkill` deliberately cannot carry (ADR-062). So the act
# itself became an op — the most powerful one in the vocabulary, which is
# exactly why the union split has to hold for it.

_HALLUCINATED_IMPORT_MERGE: dict[str, Any] = {
    "op": "apply_import_merge",
    "merged": {
        "personal_info": {"full_name": "Someone Else"},
        "skills": [{"name": "Kubernetes", "category": "technical", "status": "confirmed"}],
    },
    "changes": [],
}


def test_reconcile_op_union_refuses_apply_import_merge():
    """A model that emits `apply_import_merge` could replace the WHOLE vault
    with a profile it invented. The model-emittable union must not know the op
    exists."""
    adapter: TypeAdapter = TypeAdapter(ReconcileOp)
    with pytest.raises(ValidationError):
        adapter.validate_python(_HALLUCINATED_IMPORT_MERGE)


def test_commit_op_union_accepts_apply_import_merge():
    """The committer's union carries it — the import writers construct it as a
    typed object and it must survive the trip to `apply_ops`."""
    from applire.services.profile.reconcile.ops import ApplyImportMerge

    adapter: TypeAdapter = TypeAdapter(CommitOp)
    parsed = adapter.validate_python(_HALLUCINATED_IMPORT_MERGE)
    assert isinstance(parsed, ApplyImportMerge)


def test_hallucinated_import_merge_in_model_output_is_dropped():
    """The same regression `DemoteSkill` carries, at the same seam — raw model
    JSON claiming a whole-profile replacement never reaches the applier."""
    from applire.services.profile.reconcile.engine import _parse_ops

    ops = _parse_ops(
        [
            _HALLUCINATED_IMPORT_MERGE,
            {"op": "upsert_skill", "name": "Go", "category": "technical"},
        ]
    )

    assert [type(o) for o in ops] == [UpsertSkill]


@pytest.mark.asyncio
async def test_reconcile_drops_hallucinated_import_merge_end_to_end():
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.engine import reconcile

    profile = _profile_with_confirmed_skill()
    provider = _Provider(
        {"ops": [_HALLUCINATED_IMPORT_MERGE], "ambiguities": [], "denials": []}
    )

    result = await reconcile(profile, {"answer": "I love Kubernetes."}, "testimony", provider)

    assert result.ops == []
    applied = apply_ops(profile, list(result.ops), "testimony")
    assert [s.name for s in applied.profile.skills] == ["Kubernetes"]


def test_apply_import_merge_installs_the_merge_wholesale_and_receipts_it():
    """The applier does not re-decide a merge — deterministic code already did.
    It installs it, carries the receipts onto the trail, and lifts the US161
    merge statistics out for the committer's enrichment record."""
    from applire.schemas.profile import FieldChange, MasterProfileData
    from applire.services.profile.reconcile.apply import apply_ops
    from applire.services.profile.reconcile.ops import ApplyImportMerge

    before = _profile_with_confirmed_skill()
    merged = MasterProfileData.model_validate(
        {
            "personal_info": {"full_name": "Daniel Kovač"},
            "skills": [
                {"name": "Kubernetes", "category": "technical", "status": "confirmed"},
                {"name": "Terraform", "category": "technical", "status": "confirmed"},
            ],
            "metadata": {},
        }
    )
    op = ApplyImportMerge(
        merged=merged,
        changes=[
            FieldChange(
                section="skills", field="name", action="added", new_value="Terraform"
            )
        ],
        reconciliation={"skills": {"extracted": 2, "stored": 2, "delta": 0}},
    )

    applied = apply_ops(before, [op], "cv_upload")

    assert [s.name for s in applied.profile.skills] == ["Kubernetes", "Terraform"]
    assert [c.new_value for c in applied.changes] == ["Terraform"]
    assert applied.reconciliation == {"skills": {"extracted": 2, "stored": 2, "delta": 0}}
    # `apply_ops` promises never to mutate what it was handed — including the op.
    assert [s.name for s in before.skills] == ["Kubernetes"]
    applied.profile.skills.append(applied.profile.skills[0].model_copy(deep=True))
    assert len(op.merged.skills) == 2


def test_a_batch_without_an_import_merge_reports_no_reconciliation():
    """`reconciliation` is "merge records only" — every other intake leaves the
    `EnrichmentRecord` field `None`, which is what it already meant."""
    from applire.services.profile.reconcile.apply import apply_ops

    applied = apply_ops(
        _profile_with_confirmed_skill(),
        [UpsertSkill(name="Go", category="technical")],
        "interview",
    )
    assert applied.reconciliation is None
