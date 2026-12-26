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

"""#615 — the import doors' carried-predicate (ADR-063 amended 2026-08-28,
second entry of the day; ADR-041 amended the same day for the count side).

A CV import that merges into an existing profile answered 200 ``DRAFT`` while
whole sections of the document never reached the vault (root cause fixed by
ADR-078 amended, `prompts/reconcile.py` / `services/prompt_view.py`). This
module is the FACT-checker: for every incoming list-section entry, was it
CARRIED into the merged profile — never "was it applied correctly", never
"should it have applied" (ADR-062 clause 1 — a fact, not a judgement).

**FACTS only. No item here is proof of loss** — mirrors
``reconcile.witness``'s own doctrine for the testimony door (#370) exactly,
and one shape is NAMED, not merely disclaimed: the reconciler splitting an
incoming COMPOUND skill into two atoms on merge (the real captured case,
"SAP CO/FI" -> "SAP CO" + "SAP FI") lists the compound's own label as
``not_applied`` even though both halves landed — the profile is RICHER, not
lossier. See ``test_615_import_witness.py::test_local11_sap_split_pins_
exactly_one_not_applied_item`` for the pinned real-provider replay.

**The carried-predicate — one function, section-aware.** For each incoming
entry of a list-valued content section (natural key from
``reconcile/apply.py:_ENTRY_NATURAL_KEYS`` — the committer's own "same entry"
table, imported here rather than copied), CARRIED when:

  (a) the natural key is present in the merged profile, or
  (b) the merge's OWN near-dupe instrument matches it to a merged entry of
      that section — ``dedupe.classify_dupe`` on the label, for the four FLAT
      sections with no section-aware instrument of their own (skills,
      languages, publications, signature_stories); the section-aware
      instruments the real applier itself uses for the other two FLAT
      sections — ``dedupe.classify_certification_dupe`` (certifications) and
      ``dedupe.classify_education_dupe`` (education, #618) — so this witness
      can never report a pair the applier just merged as a loss (the N1
      shape, ADR-066: one logical operation, one implementation); the
      date-aware ``dedupe.classify_engagement_dupe``, MATCH ONLY (an
      AMBIGUOUS verdict does not rescue — the entry stays listed, the caller
      judges), for the three ENGAGEMENT sections (work_experience, projects,
      volunteer_activities); or
  (c) an emitted op for that section carries it: an ``upsert_<section>`` op
      whose own declared natural-key field(s), normalised, equal the
      incoming entry's — this closes the gap arm (b) cannot: an op that
      landed as an AMBIGUOUS ``RequestConfirmation`` at apply time never
      reaches ``merged`` at all, but it is VISIBLE on the confirmation
      channel, not silently gone, so it is not treated as lost here either —
      **or**, for engagement sections specifically, an op with a `target`
      (``add_bullets``, ``set_field``, or an ``upsert_*`` that itself carries
      a `target`) whose target — a real id, or a local `ref` assigned by an
      entity op earlier in the SAME batch — resolves to a merged entity
      whose organisation is a SAME-verdict near-dupe of the incoming entry's
      organisation (the identical org matcher ``classify_engagement_dupe``
      itself uses — ``dedupe._field_relation``, imported here, never a new
      token heuristic). This closes refuter B's BLOCKER1: a second-source
      merge legitimately arrives as ``add_bullets`` against an existing
      entity that restates no key at all (prompt rule 7's own economical
      form — "never use add_bullets merely to restate a title"), and a
      label-only rule (arms a/b alone) reports that clean, prompt-endorsed
      merge as a loss — **or**, for FLAT sections specifically (#602/#620), a
      ``set_field`` op whose `target` resolves BY ID to a merged entry of that
      section which shares at least one non-empty natural-key field
      (normalised) with the incoming entry. Flat entities are addressed by id
      directly (ADR-077 clause 1), so no org/date correlation is needed the
      way engagement sections require it — the real case: a LinkedIn import
      states "German Diploma" for an education entry the vault already holds
      as "Diplom"; the reconciler correlates them and emits
      ``set_field(target=<id>, field="degree", ...)`` rather than an
      ``upsert_education``, so sub-clause 1's key-restating check cannot see
      it, and the CHANGED field is itself the one that breaks the natural-key
      match arm (a) needs. Scoped to entries sharing a field with the touched
      entry (not "any set_field anywhere in this section") so one targeted
      edit cannot blanket-rescue an unrelated loss in the same batch.
      **Amended 2026-09-18 (#674 line 82): the same sub-clause also binds
      TARGET-FIRST.** Key equality is the one shape a TRANSLATION can never
      satisfy — measured 2/2 on the founder's DE LinkedIn export onto his EN
      profile, where the applier wrote what a `set_field` said and the witness
      still called the entry lost, contradicting the same receipt's own
      `changes`. So a `set_field` whose `target` resolves BY ID to a merged
      entry E of this section binds the incoming entry whose OWN value for
      `op.field` equals `op.value` (normalised), with sub-clause 3's cardinality
      discipline: several candidates -> those sharing a further non-empty
      natural-key field with E survive and exactly one survivor is bound,
      otherwise none. The id is the fact; the written value is the
      disambiguator. See `_flat_set_field_bound_keys`.

**Arm (c), sub-clause 3 (#707, ADR-063 amended 2026-09-16) — the model SAID it
is already there.** A ``match_existing`` op (ADR-046 amended the same day) whose
``target`` resolves BY ID to a merged entry E of the SAME flat section binds the
incoming entries whose formatted label or any single non-empty natural-key
field equals its ``incoming`` (normalised). One candidate -> carried. Several ->
those that share a further non-empty natural-key field with E itself survive,
and exactly one survivor is carried; otherwise none is rescued (the AMBIGUOUS
conservatism). Target-first, because the refuted first draft checked
``incoming``'s uniqueness alone and threw the model's own disambiguating id
away: an incoming CV with two ``M.Sc.`` entries — TU München (in the vault) and
LMU München (new) — would have rescued neither although ``target`` named the TU
entry. A target that resolves to nothing, or to another section, rescues
nothing. Engagement sections are OUT of this sub-clause's scope: rule 7's
``target`` mechanism and sub-clause 2 already carry them. Why this exists at all:
``classify_dupe`` clears NONE of English/Englisch, German/Deutsch, Project
Management/Projektmanagement, Machine Learning/Maschinelles Lernen (measured
2026-09-16), and the model — correctly, under rule 1 — emitted no op for an
entry it judged present, so arm (b) and arm (c) both failed and a CLEAN DE->EN
merge listed nearly every entry of the second CV. Silence was the only channel
the model had for "already there"; this sub-clause is what reading the new one
looks like.

Otherwise -> ``not_applied`` item, reason ``no_op_carried_entry``. Every raw
op in ``rejected_ops`` (``ReconcileResult.rejected_ops`` — a model op that
failed schema validation at ``engine._parse_ops``) is its own item, reason
``op_rejected``, ``section=None`` — a parse-time drop that is not tied to any
one incoming entry, so it is not folded into any section's count (see
``reconciliation.compute_merge_reconciliation``, which sums only
``no_op_carried_entry`` items — counting an ``op_rejected`` item too would
double-count the SAME underlying loss when the corresponding incoming entry
independently fails arms a/b/c as well).

**A literal duplicate incoming entry is checked once, not once per
occurrence** — the predicate dedupes by natural key before evaluating arms
a/b/c, matching ``compute_merge_reconciliation``'s own ``extracted`` count
(a set of distinct keys), so the two numbers can never disagree about how
many distinct things were extracted.

**Arm (b), second engagement instrument (ADR-063 amended 2026-09-17) — a
recorded alternate title.** An engagement entry none of the arms above carry is
CARRIED when EXACTLY ONE merged entry E of the same section (1) has a start
date with the same ``YYYY-MM`` month as the incoming entry (both sides must
state a month), (2) lists the incoming role, normalised, among its own
``role_aliases``, and (3) shares at least one content word with the incoming
organisation name (legal form and function words removed). The near-dupe
organisation relation is deliberately not required: the real case is a German
LinkedIn export naming "Laborverbund des Südlichen Landkreises gGmbH"
for the vault's "Südlicher Laborverbund gGmbH" (``_field_relation``:
DISTINCT) and "Varena" for "Varena Diagnostics GmbH" (AMBIGUOUS). The model saw
both, found the title already recorded as an alternate title (rule 7) and
emitted nothing, so no other arm could fire. An alias in E is a fact the vault
already holds (written by an extraction or a merge the model made, or by the
candidate); reading it is not a new identity judgement (ADR-062 clause 1).
E's own ``role`` does not count, and the shared word keeps a generic alias
("Werkstudent") at an unrelated employer that started the same month from
being read as this position.

**Known limitation — arm (c)'s local-ref resolution does not distinguish "the
ref's own entity op landed" from "it parked as an ambiguous confirmation".**
An ``add_bullets`` targeting a local ref whose entity op turned out AMBIGUOUS
at apply time (and so never populated ``apply_ops``'s internal ``ref_map``)
is still read here as touching that op's OWN declared organisation — a
narrow, accepted false-NEGATIVE risk (a real loss going unreported), the
opposite direction from every other named shape in this module. Not
observed in the captured/replayed record; named here rather than engineered
around, per this module's own "no item is proof" doctrine cutting both ways.

**A clean `not_applied` is not proof of a clean merge** (refuter B MINOR4):
identity itself can still duplicate an entry (a translation/abbreviation pair
that clears the near-dupe bar for "not lost" while the APPLIER's OWN write-
time near-dupe check disagreed and appended a second row) — that is the
health hub's count to see, not this fact's.
"""
from __future__ import annotations

import hashlib
from typing import Any, Callable, NamedTuple, Sequence

from applire.schemas.profile import ImportNotApplied, MasterProfileData
from applire.services.ats_audit import skill_tokens
from applire.services.profile import names as _names
from applire.services.profile.reconcile.apply import (
    _ENTRY_NATURAL_KEYS,
    _norm,
    recorded_education_entry,
)
from applire.services.profile.reconcile.attribution import _core_company_name
from applire.services.profile.language_names import canonical_language
from applire.services.profile.reconcile import aliases as _aliases
from applire.services.profile.reconcile.dedupe import (
    DupeVerdict,
    _field_relation,
    _SAME,
    classify_certification_dupe,
    classify_dupe,
    classify_education_dupe,
    classify_engagement_dupe,
)
from applire.services.profile.reconcile.ops import (
    AddBullets,
    CommitOp,
    MatchExisting,
    SetField,
    UpsertCertification,
    UpsertEducation,
    UpsertLanguage,
    UpsertProject,
    UpsertPublication,
    UpsertSkill,
    UpsertStory,
    UpsertVolunteer,
    UpsertWork,
)

#: Sections whose identity is a single- or multi-field LABEL, auditable via
#: the generic ``classify_dupe`` — every ``_ENTRY_NATURAL_KEYS`` section that
#: is not an ``ExperienceBase`` engagement.
_FLAT_SECTIONS: tuple[str, ...] = (
    "skills",
    "certifications",
    "languages",
    "education",
    "publications",
    "signature_stories",
)

#: Languages are a closed domain — containment ('German' ⊂ 'German (Native)')
#: IS identity, mirroring `apply.py:_apply_upsert_language`'s own call.
#: Every other flat section is open-ended (default: containment != identity).
_FLAT_CONTAINMENT_IS_SAME: dict[str, bool] = {"languages": True}

_FLAT_OP_TYPES: dict[str, type[CommitOp]] = {
    "skills": UpsertSkill,
    "certifications": UpsertCertification,
    "languages": UpsertLanguage,
    "education": UpsertEducation,
    "publications": UpsertPublication,
    "signature_stories": UpsertStory,
}


class _EngagementSection(NamedTuple):
    name: str
    org_field: str  # "company" / "name" / "organization"
    op_type: type[CommitOp]


_ENGAGEMENT_SECTIONS: tuple[_EngagementSection, ...] = (
    _EngagementSection("work_experience", "company", UpsertWork),
    _EngagementSection("projects", "name", UpsertProject),
    _EngagementSection("volunteer_activities", "organization", UpsertVolunteer),
)
_ENGAGEMENT_SECTION_NAMES: frozenset[str] = frozenset(s.name for s in _ENGAGEMENT_SECTIONS)
_ENGAGEMENT_OP_TYPES: tuple[type[CommitOp], ...] = tuple(
    s.op_type for s in _ENGAGEMENT_SECTIONS
)

#: The identity the WITNESS (and, through it, the US161 counts) keys on. The
#: committer's `_ENTRY_NATURAL_KEYS` is the prefix for every section; the three
#: engagement sections additionally carry `start_date`, because a repeat stint
#: (same employer, same role, a different year — "Foo Corp / Engineer 2013"
#: and "Foo Corp / Engineer 2020") is a DISTINCT data point of the CV, and a
#: key without the date collapsed the two into one: if either copy was in the
#: merged profile, the other was silently skipped before any arm ran and
#: `extracted` counted 2 CV lines as 1 (adversarial pass 2026-08-28, B1 —
#: reproduced through the real `apply_ops`). US161's original key was
#: (company, start_date); this restores the date as a discriminator while
#: keeping the committer's (org, role) as the shared prefix.
WITNESS_KEYS: dict[str, tuple[str, ...]] = {
    **{name: _ENTRY_NATURAL_KEYS[name] for name in _FLAT_SECTIONS},
    **{s.name: _ENTRY_NATURAL_KEYS[s.name] + ("start_date",) for s in _ENGAGEMENT_SECTIONS},
}
_ENGAGEMENT_SECTION_BY_OP: dict[type[CommitOp], _EngagementSection] = {
    s.op_type: s for s in _ENGAGEMENT_SECTIONS
}


def _getters_for(fields: tuple[str, ...]) -> dict[str, Callable[[Any], str | None]]:
    return {f: (lambda entry, f=f: getattr(entry, f, None)) for f in fields}


def _entry_key(entry: Any, fields: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(_norm(getattr(entry, f, "") or "") for f in fields)


def _format_label(entry: Any, fields: tuple[str, ...]) -> str:
    parts = [str(getattr(entry, f, "") or "").strip() for f in fields]
    return " / ".join(p for p in parts if p)


def _op_natural_keys(ops: Sequence[CommitOp], op_type: type, fields: tuple[str, ...]) -> set[tuple[str, ...]]:
    return {
        tuple(_norm(getattr(op, f, "") or "") for f in fields)
        for op in ops
        if isinstance(op, op_type)
    }


def _flat_set_field_bound_keys(
    incoming_entries: Sequence[Any],
    merged_entries: Sequence[Any],
    ops: Sequence[CommitOp],
    fields: tuple[str, ...],
) -> set[tuple[str, ...]]:
    """Arm (c), sub-clause 2, TARGET-FIRST (#674 line 82, ADR-063 am. 2026-09-18).

    The key-equality rescue below is the one shape a TRANSLATION can never
    satisfy. Measured on the founder's DE LinkedIn export onto his EN profile
    (edge, `ec2e6af5`, 2026-09-18, 2/2 imports): the reconciler emitted
    ``set_field(target=<existing id>, field="degree", value="Diplom")`` and a
    sibling for ``field``, the applier WROTE both (``education|updated|field``
    in the same receipt), and the witness still listed
    ``Konrad-Mertens-Universität Talheim / Diplom`` as
    ``no_op_carried_entry`` — the institution differs by a city suffix, the
    degree by the translation, so no natural key is EQUAL after ``_norm``. The
    receipt contradicted itself, ``merge_status`` went ``partial``, and the
    agent door was made to report a loss that did not happen.

    A ``set_field`` whose ``target`` resolves BY ID to a merged entry of this
    section IS the model's identity judgement — the same judgement
    ``match_existing`` records — so it binds target-first exactly as sub-clause
    3 does, with the WRITTEN VALUE as the disambiguator: the incoming entry
    whose own value for ``op.field`` equals ``op.value`` (normalised) is the
    entry the model correlated. That is a fact check, not a judgement
    (ADR-062 clause 1): the id is the fact, the value is the fact.

    Cardinality discipline, borrowed verbatim from sub-clause 3: several
    candidates -> those sharing a further non-empty natural-key field with the
    TARGET survive, and exactly one survivor is bound; otherwise none. An empty
    value, a target that resolves to nothing or to another section, and a
    ``set_field`` on a field no incoming entry carries all rescue nothing.

    Deliberately NOT reached for: ``services/cv._LANGUAGE_NAME_CANON``, the
    closed-domain DE/EN language table (collector option (c)). Importing
    ``services.cv`` from the vault write path would invert the package
    dependency. A translated VALUE the model re-rendered rather than copied is
    the named residual of this amendment.
    """
    merged_by_id = {
        getattr(e, "id", None): e for e in merged_entries if getattr(e, "id", None)
    }
    distinct: dict[tuple[str, ...], Any] = {}
    for entry in incoming_entries:
        distinct.setdefault(_entry_key(entry, fields), entry)
    bound: set[tuple[str, ...]] = set()
    for op in ops:
        if not isinstance(op, SetField):
            continue
        target = merged_by_id.get(op.target)
        if target is None:
            continue  # unresolvable, or an entity of another section
        wanted = _norm(op.value)
        if not wanted or not op.field:
            continue
        candidates = [
            (key, entry)
            for key, entry in distinct.items()
            if _norm(getattr(entry, op.field, "") or "") == wanted
        ]
        if len(candidates) > 1:
            candidates = [
                (key, entry)
                for key, entry in candidates
                if any(
                    _norm(getattr(entry, f, "") or "")
                    and _norm(getattr(entry, f, "") or "")
                    == _norm(getattr(target, f, "") or "")
                    for f in fields
                )
            ]
        if len(candidates) == 1:
            bound.add(candidates[0][0])
    return bound


def _flat_set_field_touched_entries(
    ops: Sequence[CommitOp], merged_entries: Sequence[Any]
) -> list[Any]:
    """Arm (c), sub-clause 2 (#602/#620) — merged entries a `set_field` op
    targets directly by id.

    A `set_field` against an EXISTING id is the model correlating the incoming
    information with an entity that already exists — not a loss, even when the
    changed field is itself the one that makes the natural key stop matching
    post-merge (the real case: LinkedIn's "German Diploma" vs the vault's own
    "Diplom" — `set_field(target=<id>, field="degree", ...)`, never an
    `upsert_education`, so sub-clause 1's key-restating check cannot see it).
    Mirrors the engagement sections' own sub-clause 2, minus the org/date
    correlation those sections use instead of an id (flat entities are
    addressed by id directly — ADR-077 clause 1)."""
    targets = {op.target for op in ops if isinstance(op, SetField)}
    if not targets:
        return []
    return [e for e in merged_entries if getattr(e, "id", None) in targets]


def match_existing_bindings(
    section: str,
    incoming_entries: Sequence[Any],
    merged_entries: Sequence[Any],
    ops: Sequence[CommitOp],
) -> list[tuple[MatchExisting, Any, Any]]:
    """Arm (c), sub-clause 3 — every `match_existing` op that binds EXACTLY ONE
    incoming entry of ``section`` to a merged entry of that section,
    target-first: ``(op, target, incoming_entry)``.

    #707 (ADR-063 am. 2026-09-16) for the flat sections; #715 (ADR-063 am.
    2026-10-07) for the three engagement sections, with one extra fact: the
    incoming start month must equal the target's when both state one (a repeat
    stint is a distinct CV line, B1). The label compared is the natural key
    WITHOUT the date (``"Company / Role"``), which is what the op's ``incoming``
    carries. See the module docstring for the cardinality discipline.

    Also the alias writer's binder (``reconcile/aliases.record_bound_aliases``):
    an alternate name is only ever copied from the ONE incoming document entry
    this function binds — never from the op's free text.
    """
    fields = _ENTRY_NATURAL_KEYS[section]
    is_engagement = section in _ENGAGEMENT_SECTION_NAMES
    merged_by_id = {
        getattr(e, "id", None): e for e in merged_entries if getattr(e, "id", None)
    }
    key_fields = WITNESS_KEYS[section]
    distinct: dict[tuple[str, ...], Any] = {}
    for entry in incoming_entries:
        distinct.setdefault(_entry_key(entry, key_fields), entry)
    bindings: list[tuple[MatchExisting, Any, Any]] = []
    for op in ops:
        wanted = _norm(bound_name(op, section) or "")
        if not wanted:
            continue
        target = merged_by_id.get(op.target)
        if target is None:
            continue  # unresolvable, or an entity of another section
        candidates = [
            entry
            for entry in distinct.values()
            if (
                _norm(_format_label(entry, fields)) == wanted
                or any(
                    _norm(getattr(entry, f, "") or "") == wanted
                    for f in fields
                    if _norm(getattr(entry, f, "") or "")
                )
            )
            and (
                not is_engagement
                or _same_month_or_unknown(
                    getattr(entry, "start_date", None), getattr(target, "start_date", None)
                )
            )
        ]
        if len(candidates) > 1:
            # Several incoming entries fit the label — let the TARGET's own
            # fields decide (the two-M.Sc. case): keep those sharing a further
            # non-empty natural-key field with E.
            candidates = [
                entry
                for entry in candidates
                if any(
                    _norm(getattr(entry, f, "") or "")
                    and _norm(getattr(entry, f, "") or "")
                    == _norm(getattr(target, f, "") or "")
                    and _norm(getattr(entry, f, "") or "") != wanted
                    for f in fields
                )
            ]
        if len(candidates) == 1:
            bindings.append((op, target, candidates[0]))
    return bindings


def bound_name(op: Any, section: str) -> str | None:
    """The incoming name an op BINDS to an existing entity by id, or ``None``:
    ``match_existing``'s ``incoming``; a targeted ``upsert_skill``'s ``name``
    (RULING V-6 = A, ADR-063 amended 2026-10-08 — sub-clause 3 widened)."""
    if isinstance(op, MatchExisting):
        return op.incoming
    if section == "skills" and isinstance(op, UpsertSkill) and getattr(op, "target", None):
        return op.name
    return None


def _match_existing_bound_keys(
    section: str,
    incoming_entries: Sequence[Any],
    merged_entries: Sequence[Any],
    ops: Sequence[CommitOp],
) -> set[tuple[str, ...]]:
    """The witness keys of the incoming entries ``match_existing_bindings`` binds."""
    key_fields = WITNESS_KEYS[section]
    return {
        _entry_key(entry, key_fields)
        for _op, _target, entry in match_existing_bindings(
            section, incoming_entries, merged_entries, ops
        )
    }


def _resolves_to(section: str, entry: Any, merged_entries: Sequence[Any]) -> list[Any]:
    """Every merged entry whose recorded names (own value or alias) cover ALL of
    ``entry``'s natural-key values, with the date evidence an alias needs
    (``aliases.dates_allow``). Empty values never match (not a wildcard)."""
    fields = _ENTRY_NATURAL_KEYS[section]
    wanted = {f: _norm(getattr(entry, f, "") or "") for f in fields}
    if any(not w for w in wanted.values()):
        return []
    return [
        e for e in merged_entries
        if _aliases.dates_allow(section, entry, e)
        and all(w in _aliases.names_of(e, f, section) for f, w in wanted.items())
    ]


def _dedupe_key(section: str, entry: Any) -> tuple[str, ...]:
    """The witness's per-entry dedupe key: the witness key, plus the stated
    dates for education (two degrees of one name at one institution are two
    CV lines — adv-vault-1, 2026-10-07)."""
    key = _entry_key(entry, WITNESS_KEYS[section])
    if section == "education":
        key += _entry_key(entry, ("start_date", "end_date"))
    return key


def alias_carries(
    section: str, incoming_entries: Sequence[Any], merged_entries: Sequence[Any]
) -> list[tuple[Any, Any]]:
    """Arm (a), alternate-name reading (ADR-063 amended 2026-10-07, #716; V-1;
    adv-vault-1 = B, MD2-15) — ``(incoming_entry, carrier)`` for every incoming
    entry carried THROUGH a recorded alias.

    An entry is carried when its every natural-key value is a recorded name of
    exactly ONE merged entry (at least one of them an alias), the dates allow it
    (engagements: the same stated start month; education: the same stated
    years, or none on either side), and — the incoming-side exactly-one rule —
    no OTHER distinct incoming entry resolves to that same merged entry. Two
    document lines that both read as one vault entry are two things; neither
    is carried by a name alone.

    A fact, not a judgement (ADR-062 cl. 1): the alias is already in the vault
    and this compares strings. Every carry it returns is receipted on the
    import's ``matched`` (``alias_writer.record_alias_carries``, finding 2), so
    the summary shows it and "Nicht dasselbe" can take it back. Named
    residual: a WRONG alias carries a later genuinely different entry of
    exactly that name (System-FMEA, new row) — visible, and undoable.

    Shared by the witness and the receipt writer (ADR-066).
    """
    if section not in _aliases.ALIAS_FIELDS and section not in _ENGAGEMENT_SECTION_NAMES:
        return []
    distinct: dict[tuple[str, ...], Any] = {}
    for entry in incoming_entries:
        distinct.setdefault(_dedupe_key(section, entry), entry)
    resolved: list[tuple[Any, Any]] = []
    per_target: dict[int, int] = {}
    for entry in distinct.values():
        hits = _resolves_to(section, entry, merged_entries)
        if len(hits) != 1:
            continue
        resolved.append((entry, hits[0]))
        per_target[id(hits[0])] = per_target.get(id(hits[0]), 0) + 1
    fields = _ENTRY_NATURAL_KEYS[section]
    return [
        (entry, target) for entry, target in resolved
        if per_target[id(target)] == 1
        and any(_aliases.alias_hit(target, f, section, getattr(entry, f, None)) for f in fields)
    ]


#: UAT-3d — the list sections whose not-applied item is a WHOLE new record the
#: candidate can adopt in one act ("Übernehmen"). Skills (category / binding
#: semantics) and signature stories (challenge/mechanism/outcome) stay with
#: the go-to-section fallback.
ADOPTABLE_SECTIONS: frozenset[str] = frozenset(
    {
        "work_experience", "education", "projects", "volunteer_activities",
        "certifications", "languages", "publications",
    }
)


def item_key_for(section: str | None, label: str) -> str:
    """A deterministic id for one receipt item: stable for the same record."""
    digest = hashlib.sha1(f"{section or ''}\x00{label}".encode("utf-8")).hexdigest()[:12]
    return f"{section or 'op'}:{digest}"


def _carried_item(section: str, entry: Any, label: str) -> ImportNotApplied:
    payload = None
    if section in ADOPTABLE_SECTIONS and hasattr(entry, "model_dump"):
        payload = entry.model_dump(mode="json")
        payload.pop("id", None)
    return ImportNotApplied(
        section=section,
        label=label,
        reason="no_op_carried_entry",
        item_key=item_key_for(section, label),
        entry=payload,
    )


def _flat_section_not_applied(
    section: str, incoming: MasterProfileData, merged: MasterProfileData, ops: Sequence[CommitOp]
) -> list[ImportNotApplied]:
    fields = _ENTRY_NATURAL_KEYS[section]
    incoming_entries = getattr(incoming, section)
    merged_entries = getattr(merged, section)
    merged_keys = {_entry_key(e, fields) for e in merged_entries}
    op_keys = _op_natural_keys(ops, _FLAT_OP_TYPES[section], fields)
    touched_entries = _flat_set_field_touched_entries(ops, merged_entries)
    bound_keys = _match_existing_bound_keys(section, incoming_entries, merged_entries, ops)
    # ADR-063 amended 2026-09-18 (#674 line 82) — the target-first binder. A
    # pure WIDENING: the key-equality arm below is untouched and still runs.
    bound_keys |= _flat_set_field_bound_keys(
        incoming_entries, merged_entries, ops, fields
    )
    getters = _getters_for(fields)
    containment_is_same = _FLAT_CONTAINMENT_IS_SAME.get(section, False)

    carried_by_alias = {id(e) for e, _t in alias_carries(section, incoming_entries, merged_entries)}

    items: list[ImportNotApplied] = []
    seen: set[tuple[str, ...]] = set()
    for entry in incoming_entries:
        key = _entry_key(entry, fields)
        if _dedupe_key(section, entry) in seen:
            continue
        seen.add(_dedupe_key(section, entry))
        if key in merged_keys:  # arm (a)
            continue
        if id(entry) in carried_by_alias:  # arm (a), alternate names
            continue
        if key in bound_keys:
            # arm (c), sub-clause 3 (#707, `match_existing`) — the model said so
            # — or sub-clause 2 target-first (#674 L82): a `set_field` against
            # an existing id, writing this entry's own value, is the same
            # identity judgement through a different op.
            continue
        if section == "certifications":
            # N1 (adversarial pass 2026-08-28): the REAL applier
            # (`_apply_upsert_certification`) decides identity with the
            # cert-aware instrument (credential-id anchor, ®/™ fold, EN/DE
            # fold) — the generic label dupe reported "ITIL® Foundation" vs
            # "ITIL Foundation Level" as lost although the applier merged it.
            verdict = classify_certification_dupe(
                name=getattr(entry, "name", None),
                issuing_organization=getattr(entry, "issuing_organization", None),
                credential_id=getattr(entry, "credential_id", None),
                existing=merged_entries,
                name_getter=lambda c: getattr(c, "name", None),
                org_getter=lambda c: getattr(c, "issuing_organization", None),
                credential_id_getter=lambda c: getattr(c, "credential_id", None),
            )
            if verdict.match is None:  # ADR-110 cl. 6, as the applier
                verdict = DupeVerdict(
                    match=_names.unique_recorded_entry(merged_entries, "name", getattr(entry, "name", None))
                )
        elif section == "education":
            # #618 (education half) — same N1 shape as certifications above:
            # the REAL applier (`_apply_upsert_education`) decides identity
            # with the education-aware instrument (institution-alias fold,
            # date-range containment, mechanical degree fold) since this
            # session; the generic label dupe would otherwise report a pair
            # the applier itself just merged as a loss (ADR-066 — one logical
            # operation, one implementation; the exact seam #618's cert half
            # closed for certifications, mirrored here for education).
            verdict = classify_education_dupe(
                institution=getattr(entry, "institution", None),
                degree=getattr(entry, "degree", None),
                start_date=getattr(entry, "start_date", None),
                end_date=getattr(entry, "end_date", None),
                existing=merged_entries,
                institution_getter=lambda e: getattr(e, "institution", None),
                degree_getter=lambda e: getattr(e, "degree", None),
                start_date_getter=lambda e: getattr(e, "start_date", None),
                end_date_getter=lambda e: getattr(e, "end_date", None),
            )
            if verdict.match is None:  # ADR-110 cl. 6, as the applier
                verdict = DupeVerdict(match=recorded_education_entry(list(merged_entries), entry))
        else:
            incoming_dict = {f: getattr(entry, f, None) for f in fields}
            verdict = classify_dupe(
                incoming_dict, merged_entries, getters, containment_is_same=containment_is_same
            )
            if verdict.match is None and section == "languages":
                # ADR-046 amended 2026-10-07 (#709) — the whole-string DE/EN
                # language-name table, the SAME function the applier uses
                # (ADR-066): a lookup in a closed list is a fact.
                canon = canonical_language(getattr(entry, "language", None))
                table_hits = [
                    e for e in merged_entries
                    if canon is not None and canonical_language(getattr(e, "language", None)) == canon
                ]
                if len(table_hits) == 1:
                    verdict = DupeVerdict(match=table_hits[0])
        if verdict.match is not None:  # arm (b)
            continue
        if key in op_keys:  # arm (c), sub-clause 1
            continue
        if touched_entries and any(
            any(
                _norm(getattr(entry, f, "") or "") == _norm(getattr(touched, f, "") or "")
                and _norm(getattr(entry, f, "") or "")
                for f in fields
            )
            for touched in touched_entries
        ):  # arm (c), sub-clause 2 — the op must have targeted THIS entry
            continue
        items.append(_carried_item(section, entry, _format_label(entry, fields)))
    return items


def _merged_id_to_org(merged: MasterProfileData) -> dict[str, tuple[str, str | None, str | None]]:
    """Every merged engagement entity's id -> (section, its own org value)."""
    result: dict[str, tuple[str, str | None, str | None]] = {}
    for section in _ENGAGEMENT_SECTIONS:
        for entry in getattr(merged, section.name):
            entry_id = getattr(entry, "id", None)
            if entry_id:
                result[entry_id] = (
                    section.name,
                    getattr(entry, section.org_field, None),
                    getattr(entry, "start_date", None),
                )
    return result


def _same_month_or_unknown(a: str | None, b: str | None) -> bool:
    """Two engagement start dates name the same stint when their YYYY-MM prefixes
    agree; a side with no date at all (a LinkedIn text without dates) is a
    wildcard, so a dated existing entity still rescues an undated incoming one.
    Without this, an `add_bullets` against the 2020 stint rescued the CV's
    separate 2013 stint at the same employer (B1)."""
    if not a or not b:
        return True
    return _norm(str(a))[:7] == _norm(str(b))[:7]


#: Function words that two unrelated organisation names share freely.
_ORG_STOPWORDS: frozenset[str] = frozenset(
    {"der", "die", "das", "des", "dem", "den", "und", "für", "fur", "the", "of", "and", "for", "co"}
)


def _org_tokens(name: str | None) -> frozenset[str]:
    """Content words of an organisation name, legal form stripped."""
    if not name or not name.strip():
        return frozenset()
    return frozenset(skill_tokens(_core_company_name(name))) - _ORG_STOPWORDS


def _recorded_alias_match(
    entry: Any, merged_entries: Sequence[Any], org_field: str
) -> bool:
    """Arm (b), second engagement instrument — see the module docstring."""
    role = _norm(getattr(entry, "role", "") or "")
    start = _norm(str(getattr(entry, "start_date", "") or ""))
    org = _org_tokens(getattr(entry, org_field, None))
    if not role or len(start) < 7 or not org:
        return False
    hits = 0
    for existing in merged_entries:
        if not org & _org_tokens(getattr(existing, org_field, None)):
            continue
        existing_start = _norm(str(getattr(existing, "start_date", "") or ""))
        if len(existing_start) < 7 or existing_start[:7] != start[:7]:
            continue
        aliases = {_norm(a) for a in (getattr(existing, "role_aliases", None) or []) if isinstance(a, str)}
        if role in aliases:
            hits += 1
    return hits == 1


def _op_touched_orgs(
    ops: Sequence[CommitOp], merged: MasterProfileData
) -> dict[str, list[tuple[str, str | None]]]:
    """Arm (c), sub-clause 2 — the org string every op-WITH-A-TARGET touches,
    per engagement section. See the module docstring's "known limitation" for
    the local-ref/ambiguous-parking edge this does not attempt to close.
    """
    id_to_org = _merged_id_to_org(merged)

    # local ref -> (section, org) — resolved via the entity op's OWN target
    # (a real id, ground truth from `merged`) or, for a fresh entity, the
    # entity op's own declared org value.
    ref_to_org: dict[str, tuple[str, str | None, str | None]] = {}
    for op in ops:
        section = _ENGAGEMENT_SECTION_BY_OP.get(type(op))
        if section is None:
            continue
        ref = getattr(op, "ref", None)
        if not ref:
            continue
        target = getattr(op, "target", None)
        if target and target in id_to_org:
            ref_to_org[ref] = id_to_org[target]
        else:
            ref_to_org[ref] = (
                section.name,
                getattr(op, section.org_field, None),
                getattr(op, "start_date", None),
            )

    touched: dict[str, list[tuple[str, str | None]]] = {s.name: [] for s in _ENGAGEMENT_SECTIONS}
    for op in ops:
        target: str | None = None
        if isinstance(op, (AddBullets, SetField)):
            target = op.target
        elif isinstance(op, _ENGAGEMENT_OP_TYPES) and op.target is not None:
            target = op.target
        if target is None:
            continue
        resolved = id_to_org.get(target) or ref_to_org.get(target)
        if resolved is None:
            continue
        section_name, org, start = resolved
        if org:
            touched[section_name].append((org, start))
    return touched


def _engagement_section_not_applied(
    section: _EngagementSection,
    incoming: MasterProfileData,
    merged: MasterProfileData,
    ops: Sequence[CommitOp],
    touched_orgs: dict[str, list[tuple[str, str | None]]],
) -> list[ImportNotApplied]:
    fields = WITNESS_KEYS[section.name]  # (org_field, "role", "start_date") — B1
    incoming_entries = getattr(incoming, section.name)
    merged_entries = getattr(merged, section.name)
    merged_keys = {_entry_key(e, fields) for e in merged_entries}
    op_keys = _op_natural_keys(ops, section.op_type, fields)
    section_touched = touched_orgs.get(section.name, [])
    # #715 (ADR-063 amended 2026-10-07) — arm (c) sub-clause 3 on engagements.
    bound_keys = _match_existing_bound_keys(section.name, incoming_entries, merged_entries, ops)

    carried_by_alias = {
        id(e) for e, _t in alias_carries(section.name, incoming_entries, merged_entries)
    }

    items: list[ImportNotApplied] = []
    seen: set[tuple[str, ...]] = set()
    for entry in incoming_entries:
        key = _entry_key(entry, fields)
        if key in seen:
            continue
        seen.add(key)
        if key in merged_keys:  # arm (a)
            continue
        if id(entry) in carried_by_alias:  # arm (a), alternate names
            continue
        if key in bound_keys:  # arm (c), sub-clause 3 — the model said so (#715)
            continue
        org = getattr(entry, section.org_field, None)
        role = getattr(entry, "role", None)
        start_date = getattr(entry, "start_date", None)
        verdict = classify_engagement_dupe(
            org=org, role=role, start_date=start_date,
            existing=merged_entries,
            org_getter=lambda e, f=section.org_field: getattr(e, f, None),
        )
        if verdict.match is not None:  # arm (b), MATCH only
            continue
        if _recorded_alias_match(entry, merged_entries, section.org_field):  # arm (b), recorded alternate title
            continue
        if key in op_keys:  # arm (c), sub-clause 1
            continue
        if any(
            _field_relation(org, touched_org, containment_is_same=False) == _SAME
            and _same_month_or_unknown(start_date, touched_start)
            for touched_org, touched_start in section_touched
        ):  # arm (c), sub-clause 2 — the op must have targeted THIS stint (B1)
            continue
        items.append(_carried_item(section.name, entry, _format_label(entry, fields)))
    return items


def compute_import_not_applied(
    incoming: MasterProfileData,
    merged: MasterProfileData,
    ops: Sequence[CommitOp],
    *,
    rejected_ops: Sequence[str] = (),
) -> list[ImportNotApplied]:
    """Every incoming list-section entry the merge's own ops do not carry,
    plus every raw op ``rejected_ops`` names as parse-dropped.

    Pure and side-effect-free — no DB, no LLM. See the module docstring for
    the full carried-predicate (arms a/b/c) and its named limitations.
    """
    items: list[ImportNotApplied] = [
        ImportNotApplied(
            section=None,
            label=(op_type if isinstance(op_type, str) and op_type else "<unknown>"),
            reason="op_rejected",
        )
        for op_type in rejected_ops
    ]

    for section in _FLAT_SECTIONS:
        items.extend(_flat_section_not_applied(section, incoming, merged, ops))

    touched_orgs = _op_touched_orgs(ops, merged)
    for section in _ENGAGEMENT_SECTIONS:
        items.extend(
            _engagement_section_not_applied(section, incoming, merged, ops, touched_orgs)
        )

    return items
