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

"""ADR-046 — the typed reconciliation op vocabulary.

The LLM reconciler emits a ``ReconcileResult`` (a discriminated list of these
ops); the deterministic applier (``apply.py``) folds them into the Master
Profile. Each *entity* op carries:

- ``ref``    — a LOCAL handle ("w1", "p1") so later ops in the same batch can
               target a just-created entity before it has a real id.
- ``target`` — an EXISTING entity id to merge into (``None`` = create new).

References inside ops (``target`` / ``parent`` / ``evidence``) are resolved by
the applier against the batch's ref-map first, then against existing entity ids.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, BeforeValidator, Field, field_validator, model_validator

from applire.schemas.profile import (
    OBJECT_SECTIONS,
    VAULT_SECTIONS,
    FieldChange,
    ImportNotApplied,
    MasterProfileData,
    MatchReceipt,
    KeptSeparateReceipt,
    RestatedReceipt,
    render_localized_confirmation,
    ExtractionReview,
)


#: The list-of-text fields a reconciler op may write (names, ids and bookkeeping
#: lists of an entry are not among them).
TEXT_LIST_FIELDS = frozenset(
    {"responsibilities", "achievements", "technologies", "bullets", "relevant_coursework", "co_authors"}
)


def text_list(value: Any) -> Any:
    """RULING T-4 (a) — a single string for a list of text is one item, ``null`` is none."""
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return value


TextList = Annotated[list[str], BeforeValidator(text_list)]


# ── Entity ops ────────────────────────────────────────────────────────────────


class UpsertWork(BaseModel):
    op: Literal["upsert_work"] = "upsert_work"
    ref: str
    target: str | None = None
    company: str
    # ADR-061 amended 2026-09-08 (#684, RULING V-0) — OPTIONAL, matching the
    # vault's own ``ExperienceBase.role: str = ""``.
    #
    # This was a required ``str`` while the slot it writes into has always
    # accepted an empty one, so the ruled shape — a station the candidate named
    # without giving it a title, created dateless with only the stated fields —
    # was *unemittable*. A model in that position had exactly two moves: invent
    # a title (which rule 4 forbids by name), or emit an op that failed
    # validation and was dropped at ``engine._parse_ops``. Both were measured on
    # the summary-seed spike: an invented role 3/5 on the compact absent-station
    # shape, and EVERY parse-rejected op across 80 runs on two models was an
    # ``upsert_work``.
    #
    # ``company`` stays required: a station with no employer is not a station,
    # and there would be nothing for the field-gap follow-up to ask about.
    #
    # A DEFAULT is not enough, and the difference was measured: O3's first
    # model-matrix run (`glm-5.3-flash`, 30 turns, 2026-09-09) found all eight
    # parse-rejected ops were `upsert_work.role:string_type` — the model does not
    # omit the key, it emits ``"role": null``, which a bare ``str = ""`` still
    # refuses. So the coercion below mirrors ``ExperienceBase.coerce_role``
    # (#619), which exists for this exact reason one layer down: *"a null role
    # must not reject the whole entry"*. The op and the entity it writes into now
    # agree about what "no role" looks like.
    role: str = ""
    start_date: str | None = None
    end_date: str | None = None
    # #155 — tri-state current-position marker (None = unknown). True records
    # "ongoing role" while end_date stays null (the extraction convention).
    is_current: bool | None = None
    location: str | None = None
    team_size: int | None = None
    industry_context: str | None = None
    budget_managed: str | None = None

    @field_validator("role", mode="before")
    @classmethod
    def _coerce_role(cls, v: Any) -> str:
        """``null`` means "the candidate did not say", not "reject this station".

        Same coercion, same reason, as ``ExperienceBase.coerce_role`` (#619).
        Without it a model honouring RULING V-0 — creating an absent station with
        only the stated fields — has its whole op dropped at ``_parse_ops``.
        """
        return v if isinstance(v, str) else ""


class UpsertProject(BaseModel):
    op: Literal["upsert_project"] = "upsert_project"
    ref: str
    target: str | None = None
    name: str
    # An existing work/volunteer id, OR a local ref, OR None (= standalone).
    parent: str | None = None
    role: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    url: str | None = None
    description: str | None = None


class UpsertVolunteer(BaseModel):
    op: Literal["upsert_volunteer"] = "upsert_volunteer"
    ref: str
    target: str | None = None
    organization: str
    role: str
    cause: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    description: str | None = None


class AddBullets(BaseModel):
    op: Literal["add_bullets"] = "add_bullets"
    # An existing id OR a local ref of a work/project/volunteer entity.
    target: str
    responsibilities: TextList = Field(default_factory=list)
    achievements: TextList = Field(default_factory=list)
    technologies: TextList = Field(default_factory=list)


class UpsertSkill(BaseModel):
    op: Literal["upsert_skill"] = "upsert_skill"
    name: str
    # MD-Q15 (Sorbet wave 2b) — the NEW INFORMATION's own words for the
    # capability, copied verbatim (a short noun phrase). On an answer turn
    # ``reconcile.skill_names.enforce_skill_names`` stores it, cut from the
    # answer, when ``name`` is not the person's word. Never written to the vault.
    said: str | None = None
    # RULING V-6 = A (ADR-046 amended 2026-10-08) — the `id` of the EXISTING
    # skill this op is, when the new information names it differently (a
    # translation, synonym, abbreviation) and adds evidence / a level / a span.
    # Without it the op could only re-create the skill under the new name
    # (E2E-3: 6/10 translated duplicates with reasoning off). A missing or
    # unknown target behaves exactly as before.
    target: str | None = None
    # #801 — the targeted skill's name as the model read it (see MatchExisting).
    existing: str | None = None
    category: str | None = None
    proficiency: str | None = None
    # Existing ids or local refs of experiences that demonstrate the skill.
    evidence: list[str] = Field(default_factory=list)
    # ADR-061 clause 3 — set by ``enforce_stance``, never by the reconciler LLM
    # itself. "confirmed": literal/alias grounding or a citation-verified LLM
    # adjudication. "unconfirmed": the testimony predicate could not confirm the
    # token (LLM said no/unclear, or adjudication failed) — the guard no longer
    # drops the op outright; the vault entity is written but never claimable.
    status: Literal["confirmed", "unconfirmed"] = "confirmed"
    # ``last_used`` was REMOVED here (RULING P2-1, 2026-09-11). #602/#620 added
    # it so a merge import would stop dropping a stated last-used date; step 2b
    # of the M-5 walk-through (``o3/prompt-health.md`` §2 and §5.8 row 8b) then
    # traced every consumer of ``Skill.last_used`` and found NONE — not CV
    # generation, not the Oracle, not completeness scoring, not the frontend.
    # The reconcile prompt never asked for it and ``schema_out`` already hid it,
    # so the op only ever carried a value a CV-extraction door had put in the
    # NEW INFORMATION dump. Removing it is invisible at every read surface.
    # ``schemas.profile.Skill.last_used`` STAYS: three extraction prompts still
    # ask for it, and the vault dump's bytes are pinned by the #688 model-matrix
    # goldens. Whether to read it or drop it too is a Vault collector line.
    # ADR-061 amended 2026-09-08 (#684) — a TRANSCRIBED span, never a computed
    # one. The applier stamps ``Skill.source = "transcribed"`` for a value that
    # arrives here (ADR-061 clause 7's vocabulary: computed | llm_estimated |
    # transcribed, where transcribed means "read off the source; nothing was
    # inferred").
    #
    # Why this field exists at all, against a recorded decision that it should
    # not: ``import_bridge.reconcile_import`` says, at ``_carry_skill_enrichment``
    # (#327), *"Adding those fields to the op is the wrong fix: the reconciler
    # LLM would then be emitting computed provenance, which ADR-062 reserves for
    # code."* That is correct for a COMPUTED span and does not reach a
    # transcribed one — which is the very distinction ADR-061 clause 7 drew. The
    # measured cost of having no home for a stated span: on the summary-seed
    # spike a cross-entry claim ("15+ years in GMP-regulated pharmaceutical
    # manufacturing IT") was DROPPED 10/10 on the detailed answer shapes and
    # welded onto the FIRST-NAMED station as a bullet 10/10 on the compact one —
    # a fifteen-year claim stored as a fact of a 2005-2011 position and
    # thereafter "grounded" for the Oracle.
    #
    # Precedence, pinned by test at both writers: a transcribed span WINS over a
    # computed one, and ``skill_enrichment``'s derivation fills only where the
    # transcription is absent. That is ADR-061 clause 5's ceiling logic read one
    # field to the left — where the candidate speaks, they win; where they are
    # silent, a derivation may fill the gap.
    years_experience: int | None = None

    @field_validator("years_experience", mode="before")
    @classmethod
    def _coerce_years(cls, v: Any) -> Any:
        """Accept ``"15"`` / ``15.0`` / ``"15+"``; refuse anything else to None.

        A model asked for a number will sometimes render the candidate's own
        "15+" verbatim. Refusing the whole op over that would drop the skill;
        refusing the FIELD keeps the skill and loses only the span, which is the
        direction every guard in this file fails in.
        """
        if v is None or isinstance(v, int):
            return v
        if isinstance(v, float):
            return int(v)
        if isinstance(v, str):
            digits = "".join(c for c in v if c.isdigit())
            return int(digits) if digits else None
        return None


class DemoteSkill(BaseModel):
    """ADR-063 clause 8(e) (amended 2026-08-08) — the candidate retracts a skill
    their vault holds as ``confirmed``; its ``status`` moves to ``denied``
    (ADR-061 amended 2026-08-08, #485).

    **Mark, don't delete.** The entry stays in the vault with its name,
    provenance and history — the record that the skill was once claimed is
    preserved per ADR-059's correction-is-a-new-fact rule — and the applier
    receipts the move like any other write.

    **Never emitted by the reconciler LLM.** Demotion is an *assert*-class act
    (it writes a negative statement about the candidate), so its trigger is a
    deterministic read of the model's own atomic ``denials`` declarations
    against the persisted vault — a fact, per ADR-062 clause 1 — computed by
    ``stance.demote_ops_for_denials`` inside the shared reconcile core. That is
    also why this ships as its own op rather than as ``UpsertSkill(status=
    "denied")``, the parametrised form ADR-063 leaves open: widening the
    upsert's status Literal would put ``denied`` in the *model's* vocabulary,
    where one hallucinated field could mint a denial nobody testified to. Ops
    the model emits are validated against this union, so an ``upsert_skill``
    carrying ``status: "denied"`` still fails validation and is dropped —
    fail-closed.

    ``name`` is the PERSISTED entry's own name, never the declared term, so the
    applier matches exactly and a demotion can never widen by containment.
    ``declared_denial`` records WHICH declared term demoted it (longest match
    first) for the receipt's provenance.
    """

    op: Literal["demote_skill"] = "demote_skill"
    name: str
    declared_denial: str | None = None


class UpsertCertification(BaseModel):
    op: Literal["upsert_certification"] = "upsert_certification"
    name: str
    issuing_organization: str | None = None
    date_obtained: str | None = None
    expiry_date: str | None = None
    credential_id: str | None = None
    credential_url: str | None = None
    status: Literal["confirmed", "unconfirmed"] = "confirmed"  # ADR-061 clause 3


class UpsertLanguage(BaseModel):
    op: Literal["upsert_language"] = "upsert_language"
    language: str
    level: str | None = None
    status: Literal["confirmed", "unconfirmed"] = "confirmed"  # ADR-061 clause 3


class UpsertEducation(BaseModel):
    op: Literal["upsert_education"] = "upsert_education"
    institution: str
    degree: str
    field: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    grade: str | None = None
    #: ADR-111 (#895) — fill-only, and append-only for the two lists.
    thesis_title: str | None = None
    relevant_coursework: TextList = Field(default_factory=list)
    bullets: TextList = Field(default_factory=list)


class UpsertPublication(BaseModel):
    op: Literal["upsert_publication"] = "upsert_publication"
    title: str
    type: Literal["publication", "patent"] = "publication"
    venue: str | None = None
    published_date: str | None = None
    doi: str | None = None
    url: str | None = None
    patent_number: str | None = None
    co_authors: TextList = Field(default_factory=list)


class UpsertStory(BaseModel):
    """ADR-055 — a signature story: challenge → mechanism → outcome → benchmark.

    Prompt rules only allow this when the SOURCE MATERIAL itself narrates the
    arc (never synthesized from a bare skill/tag). ``evidence`` references the
    experience the story happened in (existing ids or local refs), mirroring
    ``UpsertSkill.evidence``."""

    op: Literal["upsert_story"] = "upsert_story"
    title: str
    challenge: str
    mechanism: str
    outcome: str
    benchmark: str | None = None
    evidence: list[str] = Field(default_factory=list)


# ── Field / scalar ops ────────────────────────────────────────────────────────


class SetField(BaseModel):
    op: Literal["set_field"] = "set_field"
    target: str  # an existing id OR a local ref
    field: str
    value: Any = None


class SetPersonalInfo(BaseModel):
    op: Literal["set_personal_info"] = "set_personal_info"
    field: str
    value: Any = None


class SetSummary(BaseModel):
    op: Literal["set_summary"] = "set_summary"
    lang: Literal["de", "en"]
    text: str


# ── Conflict / confirmation ops ───────────────────────────────────────────────


class FlagConflict(BaseModel):
    """A two-value dispute the model raises instead of overwriting.

    ``field`` names either a SCALAR field of the ``target`` entity (``company``,
    ``end_date``, …) or — #218 — one of its BULLET LISTS (``responsibilities`` /
    ``achievements``), in which case ``existing``/``incoming`` carry the two
    contradicting bullet texts verbatim rather than field values. Both shapes
    land on the same ``Conflict`` channel; the applier attaches the resolved
    entity's id so the resolution endpoint can write back to that bullet.

    Deciding that two differently-worded bullets contradict is the reconciler
    model's judgement (ADR-062 clause 1) — no deterministic matcher may make it,
    which is why this is an op the model emits and not a post-pass.
    """

    op: Literal["flag_conflict"] = "flag_conflict"
    target: str
    field: str
    existing: Any = None
    incoming: Any = None
    #: U-1r (ADR-046 amended 2026-10-28) — for a BULLET conflict, the two
    #: values rule 13's test names, each copied from its own bullet. A weaker
    #: field, not a more powerful one: the engine checks the model's own
    #: declaration (``conflict_values.route_unchecked_conflicts``) and routes a
    #: bullet conflict it cannot check as an ``add_bullets`` of the incoming
    #: bullet. Ignored for a scalar conflict, whose sides ARE the values.
    values: list[Any] | None = None


# ADR-063 amended 2026-09-05, BUILT 2026-09-08 (#669) — the stable option
# vocabulary. A confirmation's OPTIONS are the IDENTITY the candidate's answer
# is matched on, so the identity may not be a rendered English string.
#
# Extended per ask family; every value that ever reaches
# ``session._skill_confirmation_decision`` must be a member.
OPTION_KEYS = ("distinct", "merge", "keep")

#: Keys the localized-payload fields occupy. Stripped from raw model output at
#: ``engine._parse_ops`` — see ``RequestConfirmation``'s docstring.
ADAPTER_ONLY_CONFIRMATION_FIELDS = (
    "question_i18n",
    "options_i18n",
    "option_keys",
)

#: MD-4 (security review, 2026-11-13) — the ``context`` half of the same rule.
#: The applier dispatches an ANSWER on ``context["kind"]`` for the code-built
#: families (denial scope, project parent, position title), and family 7 writes
#: ``context["items"]`` on a yes. A model-emitted confirmation may carry "any
#: helpful keys" (prompt rule 6) — never these. Stripped from its context at
#: both raw paths, with the adapter-only fields above. ``placement_turn``
#: (MD-SG15) is the turn a "which employer?" ask came from: the card answer
#: re-reads it as the person's own words, so only code may set it.
CODE_ONLY_CONTEXT_KINDS = ("denial_scope", "project_parent", "position_title", "no_figure", "language_level")
CODE_ONLY_CONTEXT_KEYS = ("items", "placement_turn")


class MatchExisting(BaseModel):
    """The reconciler's way to SAY "already there" (#707, ADR-046 amended
    2026-09-16) — model-emittable, writes nothing.

    The new information names an entity the profile already holds under another
    surface form — a translation ("English" for "Englisch"), a synonym, an
    abbreviation — and adds nothing new about it. Before this op the model's only
    channel for that judgement was SILENCE, and the import witness
    (``reconcile/import_witness.py``) cannot tell silence from dropping: on a
    DE→EN second-source import it listed nearly every entry of the second CV as
    ``no_op_carried_entry`` while the vault held every one of them (#707).

    ``target`` is the existing entity's id (the profile view the model reads keeps
    ids on EXISTING entries — ADR-078 strips them from the INCOMING block only);
    ``incoming`` is the incoming entry's name exactly as the new information
    writes it. Scope since ADR-046 amended 2026-10-07 (#715): every id-bearing
    section — for a job ``"Company / Role"``, for volunteering
    ``"Organization / Role"``, for a project its name — and for engagements only
    when the employer is merely named differently and the title is the same (a
    different TITLE stays rule 7's ``upsert_*(target=…)``). The import witness
    binds it target-first in every section (arm (c) sub-clause 3), with equal
    start months for engagements when both state one.

    The applier (``_apply_match_existing``) resolves ``target`` through
    ``resolve_any``, records ONE :class:`applire.schemas.profile.MatchReceipt`
    on ``ApplyResult.matched`` and mutates nothing. Never a ``set_field``: it
    fills nothing and overwrites nothing. On the IMPORT path only, the import
    bridge afterwards copies the bound incoming DOCUMENT entry's differing
    names onto the target as alternate names
    (``reconcile/alias_writer.record_bound_aliases``, ADR-046 am. 2026-10-07).
    """

    op: Literal["match_existing"] = "match_existing"
    target: str
    incoming: str
    # #801 (ADR-046 amended 2026-10-22) — the target's name as the model read
    # it off the profile. Optional on the op (an older or agent-built op still
    # validates); when present, the committer refuses a binding whose target id
    # names a different entry (`binding_guard.refusal`).
    existing: str | None = None


class RequestConfirmation(BaseModel):
    """A targeted question the reconciler asks instead of guessing (US185).

    **Two emitters, and only one of them may fill the localized half.** The
    model emits this op (prompt rule 6) with a plain ``question`` and plain
    ``options`` in the session's language — that is its whole vocabulary. The
    nine DETERMINISTIC builders (``apply.py`` x8, ``attribution.py`` x1) fill
    ``question_i18n`` / ``options_i18n`` / ``option_keys`` instead, and those
    three fields are **stripped from raw model output before validation**
    (``engine._parse_ops``), so a hallucinated ``option_keys`` cannot exist.

    That is ADR-063's own governing rule — *never widen an op the model can emit
    with a more powerful parameter* — applied to the 2026-09-05 amendment. The
    amendment's sketch said ``question``/``options`` "become {de, en} payloads";
    written that way the model would be filling a locale payload it cannot be
    held to, and ``option_keys`` (the identity a vault WRITE resolves on) would
    be model-supplied. The three decided clauses are unchanged: stable keys, a
    language-independent persisted form, door parity.

    ``options`` and ``options_i18n``/``option_keys`` are positionally paired
    when the localized half is present: index *i* of each names the same choice.
    """

    op: Literal["request_confirmation"] = "request_confirmation"
    question: str
    options: list[str] = Field(default_factory=list)
    context: dict = Field(default_factory=dict)
    #: ``{"de": …, "en": …}`` — the language-independent question. Adapter-only.
    question_i18n: dict[str, str] | None = None
    #: One ``{"de": …, "en": …}`` per entry of ``options``. Adapter-only.
    options_i18n: list[dict[str, str]] | None = None
    #: One stable key per entry of ``options`` (``OPTION_KEYS``). Adapter-only.
    #: Empty means "resolve by the pre-#669 English substring matcher", which is
    #: exactly the back-compat path a model-emitted confirmation takes.
    option_keys: list[str] = Field(default_factory=list)

    def rendered(self, lang: str) -> tuple[str, list[str]]:
        """This reader's view of the ask — see
        :func:`applire.schemas.profile.render_localized_confirmation`, which is
        the one implementation all three carriers of this form delegate to."""
        return render_localized_confirmation(
            question=self.question,
            options=list(self.options),
            question_i18n=self.question_i18n,
            options_i18n=self.options_i18n,
            lang=lang,
        )


class SeparateMatch(BaseModel):
    """The candidate says a recognised match is wrong — ADAPTER-ONLY (#717).

    ADR-063 amended 2026-10-07, clause 4; founder ruling V-2 = A ("Nicht
    dasselbe" on the import summary). Names ONE `MatchReceipt` by the pair it
    recorded (``entity_id`` + the ``incoming`` name, compared with ``_norm``);
    the applier takes the NEWEST such receipt that is not undone and not a
    language-name-table pair, removes every alternate name THAT binding
    recorded (``aliases_added``, where still present), and appends the incoming
    entry (the receipt's ``incoming_entry``, else a minimal one built from
    ``incoming``) as its own entry with a fresh id — WITHOUT the identity
    instruments, because the candidate has just ruled the two different.
    Both steps are receipted on this batch's ``changes`` (one history record),
    and the receipt is stamped ``undone_at``.

    Never model-emittable: a hallucinated separation would split one real entry
    into two on the strength of nothing.
    """

    op: Literal["separate_match"] = "separate_match"
    entity_id: str
    incoming: str


class ConfirmMatch(BaseModel):
    """The candidate says a recognised match is right — ADAPTER-ONLY (FS-6).

    Hazelnut build 4, ruling V-4 = A: the import summary asks "Ist A dasselbe
    wie B?" for each recognised pair; "Ja" stamps ``confirmed_at`` on every
    receipt of the pair (same pair predicate as :class:`SeparateMatch`), so the
    question is not asked again. Writes nothing in the vault sections. Never
    model-emittable.
    """

    op: Literal["confirm_match"] = "confirm_match"
    entity_id: str
    incoming: str


class WithdrawDenial(BaseModel):
    """The candidate withdraws one of their denials — ADAPTER-ONLY (G-5).

    ADR-059 amended 2026-10-24, building the 2026-07-26 un-denial act (cl. 1–4):
    the speaker decides, never the system. Reached only from an explicit
    candidate act — My Profile's confirmed "Zurücknehmen", or the answer
    ``cv_holds`` to a parked "Stimmt deine frühere Angabe noch?" item — and
    never model-emittable: ``engine._parse_ops`` validates model JSON against
    ``ReconcileOp`` alone, so a hallucinated ``{"op": "withdraw_denial"}`` is
    dropped before it is an object (the guard ``DemoteSkill`` relies on).

    **Reach: exactly one EXISTING ``metadata.denied_concepts`` record**, matched
    by ``ats_audit._norm`` (the normaliser ``record_denials`` dedupes with). A
    miss is a no-op — it never widens by containment and never mints. The
    record moves verbatim to ``metadata.withdrawn_denials`` (mark, don't erase);
    a vault skill the denial DECLARES and that sits at ``denied`` returns to
    ``confirmed`` unless another active denial still declares it (ADR-061
    amended 2026-08-08: nothing else leaves ``denied``). Receipts ride the
    denial channel, never ``changes``.
    """

    op: Literal["withdraw_denial"] = "withdraw_denial"
    concept: str


class ReplaceSection(BaseModel):
    """A human replaces one whole section of the vault — ADAPTER-ONLY.

    ADR-063 clause 8(e) / the 2026-08-09 amendment clause 1 (#480 design §4.1).
    This is the typed form of the act the PATCH intake has always performed, and
    routing it through the committer is how the CV section editor's remaining
    truthfulness exposure closes: the editor calls ``patch_profile_section``
    (#336), so once THIS is the op that intake emits, every manual document edit
    inherits the committer's invariant set transitively (FMEA SF-VAULT.4's write
    half; the read-side release corpus is PR 4).

    **Semantics — exactly today's PATCH contract, no policy moved:**

    * ``section`` in ``OBJECT_SECTIONS`` (``personal_info``,
      ``professional_summary``) takes RFC-7386-style **merge-patch** (#178):
      supplied keys win, an explicit ``null`` clears a field, an omitted key
      keeps its current value. A partial object must never wipe what it did not
      mention.
    * every other section is a list and is **replaced wholesale** — which is
      what both doors advertise ("always send the complete list").

    **Guarded by the section vocabulary.** ``section`` validates against
    ``VAULT_SECTIONS``, so ``metadata`` — ``denied_concepts``,
    ``enrichment_history``, the parked lists — is structurally unreachable: a
    section replace can never release a persisted denial or forge its own audit
    trail. That is the same reason ``SetProfileMeta`` (PR 7) carries a key enum
    rather than a free-form path.

    **Adapter-only, and that is what makes deletion safe.** It lives in
    ``DecisionOp``; ``engine._parse_ops`` validates raw model JSON against
    ``ReconcileOp`` alone, so a hallucinated ``{"op": "replace_section", …}`` is
    dropped before it is ever an object. The model can therefore never emit a
    deletion — only a human editing a section can (as they always could).

    **Deletions are diffed and receipted, not refused** (§7.7 ruling, ADR-063
    amended 2026-08-09 clause 8). Removal is already expressible through today's
    PATCH — this is the same capability with a per-entry receipt instead of one
    opaque blob, which is the defect it closes. Whether removal-shaped diffs
    should instead be refused and routed through an explicit confirmed
    ``RemoveEntry`` act is **deferred to Finetuner (#507)**; it is not
    re-argued here.
    """

    op: Literal["replace_section"] = "replace_section"
    section: str
    #: The section payload. ``Any`` because the sections are heterogeneous (a
    #: dict for the two object sections, a list of entry dicts otherwise); the
    #: applier round-trips it through ``MasterProfileData`` exactly as the PATCH
    #: intake always did, so schema validation is unchanged.
    value: Any = None
    #: The profile's `updated_at` as the GET the edit was composed against
    #: returned it (ADR-063 amended 2026-08-25, E055 / JF-F-H1.6). `None` —
    #: every pre-E055 caller — keeps last-write-wins. A value is compared by
    #: the COMMITTER against `record.updated_at` before any op is applied and
    #: refused with `StaleEditError` when the profile has moved. The applier
    #: never reads it: `apply_ops` stays pure. (Was `basis_digest`, carried and
    #: enforced by nothing; the product decision it deferred is now taken.)
    basis_updated_at: datetime | None = None

    @field_validator("section")
    @classmethod
    def _section_must_be_editable(cls, value: str) -> str:
        if value not in VAULT_SECTIONS:
            raise ValueError(
                f"Invalid section '{value}'. Valid: {sorted(VAULT_SECTIONS)}"
            )
        return value

    @property
    def is_object_section(self) -> bool:
        """Whether this section merge-patches (#178) instead of replacing."""
        return self.section in OBJECT_SECTIONS


class ResolveField(BaseModel):
    """The candidate answers a dispute the system raised — ADAPTER-ONLY.

    ADR-063 clause 8(e) / the 2026-08-09 amendment clause 1 (#480 design §4.2).
    This is the **authorised overwrite**: the one op allowed to write over a
    populated field, which ``_apply_set_field``'s fill-only rule exists to
    refuse. A reconciler that could overwrite would silently replace attested
    facts, so it may only FILL; a real disagreement is parked on the conflict
    channel and comes back here once the human has decided.

    **The load-bearing guard is not a flag on this op — it is the dispute.**
    ``conflict_id`` must resolve to an OPEN (unresolved) ``Conflict`` on the
    profile the applier is writing, and the op's ``section``/``field``/``target``
    must describe THAT dispute. Both halves matter:

    * without the open-conflict lookup, ``ResolveField`` degenerates into a
      free overwrite primitive that any future caller could reach for;
    * without the identity check, one open conflict about a role title would
      authorise an overwrite of an unrelated field — the authority is *this*
      dispute, not "a dispute exists".

    A resolved conflict is spent authority: answering the same dispute twice
    cannot authorise a second overwrite.

    ``metadata`` is refused outright, as it is for ``ReplaceSection`` — a
    dispute may never become a write to ``denied_concepts`` or
    ``enrichment_history``.

    **The winning value comes from the dispute record, not from this op.**
    ``resolution`` names which side won; ``value`` carries the candidate's own
    text and is read **only** for ``"manual"``. So an adapter cannot claim
    "incoming" while smuggling different content — for the two non-manual
    resolutions the applier reads ``existing_value``/``incoming_value`` off the
    conflict it just authenticated.

    **Adapter-only.** It lives in ``DecisionOp``; ``engine._parse_ops``
    validates raw model JSON against ``ReconcileOp`` alone, so a hallucinated
    ``{"op": "resolve_field", …}`` is dropped before it is ever an object — the
    same rule that keeps ``DemoteSkill`` and ``ReplaceSection`` out of the
    model's vocabulary. Only a human answering a question reaches this.

    Absorbs ``services.profile.resolve_conflict``, and with it the #218
    bullet-list surgery, which becomes unit-testable for the first time by
    moving into the applier.
    """

    op: Literal["resolve_field"] = "resolve_field"
    #: The dispute being answered. THE authority — see the class docstring.
    conflict_id: str
    #: The disputed entity's id for list sections (``None`` for object sections
    #: and for pre-#218 conflicts that carry no entity identity).
    target: str | None = None
    #: The conflict's own section. Not validated against ``VAULT_SECTIONS``:
    #: ``_apply_flag_conflict`` records ``""`` when the target did not resolve,
    #: and such a dispute must still be answerable (it writes nothing).
    section: str
    field: str
    #: The candidate's own text. Read only when ``resolution`` is ``"manual"``
    #: or ``"merge"`` (the merged sentence the candidate confirmed or edited).
    value: Any = None
    #: ADR-099 cl. 11 (Hazelnut build 5, UAT-1) adds two outcomes:
    #:
    #: * ``"both"`` — "Beide behalten": on a bullet LIST the existing bullet
    #:   stays and the incoming one is added beside it; on an identity field of
    #:   a work / volunteer entry (RULING A1-i1) a second entry is created (the
    #:   first entry's identity fields with the disputed field set to the
    #:   incoming value, no bullets) and the pair is recorded as kept-separate.
    #:   Any other field refuses it (nothing to keep "both" of).
    #: * ``"merge"`` — "Zusammenführen": a bullet LIST only; ``value`` replaces
    #:   the contested pair (no code check of the sentence, ADR-099 am. 2026-11-02,
    #:   M-1e — the candidate confirmed it); the receipt names
    #:   both originals and the door takes a MERGE snapshot (one undo).
    #: * ``"same"`` (ADR-110, #889) — "Dasselbe, nur in zwei Sprachen": a name
    #:   field only (``names.NAME_FIELDS``); both wordings are recorded, each for
    #:   its language, the stored value stays; MERGE snapshot (one undo).
    resolution: Literal["existing", "incoming", "manual", "both", "merge", "same"]
    #: ADR-110 — read for ``"same"`` only, and only where the dispute itself carries
    #: no language tags: the tags the person was shown (``Conflict.languages``).
    languages: dict[str, str | None] | None = None


class ResolveConfirmation(BaseModel):
    """The candidate answers a parked N-option confirmation — ADAPTER-ONLY.

    ADR-063 clause 8(e) / the 2026-08-09 amendment clause 1 (#480 design §4.5).
    Bookkeeping plus a receipt: the chosen option is recorded on the enrichment
    trail and the parked ask is cleared from
    ``metadata.pending_confirmations``, so no later session re-asks it.

    **Deliberately not folded into ``SetProfileMeta``.** That op may never
    reach ``metadata`` — its key enum is what stops a metadata write from ever
    being able to release a denial or forge an audit trail. This op's applier
    touches exactly one metadata list through the committer's controlled path
    and nothing else, which is a different (and much narrower) capability than
    "write a metadata key".

    It also completes the **park+clear lifecycle** #480 PR 2 could only half
    build: with a durable clear in the vocabulary, `commit_ops` parks every
    intake's asks unconditionally, and the interview's own in-session
    resolution (#187) clears the park through this op rather than by mutating
    the parked list in place.

    Adapter-only for the usual reason: a hallucinated
    ``{"op": "resolve_confirmation", …}`` would let the model close a question
    the candidate never answered.
    """

    op: Literal["resolve_confirmation"] = "resolve_confirmation"
    confirmation_id: str
    chosen_option: str


class AddRole(BaseModel):
    """The candidate started a new job — ADAPTER-ONLY.

    ADR-063 amended 2026-08-09 (third entry), ruled after #480 PR 6's code
    contact refuted the design's assumption that ``add_role`` was expressible
    with the reconciler's ``UpsertWork``. Two independent refutations, both
    reproduced before the ruling:

    * **ordering.** ``_apply_upsert_work`` APPENDS; the post-hire intake has
      always inserted at index 0 — and nothing in the backend or the frontend
      sorts ``work_experience``, so array order is what the profile page renders
      and what the CV generator is handed. Routed through the upsert, a
      just-started job would appear at the BOTTOM of the CV.
    * **identity.** ``_apply_upsert_work`` runs ``classify_engagement_dupe`` for
      every entry the reconciler did not target. On an internal promotion (same
      employer, new title) the verdict is AMBIGUOUS: a confirmation is parked
      and no entry is created at all, leaving the door's required
      ``new_role_id`` with no value.

    The second one is the interesting half, because it is not an accident. The
    dupe guard exists precisely because **the LLM owns entity identity**
    (ADR-046) and must be second-guessed when it says "new entry". Here the
    HUMAN says it — they typed their new employer into the post-hire form — and
    §7.4's ruling already holds that the committer never re-adjudicates direct
    user input (``grounding=None`` → a direct act → ``confirmed``, ADR-061
    clause 2). A guard built for model output has no business in front of an
    act the candidate performed.

    So the act becomes its own op, on the ``ApplyImportMerge`` precedent: when
    an intake is not expressible in the existing vocabulary, the honest remedy
    is a typed, auditable act inside it — never a ``profile_override``-style
    bypass, and never widening a model-emittable op with a more powerful
    parameter (the governing rule below).

    **Deliberately narrow.** It states one role and nothing else: no bullets, no
    skills, no end date, no target to merge into. Everything else about the
    write — the trail, the completeness recompute, ``last_updated``, the
    persisted-denial re-floor — belongs to the committer's invariants, which is
    exactly what routing this writer buys. ``metadata`` is unreachable by the
    op itself.

    **Adapter-only.** It lives in ``DecisionOp``; ``engine._parse_ops``
    validates raw model JSON against ``ReconcileOp`` alone, so a hallucinated
    ``{"op": "add_role", …}`` is dropped before it is ever an object. The
    reconciler keeps ``upsert_work`` — "this role exists", dupe-guarded — and
    does not also get the un-adjudicated form that would mint a job at the top
    of the CV with nothing in front of it.

    ``is_current=True`` is part of the ACT, not a parameter: a just-started role
    IS the current position (#155), and saying so explicitly is what keeps the
    enrichment loop from re-asking an end date that does not exist yet. The
    inverse act is :class:`CloseRole`, and the two travel in one batch.
    """

    op: Literal["add_role"] = "add_role"
    #: The id the new entry WILL carry. Minted by the op so a pure adapter can
    #: answer the door's ``new_role_id`` before the committer runs, without
    #: scraping it back out of the receipts.
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    company: str
    role: str
    start_date: str | None = None
    location: str | None = None
    industry_context: str | None = None


class CloseRole(BaseModel):
    """A role has ended — ADAPTER-ONLY.

    ADR-063 clause 8(e) / the 2026-08-09 amendment clause 1 (#480 design §4.3).
    The 2026-07-29 amendment named three writes the op vocabulary could not
    express; this is the one it called *"a boolean flip (``role_add`` closing a
    role)"*. ``_apply_set_field`` is fill-only by design
    (``if not _is_empty(current): return``), so nothing in the vocabulary could
    move a populated ``is_current`` from ``True`` to ``False``.

    **Named for the act, not the mechanism.** The design considered and rejected
    the obvious primitive: a generic ``SetBool(target, field, value)`` would fix
    the same mechanical gap and hand every future caller a way to flip any
    boolean on any entity. An op's name is a large part of its guard — a caller
    reaching for ``CloseRole`` has to mean *"this role ended"*, and a reviewer
    reading a batch can see what was asserted about the candidate.

    **The #155 tri-state lives here and nowhere else.** ``is_current`` is
    tri-state — ``None`` unknown, ``True`` current, ``False`` known-ended — and
    the convention was previously re-implemented at each writer that cared
    (``role_add``'s close loop, the extraction prompts, the reconciler's
    ``UpsertWork``). Two rules follow from the act, and both are asserted by the
    applier:

    * **the flag is the act, so it is authoritative.** A close writes
      ``is_current = False`` even over a populated ``True``. Nothing else in the
      vocabulary may.
    * **the date is a separate fact, so it stays fill-only.** ``end_date`` is
      optional: *"this role ended and I do not know when"* is a real state, and
      recording it as ``is_current=False`` + ``end_date=None`` keeps the
      end-date GAP open (``completeness.field_present`` only suppresses that gap
      for ``is_current is True``) instead of hiding it behind the flag. And a
      role that already carries an end date is never re-dated here: changing an
      attested date is a CORRECTION, which is ``ResolveField``'s authorised
      overwrite or a human section edit — not a close.

    **Scoped to ``work_experience``.** ``is_current`` is inherited from
    ``ExperienceBase``, so projects and volunteer activities carry the field
    too; this op resolves its ``target`` against work entries alone. Reach wider
    than the act's own name is exactly how a named op decays into the power
    primitive the design rejected.

    **Adapter-only.** It lives in ``DecisionOp``; ``engine._parse_ops``
    validates raw model JSON against ``ReconcileOp`` alone, so a hallucinated
    ``{"op": "close_role", …}`` is dropped before it is ever an object. Ending a
    role is a statement about the candidate's PRESENT — a model that could emit
    one could retire a job the candidate still holds, and the CV built from that
    vault would say so.

    Absorbs ``role_add``'s ``is_current`` close loop.
    """

    op: Literal["close_role"] = "close_role"
    #: The work entry that ended — an existing id, or a local ref from this
    #: batch.
    target: str
    #: The day the role ended, when it is known. ``None`` records *ended, date
    #: unknown* and deliberately leaves the end-date gap open.
    end_date: str | None = None
    #: Why. Required: an adapter-only act states its ground, and this reaches
    #: the candidate's "what changed & why" surface as the receipt's rationale.
    reason: str


class SetProfileMeta(BaseModel):
    """The candidate suppresses a completeness gap — ADAPTER-ONLY.

    ADR-063 clause 8(e) / the 2026-08-09 amendment clause 1 (#480 design §4.4).
    The 2026-07-29 amendment named three writes the op vocabulary could not
    express; this is *"a profile-level metadata write"*. It absorbs the
    ``na_fields`` writer (``routers/profile_enrich.mark_gap_na``), which edited
    ``profile_json`` as a raw dict — no trail, no completeness recompute, no
    denial floor, and no round-trip guarantee.

    **The load-bearing guard is the ``key`` ENUM, and it is the whole point.**
    A free-form ``SetProfileMeta(path, value)`` — the obvious general shape —
    would be able to address ``metadata.denied_concepts`` (releasing a denial
    the candidate gave testimony for) and ``metadata.enrichment_history``
    (forging its own audit trail). Both are catastrophic and neither is
    reviewable, because the reach would be decided at each call site instead of
    by the type. ``Literal["na_fields"]`` is therefore not a convenience: it is
    the mechanism, and it may never gain a member that reaches ``metadata.*``.

    Note the two blocks are one letter apart (#509, deferred): ``key`` addresses
    the ``_meta`` SIDECAR (:class:`~applire.schemas.profile.ProfileMetaBlock` —
    the candidate's own N/A suppressions, #505), never the ``metadata`` block
    that holds the denial record and the trail. ``metadata`` is reachable by no
    op at all; the two narrow exceptions carved out for the interview's
    bookkeeping are :class:`MarkProbeAsked` and :class:`EscalateDenialLevel`,
    each of which reaches exactly one field of one existing record.

    ``mode`` is a second one-member enum, for the same reason. Un-suppressing a
    gap — the candidate deciding an N/A field applies after all — is a real act,
    but it is a different one, and an op that can both add and remove is an op
    whose reach has to be re-argued at every call site. Appending is the only
    thing the writer this absorbs ever did.

    Semantics: **idempotent append-if-absent of one string.** Marking the same
    gap N/A twice leaves one entry and produces no second receipt, exactly as
    the raw writer's ``if current_gap not in existing_na`` did.

    **Adapter-only.** It lives in ``DecisionOp``; ``engine._parse_ops``
    validates raw model JSON against ``ReconcileOp`` alone, so a hallucinated
    ``{"op": "set_profile_meta", …}`` is dropped before it is ever an object.
    Suppressing a gap is the CANDIDATE saying "this does not apply to me"; a
    model that could emit one could silently hide a gap it was unable to fill.
    """

    op: Literal["set_profile_meta"] = "set_profile_meta"
    #: The `_meta` sidecar key being written. THE guard — see the docstring.
    key: Literal["na_fields"]
    #: The completeness-gap string the candidate marked not-applicable.
    value: str
    #: Append-only, by construction. See the docstring on why removal is not a
    #: mode of this op.
    mode: Literal["append"] = "append"


class MarkProbeAsked(BaseModel):
    """The ONE permitted transfer probe has been ISSUED — ADAPTER-ONLY.

    ADR-063 amended 2026-08-09 (third entry) / #480 PR 7, deferred here from
    PR 2 by the design's own ruling: ``metadata.*`` is op-unreachable by design
    and ``TurnGrounding`` is candidate testimony, so an ADR-064 bookkeeping
    write needed the metadata-writer family to be designed as a whole before it
    could be routed.

    Absorbs ``session._mark_probe_asked``. What it records is *"we asked"*,
    never *"they denied"* — the distinction ADR-064's finding-fix is built on:
    the flag is written the instant the probe is issued, independent of how the
    answer is later classified, so an abandoned session cannot lose it and a
    later genuine denial of the same concept cannot re-trigger a probe the
    candidate already received.

    **Reach: one boolean, on one EXISTING record.** It cannot create a
    ``DeniedConcept``, cannot delete one, and cannot move ``denial_level`` —
    that last one is :class:`EscalateDenialLevel`'s single act, and even that
    one only goes one way. Addressing is by ``ats_audit._norm``, the same
    normaliser ``record_denials`` dedupes with, so bookkeeping and testimony can
    never disagree about which record they mean.

    **It fails safe rather than minting.** The ADR-064 M4 finding-fix made
    ``_select_denial_probe_concept`` require a durable record before it will
    select a concept, so reaching "no durable entry" here is a contract
    violation by the caller. The response is a quiet no-op, preserved verbatim
    through the routing: inventing a denial record from bookkeeping alone, with
    no candidate statement behind it, would durably attribute testimony the
    candidate never gave — strictly worse than an unrecorded "we asked".

    **Adapter-only.** A hallucinated ``{"op": "mark_probe_asked", …}`` is
    dropped at ``engine._parse_ops``. A model that could emit one could retire
    the candidate's ONE remaining chance to surface adjacent experience, by
    claiming a question that was never asked.
    """

    op: Literal["mark_probe_asked"] = "mark_probe_asked"
    #: The denied concept whose probe was issued. Matched against an EXISTING
    #: ``metadata.denied_concepts`` entry; a miss is a no-op.
    concept: str


class EscalateDenialLevel(BaseModel):
    """Elicitation is exhausted for a denied concept — ADAPTER-ONLY.

    ADR-063 amended 2026-08-09 (third entry) / #480 PR 7; deferred from PR 2
    alongside :class:`MarkProbeAsked` and for the same reason. Absorbs the
    ``denial_level`` escalation ``services/session.py`` performed inline: a
    SECOND, genuine denial of the concept a transfer probe was about bumps its
    durable level ``direct → partial`` (ADR-064 — "adjacent is ruled out too,
    the question is exhausted").

    **Reach: one monotonic transition, plus its ``date`` stamp.** The monotonic
    rule is not a validated argument on this op — it is the ABSENCE of one.
    There is no ``level`` parameter, so there is no spelling of this op that
    requests ``partial → direct``: a later, weaker probe (or a caller that
    simply did not run the follow-up) can never erase that elicitation was
    already exhausted on an earlier turn.

    **One implementation of that rule, not two.** The applier delegates to
    ``stance.record_denials(..., level_only=True)``, which has owned the
    no-downgrade invariant since the ADR-064 F1 finding-fix. Inlining the branch
    here would give the vocabulary a second copy of a rule that must not be able
    to drift — so this op is deliberately a *routing* of that function, not a
    reimplementation of it. ``level_only`` also carries the two refusals this
    act needs: a concept with no durable record is a no-op (nothing to escalate
    FROM — never mints), and ``statement``/``source`` are never written (#348 —
    the candidate's verbatim testimony is write-once; the level is bookkeeping,
    not testimony content).

    **The receipt is a DENIAL receipt, never a change** (ruling 3, #231's rule
    extended to the committer). An escalation is the candidate ruling MORE out.
    Landing it on ``changes`` would make it read as "gap addressed" to the four
    gates that read ``bool(changes)`` — including ``agent_bridge``'s ledger
    upgrade, where a retraction counting as a change requests an upgrade with
    the candidate's own denial sentence as its backing evidence (the ADR-059
    run-#7 blocker, #352).

    **Adapter-only.** A hallucinated ``{"op": "escalate_denial_level", …}`` is
    dropped at ``engine._parse_ops``. The trigger for this act is a
    deterministic read of which concept the probe was about against the
    reconciler's own atomic denial declarations — a fact (ADR-062 clause 1),
    never a judgement the model gets to make about its own output.
    """

    op: Literal["escalate_denial_level"] = "escalate_denial_level"
    #: The probed concept the candidate denied a second time. Matched against an
    #: EXISTING ``metadata.denied_concepts`` entry; a miss is a no-op.
    concept: str


class ApplyImportMerge(BaseModel):
    """The import path's whole-merge act — ADAPTER-ONLY, IMPORT-ONLY.

    ADR-063 amended 2026-08-09 (second entry) clause 1, ruled after #480 PR 2's
    code contact refuted the design's assumption that the import writers were
    op-expressible. They are not, and cannot be made so:

    * ``reconcile_import`` returns a FINISHED merged profile, not ops — its
      segmented fallback (ADR-047) folds N reconcile calls into one accumulated
      result and keeps no single applicable batch;
    * two of its deterministic post-passes write **computed provenance** —
      ``_union_certifications`` (#190) and ``_carry_skill_enrichment`` (#327,
      which sets ``skills[].years_experience`` / ``source``). ADR-062 reserves
      computed provenance for code, which is exactly WHY the model-emittable
      ``UpsertSkill`` deliberately carries neither field. No sequence of the
      reconciler's ops can reproduce an import.

    So the act itself becomes the op: this carries the bridge's computed merged
    profile plus the receipts (``changes``) and the US161 merge statistics
    (``reconciliation``) only the intake can compute, and the applier installs
    it wholesale. Three properties make that safe:

    1. **Model-unemittable by construction.** It lives in ``DecisionOp``, and
       ``engine._parse_ops`` validates raw model JSON against ``ReconcileOp``
       alone — a hallucinated ``{"op": "apply_import_merge", …}`` is dropped
       before it is ever an object (regression-pinned, exactly as ``DemoteSkill``
       is since PR 1).
    2. **ADR-062 is satisfied**: deterministic code computed every field of
       ``merged``; no LLM ever emits this shape.
    3. **It is not the laundering shape PR 3 closes.** Laundering is *hand-typed
       document text* reaching the vault unguarded. This is the trusted
       deterministic merge whose output ALREADY was the persisted state before
       PR 2 — now with the committer's invariant set, the ADR-042 snapshot
       parameter and the ADR-063 clause-6 write token around it.

    Rejected alternative (recorded so it is not re-proposed): a
    ``profile_override`` parameter on ``commit_ops``. Same effect, but it would
    break the "``apply_ops`` is the only path" claim as a sanctioned BYPASS
    rather than as a typed, auditable act inside the vocabulary.

    Deliberately powerful, therefore deliberately narrow: import intakes only.
    """

    op: Literal["apply_import_merge"] = "apply_import_merge"
    #: The finished merged profile. Installed wholesale — the applier does not
    #: re-decide any of it.
    merged: MasterProfileData
    #: The merge's per-decision receipts (``MergeResult.changes``, or the
    #: summary fallback ``_enrichment_from_merge`` substitutes when the merge
    #: produced no structured change).
    changes: list[FieldChange] = Field(default_factory=list)
    #: US161 (ADR-041 amended) — per-entity {extracted, stored, delta}, captured
    #: at merge time so silent data loss (FMEA JF-M-3.3) stays detectable on the
    #: profile-health surface. Merge records only; the committer copies it onto
    #: the ``EnrichmentRecord`` it mints because no other intake can compute it.
    reconciliation: dict[str, dict[str, int]] | None = None
    #: #615 (ADR-063 amended 2026-08-28, second entry) — the carried-predicate
    #: facts ``reconciliation`` above is derived from, riding the identical
    #: path (``MergeResult.not_applied`` -> here -> ``ApplyResult.not_applied``
    #: -> the committer's ``EnrichmentRecord.not_applied``) so the doors' fact
    #: and the hub's count can never disagree about the same merge.
    not_applied: list[ImportNotApplied] = Field(default_factory=list)
    # #707 — the merge's `match_existing` receipts, riding the same path as
    # `not_applied` (only the intake computes them; empty for every other batch).
    matched: list[MatchReceipt] = Field(default_factory=list)
    #: ADR-063 amended 2026-12-23 (TF-5) — the ``updated_at`` of the row the
    #: merge was computed from. ``commit_ops`` compares it with a fresh read and
    #: refuses (``ProfileMovedDuringImportError``) when the row moved: installing
    #: the merge would overwrite that change. ``None`` = not checked.
    basis_updated_at: datetime | None = None
    #: The same check for a first import: the merge expects no profile yet.
    expects_no_profile: bool = False
    #: D-B3V6 (ruling V-3 = A) — bullets the restatement check held back.
    restated: list[RestatedReceipt] = Field(default_factory=list)
    kept_separate: list[KeptSeparateReceipt] = Field(default_factory=list)  # FS-6
    #: 783:L41 (ADR-021/ADR-063 amended 2026-10-20) — the ingest's extraction
    #: review outcome, riding the same path as ``reconciliation`` (only the
    #: intake knows it) onto the committer's ``EnrichmentRecord``.
    extraction_review: ExtractionReview | None = None


# ── Discriminated unions, split by EMITTER ────────────────────────────────────
#
# ADR-063 (amended 2026-08-09) clause 1 — two unions, and the boundary between
# them is *who constructs the op*:
#
#   ``ReconcileOp``  ops the reconciler LLM may emit. This is the union raw
#                    model JSON is validated against (``engine._parse_ops``), so
#                    anything NOT in it is dropped as a hallucination.
#   ``DecisionOp``   adapter-only ops. Never parsed from model output; only ever
#                    constructed as typed objects by deterministic code.
#   ``CommitOp``     the committer's / applier's vocabulary — the union of both.
#
# Governing rule: **never widen an op the model can emit with a more powerful
# parameter**, and never leave an adapter-only op inside the model's union.
# ``DemoteSkill`` violated the second half on `main`: it sat in ``ReconcileOp``
# while its own docstring said the model never emits it, so a hallucinated
# ``{"op": "demote_skill", …}`` passed validation and demoted a real, attested
# skill to ``denied`` — a negative statement about the candidate nobody
# testified to (proposed FMEA row SF-VAULT.10, #480 PR 1). It now lives in
# ``DecisionOp``; ``stance.demote_ops_for_denials`` constructs it directly and
# is unaffected.
#
# ``ApplyImportMerge`` joined ``DecisionOp`` in PR 2 for the same reason and by
# the same rule: it is constructed only by the import writers, it is far more
# powerful than anything the model may say, and the split is what guarantees a
# hallucinated ``apply_import_merge`` can never reach the applier.
#
# ``ReplaceSection`` joined in PR 3, and the split is what makes its deletion
# semantics safe: replacing a section can DROP entries, so if the model could
# emit one, a hallucinated ``replace_section`` would be a silent way to delete
# vault facts nobody retracted. Only a human editing a section reaches it.
#
# ``ResolveField`` and ``ResolveConfirmation`` joined in PR 5. Both encode an
# act only a human can perform — answering a question the system asked — so a
# model-emittable form would let the reconciler both raise a dispute and decide
# it, and (for ``ResolveField``) overwrite an attested field while doing so.
#
# ``AddRole`` and ``CloseRole`` joined in PR 6, the two halves of the post-hire
# act. ``AddRole`` is the un-adjudicated form of a write the reconciler may only
# make dupe-guarded: the guard is there because the MODEL owns entity identity,
# and a human filling in the post-hire form owns it themselves. Model-emittable,
# it would be a way to mint a job at the top of the CV with no guard in front of
# it — which is the same reason `ApplyImportMerge` is adapter-only.
#
# ``CloseRole`` is the only op allowed to overwrite a
# populated ``is_current``, and what it asserts is a statement about the
# candidate's PRESENT: a hallucinated ``close_role`` would retire a job they
# still hold, and every document built from that vault would repeat it. The
# reconciler already has the model-side way to say "this role is ongoing"
# (``UpsertWork.is_current`` / a fill-only ``set_field``); it does not get the
# authoritative way to say the opposite.

_MODEL_EMITTABLE = (
    UpsertWork,
    UpsertProject,
    UpsertVolunteer,
    AddBullets,
    UpsertSkill,
    UpsertCertification,
    UpsertLanguage,
    UpsertEducation,
    UpsertPublication,
    UpsertStory,
    SetField,
    SetPersonalInfo,
    SetSummary,
    FlagConflict,
    MatchExisting,
    RequestConfirmation,
)

# ``SetProfileMeta``, ``MarkProbeAsked`` and ``EscalateDenialLevel`` joined in
# PR 7 — the metadata-writer family. All three are statements the SYSTEM or the
# CANDIDATE makes and the reconciler never does: suppressing a completeness gap
# ("this does not apply to me"), recording that the one permitted transfer probe
# was issued, and recording that elicitation on a denied concept is exhausted.
# Two of them write the vault's record of what the candidate ruled OUT, which is
# the surface a model must never be able to reach — a hallucinated escalation
# would close down the candidate's own chance to surface adjacent experience,
# and a hallucinated suppression would hide a gap the system failed to fill.

# Adapter-only ops. PR 3 added ``ReplaceSection``; PR 5 added ``ResolveField``
# and ``ResolveConfirmation``; PR 6 added ``AddRole`` and ``CloseRole``; PR 7
# added the metadata-writer family.
class SetAvailability(BaseModel):
    """D-B3V7 (ADR-063 amended 2026-10-22; rulings 787:L3 + V-4) — write the
    candidate's notice period / earliest start. Adapter-only (a direct act or
    a door's own decision, never model output). The applier stamps
    ``recorded_at`` (today) and ``source`` (the batch's provenance source) and
    clears a reminder dismissal; an empty ``text`` clears the value."""

    op: Literal["set_availability"] = "set_availability"
    text: str
    #: B3-11: the door that typed the value when it differs from the batch's
    #: provenance source (the letter form writes ``letter_form`` on the value
    #: while its enrichment record stays a ``manual_edit`` by the candidate).
    door: str | None = None


class DismissAvailabilityReminder(BaseModel):
    """D-B3V7 (ruling V-4) — the candidate closed the dashboard reminder.
    Stamps ``availability.reminder_dismissed_at``; the value is untouched."""

    op: Literal["dismiss_availability_reminder"] = "dismiss_availability_reminder"


class MergeEntries(BaseModel):
    """The candidate merges two entries of one section into one — ADAPTER-ONLY
    (Hazelnut build 5, U-11).

    The door (``services/profile/entry_merge.py``) has already resolved every
    judgement the candidate owns (dates side, per-pair outcome) and hands the
    applier the finished facts; the applier only folds them in, deterministically:
    the target keeps its id, ``bullets`` replaces the target's bullet lists,
    ``aliases`` are appended (never the entry's own value, never twice), empty
    scalars are filled from the source, every reference to the source id moves to
    the target, and the source entry is removed. Never model-emittable: a
    hallucinated merge would delete a real entry.
    """

    op: Literal["merge_entries"] = "merge_entries"
    section: Literal["work_experience", "volunteer_activities", "projects", "education"]
    target_id: str
    source_id: str
    #: final lists per bullet field (``responsibilities`` / ``achievements`` /
    #: ``technologies``) — already de-duplicated by the door.
    bullets: dict[str, list[str]] = Field(default_factory=dict)
    #: alias list field name -> values to append (``role_aliases`` ...).
    aliases: dict[str, list[str]] = Field(default_factory=dict)
    #: ``start_date`` / ``end_date`` / ``is_current`` taken from the chosen side;
    #: only present when both entries stated dates that differ.
    dates: dict[str, Any] | None = None


class KeepEntriesSeparate(BaseModel):
    """The candidate keeps two entries separate — ADAPTER-ONLY bookkeeping
    (U-9): appends an ``EntryPair`` to ``metadata.separate_entry_pairs``;
    idempotent. Writes nothing in the vault sections."""

    op: Literal["keep_entries_separate"] = "keep_entries_separate"
    section: str
    entry_ids: list[str] = Field(min_length=2, max_length=2)


class EntryVerdictItem(BaseModel):
    section: str
    ids: list[str] = Field(min_length=2, max_length=2)
    verdict: Literal["same", "different", "unsure"]


class RecordEntryIdentityVerdicts(BaseModel):
    """The model's same-position verdicts for candidate pairs, judged once at the
    end of a CV import — ADAPTER-ONLY bookkeeping (U-9). Appends
    ``metadata.entry_identity_verdicts`` (a pair already judged is kept)."""

    op: Literal["record_entry_identity_verdicts"] = "record_entry_identity_verdicts"
    verdicts: list[EntryVerdictItem] = Field(default_factory=list)


_ADAPTER_ONLY = (
    DemoteSkill,
    ApplyImportMerge,
    ReplaceSection,
    ResolveField,
    ResolveConfirmation,
    AddRole,
    CloseRole,
    SetProfileMeta,
    MarkProbeAsked,
    EscalateDenialLevel,
    SeparateMatch,
    ConfirmMatch,
    WithdrawDenial,
    SetAvailability,
    DismissAvailabilityReminder,
    MergeEntries,
    KeepEntriesSeparate,
    RecordEntryIdentityVerdicts,
)



class AdoptNotApplied(BaseModel):
    """The candidate takes one not-applied import item into the vault —
    ADAPTER-ONLY (UAT-3d, Hazelnut build 5).

    Names the trail record (``record_id``) and the receipt item
    (``item_key``). The applier appends the item's captured ``entry`` to its
    section under a fresh id and stamps the item ``adopted_at``; it refuses an
    unknown record/item, an already adopted item, and an item that captured no
    entry (a receipt from before the capture, or a scalar item). Never
    model-emittable: the entry comes from a persisted receipt, not from a model.
    """

    op: Literal["adopt_not_applied"] = "adopt_not_applied"
    record_id: str
    item_key: str


_ADAPTER_ONLY = _ADAPTER_ONLY + (AdoptNotApplied,)


class RecordNoFigure(BaseModel):
    """#856 (RULINGS M-5a…e) — the person's own "no figure for this work" —
    ADAPTER-ONLY, never model-emittable.

    Reached from exactly two acts of the person: the "Dazu habe ich keine
    Kennzahl" switch on a gap question (``works`` = the lines that answer wrote,
    ``statement`` = the answer), and their yes to the confirmation a free-text
    "keine Kennzahl" raises (``works`` quoted verbatim from their answer,
    ``statement`` = their sentence). Appends one
    ``metadata.unquantified_works`` record; an identical live record is not
    written twice."""

    op: Literal["record_no_figure"] = "record_no_figure"
    entry_id: str | None = None
    works: list[str] = Field(default_factory=list)
    statement: str
    question: str | None = None
    source: Literal["interview", "gap", "agent"] = "interview"
    session_id: str | None = None
    #: The confirmation's key when the record answers one (F-4); ``None`` on the switch.
    answer_key: str | None = None


class WithdrawNoFigure(BaseModel):
    """#856 RULING M-5c — the person's confirmed "Zurücknehmen" on the profile
    card — ADAPTER-ONLY. Marks one record ``withdrawn_at`` (mark, don't erase);
    a miss is a no-op."""

    op: Literal["withdraw_no_figure"] = "withdraw_no_figure"
    id: str


_ADAPTER_ONLY = _ADAPTER_ONLY + (RecordNoFigure, WithdrawNoFigure)


class AspirationVerdictItem(BaseModel):
    section: Literal["work_experience", "projects"] = "work_experience"
    entry_id: str
    key: str
    text: str
    aspiration: bool


class RecordAspirationVerdicts(BaseModel):
    """RULING B-1 (U-7) — the model's goal/task-wording verdicts for current
    work bullets, judged once at the end of a CV import — ADAPTER-ONLY
    bookkeeping. Appends ``metadata.aspiration_verdicts`` (a bullet already
    judged is kept). Writes nothing in the vault sections."""

    op: Literal["record_aspiration_verdicts"] = "record_aspiration_verdicts"
    verdicts: list[AspirationVerdictItem] = Field(default_factory=list)


class AnswerAspiration(BaseModel):
    """RULING B-1 — the candidate's answer to "Ist das erreicht?" — ADAPTER-ONLY.

    ``achieved`` appends ``outcome`` (the candidate's own words, ADR-061 cl. 2
    testimony through the manual door) to the entry's ``achievements``; not
    achieved appends the bullet to the entry's ``not_yet_reached`` (the stance a
    writer then keeps). Either way the answer is recorded and never re-asked.
    Never model-emittable: the answer is the candidate's."""

    op: Literal["answer_aspiration"] = "answer_aspiration"
    entry_id: str
    key: str
    achieved: bool
    outcome: str | None = None


_ADAPTER_ONLY = _ADAPTER_ONLY + (RecordAspirationVerdicts, AnswerAspiration)


class RecordLeadershipKind(BaseModel):
    """MD-Q5 (Sorbet quality-1) — the person's answer to the dedicated
    leadership-kind question for ONE role — ADAPTER-ONLY, never model-emittable.

    ``option`` is the fixed option they picked: ``disciplinary`` and ``both``
    store ``leadership_kind = "disciplinary"``, ``functional`` stores
    ``"functional"``, ``own_words`` / ``skipped`` store none (the neutral line).
    Either way ``leadership_kind_record`` is written, so the role is not asked
    again. Applied by ``services/profile/leadership_kind.apply_leadership_kind_op``."""

    op: Literal["record_leadership_kind"] = "record_leadership_kind"
    #: The role: its entry id, or — for an entry stored without one — its
    #: company and role (exactly one entry must carry them).
    entry_id: str = ""
    company: str = ""
    role: str = ""
    option: Literal["disciplinary", "functional", "both", "own_words", "skipped"]
    answer: str = ""
    source: str = "interview"
    #: Q3-2 / Q8-2 (Sorbet wave 2b) — the number of people the same answer
    #: confirmed or gave (an exact option label + one whole number); it is
    #: written to ``team_size``. ``None``: the answer named no number.
    team_size: int | None = Field(default=None, ge=1, le=9999)


_ADAPTER_ONLY = _ADAPTER_ONLY + (RecordLeadershipKind,)


class ReplaceBullet(BaseModel):
    """Q3-4 (Sorbet wave 2b) — an interview answer's new bullet replaces ONE held
    bullet of the same work entry, in place, because the restatement check's
    model said the new bullet states every fact of the old one and adds detail
    (``restatement.hold_back_restatements(replace=True)``) — ADAPTER-ONLY, never
    model-emittable. ``old`` is the held text the check saw; when the entry no
    longer holds it at apply time, ``new`` is appended as a bullet instead (a
    fact is never lost). Records ``replaced_bullets`` on the entry."""

    op: Literal["replace_bullet"] = "replace_bullet"
    entry_id: str
    field: Literal["responsibilities", "achievements"]
    old: str
    new: str
    source: str = "interview"
    #: Sorbet invite-gate WP-V — the person confirmed a reworded replace
    #: (``services/profile/replace_loop``): the turn's own new bullet, already
    #: written beside the held one, whose facts ``new`` carries. It is removed
    #: when the replace lands; when the held bullet is gone, nothing changes
    #: (the new bullet stays as the answer wrote it).
    absorbed: str | None = None


class UndoBulletReplace(BaseModel):
    """Q8-3 = A — "Rückgängig": the replaced bullet goes back BESIDE the new one
    (right after it, same field) and the record is removed — ADAPTER-ONLY."""

    op: Literal["undo_bullet_replace"] = "undo_bullet_replace"
    entry_id: str
    text: str


class DismissBulletReplace(BaseModel):
    """Q8-3 — "Ausblenden": the record is removed; the new bullet stays, the old
    wording stays in the edit history — ADAPTER-ONLY."""

    op: Literal["dismiss_bullet_replace"] = "dismiss_bullet_replace"
    entry_id: str
    text: str


class ResolveSizeCorrection(BaseModel):
    """Q8-6 (founder ruling) — the person's answer to "Du hast die Teamgröße auf
    N korrigiert. Dein Punkt nennt noch M: »…«": ``change`` puts the corrected
    number into that bullet (only the number token), ``keep`` leaves the bullet
    and marks the record ``kept``. Built only from the exact closed answer —
    ADAPTER-ONLY, never model-emittable."""

    op: Literal["resolve_size_correction"] = "resolve_size_correction"
    entry_id: str
    text: str
    decision: Literal["change", "keep"]
    source: str = "interview"


_ADAPTER_ONLY = _ADAPTER_ONLY + (
    ReplaceBullet, UndoBulletReplace, DismissBulletReplace, ResolveSizeCorrection,
)


class RestoreDenialCheck(BaseModel):
    """GB-22 — the person's "Wiederherstellen" on a confirmed "nie mit X
    gearbeitet" — ADAPTER-ONLY. Withdraws the denial (G-5's act: the skill goes
    back to ``unconfirmed``, V-5b) and puts every technology the answer took out
    back at its place; the history record is marked ``restored``."""

    op: Literal["restore_denial_check"] = "restore_denial_check"
    id: str


_ADAPTER_ONLY = _ADAPTER_ONLY + (RestoreDenialCheck,)


class SwapNameLanguages(BaseModel):
    """ADR-110 (#889) — "Zuordnung vertauschen": the two recorded wordings of one
    name change places — ADAPTER-ONLY. Its own inverse, so it takes no snapshot."""

    op: Literal["swap_name_languages"] = "swap_name_languages"
    section: str
    entry_id: str
    field: str


class RemoveNameLanguages(BaseModel):
    """RULING R2-12 (#889) — "Entfernen": the recorded wordings of one name go, the
    name stays — ADAPTER-ONLY."""

    op: Literal["remove_name_languages"] = "remove_name_languages"
    section: str
    entry_id: str
    field: str


class SetNameWordings(BaseModel):
    """RULING N-3b (ADR-110 am. 2026-12-26) — the person's own wording of a name for each
    language, corrected in a CV's editor or put back by undoing that — ADAPTER-ONLY.
    One German and one English wording of a name field, or it is no such op; without
    ``pair`` it only gives an entry back the ``aliases`` that went with its name."""

    op: Literal["set_name_wordings"] = "set_name_wordings"
    section: str
    entry_id: str
    field: str
    pair: dict[str, str] = Field(default_factory=dict)
    #: Undo only: the aliases the entry had for this name.
    aliases: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _two_wordings_of_a_name(self) -> "SetNameWordings":
        from applire.services.profile import names

        if not names.is_name_field(self.section, self.field):
            raise ValueError(f"{self.section}.{self.field} holds no name")
        if self.aliases and not self.pair:
            return self
        if set(self.pair) != set(names.LANGS) or not all(v.strip() for v in self.pair.values()):
            raise ValueError("one German and one English wording are needed")
        self.pair = {k: " ".join(v.split()) for k, v in self.pair.items()}
        if names.same_spelling(self.pair["de"], self.pair["en"]):
            raise ValueError("the two wordings are the same")
        return self


class LanguageHint(BaseModel):
    """One foreign language an education text names (``quote`` = the text's words)."""

    entry_id: str
    language: str
    kind: Literal["thesis", "study", "other"]
    quote: str


class RecordLanguageHints(BaseModel):
    """ADR-111 (#895) — the education texts one hint call read and the questions it
    leads to — ADAPTER-ONLY. Parks a ``language_level`` confirmation per hint whose
    language has no level in the profile; never writes a level."""

    op: Literal["record_language_hints"] = "record_language_hints"
    read: list[str] = Field(default_factory=list)
    hints: list[LanguageHint] = Field(default_factory=list)


_ADAPTER_ONLY = _ADAPTER_ONLY + (SwapNameLanguages, RemoveNameLanguages, SetNameWordings, RecordLanguageHints)

#: MD-Q5 — the work-entry fields only ``RecordLeadershipKind`` writes. Read by
#: the engine's raw-op refusal and the committer's class guard
#: (``apply._restore_leadership_kind``) — one constant.
LEADERSHIP_KIND_FIELDS = ("leadership_kind", "leadership_kind_record")

ReconcileOp = Annotated[Union[_MODEL_EMITTABLE], Field(discriminator="op")]

DecisionOp = Annotated[Union[_ADAPTER_ONLY], Field(discriminator="op")]

CommitOp = Annotated[
    Union[_MODEL_EMITTABLE + _ADAPTER_ONLY], Field(discriminator="op")
]


#: ADR-046 amended 2026-09-11 — the closed vocabulary `empty_reason` may carry.
#: Kept here, beside the envelope that holds it, so the prompt, the rendered
#: JSON Schema (`schema_out`), the engine's parser and the witness all read ONE
#: definition (ADR-066: one logical operation, one implementation).
EmptyReason = Literal["already_known", "question_only", "nothing_actionable"]


class ReconcileResult(BaseModel):
    """The reconcile ENGINE's output: ordered ops + a parallel ambiguity list.

    Ambiguities may be surfaced both inline (a ``RequestConfirmation`` in
    ``ops``) and here; both are kept. The engine folds ``ambiguities`` into the
    applier's ``pending_confirmations`` at the call site (``apply_ops`` itself
    only consumes ``ops``).

    ``ops`` is typed ``CommitOp``, not ``ReconcileOp``: this envelope is what
    the engine hands the committer *after* the stance/attribution guards and the
    deterministic ``demote_skill`` emitter have run, so it legitimately carries
    adapter-only ops. The model-validated boundary is ``engine._parse_ops``,
    which uses the narrower ``ReconcileOp`` — never this class.
    """

    ops: list[CommitOp] = Field(default_factory=list)
    ambiguities: list[RequestConfirmation] = Field(default_factory=list)
    # Tokens the new information explicitly DENIES experience with (#127). The
    # stance guard strips any op content matching these — the model's own
    # denial verdict outranks its ops (never-claim beats claim, ADR-040).
    denials: list[str] = Field(default_factory=list)
    # #370 — the RAW `op` field of every model-emitted item `engine._parse_ops`
    # dropped for failing schema validation, in encounter order ("<unknown>"
    # when the item carried no string `op` key at all). A FACT (ADR-062
    # clause 1): pure bookkeeping of what failed validation, never a reading
    # of what the item MEANT. Consumed by the testimony write-loss witness
    # (`reconcile.witness.compute_not_applied`) so a parse-time drop is
    # countable instead of visible only at DEBUG log level. Additive and
    # empty by default — every pre-#370 caller of `reconcile()` is
    # unaffected.
    rejected_ops: list[str] = Field(default_factory=list)
    # ADR-046 amended 2026-09-11 (ruling M5.1.4, E-3) — WHY the batch is empty,
    # in the model's own words from a closed vocabulary. Asked for only when
    # `ops` is empty; `None` on every other turn AND whenever the model omitted
    # it or emitted a value outside the vocabulary (`engine._parse_empty_reason`
    # fails closed). Carries no vault content: its single consumer is the M-1c
    # no-write witness, which maps it onto the receipt copy the candidate reads
    # and falls back to the pre-amendment `no_write` wording when it is absent.
    empty_reason: EmptyReason | None = None
    # #853 shape 1 — denials the model emitted that the person's answer cannot
    # carry (it names neither the item nor a negation;
    # ``denial_grounding.unsaid_denial_gate``). NOT recorded and never demote
    # anything; the stance guard still reads them as vetoes. The committer writes
    # them on the turn's durable record (``EnrichmentRecord.refused_denials``).
    refused_denials: list[str] = Field(default_factory=list)
    # #853 shape 2 — items the person says they cannot name an example of,
    # neither affirming nor denying having them (the reconciler's
    # ``no_example`` array). Never a denial; the interview asks ONE follow-up.
    no_example: list[str] = Field(default_factory=list)
    # #854 — bullet conflicts not parked because their incoming bullet is the
    # person's answer as spoken (``conflict_values.refuse_spoken_conflicts``).
    refused_conflicts: list[FlagConflict] = Field(default_factory=list)
