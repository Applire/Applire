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

"""#618 — a two-source import wrote the same education entry twice.

The reported shape (Rheinau apprenticeship, real issue text): source A already
sits in the vault as "Computer System Developer / Rheinau Partner für Bildung
GmbH, 09/2002-01/2005"; source B restates the SAME qualification as
"Fachinformatiker Anwendungsentwicklung / Rheinau Hochschule, 2002-2005", and
both end up on the delivered CV as separate education entries.

**A refinement of the work order's hypothesis, pinned by
``test_set_field_cannot_reach_an_education_entry_at_all`` below**: the
hypothesis was that the reconciler emitted ``set_field`` against the existing
entry AND ALSO a fresh ``upsert_education`` for the alternate wording, i.e. a
batch-consistency violation between the two ops. Ground-truthing that against
``apply_ops`` found a prior, independent fact that changes the mechanism:
``apply_ops``'s internal ``resolve()`` closure (the function every ``set_field``
target is looked up through) only ever searches ``work_experience`` /
``projects`` / ``volunteer_activities`` — education (and certifications,
languages, publications) are never in its search set. A ``set_field`` naming an
education entry's id was therefore **already inert** before this fix: it
resolves to ``None`` and ``_apply_set_field`` silently returns, with no error,
no confirmation, and no ``rejected_ops`` entry. If the batch really did contain
such a ``set_field``, it contributed nothing either way — the observable
duplicate is fully and only explained by ``upsert_education``'s OWN identity
check (``classify_dupe``) failing to recognise the alternate wording as the
same entry (see ``test_the_applier_natural_key_cannot_recognise_this_pair``).

Category B (applire-prompt-first skill) still holds — no rule in
``RECONCILE_SYSTEM_PROMPT`` ever told the model that an entity it has already
decided is existing must not ALSO be re-created via a target-less upsert. Rule
5 now carries that invariant (tag "ONE WRITE (#618)"), rewritten to name the
mechanism that actually works for target-less ops today: restate the entity
with its OWN existing institution/degree text (visible in the CURRENT MASTER
PROFILE) and add only the genuinely new field, so ``classify_dupe``'s
same-text MATCH branch folds it in — never a second entry under the new
source's alternate phrasing. The vocabulary's ``set_field`` bullet was also
corrected to say plainly that it cannot target education/certification/
language/publication at all, closing the silent-no-op trap for any FUTURE
model output that (like the hypothesis) tries it anyway.

``apply_ops`` is deliberately UNCHANGED beyond that prompt-accuracy fix —
**as of 2026-08-31, when this file was written.** Widening plain
``classify_dupe`` to fold "Rheinau Hochschule" into "Rheinau Partner für
Bildung GmbH" would be a semantic judgement ADR-062 clause 1 reserves for the
model (see the natural-key test below, still true of ``classify_dupe``
itself); and widening ``resolve()`` to also search education/certification/
language/publication (making ``set_field`` actually reach them) was flagged
as a legitimate, separate, low-risk follow-up rather than built here.

**2026-09-01 (#618 education half, same Bug's other defect): both follow-ups
have since landed, on their OWN instruments, not by widening ``classify_dupe``.**
``resolve()``/``resolve_any`` already reached education by the time this file
was written (see ``test_set_field_now_reaches_an_education_entry`` below).
What changed since is ``_apply_upsert_education`` itself: it now calls
``dedupe.classify_education_dupe`` — a NEW, education-specific instrument
(institution-alias fold, date-range containment, a purely mechanical degree
preposition fold) — instead of plain ``classify_dupe``. It still does NOT
translate "Computer System Developer" into "Fachinformatiker
Anwendungsentwicklung" (that judgement call stands, see the natural-key test
below); what it adds is recognising, from the institution alias and the
date-range containment ALONE, that the pair is plausibly the same entry and
routing it to a ``RequestConfirmation`` instead of silently appending a second
row. Section 3 below is updated to match — the batch that used to silently
duplicate now asks instead.

Per the work order for this defect: **no real-provider call was made here**
(the efficacy check runs later in a shared real run). These tests pin (a) the
new rule text, (b) the ``resolve()`` gap that refines the hypothesis, (c) the
CURRENT, still-standing exposure at the deterministic layer if a model ever
violates the rule anyway, and (d) the outcome once a batch actually follows
the new rule via the mechanism that works today.
"""
from __future__ import annotations

import re

from applire.prompts.reconcile import RECONCILE_SYSTEM_PROMPT
from applire.schemas.profile import EducationEntry, MasterProfileData
from applire.services.profile.reconcile.apply import apply_ops
from applire.services.profile.reconcile.dedupe import classify_dupe
from applire.services.profile.reconcile.ops import SetField, UpsertEducation

SOURCE = "cv_upload (second source)"

# The exact strings from the #618 issue text.
_EXISTING_INSTITUTION = "Rheinau Partner für Bildung GmbH"
_EXISTING_DEGREE = "Computer System Developer"
_ALTERNATE_INSTITUTION = "Rheinau Hochschule"
_ALTERNATE_DEGREE = "Fachinformatiker Anwendungsentwicklung"


def _rheinau_profile() -> MasterProfileData:
    return MasterProfileData(
        education=[
            EducationEntry(
                institution=_EXISTING_INSTITUTION,
                degree=_EXISTING_DEGREE,
                start_date="2002-09",
                end_date="2005-01",
            )
        ]
    )


# ── 1. The rule ships ──────────────────────────────────────────────────────────


def test_one_write_rule_is_in_the_prompt():
    # Wave-3 rewrite: rule 1 states it once, without the incident tag.
    flat = _flatten(RECONCILE_SYSTEM_PROMPT)
    rule = flat.split("Decide this once per entry")[1][:600]
    assert "never also emit an upsert without target" in rule
    assert "the target IS the decision" in rule
    # Named explicitly because these are exactly the sections with no `target`
    # at all — the ones a batch-consistency violation for #618 actually reaches.
    assert "Education, certifications, languages and publications have no target" in rule
    assert "use set_field with its id" in rule


def _flatten(text: str) -> str:
    """Collapse whitespace runs (including line wraps) to a single space, so a
    multi-word needle matches regardless of where the source file wrapped it
    (convention: tests/unit/test_team_size_semantics_prompt_parity.py)."""
    return re.sub(r"\s+", " ", text)


def test_set_field_vocabulary_entry_states_its_real_scope():
    """The vocabulary entry has been wrong in BOTH directions within one session,
    which is why it is pinned.

    It first said set_field fills a field "on an entity" with no scope at all —
    inviting a set_field against an education id that then vanished without a
    sound. It was then narrowed to "work / project / volunteer only", which was
    accurate for the broken applier and became FALSE the moment ``resolve_any``
    landed: a prompt telling the model to avoid the one op that now works would
    steer it into the stray-upsert shape #618 is about. It now states the real
    scope: any existing entity, named by id."""
    bullet = _flatten(RECONCILE_SYSTEM_PROMPT).split("- set_field:")[1].split(" - ")[0]
    assert "an existing entry of any section, named by its id" in bullet
    assert "no target at all" not in bullet  # the retired, now-false restriction
    # The sections without a target are named in rule 1, which points at set_field.
    assert "Education, certifications, languages and publications have no target: to add a field to one, use set_field with its id" in _flatten(RECONCILE_SYSTEM_PROMPT)


# ── 2. Ground truth: the hypothesis, refined ────────────────────────────────────


def test_set_field_now_reaches_an_education_entry():
    """Was ``..._cannot_reach_...``: the ground truth this file was written
    against has since been FIXED, in the same session (2026-08-31).

    When this file was written, ``apply_ops``'s ``resolve()`` searched
    work/project/volunteer only, so a ``set_field`` naming an existing education
    entry resolved to nothing and was dropped silently — no error, no
    ``rejected_ops``, and the entry-level import witness could not see it. That
    is why the #618 education fix was placed in the prompt: the applier gave no
    signal.

    ``_apply_set_field`` now resolves through ``resolve_any``, which covers every
    id-bearing section. ``resolve`` itself stays experience-only (parent /
    evidence / add_bullets). Full coverage lives in
    ``test_set_field_reaches_every_section.py``; this test keeps the pointer so
    the reasoning above stays attached to the #618 story it shaped.
    """
    profile = _rheinau_profile()
    existing_id = profile.education[0].id

    result = apply_ops(profile, [SetField(target=existing_id, field="grade", value="1,9")], SOURCE)

    assert result.profile.education[0].grade == "1,9"
    assert [c.section for c in result.changes] == ["education"]


def test_the_applier_natural_key_cannot_recognise_this_pair():
    """Ground truth for the ADR-062 clause-1 judgement call in the work report.

    ``classify_dupe`` — the SAME machinery that already folds curated EN/DE /
    symbol / cognate certification variants (#239) — genuinely cannot fold
    these two real, differently-worded strings into a match: both the
    institution and the degree tokenise to disjoint sets (no shared stem, no
    containment), so the verdict is empty (no match, no ambiguity) and
    ``_apply_upsert_education`` — AS OF WHEN THIS TEST WAS WRITTEN, when that
    function still called plain ``classify_dupe`` — fell through to creating a
    new entry. Widening the natural key to catch this specific pair would mean
    curating an open-ended DE/EN vocational-qualification dictionary — a
    JUDGEMENT about what the institution/degree names refer to, not a fact a
    token-overlap check can compute. That call belongs to the model (rule 1
    already assigns it cross-language/synonym entity matching); it is not
    earned code here.

    **2026-09-01 (#618 education half): this assertion is still true of
    ``classify_dupe`` itself** — it is exercised directly here, unchanged, and
    still returns an empty verdict for this pair. What changed is which
    instrument ``_apply_upsert_education`` actually calls: it now uses
    ``dedupe.classify_education_dupe``, a NEW education-specific instrument
    that does NOT attempt the DE/EN degree-title translation this docstring
    reserves for the model either — but it DOES recognise the institution
    alias (a purely mechanical legal-form-noise fold — "Partner für Bildung
    GmbH" / "Hochschule" both strip to the same distinctive token) and the
    date-range containment ("2002–2005" contains "09/2002–01/2005") as real,
    non-judgemental evidence. Institution+dates SAME with degree DISTINCT is
    exactly the AMBIGUOUS band (see ``classify_education_dupe``'s own
    docstring) — asked, never silently merged, never silently duplicated. See
    ``test_a_batch_with_this_pair_now_asks_instead_of_duplicating`` below,
    which replaces this file's former residual-exposure characterisation.
    """
    verdict = classify_dupe(
        {"institution": _ALTERNATE_INSTITUTION, "degree": _ALTERNATE_DEGREE},
        _rheinau_profile().education,
        {"institution": lambda e: e.institution, "degree": lambda e: e.degree},
    )
    assert verdict.match is None
    assert verdict.ambiguous == []


# ── 3. Closed (2026-09-01): the applier now asks instead of duplicating ────────
#
# Was "Residual exposure: the applier alone does not close this" — pinned a
# characterisation of a real defect (`len(education) == 2`), not a desired
# behaviour, with an explicit note that a future fix here should update this
# section rather than delete it. `_apply_upsert_education` now calls
# `classify_education_dupe` (#618 education half); this section's test is
# rewritten to pin the NEW behaviour instead of the old defect. The prompt
# rule from section 1 is still the primary defence for a compliant model (a
# compliant batch never emits the stray upsert at all — section 4); this
# section is what happens when a batch violates it anyway.


def test_a_batch_with_this_pair_now_asks_instead_of_duplicating():
    """Was ``test_a_rule_violating_batch_still_duplicates_at_the_apply_layer``.

    The #618 batch shape: a set_field against the existing entry PLUS a fresh
    upsert_education under the alternate wording. This used to silently
    produce two education entries (the applier's natural key could not
    recognise the pair — test above). It now produces ONE entry plus a parked
    ``RequestConfirmation`` — neither a silent duplicate nor a silent merge:
    ``classify_education_dupe`` reads the institution alias and the
    overlapping date range as strong-enough evidence to ask, even though it
    still can't fold the degree text itself (test above, unchanged).
    """
    profile = _rheinau_profile()
    existing_id = profile.education[0].id

    ops = [
        SetField(target=existing_id, field="grade", value="1,9"),
        UpsertEducation(
            institution=_ALTERNATE_INSTITUTION,
            degree=_ALTERNATE_DEGREE,
            start_date="2002",
            end_date="2005",
        ),
    ]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.profile.education) == 1, (
        "if this now reads 2, classify_education_dupe stopped recognising the "
        "institution-alias + date-range signal for this pair — update this "
        "test to match, rather than deleting it."
    )
    # The set_field DOES apply (lands on the ORIGINAL entry) regardless of the
    # second op's verdict — it is a separate, id-targeted op (#633/#619).
    assert result.profile.education[0].grade == "1,9"
    assert result.profile.education[0].institution == _EXISTING_INSTITUTION
    # The alternate-wording upsert parked as a question instead of a silent
    # duplicate or a silent merge.
    assert len(result.pending_confirmations) == 1
    pc = result.pending_confirmations[0]
    assert pc.context["section"] == "education"
    assert _EXISTING_DEGREE in pc.context["existing"][0]


# ── 4. The desired outcome once a batch follows the new rule ───────────────────


def test_a_compliant_batch_restates_the_existing_wording_and_stays_a_single_entry():
    """What the model SHOULD emit once it applies rule 5's new sentence for a
    target-less op: re-emit upsert_education using the EXISTING vault wording
    (not the new source's alternate phrasing), carrying only the genuinely new
    field — classify_dupe's exact-match branch folds it into the ONE record."""
    profile = _rheinau_profile()

    ops = [
        UpsertEducation(
            institution=_EXISTING_INSTITUTION,  # restated, not the new source's wording
            degree=_EXISTING_DEGREE,
            grade="1,9",  # the genuinely new fact from the second source
        )
    ]
    result = apply_ops(profile, ops, SOURCE)

    assert len(result.profile.education) == 1
    entry = result.profile.education[0]
    assert entry.institution == _EXISTING_INSTITUTION
    assert entry.degree == _EXISTING_DEGREE
    assert entry.grade == "1,9"


def test_a_compliant_batch_with_nothing_new_to_add_emits_no_op_at_all():
    """The simplest compliant case: the second source adds no new fact beyond
    what is already recorded, so the correct batch is empty for this entity —
    never a redundant upsert "just in case"."""
    profile = _rheinau_profile()
    result = apply_ops(profile, [], SOURCE)
    assert len(result.profile.education) == 1
