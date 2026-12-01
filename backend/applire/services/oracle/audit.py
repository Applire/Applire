# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""US243/US244/US245 — the Oracle aggregator (ADR-052).

Deterministic-first: matchers run before any LLM is consulted, and their red
flags (``unbacked`` figures, ``inflated`` stance) return IMMEDIATELY — the
narrow entailment call is structurally unreachable once a deterministic red
flag exists, which is how "entailment may never overrule a deterministic red
flag" (ADR-052 §2) is enforced. Entailment fires only where deterministic
checks cannot decide, and its budget is hard-capped per document.

#243-adjacent (letter figure ownership, live-reproduced 2026-07-24): a letter
clause naming no employer (or two — :func:`extract._find_employer_anchor`
fails open on ambiguity) carries no ``source_experience_id``, so the existing
per-figure attribution red flag (:func:`_attribution_red_flag`, #196) never
fires for it — by design, it only judges claims that ARE anchored. That left
a genuine ownership gap: an unanchored figure whose only vault backing is
owned by a position the letter simply never (or ambiguously) names verdicted
``grounded`` from evidence that, read narratively, belongs to someone else.
:func:`_unattributable_evidence_flag` closes it: for letters only (CV bullets
always carry their real rendered-position id directly, no ambiguity to
resolve), an unanchored claim backed exclusively by owned units downgrades to
``unverifiable`` UNLESS (a) the claim's OWN enclosing sentence already names
one of the owning positions (``Claim.sentence_named_ids``, #248 — see below),
or (b) the letter names exactly one employer/project overall and that one
owns the evidence — the same "ambiguity beats false certainty" rule the
anchor matcher itself already applies.

#248 (non-figure letter ownership, live-reproduced 2026-07-24,
generated_cover_letters 37ee8f77-...): df78cac's fix above was scoped to
FIGURES only (the per-figure loop in ``verify_claim`` §2). A figure-FREE
clause — "a deterministic verification layer ensuring trustworthiness.",
NordPharm-sentence-adjacent but exclusively Applire-owned — reaches
``verify_claim``'s SEPARATE figure-free grounding branch (§3), which had no
equivalent ownership check at all: an unanchored figure-free claim backed
exclusively by owned evidence simply verdicted ``grounded``, full stop.
:func:`_unattributable_evidence_flag` is now generalized (renamed from
``_unattributable_figure_flag``) to accept ANY evidence-unit list, and §3
calls it exactly like §2c does for figures. The extra ``sentence_named_ids``
escape (a) is what keeps this from over-dropping an honest, single-employer
sentence whose evidence genuinely belongs to it but whose STRICT anchor
failed for an unrelated reason (e.g. the vault's legal-form company name vs.
the letter's shortened mention, #248) — without it, the letter-wide escape
(b) alone cannot tell "this clause's own sentence names its true owner" apart
from "the letter names an owner somewhere else, but not here", and would
wrongly flag the former too (see ``test_oracle_letter_nonfigure_ownership.py``).
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Literal

from applire.constants import (
    ORACLE_ENTAILMENT_MAX_TOKENS,
    ORACLE_MAX_ENTAILMENT_CALLS,
    ORACLE_MAX_JUDGEMENT_CALLS,
    ORACLE_MAX_TRIAGE_CALLS,
)
from applire.prompts.oracle_audit import (
    ENTAILMENT_SYSTEM_PROMPT as _ENTAILMENT_SYSTEM_PROMPT,
    build_entailment_prompt,
)
from applire.prompts.oracle_judgement import (
    ORACLE_JUDGEMENT_BATCH_SIZE,
    ORACLE_JUDGEMENT_SYSTEM_PROMPT,
    build_judgement_user_prompt,
    judgement_call_max_tokens,
)
from applire.prompts.oracle_triage import (
    ORACLE_TRIAGE_BATCH_SIZE,
    ORACLE_TRIAGE_SYSTEM_PROMPT,
    TRIAGE_CLASSES,
    build_triage_user_prompt,
    triage_call_max_tokens,
)
from applire.services.ats_audit import (
    _norm,
    skill_tokens,
    surface_present,
    surface_present_whole_token,
)
from applire.services.citation import citation_present
from applire.schemas.oracle import (
    Claim,
    ClaimResult,
    ClaimVerdict,
    DocumentKind,
    EvidenceRef,
    TruthfulnessReport,
    Verdict,
)
from applire.services.oracle.extract import (
    extract_claims_from_letter,
    extract_claims_from_tailored,
    extract_claims_from_text,
    letter_named_experience_ids,
    named_in_denial_segment,
    split_sentences,
)
from applire.services.oracle.matchers import (
    EvidenceUnit,
    VaultIndex,
    build_vault_index,
    extract_figures,
    extract_tenure_claims,
    find_foreign_owner,
    ground_skill_claim,
    ground_text_claim,
    ground_via_role_union,
    ground_via_skill_union,
    holds_other_language,
    match_figures,
    skills_near_duration,
)
from applire.services.oracle.credentials import (
    ATTESTATION_FAMILIES,
    detect_credentials,
    entry_backing,
    fold as credential_fold,
    kind_for_location as credential_kind_for_location,
    unbacked_credentials,
)
from applire.services.oracle.matchers.vault import (
    RESTATEMENT_MIN_SHARED,
    duration_window_tokens,
    extend_vault_index,
)
from applire.services.oracle.matchers.figures import (
    _IDENTIFIER_PREFIX,
    _identifier_spans,
    identifier_matches,
)
from applire.services.oracle.matchers.grounding import GROUNDED_MIN_COVERAGE, _NARRATIVE_STOPWORDS
from applire.services.oracle.stance import classify_stance
from applire.services.oracle.backing import (
    LedgerBacking,
    backing_for_skill,
    backings_named_in,
    ledger_backings as _ledger_backings,
    stored_denial_cover,
    with_ledger_denials,
)
from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

_EXCERPT_CHARS = 160

# ADR-068 — human labels for the two DE/EN document languages the cross-
# language judgement seam quotes in its "grounded" detail text. Falls back to
# the bare language code for anything else (out of DACH-native scope today,
# but never a reason to raise).
_LANGUAGE_LABELS = {"de": "German", "en": "English"}


def _claimable_index(profile: Any) -> VaultIndex:
    """The vault index every Oracle grading reads: :func:`build_vault_index`
    over the CLAIMABLE vault (``exclude_unconfirmed``, ADR-061 cl. 3 + the
    2026-08-08 amendment — an ``unconfirmed`` entry backs nothing, a
    ``denied`` one was retracted). Before build-2 adversarial F-A (ruling R3-a,
    R3-1 precedent ADR-061 cl. 3) the Oracle indexed the FULL profile, so a
    skill chip backed only by such a row read ``grounded`` while the generator
    (``cv.py``) and the ATS (``grounding_vault_index``) already read the
    filtered vault. A typed profile is dumped first, so the filter sees the
    same JSON every other reader filters. Evidence ``skills[i]`` paths index
    the filtered list, exactly as the ATS index always has."""
    from applire.services.profile.reconcile.stance import exclude_unconfirmed

    raw = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
    return build_vault_index(exclude_unconfirmed(raw) if isinstance(raw, dict) else raw)


def _profile_aims(profile: Any) -> list[str]:
    """D-12: the profile's ``not_yet_reached`` lines (stripped, non-empty) — the
    candidate's own "not reached yet" answers. Never raises."""
    from applire.services.prompt_view import aim_and_other_lines

    raw = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
    if not isinstance(raw, dict):
        return []
    return [a.strip() for a in aim_and_other_lines(raw)[0] if a.strip()]


def _denial_covers(text: str, idx: VaultIndex) -> bool:
    """Does one of the candidate's recorded denials cover ``text`` at its STORED
    scope? ``backing.stored_denial_cover`` — the record's own words declare the
    term, or the job's ledger holds the term's row as denied (Sorbet WP-Q5 (c),
    ADR-064 amended 2026-11-15). Before, this read ``stance.denials_covering``,
    whose compound-containment arm the ledger had withdrawn (G-1): one denial was
    read at two scopes. Never raises."""
    return bool(stored_denial_cover([text], idx))


def _evidence_refs(units: list[EvidenceUnit]) -> list[EvidenceRef]:
    refs: list[EvidenceRef] = []
    seen_receipts: set[str] = set()
    for unit in units:
        refs.append(
            EvidenceRef(kind="profile_path", ref=unit.path, excerpt=unit.text[:_EXCERPT_CHARS])
        )
        for rid in unit.receipt_ids:
            if rid not in seen_receipts:
                seen_receipts.add(rid)
                refs.append(EvidenceRef(kind="enrichment_record", ref=rid))
    return refs


class _EntailmentBudget:
    """Per-document cap on entailment calls (ADR-052: narrow and capped)."""

    def __init__(self, limit: int = ORACLE_MAX_ENTAILMENT_CALLS):
        self.remaining = limit

    def take(self) -> bool:
        if self.remaining <= 0:
            return False
        self.remaining -= 1
        return True


# ── ADR-068 — bounded equivalence judgement (cross-language + restatement) ──
#
# The deterministic layer above is a LITERAL matcher: it can prove a claim
# traces to the vault, but cannot tell a faithful restatement from a genuine
# miss. Two narrow seams defer that ONE question to a model, batched once per
# document (clause 6) rather than per claim — see
# ``applire.prompts.oracle_judgement`` for the full contract and rationale.
#
# ``verify_claim`` never calls the judgement provider itself. When a seam
# triggers it either (a) resolves IMMEDIATELY to the clause-3 fail-safe
# verdict, when no ``judgement_sink`` is wired (a bare ``verify_claim`` call,
# outside ``audit_document``'s batching), or (b) appends a ``_SeamCandidate``
# to the sink and returns it AS THE VERDICT SLOT — ``audit_document`` checks
# for this marker, holds the fail-safe verdict as a placeholder, and
# overwrites it once the batched judgement call resolves (or leaves it,
# fail-safe, if resolution never lands one).


@dataclass
class _SeamCandidate:
    """One claim deferred to the batched judgement pass."""

    seam: Literal[
        "cross_language", "restatement", "letter_form", "backing", "skill_equivalence", "placement"
    ]
    claim_text: str
    units: list[EvidenceUnit]
    # cross_language only: corresponds=false/uncertain -> this verdict stands
    # (the pre-existing deterministic miss). None for restatement (its own
    # polarity is symmetric — see _resolve_seam_candidate).
    deny_verdict: ClaimVerdict | None
    # What the claim verdicts as if the judgement never resolves cleanly
    # (unavailable/malformed/citation-dropped) — non-accusatory (ADR-068
    # clause 3), except on the owner-language attribution check, where it IS
    # the pre-existing misattribution flag (MD-Q11: no loosening without
    # positive evidence).
    unavailable_verdict: ClaimVerdict
    vault_language_label: str | None = None
    # letter_form only (B3-10 follow-up): the neutral form mark a clean
    # "corresponds" with a verified citation resolves to.
    grant_verdict: ClaimVerdict | None = None
    # backing only (ADR-100 M-3): each unit's position label ("Role, Company"
    # or None for a role-agnostic unit), rendered beside — never inside — the
    # quotable unit text so the judge can weigh the employer half of the claim.
    unit_labels: list[str | None] | None = None
    # backing only: the position group the claim is anchored to. A grant must
    # cite a unit this group OWNS — a role-agnostic unit (a bare skill) is
    # context for the judge, never the sole proof of an employer-bound claim.
    anchor_ids: frozenset[str] | None = None
    # backing only, ADR-068 cl. 2a text attachment (RULING T-5): a cross-language
    # line offered with its own position's units, not a ledger row. A grant reads
    # as Seam A's (``cross_language_judgement``); an unanswered item leaves the
    # audit incomplete (MD-G13), never a silent grant.
    cross_language_text: bool = False
    # cross_language only (Sorbet WP-Q5 (a), MD-Q11): the owner-language
    # attribution check. Grant-only — the citation must be a whole offered unit
    # or a whole sentence of one, and every non-grant (including an unavailable
    # judgement) keeps ``deny_verdict``, the misattribution flag; such a fallback
    # degrades nothing and is not counted as an unavailable judgement.
    owner_attribution: bool = False
    # placement only (fix round after adv/holds, D-6/D-7): the letter paragraph the
    # claim stands in, and the misattribution flag each position would raise if the
    # reader places the claim there (computed deterministically before the call).
    context: str | None = None
    placement_flags: "dict[str, ClaimVerdict | _SeamCandidate] | None" = None
    # placement only: set when the reader's position re-grades to the owner-language
    # check (WP-Q5 (a)) — that judgement runs next, before the flag can stand.
    placement_followup: "_SeamCandidate | None" = None
    placement_label: str | None = None


def _find_citing_unit(quote: str | None, units: list[EvidenceUnit]) -> EvidenceUnit | None:
    for unit in units:
        if citation_present(quote, [unit.text]):
            return unit
    return None


def _cross_language_trigger(document_language: str | None, index: VaultIndex) -> bool:
    """ADR-068 clause 2a — a deterministic miss AND the document's language
    differs from the vault's own dominant language. ``document_language is
    None`` (the caller opted out, or a non-letter/CV audit) fails OPEN to
    today's behaviour — the seam never fires."""
    return document_language is not None and document_language != index.dominant_language


def _cross_language_candidate(
    claim_text: str,
    index: VaultIndex,
    document_language: str | None,
    units: list[EvidenceUnit],
    deny_verdict: ClaimVerdict,
    judgement_sink: "list[_SeamCandidate] | None",
) -> "ClaimVerdict | _SeamCandidate | None":
    """ADR-068 Seam A. ``None`` when the trigger doesn't hold or there is
    nothing to judge against — the caller keeps its pre-existing verdict.
    Otherwise a resolved fail-safe :class:`ClaimVerdict` (no sink wired) or a
    deferred :class:`_SeamCandidate` (sink wired — resolved later, batched)."""
    if not _cross_language_trigger(document_language, index) or not units:
        return None
    unavailable = ClaimVerdict(
        verdict="unverifiable",
        checker="cross_language_judgement",
        evidence=_evidence_refs(units),
        detail=(
            "This claim's language differs from the vault's own — an "
            "equivalence judgement could not confirm whether it restates the "
            "candidate's vault evidence, so this is left as an honest gap "
            "rather than an accusation (ADR-068)."
        ),
        detail_key="crossLanguageUnconfirmed",
    )
    candidate = _SeamCandidate(
        seam="cross_language",
        claim_text=claim_text,
        units=units,
        deny_verdict=deny_verdict,
        unavailable_verdict=unavailable,
        vault_language_label=_LANGUAGE_LABELS.get(index.dominant_language, index.dominant_language),
    )
    if judgement_sink is None:
        logger.info(
            "ORACLE_JUDGEMENT_UNAVAILABLE reason=no_sink seam=cross_language"
        )
        return unavailable
    judgement_sink.append(candidate)
    return candidate


#: WP-Q5 (a): the owner units one attribution item may carry (ADR-068 cl. 6, the
#: per-item token share; a role rarely holds more, and the first units are its
#: recorded ones, before interview additions).
_OWNER_LANGUAGE_MAX_UNITS = 12

#: WP-Q5 (a), MD-Q11 F1: the units that can carry a position's CONTENT — its
#: responsibilities, achievements and the bullets/description of a project tied to
#: it. A role title, a company name, a technology label or a date says nothing a
#: bullet could restate, so it is never offered and never cited.
_OWNER_CONTENT_PATH_RE = re.compile(r"\.(?:responsibilities|achievements)\[\d+\]$|\.description$")


def _decided_language(text: str) -> str | None:
    """MD-Q11 F3 / RULING Q5-3: ONE text's language, decided by the per-item
    instrument (``item_language_scores``, ADR-066) — ``None`` when the text is
    shorter than ``ITEM_LANGUAGE_MIN_WORDS`` or the evidence ties (a tie is no
    evidence; the detector's 'de' default is not used here)."""
    from applire.utils.language_detection import ITEM_LANGUAGE_MIN_WORDS, item_language_scores

    if len(re.findall(r"[^\W\d_]+", text or "")) < ITEM_LANGUAGE_MIN_WORDS:
        return None
    de_score, en_score = item_language_scores(text)
    if de_score > en_score:
        return "de"
    if en_score > de_score:
        return "en"
    return None


def _whole_unit_or_sentence(quote: str | None, units: list[EvidenceUnit]) -> EvidenceUnit | None:
    """MD-Q11 F1: the owner judge's citation is a WHOLE unit, or a WHOLE sentence of
    one, of the offered units — under the shared ``normalize_citation`` fold, with
    a trailing full stop/semicolon ignored on both sides. A fragment ("in der", "a",
    a role title) is no citation: it shows no restatement of anything."""
    from applire.services.citation import normalize_citation

    def _fold(text: str) -> str:
        return normalize_citation(text).rstrip(" .;:!?")

    if not isinstance(quote, str):
        return None
    q = _fold(quote)
    if not q:
        return None
    for unit in units:
        if q == _fold(unit.text) or any(q == _fold(sent) for sent in split_sentences(unit.text)):
            return unit
    return None


def _owner_language_candidate(
    claim_text: str,
    idx: VaultIndex,
    owner_id: str | None,
    document_language: str | None,
    flag: ClaimVerdict,
    judgement_sink: "list[_SeamCandidate] | None",
) -> "ClaimVerdict | _SeamCandidate | None":
    """Sorbet WP-Q5 (a), ADR-068 amended 2026-11-15 (MD-Q11, MD-Q12) — a
    misattribution red flag is checked once against the anchored position's own
    evidence when that evidence is in ANOTHER language than the claim.

    The flag says "backed ONLY by evidence of a different position". Lexically,
    that is decidable only when the claim could have matched its own position's
    evidence: an English bullet under a role whose vault sentence is German
    ("Facharbeiter in der Instandhaltung, später Vorarbeiter.") shares no word
    with it, so the one English unit of another role that shares "maintenance"
    became the claim's only evidence and the flag fired on a correctly placed
    bullet (delivery 1b runs 1 and 2, Cross CV, ``stop_and_fix``).

    The path is taken only on a per-pair language FACT (RULING Q5-3): the claim
    and at least one CONTENT unit the anchored role owns (an id fact; title,
    company, technologies and dates excluded) are each decided in a language by
    the per-item instrument, and the two differ. Only those other-language owned
    content units go to Seam A's equivalence judge; a vault-wide language share
    never opens it, and an undecided text never does.

    The loosening never turns the blocking verdict non-blocking without positive
    evidence (MD-Q11): a grant whose citation is a whole owned content unit or a
    whole sentence of one grounds the claim on it; EVERY other outcome — "no",
    "uncertain", no provider, an exception, a malformed or empty answer, a
    fragment or foreign citation — keeps the flag (``misattributed``).

    Residual, stated: a moved bullet whose TARGET role holds content in the other
    language reaches the judge, and then only the judge's "no" keeps the flag —
    the model's judgement, as on every equivalence seam (FMEA delta, WP-Q5).

    ``None`` (the caller keeps the flag) when there is no anchor, the caller opted
    out of cross-language checking (``document_language is None``), the claim's
    language is undecided, or the role owns no decided other-language content
    unit. Figures never come here: a digit is language-free, the per-figure flag
    stays deterministic."""
    if owner_id is None or document_language is None:
        return None
    claim_language = _decided_language(claim_text)
    if claim_language is None:
        return None
    owned = [
        u
        for u in idx.units
        if owner_id in u.owner_ids
        and _OWNER_CONTENT_PATH_RE.search(u.path)
        and _decided_language(u.text) not in (None, claim_language)
    ][:_OWNER_LANGUAGE_MAX_UNITS]
    if not owned:
        return None
    other_language = _decided_language(owned[0].text) or idx.dominant_language
    candidate = _SeamCandidate(
        seam="cross_language",
        claim_text=claim_text,
        units=owned,
        deny_verdict=flag,
        # MD-Q11 F2: no ``unverifiable`` exit — a judgement that does not land
        # leaves the deterministic flag exactly where it was.
        unavailable_verdict=flag,
        vault_language_label=_LANGUAGE_LABELS.get(other_language, other_language),
        owner_attribution=True,
    )
    logger.info(
        "ORACLE_ATTRIBUTION_OWNER_JUDGEMENT owner=%s units=%d claim_lang=%s flagged=%s",
        owner_id, len(owned), claim_language, flag.evidence[0].ref if flag.evidence else None,
    )
    if judgement_sink is None:
        logger.info("ORACLE_JUDGEMENT_UNAVAILABLE reason=no_sink seam=cross_language owner_attribution=1")
        return flag
    judgement_sink.append(candidate)
    return candidate


def _skill_equivalence_candidate(
    claim_text: str,
    skill_units: list[EvidenceUnit],
    deny_verdict: ClaimVerdict,
    judgement_sink: "list[_SeamCandidate] | None",
) -> "_SeamCandidate | None":
    """790:90 (WP-T build 7, ADR-068 amended): Seam A's equivalence judgement for a
    SAME-language literal skill miss, asked against the claimable vault units the
    deterministic skill matcher reads (skill units first).

    Seam A's trigger (:func:`_cross_language_trigger`) reads only the vault's
    dominant language, so a German CV whose skill list carries "Lieferkette" — the
    language pass's own translation of the German vault's loanword skill
    "Supply Chain" (grounded on a bullet) — was accused ("steht nirgends in
    Deinem Profil") and the card
    looped (ux-audit-3, Marcus). Grant-only, like Seam A: a "no"/"uncertain"/an
    unavailable judgement keeps exactly today's deterministic verdict (``deny``),
    so this seam can only ever remove an accusation, never add one. ``None`` when
    there is no skill unit or no batching sink (the caller keeps ``deny``)."""
    if not skill_units or judgement_sink is None:
        return None
    candidate = _SeamCandidate(
        seam="skill_equivalence",
        claim_text=claim_text,
        units=skill_units,
        deny_verdict=deny_verdict,
        unavailable_verdict=deny_verdict,
    )
    judgement_sink.append(candidate)
    return candidate


def _restatement_candidate(
    claim_text: str,
    units: list[EvidenceUnit],
    judgement_sink: "list[_SeamCandidate] | None",
) -> "ClaimVerdict | _SeamCandidate":
    """ADR-068 Seam B (the unanchored-figure escalation, formerly a
    deterministic ``unbacked``) — always a candidate once the below-floor
    branch is reached; unlike Seam A there is no "trigger" to fail open on,
    only whether a batching sink is available."""
    unavailable = ClaimVerdict(
        verdict="unverifiable",
        checker="restatement_judgement",
        evidence=_evidence_refs(units),
        detail=(
            "This claim's only vault evidence is owned by a position, but "
            "this claim names no employer and the letter's own context "
            "doesn't unambiguously point to that one position — an "
            "equivalence judgement could not confirm the claim restates that "
            "evidence, so attribution is left unverifiable rather than "
            "accused (ADR-068)."
        ),
        detail_key="attributionUnresolved",
    )
    candidate = _SeamCandidate(
        seam="restatement",
        claim_text=claim_text,
        units=units,
        deny_verdict=None,
        unavailable_verdict=unavailable,
    )
    if judgement_sink is None:
        logger.info(
            "ORACLE_JUDGEMENT_UNAVAILABLE reason=no_sink seam=restatement"
        )
        return unavailable
    judgement_sink.append(candidate)
    return candidate


#: ADR-100 M-3 — evidence lines one ``backing`` item may carry: the named rows'
#: backing units first, then deterministic context. Keeps the item inside the
#: per-item token share of the batch (ADR-068 cl. 6, SF-ORACLE.8).
_BACKING_MAX_UNITS = 6


def _position_labels(profile: Any) -> dict[str, str]:
    """experience id -> "Role, Company" from the profile (the vault index keeps
    owner ids, not names). Never raises."""
    raw = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
    out: dict[str, str] = {}
    if not isinstance(raw, dict):
        return out
    for section in ("work_experience", "volunteer_activities"):
        for e in raw.get(section) or []:
            if not isinstance(e, dict) or not isinstance(e.get("id"), str):
                continue
            role = e.get("role") or e.get("title") or ""
            org = e.get("company") or e.get("organization") or ""
            label = ", ".join(x for x in (str(role).strip(), str(org).strip()) if x)
            if label:
                out[e["id"]] = label
    return out


def _backing_facts_hold(claim: Claim, units: list[EvidenceUnit]) -> bool:
    """ADR-100 M-3 — the facts a judge must never be the only line on, checked
    deterministically against the units OFFERED (all owner-compatible): every
    number the claim states (spelled-out counts and year durations included —
    the figure extractor skips both, so the figure path never saw them), every
    credential it ascribes and every standard identifier it names. A miss means
    no candidate: the claim keeps its ``noCloseEvidence`` verdict."""
    pool = " \n ".join(u.text for u in units)
    if not _number_tokens(claim.text) <= _number_tokens(pool):
        return False
    kind = credential_kind_for_location(claim.location)
    if detect_credentials(claim.text, kind=kind) and unbacked_credentials(
        claim.text, kind=kind, vault_folded=credential_fold(pool)
    ):
        return False
    pool_ident = _norm_ident(pool)
    return all(_norm_ident(ident) in pool_ident for _span, ident in identifier_matches(claim.text))


def _backing_candidate(
    claim: Claim,
    profile: Any,
    idx: VaultIndex,
    *,
    source_id: str | None,
    letter_named_ids: frozenset[str] | None,
    top_units: list[EvidenceUnit],
    ledger_backings: "list[LedgerBacking] | None",
    fallback: ClaimVerdict,
    provider: Any,
    judgement_sink: "list[_SeamCandidate] | None",
) -> "_SeamCandidate | None":
    """ADR-100 M-3 (founder ruling R-4 = option B) — the fourth judgement seam.

    A figure-free claim the deterministic layer left at ``noCloseEvidence`` that
    NAMES a backed ledger row (a row form present as a whole token — a selection,
    never a verdict) is handed to the equivalence judge with the row's verified
    backing unit(s) FIRST, then the deterministic top units as context. The judge
    still decides whether THIS sentence is supported — activity, level, figures,
    employer; the quote fixes retrieval, not the judgement.

    ``None`` (the caller keeps ``fallback``) when there is no provider or no
    batching sink — a provider-less or bare ``verify_claim`` grades exactly as
    before and counts nothing as unavailable — or nothing to offer.

    **Employer, a fact (ids):** a unit owned by a position foreign to the claim's
    anchor is never offered, so it can never be cited. The anchor is the claim's
    own position (an inherited paragraph anchor included — the grounding paths
    read it too) plus its same-employer siblings; else the one employer the
    sentence names; else, in a letter, the employers the letter names; else (a
    CV summary, external text) any position. Role-agnostic units are always
    compatible."""
    if provider is None or judgement_sink is None or not ledger_backings:
        return None
    if _denial_covers(claim.text, idx):
        # A sentence touching a recorded denial is never offered — even when it
        # also names a backed row ("no Kubernetes, but API strategy …"). Literal
        # containment: blind to a denial recorded in another language (FMEA).
        return None
    named = backings_named_in(claim.text, ledger_backings)
    if not named:
        return None
    anchor: str | None = source_id
    named_here = claim.sentence_named_ids
    if anchor is None and not named_here:
        # A CV summary (or external text) carries no per-sentence names from the
        # extractor — ask the letter path's own loose matcher, so "… at Company B"
        # never takes Company A's quote.
        try:
            from applire.services.oracle.extract import (
                _employer_anchor_candidates,
                sentence_mentioned_ids,
            )

            named_here = sentence_mentioned_ids(claim.text, _employer_anchor_candidates(profile, loose=True))
        except Exception:  # pragma: no cover — defensive: no names, the letter/any rules apply
            named_here = frozenset()

    def _group(ids: frozenset[str]) -> frozenset[str]:
        return frozenset(i for n in ids for i in ({n} | set(idx.same_employer_ids.get(n, frozenset()))))

    if anchor is not None:
        allowed: frozenset[str] | None = _group(frozenset({anchor}))
    elif named_here:
        allowed = _group(frozenset(named_here))
    elif letter_named_ids:
        allowed = _group(frozenset(letter_named_ids))
    else:
        allowed = None

    def compatible(u: EvidenceUnit) -> bool:
        return allowed is None or not u.owner_ids or bool(u.owner_ids & allowed)

    units: list[EvidenceUnit] = []
    for b in named:
        if compatible(b.unit) and b.unit not in units:
            units.append(b.unit)
    if not units:
        return None
    for u in top_units:
        if len(units) >= _BACKING_MAX_UNITS:
            break
        if compatible(u) and u not in units:
            units.append(u)
    units = units[:_BACKING_MAX_UNITS]
    if not _backing_facts_hold(claim, units):
        logger.info("ORACLE_BACKING_FACTS_UNHELD location=%s", claim.location)
        return None
    labels_by_id = _position_labels(profile)
    labels = [
        "; ".join(sorted({labels_by_id[o] for o in u.owner_ids if o in labels_by_id})) or None
        for u in units
    ]
    candidate = _SeamCandidate(
        seam="backing",
        claim_text=claim.text,
        units=units,
        deny_verdict=fallback,
        unavailable_verdict=fallback,
        unit_labels=labels,
        anchor_ids=allowed,
    )
    logger.info("ORACLE_BACKING_CANDIDATE location=%s rows=%d units=%d",
        claim.location,
        len(named),
        len(units),
    )
    clog.debug(
        "ORACLE_BACKING_CANDIDATE location=%s rows=%s units=%d",
        claim.location,
        [b.concept for b in named],
        len(units),
    )
    judgement_sink.append(candidate)
    return candidate


#: ADR-068 cl. 2a text attachment (RULING T-5) — founder condition: switched on
#: only after the false-grant rate is measured on a larger set. Measured
#: 2026-11-28 (32 constructed upgrades, 4 personas, DE→EN and EN→DE, n = 3):
#: Luna 2/96, Sonnet 5.5 0/96. False turns the seam off; every audit then grades
#: exactly as before it.
CROSS_LANGUAGE_TEXT_SEAM_ON = True
#: The most units one cross-language line is offered (its own position's, or the
#: whole profile's for a CV summary / an unanchored letter sentence).
_CROSS_LANGUAGE_TEXT_MAX_UNITS = 10
#: A position's role, employer, dates and place, and a bare tool name, are labels,
#: not statements: never offered as the evidence a whole sentence may cite (the
#: position label line beside each unit carries role and employer as context).
_LABEL_UNIT_PATH = re.compile(r"\.(?:role|org|dates|location|title)$|\.technologies\[\d+\]$")


def _cross_language_text_candidate(
    claim: Claim,
    profile: Any,
    idx: VaultIndex,
    *,
    source_id: str | None,
    letter_named_ids: frozenset[str] | None,
    top_units: list[EvidenceUnit],
    document_language: str | None,
    fallback: ClaimVerdict,
    provider: Any,
    judgement_sink: "list[_SeamCandidate] | None",
) -> "_SeamCandidate | None":
    """ADR-068 cl. 2a, the text attachment (RULING T-5): a bullet, summary
    sentence or letter clause left at ``noCloseEvidence`` on a document written in
    another language than the vault's own goes to the ``backing`` judge with up to
    ten units of its OWN position — a CV bullet's rendered entry alone (FIG-3: no
    same-employer escape), a sentence's anchor and its same-employer siblings,
    else the one employer the sentence names, else the letter's named employers; a CV summary or an unanchored letter sentence is offered the whole
    claimable content (lexical top units first). Skills, languages, personal
    data and label units (role, employer, dates, place, a bare tool name) are
    never offered. The deterministic lines stay code (ADR-100 M-3): a
    sentence touching a recorded denial is not offered, and every number,
    ascribed credential and standard identifier must be in the offered units.
    Grant-only; a grant needs a quote of at least three words from a unit the
    anchor owns. ``None`` (the caller keeps ``fallback``) when the switch is off,
    the pair is same-language, no provider or sink is wired, or nothing is left
    to offer."""
    if not CROSS_LANGUAGE_TEXT_SEAM_ON or provider is None or judgement_sink is None:
        return None
    if not _cross_language_trigger(document_language, idx) or _denial_covers(claim.text, idx):
        return None
    named_here = claim.sentence_named_ids
    if source_id is None and not named_here:
        try:
            from applire.services.oracle.extract import (
                _employer_anchor_candidates,
                sentence_mentioned_ids,
            )

            named_here = sentence_mentioned_ids(claim.text, _employer_anchor_candidates(profile, loose=True))
        except Exception:  # pragma: no cover — defensive: no names, the letter/any rules apply
            named_here = frozenset()

    def _group(ids: "frozenset[str] | set[str]") -> frozenset[str]:
        return frozenset(i for n in ids for i in ({n} | set(idx.same_employer_ids.get(n, frozenset()))))

    if source_id is not None and claim.kind == "bullet":
        # FIG-3: a CV bullet's rendered entry is explicit — no same-employer escape.
        allowed: frozenset[str] | None = frozenset({source_id})
    elif source_id is not None:
        allowed = _group({source_id})
    elif named_here:
        allowed = _group(frozenset(named_here))
    elif letter_named_ids:
        allowed = _group(frozenset(letter_named_ids))
    else:
        allowed = None
    content = [
        u for u in idx.units
        if not u.path.startswith(("skills[", "personal_info", "languages["))
        and not _LABEL_UNIT_PATH.search(u.path)
    ]
    if allowed is not None:
        units = [u for u in content if u.owner_ids & allowed]
    else:
        units = [u for u in top_units if u in content] + [u for u in content if u not in top_units]
    units = units[:_CROSS_LANGUAGE_TEXT_MAX_UNITS]
    if not units or not _backing_facts_hold(claim, units):
        return None
    labels_by_id = _position_labels(profile)
    candidate = _SeamCandidate(
        seam="backing",
        claim_text=claim.text,
        units=units,
        deny_verdict=fallback,
        unavailable_verdict=fallback,
        unit_labels=[
            "; ".join(sorted({labels_by_id[o] for o in u.owner_ids if o in labels_by_id})) or None
            for u in units
        ],
        anchor_ids=allowed,
        cross_language_text=True,
    )
    logger.info("ORACLE_CROSS_LANGUAGE_TEXT_CANDIDATE location=%s units=%d", claim.location, len(units))
    judgement_sink.append(candidate)
    return candidate


# The judgement prompt renders each evidence span as "  [j] text"
# (prompts/oracle_judgement.build_judgement_user_prompt). A model that copies
# the line, index included, cites a real span in OUR format: 790:90's luna probe
# (2026-11-07) granted "Lieferkette" ↔ "Supply Chain" 3/3 and quoted "[12] Supply
# Chain" 2/3, which the citation check dropped. Strip only that leading index —
# the rest must still be verbatim in one unit.
_EVIDENCE_INDEX_PREFIX_RE = re.compile(r"^\s*\[\d+\]\s*")


#: The ``(position: …)`` context line the prompt renders below a unit (mode
#: ``backing``) is ours, never the unit's text: a quote that copies it, whole or
#: cut off, is cut back to the unit's own text (T-5 measurement, Luna 2026-11-28:
#: 3 of 14 documents left incomplete by quotes ending "…Workshops.\n      (pos").
_EVIDENCE_POSITION_LINE_RE = re.compile(r"\n\s*\(pos(?:ition:[^\n]*)?.*$", re.DOTALL)


def _strip_evidence_index(quote: object) -> object:
    if isinstance(quote, str):
        return _EVIDENCE_POSITION_LINE_RE.sub("", _EVIDENCE_INDEX_PREFIX_RE.sub("", quote, count=1))
    return quote


def _resolve_seam_candidate(
    candidate: _SeamCandidate, response_item: dict[str, Any] | None
) -> tuple[ClaimVerdict, bool, str | None]:
    """(verdict, unavailable, reason) for one resolved batch item.

    ``reason`` is ``None`` on a clean resolution (grant, deny, or the soft
    restatement verdict) and one of ``"malformed_item"``/``"citation_drop"``
    otherwise — the caller logs the distinct ``ORACLE_JUDGEMENT_UNAVAILABLE``/
    ``ORACLE_JUDGEMENT_CITATION_DROP`` lines from it.
    """
    if not isinstance(response_item, dict):
        return candidate.unavailable_verdict, True, "malformed_item"
    corresponds = response_item.get("corresponds")
    quote = _strip_evidence_index(response_item.get("vault_quote"))
    unit_texts = [u.text for u in candidate.units]
    citation_ok = citation_present(quote, unit_texts)

    if candidate.seam == "placement":
        return _resolve_placement(candidate, corresponds, quote)

    if candidate.seam == "skill_equivalence":
        # 790:90 — grant-only; a miss or an unusable answer keeps today's verdict
        # (``deny``) and is NOT counted as an unavailable judgement: nothing
        # degraded, the accusation simply stands as before.
        if corresponds is True and citation_ok:
            matched_unit = _find_citing_unit(quote, candidate.units)
            return ClaimVerdict(
                verdict="grounded",
                checker="cross_language_judgement",  # Seam A's judge (ADR-068 cl. 5 chip)
                evidence=_evidence_refs([matched_unit] if matched_unit else candidate.units),
                detail=f'Your profile names this skill as "{quote}".',
                detail_key="skillEquivalent",
                detail_params={"skill": candidate.claim_text, "quote": str(quote)},
            ), False, None
        assert candidate.deny_verdict is not None
        return candidate.deny_verdict, False, None

    if candidate.seam == "cross_language" and candidate.owner_attribution:
        assert candidate.deny_verdict is not None
        matched_unit = _whole_unit_or_sentence(quote, candidate.units) if corresponds is True else None
        if matched_unit is None:
            reason = "citation_drop" if corresponds is True else None
            return candidate.deny_verdict, False, reason
        return ClaimVerdict(
            verdict="grounded",
            checker="cross_language_judgement",
            evidence=_evidence_refs([matched_unit]),
            detail=(
                "Equivalent restatement across languages of this position's own "
                f'vault evidence ({candidate.vault_language_label}): "{quote}".'
            ),
            detail_key="crossLanguageEquivalent",
        ), False, None

    if candidate.seam == "cross_language":
        if corresponds is True:
            if not citation_ok:
                return candidate.unavailable_verdict, True, "citation_drop"
            matched_unit = _find_citing_unit(quote, candidate.units)
            verdict = ClaimVerdict(
                verdict="grounded",
                checker="cross_language_judgement",
                evidence=_evidence_refs([matched_unit] if matched_unit else candidate.units),
                detail=(
                    "Equivalent restatement across languages — vault evidence "
                    f'({candidate.vault_language_label}): "{quote}".'
                ),
                detail_key="crossLanguageEquivalent",
            )
            return verdict, False, None
        if corresponds is False or corresponds == "uncertain":
            assert candidate.deny_verdict is not None
            return candidate.deny_verdict, False, None
        return candidate.unavailable_verdict, True, "malformed_item"

    if candidate.seam == "backing":
        # ADR-100 M-3 (founder ruling R-4 = option B): grant-only, like seam A.
        # A "no"/"uncertain" keeps the pre-existing deterministic verdict
        # (always the honest ``unverifiable``/``noCloseEvidence`` — this seam is
        # opened only there), so the seam can never produce an accusation.
        if corresponds is True:
            # The citation is THE Fact a quote must pass to back a claim
            # (``quote_in_vault``: token-bounded, ≥ 3 words of a sentence unit) —
            # stricter than ``citation_present``, so "SQL" cannot grant a sentence.
            from applire.services.citation import quote_in_vault

            cited_path = quote_in_vault(quote, candidate.units)
            matched_unit = next((u for u in candidate.units if u.path == cited_path), None)
            if matched_unit is None:
                return candidate.unavailable_verdict, True, "citation_drop"
            if candidate.anchor_ids is not None and not (matched_unit.owner_ids & candidate.anchor_ids):
                # Employer, a fact (ids): the proof must belong to the claim's position.
                assert candidate.deny_verdict is not None
                return candidate.deny_verdict, False, None
            # A fact over the grant (US245, the grounded path's own rule): a claim
            # rendered as achieved whose cited unit is aspirational is not backed
            # by it, whatever the judge says.
            if (
                classify_stance(candidate.claim_text) == "achieved"
                and classify_stance(matched_unit.text) == "aspirational"
            ):
                assert candidate.deny_verdict is not None
                return candidate.deny_verdict, False, None
            if candidate.cross_language_text:
                return ClaimVerdict(
                    verdict="grounded",
                    checker="cross_language_judgement",
                    evidence=_evidence_refs([matched_unit]),
                    detail=f'Judged a faithful translation of your profile\'s statement: "{quote}".',
                    detail_key="crossLanguageEquivalent",
                ), False, None
            verdict = ClaimVerdict(
                verdict="grounded",
                checker="backing_judgement",
                evidence=_evidence_refs([matched_unit]),
                detail=(
                    "Judged a faithful restatement of the profile evidence the "
                    f'job analysis recorded for a requirement it names: "{quote}".'
                ),
                detail_key="backingEquivalent",
            )
            return verdict, False, None
        if corresponds is False or corresponds == "uncertain":
            assert candidate.deny_verdict is not None
            return candidate.deny_verdict, False, None
        return candidate.unavailable_verdict, True, "malformed_item"

    if candidate.seam == "letter_form":
        # B3-10 follow-up: the judge only ever GRANTS the neutral form mark; a
        # "no"/"uncertain" leaves the deterministic verdict (always the honest
        # ``unverifiable`` — this seam is never opened on a red, ADR-068 cl. 3).
        if corresponds is True:
            if not citation_ok:
                return candidate.unavailable_verdict, True, "citation_drop"
            assert candidate.grant_verdict is not None
            return candidate.grant_verdict, False, None
        if corresponds is False or corresponds == "uncertain":
            assert candidate.deny_verdict is not None
            return candidate.deny_verdict, False, None
        return candidate.unavailable_verdict, True, "malformed_item"

    # seam == "restatement" — both true/false/uncertain need a verified
    # citation (the model must always show which evidence it compared the
    # claim against, whichever way it answers).
    if not citation_ok:
        return candidate.unavailable_verdict, True, "citation_drop"
    if corresponds is False:
        verdict = ClaimVerdict(
            verdict="unbacked",
            checker="restatement_judgement",
            evidence=_evidence_refs(candidate.units),
            detail=(
                "The only vault evidence for this claim's figure belongs to "
                "a different position, and an equivalence judgement confirms "
                "this claim's own wording does not restate that evidence — "
                "the figure appears borrowed from an unrelated fact."
            ),
            # B3-10 bug-fix part (WP-FO): said in the UI language, not this English.
            detail_key="restatementBorrowed",
        )
        return verdict, False, None
    if corresponds is True or corresponds == "uncertain":
        verdict = ClaimVerdict(
            verdict="unverifiable",
            checker="restatement_judgement",
            evidence=_evidence_refs(candidate.units),
            detail=(
                "This claim's only vault evidence is owned by a position, but "
                "this claim names no employer and the letter's own context "
                "doesn't unambiguously point to that one position — "
                "attribution cannot be verified."
            ),
            detail_key="attributionUnresolved",
        )
        return verdict, False, None
    return candidate.unavailable_verdict, True, "malformed_item"


def _answers_by_own_index(raw_items: list) -> dict[int, Any]:
    """A judgement batch's answers, each by the ``index`` it carries. An item is
    answered only by an entry with its own index — never by position (an answer
    with a shifted or missing index would be applied to another claim). An
    identical repeat is one answer; two different answers under one index leave
    that item unanswered; an index no item has is ignored. Measured on 360
    captured real batches (1055 items): no answer lacked its index, one batch
    repeated an answer identically, one added an extra index — 0 items lost."""
    by_index: dict[int, Any] = {}
    conflicting: set[int] = set()
    for entry in raw_items:
        if not (isinstance(entry, dict) and isinstance(entry.get("index"), int)):
            continue
        i = entry["index"]
        if i in by_index and by_index[i] != entry:
            conflicting.add(i)
        by_index.setdefault(i, entry)
    for i in conflicting:
        by_index.pop(i, None)
    return by_index


async def _run_judgement_batches(
    candidates: list[_SeamCandidate], provider: Any
) -> list[tuple[ClaimVerdict, bool]]:
    """Resolve every candidate via batched ORACLE_JUDGEMENT calls (clause 6),
    ``ORACLE_JUDGEMENT_BATCH_SIZE`` items per call, ``ORACLE_MAX_JUDGEMENT_
    CALLS`` calls per document. Returns ``(verdict, unavailable)`` pairs in
    the SAME order as *candidates*.

    Fail-safe end-to-end (ADR-068): a batch's own exception, a malformed
    top-level response, or a missing provider degrades ONLY the candidates in
    that batch (or all of them, for a missing provider) to their own
    ``unavailable_verdict`` — this function never raises.
    """
    if not candidates:
        return []
    # 790:90: the skill-equivalence seam's fallback IS today's verdict — its
    # unavailability degrades nothing and is not counted.
    results: list[tuple[ClaimVerdict, bool]] = [
        (c.unavailable_verdict, c.seam != "skill_equivalence" and not c.owner_attribution)
        for c in candidates
    ]
    if provider is None:
        for c in candidates:
            logger.info(
                "ORACLE_JUDGEMENT_UNAVAILABLE reason=no_provider seam=%s", c.seam
            )
        return results

    calls_made = 0
    for start in range(0, len(candidates), ORACLE_JUDGEMENT_BATCH_SIZE):
        batch = candidates[start : start + ORACLE_JUDGEMENT_BATCH_SIZE]
        if calls_made >= ORACLE_MAX_JUDGEMENT_CALLS:
            for c in batch:
                logger.info(
                    "ORACLE_JUDGEMENT_UNAVAILABLE reason=budget_exhausted seam=%s",
                    c.seam,
                )
            continue
        calls_made += 1
        # The letter-form seam asks the restatement question of the form text
        # (the prompt's "restatement" mode, unchanged — ADR-068 cl. 6).
        items = [
            (
                c.claim_text,
                [u.text for u in c.units],
                # 790:90: the skill-equivalence seam asks Seam A's question.
                "restatement" if c.seam == "letter_form"
                else "cross_language" if c.seam == "skill_equivalence"
                else c.seam,
                list(c.unit_labels or []),
                c.context,
            )
            for c in batch
        ]
        prompt = build_judgement_user_prompt(items)
        try:
            response = await provider.aparse_json(
                prompt,
                system=ORACLE_JUDGEMENT_SYSTEM_PROMPT,
                temperature=0.0,
                max_tokens=judgement_call_max_tokens(len(batch)),
            )
        except Exception:
            logger.info(
                "ORACLE_JUDGEMENT_UNAVAILABLE reason=provider_error seam=batch "
                "size=%d",
                len(batch),
            )
            continue  # this sub-batch's placeholders (unavailable) stand

        raw_items = response.get("items") if isinstance(response, dict) else None
        if not isinstance(raw_items, list):
            logger.info(
                "ORACLE_JUDGEMENT_UNAVAILABLE reason=malformed_response seam=batch "
                "size=%d",
                len(batch),
            )
            continue

        by_index = _answers_by_own_index(raw_items)

        for j, c in enumerate(batch):
            entry = by_index.get(j)  # None → unanswered (``malformed_item``)
            verdict, unavailable, reason = _resolve_seam_candidate(c, entry)
            results[start + j] = (verdict, unavailable)
            if reason == "citation_drop":
                logger.info("ORACLE_JUDGEMENT_CITATION_DROP seam=%s",
                    c.seam,
                )
                clog.debug(
                    "ORACLE_JUDGEMENT_CITATION_DROP seam=%s span=%r",
                    c.seam,
                    (entry or {}).get("vault_quote") if isinstance(entry, dict) else None,
                )
            elif reason == "malformed_item":
                logger.info(
                    "ORACLE_JUDGEMENT_UNAVAILABLE reason=malformed_item seam=%s",
                    c.seam,
                )
    return results


# ── ADR-068 (amended 2026-08-08) — the sentence-triage seam (#309 + #373) ───
#
# The third judgement seam, and the first shaped as a GATE: seams A/B above
# escalate on residual deterministic misses, triage classifies EVERY letter
# claim before any grading happens. Only ``candidate-claim`` proceeds to
# vault grading; ``employer-fact``, ``epistolary-form`` and (ADR-068 amended
# 2026-09-18, #697 lines 15 + 20) ``candidate-limit`` emit a visible, quoted
# ``not_applicable`` verdict and leave the ``unverifiable_dominated``
# denominator (``schemas/oracle.py``'s ``from_results`` already excludes
# ``not_applicable``).
#
# ``candidate-limit`` is the judgement twin of the #282 denial rail below: an
# honest stated limit has no positive claim to ground, and the deterministic
# marker list that decided it alone missed five phrasings across four
# delivery-tier runs. The rail keeps its job (a document audited with no
# provider still recognises what its markers know); the judgement answers the
# phrasing-independent question. Same verdict, same detail register, one
# visible finding either way.
#
# Polarity is PERMISSIVE — inverted against seams A/B. A mis-classification
# exempts a real claim from audit (a hole in the Oracle), never accuses, so
# every unavailability audits the sentence instead: no provider, provider
# error, budget exhaustion, malformed item, or a quote that does not verify
# all fail TO AUDIT. Fail-to-exempt was rejected — it would turn an outage
# into a silent audit hole.
#
# The deterministic three-signal employer-fact pre-filter
# (``extract.py``'s ``Claim.is_employer_fact``) is RETAINED and runs FIRST:
# claims it already decided (like ``is_denial`` claims) never enter the
# triage batch, which is what makes seam-down degrade to today's behaviour
# rather than worse.

_TRIAGE_EXEMPT_DETAIL = {
    "employer-fact": (
        "Statement about the hiring organisation or the advertised role, not "
        "about the candidate — outside the vault's scope (checked against the "
        "job description elsewhere, not here). Sentence triage class "
        'employer-fact: "{sentence}"'
    ),
    "epistolary-form": (
        "Letter form or courtesy — a salutation, statement of interest, "
        "motivation or availability — asserting nothing about the candidate's "
        'past that the vault could confirm. Sentence triage class '
        'epistolary-form: "{sentence}"'
    ),
    # ADR-068 amended 2026-09-18 (#697 lines 15 + 20) — the fourth class. The
    # wording deliberately matches the #282 denial rail's own detail line: the
    # user reads the same thing whether the deterministic marker list or the
    # judgement recognised the limit, because it IS the same finding.
    "candidate-limit": (
        "An honest limit the candidate states about their own experience — a "
        "negative statement with no positive claim to verify against the "
        "vault (there is no evidence of absence to trace to). Sentence "
        'triage class candidate-limit: "{sentence}"'
    ),
}


#: 790:67 (Hazelnut build 4) — the UI-language key of each triage class's detail.
_TRIAGE_EXEMPT_DETAIL_KEY = {
    "employer-fact": "triageEmployerFact",
    "epistolary-form": "triageLetterForm",
    "candidate-limit": "triageCandidateLimit",
}


async def _run_sentence_triage(
    claims: list[Claim], provider: Any
) -> tuple[dict[int, ClaimVerdict], int]:
    """Classify every letter claim before grading (ADR-068, 2026-08-08).

    Returns ``(exemptions, unavailable)`` — ``exemptions`` maps a claim's
    index in *claims* to the visible ``not_applicable`` verdict that replaces
    its grading, and ``unavailable`` counts the triage resolutions that never
    landed (each of which leaves its sentence to be audited normally).

    Never raises: every failure path degrades to auditing.
    """
    pending: list[tuple[int, Claim]] = [
        (i, c)
        for i, c in enumerate(claims)
        # The retained deterministic pre-filter (and the #282 denial rail)
        # already decided these — no judgement to make, no tokens to spend.
        if not c.is_employer_fact and not c.is_denial
    ]
    if not pending:
        return {}, 0
    if provider is None:
        logger.info(
            "ORACLE_JUDGEMENT_UNAVAILABLE reason=no_provider seam=sentence_triage "
            "sentences=%d",
            len(pending),
        )
        return {}, len(pending)

    exemptions: dict[int, ClaimVerdict] = {}
    unavailable = 0
    calls_made = 0
    for start in range(0, len(pending), ORACLE_TRIAGE_BATCH_SIZE):
        batch = pending[start : start + ORACLE_TRIAGE_BATCH_SIZE]
        if calls_made >= ORACLE_MAX_TRIAGE_CALLS:
            logger.info(
                "ORACLE_JUDGEMENT_UNAVAILABLE reason=budget_exhausted "
                "seam=sentence_triage sentences=%d",
                len(batch),
            )
            unavailable += len(batch)
            continue
        calls_made += 1
        prompt = build_triage_user_prompt([c.text for _, c in batch])
        try:
            response = await provider.aparse_json(
                prompt,
                system=ORACLE_TRIAGE_SYSTEM_PROMPT,
                temperature=0.0,
                max_tokens=triage_call_max_tokens(len(batch)),
            )
        except Exception:
            logger.info(
                "ORACLE_JUDGEMENT_UNAVAILABLE reason=provider_error "
                "seam=sentence_triage sentences=%d",
                len(batch),
            )
            unavailable += len(batch)
            continue

        raw_items = response.get("items") if isinstance(response, dict) else None
        if not isinstance(raw_items, list):
            logger.info(
                "ORACLE_JUDGEMENT_UNAVAILABLE reason=malformed_response "
                "seam=sentence_triage sentences=%d",
                len(batch),
            )
            unavailable += len(batch)
            continue

        by_index: dict[int, Any] = {}
        for entry in raw_items:
            if isinstance(entry, dict) and isinstance(entry.get("index"), int):
                by_index[entry["index"]] = entry

        for j, (claim_idx, claim) in enumerate(batch):
            entry = by_index.get(j)
            if entry is None and j < len(raw_items):
                entry = raw_items[j]  # positional fallback (bad/missing index)
            if not isinstance(entry, dict):
                logger.info(
                    "ORACLE_JUDGEMENT_UNAVAILABLE reason=malformed_item "
                    "seam=sentence_triage"
                )
                unavailable += 1
                continue
            classification = entry.get("classification")
            if classification not in TRIAGE_CLASSES:
                logger.info("ORACLE_JUDGEMENT_UNAVAILABLE reason=malformed_item "
                    "seam=sentence_triage"
                )
                clog.debug(
                    "ORACLE_JUDGEMENT_UNAVAILABLE reason=malformed_item "
                    "seam=sentence_triage class=%r",
                    classification,
                )
                unavailable += 1
                continue
            # Clause-4 amendment: the citation basis is the DOCUMENT sentence
            # itself, verified against THIS item's own sentence — which is
            # what makes it catch batch-index drift and non-verbatim echo.
            if not citation_present(entry.get("sentence_quote"), [claim.text]):
                logger.info("ORACLE_JUDGEMENT_CITATION_DROP seam=sentence_triage")
                clog.debug(
                    "ORACLE_JUDGEMENT_CITATION_DROP seam=sentence_triage span=%r",
                    entry.get("sentence_quote"),
                )
                unavailable += 1
                continue
            if classification == "candidate-claim":
                continue  # graded exactly as before — the gate opens
            exemptions[claim_idx] = ClaimVerdict(
                verdict="not_applicable",
                checker="sentence_triage",
                detail=_TRIAGE_EXEMPT_DETAIL[classification].format(
                    sentence=claim.text
                ),
                detail_key=_TRIAGE_EXEMPT_DETAIL_KEY.get(classification),
            )
    return exemptions, unavailable


# ── #469 — the tenure ceiling ────────────────────────────────────────────────
#
# The rounding slack a stated duration is allowed above the derived span.
# Two sources, both real and both one-sided toward NOT accusing:
#
#   1. Idiomatic rounding. Someone at 13.6 years who writes "14 Jahre" is
#      speaking normally, not inflating. #469 names this case explicitly.
#   2. Date granularity. Vault dates are routinely year-only ("2011") or
#      month-only ("2011-08"); ``_coerce_partial_date`` expands both to the
#      FIRST of the period, so a span's true END can sit up to twelve months
#      later than the stored value — the derived ceiling is systematically
#      too LOW by up to a year, and a tolerance below 1.0 would turn that
#      storage artefact into an accusation.
#
# One year is therefore the smallest value that covers (2); (1) fits inside
# it. Larger would start excusing real inflation: the class this check exists
# for ("25 Jahre" on a 11-year career) clears any plausible tolerance by a
# wide margin, so nothing is bought by widening further.
_TENURE_TOLERANCE_YEARS = 1.0


def _tenure_ceiling_flag(text: str, index: VaultIndex) -> ClaimVerdict | None:
    """A stated tenure above the vault's derivable span (#469, #403).

    The predicate: **claimed years ≤ derivable years + tolerance**, where
    "derivable" is the envelope of the vault's own dated spans
    (:func:`matchers.vault.derive_tenure_ceiling_years`). ``None`` when the
    claim states no duration, when the vault has no dated span at all, or
    when the claim sits at or below the ceiling.

    **Direction.** Only the OVERCLAIM direction is decidable. A duration
    BELOW the derivable span is not a false statement about the span, and a
    rule that fired on it would be inventing a limit on the candidate — the
    ADR-061 clause-5 error in its deflation direction. Understatements and
    document-vs-document mismatches ("14 Jahren" in the CV, "11-jährige" in
    the letter — charter run 17) are a CROSS-DOCUMENT INCONSISTENCY, not a
    vault contradiction, and belong to the critic's ``numeric_inconsistency``
    advisory (#403/#417). This function is deliberately silent on them.

    **Scope boundary.** A scope claim ("X Jahre Erfahrung in <domain>")
    bounds the domain as well as the total, but *which roles count toward
    domain X* is a JUDGEMENT under ADR-062 clause 1 — it cannot be settled
    without reading prose for meaning. The ceiling therefore uses the TOTAL
    derivable span, which is a valid upper bound for every domain subset: a
    domain claim ABOVE the total career length is decidably false, while
    domain-scoped inflation BELOW it is not deterministically decidable and
    is left to the critic and the other judgement seams. Widening this to
    per-domain spans would require exactly the semantic matching ADR-062
    clause 3 says to delete rather than tune.

    **Why this is not the #214 mechanism returning.** #214 was right: a
    duration is derived from date spans, never stored as a literal, so
    matching it against vault FIGURES attributed "14 Jahren Expertise" to a
    shift headcount that happened to share the digits. Durations stay out of
    ``extract_figures``/``figure_map``. This compares a duration against the
    only corpus that can actually contain one — the vault's dates.

    ADR-062 classification: **FACT** on both sides — a closed number-word
    table plus the unit token on the claim side (``extract_tenure_claims``),
    date arithmetic on the vault side. ADR-061 clause 5 (as amended
    2026-08-02): the derived ceiling is a classification input; it names
    itself in the Oracle's own audit note, which is report/UI-facing only,
    and is never handed to a writer or reviewer as the candidate's claim.
    """
    ceiling = index.derivable_tenure_years
    if ceiling is None:
        return None
    allowed = ceiling + _TENURE_TOLERANCE_YEARS
    for tenure in extract_tenure_claims(text, include_since=True):
        if tenure.since_year is not None:
            # #790 line L15: "seit 2004" states a START. Read it as the latest
            # start the year allows (December) and flag only when it still lies
            # more than the tolerance before every dated start in the vault.
            earliest = index.earliest_dated_start
            if earliest is None:
                continue
            claimed = tenure.since_year + 11 / 12
            recorded = earliest.year + (earliest.month - 1) / 12
            if recorded - claimed <= _TENURE_TOLERANCE_YEARS:
                continue
            return ClaimVerdict(
                verdict="unbacked",
                checker="numbers",
                figures=[tenure.raw.strip()],
                detail=(
                    f'Claimed start "{tenure.raw.strip()}" lies before the earliest '
                    f"dated span in the vault ({earliest:%m/%Y})."
                ),
                detail_key="tenureStartBeforeVault",
                detail_params={"claimed": tenure.raw.strip(), "earliest": f"{earliest:%m/%Y}"},
            )
        # #790 line L15: the lowest duration the claim commits to (a range's
        # lower bound) — never a false accusation.
        if tenure.floor <= allowed:
            continue
        return ClaimVerdict(
            verdict="unbacked",
            checker="numbers",
            figures=[tenure.raw.strip()],
            detail=(
                f'Claimed duration "{tenure.raw.strip()}" exceeds the '
                f"{ceiling:.1f} years derivable from the vault's own dated "
                "spans (earliest recorded start to the latest end; an "
                "open-ended span counts to today)."
            ),
            detail_key="tenureExceedsVault",
            detail_params={"claimed": tenure.raw.strip(), "years": f"{ceiling:.1f}", "whole": str(int(ceiling))},
        )
    return None


# ── #747 — a stated duration vs the dated roles that name its subject ─────────
# ADR-052 amended 2026-10-07 (founder ruling T-1): a derived duration may be
# stated only hedged and rounded down — "über sieben Jahre" / "knapp acht
# Jahre" for 7.6 years, never "seit acht Jahren". The hedge word immediately
# before the number sets how much span the claim needs (closed DE/EN table —
# FACT, two adjacent tokens). The over-direction only, like #469.
_HEDGE_AT_LEAST = ("mehr als", "more than", "über", "ueber", "over")
# Downward hedges: the claim says LESS than N. Adversarial finding 2
# (2026-10-07) added "nicht ganz", "annähernd", "just under", "close to",
# "a little under", "knapp unter" — each says less than N and was read as a
# flat N. Longest forms first so "knapp unter" is not cut to "unter".
_HEDGE_ALMOST = (
    "knapp unter", "nicht ganz", "a little under", "just under", "close to",
    "knapp", "fast", "beinahe", "nahezu", "annähernd", "annaehernd",
    "almost", "nearly",
)
_HEDGE_ABOUT = (
    "rund", "etwa", "ca.", "ca", "circa", "zirka", "ungefähr", "ungefaehr",
    "about", "around", "roughly", "approximately", "approx.", "approx",
)
# One month: a single rounding slack on top of the UPPER span reading (end
# months/years inclusive since adversarial finding 3).
_SUBJECT_TENURE_TOLERANCE_YEARS = 1 / 12
# Punctuation that may sit between a hedge and its number: "SAP CO (knapp
# acht Jahre)" — the CV skills-line shape (adversarial finding 1) — or
# "SAP CO: knapp acht Jahre", "SAP CO – knapp acht Jahre". Stripped from the
# text BEFORE the number, never from the hedge itself.
_HEDGE_TRAILING_PUNCT = "([{„“\"'‚‘–—-:,"


def _required_span(text: str, raw: str, years: float) -> float:
    """Span (years) a stated duration needs, read off its hedge word.

    The hedge must END the text before the number, as a whole word
    ("(knapp", ": knapp" and "knapp" all count; "Knappschaft" does not).
    """
    lower = text.lower()
    pos = lower.find(raw.lower())
    before = lower[:pos].rstrip() if pos >= 0 else ""
    for hedges, need in (
        (_HEDGE_ALMOST, years - 0.5),
        (_HEDGE_ABOUT, years - 0.5),
        (_HEDGE_AT_LEAST, years),
    ):
        for h in hedges:
            if re.search(r"(?:^|[^\wäöüß])" + re.escape(h) + r"$", before):
                return need
    # A hedge separated from the number by punctuation only — "(knapp acht"
    # has none, but "knapp: acht" / "knapp – acht" would.
    stripped = before.rstrip(_HEDGE_TRAILING_PUNCT + " ")
    if stripped != before:
        for hedges, need in (
            (_HEDGE_ALMOST, years - 0.5),
            (_HEDGE_ABOUT, years - 0.5),
            (_HEDGE_AT_LEAST, years),
        ):
            for h in hedges:
                if re.search(r"(?:^|[^\wäöüß])" + re.escape(h) + r"$", stripped):
                    return need
    return years


_COORD_WINDOW = 300  # chars either side of the duration
_COORD_MAX_CANDIDATES = 200
_COORD_MAX_MENTIONS = 100
_COORD_MAX_GAP = 12
_COORD_JOINT = re.compile(r"\s*(?:,|/|&|\+|und|and|sowie|or|oder)\s*", re.IGNORECASE)


def _coordinated_subjects(text: str, raw: str, tied: list[str], candidates: list[str]) -> list[str]:
    """Adversarial L4 (MD-Q3): the subjects of a duration are the nearest skill(s)
    plus every skill (``candidates``) joined to one of them by a coordination
    ("LucaNet und Power BI: über sieben Jahre", "SAP CO, FI und Excel") — a list
    states the duration of each member. A FACT (ADR-062 cl. 1): whole-token skill
    mentions whose gap is ONLY ``,`` / ``und`` / ``and`` / ``sowie`` / ``&`` / ``/``
    / ``+`` / ``or`` / ``oder``.

    Linear by construction (security review, ReDoS): one alternation pass finds the
    mentions in a bounded window around the duration, and each gap between two
    consecutive mentions (at most ``_COORD_MAX_GAP`` chars) is checked with one
    ``fullmatch`` that has no nested quantifier. Candidates and mentions are capped."""
    out = list(dict.fromkeys(tied))
    names = [n for n in dict.fromkeys(candidates) if n][:_COORD_MAX_CANDIDATES]
    if not text or len(names) < 2:
        return out
    at = text.find(raw) if raw else -1
    if at < 0:
        at = 0
    lo = max(0, at - _COORD_WINDOW)
    window = text[lo:at + len(raw) + _COORD_WINDOW]
    by_fold = {n.casefold(): n for n in names}
    alternation = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    mention_re = re.compile(rf"(?<!\w)(?:{alternation})(?!\w)", re.IGNORECASE)
    mentions: list[tuple[int, int, str]] = []
    for m in mention_re.finditer(window):
        name = by_fold.get(m.group(0).casefold())
        if name is not None:
            mentions.append((m.start(), m.end(), name))
        if len(mentions) >= _COORD_MAX_MENTIONS:
            break
    # Union consecutive mentions joined only by a coordination.
    parent = {n: n for _s, _e, n in mentions}

    def find(n: str) -> str:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for (_s1, e1, n1), (s2, _e2, n2) in zip(mentions, mentions[1:]):
        gap = window[e1:s2]
        if len(gap) <= _COORD_MAX_GAP and _COORD_JOINT.fullmatch(gap):
            parent[find(n1)] = find(n2)
    roots = {find(n) for n in out if n in parent}
    for _s, _e, n in mentions:
        if n not in out and find(n) in roots:
            out.append(n)
    return out


def _subject_tenure_flag(text: str, index: VaultIndex) -> ClaimVerdict | None:
    """A stated duration above the dated span of the skill it is about (#747).

    The blind Kaile probe's delivered letter said "Seit acht Jahren arbeite ich
    mit SAP CO/FI"; the only role naming SAP starts 02/2019 (7.6 years). The
    #469 ceiling (whole-career envelope, 12.7 years) could not see it, and the
    role-union grounded the sentence.

    **Predicate.** For every duration the claim states (#469's
    ``extract_tenure_claims``): the subjects are the vault skills the claim
    names as whole tokens; their evidenced span is the de-overlapped union of
    the dated experiences whose own text names them
    (``VaultIndex.skill_spans`` ← ``skill_enrichment.evidenced_span_years``,
    the fact a ``computed`` duration is rounded from). Flag when the LARGEST
    such span is below what the claim's hedge requires (none/"seit"/"über" →
    N; "knapp"/"fast" and "rund"/"etwa" → N − 0.5), less a one-month
    tolerance.

    **Escapes — the candidate's own words win.** The same duration stated in
    any vault evidence unit ("Controllerin mit 9 Jahren Erfahrung"), or a
    subject skill whose ``transcribed`` duration is ≥ N; and no subject skill
    with a dated span at all (the #469 envelope still applies).

    **Judgement not attempted (ADR-062 clause 1):** which roles "count" toward
    a skill is never inferred — only roles whose own text names it, the same
    rule the stored ``computed`` duration already uses. A candidate whose
    earlier role used the skill without its text naming it is told the vault
    does not show it — the SF-ORACLE.1 cost of this rule, measured on the
    harvested corpus before it shipped (WP-T report).
    """
    claims = extract_tenure_claims(text)
    if not claims or not index.skill_spans:
        return None
    for tenure in claims:
        raw = tenure.raw.strip()
        # Subject = the vault skill named NEAREST the duration within ~8 words
        # (never anywhere in the sentence: "meets the requested three years of
        # ICU experience, while I also bring … shift coordination" is not a
        # claim of three years of shift coordination). Nearest, not "any" —
        # adversarial finding 4b: "neun Jahre … SAP CO und Excel" is about SAP
        # CO, and Excel's own span or stated years must not vouch for it.
        near = skills_near_duration(text, raw, list(index.skill_spans))
        if not near:
            continue
        closest = min(d for _, d in near)
        tied = _coordinated_subjects(
            text, raw, [n for n, d in near if d == closest], list(index.skill_spans)
        )
        # Adversarial L4 (MD-Q3): "LucaNet und Power BI: über sieben Jahre" names
        # BOTH subjects at the same distance — each must carry the duration. The
        # largest tied span (Power BI's) used to vouch for LucaNet's.
        for best in sorted(tied, key=lambda n: index.skill_spans[n][0]):
            # Escapes — the candidate's own words win, for THIS subject only
            # (adversarial finding 4a: a career total stated anywhere in the
            # vault is not a statement about SAP CO).
            if index.stated_skill_tenures.get(best, -1.0) >= tenure.floor:
                continue
            if index.transcribed_skill_years.get(best, -1) >= tenure.floor:
                continue
            # …or the claim RESTATES a sentence of the candidate's own that states
            # the same duration (same N, ≥ RESTATEMENT_MIN_SHARED content words in
            # common around it). Not subject-scoped by skill name: "Controllerin
            # mit 9 Jahren Erfahrung im industriellen Mittelstand" is the
            # candidate's statement behind "neun Jahre Controlling-Erfahrung im
            # industriellen Mittelstand", although "Controllerin" is not the
            # token "Controlling". A bare number elsewhere never qualifies (4a).
            claim_words = duration_window_tokens(text, raw)
            if any(
                years == tenure.years and len(claim_words & words) >= RESTATEMENT_MIN_SHARED
                for years, words in index.stated_tenure_windows
            ):
                continue
            required = _required_span(text, raw, tenure.floor)
            span, orgs = index.skill_spans[best]
            # Sorbet Q1 (e), ADR-052 amended 2026-11-14 (#839:85): the person's own
            # start for this subject. A tight one has already clipped ``span``; one
            # that only shares a sentence with the subject is the person's word too,
            # but whose start it is cannot be told — a duration longer than the time
            # since it is left open (unverifiable), never grounded by the role span.
            start = index.skill_starts.get(best)
            if (
                start is not None and start.usable and not start.tight
                and span + _SUBJECT_TENURE_TOLERANCE_YEARS >= required
            ):
                from datetime import date

                from applire.services.skill_enrichment import since_date

                since = since_date(start)
                since_years = (date.today() - since).days / 365.25
                if since_years + _SUBJECT_TENURE_TOLERANCE_YEARS < required:
                    return ClaimVerdict(
                        verdict="unverifiable",
                        checker="numbers",
                        figures=[raw],
                        detail=(
                            f'Claimed duration "{raw}" is longer than the time since '
                            f'"{start.raw}", which the candidate states in the same '
                            f'sentence as "{best}"; whether that start is the one for '
                            f'"{best}" cannot be told, so the duration is left open.'
                        ),
                        detail_key="subjectTenureStartUnclear",
                        detail_params={"claimed": raw, "start": start.label, "skill": best},
                    )
            if span + _SUBJECT_TENURE_TOLERANCE_YEARS >= required:
                continue
            if start is not None and start.tight and start.usable:
                return ClaimVerdict(
                    verdict="unbacked",
                    checker="numbers",
                    figures=[raw],
                    detail=(
                        f'Claimed duration "{raw}" exceeds the {span:.1f} years since the '
                        f'candidate\'s own start for "{best}" ("{start.raw}"). State the '
                        f'start as they did ("seit {start.label}").'
                    ),
                    detail_key="subjectTenureExceedsStart",
                    detail_params={
                        "claimed": raw, "years": f"{span:.1f}", "start": start.label, "skill": best,
                    },
                )
            where = ", ".join(orgs) if orgs else "its dated roles"
            return ClaimVerdict(
                verdict="unbacked",
                checker="numbers",
                figures=[raw],
                detail=(
                    f'Claimed duration "{raw}" exceeds the '
                    f"{span:.1f} years of the dated roles whose own text names "
                    f'"{best}" ({where}). A span derived from dates may be stated '
                    f'only hedged and rounded down (e.g. "über {int(span)} Jahre").'
                ),
                detail_key="subjectTenureExceeds",
                detail_params={
                    "claimed": raw, "years": f"{span:.1f}", "whole": str(int(span)), "skill": best,
                    "where": ", ".join(orgs) if orgs else "",
                },
            )
    return None


def _foreign_role_union_flag(
    text: str, idx: VaultIndex, source_id: str
) -> ClaimVerdict | None:
    """``misattributed`` when ANOTHER employer's role union grounds ``text`` on
    units the rendered employer (or a same-employer sibling) does not own and no
    unit is role-agnostic (:func:`find_foreign_owner`'s rule). Ids are tried in
    sorted order, so the verdict is deterministic. Sorbet invite gate WP-L."""
    same = idx.same_employer_ids.get(source_id, frozenset())
    allowed = same | {source_id}
    others = sorted({o for u in idx.units for o in u.owner_ids} - allowed)
    for other in others:
        grounding = ground_via_role_union(
            text, idx, other, idx.same_employer_ids.get(other, frozenset())
        )
        if grounding is None:
            continue
        unit = find_foreign_owner(source_id, grounding.qualifying_units, same)
        if unit is None:
            continue
        return ClaimVerdict(
            verdict="misattributed",
            checker="attribution",
            evidence=_evidence_refs(grounding.qualifying_units),
            detail=(
                f"Backed only by the union of a different position's evidence ({unit.path}) — "
                "the claim is rendered under a role it does not belong to."
            ),
            detail_key="misattributed",
        )
    return None


def _attribution_red_flag(
    source_id: str | None,
    units: list[EvidenceUnit],
    index: VaultIndex | None = None,
) -> ClaimVerdict | None:
    """The shared misattribution red flag (#196, ADR-052 §6) — deterministic.

    Wraps :func:`find_foreign_owner` (the matcher holds the exclusively-foreign
    rule) into a verdict; ``None`` when attribution is fine. ``index`` (#237
    round-3) supplies ``same_employer_ids`` so a claim's SAME-COMPANY sibling
    roles are never treated as foreign — omit only when no index is
    available (fails open to the pre-round-3 behaviour, never over-flags).
    """
    same_employer_ids = (
        index.same_employer_ids.get(source_id, frozenset())
        if index is not None and source_id
        else frozenset()
    )
    unit = find_foreign_owner(source_id, units, same_employer_ids)
    if unit is None:
        return None
    return ClaimVerdict(
        verdict="misattributed",
        checker="attribution",
        evidence=_evidence_refs([unit]),
        detail=(
            f"Backed only by evidence from a different position ({unit.path}) — "
            "the claim is rendered under a role it does not belong to."
        ),
        detail_key="misattributed",
    )


# #237 (run-4 residual): the bar for "this claim is at least SOMEWHAT a
# genuine restatement of vault content" — deliberately well BELOW
# ``GROUNDED_MIN_COVERAGE`` (0.6, the bar for an independently grounded
# claim). This check only fires once every ownership escape has already
# failed, i.e. the claim could never verdict ``grounded`` here regardless;
# its sole job is discriminating "plausible restatement, ownership just
# unprovable" (stay unverifiable) from "a number wearing unrelated content"
# (escalate to unbacked) — see ``_unattributable_evidence_flag``.
_UNATTRIBUTABLE_CONTENT_FLOOR = 0.35


def _owner_scoped_coverage(
    claim_text: str, index: VaultIndex, owners: set[str]
) -> float:
    """Best single-unit coverage of ``claim_text`` against evidence OWNED BY
    ``owners`` only (#237 run-4 residual).

    Deliberately excludes role-agnostic evidence (professional summary,
    skills) — that prose is broad and generic BY DESIGN (it describes the
    whole career), so it coincidentally overlaps almost any leadership-
    flavoured sentence at 30-50% coverage regardless of whether the claim is
    genuine, which would make the vault-wide check too permissive to
    discriminate a fabrication here. Scoping to the SAME position(s) whose
    evidence the claim's figure/content actually matched keeps the question
    honest: "does this claim's content, not just its number, belong to the
    position that number came from?"
    """
    tokens = skill_tokens(claim_text)
    if not tokens:
        return 0.0
    owned_units = [u for u in index.units if u.owner_ids & owners]
    best = 0
    for u in owned_units:
        hits = sum(1 for t in tokens if surface_present(t, u.text_norm))
        best = max(best, hits)
    return best / len(tokens)


def _all_same_employer(ids: frozenset[str], index: VaultIndex) -> bool:
    """True when every id in ``ids`` is a same-employer sibling of every
    other (#237 round-3, ``VaultIndex.same_employer_ids``) — the
    letter-wide escape's generalization from "names exactly one experience
    id" to "names roles at exactly one COMPANY". A single-id set is
    trivially true (the pre-round-3 behaviour, unchanged); an id the vault
    has no company grouping for (e.g. a project) falls back to its own
    singleton group, so an actually-mixed set still correctly fails.
    """
    if not ids:
        return False
    first = next(iter(ids))
    group = index.same_employer_ids.get(first, frozenset({first}))
    return all(i in group for i in ids)


def _unattributable_evidence_flag(
    claim_text: str,
    index: VaultIndex,
    source_id: str | None,
    letter_named_ids: frozenset[str] | None,
    sentence_named_ids: frozenset[str],
    units: list[EvidenceUnit],
    judgement_sink: "list[_SeamCandidate] | None" = None,
    *,
    judge_units: list[EvidenceUnit] | None = None,
) -> "ClaimVerdict | _SeamCandidate | None":
    """#243-adjacent / #248 — the letter ownership check (module docstring).

    Generalized (#248) from figure-only evidence to ANY evidence-unit list —
    both the per-figure loop (§2c) and the figure-free grounding path (§3) of
    :func:`verify_claim` call this with their own qualifying units.

    Complements :func:`_attribution_red_flag`, which only fires when a claim
    IS anchored to a rendered position (``source_id`` set) and can therefore
    be provably wrong. An UNANCHORED letter claim (no employer named, or two)
    whose ENTIRE vault backing is owned — by construction, every ``units``
    entry has non-empty ``owner_ids`` — and none of those owners are named
    ANYWHERE else in the letter either, is genuinely unattributable: neither
    "this employer" nor "not this employer" is decidable, so it must not
    verdict ``grounded`` (that would silently launder a blend exactly like
    #237/F14, just without the anchor to catch it). Downgrades to
    ``unverifiable`` with an honest note instead of fabricating a
    misattribution verdict the claim's own text never claims.

    Fails open (returns ``None``, no flag) whenever:
      * the claim IS anchored (``source_id`` is not ``None`` — the existing
        attribution check already covers that case), or
      * ``letter_named_ids`` is ``None`` (a CV claim, or any caller that
        didn't opt in — the CV path never needs this: bullets always carry
        their real rendered-position id directly, no anchoring ambiguity), or
      * any backing unit is role-agnostic (``not u.owner_ids``) — role-
        agnostic evidence (summary, skills, stories with no experience_refs)
        clears any position, anchored or not, or
      * ``sentence_named_ids`` (#248) — every employer/project LOOSELY named
        anywhere in THIS CLAIM'S OWN enclosing sentence, legal-form-suffix
        and same-company-duplicate-id ambiguity tolerated (unlike the strict
        anchor) — intersects the backing owners. This is the narrower,
        claim-local escape: a sentence naming its own true owner (just not
        crisply enough for the strict anchor, e.g. the vault's legal entity
        name vs. the letter's shortened mention) is NOT the genuinely
        unattributable case, even when the letter overall names several
        employers. Checked BEFORE the letter-wide escape below because it is
        strictly more precise (ground truth: an honest "In my recent role at
        NordPharm..." sentence must clear here even in a letter that also
        names Applire elsewhere — the letter-wide escape alone would wrongly
        flag it once NordPharm is correctly counted as "named elsewhere",
        #248), or
      * the letter names roles at EXACTLY ONE EMPLOYER overall (#237
        round-3: same-company siblings count as the same employer here too,
        via ``VaultIndex.same_employer_ids`` — a tenure held across several
        internal roles at ONE company, all loosely matched by the
        whole-letter scan, is still an unambiguous single-employer letter)
        and one of those ids is AMONG the backing units' owners — just not
        repeated in THIS clause (legitimate unanchored summary-style
        sentence). Membership, not subset: a project unit's ``owner_ids``
        also carries the project's OWN id alongside its resolved parent
        work id (US187 nesting, vault.py), but a project name is a
        candidate anchor mapped straight to that PARENT id
        (``_employer_anchor_candidates``) — the bare project id can never
        itself appear in ``letter_named_ids``, so requiring the full owner
        set to be named would never clear a project-owned claim at all.

    A letter naming TWO OR MORE employers/projects anywhere, with NEITHER
    escape clearing it — this is the live #243-adjacent / #248 shape
    (NordPharm named in one sentence, Applire in the next, then a bare
    unanchored continuation naming neither) where a human reader would infer
    the WRONG employer from local context even though the right one is
    technically "named somewhere" in the document. Mirrors
    :func:`_find_employer_anchor`'s own fail-open-on-ambiguity rule — two or
    more candidates is never enough to clear an unanchored claim, only
    exactly one is (or the claim's own sentence naming the true owner
    directly).

    #237 (run-4 residual): a report dominated by soft ``unverifiable``
    verdicts camouflages a real fabrication as checker conservatism ("no
    sufficiently close evidence" reads the same whether the vault is silent
    OR was silently mismatched). Once every escape above has failed to
    clear the claim, :func:`_owner_scoped_coverage` — the claim's best
    coverage against ONLY the evidence owned by the position(s) that back
    it, role-agnostic prose excluded — decides how to proceed: coverage AT
    OR ABOVE ``_UNATTRIBUTABLE_CONTENT_FLOOR`` (a plausible restatement whose
    ownership just can't be pinned down in the letter's prose) stays
    ``unverifiable`` directly — a cheap, deterministic short-circuit, no
    model call, honest uncertainty rather than an accusation.

    BELOW the floor (ADR-068 clause 4/Seam B, amended 2026-08-01 — this
    branch previously escalated straight to ``unbacked`` on the coverage
    number alone): the claim becomes a RESTATEMENT-JUDGEMENT CANDIDATE
    (:func:`_restatement_candidate`) instead. A bounded equivalence
    judgement, not a bare token-overlap number, decides whether the claim's
    own wording genuinely restates the owning position's evidence
    (``corresponds=false``, citation-verified -> ``unbacked``,
    checker ``restatement_judgement``) or not (``true``/``uncertain``, or the
    judgement is unavailable -> the same soft ``unverifiable`` this function
    already returns for the at-or-above-floor case). The coverage floor may
    only ever soften toward ``unverifiable`` on its own now — it can no
    longer, by itself, accuse.
    """
    if source_id is not None or letter_named_ids is None or not units:
        return None
    if any(not u.owner_ids for u in units):
        return None
    owners = {oid for u in units for oid in u.owner_ids}
    if sentence_named_ids and sentence_named_ids & owners:
        return None
    if _all_same_employer(letter_named_ids, index) and letter_named_ids & owners:
        return None
    if _owner_scoped_coverage(claim_text, index, owners) < _UNATTRIBUTABLE_CONTENT_FLOOR:
        return _restatement_candidate(claim_text, judge_units or units, judgement_sink)
    return ClaimVerdict(
        verdict="unverifiable",
        checker="attribution",
        evidence=_evidence_refs(units),
        detail=(
            "This claim's only vault evidence is owned by a position, but "
            "this claim names no employer and the letter's own context "
            "doesn't unambiguously point to that one position — attribution "
            "cannot be verified."
        ),
        detail_key="attributionUnresolved",
    )


# #404 retrofit (2026-08-01): this call had NO ``system=`` argument at all —
# the entire prompt, including its own opening identity line, went through
# as the user prompt. That is invisible to ``MockLLMProvider.aparse_json``'s
# fingerprint strategy (it inspects ``system``, never ``prompt`` — see
# ``providers/llm/mock.py``'s own module docstring), so under the mock
# provider this call ALWAYS fell to the generic ``{"mock": ...}`` fallback,
# which fails ``_VALID_ENTAILMENT_VERDICTS`` and degrades to ``fallback`` —
# safe, but silently means the mock stack has never once exercised a real
# entailment verdict. Split into a system identity line (fingerprinted by
# ``test_mock_reviewer_chain_recognition.py``) + a user prompt carrying the
# actual comparison. M5.7.1: the two prompt constants themselves now live in
# ``applire.prompts.oracle_audit`` (``ENTAILMENT_SYSTEM_PROMPT`` /
# ``build_entailment_prompt``, imported above as ``_ENTAILMENT_SYSTEM_PROMPT``
# to keep this module's own name — and existing external references to it —
# unchanged); this module keeps only the call site and the verdict contract.

_VALID_ENTAILMENT_VERDICTS = {"grounded", "inflated", "unbacked", "unverifiable"}


async def _entailment(
    claim_text: str,
    evidence_units: list[EvidenceUnit],
    provider: Any,
    budget: _EntailmentBudget,
    fallback: ClaimVerdict,
    source_id: str | None = None,
    index: VaultIndex | None = None,
) -> ClaimVerdict:
    """Narrow, bounded entailment call — used ONLY on deterministically
    undecided claims (never after a red flag; see module docstring)."""
    if provider is None or not budget.take():
        return fallback
    evidence = "\n".join(f"- {u.text}" for u in evidence_units) or "- (no close evidence)"
    try:
        result = await provider.aparse_json(
            build_entailment_prompt(evidence, claim_text),
            system=_ENTAILMENT_SYSTEM_PROMPT,
            temperature=0.0,
            max_tokens=ORACLE_ENTAILMENT_MAX_TOKENS,
        )
    except Exception:
        return fallback
    verdict = result.get("verdict") if isinstance(result, dict) else None
    if verdict not in _VALID_ENTAILMENT_VERDICTS:
        return fallback
    if verdict == "grounded":
        # #196 adversarial review: "grounded" on exclusively-foreign evidence
        # is still misattribution — the paraphrase evasion (light rewording
        # drops coverage below the deterministic floor, entailment then
        # endorses the wrong position's evidence). Determinism outranks the
        # LLM here exactly as it does for red flags.
        flag = _attribution_red_flag(source_id, evidence_units, index)
        if flag is not None:
            return flag
    return ClaimVerdict(
        verdict=verdict,  # type: ignore[arg-type]
        checker="entailment",
        evidence=_evidence_refs(evidence_units),
        detail="Narrow entailment verdict (deterministic checks could not decide).",
        detail_key="entailmentNarrow",
    )


# ── #422 — guarded figure absorption from the denial rail ────────────────────
# The claim must substantially RESTATE the specific denial statement it
# borrows a figure from. Content tokens only (digits + tokens of ≥ 4 chars
# over the shared ``_norm`` form): German function words inflate raw overlap
# in both directions. Threshold validated against the run-14/15 ground truth:
# the two real honest restatements score 0.78–0.87, while a fabricated
# achieved claim reusing the denied figure ("Ich führe derzeit 120
# Mitarbeitende in drei Schichten") scores 0.5 against the very statement
# that denies it.
#
# Overlap ALONE is not sufficient, and the adversarial refutation pass
# (2026-08-02) proved it: word reuse cannot see DIRECTION, so a claim that
# inverts the denial's own framing scores HIGHEST of all. "Die dauerhafte
# Spanne von 120 habe ich bei Weberit geführt" — the exact negation of the
# statement it borrows from — scored 0.83 and absorbed. Three vectors
# confirmed (plain number, percent range via #412, and a mixed true-win +
# laundered-scope sentence). Hence the stance-consistency rule below.
#
# It is deliberately NOT ``stance.classify_stance``: that classifier is
# negation-blind (a statement containing "das habe ich so nie erreicht"
# classifies as "achieved"), so routing this through it would have closed
# one vector and left the other open. This is a local, literal
# hedge/negation test over the SUB-CLAUSE that actually carries the figure —
# a fact-level check in ADR-062's sense, never a judgement about meaning.
_DENIAL_OVERLAP_THRESHOLD = 0.6
_DENIAL_MIN_CONTENT_TOKENS = 3

# Sub-clause boundaries: sentence enders, plus the separators a German
# denial statement actually uses to attach its hedge ("…, jeweils 2 bis 4
# Wochen am Stück. Ehrlich gesagt: die dauerhafte Spanne von 120 wäre …").
# The dash alternatives require surrounding whitespace so a compound noun
# ("Hygiene- und Dokumentationsdisziplin", "ISO-9001-Audit-Praxis") is never
# split — the figure would lose the very context this check reads.
#
# The two sides split DIFFERENTLY, and deliberately so — the asymmetry is
# the control (SF-ORACLE.1's anchors: false accusation S=2, false assurance
# S=3, so every uncertain case must resolve toward refusing absorption):
#
#   statement side — the WIDER window (no comma). A narrower one could carve
#       a hedged statement into a factual-LOOKING fragment ("Die Spanne von
#       120, die wäre neu für mich") and grant blanket absorption.
#   claim side — the NARROWER window (comma included). Without it, an
#       assertion buys absorption by appending an unrelated hedged tail
#       ("…habe ich geführt, mehr wäre der nächste Schritt" — found by
#       probing the first hardening, 2026-08-02). The cost is a resumptive
#       honest phrasing ("Eine Spanne von 120, das wäre der nächste
#       Schritt") staying accused: the cheaper error, by the anchors above.
_DENIAL_CLAUSE_SPLIT_RE = re.compile(r"[.!?;:]|\s[-‒–—―−]\s")
_DENIAL_CLAIM_SPLIT_RE = re.compile(r"[.!?;:,]|\s[-‒–—―−]\s")

# Literal hedge/negation markers (DE + EN). Matched as whole tokens over the
# shared ``_norm`` form, so "kein" never fires inside "keineswegs"-style
# neighbours and "no" never fires inside a word.
_DENIAL_HEDGE_TOKENS = frozenset({
    "wäre", "wären", "würde", "würden", "hätte", "hätten", "sollte",
    "nicht", "nie", "niemals", "kein", "keine", "keinen", "keinem",
    "keiner", "keines", "nein", "ziel", "künftig", "zukünftig",
    "would", "could", "not", "never", "no", "aspire", "goal", "future",
})
# Multi-word hedges checked as substrings of the normalized sub-clause.
_DENIAL_HEDGE_PHRASES = (
    "nächste schritt", "nächster schritt", "nächsten schritt",
    "noch nicht", "bisher nicht", "next step", "have not", "has not",
    "not yet",
)


def _denial_content_tokens(text: str) -> set[str]:
    return {t for t in _norm(text).split() if len(t) >= 4 or t.isdigit()}


def _denial_sub_clauses(text: str, *, claim_side: bool = False) -> list[str]:
    pattern = _DENIAL_CLAIM_SPLIT_RE if claim_side else _DENIAL_CLAUSE_SPLIT_RE
    return [part for part in pattern.split(text) if part.strip()]


def _denial_is_hedged(text: str) -> bool:
    normalized = _norm(text)
    if any(phrase in normalized for phrase in _DENIAL_HEDGE_PHRASES):
        return True
    return bool(set(normalized.split()) & _DENIAL_HEDGE_TOKENS)


def _denial_carrying_clauses(
    text: str, fig: Any, *, claim_side: bool = False
) -> list[str]:
    """Sub-clauses of ``text`` that actually state ``fig``.

    Uses the SAME extractor as everything else, so #412's percent-range
    distribution composes here instead of being re-derived.
    """
    return [
        clause
        for clause in _denial_sub_clauses(text, claim_side=claim_side)
        if any(
            f.kind == fig.kind and f.value == fig.value
            for f in extract_figures(clause)
        )
    ]


def _denial_stance_consistent(claim_text: str, statement: str, fig: Any) -> bool:
    """False when the claim ASSERTS a figure its statement only hedges.

    If every sub-clause of the statement that carries the figure is hedged or
    negated, the figure is stated as a limit — and only a claim that carries
    a hedge in its OWN figure-bearing sub-clause may restate it. A figure
    also stated factually somewhere in the statement (e.g. "seit 2021" inside
    a transfer clause) is ordinary testimony and needs no hedge at all.

    The claim side is checked per sub-clause, not whole-claim: otherwise an
    achieved overclaim could buy absorption by appending an unrelated "…das
    wäre der nächste Schritt" tail.
    """
    statement_clauses = _denial_carrying_clauses(statement, fig)
    if not statement_clauses:
        return False  # fail-safe: cannot locate the figure's own context
    if not all(_denial_is_hedged(c) for c in statement_clauses):
        return True  # stated factually at least once — genuine testimony
    claim_clauses = _denial_carrying_clauses(claim_text, fig, claim_side=True)
    if not claim_clauses:
        return False  # fail-safe: cannot locate the claim's own context
    return all(_denial_is_hedged(c) for c in claim_clauses)


def _denial_statement_backing(
    claim_text: str,
    unmatched: list[Any],
    idx: VaultIndex,
) -> list[EvidenceUnit] | None:
    """Denial-statement units absorbing EVERY unmatched figure, else None.

    Each unmatched figure must appear (same kind, same canonical value) in a
    denial statement the claim substantially restates AND restates with a
    consistent stance; one unresolved figure means no absorption at all and
    the caller's accusation stands unchanged. Fail-safe by construction — a
    miss keeps today's verdict (a false ACCUSATION at worst), never creates
    a false pass.
    """
    if not idx.denial_units:
        return None
    claim_tokens = _denial_content_tokens(claim_text)
    if len(claim_tokens) < _DENIAL_MIN_CONTENT_TOKENS:
        return None
    backing: list[EvidenceUnit] = []
    for fig in unmatched:
        found: EvidenceUnit | None = None
        for unit in idx.denial_units:
            if not any(
                f.kind == fig.kind and f.value == fig.value for f in unit.figures
            ):
                continue
            statement_tokens = _denial_content_tokens(unit.text)
            overlap = len(claim_tokens & statement_tokens) / len(claim_tokens)
            if overlap < _DENIAL_OVERLAP_THRESHOLD:
                continue
            if not _denial_stance_consistent(claim_text, unit.text, fig):
                logger.info("oracle #422: denial absorption REFUSED for a figure — "
                    "the statement hedges it, the claim asserts it (%r)",
                    unit.path,
                )
                clog.debug(
                    "oracle #422: denial absorption REFUSED for figure %r — "
                    "the statement hedges it, the claim asserts it (%r)",
                    fig.raw, unit.path,
                )
                continue
            found = unit
            break
        if found is None:
            return None
        if found not in backing:
            backing.append(found)
    return backing


# ── Scope step (MD-Q3 / adversarial H2, ADR-075 amended 2026-11-14) ─────────
# The letter's G-1 ladder names a SCOPE step: the candidate's real figures, then
# the posting's scale "as the step ahead", framed by the person's own recorded
# limit that the gap analysis bound to that scope requirement
# (``bar.recorded_limit``). The posting's figure is no vault fact, so before this
# rail the sentence was ``unbacked/figuresNoEvidence`` unless (a) the #422 rail
# above happened to absorb it — only when the person's statement itself named the
# figure AND the letter clause restated >= 60 % of its words — or (b) the
# model's sentence triage happened to class it employer-fact / candidate-limit.
# The 2026-11-14 Luna after-runs passed by (a) twice and (b) twice; the
# adversarial probe's paraphrase met neither and went red.
#
# The rule (a Fact, ADR-062 cl. 1; MD-Q5 (2) made it structural): a letter
# figure equal to a scope bar's own figure is accepted when, and only when,
#   (1) that bar carries a bound recorded limit (bound structurally at analysis
#       time: recorded on that bar's scope-question turn, or naming its figure
#       with a unit) that is still a LIVE denial statement of this vault;
#   (2) the clause carrying the figure RESTATES that limit: the share of its
#       content words (``_denial_content_tokens``) found in the limit's id +
#       statement is >= ``_DENIAL_OVERLAP_THRESHOLD`` (0.6) — the #422 rail's own
#       measure and threshold. Why 0.6: clauses in the person's wording measured
#       0.78–0.88 (captured letters + replays, figure included), the adversarial
#       assertions 0.00–0.33; one rule for "the letter restates the person's
#       recorded words" across both rails. The id is the limit's own recorded name
#       (the ladder line shows it to the writer), so it counts as their words; and
#   (3) the clause is framed as a step not yet taken: a subjunctive
#       ("wäre/würde/would") or "nächste(r) Schritt / noch|bisher nicht|kein /
#       next step / not yet". Bare "nie", "never", "Ziel", "goal" are no frame
#       (re-check N4: "Ich führte 120 Mitarbeitende und hatte nie Probleme").
# (2) is what defeats a frame word in a different subject ("Ohne mich wäre das
# Team mit 120 Mitarbeitenden nicht erfolgreich gewesen": overlap 0.22). The
# letter writer is told to keep the step in the person's own wording (G-1 rule,
# ruling Q2-2 = C), which is what (2) reads.


@dataclass(frozen=True)
class ScopeStep:
    """One scope bar with a bound recorded limit: its figures + the limit text."""

    figures: frozenset[str]
    statement: str
    limit_id: str = ""
    kind: str = ""
    #: WP-Q6 (b) (ADR-075 amended 2026-11-15, COORD MD-Q10): ``"scope_answer"``
    #: when the bound limit is the person's stored answer to the bar's scope
    #: question (no recorded denial behind it); ``""`` for a recorded denial.
    source: str = ""
    #: MD-Q14: the bar's own stored label — the scope requirement's concept name
    #: and the unit the ledger holds at its figure ("Führungsspanne ~120 MA",
    #: "Mitarbeitende"). It names WHAT the step refers to; see
    #: :func:`_step_label_words` for what of it a step clause may use.
    label: str = ""

    @property
    def persons_text(self) -> str:
        """The words a restating clause is measured against: the denial's id +
        statement; a stored answer's statement ONLY (its id is the posting's bar
        concept, never the person's words)."""
        if self.source == SCOPE_ANSWER_STEP_SOURCE:
            return self.statement
        return f"{self.limit_id} {self.statement}"


#: ``bar.recorded_limit["source"]`` of a limit bound to a stored scope answer
#: (``scope_question.SCOPE_ANSWER_SOURCE``; a literal here keeps the Oracle free
#: of an interview import).
SCOPE_ANSWER_STEP_SOURCE = "scope_answer"


_SCOPE_STEP_TOKENS = frozenset({"wäre", "wären", "würde", "würden", "would"})
_SCOPE_STEP_PHRASES = (
    "nächste schritt", "nächster schritt", "nächsten schritt", "noch nicht",
    "bisher nicht", "noch kein", "bisher kein", "next step", "not yet",
    "have not yet", "has not yet",
)


def _scope_step_framed(clause: str) -> bool:
    normalized = _norm(clause)
    if any(phrase in normalized for phrase in _SCOPE_STEP_PHRASES):
        return True
    return bool(set(normalized.split()) & _SCOPE_STEP_TOKENS)


#: MD-Q6 R2 — words a restating clause may carry only when the person's own
#: statement carries them: a negation ("nicht der nächste Schritt"), a
#: counterfactual past ("wäre … gewesen") or an attainment ("schon", "erreicht").
#: The frame phrases "noch/bisher nicht|kein…" and "not yet" are removed first.
_STEP_ADDED_MARKERS = frozenset({
    "nicht", "kein", "keine", "keinen", "keiner", "keinem", "keines", "nie", "niemals",
    "not", "no", "never", "gewesen", "had", "been", "schon", "bereits", "already",
    "erreicht", "reached", "achieved", "innehatte", "held",
})
_STEP_FRAME_NEGATION_RE = re.compile(r"\b(?:noch|bisher)\s+(?:nicht|kein\w*)\b|\bnot\s+yet\b")
#: A clause of the sentence that does not restate the limit may make claims of
#: its own (the audit checks those as usual) but none ABOUT the step: no pronoun
#: pointing back at it, and — after a comma — no relative clause hanging off it.
_STEP_BACKREF_TOKENS = frozenset({
    "sie", "ihn", "es", "diese", "dieses", "diesen", "dieser", "dies",
    "it", "them", "this", "which",
})
_STEP_RELATIVE_STARTS = frozenset({
    "die", "den", "das", "der", "dem", "welche", "welchen", "welches", "welcher",
    "which", "that", "who", "wobei", "womit",
})
_STEP_CLAUSE_SPLIT_RE = re.compile(r"([.!?;:,]|\s[-‒–—―−]\s)")


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _figure_in_persons_phrase(claim_text: str, fig: Any, persons_text: str) -> bool:
    """True when the figure, with the word before it and the word after it, occurs
    verbatim in the person's recorded limit (id + statement): the letter writes
    the figure in the person's OWN phrase ("Spanne von 120 wäre"), so whatever
    unit — or none — follows it is theirs. "von 120 Kunden" against "von 120
    Mitarbeitenden" is not their phrase. A structural fact, no judgement."""
    figure = _words(str(getattr(fig, "raw", "") or ""))
    if not figure:
        return False
    claim, persons = _words(claim_text), _words(persons_text)
    n = len(figure)
    for i in range(len(claim) - n + 1):
        if claim[i:i + n] != figure:
            continue
        window = claim[max(0, i - 1):i + n + 1]
        if len(window) < n + 1:
            continue
        for j in range(len(persons) - len(window) + 1):
            if persons[j:j + len(window)] == window:
                return True
    return False


def _step_sentence_clauses(text: str) -> list[tuple[str, str]]:
    """(separator before it, clause) for every non-empty clause of the claim."""
    out: list[tuple[str, str]] = []
    before = ""
    for part in _STEP_CLAUSE_SPLIT_RE.split(text):
        if _STEP_CLAUSE_SPLIT_RE.fullmatch(part or ""):
            before = part.strip()
            continue
        if part and part.strip():
            out.append((before, part.strip()))
    return out


def _scope_step_sentence_ok(
    claim_text: str, limit_words: set[str], limit_plain: set[str],
    *, persons: str | None = None, kind: str = "",
) -> bool:
    """MD-Q6 R2: the WHOLE sentence, not only the figure's clause. A clause that
    restates the limit adds no negation/past/attainment of its own; every other
    clause points nothing back at the step.

    MD-Q13 N1: for a step bound to the person's stored answer (``persons``), a
    clause made only of that answer's own words (:func:`_step_words_are_persons`)
    is theirs, whatever it starts with — "…, which is exactly why this role
    appeals to me" is the person's sentence (delivery-2a, English answer)."""
    for sep, clause in _step_sentence_clauses(claim_text):
        if _restates(clause, limit_words) and _scope_step_framed(clause):
            added = set(_words(_STEP_FRAME_NEGATION_RE.sub(" ", clause.casefold()))) - limit_plain
            if added & _STEP_ADDED_MARKERS:
                return False
            continue
        if persons is not None and _step_words_are_persons(clause, persons, kind):
            continue
        words = _words(clause)
        if set(words) & _STEP_BACKREF_TOKENS:
            return False
        if sep == "," and words and words[0] in _STEP_RELATIVE_STARTS:
            return False
    return True


def _scope_step_rest(claim_text: str, scope_steps: list[ScopeStep] | None) -> str:
    """The clauses of a scope-step sentence that restate no bound limit — judged
    as a claim of their own (wave 1b); ``""`` when every clause is the person's
    own recorded wording (the step, or "gerade deshalb reizt mich die Stelle"
    from the same statement)."""
    limits = [_denial_content_tokens(s.persons_text) for s in scope_steps or ()]
    rest = [
        clause for _, clause in _step_sentence_clauses(claim_text)
        if not any(_restates(clause, w) for w in limits)
    ]
    return "; ".join(rest)


# MD-Q13 N1 (re-check at c2d4427f): for a step bound to the person's stored
# ANSWER the 0.6 overlap of (2) and the frame words of (3) were lexical — "120
# Mitarbeitende zu führen wäre für mich nichts Neues." grounded "… wäre für mich
# der nächste Schritt.", "… wäre kein Problem" grounded "… wäre ein Problem".
# Ruling Q2-2 ("own recorded words") applied strictly: EVERY content word of the
# step clause is a word of the person's bound sentence (function words,
# inflection and word order may differ; the figure may be completed by its unit,
# "120" → "120 Mitarbeitenden"), and every negation of that sentence is kept.
# The frame check (3) stays as a second condition. A recorded DENIAL is the
# person's "not yet" by construction and keeps the overlap measure.
_STEP_FUNCTION_WORDS = frozenset({
    # DE articles, pronouns, prepositions, conjunctions, auxiliaries, particles
    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer",
    "eines", "ich", "mich", "mir", "mein", "meine", "meinen", "meinem", "meiner",
    "meines", "wir", "uns", "unser", "unsere", "sie", "es", "er", "ihr", "ihre", "dies",
    "diese", "dieser", "dieses", "diesen", "diesem", "von", "vom", "zu", "zum", "zur",
    "mit", "für", "bei", "beim", "auf", "an", "am", "in", "im", "aus", "nach", "über",
    "um", "als", "wie", "und", "oder", "aber", "sowie", "dass", "da", "so", "auch",
    "wäre", "wären", "würde", "würden", "ist", "sind", "war", "waren", "sein", "habe",
    "hat", "hatte", "hätte", "werde", "wird", "werden", "kann", "könnte",
    # EN
    "the", "a", "an", "i", "me", "my", "mine", "we", "us", "our", "it", "its", "this",
    "that", "these", "those", "of", "to", "for", "with", "at", "on", "in", "by", "from",
    "as", "and", "or", "but", "so", "also", "would", "will", "be", "is", "are", "was",
    "were", "been", "have", "has", "had", "could", "can",
})
_STEP_NEGATION_RE = re.compile(r"^(?:nicht|nichts|kein\w*|nie|niemals|not|no|never|none|nothing)$")
_STEP_SUFFIXES = ("innen", "enden", "ende", "ern", "en", "em", "er", "es", "e", "n", "s")
_STEP_MAGNITUDE_WORDS = frozenset({
    "mio", "millionen", "million", "millions", "mrd", "milliarden", "tsd", "tausend",
    "thousand", "k", "m", "eur", "euro", "chf", "franken", "usd", "dollar", "gbp", "pfund",
})


def _step_stem(word: str) -> str:
    """A crude inflection fold, applied to both sides alike: "Mitarbeitenden" ~
    "Mitarbeitende", "nächsten" ~ "nächste", "geführt" ~ "führen". It never
    joins a compound to its head ("Führungsspanne" stays apart from "Spanne")."""
    w = word.casefold()
    if w.startswith("ge") and len(w) > 6:  # participle: "geführt" ~ "führen"
        w = w[2:]
    for suf in _STEP_SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[: -len(suf)]
            break
    if w.endswith("t") and len(w) > 4:
        w = w[:-1]
    return w


def _step_negations(words: list[str]) -> set[str]:
    return {"kein" if w.startswith("kein") else w for w in words if _STEP_NEGATION_RE.match(w)}


#: MD-Q14: words a bar's label may carry that would make a CLAIM about the person
#: rather than name the requirement ("Erfolgreich verantwortete Führungsspanne",
#: "proven leadership"). A label word on this list never counts as the label's —
#: the step clause may then use it only where the person's own sentence has it.
#: Closed list; a miss fails toward accepting a posting word, so it is kept wide.
_STEP_LABEL_CLAIM_RE = re.compile(
    r"^(?:erfolgreich\w*|nachgewiesen\w*|langjährig\w*|mehrjährig\w*|umfangreich\w*|"
    r"fundiert\w*|ausgewiesen\w*|bewährt\w*|verantwort\w*|geführt\w*|geleitet\w*|"
    r"geleistet\w*|erreicht\w*|bereits|schon|bisher|erfahren\w*|sicher\w*|stark\w*|"
    r"successful\w*|proven|demonstrated|extensive|experienced|seasoned|track|record|"
    r"led|managed|owned|responsible|responsibility|already|achieved|reached|held|strong)$"
)


def _bar_unit_at_figure(bar: dict[str, Any]) -> str:
    """The unit word the bar's own quote writes right after its figure
    ("ca. 120 Mitarbeitende" → "Mitarbeitende"), or ``""``."""
    quote = str(bar.get("quote") or "")
    value = bar.get("value")
    if not quote or not isinstance(value, (int, float)):
        return ""
    figure = str(int(value)) if float(value).is_integer() else str(value)
    m = re.search(r"(?<![\d.,])" + re.escape(figure) + r"(?![\d])\s*([^\W\d_]+)", quote)
    word = m.group(1) if m else ""
    kind = bar.get("kind")
    if kind == "team_size" and word and _people_unit(word):
        return word
    if kind == "budget" and word.casefold() in _STEP_MAGNITUDE_WORDS:
        return word
    return ""


def _step_label_words(label: str) -> set[str]:
    """MD-Q14: the stems of the bar label's naming words — its content words,
    never a figure, a grammar word or a claim word (``_STEP_LABEL_CLAIM_RE``)."""
    return {
        _step_stem(w)
        for w in _words(label)
        if not w.isdigit() and w not in _STEP_FUNCTION_WORDS and not _STEP_LABEL_CLAIM_RE.match(w)
    }


def _step_words_are_persons(clause: str, persons: str, kind: str, label: str = "") -> bool:
    """MD-Q13 N1: every content word of ``clause`` is one of the person's own
    (inflection aside), the figure's unit excepted, and no negation of the
    person's sentence is dropped. Frame negations ("noch/bisher nicht",
    "not yet") are the step frame itself and are read by (3), not here.

    MD-Q14: OR a naming word of the bar's own stored ``label`` (the scope
    requirement's concept name and unit) — "Führungsspanne von 120
    Mitarbeitenden" names WHAT the step refers to and claims nothing about the
    person. Nothing else of the posting counts."""
    person_words = _words(_STEP_FRAME_NEGATION_RE.sub(" ", persons.casefold()))
    person_stems = {_step_stem(w) for w in person_words} | _step_label_words(label)
    words = _words(_STEP_FRAME_NEGATION_RE.sub(" ", clause.casefold()))
    for i, w in enumerate(words):
        if w in _STEP_FUNCTION_WORDS or _STEP_NEGATION_RE.match(w):
            continue
        prev = words[i - 1] if i else ""
        if prev.isdigit() and (
            (kind == "team_size" and _people_unit(w)) or (kind == "budget" and w in _STEP_MAGNITUDE_WORDS)
        ):
            continue  # the figure completed by its unit: "120" → "120 Mitarbeitenden"
        if kind == "budget" and w in _STEP_MAGNITUDE_WORDS and prev in _STEP_MAGNITUDE_WORDS:
            continue  # "5 Mio. Euro"
        if w not in person_words and _step_stem(w) not in person_stems:
            return False
    return _step_negations(person_words) <= _step_negations(words)


def _people_unit(word: str) -> bool:
    from applire.services.scope_requirements import _PEOPLE_AFTER_RE

    return bool(_PEOPLE_AFTER_RE.match(word))


def _restates(clause: str, limit_words: set[str]) -> bool:
    """(2): the clause's content words are mostly the bound limit's own words."""
    tokens = _denial_content_tokens(clause)
    return bool(tokens) and len(tokens & limit_words) / len(tokens) >= _DENIAL_OVERLAP_THRESHOLD


def scope_steps_from_ledger(
    keyword_ledger: list[dict[str, Any]] | None,
) -> list[ScopeStep]:
    """The ledger's scope rows (status partial/gap) carrying a bound recorded limit
    (the binding is the analysis-time structural check). Any weight: the ladder names only key-tier steps, but a
    bound limit backs the posting's figure wherever the letter states it."""
    if not keyword_ledger:
        return []
    from applire.services.keyword_ledger import is_scope_entry
    from applire.services.scope_requirements import _bar_figures

    steps: list[ScopeStep] = []
    for entry in keyword_ledger:
        if not isinstance(entry, dict) or not is_scope_entry(entry):
            continue
        if entry.get("status") not in ("partial", "gap"):
            continue
        bar = entry.get("bar") if isinstance(entry.get("bar"), dict) else {}
        limit = bar.get("recorded_limit")
        if not isinstance(limit, dict):
            continue
        lid, statement = limit.get("id"), limit.get("statement")
        if not (isinstance(lid, str) and isinstance(statement, str) and statement.strip()):
            continue
        figures = frozenset(_bar_figures(bar))
        if figures:
            source = SCOPE_ANSWER_STEP_SOURCE if limit.get("source") == SCOPE_ANSWER_STEP_SOURCE else ""
            label = " ".join(
                str(x) for x in (entry.get("concept"), _bar_unit_at_figure(bar)) if x
            )
            steps.append(ScopeStep(figures=figures, statement=statement.strip(),
                                   limit_id=lid.strip(), kind=str(bar.get("kind") or ""),
                                   source=source, label=label))
    return steps


def _cross_language_step_candidate(
    claim_text: str,
    fig_match: Any,
    idx: VaultIndex,
    scope_steps: list[ScopeStep] | None,
    document_language: str | None,
    provider: Any,
    judgement_sink: "list[_SeamCandidate] | None",
    deny: ClaimVerdict,
) -> "_SeamCandidate | None":
    """Delivery run 3, finding 3 (ADR-068 cl. 2a on the scope-step rail): the
    person's recorded limit is in one language, the letter in the other. The rail
    reads the person's OWN words (MD-Q13 N1), so a translation never matches it
    and the posting's figure stood unbacked: "A permanent span of 120 would be the
    next step for me" against "… die dauerhafte Spanne von 120 wäre für mich der
    nächste Schritt …".

    The facts stay code: every unmatched figure is a bound step's figure (a live
    denial, or a stored scope answer that is itself step-framed), the statement
    is in the other language, every clause carrying the figure is step-framed,
    no other figure is claimed, the claim adds no negation, past or attainment
    and points nothing back at the step. Then the ``backing`` judge, offered the
    statement alone, decides whether the WHOLE claim restates it — grant-only:
    every other answer, and an unanswered item (MD-G13), keeps ``deny``."""
    if not CROSS_LANGUAGE_TEXT_SEAM_ON or provider is None or judgement_sink is None:
        return None
    if not scope_steps or fig_match.matched or document_language not in ("de", "en"):
        return None
    if set(_words(_STEP_FRAME_NEGATION_RE.sub(" ", claim_text.casefold()))) & _STEP_ADDED_MARKERS:
        return None
    if not _scope_step_sentence_ok(claim_text, set(), set()):
        return None
    from applire.utils.language_detection import detect_language

    live = {_norm(u.text): u for u in idx.denial_units}
    units: list[EvidenceUnit] = []
    for fig in fig_match.unmatched:
        if fig.kind not in ("number", "currency"):
            return None
        clauses = _denial_carrying_clauses(claim_text, fig, claim_side=True)
        if not clauses or not all(_scope_step_framed(c) for c in clauses):
            return None
        unit = None
        for step in scope_steps:
            from_answer = step.source == SCOPE_ANSWER_STEP_SOURCE
            if fig.value not in step.figures or detect_language(step.statement) == document_language:
                continue
            if from_answer and _scope_step_framed(step.statement):
                unit = EvidenceUnit(path=f"scope_answer:{step.kind or 'bar'}", text=step.statement,
                                    text_norm=_norm(step.statement))
            elif not from_answer and _norm(step.statement) in live:
                unit = live[_norm(step.statement)]
            if unit is not None:
                break
        if unit is None:
            return None
        if unit not in units:
            units.append(unit)
    candidate = _SeamCandidate(
        seam="backing",
        claim_text=claim_text,
        units=units,
        deny_verdict=deny,
        unavailable_verdict=deny,
        unit_labels=[None] * len(units),
        anchor_ids=None,
        cross_language_text=True,
    )
    logger.info("ORACLE_CROSS_LANGUAGE_STEP_CANDIDATE units=%d", len(units))
    judgement_sink.append(candidate)
    return candidate


def _scope_step_backing(
    claim_text: str,
    unmatched: list[Any],
    idx: VaultIndex,
    scope_steps: list[ScopeStep] | None,
) -> list[EvidenceUnit] | None:
    """The live limit units backing EVERY unmatched figure as a scope step, else
    ``None`` (fail-safe exactly like :func:`_denial_statement_backing`).

    WP-Q6 (b) (COORD MD-Q10): a step bound to the person's stored scope ANSWER
    has no denial unit behind it; under the same rules it is backed by a unit
    built from that answer (path ``scope_answer:<kind>``). The unit exists only
    here — never in the vault index — so it backs nothing but this bar's figure
    in a step-framed restatement of the answer."""
    if not scope_steps:
        return None
    answer_steps = any(s.source == SCOPE_ANSWER_STEP_SOURCE for s in scope_steps)
    if not idx.denial_units and not answer_steps:
        return None
    from applire.services.scope_requirements import names_bar_figure_with_unit

    live = {_norm(u.text): u for u in idx.denial_units}
    backing: list[EvidenceUnit] = []
    for fig in unmatched:
        if fig.kind not in ("number", "currency"):
            return None
        clauses = _denial_carrying_clauses(claim_text, fig, claim_side=True)
        if not clauses:
            return None
        unit = None
        for step in scope_steps:
            from_answer = step.source == SCOPE_ANSWER_STEP_SOURCE
            if fig.value not in step.figures or (not from_answer and _norm(step.statement) not in live):
                continue
            if from_answer and not _scope_step_framed(step.statement):
                # MD-Q10 condition 1: a recorded denial IS the person's "not yet"; a
                # stored answer is not. The step frame the letter writes must be in
                # the person's own sentence (the same frame words the claim side is
                # held to) — "Dauerhaft verantwortet habe ich rund 120" never backs
                # "… zu verantworten wäre der nächste Schritt" nor "… noch nicht"
                # (Luna replay, met-bar arm: the classifier bound it 1/5). A
                # separate "no added negation" rule for answers was mutation-shown
                # redundant with this one and red on true sentences: removed.
                continue
            persons = step.persons_text
            words = _denial_content_tokens(persons)
            if not all(_scope_step_framed(c) and _restates(c, words) for c in clauses):
                continue
            if from_answer and not all(
                _step_words_are_persons(c, persons, step.kind, step.label) for c in clauses
            ):
                continue  # MD-Q13 N1: the step's words are the person's, never the writer's
            # MD-Q6 R2: the figure carries a unit of the bar's kind right at it
            # ("120 Kunden" is no span) — unless it is written exactly as the
            # person wrote it (wave 1b delivery: Stefan's own "Die dauerhafte
            # Spanne von 120 wäre für mich der nächste Schritt" has no people
            # word at 120 and was graded unbacked). The rest of the sentence agrees.
            bar = {"kind": step.kind, "value": float(fig.value)}
            if not (
                names_bar_figure_with_unit(claim_text, bar)
                or _figure_in_persons_phrase(claim_text, fig, persons)
            ):
                continue
            plain = set(_words(persons))
            if not _scope_step_sentence_ok(
                claim_text, words, plain,
                persons=persons if from_answer else None, kind=step.kind,
            ):
                continue
            unit = (
                EvidenceUnit(
                    path=f"scope_answer:{step.kind or 'bar'}",
                    text=step.statement,
                    text_norm=_norm(step.statement),
                )
                if from_answer
                else live[_norm(step.statement)]
            )
            break
        if unit is None:
            logger.info("oracle scope step: the posting's bar figure has no clause "
                "carrying it that restates a bound limit as a step not yet taken — "
                "stays unbacked"
            )
            clog.debug(
                "oracle scope step: figure %r is the posting's bar, but no clause "
                "carrying it restates a bound limit as a step not yet taken — "
                "stays unbacked",
                fig.raw,
            )
            return None
        if unit not in backing:
            backing.append(unit)
    return backing


# ── #701 (ADR-052 amended 2026-10-16, founder ruling H-1 = B) ──────────────
# A claim that names a standard/regulation identifier whose digits the vault
# never states cannot be graded ``grounded``. #374 excludes an identifier's
# digits from figure matching (ADR-062 cl. 1: a fact-level exclusion), so
# before this rule NOTHING checked them and the A2 probe's fabricated
# "ISO-45001-Lead-Auditor-Zertifikat" rode on a true "38 Mitarbeitenden".
# Not the coverage heuristic ruling T-2 reverted: this is token presence, the
# same class as the canonical-figure miss (ADR-068 cl. 1, amended the same
# day: the identifier miss is an explicit non-seam — no model may rescue it).
#: The verdict a would-be ``grounded`` claim takes (one constant, H-1).
IDENTIFIER_ABSENT_VERDICT: Verdict = "unbacked"
#: A bare whole number in a vault text — "45001", "ISO45001" — also counts as
#: the vault mentioning the identifier (lenient on purpose: silence over a
#: false accusation).
_BARE_NUMBER_RE = re.compile(r"(?<![\d.,])\d+(?!\d)")
_IDENTIFIER_LABEL_BEFORE_RE = re.compile(
    rf"\b{_IDENTIFIER_PREFIX}(?:\s*/\s*{_IDENTIFIER_PREFIX})?[ /-]\s*$"
)
_CFR_AFTER_RE = re.compile(r"\d+\s+CFR\b")


def _identifier_label(text: str, start: int, end: int) -> str:
    """The identifier as the claim wrote it ("ISO-4501", "21 CFR", "CFR Part 11")."""
    before = _IDENTIFIER_LABEL_BEFORE_RE.search(text[:start])
    if before is not None:
        return text[before.start():end]
    cfr = _CFR_AFTER_RE.match(text, start)
    if cfr is not None:
        return cfr.group(0)
    part = text.rfind("CFR", 0, start)
    if part >= 0:
        return text[part:end]
    return text[start:end]


def _unmentioned_identifiers(text: str, index: VaultIndex) -> list[str]:
    """Identifiers ``text`` names that the vault never mentions (#701).

    Claim side: the #374 ``_identifier_spans`` (unchanged — ADR-066). Vault
    side: the identifier's DIGITS in any evidence unit or denial statement of
    ``index`` (so an index extended with session testimony counts), as an
    identifier span or as a bare whole number. An identifier named inside the
    claim's own denial-marked segment is not counted
    (:func:`extract.named_in_denial_segment`). ADR-062: FACTS only. Returns
    the identifiers as written, in order, de-duplicated.
    """
    matches = identifier_matches(text or "")
    if not matches:
        return []
    mentioned: set[str] = set()
    for unit in list(index.units) + list(index.denial_units):
        unit_text = unit.text or ""
        for a, b in _identifier_spans(unit_text):
            mentioned.add(unit_text[a:b])
        mentioned.update(_BARE_NUMBER_RE.findall(unit_text))
    out: list[str] = []
    for (a, b), written in matches:
        digits = text[a:b]
        if digits in mentioned or named_in_denial_segment(text, digits):
            continue
        # #790 line L16: a list continuation carries its chain's prefix
        # ("ISO 45001" for the "45001" of "ISO 9001/45001"); CFR keeps the
        # positional label.
        label = written or _identifier_label(text, a, b)
        if label not in out:
            out.append(label)
    return out


async def verify_claim(
    claim: Claim | str,
    profile: Any,
    provider: Any | None = None,
    *,
    index: VaultIndex | None = None,
    budget: _EntailmentBudget | None = None,
    letter_named_ids: frozenset[str] | None = None,
    document_language: str | None = None,
    judgement_sink: "list[_SeamCandidate] | None" = None,
    ledger_forms: list[list[str]] | None = None,
    form_index: VaultIndex | None = None,
    ledger_backings: "list[LedgerBacking] | None" = None,
    scope_steps: "list[ScopeStep] | None" = None,
) -> "ClaimVerdict | _SeamCandidate":
    """Verdict for a single claim against the vault (ADR-052 §1).

    ``scope_steps`` (MD-Q3 / H2) is :func:`scope_steps_from_ledger` over a
    LETTER's job ledger — read only by the numbers check; ``None`` elsewhere.

    ``ledger_backings`` (ADR-100 M-3) is :func:`oracle.backing.ledger_backings`
    over the job's ledger — read by the skill-chip arm and by the ``backing``
    judgement seam; ``None`` keeps vault-only grading.

    The one entry point every caller uses (the self-audit, the agent door's
    ``audit_document``, ``cv_assist``). It grades the claim with
    :func:`_verify_claim_unchecked` — the full deterministic-first pipeline,
    see its docstring for every parameter — and owns ONE rule above it:

    **#701 (ADR-052 amended 2026-10-16, ruling H-1 = B).** A claim naming a
    standard identifier the vault never mentions is graded with every
    judgement seam and the entailment call OFF (no provider, no sink, no
    cross-language trigger — ADR-068 cl. 1 amended: an explicit non-seam), and
    a would-be ``grounded`` becomes ``unbacked``/``numbers`` naming the
    identifier. Every other verdict — the pre-existing red flags, an honest
    ``unverifiable`` — stands unchanged: the rule withdraws an endorsement, it
    never upgrades doubt into an accusation.
    """
    if isinstance(claim, str):
        claim = Claim(text=claim, location="claim[0]")
    idx = index or _claimable_index(profile)
    if claim.kind == "entry":
        # ADR-052 amended 2026-10-23 (B3-9): a structured certification/education
        # entry is a name check against the vault's ENTRIES — a fact, decided
        # here, before any pipeline path, seam or provider (ADR-062 cl. 1).
        return _verify_entry_claim(claim, idx, document_language)
    verdict = await _verify_claim_identifiers(
        claim,
        profile,
        provider,
        idx=idx,
        budget=budget,
        letter_named_ids=letter_named_ids,
        document_language=document_language,
        judgement_sink=judgement_sink,
        ledger_forms=ledger_forms,
        ledger_backings=ledger_backings,
        scope_steps=scope_steps,
    )
    final = _apply_credential_rule(verdict, claim, idx, document_language)
    if form_index is not None:
        # B3-10 (ADR-061/048 amended 2026-10-23): what the candidate typed into
        # THIS letter's form is their own statement for this letter — evaluated
        # last, so it only ever replaces "no evidence" (never a contradiction).
        # ADR-100 M-3: a ``backing`` candidate stands in for the honest
        # ``noCloseEvidence`` verdict; the form's own judged path sees that
        # verdict, as it did before the seam existed (form wins; the backing
        # candidate is withdrawn below).
        probe = (
            final.deny_verdict
            if isinstance(final, _SeamCandidate) and final.seam == "backing" and final.deny_verdict is not None
            else final
        )
        final = (
            _letter_form_verdict(claim, probe, idx, form_index, judgement_sink=judgement_sink)
            or final
        )
    return _withdraw_overridden_candidate(verdict, final, judgement_sink)


def _verify_entry_claim(
    claim: Claim, idx: VaultIndex, document_language: str | None
) -> ClaimVerdict:
    """ADR-052 amended 2026-10-23 (ruling B3-9 = adversarial A-1): a CV's
    certification name / education degree is ``grounded`` when a claimable vault
    entry NAMES it (:func:`credentials.entry_backing` — identity, a ≥ 2-token
    shortening, a parenthesised acronym, a fixed degree abbreviation; never the
    mere credential family); otherwise ``unbacked``
    with the E-2 ``credentialUnbacked`` detail. Other-language pair (the D2-1
    guard): a name miss with NO known family is ``unverifiable`` — an entry an
    agent translated is not checked across languages; a known, unbacked family
    stays red (the family table is language-neutral: "Dr.", "CPA", "MBA")."""
    backing = entry_backing(claim.text, idx.credential_entries)
    if backing.how is not None:
        base = re.match(r"^\w+\[\d+\]", backing.path or "")
        unit = next((u for u in idx.units if base and u.path == base.group(0)), None)
        refs = [EvidenceRef(kind="profile_path", ref=backing.path or "", excerpt=(unit.text if unit else "")[:_EXCERPT_CHARS])]
        return ClaimVerdict(
            verdict="grounded",
            checker="grounding",
            evidence=refs,
            detail="A profile entry names this qualification.",
            detail_key="qualificationNamed",
        )
    if not backing.families and holds_other_language(idx, document_language):
        return ClaimVerdict(
            verdict="unverifiable",
            checker="grounding",
            detail=(
                f"No profile entry is named {claim.text!r}, and part of the vault is "
                "written in another language — an entry name is not checked across "
                "languages, so this is left open rather than accused."
            ),
            detail_key="otherLanguageNotChecked",
        )
    logger.info("ORACLE_ENTRY_UNBACKED location=%s", claim.location)
    return ClaimVerdict(
        verdict="unbacked",
        checker="grounding",
        detail=(
            f"States the qualification {claim.text!r}, which no entry in your profile names — "
            "add it to your profile if you hold it, or take it out."
        ),
        detail_key="credentialUnbacked",
        detail_params={"credential": claim.text},
    )


#: B3-10 — the letter form's free-text inputs that ARE the candidate's statement
#: (the recipient fields and the tone are not statements about the candidate).
LETTER_FORM_STATEMENT_FIELDS = ("motivation", "availability", "salary")

#: The verdicts a form statement may replace: "no vault evidence" in either
#: register. A stated-duration flag (``tenure*``) is a contradiction with the
#: vault's dated record, not an absence — it stands; so do ``inflated`` /
#: ``misattributed`` (the vault holds a conflicting fact).
_FORM_REPLACEABLE = frozenset({"unbacked", "unverifiable"})

#: B3-10 follow-up (re-probe 2026-10-23): the writer turns "3 Monate" into "drei
#: Monate". Spelled-out counts are folded to digits on BOTH sides of the form
#: comparison only (never in the vault pipeline). "ein/eine/one" are articles
#: first and are not folded — a sentence that says "einen Monat" against a form
#: "3 Monate" carries no number and is refused by the number rule below.
_NUMBER_TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)*")

#: The words a writer frames a SHORT form answer with — the form's own question
#: for that field (de + en). They count toward coverage, never as the fact: the
#: answer's own content must still be in the sentence (``_FORM_SHORT_FIELDS``).
_FORM_FIELD_FRAME = {
    "availability": (
        "kündigungsfrist frühester eintritt eintrittstermin eintrittsdatum verfügbar "
        "verfügbarkeit notice period earliest start date available availability"
    ),
    "salary": (
        "gehaltsvorstellung gehaltsvorstellungen gehalt jahresgehalt jahresbruttogehalt "
        "brutto salary expectation expectations annual gross"
    ),
}
#: A short factual answer (a period, a figure): every content token of the
#: answer must appear in the sentence, and every number the sentence states must
#: be one the answer states — the vault is no source for it.
_FORM_SHORT_FIELDS = frozenset({"availability", "salary"})

#: The want/would register of a motivation answer (de + en). A motivation the
#: candidate typed as a WISH ("wäre für mich der nächste Schritt", "möchte ein
#: Team führen") is not their statement that they DID it: a sentence reusing its
#: words without the register ("Ich habe rund 120 Mitarbeitende geführt") is no
#: coverage case — whether it says the same is the judge's question (ADR-062),
#: and only for an honest ``unverifiable``; a red stays red.
_FORM_WANT_RE = re.compile(
    r"\b(?:möchte|möchten|würde|würden|wäre|wären|will|wollen|künftig|zukünftig|gern|gerne|"
    r"reizt|reizen|reizvoll|interessiert|interessieren|nächsten? schritt|ziel|anstreben|strebe|"
    r"would|want|wants|wish|hope|aim|aims|aspire|keen|eager|looking to|like to|next step)\b"
)

#: Below the deterministic floor, a sentence the form covers at least this far
#: (and whose facts all hold) is asked of the restatement judge against the form
#: text (ADR-062: sameness of meaning is the model's judgement). Only an honest
#: ``unverifiable`` is ever escalated — never a red.
_FORM_JUDGE_MIN_COVERAGE = 0.4


def _fold_number_words(text: str) -> str:
    """Spelled-out cardinals as digits, German and English (``spelled_numbers``)."""
    from applire.services.oracle.spelled_numbers import fold_spelled_numbers

    return fold_spelled_numbers(text)


def _number_tokens(text: str) -> set[str]:
    """Every number ``text`` states: digits (separators dropped — lenient on
    purpose), spelled-out cardinals, and vague plurals as ``~100`` / ``~1000`` /
    ``~12``. Used by the code-first fact checks before a judge (backing, the
    cross-language text attachment, the letter form), where a number the reader
    missed would pass unchecked."""
    from applire.services.oracle.spelled_numbers import vague_number_tokens

    out: set[str] = vague_number_tokens(text)
    for raw in _NUMBER_TOKEN_RE.findall(_fold_number_words(text)):
        digits = re.sub(r"[.,]", "", raw).lstrip("0")
        out.add(digits or "0")
    return out


def _single_unit_index(path: str, text: str) -> VaultIndex:
    return extend_vault_index(build_vault_index({}), [(path, text)])


def build_letter_form_index(form_inputs: Any) -> VaultIndex | None:
    """The evidence set of B3-10: one unit per non-empty statement field of the
    letter's ``pre_gen_inputs``, path ``pre_gen_inputs.<field>`` (``None`` when
    the form holds no statement). Built on an EMPTY vault — the units never join
    the vault index, so a form statement can never ground another document."""
    if not isinstance(form_inputs, dict):
        return None
    entries = [
        (f"pre_gen_inputs.{f}", form_inputs.get(f))
        for f in LETTER_FORM_STATEMENT_FIELDS
        if isinstance(form_inputs.get(f), str) and form_inputs.get(f).strip()
    ]
    if not entries:
        return None
    return extend_vault_index(build_vault_index({}), entries)


def _form_coverage(claim_text: str, unit: EvidenceUnit, field: str) -> tuple[float, int]:
    """(coverage, value hits): the share of the sentence's content tokens found in
    the form answer plus its field's frame words, and how many were found in the
    ANSWER itself — both after folding spelled-out counts. The instrument is the
    one ``ground_text_claim`` uses (``skill_tokens`` minus the narrative stopwords,
    ``surface_present``)."""
    tokens = sorted(skill_tokens(_fold_number_words(claim_text)) - _NARRATIVE_STOPWORDS)
    if not tokens:
        return 0.0, 0
    value_norm = _norm(_fold_number_words(unit.text))
    frame_norm = _norm(_FORM_FIELD_FRAME.get(field, ""))
    value_hits = sum(1 for t in tokens if surface_present(t, value_norm))
    hits = sum(
        1 for t in tokens
        if surface_present(t, value_norm) or (frame_norm and surface_present(t, frame_norm))
    )
    return hits / len(tokens), value_hits


def _form_facts_hold(claim: Claim, unit: EvidenceUnit, field: str, idx: VaultIndex) -> bool:
    """Every fact the sentence states is in the form answer (or, for the free-text
    motivation, in the claimable vault): figures, plain counts, ascribed
    credentials and standard identifiers. A SHORT answer must also be in the
    sentence whole — "drei Monate zum Monatsende" is not "3 Monate zum
    Quartalsende"."""
    claim_numbers = _number_tokens(claim.text)
    form_numbers = _number_tokens(unit.text)
    if field in _FORM_SHORT_FIELDS:
        if not claim_numbers <= form_numbers:
            return False
        claim_norm = _norm(_fold_number_words(claim.text))
        answer_tokens = {
            t for t in skill_tokens(_fold_number_words(unit.text)) - _NARRATIVE_STOPWORDS
            if not _FORM_WANT_RE.fullmatch(t)  # "gerne ab sofort" states "ab sofort"
        }
        if not all(surface_present(t, claim_norm) for t in answer_tokens):
            return False
    else:
        off_form = claim_numbers - form_numbers
        if off_form and not off_form <= _number_tokens(" \n ".join(u.text for u in idx.units)):
            return False
    unit_index = _single_unit_index(unit.path, unit.text)
    off_form_figures = match_figures(extract_figures(claim.text), unit_index).unmatched
    if off_form_figures and (field in _FORM_SHORT_FIELDS or match_figures(off_form_figures, idx).unmatched):
        return False
    kind = credential_kind_for_location(claim.location)
    if detect_credentials(claim.text, kind=kind):
        backing = credential_fold(" \n ".join([unit.text] + [u.text for u in idx.units]))
        if unbacked_credentials(claim.text, kind=kind, vault_folded=backing):
            return False
    for _span, ident in identifier_matches(claim.text):
        if not (_norm_ident(ident) in _norm_ident(unit.text) or _norm_ident(ident) in _norm_ident(idx.all_text_norm)):
            return False
    return True


def _form_mark(unit: EvidenceUnit, field: str) -> ClaimVerdict:
    return ClaimVerdict(
        verdict="not_applicable",
        checker="letter_form_input",
        evidence=[EvidenceRef(kind="letter_form", ref=unit.path, excerpt=unit.text[:_EXCERPT_CHARS])],
        detail=(
            "Built from what you typed into the letter form for this letter "
            f"({field}) — your own statement for this letter. It is not checked "
            "against your profile and is not added to it."
        ),
        detail_key="fromLetterForm",
        detail_params={"field": field},
    )


def _letter_form_verdict(
    claim: Claim,
    verdict: "ClaimVerdict | _SeamCandidate",
    idx: VaultIndex,
    form_index: VaultIndex,
    *,
    judgement_sink: "list[_SeamCandidate] | None" = None,
) -> "ClaimVerdict | _SeamCandidate | None":
    """ADR-061/048 amended 2026-10-23 (ruling B3-10 = delivery F1): a letter
    sentence BUILT FROM the letter form's input is the candidate's own statement
    for that letter — ``not_applicable`` / ``letter_form_input``, neutral, no
    profile write (the frontend lists it under "Aus deiner Eingabe im Formular",
    RULING FO-1 = A).

    "Built from" (follow-up after the live re-probe, where the writer's
    paraphrase never reached the near-verbatim floor):

    * **deterministic** — one form field covers ≥ ``GROUNDED_MIN_COVERAGE`` of
      the sentence's content tokens (spelled-out counts folded to digits; a
      short answer's own question words count as frame);
    * **judged** — below that floor but ≥ ``_FORM_JUDGE_MIN_COVERAGE``, or
      above it but WITHOUT the want/would register of a motivation typed as a
      wish (``_FORM_WANT_RE``), an ``unverifiable`` sentence is asked of the
      restatement judge against the form text; only a cited "corresponds"
      grants the mark;
    * either way **every fact holds** (:func:`_form_facts_hold`): no figure,
      count, credential or identifier that neither the form (nor, for the
      motivation, the vault) states. A writer sentence that adds one stays
      graded (FO-2 = A).

    Applies where the vault pipeline found no evidence (``_FORM_REPLACEABLE``),
    deferred to a judge, or the sentence triage called the sentence no claim."""
    if isinstance(verdict, ClaimVerdict):
        triage_exempt = verdict.verdict == "not_applicable" and verdict.checker == "sentence_triage"
        if verdict.verdict not in _FORM_REPLACEABLE and not triage_exempt:
            return None
        if (verdict.detail_key or "").startswith("tenure"):
            return None
    scored = []
    for order, unit in enumerate(form_index.units):
        field = unit.path.split(".", 1)[1]
        coverage, value_hits = _form_coverage(claim.text, unit, field)
        scored.append((-coverage, order, value_hits, unit, field))
    # The best-covering field whose facts hold — a frame-word hit on the short
    # availability answer must not shadow the motivation the sentence came from.
    chosen = next(
        (
            (-neg, hits, unit, field)
            for neg, _o, hits, unit, field in sorted(scored, key=lambda t: t[:2])
            if -neg >= _FORM_JUDGE_MIN_COVERAGE and _form_facts_hold(claim, unit, field, idx)
        ),
        None,
    )
    if chosen is None:
        return None
    coverage, value_hits, unit, field = chosen
    register_kept = (
        field in _FORM_SHORT_FIELDS
        or not _FORM_WANT_RE.search(_norm(unit.text))
        or bool(_FORM_WANT_RE.search(_norm(claim.text)))
    )
    if coverage >= GROUNDED_MIN_COVERAGE and register_kept:
        logger.info("ORACLE_LETTER_FORM_INPUT field=%s via=coverage location=%s", field, claim.location)
        return _form_mark(unit, field)
    if (
        judgement_sink is None
        or not isinstance(verdict, ClaimVerdict)
        or verdict.verdict != "unverifiable"
        or value_hits < 2
    ):
        return None
    candidate = _SeamCandidate(
        seam="letter_form",
        claim_text=claim.text,
        units=[unit],
        deny_verdict=verdict,
        unavailable_verdict=verdict,
        grant_verdict=_form_mark(unit, field),
    )
    logger.info("ORACLE_LETTER_FORM_INPUT field=%s via=judge_candidate location=%s", field, claim.location)
    judgement_sink.append(candidate)
    return candidate


def _norm_ident(text: str) -> str:
    return re.sub(r"[\s/:-]+", " ", (text or "").lower()).strip()


def _withdraw_overridden_candidate(
    inner: "ClaimVerdict | _SeamCandidate",
    final: "ClaimVerdict | _SeamCandidate",
    judgement_sink: "list[_SeamCandidate] | None",
) -> "ClaimVerdict | _SeamCandidate":
    """ADR-052 amended 2026-10-23 (WP-FO): a rule above the pipeline that REPLACES a
    deferred judgement candidate takes it back out of the batch.

    :func:`audit_document` pairs the i-th candidate in ``judgement_sink`` with the
    i-th claim whose ``verify_claim`` returned a candidate. A rule that answered
    with a verdict instead (E-2's credential rule on a restatement candidate) left
    its candidate in the sink with no result slot: the batch resolved one candidate
    more than there were slots — ``IndexError`` (self-audit: report NULL; agent
    door: internal error), or the next candidate's verdict patched onto the wrong
    claim. One place, so every present and future override keeps the invariant
    "candidate in the sink <=> pending slot"."""
    if (
        judgement_sink is not None
        and isinstance(inner, _SeamCandidate)
        and final is not inner
    ):
        for i, cand in enumerate(judgement_sink):
            if cand is inner:
                del judgement_sink[i]
                break
    return final


def _apply_credential_rule(
    verdict: "ClaimVerdict | _SeamCandidate",
    claim: Claim,
    idx: VaultIndex,
    document_language: str | None,
) -> "ClaimVerdict | _SeamCandidate":
    """E-2 (ADR-052 amended 2026-10-22, WP-T): a degree, regulated title or named
    certification the claim ascribes to the candidate and the claimable vault never
    names in any form is ``unbacked``/``grounding``.

    Withdraws an endorsement or replaces "no close evidence" — it overrides only
    ``grounded`` and ``unverifiable``; every red flag and ``not_applicable`` stands.
    A claim deferred to the RESTATEMENT judge is decided here instead (a
    deterministic red flag returns before any provider, ADR-052 §1): the judge
    compares the claim with a vault unit and could endorse a title that unit never
    names. The cross-language seam only arises on an other-language pair, which the
    rule never checks. Never applied on a pair
    whose vault may state evidence in another language (``holds_other_language``):
    a German title against an English vault is not checked across languages.
    """
    if isinstance(verdict, _SeamCandidate):
        # ADR-100 M-3: the backing judge, like the restatement judge, compares
        # the claim with a vault unit and could endorse a title that unit never
        # names — the deterministic rule decides first (ADR-052 §1).
        if verdict.seam not in ("restatement", "backing"):
            return verdict
    elif verdict.verdict not in ("grounded", "unverifiable"):
        return verdict
    if holds_other_language(idx, document_language):
        return verdict
    kind = credential_kind_for_location(claim.location)
    if not detect_credentials(claim.text, kind=kind):
        return verdict
    vault_folded = credential_fold(" \n ".join(u.text for u in idx.units))
    missing = unbacked_credentials(claim.text, kind=kind, vault_folded=vault_folded)
    if not missing:
        return verdict
    names = ", ".join(m.matched for m in missing)
    logger.info("ORACLE_CREDENTIAL_UNBACKED families=%r", [m.family for m in missing])
    if all(m.family in ATTESTATION_FAMILIES for m in missing):
        # 790:11 / 790:40 (build 8): an attestation (SOC 2, ISAE 3402, BSI C5) is a
        # report an organisation obtains, not the candidate's qualification — worded
        # with #701's approved "a standard your profile never mentions" copy.
        return ClaimVerdict(
            verdict="unbacked",
            checker="grounding",
            detail=(
                f"Names {names} — an attestation your profile never mentions, "
                "so the claim's other evidence cannot back it."
            ),
            detail_key="identifierAbsent",
            detail_params={"identifiers": names},
        )
    return ClaimVerdict(
        verdict="unbacked",
        checker="grounding",
        detail=(
            f"States the qualification {names!r}, which no entry in your profile names — "
            "add it to your profile if you hold it, or take it out."
        ),
        detail_key="credentialUnbacked",
        detail_params={"credential": names},
    )


async def _verify_claim_identifiers(
    claim: Claim,
    profile: Any,
    provider: Any | None,
    *,
    idx: VaultIndex,
    budget: _EntailmentBudget | None,
    letter_named_ids: frozenset[str] | None,
    document_language: str | None,
    judgement_sink: "list[_SeamCandidate] | None",
    ledger_forms: list[list[str]] | None,
    ledger_backings: "list[LedgerBacking] | None" = None,
    scope_steps: "list[ScopeStep] | None" = None,
) -> "ClaimVerdict | _SeamCandidate":
    """The #701 identifier rule over :func:`_verify_claim_unchecked` (see
    :func:`verify_claim`)."""
    unmentioned = _unmentioned_identifiers(claim.text, idx)
    if not unmentioned:
        return await _verify_claim_unchecked(
            claim,
            profile,
            provider,
            index=idx,
            budget=budget,
            letter_named_ids=letter_named_ids,
            document_language=document_language,
            judgement_sink=judgement_sink,
            ledger_forms=ledger_forms,
            ledger_backings=ledger_backings,
            scope_steps=scope_steps,
        )
    verdict = await _verify_claim_unchecked(
        claim,
        profile,
        None,
        index=idx,
        budget=_EntailmentBudget(limit=0),
        letter_named_ids=letter_named_ids,
        document_language=None,
        judgement_sink=None,
        ledger_forms=ledger_forms,
        ledger_backings=ledger_backings,
        scope_steps=scope_steps,
    )
    if verdict.verdict != "grounded":
        return verdict
    names = ", ".join(unmentioned)
    logger.info("ORACLE_IDENTIFIER_ABSENT identifiers=%d", len(names))
    clog.debug("ORACLE_IDENTIFIER_ABSENT identifiers=%r", names)
    return ClaimVerdict(
        verdict=IDENTIFIER_ABSENT_VERDICT,
        checker="numbers",
        detail=(
            f"Names {names} — a standard identifier your profile never mentions, "
            "so the claim's other figures cannot back it."
        ),
        detail_key="identifierAbsent",
        detail_params={"identifiers": names},
        figures=list(unmentioned),
    )


async def _verify_claim_unchecked(
    claim: Claim | str,
    profile: Any,
    provider: Any | None = None,
    *,
    index: VaultIndex | None = None,
    budget: _EntailmentBudget | None = None,
    letter_named_ids: frozenset[str] | None = None,
    document_language: str | None = None,
    judgement_sink: "list[_SeamCandidate] | None" = None,
    ledger_forms: list[list[str]] | None = None,
    ledger_backings: "list[LedgerBacking] | None" = None,
    scope_steps: "list[ScopeStep] | None" = None,
) -> "ClaimVerdict | _SeamCandidate":
    """Verdict for a single claim against the vault (ADR-052 §1).

    ``profile`` accepts a ``MasterProfileData`` or its JSONB dict; pass a
    prebuilt ``index`` when auditing many claims. Deterministic red flags
    return before ``provider`` is ever consulted. ``letter_named_ids``
    (#243-adjacent) is the set of experience ids named anywhere in a letter
    being audited — ``None`` for CV/text callers, who never need it (see
    :func:`_unattributable_evidence_flag`).

    ``document_language`` (ADR-068 clause 2a) is the language THIS document
    is written in; ``None`` (the default) keeps the cross-language judgement
    seam off, fail-open to pre-ADR-068 behaviour. ``judgement_sink``, when
    supplied, is where a triggered seam DEFERS its candidate instead of
    resolving it immediately — the return value is then a
    :class:`_SeamCandidate`, not a :class:`ClaimVerdict`; a bare call (the
    common case for direct callers outside :func:`audit_document`) always
    gets back a real, immediately fail-safe :class:`ClaimVerdict`.

    ``ledger_forms`` (blind Kaile probe, 2026-09-19) is the job's claimable
    Keyword Ledger surface-form GROUPS; it reaches only the ``skill`` branch,
    where :func:`ground_skill_claim` may follow a row's sibling forms to the
    vault unit that actually backs the competence. ``None`` keeps the
    vault-only behaviour.
    """
    if isinstance(claim, str):
        claim = Claim(text=claim, location="claim[0]")
    idx = index or _claimable_index(profile)
    budget = budget or _EntailmentBudget()
    # #196: a stamped id the vault does not know (backfill heuristics, stale
    # data) disables the attribution matcher — fail open, never flag on it.
    source_id = claim.source_experience_id
    if source_id is not None and source_id not in idx.experience_ids:
        source_id = None
    # #697 line 24 (blind Kaile probe, 2026-09-19): the id a claim INHERITED
    # from its paragraph's carried anchor may GROUND the claim through that
    # role's evidence — it may never ACCUSE. ``misattributed``'s own detail
    # says "the claim is rendered under a role it does not belong to", and a
    # sentence that names no employer of its own is rendered under no role at
    # all; the reader cannot see the id, so there is nothing for them to
    # misread. Only the ATTRIBUTION matcher is blinded (it is the sole
    # deterministic producer of ``misattributed``): every grounding path below
    # keeps the full ``source_id``, so an inherited anchor still reaches its
    # role-union evidence exactly as before. ``_unattributable_evidence_flag``
    # is untouched too — it fails open on ANY anchored claim, inherited or not
    # (``source_id is not None``), so this claim stays out of its scope and the
    # ``not_applicable`` short-circuits above never see this value at all.
    # See ``Claim.anchor_inherited`` for the ground truth this closes.
    # Sorbet fix round after adv/holds (D-6/D-7): whether a READER places an
    # inherited claim at the carried employer is a judgement, never decided here —
    # the letter's placement seam (``_resolve_letter_placements``) asks it after
    # grading and re-grades the claim as if its sentence had named that position.
    attribution_id = None if claim.anchor_inherited else source_id

    # ── employer facts (#237 round-3): out of the vault's domain, full stop ─
    # A statement about the TARGET COMPANY, not the candidate — never even
    # attempt vault-grounding (there IS none to attempt; this is not the same
    # as "the vault has no evidence", which would misleadingly read as an
    # unbacked/unverifiable CANDIDATE claim). See extract.py's module
    # docstring point 6 and top-of-file section for the classification.
    if claim.is_employer_fact:
        return ClaimVerdict(
            verdict="not_applicable",
            checker="extraction",
            detail=(
                "Statement about the target employer, not the candidate — "
                "outside the vault's scope (checked against the job "
                "description elsewhere, not here)."
            ),
            detail_key="triageEmployerFact",
        )

    # ── honest gap disclaimers (#282, wave 7): no positive claim to ground ──
    # A pure denial or third-party delegation ("I have not configured X
    # myself"; "X was handled by our system engineer") asserts nothing about
    # the candidate that the vault could ever confirm — there is no
    # "evidence of absence" to trace to. Grading it ``unverifiable`` would
    # score the more honest letter WORSE. See extract.py's
    # ``_is_pure_denial_clause`` for the classification (conservative:
    # never fires when the clause smuggles a real positive claim alongside
    # the denial).
    if claim.is_denial:
        return ClaimVerdict(
            verdict="not_applicable",
            checker="extraction",
            detail=(
                "Honest denial or third-party delegation — no positive "
                "claim about the candidate to verify against the vault."
            ),
            detail_key="honestDenial",
        )

    # ── skills: shared-predicate grounding, deterministic either way ────────
    if claim.kind == "skill":
        unit = ground_skill_claim(claim.text, idx, ledger_forms)
        if unit is not None:
            return ClaimVerdict(
                verdict="grounded", checker="grounding", evidence=_evidence_refs([unit])
            )
        # ADR-100 M-3 (ruling WP1-1): a chip asks the ledger's own question — "does
        # the candidate have X" — which the gap analysis answered with a verbatim
        # vault quote the floor verified (ADR-100 cl. 1: one question, one
        # persisted verdict; never re-judged downstream). ``ledger_backings``
        # re-checked that quote against THIS claimable vault (a Fact), and refused
        # every row the literal miss used to refuse implicitly (denials, aims,
        # positioning-only, scope, keyword-only, unconfirmed/denied entries). The
        # same read as the ``ledger_forms`` arm above, extended from the row's
        # literal sibling form to its verified quote. No model call.
        backed = backing_for_skill(claim.text, ledger_backings)
        if backed is not None and not _denial_covers(claim.text, idx):
            return ClaimVerdict(
                verdict="grounded",
                checker="grounding",
                evidence=_evidence_refs([backed.unit]),
                detail=(
                    f'The job analysis recorded "{backed.concept}" with this verified '
                    f'quote from your profile: "{backed.quote}".'
                ),
                detail_key="ledgerBackingQuote",
                detail_params={"skill": claim.text},
            )
        deny = ClaimVerdict(
            verdict="unbacked",
            checker="grounding",
            detail=f'Skill "{claim.text}" has no vault evidence.',
            detail_key="skillNoEvidence",
            detail_params={"skill": claim.text},
        )
        # ADR-068 Seam A (#394 site): a literal miss on a DIFFERENT-language
        # document gets one bounded equivalence judgement before the
        # accusation stands — the deterministic matcher only ever compares
        # surface forms, so a skill genuinely held but named in the vault's
        # OTHER supported language always misses here. Same-language misses
        # (the trigger fails open, ``document_language is None`` included)
        # are completely unaffected — ``deny`` is returned exactly as before.
        # The vault's OWN skill units are ALWAYS in the candidate pool for a
        # skill label — a zero-token-overlap translation ("Capital
        # consolidation" ↔ "Kapitalkonsolidierung", the German compound-noun
        # class) leaves lexical top_units either empty or, worse,
        # coincidentally non-empty with unrelated narrative units, starving
        # the judgement of the one unit that answers it (real-provider probe,
        # 2026-08-01: 3/4 #394 pairs grounded, the fourth failed exactly
        # here). Skill units lead; lexical top_units append as narrative
        # context.
        skill_units = [u for u in idx.units if u.path.startswith("skills[")]
        top_units = ground_text_claim(claim.text, idx).top_units
        skill_candidates = skill_units + [u for u in top_units if u not in skill_units]
        seam = _cross_language_candidate(
            claim.text, idx, document_language, skill_candidates, deny, judgement_sink
        )
        if seam is not None:
            return seam
        # 790:90 (WP-T build 7, ADR-068 amended): a same-language literal miss over
        # a single-language vault gets the same bounded equivalence judgement,
        # against the vault's skill units only — "Lieferkette" ↔ "Supply Chain".
        # Grant-only: the mixed-vault arm below and a denial-covered skill are
        # unchanged.
        if (
            document_language is not None  # the caller opted out → ADR-068 fails open
            and not holds_other_language(idx, document_language)
            and not _denial_covers(claim.text, idx)
        ):
            # The pool is what the deterministic matcher reads for a skill (every
            # claimable unit — "Supply Chain" grounded on a Weberit bullet before
            # the language pass translated it), skill units first; never the
            # personal block. A translation shares no token, so no lexical cut.
            # D-12 (adversarial pass, build 7): a ``not_yet_reached`` line is an
            # AIM — no span of it backs anything (the ledger's backing check reads
            # ``exclude=aims`` the same way), so no unit carrying one is evidence
            # here. Fail-safe: dropping a unit can only keep a card red.
            aims = _profile_aims(profile)
            pool = [
                u for u in skill_units + [
                    u for u in idx.units
                    if u not in skill_units and not u.path.startswith("personal_info")
                ]
                if not any(a in (u.text or "") for a in aims)
            ]
            eq = _skill_equivalence_candidate(claim.text, pool, deny, judgement_sink)
            if eq is not None:
                return eq
        # #790 line L12 (founder ruling D2-1 = A, ADR-068 amended 2026-10-20):
        # seam A's trigger reads only the vault's DOMINANT language, so a
        # same-language pair over a mixed-language vault ("Markenidentität" on
        # a German CV, "own brand identity" in the vault) fell through to an
        # absence-based accusation. A literal miss there is "not checked
        # across languages": unverifiable, no model call.
        # Build-2 adversarial F-D (ruling R3-a): a skill one of the candidate's
        # own recorded denials covers is not that case — it stays unbacked,
        # the same cover the keyword check reads (ADR-066, one rule per half).
        if holds_other_language(idx, document_language) and not _denial_covers(claim.text, idx):
            return ClaimVerdict(
                verdict="unverifiable",
                checker="grounding",
                detail=(
                    f'Skill "{claim.text}" has no literal match, and part of the '
                    "vault is written in another language — not checked across "
                    "languages, so this is left open rather than accused."
                ),
                detail_key="otherLanguageNotChecked",
            )
        return deny

    # ── 1a. tenure ceiling (deterministic red flag, #469) ───────────────────
    # Runs FIRST of the numeric passes, deliberately: every branch below can
    # return early (an unmatched figure, a denial-absorbed figure, a grounded
    # figure set), and #469 is precisely the report of a red that became
    # unreachable because the sentence's OTHER figures grounded. See
    # :func:`_tenure_ceiling_flag` for the predicate, its direction, and the
    # judgement boundary it deliberately does not cross.
    tenure_flag = _tenure_ceiling_flag(claim.text, idx)
    if tenure_flag is not None:
        return tenure_flag
    # ── 1a2. per-subject duration (#747, ADR-052 amended 2026-10-07) ─────────
    subject_flag = _subject_tenure_flag(claim.text, idx)
    if subject_flag is not None:
        return subject_flag

    # ── 1. number/date provenance (deterministic red flag) ──────────────────
    figures = extract_figures(claim.text)
    fig_match = match_figures(figures, idx)
    denial_backing: list[EvidenceUnit] = []
    if fig_match.unmatched:
        # #422: before accusing, check the denial rail — the letter carries
        # ADR-064 STATED LIMITS statements (near-)verbatim, so their figures
        # legitimately re-appear in honest restatements. Guarded absorption
        # only (see ``_denial_statement_backing``); a miss falls through to
        # the accusation exactly as before.
        # MD-Q6 R2: a figure that IS a bound scope bar's own figure is judged by the
        # scope-step rail alone (whole sentence + unit). The #422 rail checks only
        # the figure's clause, so before this a bound limit that itself names the
        # figure let "…nicht der nächste Schritt, ich führte sie schon" through it.
        bar_figures = {f for step in scope_steps or () for f in step.figures}
        if any(f.value in bar_figures for f in fig_match.unmatched):
            absorbed = None
        else:
            absorbed = _denial_statement_backing(claim.text, fig_match.unmatched, idx)
        scope_absorbed = False
        if absorbed is None:
            # MD-Q3 / H2: the posting's own figure named as the step ahead,
            # backed by the person's recorded limit bound to that scope bar.
            absorbed = _scope_step_backing(claim.text, fig_match.unmatched, idx, scope_steps)
            scope_absorbed = absorbed is not None
        if absorbed is None:
            missing = ", ".join(f.raw for f in fig_match.unmatched)
            unbacked = ClaimVerdict(
                verdict="unbacked",
                checker="numbers",
                detail=f"No vault evidence for figure(s): {missing}.",
                detail_key="figuresNoEvidence",
                detail_params={"figures": missing},
                figures=[f.raw for f in fig_match.unmatched],
            )
            return _cross_language_step_candidate(
                claim.text, fig_match, idx, scope_steps, document_language,
                provider, judgement_sink, unbacked,
            ) or unbacked
        denial_backing = absorbed
        if scope_absorbed:
            # Wave 1b: the step backs ITS clause only. Every other clause of the
            # sentence ("…; die Senkung der Unfallquote … zeigt, wie ich …") is
            # judged as a claim of its own — before this, any clause glued to a
            # step rode on it as grounded ("…; ich bringe Blockchain-Erfahrung mit").
            rest = _scope_step_rest(claim.text, scope_steps)
            if rest:
                sub = await _verify_claim_unchecked(
                    rest, profile, provider, index=idx, budget=budget,
                    letter_named_ids=letter_named_ids, document_language=document_language,
                    ledger_forms=ledger_forms, ledger_backings=ledger_backings,
                )
                if isinstance(sub, ClaimVerdict) and sub.verdict != "grounded":
                    return sub
        if not fig_match.matched:
            return ClaimVerdict(
                verdict="grounded",
                checker="numbers",
                evidence=_evidence_refs(denial_backing),
                detail=(
                    "Figure(s) trace to the candidate's recorded denial "
                    "statement (ADR-064 stated limit) — an honest "
                    "restatement, not a new claim."
                ),
                detail_key="figuresFromStatedLimit",
            )

    # ── 2. target-vs-achieved stance (deterministic red flag) ───────────────
    if fig_match.matched:
        evidence_units: list[EvidenceUnit] = []
        for _, units in fig_match.matched:
            for u in units:
                if u not in evidence_units:
                    evidence_units.append(u)
        claim_stance = classify_stance(claim.text)
        unit_stances = [classify_stance(u.text) for u in evidence_units]
        if claim_stance == "achieved":
            aspirational = [
                u for u, s in zip(evidence_units, unit_stances) if s == "aspirational"
            ]
            if aspirational and not any(s == "achieved" for s in unit_stances):
                return ClaimVerdict(
                    verdict="inflated",
                    checker="stance",
                    evidence=_evidence_refs(aspirational),
                    detail=(
                        "Rendered as an achieved outcome, but the vault evidence "
                        "for these figures is aspirational (a target, not a result)."
                    ),
                    detail_key="inflatedAspirational",
                )
        # ── 2b. role attribution (deterministic red flag, #196) ─────────────
        # Per FIGURE, before entailment: a figure whose vault occurrences all
        # belong to a different position is misattribution — checked per
        # figure so an ambient same-role year can never launder a foreign
        # achievement figure. Years are exempt entirely (tenure-ambient: date
        # spans and "since 20XX" phrasing overlap across positions).
        #
        # FIG-3 (founder ruling, Hazelnut build 5): on a CV bullet the rendered
        # entry is explicit (``TailoredWorkEntry.id``), so a figure is checked
        # against THAT entry's own evidence (its nested projects carry its id)
        # without the same-employer escape. The escape exists for a letter
        # sentence anchored by name, where "At Kestrel Biologics" cannot say which
        # tenure. A figure the vault holds only under another entry — even at
        # the same company — is misattributed under this one; held in both, it
        # is grounded under either. A fact: digits and units + entry ownership.
        for fig, fig_units in fig_match.matched:
            if fig.kind == "year":
                continue
            flag = _attribution_red_flag(
                attribution_id, fig_units, None if claim.kind == "bullet" else idx
            )
            if flag is not None:
                return flag
        # ── 2c. unattributable figure (unanchored letter claim, #243-adjacent)
        # Delivery run 3, finding 3: the gates stay per figure, but the
        # restatement judge reads the WHOLE claim, so it is offered every
        # figure's evidence — one figure's line alone made "leading 38 … and …
        # around 90 …" read as not restating it.
        claim_fig_units: list[EvidenceUnit] = []
        for fig, fig_units in fig_match.matched:
            if fig.kind != "year":
                claim_fig_units += [u for u in fig_units if u not in claim_fig_units]
        for fig, fig_units in fig_match.matched:
            if fig.kind == "year":
                continue
            flag = _unattributable_evidence_flag(
                claim.text,
                idx,
                source_id,
                letter_named_ids,
                claim.sentence_named_ids,
                fig_units,
                judgement_sink,
                judge_units=claim_fig_units,
            )
            if flag is not None:
                return flag
        # US245: entailment ONLY when both sides lack stance markers.
        # #422 (mixed case): denial-absorbed figures join the EVIDENCE and the
        # entailment context, never the stance analysis above — a denial
        # statement's own stance must not be able to suppress an inflation
        # flag raised by real vault evidence.
        if denial_backing:
            evidence_units = evidence_units + [
                u for u in denial_backing if u not in evidence_units
            ]
        if claim_stance is None and not any(unit_stances):
            fallback = ClaimVerdict(
                verdict="grounded",
                checker="numbers",
                evidence=_evidence_refs(evidence_units),
                detail="All figures trace to vault evidence.",
                detail_key="figuresTrace",
            )
            # Adversarial review 2026-07-18 MINOR-1: the figure-carrying units
            # alone (often bare date spans) starve the entailment of the role/
            # org evidence that actually decides the claim — merge in the
            # grounding top units so a true claim isn't over-flagged.
            context_units = list(evidence_units)
            for u in ground_text_claim(claim.text, idx).top_units:
                if u not in context_units:
                    context_units.append(u)
            return await _entailment(
                claim.text, context_units, provider, budget, fallback, attribution_id, idx
            )
        return ClaimVerdict(
            verdict="grounded",
            checker="numbers",
            evidence=_evidence_refs(evidence_units),
            detail="All figures trace to vault evidence.",
            detail_key="figuresTrace",
        )

    # ── 3. figure-free claims: shared-predicate grounding ───────────────────
    grounding = ground_text_claim(claim.text, idx)
    if grounding.content_tokens == 0:
        return ClaimVerdict(
            verdict="unverifiable",
            checker="grounding",
            detail="No checkable content (soft or formulaic statement).",
            detail_key="noCheckableContent",
        )
    if grounding.best_coverage >= GROUNDED_MIN_COVERAGE and grounding.best_unit is not None:
        # Adversarial review 2026-07-18 MAJOR-1: the stance red flag applies
        # HERE too — a claim rendered as achieved whose grounding evidence is
        # purely aspirational is inflated even when the writer dropped the
        # numeral (US245 has no figure restriction). Without this, the report
        # actively endorsed the inflation with the aspirational unit as backing.
        if classify_stance(claim.text) == "achieved":
            top_stances = [classify_stance(u.text) for u in grounding.top_units]
            aspirational = [
                u for u, s in zip(grounding.top_units, top_stances) if s == "aspirational"
            ]
            if aspirational and not any(s == "achieved" for s in top_stances):
                return ClaimVerdict(
                    verdict="inflated",
                    checker="stance",
                    evidence=_evidence_refs(aspirational),
                    detail=(
                        "Rendered as an achieved outcome, but the vault evidence "
                        "grounding this claim is aspirational (a target, not a result)."
                    ),
                    detail_key="inflatedAspirational",
                )
        # ── role attribution on the grounding path (#196) ───────────────────
        # The backing set is EVERY unit clearing the coverage floor
        # (grounding.qualifying_units — deliberately not the top-3 entailment
        # window); only when all of them belong to a foreign position is the
        # claim misattributed (same-role or role-agnostic backing clears it).
        flag = _attribution_red_flag(attribution_id, grounding.qualifying_units, idx)
        if flag is not None:
            # WP-Q5 (a): in a cross-language pair the owner's own units are judged first.
            return _owner_language_candidate(
                claim.text, idx, attribution_id, document_language, flag, judgement_sink
            ) or flag
        # ── unattributable figure-free claim (unanchored letter claim, #248) ─
        # The non-figure counterpart of §2c: an unanchored letter claim whose
        # entire grounding backing is owned is the SAME genuine-unattributable
        # shape a figure carries, just without a figure to route through the
        # per-figure loop above (df78cac was scoped to figures only).
        flag = _unattributable_evidence_flag(
            claim.text,
            idx,
            source_id,
            letter_named_ids,
            claim.sentence_named_ids,
            grounding.qualifying_units,
            judgement_sink,
        )
        if flag is not None:
            return flag
        return ClaimVerdict(
            verdict="grounded",
            checker="grounding",
            evidence=_evidence_refs([grounding.best_unit]),
        )

    # ── 3b. skill-union fallback for enumeration clauses (adversarial-pass
    # residual, 2026-07-23) ─────────────────────────────────────────────────
    # The attribution check runs FIRST, against the single-unit grounding's
    # OWN best-effort evidence (``top_units`` — the best-scoring units found,
    # regardless of whether they cleared the coverage floor). A claim whose
    # only real evidence belongs to a foreign position must flag misattributed
    # here and stop — it must never be allowed to reach the skill-union
    # fallback and get rescued by role-agnostic skill evidence.
    if source_id is not None:
        pre_union_flag = _attribution_red_flag(attribution_id, grounding.top_units, idx)
        if pre_union_flag is not None:
            return _owner_language_candidate(
                claim.text, idx, attribution_id, document_language, pre_union_flag, judgement_sink
            ) or pre_union_flag
        # ── 3a2. role-union fallback (#237 run-4 residual) ───────────────────
        # An ANCHORED claim narrating several facts about ONE role — no single
        # bullet clears the floor, but the role's OWN evidence collectively
        # does. Scoped to source_id's own units only (see
        # grounding.ground_via_role_union's docstring) — the pre-union
        # attribution guard above already ruled out a foreign-owned claim, so
        # this can never rescue a misattributed blend.
        role_grounding = ground_via_role_union(
            claim.text, idx, source_id, idx.same_employer_ids.get(source_id, frozenset())
        )
        if role_grounding is not None:
            return ClaimVerdict(
                verdict="grounded",
                checker="grounding",
                evidence=_evidence_refs(role_grounding.qualifying_units),
                detail=(
                    "Grounded via the union of this role's own vault evidence "
                    "(multi-fact narrative clause)."
                ),
                detail_key="groundedUnion",
            )
    elif len(claim.sentence_named_ids) == 1:
        # ── 3a3. soft-anchor role-union (#237 run-4 residual) ────────────────
        # The STRICT anchor (``source_id``) intentionally stays ``None`` on a
        # legal-form-suffix mismatch or any other ambiguity it refuses to
        # guess through (#237/#248's own "fail open, never guess" rule,
        # unchanged). ``sentence_named_ids`` (#248) is deliberately more
        # permissive — legal-form-suffix tolerant, same-company duplicate-id
        # ambiguity tolerated — and already trusted elsewhere
        # (``_unattributable_evidence_flag``'s escape) as "this clause's own
        # sentence names its true owner". When it names EXACTLY one id, that
        # is enough to try — never to CLAIM — the SAME role-union grounding
        # an explicit anchor gets, still behind the identical pre-union
        # attribution guard (a claim whose best-effort evidence is
        # EXCLUSIVELY a different, foreign position must flag misattributed,
        # never be silently rescued here).
        (soft_id,) = claim.sentence_named_ids
        pre_union_flag = _attribution_red_flag(soft_id, grounding.top_units, idx)
        if pre_union_flag is not None:
            return _owner_language_candidate(
                claim.text, idx, soft_id, document_language, pre_union_flag, judgement_sink
            ) or pre_union_flag
        role_grounding = ground_via_role_union(
            claim.text, idx, soft_id, idx.same_employer_ids.get(soft_id, frozenset())
        )
        if role_grounding is not None:
            return ClaimVerdict(
                verdict="grounded",
                checker="grounding",
                evidence=_evidence_refs(role_grounding.qualifying_units),
                detail=(
                    "Grounded via the union of this role's own vault evidence "
                    "(multi-fact narrative clause, sentence-named owner)."
                ),
                detail_key="groundedUnion",
            )
    elif letter_named_ids and _all_same_employer(letter_named_ids, idx):
        # ── 3a4. whole-letter single-employer role-union (#237 round-3) ──────
        # A genuinely UNANCHORED claim with no employer context of its own —
        # not even a same-company-ambiguous mention (that's 3a3 above) — in a
        # letter that, taken as a WHOLE, only ever names roles at ONE
        # company: there is no OTHER employer this content could plausibly be
        # confused with, so it may draw on that company's full evidence via
        # the same role-union mechanism. Never used for misattribution
        # flagging (no specific rendered position is being claimed wrong,
        # so no pre-union guard here) — only widens what counts as "this
        # claim's own evidence" when nothing more precise names it. A letter
        # naming TWO OR MORE distinct employers never reaches this branch
        # (``_all_same_employer`` is false), so a genuine cross-employer
        # letter gets no such benefit of the doubt.
        whole_letter_id = next(iter(letter_named_ids))
        role_grounding = ground_via_role_union(
            claim.text,
            idx,
            whole_letter_id,
            idx.same_employer_ids.get(whole_letter_id, frozenset()),
        )
        if role_grounding is not None:
            return ClaimVerdict(
                verdict="grounded",
                checker="grounding",
                evidence=_evidence_refs(role_grounding.qualifying_units),
                detail=(
                    "Grounded via the union of the letter's single named "
                    "employer's vault evidence (multi-fact narrative "
                    "clause, no closer anchor available)."
                ),
                detail_key="groundedUnion",
            )
    from applire.services.oracle.matchers.grounding import ground_via_credential_list

    credential_units = ground_via_credential_list(claim.text, idx)
    if credential_units is not None:
        return ClaimVerdict(
            verdict="grounded",
            checker="grounding",
            evidence=_evidence_refs(credential_units),
            detail="Every credential the sentence lists is a certification or degree of your profile.",
            detail_key="groundedUnion",
        )
    union_grounding = ground_via_skill_union(claim.text, idx)
    if union_grounding is not None:
        return ClaimVerdict(
            verdict="grounded",
            checker="grounding",
            evidence=_evidence_refs(union_grounding.qualifying_units),
            detail=(
                "Grounded via the union of vault skill evidence "
                "(multi-skill enumeration clause)."
            ),
            detail_key="groundedUnion",
        )

    # ── 3c. foreign role-union (Sorbet invite gate WP-L) ─────────────────────
    # A multi-fact sentence placed under an employer (named, or a first-person
    # run statement) that no single bullet backs, that its OWN employer's union
    # does not back (3a2 above) and no skill union backs — but that ANOTHER
    # employer's union does, on units none of which the rendered employer owns:
    # the same exclusively-foreign rule as the pre-union flag, measured over the
    # union. delivery-1b / delivery-2b Daniel: "I also mentor two mid-level
    # engineers, run weekly design reviews and deliver technical onboarding." after
    # the Finleap sentence — Cargonaut's three bullets, graded ``unverifiable``.
    if attribution_id is not None:
        foreign = _foreign_role_union_flag(claim.text, idx, attribution_id)
        if foreign is not None:
            return _owner_language_candidate(
                claim.text, idx, attribution_id, document_language, foreign, judgement_sink
            ) or foreign

    fallback = ClaimVerdict(
        verdict="unverifiable",
        checker="grounding",
        detail="No sufficiently close vault evidence for a deterministic verdict.",
        detail_key="noCloseEvidence",
    )
    entailed = await _entailment(
        claim.text, grounding.top_units, provider, budget, fallback, attribution_id, idx
    )
    if entailed is not fallback:
        return entailed
    return (
        _backing_candidate(
            claim,
            profile,
            idx,
            source_id=source_id,
            letter_named_ids=letter_named_ids,
            top_units=grounding.top_units,
            ledger_backings=ledger_backings,
            fallback=fallback,
            provider=provider,
            judgement_sink=judgement_sink,
        )
        or _cross_language_text_candidate(
            claim,
            profile,
            idx,
            source_id=source_id,
            letter_named_ids=letter_named_ids,
            top_units=grounding.top_units,
            document_language=document_language,
            fallback=fallback,
            provider=provider,
            judgement_sink=judgement_sink,
        )
        or fallback
    )


# ── the placement seam (Sorbet fix round after adv/holds, D-6 / D-7) ─────────
#
# A letter sentence that names no employer of its own ("I also built …", "Today,
# in my current role, I own …", "My work there also included …") is read by its
# reader as done in SOME position — the one the paragraph placed them in, or the
# one its own wording moves them to. Three lexical readers of that question broke
# under review (the subject-pronoun / clause-negation reader of WP-L: missed "not
# only … but also", passives, possessives, ";" joins; accused "in my current role").
# Where a reader places a sentence is a judgement (ADR-062 cl. 1), so this seam
# asks it, and the deterministic layer keeps only what it is certain about:
#
# - FACTS (code): which positions the vault holds, which is current, which one
#   ended last, their dates; which evidence each position owns; and, per position,
#   whether grading the claim AS IF its sentence had named that position raises the
#   existing exclusively-foreign misattribution flag (the very same named-anchor
#   path, one implementation — ADR-066).
# - JUDGEMENT (model): in which listed position the paragraph places the claim —
#   or none (a wish, plan or motivation, a denied act), or "cannot tell".
#
# The accusation is the code's comparison of the two: the reader's position is one
# whose re-grade raised the flag. Only claims for which SOME position would raise
# it are asked (no question when no placement could matter). Polarity: an
# unavailable, malformed, uncited or ambiguous answer, "no position" and "cannot
# tell" all keep the claim's own verdict (ADR-068 cl. 3: never an accusation
# without a cited judgement); unavailability is counted. Measured on Luna before
# landing (l/report.md, fix round after adv/holds).

_PLACEMENT_SKIP_VERDICTS = frozenset({"misattributed", "unbacked", "inflated", "not_applicable"})
_LETTER_PARAGRAPH_RE = re.compile(r"^body\.paragraphs\[(\d+)\]")


def _position_lines(profile: Any) -> list[tuple[str, str]]:
    """``(experience id, line)`` per work position, newest first — the
    placement seam's VAULT EVIDENCE. Facts only: role, company, and whether the
    position is current, the one that ended last ("previous") or an earlier one,
    with its dates. Never raises."""
    raw = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
    if not isinstance(raw, dict):
        return []
    entries = [
        e for e in (raw.get("work_experience") or [])
        if isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"].strip()
    ]
    former = [e for e in entries if not e.get("is_current")]
    last_ended = max(
        former, key=lambda e: (str(e.get("end_date") or ""), str(e.get("start_date") or "")), default=None
    )
    lines: list[tuple[str, str]] = []
    for e in sorted(entries, key=lambda e: str(e.get("start_date") or ""), reverse=True):
        role = str(e.get("role") or e.get("title") or "").strip()
        company = str(e.get("company") or "").strip()
        name = ", ".join(x for x in (role, company) if x)
        if not name:
            continue
        start, end = str(e.get("start_date") or "").strip(), str(e.get("end_date") or "").strip()
        if e.get("is_current"):
            when = "current position" + (f", since {start}" if start else "")
        else:
            kind = "previous position" if e is last_ended else "earlier position"
            span = " to ".join(x for x in (start, end) if x)
            when = kind + (f", {span}" if span else "")
        lines.append((e["id"].strip(), f"{name} — {when}"))
    return lines


def _placement_cited_unit(quote: object, units: list[EvidenceUnit]) -> EvidenceUnit | None:
    """The ONE position line the quote cites, else ``None``: a quote present in two
    lines ("Backend Engineer" in "Senior Backend Engineer, …", or a company with two
    roles) cites no position — never a guess."""
    if not isinstance(quote, str):
        return None
    hits = [u for u in units if citation_present(quote, [u.text])]
    return hits[0] if len(hits) == 1 else None


def _placement_today() -> "date":
    return datetime.now(timezone.utc).date()


def _placed_flag(flag: ClaimVerdict, placed: str | None) -> ClaimVerdict:
    return flag.model_copy(update={
        "detail": f"{flag.detail} The letter places it under {placed} (placement judgement).",
    })


def _seam_item_key(claim: Claim) -> tuple[str | None, str]:
    return (claim.location, claim.text)


def _decided_by_the_call(verdict: ClaimVerdict) -> bool:
    """MD-SG18: the statement check read this statement and answered (its replies
    are stored on every decided verdict, backed, held or "cannot tell")."""
    return bool((verdict.detail_params or {}).get("statement_check_replies"))


def _resolve_placement(
    candidate: _SeamCandidate, corresponds: object, quote: object
) -> tuple[ClaimVerdict, bool, str | None]:
    kept = candidate.unavailable_verdict
    if corresponds is True:
        unit = _placement_cited_unit(quote, candidate.units)
        if unit is None:
            return kept, True, "citation_drop"
        position_id = next(iter(unit.owner_ids))
        flag = (candidate.placement_flags or {}).get(position_id)
        logger.info(
            "ORACLE_PLACEMENT_RESOLVED placed=%s flagged=%s", position_id, flag is not None
        )
        if flag is None:
            return kept, False, None
        candidate.placement_label = unit.text.split(" — ")[0]
        if isinstance(flag, _SeamCandidate):
            candidate.placement_followup = flag
            return kept, False, None
        return _placed_flag(flag, candidate.placement_label), False, None
    if corresponds is False or corresponds == "uncertain":
        logger.info("ORACLE_PLACEMENT_RESOLVED placed=%s flagged=False", "none" if corresponds is False else "uncertain")
        return kept, False, None
    return kept, True, "malformed_item"


async def _resolve_letter_placements(
    results: list[ClaimResult],
    letter_data: dict[str, Any],
    profile: Any,
    provider: Any | None,
    grading: dict[str, Any],
    unanswered: list[tuple[str | None, str]] | None = None,
) -> int:
    """Ask the placement question for every letter claim it could matter for and
    patch the answered accusations into ``results`` in place. Returns the number of
    unavailable placements (counted into ``judgement_unavailable`` and, MD-G13,
    into ``placement_unavailable``: the audit is incomplete for them). The
    owner-language check that follows an answered placement keeps the named-anchor
    path's own rule (MD-Q11: no grant, the flag stands). Never raises past the
    caller's own fail-safe. ``unanswered`` (MD-SG18) collects each unanswered
    claim's key, so a statement the call then decides is not counted twice."""
    lines = _position_lines(profile)
    paragraphs = ((letter_data or {}).get("body") or {}).get("paragraphs") or []
    candidates: list[_SeamCandidate] = []
    slots: list[int] = []
    for slot, result in enumerate(results):
        claim, verdict = result.claim, result.verdict
        m = _LETTER_PARAGRAPH_RE.match(claim.location or "")
        if (
            m is None
            or claim.is_employer_fact
            or claim.is_denial
            or verdict.verdict in _PLACEMENT_SKIP_VERDICTS
            # The sentence names its employer (a named anchor always does): the
            # named-anchor path decided it — structurally certain, not asked.
            or claim.sentence_named_ids
        ):
            continue
        flags: dict[str, ClaimVerdict | _SeamCandidate] = {}
        for position_id, _line in lines:
            sink: list[_SeamCandidate] = []
            regraded = await verify_claim(
                claim.model_copy(update={"source_experience_id": position_id, "anchor_inherited": False}),
                profile,
                None,
                judgement_sink=sink,
                budget=_EntailmentBudget(limit=0),
                **grading,
            )
            # The owner-language check (WP-Q5 (a), MD-Q11) is the named-anchor
            # path's own judgement: kept as the flag-to-be, judged only once the
            # reader is placed there. Any other seam a re-grade opens cannot accuse.
            if isinstance(regraded, ClaimVerdict) and regraded.verdict == "misattributed":
                flags[position_id] = regraded
            elif isinstance(regraded, _SeamCandidate) and regraded.owner_attribution:
                flags[position_id] = regraded
        if not flags:
            continue
        pi = int(m.group(1))
        paragraph = paragraphs[pi] if pi < len(paragraphs) and isinstance(paragraphs[pi], str) else claim.text
        # A fact the reader has and the model does not: when "now" is ("seit zwei
        # Jahren" only places work against the positions' dates with it).
        paragraph = f"(written {_placement_today():%Y-%m}) {paragraph}"
        units = [
            EvidenceUnit(
                path=f"position:{position_id}",
                text=line,
                text_norm=line.casefold(),
                owner_ids=frozenset({position_id}),
            )
            for position_id, line in lines
        ]
        candidates.append(_SeamCandidate(
            seam="placement",
            claim_text=claim.text,
            units=units,
            deny_verdict=verdict,
            unavailable_verdict=verdict,
            context=paragraph,
            placement_flags=flags,
        ))
        slots.append(slot)
    if not candidates:
        return 0
    logger.info("ORACLE_PLACEMENT candidates=%d positions=%d", len(candidates), len(lines))
    resolved = await _run_judgement_batches(candidates, provider)
    unavailable = 0
    for slot, (verdict, was_unavailable) in zip(slots, resolved):
        results[slot] = ClaimResult(claim=results[slot].claim, verdict=verdict)
        unavailable += int(was_unavailable)
        if was_unavailable and unanswered is not None:
            unanswered.append(_seam_item_key(results[slot].claim))
    # The reader's position re-graded to the owner-language check: judge it now
    # (its own rule, MD-Q11 — no grant, the flag stands; a grant keeps the claim).
    follow = [(slot, c) for slot, c in zip(slots, candidates) if c.placement_followup is not None]
    if follow:
        judged = await _run_judgement_batches([c.placement_followup for _, c in follow], provider)
        for (slot, c), (verdict, _unavailable) in zip(follow, judged):
            if verdict.verdict == "misattributed":
                results[slot] = ClaimResult(
                    claim=results[slot].claim, verdict=_placed_flag(verdict, c.placement_label)
                )
    return unavailable


async def audit_document(
    document_kind: DocumentKind,
    profile: Any,
    *,
    tailored_data: dict[str, Any] | None = None,
    letter_data: dict[str, Any] | None = None,
    text: str | None = None,
    provider: Any | None = None,
    document_language: str | None = None,
    entailment: bool = False,
    keyword_ledger: list[dict[str, Any]] | None = None,
    form_inputs: dict[str, Any] | None = None,
    posting_titles: tuple[str, ...] = (),
    placement: bool = False,
    statement_check: bool = False,
    job_context: list[str] | None = None,
) -> TruthfulnessReport:
    """Full-document audit → :class:`TruthfulnessReport` (ADR-052 §1).

    ``placement`` (ADR-101, a delivered CV): every bullet is graded at the
    position its PRINTED employer names (``claim_placement.with_placed_ids``), and
    the CV's employer, role title, language and level are compared with the
    profile at that placement (``claim_placement.field_claim_results``, ``entry``
    claims). Off for the generation loop's audit view, whose fields and ids are
    the vault's own.

    ``form_inputs`` (ADR-061/048 amended 2026-10-23, ruling B3-10): the audited
    letter's own ``pre_gen_inputs``. Read for a letter only — a sentence built
    from them is the candidate's statement for THAT letter
    (:func:`_letter_form_verdict`). ``None`` keeps vault-only grading.

    Exactly one of ``tailored_data`` / ``letter_data`` / ``text`` must be
    provided. The report NEVER blocks delivery in v1 (ADR-040 attestation
    remains the gate) and always carries the ADR-052 §5 stated limit.

    ``document_language`` (ADR-068 clause 2a) is this document's OWN
    language (e.g. the generation output language) — ``None`` keeps the
    cross-language judgement seam off, fail-open to pre-ADR-068 behaviour.
    Both bounded-equivalence seams (cross-language + restatement) are
    BATCHED once per document (clause 6): every claim's per-claim
    verification either finalizes immediately (the deterministic layer,
    unchanged) or is deferred as a judgement candidate; after the full pass
    over every claim, one (or a few, ``ORACLE_MAX_JUDGEMENT_CALLS``-bounded)
    batched judgement call resolves them all, and citation-verified answers
    are patched into the report. A judgement failure of any kind — no
    provider, budget exhaustion, a provider exception, a malformed response,
    or a citation that doesn't verify — degrades ONLY the affected claim(s)
    to the clause-3 fail-safe verdict and never fails the audit.

    ``entailment`` (ADR-068 clause 7 scoping, added during implementation —
    NOT part of the original ADR-068 clause text, flagged as a deviation in
    the implementing commit): the pre-existing narrow ``_entailment`` call
    (ADR-052, undecided figure-free claims) shares this same ``provider``
    parameter. ``build_self_audit_report`` (the generation-time self-audit)
    passes ``entailment=False`` so threading a real provider for the TWO NEW
    bounded judgement seams does not also silently reactivate the older,
    broader, previously-dormant entailment mechanism during every CV/letter
    generation — that would reopen the "free of added latency/cost" half of
    the ADR-052 §4 guarantee ADR-068 never asked to amend, and did break
    several pre-existing tests whose mocked providers assert an exact call
    count/sequence. **Default ``False`` since 2026-10-20 (founder rulings
    D2-4/D2-4b, #790 line L5, ADR-068 cl. 7 parity):** the agent door was the
    one caller that kept the arm on, and on captured door calls it graded
    TRUE claims "inflated" (3 of 11 calls, 0 true catches) and flipped on
    identical input at temperature 0 (2 of 8 replayed cases, n=5) — its top-3
    evidence window can omit the claim's own deciding unit. Every production
    caller now passes ``False`` explicitly; the default makes a new caller
    grade like the self-audit unless it opts in. The arm itself is kept
    (tests still exercise it with ``entailment=True``) — unused in production.

    ``statement_check`` (ADR-103, SG-13/SG-15): after every arm, the denied
    posting-term rule per claim and one call per statement that decides it
    (:mod:`applire.services.oracle.statement_check`). Production callers pass
    True; a statement the call could not check makes the audit incomplete.
    ``job_context`` (SG-20): the application's job context, the call's only source
    for a sentence's employer part; ``None`` = not judged (the rule alone).

    ``keyword_ledger`` (blind Kaile probe, 2026-09-19) is the job's latest
    Keyword Ledger. Only its CLAIMABLE surface-form groups are read, and only
    by the skill-chip grounding — a ledger row is the already-recorded fact
    that the job's word and the candidate's word name one competence, so the
    Oracle may follow it to the vault unit that backs it instead of grading
    the document's own vocabulary ``unbacked``. ``None`` (every caller that
    has no job on hand, including the agent door) keeps the vault-only
    behaviour.
    """
    sources = [s for s in (tailored_data, letter_data, text) if s is not None]
    if len(sources) != 1:
        raise ValueError("audit_document needs exactly one of tailored_data/letter_data/text")

    # #243-adjacent: only a letter audit knows/needs "named anywhere in this
    # document" — CV bullets carry their real rendered-position id directly,
    # no anchoring ambiguity, so ``letter_named_ids`` stays None for them.
    letter_named_ids: frozenset[str] | None = None
    placement_profile: dict[str, Any] | None = None
    if placement and tailored_data is not None:
        from applire.services.claim_placement import with_placed_ids

        _raw = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
        placement_profile = _raw if isinstance(_raw, dict) else {}
        tailored_data = with_placed_ids(tailored_data, placement_profile)
    if tailored_data is not None:
        claims = extract_claims_from_tailored(tailored_data)
    elif letter_data is not None:
        claims = extract_claims_from_letter(letter_data, profile)
        letter_named_ids = letter_named_experience_ids(letter_data, profile)
    else:
        claims = await extract_claims_from_text(text or "", provider=provider)

    # ADR-068 (amended 2026-08-08) — the PRE-GRADING sentence-triage seam,
    # letter path only (a tailored-CV bullet is not a letter sentence). It
    # runs BEFORE the grading loop because it GATES it: an exempted sentence
    # is never graded at all. Fail-safe end-to-end — an unexpected error here
    # leaves every sentence to be audited, exactly as an outage does.
    triage_exemptions: dict[int, ClaimVerdict] = {}
    triage_unavailable = 0
    if letter_data is not None:
        try:
            triage_exemptions, triage_unavailable = await _run_sentence_triage(
                claims, provider
            )
        except Exception as _exc:
            logger.error(
                "Oracle sentence triage failed — every sentence is audited (%s)", type(_exc).__name__
            )
            clog.debug(
                "Oracle sentence triage failed — every sentence is audited", exc_info=True
            )
            triage_exemptions, triage_unavailable = {}, len(claims)

    # WP-Q5 (c): the ledger's stored denial scope rides on the index.
    index = with_ledger_denials(_claimable_index(profile), keyword_ledger)
    budget = _EntailmentBudget(limit=ORACLE_MAX_ENTAILMENT_CALLS if entailment else 0)
    # ADR-068 clause 6 — every claim that defers to the judgement layer lands
    # here; ``pending`` remembers, in the SAME order, which ``results`` slot
    # each one fills once the batch resolves.
    # Claimable ledger surface-form groups, resolved ONCE per document. A
    # malformed/absent ledger is simply no groups — never an audit failure.
    ledger_forms: list[list[str]] | None = None
    if keyword_ledger:
        try:
            from applire.services.keyword_ledger import claimable_surface_form_groups

            # ``exclude_keyword_only`` (ADR-066 clause 2): the SAME rows the
            # CV writer's skills-list gap guard refuses to put on the page.
            # A bare noun scraped from the ad's prose must not be able to
            # endorse itself as a grounded competence here either.
            ledger_forms = (
                claimable_surface_form_groups(keyword_ledger, exclude_keyword_only=True)
                or None
            )
        except Exception as _exc:
            logger.error(
                "oracle: keyword-ledger surface forms unavailable — "
                "auditing skill chips against the vault alone (%s)", type(_exc).__name__
            )
            clog.debug(
                "oracle: keyword-ledger surface forms unavailable — "
                "auditing skill chips against the vault alone", exc_info=True
            )
            ledger_forms = None

    form_index = build_letter_form_index(form_inputs) if letter_data is not None else None

    # ADR-100 M-3: the job ledger's verified backing quotes, re-checked against
    # THIS claimable vault once per document (a Fact; never raises).
    backings = _ledger_backings(keyword_ledger, profile, index) if keyword_ledger else None
    # MD-Q3 / H2: a letter's scope steps (bound recorded limits) — never a CV's.
    scope_steps = scope_steps_from_ledger(keyword_ledger) if letter_data is not None or (
        text is not None and document_kind == "cover_letter"
    ) else None

    judgement_sink: list[_SeamCandidate] = []
    pending_result_indices: list[int] = []
    results: list[ClaimResult] = []
    for claim_index, claim in enumerate(claims):
        exemption = triage_exemptions.get(claim_index)
        if exemption is not None:
            if form_index is not None:
                # B3-10 follow-up (re-probe 2026-10-23): a sentence triage calls
                # "no claim" can still be BUILT FROM the form — it gets the mark
                # too (deterministically only; both verdicts are not_applicable).
                exemption = _letter_form_verdict(claim, exemption, index, form_index) or exemption
            results.append(ClaimResult(claim=claim, verdict=exemption))
            continue
        verdict = await verify_claim(
            claim,
            profile,
            provider,
            index=index,
            budget=budget,
            letter_named_ids=letter_named_ids,
            document_language=document_language,
            judgement_sink=judgement_sink,
            ledger_forms=ledger_forms,
            form_index=form_index,
            ledger_backings=backings,
            scope_steps=scope_steps,
        )
        if isinstance(verdict, _SeamCandidate):
            # The candidate's own fail-safe verdict is the placeholder — if
            # the batch below never resolves it, this is exactly what stays.
            results.append(ClaimResult(claim=claim, verdict=verdict.unavailable_verdict))
            pending_result_indices.append(len(results) - 1)
        else:
            results.append(ClaimResult(claim=claim, verdict=verdict))

    judgement_unavailable = triage_unavailable
    try:
        resolved = await _run_judgement_batches(judgement_sink, provider)
    except Exception as _exc:
        # Fail-safe end-to-end (ADR-068): an unexpected error anywhere in the
        # batching layer must never fail the audit — every pending claim
        # simply keeps its already-placed fail-safe placeholder.
        logger.error("Oracle judgement batching failed — every pending claim stays fail-safe (%s)", type(_exc).__name__)
        clog.debug("Oracle judgement batching failed — every pending claim stays fail-safe", exc_info=True)
        resolved = [(c.unavailable_verdict, True) for c in judgement_sink]
    # ADR-068 cl. 2a text attachment (T-5): an unanswered cross-language line
    # leaves the audit incomplete — "not re-checked" (MD-G13), never clean.
    seam_items_unavailable = 0
    # MD-SG18: the claims whose seam item did not answer; one the statement check then
    # decides is not counted (the call decided it), any other is (MD-G13).
    seam_unanswered: list[tuple[str | None, str]] = []
    for sink_idx, (verdict, unavailable) in enumerate(resolved):
        result_idx = pending_result_indices[sink_idx]
        claim = results[result_idx].claim
        results[result_idx] = ClaimResult(claim=claim, verdict=verdict)
        if unavailable:
            judgement_unavailable += 1
            if judgement_sink[sink_idx].cross_language_text:
                seam_unanswered.append(_seam_item_key(claim))

    # D-6/D-7 (fix round after adv/holds): where a reader places a sentence that
    # names no employer is the placement seam's judgement; it runs on the graded
    # report (a claim already red is not asked). Fail-safe like every seam.
    placement_unavailable = 0
    if letter_data is not None:
        try:
            placement_unavailable = await _resolve_letter_placements(
                results,
                letter_data,
                profile,
                provider,
                dict(
                    index=index,
                    letter_named_ids=letter_named_ids,
                    document_language=document_language,
                    ledger_forms=ledger_forms,
                    form_index=form_index,
                    ledger_backings=backings,
                    scope_steps=scope_steps,
                ),
                unanswered=seam_unanswered,
            )
            judgement_unavailable += placement_unavailable
            placement_unavailable = 0  # MD-SG18: counted per claim below
        except Exception as _exc:
            # MD-G13: the wrong-employer check did not run — incomplete, never clean.
            placement_unavailable = max(placement_unavailable, 1)
            logger.error("Oracle placement seam failed — every claim keeps its verdict (%s)", type(_exc).__name__)
            clog.debug("Oracle placement seam failed — every claim keeps its verdict", exc_info=True)

    # #856 (ADR-101 am. 2026-11-27): a traced figure stays on its own statement's work.
    # Stricter only; an unanswered item makes the audit incomplete (MD-G13).
    from applire.services.figure_placement import resolve_figure_placements
    try:
        results, figure_unavailable = await resolve_figure_placements(
            results, index, profile, provider, letter_data=letter_data)
    except Exception as _exc:
        figure_unavailable = 1
        logger.error("Oracle figure placement failed (%s)", type(_exc).__name__)
    placement_unavailable += figure_unavailable
    judgement_unavailable += figure_unavailable

    # Sorbet WP-Q7 (ruling Q7-1, MD-Q15): the posting's words are not the person's
    # claim — a title the vault never holds (CV, same-language pair) and a posting
    # word for a partly met requirement. Stricter only; read after every arm.
    from applire.services.oracle.posting_words import apply_posting_word_checks

    results = apply_posting_word_checks(
        results,
        profile=profile,
        keyword_ledger=keyword_ledger,
        is_cv=tailored_data is not None,
        same_language=document_language is not None
        and not holds_other_language(index, document_language),
        # MD-Q17 F3: a headline carrying the posting's role title needs a held
        # title EQUAL to it. ``()`` (letters, the external audit) keeps it off.
        posting_titles=posting_titles,
    )

    if placement_profile is not None:
        # ADR-101: the structured fields, compared at their placement (facts only;
        # a raise is the audit's own failure — the seam records it, never a pass).
        from applire.services.claim_placement import field_claim_results

        results = [*results, *field_claim_results(
            tailored_data, placement_profile, document_language,
            frozenset(r.claim.location for r in results),
        )]
    if placement_profile is not None or letter_data is not None:
        # ADR-101 cl. 3e: the delivered CV's summary and the letter's paragraphs,
        # read for a title named at an employer and a language named with a level.
        from applire.services.claim_placement import prose_claim_results

        _raw = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
        results = [*results, *prose_claim_results(
            tailored_data if letter_data is None else None, letter_data,
            _raw if isinstance(_raw, dict) else {}, document_language,
            same_language=document_language is not None and not holds_other_language(index, document_language),
            taken=frozenset(r.claim.location for r in results),
        )]

    # ADR-103 "the call decides" (SG-13, SG-15): the denied-term rule per claim, then
    # one call per remaining statement, held at 3 of 5. Off unless the caller asks
    # (``statement_check``); without a provider the comparisons keep deciding.
    statement_check_unavailable = 0
    if statement_check:
        from applire.services.oracle.statement_check import apply_denied_term_rule, apply_statement_check

        results = apply_denied_term_rule(results, keyword_ledger)
        try:
            results, statement_check_unavailable = await apply_statement_check(
                results, document_kind=document_kind, document_language=document_language,
                profile=profile, provider=provider, tailored_data=tailored_data,
                letter_data=letter_data, keyword_ledger=keyword_ledger,
                job_context=job_context,
            )
        except Exception as _exc:
            # Fail-closed (ADR-103 cl. 7): the check did not run, the audit is incomplete.
            statement_check_unavailable = max(1, len(results))
            logger.error("Oracle statement check failed — the audit is incomplete (%s)", type(_exc).__name__)

    # MD-SG18 (precedent GB-27 / MD-G13): a placement or cross-language text item that
    # did not answer, on a statement the call then DECIDED, leaves nothing unchecked;
    # on any other statement the audit stays incomplete ("not re-checked").
    decided = {_seam_item_key(r.claim) for r in results if _decided_by_the_call(r.verdict)}
    seam_items_unavailable += sum(1 for key in seam_unanswered if key not in decided)

    from applire.services.finding_registry import stamp_truthfulness_model

    # ADR-099 cl. 2 (WP-B): every verdict row carries its delivery class + resolver.
    # A statement the call could not check makes the audit incomplete exactly as an
    # unanswered placement item does (MD-G13 "not re-checked"): same count, same hold.
    report = TruthfulnessReport.from_results(
        document_kind, results, judgement_unavailable=judgement_unavailable,
        placement_unavailable=placement_unavailable + seam_items_unavailable + statement_check_unavailable,
    )
    report.statement_check_unavailable = statement_check_unavailable
    return stamp_truthfulness_model(report)
