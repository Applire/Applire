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

"""
Interview state machine — two nodes (ADR 004, Iteration 14).

Node flow:
    GapDetector → QuestionGenerator → [REST break]
                       ↑___________________________|
                       (loop until all gaps addressed, done-signal, or hard ceiling)

Processing the candidate's answer (extraction + profile merge) is handled by the
reconciliation engine (services/profile/reconcile/), called from
services/session.py::reconcile_interview_turn — not here.

MODE A (Targeted Gap-Fill):
    GapDetector consumes a GapAnalysis — returns C-first, then B gaps.
    QuestionGenerator produces gap-targeted questions.

MODE B (Guided Build):
    GapDetector produces a section build-plan from _VALID_SECTIONS weighted by JD relevance.
    QuestionGenerator produces section-building questions.

State is persisted as JSONB in interview_sessions.state between HTTP calls.
"""

from typing import Any

from applire.models.gap import GapAnalysis
from applire.models.job import JobAnalysis
from applire.constants import (
    INTERVIEW_QUESTION_LANG_REVIEW_MAX_RETRIES,
    INTERVIEW_QUESTION_MAX_TOKENS,
)
from applire.prompts.interview import (
    DENIAL_PROBE_QUESTION_SYSTEM_PROMPT,
    FIELD_GAP_QUESTION_SYSTEM_PROMPT,
    FOLLOW_UP_QUESTION_JSON_SYSTEM_PROMPT,
    FOLLOW_UP_QUESTION_SYSTEM_PROMPT,
    GUIDED_QUESTION_SYSTEM_PROMPT,
    QUESTION_SYSTEM_PROMPT,
    build_denial_probe_question_prompt,
    build_field_gap_question_prompt,
    build_follow_up_question_prompt,
    build_guided_question_prompt,
    build_question_prompt,
    language_name,
    unmentioned_constituents,
    with_language,
)
from applire.prompts.review_question_language import (
    QUESTION_LANGUAGE_REFINEMENT_PROMPT,
    QUESTION_LANGUAGE_REVIEW_SYSTEM_PROMPT,
    build_question_language_refinement_prompt,
    build_question_language_review_prompt,
)
from applire.providers.llm.base import LLMProvider
from applire.providers.llm.debug_log import llm_log_stage
from applire.schemas.session import InterviewState
from applire.services.choice_grounding import (
    build_bridge_openings,
    filter_ungrounded_choices,
    record_offered_choices,
)
from applire.services.interview.scope_question import (
    is_leadership_kind_cluster,
    is_scope_cluster,
    leadership_kind_question,
    is_size_bullet_cluster,
    size_bullet_question,
    is_bullet_replace_cluster,
    bullet_replace_question,
    scope_question,
)
from applire.services.interview.question_position import position_of, record_question_position
from applire.services.interview_quant import detect_unquantified_concepts
from applire.services.reviewer import review_and_refine
from applire.services.profile.decisions import LIST_FIELDS, conflict_shape
from applire.utils.display import format_display_value

# Sections included in a MODE B guided build, in default priority order.
# JD-relevance weighting is applied in gap_detector_mode_b() at session creation.
#
# `professional_summary` is deliberately NOT here (ADR-028 amended 2026-09-08,
# epic #683 / founder ruling 2026-09-06): the summary is the candidate's own
# self-description and a write-once positioning seed (ADR-061 amended the same
# day), so the one interview mode that may ask for it is MODE C, where it is
# the SUBJECT of the session. Mode B is job-driven; a prose answer to one of its
# JD-derived questions is a statement about work the candidate did, and listing
# the section here made the job-driven interview solicit free prose into that
# slot. Mode C is untouched — its question lives in `prompts/interview.py` and
# its gap list comes from `completeness.field_gaps`, which this list does not
# feed.
_MODE_B_CORE_SECTIONS = [
    "work_experience",
    "skills",
    "education",
    "personal_info",
    "languages",
    "certifications",
]

# Sections added to MODE B only when the JD signals relevance
_MODE_B_EXTENDED_SECTIONS = ["publications", "volunteer_activities"]


# ---------------------------------------------------------------------------
# Gap identity — id for the machine, label for the model (#301)
# ---------------------------------------------------------------------------


def resolve_gap_cluster(state: InterviewState, gap_id: str) -> dict:
    """The cluster record behind a ``critical_gaps`` entry.

    ``gap_clusters_by_id`` carries every id the plan can hold — the clustering
    LLM's clusters plus the US163 gate clusters (session.py merges both). MODE B
    sections and MODE C ``field:label`` entries are not clusters and fall
    through to the stub, whose id is already human-readable.
    """
    clusters_by_id = state.get("gap_clusters_by_id") or {}
    cluster = clusters_by_id.get(gap_id)
    if isinstance(cluster, dict) and cluster:
        return cluster
    return {"id": gap_id, "label": gap_id, "gaps": [], "jd_skills": [], "jd_context": ""}


def gap_display_label(state: InterviewState, gap_id: str) -> str:
    """The human-readable name of a gap — the ONLY form that may enter prompt text.

    #301 (charter run #7, 2026-07-27): a ``critical_gaps`` entry is an internal
    identifier. The clustering schema mints it as ``cluster-<kebab-label>``
    (prompts/gap_clustering.py), so the id for *Financial Data Modeling* is
    ``cluster-data-modeling``. session.py interpolated that raw id into the
    retry follow-up's hint while this module resolved the label for the very
    same prompt's ``gap`` line — one prompt, two names for one gap. The
    follow-up prompt commands the model to lead with the hinted domain and to
    name a concrete technology, so it led with ``cluster-``, read it as
    machine-learning clustering, and asked a payments-backend candidate about
    K-means and DBSCAN — a requirement in neither the JD nor the profile.

    One implementation (ADR-066): every prompt-bound rendering of a gap goes
    through here, so an id can never again reach the model as a domain name.
    """
    return str(resolve_gap_cluster(state, gap_id).get("label") or gap_id)


# ---------------------------------------------------------------------------
# Node: GapDetector — MODE A
# ---------------------------------------------------------------------------


def gap_detector(
    gap_analysis: GapAnalysis,
    profile: dict | None = None,
) -> tuple[list[str], dict[str, str], dict]:
    """Return (ordered_cluster_ids, cluster_categories, clusters_by_id).

    Priority order:
      1. Category C clusters — highest value; interview must ask about these
      2. Category B clusters — confirm inferred experience
    WITHIN each category bucket (#259), a cluster holding a JD-hard-requirement
    concept that is keyword-only or unquantified in the vault
    (sufficiency.cluster_needs_priority) is promoted to the front — the
    highest-value question comes first, so a budget cut always lands on a
    lower-value question. The existing C-before-B ordering is a coarser,
    already-load-bearing value signal and is never inverted by this — priority
    only breaks ties within a bucket.
    Reads from gap_analysis.gap_clusters (set by cluster_gaps() in services/gap.py).

    `profile` is optional (default None = no reordering, the exact pre-#259
    behaviour) so every existing caller/test is unaffected; pass the master
    profile dict to opt into the priority reorder.

    Returns:
        cluster_ids: list[str] ordered C-first then B (priority-first within each)
        cluster_categories: dict mapping cluster_id to "B" or "C"
        clusters_by_id: dict mapping cluster_id to the full GapCluster dict
    """
    clusters: list[dict] = list(gap_analysis.gap_clusters or [])
    c_clusters = [c for c in clusters if c.get("category") == "C"]
    b_clusters = [c for c in clusters if c.get("category") == "B"]

    if profile is not None:
        keyword_ledger = getattr(gap_analysis, "keyword_ledger", None)
        c_clusters = _prioritize_clusters(c_clusters, profile, keyword_ledger)
        b_clusters = _prioritize_clusters(b_clusters, profile, keyword_ledger)

    # ADR-069 cl. 3 amended 2026-11-14 (WP-Q2 a): a scope cluster — the posting's
    # quantified headline bar — leads its bucket (stable: never reorders others).
    c_clusters = sorted(c_clusters, key=lambda c: 0 if is_scope_cluster(c) else 1)
    b_clusters = sorted(b_clusters, key=lambda c: 0 if is_scope_cluster(c) else 1)
    ordered = c_clusters + b_clusters

    cluster_ids = [c["id"] for c in ordered]
    categories = {c["id"]: c["category"] for c in ordered}
    by_id = {c["id"]: c for c in ordered}
    return cluster_ids, categories, by_id


def _prioritize_clusters(
    clusters: list[dict],
    profile: dict,
    keyword_ledger: list[dict] | None,
) -> list[dict]:
    """Stable-sort `clusters` so any cluster needing priority (#259) leads —
    ties (same priority) keep their original relative order, so this only
    ever promotes, never shuffles unrelated clusters."""
    from applire.services.interview.sufficiency import cluster_needs_priority

    return sorted(
        clusters,
        key=lambda c: 0 if cluster_needs_priority(c, profile, keyword_ledger) else 1,
    )


def filter_answered_concepts(
    cluster_ids: list[str],
    cluster_categories: dict[str, str],
    clusters_by_id: dict[str, dict],
    keyword_ledger: list[dict] | None,
) -> tuple[list[str], dict[str, str], dict[str, dict]]:
    """Narrow ``gap_detector``'s output to concepts the ledger does NOT
    already show ``status == "direct"`` for (#273/#274/#284, PO reframing
    2026-07-26).

    ``gap_analysis.gap_clusters`` is a clustering-LLM SNAPSHOT
    (``services/gap.py::cluster_gaps()``) taken once and never recomputed
    when the ledger is later upgraded — through this session's own #188
    write path, ``submit_claims`` (agent_bridge.py), or
    the new-evidence judgement run at session start — so a
    cluster can go on naming a concept the ledger has since moved to
    "direct". Run-6 ground truth: ``cluster-technical-leadership``'s five
    concepts were ALL already ``status: "direct"`` in the SAME
    ``GapAnalysis`` row the interview loaded (``category_a`` already listed
    them) — the clustering snapshot alone was stale; three questions were
    still burned drilling it.

    Scope is deliberately ``status == "direct"`` only — a "partial" concept
    stays exactly as askable as it is today (asking may firm it into
    "direct"; that is legitimate interview work, not the bug). A concept
    with NO matching ledger entry is left in place (fail-open: absence of
    ledger information is never read as "already answered").

    A cluster whose concepts are ALL now "direct" is dropped entirely; a
    cluster with a MIX keeps only its still-open concepts (label/category/
    jd_context/jd_skills pass through unchanged — never invents a narrower
    framing). Gate clusters (US163) are never passed through this function
    — they are prepended by the caller and are mandatory regardless of the
    JD-derived ledger.

    Deterministic, no LLM call. Pure; tolerant of ``None``/empty.
    """
    if not keyword_ledger:
        return cluster_ids, cluster_categories, clusters_by_id

    from applire.services.keyword_ledger import _matches, _norm

    entries = [
        (_norm(e.get("concept", "")), e.get("status"))
        for e in keyword_ledger
        if _norm(e.get("concept", ""))
    ]
    if not any(status == "direct" for _, status in entries):
        return cluster_ids, cluster_categories, clusters_by_id

    def _already_direct(concept: str) -> bool:
        """True only when EVERY ledger entry matching ``concept`` is "direct".

        ``_matches`` is bidirectional substring, so a broad concept matches
        every narrower phrase containing it ("Python" matches "5+ years Python
        experience"). Consulting the direct set alone therefore dropped
        concepts the ledger itself still called ``gap`` — a depth/duration
        requirement is NOT satisfied by presence of the bare token (#207
        over-fire family; pinned from mock-stack PQ ground truth 2026-07-26,
        where ``Python -> direct`` silently killed
        ``5+ years Python experience -> gap``).

        So a non-direct match VETOES: the narrower entry's own status is
        authoritative over any broader entry that merely contains it. With no
        match at all we still fail open (absence of ledger information is
        never read as "already answered").
        """
        cn = _norm(concept)
        if not cn:
            return False
        matched = [status for norm, status in entries if _matches(cn, norm)]
        return bool(matched) and all(status == "direct" for status in matched)

    new_ids: list[str] = []
    new_categories: dict[str, str] = {}
    new_by_id: dict[str, dict] = {}
    for cid in cluster_ids:
        cluster = clusters_by_id[cid]
        gaps = cluster.get("gaps") or []
        remaining = [g for g in gaps if not _already_direct(g)]
        if not remaining:
            continue  # every concept in this cluster is already answered
        if len(remaining) != len(gaps):
            cluster = {**cluster, "gaps": remaining}
        new_ids.append(cid)
        new_categories[cid] = cluster_categories[cid]
        new_by_id[cid] = cluster
    return new_ids, new_categories, new_by_id


# ---------------------------------------------------------------------------
# Node: GapDetector — MODE B
# ---------------------------------------------------------------------------


def gap_detector_mode_b(job_analysis: JobAnalysis) -> list[str]:
    """Return ordered section names for a MODE B guided build.

    Starts from _MODE_B_CORE_SECTIONS and promotes sections that are
    directly signalled by the JD (certifications, publications, languages).

    Returns:
        sections: ordered list of _VALID_SECTIONS keys to ask about
    """
    sections = list(_MODE_B_CORE_SECTIONS)

    jd_text = " ".join(
        (job_analysis.required_skills or [])
        + (job_analysis.nice_to_have_skills or [])
        + [job_analysis.role_title or ""]
    ).lower()

    # Promote certifications if JD mentions cert keywords
    cert_signals = {"certif", "zertif", "pmp", "aws certified", "azure certified", "cissp"}
    if any(sig in jd_text for sig in cert_signals) and "certifications" not in sections[:3]:
        sections.remove("certifications")
        sections.insert(2, "certifications")

    # Add extended sections if JD signals academic/research context
    research_signals = {"phd", "doktor", "publikation", "publication", "research", "forschung"}
    if any(sig in jd_text for sig in research_signals):
        sections.append("publications")

    # Add volunteer only for nonprofit/social-impact roles
    social_signals = {"ngo", "nonprofit", "gemeinnützig", "ehrenamt", "volunteer"}
    if any(sig in jd_text for sig in social_signals):
        sections.append("volunteer_activities")

    return sections


# ---------------------------------------------------------------------------
# Node: QuestionGenerator
# ---------------------------------------------------------------------------


def _find_work_entry(profile: dict, label: str) -> dict | None:
    """Find the work entry whose '<role> @ <company>' label matches (case-insensitive)."""
    for entry in profile.get("work_experience") or []:
        role = (entry.get("role") or entry.get("title") or "").strip()
        company = (entry.get("company") or "").strip()
        if f"{role} @ {company}".strip(" @").lower() == label.lower():
            return entry
    return None


async def _review_question_language(
    draft: dict, lang: str, provider: LLMProvider
) -> dict:
    """Verify the drafted question/choices are in `lang`; regenerate on mismatch.

    Reuses the ADR-021 review_and_refine loop. Never raises; returns the last
    draft on retry exhaustion. No-op when the retry budget is 0.
    """
    if INTERVIEW_QUESTION_LANG_REVIEW_MAX_RETRIES <= 0:
        return draft
    lang_name = language_name(lang)
    return await review_and_refine(
        source=lang_name,
        draft=draft,
        generator_prompt_fn=build_question_language_refinement_prompt,
        generator_system=QUESTION_LANGUAGE_REFINEMENT_PROMPT,
        reviewer_prompt_fn=build_question_language_review_prompt,
        reviewer_system=QUESTION_LANGUAGE_REVIEW_SYSTEM_PROMPT,
        provider=provider,
        max_retries=INTERVIEW_QUESTION_LANG_REVIEW_MAX_RETRIES,
        generator_max_tokens=INTERVIEW_QUESTION_MAX_TOKENS,
        chain_id="interview_question",
        disable_thinking=True,  # chrome generation — keep budget on the answer (F-B)
    )


_VALID_CHOICE_LEVELS = {"direct", "partial", "denial"}


def _carry_levels_by_index(pre_review_choices: Any, reviewed_choices: Any) -> Any:
    """Deterministic FILL-IN (never an override) for a choice's "level" tag
    surviving the language-review/refinement pass (ADR-062 fix follow-up,
    2026-07-29; F1 fix, 2026-07-29).

    ``_review_question_language`` above runs a full LLM refinement loop; its
    ONLY guarantee that a choice's "level" field survives unchanged is prompt
    instruction ("preserve each choice's level verbatim"). If the reviewer
    drops, translates, or renames the field, every honest denial choice
    silently starts being filtered out again by ``filter_ungrounded_choices``
    (which falls back to the full grounding check for an unrecognised/missing
    level) — the EXACT bug this branch fixed, reintroduced one prompt drift
    away.

    BUT: the "do not reorder choices" guarantee lives in the SAME prompt
    sentence as "preserve level verbatim". A model that ignores one plausibly
    ignores the other. Carrying a level over BY INDEX UNCONDITIONALLY — even
    when the reviewed choice already has its own valid level — trades a
    fail-safe defect (an unrecognised level merely over-drops, via the full
    grounding check) for a fail-UNSAFE one (a reordered choice's correct
    level gets silently overwritten with the WRONG level, e.g. a fabricated
    claim inheriting "denial" and becoming grounding-exempt while an honest
    denial inherits "direct" and gets deleted). Never trade fail-safe for
    fail-unsafe.

    So: only FILL IN a level when the reviewed choice's own level is missing
    or unrecognised. A reviewed choice that already carries a valid level is
    never touched — it rode with its own text and is trusted. When the
    reviewed draft has a different NUMBER of choices than the pre-review
    draft, positional mapping isn't safe at all (the reviewer dropped or
    added a choice) — fall back to the reviewed output exactly as before.

    ``denied_terms`` (#451, ADR-064 amended 2026-08-06) gets the SAME
    fill-in-only carry, at introduction time rather than after the
    regression: the language-refinement prompt's output schema is exactly the
    drift point that already cost ``level`` its F1 bug, and a dropped
    ``denied_terms`` silently reverts an honest partial chip to the full
    grounding pipeline — issue #451 reintroduced, intermittently, whenever
    the language loop fires. Same fail-safe asymmetry: a missing list is only
    ever FILLED IN from the same index (losing it over-drops, the safe
    direction); a reviewed choice carrying its own list is trusted.
    """
    if not isinstance(reviewed_choices, list) or not isinstance(pre_review_choices, list):
        return reviewed_choices
    if len(reviewed_choices) != len(pre_review_choices):
        return reviewed_choices

    carried: list = []
    for reviewed, pre in zip(reviewed_choices, pre_review_choices):
        pre_level = pre.get("level") if isinstance(pre, dict) else None
        pre_denied = pre.get("denied_terms") if isinstance(pre, dict) else None
        # UAT-2b (2026-11-08): the button label rides the same fill-in-only
        # carry. A dropped ``ask`` is filled from the same index (the draft was
        # already written in the UI language); a reviewed ``ask`` is trusted.
        pre_ask = pre.get("ask") if isinstance(pre, dict) else None
        pre_ask = pre_ask if isinstance(pre_ask, str) and pre_ask.strip() else None

        if isinstance(reviewed, dict):
            needs_level = reviewed.get("level") not in _VALID_CHOICE_LEVELS and pre_level is not None
            needs_denied = not isinstance(reviewed.get("denied_terms"), list) and isinstance(pre_denied, list)
            own_ask = reviewed.get("ask")
            needs_ask = not (isinstance(own_ask, str) and own_ask.strip()) and pre_ask is not None
            # MD-Q7 F5: a bridge's named concept + anchor ride the same
            # fill-in-only carry (missing = the bridge is dropped, the safe side).
            bridge_fill = {
                k: pre.get(k) for k in ("anchor", "concept")
                if isinstance(pre, dict) and isinstance(pre.get(k), str)
                and not isinstance(reviewed.get(k), str)
            }
            if not needs_level and not needs_denied and not needs_ask and not bridge_fill:
                carried.append(reviewed)  # everything rode with its own text — trust it
                continue
            merged = dict(reviewed)
            if needs_level:
                merged["level"] = pre_level
            if needs_denied:
                merged["denied_terms"] = pre_denied
            if needs_ask:
                merged["ask"] = pre_ask
            merged.update(bridge_fill)
            carried.append(merged)
        elif pre_level is not None or isinstance(pre_denied, list) or pre_ask is not None:
            # Reviewed choice came back as a bare string (schema drift) —
            # reattach the pre-review metadata at this position rather than
            # letting it fall back to the unrecognised-level safe default.
            rebuilt: dict = {"text": reviewed}
            if pre_level is not None:
                rebuilt["level"] = pre_level
            if isinstance(pre_denied, list):
                rebuilt["denied_terms"] = pre_denied
            if pre_ask is not None:
                rebuilt["ask"] = pre_ask
            for k in ("anchor", "concept"):
                if isinstance(pre, dict) and isinstance(pre.get(k), str):
                    rebuilt[k] = pre[k]
            carried.append(rebuilt)
        else:
            carried.append(reviewed)  # nothing to carry — leave as reviewed produced it
    return carried


async def question_generator_with_profile(
    state: InterviewState,
    profile: dict,
    provider: LLMProvider,
    gap_category: str | None = None,
    job_context: dict | None = None,
    follow_up_hint: str | None = None,
    lang: str = "en",
    denial_probe: bool = False,
    prior_exchanges: list[dict] | None = None,
    follow_up_focus: list[str] | None = None,
    retry_focus: list[str] | None = None,
    recorded_denials: list[str] | None = None,
) -> dict:
    """Generate the next question based on mode and context.

    Returns:
        {"question": str, "choices": list[str] | None}

    MODE A: cluster-aware question with potential choices (uses aparse_json)
    MODE B: section-building question (uses acomplete, choices always None)
    Follow-up ("more specific" retry): lateral-probe question (uses acomplete,
    choices always None)
    Follow-up (ADR-064 denial transfer probe, ``denial_probe=True``, M8
    finding-fix): lateral-probe question WITH choices, under the SAME
    coverage/truthfulness rules and ``filter_ungrounded_choices`` guard as
    MODE A (uses aparse_json)

    prior_exchanges (ADR-089 clause 6): earlier ``{"question", "answer"}``
    pairs on the current MODE A cluster from OTHER sessions, read by the caller
    from the transcripts the cluster's ``outcome.session_ids`` references (never
    stored beside the cluster). They reach the MODE A prompt as its input view
    together with the rule that the question asks about what they left open
    and that no choice restates them.

    follow_up_focus (ADR-089 clause 2): the cluster's members the candidate's
    last answer left OPEN — the partial-coverage follow-up. Routed through the
    MODE A prompt (never the "be more specific" retry prompt, whose
    adjacent-domain framing is the opposite of asking about a named
    requirement), so the follow-up keeps the MODE A choice rules and the
    ``filter_ungrounded_choices`` guard.

    retry_focus (ruling M-1c, ADR-089 amended 2026-09-26): with a
    ``follow_up_hint`` (the "be more specific" no-change retry), the cluster's
    members a LITERAL read leaves open. The retry then also judges which of
    them the answer covered in other words — same rule and same output keys
    (``covered_by_answer``, ``follow_up_remaining``) as ``follow_up_focus`` —
    and returns an empty question when nothing is left.

    US265 — the quantification nudge rides a cluster's OPENING question only:
    it is never computed for a follow-up focus, nor for a cluster whose record
    shows it was asked before (``outcome.asked > 0`` — its opening question
    already carried it, in whatever door asked it first).
    """
    out = await _question_generator_with_profile(
        state, profile, provider, gap_category=gap_category, job_context=job_context,
        follow_up_hint=follow_up_hint, lang=lang, denial_probe=denial_probe,
        prior_exchanges=prior_exchanges, follow_up_focus=follow_up_focus,
        retry_focus=retry_focus, recorded_denials=recorded_denials,
    )
    # TF-9 — the position a question targets is bound to its text in the
    # session state (``question_position``); every door reads it back from
    # there, so a question about one position always shows that position.
    if isinstance(out, dict):
        record_question_position(state, out.get("question"), out.get("position"))
    return out


async def _question_generator_with_profile(
    state: InterviewState,
    profile: dict,
    provider: LLMProvider,
    gap_category: str | None = None,
    job_context: dict | None = None,
    follow_up_hint: str | None = None,
    lang: str = "en",
    denial_probe: bool = False,
    prior_exchanges: list[dict] | None = None,
    follow_up_focus: list[str] | None = None,
    retry_focus: list[str] | None = None,
    recorded_denials: list[str] | None = None,
) -> dict:
    """The body of :func:`question_generator_with_profile`."""
    mode = state.get("mode", "targeted")

    # ADR-069 cl. 3 amended 2026-11-14 (WP-Q2 a): a scope cluster's question is
    # built from its ledger facts — the posting's figure and what the profile
    # holds — never drafted, never with chips. The session never follows up on it.
    if mode == "targeted" and not follow_up_hint and not follow_up_focus and not denial_probe:
        gaps = state.get("critical_gaps") or []
        idx = state.get("current_gap_index", 0)
        if isinstance(idx, int) and 0 <= idx < len(gaps):
            current = resolve_gap_cluster(state, gaps[idx])
            if is_scope_cluster(current):
                return scope_question(current, lang, profile or None)
            if is_leadership_kind_cluster(current):
                return leadership_kind_question(current, lang, profile or None)
            if is_size_bullet_cluster(current):
                return size_bullet_question(current, lang, profile or None)
            if is_bullet_replace_cluster(current):
                return bullet_replace_question(current, lang, profile or None)

    if follow_up_hint:
        cluster_id = state["critical_gaps"][state["current_gap_index"]]
        cluster = resolve_gap_cluster(state, cluster_id)
        gap_label = gap_display_label(state, cluster_id)

        if denial_probe:
            # M8 finding-fix (2026-07-29) — the ADR-064 transfer probe drafts
            # choices under the SAME rules/schema as MODE A, so the branch's
            # own coverage rule (and filter_ungrounded_choices) reaches the
            # ONE question where partial-versus-denial is the entire point.
            # The "more specific" retry follow-up below is UNCHANGED.
            with llm_log_stage("interview_draft"):
                data: dict = await provider.aparse_json(
                    build_denial_probe_question_prompt(
                        gap_label,
                        follow_up_hint,
                        profile,
                        state["messages"],
                        gap_category=gap_category,
                    ),
                    system=with_language(DENIAL_PROBE_QUESTION_SYSTEM_PROMPT, lang),
                    temperature=0.4,
                    max_tokens=INTERVIEW_QUESTION_MAX_TOKENS,
                    disable_thinking=True,  # chrome generation (F-B); best-effort (#179)
                )
            question = str(data.get("question", "")).strip()
            raw_choices = data.get("choices")
            draft = {
                "question": question,
                "choices": raw_choices if isinstance(raw_choices, list) and raw_choices else None,
            }
            reviewed = await _review_question_language(draft, lang, provider)
            # Deterministic backstop (M8 finding-fix): never trust the
            # reviewed output's own "level" tags when a positional carry-over
            # from the pre-review draft is safe (see _carry_levels_by_index).
            reviewed["choices"] = _carry_levels_by_index(draft.get("choices"), reviewed.get("choices"))
            rc = reviewed.get("choices")
            reviewed["choices"] = rc if isinstance(rc, list) and rc else None
            # Same code-level truthfulness guarantee as MODE A (#110/ADR-062) —
            # a chip that asserts an un-evidenced JD/cluster term, or
            # misattributes one to the wrong employer, never reaches the user.
            # MD-Q7 F5 — a bridge's text is built by code from its named
            # concept + anchor; a bridge without both is dropped.
            drafted_choices = build_bridge_openings(reviewed["choices"], cluster, profile, lang)
            reviewed["choices"] = filter_ungrounded_choices(
                drafted_choices, cluster, profile, gap_category
            )
            # G-3 (ADR-064 amended 2026-11-04) — same fact as MODE A below; the
            # probe names no literal-check list (UAT-2c: plain lead-in).
            record_offered_choices(state, drafted_choices, reviewed["choices"], unmentioned=[])
            reviewed["question"] = str(reviewed.get("question", "")).strip()
            return reviewed

        if retry_focus:
            # Ruling M-1c: the retry judges what the answer covered in other
            # words, in the same call — JSON instead of bare text.
            with llm_log_stage("interview_draft"):
                data = await provider.aparse_json(
                    build_follow_up_question_prompt(
                        gap_label,
                        follow_up_hint,
                        profile,
                        state["messages"],
                        gap_category=gap_category,
                        retry_focus=retry_focus,
                    ),
                    system=with_language(FOLLOW_UP_QUESTION_JSON_SYSTEM_PROMPT, lang),
                    temperature=0.4,
                    max_tokens=INTERVIEW_QUESTION_MAX_TOKENS,
                    disable_thinking=True,  # chrome generation (F-B)
                )
            covered, remaining = split_follow_up_focus(retry_focus, data.get("covered_by_answer"))
            split = {"covered_by_answer": covered, "follow_up_remaining": remaining}
            question = str(data.get("question", "")).strip()
            if not remaining or not question:
                return {"question": "", "choices": None, **split}
            reviewed = await _review_question_language(
                {"question": question, "choices": None}, lang, provider
            )
            return {**reviewed, **split}
        with llm_log_stage("interview_draft"):
            text = await provider.acomplete(
                build_follow_up_question_prompt(
                    gap_label,
                    follow_up_hint,
                    profile,
                    state["messages"],
                    gap_category=gap_category,
                ),
                system=with_language(FOLLOW_UP_QUESTION_SYSTEM_PROMPT, lang),
                temperature=0.4,
                max_tokens=INTERVIEW_QUESTION_MAX_TOKENS,
                disable_thinking=True,  # chrome generation (F-B)
            )
        draft = {"question": text.strip(), "choices": None}
        return await _review_question_language(draft, lang, provider)

    if state.get("mode") == "profile_enrich" and not follow_up_hint:
        gap = state["critical_gaps"][state["current_gap_index"]]
        field, _, label = gap.partition(":")
        field, label = field.strip(), label.strip()
        entry = _find_work_entry(profile, label)
        if field != "professional_summary" and entry is not None:
            with llm_log_stage("interview_draft"):
                text = await provider.acomplete(
                    build_field_gap_question_prompt(field, entry, state["messages"]),
                    # MODE C's OWN system prompt since 2026-09-13 (ruling M5.5.1,
                    # #675 line 32). It ran under MODE B's, which tells the model
                    # the candidate is building a profile "from scratch", has "no
                    # existing CV to fall back on", and is being asked about a
                    # "section" — three statements MODE C's own user prompt
                    # contradicts on every call. Blind-scored gain, 5 field gaps
                    # x n=2 per arm: precision 4.00 -> 5.00, length 2.60 -> 4.50,
                    # altitude 4.30 -> 5.00; "asks the candidate to restate what
                    # the profile already holds" 3/10 -> 0/10 (see the prompt's
                    # own docstring for the per-field table).
                    system=with_language(FIELD_GAP_QUESTION_SYSTEM_PROMPT, lang),
                    temperature=0.4,
                    max_tokens=INTERVIEW_QUESTION_MAX_TOKENS,
                    disable_thinking=True,  # chrome generation (F-B)
                )
            draft = {"question": text.strip(), "choices": None}
            reviewed = await _review_question_language(draft, lang, provider)
            # TF-9 — the position is set by code from the entry the prompt was
            # anchored on, never read from the model's wording.
            return {**reviewed, "position": position_of(profile, entry.get("id"),
                                                        company=entry.get("company"),
                                                        role=entry.get("role") or entry.get("title"))}
        # professional_summary or unmatched label → fall through to existing path

    if mode == "guided":
        section = state["critical_gaps"][state["current_gap_index"]]
        with llm_log_stage("interview_draft"):
            text = await provider.acomplete(
                build_guided_question_prompt(
                    section,
                    job_context or {},
                    state["messages"],
                ),
                system=with_language(GUIDED_QUESTION_SYSTEM_PROMPT, lang),
                temperature=0.4,
                max_tokens=INTERVIEW_QUESTION_MAX_TOKENS,
                disable_thinking=True,  # chrome generation (F-B)
            )
        draft = {"question": text.strip(), "choices": None}
        return await _review_question_language(draft, lang, provider)

    # MODE A: cluster-aware question with potential choices
    cluster_id = state["critical_gaps"][state["current_gap_index"]]
    clusters_by_id = state.get("gap_clusters_by_id") or {}
    cluster = clusters_by_id.get(
        cluster_id,
        {"id": cluster_id, "label": cluster_id, "gaps": [], "jd_skills": [], "jd_context": ""},
    )

    # US265 — deterministic, pure detector; empty result is a silent no-op
    # (build_question_prompt appends nothing when quant_concepts is falsy).
    # ADR-089: a cluster's OPENING question only — never a follow-up focus, never
    # a cluster its record shows was already asked (by any door).
    asked_before = int(((cluster.get("outcome") or {}).get("asked")) or 0) > 0
    quant_concepts = (
        [] if (follow_up_focus or asked_before) else detect_unquantified_concepts(cluster, profile)
    )
    prompt_extras: dict = {}
    if prior_exchanges:
        prompt_extras["prior_exchanges"] = prior_exchanges
    if follow_up_focus:
        prompt_extras["follow_up_focus"] = follow_up_focus
        if recorded_denials:
            prompt_extras["recorded_denials"] = list(recorded_denials)
    with llm_log_stage("interview_draft"):
        data: dict = await provider.aparse_json(
            build_question_prompt(
                cluster, profile, state["messages"],
                gap_category=gap_category,
                quant_concepts=quant_concepts,
                **prompt_extras,
            ),
            system=with_language(QUESTION_SYSTEM_PROMPT, lang),
            temperature=0.4,
            max_tokens=INTERVIEW_QUESTION_MAX_TOKENS,
            disable_thinking=True,  # chrome generation (F-B); best-effort (#179)
        )
    question = str(data.get("question", "")).strip()
    raw_choices = data.get("choices")
    follow_up_split: dict = {}
    if follow_up_focus:
        covered, remaining = split_follow_up_focus(follow_up_focus, data.get("covered_by_answer"))
        follow_up_split = {"covered_by_answer": covered, "follow_up_remaining": remaining}
        if not remaining or not question:
            # Ruling M-1: nothing left to ask — the caller asks no follow-up.
            # Returned before the language review, which would spend a call
            # on a question nobody sees.
            return {"question": "", "choices": None, **follow_up_split}
    draft = {"question": question, "choices": raw_choices if isinstance(raw_choices, list) and raw_choices else None}
    reviewed = await _review_question_language(draft, lang, provider)
    # Deterministic backstop (M8 finding-fix, 2026-07-29): never trust the
    # reviewed output's own "level" tags when a positional carry-over from
    # the pre-review draft is safe (see _carry_levels_by_index).
    reviewed["choices"] = _carry_levels_by_index(draft.get("choices"), reviewed.get("choices"))
    rc = reviewed.get("choices")
    reviewed["choices"] = rc if isinstance(rc, list) and rc else None
    # #110 (blind PQ F5): the code-level truthfulness guarantee — a chip that
    # asserts an un-evidenced JD/cluster term never reaches the user, no matter
    # what the prompt produced. Denial-level chips pass (ADR-062 fix,
    # 2026-07-29): the prompt now asks the model to tag each choice's own
    # "level" ({"text": ..., "level": "direct"|"partial"|"denial"}) instead of
    # choice_grounding.py guessing it from a phrase-marker list. This call
    # also flattens back to list[str] — the API contract in
    # schemas/session.py (choices: list[str] | None) is unchanged.
    # MD-Q7 F5 — the bridge opening is code's words, never the model's.
    drafted_choices = build_bridge_openings(reviewed["choices"], cluster, profile, lang)
    reviewed["choices"] = filter_ungrounded_choices(
        drafted_choices, cluster, profile, gap_category
    )
    # G-3 (ADR-064 amended 2026-11-04): the delivered choices' own `level` and
    # `denied_terms` ("named WITHOUT claiming") are flattened away above, but
    # the turn that answers this question needs them — a clicked "…, aber zu X
    # steht in meinem Profil noch nichts" must reach the reconciler as what it
    # is. Kept in the session state as a fact (`offered_choice_terms`); the
    # API contract (`choices: list[str]`) is unchanged.
    # UAT-2c (founder 2026-11-08): the lead-in above the chips names the
    # producer's own literal list — the open constituents with no word-for-word
    # mention, exactly what the prompt was told — so "keine direkte Nennung"
    # is true by construction. A B confirmation names none (plain lead-in).
    unmentioned = (
        [] if gap_category == "B"
        else unmentioned_constituents(cluster, profile, follow_up_focus)
    )
    record_offered_choices(state, drafted_choices, reviewed["choices"], unmentioned=unmentioned)
    reviewed["question"] = str(reviewed.get("question", "")).strip()
    reviewed.update(follow_up_split)
    return reviewed


def split_follow_up_focus(
    follow_up_focus: list[str], covered_by_answer: Any
) -> tuple[list[str], list[str]]:
    """Ruling M-1 (ADR-089 amended 2026-09-25) — split a partial-coverage
    follow-up's focus into ``(covered, remaining)`` by the drafting model's
    ``covered_by_answer``.

    ADR-062 clause 6: the JUDGEMENT ("did the answer cover X in other words?")
    is the model's; this function computes only FACTS about its output — which
    returned names are focus members (normalised match, the ledger's ``_norm``),
    in focus order. A name outside the focus is ignored, and anything that is
    not a list of strings reads as ``[]`` — the literal focus unchanged, which
    is the behaviour before the ruling. The split decides only what is ASKED
    next; it never reaches the per-gap record (coverage stays strict).
    """
    from applire.services.keyword_ledger import _norm

    returned: set[str] = set()
    if isinstance(covered_by_answer, list):
        for name in covered_by_answer:
            if isinstance(name, str) and _norm(name):
                returned.add(_norm(name))
    covered = [m for m in follow_up_focus if _norm(str(m)) in returned]
    remaining = [m for m in follow_up_focus if m not in covered]
    return covered, remaining


# ---------------------------------------------------------------------------
# Node: GapDetector — MODE C (Profile Enrich)
# ---------------------------------------------------------------------------


def gap_detector_mode_c(
    profile: dict,
    scope: str | None = None,
) -> list[str]:
    """Ordered MODE C completeness gaps. Delegates to the unified completeness
    model (US179) so the score and this list derive from one source (ADR-041)."""
    from applire.services.profile.completeness import field_gaps
    return field_gaps(profile, scope=scope)


# ---------------------------------------------------------------------------
# US163 (E033 / ADR-041 amended) — deferred integrity gate as a blocking question
# ---------------------------------------------------------------------------
#
# A parked US167 gate (not-a-CV / name divergence) is the ONLY non-job-relevant
# forcing left in the interview. It is injected ahead of every JD gap as a
# mandatory pseudo-gap so the user can never tailor a CV from a profile whose
# origin they never confirmed. The prompt is deterministic (no LLM) — the system
# only asks the user to decide; it never decides identity itself.

import re

GATE_CATEGORY = "GATE"
_GATE_PREFIX = "gate:"

# Deterministic confirm copy, bilingual (ADR-038). Mirrors the US167 dialog text.
_GATE_COPY = {
    "en": {
        "name_divergence": (
            "Before we tailor your CV: a parked upload is for '{cv}', but your "
            "profile is '{account}'. Is that CV yours and should we add it?"
        ),
        "not_a_cv": (
            "Before we tailor your CV: a parked upload doesn't look like a CV. "
            "Add it to your profile anyway?"
        ),
        # Founder ruling V-2 = C (783:L41) — the extraction review could not run.
        "review_not_run": (
            "Before we tailor your CV: we read a parked upload, but the automatic "
            "check of what we took from it could not run, so nothing was added yet. "
            "Add it to your profile anyway? Look over the imported entries afterwards."
        ),
        "merge": "Yes — it's mine, add it",
        "discard": "No — discard it",
    },
    "de": {
        "name_divergence": (
            "Bevor wir deinen Lebenslauf anpassen: Ein zurückgestellter Upload "
            "lautet auf '{cv}', dein Profil aber auf '{account}'. Gehört dieser "
            "Lebenslauf dir und sollen wir ihn übernehmen?"
        ),
        "not_a_cv": (
            "Bevor wir deinen Lebenslauf anpassen: Ein zurückgestellter Upload "
            "sieht nicht wie ein Lebenslauf aus. Trotzdem zum Profil hinzufügen?"
        ),
        "review_not_run": (
            "Bevor wir deinen Lebenslauf anpassen: Wir haben einen zurückgestellten "
            "Upload gelesen, aber die automatische Prüfung der übernommenen Daten "
            "konnte nicht laufen, deshalb wurde noch nichts hinzugefügt. Trotzdem "
            "zum Profil hinzufügen? Sieh dir die Einträge danach durch."
        ),
        "merge": "Ja — er ist meiner, übernehmen",
        "discard": "Nein — verwerfen",
    },
}

# Answer interpretation. Possessive words are deliberately excluded so that a
# negation like "nein, der ist nicht meiner" resolves to discard, not ambiguity.
_MERGE_WORDS = frozenset({
    "yes", "yep", "yeah", "sure", "merge", "keep", "add", "anyway", "correct",
    "ja", "jap", "übernehmen", "uebernehmen", "behalten", "hinzufügen",
    "hinzufuegen", "richtig", "stimmt", "trotzdem",
})
_DISCARD_WORDS = frozenset({
    "no", "nope", "discard", "drop", "delete", "remove", "wrong",
    "nein", "verwerfen", "löschen", "loeschen", "entfernen", "falsch",
})


def is_gate_cluster(cluster_id: str) -> bool:
    """True if a critical-gaps entry is a deferred-gate pseudo-gap (US163)."""
    return isinstance(cluster_id, str) and cluster_id.startswith(_GATE_PREFIX)


def gate_question(
    gate: str,
    account_name: str | None,
    cv_name: str | None,
    lang: str = "en",
) -> dict:
    """Deterministic (no-LLM) confirm prompt + two safe choices for a held gate."""
    copy = _GATE_COPY.get(lang, _GATE_COPY["en"])
    template = copy.get(gate, copy["name_divergence"])
    question = template.format(cv=cv_name or "—", account=account_name or "—")
    return {"question": question, "choices": [copy["merge"], copy["discard"]]}


def build_gate_clusters(
    gates: list[dict],
    lang: str = "en",
) -> tuple[list[str], dict, dict]:
    """Turn open parked gates into gate-first pseudo-clusters.

    ``gates`` items: ``{upload_id, gate, account_name, cv_name}``. Returns the
    same ``(cluster_ids, categories, clusters_by_id)`` shape the GapDetector
    yields, so the gate ids can be prepended to ``critical_gaps`` directly.
    """
    cluster_ids: list[str] = []
    categories: dict[str, str] = {}
    by_id: dict[str, dict] = {}
    for g in gates:
        cid = f"{_GATE_PREFIX}{g['upload_id']}"
        q = gate_question(g["gate"], g.get("account_name"), g.get("cv_name"), lang)
        cluster_ids.append(cid)
        categories[cid] = GATE_CATEGORY
        by_id[cid] = {
            "id": cid,
            "kind": "gate",
            "gate": g["gate"],
            "upload_id": str(g["upload_id"]),
            "account_name": g.get("account_name"),
            "cv_name": g.get("cv_name"),
            "label": q["question"],
            "question": q["question"],
            "choices": q["choices"],
        }
    return cluster_ids, categories, by_id


def interpret_gate_answer(answer: str) -> str:
    """Map a free-text / choice answer to ``"merge" | "discard" | "unclear"``.

    Conservative: a mixed or empty answer is ``"unclear"`` so the caller re-asks
    rather than guessing — the safe default is never to merge unconfirmed data.
    """
    tokens = set(re.findall(r"\w+", (answer or "").casefold()))
    merge = bool(tokens & _MERGE_WORDS)
    discard = bool(tokens & _DISCARD_WORDS)
    if merge and not discard:
        return "merge"
    if discard and not merge:
        return "discard"
    return "unclear"


# ---------------------------------------------------------------------------
# US165 (E033 / ADR-041) — a pending Tier-2 conflict as a profile-review question
# ---------------------------------------------------------------------------
#
# In the standalone profile-review interview (no JD), each unresolved ADR-013
# ``Conflict`` becomes a deterministic two-choice question: keep the value the
# profile already holds, or adopt the value an import proposed. The prompt is
# generated without the LLM — the system surfaces both values and asks the user
# to choose; it never decides a factual correction itself. The chosen side is
# applied through ``resolve_conflict`` (manual_edit EnrichmentRecord).

CONFLICT_CATEGORY = "CONFLICT"
_CONFLICT_PREFIX = "conflict:"

# #685 — three defects in one template, all founder-observed on a real install
# (2026-09-06): it showed the RAW KEY ("professional_summary.en"), it said "an
# import suggested" whatever the source actually was, and it interpolated the
# values in full, so a ~1,200-character self-description shipped inside a
# question AND inside both answer buttons.
#
# Fixed at the SOURCE rather than in the frontend, because both doors read it
# (ADR-058 parity): a frontend-only truncation would still hand a third-party
# agent 1,200-character option strings.
_CONFLICT_COPY = {
    "en": {
        "question": (
            "Your profile has two values for {label}: currently "
            "'{existing}', but {source} said '{incoming}'. Which is correct?"
        ),
        "keep": "Keep current: {existing}",
        "use": "Use the new value: {incoming}",
        "same_two_languages": "The same thing in two languages",
        "keep_both": "Keep both",
        "keep_both_entries": "Keep both: two different entries",
        "keep_both_degrees": "Two different degrees",
        "merge": "Combine",
    },
    "de": {
        "question": (
            "Dein Profil hat zwei Werte für {label}: aktuell "
            "'{existing}', aus {source} stammt aber '{incoming}'. Welcher stimmt?"
        ),
        "keep": "Aktuellen behalten: {existing}",
        "use": "Neuen Wert übernehmen: {incoming}",
        "same_two_languages": "Dasselbe, nur in zwei Sprachen",
        "keep_both": "Beide behalten",
        "keep_both_entries": "Beide behalten: zwei verschiedene Einträge",
        "keep_both_degrees": "Zwei verschiedene Abschlüsse",
        "merge": "Zusammenführen",
    },
}

#: How a dispute's section+field is spoken to the candidate. Mirrors the
#: frontend's `health.fieldLabel.*` (`lib/conflict-display.ts` already
#: special-cases `professional_summary`); this is the BACKEND-generated half of
#: the same surface, which is why it had drifted.
_SECTION_FIELD_LABEL = {
    ("professional_summary", "de"): {
        "en": "your self-description (German)", "de": "deine Selbstbeschreibung (Deutsch)",
    },
    ("professional_summary", "en"): {
        "en": "your self-description (English)", "de": "deine Selbstbeschreibung (Englisch)",
    },
}

#: The `EnrichmentRecord.source` values that can write a conflict (an ``undo``
#: record never does), in the candidate's words. Mirrors
#: `frontend/lib/enrichment-sources.ts` -> `profile.sources.*`; an unmapped
#: value (e.g. `reconcile/migrate.py`'s "migration") degrades to honest vagueness
#: rather than to "an import", which is the whole defect.
_CONFLICT_SOURCE_LABEL = {
    "cv_upload": {"en": "a CV you uploaded", "de": "einem hochgeladenen Lebenslauf"},
    "cv_paste": {"en": "a CV you pasted", "de": "einem eingefügten Lebenslauf"},
    "linkedin_import": {"en": "your LinkedIn import", "de": "deinem LinkedIn-Import"},
    "xing_import": {"en": "your XING import", "de": "deinem XING-Import"},
    "interview": {"en": "your interview answer", "de": "deiner Interview-Antwort"},
    "agent_interview": {"en": "an agent interview", "de": "einem Agent-Interview"},
    "testimony": {"en": "your own notes", "de": "deinen eigenen Notizen"},
    "manual_edit": {"en": "an edit you made", "de": "einer Bearbeitung von dir"},
    "manual_role_add": {"en": "a role you added", "de": "einer von dir ergänzten Rolle"},
}
_CONFLICT_SOURCE_FALLBACK = {"en": "a later change", "de": "einer späteren Änderung"}

#: A profile-level dispute can carry a whole self-description on each side. The
#: question and the two answer buttons take an EXCERPT; the full text stays
#: reachable on the profile page and in the drawer's own value rows, which
#: render `existing_value` / `incoming_value` untouched.
_CONFLICT_VALUE_EXCERPT = 160


def _conflict_label(section: str, field: str, lang: str, entity_label: str | None = None) -> str:
    """The dispute's subject, in words — never the raw `section.field` key."""
    entry = _SECTION_FIELD_LABEL.get((section, field))
    if entry:
        return entry.get(lang) or entry["en"]
    # 789:201 — never the dotted key ("personal info.location"): the field in
    # words, from the shared mirror of the frontend catalogs. MD-SG8 (#604) —
    # with the ENTRY it belongs to ("Level (German)"), the label the web card's
    # heading shows (`entity_label.label_for`, computed by the caller); the
    # section stands in when no entry resolves.
    from applire.services.profile.field_labels import entry_field_label

    return entry_field_label(section, field, entity_label, lang)


def _conflict_source_label(source: str | None, lang: str) -> str:
    """Name the REAL source of the incoming value (#685).

    `Conflict.source` carried this all along; `session._open_conflicts` simply
    never copied it into the cluster dict, so every dispute said "an import".
    """
    entry = _CONFLICT_SOURCE_LABEL.get(source or "")
    if entry:
        return entry.get(lang) or entry["en"]
    return _CONFLICT_SOURCE_FALLBACK.get(lang, _CONFLICT_SOURCE_FALLBACK["en"])


def _excerpt(value: str, limit: int = _CONFLICT_VALUE_EXCERPT) -> str:
    """A bounded, word-boundary excerpt with an ellipsis. Never mid-word."""
    text = (value or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:.")
    return f"{cut or text[:limit]}…"

def is_conflict_cluster(cluster_id: str) -> bool:
    """True if a critical-gaps entry is a pending-conflict pseudo-gap (US165)."""
    return isinstance(cluster_id, str) and cluster_id.startswith(_CONFLICT_PREFIX)


def conflict_question(
    section: str,
    field: str,
    existing_value,
    incoming_value,
    lang: str = "en",
    source: str | None = None,
    entity_label: str | None = None,
    entity_id: str | None = None,
) -> dict:
    """Deterministic (no-LLM) correction prompt + one choice per outcome.

    RULING K-1 (#889): ``choices`` holds the same answers as the dispute's
    ``outcomes`` (``decisions.conflict_shape``), in the same order.

    #685: the subject is named in words, the incoming value's REAL source is
    named, and both values are excerpted — `source` defaults to None so every
    existing caller keeps working and simply gets the honest fallback wording.
    """
    copy = _CONFLICT_COPY.get(lang, _CONFLICT_COPY["en"])
    fmt = dict(
        label=_conflict_label(section, field, lang, entity_label),
        source=_conflict_source_label(source, lang),
        existing=_excerpt(format_display_value(existing_value)),
        incoming=_excerpt(format_display_value(incoming_value)),
    )
    return {
        "question": copy["question"].format(**fmt),
        "choices": [_choice_text(copy, o, section, field, fmt) for o in conflict_shape(section, field, entity_id)[1]],
    }


def _choice_text(copy: dict, outcome: str, section: str, field: str, fmt: dict) -> str:
    if outcome in ("keep_current", "take_new"):
        return copy["keep" if outcome == "keep_current" else "use"].format(**fmt)
    if outcome == "keep_both" and field not in LIST_FIELDS:
        return copy["keep_both_degrees" if (section, field) == ("education", "degree") else "keep_both_entries"]
    return copy[outcome]


def outcome_of_choice(answer: str, choices: list[str] | None, outcomes: list[str]) -> str | None:
    """The outcome whose offered text the answer IS, exactly. A question stored before
    K-1 holds two texts, keep and take, whatever its outcomes."""
    offered = outcomes if len(choices or ()) == len(outcomes) else ["keep_current", "take_new"]
    hits = [o for o, c in zip(offered, choices or ()) if str(c).strip() == (answer or "").strip() != ""]
    return hits[0] if len(hits) == 1 else None


def build_conflict_clusters(
    conflicts: list[dict],
    lang: str = "en",
) -> tuple[list[str], dict, dict]:
    """Turn unresolved conflicts into profile-review pseudo-clusters.

    ``conflicts`` items: ``{conflict_id, section, field, existing_value,
    incoming_value}``. Returns the GapDetector-shaped ``(ids, categories,
    clusters_by_id)`` so the ids can populate ``critical_gaps`` directly.
    """
    cluster_ids: list[str] = []
    categories: dict[str, str] = {}
    by_id: dict[str, dict] = {}
    for c in conflicts:
        cid = f"{_CONFLICT_PREFIX}{c['conflict_id']}"
        q = conflict_question(
            c["section"], c["field"],
            c["existing_value"], c["incoming_value"], lang,
            source=c.get("source"),
            entity_label=c.get("entity_label"),  # MD-SG8: `label_for`, set by `_open_conflicts`
            entity_id=c.get("entity_id"),
        )
        cluster_ids.append(cid)
        categories[cid] = CONFLICT_CATEGORY
        by_id[cid] = {
            "id": cid,
            "kind": "conflict",
            "conflict_id": c["conflict_id"],
            "section": c["section"],
            "field": c["field"],
            "existing_value": c["existing_value"],
            "incoming_value": c["incoming_value"],
            "label": q["question"],
            "question": q["question"],
            "choices": q["choices"],
            # ADR-099 cl. 11 — the outcome set and the current_conflict block.
            "entity_id": c.get("entity_id"),
            "entity_label": c.get("entity_label"),
            "existing_value_display": c.get("existing_value_display"),
            "incoming_value_display": c.get("incoming_value_display"),
            "source": c.get("source"),
            "languages": c.get("languages"),
        }
    return cluster_ids, categories, by_id


# ── E037 PQ #4 — confirmation clusters (N-option import ambiguities) ───────────

CONFIRMATION_CATEGORY = "CONFIRMATION"
_CONFIRMATION_PREFIX = "confirmation:"


def is_confirmation_cluster(cluster_id: str) -> bool:
    """True if a critical-gaps entry is a pending-confirmation pseudo-gap."""
    return isinstance(cluster_id, str) and cluster_id.startswith(_CONFIRMATION_PREFIX)


def build_confirmation_clusters(
    confirmations: list[dict],
    lang: str = "en",
) -> tuple[list[str], dict, dict]:
    """Turn unresolved reconciler ambiguities into profile-review pseudo-clusters.

    ``confirmations`` items: ``{confirmation_id, question, options, context,
    question_i18n, options_i18n, option_keys}`` (``session._open_confirmations``).
    Unlike a conflict cluster (a deterministic 2-choice keep/use prompt), a
    confirmation carries the engine's own free-text question plus its N options —
    each option becomes one selectable choice. Returns the GapDetector-shaped
    ``(ids, categories, clusters_by_id)`` so the ids can populate ``critical_gaps``.

    Adversarial finding (2026-09-09, WP-adv-vault) — ``lang`` used to be unused
    (``# noqa: ARG001 — question/options are pre-localised by the engine``).
    That comment was true for a confirmation raised WITHIN the same interview
    turn (rendered once by ``RequestConfirmation.rendered`` before it ever
    reaches this function) but false for one durably parked on
    ``metadata.pending_confirmations`` and picked up later here: its ``question``/
    ``options`` fields are ALWAYS the English rendering (#669's ``_build``, kept
    for pre-#669 back-compat readers) — the localized text lives in
    ``question_i18n``/``options_i18n``, which nothing here read. A German
    profile-review session showed an English question for any testimony/claims/
    import-raised ambiguity. Rendered here now, exactly like the conflict
    cluster above renders through ``conflict_question``. ``context`` and
    ``option_keys`` also now survive onto the cluster dict — without them
    founder ruling V-5's resolution turn
    (``session._apply_engagement_confirmation``) has nothing to rebuild the
    parked op from, and the candidate's merge/distinct answer was silently
    reduced to bookkeeping (``session._handle_confirmation_answer``).
    """
    from applire.schemas.profile import render_localized_confirmation

    cluster_ids: list[str] = []
    categories: dict[str, str] = {}
    by_id: dict[str, dict] = {}
    for c in confirmations:
        cid = f"{_CONFIRMATION_PREFIX}{c['confirmation_id']}"
        question, options = render_localized_confirmation(
            question=c.get("question", "") or "",
            options=list(c.get("options") or []),
            question_i18n=c.get("question_i18n"),
            options_i18n=c.get("options_i18n"),
            lang=lang,
        )
        cluster_ids.append(cid)
        categories[cid] = CONFIRMATION_CATEGORY
        by_id[cid] = {
            "id": cid,
            "kind": "confirmation",
            "confirmation_id": c["confirmation_id"],
            "question": question,
            "label": question,
            "choices": options,
            "options": options,
            "context": dict(c.get("context") or {}),
            "option_keys": list(c.get("option_keys") or []),
            "question_i18n": c.get("question_i18n"),
            "options_i18n": c.get("options_i18n"),
        }
    return cluster_ids, categories, by_id


#: NF-13 (adv/vault re-probe 3) — disputes whose two sides are whole numbers
#: (the statement-disputed size; ``reconcile.apply``'s
#: ``_STATEMENT_DISPUTED_SET_FIELDS``). A typed reply to one is read by
#: :func:`read_size_reply` alone (RULING MD-G22).
_NUMBER_DECIDES_FIELDS = frozenset({"team_size"})
#: MD-G22 / NF-20 — a reply that is nothing but a number (after the chip
#: normalisation, which already drops a closing "."): an optional sign and
#: digits only. A sign "-" or a 5,000-digit string is still a bare number (the
#: size reader then refuses it plainly); any separator inside ("1.000",
#: "45.0", "45,0", "1 000"), "1e3" or "4 5" is not — the re-ask.
_BARE_NUMBER_RE = re.compile(r"[+-]?\d+")


def _side_number(value) -> int | None:
    """A dispute side as a team size, or None (a fact about the stored value)."""
    from applire.services.profile.reconcile.apply import readable_size

    return readable_size(value)


def read_size_reply(answer: str, existing_value, incoming_value, choices: list[str] | None = None):
    """RULING MD-G22 (adv/vault re-probe 4, NF-16/NF-17) — a typed reply to a
    TEAM-SIZE dispute, read with no word list and no model:

    * the exact chip (:func:`closed_answer_norm` on both sides: case, spacing,
      closing ".!…", quote marks) → ``("existing" | "incoming", None)``;
    * a bare whole number — the normalised reply is nothing but the number
      ("45", " 45. ", "+45", "045"; NF-20: digits only, "1.000" / "45.0"
      are no bare number) → the side it equals, otherwise
      ``("manual", value)``: the person's correction (RULING A1-1, its
      presence trivially verbatim). ``value`` is the int when it is a size, the
      typed text when it is not ("0", "-3", 10^12) — the write refuses that
      with the plain message (NF-18);
    * anything else — a sentence, a negation, two numbers, a number word, a
      question, text with no number ("Nicht ändern", "Es sind jetzt 52") →
      ``("unclear", None)``: the one existing re-ask, nothing written.

    Facts only (ADR-062 cl. 1): what the reply IS, never what its words mean.
    Two rounds of intent-word lists each left a gap (NF-13 → NF-16/NF-17)."""
    from applire.services.interview.scope_question import closed_answer_norm
    from applire.services.profile.reconcile.apply import readable_size

    norm = closed_answer_norm(answer)
    if not norm:
        return "unclear", None
    if choices and len(choices) == 2:
        keep_chip, use_chip = (closed_answer_norm(c) for c in choices)
        if keep_chip != use_chip:
            if norm == keep_chip:
                return "existing", None
            if norm == use_chip:
                return "incoming", None
    if not _BARE_NUMBER_RE.fullmatch(norm):
        return "unclear", None
    size = readable_size(norm)
    if size is None:
        return "manual", norm
    existing, incoming = _side_number(existing_value), _side_number(incoming_value)
    if size == existing and size != incoming:
        return "existing", None
    if size == incoming and size != existing:
        return "incoming", None
    return "manual", size


def interpret_conflict_answer(
    answer: str, existing_value, incoming_value, choices: list[str] | None = None,
    *, field: str | None = None,
) -> str:
    """Map a typed answer to ``"existing" | "incoming" | "unclear"`` — facts
    only, no word list (RULINGS MD-G22, MD-G23):

    * the answer IS one of the two offered ``choices`` → that button (#218:
      exact equality with what was offered; a bullet chip can embed any word);
    * on a team-size dispute (``field``): :func:`read_size_reply` (a bare
      number equal to a side; a third number is "unclear" here — only the
      session writes it as ``manual``);
    * otherwise the answer is one side's value verbatim (case-insensitive) →
      that side;
    * anything else → ``"unclear"``: the caller's one model reading (ADR-099
      cl. 11), or the one re-ask when no reading is available.

    NF-19 (adv/vault re-probe 5) — the legacy keep/use word matcher is gone:
    its negation guard was itself a word list and leaked ("Keinesfalls
    übernehmen", "Use the new value? Nope." wrote the new value, no model).
    """
    text = (answer or "").strip()
    if choices and len(choices) == 2 and text:
        keep_choice, use_choice = (str(c).strip() for c in choices)
        if text == keep_choice and text != use_choice:
            return "existing"
        if text == use_choice and text != keep_choice:
            return "incoming"
    if field in _NUMBER_DECIDES_FIELDS:
        decision, _value = read_size_reply(text, existing_value, incoming_value, choices)
        return decision if decision in ("existing", "incoming") else "unclear"
    norm = text.casefold()
    matches_existing = bool(norm) and norm == str(existing_value or "").strip().casefold()
    matches_incoming = bool(norm) and norm == str(incoming_value or "").strip().casefold()
    if matches_existing and not matches_incoming:
        return "existing"
    if matches_incoming and not matches_existing:
        return "incoming"
    return "unclear"
