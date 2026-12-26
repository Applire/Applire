# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""US244 — the vault evidence index.

Flattens the master profile into addressable evidence units (path + normalized
text + figures) and attaches ADR-046 provenance receipt ids from
``metadata.enrichment_history`` so every verdict can point at *how* its
evidence entered the vault.
"""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from applire.schemas.profile import MasterProfileData, _coerce_partial_date
from applire.services.ats_audit import _norm
from applire.services.oracle.extract import _core_company_name
from applire.services.oracle.matchers.figures import (
    Figure,
    extract_figures,
    extract_range_bare_numbers,
    extract_spelled_figures,
    extract_tenure_claims,
)
from applire.utils.language_detection import detect_language


@dataclass
class EvidenceUnit:
    path: str
    text: str
    text_norm: str
    figures: list[Figure] = field(default_factory=list)
    receipt_ids: list[str] = field(default_factory=list)
    # Ids of the experience entries this unit belongs to — anchors the v2
    # role-attribution matcher (#196). A work/volunteer unit owns one id; an
    # ASSOCIATED project's units also carry the resolved parent work id,
    # because US187 nests its bullets under that position in the rendered CV.
    # Empty for role-agnostic evidence (summary, skills, education, stories,
    # …), which may ground a claim under any position.
    owner_ids: frozenset[str] = frozenset()


@dataclass
class VaultIndex:
    units: list[EvidenceUnit]
    all_text_norm: str
    skill_names: list[str]
    # (kind, canonical value) -> units carrying that figure
    figure_map: dict[tuple[str, str], list[EvidenceUnit]]
    # Every experience id the vault knows — a claim's stamped source id must be
    # a member or the attribution matcher stays silent (fail open on ids from
    # backfill heuristics / stale data, #196 adversarial review).
    experience_ids: frozenset[str] = frozenset()
    # #237 round-3 (live MCP probe residual): work_experience id -> every id
    # (INCLUDING itself) sharing that SAME company (legal-form-suffix
    # tolerant grouping, mirrors extract.py's loose anchor matching) — a long
    # tenure held across several internal roles. The attribution matcher
    # (:func:`matchers.attribution.find_foreign_owner`) treats a claim's
    # anchor and any of its company siblings as equally "not foreign": a
    # sentence anchored to the CURRENT role (the extract.py current-role
    # tie-break) whose evidence actually lives on a PAST role at the SAME
    # company is an ordinary tenure-spanning claim, not a cross-employer
    # blend. Empty for an id with no siblings (the common single-role case).
    same_employer_ids: dict[str, frozenset[str]] = field(default_factory=dict)
    # #422 — the denial rail (``metadata.denied_concepts[*].statement``) as a
    # SEPARATE corpus: the letter writer receives these statements verbatim
    # via the STATED LIMITS block (ADR-064, by design), so their figures
    # reliably re-appear in letters — and reliably graded ``unbacked``
    # because this corpus never held them. Deliberately NOT part of
    # ``units``/``figure_map``/``all_text_norm``: a denial statement must
    # never be free-floating grounding evidence, or the rail that exists to
    # prevent an overclaim would itself ground it (the control-defeated-by-
    # its-own-receipt trap). Consulted ONLY by the numbers checker's guarded
    # absorption in ``audit._denial_statement_backing``.
    denial_units: list[EvidenceUnit] = field(default_factory=list)
    # Build-2 delivery F2 (SF-REVIEW.18): the recorded denials' CONCEPTS and the
    # corpus that may release one (``stance.denial_release_corpus``, ADR-059
    # #480 §7.5(a)) — so every audit seam that builds this index can say which
    # denial covers a flagged term (``ats_audit._keyword_coverage`` →
    # ``keywords.present_unsupported_denials``) without a new parameter. Like
    # ``denial_units``, never part of ``units``: a denial is no grounding.
    denied_concepts: tuple[str, ...] = ()
    denial_release_text: str = ""
    # ADR-068 clause 2a — the vault's OWN dominant language, computed ONCE per
    # audit over the CONCATENATED text of every evidence unit (never
    # per-unit: a short label like a skill name or a year span defaults to
    # 'de' on its own and would swing a per-unit vote on noise alone — see
    # ``applire.utils.language_detection.detect_language``'s own DE-default
    # tie-break). This is the comparison side of the cross-language
    # judgement seam's trigger: a document written in a DIFFERENT language
    # than this one.
    dominant_language: str = "de"
    # #469 — years derivable from the vault's own dated spans, the CEILING a
    # stated tenure ("14 Jahren Expertise") may not exceed. Computed ONCE per
    # audit by :func:`derive_tenure_ceiling_years`; ``None`` when no span in
    # the vault is dated, which disables the check (fail open). Deliberately
    # NOT a figure and NOT in ``figure_map``: #214 removed durations from
    # figure matching because digit-coincidence attribution is a category
    # error, and that stays removed — this is a different predicate against a
    # different corpus, checked in ``audit._tenure_ceiling_flag``.
    derivable_tenure_years: float | None = None
    # #790 line L15 — the envelope's earliest dated start (``None`` = undated).
    earliest_dated_start: date | None = None
    # #790 lines L10/L12 (founder ruling D2-1 = A, ADR-068 amended 2026-10-20) —
    # the share of the vault's LONG evidence units (>= OTHER_LANGUAGE_MIN_WORDS
    # words, where ``detect_language`` has signal) per detected language.
    # Computed once per index; read only by :func:`holds_other_language`.
    unit_language_shares: dict[str, float] = field(default_factory=dict)
    # #747 (ADR-052 amended 2026-10-07) — per-skill evidenced span: skill name
    # -> (fractional years of the dated experiences whose OWN text names it,
    # their org labels). The shared instrument
    # ``skill_enrichment.evidenced_span_years`` (the fact a ``computed``
    # duration is rounded from); a skill no dated role names is absent.
    skill_spans: dict[str, tuple[float, list[str]]] = field(default_factory=dict)
    # #747 — a skill duration the candidate's own text states
    # (``source == "transcribed"``): skill name -> years.
    transcribed_skill_years: dict[str, int] = field(default_factory=dict)
    # #747 — the durations the candidate's own text states ABOUT A SKILL:
    # skill name -> the largest duration (years) any vault evidence unit or
    # denial statement states with that skill named next to it (the same
    # ~8-word window the claim side uses). Subject-scoped since adversarial
    # finding 4 (2026-10-07): a vault-wide set of bare numbers let the career
    # total "9 Jahren Erfahrung" launder "seit neun Jahren … SAP CO" — the
    # #214 digit-coincidence error in the escape direction.
    stated_skill_tenures: dict[str, float] = field(default_factory=dict)
    # #747 — every duration the candidate's own text states, with the content
    # words around it: ``(years, window tokens)``. Read by the RESTATEMENT
    # escape — the claim restates the candidate's own sentence (same N, ≥ 2
    # shared content words) — which keeps "neun Jahre Controlling-Erfahrung im
    # industriellen Mittelstand" honest against "Controllerin mit 9 Jahren
    # Erfahrung im industriellen Mittelstand" without the vault-wide bare
    # number finding 4a removed.
    stated_tenure_windows: list[tuple[float, frozenset[str]]] = field(default_factory=list)
    # R4-1 (founder 2026-11-07, "Eigene Zahl schlägt Rechnung"): for each skill in
    # ``stated_skill_tenures``, where the candidate states that figure — the
    # evidence unit's path (or ``metadata.denied_concepts``) and the sentence.
    # Read by the letter's TOOL DURATIONS line, which cites it.
    stated_skill_tenure_sources: dict[str, tuple[str, str]] = field(default_factory=dict)
    # Sorbet Q1 (e), ADR-052 amended 2026-11-14: per skill NAME, the start the
    # person states for it (``skill_enrichment.governing_starts_from_index`` — the
    # rule the stored value and the writer's offer obey). A tight usable start has
    # already clipped ``skill_spans``; any other one withholds: the subject-span
    # check cannot vouch for a duration longer than the time since it.
    skill_starts: dict[str, Any] = field(default_factory=dict)
    #: ADR-052 amended 2026-10-23 (ruling B3-9, WP-FO) — the claimable vault's
    #: ENTRY names a CV's certification/education entry may match: ``(path, name)``
    #: for every certification ``name``, education ``degree`` and ``degree_aliases``
    #: item (ADR-046 #716). Read only by ``audit._verify_entry_claim``.
    credential_entries: tuple[tuple[str, str], ...] = ()
    # Sorbet WP-Q5 (c), ADR-064 amended 2026-11-15 — the keyword ledger's STORED
    # scope decision for this job: ``(normalised form, recorded denial)`` for every
    # form of a ledger row the ledger itself holds as ``denied`` (declared by the
    # record's own words, or bound to it by the gap classifier's ``denied_by``).
    # Empty when the audit has no ledger. Read only by
    # :func:`applire.services.oracle.backing.stored_denial_cover`; never evidence.
    ledger_denials: tuple[tuple[str, str], ...] = ()
    # Sorbet WP-Q5, MD-Q13 N2: the normalised forms (concept + surface forms) of
    # the job's CLAIMABLE ledger rows. A shorter name the person's own ledger row
    # claims is not covered by a denial of a longer product name.
    ledger_claimable: frozenset[str] = frozenset()


def _coerce_profile(profile: MasterProfileData | dict[str, Any]) -> MasterProfileData:
    if isinstance(profile, MasterProfileData):
        return profile
    return MasterProfileData.model_validate(profile or {})


def _receipt_blobs(profile: MasterProfileData) -> list[tuple[str, str]]:
    """(enrichment record id, normalized blob of that record's new values)."""
    blobs: list[tuple[str, str]] = []
    if not profile.metadata:
        return blobs
    for rec in profile.metadata.enrichment_history:
        parts: list[str] = []
        for change in rec.changes:
            if change.new_value is None:
                continue
            if isinstance(change.new_value, str):
                parts.append(change.new_value)
            else:
                try:
                    parts.append(json.dumps(change.new_value, ensure_ascii=False, default=str))
                except (TypeError, ValueError):
                    continue
        blob = _norm(" ".join(parts))
        if blob:
            blobs.append((rec.id, blob))
    return blobs


# Receipts are only attached to units long enough to be distinctive — a bare
# year or a two-letter fragment would "match" nearly every record blob.
_RECEIPT_MIN_CHARS = 8


_DAYS_PER_YEAR = 365.25


def derive_tenure_ceiling_years(
    profile: MasterProfileData | dict[str, Any],
) -> float | None:
    """Years derivable from the vault's own dated spans — the #469 ceiling.

    The ENVELOPE: earliest dated start in the whole profile to the latest
    dated end, with an open-ended span ("present"/heute — no ``end_date``)
    counting to today. Deliberately the envelope and NOT the de-overlapped
    union that ``gap_inference._total_experience_years`` computes for
    seniority: a career break makes the union smaller than the span a
    candidate honestly describes ("seit 2004 in der Branche"), and this
    value is used to ACCUSE. Every choice here therefore resolves toward the
    larger, more permissive number.

    Read from every engagement (work, projects, volunteering — ADR-044's
    ``all_experiences``) plus education, because the claim this bounds is
    "years of experience" in the broadest sense the candidate might mean.
    An entry with no parseable ``start_date`` is skipped entirely, so an
    undated role can never LOWER the ceiling; a vault with no dated span at
    all returns ``None``, which disables the check (fail open — the Oracle
    never manufactures an accusation out of missing data).

    Open-ended spans use ``date.today()``. There is no audit-time "now" in
    the Oracle to derive it from: ``TruthfulnessReport`` stamps its own
    ``generated_at`` only after every verdict is decided, and
    ``gap_inference`` — the codebase's other date-arithmetic site — uses
    ``date.today()`` for exactly this case.

    ADR-062 classification: **FACT.** Date arithmetic over stored date
    fields; no prose is read. ADR-061 (clause 5, as amended 2026-08-02): the
    derived value is a CLASSIFICATION input — it may decide a verdict and
    appear in the Oracle's own audit note, and it may never be handed to a
    writer or reviewer as the candidate's claim. Nothing here reaches a
    prompt: ``ClaimVerdict.detail`` is report/UI-facing only.
    """
    p = _coerce_profile(profile)
    entries: list[Any] = [*p.all_experiences, *p.education]
    starts: list[date] = []
    ends: list[date] = []
    for entry in entries:
        start = _coerce_partial_date(getattr(entry, "start_date", None))
        if not isinstance(start, date):
            continue
        end = _coerce_partial_date(getattr(entry, "end_date", None))
        if not isinstance(end, date):
            # No end date = still running (``is_current``, "heute", or simply
            # unrecorded) — the permissive reading, per the docstring.
            end = date.today()
        starts.append(start)
        ends.append(max(end, start))
    if not starts:
        return None
    return max(0.0, (max(ends) - min(starts)).days / _DAYS_PER_YEAR)


def derive_earliest_dated_start(profile: MasterProfileData | dict[str, Any]) -> date | None:
    """The earliest dated start of the #469 envelope (same entries, same parse).

    #790 line L15: a start-year statement ("seit 2004 in der Branche") is
    checked against THIS, not as a duration to today. ADR-062: FACT (date
    fields only). ``None`` when nothing is dated — the check fails open.
    """
    p = _coerce_profile(profile)
    starts = [
        d
        for entry in [*p.all_experiences, *p.education]
        if isinstance(d := _coerce_partial_date(getattr(entry, "start_date", None)), date)
    ]
    return min(starts) if starts else None


#: #790 L10/L12 (D2-1 = A): a unit shorter than this carries no language signal
#: (``detect_language`` defaults a short label to 'de'), so it never votes.
OTHER_LANGUAGE_MIN_WORDS = 6
#: The share of long units in the OTHER supported language from which a
#: same-language pair counts as cross-language too (the mixed-vault case the
#: dominant-language trigger is blind to). Measured premise: 268 / 1,219
#: corpus pairs (22 %) sit at or above it while the trigger reads "same".
OTHER_LANGUAGE_MIN_SHARE = 0.2
_SUPPORTED_LANGUAGES = ("de", "en")


def _unit_language_shares(units: Sequence[EvidenceUnit]) -> dict[str, float]:
    long_units = [u for u in units if len(u.text.split()) >= OTHER_LANGUAGE_MIN_WORDS]
    if not long_units:
        return {}
    counts: dict[str, int] = {}
    for u in long_units:
        lang = detect_language(u.text)
        counts[lang] = counts.get(lang, 0) + 1
    return {k: v / len(long_units) for k, v in counts.items()}


def holds_other_language(index: VaultIndex, document_language: str | None) -> bool:
    """#790 lines L10/L12 (founder ruling D2-1 = A, ADR-068 amended 2026-10-20).

    A FACT about the pair, never a judgement about a claim: may the vault state
    evidence in a language other than ``document_language``? True when the
    vault's dominant language differs (ADR-068 seam A's own trigger) or when at
    least ``OTHER_LANGUAGE_MIN_SHARE`` of its long units read as the other
    supported language (the mixed vault). A literal miss on such a pair is "not
    checked across languages", never an absence-based accusation. ``None`` or an
    unsupported language fails OPEN to today's behaviour (False).
    """
    if document_language not in _SUPPORTED_LANGUAGES:
        return False
    if document_language != index.dominant_language:
        return True
    other = "en" if document_language == "de" else "de"
    return index.unit_language_shares.get(other, 0.0) >= OTHER_LANGUAGE_MIN_SHARE


def extend_vault_index(index: VaultIndex, entries: Sequence[tuple[str, str]]) -> VaultIndex:
    """A NEW index carrying ``entries`` as additional evidence beside the vault's own.

    ``entries`` are ``(path, text)`` pairs. The path is the evidence's provenance and is
    rendered into every :class:`EvidenceRef` the audit produces, so it must say where the
    evidence came from — e.g. ``"session.answer"`` for testimony the candidate typed in
    the micro-session that is being grounded.

    **Why this exists (ADR-040 amendment 2026-09-13, M5.7.1 / ruling W-2).** "Grounded"
    is a question about an evidence SET, and for one caller that set is not the vault
    alone. A CV-assist suggestion is written FROM an answer the candidate gave seconds
    earlier, which is by construction not yet in the vault; checking it against the vault
    only would withhold essentially every suggestion the feature exists to produce, and
    tell the candidate that a true fact they just typed is unsupported. Naming the set
    explicitly — and keeping the added units' provenance visible in the report — is the
    honest form of that. ADR-070 takes the same stance for scope testimony: an attested
    user statement is deliverable.

    Role-agnostic by construction: the added units carry no ``owner_ids``, so they may
    ground a claim under any position and can never make the attribution matcher think a
    claim belongs to an experience entry. They join ``units``, ``all_text_norm`` and
    ``figure_map`` — the three corpora a grounding or numbers check reads — and nothing
    else.

    ``dominant_language`` is deliberately NOT recomputed: it is a property of the VAULT's
    corpus (ADR-068 clause 2a, computed once over the whole blob), and one short answer
    must not be able to flip the cross-language judgement seam for the whole audit.
    ``denial_units`` is untouched for the reason its own field comment gives — a denial
    statement may never become free-floating grounding evidence, and nothing a caller
    passes here may enter that corpus either.

    Pure: the input index is not mutated.
    """
    extra: list[EvidenceUnit] = []
    for path, text in entries:
        if not isinstance(text, str):
            continue
        stripped = text.strip()
        if not stripped:
            continue
        extra.append(
            EvidenceUnit(
                path=path,
                text=stripped,
                text_norm=_norm(stripped),
                figures=(
                    extract_figures(stripped)
                    + extract_spelled_figures(stripped)
                    + extract_range_bare_numbers(stripped)
                ),
            )
        )
    if not extra:
        return index

    units = list(index.units) + extra
    figure_map = {k: list(v) for k, v in index.figure_map.items()}
    for unit in extra:
        for fig in unit.figures:
            figure_map.setdefault((fig.kind, fig.value), []).append(unit)
    return VaultIndex(
        units=units,
        all_text_norm=_norm(" ".join(u.text for u in units)),
        skill_names=list(index.skill_names),
        figure_map=figure_map,
        experience_ids=index.experience_ids,
        same_employer_ids=dict(index.same_employer_ids),
        denial_units=list(index.denial_units),
        dominant_language=index.dominant_language,
        derivable_tenure_years=index.derivable_tenure_years,
        earliest_dated_start=index.earliest_dated_start,
        unit_language_shares=dict(index.unit_language_shares),
        skill_spans=dict(index.skill_spans),
        skill_starts=dict(index.skill_starts),
        transcribed_skill_years=dict(index.transcribed_skill_years),
        stated_skill_tenures=dict(index.stated_skill_tenures),
        stated_tenure_windows=list(index.stated_tenure_windows),
        stated_skill_tenure_sources=dict(index.stated_skill_tenure_sources),
        credential_entries=index.credential_entries,
    )


def build_vault_index(profile: MasterProfileData | dict[str, Any]) -> VaultIndex:
    p = _coerce_profile(profile)
    units: list[EvidenceUnit] = []

    def _add(path: str, text: Any, owners: frozenset[str] = frozenset()) -> None:
        if not isinstance(text, str):
            return
        stripped = text.strip()
        if not stripped:
            return
        # #237 (run-4 residual): the vault's OWN prose may spell a small
        # count out ("a group of five squad captains") where generated document
        # prose (or a quantifier phrasing like "5+") uses a digit —
        # ``extract_spelled_figures`` bridges that ONLY on this, the vault-
        # indexing side (see its docstring), so the figure becomes citable
        # evidence instead of a fabricated-looking claim silently getting a
        # pass because the vault "doesn't have a 5" in digit form.
        # #412: a percent-range start additionally keeps its pre-distribution
        # plain-number reading — vault-side widening only, mirroring
        # ``extract_spelled_figures``' one-sided contract.
        figures = (
            extract_figures(stripped)
            + extract_spelled_figures(stripped)
            + extract_range_bare_numbers(stripped)
        )
        units.append(
            EvidenceUnit(
                path=path,
                text=stripped,
                text_norm=_norm(stripped),
                figures=figures,
                owner_ids=owners,
            )
        )

    summary = p.professional_summary
    _add("professional_summary.de", getattr(summary, "de", None))
    _add("professional_summary.en", getattr(summary, "en", None))

    # #237 (run-4 residual): location/nationality claims ("Based in Germany",
    # "EU work authorization") were structurally unverifiable — not because
    # the vault lacks the fact, but because ``build_vault_index`` never
    # indexed ``personal_info`` at all. Role-agnostic (no owner_ids), like
    # summary/skills — a candidate's location isn't scoped to one position.
    personal_info = p.personal_info
    if personal_info is not None:
        _add("personal_info.location", getattr(personal_info, "location", None))
        _add("personal_info.address", getattr(personal_info, "address", None))
        _add("personal_info.nationality", getattr(personal_info, "nationality", None))

    def _safe_id(value: Any) -> str | None:
        return value.strip() if isinstance(value, str) and value.strip() else None

    # `associated_experience` is a WorkEntry id on the reconcile path but a
    # company NAME on the CV-extraction path — resolve it exactly like the
    # US187 nesting step (services/cv._nest_projects) so an associated
    # project's evidence clears the position its bullets are rendered under.
    work_id_by_company: dict[str, str] = {}
    work_ids: set[str] = set()
    for w in p.work_experience:
        wid = _safe_id(w.id)
        if wid is None:
            continue
        work_ids.add(wid)
        company = (w.company or "").strip().lower()
        if company:
            work_id_by_company.setdefault(company, wid)

    def _project_owners(pr: Any) -> frozenset[str]:
        owners = {o for o in (_safe_id(pr.id),) if o}
        ref = _safe_id(getattr(pr, "associated_experience", None))
        if ref is not None:
            parent = ref if ref in work_ids else work_id_by_company.get(ref.lower())
            if parent is not None:
                owners.add(parent)
        return frozenset(owners)

    def _add_experience(prefix: str, entry: Any, owners: frozenset[str]) -> None:
        _add(f"{prefix}.role", getattr(entry, "role", None), owners)
        org = entry.org_label()
        if org:
            _add(f"{prefix}.org", org, owners)
        for j, r in enumerate(getattr(entry, "responsibilities", []) or []):
            _add(f"{prefix}.responsibilities[{j}]", r, owners)
        for j, a in enumerate(getattr(entry, "achievements", []) or []):
            _add(f"{prefix}.achievements[{j}]", a, owners)
        for j, t in enumerate(getattr(entry, "technologies", []) or []):
            _add(f"{prefix}.technologies[{j}]", t, owners)
        span = " – ".join(
            s for s in (getattr(entry, "start_date", None), getattr(entry, "end_date", None)) if s
        )
        if span:
            _add(f"{prefix}.dates", span, owners)

    experience_ids: set[str] = set()

    def _owners_of(entry: Any) -> frozenset[str]:
        owners = frozenset(o for o in (_safe_id(entry.id),) if o)
        experience_ids.update(owners)
        return owners

    for i, w in enumerate(p.work_experience):
        owners = _owners_of(w)
        _add_experience(f"work_experience[{i}]", w, owners)
        _add(f"work_experience[{i}].budget_managed", w.budget_managed, owners)
    project_by_id: dict[str, Any] = {}
    for i, pr in enumerate(p.projects):
        owners = _project_owners(pr)
        experience_ids.update(owners)
        _add_experience(f"projects[{i}]", pr, owners)
        _add(f"projects[{i}].description", pr.description, owners)
        pid = _safe_id(pr.id)
        if pid is not None:
            project_by_id[pid] = pr
    for i, v in enumerate(p.volunteer_activities):
        _add_experience(f"volunteer_activities[{i}]", v, _owners_of(v))

    skill_names: list[str] = []
    for i, s in enumerate(p.skills):
        _add(f"skills[{i}]", s.name)
        skill_names.append(s.name)
        # Sorbet WP-Q10 (ADR-046 am. 2026-11-17): a second name is a name the
        # person's own document or answer gave this skill (a ticked posting term,
        # an import alias) — it grounds a chip like the name does.
        for j, alias in enumerate(s.aliases or []):
            if isinstance(alias, str) and alias.strip():
                _add(f"skills[{i}].aliases[{j}]", alias)
                skill_names.append(alias)

    for i, e in enumerate(p.education):
        _add(f"education[{i}]", " ".join(x for x in (e.degree, e.field, e.institution) if x))
        span = " – ".join(x for x in (e.start_date, e.end_date) if x)
        if span:
            _add(f"education[{i}].dates", span)
        # ADR-111 — what the entry states beyond its degree is evidence like a
        # position's bullet; ADR-110 — so is each recorded wording of its names.
        _add(f"education[{i}].thesis_title", e.thesis_title)
        for j, b in enumerate(e.bullets):
            _add(f"education[{i}].bullets[{j}]", b)
        for name, pair in e.names_by_language.items():
            for lang, wording in pair.items():
                _add(f"education[{i}].names_by_language.{name}.{lang}", wording)

    for i, c in enumerate(p.certifications):
        _add(f"certifications[{i}]", " ".join(x for x in (c.name, c.issuing_organization or "") if x))
        if c.date_obtained:
            _add(f"certifications[{i}].dates", str(c.date_obtained))
        for lang, wording in (c.names_by_language.get("name") or {}).items():
            _add(f"certifications[{i}].names_by_language.name.{lang}", wording)

    for i, lang in enumerate(p.languages):
        _add(f"languages[{i}]", f"{lang.language} {lang.level or ''}")

    for i, pub in enumerate(p.publications):
        _add(f"publications[{i}]", getattr(pub, "title", None))

    # ADR-055 — signature stories: every prose field is an evidence unit, so a
    # document claim backed only by a story still verifies as grounded, and
    # figures stated in `outcome` become citable number provenance.
    #
    # #237 (F14): a story anchored to a specific experience via
    # ``experience_refs`` (the Skill provenance pattern, US172) now carries
    # that ownership too — an interview-derived story about a DIFFERENT role
    # is a foreign owner for a claim rendered under another position, exactly
    # like a work-entry achievement is (#196). A job-agnostic story (no
    # experience_refs) stays owner-neutral and grounds any position, same as
    # summary/skills — the presence of a real anchor is what changes, not the
    # unit kind.
    for i, story in enumerate(p.signature_stories):
        # #378/run-12 (sibling of #355, evidence on #378): a story's
        # ``experience_refs`` entry can name a PROJECT id (US172 provenance
        # pattern) rather than a work-experience id directly — the project's
        # OWN units already resolve to their parent work id via
        # ``_project_owners`` (US187 nesting), so a story ref pointing at
        # that same project must resolve the same way, or a claim anchored
        # to the parent position clears via the project's units but is
        # flagged "misattributed" via the story's units for the identical
        # underlying fact (run 12, controlling_emma_de: "Management-
        # Reporting auf Power BI umstellen", byte-identical detail text
        # reproduced by recon 2026-08-01). Reuses ``_project_owners``
        # itself rather than duplicating its resolution logic.
        #
        # A ref naming a work-experience id directly (or a volunteer
        # activity id — volunteer activities have no ``associated_experience``
        # parent to resolve to, so their own id already IS the correct owner,
        # same as before this fix) is kept as-is.
        #
        # #355: a ref matching NO known entity (dangling) is also kept
        # verbatim — removing it would flip fail-open/fail-closed behavior
        # for the attribution matcher, which is out of scope here.
        story_owners_set: set[str] = set()
        for r in story.experience_refs or []:
            if not isinstance(r, str):
                continue
            ref = r.strip()
            if not ref:
                continue
            pr = project_by_id.get(ref)
            if pr is not None:
                story_owners_set |= _project_owners(pr)
            else:
                story_owners_set.add(ref)
        story_owners = frozenset(story_owners_set)
        _add(f"signature_stories[{i}].title", story.title, story_owners)
        _add(f"signature_stories[{i}].challenge", story.challenge, story_owners)
        _add(f"signature_stories[{i}].mechanism", story.mechanism, story_owners)
        _add(f"signature_stories[{i}].outcome", story.outcome, story_owners)
        _add(f"signature_stories[{i}].benchmark", story.benchmark, story_owners)

    # ADR-046 receipts: attach enrichment record ids whose new-value blob
    # contains the unit's normalized text.
    for rec_id, blob in _receipt_blobs(p):
        for unit in units:
            if len(unit.text_norm) >= _RECEIPT_MIN_CHARS and unit.text_norm in blob:
                unit.receipt_ids.append(rec_id)

    figure_map: dict[tuple[str, str], list[EvidenceUnit]] = {}
    for unit in units:
        for fig in unit.figures:
            figure_map.setdefault((fig.kind, fig.value), []).append(unit)

    # #237 round-3: group WORK-EXPERIENCE ids by legal-form-suffix-tolerant
    # company name — every id in a group is a "same employer" sibling of
    # every other. Deliberately scoped to work_experience only (the concrete
    # bug shape); projects/volunteer entries have no comparable company
    # field to group by.
    company_groups: dict[str, set[str]] = {}
    for w in p.work_experience:
        wid = _safe_id(w.id)
        company = (w.company or "").strip()
        if wid is None or not company:
            continue
        key = _core_company_name(company).strip().lower()
        company_groups.setdefault(key, set()).add(wid)
    same_employer_ids: dict[str, frozenset[str]] = {
        wid: frozenset(group)
        for group in company_groups.values()
        for wid in group
    }

    # #422: denial statements indexed AFTER the receipt/figure_map passes on
    # purpose — they join neither (see the ``denial_units`` field comment).
    denial_units: list[EvidenceUnit] = []
    if p.metadata:
        for i, dc in enumerate(p.metadata.denied_concepts):
            statement = (dc.statement or "").strip()
            if not statement:
                continue
            denial_units.append(
                EvidenceUnit(
                    path=f"metadata.denied_concepts[{i}].statement",
                    text=statement,
                    text_norm=_norm(statement),
                    figures=(
                        extract_figures(statement)
                        + extract_spelled_figures(statement)
                        + extract_range_bare_numbers(statement)
                    ),
                )
            )

    all_text_norm = _norm(" ".join(u.text for u in units))
    credential_entries: list[tuple[str, str]] = []
    for i, c in enumerate(p.certifications):
        if (c.name or "").strip():
            credential_entries.append((f"certifications[{i}].name", c.name.strip()))
        for lang, wording in (c.names_by_language.get("name") or {}).items():
            credential_entries.append((f"certifications[{i}].names_by_language.name.{lang}", wording))
    for i, e in enumerate(p.education):
        if (e.degree or "").strip():
            credential_entries.append((f"education[{i}].degree", e.degree.strip()))
        for lang, wording in (e.names_by_language.get("degree") or {}).items():
            credential_entries.append((f"education[{i}].names_by_language.degree.{lang}", wording))
        for j, alias in enumerate(e.degree_aliases or []):
            if isinstance(alias, str) and alias.strip():
                credential_entries.append((f"education[{i}].degree_aliases[{j}]", alias.strip()))

    return VaultIndex(
        credential_entries=tuple(credential_entries),
        units=units,
        all_text_norm=all_text_norm,
        skill_names=skill_names,
        figure_map=figure_map,
        experience_ids=frozenset(experience_ids),
        same_employer_ids=same_employer_ids,
        denial_units=denial_units,
        **_denial_facts(profile, p),
        # ADR-068 clause 2a — corpus-level, once, over the SAME normalized
        # blob every grounding matcher already shares (never per-unit).
        dominant_language=detect_language(all_text_norm),
        # #469 — once per audit, from the typed profile's date fields.
        derivable_tenure_years=derive_tenure_ceiling_years(p),
        earliest_dated_start=derive_earliest_dated_start(p),
        unit_language_shares=_unit_language_shares(units),
        **_skill_duration_facts(p, units),
    )


def _denial_facts(raw: Any, p: MasterProfileData) -> dict[str, Any]:
    """The recorded denial concepts and the release corpus (see the
    ``VaultIndex.denied_concepts`` field). Never raises: on any error the index
    carries no denial facts, which offers what it offered before."""
    try:
        from applire.services.profile.reconcile.stance import denial_release_corpus

        concepts = tuple(
            d.concept for d in (p.metadata.denied_concepts if p.metadata else [])
            if isinstance(getattr(d, "concept", None), str) and d.concept.strip()
        )
        source = raw if isinstance(raw, dict) else p.model_dump(mode="json")
        return {"denied_concepts": concepts, "denial_release_text": denial_release_corpus(source)}
    except Exception:  # pragma: no cover — defensive
        return {}


# Characters around a stated duration in which its subject skill must be
# named — shared by the vault side (what the candidate stated) and the claim
# side (``audit._subject_tenure_flag``), so both read "about which skill" alike.
SUBJECT_WINDOW_BEFORE = 40
SUBJECT_WINDOW_AFTER = 60
# Boundaries a duration's subject is never read across (normalised text).
_SUBJECT_BARRIER_RE = __import__("re").compile(
    r"[,;.!?]|\b(?:und|and|sowie|oder|or|plus|as well as|while|während)\b"
)
# R4-1: the punctuation half of the barrier, and a second duration in the gap.
_SUBJECT_PUNCT_RE = __import__("re").compile(r"[,;.!?()]|\b(?:while|während)\b")
_GAP_DURATION_RE = __import__("re").compile(r"\b(?:years?|jahre?n?)\b")


def skills_near_duration(
    text: str, raw: str, names: Sequence[str]
) -> list[tuple[str, int]]:
    """Skills named within ~8 words of the duration ``raw`` in ``text``.

    Returns ``(name, distance)`` pairs, ``distance`` in normalised characters
    between the duration and the skill's nearest whole-token occurrence (a
    match the shared predicate grants only through a fold gets the window
    width). ADR-062: a FACT — whole-token presence and character positions.
    """
    import re

    from applire.services.ats_audit import surface_present_whole_token

    lower = text.lower()
    pos = lower.find(raw.strip().lower())
    if pos < 0:
        return []
    ws = max(0, pos - SUBJECT_WINDOW_BEFORE)
    we = pos + len(raw.strip()) + SUBJECT_WINDOW_AFTER
    window = _norm(text[ws:we])
    dur_start = len(_norm(text[ws:pos]))
    dur_end = dur_start + len(_norm(raw.strip()))
    out: list[tuple[str, int]] = []
    #: R4-1: (start, name, gap) of every whole-token occurrence AFTER the duration
    after: list[tuple[int, str, str]] = []
    before_without_barrier = False
    for name in names:
        if not surface_present_whole_token(name, window):
            continue
        n = _norm(name)
        best: int | None = None
        for m in re.finditer(r"(?<![0-9a-zäöüß])" + re.escape(n) + r"(?![0-9a-zäöüß])", window):
            if m.end() <= dur_start:
                gap = window[m.end():dur_start]
                d = dur_start - m.end()
            elif m.start() >= dur_end:
                gap = window[dur_end:m.start()]
                d = m.start() - dur_end
                after.append((m.start(), name, gap))
            else:
                gap, d = "", 0
            # A list or clause boundary between the duration and the skill
            # means the skill is another item, not the duration's subject:
            # "five years with Django and nine years with PostgreSQL",
            # "eight years of experience, I have worked with Django",
            # "SAP CO (knapp acht Jahre) und SAP FI" (corpus re-measure of
            # adversarial finding 4, 2026-10-07).
            if _SUBJECT_BARRIER_RE.search(gap):
                continue
            if m.end() <= dur_start:
                before_without_barrier = True
            best = d if best is None else min(best, d)
        if best is not None:
            out.append((name, best))
    # R4-1 (founder 2026-11-07; ux-audit-4 Felix): a conjunction BEFORE the first
    # skill after the duration joins the words that lead to it, not two items —
    # "8 years of experience designing and operating Python services". The FIRST
    # skill named after the duration is its subject across "and"/"und" when no
    # skill stands before the duration ("SAP CO (knapp acht Jahre) und SAP FI"
    # keeps SAP CO alone) and no punctuation or second duration lies between.
    # Every later skill keeps the conjunction barrier ("… Python services
    # (Django and FastAPI)" is about Python only).
    if after and not before_without_barrier:
        start, name, gap = min(after)
        if (
            not _SUBJECT_PUNCT_RE.search(gap)
            and not _GAP_DURATION_RE.search(gap)
            and name not in {n for n, _ in out}
        ):
            out.append((name, start - dur_end))
    return out


def duration_window_tokens(text: str, raw: str) -> frozenset[str]:
    """Content words in the ~8-word window around a stated duration (#747).

    ``skill_tokens`` minus the narrative function words, minus numbers and the
    year unit itself, at least 4 characters — what a restatement of the same
    sentence would share. ADR-062: a FACT (token presence).
    """
    from applire.services.ats_audit import skill_tokens
    from applire.services.oracle.matchers.grounding import _NARRATIVE_STOPWORDS

    pos = text.lower().find(raw.strip().lower())
    if pos < 0:
        return frozenset()
    w = text[max(0, pos - SUBJECT_WINDOW_BEFORE): pos + len(raw.strip()) + SUBJECT_WINDOW_AFTER]
    return frozenset(
        t for t in skill_tokens(w) - _NARRATIVE_STOPWORDS
        if len(t) >= 4
        and not any(c.isdigit() for c in t)
        and not t.startswith(("jahr", "year", "jähr", "jaehr"))
        and t not in _NUMBER_WORDS
    )


_NUMBER_WORDS = frozenset({
    "zwei", "drei", "vier", "fünf", "fuenf", "sechs", "sieben", "acht", "neun", "zehn",
    "elf", "zwölf", "zwoelf", "three", "four", "five", "seven", "eight", "nine",
    "eleven", "twelve", "twenty", "zwanzig",
})
# Shared content words a claim window needs with a stated-duration window to
# count as restating it (adversarial finding 4 corpus re-measure, 2026-10-07).
RESTATEMENT_MIN_SHARED = 2


def _governing_skill_starts(
    p: MasterProfileData, units: list[EvidenceUnit], names: list[str]
) -> dict[str, Any]:
    """Sorbet Q1 (e): per skill NAME, the start the person states for it, read by
    the ONE reader (``skill_enrichment.starts_from_texts``) over this index's own
    corpus — the evidence units (never ``personal_info``) and the denial
    statements — so the index never builds a second index from inside its build.
    The own-figure precedence (R4-1) is applied by the caller, which holds the
    stated tenures. Fail-open: ``{}``."""
    try:
        from applire.services.skill_enrichment import starts_from_texts

        texts = [(u.path, u.text) for u in units if not u.path.startswith("personal_info")]
        for i, d in enumerate(p.metadata.denied_concepts if p.metadata else []):
            statement = getattr(d, "statement", None)
            if isinstance(statement, str) and statement.strip():
                texts.append((f"metadata.denied_concepts[{i}].statement", statement))
        years = [
            int(m.group(1)) for w in p.work_experience
            if (m := re.match(r"\s*((?:19|20)\d{2})", str(w.start_date or "")))
        ]
        by_cf = starts_from_texts(texts, names, min(years) if years else None)
    except Exception:  # noqa: BLE001 — an audit input must never fail the audit
        return {}
    return {n: by_cf[n.casefold()] for n in names if n.casefold() in by_cf}


def _skill_duration_facts(
    p: MasterProfileData, units: list[EvidenceUnit]
) -> dict[str, Any]:
    """#747 — the vault-side facts of the per-subject duration check.

    Computed once per audit. ADR-062: FACTS only — whole-token presence and
    date arithmetic (via the shared enrichment instrument), a provenance
    label, and the durations the candidate's own text states.
    """
    from applire.services.skill_enrichment import evidenced_span_years

    names = [s.name for s in p.skills if s.category != "language" and s.name]
    texts = [u.text for u in units]
    # The candidate's own denial statements count too (ADR-064 STATED LIMITS
    # name adjacent STRENGTHS: "keine IFS/BRC-Erfahrung, aber zehn Jahre
    # ISO-9001-Audit-Praxis") — the letter restates them by design (#422).
    for d in p.metadata.denied_concepts if p.metadata else []:
        statement = getattr(d, "statement", None)
        if isinstance(statement, str):
            texts.append(statement)
    paths = [u.path for u in units] + ["metadata.denied_concepts"] * (len(texts) - len(units))
    stated: dict[str, float] = {}
    sources: dict[str, tuple[str, str]] = {}
    for path, text in zip(paths, texts):
        for t in extract_tenure_claims(text):
            for name, _dist in skills_near_duration(text, t.raw, names):
                if t.years > stated.get(name, 0.0):
                    stated[name] = t.years
                    sources[name] = (path, text)
    # Sorbet Q1 (e): the person's own start governs — R4-1's own figure first
    # (a skill in ``stated`` has no governing start), then a tight usable start
    # clips the counted ranges; any other start is recorded and withholds.
    starts = {
        n: v for n, v in _governing_skill_starts(p, units, names).items() if n not in stated
    }
    spans: dict[str, tuple[float, list[str]]] = {}
    transcribed: dict[str, int] = {}
    for s in p.skills:
        if s.category == "language" or not s.name:
            continue
        start = starts.get(s.name)
        span = evidenced_span_years(
            p, s.name, bound="upper",
            start=start if start is not None and start.tight and start.usable else None,
        )
        if span is not None:
            spans[s.name] = span
        if s.source == "transcribed" and s.years_experience is not None:
            transcribed[s.name] = s.years_experience
    return {
        "skill_spans": spans,
        "skill_starts": starts,
        "transcribed_skill_years": transcribed,
        "stated_skill_tenures": stated,
        "stated_skill_tenure_sources": sources,
        "stated_tenure_windows": [
            (t.years, duration_window_tokens(text, t.raw))
            for text in texts
            for t in extract_tenure_claims(text)
        ],
    }
