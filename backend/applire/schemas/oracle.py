# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Truthfulness Oracle contracts (ADR-052, E043).

The Oracle verifies a document against the master profile (the vault) and
returns a typed, receipt-carrying report. Verdict taxonomy v1 (ADR-052 §3):

- ``grounded``       — the claim traces to vault evidence (refs attached)
- ``inflated``       — target-vs-achieved stance mismatch (aspirational evidence
                       rendered as an achieved outcome)
- ``misattributed``  — role-attribution mismatch (v2, ADR-052 §6 / #196): the
                       claim's only backing evidence belongs to a different
                       position than the one it is rendered under
- ``unbacked``       — no vault evidence for the claim (or a figure in it)
- ``unverifiable``   — subjective/soft claim the vault cannot speak to
- ``not_applicable`` — (#237 round-3) a statement about the TARGET EMPLOYER,
                       not the candidate (e.g. a JD-sourced fact about the
                       recipient company) — structurally outside the vault's
                       domain (a different reviewer, ADR-021, validates these
                       against the JD). Also (#282, wave 7) a PURE denial or
                       third-party delegation ("I have not configured X
                       myself") — a negative statement with no positive claim
                       to ground, never a false-negative "unbacked" reading of
                       an honest disclosure. Extracted and shown, never
                       silently dropped, but excluded from the
                       ``unverifiable_dominated`` denominator — see
                       ``TruthfulnessReport.from_results``.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Literal, get_args

from pydantic import BaseModel, Field

# ADR-052 §5 — every report carries this stated limit, verbatim.
ORACLE_STATED_LIMIT = (
    "This report verifies consistency between the document and your profile "
    "(the vault). It cannot prove the vault itself: profile claims are "
    "self-attested; interview provenance mitigates but does not eliminate this."
)

# The current report schema version (bump on breaking shape changes; the
# marker data files carry their own version field). 1.1 = the additive
# ``misattributed`` verdict + fifth counts key (Oracle v2 role attribution).
# 1.2 = the additive ``not_applicable`` verdict + sixth counts key (#237
# round-3, employer-fact claims). 1.3 = ADR-068 bounded equivalence
# judgement: the additive ``judgement_unavailable`` field (a claim COUNT, not
# a verdict — the verdict taxonomy itself is unchanged) and the two new
# ``CheckerId`` values below. 1.4 = ADR-068's 2026-08-08 amendment: the
# ``sentence_triage`` CheckerId (#309 + #373) — again additive, again no new
# verdict (triage's exemptions reuse ``not_applicable``).
ORACLE_REPORT_VERSION = "1.4"

Verdict = Literal[
    "grounded", "inflated", "misattributed", "unbacked", "unverifiable",
    "not_applicable",
]

# Checker ids, carried on every verdict so a report line is attributable to
# the code (or the narrow entailment/judgement call) that produced it.
# ADR-068 — ``cross_language_judgement`` and ``restatement_judgement`` are the
# two bounded equivalence judgement seams; never reuse ``entailment`` (a
# different, older narrow call with its own budget/prompt/token cap).
CheckerId = Literal[
    "numbers",
    "grounding",
    "stance",
    "attribution",
    "entailment",
    "extraction",
    "cross_language_judgement",
    "restatement_judgement",
    # ADR-068 amended 2026-08-08 (#309 + #373) — the PRE-GRADING sentence
    # triage seam: a letter sentence classified ``employer-fact``,
    # ``epistolary-form`` or (amended 2026-09-18, #697 lines 15 + 20)
    # ``candidate-limit`` is exempted from vault grading and carries this
    # checker on its visible, quoted ``not_applicable`` verdict. Permissive
    # polarity: a mis-classification exempts a real claim, so unavailability
    # of any kind audits the sentence instead of exempting it.
    "sentence_triage",
    # ADR-061/048 amended 2026-10-23 (ruling B3-10, WP-FO): a letter sentence
    # built from what the candidate typed into THAT letter's form
    # (``pre_gen_inputs`` motivation / availability / salary) — the candidate's
    # own statement for that letter, shown neutral ("aus deiner Eingabe im
    # Formular") on a ``not_applicable`` verdict. Nothing reaches the vault.
    "letter_form_input",
    # ADR-100 M-3 (founder ruling R-4 = option B): the equivalence judge, handed
    # the keyword ledger's verified backing quote as its FIRST evidence
    # candidate, judged that THIS sentence is supported (activity, level,
    # figures, employer). Grant-only: a "no" keeps the deterministic verdict.
    "backing_judgement",
    # ADR-101 amended 2026-11-27 (#856): the figure placement judge read which
    # work a statement credits with a figure; code found it is not the work the
    # figure's own profile statement names. Hold-only: it never grounds.
    "figure_placement_judgement",
    # ADR-103 (SG-13): the call that decides a statement against the whole profile.
    "statement_check",
]

Stance = Literal["aspirational", "achieved"]

DocumentKind = Literal["cv", "cover_letter", "external"]


class EvidenceRef(BaseModel):
    """A pointer into the vault backing (or contradicting) a claim.

    ``kind=profile_path`` refs address the profile JSONB by dotted path
    (e.g. ``work_experience[1].achievements[0]``). ``kind=enrichment_record``
    refs carry an ADR-046 receipt id from ``metadata.enrichment_history`` —
    the provenance trail for *how* that evidence entered the vault.
    """

    #: ``letter_form`` (B3-10, additive): ``ref`` is ``pre_gen_inputs.<field>`` of
    #: the audited letter — never a profile path.
    kind: Literal["profile_path", "enrichment_record", "letter_form"]
    ref: str
    excerpt: str = ""


class Claim(BaseModel):
    """One checkable statement extracted from the document."""

    text: str
    # Dotted location inside the source document, e.g. "summary[0]",
    # "work_history[1].bullets[2]", "body.paragraphs[0][1]", "text[4]".
    location: str
    # ``clause`` (#237): a narrative sentence decomposed into a smaller,
    # independently checkable fragment — the letter path's answer to the
    # F14 "one multi-fact sentence never clears the coverage floor" defect.
    # ``entry`` (ADR-052 amended 2026-10-23, ruling B3-9): a CV's structured
    # certification name or education degree, graded against the vault's ENTRIES
    # (``audit._verify_entry_claim``) — additive.
    kind: Literal["sentence", "bullet", "skill", "clause", "entry"] = "sentence"
    # The source WorkEntry.id of the position this claim is rendered under
    # (carried on TailoredWorkEntry.id since US187). None for role-agnostic
    # surfaces (summary, skills) and legacy/id-less tailored data — the
    # attribution matcher then stays silent (fails open to v1 behaviour).
    # #237: letter claims are NOT unconditionally role-agnostic anymore — a
    # sentence naming exactly one known employer/project is stamped with that
    # role's id too (see extract.extract_claims_from_letter), so the same
    # matcher becomes reachable for the letter path.
    source_experience_id: str | None = None
    # #248 — every experience/project id whose employer/project name is named
    # LOOSELY (word-boundary substring, legal-form-suffix tolerant,
    # ambiguity across same-company duplicate ids and multiple distinct
    # employers alike TOLERATED) in the SENTENCE this claim/clause was
    # extracted from. Deliberately a separate, more permissive signal than
    # ``source_experience_id`` (the strict "exactly one candidate, fail open
    # on any ambiguity" anchor, #237): it lets the non-figure ownership check
    # (``oracle.audit._unattributable_evidence_flag``) tell "this clause's
    # OWN sentence already names an owner of its evidence" apart from "the
    # letter names an owner somewhere else, but not here" — the distinction
    # that keeps an honest, single-employer sentence grounded even when the
    # strict anchor couldn't stamp it (e.g. the vault's legal-form company
    # name vs. the letter's shortened mention). Empty for non-letter callers.
    sentence_named_ids: frozenset[str] = Field(default_factory=frozenset)
    # #237 round-3: True when this clause/sentence is a statement about the
    # TARGET EMPLOYER (mentions the recipient company, or continues a run of
    # such sentences within the same paragraph, with NO first-person pronoun
    # anywhere) rather than the candidate — see
    # ``extract.extract_claims_from_letter``'s employer-fact classification.
    # ``verify_claim`` short-circuits these to ``not_applicable`` before any
    # vault-grounding attempt; always ``False`` for non-letter callers.
    is_employer_fact: bool = False
    # #282 (wave 7): True when this clause/sentence is a PURE denial or
    # third-party delegation ("I have not configured X myself"; "X was
    # handled by our system engineer") with NO positive claim of its own —
    # the vault holds no "evidence of absence", so these can never verdict
    # ``grounded`` and must not count toward ``unverifiable_dominated``
    # either. See ``extract.extract_claims_from_letter``'s denial
    # classification (``_is_pure_denial_clause``). Conservative by
    # construction: a clause that denies one thing but ALSO smuggles a real
    # positive claim ("I have not led AI teams, though I effectively ran the
    # ML org") stays ``False`` — the #207/#278 lesson, over-fire is as
    # damaging as under-fire. ``verify_claim`` short-circuits a ``True``
    # claim to ``not_applicable`` exactly like ``is_employer_fact``; always
    # ``False`` for non-letter callers.
    is_denial: bool = False
    # #697 line 24 (blind Kaile probe, 2026-09-19): True when this claim's
    # ``source_experience_id`` was NOT named in its own sentence but INHERITED
    # from the paragraph's carried anchor (``extract.extract_claims_from_letter``
    # docstring point 5 — "At Company X, I did A. This also enabled B."). The
    # carried id is a reading aid, not a claim the sentence makes: the reader
    # of "HGB, Reporting und Konsolidierung bilden hierfuer eine angrenzende
    # Grundlage" sees NO employer at all, so "rendered under a role it does not
    # belong to" (the ``misattributed`` detail) describes a rendering the
    # document never performed. ``verify_claim`` therefore lets an inherited
    # anchor GROUND a claim through the carried role's evidence exactly as
    # before, but never lets it ACCUSE — every ``_attribution_red_flag`` call
    # sees ``None`` instead. Serialised into the report so a reader can see why
    # no accusation fired on foreign-owned evidence. Always ``False`` for a
    # sentence that names its own employer, and for every non-letter caller.
    # Sorbet fix round after adv/holds (D-6/D-7): where a READER places such a
    # claim is a judgement (``audit``'s placement seam), never this flag's.
    anchor_inherited: bool = False


class ClaimVerdict(BaseModel):
    verdict: Verdict
    checker: CheckerId
    evidence: list[EvidenceRef] = Field(default_factory=list)
    # Short English audit note (the UI localizes verdict labels; the detail is
    # shown verbatim as supporting context, like ATS check details).
    detail: str | None = None
    # RULING E-1 / NOTE A-3 (2026-09-24): the verbatim figure strings a
    # ``numbers``-checker ``unbacked`` verdict names — the structured twin of
    # the detail prose, so *take it out for me* can remove exactly those
    # figures instead of the whole claim. Empty for every other verdict and on
    # reports that predate the field.
    figures: list[str] = Field(default_factory=list)
    # ADR-052 amended 2026-10-22 (WP-T, tier C): a stable key for the detail's
    # sentence and its parameters, so a surface can say it in the user's
    # language; ``detail`` stays the English text for every other reader. None on
    # verdicts whose detail has no key yet and on older reports.
    detail_key: str | None = None
    detail_params: dict[str, str] = Field(default_factory=dict)
    # ADR-099 cl. 2 (UAT-2 fix round, WP-B): the delivery class of this row's
    # kind (``oracle:<detail_key or verdict>``) from the one finding registry
    # (``services.finding_registry``) and the resolver of its one action. Set by
    # ``finding_registry.annotate_truthfulness`` on every flagged verdict the
    # review surface reads. None on reports persisted before it = unclassified
    # (a renderer must not read None as "S").
    delivery_class: Literal["F", "A", "U", "S"] | None = None
    resolver: str | None = None


class ClaimResult(BaseModel):
    claim: Claim
    verdict: ClaimVerdict


class TruthfulnessReport(BaseModel):
    version: str = ORACLE_REPORT_VERSION
    document_kind: DocumentKind
    claims: list[ClaimResult] = Field(default_factory=list)
    # Verdict -> count, always carrying all five keys.
    counts: dict[str, int] = Field(default_factory=dict)
    # #237 — "an unverifiable-dominated report should itself fail louder":
    # True when STRICTLY MORE THAN HALF of all claims verdicted
    # ``unverifiable`` (a tie, e.g. 2/4, is not dominated). A backend-computed
    # fact rather than a UI-only heuristic re-derived from raw counts, so any
    # report consumer (frontend panel, future export, agent channel) sees the
    # same judgement. ``False`` for an empty report — no claims, nothing
    # dominates.
    unverifiable_dominated: bool = False
    # ADR-068 — count of JUDGEMENT RESOLUTIONS that could not run to a
    # decided, citation-verified answer: provider failure or absence, the
    # per-document judgement budget exhausted, or the model's own quote
    # failing citation verification. Covers the cross-language and
    # restatement seams AND (amendment of 2026-08-08) the pre-grading
    # sentence-triage seam, so one claim can contribute more than once when
    # both its triage and a vault-side seam went unresolved. The MAGNITUDE
    # semantics changed with triage: an outage counts a letter's FULL triage
    # set, not seams A/B's residual few — panel copy must not assume the
    # count is small. NOT a verdict — every one of these claims still
    # carries a real ``Verdict`` (the clause-3 fail-safe, normally
    # ``unverifiable``); this is a transparency count, so a report consumer
    # can tell "the deterministic layer was silent AND the judgement layer
    # never got to answer" apart from "the judgement layer looked and found
    # nothing".
    judgement_unavailable: int = 0
    # MD-G13: of those, the claims the letter placement judgement was asked about
    # and gave no usable answer for (timeout, provider error, refused, malformed,
    # an unclear citation). Not a verdict either — but unlike the transparency
    # count above, it makes the audit INCOMPLETE: the wrong-employer check did not
    # run for those claims, so the audit seam holds the document as "not
    # re-checked" (see ``services.oracle.incomplete_reason``). An "uncertain" or
    # "no position" answer IS an answer and is not counted.
    placement_unavailable: int = 0
    #: ADR-103 cl. 7: statements the call could not check (also counted in
    #: ``placement_unavailable``, which makes the audit incomplete, MD-G13).
    statement_check_unavailable: int = 0
    # ADR-052 §5 — never omitted, never blocks delivery in v1 (ADR-040
    # attestation remains the delivery gate).
    stated_limit: str = ORACLE_STATED_LIMIT
    generated_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )

    @classmethod
    def from_results(
        cls,
        document_kind: DocumentKind,
        results: list[ClaimResult],
        judgement_unavailable: int = 0,
        placement_unavailable: int = 0,
    ) -> "TruthfulnessReport":
        # Derived from the Verdict vocabulary so adding a verdict can never
        # desync the counts keys (KeyError at audit time otherwise).
        counts = {v: 0 for v in get_args(Verdict)}
        for r in results:
            counts[r.verdict.verdict] += 1
        # #237 round-3: ``not_applicable`` (employer-fact) claims are shown
        # but never count toward the ratio — a letter that correctly engages
        # with the employer (#255) must not be penalised for it.
        checkable_total = len(results) - counts["not_applicable"]
        dominated = (
            checkable_total > 0
            and counts["unverifiable"] / checkable_total > 0.5
        )
        return cls(
            document_kind=document_kind,
            claims=results,
            counts=counts,
            unverifiable_dominated=dominated,
            judgement_unavailable=judgement_unavailable,
            placement_unavailable=placement_unavailable,
        )


class TruthfulnessReportResponse(BaseModel):
    """US246 API envelope — mirror of ``ATSReportResponse`` (ADR-039 pattern):
    ``report`` is null until generation + self-audit complete (or when the
    audit failed / the row predates Tiramisu)."""

    document_id: uuid.UUID
    status: str
    report: TruthfulnessReport | None = None
