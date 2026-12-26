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

"""CV service — Iteration 17 (async generation)

generate_cv (17.12 / arc42 §5.3.4):
    Create GeneratedCV record with status='pending'.
    Enqueue _render_cv_background via FastAPI BackgroundTasks.
    Return immediately — caller polls GET /api/cv/{cv_id}/status.

get_cv_status:
    Return CVStatusResponse with current status + urls if ready.

get_cv_html / get_cv_pdf:
    Load GeneratedCV (must be 'ready'), render template / PDF.
    Both raise LookupError if status != 'ready' to prevent serving stale content.

_render_cv_background:
    Heavy LLM + Playwright work — runs outside the request lifecycle.
    Updates status: pending → generating → ready | failed.
    Creates its own DB session (original request session is closed).
"""

import base64 as _base64
import hashlib
import functools
import asyncio
import json as _json
import logging
import re
import unicodedata
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from applire.rules import RuleSet
    from applire.services.cv_v2 import V2Terminal
    from applire.services.cv_budget import BudgetResult
    from applire.services.ledger_restore import PreseedPlan
    from applire.services.terminal_review_outcome import DemandRecord, TerminalReviewOutcome
    from applire.schemas.profile import PhotoCrop
    from applire.storage.base import StorageProvider

from fastapi import BackgroundTasks
from applire.prompts import preamble as _prompt_context
from applire.redaction import scrub_secrets
from applire.templates.filters import build_template_env
from playwright.async_api import async_playwright
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from applire import ownership
from applire.db.session import AsyncSessionLocal
from applire.services.owner_resolution import job_for_user, owned_cv, resolve_owner
from applire.services.bounded_chromium import render_in_page
from applire.services.render_slots import bounded_render
from applire.models.cv import CVGenerationStatus, GeneratedCV
from applire.models.gap import GapAnalysis
from applire.models.job import JobAnalysis
from applire.models.profile import MasterProfile
from applire.norms import DEFAULT_REGION, resolve_target_pages
from applire.prompts.cv_tailoring import (
    CV_TAILORING_REFINEMENT_PROMPT,
    SYSTEM_PROMPT,
    build_retry_prompt as _build_cv_retry_prompt,
    build_user_prompt,
)
from applire.prompts.review_cv_tailoring import (
    REVIEW_SYSTEM_PROMPT as _CV_REVIEW_SYSTEM_PROMPT,
    build_review_prompt as _build_cv_review_prompt,
)
from applire.providers import get_provider
from applire.providers.llm.base import LLMProvider
from applire.providers.llm.capabilities import resolve_effective_output_cap
from applire.schemas.cv import (
    CVGenerateResponse,
    CVStatusResponse,
    CVTemplate,
    TailoredCertification,
    TailoredCVData,
    TailoredProjectEntry,
    TailoredWorkEntry,
)
from applire.prompts.review_cv_language import (
    CV_LANGUAGE_REFINEMENT_PROMPT,
    CV_LANGUAGE_REVIEW_SYSTEM_PROMPT,
    cv_language_refinement_prompt,
    cv_language_review_system_prompt,
    build_cv_language_refinement_prompt,
    build_cv_language_review_prompt,
    language_pass_posting_terms,
)
from applire.prompts.interview import language_name
from applire.templates.labels import cv_labels
from applire.services.load_bearing import bullet_carries_figure
from applire.services.pdf_provenance import (
    current_provenance,
    digital_source_type_for_origin,
    render_marked_pdf,
)
from applire.services.reviewer import review_and_refine
from applire.services.review_degradation import (
    normalize_stored,
    record_review_degradation,
    review_degradation_record,
)
from applire.utils.budget_unit import budget_needs_unit
from applire.utils.language_detection import (
    resolve_document_language,
    resolve_jd_language,
)
from applire.services.profile.merge import _sort_work_by_date
from applire.constants import (
    CV_GENERATION_MAX_TOKENS,
    CV_LANGUAGE_REVIEW_MAX_RETRIES,
    CV_MAX_SKILLS,
    CV_TERMINAL_REENTRY_MAX,
    CV_TERMINAL_REVIEW_MAX_RETRIES,
    LLM_REVIEW_MAX_RETRIES,
    SEGMENT_MAX_TOKENS,
)
from applire.exceptions import (
    LLMProviderUnavailableError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMTruncatedError,
    is_provider_outage,
)


def classify_generation_error(exc: BaseException, *, user_id: uuid.UUID | None = None) -> str:
    """Map an internal CV-generation failure to a STABLE machine code (ADR-047 §4).

    Honest-failure UX (PQ F6): the raw exception text — e.g. "Raise max_tokens or
    reduce reasoning" — must never reach the user. The catch site persists the raw
    message internally for ops, but the API surfaces only this code, which the frontend
    maps to a localized human message + retry affordance (error UI is "chrome", so
    localization lives on the frontend with the user's locale, not here).
    """
    from applire.services.allowance import AdmissionRefused

    if isinstance(exc, AdmissionRefused):
        # ADR-096 cl. 11: a refusal keeps its own code on every door.
        return exc.code
    if isinstance(exc, LLMTruncatedError):
        return "llm_truncated"
    if isinstance(exc, LLMTimeoutError):
        return "llm_timeout"
    # MD3-2 (Hazelnut build 3, WP-FR): an outage of the WRITER call (the reviewer
    # seats degrade instead, ADR-021) is its own retryable code, never the generic one.
    if isinstance(exc, LLMProviderUnavailableError):
        return "provider_unavailable"
    # A-7 (adversarial, Hazelnut build 7): ONE verdict with the raised-error door
    # (`internal_errors._retry_prefix`) — a 429 that outlived the provider's own
    # retries and an unclassified 5xx are transient on both doors. The code family
    # is the existing retryable one; `llm_timeout` stays O's separate code.
    if isinstance(exc, LLMRateLimitError) or is_provider_outage(exc):
        return "provider_unavailable"
    return "generation_failed"


#: MD3-2 (WP-FR, adversarial A-4): the user-safe sentence a failed generation's
#: status door carries in ``error_message`` — one per stable ``error_code``, never
#: the raw exception text (ADR-047 §4: that stays in the row for ops). English, like
#: every agent-door ``details``; the UI localises from ``error_code``.
_GENERATION_ERROR_MESSAGES = {
    "llm_truncated": (
        "The AI provider's answer was cut off before the CV was complete. "
        "Generate it again."
    ),
    "llm_timeout": "The AI provider did not answer in time. Generate the CV again.",
    "provider_unavailable": (
        "The AI provider could not be reached. Generate the CV again in a moment."
    ),
    "generation_failed": "The CV could not be generated. Generate it again.",
    # ADR-096 cl. 11.
    "provider_key_required": (
        "Add your own AI provider key in Settings, or ask your admin to let you use "
        "this instance's key."
    ),
    "provider_key_unreadable": (
        "Your stored AI provider key cannot be read on this server right now. Ask your admin."
    ),
    # adv-K F2: the panel settings could not be read; nothing was paid.
    "settings_unavailable": (
        "This instance's settings could not be read just now. Generate the CV again in a moment."
    ),
}


def _refusal_sentence(code: str) -> str:
    from applire.services.allowance import REFUSAL_MESSAGES

    return REFUSAL_MESSAGES[code]


def generation_error_message(error_code: str | None, *, user_id: uuid.UUID | None = None) -> str:
    """The status door's ``error_message`` for a failed CV (never ``None``)."""
    if error_code == "log_consent_required":
        return _refusal_sentence(error_code)
    return _GENERATION_ERROR_MESSAGES.get(
        error_code or "generation_failed", _GENERATION_ERROR_MESSAGES["generation_failed"]
    )


def _record_generation_failure(record, exc: BaseException) -> None:
    """Mark a generation record failed, keeping the raw exception text internal and
    setting a classified, user-safe error_code (ADR-047 §4 / PQ F6).

    error_message holds the raw text for ops/logs; error_code is what the API surfaces.
    Kept as a seam so the classification + split is unit-testable without a DB session.
    """
    record.status = CVGenerationStatus.failed.value
    record.error_message = scrub_secrets(str(exc))[:1000]
    record.error_code = classify_generation_error(exc)


class UnknownWorkEntryIdError(ValueError):
    """E049 / ADR-067 clause 3 — the writer keyed prose to an id that is not in the
    vault's work-entry set. A hard, deterministic, FAIL-CLOSED error: an invented id
    would either be dropped silently (data loss) or matched fuzzily (the #303-class
    misassignment this design removes), so generation fails instead."""


# A year with an optional month on either side: "2010", "2010-09", "09/2010",
# "09.2010" (786:L27 — vault dates are not always normalised; a mixed MM/YYYY vs
# YYYY section rendered in no order at all on edge 2026-08-29).
_EDU_YEAR_FIRST = re.compile(r"\s*(\d{4})(?:[-/.](\d{1,2}))?\b")
_EDU_MONTH_FIRST = re.compile(r"\s*(\d{1,2})[/.](\d{4})\b")


def sort_education_by_date(entries: list, *, user_id: uuid.UUID | None = None) -> list:
    """Education rows newest first (Hazelnut build 3, 786 polish (c); ADR-094 cl. 2
    amended 2026-10-22): keyed on the END date (graduation), else the START date;
    rows with neither sort last. Stable, so equal keys keep the vault's order. A
    DACH Lebenslauf lists the Ausbildung reverse-chronologically exactly like the
    Berufserfahrung — the audit delivered "2010, 2004, 2013" in vault order.
    Ordering by date is a FACT (ADR-062 cl. 1); no row is changed or dropped.
    Pure; non-dict rows keep their position relative to each other at the end."""
    def _key(e: object) -> tuple[int, str]:
        if not isinstance(e, dict):
            return (0, "0000-00")
        for fld in ("end_date", "start_date"):
            raw = str(e.get(fld) or "")
            m = _EDU_MONTH_FIRST.match(raw)
            if m and 1 <= int(m.group(1)) <= 12:
                return (1, f"{m.group(2)}-{int(m.group(1)):02d}")
            m = _EDU_YEAR_FIRST.match(raw)
            if m:
                month = int(m.group(2) or 0)
                return (1, f"{m.group(1)}-{month if month <= 12 else 0:02d}")
        return (0, "0000-00")

    return sorted(list(entries), key=_key, reverse=True)


def assemble_tailored_cv(prose: dict, profile_json: dict, *, user_id: uuid.UUID | None = None) -> dict:
    """Deterministically join the writer's PROSE onto the vault's FACTS, producing a
    TailoredCVData-shaped dict (E049 / ADR-067 clauses 2–3 — one assembly for both
    generation paths, ADR-066).

    ``prose`` is the LLM response shape: ``summary``, ``work`` (each entry an ``id``
    with ``bullets``/``projects``), ``skills`` — plus optional top-level ``projects``
    (the segmented path's standalone-projects writer). Everything factual — contact,
    employer, role, dates, education, languages — is carried verbatim from
    ``profile_json``, whose work_experience order (reverse-chronological, sorted by
    the caller) IS the document order: the model cannot reorder entries it never
    emits, which is what retired ``_enforce_work_order``.

    Contract (ADR-067 clause 3):
      * a prose id absent from the vault set → :class:`UnknownWorkEntryIdError`
        (fail closed — never fuzzy-matched, never silently dropped);
      * a vault entry the writer omitted keeps its factual line with empty bullets
        (logged — no silent entry loss, and no fabricated prose either).

    Certifications are NOT joined here — ``_apply_certifications`` remains their one
    writer (PQ F7). Pure: no LLM, no I/O.
    """
    work_src: list[dict] = [
        w for w in (profile_json.get("work_experience") or []) if isinstance(w, dict)
    ]
    vault_ids = [str(w.get("id") or "") for w in work_src]

    prose_by_id: dict[str, dict] = {}
    for entry in prose.get("work") or []:
        if not isinstance(entry, dict):
            continue
        pid = str(entry.get("id") or "")
        if pid not in vault_ids or not pid:
            raise UnknownWorkEntryIdError(
                f"CV writer returned prose for unknown work-entry id {pid!r} "
                f"(vault ids: {vault_ids}) — failing closed (ADR-067 clause 3)"
            )
        prose_by_id[pid] = entry

    omitted = [i for i in vault_ids if i and i not in prose_by_id]
    if omitted:
        logger.warning(
            "CV writer omitted %d work-entry id(s) %s — their factual lines are "
            "kept with empty bullets (ADR-067 clause 3: no silent entry loss)",
            len(omitted), omitted,
        )

    work_history: list[dict] = []
    for w in work_src:
        wid = str(w.get("id") or "")
        p = prose_by_id.get(wid) or {}
        work_history.append({
            "id": wid,
            "company": w.get("company") or "",
            "role": w.get("role") or "",
            "start_date": w.get("start_date") or "",
            "end_date": w.get("end_date"),
            # D-14: the date fact the renderers need to tell "ended, end
            # unknown" (False) from "ongoing" (True) — templates.filters.period.
            "is_current": w.get("is_current") if isinstance(w.get("is_current"), bool) else None,
            "bullets": [b for b in (p.get("bullets") or []) if isinstance(b, str)],
            "projects": [pr for pr in (p.get("projects") or []) if isinstance(pr, dict)],
        })

    return {
        # Identity/factual data sourced deterministically from the profile, never the
        # LLM (ADR-040/ADR-067). Photo is injected downstream as today.
        "contact": _contact_from_profile(profile_json),
        "summary": prose.get("summary") or "",
        "work_history": work_history,
        "skills": [s for s in (prose.get("skills") or []) if isinstance(s, str)],
        # Transcription, copied wholesale (ADR-067 clause 3 — no authored content,
        # no join key needed; the education section LLM call is retired).
        # Its bullets are the exception (ADR-111): the v2 writer selects them and
        # ``compose_v2`` joins its choice; the vault's list is never printed as is.
        "education": [
            {k: v for k, v in e.items() if k != "bullets"}
            for e in (profile_json.get("education") or []) if isinstance(e, dict)
        ],
        "languages": _dedup_languages(
            [l for l in (profile_json.get("languages") or []) if isinstance(l, dict)]
        ),
        # Standalone (untied) projects. Since M5.3.1 (#424, rule 10) BOTH the
        # segmented path's dedicated projects writer AND the single-call
        # writer's own top-level "projects" field can populate this — the
        # single-call prose shape is no longer necessarily empty here, per
        # ADR-067 clause 2's "one contract, not two". Vault projects the
        # writer left untied are joined separately by _nest_projects
        # downstream, which also guards against a name colliding with what
        # the writer already placed here.
        "projects": [p for p in (prose.get("projects") or []) if isinstance(p, dict)],
    }


# E049 charter run 11: bilingual vault dirt — a profile built from a German CV
# plus an English-labelled source carries the SAME language twice ('Deutsch' +
# 'German'). The retired education-section LLM call used to launder this; the
# wholesale copy transcribes it, so assembly dedups deterministically. Mapping a
# language's German name to its English name is a finite lookup — a FACT under
# ADR-062 clause 1, not a judgement. First-seen row wins (vault order).
# The table lives in one module since #709 (ADR-046 amended 2026-10-07, ADR-066):
# the vault's language applier and the import witness read the same 24 names.
from applire.services.profile.language_names import (  # noqa: E402
    LANGUAGE_NAME_DE_EN as _LANGUAGE_NAME_CANON,
)
from applire.content_log import content_logger
from applire.content_log import label


def _dedup_languages(languages: list[dict]) -> list[dict]:
    """Collapse same-language rows that differ only in naming language
    ('Deutsch'/'German'). Keeps the first-seen row verbatim; never rewrites a
    name or level. Pure."""
    seen: set[str] = set()
    out: list[dict] = []
    for l in languages:
        name = (l.get("language") or "") if isinstance(l, dict) else ""
        key = name.strip().casefold()
        key = _LANGUAGE_NAME_CANON.get(key, key)
        if key and key in seen:
            continue
        if key:
            seen.add(key)
        out.append(l)
    return out


def _contact_from_profile(profile: dict) -> dict:
    """Source CV contact deterministically from the profile (ADR-040) — identity data is
    never LLM-generated per segment. Reads personal_info (or a flat contact block)."""
    pi = profile.get("personal_info") or profile.get("contact") or {}
    contact = {
        k: pi.get(k)
        for k in ("name", "email", "phone", "location")
        if pi.get(k) is not None
    }
    # The vault field is `linkedin_url` (PersonalInfo, schemas/profile.py); the
    # bare `linkedin` only ever existed on the legacy flat `contact` block, which
    # _migrate_legacy_fields renames on load. Reading only the legacy name meant
    # every template's `{% if cv.contact.linkedin %}` and the E057 .docx export
    # were permanently false, so a candidate's LinkedIn URL never reached any
    # delivered document. The EMITTED key stays `linkedin` — that is what the
    # seven templates and the docx renderer bind to (found closing #228).
    linkedin = pi.get("linkedin_url") or pi.get("linkedin")
    if linkedin is not None:
        contact["linkedin"] = linkedin
    return contact


async def generate_cv_segmented(
    job_analysis: dict,
    profile: dict,
    keyword_gaps: list[str],
    *,
    output_language: str,
    provider: "LLMProvider",
    keyword_ledger: list[dict] | None = None,
    budget: "BudgetResult | None" = None,
    stated_limits_block: str | None = None,
    scope_positioning_block: str | None = None,
    vault_evidence_items: "list | None" = None,
    pinned_facts_block: str | None = None,
    user_id: uuid.UUID | None = None,
    rule_set: "RuleSet | None" = None,
) -> dict:
    """Outline-then-expand CV tailoring (ADR-047 §1 / US189) — the segmented path.

    ``rule_set`` (ADR-104, MD-RR31): the generation's rule set; each call's system prompt
    is assembled from it (:func:`applire.prompts.cv_segmented.segmented_system_prompt`).
    Without one (v1), the module constants are sent, as before.

    One small outline call produces a shared tailoring directive; then one call per
    work-experience entry plus one each for summary / skills / standalone projects,
    every call capped at ``SEGMENT_MAX_TOKENS`` so no single output is large.

    E049 / ADR-067: returns the shared PROSE shape — ``summary``, ``work`` (each
    entry ``id`` + ``bullets``/``projects``), ``skills``, plus top-level
    ``projects`` — identical to the single-call writer's response. Facts are joined
    later by :func:`assemble_tailored_cv`, the ONE assembly both paths share
    (ADR-066). The education/languages section call is retired (clause 3:
    transcription, copied at assembly). Work order is not this function's concern —
    assembly follows the vault's sorted order.

    ``budget`` (E042/US237, ADR-051 §3) — the deterministic per-role bullet-count ceiling
    table, threaded into the outline call and each per-role work-section call so the model
    aims at the target page count directly. Not to be confused with the per-call TOKEN
    budget (``SEGMENT_MAX_TOKENS``) below — deliberately named ``token_budget`` to avoid
    the collision.

    ``stated_limits_block`` — the candidate's persisted denial statements rendered
    verbatim (:func:`applire.services.cross_document.render_stated_limits_block`), threaded
    into the summary and skills section calls so neither contradicts a stated limit.

    ``vault_evidence_items`` (#303) — the strongest-vault-evidence digest as
    ITEMS rather than a rendered block, because this path must scope them per
    work entry before rendering
    (:func:`applire.services.vault_evidence.filter_vault_evidence_for_owner`).
    The single-call writer sees every entry at once and can resolve ownership
    from each item's source path; a per-entry writer cannot, so handing it the
    whole digest would offer it another employer's achievement (ADR-071). An
    entry with no owned items gets no block, exactly as before.
    """
    from applire.prompts.cv_segmented import (
        build_outline_prompt,
        build_projects_prompt,
        build_skills_prompt,
        build_summary_prompt,
        build_work_section_prompt,
        segmented_system_prompt,
    )

    # ADR-104 (MD-RR31): one rule set for every call of the segmented writer.
    outline_system = segmented_system_prompt("outline", rule_set)
    work_system = segmented_system_prompt("work", rule_set)
    summary_system = segmented_system_prompt("summary", rule_set)
    skills_system = segmented_system_prompt("skills", rule_set)
    projects_system = segmented_system_prompt("projects", rule_set)

    token_budget = SEGMENT_MAX_TOKENS

    # Reverse-chronological order for the per-entry calls (parity with the vault
    # order assembly will join on).
    work_src: list[dict] = list(profile.get("work_experience") or [])
    if work_src:
        from applire.schemas.profile import WorkEntry
        we = [WorkEntry.model_validate(e) for e in work_src]
        work_src = [e.model_dump() for e in _sort_work_by_date(we)]
    for i, w in enumerate(work_src):
        w["id"] = w.get("id") or f"w{i}"

    directive = await provider.aparse_json(
        build_outline_prompt(job_analysis, profile, output_language, keyword_ledger, budget),
        system=outline_system,
        temperature=0.3,
        max_tokens=token_budget,
    )

    from applire.services.vault_evidence import (
        filter_vault_evidence_for_owner,
        render_vault_evidence_block,
    )

    work_entries: list[dict] = []
    for w in work_src:
        owned_evidence = render_vault_evidence_block(
            filter_vault_evidence_for_owner(vault_evidence_items or [], w.get("id")),
            chain="cv",
        ) or None
        section = await provider.aparse_json(
            build_work_section_prompt(
                w, directive, job_analysis, keyword_gaps, output_language, keyword_ledger,
                budget, scope_positioning_block=scope_positioning_block,
                vault_evidence_block=owned_evidence,
                pinned_facts_block=pinned_facts_block,
            ),
            system=work_system,
            temperature=0.3,
            max_tokens=token_budget,
        )
        work_entries.append({
            "id": w["id"],
            "bullets": list(section.get("bullets") or []),
            "projects": list(section.get("projects") or []),
        })

    summary_res = await provider.aparse_json(
        build_summary_prompt(
            directive, job_analysis, profile, output_language, keyword_ledger,
            stated_limits_block,
        ),
        system=summary_system, temperature=0.3, max_tokens=token_budget,
    )
    skills_res = await provider.aparse_json(
        build_skills_prompt(
            directive, job_analysis, profile, keyword_gaps, output_language, keyword_ledger,
            stated_limits_block,
            pinned_facts_block=pinned_facts_block,
        ),
        system=skills_system, temperature=0.3, max_tokens=token_budget,
    )
    projects_res = await provider.aparse_json(
        build_projects_prompt(directive, job_analysis, profile, output_language),
        system=projects_system, temperature=0.3, max_tokens=token_budget,
    )

    return {
        "summary": summary_res.get("summary") or "",
        "work": work_entries,
        "skills": list(skills_res.get("skills") or []),
        "projects": list(projects_res.get("projects") or []),
    }


async def _should_segment_upfront() -> bool:
    """Skip the doomed single call when the model's known output cap sits below the
    single-call ceiling — the full CV won't fit, so go straight to segmented (ADR-047).

    The cap is resolved from the operator's declared ``LLM_MAX_OUTPUT_TOKENS`` OR, when
    undeclared, the US191 capability probe (ADR-047 §5) — so a capped OpenRouter/Ollama
    model is pre-empted even without operator config. An unknown cap (0) keeps the single
    call as the happy-path default; the reactive fallback (US189) covers it either way."""
    cap = await resolve_effective_output_cap()
    return 0 < cap < CV_GENERATION_MAX_TOKENS


async def _tailor_cv_with_fallback(
    job_analysis: dict,
    profile: dict,
    keyword_gaps: list[str],
    *,
    output_language: str,
    provider: "LLMProvider",
    keyword_ledger: list[dict] | None = None,
    budget: "BudgetResult | None" = None,
    stated_limits_block: str | None = None,
    scope_positioning_block: str | None = None,
    vault_evidence_block: str | None = None,
    vault_evidence_items: "list | None" = None,
    pinned_facts_block: str | None = None,
    v2_fields_block: str | None = None,
    rule_set: "RuleSet | None" = None,
) -> dict:
    """Produce the tailored CV PROSE draft: single call on the fast path, segmented as
    the fallback (ADR-047 §1/§2). On a known-small declared cap, segment upfront;
    otherwise try the single large call and switch to segmented on truncation/timeout
    rather than doubling the budget into a timeout (the US188 'switch to segmented'
    recovery).

    E049 / ADR-067: both paths return the same PROSE shape — ``summary``, ``work``
    (id-keyed bullets/projects), ``skills`` — never facts. The caller runs the
    review + language chains on this shape and only then joins the vault facts via
    :func:`assemble_tailored_cv`.

    ``keyword_ledger`` (ADR-048 / US200) is surfaced into the prompt(s) as the
    claimable-vs-forbidden keyword split. ``budget`` (E042/US237, ADR-051 §3) is the
    deterministic per-role bullet-count ceiling table, threaded into whichever path runs.
    ``stated_limits_block`` is the candidate's persisted denial statements rendered
    verbatim, threaded into whichever path runs."""
    if await _should_segment_upfront():
        return await generate_cv_segmented(
            job_analysis, profile, keyword_gaps,
            output_language=output_language, provider=provider,
            keyword_ledger=keyword_ledger, budget=budget,
            stated_limits_block=stated_limits_block,
            scope_positioning_block=scope_positioning_block,
            vault_evidence_items=vault_evidence_items,
            pinned_facts_block=pinned_facts_block,
            rule_set=rule_set,
        )
    try:
        # Stage label (build-2 contract 2): this is the FIRST writer call of the
        # generation — the pre-loop draft that produces the initial tailored CV
        # before `review_and_refine` (chain_id="cv_tailoring") is entered and
        # starts labelling its own calls. Without this, the draft call logs
        # under whatever stage the last chain in this asyncio task left behind
        # (`stage = ""` on a clean task).
        from applire.providers.llm.debug_log import set_stage as _set_llm_log_stage

        _set_llm_log_stage("cv_tailoring")
        user_prompt = build_user_prompt(
            job_analysis, profile, keyword_gaps,
            output_language=output_language,
            keyword_ledger=keyword_ledger,
            budget=budget,
            stated_limits_block=stated_limits_block,
            scope_positioning_block=scope_positioning_block,
            vault_evidence_block=vault_evidence_block,
            pinned_facts_block=pinned_facts_block,
        )
        if v2_fields_block is None:
            return await provider.aparse_json(
                user_prompt,
                system=SYSTEM_PROMPT,
                temperature=0.3,
                max_tokens=CV_GENERATION_MAX_TOKENS,
            )
        # E068 / ADR-094 (CV_PIPELINE=v2 only): the v2 writer — the VAULT FIELDS block
        # before the closing instruction, the derived v2 system prompt, and (#767) the
        # response schema under LLM_STRUCTURED_OUTPUT=auto.
        from applire.prompts.cv_tailoring import v2_system_prompt
        from applire.services.cv_v2 import v2_writer_schema

        closer = "Return the tailored CV prose JSON."
        user_prompt = user_prompt[: -len(closer)] + f"{v2_fields_block}\n\n{closer}"
        schema = v2_writer_schema()
        return await _prompt_context.aparse_json(
            provider, "cv:writer", user_prompt,
            system=v2_system_prompt(rule_set),
            temperature=0.3,
            max_tokens=CV_GENERATION_MAX_TOKENS,
            **({"json_schema": schema} if schema else {}),
        )
    except (LLMTruncatedError, LLMTimeoutError, _json.JSONDecodeError) as exc:
        # #688: a weak model's single-call writer response can also be malformed
        # (non-truncated) JSON — an unquoted property name, trailing extra data — and
        # not just truncated/timed out. It falls to the SAME segmented-generation
        # fallback as those two, never a crash; only the exception class is logged
        # (no prompt text, no raw payload).
        logger.warning(
            "single-call CV tailoring hit the output cap/timeout/malformed output (%s); "
            "switching to segmented mode instead of doubling the budget (ADR-047)",
            type(exc).__name__,
        )
        return await generate_cv_segmented(
            job_analysis, profile, keyword_gaps,
            output_language=output_language, provider=provider,
            keyword_ledger=keyword_ledger, budget=budget,
            stated_limits_block=stated_limits_block,
            scope_positioning_block=scope_positioning_block,
            vault_evidence_items=vault_evidence_items,
            pinned_facts_block=pinned_facts_block,
            rule_set=rule_set,
        )


def _vault_dominant_language(profile_json: dict) -> str:
    """The vault's OWN dominant language, over its CONCATENATED work text.

    The same rule ADR-068 clause 2a gives ``VaultIndex.dominant_language``, and for
    the same reason: ``detect_language`` is a stopword-frequency instrument built
    for whole documents, so a two-word skill chip or a bare label classifies on
    noise and a per-item vote would swing on it. Concatenating is what makes the
    verdict meaningful, and it is why the SKILLS half of the #724 preseed is gated
    on this rather than on the per-item predicate — measured 2026-09-18: every one
    of "Large Language Models", "Data Integrity", "Agentic Systems", "Stakeholder
    Management" and "Continuous Improvement" reads as `de` on its own, because none
    of them carries an English function word.
    """
    from applire.utils.language_detection import detect_language

    parts: list[str] = []
    for w in profile_json.get("work_experience") or []:
        if not isinstance(w, dict):
            continue
        for key in ("responsibilities", "achievements"):
            parts.extend(b for b in (w.get(key) or []) if isinstance(b, str))
    for pr in profile_json.get("projects") or []:
        if not isinstance(pr, dict):
            continue
        for key in ("description", "responsibilities", "achievements"):
            v = pr.get(key)
            if isinstance(v, str):
                parts.append(v)
            elif isinstance(v, list):
                parts.extend(x for x in v if isinstance(x, str))
    return detect_language(" ".join(parts)) if parts else "de"


def _plan_language_preseed(
    prose_draft: dict,
    profile_json: dict,
    *,
    keyword_ledger: list[dict] | None,
    budget: "BudgetResult | None",
    job_dict: dict,
    document_language: str,
) -> tuple[dict, "PreseedPlan"]:
    """ADR-072/ADR-062/ADR-067 amended 2026-09-18 (#724, founder ruling W-1) —
    put every piece of vault-verbatim text that would otherwise reach the
    delivered document PAST the last language pass in FRONT of it instead.

    Three classes reached the page untranslated, all by the same structural
    reason (ADR-067 clause 5: the deterministic tail runs after the last LLM
    review, where no reviewer can see it):

    1. **restored ledger bullets** — the #724 defect itself (4 of 15 delivered
       work bullets English on the founder's German CV);
    2. **``industry_context``** — the ``Branche: …`` furniture line, English on
       all eight roles of the same document;
    3. **vault project bullets** ``_nest_projects`` adds for a project the writer
       did not tailor itself (ruling W-1b: "rather than leaving a third
       bilingual class").

    The selection is computed against the PROVISIONAL composition — literally
    ``_compose_prefix``, the same state the tail reads — so what gets restored is
    unchanged; only WHEN it is chosen moves. The chosen text is injected into the
    prose draft verbatim, and ``_review_cv_language`` then translates it like any
    other bullet.

    **Only genuinely foreign text is injected.** Bullets and vault project
    copies (classes 1 and 3) are gated per item on ``item_language_mismatch``
    against the document language, so a German vault feeding a German document
    produces an EMPTY plan and a byte-identical pipeline. That gate is
    deliberately the under-reporting direction (see ``ITEM_LANGUAGE_MIN_WORDS``):
    the failure mode is "this run behaves exactly as it did yesterday", never
    "a vault fact was re-worded for no reason". ``industry_context`` (class 2)
    and the skills guarantee (class 4) are gated on the VAULT's dominant
    language instead (``_vault_dominant_language``, ADR-068 clause 2a's own
    rule) — a per-item guess is wrong for both, because a short furniture line
    or competency chip routinely carries no English function word and reads as
    German on its own (measured; residual #724/#672 L102, delivery-run probe
    2026-09-19).

    Returns the (new) prose draft and the plan. Pure: no LLM, no I/O; the input
    draft is not mutated.
    """
    import copy as _copy

    from applire.services.ats_audit import _norm
    from applire.services.ledger_restore import PreseedPlan, select_restore_candidates
    from applire.utils.language_detection import item_language_mismatch

    plan = PreseedPlan()
    prose_work = prose_draft.get("work")
    if not isinstance(prose_work, list):
        return prose_draft, plan

    # Computed once (ADR-068 clause 2a's own rule): the same vault-level gate
    # the skills half (block 4 below) already uses. `industry_context` (block 2)
    # reads it too — see the residual note there for why a per-item guess is
    # wrong for this class.
    vault_cross_language = _vault_dominant_language(profile_json) != document_language

    provisional = _compose_prefix(prose_draft, profile_json)
    provisional_json = provisional.model_dump(mode="json")
    candidates = select_restore_candidates(
        provisional_json, profile_json, keyword_ledger, budget
    )

    # #724 residual (delivery-run probe re-run 2026-09-19, M-27) — the bullet
    # mount of the #672 L102 class. Record, while the draft is still in
    # whatever script it was drafted in, which claimable concepts the draft
    # ALREADY covers (the writer's own narration, English or German, needs no
    # restoration here). `_restore_ledger_bullets` calls `select_restore_
    # candidates` a SECOND time at compose time, against the document AFTER
    # the language pass has translated it — a same-script coverage predicate
    # cannot see a concept it already recognised pre-pass once translation
    # changes the surface form, and would otherwise restore the vault's own
    # English text a second time, verbatim, next to the writer's own (now
    # German) sentence about the same fact.
    if vault_cross_language and keyword_ledger:
        from applire.services.keyword_ledger import claimable_present_entries

        present_concepts = {
            str(e.get("concept") or "")
            for e in claimable_present_entries(provisional_json, keyword_ledger)
            if e.get("concept")
        }
        if present_concepts:
            plan.bullets_already_covered = frozenset(present_concepts)

    vault_by_id = {
        str(w.get("id") or ""): w
        for w in (profile_json.get("work_experience") or [])
        if isinstance(w, dict) and w.get("id")
    }
    provisional_by_id = {
        str(w.get("id") or ""): w for w in (provisional_json.get("work_history") or [])
    }

    new_draft = _copy.deepcopy(prose_draft)
    for entry in new_draft.get("work") or []:
        if not isinstance(entry, dict):
            continue
        eid = str(entry.get("id") or "")
        if not eid:
            continue
        bullets = [b for b in (entry.get("bullets") or []) if isinstance(b, str)]

        # (1) restored ledger bullets
        placed: list[Any] = []
        for cand in candidates.get(eid, ()):
            if not item_language_mismatch(cand.vault_text, document_language):
                continue
            placed.append(cand)
        if placed:
            from applire.services.ledger_restore import PreseededBullet

            plan._pre_lengths[eid] = len(bullets)
            plan.by_entry[eid] = [
                PreseededBullet(
                    entry_id=eid,
                    vault_text=c.vault_text,
                    translated_text=c.vault_text,
                    concept=c.concept,
                    load_bearing=c.load_bearing,
                )
                for c in placed
            ]
            entry["bullets"] = bullets + [c.vault_text for c in placed]

        # (2) the role-facts furniture line — gated on the VAULT's dominant
        # language (same as block 4's skills gate), NOT a per-item guess.
        # Residual (delivery-run probe 2026-09-19, `it_backend_daniel`): a
        # 2-word `industry_context` phrase ("IT services") cleared
        # `item_language_mismatch`'s ITEM_LANGUAGE_MIN_WORDS=4 floor uncaught —
        # `roles_with_industry_line=2` of 3 in the container log, one role's
        # English furniture line shipped untranslated. A short competency-style
        # phrase carries no English function word any more reliably here than it
        # does in the skills list (measured there; the same instrument, the same
        # limit). On a same-language vault this is inert, same as before.
        industry = (vault_by_id.get(eid) or {}).get("industry_context") or ""
        if isinstance(industry, str) and industry.strip() and vault_cross_language:
            entry["industry_context"] = industry
            plan.industry_context[eid] = industry

        # (2b) #759 (founder ruling E5-2, 2026-10-08): the role's budget line
        # ("Budget: up to €2M") rides the same vehicle as the industry line —
        # same vault-level gate — when it carries WORDS to translate (a bare
        # "€2M" has none). Only a value `_apply_role_facts` would render at all
        # (a unit is stated, #382). The settle guard accepts the translation only
        # when its figures are the vault's figures.
        budget = (vault_by_id.get(eid) or {}).get("budget_managed")
        if (
            vault_cross_language
            and isinstance(budget, str)
            and budget.strip()
            and not budget_needs_unit(budget)
            and _BUDGET_WORD_RE.search(budget)
        ):
            entry["budget_managed"] = budget
            plan.budget_managed[eid] = budget
            plan._budget_vault[eid] = budget

        # (3) vault project copies _nest_projects would add to THIS role
        drafted = {
            _norm(p.get("name") or "")
            for p in (entry.get("projects") or [])
            if isinstance(p, dict)
        }
        for proj in (provisional_by_id.get(eid) or {}).get("projects") or []:
            name = (proj.get("name") or "").strip()
            if not name or _norm(name) in drafted:
                continue
            if not any(
                item_language_mismatch(b, document_language)
                for b in (proj.get("bullets") or [])
                if isinstance(b, str)
            ):
                continue
            entry.setdefault("projects", []).append(
                {"name": name, "bullets": list(proj.get("bullets") or [])}
            )

    # (3b) the standalone container, same rule
    drafted_top = {
        _norm(p.get("name") or "")
        for p in (new_draft.get("projects") or [])
        if isinstance(p, dict)
    }
    for proj in provisional_json.get("projects") or []:
        name = (proj.get("name") or "").strip()
        if not name or _norm(name) in drafted_top:
            continue
        if not any(
            item_language_mismatch(b, document_language)
            for b in (proj.get("bullets") or [])
            if isinstance(b, str)
        ):
            continue
        new_draft.setdefault("projects", []).append(
            {"name": name, "bullets": list(proj.get("bullets") or [])}
        )

    # (4) #672 line 102 — the SKILLS mount of the same class. `_tailor_skills_to_jd`
    # re-adds a JD-required vault skill the page is missing, in the VAULT's own
    # spelling, at the very end of the tail; on a bilingual vault that delivered
    # "Large Language Models" next to the "Große Sprachmodelle" the language pass
    # had just produced, and `_dedup_skills` — which runs earlier and compares
    # within one language — could not see the pair.
    #
    # Gated on the VAULT's dominant language rather than on the per-item predicate,
    # because a 2–3-word competency chip carries no English function word and
    # `detect_language` calls every one of them German (measured). On a
    # same-language vault this whole block is inert and the pipeline is unchanged.
    if vault_cross_language:
        from applire.services.ats_audit import skills_page_dupe, skill_tokens  # noqa: F401
        from applire.services.profile.reconcile.stance import claimable_skill_names

        drafted_skills = [
            s for s in (new_draft.get("skills") or []) if isinstance(s, str) and s.strip()
        ]
        tier_fn = _jd_required_tier_fn(job_dict, keyword_ledger)
        vault_skill_names = claimable_skill_names(profile_json)
        required_vault_skills = [p for p in vault_skill_names if tier_fn(p) == 0]
        guaranteed = _guaranteed_vault_skills(
            drafted_skills, vault_skill_names, tier_fn, skills_page_dupe
        )
        if guaranteed:
            plan._pre_skills_len = len(drafted_skills)
            plan.skills = {name: name for name in guaranteed}
            new_draft["skills"] = drafted_skills + list(guaranteed)

        # #672 L102 residual (delivery-run probe 2026-09-19): a required vault
        # skill the WRITER's own draft already echoed verbatim needs no
        # placement here — `_guaranteed_vault_skills` correctly sees it as
        # already covering the page and leaves it out of `guaranteed`. But once
        # the language pass translates that chip in place, the page carries
        # only the translation, and `_tailor_skills_to_jd`'s end-of-tail
        # recompute — reading the page AFTER translation, where
        # `skills_page_dupe` cannot see a cross-language pair — judges the
        # vault's own spelling "missing" again and re-adds it next to its own
        # translation ("Contract testing" next to "Vertragstests"). Record it
        # here, BEFORE the language pass runs, while the page is still in the
        # vault's own script and the same-script dupe check can actually see
        # the match.
        already_covered = {
            p
            for p in required_vault_skills
            if p not in plan.skills
            and any(skills_page_dupe(p, x) for x in drafted_skills)
        }
        if already_covered:
            plan.skills_already_covered = frozenset(already_covered)

    if plan.is_empty() and new_draft == prose_draft:
        return prose_draft, plan
    logger.info(
        "LANGUAGE_PRESEED (#724, ADR-072 amended 2026-09-19) document_language=%s "
        "bullets=%d roles_with_industry_line=%d roles_with_budget_line=%d "
        "skills_placed=%d skills_already_covered=%d bullets_already_covered=%d",
        document_language,
        sum(len(v) for v in plan.by_entry.values()),
        len(plan.industry_context),
        len(plan.budget_managed),
        len(plan.skills),
        len(plan.skills_already_covered),
        len(plan.bullets_already_covered),
    )
    return new_draft, plan


_BUDGET_WORD_RE = re.compile(r"[^\W\d_]{2,}", re.UNICODE)
_FIGURE_RE = re.compile(r"\d+(?:[.,'’\u202f\u00a0]\d+)*")


def _figure_digits(text: object) -> list[str]:
    """The figures of ``text`` as digit strings, separators removed, sorted —
    "€1.5M" and "1,5 Mio. €" both give ``['15']``, "500,000" and "500.000" both
    ``['500000']``. Deliberately strict: a translation that rewrites "2M" as
    "2.000.000" changes the digits and is refused (the vault original then
    renders) — a false refusal costs an English budget line, a false accept
    would cost a wrong figure."""
    if not isinstance(text, str):
        return []
    return sorted(re.sub(r"\D", "", m) for m in _FIGURE_RE.findall(text))


def _figure_amounts(text: object) -> list[str]:
    """The figures of ``text`` as the Oracle reads them — each value with its
    magnitude token folded in ("€2M" → ``2000000``, "2 Mrd." → ``2000000000``,
    "200 Tsd. €" → ``200000``), sorted. The Oracle's ``extract_figures`` is THE
    figure reader (ADR-066: one implementation); this only takes its values."""
    if not isinstance(text, str) or not text.strip():
        return []
    from applire.services.oracle.matchers.figures import extract_figures

    return sorted(f.value for f in extract_figures(text))


def _figures_preserved(original: object, translated: object) -> bool:
    """#759 (founder ruling E5-2): the deterministic control on the first figure
    field that passes through an LLM translation — the multiset of figures is
    identical before and after. A fact comparison (ADR-062 clause 1).

    786:L127 (SF-WRITE.44, Hazelnut build 2): the digit multiset alone accepted a
    swapped MAGNITUDE word — "€2M" → "2 Mrd.", "€200k" → "200 Mio. €" carry the
    same digits. The amounts (value × the magnitude its own adjacent token names,
    read by the Oracle's figure extractor) must match too. Both halves stay: the
    digit half keeps the deliberate strictness against a re-grouped figure
    ("2M" → "2.000.000"), the amount half refuses a factor of 1000."""
    return _figure_digits(original) == _figure_digits(translated) and _figure_amounts(
        original
    ) == _figure_amounts(translated)


def _settle_language_preseed(settled: dict, plan: "PreseedPlan") -> dict:
    """ADR-069 clause 4 settle guard for the #724 preseed — deterministic,
    structural-only, no LLM.

    The language refiner is instructed never to add, remove, reorder, split or
    merge an entry. This VERIFIES it for the bullets the preseed injected, which
    is the one place where trusting the instruction would cost a claimable
    concept: the entry's bullet count is what it was at injection plus what was
    injected, or the vault text is re-appended verbatim and this entry falls back
    to the pre-#724 behaviour. A prompt rule is not a guarantee (#229).

    Also settles the two single-value classes: the translated ``industry_context``
    is taken from the draft only when the pass actually returned one.
    """
    from applire.services.ats_audit import _norm

    if plan.skills:
        skills = [x for x in (settled.get("skills") or []) if isinstance(x, str)]
        expected = plan._pre_skills_len + len(plan.skills)
        if len(skills) == expected:
            for offset, name in enumerate(list(plan.skills)):
                plan.skills[name] = skills[plan._pre_skills_len + offset]
        else:
            logger.warning(
                "LANGUAGE_PRESEED_SETTLE_FALLBACK (#672 L102): the skills list came "
                "back with %d entries, expected %d — re-appending %d vault skill(s) "
                "verbatim", len(skills), expected, len(plan.skills),
            )
            present = {_norm(x) for x in skills}
            for name in plan.skills:
                if _norm(name) not in present:
                    skills.append(name)
            settled["skills"] = skills

    for entry in settled.get("work") or []:
        if not isinstance(entry, dict):
            continue
        eid = str(entry.get("id") or "")
        bullets = [b for b in (entry.get("bullets") or []) if isinstance(b, str)]

        industry = entry.pop("industry_context", None)
        if eid in plan.industry_context and isinstance(industry, str) and industry.strip():
            plan.industry_context[eid] = industry.strip()

        # #759 (ruling E5-2): the first FIGURE field through an LLM translation.
        # Accepted only when the figures survive unchanged and a unit is still
        # stated; otherwise the vault original renders and the refusal is receipted.
        budget = entry.pop("budget_managed", None)
        if eid in plan.budget_managed:
            vault_budget = plan._budget_vault.get(eid, plan.budget_managed[eid])
            if isinstance(budget, str) and budget.strip():
                candidate = budget.strip()
                if _figures_preserved(vault_budget, candidate) and not budget_needs_unit(candidate):
                    plan.budget_managed[eid] = candidate
                else:
                    plan.budget_managed[eid] = vault_budget
                    logger.warning("LANGUAGE_PRESEED_FIGURE_KEPT (#759, ruling E5-2) entry=%s "
                        "unit_stated=%s — the translation changed a figure or lost the "
                        "unit; the vault original is rendered",
                        eid, not budget_needs_unit(candidate),
                    )
                    clog.debug(
                        "LANGUAGE_PRESEED_FIGURE_KEPT (#759, ruling E5-2) entry=%s "
                        "vault=%r translated=%r vault_figures=%s translated_figures=%s "
                        "unit_stated=%s — the translation changed a figure or lost the "
                        "unit; the vault original is rendered",
                        eid, vault_budget, candidate, _figure_digits(vault_budget),
                        _figure_digits(candidate), not budget_needs_unit(candidate),
                    )

        placed = plan.by_entry.get(eid)
        if not placed:
            continue
        expected = plan._pre_lengths.get(eid, 0) + len(placed)
        if len(bullets) == expected:
            for offset, p in enumerate(placed):
                p.translated_text = bullets[plan._pre_lengths[eid] + offset]
            continue
        # The pass did not keep the shape it was told to keep. Re-append whatever
        # is missing, verbatim — exactly what the tail used to do — and leave the
        # plan's translated_text at the vault text so the ordering below still
        # treats these as restorations.
        logger.warning(
            "LANGUAGE_PRESEED_SETTLE_FALLBACK (#724): work entry id=%s came back "
            "with %d bullets, expected %d — re-appending %d vault bullet(s) verbatim",
            eid, len(bullets), expected, len(placed),
        )
        present = {_norm(b) for b in bullets}
        for p in placed:
            if _norm(p.vault_text) not in present:
                bullets.append(p.vault_text)
        entry["bullets"] = bullets
    return settled


def _language_pass_terms(job, job_dict: dict, document_language: str | None) -> tuple[str, ...]:
    """MD6-11 (D-5): the posting's own words are the document language's words —
    handed to the language pass only when the posting is written in that language
    (an English posting's terms never license English in a German CV)."""
    try:
        jd_language = resolve_jd_language(job) or ""
    except Exception:  # noqa: BLE001
        return ()
    if not document_language or jd_language[:2].lower() != document_language[:2].lower():
        return ()
    return language_pass_posting_terms(job_dict)


async def _review_cv_language(
    draft: dict,
    output_language: str,
    provider,
    keyword_ledger: list | None = None,
    budget: Any = None,
    preseed: "PreseedPlan | None" = None,
    *,
    chain_id: str = "cv_language",
    checks_fn=None,
    posting_terms: tuple[str, ...] = (),
    rule_set: "RuleSet | None" = None,
) -> dict:
    """Enforce that the tailored CV's prose + skill tags are entirely in the target-job
    language (ADR-038), retrying via the ADR-021 review_and_refine loop. The tailoring
    directive alone leaks discipline-skill phrases; this is the enforcing pass — the same
    fix ADR-038 applied to interview questions. Never raises; no-op when the budget is 0.

    #122 follow-up (RETIRED 2026-10-22, 786:L43): the US213 coverage wrapper used to
    feed this reviewer so a translated surface form could be asked back. The ruling
    removed the demand — a coverage term is no longer a language finding; see the
    comment at the call below. ``keyword_ledger`` / ``budget`` (ADR-076 cl. 6) stay
    in the signature and are ignored.

    #759 (ADR-076 clause 3 / ADR-038 amended 2026-10-08): the SAME pass re-runs
    over a terminal corrector round's output (:func:`_terminal_language_recheck`),
    under its own ``chain_id`` (``cv_language_recheck``) so per-round attribution
    can tell the two apart. Every pass is settled by
    :func:`_settle_after_language_pass`: the shape of the draft it was handed
    (#759), then — when a preseed rode along — the #724 placement guard.
    """
    if CV_LANGUAGE_REVIEW_MAX_RETRIES <= 0:
        return draft
    # 786:L43 (Hazelnut build 3, ruling): the language pass no longer carries the
    # US213 coverage demand. Its remedy is word choice, so a coverage term it could
    # not honestly place became a blocking finding on the LAST writer that the
    # refiner cannot satisfy (delivery run 2026-09-05: "Supply Chain", fit 0.0;
    # 2026-09-18: 25 anglicisms on round 2). Coverage stays with the tailoring loop
    # and the terminal review, which may insert content. ``keyword_ledger`` and
    # ``budget`` are kept in the signature for the callers; this pass ignores them.
    del keyword_ledger, budget
    # MD6-11 (D-5): both sides see the posting's own words, kept as written.
    reviewer_fn = build_cv_language_review_prompt
    generator_fn = build_cv_language_refinement_prompt
    if posting_terms:
        reviewer_fn = functools.partial(reviewer_fn, posting_terms=posting_terms)
        generator_fn = functools.partial(generator_fn, posting_terms=posting_terms)

    return await review_and_refine(
        source=language_name(output_language),
        draft=draft,
        generator_prompt_fn=generator_fn,
        # bundle C-B (ADR-104, V8): rendered per call from the generation's rule set
        generator_system=cv_language_refinement_prompt(rule_set),
        reviewer_prompt_fn=reviewer_fn,
        reviewer_system=cv_language_review_system_prompt(rule_set),
        provider=provider,
        max_retries=CV_LANGUAGE_REVIEW_MAX_RETRIES,
        generator_max_tokens=CV_GENERATION_MAX_TOKENS,
        chain_id=chain_id,
        # ADR-069 clause 4 hook, two guards in order: #759 — the refiner kept the
        # shape of the draft it was HANDED (no entry, bullet, project or chip lost
        # to a malformed reply); #724 — and the vault text the preseed put in front
        # of this pass came back where it was placed.
        settle_guard=lambda settled, _history: _settle_after_language_pass(
            settled, draft, preseed, posting_terms
        ),
        # ADR-094 (inventory B, ruling W1-1 r2): under CV_PIPELINE=v2 a shape change is
        # a finding that opens a refiner round; the settle guard above stays the
        # exhaustion disposition. v1 passes None — the loop is unchanged.
        checks_fn=checks_fn,
    )


def _settle_after_language_pass(
    settled: dict, handed: dict, preseed, posting_terms: tuple[str, ...] = ()
) -> dict:
    """The composed settle guard of every ``cv_language`` pass (see above)."""
    settled = _settle_language_shape(settled, handed)
    if preseed is not None and not preseed.is_empty():
        settled = _settle_language_preseed(settled, preseed)
    return _settle_posting_term_chips(settled, handed, posting_terms)


def _settle_posting_term_chips(
    settled: dict, handed: dict, posting_terms: tuple[str, ...] = ()
) -> dict:
    """790:90 (Hazelnut build 7, WP-L) — a skill chip that IS a POSTING TERM leaves the
    language pass as it was handed. Structural, no LLM (ADR-062 cl. 1: two FACTS — the
    chip equals a term of the posting's own list, and the refiner changed the chip at
    that position, which it was told never to reorder).

    Earned (category C, applire-prompt-first): both prompts already carry the rule —
    the reviewer's "Every term in POSTING TERMS … Never flag or translate", the
    refiner's "POSTING TERMS stay exactly as written, even where the feedback names
    one". UX audit round 3 (2026-11-07 LLM log, records 341/346): the luna reviewer
    flagged "Skill: Supply Chain" anyway and the refiner obeyed — the CV lost the
    posting's keyword as "Lieferkette". Replayed from the persisted input that
    failure did not recur (as captured: reviewer rounds 1+2 0/30 flags, refiner 0/15
    translations; luna reasoning off and on, Sonnet 5.5, n=5 each), so a louder prompt
    sentence cannot be shown to change anything (a v6 wrapper sentence was measured
    and not kept); the loss is rare and silent, and this restores exactly it.
    Applies to the ``skills`` chips only — a posting term inside a prose bullet is
    not restorable without judging the sentence around it.
    """
    terms = {
        t.strip().casefold() for t in (posting_terms or ())
        if isinstance(t, str) and t.strip()
    }
    if not terms or not isinstance(settled, dict) or not isinstance(handed, dict):
        return settled
    before = handed.get("skills")
    after = settled.get("skills")
    if not isinstance(before, list) or not isinstance(after, list) or len(before) != len(after):
        return settled
    # A-4 (adversarial pass): compare by identity, never by position. A reorder keeps
    # every handed chip (nothing to restore); only a posting term that is GONE from
    # the settled list is put back, into the slot of the chip that replaced it (the
    # same index when that slot holds a chip nobody was handed, else the first such).
    def _key(c: object) -> str:
        return c.strip().casefold() if isinstance(c, str) else ""

    handed_keys = {_key(c) for c in before if _key(c)}
    present = {_key(c) for c in after}
    restored: list[str] = []
    skills = list(after)
    for i, chip in enumerate(before):
        k = _key(chip)
        if not k or k not in terms or k in present:
            continue
        spare = [j for j, c in enumerate(skills) if _key(c) not in handed_keys]
        if not spare:
            continue
        j = i if i in spare else spare[0]
        restored.append(f"{skills[j]!r} -> {chip!r}")
        skills[j] = chip
        present.add(k)
    if not restored:
        return settled
    logger.warning("LANGUAGE_PASS_POSTING_TERM_RESTORED (790:90): the language pass changed %d "
        "skill chip(s) that are POSTING TERMS; kept as handed", len(restored),
    )
    clog.debug(
        "LANGUAGE_PASS_POSTING_TERM_RESTORED (790:90): the language pass changed a "
        "skill chip that is a POSTING TERM; kept as handed: %s", "; ".join(restored),
    )
    return {**settled, "skills": skills}


@dataclass
class TerminalLanguageTrigger:
    """What :func:`_terminal_language_trigger` found in one terminal corrector round."""

    foreign_prose: list[tuple[str, str]]
    new_skills: list[str]
    cross_language: bool

    @property
    def fired(self) -> bool:
        return bool(self.foreign_prose) or (self.cross_language and bool(self.new_skills))


def _prose_items(draft: dict) -> list[tuple[str, str]]:
    """(where, text) for every prose item of a PROSE draft: summary, work bullets,
    nested and standalone project bullets — the items ``cv_language`` reviews."""
    items: list[tuple[str, str]] = []
    summary = draft.get("summary")
    if isinstance(summary, str) and summary.strip():
        items.append(("summary", summary))
    for w in draft.get("work") or []:
        if not isinstance(w, dict):
            continue
        eid = str(w.get("id") or "")
        for b in w.get("bullets") or []:
            if isinstance(b, str) and b.strip():
                items.append((f"work[{eid}]", b))
        for pr in w.get("projects") or []:
            if not isinstance(pr, dict):
                continue
            for b in pr.get("bullets") or []:
                if isinstance(b, str) and b.strip():
                    items.append((f"work[{eid}].projects[{pr.get('name') or ''}]", b))
    for pr in draft.get("projects") or []:
        if not isinstance(pr, dict):
            continue
        for b in pr.get("bullets") or []:
            if isinstance(b, str) and b.strip():
                items.append((f"projects[{pr.get('name') or ''}]", b))
    return items


def _terminal_language_trigger(
    before: dict, after: dict, profile_json: dict, document_language: str
) -> TerminalLanguageTrigger:
    """#759 — did this terminal corrector round write text that is not in the
    document language? Facts only (ADR-062 clause 1), no LLM, pure.

    Only what the round WROTE is examined: a prose item or chip of ``after`` whose
    normalised text does not occur anywhere in ``before`` (the draft the corrector
    was handed). Anything already there had its language pass.

    The two gates are the #724 preseed's own (ADR-066 — one instrument per class):

    * prose (summary, work and project bullets) — ``item_language_mismatch``
      against the document language, the predicate the ADR-039
      ``document-language`` check reads;
    * skills — on a cross-language vault (``_vault_dominant_language``, ADR-068
      clause 2a's rule) ANY new chip. The per-item detector cannot judge a 2–3-word
      chip (measured for #724: "Large Language Models" reads as German), and the
      captured corrector replaced the whole list with the vault's English names
      (records 176/178, CV 1680cd28). On a same-language vault chips never fire.
    """
    from applire.services.ats_audit import _norm
    from applire.utils.language_detection import item_language_mismatch

    seen = {_norm(t) for _, t in _prose_items(before)}
    foreign = [
        (where, text)
        for where, text in _prose_items(after)
        if _norm(text) not in seen and item_language_mismatch(text, document_language)
    ]
    before_skills = {_norm(x) for x in before.get("skills") or [] if isinstance(x, str)}
    new_skills = [
        x for x in after.get("skills") or []
        if isinstance(x, str) and x.strip() and _norm(x) not in before_skills
    ]
    # D-11 (Hazelnut build 5): on a SAME-language vault a new chip still fires when
    # the item predicate itself reads it as foreign (its evidence floor keeps 2–3-word
    # chips silent) — a German vault skill name copied into an English CV.
    foreign += [
        ("skills", x) for x in new_skills if item_language_mismatch(x, document_language)
    ]
    cross = _vault_dominant_language(profile_json) != document_language
    return TerminalLanguageTrigger(
        foreign_prose=foreign, new_skills=new_skills, cross_language=cross,
    )


def _settle_language_shape(settled: dict, corrected: dict) -> dict:
    """#759 settle guard (ADR-069 clause 4 hook) for EVERY ``cv_language`` pass —
    structural only, no LLM.

    The refiner is told to translate in place and never to add, drop, merge or
    reorder an entry. This VERIFIES it against the draft it was handed
    (``corrected``: the writer's draft on the first pass, the terminal corrector's
    on a re-check). Measured need (ruling E5-3 = MD2-23, real-provider probe
    3 of 3 on the fixed tree, 2026-10-08): the refiner returned three work entries
    nested as KEYS inside the first one and no ``skills`` at all; the pipeline took
    it and the delivered CV kept 4 of 12 bullets. The work entries are rebuilt in
    ``corrected``'s order and
    id set; a container whose bullet count, project set/bullet counts, or a skills
    list whose length changed keeps the CORRECTOR's text for that container. The
    untranslated text then stays visible to the ``document-language`` check and
    the review surface — a lost translation is reported, a lost fact would be a
    silent ADR-072 cut, which is the worse defect.
    """
    out, fallbacks = _language_shape_fallbacks(settled, corrected)
    if fallbacks:
        logger.warning(
            "LANGUAGE_RECHECK_SETTLE_FALLBACK (#759, ADR-072): the language pass "
            "changed the shape of %s — those containers keep the text the pass was "
            "handed (left to the document-language check, never dropped)",
            ", ".join(fallbacks),
        )
    return out


def _language_shape_fallbacks(settled: dict, corrected: dict) -> tuple[dict, list[str]]:
    """The #759 shape comparison itself (ADR-066: one definition): the settled draft
    with every changed container taken from ``corrected``, and the containers' names.
    Used by :func:`_settle_language_shape` (both pipelines) and, under
    ``CV_PIPELINE=v2``, as the ``cv.language_shape`` finding (ADR-094, inventory B)."""
    import copy as _copy

    out = _copy.deepcopy(settled) if isinstance(settled, dict) else {}
    fallbacks: list[str] = []

    def _proj_shape(projects) -> list[tuple[str, int]]:
        return [
            (str(p.get("name") or ""), len(p.get("bullets") or []))
            for p in projects or [] if isinstance(p, dict)
        ]

    if not isinstance(corrected, dict):
        return settled, []
    settled_by_id = {
        str(w.get("id") or ""): w
        for w in (out.get("work") or []) if isinstance(w, dict)
    }
    work: list[dict] = []
    # A container the handed draft does not carry (a legacy `work_history`-shaped
    # draft in a fixture, a draft without `projects`) is not this guard's to add.
    for cw in corrected.get("work") or []:
        if not isinstance(cw, dict):
            continue
        eid = str(cw.get("id") or "")
        sw = settled_by_id.get(eid)
        if sw is None:
            fallbacks.append(f"work[{eid}] missing")
            work.append(_copy.deepcopy(cw))
            continue
        entry = dict(sw)
        if len(sw.get("bullets") or []) != len(cw.get("bullets") or []):
            fallbacks.append(f"work[{eid}].bullets")
            entry["bullets"] = list(cw.get("bullets") or [])
        if _proj_shape(sw.get("projects")) != _proj_shape(cw.get("projects")):
            fallbacks.append(f"work[{eid}].projects")
            entry["projects"] = _copy.deepcopy(cw.get("projects") or [])
        work.append(entry)
    if "work" in corrected:
        out["work"] = work

    if "projects" in corrected and _proj_shape(out.get("projects")) != _proj_shape(corrected.get("projects")):
        fallbacks.append("projects")
        out["projects"] = _copy.deepcopy(corrected.get("projects") or [])
    if "skills" in corrected and len(out.get("skills") or []) != len(corrected.get("skills") or []):
        fallbacks.append("skills")
        out["skills"] = list(corrected.get("skills") or [])
    if not (isinstance(out.get("summary"), str) and out["summary"].strip()) and corrected.get("summary"):
        fallbacks.append("summary")
        out["summary"] = corrected["summary"]
    return out, fallbacks


def _foreign_prose(tailored, document_language: str) -> list[tuple[str, str]]:
    """The delivered prose items not in the document language — the ATS
    ``document-language`` check's own enumeration (one instrument), minus the
    vault furniture line ("Branche") no prose pass writes."""
    from applire.services.ats_audit import foreign_language_items

    return [i for i in foreign_language_items(tailored, document_language)
            if not i[0].endswith("> Branche")]


async def _second_language_round(
    prose_draft: dict,
    *,
    compose,
    document_language: str | None,
    provider,
    keyword_ledger: list | None,
    budget: Any,
    v2_shape_check: bool,
    cv_id: Any = None,
    posting_terms: tuple[str, ...] = (),
    rule_set: "RuleSet | None" = None,
) -> dict:
    """ADR-099 cl. 9 (UAT-3f): ONE more ``cv_language`` pass, bounded by its own
    retry budget, when the composed CV still fails the document-language check.
    The items are named to the refiner as a blocking finding recomputed on every
    draft (a detector measurement, the same function the delivered check runs) —
    so a fixed item is not re-raised. Never raises; ``prose_draft`` itself when it
    does not fire or fails."""
    if CV_LANGUAGE_REVIEW_MAX_RETRIES <= 0 or not document_language:
        return prose_draft
    try:
        items = _foreign_prose(compose(prose_draft), document_language)
    except Exception as _exc:  # noqa: BLE001
        logger.error("second language round: check failed for CV %s — skipped (%s)", cv_id, type(_exc).__name__)
        clog.debug("second language round: check failed for CV %s — skipped", cv_id, exc_info=True)
        return prose_draft
    logger.info(
        "SECOND_LANGUAGE_ROUND (ADR-099 cl. 9) cv_id=%s document_language=%s foreign=%d fired=%s",
        cv_id, document_language, len(items), bool(items),
    )
    if not items:
        return prose_draft
    from applire.services.reviewer import CheckFinding

    shape = None
    if v2_shape_check:
        from applire.services.cv_v2 import language_shape_checks

        shape = language_shape_checks(prose_draft)

    def _checks(d: dict) -> list:
        out = list(shape(d)) if shape else []
        try:
            left = _foreign_prose(compose(d), document_language)
        except Exception:  # noqa: BLE001
            left = []
        if left:
            out.append(CheckFinding(
                check="cv.language_mixed",
                text=(
                    f"These items are not written in the document language ({document_language}); "
                    "translate each one into it, keep every fact, figure and name, change "
                    "nothing else: " + "; ".join(f'[{w}] "{t}"' for w, t in left[:8])
                ),
                blocking=True,
                subjects=tuple(t for _w, t in left[:8]),
            ))
        return out

    try:
        return await _review_cv_language(
            prose_draft, document_language, provider,
            keyword_ledger=keyword_ledger,
            budget=budget,
            chain_id="cv_language_second",
            checks_fn=_checks,
            posting_terms=posting_terms,
            rule_set=rule_set,
        )
    except Exception as exc:
        record_review_degradation("cv_language_second", "review", type(exc).__name__, 1)
        logger.error("second language round failed for CV %s — shipping the draft (%s)", cv_id, type(exc).__name__)
        clog.debug("second language round failed for CV %s — shipping the draft", cv_id, exc_info=True)
        return prose_draft


async def _terminal_language_recheck(
    before: dict,
    after: dict,
    *,
    profile_json: dict,
    document_language: str,
    provider,
    keyword_ledger: list | None,
    budget: Any,
    cv_id: Any = None,
    round_no: int = 0,
    v2_shape_check: bool = False,
    posting_terms: tuple[str, ...] = (),
    rule_set: "RuleSet | None" = None,
) -> dict:
    """#759 (ADR-076 clause 3 / ADR-038 amended 2026-10-08) — the language pass is
    the LAST prose writer again.

    The terminal corrector writes after ``cv_language`` (ADR-076 clause 3 puts it
    over the composed document), and ADR-076's own deviation paragraph named the
    gap: its re-emissions were "not language-re-checked". On the 2026-10-08
    delivery run it wrote two English vault sentences and an English skills list
    into a German CV (records 176/178, CV 1680cd28) and nothing after it
    translated a word.

    The corrector is TOLD the document language (prompt, both terminal seats);
    this is the guarantee behind the instruction (#229: an instruction is not a
    guarantee). When :func:`_terminal_language_trigger` fires, the corrector's
    draft goes through :func:`_review_cv_language` again — the same pass, prompts,
    coverage wrapper and budget — under chain id ``cv_language_recheck``, with
    :func:`_settle_language_shape` as its settle guard. A translated bullet is
    grounded by the Oracle's ADR-068 clause 2a cross-language judgement like every
    other translated bullet (the #724 precedent). Not fired → ``after`` unchanged,
    no call. Never raises: a failure ships the corrector's draft (the check reports).
    """
    if CV_LANGUAGE_REVIEW_MAX_RETRIES <= 0 or not document_language:
        return after
    trig = _terminal_language_trigger(before, after, profile_json, document_language)
    logger.info(
        "TERMINAL_LANGUAGE_RECHECK (#759) cv_id=%s round=%d document_language=%s "
        "foreign_prose=%d new_skills=%d cross_language=%s fired=%s",
        cv_id, round_no, document_language, len(trig.foreign_prose),
        len(trig.new_skills), trig.cross_language, trig.fired,
    )
    if not trig.fired:
        return after
    try:
        checks_fn = None
        if v2_shape_check:
            from applire.services.cv_v2 import language_shape_checks

            checks_fn = language_shape_checks(after)
        return await _review_cv_language(
            after, document_language, provider,
            keyword_ledger=keyword_ledger,
            budget=budget,
            chain_id="cv_language_recheck",
            checks_fn=checks_fn,
            posting_terms=posting_terms,
            rule_set=rule_set,
        )
    except Exception as exc:
        # #786 (WP-T): the whole pass failed — recorded like a failed review step.
        record_review_degradation("cv_language_recheck", "review", type(exc).__name__, 1)
        logger.error(
            "TERMINAL_LANGUAGE_RECHECK failed for CV %s — shipping the corrector's "
            "draft; the document-language check reports what it finds (%s)", cv_id, type(exc).__name__,
        )
        clog.debug(
            "TERMINAL_LANGUAGE_RECHECK failed for CV %s — shipping the corrector's "
            "draft; the document-language check reports what it finds", cv_id, exc_info=True,
        )
        return after

logger = logging.getLogger(__name__)
clog = content_logger(__name__)


def _critic_report_for_door(raw):
    """#702 — see ``outcome_critic.critic_report_for_door`` (local import: the
    critic module imports the provider layer)."""
    from applire.services.outcome_critic import critic_report_for_door

    return critic_report_for_door(raw)


def _project_bullets(source_project: dict) -> list[str]:
    """Collapse a source ProjectEntry into the flat bullet list
    TailoredProjectEntry renders. Order is stable and deduped.

    **ADR-082 clause 7 (2026-09-03, #659) — the description no longer rides
    alongside the detail it summarises.** A `ProjectEntry.description` is a prose
    summary OF THIS PROJECT; the responsibilities and achievements are the same
    project told in detail. Emitting the description as the first of N peer
    bullets therefore manufactures redundancy *deterministically*, before any
    model or dedup pass is involved — it is not a model failure and no dedup
    predicate is needed to prevent it. On the delivered CV that motivated #659
    this projection produced 4 of the 9 flagged redundant pairs, including the
    worst of them (the two bullets the issue calls "nearly identical
    sentence-for-sentence" are the description and the responsibility it
    summarises, containment 0.864 with a 12-token shared run).

    The description still leads when it is the ONLY content — #312's rule that a
    one-line project must carry text rather than an orphan bold heading is
    unchanged, and `project_has_content` still governs whether the entry renders
    at all.

    This is a correction to an existing projection, not a new post-processing
    pass, so ADR-058 clause 4's freeze does not bind it; and it removes content
    from no one — every responsibility and achievement still reaches the page.
    """
    bullets: list[str] = []
    detail = [
        item
        for key in ("responsibilities", "achievements")
        for item in source_project.get(key) or []
        if isinstance(item, str) and item.strip()
    ]
    desc = source_project.get("description")
    if isinstance(desc, str) and desc.strip() and not detail:
        bullets.append(desc.strip())
    for item in detail:
        bullets.append(item.strip())
    # Dedupe while preserving order.
    seen: set[str] = set()
    out: list[str] = []
    for b in bullets:
        if b not in seen:
            seen.add(b)
            out.append(b)
    return out


def _nest_projects(tailored: TailoredCVData, profile_json: dict) -> TailoredCVData:
    """Deterministically place each source ProjectEntry under its parent position
    (US187). The LLM tailors prose but never carries project→parent identity; this
    code-side step is the truthful, testable disposer (ADR-044 / ADR-046 boundary).

    For each source project:
      * resolve its ``associated_experience`` to a source WorkEntry id;
      * locate the matching TailoredWorkEntry by company+role (the same stable
        identity the section editor uses) and nest the project there;
      * anything else (no parent, parent is a volunteer activity, or no tailored
        work entry matches) goes to the standalone top-level list so it is never
        dropped.

    Returns a new TailoredCVData; the input is left unmutated.
    """
    source_projects = profile_json.get("projects") or []
    if not source_projects:
        return tailored

    # Map source work id → company/role so we can find the tailored counterpart.
    # `associated_experience` is an id on the reconcile path (ADR-046) but a
    # company/organisation NAME on the CV-extraction path (prompts/cv_extraction.py),
    # so we index work entries by both id and company name.
    #
    # ADR-072 clause 5: the company-name index is UNAMBIGUOUS ONLY, and a name
    # matching two or more tenures resolves to nothing. `setdefault` silently
    # picked whichever tenure came first in vault order, so a candidate promoted
    # inside one employer had the project nested under the WRONG role — evidence
    # from the senior tenure rendered under the junior one (reproduced
    # 2026-08-02). Falling through to the standalone project list is honest: it
    # never asserts an ownership the data does not support.
    work_by_id: dict[str, dict] = {}
    company_hits: dict[str, list[dict]] = {}
    for w in profile_json.get("work_experience") or []:
        wid = w.get("id")
        if wid:
            work_by_id[str(wid)] = w
        company = (w.get("company") or "").strip().lower()
        if company:
            company_hits.setdefault(company, []).append(w)
    work_by_company: dict[str, dict] = {
        c: ws[0] for c, ws in company_hits.items() if len(ws) == 1
    }

    data = tailored.model_dump()
    work_history = data.get("work_history") or []

    def _match_tailored_index(parent_work: dict) -> int | None:
        """Locate the TAILORED entry that renders ``parent_work``.

        By ``id`` — the identity ``assemble_tailored_cv`` establishes
        structurally on every tailored entry (E049/ADR-067), and the reason
        ``TailoredWorkEntry.id`` exists at all. Every sibling pass in this
        module (``_apply_role_facts``, ``_restore_ledger_bullets``) already
        matches this way; this one did not, and that was the residual half of
        ADR-072 clause 5: resolving the SOURCE entry by id and then throwing
        the id away to re-match the tailored side on company+role strings.
        With a rehire into the same title, "first match wins" put the current
        tenure's project under the tenure that ended years earlier (found by
        this branch's own adversarial pass, 2026-08-02).

        The string path survives only for legacy/id-less tailored data — the
        case ``TailoredWorkEntry.id``'s own docstring provides for ("Empty for
        legacy records / mock fixtures — nesting then matches on company+role
        instead") — and both of its branches are ambiguity-guarded: an
        association that cannot identify exactly one entry falls through to the
        standalone project list, which never asserts an ownership the data does
        not support.
        """
        wid = str(parent_work.get("id") or "")
        if wid and any(str(w.get("id") or "") for w in work_history):
            for idx, w in enumerate(work_history):
                if str(w.get("id") or "") == wid:
                    return idx
            # An id that names no tailored entry is not a licence to guess.
            return None

        company_l = (parent_work.get("company") or "").strip().lower()
        role_l = (parent_work.get("role") or "").strip().lower()
        if company_l and role_l:
            hits = [
                idx for idx, w in enumerate(work_history)
                if (w.get("company") or "").strip().lower() == company_l
                and (w.get("role") or "").strip().lower() == role_l
            ]
            if len(hits) == 1:
                return hits[0]
            if hits:
                return None  # two tenures, same title — indistinguishable
        if not company_l:
            return None
        hits = [
            idx
            for idx, w in enumerate(work_history)
            if (w.get("company") or "").strip().lower() == company_l
        ]
        return hits[0] if len(hits) == 1 else None

    from applire.services.ats_audit import _norm as _ats_norm
    from applire.services.bullet_cuts import log_deletion

    standalone: list[dict] = []
    for proj in source_projects:
        name = (proj.get("name") or "").strip()
        if not name:
            continue
        entry = TailoredProjectEntry(name=name, bullets=_project_bullets(proj)).model_dump()
        if not project_has_content(entry):
            # #312: a vault project with no description, responsibilities or
            # achievements has nothing to put under its heading, and every
            # template renders the heading unconditionally. Nesting it would
            # only manufacture the orphan bold line for the render guard to
            # remove again.
            log_deletion(
                "_nest_projects", "source project carries no bullet text", name,
            )
            continue

        parent_ref = proj.get("associated_experience")
        target_idx: int | None = None
        if parent_ref is not None:
            parent_key = str(parent_ref).strip()
            parent_work = work_by_id.get(parent_key) or work_by_company.get(
                parent_key.lower()
            )
            if parent_work is not None:
                target_idx = _match_tailored_index(parent_work)

        if target_idx is not None:
            # E049 charter run 11: the writer's response schema now carries nested
            # projects, so the writer may already have tailored THIS project onto
            # the entry — appending the vault copy next to it rendered the same
            # project heading twice with overlapping bullets. Same-name (fact,
            # normalised equality) ⇒ the reviewed, tailored version already on the
            # page wins; the verbatim copy is not appended.
            existing_names = {
                _ats_norm(p.get("name") or "")
                for p in work_history[target_idx].get("projects") or []
            }
            if _ats_norm(name) in existing_names:
                # Adversarial pass, Nougat build 3 (writer controls, area C):
                # this skip was written for ONE shape (the writer already
                # tailored this project; the vault's raw copy is redundant,
                # not lost) but fires identically on a DIFFERENT shape it
                # cannot tell apart — two DISTINCT vault ProjectEntry rows
                # that happen to share a normalised name, a plausible
                # pre-existing import/reconcile residual. In that shape the
                # SECOND row's own facts vanish from the delivered document,
                # and #424's own duplicate_project_pairs check cannot see it
                # either: by delivery there is only one rendered copy, so
                # there is no pair to flag. Log it, so the loss this file's
                # own #424 docstring warns about ("dropping one of two
                # same-named entries risks deleting bullets only the dropped
                # copy carries") is at least visible, matching the "never
                # silent" standard `_suppress_duplicate_project_bullets`
                # already holds itself to in this module.
                log_deletion(
                    "_nest_projects",
                    "same-name nested-project skip",
                    name,
                    role_id=str(work_history[target_idx].get("id") or ""),
                )
                continue
            # Writer collector #672 line 100 (founder's edge UAT 2026-09-18) — the
            # WRONG-CONTAINER half of the same duplicate. The skip above covers
            # "the writer already nested this project"; it cannot see the writer
            # having placed the SAME project in the top-level `projects` list
            # while the vault ties it to this role. `_nest_projects` deduplicates
            # by normalised name WITHIN each destination bin and never ACROSS
            # them — the gap `ats_audit.duplicate_project_pairs`' own docstring
            # names, and on the delivered document both `duplicate-project` and
            # `duplicate-bullets` FAILED while the CV shipped anyway.
            #
            # Resolved by the two rules this module already owns rather than by a
            # new one: ADR-067 gives the CONTAINER decision to code ("the LLM
            # tailors prose; code disposes"), and the branch above already ruled
            # that the reviewed, tailored copy wins over the vault's verbatim one.
            # So the writer's copy is MOVED into its owning role — not deleted and
            # not replaced by the verbatim copy — which keeps the tailored prose,
            # renders the entity exactly once, and loses no bullet at all.
            # ADR-082 clause 1 permits it: "is this project the same entity as
            # that one" is a question about NAMES, a fact the deterministic layer
            # may compute.
            writer_top = data.get("projects") or []
            moved_idx = next(
                (
                    i
                    for i, p in enumerate(writer_top)
                    if isinstance(p, dict)
                    and _ats_norm(p.get("name") or "") == _ats_norm(name)
                ),
                None,
            )
            if moved_idx is not None:
                moved = writer_top.pop(moved_idx)
                logger.info("TAIL_RELOCATE (#672 L100) pass=_nest_projects predicate="
                    "top-level copy of a role-tied project role_id=%r",
                    str(work_history[target_idx].get("id") or ""),
                )
                clog.debug(
                    "TAIL_RELOCATE (#672 L100) pass=_nest_projects predicate="
                    "top-level copy of a role-tied project role_id=%r moved=%r",
                    str(work_history[target_idx].get("id") or ""),
                    moved.get("name") or name,
                )
                work_history[target_idx].setdefault("projects", []).append(moved)
                continue
            work_history[target_idx].setdefault("projects", []).append(entry)
        else:
            # #672 line 100, second shape: the vault leaves this project UNTIED,
            # so it lands here — while the writer has already nested its own copy
            # under a role. Rendering the standalone copy too is the same
            # cross-container duplicate, produced by the other half of the same
            # blind spot, so the same rule applies one container over: a project
            # already rendered inside a role is not rendered again at the top
            # level. Recomputed per iteration because an earlier source project in
            # this very loop may have been the one that nested the name.
            nested_names = {
                _ats_norm(p.get("name") or "")
                for w in work_history
                for p in (w.get("projects") or [])
                if isinstance(p, dict)
            }
            already = [
                _ats_norm(p.get("name") or "")
                for p in list(data.get("projects") or []) + standalone
            ]
            if _ats_norm(name) in already:
                # Same defect, standalone-container branch — see the nested
                # branch's comment above.
                log_deletion(
                    "_nest_projects", "same-name standalone-project skip", name,
                )
                continue
            if _ats_norm(name) in nested_names:
                log_deletion(
                    "_nest_projects",
                    "already rendered inside a role (#672 L100)",
                    name,
                )
                continue
            standalone.append(entry)

    _suppress_duplicate_project_bullets(work_history)

    data["work_history"] = work_history
    # #312: the writer's own standalone projects (build_projects_prompt) can also
    # arrive with an empty `bullets` list — the response schema permits it. Same
    # rule, same predicate: no bullets, no heading.
    data["projects"] = [
        p
        for p in (data.get("projects") or []) + standalone
        if project_has_content(p)
    ]
    return TailoredCVData.model_validate(data)


def _suppress_duplicate_project_bullets(work_history: list[dict]) -> None:
    """#169: the LLM often emits the same sentence twice — once as a role bullet and
    once inside the project nested under that role (the segmented per-entry writer
    emits ``bullets`` and ``projects`` in one JSON, so overlap is structural). Drop
    each nested-project bullet whose normalized form equals any of the PARENT role's
    own bullets. Deterministic; reuses ``ats_audit._norm`` (NFKC + dash→space +
    casefold) so "Code-Review" ≡ "code review".

    **#312 (2026-08-07) — a project this pass empties is now DROPPED.** The
    original rule kept it ("US187: the heading still carries the project"), and
    charter run #7 showed what that produces: ``SAP-Rollout bei Rasselstein``
    as a bold heading over nothing, one line under the role bullet that had
    just absorbed its only sentence. A heading carries nothing; the fact is not
    lost, it is on the parent role. ``cv_budget.condense_to_budget`` already
    drops a project whose last bullet it cuts — this is the same rule at the
    other pass that can empty one. Both log the deletion (never silent).

    Mutates ``work_history`` in place; standalone projects are never deduped
    against a role, but a standalone project that arrives content-free is
    dropped by the same #312 rule in the caller / render guard.
    """
    from applire.services.ats_audit import _norm
    from applire.services.bullet_cuts import log_deletion

    for w in work_history:
        role_norms = {
            _norm(b) for b in (w.get("bullets") or []) if isinstance(b, str) and b.strip()
        }
        surviving: list[dict] = []
        for proj in w.get("projects") or []:
            if not isinstance(proj, dict):
                surviving.append(proj)
                continue
            if role_norms:
                proj["bullets"] = [
                    b
                    for b in (proj.get("bullets") or [])
                    if not (isinstance(b, str) and _norm(b) in role_norms)
                ]
            if not project_has_content(proj):
                log_deletion(
                    "_suppress_duplicate_project_bullets",
                    "project left with no bullet text",
                    proj.get("name") or proj,
                    role_id=str(w.get("id") or ""),
                )
                continue
            surviving.append(proj)
        if w.get("projects") is not None:
            w["projects"] = surviving


_QUAL_NORM_RE = re.compile(r"[^\w]+", re.UNICODE)


def _qualification_forms(*parts: str) -> set[str]:
    """Normalised spellings of one qualification: the name alone and the name with
    its awarding body, punctuation folded ("Industriemeister Metall (IHK)" ==
    "Industriemeister Metall" + "IHK")."""
    def norm(x: str) -> str:
        return " ".join(_QUAL_NORM_RE.sub(" ", (x or "").casefold()).split())

    name, *bodies = parts
    forms = {norm(name)}
    forms |= {norm(f"{name} {b}") for b in bodies if b}
    # Sorbet WP-Q3 (#835:172/193/277, delivery 2026-11-15): the record's OWN
    # awarding body written into its name — "Industriemeister Metall (IHK)" with
    # issuing_organization "IHK" — is the same qualification as the bare
    # "Industriemeister Metall" an education row with no institution records.
    # Only a parenthetical equal to one of this record's bodies is folded; any
    # other parenthetical ("(Schweißtechnik)") is part of the name.
    body_norms = {norm(b) for b in bodies if b}
    for m in re.finditer(r"\(([^()]*)\)", name or ""):
        if norm(m.group(1)) in body_norms:
            forms.add(norm(name[: m.start()] + " " + name[m.end():]))
    return {f for f in forms if f}


def _year(value) -> str:
    m = re.search(r"(19|20)\d{2}", str(value or ""))
    return m.group(0) if m else ""


def _certification_is_an_education_entry(cert: dict, education: Sequence) -> bool:
    """786:240 (panel + delivery F10, build 3): the vault can record one
    qualification twice — "Industriemeister Metall (IHK)" as a certification AND as
    an education entry (degree "Industriemeister Metall", institution "IHK") — and
    the CV then printed it in Ausbildung and Zertifizierungen. A lexical identity
    fact (ADR-062 cl. 1): the same normalised name (alone or with its awarding body)
    and, where both carry a year, the same year. The education entry keeps it; no
    fact leaves the page."""
    if not education:
        return False
    c_forms = _qualification_forms(cert.get("name") or "", cert.get("issuing_organization") or "")
    c_year = _year(cert.get("date_obtained"))
    for e in education:
        degree = getattr(e, "degree", "") or ""
        if not degree:
            continue
        e_forms = _qualification_forms(degree, getattr(e, "institution", "") or "")
        if not (c_forms & e_forms):
            continue
        e_year = _year(getattr(e, "end_date", None))
        if c_year and e_year and c_year != e_year:
            continue
        return True
    return False


def _apply_certifications(tailored: TailoredCVData, profile_json: dict) -> TailoredCVData:
    """Deterministically copy the Master Profile's certifications verbatim into
    ``tailored.certifications`` (PQ F7 / ADR-040 truthfulness).

    Certifications are FACTUAL data, like contact info — never routed through an
    LLM JSON schema. A pure copy (no LLM, no I/O). Which entries it copies was
    settled before the writer ran (ADR-112: ``certificate_choice.MARKER`` on the
    generation profile; without the marker, all of them). It is
    called after the LLM tailoring step(s) in both the single-call and segmented
    generation paths, mirroring ``_nest_projects``. Returns a new TailoredCVData;
    the input is left unmutated.

    ADR-061 clause 3: an ``unconfirmed`` certification is excluded — it cannot
    back a CV line. Never fabricated as a drop either; the candidate's own
    profile-confirmation action is what promotes it, not a CV render. The
    status check is THE shared one (``stance.entry_is_claimable``), not a local
    copy of the literal (ADR-061 amended 2026-08-08 clause 2).
    """
    from applire.services.profile.reconcile.stance import entry_is_claimable

    from applire.services.certificate_choice import printed_entries

    source_certs = printed_entries(profile_json, [
        c for c in (profile_json.get("certifications") or [])
        if entry_is_claimable(c) and not _certification_is_an_education_entry(c, tailored.education)
    ])
    if not source_certs:
        return tailored
    return tailored.model_copy(
        update={"certifications": [TailoredCertification.model_validate(c) for c in source_certs]}
    )


# E049 / ADR-067 clause 3: `_enforce_work_order` (#118) and `_backfill_work_ids`
# (E042/US238) are DELETED, not relocated. The writer no longer emits entries at
# all — assemble_tailored_cv joins prose onto the vault's sorted work list, so
# document order is the vault order structurally, and every tailored entry carries
# its vault id by construction. Both passes' reasons to exist disappeared with the
# fields they repaired.


def _leadership_kind(vault_entry: dict) -> str | None:
    from applire.services.profile.role_facts import leadership_kind

    return leadership_kind(vault_entry)


def _apply_role_facts(
    tailored: TailoredCVData,
    profile_json: dict,
    *,
    preseed: "PreseedPlan | None" = None,
) -> TailoredCVData:
    """#328 (ADR-062 clause 1) — deterministically copy each work entry's
    quantified role facts (``team_size`` / ``budget_managed`` /
    ``industry_context``) from the vault ``WorkEntry`` onto the matching
    tailored entry, so they can be rendered as document furniture (a per-role
    sub-header line) independent of the writer LLM's prose.

    These three fields were captured by the CV-import extractor, carried
    through reconciliation, asked for by the interview and verified by the
    response reviewer, and counted toward profile completeness — but had ZERO
    readers on the generation side.

    **This pass is the ONLY writer, and that is enforced structurally rather
    than by instruction.** The three fields are written from the vault on every
    tailored entry *unconditionally* — including as ``None`` when the vault is
    silent, when no vault entry matches the tailored entry's id, and when the
    profile carries no work history at all. Do not add an early return that
    skips the write: that leaves whatever the draft happened to carry in place.

    The reason this must fail safe rather than fail open: these values render as
    document **furniture** (a labelled per-role sub-header), which presents them
    to a recruiter as authoritative structured data rather than as prose a
    reader discounts as authored — so a wrong value here costs more than a wrong
    sentence. It is not sufficient that the writer prompt's schema omits these
    fields: ``TailoredWorkEntry`` carries them, Pydantic's default ``extra``
    policy accepts them, and #229 is this repository's own precedent for a
    prompt schema acting as a dead control. An instruction is not a guarantee.

    Matched by the SAME work-entry ``id`` identity ``assemble_tailored_cv``
    establishes structurally (E049/ADR-067 — never matched by company-name
    string, which risks a wrong role's figures on a re-hire /
    same-employer-twice profile). Mirrors ``_apply_certifications``: pure
    passthrough, no LLM, no I/O. Returns a new TailoredCVData; the input is
    left unmutated.

    **ADR-062 clause 1 amended 2026-09-18 (#724, founder ruling W-1).** The
    delivered German CV rendered ``Branche: …`` in English on all eight roles,
    because this pass copies the vault's own wording and the last language
    authority ran before it. The furniture is now shown in the document's
    language: ``industry_context`` is carried through the SAME ADR-038 language
    pass as every bullet (:func:`_plan_language_preseed`) and this pass writes the
    settled rendering when the plan has one.

    The single-writer guarantee above is preserved rather than weakened, and
    structurally so: the value is still written on EVERY entry unconditionally,
    and still only from the vault or from the plan — **never** from whatever the
    draft happened to carry. A model that invented an industry line in the draft
    still cannot launder it onto the page; only a value this plan put in front of
    the language pass, verbatim from the vault, can come back translated.
    """
    vault_by_id: dict[str, dict] = {
        str(w.get("id") or ""): w
        for w in (profile_json.get("work_experience") or [])
        if isinstance(w, dict) and w.get("id")
    }
    if not tailored.work_history:
        return tailored

    changed = False
    new_work: list[TailoredWorkEntry] = []
    for w in tailored.work_history:
        # No match is NOT a reason to skip the write — an unmatched or re-keyed
        # entry would otherwise be a laundering path for a drafted value.
        vault_entry = (vault_by_id.get(w.id) if w.id else None) or {}

        team_size = vault_entry.get("team_size")
        # ``isinstance`` rather than truthiness: 0 is a real answer ("no direct
        # reports"), and the vault is authoritative without being trusted to be
        # well-typed. ``bool`` is an int subclass and is not a headcount.
        team_size = team_size if isinstance(team_size, int) and not isinstance(team_size, bool) else None
        # Q8-6 (founder ruling, WP-Q8): a role whose bullet still names a size
        # the person corrected prints no leadership line (never both numbers).
        from applire.services.profile.size_correction import size_line_withheld

        if vault_entry and size_line_withheld(vault_entry):
            team_size = None
        # #382 (PO decision 2026-08-08, Option A): a budget wording that states
        # no unit does not reach the document at all. "6000000" is six million of
        # *something*, and this line is furniture — read as authoritative
        # structured data rather than as prose a reader discounts — so the only
        # honest renderings are "ask" and "say nothing"; a guessed currency would
        # be fabrication. The VAULT keeps the value (real testimony; the ADR-069
        # scope floor still counts it) and it re-enters this line the moment a
        # unit is confirmed. The omission is never silent: the Health hub raises
        # it and the master profile page offers the fix at the field.
        budget_managed = vault_entry.get("budget_managed") or None
        if budget_needs_unit(budget_managed):
            budget_managed = None
        # #759 (ruling E5-2): the settled rendering the #724 preseed accepted (its
        # figures checked against the vault's) — never a value the draft carried.
        if budget_managed and preseed is not None:
            settled_budget = preseed.budget_managed.get(w.id or "")
            if settled_budget:
                budget_managed = settled_budget
        industry_context = vault_entry.get("industry_context") or None
        if industry_context and preseed is not None:
            settled_industry = preseed.industry_context.get(w.id or "")
            if settled_industry:
                industry_context = settled_industry

        # Ruling Q-2 / MD-Q5 (Sorbet WP-Q1): the kind the headcount counts is the
        # vault entry's STORED kind (the person's answer to the kind question —
        # role_facts.leadership_kind), written under the same single-writer
        # rule: never from the draft, never from bullet prose.
        leadership_kind = (
            _leadership_kind(vault_entry) if vault_entry and team_size else None
        )

        if (w.team_size, w.budget_managed, w.industry_context, w.leadership_kind) == (
            team_size, budget_managed, industry_context, leadership_kind
        ):
            new_work.append(w)  # already correct — nothing to write
            continue

        changed = True
        new_work.append(w.model_copy(update={
            "team_size": team_size,
            "budget_managed": budget_managed,
            "industry_context": industry_context,
            "leadership_kind": leadership_kind,
        }))

    if not changed:
        return tailored
    return tailored.model_copy(update={"work_history": new_work})


def _cap_bullets(
    bullets: list[str],
    max_bullets: int,
    *,
    concept_groups: Sequence[Sequence[str]] = (),
    external_text: str = "",
    context: dict | None = None,
    pinned: set[int] = frozenset(),
    demanded_groups: Sequence[Sequence[str]] = (),
    narrative_external_text: str = "",
    coverage_demanded_groups: Sequence[Sequence[str]] = (),
    evidence_external_text: str | None = None,
) -> list[str]:
    """Trim ``bullets`` down to ``max_bullets``, sharing ONE ranking
    implementation with ``cv_budget.condense_to_budget`` — both delegate to
    :func:`applire.services.bullet_cuts.rank_cuts` (ADR-066: one logical
    operation, one implementation; these two drifted apart before #377).

    Cut order: a bullet that is the sole carrier of a claimable Keyword-Ledger
    concept goes LAST (ADR-072 clause 1); then bullets carrying NO quantified
    figure (:func:`applire.services.load_bearing.bullet_carries_figure`, #377 /
    ADR-067 clause 4); then, within an equal status, the later-listed bullet
    first, so the earliest (typically strongest) bullets survive.

    This is the pass that lost #423. The Weberit role's logged ceiling was
    ``max 5 (tier: top)`` against 6 settled bullets, and *"Verantwortung für
    den Sauberraumbereich (Kunststoff- und Kosmetik-Verpackungen) seit 2021"*
    — the candidate's only packaging evidence, against a packaging
    manufacturer's JD — ranked last on both of the then-existing criteria: a
    bare year is not a quantified figure, and it was listed last. No prompt
    change could reach it, because the content was already approved by every
    reviewer when this pass deleted it.

    ``concept_groups`` is ``BudgetResult.claimable_concepts`` (one group per
    claimable ledger entry) and ``external_text`` is the rest of the document —
    a concept carried there is covered whatever happens here. Both default to
    empty, in which case the ranking is exactly #377's and this function
    behaves as it did before ADR-072.

    #377: deterministic code may cap and order, but it may not choose which
    evidence is STRONGEST by keyword-ledger proxy -- whether a bullet carries
    a figure is a FACT (ADR-062 clause 1), computed via the shared extractor,
    not a guess from whether the bullet happens to repeat a ledger surface
    form. The prior ``is_hit`` (ledger-keyword) ranking is retired: it cut a
    real, quantified safety-ratio bullet ("Unfallquote (LTIF) von 8,2 auf 3,1
    gesenkt") ahead of keyword-bearing filler that carried no number at all.
    The model's own bullet ORDER is preserved as its own relevance judgement
    within each figure-status tier -- this pass only caps, it never reorders
    beyond what the tie-break requires.

    Unlike the restore-path reordering in ``_restore_ledger_bullets`` (which
    intentionally regroups hits-first), this preserves the SURVIVORS' original
    relative order -- entries this pass didn't otherwise touch must not have
    their bullet order perturbed, only cut down to size.

    No-op (returns ``bullets`` unchanged, same object) when already within budget.
    """
    if len(bullets) <= max_bullets:
        return bullets
    from applire.services.bullet_cuts import apply_cuts, log_cuts, rank_cuts

    # Ascending (carries_figure, -order) below the coverage criterion rank_cuts
    # prepends: figure-less (False) sorts before figure-bearing (True); within a
    # tie, the higher (later) order sorts first -- i.e. later-listed first.
    cuts = rank_cuts(
        bullets,
        [(bullet_carries_figure(b), -i) for i, b in enumerate(bullets)],
        keep=max_bullets,
        concept_groups=concept_groups,
        external_text=external_text,
        # ADR-077 clause 4: fact-pin carriers never enter the removable set.
        pinned=pinned,
        # ADR-072 clause 4 amended 2026-09-08 (#666): neither does the earliest
        # narrative carrier of a concept this round's demands will raise again.
        demanded_groups=demanded_groups,
        narrative_external_text=narrative_external_text,
        # ADR-072 amended 2026-09-17 (#415, ruling W-1): the coverage demand's answer is
        # exempt too (its own corpus is the whole document), and the sole-carrier TIER
        # reads the corpus the delivered `narrative-evidence` check grades. This is the
        # pass whose 2026-09-11 deletion produced that check's own `fail`.
        coverage_demanded_groups=coverage_demanded_groups,
        evidence_external_text=evidence_external_text,
    )
    log_cuts("_cap_bullets", cuts, ceiling=max_bullets, **(context or {}))
    return apply_cuts(bullets, cuts)


def _restore_ledger_bullets(
    tailored: TailoredCVData,
    profile_json: dict,
    keyword_ledger: list[dict] | None,
    budget: "BudgetResult | None",
    pins: Sequence = (),
    preseed: "PreseedPlan | None" = None,
    document_language: str | None = None,
) -> TailoredCVData:
    """#234 (Tiramisu founder-acceptance F1/F2) — deterministic post-draft guard.

    Ground truth: a vault work entry had 9 responsibilities (5 interview-elicited,
    mapping 1:1 to JD requirements); the tailored CV kept only the 4 generic
    LinkedIn-baseline bullets the LLM writer preferred. The Keyword Ledger prompt
    block (ADR-048) only ever surfaces a GENERIC claimable-terms list — nothing
    guarantees any specific vault bullet survives the writer's own selection, and
    the bounded coverage-review loop (#122) can only ask the writer to reword a
    *sentence*, never restore a whole dropped bullet.

    Uses THE shared presence predicate (``ats_audit.surface_present`` via
    ``keyword_ledger.verified_missing_claimable`` — #122: "the loop that grades is
    the loop that heals") to find claimable concepts verifiably ABSENT from the
    whole tailored document, then restores — VERBATIM, never rephrased — any vault
    responsibility/achievement bullet of the OWNING work entry that carries one of
    them. Restoration happens within that entry's ``RoleBudget.max_bullets``
    ceiling (E042/US237, ADR-051 §3): generic no-hit tailored bullets yield first
    when the ceiling is tight, and every entry's final bullet order is put
    ledger-hit-first — the same rule a later page-overrun ``condense_to_budget``
    pass already uses (no-hit + later-listed cut first), so evidence never gets
    cut before filler.

    A concept is restored at most once (into the first entry — reverse-
    chronological order — whose vault text carries it), so a second pass over an
    already-restored document is a no-op. Pure; ``tailored`` is left unmutated.

    Ceiling enforcement is unconditional, not restoration-conditional (friction
    finding adjacent to #234): EVERY work entry is capped at its
    ``RoleBudget.max_bullets`` even when this pass restored nothing into it, since
    upstream (the writer, or the #122 coverage-review loop asking for a reworded
    sentence) has no ceiling awareness of its own and can leave an entry over
    budget with no restoration ever happening. Figure-less bullets are cut before
    figure-bearing bullets (#377 / ADR-067 clause 4 — see ``_cap_bullets``),
    later-listed before earlier — mirrors ``cv_budget.condense_to_budget``'s cut
    order exactly. Entries already within budget keep their original bullets
    AND order untouched.

    **ADR-072 amended 2026-09-18 (#724) — "verbatim" is verbatim INTO the draft.**
    The SELECTION above now also runs before ``_review_cv_language``
    (:func:`_plan_language_preseed`), so the language pass translates a restored
    bullet like any other. This function keeps everything else: the same selection
    instrument (``ledger_restore.select_restore_candidates`` — ADR-066, one
    definition), the ordering, the ceiling, and clause 4's logging. ``preseed``,
    when given, does two things and nothing else: a vault bullet it already placed
    is never selected again (or the document would carry the translation AND the
    English original), and the settled translation is carried into this pass's
    ordering as the restoration it is, so the delivered order and the delivered
    ceiling are the ones this ADR already specifies.

    **ADR-072 amended 2026-09-19 (#724 residual, delivery-run probe re-run,
    M-27) — on a cross-language document this function's OWN selection call
    (below) is never injected.** It still runs — the ceiling enforcement below
    needs the coverage picture regardless — but a candidate it finds here is
    always a SECOND derivation, made against the document AFTER the language
    pass, and ``select_restore_candidates``' presence predicate is a
    same-script instrument (ADR-066/067): it cannot see that a concept
    already narrated pre-pass is still covered once translation changes its
    surface form (the class #672 L102 closed for skill chips). A concept
    ``preseed.bullets_already_covered`` recorded as covered pre-pass is
    dropped silently; anything else this second derivation finds is logged
    (``LANGUAGE_RESTORE_SKIPPED``) and left for the ``document-language`` /
    ``narrative-evidence`` checks — never restored, because restoring it here
    would always land untranslated, past the last chance to fix that. A
    same-language document (or a generation where the #724 preseed never ran,
    ``preseed is None``) is entirely unaffected — this whole block is inert.
    """
    if not keyword_ledger:
        return tailored

    from applire.services.ats_audit import _norm, surface_present  # noqa: F401
    from applire.services.ledger_restore import select_restore_candidates
    from applire.services.load_bearing import stringify_draft

    # NOTE: deliberately no early return when nothing is selected — an entry can
    # still be over its RoleBudget ceiling with nothing left to restore (the #122
    # coverage-review loop pushing an ADD with no ceiling awareness of its own),
    # and the per-entry loop below must run to enforce that ceiling regardless.
    draft_json = tailored.model_dump(mode="json")
    candidates = select_restore_candidates(
        draft_json,
        profile_json,
        keyword_ledger,
        budget,
        exclude=preseed.excluded_vault_norms() if preseed is not None else None,
    )

    # #724 residual (M-27): a cross-language document's tail may not inject a
    # vault bullet this SECOND derivation finds — see the docstring amendment
    # above. Gated on `preseed is not None` so a generation where the #724
    # preseed never ran (feature off, `CV_LANGUAGE_REVIEW_MAX_RETRIES <= 0`)
    # keeps the exact pre-#724 tail behaviour.
    if preseed is not None and document_language is not None and candidates:
        vault_cross_language = (
            _vault_dominant_language(profile_json) != document_language
        )
        if vault_cross_language:
            already_covered = preseed.bullets_already_covered
            for eid, cands in candidates.items():
                for cand in cands:
                    if cand.concept in already_covered:
                        continue
                    logger.info("LANGUAGE_RESTORE_SKIPPED (#724 residual, ADR-072 "
                        "amended 2026-09-19) entry=%s — this "
                        "tail's own restore candidate is never injected on a "
                        "cross-language document (it would land verbatim, "
                        "past the language pass); left to the "
                        "document-language / narrative-evidence checks",
                        eid,
                    )
                    clog.debug(
                        "LANGUAGE_RESTORE_SKIPPED (#724 residual, ADR-072 "
                        "amended 2026-09-19) entry=%s concept=%s — this "
                        "tail's own restore candidate is never injected on a "
                        "cross-language document (it would land verbatim, "
                        "past the language pass); left to the "
                        "document-language / narrative-evidence checks",
                        eid, cand.concept,
                    )
            candidates = {}

    claimable_forms: tuple[str, ...] = budget.claimable_forms if budget is not None else ()

    def _is_hit(text: str) -> bool:
        if not claimable_forms:
            return False
        n = _norm(text)
        return bool(n) and any(surface_present(f, n) for f in claimable_forms)

    changed = False
    new_work: list[dict] = []

    # ADR-072 clause 1 needs a whole-document coverage picture, so the cap can
    # tell "this bullet is the only place the concept appears" from "it is
    # repeated in the skills list". Everything outside work_history is fixed
    # (no pass below cuts it); the work entries are rebuilt per iteration from
    # the entries already processed plus the ones still untouched, so a cut
    # made in an earlier entry is correctly absent from the picture.
    concept_groups = budget.claimable_concepts if budget is not None else ()
    demanded_groups = budget.demanded_concepts if budget is not None else ()
    coverage_demanded_groups = (
        budget.coverage_demanded_concepts if budget is not None else ()
    )
    non_work = {k: v for k, v in draft_json.items() if k != "work_history"}
    pending_dumps = [w.model_dump(mode="json") for w in tailored.work_history]

    def _external_text(index: int, entry_dict: dict) -> str:
        """Everything the cap at ``index`` cannot itself remove.

        The entry's OWN non-bullet text counts as external — a concept named in
        the position title or the entry summary is covered whatever this cap
        decides. Both ceiling enforcers below use this, so they cannot disagree
        about what "covered elsewhere" means.
        """
        if not concept_groups:
            return ""
        others = new_work + [{**entry_dict, "bullets": []}] + pending_dumps[index + 1:]
        return stringify_draft({**non_work, "work_history": others})

    def _narrative_external_text(index: int, entry_dict: dict) -> str:
        """The same slice, restricted to NARRATIVE text — work-entry bullets and
        nested-project bullets, nothing else (#666).

        Built through ``keyword_ledger._tailored_narrative_texts``, the ONE definition
        of "narrative space" the under-claim signal and ``cv_coverage_budget`` already
        share (ADR-066). The distinction is load-bearing: the whole-document
        ``_external_text`` above counts a skills tag as coverage, and a cap that does
        cannot honour a demand whose own rule is *"a skills-list entry does NOT satisfy
        this"*.
        """
        if not concept_groups:
            return ""
        from applire.services.ats_audit import join_corpus_fragments
        from applire.services.keyword_ledger import (
            _tailored_narrative_texts,
            narrative_corpus_view,
        )

        others = new_work + [{**entry_dict, "bullets": []}] + pending_dumps[index + 1:]
        # #415 follow-up (2026-09-17, adversarial pass on PR #720): `join_corpus_fragments`,
        # not a bare "\n".join — a newline does not survive `_norm`'s whitespace collapse,
        # so two unrelated bullets could otherwise spell out a claimable concept across
        # their boundary.
        return join_corpus_fragments(
            _tailored_narrative_texts(narrative_corpus_view({"work_history": others}))
        )

    def _evidence_external_text(index: int, entry_dict: dict) -> str:
        """The corpus the DELIVERED ``narrative-evidence`` check grades as evidence
        (ADR-072 clause 1 amended 2026-09-17, #415, founder rulings W-1 / W-1b).

        The narrative slice above PLUS the composed document's vault-joined
        ``languages`` / ``certifications`` / ``education`` sections — built through
        ``cv_gap_hints.structured_section_texts``, the same function (and therefore the
        same ``_STRUCTURED_SECTIONS`` constant) ``verified_narrative_underclaim`` uses,
        so there is no second list of section names to drift (ADR-066).

        ``skills`` and ``summary`` stay OUT, which is ADR-076 clause 5's founding rule:
        a tag is not evidence. That exclusion is the whole point — on 2026-09-11 the cap
        read the skills tag "ISO 9001" as coverage, deleted the role's only ISO-9001
        bullet at ``sole_carrier=False``, and the delivered report then reported the
        concept as claimed-but-not-evidenced. The structured sections are IN for the
        mirror-image reason (RULING W1-3): a recruiter reads "Deutsch — Muttersprache"
        under LANGUAGES as evidence, so a bullet restating it is not a sole carrier and
        must not be protected at a quantified bullet's expense.
        """
        if not concept_groups:
            return ""
        from applire.services.ats_audit import join_corpus_fragments
        from applire.services.cv_gap_hints import structured_section_texts

        return join_corpus_fragments(
            [
                _narrative_external_text(index, entry_dict),
                *structured_section_texts(draft_json),
            ]
        )

    for w_index, w in enumerate(tailored.work_history):
        w_dict = w.model_dump(mode="json")
        eid = str(w_dict.get("id") or "")
        existing_bullets = [b for b in (w_dict.get("bullets") or []) if isinstance(b, str)]
        existing_norms = {_norm(b) for b in existing_bullets}

        # #315 follow-up: a restored bullet answering a LOAD-BEARING concept is
        # tracked separately from every other restoration, so it can be placed
        # ahead of generic pre-existing hits before the ceiling cap below --
        # see that cap's comment for why this split exists.
        restored_load_bearing: list[str] = []
        restored_other: list[str] = []
        for cand in candidates.get(eid, ()):  # ADR-066: one selection instrument
            if cand.load_bearing:
                restored_load_bearing.append(cand.vault_text)
            else:
                restored_other.append(cand.vault_text)
            existing_norms.add(_norm(cand.vault_text))

        # ADR-072 amendment 2026-09-18 (#724): a bullet the preseed placed BEFORE
        # the language pass is a restoration that already happened, and it is
        # ordered here as one — otherwise moving the restore earlier would
        # silently drop #234's hit-first order and #315's load-bearing placement
        # for exactly the entries the restore touched. Matched by the SETTLED
        # text, so a reorder inside the language pass cannot break it; a later
        # terminal-round REWORDING drops the bullet back to ordinary status,
        # which costs it this priority and nothing else.
        if preseed is not None:
            settled = preseed.settled_by_norm(eid)
            if settled:
                carried_over: list[str] = []
                for b in existing_bullets:
                    placed = settled.get(_norm(b))
                    if placed is None:
                        carried_over.append(b)
                    elif placed.load_bearing:
                        restored_load_bearing.append(b)
                    else:
                        restored_other.append(b)
                existing_bullets = carried_over

        rb = budget.roles.get(eid) if budget is not None else None
        restored = restored_load_bearing + restored_other

        if restored:
            changed = True
            # #315 follow-up (coordinator finding): the naive `existing_hits +
            # restored` order let the ceiling cap below silently cancel a
            # restoration whenever a role's PRE-EXISTING hit bullets already
            # filled max_bullets -- exactly the real charter run #7 shape
            # (Weberit shipped at its 5-bullet ceiling). A restored
            # LOAD-BEARING bullet is placed ahead of every generic
            # pre-existing hit, because a generic hit is not entitled to bump
            # a figure a hiring reviewer checks for by name. A restored
            # NON-load-bearing bullet keeps the ORIGINAL ordering (after
            # existing hits), so #234's established behaviour for the common
            # case is unchanged -- only load-bearing restorations get the
            # stronger placement.
            existing_hits = [b for b in existing_bullets if _is_hit(b)]
            no_hits = [b for b in existing_bullets if not _is_hit(b)]
            hits = restored_load_bearing + existing_hits + restored_other
            ordered = hits + no_hits
            if rb is not None and len(ordered) > rb.max_bullets:
                # THE shared ranking (ADR-072 clause 1 / ADR-066), not a
                # positional truncation. An earlier revision cut `ordered` by
                # position on the argument that the order above is already
                # coverage-aware, because ``no_hits`` sit last and yield first.
                # That holds only until ``no_hits`` runs out: past that point
                # the cut eats ``existing_hits`` positionally, and `_is_hit` --
                # "does this bullet contain ANY claimable surface form" -- can
                # neither tell a concept's sole carrier from a bullet repeating
                # a term the skills list already carries, nor emit clause 4's
                # WARNING, because it never computes sole-carrier status at
                # all. Two enforcers of one rule, one of them unaware of it
                # (found by this branch's own adversarial pass, 2026-08-02).
                #
                # The #315 priority is preserved by CARRYING it in the tier key
                # rather than in the list order: a restored load-bearing bullet
                # outranks a pre-existing hit, which outranks a no-hit. Coverage
                # sits above all three, which is not a conflict in practice --
                # a load-bearing restoration is restored precisely because its
                # concept was verifiably absent, so it is a sole carrier too.
                from applire.services.bullet_cuts import apply_cuts, log_cuts, rank_cuts
                from applire.services.pin_reach import bullet_pin_carrier_indices

                lb = set(restored_load_bearing)
                cuts = rank_cuts(
                    ordered,
                    # Ascending = cut FIRST, so each flag is written so that the
                    # thing worth KEEPING is True: a load-bearing restoration
                    # sorts last of all, a claimable hit after a no-hit, and
                    # within a tier the later-listed bullet yields first.
                    [(b in lb, _is_hit(b), -i) for i, b in enumerate(ordered)],
                    keep=rb.max_bullets,
                    concept_groups=concept_groups,
                    external_text=_external_text(w_index, w_dict),
                    # ADR-077 clause 4: fact-pin carriers are partitioned out.
                    pinned=bullet_pin_carrier_indices(
                        ordered, entry_id=eid, pins=pins
                    ),
                    # ADR-072 clause 4 amended 2026-09-08 (#666): so is the earliest
                    # narrative carrier of a concept the round's demands will raise
                    # again. Both ceiling enforcers in this function get it, or the
                    # restore path would silently undo what the cap path protects.
                    demanded_groups=demanded_groups,
                    narrative_external_text=_narrative_external_text(w_index, w_dict),
                    # #415 (2026-09-17): this branch is ceiling enforcer 2 of 3 and gets
                    # both halves too, or the restore path would silently undo what the
                    # cap path protects — the same reason amendment 2 of 2026-08-02 gave.
                    coverage_demanded_groups=coverage_demanded_groups,
                    evidence_external_text=_evidence_external_text(w_index, w_dict),
                )
                log_cuts(
                    "_restore_ledger_bullets", cuts,
                    work_entry_id=eid, ceiling=rb.max_bullets,
                )
                ordered = apply_cuts(ordered, cuts)
            # ADR-061 clause 8 ("every drop is diagnosable from the log
            # alone"): even front-ordered, a load-bearing restoration can
            # still be cancelled if there are MORE load-bearing restorations
            # than the ceiling has room for. That must never be silent --
            # this is precisely the "guard runs, reports success internally,
            # document unchanged" failure mode #315 was filed over.
            surviving = set(ordered)
            dropped_load_bearing = [b for b in restored_load_bearing if b not in surviving]
            if dropped_load_bearing:
                logger.warning("LOAD_BEARING_RESTORE_DROPPED (#315): work entry id=%s ceiling "
                    "max_bullets=%s could not fit %d load-bearing restored bullet(s) "
                    "even after ordering them ahead of %d pre-existing hit bullet(s)",
                    eid, rb.max_bullets if rb is not None else None,
                    len(dropped_load_bearing), len(existing_hits),
                )
                clog.debug(
                    "LOAD_BEARING_RESTORE_DROPPED (#315): work entry id=%s ceiling "
                    "max_bullets=%s could not fit %d load-bearing restored bullet(s) "
                    "even after ordering them ahead of %d pre-existing hit bullet(s) "
                    "-- dropped: %r",
                    eid, rb.max_bullets if rb is not None else None,
                    len(dropped_load_bearing), len(existing_hits), dropped_load_bearing,
                )
            w_dict["bullets"] = ordered
            new_work.append(w_dict)
            continue

        # Nothing to restore into this entry, but #234-adjacent friction finding:
        # upstream passes (the writer, and the #122 coverage-review loop) have no
        # ceiling awareness of their own -- a review-driven ADD can leave an entry
        # over its RoleBudget with nothing downstream to trim it back except a
        # page-overrun condense pass that may never fire. Enforce the ceiling
        # deterministically here too, mirroring cv_budget.condense_to_budget's cut
        # order (figure-less bullets first, later-listed first within a tie -- a
        # figure-bearing bullet is only ever cut once every figure-less bullet is
        # gone; #377 / ADR-067 clause 4). Untouched
        # (under-ceiling) entries keep their original bullets AND order exactly.
        if rb is not None and len(existing_bullets) > rb.max_bullets:
            from applire.services.pin_reach import bullet_pin_carrier_indices

            capped = _cap_bullets(
                existing_bullets, rb.max_bullets,
                concept_groups=concept_groups,
                external_text=_external_text(w_index, w_dict),
                context={"work_entry_id": eid},
                pinned=bullet_pin_carrier_indices(
                    existing_bullets, entry_id=eid, pins=pins
                ),
                demanded_groups=demanded_groups,
                narrative_external_text=_narrative_external_text(w_index, w_dict),
                # #415 (2026-09-17): ceiling enforcer 1 of 3 — the pass that made the
                # 2026-09-11 ISO-9001 deletion.
                coverage_demanded_groups=coverage_demanded_groups,
                evidence_external_text=_evidence_external_text(w_index, w_dict),
            )
            if capped != existing_bullets:
                changed = True
                w_dict["bullets"] = capped

        new_work.append(w_dict)

    if not changed:
        return tailored
    return tailored.model_copy(
        update={"work_history": [TailoredWorkEntry.model_validate(w) for w in new_work]}
    )


def _prefer_measured_outcomes(
    tailored: TailoredCVData, profile_json: dict, lang: str = "de",
    pins: Sequence = (),
) -> TailoredCVData:
    """#261 — prefer MEASURED OUTCOMES over TARGETS for the same initiative.

    Ground truth (run-4 blind hiring-panel finding, 2026-07-24): the tailored
    CV kept a naked "targeting a 70% reduction" bullet sitting next to a
    properly quantified measured win for the SAME initiative — read by the
    blind hiring manager as "intentionally blurring aspiration and outcome",
    one of two named invite-"no" reasons.

    Deterministic post-draft guard, mirroring ``_restore_ledger_bullets``'s
    own idiom (runs after it, on the SAME vault WorkEntry.id identity
    ``assemble_tailored_cv`` establishes structurally): for every work entry whose bullets
    contain a target-phrase bullet with a safely-paired measured outcome
    elsewhere in the vault (owner-scoped, #196/#244 attribution machinery —
    see ``services.outcome_preference`` module docstring for the full pairing
    rule and its fabrication guard), the outcome is surfaced and the naked
    target is either dropped (already present as its own bullet) or reframed
    with the target folded in as explicit context. MUST run after
    ``_restore_ledger_bullets`` so a restored vault bullet is also subject to
    this preference. Pure; ``tailored`` is left unmutated. No-op (returns the
    SAME object) when no work entry changes.

    ``lang`` (ADR-038) — the framing word ("measured"/"gemessen") follows the
    document's own OUTPUT language, never the UI language: this text is
    written into generated document content, same invariant as
    ``templates.labels.cv_labels``.
    """
    from applire.services.oracle.matchers import build_vault_index
    from applire.services.outcome_preference import prefer_measured_outcomes_for_owner
    from applire.services.profile.reconcile.stance import exclude_unconfirmed

    # ADR-061 amendment 2026-08-08 clause 2 — this pass REWRITES a delivered
    # bullet against the vault index, so it is a claim surface and takes the
    # same filtered vault as every other one: an `unconfirmed` entry backs
    # nothing (clause 3) and a `denied` one was retracted. The measured-outcomes
    # helper the amendment lists among the five never carried the status
    # literal at all — its defect is an ABSENT filter, so "consolidating" it
    # means giving it the shared predicate rather than leaving it the one
    # unfiltered reader in the file.
    index = build_vault_index(exclude_unconfirmed(profile_json))

    changed = False
    new_work: list[TailoredWorkEntry] = []
    for w in tailored.work_history:
        owner_id = (w.id or "").strip()
        new_bullets = prefer_measured_outcomes_for_owner(
            list(w.bullets), owner_id, index.units, lang
        )
        # ADR-077 clause 4 (pass-inventory disposition): this pass REWRITES
        # bullets, so a pin carrier could be dropped/reframed by it. The pin
        # is the user's verbatim priority — it outranks this quality
        # preference; a carried bullet that would vanish reverts the whole
        # entry to its original bullets (protection inside the existing pass,
        # never a new writer — ADR-076).
        if new_bullets != w.bullets and pins:
            from applire.services.pin_reach import bullet_pin_carrier_indices

            def _lost_a_pin(old: list[str], new: list[str]) -> bool:
                for pin in pins:
                    had = bullet_pin_carrier_indices(
                        old, entry_id=owner_id, pins=[pin]
                    )
                    still = bullet_pin_carrier_indices(
                        new, entry_id=owner_id, pins=[pin]
                    )
                    if had and not still:
                        return True
                return False

            if _lost_a_pin(list(w.bullets), new_bullets):
                new_bullets = list(w.bullets)
        if new_bullets != w.bullets:
            changed = True
            new_work.append(w.model_copy(update={"bullets": new_bullets}))
        else:
            new_work.append(w)

    if not changed:
        return tailored
    return tailored.model_copy(update={"work_history": new_work})


def _is_more_specific(candidate: str, kept: str) -> bool:
    """ADR-072 clause 3: which of two page-duplicate tags survives.

    Token containment is the primary signal ('MES (Maschinendaten…)' strictly
    contains 'MES'). It cannot decide the German-compound shape, because the
    compound and its head are single DISJOINT tokens — 'dreischichtbetrieb' is
    not a superset of 'schichtbetrieb' — so before this the survivor there was
    whichever the writer happened to emit FIRST. A deterministic pass whose
    output depends on emission order is a defect by itself (it is SF-WRITE.19's
    instability in a second place), so the longer compound wins explicitly.
    """
    from applire.services.ats_audit import skill_tokens

    tc, tk = skill_tokens(candidate), skill_tokens(kept)
    if tc > tk:
        return True
    if len(tc) == 1 and len(tk) == 1:
        (c,), (k,) = tc, tk
        return len(c) > len(k) and c.endswith(k)
    return False


def _dedup_skills(tailored: TailoredCVData, *, pins: Sequence = ()) -> TailoredCVData:
    """#172: collapse duplicate skill tags so the rendered CV stays clean even
    when the master profile is still dirty (the reconciler merges going forward, but
    existing profiles carry twins like 'Team Leadership' + 'Team Leadership and
    Mentorship').

    #386 (E049 clause-6 disposition): the predicate is now the PAGE-scope
    :func:`ats_audit.skills_page_dupe` — on the rendered list, 'MES' next to
    'MES (Maschinendaten- und Betriebsdatenerfassung)' is a visible duplicate
    with no second meaning, even though the vault-merge predicate correctly
    refuses to auto-merge that pair in the reconciler.

    Keeps the first-seen occurrence's POSITION (stable order) but upgrades its name
    to the more-specific variant when a later dupe strictly contains it. Pure;
    input unmutated. Must run AFTER the ADR-038 language pass, which rewords tags.

    ADR-072 clause 4: every drop is logged with the surviving tag it was judged
    a duplicate of. This is the pass that silently deleted #423's
    ``Verpackungsindustrie`` as a "page duplicate" of the unrelated
    ``Industrie 4.0`` — a loss that took four captured runs to attribute
    precisely because it left nothing behind.
    """
    from applire.services.ats_audit import skills_page_dupe
    from applire.services.bullet_cuts import log_deletion
    from applire.services.pin_reach import pinned_skill_quote_norms, skill_tag_is_pinned

    # ADR-077 amended 2026-08-26 (#580, clause 4 correction): this pass was
    # pin-blind while its sibling `_tailor_skills_to_jd` was partitioned. A pinned
    # skill quote is never collapsed: the pinned form is the survivor of its
    # duplicate cluster; two pinned forms both stay (the user pinned both).
    pinned = pinned_skill_quote_norms(pins) if pins else frozenset()

    original = list(tailored.skills or [])
    kept: list[str] = []
    for s in original:
        dup_idx = next(
            (i for i, k in enumerate(kept) if skills_page_dupe(k, s)), None
        )
        if dup_idx is None:
            kept.append(s)
            continue
        s_pinned = skill_tag_is_pinned(s, pinned)
        k_pinned = skill_tag_is_pinned(kept[dup_idx], pinned)
        if s_pinned and k_pinned:
            kept.append(s)
            continue
        if s_pinned:
            log_deletion("_dedup_skills", "skills_page_dupe (unpinned twin of a pinned quote)",
                         kept[dup_idx], superseded_by=s)
            kept[dup_idx] = s
            continue
        if k_pinned:
            log_deletion("_dedup_skills", "skills_page_dupe (duplicate of a pinned quote)",
                         s, duplicate_of=kept[dup_idx])
            continue
        if _is_more_specific(s, kept[dup_idx]):
            log_deletion("_dedup_skills", "skills_page_dupe (less specific form)",
                         kept[dup_idx], superseded_by=s)
            kept[dup_idx] = s  # upgrade in place to the more-specific name
        else:
            log_deletion("_dedup_skills", "skills_page_dupe",
                         s, duplicate_of=kept[dup_idx])
    if kept == original:
        return tailored
    return tailored.model_copy(update={"skills": kept})


def _jd_skill_terms(
    job_dict: dict, keyword_ledger: list[dict] | None
) -> tuple[list[str], list[str], list[str]]:
    """Collect the JD's skill expectations bucketed by priority tier (#192).

    Draws from BOTH the JobAnalysis fields (``required_skills`` / ``nice_to_have_skills``
    / ``keywords``) and the Keyword Ledger (ADR-048): each ledger entry's ``concept`` +
    ``surface_forms`` are filed by its highest-priority ``sources`` tag. Returns
    ``(required, nice_to_have, keyword)`` term lists — the ranking signal for skill
    selection, never a source of new skill *names* (those only ever come from the profile).
    """
    def _strs(seq: object) -> list[str]:
        return [s for s in (seq or []) if isinstance(s, str) and s.strip()]

    required = _strs(job_dict.get("required_skills"))
    nice = _strs(job_dict.get("nice_to_have_skills"))
    keyword = _strs(job_dict.get("keywords"))
    for entry in keyword_ledger or []:
        forms = _strs([entry.get("concept")]) + _strs(entry.get("surface_forms"))
        sources = entry.get("sources") or []
        if "required" in sources:
            required += forms
        elif "nice_to_have" in sources:
            nice += forms
        else:
            keyword += forms
    return required, nice, keyword


def _jd_required_tier_fn(job_dict: dict, keyword_ledger: list[dict] | None):
    """The "is this skill a JD-REQUIRED term" half of ``_tailor_skills_to_jd``'s
    ranking, as a standalone predicate the #724 preseed can call.

    Deliberately only the tier-0 half: tier 0 is the ONLY tier the #192 guarantee
    reads, and a second full copy of the ranking is exactly the drift ADR-066
    forbids. Returns a callable with the same 0/3 contract the guarantee expects.
    """
    from applire.services.ats_audit import _NEAR_DUPE_JACCARD, skill_tokens

    required, _nice, _keyword = _jd_skill_terms(job_dict, keyword_ledger)
    req_toks = [t for t in (skill_tokens(x) for x in required) if t]

    def _tier(skill: str) -> int:
        st = skill_tokens(skill)
        if not st:
            return 3
        for tt in req_toks:
            if not tt:
                continue
            if st <= tt or tt <= st:
                return 0
            if len(st & tt) / len(st | tt) >= _NEAR_DUPE_JACCARD:
                return 0
        return 3

    return _tier


def _guaranteed_vault_skills(
    tailored_skills: Sequence[str],
    profile_skills: Sequence[str],
    tier_fn,
    page_dupe_fn,
) -> list[str]:
    """#192's guarantee set: the master-profile skills a JD REQUIRES, that the
    candidate actually has, and that nothing already on the page covers.

    Extracted 2026-09-18 (#672 L100/L102) so the #724 language preseed can put
    exactly this set in front of the ADR-038 language pass instead of leaving
    ``_tailor_skills_to_jd`` to place it behind — ADR-066: one definition of
    "which vault skill is missing from the page", not two that can drift.

    Profile spelling is used verbatim here, as it always was; whether the page
    ends up showing the vault's spelling or the language pass's rendering of it
    is decided by the preseed, never by this function.
    """
    out: list[str] = []
    seen = list(tailored_skills)
    for p in profile_skills:
        if tier_fn(p) == 0 and not any(page_dupe_fn(p, x) for x in seen):
            out.append(p)
            seen.append(p)
    return out


def skill_jd_tier_fn(
    job_dict: dict, keyword_ledger: list[dict] | None, *, user_id: uuid.UUID | None = None
):
    """The #192 relevance rank of one skill tag against THIS job, as a function:
    required (0) > nice-to-have (1) > keyword (2) > no JD relevance (3).

    Extracted from :func:`_tailor_skills_to_jd` (Hazelnut build 3, 786:L9) so the
    page ladder (:mod:`applire.services.cv_page_ladder`) ranks skill chips with the
    SAME predicate the skills pass selected them with — one implementation
    (ADR-066)."""
    from applire.services.ats_audit import _NEAR_DUPE_JACCARD, skill_tokens

    required, nice, keyword = _jd_skill_terms(job_dict, keyword_ledger)
    req_toks = [t for t in (skill_tokens(x) for x in required) if t]
    nice_toks = [t for t in (skill_tokens(x) for x in nice) if t]
    kw_toks = [t for t in (skill_tokens(x) for x in keyword) if t]

    def _relevant(st: frozenset[str], tt: frozenset[str]) -> bool:
        # A skill maps to a JD term on equality/containment (JD 'React' ⊆ 'React Native')
        # or strong token overlap — NOT a single shared common token ('MES systems' vs
        # 'System Architecture' share only 'system', Jaccard 0.33 < 0.75 → no match).
        if not st or not tt:
            return False
        if st <= tt or tt <= st:
            return True
        return len(st & tt) / len(st | tt) >= _NEAR_DUPE_JACCARD

    def _matches(skill_toks: frozenset[str], term_toks: list[frozenset[str]]) -> bool:
        return any(_relevant(skill_toks, t) for t in term_toks)

    evidence_texts = _ledger_evidence_texts(keyword_ledger)

    def _tier(skill: str) -> int:
        st = skill_tokens(skill)
        if not st:
            return 3
        if _matches(st, req_toks):
            return 0
        if _matches(st, nice_toks):
            return 1
        if _matches(st, kw_toks):
            return 2
        # D-23 (Hazelnut build 5 run 5): a posting that asks for "AI agents" and
        # "developer tooling" never spells "Python", "LangChain" or "Docker", so a
        # literal term match put an AI engineer's whole stack in tier 3 and the
        # page ladder cut it. The ledger already NAMED those chips as the
        # candidate's evidence for the posting's terms ("… using LangGraph/
        # LangChain"); a chip the ledger's claimable evidence names verbatim is
        # relevant to this job — keyword tier, below every direct term match
        # (ADR-062 cl. 1: a string occurrence in a stored record, no judgement).
        if _named_in_evidence(skill, evidence_texts):
            return 2
        return 3

    return _tier


def _ledger_evidence_texts(keyword_ledger: list[dict] | None) -> list[str]:
    """D-23: the evidence lines of the CLAIMABLE ledger rows (a gap/denial row's
    text never makes a chip relevant), lower-cased for the whole-word search."""
    texts: list[str] = []
    for entry in keyword_ledger or []:
        if not isinstance(entry, dict) or not entry.get("claimable"):
            continue
        for key in ("evidence", "adjacent_evidence"):
            val = entry.get(key)
            if isinstance(val, str) and val.strip():
                texts.append(val.lower())
    return texts


_PAREN_RE = re.compile(r"\(([^()]*)\)")


def _named_in_evidence(skill: str, texts: list[str]) -> bool:
    """D-23: the chip — whole, without its parenthetical, or the parenthetical
    alone ("Model Context Protocol (MCP)") — occurs as a whole word in one of
    ``texts``. Forms shorter than two characters never match."""
    if not texts or not isinstance(skill, str):
        return False
    base = _PAREN_RE.sub(" ", skill)
    forms = {skill, base, *(_PAREN_RE.findall(skill))}
    for form in forms:
        f = " ".join(form.split()).lower()
        if len(f) < 2:
            continue
        pat = re.compile(r"(?<![\w])" + re.escape(f) + r"(?![\w])")
        if any(pat.search(t) for t in texts):
            return True
    return False


def _tailor_skills_to_jd(
    tailored: TailoredCVData,
    profile_json: dict,
    job_dict: dict,
    keyword_ledger: list[dict] | None,
    *,
    cap: int = CV_MAX_SKILLS,
    pins: Sequence = (),
    preseed: "PreseedPlan | None" = None,
) -> TailoredCVData:
    """#192: present a prioritised, JD-relevant SUBSET of the candidate's skills.

    The LLM path tends to echo nearly the whole master profile (~70 tags) into the
    skills section: it keeps clearly-irrelevant tags (regulated-pharma skills on a SaaS
    CTO CV) AND sometimes drops JD-required skills the candidate actually has. This
    deterministic pass fixes both, downstream of the LLM, so it holds for every provider:

    * **Rank** every candidate tag by relevance — required (tier 0) > nice-to-have (1) >
      keyword (2) > no JD relevance (3) — matched on the shared normalised token sets
      (:func:`skill_tokens`), so 'React' matches JD 'React' but pharma 'CAPA management'
      matches nothing on an AI-SaaS JD.
    * **Guarantee** required ∩ profile: a JD-required skill present in the master profile
      but dropped by the writer is re-added from the profile's own spelling (never
      invented), and tier-0 tags are kept even past the cap.
    * **Cap** the count at ``cap``; no-relevance tags (tier 3) are dropped FIRST when over
      it, so the pharma tags fall away while React/Node.js/Leadership stay.

    Truthful by construction: the candidate pool is the writer's tags PLUS profile skills
    only — nothing outside the master profile can enter. Pure; input unmutated.
    """
    from applire.services.ats_audit import (
        skill_tokens,
        skills_page_dupe,
    )
    from applire.services.profile.reconcile.stance import claimable_skill_names

    tailored_skills = [s for s in (tailored.skills or []) if isinstance(s, str) and s.strip()]
    # Master-profile skills are stored as objects ({"name": ..., "category": ...}), not bare
    # strings — the #192 guarantee below silently saw NONE of them when it filtered for `str`,
    # so JD-required skills the writer dropped (React/Node.js/JavaScript) were never re-added.
    # Extract the display name (dict → .name, or a plain string for legacy/mock data), keeping
    # the profile's own spelling verbatim — never fabricated. Mirrors gap_inference/choice_grounding.
    #
    # ADR-061 clause 3 + the 2026-08-08 amendment: an `unconfirmed` skill cannot
    # back a CV line and a `denied` one was retracted outright — neither is ever
    # guarantee-restored, even when it maps to a JD-required term. The pool comes
    # from THE shared predicate, not a local copy of the status literal.
    profile_skills: list[str] = claimable_skill_names(profile_json)

    _tier = skill_jd_tier_fn(job_dict, keyword_ledger)

    # Candidate pool = the writer's tags, PLUS any master-profile skill that maps to a
    # JD-required term but the writer dropped (defect #2). Profile spelling is used verbatim
    # — no fabrication. Order: writer's tags first (they carry the ADR-038 language pass),
    # re-added required skills appended. #386: the re-add check is the PAGE-scope
    # predicate — a vault spelling that would render as a visible duplicate of a
    # tag already on the page ('Lean Management' next to the writer's 'Lean') is
    # already covered, not missing (charter run 10 shipped six such clusters).
    pool = list(tailored_skills)
    from applire.services.posting_terms import name_key, twin_left_out_keys

    twin_out = twin_left_out_keys(keyword_ledger)
    excluded_by_preseed = (
        preseed.excluded_skill_names() if preseed is not None else frozenset()
    )
    for p in _guaranteed_vault_skills(
        tailored_skills, profile_skills, _tier, skills_page_dupe
    ):
        # #672 line 102 (founder's edge UAT 2026-09-18): this re-add is the
        # SKILLS mount of the #724 class — a deterministic pass placing
        # vault-verbatim text on the page AFTER the last language pass. On a
        # bilingual vault it delivered the candidate's own English spelling next
        # to the German chip the language pass had just produced, and
        # `_dedup_skills` (which ran earlier, and compares within one language)
        # could not see the pair. `excluded_by_preseed` covers BOTH: a vault
        # skill the preseed itself PLACED in front of the language pass, and one
        # it found ALREADY covering the page before that pass ran (residual,
        # delivery-run probe 2026-09-19 — a writer-drafted chip the preseed
        # never had to place is exactly as protected as one it did place, once
        # this recompute is blind to what language it is now rendered in).
        if p in excluded_by_preseed:
            continue
        # Ruling Q10-8: a skill a ticked term stands in for on THIS posting's CV
        # is never guaranteed back — the cap would make room for a chip the
        # compose then removes (the cap and the composition rule must agree).
        if name_key(p) in twin_out:
            continue
        pool.append(p)

    # Collapse page-dupes (the newly re-added profile skills may twin a writer tag),
    # keeping the more-specific name — same shared page predicate as _dedup_skills.
    deduped: list[str] = []
    for s in pool:
        dup = next((i for i, k in enumerate(deduped) if skills_page_dupe(k, s)), None)
        if dup is None:
            deduped.append(s)
        elif skill_tokens(s) > skill_tokens(deduped[dup]):
            deduped[dup] = s

    # ADR-077 clause 4 (pass-inventory disposition): a skill carrying an
    # active CV skill/certification/language pin is kept even past the cap —
    # the skills-section mount of "pin carriers never enter the removable
    # set". Containment via the shared _norm_quote fold, scoped to THIS
    # section (a skill pin never protects anything outside it).
    _pin_quotes: list[str] = []
    for _p in pins:
        if getattr(_p, "stale", False) or "cv" not in getattr(_p, "targets", ()):
            continue
        if getattr(_p, "entry_type", "") in ("skill", "certification", "language"):
            from applire.services.scope_requirements import _norm_quote

            qn = _norm_quote(_p.quote)
            if qn:
                _pin_quotes.append(qn)

    def _is_pinned_skill(s: str) -> bool:
        if not _pin_quotes:
            return False
        from applire.services.scope_requirements import _norm_quote

        sn = _norm_quote(s)
        return any(q in sn for q in _pin_quotes)

    # Stable sort by tier (required lead the section); keep all tier-0 even past the cap,
    # then fill remaining slots up to `cap` in tier order — tier-3 (no relevance) drops first.
    ranked = sorted(enumerate(deduped), key=lambda it: (_tier(it[1]), it[0]))
    selected: list[str] = []
    for _, s in ranked:
        if _tier(s) == 0 or _is_pinned_skill(s) or len(selected) < cap:
            selected.append(s)

    if selected == tailored_skills:
        return tailored
    return tailored.model_copy(update={"skills": selected})


# RU-1: German inflection endings folded for the ledger bridge only ('verteilter'
# and 'verteilte' are one word to a reader). Longest first; the stem keeps at
# least four characters.
_BRIDGE_ENDINGS = ("er", "en", "es", "em", "e")
_BRIDGE_MIN_STEM = 4


def _bridge_tokens(name: str) -> frozenset[str]:
    from applire.services.ats_audit import skill_tokens

    out: set[str] = set()
    for t in skill_tokens(name):
        for end in _BRIDGE_ENDINGS:
            if t.isalpha() and t.endswith(end) and len(t) - len(end) >= _BRIDGE_MIN_STEM:
                t = t[: -len(end)]
                break
        out.add(t)
    return frozenset(out)


def _ledger_bridged_forms(keyword_ledger: list[dict] | None, vault_forms: list[str]) -> list[str]:
    """RU-1 (founder re-UAT 2026-11-08): the surface forms of every claimable ledger
    concept the vault records under one of its forms — the cross-language tie a
    surface comparison cannot make ('Cloud Architecture' ↔ 'Cloud Architektur').

    A form bridges only when ALL its tokens appear in the recorded name: the vault's
    'Betrieb verteilter Systeme' records the concept 'verteilte Systeme', but its
    'System Architecture' does not record 'LLM-based system architecture' — a
    recorded name narrower than the concept would hand an untied posting phrase
    (#250) a tie it does not have."""
    vault_tokens = [t for t in (_bridge_tokens(v) for v in vault_forms) if t]
    out: list[str] = []
    for entry in keyword_ledger or []:
        if not isinstance(entry, dict) or not entry.get("claimable"):
            continue
        forms = [
            f.strip()
            for f in [entry.get("concept"), *(entry.get("surface_forms") or [])]
            if isinstance(f, str) and f.strip()
        ]
        if any(ft and ft <= vt for ft in (_bridge_tokens(f) for f in forms) for vt in vault_tokens):
            out.extend(forms)
    return out


def _drop_ungrounded_jd_echo_skills(
    tailored: TailoredCVData,
    profile_json: dict,
    job_dict: dict,
    keyword_ledger: list[dict] | None,
    *,
    pins: Sequence = (),
) -> TailoredCVData:
    """#250 (Tiramisu founder-acceptance blind-panel finding, run 3, 2026-07-24).

    Ground truth: the tailored CV's Skills section carried near-verbatim JD phrases
    as bare skill tags ("Fast-Moving Product-Led Environment Experience", "Commercial
    AI Product Development", "AI Reliability", "AI Observability", "Production
    Ownership"). Both blind reviewers (HR + hiring manager) independently called this
    keyword-stuffing / inflation, even though the truthfulness pipeline never flags
    it -- every one of those concepts is ledger-CLAIMABLE, so grounding never trips.
    The defect is PLACEMENT, not truthfulness: a human reader reads a JD phrase minted
    as a skill tag as inflation, because a skill tag with no attested vault backing
    carries none of the evidence a work bullet or the summary would.

    Drops a tailored skill entry only when BOTH hold:

    * it page-dupes NO attested vault form (:func:`ats_audit.skills_page_dupe`
      over the profile's skill names AND each WorkEntry's ``technologies`` —
      #386: 'SAP MM' lives in the vault as a work-entry technology and in
      testimony, but the old skills[]-only tie was structurally blind to it and
      dropped a JD-named, vault-backed tag), AND
    * it page-dupes a JD-required/nice-to-have/keyword term or a Keyword Ledger
      concept/surface form (:func:`_jd_skill_terms`) -- i.e. it reads as an echo of
      the posting's own phrasing, not an independently-attested candidate skill.

    A skill that DOES tie to the vault is NEVER dropped — and is kept in the
    WRITER'S OWN WORDING. The former rename-toward-vault-phrasing step is
    retired (E049/ADR-067: the label is PROSE, owned by the writer in the
    output language; identity is what the tie establishes — renaming resurfaced
    the vault's mixed-language 'Arbeitssicherheit / Occupational Safety' label
    onto a German page, #386). A concept that ALSO exists as a genuine vault
    skill is correctly kept even though it happens to match the JD's own
    phrasing verbatim -- the fix is JD-echo-with-no-tie, never "matches the JD"
    alone.

    #386 pass-order disposition: runs BEFORE ``_tailor_skills_to_jd`` — the two
    passes were designed against each other: the cap ranked bare JD echoes as
    tier-0 and let them starve vault-confirmed tier-1 skills out of the page
    (ISO 9001, run 10), only for THIS pass to then delete 10 of the entries the
    cap had protected. Dropping echoes first lets the cap rank only entries
    that will actually ship. A dropped tag still cannot be re-added downstream:
    the #192 guarantee pool is vault skills only, and a dropped tag by
    definition has no vault tie. ``verified_missing_claimable`` still sees the
    true final document (this pass runs strictly before persistence).

    Pure; ``tailored`` is left unmutated. No-op (returns ``tailored`` unchanged, same
    object) when nothing is dropped.
    """
    from applire.services.ats_audit import skills_page_dupe
    from applire.services.profile.reconcile.stance import claimable_skill_names

    original = [s for s in (tailored.skills or []) if isinstance(s, str) and s.strip()]
    if not original:
        return tailored

    # ADR-061 clause 3 + the 2026-08-08 amendment: an `unconfirmed` skill grants
    # no "vault tie" either, and a `denied` one grants less than none — a tag
    # that only matches such an entry is not backed. THE shared predicate.
    vault_forms: list[str] = claimable_skill_names(profile_json)
    # Sorbet WP-Q10 (ADR-046 am. 2026-11-17): a skill's second name — a ticked
    # posting term — is an attested name of a held skill; a chip in it is tied.
    from applire.services.profile.reconcile.stance import entry_is_claimable

    for sk in profile_json.get("skills") or []:
        if isinstance(sk, dict) and entry_is_claimable(sk):
            vault_forms.extend(a.strip() for a in sk.get("aliases") or []
                               if isinstance(a, str) and a.strip())
    # #386: WorkEntry.technologies are attested vault data too — transcribed at
    # import, carried through reconciliation. A tag they back is not an echo.
    for w in profile_json.get("work_experience") or []:
        if not isinstance(w, dict):
            continue
        for t in w.get("technologies") or []:
            if isinstance(t, str) and t.strip():
                vault_forms.append(t.strip())

    required, nice, keyword = _jd_skill_terms(job_dict, keyword_ledger)
    jd_terms = required + nice + keyword

    # RU-1 (founder re-UAT 2026-11-08): the writer is told to render each recorded
    # skill in the OUTPUT LANGUAGE (prompts/cv_tailoring.py, "a translated or
    # recorded form is the same skill"), but a surface-form tie never matches a
    # German vault name to its English rendering: 'Cloud Architecture' for the
    # vault's 'Cloud Architektur' read as an untied posting phrase, and the last
    # corrector round dropped translated skills, unreviewed. The ledger's own
    # concept forms carry both languages, so a concept one of whose forms the
    # vault records is a bridge, and a tag naming that concept is tied.
    bridged_forms = _ledger_bridged_forms(keyword_ledger, vault_forms)

    # Sorbet WP-Q10 (ruling Q7-2): a chip in a posting term's unheld word is the
    # posting's label for work the profile describes in its own words; the person
    # has not ticked it. The ledger bridge below would tie it through a sibling
    # form the person does use ("monitoring" for "Observability", delivery 2b).
    from applire.services.posting_terms import chip_posting_term

    def _vault_tied(skill: str) -> bool:
        if chip_posting_term(skill, keyword_ledger) is not None:
            return False
        return any(skills_page_dupe(skill, p) for p in vault_forms) or any(
            skills_page_dupe(skill, f) for f in bridged_forms
        )

    def _is_jd_echo(skill: str) -> bool:
        return any(skills_page_dupe(skill, t) for t in jd_terms)

    # ADR-077 amended 2026-08-26 (#580, clause 4 correction): a pinned skill
    # quote is vault-backed by the pin-time gate and is never dropped here,
    # whatever the vault-tie predicate concludes about its surface form.
    from applire.services.pin_reach import pinned_skill_quote_norms, skill_tag_is_pinned

    pinned = pinned_skill_quote_norms(pins) if pins else frozenset()
    kept: list[str] = [
        s for s in original
        if _vault_tied(s) or not _is_jd_echo(s) or skill_tag_is_pinned(s, pinned)
    ]

    if kept == original:
        return tailored
    return tailored.model_copy(update={"skills": kept})


def _acronym_expansion_vault_match(mangled: str, vault_skills: list[str]) -> str | None:
    """Is ``mangled`` the vault's own skill name with a SINGLE token expanded/dropped?

    Tiramisu wave-6, blind hiring-panel run #6 (2026-07-26): the ADR-038 language
    pass treats a skill name as ordinary translatable prose. ``GxP`` is not on its
    proper-noun allow-list, so the model "translated" it by spelling the acronym
    out -- ``GxP Compliance & Computer System Validation`` shipped as ``Good
    Practice Compliance & Computer System Validation``.

    Why not just call :func:`ats_audit.skills_near_dupe` (the codebase's existing
    near-duplicate instrument, reused everywhere else in this file)? Checked
    against ground truth first (the fixer-pins-the-vector rule) and it returns
    False on all three pinned pairs -- the two extra tokens ("good", "practice")
    that replace the one dropped acronym token drag the Jaccard overlap down to
    0.25-0.57, under its 0.75 near-dupe bar, and the acronym breaks its containment
    check too (neither token set is a subset of the other). That bar is RIGHT for
    its own job -- deciding whether two skills are safe to auto-merge across a
    whole profile without conflating two genuinely different skills -- so it is
    not loosened here; a different, narrower rule is needed for a different job:
    restoring the spelling of an entry that both sides agree is the SAME skill.

    Reuses :func:`ats_audit.skill_tokens` (the shared tokenization primitive --
    NFKC, dash-fold, casefold, stopword/plural-fold) but applies its own strict
    correspondence rule, tuned to this exact failure shape rather than general
    similarity:

    * the vault name's tokens not present in ``mangled`` (``vault_only``) must be
      EXACTLY ONE token -- the presumed acronym -- never more (a bigger residual
      is not "one acronym expanded", it is a materially different name);
    * that one token must not be the vault name's ENTIRE content (an all-acronym
      vault skill, e.g. bare "GxP", has no other tokens to anchor the match on,
      so it is never restored via this path -- too ambiguous to risk);
    * ``mangled`` must carry extra tokens beyond the vault name's remainder
      (``mangled_only`` non-empty) -- something was substituted IN. A skill that
      merely drops the acronym with nothing added back is genuine containment
      and is already caught by ``skills_near_dupe`` (and thus already handled
      upstream by ``_drop_ungrounded_jd_echo_skills``'s existing vault-tie
      rename); duplicating that here would only risk a second, conflicting
      rewrite;
    * exactly ONE vault skill may satisfy the above -- if two candidates both
      qualify, the correspondence is ambiguous by definition and neither is
      returned (never guess between two vault originals).

    Returns the matching vault skill's exact string, or ``None`` when no
    candidate qualifies or more than one does.
    """
    from applire.services.ats_audit import skill_tokens

    mangled_tokens = skill_tokens(mangled)
    if not mangled_tokens:
        return None

    candidates: list[str] = []
    for vault_skill in vault_skills:
        vault_tokens = skill_tokens(vault_skill)
        if not vault_tokens:
            continue
        vault_only = vault_tokens - mangled_tokens
        mangled_only = mangled_tokens - vault_tokens
        if len(vault_only) != 1:
            continue
        if len(vault_only) >= len(vault_tokens):
            continue
        if not mangled_only:
            continue
        # E049 charter run 11 (2026-07-31), two false-positive shapes pinned on
        # live generation:
        # 1. The presumed acronym must be GONE from the writer's name, not
        #    riding inside a compound token — the writer's honest 'SAP PP/MM'
        #    is not a mangled spelling of the vault's 'SAP PP' ('pp' ⊂
        #    'pp/mm'); rewriting deleted the MM half.
        # 2. An EXPANSION replaces one acronym with MULTIPLE words ('GxP' →
        #    'Good Practice'). A single-token swap is a SIBLING code ('SAP MM'
        #    vs 'SAP PP' — MM is not PP spelled out); rewriting renamed a real
        #    module into its neighbour and the dedup guard then deleted it.
        (acronym,) = vault_only
        if any(acronym in m for m in mangled_only):
            continue
        # D-11 (Hazelnut build 5): the residual token must BE an acronym in the
        # vault's own spelling (two or more capitals: "GxP", "MES", "PP"). An
        # ordinary word ("Development") left over is a different name, not an
        # expansion: the writer's "Cross-functional team leadership and
        # mentoring" was read as a mangled "Team Leadership and Development".
        if not _is_acronym_in(acronym, vault_skill):
            continue
        if len(mangled_only) < 2:
            continue
        candidates.append(vault_skill)

    if len(candidates) == 1:
        return candidates[0]
    return None  # zero or ambiguous (>= 2) matches -- never guess


def _is_acronym_in(token: str, name: str) -> bool:
    """Does the word of ``name`` that folds to ``token`` carry two or more capital
    letters ("GxP", "MES")? A fact about the vault's own spelling."""
    from applire.services.ats_audit import skill_tokens

    for word in re.findall(r"[^\W_]+(?:[+./][^\W_]+)*\+?", name or ""):
        if token in skill_tokens(word) and sum(1 for c in word if c.isupper()) >= 2:
            return True
    return False


def _restore_skill_spelling(tailored: TailoredCVData, profile_json: dict | None) -> TailoredCVData:
    """Restore any tailored skill name the LLM chain has mangled back to the vault's
    exact string (Tiramisu wave-6, blind hiring-panel run #6, 2026-07-26).

    Ground truth: three of the tailored CV's skill entries had their vault-attested
    ``GxP`` acronym expanded to "Good Practice" by the ADR-038 language pass
    (``_review_cv_language``, chain_id ``cv_language``) -- see
    ``_acronym_expansion_vault_match`` for how that vector was pinned against the
    codebase's existing near-duplicate instrument before this guard was written.
    The Oracle then correctly flagged all three as ``unbacked`` (no vault evidence
    for "Good Practice Environments" -- true, that string does not exist in the
    vault), and a blind hiring panel quoted the mangled names back as evidence the
    document was untrustworthy. Prompt wording alone will not hold against every
    provider/temperature -- this deterministic post-pass is the actual protection.

    Deliberately conservative, per this fix's guardrails:

    * an EXACT vault match (post NFKC/casefold/whitespace normalisation via
      ``ats_audit._norm`` -- the same fold ``_dedup_skills``/``_tailor_skills_to_jd``
      already rely on) is always restored to the vault's own casing/spacing --
      formatting noise, never ambiguous;
    * anything else is only rewritten when
      :func:`_acronym_expansion_vault_match` finds a SINGLE, unambiguous vault
      original -- see that function's docstring for the exact bar and why the
      existing ``skills_near_dupe`` instrument does not (and should not) clear it
      for this failure shape;
    * a skill with no such correspondence is left EXACTLY as the writer produced
      it and logged -- never guessed at, never deleted;
    * a vault skill the tailoring step legitimately chose not to include is never
      re-added -- this pass only ever rewrites the spelling of an entry that is
      already present, never adds or removes one;
    * selection and order from every upstream pass (``_tailor_skills_to_jd``'s
      subsetting/cap, ``_drop_ungrounded_jd_echo_skills``'s drops) are preserved
      exactly -- entries are rewritten strictly in place, never reordered.

    Runs LAST in the skills pipeline, after ``_drop_ungrounded_jd_echo_skills``, so
    it restores the spelling of the FINAL skill list, not an intermediate one that
    a later pass might still drop or rename.

    Certifications carry the same truthfulness requirement but need no equivalent
    guard here: ``_apply_certifications`` already bypasses the LLM chains entirely
    and copies ``profile_json["certifications"]`` in verbatim as a pure passthrough
    (PQ F7 / ADR-040) -- there is no LLM-authored certification name for any chain
    to mangle in the first place.

    Pure; ``tailored`` is left unmutated. No-op (returns ``tailored`` unchanged,
    same object) when nothing needs restoring. Tolerates ``profile_json`` being
    ``None``/malformed and ``tailored.skills`` being empty.
    """
    from applire.services.ats_audit import _norm
    from applire.services.profile.reconcile.stance import claimable_skill_names

    original = list(tailored.skills or [])
    if not original:
        return tailored

    # ADR-061 clause 3 + the 2026-08-08 amendment: an `unconfirmed` skill is not
    # a restoration target — spelling a surviving tag toward an unclaimable
    # entry still implies the vault backs it — and neither is a `denied` one.
    # THE shared predicate.
    vault_skills: list[str] = claimable_skill_names(profile_json)
    if not vault_skills:
        return tailored

    vault_by_norm: dict[str, str] = {}
    for v in vault_skills:
        vault_by_norm.setdefault(_norm(v), v)

    restored: list[str] = []
    changed = False
    for skill in original:
        if not isinstance(skill, str) or not skill.strip():
            restored.append(skill)
            continue

        exact = vault_by_norm.get(_norm(skill))
        if exact is not None:
            # E049 charter run 11: a restoration must NEVER introduce a page
            # duplicate — if the vault form is already on the list (another
            # entry restored to it, or the #192 guarantee re-added it), this
            # entry collapses into it instead of appearing twice.
            if any(_norm(exact) == _norm(r) for r in restored):
                changed = True
                logger.info("skill spelling guard: a name restores to one already "
                    "listed — collapsed (no duplicate introduced)"
                )
                clog.debug(
                    "skill spelling guard: %r restores to %r which is already "
                    "listed — collapsed (no duplicate introduced)", skill, exact,
                )
                continue
            if exact != skill:
                changed = True
            restored.append(exact)
            continue

        match = _acronym_expansion_vault_match(skill, vault_skills)
        if match is not None:
            if any(_norm(match) == _norm(r) for r in restored):
                changed = True
                logger.info("skill spelling guard: a name restores to one already "
                    "listed — collapsed (no duplicate introduced)"
                )
                clog.debug(
                    "skill spelling guard: %r restores to %r which is already "
                    "listed — collapsed (no duplicate introduced)", skill, match,
                )
                continue
            changed = True
            restored.append(match)
            continue

        logger.info("skill spelling guard: a name has no unambiguous vault original -- left as-is")
        clog.debug(
            "skill spelling guard: %r has no unambiguous vault original -- left as-is",
            skill,
        )
        restored.append(skill)

    if not changed:
        return tailored
    return tailored.model_copy(update={"skills": restored})


def _settle_twin_skills(tailored: TailoredCVData, keyword_ledger: list[dict] | None) -> TailoredCVData:
    """Ruling Q10-8 — :func:`posting_terms.settle_twin_skills` on the composed CV,
    each settle logged (ADR-072 cl. 4: a deletion leaves a line). Pure."""
    from applire.services.posting_terms import settle_twin_skills, twin_pairs

    pairs = twin_pairs(keyword_ledger)
    if not pairs:
        return tailored
    skills, applied = settle_twin_skills(list(tailored.skills or []), pairs)
    if not applied:
        return tailored
    logger.info(
        "CV_TWIN_SKILLS settled=%d dropped=%d replaced=%d", len(applied),
        sum(1 for a in applied if a[2] == "dropped"), sum(1 for a in applied if a[2] == "replaced"),
    )
    return tailored.model_copy(update={"skills": skills})


def _restore_narrative_named_skills(
    tailored: TailoredCVData,
    profile_json: dict | None,
    keyword_ledger: list[dict] | None,
    document_language: str | None = None,
) -> TailoredCVData:
    """#376 — a skill named in a generated bullet must not be missing from the
    generated skills list.

    Ground truth (ADR-064 charter run, section 4 finding F3, 2026-07-29): a
    tailored CV's own work-experience bullet reads "Tägliche Arbeit mit SAP PP
    und SAP MM (Disposition und Bestellanforderungen)" — both module names
    spelled out in full — while the Kenntnisse (skills) section lists only
    "SAP PP". "SAP MM" is absent from the one field a recruiter and every ATS
    keyword pass reads first, in the very document that names it twice.

    STRUCTURAL fix only (ADR-062 clause 1: a fact, not a judgement): for a
    name already KNOWN to be true of this candidate — a vault ``Skill`` row
    (unconfirmed rows excluded, ADR-061 clause 3) or a CLAIMABLE Keyword
    Ledger concept/surface form (never a gap/denied one — that would be a
    truthfulness violation, not a correction) — literal presence in the
    tailored NARRATIVE (:func:`keyword_ledger._tailored_narrative_texts`,
    work-history + nested project bullets) is a plain substring fact. When a
    known name is present there but absent from the skills list (no near-dupe
    either, :func:`ats_audit.skills_near_dupe`), it is added.

    **#219 — "known true" is resolved by the Oracle's own predicate, not by a
    second one.** A ledger row's ``claimable`` flag is the gap-analysis LLM's
    classification (``keyword_ledger.build_keyword_ledger``: ``claimable =
    status in {direct, partial}``); no deterministic vault tie is computed
    anywhere on that path. The Oracle audits the resulting chip with
    :func:`applire.services.oracle.matchers.grounding.ground_skill_claim`
    (``surface_present`` over the vault's evidence units, then
    ``skills_near_dupe`` over its skill names). Two resolutions of one
    question, so the generator could put a name on the page that its own
    self-audit then rejected: the 2026-07-21 edge UAT (build 59f891f, finding
    F5) shipped the chip "Technical leadership" — the ledger's concept string
    — against a vault whose skill is "Team Leadership", and the Oracle marked
    it ``unbacked`` in the generator's own output.

    The two are converged here on the SELECTION side (ADR-066 clause 2: one
    logical operation, one implementation) by calling ``ground_skill_claim``
    itself before a name is added — never by loosening the Oracle. Loosening
    would be the wrong direction twice over: ``skills_near_dupe`` deliberately
    refuses this shape (``tests/unit/test_ats_audit.py``'s
    ``_MUST_NOT_MERGE_PAIRS`` pins "Team Leadership"/"Project Leadership" as a
    MUST-NOT-merge pair — same head noun, different modifier, genuinely
    different skills), and ``test_oracle_matchers.py``'s
    ``test_ground_skill_claim_strategic_planning_stays_unbacked`` pins that a
    ledger verdict resting on LLM semantic adjacency is *correctly* left
    unbacked by the Oracle's deterministic contract. A vault ``Skill`` row
    grounds trivially under the same predicate (its own name IS a ``skills[i]``
    evidence unit), so #376's reported SAP case is untouched; only the
    adjacency-only ledger names are held back.

    Deliberately does NOT resolve an elided compound ("SAP PP und MM" implying
    "SAP MM") — reading what an elided sentence MEANS is a judgement under
    ADR-062 clause 1, and #376's own cover-letter instance is exactly that
    shape ("Täglich arbeite ich mit SAP PP und MM"). The CV's own bullet in
    the reported case spells both names out in full, so the literal-substring
    fact is enough for THIS half; the elided form intentionally does not
    trigger this guard and is left to a model-side follow-up (ADR-061
    precedent: ``services/profile/reconcile/stance.py`` LLM stance
    adjudication, not a matcher).

    Never invents a name: a candidate that never appears anywhere in the
    tailored document is never added (this guard fixes a self-contradiction,
    it never re-adds a vault skill the writer legitimately chose to omit).
    Appends in place — never reorders or removes an existing entry. Pure;
    ``tailored`` is left unmutated. No-op (returns ``tailored`` unchanged,
    same object) when nothing needs adding. Tolerates ``profile_json``/
    ``keyword_ledger`` being ``None``/malformed.

    Run LAST in the skills pipeline (after ``_restore_skill_spelling``), on
    the FINAL skills list and the FINAL narrative text, so it never chases a
    spelling a later pass would still change.
    """
    from applire.services.ats_audit import _norm, skills_page_dupe, surface_present
    from applire.services.keyword_ledger import (
        _tailored_narrative_texts,
        claimable_surface_form_groups,
    )
    from applire.services.oracle.matchers.grounding import ground_skill_claim
    from applire.services.oracle.matchers.vault import build_vault_index
    from applire.services.profile.reconcile.stance import (
        claimable_skill_names,
        exclude_unconfirmed,
    )

    existing = [s for s in (tailored.skills or []) if isinstance(s, str) and s.strip()]

    # #386 (E049 clause-6 disposition): candidates are GROUPS — one group per
    # competence, at most ONE page entry added per group. The flattened form list
    # made every sibling surface form of one ledger row an independent candidate,
    # and 'Dreischichtbetrieb' + 'Schichtbetrieb' + 'Lean' + 'Kaizen' (all sibling
    # forms of two rows) landed as four separate tags on one delivered page.
    groups: list[list[str]] = []
    seen_norm: set[str] = set()

    # ADR-061 clause 3 + the 2026-08-08 amendment: an `unconfirmed` skill cannot
    # back a CV line, and a `denied` one was retracted outright. THE shared
    # predicate.
    # Ruling Q10-8: a skill a ticked term stands in for on this posting's CV is
    # never a candidate — narrated in a bullet or not, it stays off the list.
    from applire.services.posting_terms import name_key, twin_left_out_keys

    twin_out = twin_left_out_keys(keyword_ledger)
    for name in claimable_skill_names(profile_json):
        n = _norm(name)
        if n and n not in seen_norm and name_key(name) not in twin_out:
            seen_norm.add(n)
            groups.append([name])

    # RULING E-5b (2026-09-19, blind Kaile probe): a name whose ONLY authority
    # is a JD-keyword-only ledger row never enters this pass's candidate pool.
    # The sibling pass ``_drop_ungrounded_jd_echo_skills`` (#250) already
    # embodies the decision that an ungrounded JD echo does not reach the page
    # — and this pass, running LAST in the skills pipeline, silently undid it:
    # all three noise chips on the probe's delivered CV ("Gruppe", "Vertrieb",
    # "Produktion") were re-added HERE, after that gate had run. Narrowing the
    # pool can only ever add FEWER names; no writer-chosen chip can be removed
    # by it. ``is_jd_keyword_only`` is the shared predicate the Oracle's own
    # skill grounding reads too (ADR-066 clause 2), so generator and audit
    # cannot disagree about which names the job authorises.
    # Sorbet WP-Q10 (ruling Q7-2): a posting term's unheld words never enter the
    # pool — a bullet that narrates the work must not put the posting's label back
    # on the list the echo-drop took it off.
    from applire.services.posting_terms import chip_posting_term

    for group in claimable_surface_form_groups(keyword_ledger, exclude_keyword_only=True):
        fresh = [f.strip() for f in group if isinstance(f, str) and f.strip()
                 and chip_posting_term(f, keyword_ledger) is None
                 and name_key(f) not in twin_out]
        if fresh:
            groups.append(fresh)

    if not groups:
        return tailored

    narrative_norm = _norm(" ".join(_tailored_narrative_texts(tailored.model_dump(mode="json"))))
    if not narrative_norm:
        return tailored

    def _covered(name: str) -> bool:
        # PAGE-scope coverage (#386): a form whose addition would render as a
        # visible duplicate of an entry already on the list is covered, not missing.
        return any(_norm(name) == _norm(s) or skills_page_dupe(name, s) for s in existing)

    # #219: THE vault-backing predicate — the same one the Oracle audits the
    # finished page with (ADR-066 clause 2). A name this cannot ground is a name
    # the document's own truthfulness report would mark `unbacked`, so it is
    # never added, however the ledger classified it. Filtered through THE shared
    # predicate (ADR-061 amendment 2026-08-08 clause 2): the ledger-concept half
    # of `groups` does not come from the vault, so without this a claimable row
    # could still be grounded by a `denied`/`unconfirmed` entry and put the
    # retracted name back on the page.
    vault_index = build_vault_index(exclude_unconfirmed(profile_json or {}))

    def _oracle_backed(name: str) -> bool:
        return ground_skill_claim(name, vault_index) is not None

    # #672 F-9 (founder UAT 2026-09-20): the SAME `ledger_forms` argument the
    # Oracle's own page audit passes (`services/oracle/audit.py:1240`, built at
    # :1683 from `claimable_surface_form_groups(..., exclude_keyword_only=True)` —
    # the identical groups assembled above). Omitting it here was an ADR-066
    # clause 2 asymmetry in the direction #219 was written to close: the auditor
    # grounded a competence through its own ledger row's sibling form and the
    # generator did not, so this pass could only ever put the SURFACE FORM that
    # happened to be narrated on the page, never the row's own concept name.
    _ledger_form_groups = claimable_surface_form_groups(keyword_ledger, exclude_keyword_only=True)

    def _oracle_backed(name: str) -> bool:
        return ground_skill_claim(name, vault_index, _ledger_form_groups) is not None

    # #759 (ADR-038 amended 2026-10-08): on a CROSS-LANGUAGE document this pass
    # writes after the last language pass, and the group's concept name is the
    # vault's / ledger's own wording — "Client presentations & pitches" added to a
    # German CV whose narrative says "Pitches" (deterministic replay of CV
    # 1680cd28 on the fixed tree). There, the chip is the narrated string itself:
    # a form that is literally on the page is in the document's language by
    # construction (a fact, ADR-062 cl. 1), and it must still ground (#219).
    # A same-language document keeps F-9's concept-name-first rule unchanged.
    cross_language = bool(document_language) and (
        _vault_dominant_language(profile_json or {}) != document_language
    )

    to_add: list[str] = []
    for group in groups:
        if any(_covered(f) for f in group):
            continue  # the competence is already on the page in some form
        # #672 F-9: narration is a fact about the GROUP — one competence, one page
        # entry (#386) — and which STRING renders is a separate question. The group
        # is ordered ``[concept, *surface_forms]``, so the row's own concept name
        # wins whenever it grounds, and a JD surface form is only the fallback.
        #
        # Ground truth (11 real-provider runs, `Documents/Runs/Nougat/
        # founder-uat-fixes/d/f5-f9-replay-per-round.md`): the founder's delivered
        # CV carried the chips "roadmap" and "AI automation use case" — an activity
        # and a sentence fragment, neither a competence. Both are in the delivered
        # skills list of 11 of 11 runs and in the WRITER's own drafted list of
        # 0 of 11: this pass minted them, from the rows ``Roadmap & Budget Ownership
        # [forms: roadmap, budget estimation]`` and ``AI Automation Delivery [forms:
        # AI automation use case, LLMOps]``, because the old rule required the chosen
        # string to be narrated ITSELF and only the JD's bare noun was. Nothing here
        # asks whether a string LOOKS like a fragment — that judgement stays with the
        # reviewer (check 12 of `prompts/review_cv_tailoring.py`); this is a choice
        # between two strings the vault already backs.
        narrated = [f for f in group if surface_present(f, narrative_norm)]
        if not narrated:
            continue
        candidates = narrated if cross_language else group
        hit = next((f for f in candidates if _oracle_backed(f)), None)
        if hit is None:
            # Never a silent hold-back: this is the #219 case, and the
            # ledger row that authorised the name is what to look at.
            logger.info("skills-list gap guard (#376): a narrated name has no form that "
                "grounds against the vault (#219, ground_skill_claim) — "
                "not added; the Oracle would audit the chip unbacked"
            )
            clog.debug(
                "skills-list gap guard (#376): %r is narrated but no form of "
                "it grounds against the vault (#219, ground_skill_claim) — "
                "not added; the Oracle would audit the chip unbacked",
                narrated[0],
            )
            continue
        to_add.append(hit)
        existing = existing + [hit]  # later groups see this one as covered

    if not to_add:
        return tailored

    for name in to_add:
        logger.info("skills-list gap guard (#376): a name in a narrative bullet but absent "
            "from the skills list — added"
        )
        clog.debug(
            "skills-list gap guard (#376): %r named in a narrative bullet but absent "
            "from the skills list — added",
            name,
        )
    return tailored.model_copy(update={"skills": list(tailored.skills or []) + to_add})


_TEMPLATE_FILES: dict[str, str] = {
    "classic_german": "lebenslauf.html.j2",
    "modern_swiss": "modern_swiss.html.j2",
    "executive": "executive.html.j2",
    "tech_developer": "tech_developer.html.j2",
    "creative_sidebar": "creative_sidebar.html.j2",
    "academic": "academic.html.j2",
    "compact_pro": "compact_pro.html.j2",
}

_TEMPLATES_DIR = Path(__file__).parent.parent / "templates"
_jinja_env = build_template_env(_TEMPLATES_DIR)

_PHOTO_MIME: dict[str, str] = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


def format_place_date_for_cv(location: str | None, language: str, *, user_id: uuid.UUID | None = None) -> str:
    """#359: the CV tail's ``Ort, Datum`` line. A thin alias so both CV render
    paths name the same function; the implementation lives with the rest of the
    signature logic in ``services/signature.py``."""
    from applire.services.letter_v2 import date_line_place
    from applire.services.signature import format_place_date

    # The place only ("Frankfurt am Main", not "…, Germany") — the same cut the
    # letter's date line takes, so both documents name one place.
    return format_place_date(date_line_place(location), language)


async def _resolve_photo_data_uri(
    photo_path: str | None,
    storage: "StorageProvider",
    crop: "PhotoCrop | None" = None,
) -> str | None:
    """Convert a stored file path to an inline base64 data URI.

    Returns None if photo_path is None or the file has been deleted.
    The data URI is safe to embed in Jinja2 templates served via Playwright or srcDoc.

    #781 (ruling F-2): ``crop`` is the candidate's framing of this photo; the
    ONE helper `photo.frame_photo` applies it here, the seam every template and
    the DOCX export read their photo through. None is the identity framing —
    the whole picture, re-encoded without metadata (adversarial pass 2026-10-17).
    """
    from applire.services.photo_framing import frame_photo

    if not photo_path:
        return None
    try:
        photo_bytes = await storage.read(photo_path)
    except FileNotFoundError:
        return None
    suffix = Path(photo_path).suffix.lower().lstrip(".")
    mime = _PHOTO_MIME.get(suffix, "image/jpeg")
    photo_bytes = frame_photo(photo_bytes, crop, mime)
    return f"data:{mime};base64,{_base64.b64encode(photo_bytes).decode()}"


async def _with_resolved_contact_photo(
    tailored: "TailoredCVData",
    storage: "StorageProvider",
    crop: "PhotoCrop | None" = None,
) -> "TailoredCVData":
    """Swap the stored photo path for an inline data URI, or drop it.

    When the stored file cannot be read (deleted, lost with a volume) the
    photo is OMITTED — ``photo_url`` becomes ``None`` so the template's
    ``{% if cv.contact.photo_url %}`` renders no image at all. Leaving the raw
    storage path in place made every template emit a broken ``<img>`` that the
    browser drew as a placeholder (founder UAT 2026-09-24).
    """
    if not (tailored.show_photo and tailored.contact.photo_url):
        return tailored
    data_uri = await _resolve_photo_data_uri(tailored.contact.photo_url, storage, crop)
    if data_uri is None:
        logger.warning("CV render: stored photo is missing — rendered without a photo")
        clog.debug(
            "CV render: stored photo %s is missing — rendered without a photo",
            tailored.contact.photo_url,
        )
    return tailored.model_copy(update={
        "contact": tailored.contact.model_copy(update={"photo_url": data_uri})
    })


# ---------------------------------------------------------------------------
# POST /api/cv/generate — enqueue and return immediately
# ---------------------------------------------------------------------------


async def generate_cv(
    job_id: uuid.UUID,
    db: AsyncSession,
    provider: LLMProvider,
    background_tasks: BackgroundTasks | None = None,
    template: CVTemplate = "classic_german",
    base_url: str = "http://localhost:8001",
    target_pages: int | None = None,
    *,
    user_id: uuid.UUID | None = None,
) -> CVGenerateResponse:
    """Create a GeneratedCV record and render it.

    REST passes a ``BackgroundTasks`` so rendering runs after the response is
    sent. The MCP/agent channel has no request lifecycle, so it omits it
    (``background_tasks=None``) and we render inline before returning — the agent
    polls ``get_cv_status`` and sees a terminal status on the first read.

    ``target_pages`` (E042/US236, ADR-051 §1) is the optional per-generation
    override. Precedence — resolved once here and persisted on the row —
    is override > the user's ``UserSettings.target_cv_pages`` > the DACH
    region standard (``resolve_target_pages``).
    """
    # ADR-092 cl. 14: the acting user (explicit from every 3c door; the owner
    # context only for callers not yet threaded — counted).
    owner = resolve_owner(user_id, site="cv.generate_cv")
    # ADR-092 cl. 5c: the posting is reachable only through the user's own link.
    job = await job_for_user(db, job_id, owner)

    # Validate profile exists — the caller's own vault (ADR-092 cl. 2).
    from applire.services.profile import get_profile_for_user

    profile = await get_profile_for_user(db, owner)
    if profile is None:
        raise LookupError("No profile found — import a CV first")

    user_setting = await _user_target_cv_pages(db, owner)
    resolved_target_pages = resolve_target_pages(target_pages, user_setting)

    # E054 / ADR-038 amendment clause 3: resolve the document language ONCE,
    # here, and pin it on the record. The override is user-mutable while the
    # background render runs — the render and every read path use the pinned
    # value, never a fresh resolve.
    from applire.services.application import get_application_for_job

    application = await get_application_for_job(job_id, owner, db)
    document_language = resolve_document_language(application, job)

    # ADR-096 cl. 7: one application per job is counted here, before any model
    # work and in the transaction of the row below (a no-op under policy none).
    from applire.services.allowance import debit_for_door

    await debit_for_door(db, owner, "application", ref=str(job_id))

    # Create pending record — the constructor names its owner (ADR-092 cl. 1).
    record = GeneratedCV(
        job_analysis_id=job_id,
        profile_id=profile.id,
        user_id=owner,
        tailored_data={},  # populated by background task
        template=template,
        status=CVGenerationStatus.pending.value,
        target_pages=resolved_target_pages,
        document_language=document_language,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)

    # ADR-086 / US313 — attribute the generation's llm_usage rows to the
    # application that requested it. `application` was already resolved above
    # for document-language pinning; `None` when no application row exists yet
    # (e.g. a CV generated before the application record is created) and the
    # rows fall back to document-only attribution (adversarial pass, 2026-09-09).
    application_id = application.id if application is not None else None

    if background_tasks is None:
        # Agent channel: no request lifecycle to defer to — render inline.
        await _render_cv_background(
            record.id, job_id, profile.id, template, application_id, user_id=owner
        )
        await db.refresh(record)
    else:
        # REST: enqueue heavy work — runs after the response is sent.
        background_tasks.add_task(
            _render_cv_background,
            record.id,
            job_id,
            profile.id,
            template,
            application_id,
            user_id=owner,
        )

    return CVGenerateResponse(
        cv_id=record.id,
        status=CVGenerationStatus(record.status),
        html_url=f"{base_url}/api/cv/{record.id}/html",
        pdf_url=f"{base_url}/api/cv/{record.id}/pdf",
        expires_at=record.expires_at,
    )


# ---------------------------------------------------------------------------
# GET /api/cv/{cv_id}/status
# ---------------------------------------------------------------------------



def _undecided_open_points(record) -> int | None:
    """ADR-107: the record's undecided open points (``review_signals``; lazy import —
    review_signals reads this module's siblings)."""
    from applire.services.review_signals import undecided_open_points as _count

    return _count(record)

async def get_cv_status(
    cv_id: uuid.UUID,
    db: AsyncSession,
    base_url: str,
    *,
    user_id: uuid.UUID | None = None,
) -> CVStatusResponse:
    owner = resolve_owner(user_id, site="cv.get_cv_status")
    record = await _load_cv(cv_id, db, user_id=owner)
    status = CVGenerationStatus(record.status)

    # Inline staleness check: give the frontend immediate failed feedback without
    # waiting for the daily Retention Worker run. The worker still cleans up the
    # DB record; this is belt-and-suspenders for the polling path.
    # Never while its render may still run (render_slots, re-probe 3 R3-1).
    from applire.services.render_slots import unfinished_render_is_stale

    if status in (CVGenerationStatus.pending, CVGenerationStatus.generating):
        if unfinished_render_is_stale("cv", record.id, record.created_at):
            status = CVGenerationStatus.failed

    # F-4b: the effective value accounts for this CV's own override — see
    # services.signature.resolve_signature_effective's own docstring for why
    # this must share the render path's precedence seam.
    from applire.services.signature import resolve_signature_available, resolve_signature_effective

    signature_effective = await resolve_signature_effective(
        db, document="cv", override=record.signature_override, user_id=owner
    )
    signature_available = await resolve_signature_available(db, user_id=owner)

    return CVStatusResponse(
        cv_id=record.id,
        status=status,
        html_url=f"{base_url}/api/cv/{cv_id}/html" if status == CVGenerationStatus.ready else None,
        pdf_url=f"{base_url}/api/cv/{cv_id}/pdf" if status == CVGenerationStatus.ready else None,
        # Surface only the machine code; the frontend localizes it. Raw error_message stays
        # internal (ADR-047 §4 / PQ F6). Fall back to a generic code for legacy failed rows.
        error_code=(
            record.error_code or ("generation_failed" if status == CVGenerationStatus.failed else None)
        ),
        # MD3-2: a failed generation always says what failed (user-safe, by code).
        error_message=(
            generation_error_message(record.error_code)
            if status == CVGenerationStatus.failed
            else None
        ),
        expires_at=record.expires_at,
        # US289: the single-status door carries template too (the list already
        # did) — the CV page seeds regenerate-same-template from it on reload.
        template=record.template,
        target_pages=record.target_pages,
        origin=record.origin,
        # ADR-060 clause 6: the Pass A verdict is data on the status surface,
        # both doors (REST poller and MCP get_cv_status serialize this model).
        critic_report=_critic_report_for_door(record.critic_report),
        # ADR-081 cl. 9 amended 2026-10-22 (#786, WP-T): the stored record as-is.
        review_degradation=normalize_stored(record.review_degradation),
        # E054/US289 (clause 3b): pinned language, stored value as-is.
        document_language=record.document_language,
        # ADR-107: the undecided open points beside the file (the dossier names them).
        open_points=_undecided_open_points(record),
        # F-4b: the stored per-document override (None/True/False) and the
        # resolved effective state, so the three-state control can render
        # without a second round trip.
        signature_override=record.signature_override,
        signature_effective=signature_effective,
        signature_available=signature_available,
        # #786 L-3: the x+1 decision (None = the CV fits its target).
        page_overflow=(
            await _public_with_pins(record, db)
            if status == CVGenerationStatus.ready else None
        ),
    )


# ---------------------------------------------------------------------------
# PATCH /api/cv/{cv_id}/signature — F-4b per-document signature override
# ---------------------------------------------------------------------------


async def set_cv_signature_override(
    cv_id: uuid.UUID, override: bool | None, db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> bool:
    """Persist ``signature_override`` on one CV and return the resulting
    ``signature_effective``, mirroring ``routers.cv_color.apply_cv_color``'s
    shape (service logic here, extracted for unit testability; the router
    just maps exceptions to status codes).

    ``override`` is ``None``/``True``/``False`` — FastAPI's own schema
    validation (``Optional[bool]``) rejects anything else with 422 before this
    is ever called, so this function does not re-validate the type. Requires
    the CV to be ready, same precondition as the colour override: setting a
    render preference on a document that has neither content nor a stable id
    to hand back would be premature — a pending row is still generating and a
    failed one has nothing to render at all.
    """
    from applire.services.signature import resolve_signature_effective

    owner = resolve_owner(user_id, site="cv.set_cv_signature_override")
    try:
        record = await owned_cv(db, cv_id, owner)
    except LookupError:
        raise LookupError(f"CV {cv_id} not found") from None
    if record.status != CVGenerationStatus.ready.value:
        raise LookupError(f"CV {cv_id} is not ready (status={record.status})")

    record.signature_override = override
    await db.commit()
    return await resolve_signature_effective(
        db, document="cv", override=override, user_id=owner
    )


# ---------------------------------------------------------------------------
# GET /api/jobs/{job_id}/cvs — list all CVs for a job
# ---------------------------------------------------------------------------


async def list_cvs_for_job(
    job_id: uuid.UUID,
    db: AsyncSession,
    base_url: str,
    *,
    user_id: uuid.UUID | None = None,
) -> list[CVStatusResponse]:
    """Return the caller's non-deleted CVs for a job, newest first.

    ADR-092: the posting is shared, the CVs are not — keyed on the owner too."""
    owner = resolve_owner(user_id, site="cv.list_cvs_for_job")
    result = await db.execute(
        select(GeneratedCV)
        .where(
            GeneratedCV.job_analysis_id == job_id,
            GeneratedCV.user_id == owner,
            GeneratedCV.deleted_at.is_(None),
        )
        .order_by(GeneratedCV.created_at.desc())
    )
    records = result.scalars().all()
    # F-4b: resolved per record — a list entry's signature_effective must
    # reflect THAT row's own override, same precedence as get_cv_status.
    # signature_available is the same for every record in the list (it
    # depends only on user_settings, not on the CV row), so it is resolved
    # once outside the loop.
    from applire.services.signature import resolve_signature_available, resolve_signature_effective

    signature_available = await resolve_signature_available(db, user_id=owner)
    out: list[CVStatusResponse] = []
    for r in records:
        out.append(
            CVStatusResponse(
                cv_id=r.id,
                status=CVGenerationStatus(r.status),
                html_url=f"{base_url}/api/cv/{r.id}/html" if r.status == CVGenerationStatus.ready.value else None,
                pdf_url=f"{base_url}/api/cv/{r.id}/pdf" if r.status == CVGenerationStatus.ready.value else None,
                # Machine code only; raw error_message stays internal (ADR-047 §4 / PQ F6).
                error_code=(
                    r.error_code or ("generation_failed" if r.status == CVGenerationStatus.failed.value else None)
                ),
                error_message=(
                    generation_error_message(r.error_code)
                    if r.status == CVGenerationStatus.failed.value
                    else None
                ),
                expires_at=r.expires_at,
                template=r.template,
                created_at=r.created_at,
                target_pages=r.target_pages,
                origin=r.origin,
                # E054/US289 (clause 3b): pinned language, stored value as-is.
                document_language=r.document_language,
                open_points=_undecided_open_points(r),
                signature_override=r.signature_override,
                signature_effective=await resolve_signature_effective(
                    db, document="cv", override=r.signature_override, user_id=owner
                ),
                signature_available=signature_available,
            )
        )
    return out


# ---------------------------------------------------------------------------
# PDF filename helper
# ---------------------------------------------------------------------------


def filename_part(value: str | None, *, user_id: uuid.UUID | None = None) -> str:
    """Sanitize one segment of a download filename (E039/US219, FMEA JF-E-Q.1).

    Umlaut-safe (ä→ae, ß→ss per DIN 5007-2) and diacritic-safe (á→a, č→c via
    NFKD fold — a name must never lose letters), whitespace→hyphen, everything
    else outside [A-Za-z0-9-] dropped. Case is preserved so the file reads like
    a document title in a Downloads folder, not a URL slug.
    """
    if not value:
        return ""
    # German umlauts first — the two-letter forms are the expected DACH spelling
    # and would be lost to a plain base-letter fold (ü→u, not ue).
    for src, dst in (
        ("ä", "ae"), ("ö", "oe"), ("ü", "ue"),
        ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"),
        ("ß", "ss"),
    ):
        value = value.replace(src, dst)
    # Fold remaining diacritics to their base letter (á→a, é→e, č→c) instead of
    # dropping them — "Milan Novák" must become "Milan-Novak", never "Milan-Novk".
    value = "".join(
        ch for ch in unicodedata.normalize("NFKD", value)
        if not unicodedata.combining(ch)
    )
    value = re.sub(r"[\s_]+", "-", value.strip())
    value = re.sub(r"[^A-Za-z0-9-]", "", value)
    return re.sub(r"-+", "-", value).strip("-")


def compose_document_filename(
    *parts: str | None, suffix: str = "", fallback: str, extension: str = "pdf",
    user_id: uuid.UUID | None = None,
) -> str:
    """Join sanitized parts as <name>_<company>_<role>[_suffix].<extension>;
    empty parts are skipped. When nothing survives sanitization, fall back to
    a stable id-based name so the header never carries an empty filename.

    `extension` defaults to "pdf" (unchanged behaviour for the original PDF
    caller); the .docx export (E057/US296) passes extension="docx" so both
    downloads share one sanitization/fallback implementation."""
    clean = [p for p in (filename_part(part) for part in parts) if p]
    if not clean:
        return f"{fallback}.{extension}"
    if suffix:
        clean.append(suffix)
    return "_".join(clean) + f".{extension}"


async def get_pdf_filename(cv_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> str:
    """Build the Content-Disposition filename for a CV PDF.

    Format: <name>_<company>_<role>.pdf (sanitized, umlaut-safe) — the download
    must stay identifiable among a pipeline's worth of files (E039/US219).
    """
    owner = resolve_owner(user_id, site="cv.get_pdf_filename")
    record = await _load_cv_ready(cv_id, db, user_id=owner)
    role_title, company_name = await _posting_labels_for(record, db, owner)
    contact = (record.tailored_data or {}).get("contact") or {}
    return compose_document_filename(
        contact.get("name"),
        company_name,
        role_title,
        fallback=f"lebenslauf-{str(cv_id)[:8]}",
    )


async def _posting_labels_for(
    record: GeneratedCV, db: AsyncSession, owner: uuid.UUID
) -> tuple[str | None, str | None]:
    """(role_title, company_name) of the CV's posting as THIS user names it —
    ADR-092 cl. 5(f): the filename builders receive the application, so an
    override lives on the user's own row, never on the shared posting."""
    from applire.services.application import get_application_for_job
    from applire.services.posting_labels import effective_posting_labels

    job = await db.get(JobAnalysis, record.job_analysis_id)
    if job is None:
        return None, None
    application = await get_application_for_job(record.job_analysis_id, owner, db)
    return effective_posting_labels(job, application)


def _audit_posting_titles(job: Any, writer_role_title: str | None) -> tuple[str, ...]:
    """The posting's role titles the Oracle's headline check reads (MD-Q17 F3):
    the posting's own and the one THIS user's link carries (the title the writer
    was handed, ADR-092 cl. 5(f)). Empty without a job — the check is then off."""
    titles = [getattr(job, "role_title", None) if job is not None else None, writer_role_title]
    return tuple(dict.fromkeys(t for t in titles if isinstance(t, str) and t.strip()))


async def _posting_titles_for(record: GeneratedCV, db: AsyncSession, owner: uuid.UUID) -> tuple[str, ...]:
    """:func:`_audit_posting_titles` for a stored CV (the delivered report's door)."""
    job = await db.get(JobAnalysis, record.job_analysis_id)
    writer_role_title = (await _posting_labels_for(record, db, owner))[0]
    return _audit_posting_titles(job, writer_role_title)


# ---------------------------------------------------------------------------
# Render-context guard (#312)
# ---------------------------------------------------------------------------


def project_has_content(project: Any, *, user_id: uuid.UUID | None = None) -> bool:
    """True when a project carries at least one non-blank bullet.

    The single predicate behind #312 (ADR-066: one logical operation, one
    implementation). ``bullets == []`` and ``bullets == ["  "]`` are the same
    thing on the page — a heading with nothing under it.
    """
    bullets = project.bullets if hasattr(project, "bullets") else (project or {}).get("bullets")
    return any(isinstance(b, str) and b.strip() for b in (bullets or []))


def strip_empty_projects(tailored: TailoredCVData, *, user_id: uuid.UUID | None = None) -> TailoredCVData:
    """Remove every bullet-less project from the RENDER context (#312).

    Charter run #7 delivered a CV whose ``PROJEKTE`` section held a bold
    ``SAP-Rollout bei Rasselstein`` heading with zero bullets under it, styled
    exactly like the populated heading above — a section that reads as having
    failed to render, on a document whose whole job is to survive a skeptical
    scan.

    All seven templates gate only the ``<ul>`` (``{% if project.bullets %}``)
    and emit ``project.name`` unconditionally, in both render paths (nested
    under a position, and the standalone ``cv.projects`` section). Guarding
    fourteen Jinja sites would be fourteen implementations of one rule, and the
    next template would ship without it; guarding the context guards every
    template, present and future, at one site. Removing the ENTRY (rather than
    blanking it) also collapses the ``Projekte`` sub-label and the standalone
    section title, which are gated on the list being non-empty.

    This is the guard the issue calls "the one that makes it impossible to
    ship": the generation-side guards in ``_nest_projects`` /
    ``_suppress_duplicate_project_bullets`` do not run on the ADR-054 agent
    door, which persists caller-authored content verbatim.

    Returns a copy; ``tailored`` is left unmutated (the caller may still be
    holding the record's own validated data).
    """
    work_history = [
        w.model_copy(update={"projects": [p for p in w.projects if project_has_content(p)]})
        if any(not project_has_content(p) for p in w.projects)
        else w
        for w in tailored.work_history
    ]
    return tailored.model_copy(update={
        "work_history": work_history,
        "projects": [p for p in tailored.projects if project_has_content(p)],
    })


def localize_languages(
    tailored: TailoredCVData, lang: str | None, *, user_id: uuid.UUID | None = None
) -> TailoredCVData:
    """#759 (founder ruling E5-2, 2026-10-08): the LANGUAGES list is rendered in
    the document's language — "German · Native" in a German CV becomes
    "Deutsch · Muttersprache".

    A RENDER-CONTEXT step, like :func:`strip_empty_projects`, applied at every
    place a CV reaches a renderer (``get_cv_html``, the section-editor preview, the
    ``.docx`` prep) — never per template (ADR-066), and never written back into
    ``tailored_data``: the persisted row stays the vault's transcription
    (ADR-067), so the Oracle and the audits read what the vault says.

    A closed-vocabulary lookup — a FACT under ADR-062 clause 1 — through the ONE
    DE/EN table (``services/profile/language_names``); CEFR codes and anything the
    table does not know are left verbatim. Returns a copy; pure.
    """
    from applire.services.profile.language_names import (
        localized_language_level,
        localized_language_name,
    )

    if not lang or not tailored.languages:
        return tailored
    changed = False
    out = []
    for entry in tailored.languages:
        name = localized_language_name(entry.language, lang)
        level = localized_language_level(entry.level, lang)
        if name != entry.language or level != entry.level:
            changed = True
            entry = entry.model_copy(update={"language": name, "level": level})
        out.append(entry)
    return tailored.model_copy(update={"languages": out}) if changed else tailored


# ---------------------------------------------------------------------------
# GET /api/cv/{cv_id}/html  (requires status=ready)
# ---------------------------------------------------------------------------


async def get_cv_html(
    cv_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None, edit_targets: bool = False
) -> str:
    """The CV's rendered HTML. ``edit_targets`` marks the editable sections with
    attributes for the document page's preview (ADR-081 amended 2026-12-25); every
    other caller (PDF, page count, signed link) renders without them."""
    from applire.services.cv_section_editor import apply_overrides_to_tailored
    from applire.services.cv_section_editor import edit_targets as cv_edit_targets
    from applire.storage import get_storage

    owner = resolve_owner(user_id, site="cv.get_cv_html")
    record = await _load_cv_ready(cv_id, db, user_id=owner)
    tailored = TailoredCVData.model_validate(record.tailored_data)
    tailored = apply_overrides_to_tailored(
        tailored, record.content_snapshot, record.section_overrides
    )
    # #312: never hand a template a project with nothing under its heading.
    tailored = strip_empty_projects(tailored)

    # Resolve stored photo path → inline base64 data URI for Playwright / srcDoc,
    # framed the way the candidate chose (#781).
    from applire.services.photo import photo_crop_for

    tailored = await _with_resolved_contact_photo(
        tailored,
        get_storage(),
        await photo_crop_for(db, owner, tailored.contact.photo_url),
    )

    from applire.services.color_detection import resolve_color_context
    color_ctx = await resolve_color_context(record, db, user_id=owner)

    template_file = _TEMPLATE_FILES.get(record.template, "lebenslauf.html.j2")
    template = _jinja_env.get_template(template_file)
    # #4 (ADR-038): section headings follow the document's output language.
    # E054 clause 3b: the record's PINNED language wins — a fresh resolve
    # against the mutable override would repaint chrome around unchanged
    # prose. NULL pin (pre-migration row) falls back to the seam.
    lang = record.document_language
    if not lang:
        from applire.services.application import get_application_for_job

        job = await db.get(JobAnalysis, record.job_analysis_id)
        application = await get_application_for_job(
            record.job_analysis_id, owner, db
        )
        lang = resolve_document_language(application, job) if job else "de"
    # #759 (ruling E5-2): the languages list in the document's language.
    tailored = localize_languages(tailored, lang)
    # #359: the signature is resolved at RENDER time from user_settings, not
    # pinned onto the row — one seam (services/signature.py) serves this path and
    # the .docx path, so the toggle cannot be honoured on one and ignored on the
    # other (SF-PDF.6). None covers every "do not render" case alike.
    # F-4b: this CV's own signature_override (None = kind default) wins over
    # the kind-level toggle, ahead of the storage/toggle resolution itself.
    from applire.services.signature import resolve_signature_data_uri

    signature_image = await resolve_signature_data_uri(
        db, document="cv", override=record.signature_override, user_id=owner
    )
    return template.render(
        cv=tailored,
        color=color_ctx,
        lang=lang,
        labels=cv_labels(lang),
        signature_image=signature_image,
        signature_place_date=(
            format_place_date_for_cv(tailored.contact.location, lang)
            if signature_image
            else None
        ),
        edit_targets=(
            cv_edit_targets(
                tailored, record.content_snapshot, record.section_overrides, record.tailored_data, cv_labels(lang)
            )
            if edit_targets
            else None
        ),
    )


# ---------------------------------------------------------------------------
# GET /api/cv/{cv_id}/pdf  (requires status=ready)
# ---------------------------------------------------------------------------


async def get_cv_pdf(cv_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> bytes:
    """The delivered CV PDF.

    ADR-085 / ruling 14: this is where an agent-authored document's mark is
    decided, not inside ``render_agent_cv`` — the BYOI door persists the row and
    hands the caller THIS url (``mcp/server.py``'s ``render_document``), so the
    bytes a caller receives are produced here, and here again on every later
    download. Reading ``record.origin`` (ADR-054: ``"agent"`` vs ``"pipeline"``)
    therefore marks every fetch correctly, not only the one during the tool call.
    """
    owner = resolve_owner(user_id, site="cv.get_cv_pdf")
    record = await _load_cv_ready(cv_id, db, user_id=owner)
    # ADR-107 (DL-1): served whatever the review says — open points inform, never refuse.
    html = await get_cv_html(cv_id, db, user_id=owner)
    return await _html_to_pdf(
        html, digital_source_type=digital_source_type_for_origin(record.origin)
    )


# ---------------------------------------------------------------------------
# GET /api/cv/{cv_id}/docx  (ADR-079, E057/US296; requires status=ready)
# ---------------------------------------------------------------------------


async def _prepare_cv_docx_render(
    record: GeneratedCV, db: AsyncSession
) -> tuple[TailoredCVData, str, str, bytes | None]:
    # ADR-092: everything this prep reads per user (colour, language fallback,
    # signature) belongs to the ROW's owner — the record was already resolved
    # for its owner by every caller (GET door: _load_cv_ready; audit seam: the
    # record it holds), so the owner is the row's, never a second lookup.
    """Build the four inputs render_cv_docx needs — section overrides applied,
    empty projects stripped, photo resolved, colour + language resolved —
    as ONE function so every caller that renders the .docx for THIS record
    prepares it identically. ADR-079 clause 8 / #637: the report a caller
    persists must describe the bytes a user actually downloads; two
    independently-written preparation paths could silently drift apart (one
    gains a step the other doesn't) and audit a document nobody receives.

    Callers: `get_cv_docx` (the GET endpoint — serves the bytes) and
    `_update_ats_report` (the ADR-039 audit-and-persist seam — audits the
    bytes). Both must render from the SAME tailored/lang/colour/photo, which
    is exactly what sharing this function guarantees; it would not be
    guaranteed by two call sites independently repeating the same five
    steps in the same order.

    Takes an ALREADY-LOADED `record`, never a cv_id — it does not call
    `_load_cv_ready` and does not read `record.status` at all. `get_cv_docx`
    enforces "must be ready" itself (via `_load_cv_ready`, its own READ
    endpoint contract) before calling this. `_update_ats_report` calls this
    directly on the record it already holds — exactly like that function's
    other three report blocks (ats_report/truthfulness_report/critic_report)
    already operate on `record` with no status re-check. This is measured,
    not assumed: at all three of `_update_ats_report`'s call sites,
    `record.status` is ALREADY `'ready'` by the time it runs — the
    generation path sets it in-memory before entering the subject-identity
    loop that calls this (cv.py, `record.status = CVGenerationStatus.ready.value`
    ahead of the `while True` block), the agent door sets it at construction
    before calling, and the section-editor re-audit only ever re-audits an
    already-ready row. Re-deriving readiness through `_load_cv_ready` here
    would be a redundant DB round trip at best, and at worst would make this
    helper raise `LookupError` in the one case (mid-generation, DB commit not
    yet flushed) it must never fail — violating "an audit failure must NEVER
    fail or alter generation status" for a status check that is already
    satisfied by construction.

    Returns (tailored, lang, accent_color, photo_bytes).
    """
    from applire.services.color_detection import resolve_color_context
    from applire.services.cv_section_editor import apply_overrides_to_tailored
    from applire.storage import get_storage

    tailored = TailoredCVData.model_validate(record.tailored_data)
    tailored = apply_overrides_to_tailored(
        tailored, record.content_snapshot, record.section_overrides
    )
    # #312: never hand the writer (or the audit) a project with nothing under its heading.
    tailored = strip_empty_projects(tailored)

    # Reuse the exact same photo resolution get_cv_html uses (_resolve_photo_data_uri:
    # storage lookup + FileNotFoundError handling) rather than a second read of
    # storage — decode its data URI back to raw bytes for python-docx's add_picture,
    # which needs bytes/a stream, not a data: URI string.
    photo_bytes: bytes | None = None
    if tailored.show_photo and tailored.contact.photo_url:
        from applire.services.photo import photo_crop_for

        data_uri = await _resolve_photo_data_uri(
            tailored.contact.photo_url,
            get_storage(),
            await photo_crop_for(db, record.user_id, tailored.contact.photo_url),
        )
        if data_uri is not None:
            _, _, b64_payload = data_uri.partition(",")
            photo_bytes = _base64.b64decode(b64_payload)

    owner = record.user_id
    color_ctx = await resolve_color_context(record, db, user_id=owner)

    # Same PINNED-language-first fallback as get_cv_html (E054 clause 3b) —
    # duplicated rather than factored out, to keep this addition a pure
    # insertion next to the existing HTML path rather than a refactor of it.
    lang = record.document_language
    if not lang:
        from applire.services.application import get_application_for_job

        job = await db.get(JobAnalysis, record.job_analysis_id)
        application = await get_application_for_job(
            record.job_analysis_id, owner, db
        )
        lang = resolve_document_language(application, job) if job else "de"
    # #759 (ruling E5-2): same render-context step as get_cv_html.
    tailored = localize_languages(tailored, lang)

    # #359: same single seam as get_cv_html, decoded to bytes for python-docx.
    # Resolved HERE rather than in get_cv_docx so the ADR-079 clause 8 audit
    # block renders the same bytes the user downloads — the drift this shared
    # prep function exists to prevent.
    # F-4b: same override precedence as get_cv_html — this is the OTHER of the
    # two render seams a CV's signature_override must reach (SF-PDF.6).
    from applire.services.signature import resolve_signature_bytes

    signature_bytes = await resolve_signature_bytes(
        db, document="cv", override=record.signature_override, user_id=owner
    )
    signature_place_date = (
        format_place_date_for_cv(tailored.contact.location, lang)
        if signature_bytes
        else None
    )
    return tailored, lang, color_ctx.primary, photo_bytes, signature_bytes, signature_place_date


async def get_cv_docx(cv_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> bytes:
    """The editable Word export. Rendered ON DEMAND from tailored_data, exactly
    like get_cv_pdf — no bytes are persisted (ADR-079 clause 8; models/cv.py
    has no document-bytes column).

    Reuses the same data-prep steps get_cv_html uses (section overrides,
    empty-project stripping, colour resolution, language resolution) so the
    export and the PDF carry the same content — only the final rendering step
    (direct python-docx vs the Jinja/Playwright HTML path) differs, per
    ADR-079 clause 2 (no HTML, no template engine, no subprocess on this path).

    The prep steps live in `_prepare_cv_docx_render`, shared with
    `_update_ats_report`'s .docx audit block (ADR-079 clause 8 / #637) — see
    that function's docstring for why a second, independently-written prep
    path would risk auditing a document this endpoint does not actually serve.
    """
    from applire.services.office_export.cv_docx import render_cv_docx

    owner = resolve_owner(user_id, site="cv.get_cv_docx")
    record = await _load_cv_ready(cv_id, db, user_id=owner)
    # ADR-107 (DL-1): served like the PDF, whatever the review says.
    (
        tailored, lang, accent_color, photo_bytes, signature_bytes, signature_place_date,
    ) = await _prepare_cv_docx_render(record, db)
    # ADR-085 / ruling 14: the .docx is exported from the PERSISTED row, at any
    # later time, so the row's own `origin` (ADR-054) is the only thing that can
    # tell an agent-authored document from a pipeline-authored one here. It is
    # recorded (models/cv.py, migration 0051) — the mark just never read it.
    return render_cv_docx(
        tailored, lang=lang, accent_color=accent_color, photo_bytes=photo_bytes,
        signature_bytes=signature_bytes, signature_place_date=signature_place_date,
        digital_source_type=digital_source_type_for_origin(record.origin),
    )


async def get_docx_filename(cv_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> str:
    """Build the Content-Disposition filename for a CV .docx export — the
    same <name>_<company>_<role> contract as get_pdf_filename (E039/US219),
    with a .docx extension."""
    owner = resolve_owner(user_id, site="cv.get_docx_filename")
    record = await _load_cv_ready(cv_id, db, user_id=owner)
    role_title, company_name = await _posting_labels_for(record, db, owner)
    contact = (record.tailored_data or {}).get("contact") or {}
    return compose_document_filename(
        contact.get("name"),
        company_name,
        role_title,
        fallback=f"lebenslauf-{str(cv_id)[:8]}",
        extension="docx",
    )


# ---------------------------------------------------------------------------
# Background task
# ---------------------------------------------------------------------------


@bounded_render("cv")  # adv/plans F2: one per person, few per process
async def _render_cv_background(
    cv_id: uuid.UUID,
    job_id: uuid.UUID,
    profile_id: uuid.UUID,
    template: CVTemplate,
    application_id: uuid.UUID | None = None,
    *,
    user_id: uuid.UUID | None = None,
) -> None:
    """LLM tailoring + Playwright PDF rendering — runs outside request lifecycle.

    Opens its own DB session. Updates status: pending → generating → ready | failed.

    ``application_id`` (adversarial pass, 2026-09-09 — the O1/O2 integration had
    dropped it) is resolved by the caller (``generate_cv``) BEFORE this task is
    scheduled, because by the time this function opens its own session the
    request's application lookup would have to be repeated. ``None`` when no
    application row exists yet; the row then carries document-only attribution.
    """
    # ADR-086 / US313 — attribute every provider call of this generation to the
    # document (and application, where known) it produced — set-and-restore, so
    # an audit tail cannot inherit it.
    from applire.providers.llm.usage import llm_usage_context

    # ADR-092 cl. 14: the task carries its user and sets the owner context
    # itself — it may outlive the request that scheduled it.
    owner = resolve_owner(user_id, site="cv._render_cv_background")
    # ADR-081 cl. 9 amended 2026-10-22 (#786, WP-T): every fail-open exit of the
    # writing loop's review steps reports to this record; persisted in the ready-commit.
    with ownership.owner_context(owner), llm_usage_context(
        stage="cv",
        document_kind="cv",
        document_id=cv_id,
        application_id=application_id,
    ), review_degradation_record() as degradation:
        async with AsyncSessionLocal() as db:
            try:
                record = await owned_cv(db, cv_id, owner)
            except LookupError:
                record = None
            if record is None:
                logger.error("CV %s not found in background task", cv_id)
                return

            try:
                record.status = CVGenerationStatus.generating.value
                await db.commit()

                # Load job + profile + optional gap analysis
                job = await db.get(JobAnalysis, job_id)
                profile = await db.get(MasterProfile, profile_id)

                # E054 / ADR-038 amendment clause 3a: ONE language for the whole
                # run — the value generate_cv pinned on the record. Never re-resolve
                # per pass: the override is user-mutable mid-flight, and a split
                # would let the language reviewer "correct" the writer's output
                # against the wrong target. NULL pin (pre-migration row) falls
                # back to detection.
                document_language = record.document_language or resolve_jd_language(job)

                # Auto-detect and cache company brand color (best-effort; never blocks CV generation)
                try:
                    from applire.services.color_detection import detect_and_cache_company_color
                    await detect_and_cache_company_color(job, db, user_id=owner)
                except Exception:
                    clog.debug("detect_and_cache_company_color failed silently", exc_info=True)

                # ADR-092: the posting is shared, the gap analysis is the
                # user's — keyed on the owner too (another user's analysis of
                # the same posting must never steer this CV).
                gap_result = await db.execute(
                    select(GapAnalysis)
                    .where(
                        GapAnalysis.job_analysis_id == job_id,
                        GapAnalysis.user_id == owner,
                        GapAnalysis.deleted_at.is_(None),
                    )
                    .order_by(GapAnalysis.created_at.desc())
                    .limit(1)
                )
                gap = gap_result.scalar_one_or_none()
                keyword_gaps: list[str] = gap.keyword_gaps if gap else []
                # E049 (#383 prompt-side half): critical_gaps are no longer fed to the
                # writer — the CRITICAL GAPS prompt block contradicted the "a CV is not
                # the place to disclose a gap" rule on every call. Gap handling is the
                # Keyword Ledger's job (ADR-048).
                # ADR-048 / US200: the Keyword Ledger drives claimable-vs-forbidden keyword
                # surfacing in the tailoring prompt (legacy pre-E037 gap rows have none).
                # #592 (ADR-048 amended): the persisted row states what the vault held
                # when the analysis ran. Re-derive it against the vault THIS run was
                # handed, or the DO-NOT-CLAIM block forbids terms the profile beside it
                # carries. Same helper as the ATS-report read (`_latest_keyword_ledger`);
                # no second query — `gap` and `profile` are already loaded.
                # #670 (ADR-048 amended 2026-09-05, founder ruling 9): the read seams
                # PERSIST and RE-SCORE. #592 left them read-only, which let the generated
                # document and the Gaps screen disagree; the ruling converges them and
                # accepts that a score the candidate has already seen may move.
                from applire.services.keyword_ledger import refresh_persist_and_rescore

                keyword_ledger = (
                    await refresh_persist_and_rescore(
                        gap, profile.profile_json if profile else None, db,
                        seam="cv generation", provider=get_provider(), job=job,
                    )
                    if gap is not None
                    else []
                )
                # Sorbet WP-Q10 (ruling Q7-2): posting terms the person has not
                # ticked are stamped for every reader of this run's ledger.
                from applire.services.posting_terms import stamp_for_generation

                keyword_ledger = stamp_for_generation(
                    keyword_ledger, profile.profile_json if profile else None, document_language,
                    seam="cv generation", job_id=job_id,
                )

                # ADR-092 cl. 5(f): the title the writer targets is the one THIS
                # user's link carries (an agent override lives there now, no
                # longer on the shared posting).
                writer_role_title = (await _posting_labels_for(record, db, owner))[0]
                job_dict = {
                    "role_title": writer_role_title,
                    "required_skills": job.required_skills,
                    "nice_to_have_skills": job.nice_to_have_skills,
                    "keywords": job.keywords,
                    "seniority_level": job.seniority_level,
                    "company_culture_signals": job.company_culture_signals,
                    "language_requirement": job.language_requirement,
                }
                language_terms = _language_pass_terms(job, job_dict, document_language)

                # Sort work experience reverse-chronologically before passing to LLM.
                # Handles profiles that pre-date the merge-time sort.
                profile_json: dict = dict(profile.profile_json or {})
                if profile_json.get("work_experience"):
                    from applire.schemas.profile import WorkEntry
                    we = [WorkEntry.model_validate(e) for e in profile_json["work_experience"]]
                    profile_json["work_experience"] = [
                        e.model_dump() for e in _sort_work_by_date(we)
                    ]
                # Hazelnut build 3 (786 polish (c), ADR-094 cl. 2 amended): the
                # Ausbildung section is reverse-chronological like the work history —
                # a date ordering, a fact. Sorted on this generation COPY so the
                # writer's VAULT FIELDS block, compose_v2's id join and every renderer
                # see one order; the persisted profile is untouched.
                if profile_json.get("education"):
                    profile_json["education"] = sort_education_by_date(profile_json["education"])
                # ADR-061 clause 3: neither the writer LLM nor any deterministic pass
                # below (certifications passthrough, skill-restoration pools) may see
                # an unconfirmed vault entry — it cannot back a CV line. The
                # candidate's own persisted profile is untouched; this is a filtered
                # COPY used for generation only.
                from applire.services.profile.reconcile.stance import exclude_unconfirmed
                profile_json = exclude_unconfirmed(profile_json)
                # Delivery run 3 (daniel5): the writers' view — a denial the same
                # profile contradicts (a skill or a technology of a position) neither
                # floors the ledger nor tells the writer to leave the item out.
                from applire.services.denial_contradiction import writer_ledger, writer_profile

                keyword_ledger = writer_ledger(keyword_ledger, profile_json)
                profile_json = writer_profile(profile_json)
                # ADR-110: from here on a name with a wording for this document's
                # language IS that wording — writer, compose and passes read one form.
                # The checks read ``profile.profile_json``, which holds every wording.
                from applire.services.profile.names import for_document

                profile_json = for_document(profile_json, document_language)

                # E042/US237 (ADR-051 §3): compute the deterministic per-role bullet budget
                # BEFORE generation, from the profile + Keyword Ledger + this row's resolved
                # target_pages (Task 1.1 persists it non-NULL for every new row; the fallback
                # here only guards a pre-E042 legacy record). Threaded into both LLM paths
                # below so the model aims at the target page count directly.
                from applire.services.cv_budget import attach_projects, compute_bullet_budgets

                resolved_target_pages = (
                    record.target_pages
                    if record.target_pages is not None
                    else resolve_target_pages(None, None)
                )
                budget_work_entries = attach_projects(
                    profile_json.get("work_experience") or [], profile_json.get("projects") or []
                )
                budget = compute_bullet_budgets(
                    budget_work_entries, keyword_ledger, resolved_target_pages
                )

                # STATED LIMITS: the candidate's persisted denial statements, verbatim
                # (ProfileMetadata.denied_concepts). Threaded into the writer prompt(s) below
                # so a CV skill tag or summary line never contradicts something the candidate
                # explicitly said they cannot claim. Facts only — this deliberately does NOT
                # decide which claimable concept each limit bears on; that pairing used to be
                # `find_scoped_boundaries` and it was wrong on real data in the one direction
                # that matters (see services/cross_document.collect_stated_limits).
                from applire.services.cross_document import (
                    collect_stated_limits,
                    render_stated_limits_block,
                )

                denied_concepts = (profile_json.get("metadata") or {}).get("denied_concepts") or []
                stated_limits_block = render_stated_limits_block(
                    collect_stated_limits(denied_concepts)
                )
                # #856: the work the person said has no figure rides with the limits
                # (both writer and reviewer source), its own header and rule.
                from applire.services.vault_evidence import render_no_figure_block

                stated_limits_block = "\n\n".join(
                    b for b in (stated_limits_block, render_no_figure_block(profile_json)) if b
                )

                # ADR-070 clause 2: the candidate's own scale evidence for partial scope
                # entries (bar.attested + typed values) — the ONLY channel scope material
                # takes into a document (scope entries are excluded from the ledger block
                # by is_scope_entry). Empty → adds nothing.
                from applire.services.scope_requirements import render_scope_positioning_block

                scope_positioning_block = render_scope_positioning_block(
                    keyword_ledger, document_language
                ) or None

                # ADR-077 (E056): fact pins — generation-start re-verify (clause 7)
                # + the PINNED FACTS input block (clause 3). Staleness is measured
                # against the RAW persisted profile (claimability included); a
                # moved flag is written back on the application row in this same
                # transaction. Active CV-target pins then partition the cut paths
                # (clause 4) and feed the writer block. Fail-safe: a pin-load
                # failure degrades to "no pins", never breaks generation.
                cv_pins: list = []
                pins_known = True
                pinned_facts_block: str | None = None
                # #580: the corrector's reference variant, folded into the review
                # loop's `source` (never the writer's REQUIRED/word-for-word header —
                # the 2026-08-26 replay showed the corrector obeying that header over
                # the reviewer's "do not insert the conflicted pin").
                pinned_facts_loop_block: str | None = None
                try:
                    from applire.schemas.profile import MasterProfileData
                    from applire.services.application import get_application_for_job
                    from applire.services.fact_pins import (
                        load_pins,
                        refresh_pin_staleness,
                    )
                    from applire.services.pin_reach import (
                        active_pins,
                        render_pinned_facts_block,
                    )

                    pin_application = await get_application_for_job(
                        record.job_analysis_id, owner, db
                    )
                    if pin_application is not None and pin_application.pinned_facts:
                        raw_profile_data = MasterProfileData.model_validate(
                            profile.profile_json or {}
                        )
                        refreshed, pins_moved = refresh_pin_staleness(
                            load_pins(pin_application), raw_profile_data
                        )
                        if pins_moved:
                            pin_application.pinned_facts = [
                                pn.model_dump(mode="json") for pn in refreshed
                            ]
                            await db.flush()
                        cv_pins = active_pins(refreshed, "cv")
                        pinned_facts_block = (
                            render_pinned_facts_block(
                                cv_pins,
                                raw_profile_data,
                                target="cv",
                                language=document_language,
                            )
                            or None
                        )
                        pinned_facts_loop_block = (
                            render_pinned_facts_block(
                                cv_pins,
                                raw_profile_data,
                                target="cv",
                                language=document_language,
                                audience="corrector",
                            )
                            or None
                        )
                except Exception as _exc:
                    logger.error(
                        "fact-pin load failed for CV %s — generating without pins "
                        "(ADR-077 fail-safe) (%s)", cv_id, type(_exc).__name__,
                    )
                    clog.debug(
                        "fact-pin load failed for CV %s — generating without pins "
                        "(ADR-077 fail-safe)", cv_id, exc_info=True,
                    )
                    cv_pins = []
                    pinned_facts_block = None
                    pinned_facts_loop_block = None
                    pins_known = False

                # Ruling Q10-8 (Sorbet WP-Q10, founder 2026-11-17): a term the person
                # ticked for THIS posting stands in for the skill its card showed as
                # their words — the pairs ride on the term's ledger row, so the
                # writer's and reviewer's blocks, the skills checks and the compose
                # read one record. After the pins: a pinned skill is never left out.
                from applire.services.posting_terms import stamp_twin_skills

                keyword_ledger = stamp_twin_skills(
                    keyword_ledger, profile.profile_json if profile else None, job_id,
                    job_dict=job_dict, pins=cv_pins, seam="cv generation",
                )

                # #303 (#271's CV half): the strongest-vault-evidence digest — for
                # each claimable ledger concept, the vault's OWN sentence that
                # answers it, verbatim, with the entry that owns it. The letter
                # chain has had this since #271; the CV chain never did, and its
                # only concept→evidence pointer was the ledger's `evidence` field
                # — the gap classifier's free-text rationale, which quotes no vault
                # text and names no owner. That asymmetry is why the letter kept
                # naming figures and daily-use sentences the CV had reduced to a
                # bare skills keyword (charter runs #7/13/17/18), which every blind
                # panel read as `aufgeblasen`. Same selector, same items as the
                # letter (ADR-066); only the instruction wording differs.
                #
                # This OFFERS evidence to the writer. It gates nothing, deletes
                # nothing, and demands no surface form appear anywhere — the
                # 2026-07-30 revert (ADR-060 amended; #377) is the standing reason
                # a presence PREDICATE may not be built here.
                from applire.services.jd_excerpt import build_jd_excerpt
                from applire.services.vault_evidence import (
                    CV_DIGEST_CAP,
                    render_vault_evidence_block,
                    select_vault_evidence,
                )

                # Fail-safe by construction: this block only ADDS context to a
                # prompt, so losing it degrades quality and nothing else. It must
                # never become a new way for CV generation to fail — the same
                # boundary guarantee the ADR-071 attribution round below is given,
                # enforced here rather than trusted to the callee.
                vault_evidence_items: list = []
                vault_evidence_block: str | None = None
                try:
                    jd_raw = job.raw_text if isinstance(job.raw_text, str) else ""
                    vault_evidence_items = select_vault_evidence(
                        keyword_ledger,
                        build_jd_excerpt(jd_raw),
                        # #415 / RULING W1-6: the CV chain's own digest ceiling. The anchor now
                        # offers up to three qualifying senses per concept, and under the shared
                        # default of 10 that would buy the answering sentence by starving
                        # concept breadth (measured on run 13: 8 represented concepts → 4). At
                        # 24 the bug is fixed AND breadth is wider than before (9). The letter
                        # chain keeps the default — see `vault_evidence.CV_DIGEST_CAP`.
                        # Already `exclude_unconfirmed`-filtered above (ADR-061
                        # clause 3) — an unconfirmed entry cannot back a CV line
                        # and must not be offered as evidence either.
                        profile_json,
                        # #271: the posting's own leadership-vs-hands-on weighting,
                        # extracted at analyse time. Drives rule 3's trigger, its
                        # sub-cap and the quote the writer positions against; None
                        # on a pre-migration-0056 row falls back to the legacy JD
                        # marker check inside the selector. Same selector, same
                        # facet as the letter (ADR-066).
                        leadership_emphasis=getattr(job, "leadership_emphasis", None),
                        cap=CV_DIGEST_CAP,
                    )
                    vault_evidence_block = (
                        render_vault_evidence_block(vault_evidence_items, chain="cv") or None
                    )
                except Exception as _exc:
                    logger.error(
                        "strongest-vault-evidence selection failed for CV %s — the writer "
                        "runs without the digest (#303) (%s)", cv_id, type(_exc).__name__,
                    )
                    clog.debug(
                        "strongest-vault-evidence selection failed for CV %s — the writer "
                        "runs without the digest (#303)", cv_id, exc_info=True,
                    )
                    vault_evidence_items = []

                provider: LLMProvider = get_provider()

                # ADR-112 (#894): which certificates this CV prints. Judged once, on the
                # full profile, before the writer; the marker rides on ``profile_json``
                # through every compose. With the pins unknown nothing is judged, so a
                # pinned certificate cannot be left out.
                from applire.services.certificate_choice import (
                    Choice,
                    choose,
                    ladder_rank,
                    pinned_certificate_ids,
                    with_choice,
                )

                cert_choice = (
                    await choose(
                        profile.profile_json, job, provider, ledger=keyword_ledger,
                        pinned_ids=pinned_certificate_ids(cv_pins), cv_id=cv_id,
                    )
                    if pins_known else Choice()
                )
                record.certificate_choice = cert_choice.as_json()
                profile_json = with_choice(profile_json, profile.profile_json, cert_choice)

                # ADR-078 (#593): what the MODEL sees is the vault's CONTENT, not its
                # bookkeeping. `profile_json` below is the full generation copy every
                # deterministic pass in this function reads (assembly, the certifications
                # passthrough, the role-fact join, the restoration pools, the pin reach) —
                # unchanged. `prompt_profile` is the same vault with `metadata` reduced to
                # the ADR-078 allowlist and `_meta` dropped, and it is used at exactly the
                # two places profile data becomes PROMPT TEXT: the writer call (both the
                # single-call and segmented paths) and `source_material`, which the
                # reviewer AND the corrector re-read every round. Before this, 138,946 of
                # this profile's 144,624 chars were `metadata.enrichment_history` and the
                # writer prompt measured 211,507 chars — nine calls of one generation over
                # the debug log's 200,000-char field cap. Distinct from `exclude_unconfirmed`
                # above (ADR-061 cl. 3), which filters CONTENT for the LLM *and* for the
                # deterministic passes; this one is prompt-only, because those passes and
                # the Keyword Ledger read `metadata` on purpose.
                from applire.services.prompt_view import prompt_profile_view

                # ADV-2: `aims="label"` — the reviewer and every corrector round re-read
                # this view, so the not_yet_reached label reaches all of them from here.
                # E068 / ADR-094 (CV_PIPELINE=v2 only; v1 is byte-identical, R-3): the
                # model sees short ids (US367), the writer returns the vault-sourced
                # language fields by id (US364), and the compose tail loses its pen.
                from applire.services.cv_v2 import PIPELINE_V2, cv_pipeline

                pipeline = cv_pipeline()
                # ADR-104 cl. 3: the document rules, compiled ONCE per generation from one
                # DocumentFacts (market = norms.DEFAULT_REGION); the writer, both
                # reviewers and the ledger blocks below read this set.
                cv_rules = None
                if pipeline == PIPELINE_V2:
                    from applire.rules import DocumentFacts, compile_rules

                    cv_rules = compile_rules("cv", DocumentFacts.for_document(
                        "cv", language=document_language, pipeline=pipeline))
                # 786:190 (Hazelnut build 8, ADR-078 cl. 4 narrowing): under v2 a
                # skill's DERIVED span leaves the view the writer, the reviewer and
                # every corrector read; the EXPERIENCE DURATIONS block below is the
                # one duration channel (the candidate's own figures as stated, a
                # hedge only for a span nobody stated). v1 unchanged.
                prompt_profile = prompt_profile_view(
                    profile_json,
                    aims="label",
                    **({"derived_spans": "drop"} if pipeline == PIPELINE_V2 else {}),
                )
                v2_fields_block: str | None = None
                if pipeline == PIPELINE_V2:
                    from applire.services.cv_v2 import build_v2_fields_block_for, cv_durations_block
                    from applire.services.model_ids import ShortIdMap, ShortIdProvider

                    provider = ShortIdProvider(provider, ShortIdMap.from_profile(profile_json))
                    v2_fields_block = build_v2_fields_block_for(
                        profile_json, job_dict, keyword_ledger, document_language
                    )
                    durations_block = cv_durations_block(
                        profile_json,
                        document_language,
                        priority=[
                            e.get("concept", "") for e in keyword_ledger or []
                            if isinstance(e, dict) and e.get("claimable")
                        ],
                    )
                    if durations_block:
                        # Rides with the VAULT FIELDS block: before the writer's closing
                        # line, and into `source_material` for every review round.
                        v2_fields_block = f"{durations_block}\n\n{v2_fields_block}"
                    logger.info("CV_PIPELINE=v2 for CV %s", cv_id)

                # Single call on the fast path; segmented (outline-then-expand) as the fallback
                # on truncation/timeout or a known-small cap (ADR-047 §1/§2 / US189).
                # E049/ADR-067: both paths return the PROSE shape (summary / id-keyed work /
                # skills) — the vault facts are joined only after both LLM review chains.
                prose_draft: dict = await _tailor_cv_with_fallback(
                    job_dict,
                    prompt_profile,
                    keyword_gaps,
                    output_language=document_language,
                    provider=provider,
                    keyword_ledger=keyword_ledger,
                    budget=budget,
                    stated_limits_block=stated_limits_block,
                    scope_positioning_block=scope_positioning_block,
                    vault_evidence_block=vault_evidence_block,
                    vault_evidence_items=vault_evidence_items,
                    pinned_facts_block=pinned_facts_block,
                    v2_fields_block=v2_fields_block,
                    rule_set=cv_rules,
                )
                writer_draft = prose_draft

                source_material = _json.dumps(prompt_profile, ensure_ascii=False, indent=2)
                # #277: fold the SAME scoped-boundary block into the reviewer/retry source —
                # mirrors the ledger_block fold immediately below (US202+US213 precedent) —
                # so a review-loop retry (_build_cv_retry_prompt reads `source` as the
                # candidate's ground truth) has the vault's own scoped wording available to
                # correct a bare tag back to the scoped form, without adding a new reviewer
                # check or a new LLM pass.
                if stated_limits_block:
                    source_material = f"{source_material}\n\n{stated_limits_block}"
                # ADR-048 / US202: route the Keyword Ledger to the reviewer for the
                # forbidden-claim check. GB-26 (2026-11-30): no coverage demand — a
                # claimable term the draft does not show is never a reviewer issue.
                from applire.services.keyword_ledger import render_ledger_reviewer_block

                ledger_block = render_ledger_reviewer_block(keyword_ledger, cv_rules)
                if ledger_block:
                    source_material = f"{source_material}\n\n{ledger_block}"

                # ADR-077 amended 2026-08-26 (#580): the PINNED FACTS block joins the
                # loop's `source` (the ledger-block fold above) so the corrector
                # re-reads the verbatim quotes every round, and the reviewer prompt is
                # wrapped with the per-round PINNED FACTS CHECK (check 7): one demand
                # per pin per loop, ledger-conflicted pins never demanded. The signal's
                # exhaustion disposition is declared right here (ADR-076 clause 2) —
                # `signal_ids` makes the registry lookup enforce it at settle time.
                from applire.services.pin_reach import (
                    PINNED_FACT_SIGNAL_ID,
                    ensure_pinned_fact_signal_registered,
                    pinned_facts_reviewer_prompt_fn,
                )

                if pinned_facts_loop_block:
                    source_material = f"{source_material}\n\n{pinned_facts_loop_block}"
                if pipeline == PIPELINE_V2:
                    # v2: the reviewer and the corrector read the same budget table and
                    # recorded names the writer was given (US365 swap rule, W1-2).
                    from applire.services.cv_budget import render_budget_table

                    source_material = (
                        f"{source_material}\n\n{render_budget_table(budget)}\n\n{v2_fields_block}"
                    )
                    # GB-26: the required-skills line is the writer's hint, never a demand
                    from applire.prompts.cv_tailoring import (
                        JD_REQUIRED_SKILLS_HEAD,
                        V2_REQUIRED_SKILLS_REVIEW_NOTE,
                    )

                    if JD_REQUIRED_SKILLS_HEAD in (v2_fields_block or ""):
                        source_material = f"{source_material}\n{V2_REQUIRED_SKILLS_REVIEW_NOTE}"
                # #703 (ADR-076 amended 2026-10-07): one record per delivery of what
                # each reviewer round's VERIFIED COVERAGE block demanded — this
                # tailoring loop and the terminal review below. A REPORT only; it
                # never reaches a prompt (ADR-021 cl. 6). Read once, at the audit.
                from applire.services.terminal_review_outcome import (
                    DemandRecord,
                    with_missing_terms_note,
                    with_repeated_demands,
                )

                # GB-26: nothing demands coverage any more, so the record stays empty.
                cv_demand_record = DemandRecord()
                reviewer_fn = _build_cv_review_prompt
                if cv_pins:
                    reviewer_fn = pinned_facts_reviewer_prompt_fn(
                        reviewer_fn, cv_pins, profile_json, keyword_ledger
                    )
                ensure_pinned_fact_signal_registered()

                if pipeline == PIPELINE_V2:
                    from applire.prompts.cv_tailoring import v2_refinement_prompt
                    from applire.prompts.review_cv_tailoring import v2_review_system_prompt
                    from applire.services.cv_v2 import v2_writer_schema

                    loop_generator_system = v2_refinement_prompt(cv_rules, "cv_tailoring:corrector")
                    loop_reviewer_system = v2_review_system_prompt(cv_rules)
                    loop_schema = v2_writer_schema()
                else:
                    loop_generator_system = CV_TAILORING_REFINEMENT_PROMPT
                    loop_reviewer_system = _CV_REVIEW_SYSTEM_PROMPT
                    loop_schema = None
                loop_generator_prompt_fn = _build_cv_retry_prompt
                if pipeline == PIPELINE_V2:
                    # D-31: a vault-linked project lives under its role in every draft
                    # the loop's seats read, whatever slot the writer used.
                    from applire.services.cv_v2 import place_linked_projects

                    prose_draft = place_linked_projects(prose_draft, profile_json)
                    _plain_reviewer_fn = reviewer_fn

                    def loop_generator_prompt_fn(previous_draft, feedback, source):
                        return _build_cv_retry_prompt(
                            place_linked_projects(previous_draft, profile_json), feedback, source
                        )

                    def reviewer_fn(source, draft):
                        return _plain_reviewer_fn(
                            source, place_linked_projects(draft, profile_json)
                        )
                prose_draft = await review_and_refine(
                    source=source_material,
                    draft=prose_draft,
                    generator_prompt_fn=loop_generator_prompt_fn,
                    generator_system=loop_generator_system,
                    reviewer_prompt_fn=reviewer_fn,
                    reviewer_system=loop_reviewer_system,
                    provider=provider,
                    max_retries=LLM_REVIEW_MAX_RETRIES,
                    generator_max_tokens=CV_GENERATION_MAX_TOKENS,
                    chain_id="cv_tailoring",
                    signal_ids=(PINNED_FACT_SIGNAL_ID,),
                    generator_json_schema=loop_schema,
                    draft_shape_ok=_cv_prose_shape_ok,
                )
                if pipeline == PIPELINE_V2:
                    from applire.services.cv_v2 import carry_v2_fields

                    prose_draft = carry_v2_fields(prose_draft, writer_draft)

                # ADR-071 clause 3: the Oracle's `misattributed` verdict gains a
                # generation-side consumer. The audit is DETERMINISTIC-ONLY (no
                # provider, no entailment) — the attribution red flag is an
                # id-anchored comparison and needs no model. When it fires, at most
                # ONE targeted cv_tailoring round asks the writer to RE-PLACE the
                # bullet: never a strip, never a gate (see the module docstring).
                #
                # Runs HERE — after the review loop settles, before the language
                # pass — for two reasons. The persisted self-audit in
                # _update_ats_report is far too late (it runs after the whole
                # deterministic tail, after `status = ready` and after
                # `tailored_data` is written, with no writer left to ask). And
                # placing it before _review_cv_language keeps that pass's "this is
                # the LAST writer" property intact, so a relocated bullet is still
                # language-checked and still watched by the US213 coverage gate.
                #
                # The audit needs the ASSEMBLED shape (claims are stamped with the
                # rendered position's id), so a throwaway join is built for it. That
                # join is pure and fail-closed on an unknown id; a failure here must
                # never become a new way for generation to fail, so it only skips
                # the round — the real assembly below reports the same error.
                #
                # ADR-099 cl. 4(b)/6 (UAT-2 fix round, WP-B): the round is now the
                # TRUTH round — misattributed AND unbacked claims — and its audit is
                # the ONE instrument: ``_truth_audit`` is the function the delivered
                # report calls in ``_update_ats_report``, with the same provider,
                # document language and keyword ledger (it used to pass neither).
                truth_round = None
                # MD-Q8 / MD-Q9 R10: the chips the truth round audited AND left in
                # the draft — a chip added (or re-added) after it is the
                # delivery-side removal's population.
                truth_audit_skills: list | None = None
                try:
                    from applire.services.attribution_round import run_truth_round

                    audit_view = assemble_tailored_cv(prose_draft, profile_json)
                    truth_audit_skills = list(prose_draft.get("skills") or [])
                    attribution_report = await _truth_audit(
                        profile_json, audit_view,
                        document_language=document_language,
                        keyword_ledger=keyword_ledger,
                        posting_titles=_audit_posting_titles(job, writer_role_title),
                    )
                    # Inside the try deliberately. ``run_truth_round`` is
                    # written never to raise, but "never raises" asserted only by
                    # one function's own completeness is not a defence — one
                    # unguarded line added to it later would otherwise become a
                    # hard failure of CV generation. ADR-052 §5 says this may never
                    # gate delivery, so the guarantee is enforced at the boundary.
                    pre_round_draft = prose_draft
                    truth_round = await run_truth_round(
                        prose_draft,
                        report=attribution_report,
                        profile_json=profile_json,
                        source_material=source_material,
                        provider=provider,
                        system=loop_generator_system,
                        json_schema=loop_schema,
                    )
                    prose_draft = truth_round.draft
                    if pipeline == PIPELINE_V2:
                        prose_draft = carry_v2_fields(prose_draft, pre_round_draft)
                    # MD-Q9 R10: the baseline is the draft AFTER the round — a chip
                    # the round removed and a later round re-adds is not "audited".
                    truth_audit_skills = list(prose_draft.get("skills") or [])
                except Exception as _exc:
                    logger.error(
                        "The ADR-071 clause 3 attribution round failed for CV %s — "
                        "skipped; generation continues with the settled draft (%s)", cv_id, type(_exc).__name__,
                    )
                    clog.debug(
                        "The ADR-071 clause 3 attribution round failed for CV %s — "
                        "skipped; generation continues with the settled draft", cv_id, exc_info=True,
                    )

                # ADR-038 enforcement: ensure skill tags + prose (incl. project bullets)
                # are all in the target-job language (the directive alone leaks
                # discipline-skill phrases — #1). E049/ADR-067: runs on the PROSE shape,
                # BEFORE assembly — an LLM re-emission can therefore no longer mutate an
                # employer/date or drop a work-entry id (the #303/GxP custody class).
                # Vault facts joined below are verbatim by design and are not re-worded.
                # Carries the ledger: this pass is the LAST writer, so the US213 coverage
                # gate must also watch its rewording (#122 follow-up).
                # #724 (ADR-072/ADR-062/ADR-067 amended 2026-09-18, founder ruling
                # W-1): every piece of vault-verbatim text that would otherwise
                # reach the page PAST this pass is put in FRONT of it, so the
                # delivered document is one language. Empty plan ⇒ byte-identical
                # pipeline; the plan then rides the whole tail so a terminal-round
                # re-composition makes the same choices.
                preseed_plan = None
                # v2: nothing is joined verbatim after the writer, so there is nothing
                # to preseed (inventory step A: deleted under v2).
                if CV_LANGUAGE_REVIEW_MAX_RETRIES > 0 and pipeline != PIPELINE_V2:
                    prose_draft, preseed_plan = _plan_language_preseed(
                        prose_draft, profile_json,
                        keyword_ledger=keyword_ledger,
                        budget=budget,
                        job_dict=job_dict,
                        document_language=document_language,
                    )
                pre_language_draft = prose_draft
                language_checks = None
                if pipeline == PIPELINE_V2:
                    from applire.services.cv_v2 import language_shape_checks

                    language_checks = language_shape_checks(pre_language_draft)
                prose_draft = await _review_cv_language(
                    prose_draft, document_language, provider,
                    keyword_ledger=keyword_ledger,
                    budget=budget,
                    preseed=preseed_plan,
                    checks_fn=language_checks,
                    posting_terms=language_terms,
                    rule_set=cv_rules,
                )
                v2_terminal = None
                if pipeline == PIPELINE_V2:
                    from applire.services.cv_v2 import V2CheckContext, V2Terminal

                    prose_draft = carry_v2_fields(prose_draft, pre_language_draft)
                    v2_terminal = V2Terminal(ctx=V2CheckContext(
                        profile_json=profile_json,
                        keyword_ledger=keyword_ledger,
                        job_dict=job_dict,
                        language=document_language,
                        budget=budget,
                        pins=tuple(cv_pins),
                    ), rule_set=cv_rules)

                # ADR-099 cl. 9 (UAT-3f, WP-B): a SECOND bounded language round when
                # the composed CV still carries prose not written in the document
                # language after the first pass; the residue is one action on the
                # surface ("Diese Stellen übersetzen").
                raw_profile_json = profile.profile_json or {}

                def _compose_for_language(d: dict):
                    if v2_terminal is not None:
                        from applire.services.cv_v2 import compose_v2

                        return compose_v2(carry_v2_fields(d, prose_draft), profile_json,
                                          raw_profile_json=raw_profile_json,
                                          document_language=document_language)
                    return _compose_document(
                        d, profile_json, raw_profile_json=raw_profile_json,
                        keyword_ledger=keyword_ledger, budget=budget, job_dict=job_dict,
                        language=document_language, pins=cv_pins, preseed=preseed_plan,
                    )

                _pre_second = prose_draft
                prose_draft = await _second_language_round(
                    prose_draft,
                    compose=_compose_for_language,
                    document_language=document_language,
                    provider=provider,
                    keyword_ledger=keyword_ledger,
                    budget=budget,
                    v2_shape_check=v2_terminal is not None,
                    cv_id=cv_id,
                    posting_terms=language_terms,
                    rule_set=cv_rules,
                )
                if v2_terminal is not None and prose_draft is not _pre_second:
                    prose_draft = carry_v2_fields(prose_draft, _pre_second)

                # ADR-076 clause 3 (#538): the ENTIRE deterministic tail — the E049/
                # ADR-067 join, the ADR-040 compose block, and the not-yet-migrated
                # SIGNAL passes — is extracted into _compose_document (a pure
                # function) so the terminal review below closes over the COMPOSED
                # document, and a terminal-round correction can be re-composed the
                # same way. Pass order and mechanisms are byte-identical to the
                # pre-#538 inline sequence; only the position of the terminal
                # verdict changed.
                raw_profile_json = profile.profile_json or {}
                if v2_terminal is not None:
                    tailored = v2_terminal.compose(prose_draft, profile_json, raw_profile_json)
                else:
                    tailored = _compose_document(
                        prose_draft,
                        profile_json,
                        raw_profile_json=raw_profile_json,
                        keyword_ledger=keyword_ledger,
                        budget=budget,
                        job_dict=job_dict,
                        language=document_language,
                        pins=cv_pins,
                        preseed=preseed_plan,
                    )

                from applire.services.cv_section_editor import build_content_snapshot
                record.content_snapshot = build_content_snapshot(tailored)

                record.tailored_data = tailored.model_dump()
                record.error_message = None
                record.error_code = None
                # ADR-039 + E037 PQ #2 (ATS "not available" race): persist the audit in the
                # SAME commit that flips status to 'ready', so "ready implies report available".
                # The frontend fetches the report once with no retry — if status went 'ready'
                # before the report was written, that single fetch read NULL and showed
                # "unavailable" permanently. status is set in memory FIRST so get_cv_html
                # (which is ready-guarded) sees it via autoflush; the commit at the end of
                # this block persists status + reports together. An audit failure is
                # non-fatal: it leaves ats_report NULL but still commits status='ready'.
                # Under READ COMMITTED no reader observes the in-memory 'ready' before
                # that commit (ADR-076 amendment 3 precision note).
                record.status = CVGenerationStatus.ready.value
                # E042/US238 (ADR-051 §4): arm the bounded measure-and-condense loop with the
                # resolved target + feedforward budget already computed above. ADR-076
                # clause 3 (#538): the loop runs BEFORE the terminal verdict — no content
                # write may happen after it — with mechanism, bounds, bail rule and
                # RENDER_BUDGET_ITERATION instrumentation unchanged.
                condense_ctx = CondenseContext(
                    budgets=budget, target=resolved_target_pages, pins=tuple(cv_pins),
                    condense=v2_terminal is None,
                    skill_tier=skill_jd_tier_fn(job_dict, keyword_ledger),
                    cert_rank=ladder_rank(cert_choice) if cert_choice.judged else None,
                )
                try:
                    measured = await _measure_and_condense(record, db, condense_ctx)
                except Exception as _exc:
                    logger.error(
                        "measure-and-condense failed for CV %s — continuing unmeasured; "
                        "the audit renders on its own and must never fail generation (%s)",
                        record.id, type(_exc).__name__,
                    )
                    clog.debug(
                        "measure-and-condense failed for CV %s — continuing unmeasured; "
                        "the audit renders on its own and must never fail generation",
                        record.id, exc_info=True,
                    )
                    measured = None

                # ADR-099 cl. 8 (UAT-2 fix round, WP-B): the outcome critic runs
                # HERE — once, on the composed CV, before the terminal review — and
                # its internal inconsistencies ride the terminal rounds as advisory
                # findings for the corrector (aligned to the profile). Its report is
                # persisted from this run; the post-commit run is dropped.
                await _in_loop_critic(record, db, v2_terminal)

                # TERMINAL REVIEW (ADR-076 clause 3, #538): the terminal verdict is
                # rendered over the COMPOSED document with the real render measure.
                # LLM_REVIEW_MAX_RETRIES=0 disables it with the rest of the review
                # layer (mirrors review_and_refine's own short-circuit).
                terminal_rounds = 0
                reentry_exhausted = False
                # #563 (D): stays None when the review layer is disabled — which the
                # ADR-039 check reports as `not_applicable`, never as a clean pass.
                terminal_outcome = None
                final_raw = None  # R-2: raw compose of the final prose draft
                if LLM_REVIEW_MAX_RETRIES > 0 and CV_TERMINAL_REVIEW_MAX_RETRIES > 0:
                    tr = await _terminal_review(
                        record, db,
                        prose_draft=prose_draft,
                        source_material=source_material,
                        provider=provider,
                        profile_json=profile_json,
                        raw_profile_json=raw_profile_json,
                        keyword_ledger=keyword_ledger,
                        budget=budget,
                        job_dict=job_dict,
                        language=document_language,
                        posting_terms=language_terms,
                        condense_ctx=condense_ctx,
                        measured=measured,
                        preseed=preseed_plan,
                        demand_record=cv_demand_record,
                        v2=v2_terminal,
                    )
                    prose_draft, measured = tr.prose_draft, tr.measured
                    terminal_rounds = tr.rounds
                    reentry_exhausted = tr.reentry_exhausted
                    terminal_outcome = tr.outcome
                    final_raw = tr.final_raw

                async def _late_chips() -> None:
                    """MD-Q8: drop the chips the truth round never saw and nothing backs."""
                    nonlocal prose_draft, final_raw, truth_round, measured
                    if v2_terminal is None:
                        return
                    prose_draft, final_raw, late = _drop_late_unbacked_chips(
                        record, prose_draft, final_raw, v2_terminal,
                        audited_skills=truth_audit_skills,
                        profile_json=profile_json, keyword_ledger=keyword_ledger,
                    )
                    if not late:
                        return
                    if truth_round is None:
                        from applire.services.attribution_round import TruthRoundResult

                        truth_round = TruthRoundResult(prose_draft, [], [])
                    truth_round.late_removed.extend(late)
                    try:
                        measured = await _measure_and_condense(record, db, condense_ctx)
                    except Exception as _exc:
                        logger.error("re-measure after the MD-Q8 chip drop failed for CV %s (%s)", record.id, type(_exc).__name__)
                        clog.debug("re-measure after the MD-Q8 chip drop failed for CV %s", record.id, exc_info=True)

                await _late_chips()

                # SUBJECT-IDENTITY gate (#538 evidence layer 1): the content the
                # terminal verdict covered must BE the delivered content. The audits
                # below are measurement-only by contract; a mismatch here means a
                # write happened after the terminal verdict — the change re-enters
                # review (clause 3), bounded, then ships loudly (never a gate).
                verdict_hash = _subject_hash(record.tailored_data)
                reentered = 0
                while True:
                    await _update_ats_report(
                        record, db, measured=measured, commit=False, critic=False,
                        # #703: the delivery's repeated demands, measured against
                        # the composed CV this audit reads.
                        terminal_review=with_repeated_demands(
                            _with_unreviewed_delta(
                                # GB-26: the optional `cv.missing_terms` note, measured
                                # on the CV that ships (never a finding, never a hold).
                                with_missing_terms_note(
                                    terminal_outcome if v2_terminal is None
                                    else v2_terminal.report_delivered(
                                        terminal_outcome, prose_draft, record.tailored_data
                                    ),
                                    key="cv.missing_terms",
                                    document=record.tailored_data,
                                    keyword_ledger=keyword_ledger,
                                ),
                                final_raw, record,
                            ),
                            cv_demand_record, record.tailored_data
                        ),
                    )
                    delivered_hash = _subject_hash(record.tailored_data)
                    match = delivered_hash == verdict_hash
                    _log_subject_identity(
                        cv_id=record.id,
                        verdict_hash=verdict_hash,
                        delivered_hash=delivered_hash,
                        match=match,
                        terminal_rounds=terminal_rounds,
                        reentered=reentered,
                        reentry_exhausted=reentry_exhausted,
                    )
                    if match or reentered >= CV_TERMINAL_REENTRY_MAX:
                        break
                    reentered += 1
                    # Re-measure the mutated content, then re-enter the terminal
                    # review over it (the subject cache seeds from the record, so
                    # the reviewer sees the CHANGE — it is not silently reverted).
                    try:
                        measured = await _measure_and_condense(record, db, condense_ctx)
                    except Exception as _exc:
                        logger.error(
                            "measure-and-condense failed on subject-identity re-entry "
                            "for CV %s — re-reviewing unmeasured (%s)", record.id, type(_exc).__name__,
                        )
                        clog.debug(
                            "measure-and-condense failed on subject-identity re-entry "
                            "for CV %s — re-reviewing unmeasured", record.id, exc_info=True,
                        )
                        measured = None
                    if LLM_REVIEW_MAX_RETRIES > 0 and CV_TERMINAL_REVIEW_MAX_RETRIES > 0:
                        tr = await _terminal_review(
                            record, db,
                            prose_draft=prose_draft,
                            source_material=source_material,
                            provider=provider,
                            profile_json=profile_json,
                            raw_profile_json=raw_profile_json,
                            keyword_ledger=keyword_ledger,
                            budget=budget,
                            job_dict=job_dict,
                            language=document_language,
                            posting_terms=language_terms,
                            condense_ctx=condense_ctx,
                            measured=measured,
                            preseed=preseed_plan,
                            v2=v2_terminal,
                        )
                        prose_draft, measured = tr.prose_draft, tr.measured
                        terminal_rounds += tr.rounds
                        reentry_exhausted = reentry_exhausted or tr.reentry_exhausted
                        final_raw = tr.final_raw
                        await _late_chips()
                        # Fold, never replace: a clean re-entry round must not erase an
                        # earlier exhaustion that already shipped content.
                        terminal_outcome = (
                            tr.outcome.after(terminal_outcome)
                            if tr.outcome is not None
                            else terminal_outcome
                        )
                    verdict_hash = _subject_hash(record.tailored_data)
                # #786 (WP-T): the degraded review steps ride the same ready-commit.
                record.review_degradation = degradation.as_json()
                # ADR-099 cl. 4(d)/5 (WP-B): the delivery state rides the report.
                record.ats_report = _cv_delivery_report(record, truth_round, cv_pins)
                # #786 L-3: when the delivered CV is still over its target, the
                # page ladder proposes the cuts that would reach it; the person
                # decides on the CV page (keep x+1 or cut). Never fails generation.
                try:
                    await _propose_page_cut(record, db, condense_ctx, measured)
                except Exception as _exc:
                    logger.error("page-cut proposal failed for CV %s — no x+1 card (%s)", record.id, type(_exc).__name__)
                    clog.debug("page-cut proposal failed for CV %s — no x+1 card", record.id, exc_info=True)
                    record.page_overflow = None
                # ADR-039: the single ready-commit — status + reports together.
                await db.commit()

            except Exception as exc:
                logger.error("CV generation failed for %s: %s", cv_id, type(exc).__name__)
                clog.debug("CV generation failed for %s: %s", cv_id, exc, exc_info=True)
                try:
                    _record_generation_failure(record, exc)
                    await db.commit()
                except Exception:
                    logger.exception("Failed to persist error status for CV %s", cv_id)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _compose_prefix(
    prose_draft: dict,
    profile_json: dict,
    *,
    preseed: "PreseedPlan | None" = None,
) -> TailoredCVData:
    """The join + transcription head of the deterministic tail, up to and
    including the role-facts projection — everything ``_restore_ledger_bullets``
    reads as "the document" when it decides what is missing.

    Extracted 2026-09-18 (#724) so the PRESEED can compute the restore's selection
    against exactly the state the tail will see, rather than against a second,
    nearly-identical assembly (ADR-066: one instrument). ``_compose_document``
    calls it; nothing else in the chain may re-implement it.
    """
    # E049/ADR-067 clauses 2–3: THE deterministic join — prose onto vault
    # facts (contact, employer/role/dates by id, education, languages).
    # Fail-closed on an unknown id; shared by both generation paths.
    tailored = TailoredCVData.model_validate(
        assemble_tailored_cv(prose_draft, profile_json)
    )

    # US187: deterministically nest source projects under their parent
    # position (or the standalone list). The LLM tailors prose; code
    # disposes. Runs after assembly (it matches on the joined company/role
    # identity). The nested copies are verbatim vault facts — carried in the
    # vault's own language (ADR-067: transcription is not re-worded by any LLM
    # pass), EXCEPT where the #724 preseed already put them in front of the
    # language pass, in which case this function's own same-name skip finds the
    # tailored copy already on the page and does not append the verbatim one.
    tailored = _nest_projects(tailored, profile_json)

    # PQ F7: deterministically copy the profile's certifications verbatim
    # (ADR-040 truthfulness) — never routed through the LLM. Covers both the
    # single-call and segmented paths, since both converge here.
    tailored = _apply_certifications(tailored, profile_json)

    # #328: deterministically copy each work entry's quantified role facts
    # (team_size / budget_managed / industry_context) from the vault onto the
    # matching tailored entry, for rendering as document furniture (ADR-062
    # clause 1) — bypassing prose (and the writer LLM) entirely. Matched by
    # the WorkEntry.id identity assemble_tailored_cv establishes
    # structurally, never by company-name string. Uses the SORTED
    # profile_json.
    return _apply_role_facts(tailored, profile_json, preseed=preseed)


def _compose_document(
    prose_draft: dict,
    profile_json: dict,
    *,
    raw_profile_json: dict,
    keyword_ledger: list[dict],
    budget: "BudgetResult",
    job_dict: dict,
    language: str,
    pins: Sequence = (),
    preseed: "PreseedPlan | None" = None,
) -> TailoredCVData:
    """ADR-076 clause 3 (#538): the CV's ENTIRE deterministic tail as one pure,
    re-runnable function — the E049/ADR-067 join, the ADR-040/ADR-067 compose
    block (nesting, certifications, role facts, photo), and the not-yet-migrated
    SIGNAL-fated passes, in the exact pre-#538 order. Extracted verbatim so the
    terminal review closes over the COMPOSED document and a terminal-round
    correction is re-composed identically (reordering, never rerouting: no
    vault-verbatim field is ever routed through a writer LLM).

    ``profile_json`` is the SORTED, ``exclude_unconfirmed``-filtered generation
    copy every pass reads; ``raw_profile_json`` is the candidate's persisted
    profile dict, used ONLY for the photo patch (the pre-#538 inline code
    rebound the name for exactly that step).

    Per-pass fates stay with the #540 dispositioning table (canonical per
    ADR-076 amendment 3) — this function changes no pass mechanism and adds
    none. When a SIGNAL pass migrates, it leaves this function; the compose
    block stays.
    """
    tailored = _compose_prefix(prose_draft, profile_json, preseed=preseed)

    # #234 (Tiramisu founder-acceptance F1/F2): deterministically restore any
    # verbatim vault bullet that carries a claimable Keyword Ledger concept the
    # writer's draft dropped entirely. Keyed by the same profile WorkEntry.id
    # the budget uses (structural since assemble_tailored_cv).
    tailored = _restore_ledger_bullets(
        tailored, profile_json, keyword_ledger, budget, pins=pins, preseed=preseed,
        document_language=language,
    )

    # #261 (run-4 blind hiring-panel finding): deterministically prefer a
    # MEASURED outcome over a bare target/projection for the same initiative
    # (owner-scoped via the #196/#244 attribution machinery). MUST run after
    # _restore_ledger_bullets so a restored vault bullet is also covered.
    tailored = _prefer_measured_outcomes(tailored, profile_json, language, pins=pins)

    # #172: collapse near-duplicate skill tags (the shared ats_audit
    # predicate) so the CV is clean even when the master profile still
    # carries twins. After the language pass, which rewords the tags.
    tailored = _dedup_skills(tailored, pins=pins)

    # #250 (Tiramisu founder-acceptance blind-panel finding): drop bare skill
    # tags that are JD/ledger-concept echoes with no deterministic vault tie
    # (both blind reviewers independently flagged these as keyword-stuffing).
    # #386 reorder: runs BEFORE #192's cap — the cap used to rank doomed
    # echoes as tier-0 and starve vault-confirmed skills (ISO 9001) out of
    # the page, only for this pass to then delete the very entries the cap
    # protected. A dropped tag cannot be re-added below: the #192 guarantee
    # pool is vault skills only, and dropped ⇒ no vault tie.
    # ADR-103 cl. 5b (SG-13): a chip with no deterministic tie is no longer dropped
    # here. It reaches the delivered audit, where the call decides it against the
    # whole profile; ``_drop_ungrounded_jd_echo_skills`` still runs, on a copy, as the
    # ``cv.skill_untied`` fact (``cv_v2._skill_findings``).

    # #192: present a prioritised, JD-relevant SUBSET of the candidate's skills
    # instead of the whole master profile. Deterministic, downstream of the LLM +
    # language pass (so it ranks the final target-language tags): guarantees the
    # JD-required skills the candidate actually has, drops no-relevance tags over
    # the cap, and never invents a skill.
    tailored = _tailor_skills_to_jd(
        tailored, profile_json, job_dict, keyword_ledger, pins=pins, preseed=preseed
    )

    # Tiramisu wave-6 (blind hiring-panel run #6, 2026-07-26): restore any
    # skill name the ADR-038 language pass mangled (e.g. "GxP" expanded to
    # "Good Practice") back to the vault's exact string. MUST run before the
    # #376 guard just below, so that guard's near-dupe check compares against
    # the FINAL corrected spelling, not an intermediate mangled one. Only ever
    # rewrites a name already present; never adds or removes an entry.
    tailored = _restore_skill_spelling(tailored, profile_json)

    # #376 (ADR-064 charter run, section 4 finding F3): a skill named in a
    # generated bullet ("SAP PP und SAP MM") but missing from the generated
    # skills list ("SAP PP" only) -- the document contradicting itself. MUST
    # run LAST in the skills pipeline -- after every selection/cap/drop/
    # spelling pass above, and BEFORE tailored_data/the ATS audit are
    # persisted, so the audit (and any human reader) sees the final,
    # self-consistent document. Only ever ADDS a name already known-true and
    # already narrated; never invents, reorders, or removes an entry.
    tailored = _restore_narrative_named_skills(
        tailored, profile_json, keyword_ledger, document_language=language
    )

    # Ruling Q10-8: the skill a ticked term stands in for on THIS posting's CV
    # leaves the list (or yields its slot to the term). After every pass that
    # could add it back; the v2 compose settles the same pairs.
    tailored = _settle_twin_skills(tailored, keyword_ledger)

    # Populate photo_url from master profile's personal_info.
    # Stored path; resolved to base64 at render time in get_cv_html.
    photo_url = (raw_profile_json.get("personal_info") or {}).get("photo_url")
    if photo_url:
        tailored = tailored.model_copy(update={
            "contact": tailored.contact.model_copy(update={"photo_url": photo_url})
        })

    return tailored


async def _load_cv(
    cv_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> GeneratedCV:
    """The live CV ``cv_id`` of the acting user — a foreign id reads exactly like
    a missing one (ADR-092 cl. 6, S-10)."""
    owner = resolve_owner(user_id, site="cv._load_cv")
    return await owned_cv(db, cv_id, owner)


async def _user_target_cv_pages(db: AsyncSession, owner: uuid.UUID) -> int | None:
    """The user's own ``target_cv_pages`` setting (ADR-051 §1), ``None`` if unset."""
    from applire.models.user_settings import UserSettings

    result = await db.execute(
        select(UserSettings.target_cv_pages).where(UserSettings.user_id == owner)
    )
    return result.scalar_one_or_none()


async def _load_cv_ready(
    cv_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> GeneratedCV:
    record = await _load_cv(cv_id, db, user_id=user_id)
    if record.status != CVGenerationStatus.ready.value:
        raise LookupError(
            f"CV {cv_id} is not ready (status: {record.status}). "
            "Poll GET /api/cv/{cv_id}/status until status='ready'."
        )
    return record


async def _html_to_pdf(html: str, *, digital_source_type: str | None = None) -> bytes:
    """Render HTML to a provenance-marked PDF.

    ``digital_source_type`` (ADR-085, founder ruling 14 of 2026-09-05) is the
    ONE part of the mark this seam cannot derive: it says who authored the
    CONTENT, which is a property of the document row, not of the render. A
    caller holding a ``GeneratedCV`` passes
    ``digital_source_type_for_origin(record.origin)``; ``None`` keeps the
    uniform default, so nothing about the pipeline door changes.
    """
    provenance = (
        current_provenance(digital_source_type=digital_source_type)
        if digital_source_type is not None
        else None
    )

    async def _render(page: Any) -> bytes:
        await page.set_content(html, wait_until="networkidle")
        # ADR-085: the AI-provenance mark is applied at this one seam, so every
        # template, both document kinds and both doors inherit it.
        return await render_marked_pdf(
            page,
            format="A4",
            print_background=True,
            margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
            provenance=provenance,
        )

    # GB-2b: the render and Playwright's stop each have a time limit.
    pdf_bytes = await render_in_page(async_playwright(), _render)
    return pdf_bytes


# ---------------------------------------------------------------------------
# ADR-039: ATS audit persistence helpers
# ---------------------------------------------------------------------------


async def _latest_keyword_ledger(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    profile_json: dict | None = None,
    user_id: uuid.UUID | None = None,
) -> list[dict] | None:
    """Return the latest non-deleted GapAnalysis Keyword Ledger for *job_id* (ADR-048/US203).

    THE ledger read for the whole CV chain — generation, the ATS audit and the
    DOCX report all come through here, so the writer, the reviewer's
    DO-NOT-CLAIM presence block and the truthfulness panel cannot disagree about
    one term. ``None`` for legacy pre-E037 rows (then all missing default to
    honest-gap).

    #592 / ADR-048 amended: the persisted row is a statement about the vault as
    it stood when the analysis ran, and the vault keeps moving afterwards. The
    row is re-derived against the CURRENT vault here
    (:func:`keyword_ledger.refresh_persist_and_rescore` — read its docstring for
    the measurement) so a DO-NOT-CLAIM list can never contradict the very profile
    the writer is handed. ADR-092: the posting is shared, the analysis is the
    user's — the read is keyed on ``user_id`` too (explicit, else the owner
    context). **#670 / ADR-048 amended 2026-09-05: no longer read-only.**
    The refreshed row, the match score and the Gaps screen are persisted here, so the
    number the candidate sees matches the document they are about to receive — the
    ruling's accepted price is that a score they have already seen may move.

    ``profile_json`` — the caller's already-loaded vault, when it has one (the
    generation path does). Omitted, the profile is loaded from the analysis's own
    ``profile_id``.
    """
    owner = resolve_owner(user_id, site="cv._latest_keyword_ledger")
    result = await db.execute(
        select(GapAnalysis)
        .where(
            GapAnalysis.job_analysis_id == job_id,
            GapAnalysis.user_id == owner,
            GapAnalysis.deleted_at.is_(None),
        )
        .order_by(GapAnalysis.created_at.desc())
        .limit(1)
    )
    gap = result.scalar_one_or_none()
    if gap is None:
        return None
    if profile_json is None and gap.profile_id is not None:
        profile_row = await db.get(MasterProfile, gap.profile_id)
        profile_json = profile_row.profile_json if profile_row else None
    from applire.services.keyword_ledger import refresh_persist_and_rescore

    return await refresh_persist_and_rescore(
        gap, profile_json, db, seam="cv ledger read"
    )


@dataclass
class CondenseContext:
    """Everything the post-render measure-and-condense loop needs (E042/US238,
    ADR-051 §4). Built ONLY by ``_render_cv_background`` — it has the resolved target
    and the feedforward budget in hand. Its presence is what arms condensation;
    ``_update_ats_report_by_id`` (the section-editor re-audit) passes ``None`` so that
    path stays audit-only (amendment §1)."""

    budgets: "BudgetResult"
    target: int
    # ADR-077 clause 4: the application's active CV fact pins — threaded into
    # condense_to_budget so pin carriers never enter the removable set, and
    # into the terminal re-compose. Empty for legacy/audit-only paths.
    pins: tuple = ()
    # E068 / ADR-094 (CV_PIPELINE=v2): False = measure only. An overrun is then a
    # check finding fed into the terminal loop, never a deletion (W1-3 names the
    # exhaustion disposition). v1 keeps True — byte-identical.
    condense: bool = True
    # #786 L9/L18 (founder design, Hazelnut build 3): the page ladder holds every
    # delivery at <= target + 1 pages by cutting list-section volume in a fixed
    # order (services.cv_page_ladder). Runs in BOTH pipelines — the founder's
    # "never more than x+1" is not a v1/v2 property. ``skill_tier`` is the #192
    # rank for THIS job (skill_jd_tier_fn); None skips the skills rung.
    page_ladder: bool = True
    skill_tier: Any = None
    # ADR-112 cl. 5: how firmly each printed certificate is held
    # (``certificate_choice.ladder_rank``). ``None`` = nothing was judged: the word rule.
    cert_rank: Any = None


def _log_render_budget_iteration(
    *,
    cv_id: uuid.UUID,
    iteration: int,
    pages_before: int,
    pages_after: int,
    target: int,
    condense_fired: bool,
    condensation_exhausted: bool,
) -> None:
    """ADR-076 Amendment 3 §3 — always-on, structured instrumentation for ONE pass
    of the measure-and-condense loop below. Measurement only: this line is read
    AFTER the fact and never feeds back into the loop's own control flow, return
    value or persistence (the loop's ``break``/``for..else`` structure and the
    ``condense_to_budget`` call are unchanged by its presence).

    Deliberately its OWN vocabulary, not a ``REVIEW_COMPLIANCE`` shape: ADR-076
    Amendment 3 forbids reusing that text shape for a length question, so a length
    line and a corrector-compliance line can never be misread as the same kind of
    measurement. Mirrors the MECHANISM ``providers/llm/debug_log.py`` already uses
    for ``REVIEW_VERDICT`` / ``REVIEW_COMPLIANCE`` (stable prefix, always on,
    PII-free — counts and booleans only, never CV content) and the level split
    ``bullet_cuts.log_cuts`` uses for a constraint conflict — WARNING when
    ``condensation_exhausted`` (a document still shipping over budget is a real
    signal, exactly like ``REVIEW_EXHAUSTED`` / ``LETTER_OVER_BUDGET``), INFO
    otherwise.

    Answers the later condense-migration question two-sidedly, per iteration:
    not just whether condense fired, but whether firing it actually brought the
    page count down (compare ``pages_before``/``pages_after``) and whether it
    reached ``target``. ``iteration`` is the SAME field name and value
    ``cv_budget.condense_to_budget``'s ``TAIL_DELETE`` lines already carry (via
    ``bullet_cuts.log_cuts(..., iteration=iteration)``) for the bullets it cut in
    this same pass — that shared field is the correlation a reader uses to join a
    page-level outcome to the bullet-level cut detail (protected/load-bearing
    status), which TAIL_DELETE already owns and this line does not repeat.

    Only ever called from inside the bounded loop, which only runs when a
    ``CondenseContext`` was supplied and no ``section_overrides`` bail applies —
    the audit-only tails (``_update_ats_report_by_id``, the agent-authored-CV
    re-audit) never build a ``CondenseContext`` and so never reach this call.
    """
    level = logging.WARNING if condensation_exhausted else logging.INFO
    logger.log(
        level,
        "RENDER_BUDGET_ITERATION cv_id=%s iteration=%d pages_before=%d pages_after=%d "
        "target=%d condense_fired=%s condensation_exhausted=%s",
        cv_id, iteration, pages_before, pages_after, target, condense_fired,
        condensation_exhausted,
    )


async def _resolve_audit_target(record: GeneratedCV, db: AsyncSession) -> int:
    """Resolve the target page count for the audit band when no CondenseContext is
    supplied (legacy NULL-``target_pages`` rows and the section-editor re-audit path):
    the row's persisted ``target_pages`` if present, else the user setting resolved the
    same way ``generate_cv`` does (ADR-051 §1)."""
    if record.target_pages is not None:
        return record.target_pages
    # ADR-092: the setting of the ROW's owner.
    return resolve_target_pages(None, await _user_target_cv_pages(db, record.user_id))


def _vault_skill_forms_for_audit(profile_json: dict | None) -> list[str]:
    """#391 interim (PO-ruled 2026-08-15, ADR-076 amendment 4 point 6): the vault-
    form pool for the ``skills-weak-vault-tie`` ATS-report advisory — the same
    two sources ``_drop_ungrounded_jd_echo_skills``'s ``_vault_tied`` ties a
    rendered skill against (claimable skill names + every WorkEntry's
    ``technologies``). Deliberately duplicated here rather than imported from
    that function — the ADR-076 ruling requires ``_drop_ungrounded_jd_echo_skills``
    itself to stay byte-for-byte unchanged; this is a measurement-only reader
    (ADR-062 clause 5), never a second call site for the drop/keep decision.
    Keep this in sync with the ``vault_forms`` build inside
    ``_drop_ungrounded_jd_echo_skills`` if that logic ever changes.
    """
    if not profile_json:
        return []
    from applire.services.profile.reconcile.stance import claimable_skill_names

    forms: list[str] = claimable_skill_names(profile_json)
    for w in profile_json.get("work_experience") or []:
        if not isinstance(w, dict):
            continue
        for t in w.get("technologies") or []:
            if isinstance(t, str) and t.strip():
                forms.append(t.strip())
    return forms


@dataclass
class MeasuredRender:
    """The measure-and-condense loop's outcome, handed forward so downstream
    consumers (the terminal review's render-measure block, the ATS audit) read
    the SAME measurement instead of re-rendering (#538). ``text`` is the
    extracted PDF text of the final render; ``page_count`` its page count."""

    text: str
    page_count: int
    condensation_exhausted: bool
    target: int
    region: str
    # #786 L9/L18: the page-ladder cuts this measurement's document carries
    # (services.cv_page_ladder.LadderCut), in the order they were applied.
    ladder_cuts: tuple = ()


def _ladder_pin_predicate(pins: Sequence):
    """ADR-077 cl. 4 for the page ladder: a skill or certification carrying an
    active CV pin is never cut — the same containment fold as the skills pass."""
    from applire.services.scope_requirements import _norm_quote

    quotes = [
        _norm_quote(p.quote) for p in pins
        if not getattr(p, "stale", False) and "cv" in getattr(p, "targets", ())
        and getattr(p, "entry_type", "") in ("skill", "certification", "language")
    ]
    quotes = [q for q in quotes if q]
    if not quotes:
        return None
    return lambda text: any(q in _norm_quote(text) or _norm_quote(text) in q for q in quotes)


def _old_roles_before() -> int:
    """U-6: the end year before which a role counts as old (rung 6 of the ladder)."""
    from datetime import date

    from applire.services.cv_page_ladder import OLD_ROLE_YEARS

    return date.today().year - OLD_ROLE_YEARS


def _ladder_bullet_pins(pins: Sequence):
    """ADR-077 cl. 4 for ladder rung 6: the bullets of an old role a CV pin protects
    (the same carrier fold as condensation, ``pin_reach.bullet_pin_carrier_indices``)."""
    if not pins:
        return None
    from applire.services.pin_reach import bullet_pin_carrier_indices

    return lambda entry, texts: bullet_pin_carrier_indices(
        texts, entry_id=str(entry.get("id") or ""), pins=pins
    )


async def _apply_page_ladder(
    record: GeneratedCV,
    db: AsyncSession,
    condense_ctx: CondenseContext,
    *,
    text: str,
    count: int,
) -> tuple[str, int, list]:
    """#786 L9/L18: cut list-section volume rung by rung until the render is at
    most ``target + 1`` pages (services.cv_page_ladder). Re-renders after every
    step and stops at the limit; the snapshot is rebuilt in the same breath as
    each ``tailored_data`` write (amendment §2, as the condense loop does).
    Returns the final (text, count, applied cuts)."""
    from applire.services.ats_audit import extract_text_and_pages
    from applire.services.cv_page_ladder import (
        AUTO_CERT_KEEP, AUTO_SKILL_FLOOR, ladder_steps, merge_cuts, steps_that_paid,
    )
    from applire.services.cv_section_editor import build_content_snapshot

    limit = condense_ctx.target + 1
    before = count
    tier = condense_ctx.skill_tier
    applied: list = []
    # Ruling P-1 (build 8): every render, so the cuts that bought no page go back.
    renders: list[tuple[dict, str, int]] = [(record.tailored_data, text, count)]
    for step in ladder_steps(
        record.tailored_data, tier,
        pinned=_ladder_pin_predicate(condense_ctx.pins),
        # D-23: the automatic ladder never empties the skills section.
        skill_floor=AUTO_SKILL_FLOOR,
        # P-1: nor the certifications — the newest stay, and one the posting names.
        cert_keep=AUTO_CERT_KEEP,
        cert_protected=(
            (lambda name: tier(name) < 3)
            if tier is not None and condense_ctx.cert_rank is None else None
        ),
        cert_rank=condense_ctx.cert_rank,
    ):
        if count <= limit:
            break
        record.tailored_data = step.data
        record.content_snapshot = build_content_snapshot(
            TailoredCVData.model_validate(step.data)
        )
        applied.append(step.cut)
        html = await get_cv_html(record.id, db, user_id=record.user_id)
        pdf = await _html_to_pdf(html)
        text, count = extract_text_and_pages(pdf)
        renders.append((step.data, text, count))
    kept = steps_that_paid(before, [r[2] for r in renders[1:]], limit)
    if kept < len(applied):
        # P-1 part 3: still over the limit — put back the trailing cuts that did
        # not lower the page count; the card's auto_cuts then names only what stayed.
        data, text, count = renders[kept]
        record.tailored_data = data
        record.content_snapshot = build_content_snapshot(TailoredCVData.model_validate(data))
        applied = applied[:kept]
    logger.log(
        logging.WARNING if count > limit else logging.INFO,
        "PAGE_LADDER cv_id=%s target=%d pages_before=%d pages_after=%d cuts=%s",
        record.id, condense_ctx.target, before, count,
        [(c["kind"], len(c["items"])) for c in merge_cuts(applied)],
    )
    return text, count, applied


class PageOverflowConflict(ValueError):
    """The x+1 choice cannot be applied to this CV as it stands (no proposal, the
    content changed since the proposal, or a section edit sits on top) — 409."""


async def _propose_page_cut(
    record: GeneratedCV,
    db: AsyncSession,
    condense_ctx: CondenseContext | None,
    measured: MeasuredRender | None,
) -> None:
    """#786 L-3 (founder ruling 2026-10-22): the x+1 decision's proposal.

    When the delivered render is longer than the target, walk the page ladder
    further (dry run — ``tailored_data`` is restored) until the render reaches the
    target, and store the cuts that got it there plus the data after them. The
    person then keeps x+1 pages or cuts — deterministically, to exactly this data,
    so "Kürzen" removes precisely what the card named. No reachable target (the
    ladder runs out) leaves an empty proposal: nothing is offered.
    """
    from applire.services.ats_audit import extract_text_and_pages
    from applire.services.cv_page_ladder import ladder_steps, merge_cuts

    record.page_overflow = None
    if (
        measured is None or condense_ctx is None or not condense_ctx.page_ladder
        or measured.page_count <= condense_ctx.target or record.section_overrides
    ):
        return
    target = condense_ctx.target
    full = record.tailored_data
    tried: list = []
    reached: dict | None = None
    # ADR-099 cl. 7 (UAT-2 fix round, U-6): the card is shown WHENEVER the CV is over
    # target. When the ladder cannot reach the target, "kürzen" proposes the closest
    # reachable length — the shortest render the ladder produced — and the payload
    # says so (``reaches_target`` False, ``cut_pages`` > ``target``).
    best: tuple[int, int, dict] | None = None  # (pages, steps taken, data)
    try:
        for step in ladder_steps(
            full, condense_ctx.skill_tier, pinned=_ladder_pin_predicate(condense_ctx.pins),
            # U-6 (founder ruling 2026-10-28): the proposal may also shorten roles
            # that ended more than OLD_ROLE_YEARS ago — the person decides ("Kürzen");
            # the automatic target+1 ladder above never does.
            old_roles_before=_old_roles_before(),
            pinned_bullets=_ladder_bullet_pins(condense_ctx.pins),
            cert_rank=condense_ctx.cert_rank,
        ):
            record.tailored_data = step.data
            tried.append(step.cut)
            html = await get_cv_html(record.id, db, user_id=record.user_id)
            _text, count = extract_text_and_pages(await _html_to_pdf(html))
            if count < measured.page_count and (best is None or count < best[0]):
                best = (count, len(tried), step.data)
            if count <= target:
                reached = step.data
                break
    finally:
        record.tailored_data = full
    cut_pages: int | None = None
    if best is not None:
        cut_pages, n_steps, cut_data = best
        proposed = merge_cuts(tried[:n_steps])
    else:
        proposed, cut_data = [], None
    record.page_overflow = {
        "target": target,
        "actual": measured.page_count,
        "full_pages": measured.page_count,
        "proposed": proposed,
        "choice": None,
        "basis_hash": _subject_hash(full),
        "cut_data": cut_data,
        "full_data": None,
        "reaches_target": reached is not None,
        "cut_pages": cut_pages,
        # D-23 (ADR-099: no silent automatic cut): what the automatic target + 1
        # ladder already removed from THIS render, so the card can name it.
        "auto_cuts": merge_cuts(list(measured.ladder_cuts or ())),
    }
    logger.info(
        "PAGE_OVERFLOW_PROPOSAL cv_id=%s target=%d actual=%d reachable=%s cut_pages=%s cuts=%s",
        record.id, target, measured.page_count, reached is not None, cut_pages,
        [(c["kind"], len(c["items"])) for c in proposed],
    )


def _skills_override_lines(record: GeneratedCV) -> list[str] | None:
    """The section editor's skills list when the person edited the skills section
    (the render reads it instead of ``tailored_data["skills"]``), else None."""
    raw = (record.section_overrides or {}).get("skills")
    if not isinstance(raw, str):
        return None
    return [s.strip() for s in raw.split("\n") if s.strip()]


def _page_undo_plan(record: GeneratedCV, po: dict) -> tuple[dict, list[str] | None, list[str]] | None:
    """MD3-3: how "Kürzen" would be undone on the CV as it stands now.

    The CV unchanged since the cut → the exact data before it (byte-identical).
    The CV edited since → the cut items re-inserted into the CURRENT content
    (``cv_page_ladder.reinsert_cuts``; a skills-section edit gets its chips back in
    the edited list). Returns ``(data, skills_override, unrestorable)`` or None
    when there is nothing to undo from (no cut, or a pre-fix row without the data)."""
    from applire.services.cv_page_ladder import reinsert_cuts

    if po.get("choice") != "cut" or not po.get("full_data") or not po.get("cut_data"):
        return None
    if not record.section_overrides and _subject_hash(record.tailored_data) == _subject_hash(po["cut_data"]):
        return po["full_data"], None, []
    return reinsert_cuts(
        record.tailored_data or {}, po["full_data"], po["cut_data"],
        skills_override=_skills_override_lines(record),
    )


def _ladder_reach(po: dict) -> tuple[bool | None, int | None]:
    """``(reaches_target, cut_pages)`` of a stored page decision, with the defaults
    for a row stored before ADR-099 cl. 7 (a proposal then always reached). One
    reading for the public payload and the role menu."""
    has_cut = bool(po.get("cut_data"))
    return (
        po.get("reaches_target", True if has_cut else None),
        po.get("cut_pages", po.get("target") if has_cut else None),
    )


def _wants_shortenable_roles(record: GeneratedCV) -> bool:
    """R-1: the person may pick roles to shorten only while no cut is applied, no
    section edit sits on the CV (the cut path's ``unedited`` gate) and the ladder
    cannot reach the target (``cut_pages`` None or ``reaches_target`` False)."""
    po = record.page_overflow
    if not po or po.get("choice") == "cut" or record.section_overrides:
        return False
    reaches, cut_pages = _ladder_reach(po)
    return cut_pages is None or reaches is False


def _shortenable_roles_now(record: GeneratedCV, pins: Sequence | None = ()) -> list[dict]:
    if pins is None or not _wants_shortenable_roles(record):
        return []
    from applire.services.cv_page_ladder import shortenable_roles

    return shortenable_roles(record.tailored_data or {}, pinned_bullets=_ladder_bullet_pins(pins))


class PageOverflowPinsUnavailable(PageOverflowConflict):
    """R-1: the fact pins could not be loaded, so a write that must protect them
    (ADR-077 cl. 4) refuses — 409, the route's "cannot do this now" code."""


async def _cv_pins(record: GeneratedCV, db: AsyncSession) -> list:
    """The application's active CV pins, rebuilt out of band (``condense_ctx.pins``
    exists only during generation). FAIL-CLOSED: a load failure raises
    ``PageOverflowPinsUnavailable`` — apply and preview must never strip bullets a
    pin protects."""
    try:
        from applire.services.application import get_application_for_job
        from applire.services.fact_pins import load_pins
        from applire.services.pin_reach import active_pins

        app = await get_application_for_job(record.job_analysis_id, record.user_id, db)
        if app is None or not app.pinned_facts:
            return []
        return active_pins(load_pins(app), "cv")
    except Exception as exc:
        logger.error("fact-pin load failed for page-overflow CV %s (%s)", record.id, type(exc).__name__)
        clog.debug("fact-pin load failed for page-overflow CV %s", record.id, exc_info=True)
        raise PageOverflowPinsUnavailable("the fact pins could not be loaded; try again") from exc


async def _public_with_pins(record: GeneratedCV, db: AsyncSession) -> dict | None:
    """``page_overflow_public`` for a door with a session: loads the pins when the
    role list is wanted. The read-only listing degrades to an EMPTY list when the
    pins cannot load (never over-offers)."""
    pins: Sequence | None = ()
    if _wants_shortenable_roles(record):
        try:
            pins = await _cv_pins(record, db)
        except PageOverflowPinsUnavailable:
            pins = None
    return page_overflow_public(record, pins=pins)


def page_overflow_public(
    record: GeneratedCV, *, user_id: uuid.UUID | None = None, pins: Sequence | None = (),
) -> dict | None:
    """The x+1 decision as the CV page reads it — never the stored data copies.
    ``cut_available``: "Kürzen" can be applied to the CV as it stands (same content as
    at the proposal, no section edit on top, a proposal that reaches the target).
    ``uncut_available``: the cut can be undone — also after a later edit (MD3-3).
    ``actual`` is the CV's page count as it stands now (refreshed by every switch);
    ``full_pages`` the count with nothing cut — what "keep" gives (A-3b)."""
    po = record.page_overflow
    if not po:
        return None
    choice = po.get("choice")
    unedited = not record.section_overrides
    current = _subject_hash(record.tailored_data)
    cut_available = (
        choice != "cut" and unedited and bool(po.get("cut_data"))
        and current == po.get("basis_hash")
    )
    plan = _page_undo_plan(record, po)
    uncut_available = plan is not None and not plan[2]
    reaches_target, cut_pages = _ladder_reach(po)
    return {
        "target": po.get("target"),
        "actual": po.get("actual"),
        "full_pages": po.get("full_pages") or po.get("actual"),
        "proposed": po.get("proposed") or [],
        "choice": choice,
        "cut_available": cut_available,
        "uncut_available": uncut_available,
        # ADR-099 cl. 7: False = "kürzen" reaches only ``cut_pages`` (closest
        # reachable); None on a proposal stored before the field (it reached).
        "reaches_target": reaches_target,
        "cut_pages": cut_pages,
        # D-23: what the automatic ladder cut before the card was shown ([] on
        # older rows and when nothing was cut).
        "auto_cuts": po.get("auto_cuts") or [],
        # R-1: the roles the person may shorten (see ``_wants_shortenable_roles``).
        "shortenable_roles": _shortenable_roles_now(record, pins),
    }


def _snapshot_keeping_ids(old: dict | None, tailored: TailoredCVData) -> dict:
    """Rebuild the section editor's snapshot for new content WITHOUT re-minting the
    position ids: a ``position::<id>`` override written before the switch must keep
    pointing at its role (the page ladder never adds, drops or reorders roles)."""
    from applire.services.cv_section_editor import build_content_snapshot

    snap = build_content_snapshot(tailored)
    old_positions = (old or {}).get("positions") or []
    for pos in snap.get("positions") or []:
        idx = pos.get("index")
        if isinstance(idx, int) and idx < len(old_positions) and old_positions[idx].get("id"):
            pos["id"] = old_positions[idx]["id"]
    return snap


async def _render_pages(record: GeneratedCV, db: AsyncSession) -> int:
    """Render the row as it stands now (one Chromium launch) and count its pages."""
    from applire.services.ats_audit import extract_text_and_pages

    html = await get_cv_html(record.id, db, user_id=record.user_id)
    return extract_text_and_pages(await _html_to_pdf(html))[1]


async def _measure_data(record: GeneratedCV, data: dict, db: AsyncSession) -> int:
    """R-1: the page count ``record`` would have with ``data`` as its content — a
    candidate render. The row is swapped in memory only (autoflush off, restored in
    ``finally``): nothing reaches the database."""
    original = record.tailored_data
    try:
        with db.sync_session.no_autoflush:
            record.tailored_data = data
            return await _render_pages(record, db)
    finally:
        record.tailored_data = original


async def _measure_current(record: GeneratedCV, db: AsyncSession) -> "MeasuredRender | None":
    """Render the CV as it stands (overrides applied) once, for the page count the
    card shows AND the re-audit (same audit-only shape as the section-editor door:
    the row's target, the default region, no condense). None on a render failure —
    the audit then renders by itself and the stored count is left as it was."""
    from applire.services.ats_audit import extract_text_and_pages

    try:
        html = await get_cv_html(record.id, db, user_id=record.user_id)
        text, count = extract_text_and_pages(await _html_to_pdf(html))
        target = await _resolve_audit_target(record, db)
    except Exception as _exc:
        logger.error("PAGE_OVERFLOW_MEASURE failed cv_id=%s (%s)", record.id, type(_exc).__name__)
        clog.debug("PAGE_OVERFLOW_MEASURE failed cv_id=%s", record.id, exc_info=True)
        return None
    return MeasuredRender(text, count, False, target, DEFAULT_REGION)


class PageOverflowBadRoles(ValueError):
    """R-1: a role index that is not on the CV's shortenable list — 422."""


#: R-1: previews launch a fresh Chromium each (``_html_to_pdf`` has no pool and no
#: limit, REFUTE item 7) — serialise them so a burst cannot exhaust the host.
_PREVIEW_RENDERS = asyncio.Semaphore(1)


async def _checked_user_cut(
    record: GeneratedCV, roles: list[int], db: AsyncSession
) -> tuple[dict, "LadderCut"]:
    """The cut for the person's ``roles`` over the CV as it stands. Raises
    ``PageOverflowBadRoles`` for an index outside ``shortenable_roles``."""
    from applire.services.cv_page_ladder import shorten_roles

    pins = await _cv_pins(record, db)
    allowed = {r["index"] for r in _shortenable_roles_now(record, pins)}
    bad = sorted(set(roles) - allowed)
    if bad:
        raise PageOverflowBadRoles(f"roles {bad} cannot be shortened on this CV")
    return shorten_roles(
        record.tailored_data or {}, roles, pinned_bullets=_ladder_bullet_pins(pins)
    )


async def preview_page_overflow_roles(
    cv_id: uuid.UUID,
    roles: list[int],
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> int:
    """R-1: the page count the CV would have with ``roles`` shortened. One render of
    the candidate, no write, outside ``document_lock``. Raises ``LookupError`` (404),
    ``PageOverflowConflict`` (409) or ``PageOverflowBadRoles`` (422)."""
    owner = resolve_owner(user_id, site="cv.preview_page_overflow_roles")
    try:
        record = await owned_cv(db, cv_id, owner)
    except LookupError:
        raise LookupError(f"CV {cv_id} not found") from None
    if record.status != CVGenerationStatus.ready.value or not record.page_overflow:
        raise PageOverflowConflict("this CV has no page decision to make")
    async with _PREVIEW_RENDERS:
        candidate, _cut = await _checked_user_cut(record, roles, db)
        return await _measure_data(record, candidate, db)


#: R-1/D2: the ladder's stored proposal fields a person's role pick overwrites.
_LADDER_PICK_FIELDS = ("cut_data", "basis_hash", "proposed", "cut_pages", "reaches_target")


async def set_page_overflow_choice(
    cv_id: uuid.UUID,
    choice: str,
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
    roles: list[int] | None = None,
) -> dict:
    """Apply the person's x+1 choice ("keep" | "cut") and remember it on the CV.

    "cut" swaps in the proposal's data — no LLM, the exact cuts the card named —
    and keeps the full data so the choice can be changed back. "keep" after a cut
    undoes it (MD3-3): the exact data before the cut when nothing changed since,
    else the cut items re-inserted into the CURRENT CV (a later section edit stays);
    409 only when that is impossible, and then the detail names what the cut
    removed. Either content swap rebuilds the snapshot (position ids kept), re-renders
    once for the page count (``actual``) and re-audits. Raises ``LookupError`` (404)
    or ``PageOverflowConflict`` (409)."""
    import copy

    from applire.services.review_state import document_lock

    if choice not in ("keep", "cut"):
        raise PageOverflowConflict(f"unknown choice {choice!r}")
    owner = resolve_owner(user_id, site="cv.set_page_overflow_choice")
    async with document_lock("cv", cv_id):
        try:
            record = await owned_cv(db, cv_id, owner)
        except LookupError:
            raise LookupError(f"CV {cv_id} not found") from None
        if record.status != CVGenerationStatus.ready.value or not record.page_overflow:
            raise PageOverflowConflict("this CV has no page decision to make")
        po = dict(record.page_overflow)
        if roles is not None:
            # R-1: the person's own pick replaces the stored proposal. It is built from
            # the CV as it stands, so the cut path below sees a proposal that matches it.
            if choice != "cut":
                raise PageOverflowBadRoles("roles is only valid with choice=cut")
            if po.get("choice") == "cut":
                raise PageOverflowConflict("a cut is already applied: undo it first")
            if record.section_overrides:
                raise PageOverflowConflict("the CV has section edits: nothing can be shortened")
            candidate, cut = await _checked_user_cut(record, roles, db)
            if not cut.items:
                raise PageOverflowConflict("nothing to shorten on the chosen roles")
            # D2: remember what the ladder had stored, so an undo returns to that card.
            # Only the keys that were present: an absent key must come back absent.
            po["ladder_before_pick"] = {
                k: copy.deepcopy(po[k]) for k in _LADDER_PICK_FIELDS if k in po
            }
            # m-3: and the choice it was made from — a pick off the kept line must
            # return to the kept line, not to undecided.
            po["ladder_before_pick"]["choice"] = po.get("choice")
            po.update(
                cut_data=candidate, basis_hash=_subject_hash(record.tailored_data),
                proposed=[cut.as_dict()], cut_pages=None, reaches_target=False,
            )
            record.page_overflow = po
        if po.get("choice") == choice:
            return await _public_with_pins(record, db)
        public = page_overflow_public(record)  # flags only; roles not needed
        new_data: dict | None = None
        new_skills: list[str] | None = None
        if choice == "cut":
            if not po.get("cut_data"):
                # A-3b: an empty proposal — the ladder cannot reach the target.
                raise PageOverflowConflict(
                    "nothing to cut: no cut brings this CV down to its page target"
                )
            if not public["cut_available"]:
                raise PageOverflowConflict("the CV changed since the proposal")
            po["full_data"] = record.tailored_data
            po.setdefault("full_pages", po.get("actual"))
            new_data = po["cut_data"]
        elif po.get("choice") == "cut":
            plan = _page_undo_plan(record, po)
            if plan is None or plan[2]:
                removed = ", ".join(
                    item for c in po.get("proposed") or [] for item in c.get("items") or []
                )
                raise PageOverflowConflict(
                    f"the cut cannot be undone on this CV as it stands; it removed: {removed}"
                )
            new_data, new_skills, _ = plan
            po["full_data"] = None
            before_pick = po.pop("ladder_before_pick", None)
            if before_pick is not None:
                # D2: an undo of the PERSON's cut is not a decision to keep: the card
                # returns to what it showed before the pick — undecided, or the kept
                # line the pick was made from (m-3).
                for k in _LADDER_PICK_FIELDS:
                    po.pop(k, None)
                before_pick = copy.deepcopy(before_pick)
                choice = before_pick.pop("choice", None)
                po.update(before_pick)
        po["choice"] = choice
        record.page_overflow = po
        logger.info("PAGE_OVERFLOW_CHOICE cv_id=%s choice=%s", record.id, label(choice))
        if new_data is None:
            # 786:237 (WP-T hunk): no new data, no re-audit — the stored report's
            # page-length row says the decision.
            from applire.services.ats_audit import decide_kept_page_length

            record.ats_report = decide_kept_page_length(record.ats_report, _pages_kept_at(po))
            await db.commit()
        else:
            old_snapshot = record.content_snapshot
            record.tailored_data = copy.deepcopy(new_data)
            if new_skills is not None:
                overrides = dict(record.section_overrides or {})
                overrides["skills"] = "\n".join(new_skills)
                record.section_overrides = overrides
            record.content_snapshot = _snapshot_keeping_ids(
                old_snapshot, TailoredCVData.model_validate(new_data)
            )
            measured = await _measure_current(record, db)
            if measured is not None:
                po = dict(po)
                po["actual"] = measured.page_count
                if roles is not None:
                    # R-1: the pick's own length, measured on the applied content.
                    po["cut_pages"] = measured.page_count
                    po["reaches_target"] = measured.page_count <= (po.get("target") or 0)
                record.page_overflow = po
            await _update_ats_report(record, db, measured=measured)
        return await _public_with_pins(record, db)


async def _measure_and_condense(
    record: GeneratedCV,
    db: AsyncSession,
    condense_ctx: CondenseContext,
) -> MeasuredRender:
    """E042/US238 (ADR-051 §4): the bounded measure-and-condense loop — render,
    count pages, and on overrun apply the deterministic ``condense_to_budget``
    pass (max 2 iterations), re-rendering between passes and rebuilding
    ``content_snapshot`` from the final condensed data so the section editor
    never serves pre-condense bullets (amendment §2).

    ADR-076 clause 3 (#538): moved OUT of ``_update_ats_report`` and ahead of
    the terminal review — a content write may not happen after the terminal
    verdict, so the length mechanism runs before it and the verdict sees the
    real render measure. Mechanism, bounds, the section-overrides bail rule
    (amendment §1) and the RENDER_BUDGET_ITERATION instrumentation are
    unchanged from the pre-#538 inline loop. The pass's fate stays with the
    #540 table (SIGNAL split, layered fallback-apply — ADR-076 amendment 3);
    this move changes its position, not its pen.

    Raises on render-engine failure — the CALLER degrades to an unmeasured
    delivery (the audit renders on its own and never fails generation).
    """
    from applire.services.ats_audit import extract_text_and_pages
    from applire.services.cv_budget import condense_to_budget
    from applire.services.cv_section_editor import build_content_snapshot

    target = condense_ctx.target
    region = condense_ctx.budgets.region
    condensation_exhausted = False

    # Bail rule (amendment §1): never condense over an override. A section PATCH can
    # land mid-generation; the audit render applies overrides the loop must not fight.
    if record.section_overrides:
        html = await get_cv_html(record.id, db, user_id=record.user_id)
        pdf = await _html_to_pdf(html)
        text, count = extract_text_and_pages(pdf)
        return MeasuredRender(text, count, False, target, region)

    # Bounded measure-and-condense loop (max 2 condense iterations, ADR-051 §4/§6).
    text = ""
    count = 0
    # ADR-076 Amendment 3 §3 (RENDER_BUDGET_ITERATION instrumentation): a
    # fired iteration's "after" page count is only known at the NEXT
    # measurement this loop already takes — the top of the following
    # iteration, or the final re-render in the `else` clause below — so
    # `pending_iteration` holds the fired iteration's number and its
    # "before" count until that measurement lands. No render is added
    # purely to observe it; this only reads counts the loop already
    # computes for its own purposes.
    pending_iteration: tuple[int, int] | None = None
    for iteration in (1, 2):
        html = await get_cv_html(record.id, db, user_id=record.user_id)
        pdf = await _html_to_pdf(html)
        text, count = extract_text_and_pages(pdf)
        if pending_iteration is not None:
            prev_iteration, prev_before = pending_iteration
            _log_render_budget_iteration(
                cv_id=record.id, iteration=prev_iteration,
                pages_before=prev_before, pages_after=count, target=target,
                condense_fired=True, condensation_exhausted=False,
            )
            pending_iteration = None
        if count <= target or not condense_ctx.condense:
            _log_render_budget_iteration(
                cv_id=record.id, iteration=iteration, pages_before=count,
                pages_after=count, target=target, condense_fired=False,
                condensation_exhausted=False,
            )
            break
        condensed, changed = condense_to_budget(
            record.tailored_data, condense_ctx.budgets, iteration,
            pins=condense_ctx.pins,
        )
        if not changed:
            # Nothing left to cut — the overrun is structural (education/skills).
            condensation_exhausted = True
            _log_render_budget_iteration(
                cv_id=record.id, iteration=iteration, pages_before=count,
                pages_after=count, target=target, condense_fired=False,
                condensation_exhausted=True,
            )
            break
        record.tailored_data = condensed
        # Snapshot rebuild (amendment §2): rebuild IMMEDIATELY, in the same
        # breath as the tailored_data mutation — not after the loop settles.
        # Whole-branch review Finding 3: if the next iteration's re-render
        # raises (caught by the caller / the audit's except), the commit must
        # never see condensed tailored_data paired with a stale pre-condense
        # snapshot (the section editor would re-serve pre-condense bullets,
        # the silent un-condense trap, reopened via this error path).
        record.content_snapshot = build_content_snapshot(
            TailoredCVData.model_validate(record.tailored_data)
        )
        pending_iteration = (iteration, count)
    else:
        # Both iterations applied without meeting the target — measure the final
        # render and report the honest state.
        html = await get_cv_html(record.id, db, user_id=record.user_id)
        pdf = await _html_to_pdf(html)
        text, count = extract_text_and_pages(pdf)
        condensation_exhausted = count > target
        if pending_iteration is not None:
            prev_iteration, prev_before = pending_iteration
            _log_render_budget_iteration(
                cv_id=record.id, iteration=prev_iteration,
                pages_before=prev_before, pages_after=count, target=target,
                condense_fired=True,
                condensation_exhausted=condensation_exhausted,
            )
    # #786 L9/L18: never more than target + 1 pages — the ladder cuts list-section
    # volume (never a bullet) once the bullet levers above are spent or disarmed.
    cuts: list = []
    if condense_ctx.page_ladder and count > target + 1:
        text, count, cuts = await _apply_page_ladder(
            record, db, condense_ctx, text=text, count=count
        )
        condensation_exhausted = count > target
    return MeasuredRender(
        text, count, condensation_exhausted, target, region, ladder_cuts=tuple(cuts)
    )


def _subject_hash(tailored_data: dict) -> str:
    """#538 subject-identity instrument (ADR-076 clause 3): the canonical content
    hash of a document state — used to prove "the subject the terminal verdict
    was rendered over IS the delivered document".

    Hashes the FULL ``tailored_data`` (canonical JSON, sorted keys), NOT the
    ``content_snapshot``: the snapshot mints random position uuids on every
    build and carries only summary/positions/skills — certifications, role
    facts, project nesting and the photo (exactly the compose-class fields this
    reordering governs) live only in ``tailored_data``. The snapshot is a pure
    projection of ``tailored_data``, so tailored-data identity implies
    snapshot-content identity.

    The canonicalisation itself is shared with the letter mount (#539) via
    ``services.subject_identity`` — one hash definition, two mounts.
    """
    from applire.services.subject_identity import subject_hash

    return subject_hash(tailored_data)


def _log_subject_identity(
    *,
    cv_id: uuid.UUID,
    verdict_hash: str,
    delivered_hash: str,
    match: bool,
    terminal_rounds: int,
    reentered: int,
    reentry_exhausted: bool,
) -> None:
    """#538 — always-on, structured subject-identity line. Measurement plus the
    clause-3 re-entry trigger: the CALLER re-enters review on a mismatch; this
    function only ever logs (PII-free: hashes and counts, never content).

    Deliberately its OWN vocabulary (pattern: RENDER_BUDGET_ITERATION), never a
    ``REVIEW_COMPLIANCE`` shape — subject identity is a topology property, not a
    corrector-compliance measurement, and the two must never be misread as the
    same kind of number. WARNING on mismatch (a delivered document whose final
    state the terminal verdict did not cover is a real signal, exactly like
    ``REVIEW_EXHAUSTED``), INFO otherwise.

    ``terminal_rounds`` counts terminal ``review_and_refine`` invocations so
    far (0 = review layer disabled); ``reentered`` counts subject-identity
    re-entries already taken for this delivery. ``reentry_exhausted`` is True
    when the terminal loop's re-entry bound closed over a FINAL corrector
    change that was therefore never re-reviewed — the delivered content is
    then re-composed but its last edit carries no verdict (the bounded
    clause-3 exception). WARNING in that case too: an unstructured warning
    alone was refuted as "bookkeeping, not testimony" in the pre-propagation
    adversarial pass — this field is the structured, countable signal.
    """
    level = logging.INFO if (match and not reentry_exhausted) else logging.WARNING
    logger.log(
        level,
        "REVIEW_SUBJECT_IDENTITY cv_id=%s verdict_hash=%s delivered_hash=%s "
        "match=%s terminal_rounds=%d reentered=%d reentry_exhausted=%s",
        cv_id, verdict_hash, delivered_hash, match, terminal_rounds, reentered,
        reentry_exhausted,
    )


@dataclass
class TerminalReviewResult:
    """Outcome of one `_terminal_review` invocation (#538)."""

    prose_draft: dict
    measured: MeasuredRender | None
    rounds: int
    reentry_exhausted: bool
    # #563 (D): how the terminal review actually ENDED — approved, exhausted with
    # findings open, or stopped on a cycle — folded across every invocation of this
    # delivery's terminal loop (`worse_of`), so a clean re-entry round cannot erase an
    # earlier exhaustion that already shipped content. `None` only when the review
    # layer produced no settle at all. Reported as the ADR-039 `terminal-review` check.
    outcome: "TerminalReviewOutcome | None" = None
    # R-2: the RAW compose of ``prose_draft`` (no condense, no ladder) — the
    # "final" side of the reviewed→delivered delta (``review_delta``).
    final_raw: "TailoredCVData | None" = None


def _with_unreviewed_delta(
    outcome: "TerminalReviewOutcome | None",
    final_raw: "TailoredCVData | None",
    record: GeneratedCV,
) -> "TerminalReviewOutcome | None":
    """R-2: attach what changed after the last verdict to an outcome whose findings do
    not stand against the delivered draft. Fail-open — a report line never fails a CV."""
    if (
        outcome is None
        or outcome.findings_stand_against_delivered
        or outcome.reviewed_subject is None
    ):
        return outcome
    try:
        from dataclasses import replace as _dc_replace

        from applire.services.review_delta import cv_unreviewed_changes

        changes = cv_unreviewed_changes(
            outcome.reviewed_subject,
            TailoredCVData.model_validate(record.tailored_data),
            record.content_snapshot,
            final_raw=final_raw,
        )
        return _dc_replace(outcome, unreviewed_changes=changes or None)
    except Exception as _exc:
        logger.error("unreviewed-delta measurement failed for CV %s — not recorded (%s)", record.id, type(_exc).__name__)
        clog.debug("unreviewed-delta measurement failed for CV %s — not recorded", record.id, exc_info=True)
        return outcome


def _cv_prose_shape_ok(draft: Any) -> bool:
    """D-26 (Hazelnut build 5, r5 bench): the CV corrector's draft has the prose
    shape — a ``summary`` string, a non-empty ``work`` list of entries with ids, a
    ``skills`` list. A corrector that answered only ``{"analysis": …}`` was taken as
    "omitted every work entry" and an EMPTY CV (no summary, no bullet, no skill)
    shipped on the re-entry bound. A wrong-shape draft is a failed correction:
    ``review_and_refine`` ships the last known-good draft (the letter's
    ``letter_shape_ok`` precedent). A shape fact, never a judgement."""
    if not isinstance(draft, dict):
        return False
    work = draft.get("work")
    return (
        isinstance(draft.get("summary"), str)
        and isinstance(draft.get("skills"), list)
        and isinstance(work, list) and len(work) > 0
        and all(isinstance(w, dict) and w.get("id") for w in work)
    )


def _cv_default_rules():
    """The CV's default rule set (ADR-104): what a CV block reads when no generation's
    set is at hand (the v1 path; identical bytes to the v2 default in step 0a)."""
    from applire.rules import default_rule_set

    return default_rule_set("cv")


async def _terminal_review(
    record: GeneratedCV,
    db: AsyncSession,
    *,
    prose_draft: dict,
    source_material: str,
    provider: LLMProvider,
    profile_json: dict,
    raw_profile_json: dict,
    keyword_ledger: list[dict],
    budget: "BudgetResult",
    job_dict: dict,
    language: str,
    condense_ctx: CondenseContext,
    measured: MeasuredRender | None,
    preseed: "PreseedPlan | None" = None,
    demand_record: "DemandRecord | None" = None,
    v2: "V2Terminal | None" = None,
    posting_terms: tuple[str, ...] = (),
) -> TerminalReviewResult:
    """ADR-076 clause 3 (#538): the TERMINAL review — the verdict that closes
    over the COMPOSED document (the delivered artifact), with the real render
    measure attached.

    Topology: the reviewer's subject is built per round by COMPOSING the
    current prose draft through the full deterministic tail
    (``_compose_document``) — reordering, never rerouting: the corrector only
    ever receives and emits the PROSE shape (ADR-067), so no vault-verbatim
    field is ever routed through a writer LLM. When a terminal corrector round
    changes the draft, the change re-enters review over a fresh composition
    and a fresh render measure (clause 3's re-entry rule), bounded by
    ``CV_TERMINAL_REENTRY_MAX``; on bound exhaustion the document ships with
    the gap loudly logged (ship-and-report — never a delivery gate, the
    2026-08-13 precedent: no structural gate on ``approved``).

    **SF-WRITE.29 (#668, clause 3 amended 2026-09-08):** the corrector is shown
    that SAME composition as read-only context (``_corrector_prompt`` below),
    so a finding about composed-only content is actionable and a finding about
    content the tail deleted is not contradicted by the corrector's own last
    output. The corrector's INPUT and OUTPUT schema are unchanged — the prose
    shape, and only that.

    The subject cache is seeded with ``record.tailored_data`` AS IS: on the
    normal path that equals ``compose(prose_draft)`` post-condense; on a
    subject-identity re-entry (a detected post-verdict mutation) it is the
    mutated content itself — the CHANGE re-enters review, it is not silently
    reverted.

    Uses ``review_and_refine`` — the same loop machinery as every chain, so the
    wave-2 settle-path/fallback wiring and the #537 compliance measurement
    apply, and future #540 SIGNAL migrations attach here via ``signal_ids``
    without a second loop implementation (ADR-066).
    """
    from applire.prompts.review_cv_tailoring import (
        TERMINAL_REVIEW_SYSTEM_PROMPT,
        build_terminal_review_prompt,
    )
    from applire.services.cv_section_editor import build_content_snapshot
    def _canon(d: dict) -> str:
        return _json.dumps(d, sort_keys=True, default=str)

    # ADR-072 clause 4 amended 2026-09-08 (#666, founder ruling 1 of 2026-09-05):
    # the retention forms of the concepts THIS round's under-claim signal demanded.
    # A cell rather than a closure variable because `_compose` is defined before the
    # wrapper that fills it, and because the loop below re-reads it every round.
    demanded_cell: dict[str, tuple[tuple[str, ...], ...]] = {"groups": ()}
    # ADR-072 clause 4 amended 2026-09-17 (#415, ruling W-1): the SECOND provenance. The
    # 2026-09-05 ruling reads "a coverage OR under-claim signal"; #666 built one of the
    # two, and `SF-WRITE.29`'s measured deadlock is on the other — round 1's corrector
    # added the two bullets the reviewer's blocking COVERAGE finding demanded, the compose
    # that followed cut both, round 2 re-raised the same absence. Own cell because the two
    # demands measure absence over different corpora (see `BudgetResult`).
    coverage_demanded_cell: dict[str, tuple[tuple[str, ...], ...]] = {"groups": ()}

    def _budget_for_round() -> "BudgetResult":
        """``budget`` carrying this round's demanded concepts.

        `dataclasses.replace` on a frozen dataclass rather than a new parameter on
        `_compose_document`: the demand has to reach TWO consumers that already take
        the budget — the cap inside `_restore_ledger_bullets` and
        `condense_to_budget` on the re-entry measure — and threading one value through
        two signatures is how the #540 cap-vs-condense seam was created the first time.
        """
        from dataclasses import replace

        return replace(
            budget,
            demanded_concepts=demanded_cell["groups"],
            coverage_demanded_concepts=coverage_demanded_cell["groups"],
        )

    def _compose(draft: dict) -> TailoredCVData:
        if v2 is not None:
            # E068 / ADR-094: the v2 compose is the join by id only.
            return v2.compose(draft, profile_json, raw_profile_json)
        return _compose_document(
            draft,
            profile_json,
            raw_profile_json=raw_profile_json,
            keyword_ledger=keyword_ledger,
            budget=_budget_for_round(),
            job_dict=job_dict,
            language=language,
            # ADR-077 clause 4: a terminal-round re-compose keeps the same
            # pin partition as the original compose (rule-against-one-of-N).
            pins=condense_ctx.pins,
            # #724: and the same language preseed, so a re-composition cannot
            # re-add the English vault bullet next to its own translation.
            preseed=preseed,
        )

    subject_by_draft: dict[str, TailoredCVData] = {
        _canon(prose_draft): TailoredCVData.model_validate(record.tailored_data)
    }
    measure_cell: dict[str, MeasuredRender | None] = {"measured": measured}

    def _terminal_base(source: str, composed: dict) -> str:
        m = measure_cell["measured"]
        if v2 is not None:
            from applire.prompts.review_cv_tailoring import build_v2_terminal_review_prompt

            return build_v2_terminal_review_prompt(
                source,
                composed,
                page_count=(m.page_count if m is not None else None),
                target=(m.target if m is not None else condense_ctx.target),
                condensation_exhausted=False,
                document_language=language,
            )
        return build_terminal_review_prompt(
            source,
            composed,
            page_count=(m.page_count if m is not None else None),
            target=(m.target if m is not None else condense_ctx.target),
            condensation_exhausted=(m.condensation_exhausted if m is not None else False),
            # #759: the reviewer must not demand the profile's other-language wording.
            document_language=language,
        )

    # The US213 coverage wrapper computes verified coverage over the SUBJECT —
    # the composed document — so restored/joined content finally counts toward
    # coverage (the run-C class: evidence present in the writer's input,
    # invisible to a prose-only coverage check).
    # GB-26 (founder ruling 2026-11-30, ADR-048 am. 2026-11-30): the final review
    # carries no VERIFIED COVERAGE block — a claimable term the composed CV does not
    # show is never a reviewer issue; it is the optional ``cv.missing_terms`` note.
    # `coverage_demanded_cell` stays empty (the #415 exemption receives nothing).

    # ADR-077 amended 2026-08-26 (#580): the PINNED FACTS CHECK over the COMPOSED
    # subject (certifications/education joined — measurable here, still never
    # demanded). Its own wrapper = its own one-demand-per-pin bound for this
    # terminal review, re-entries included (the closure outlives the loop below).
    from applire.services.pin_reach import (
        PINNED_FACT_SIGNAL_ID,
        ensure_pinned_fact_signal_registered,
        pinned_facts_reviewer_prompt_fn,
    )

    _pinned_fn = (
        pinned_facts_reviewer_prompt_fn(
            _terminal_base, list(condense_ctx.pins), profile_json, keyword_ledger, composed=True
        )
        if condense_ctx.pins
        else _terminal_base
    )
    ensure_pinned_fact_signal_registered()

    # F-5 (#672 line 124): the SIGNATURE STORY FIGURES block — check 11's ground truth.
    # Outermost wrapper, so its block is the last thing the reviewer reads and its scan
    # runs over the same COMPOSED subject the coverage and pin wrappers use (a cache hit
    # on `_subject_for`). One wrapper per `review_and_refine` invocation = one demand
    # bound per figure, exactly like the pin wrapper above.
    #
    # NOT wired into `BudgetResult.demanded_concepts` / `coverage_demanded_concepts`: a
    # bullet carrying a percent or currency figure is already the second-most-protected
    # tier in `cv_budget.rank_cuts` (figure-less bullets are cut first, ADR-072 clause 1
    # leaves only the sole-carrier tier above it), so the #666/#415 "the loop deletes its
    # own repair" shape does not apply to a figure-bearing bullet. Stated rather than
    # silently skipped.
    from applire.services.skill_shape import skill_shape_reviewer_prompt_fn
    from applire.services.story_reach import story_figures_reviewer_prompt_fn

    _story_fn = story_figures_reviewer_prompt_fn(_pinned_fn, profile_json)
    # F-9 (#672 line 126): the SKILLS-LIST SHAPE block — check 12's ground truth.
    #
    # NEITHER wrapper takes a `structured_document_fn`, and that is load-bearing:
    # `_reviewer_prompt` below calls this chain as `_subject_fn(source, COMPOSED.model_dump())`,
    # exactly as it calls `pinned_facts_reviewer_prompt_fn`
    # (whose `composed=True` says the same thing). The argument these wrappers receive IS the
    # composed document — which is what both facts need, since the skills list a reader sees is
    # the post-pipeline one — so re-composing it would compose a TailoredCVData dump as if it
    # were a prose draft. Measured 2026-09-20: with the re-compose in place the SKILLS-LIST
    # SHAPE block reported nothing on 6 of 6 real-provider runs whose delivered document the
    # same scan flags three entries on. The per-round SIGNAL functions are the other shape —
    # they receive the PROSE draft and do take a `structured_document_fn` (see
    # `_underclaim_fn` / `_redundancy_fn` above).
    _subject_fn = skill_shape_reviewer_prompt_fn(_story_fn, profile_json, keyword_ledger)

    def _subject_for(draft: dict) -> TailoredCVData:
        """The COMPOSED document for ``draft`` — computed once, cached by draft."""
        key = _canon(draft)
        subject = subject_by_draft.get(key)
        if subject is None:
            subject = _compose(draft)
            subject_by_draft[key] = subject
        return subject

    # F-4 (#672 line 123): the draft the LAST verdict of the current
    # `review_and_refine` invocation was rendered over. `review_and_refine` hands this
    # function the draft and keeps no record of it, so the settle report cannot
    # otherwise tell "these findings are open against the delivered document" from
    # "the corrector revised the document after this verdict and nobody re-read it" —
    # which is 46 of 46 documents on the `exhausted` path. A cell, because
    # `_reviewer_prompt` is defined before the loop that consumes it.
    reviewed_cell: dict[str, Any] = {"draft": None, "subject_hash": None}

    def _reviewer_prompt(source: str, draft: dict) -> str:
        # MD-G9 (adv/holds H-2): building a prompt is not a review — `reviewed_cell`
        # is stamped in `_record_settle` from the draft a verdict was PARSED over.
        return _subject_fn(source, _subject_for(draft).model_dump(mode="json"))

    def _corrector_prompt(previous_draft: dict, feedback: str, source: str) -> str:
        """SF-WRITE.29 (#668, ADR-076 clause 3 amended 2026-09-08): the corrector is
        shown the SAME artefact the reviewer judged.

        ``review_and_refine`` calls ``reviewer_prompt_fn(source, current_draft)`` and
        ``generator_prompt_fn(current_draft, feedback, source)`` with the SAME draft in
        the same round, so ``_subject_for`` here is a cache HIT on the composition the
        reviewer just read — the adjacency is exact, and no shared-loop signature
        changes (ADR-066: the one loop keeps its contract; the terminal chain supplies
        its own closure, exactly as it already does for the reviewer side).

        The corrector still receives and returns the PROSE shape; the composed document
        is read-only context (ADR-067 clauses 2/3 — no vault-verbatim field is ever
        routed through a writer LLM).
        """
        shown = previous_draft
        if v2 is not None:
            # D-31: PREVIOUS OUTPUT shows a vault-linked project under its role, as
            # the composed DELIVERED DOCUMENT does — one container in both views, so
            # the corrector has no second slot to write a copy into.
            from applire.services.cv_v2 import place_linked_projects

            shown = place_linked_projects(previous_draft, profile_json)
        delivered = _subject_for(previous_draft).model_dump(mode="json")
        prompt = _build_cv_retry_prompt(
            shown,
            feedback,
            source,
            delivered=delivered,
            # #759: the corrector writes after `cv_language` — it is told which
            # language the document is in (it never was).
            document_language=language,
        )
        # 786:247 (Hazelnut build 8, WP-W): the retention half of the coverage scan
        # (#306) — the letter corrector has had it since 2026-08; this corrector never
        # did. Over 4 captured luna runs a round-1 correction removed claimable terms
        # the draft already carried, and round 2's VERIFIED COVERAGE CHECK demanded
        # them back until the cap. Same instrument, same composed draft the reviewer
        # read (ADR-066); a fact, not a judgement (ADR-062 cl. 1).
        if keyword_ledger:
            from applire.services.keyword_ledger import (
                claimable_present_entries,
                render_coverage_retention_block,
            )

            present = claimable_present_entries(delivered, keyword_ledger)
            if present:
                _rules = v2.rule_set if v2 is not None else None
                prompt = f"{prompt}\n\n{render_coverage_retention_block(present, _rules or _cv_default_rules())}"
        return prompt

    # #563 (D) / #542: the settle report, and the deterministic under-claim signal.
    # Both hooks are inert by default; naming them here is this chain's opt-in.
    from applire.services.bullet_redundancy_signal import redundancy_signal_issues_fn
    from applire.services.terminal_review_outcome import TerminalReviewOutcome, settle_to_outcome

    outcome_cell: dict[str, TerminalReviewOutcome | None] = {"outcome": None}

    def _record_settle(settle) -> None:
        # MD-G9 (adv/holds H-2): stamp "reviewed" only for a draft a verdict ARRIVED
        # on. A timed-out or malformed verdict leaves the cell on the last draft a
        # verdict really read, so the delivered rewrite reads as unreviewed and the
        # bound below still runs its review-only call.
        verdict_draft = getattr(settle, "verdict_draft", None)
        if verdict_draft is not None:
            reviewed_cell["draft"] = verdict_draft
            reviewed_cell["subject_hash"] = _subject_hash(
                _subject_for(verdict_draft).model_dump(mode="json")
            )
        # R-2: the RAW compose of the draft this verdict read (not the cached,
        # possibly post-condense subject) — the "reviewed" side of the delta.
        reviewed_subject = None
        if reviewed_cell["draft"] is not None:
            try:
                reviewed_subject = _compose(reviewed_cell["draft"])
            except Exception as _exc:
                logger.error("raw compose of the reviewed draft failed — no delta (%s)", type(_exc).__name__)
                clog.debug("raw compose of the reviewed draft failed — no delta", exc_info=True)
        outcome_cell["outcome"] = settle_to_outcome(
            settle,
            chain_id="cv_terminal_review",
            # F-4: the measured fact, not a settle-path inference. `None` on the
            # `max_retries <= 0` short-circuit (no reviewer prompt was ever built), and
            # `settle_to_outcome` then reports exactly as it did before.
            reviewed_draft=reviewed_cell["draft"],
            reviewed_subject=reviewed_subject,
        ).after(outcome_cell["outcome"])

    # GB-26: the under-claim signal (ADR-076 cl. 5 carrier) no longer reaches the
    # corrector — it demanded a backed posting term the document does not show. Its
    # instrument stays as the delivered `narrative-evidence` report; `demanded_cell`
    # stays empty (the #666 exemption receives nothing).

    # #659 (ruling W-1, 2026-09-13): the redundant bullet pairs the ATS audit computes
    # one stage LATER reach the corrector while a round can still act on them. Same
    # subject as the under-claim signal — the COMPOSED document — because #659's six
    # bullets never existed in any writer output; `_nest_projects` assembled them after
    # the writer finished. Detection only: the signal writes a sentence, never a cut
    # (ADR-082 clauses 1-3 for the deterministic layer).
    _redundancy_fn = redundancy_signal_issues_fn(
        structured_document_fn=lambda d: _subject_for(d).model_dump(mode="json"),
        # 786:81: the bullet a demand produced is exempt from the redundancy finding
        # for the rest of this terminal review. Read at call time: `_terminal_signal_
        # issues` runs the under-claim signal FIRST, so this round's demand is in.
        demanded_groups_fn=lambda: demanded_cell["groups"],
    )

    def _terminal_signal_issues(draft: dict) -> list:
        """Both deterministic signals for this chain, in a fixed order.

        `review_and_refine` takes ONE `signal_issues_fn`; composing here rather than
        teaching the shared loop about a list keeps the loop's contract unchanged (it
        still evaluates one callable, past both early returns, and can still never let a
        signal create a round). Each source carries its own bound, so the combined
        demand is bounded by construction: at most `UNDERCLAIM_ISSUE_LIMIT` +
        `REDUNDANCY_ISSUE_LIMIT` issues per round.
        """
        return list(_redundancy_fn(draft))

    async def _review_only_round(why: str) -> None:
        """WP-C (GARH) / MD-G9: ONE review-only call on the delivered document (no
        corrector after it — the letter's W3-3a shape), so its open findings stand
        against what ships and the person decides on them. Never an unreviewed
        delivery that reads as reviewed: when this call fails too, the outcome says
        no verdict read the delivered draft, and the download is held."""
        logger.warning(
            "CV terminal review for %s after %d rounds: %s — one review-only round "
            "reads it (GARH)", record.id, rounds, why,
        )
        await review_and_refine(
            source=source_material,
            draft=current,
            generator_prompt_fn=_corrector_prompt,
            generator_system=terminal_generator_system,
            reviewer_prompt_fn=_reviewer_prompt,
            reviewer_system=terminal_reviewer_system,
            provider=provider,
            max_retries=0,
            final_review=True,
            generator_max_tokens=CV_GENERATION_MAX_TOKENS,
            chain_id="cv_terminal_review",
            # No `signal_ids`: a settle-time fallback would change the draft this
            # call only reports on; the signals still reach the verdict.
            signal_issues_fn=_terminal_signal_issues,
            on_settle=_record_settle,
            draft_shape_ok=_cv_prose_shape_ok,
            **v2_kwargs,
        )

    current = prose_draft
    rounds = 0
    reentry_exhausted = False
    # E068 / ADR-094 (v2 only): the terminal loop is the ONE loop the deterministic
    # findings feed (US366); its systems are the v2 variants; the checks see the
    # composed subject of each reviewed draft and the render measure of the drafted
    # document (a fact only for the exact draft that was rendered).
    v2_kwargs: dict = {}
    terminal_generator_system = CV_TAILORING_REFINEMENT_PROMPT
    terminal_reviewer_system = TERMINAL_REVIEW_SYSTEM_PROMPT
    terminal_max_retries = CV_TERMINAL_REVIEW_MAX_RETRIES
    if v2 is not None:
        from applire.prompts.cv_tailoring import v2_refinement_prompt
        from applire.prompts.review_cv_tailoring import v2_terminal_review_system_prompt
        from applire.services.cv_v2 import carry_v2_fields, v2_writer_schema
        from applire.services.load_bearing import stringify_draft

        terminal_generator_system = v2_refinement_prompt(v2.rule_set, "cv_terminal_review:corrector")
        terminal_reviewer_system = v2_terminal_review_system_prompt(v2.rule_set)
        terminal_max_retries = max(v2.max_retries, CV_TERMINAL_REVIEW_MAX_RETRIES)
        v2.note_measure(prose_draft, measured)
        v2_kwargs = dict(
            checks_fn=v2.checks_fn(_subject_for),
            on_checks_settle=v2.on_checks_settle,
            generator_json_schema=v2_writer_schema(),
            # GB-16: the final verdict's anchors (a separate anchor call) are looked up
            # in the composed document the reviewer read.
            anchor_text=lambda d: stringify_draft(_subject_for(d).model_dump(mode="json")),
            anchor_ledger=keyword_ledger,
        )
    while True:
        rounds += 1
        settled = await review_and_refine(
            source=source_material,
            draft=current,
            generator_prompt_fn=_corrector_prompt,
            generator_system=terminal_generator_system,
            reviewer_prompt_fn=_reviewer_prompt,
            reviewer_system=terminal_reviewer_system,
            provider=provider,
            max_retries=terminal_max_retries,
            generator_max_tokens=CV_GENERATION_MAX_TOKENS,
            chain_id="cv_terminal_review",
            signal_ids=(PINNED_FACT_SIGNAL_ID,),
            signal_issues_fn=_terminal_signal_issues,
            on_settle=_record_settle,
            draft_shape_ok=_cv_prose_shape_ok,
            # WP-C (GARH, rulings Q9-1…Q9-7): the last permitted round ends on a
            # verdict — its last rewrite is reviewed, never shipped unread. Earlier
            # rounds need no extra call: their rewrite re-enters review below.
            final_review=rounds > CV_TERMINAL_REENTRY_MAX,
            **v2_kwargs,
        )
        if v2 is not None:
            settled = carry_v2_fields(settled, current)
        if _canon(settled) == _canon(current):
            # The verdict covers exactly the composition already sitting on the
            # record — the delivered document. MD-G9 (H-2): unless no verdict read it
            # (the verdict call failed or was malformed) — then one review-only call.
            if reviewed_cell["draft"] is None or _canon(reviewed_cell["draft"]) != _canon(current):
                reentry_exhausted = True
                await _review_only_round("no verdict read the delivered draft")
            break
        # #759 (ADR-076 clause 3 / ADR-038 amended 2026-10-08): the corrector
        # writes AFTER `cv_language`. What it wrote in another language goes
        # through the language pass again BEFORE it is composed, so the next
        # round reviews — and the delivery carries — the document-language text.
        handed_to_recheck = settled
        settled = await _terminal_language_recheck(
            current, settled,
            profile_json=profile_json,
            document_language=language,
            provider=provider,
            keyword_ledger=keyword_ledger,
            budget=_budget_for_round(),
            cv_id=record.id,
            round_no=rounds,
            v2_shape_check=v2 is not None,
            posting_terms=posting_terms,
            rule_set=v2.rule_set if v2 is not None else None,
        )
        if v2 is not None:
            settled = carry_v2_fields(settled, handed_to_recheck)
        # A terminal corrector round changed the draft → re-compose, re-measure,
        # and let the CHANGED document re-enter review (clause 3). The corrector
        # emitted prose only; the vault joins are re-applied by code.
        current = settled
        key = _canon(current)
        recomposed = subject_by_draft.get(key)
        if recomposed is None:
            recomposed = _compose(current)
        record.tailored_data = recomposed.model_dump()
        record.content_snapshot = build_content_snapshot(recomposed)
        try:
            # #666: the page-overrun condense runs on the SAME round's demand set —
            # otherwise it re-deletes exactly what the cap two lines above protected.
            from dataclasses import replace as _dc_replace

            measure_cell["measured"] = await _measure_and_condense(
                record, db, _dc_replace(condense_ctx, budgets=_budget_for_round())
            )
            # Condense may have trimmed the recomposition — the next round's
            # subject must be the post-condense truth, not the pre-condense one.
            subject_by_draft[key] = TailoredCVData.model_validate(record.tailored_data)
            if v2 is not None:
                v2.note_measure(current, measure_cell["measured"])
        except Exception as _exc:
            logger.error(
                "measure-and-condense failed on terminal re-entry for CV %s — "
                "the re-entered round reviews unmeasured (%s)", record.id, type(_exc).__name__,
            )
            clog.debug(
                "measure-and-condense failed on terminal re-entry for CV %s — "
                "the re-entered round reviews unmeasured", record.id, exc_info=True,
            )
            measure_cell["measured"] = None
        if rounds > CV_TERMINAL_REENTRY_MAX:
            if _subject_hash(record.tailored_data) == reviewed_cell["subject_hash"]:
                # The last verdict read exactly the document that ships.
                break
            # WP-C (GARH): the language pass, re-compose or condense changed the
            # document after the last verdict. One REVIEW-ONLY call reads the
            # delivered document (no corrector after it — the letter's W3-3a
            # shape), so its open findings stand against what ships and the
            # person decides on them. Never an unreviewed delivery.
            reentry_exhausted = True
            await _review_only_round(
                "re-entry bound reached — the delivered draft changed after the last verdict"
            )
            break
    final_raw = None
    try:
        final_raw = _compose(current)
    except Exception as _exc:
        logger.error("raw compose of the final draft failed for CV %s — no delta (%s)", record.id, type(_exc).__name__)
        clog.debug("raw compose of the final draft failed for CV %s — no delta", record.id, exc_info=True)
    # DH-1b: the open findings' class (truth | coverage | form) — one separate call,
    # only when the review left blocking issues; the reviewer's prompt never asks.
    from applire.services.point_class import classify_open_points

    outcome = await classify_open_points(
        outcome_cell["outcome"],
        document=final_raw.model_dump(mode="json") if hasattr(final_raw, "model_dump") else current,
        provider=provider,
        profile=profile_json,
    )
    return TerminalReviewResult(
        prose_draft=current,
        measured=measure_cell["measured"],
        rounds=rounds,
        reentry_exhausted=reentry_exhausted,
        outcome=outcome,
        final_raw=final_raw,
    )


class _SkipCritic(Exception):
    """Control flow only: the generation path's critic ran in the loop."""


async def _in_loop_critic(record: GeneratedCV, db: AsyncSession, v2_terminal) -> None:
    """ADR-099 cl. 8: one Pass-A critic run on the composed CV before the terminal
    review. Persists ``critic_report``; hands ``internal_inconsistency`` /
    ``numeric_inconsistency`` advisories to the v2 terminal loop. Never raises —
    the critic never gates delivery (SF-CRITIC.1/.8)."""
    from applire.providers.llm.debug_log import current_call_site
    from applire.providers.llm.debug_log import set_stage as _set_llm_log_stage

    prior_stage = current_call_site()[0]
    try:
        from applire.services.jd_excerpt import build_jd_excerpt
        from applire.services.outcome_critic import run_pass_a

        job_row = await db.get(JobAnalysis, record.job_analysis_id)
        role_title = (
            (await _posting_labels_for(record, db, record.user_id))[0] if job_row else None
        )
        _set_llm_log_stage("outcome_critic")
        report = await run_pass_a(
            cv_tailored=record.tailored_data,
            job_role_title=role_title,
            jd_excerpt=build_jd_excerpt(job_row.raw_text) if job_row else None,
            provider=get_provider(),
        )
        record.critic_report = report.model_dump(mode="json")
        if v2_terminal is not None:
            v2_terminal.critic_advisories = [
                a for a in (report.advisories or [])
                if a.kind in ("internal_inconsistency", "numeric_inconsistency") and a.cv_state
            ]
    except Exception as _exc:
        logger.error("in-loop outcome critic failed for CV %s — critic_report left NULL (%s)", record.id, type(_exc).__name__)
        clog.debug("in-loop outcome critic failed for CV %s — critic_report left NULL", record.id, exc_info=True)
        record.critic_report = None
    finally:
        _set_llm_log_stage(prior_stage)


def _drop_late_unbacked_chips(
    record: GeneratedCV,
    prose_draft: dict,
    final_raw: "TailoredCVData | None",
    v2,
    *,
    audited_skills: list | None,
    profile_json: dict,
    keyword_ledger: list[dict] | None,
) -> tuple[dict, "TailoredCVData | None", list]:
    """MD-Q8 (ruling Q3-5 A), retired by ADR-103 cl. 5b (SG-13, SG-15): the shipped
    skills chips are no longer taken out at delivery. An untied chip is a fact the
    call reads; a chip that names a posting term the person denied is held by the
    denied-term rule (``oracle.statement_check.apply_denied_term_rule``), never
    silently dropped. Kept as a no-op so the loop's call site reads unchanged."""
    return prose_draft, final_raw, []



def _cv_delivery_report(record: GeneratedCV, truth_round, pins) -> dict | None:
    """ADR-099 cl. 4(d)/5: the delivered report with its delivery state
    (``finding_registry.delivered_report``)."""
    from applire.services.finding_registry import delivered_report

    return delivered_report(
        record.ats_report,
        review_degradation=record.review_degradation,
        truthfulness=record.truthfulness_report,
        delivered_data=record.tailored_data or {},
        truth_round=truth_round,
        pins=pins,
    )


async def _truth_audit(
    profile_json: dict,
    tailored_data: dict,
    *,
    document_language: str | None,
    keyword_ledger: list[dict] | None,
    posting_titles: tuple[str, ...] = (),
    fields: bool = False,
) -> dict | None:
    """ADR-099 cl. 4(b) — the ONE truthfulness instrument of a CV: the generation
    loop's truth round and the delivered report (``_update_ats_report``) both call
    this, so a claim the loop judged fixed is judged by the same function, with the
    same provider and document-language arguments, on delivery.
    ``build_self_audit_report`` returns None on failure. ``fields`` (ADR-101,
    the delivered report only — the loop audits the vault's own fields and ids)
    grades each bullet at the position its printed employer names and adds the
    structured-field comparisons (``audit_document(placement=True)``)."""
    from applire.services.oracle.selfaudit import build_self_audit_report

    return await build_self_audit_report(
        profile_json,
        tailored_data=tailored_data,
        provider=get_provider(),
        document_language=document_language,
        keyword_ledger=keyword_ledger,
        posting_titles=posting_titles,
        placement=fields,
    )


def _pages_kept_at(page_overflow: dict | None) -> int | None:
    """786:237 (WP-T hunk) — the page count a "keep" choice covered, else None."""
    po = page_overflow if isinstance(page_overflow, dict) else None
    if not po:
        return None
    if po.get("choice") == "cut" and po.get("reaches_target") is False:
        # ADR-099 cl. 7 / adv S9: a cut to the closest reachable length is the
        # person's decision on the length — it decides the row like a keep does.
        n = po.get("actual") or po.get("cut_pages")
        return n if isinstance(n, int) and n > 0 else None
    if po.get("choice") != "keep":
        return None
    n = po.get("full_pages") or po.get("actual")
    return n if isinstance(n, int) and n > 0 else None


def _kept_terminal_row(terminal_review, previous_report: dict | None) -> dict | None:
    """MD-G9 (adv/holds D-5): the ``terminal-review`` row this audit would have
    persisted — the fresh outcome, else the carried row — for an audit whose ATS
    engine failed. Never raises (None when even that cannot be built)."""
    try:
        from applire.services.terminal_review_outcome import (
            build_terminal_review_check,
            previous_check,
        )

        return build_terminal_review_check(
            terminal_review, previous=previous_check(previous_report, "terminal-review"),
        ).model_dump(mode="json")
    except Exception as _exc:
        logger.error("terminal-review row could not be kept after an ATS failure (%s)", type(_exc).__name__)
        return None


def _not_admitted(exc: BaseException) -> bool:
    """A re-audit step refused at the provider seam (no consent, no key, no
    allowance): the edit stands, the step is left out (ruling C-1)."""
    from applire.services.allowance import AdmissionRefused

    return isinstance(exc, AdmissionRefused)


async def _update_ats_report(
    record: GeneratedCV,
    db: AsyncSession,
    *,
    measured: MeasuredRender | None = None,
    commit: bool = True,
    terminal_review: "TerminalReviewOutcome | None" = None,
    critic: bool = True,
    keep_reports_on_failure: bool = False,
) -> bool:
    """ADR-039: render (unless already measured) → audit → persist. Audit-only —
    the measure-and-condense loop lives in ``_measure_and_condense`` since #538
    (ADR-076 clause 3: no content write after the terminal verdict), so this
    function never mutates ``tailored_data``. No LLM writer calls; the reports
    it persists are measurement-only (ADR-062 clause 5).

    ``measured`` (generation path): reuse the loop's final render measurement
    instead of re-rendering. ``None`` (section-editor re-audit, agent-authored
    re-audit, legacy rows): render here and resolve the target from the row —
    exactly the pre-#538 audit-only behaviour.

    ``commit=False`` (generation path): the caller owns the single ready-commit
    so the #538 subject-identity check can run between audit and commit.

    The page-length audit is target-aware and, when the condense loop exhausted
    its budget and the document still exceeds the region max, is told so for
    honest wording.

    Engine errors leave ats_report NULL, never raise — an audit failure must NEVER
    fail or alter generation status. Deliberately wipes any previous report on error:
    ADR-039 forbids a persisted report describing a state it was not computed from.

    ADR-079 clause 8 (E057/US296, #637): also computes and persists
    ``docx_ats_report`` — the ADR-039 audit of the .docx EXPORT, a SEPARATE
    column from ``ats_report`` that can legitimately diverge from it (ADR-079
    clause 2: the .docx is a second artefact, not a second renderer). This is
    the single audit-and-persist seam for the CV, reached by all three
    callers (generation, section-editor re-audit, agent-authored re-audit),
    so the stored .docx report can never be stale relative to
    ``tailored_data``/``content_snapshot``/``section_overrides`` — and a
    database write stays out of the `GET /docx` endpoint. It is a FOURTH,
    independent try block (own paragraph below): both never-raise rules
    above apply to it exactly as they apply to ``ats_report`` — an engine
    error leaves ``docx_ats_report`` NULL and never fails or alters
    generation status, and any previous ``docx_ats_report`` is wiped on
    error for the same ADR-039 reason.
    """
    # A re-check of unchanged content (``keep_reports_on_failure``) keeps the
    # stored truthfulness and critic reports when their model work cannot run
    # or fails: they still describe this content, and nothing replaces them.
    _previous_truth = record.truthfulness_report if keep_reports_on_failure else None
    _previous_critic = record.critic_report if keep_reports_on_failure else None
    # Stage relabel (#538 refuter observation, fixed in #539): the audit tail's
    # own LLM calls (Oracle sentence triage, outcome critic Pass A) otherwise
    # inherit the last chain's stage label (`cv_terminal_review`) from the
    # contextvar — a classification trap for every log-based per-chain count.
    from applire.providers.llm.debug_log import set_stage as _set_llm_log_stage

    _set_llm_log_stage("cv_audit")
    # #563 (D): read the report about to be replaced BEFORE it is replaced. The
    # re-audit doors (section editor, agent-authored) run no terminal review, so
    # without this the `terminal-review` check would recompute as `not_applicable`
    # there and any later edit would launder a document that shipped on an exhausted
    # review into one that reads as cleanly audited (the #634 class).
    previous_report = record.ats_report if isinstance(record.ats_report, dict) else None
    # MD-G9 (adv/holds D-3/D-5): what holds the document BEFORE this audit (kept when
    # the audit does not run), and the terminal-review row an earlier ATS failure
    # kept beside a NULL report (carried forward like a persisted one).
    from applire.services import audit_state as _audit_state
    from applire.services.review_signals import open_points_check as _open_points_check
    # Sorbet F-9: the pending marker this re-check starts under (None on the
    # generation path, which commits elsewhere).
    _started_marker = _audit_state.started_marker(record) if commit else None

    _carried = _open_points_check(record)
    if previous_report is None and _audit_state.terminal_row(record) is not None:
        previous_report = {"checks": [_audit_state.terminal_row(record)]}
    _terminal_kept: dict | None = None
    _audit_reason: str | None = None
    # ADR-092: every per-user read of this audit is the ROW's owner's.
    owner = record.user_id
    # Bound BEFORE the ATS try block: the truthfulness self-audit below is its
    # own independent try (an ATS engine error may never change what the
    # Oracle sees), so it cannot depend on a name that block assigns.
    ledger: list[dict] | None = None
    try:
        from applire.services.ats_audit import (
            _audit_cv_text,
            extract_text_and_pages,
            non_claim_names_for_job,
        )
        from applire.services.cv_section_editor import apply_overrides_to_tailored

        ladder_cuts = None
        if measured is not None:
            text = measured.text
            count = measured.page_count
            condensation_exhausted = measured.condensation_exhausted
            target = measured.target
            region = measured.region
            if measured.ladder_cuts:
                from applire.services.cv_page_ladder import merge_cuts

                ladder_cuts = merge_cuts(list(measured.ladder_cuts))
        else:
            target = await _resolve_audit_target(record, db)
            region = DEFAULT_REGION
            condensation_exhausted = False
            html = await get_cv_html(record.id, db, user_id=owner)
            pdf = await _html_to_pdf(html)
            text, count = extract_text_and_pages(pdf)

        job = await db.get(JobAnalysis, record.job_analysis_id)
        tailored = TailoredCVData.model_validate(record.tailored_data)
        tailored = apply_overrides_to_tailored(
            tailored, record.content_snapshot, record.section_overrides
        )
        # ADR-048 / US203: the latest Keyword Ledger annotates each MISSING keyword as
        # missing-claimable vs missing-honest-gap (legacy rows have none → all honest-gap).
        ledger = await _latest_keyword_ledger(db, record.job_analysis_id, user_id=owner)
        # #249 run-4: the vault's own literal text backs the shared-predicate guard —
        # a keyword the Oracle would ground against the vault verbatim must never land
        # in present_unsupported, so the two panels cannot contradict each other.
        from applire.services.keyword_ledger import profile_literal_corpus

        profile_row = await db.get(MasterProfile, record.profile_id)
        profile_json = profile_row.profile_json if profile_row else None
        vault_text_norm = profile_literal_corpus(profile_json) or None
        from applire.services.ats_audit import grounding_vault_index
        vault_skill_forms = _vault_skill_forms_for_audit(profile_json)
        # E056/ADR-077 clauses 3+5+7: load the application's fact pins so the
        # audit measures per-pin presence against the override-applied content.
        # Loaded HERE — inside the one implementation all three doors share
        # (generation, section-editor re-audit, agent render) — so no door can
        # be forgotten (SF-PIN.5, rule-against-one-of-N). Fail-safe: a pin
        # load failure audits without pins, never fails the audit.
        audit_pins: list = []
        # ADR-092 cl. 5(f): the user's own link carries their labels for the posting.
        label_app = None
        try:
            from applire.services.application import get_application_for_job
            from applire.services.fact_pins import load_pins

            pin_app = await get_application_for_job(
                record.job_analysis_id, owner, db
            )
            label_app = pin_app
            if pin_app is not None and pin_app.pinned_facts:
                audit_pins = load_pins(pin_app)
        except Exception as _exc:
            logger.error(
                "fact-pin load failed during ATS audit for CV %s — auditing "
                "without pins (ADR-077 fail-safe) (%s)", record.id, type(_exc).__name__,
            )
            clog.debug(
                "fact-pin load failed during ATS audit for CV %s — auditing "
                "without pins (ADR-077 fail-safe)", record.id, exc_info=True,
            )
        record.ats_report = _audit_cv_text(
            text,
            tailored,
            list(job.keywords or []) if job else [],
            ledger,
            page_count=count,
            target=target,
            region=region,
            condensation_exhausted=condensation_exhausted,
            ladder_cuts=ladder_cuts,
            vault_text_norm=vault_text_norm,
            vault_skill_forms=vault_skill_forms,
            pins=audit_pins,
            terminal_review=terminal_review,
            previous_report=previous_report,
            # #724: the DOCUMENT's own pinned language (ADR-038 clause 3b — a
            # read/render path reads the document's stamp, never re-resolves the
            # seam, which is user-mutable while a generation is in flight).
            document_language=getattr(record, "document_language", None),
            vault_index=grounding_vault_index(profile_json),  # ADR-090 cl. 4
            # ADR-090 am. 2026-09-26 (WP-R): the posting's title/employer are no claim.
            non_claim=non_claim_names_for_job(job, label_app),
            # 786:237 (WP-T hunk): a "keep" on the x+1 card decides the length.
            pages_kept_at=_pages_kept_at(getattr(record, "page_overflow", None)),
        ).model_dump()
    except Exception as _exc:
        logger.error("ATS audit failed for CV %s — ats_report left NULL (%s)", record.id, type(_exc).__name__)
        clog.debug("ATS audit failed for CV %s — ats_report left NULL", record.id, exc_info=True)
        record.ats_report = None
        _audit_reason = "render_failed"
        # MD-G9 (adv/holds D-5): the terminal-review row is a statement about the
        # review, not about the text — a render crash may not erase it.
        _terminal_kept = _kept_terminal_row(terminal_review, previous_report)
    # E043/US246 (ADR-052 §4): truthfulness self-audit of the FINAL data (post-
    # condense, overrides applied) rides the same single commit — "ready implies
    # report available" holds for the truthfulness panel exactly like the ATS one.
    # Deterministic-only and non-fatal by construction (build_self_audit_report
    # never raises); the section-editor re-audit path refreshes it too, so a
    # persisted report never describes content it was not computed from.
    try:
        from applire.services.cv_section_editor import apply_overrides_to_tailored
        from applire.services.oracle.selfaudit import build_self_audit_report

        profile = await db.get(MasterProfile, record.profile_id)
        audited = apply_overrides_to_tailored(
            TailoredCVData.model_validate(record.tailored_data),
            record.content_snapshot,
            record.section_overrides,
        )
        # ADR-068 clause 7: the document's OWN output language feeds the
        # cross-language judgement seam. E054 clause 3a/3b: that is the
        # record's PINNED ``document_language`` (the value the writer chain
        # actually generated in) — never a fresh resolve, which could diverge
        # after a mid-run override flip. NULL pin (pre-migration row) falls
        # back to the JD's detected language. A job-less audit (job row
        # missing/deleted) leaves it ``None`` — the seam then stays off,
        # fail-open, exactly like the pre-ADR-068 report.
        judgement_job = await db.get(JobAnalysis, record.job_analysis_id)
        _new_truth = await _truth_audit(
            profile.profile_json if profile else {},
            audited.model_dump(mode="json"),
            document_language=(
                record.document_language
                or (resolve_jd_language(judgement_job) if judgement_job else None)
            ),
            # Blind Kaile probe 2026-09-19: the job's own ledger is what says
            # that the document's "Produktionscontrolling" and the vault's
            # "Werkscontrolling" are one competence. Without it the Oracle
            # graded the chip `unbacked` against a vault that plainly holds
            # the evidence. Loaded above for the ATS audit; `None` when that
            # load did not happen, which is the vault-only behaviour.
            keyword_ledger=ledger,
            # MD-Q17 F3: the same titles the generation loop's truth round read.
            posting_titles=await _posting_titles_for(record, db, owner),
            fields=True,
        )
        # None = the self-audit could not run (it never raises).
        record.truthfulness_report = _new_truth if _new_truth is not None else _previous_truth
        if _new_truth is None:
            _audit_reason = _audit_reason or "audit_unavailable"
        from applire.services.oracle import incomplete_reason as _oracle_incomplete_reason  # MD-G13
        _audit_reason = _audit_reason or _oracle_incomplete_reason(_new_truth)
    except Exception as _exc:
        _audit_reason = _audit_reason or (_exc.code if _not_admitted(_exc) else "audit_failed")
        if _not_admitted(_exc):
            logger.info("Truthfulness self-audit for CV %s not run: model work not admitted (%s)", record.id, _exc.code)
        else:
            logger.error(
                "Truthfulness self-audit failed for CV %s — report left NULL (%s)", record.id, type(_exc).__name__
            )
            clog.debug(
                "Truthfulness self-audit failed for CV %s — report left NULL", record.id, exc_info=True
            )
        record.truthfulness_report = _previous_truth
    # MD-G9: the audit seam's last word on this content — ran, or not (and why). A
    # re-check of unchanged content whose model work failed keeps reports that still
    # describe it (``keep_reports_on_failure``): that is a completed audit.
    _audit_ran = record.ats_report is not None and (
        _audit_reason is None
        or (keep_reports_on_failure and _audit_reason not in ("render_failed", "placement_unavailable")
            and record.truthfulness_report is not None)
    )
    # Sorbet F-9: a newer save replaced the marker this re-check started under — its
    # result describes text that is no longer the document's; write nothing (the
    # newer save's re-check is queued). The claim holds the row until the commit.
    if not await _audit_state.claim_settle(db, record, _started_marker):
        _doc_id = record.id
        await db.rollback()
        await db.refresh(record)  # the caller holds the stored state (the newer save's)
        logger.info("CV %s: re-check outdated by a newer save, result not written", _doc_id)
        return False
    _audit_state.record_audit(
        record, ran=_audit_ran, reason=_audit_reason, carried=_carried, terminal=_terminal_kept,
    )
    # ADR-060 Pass A (third amendment, 2026-07-31 / ADR-067 clause 5): the
    # outcome critic reads the ASSEMBLED CV — post-join, post-every-pass,
    # overrides applied — and rides the same commit as the two reports above,
    # so "ready implies critic verdict available" holds before the poller can
    # see a terminal status. A SEPARATE try block, deliberately independent
    # of the other blocks' locals: an ATS/truthfulness failure must never
    # take the critic down, or vice versa. Advisory-only, never gates
    # delivery (see run_pass_a's own short-circuits, SF-CRITIC.1/.8).
    #
    # ADR-099 cl. 8 (UAT-2 fix round, WP-B): on the GENERATION path the critic now
    # runs inside the loop, before the terminal review (``_in_loop_critic``), and
    # its findings reach the corrector; this post-commit run is dropped there
    # (``critic=False`` — no extra call). The re-audit doors keep it.
    try:
        if not critic:
            raise _SkipCritic
        from applire.services.cv_section_editor import apply_overrides_to_tailored
        from applire.services.jd_excerpt import build_jd_excerpt
        from applire.services.outcome_critic import run_pass_a

        job_row = await db.get(JobAnalysis, record.job_analysis_id)
        critic_role_title = (
            (await _posting_labels_for(record, db, owner))[0] if job_row else None
        )
        assembled = apply_overrides_to_tailored(
            TailoredCVData.model_validate(record.tailored_data),
            record.content_snapshot,
            record.section_overrides,
        )
        # Stage relabel (build-2 contract 2): the critic's own LLM calls must not
        # log under `cv_audit` — restore right after so a later call in this same
        # function (e.g. the .docx audit block below) is still attributed correctly.
        _set_llm_log_stage("outcome_critic")
        critic_report = await run_pass_a(
            cv_tailored=assembled.model_dump(mode="json"),
            job_role_title=critic_role_title,
            jd_excerpt=build_jd_excerpt(job_row.raw_text) if job_row else None,
            provider=get_provider(),
        )
        _set_llm_log_stage("cv_audit")
        if _previous_critic is not None and critic_report.reason == "judgement_error":
            # The re-check's judgement call failed: the stored verdict stands.
            pass
        else:
            record.critic_report = critic_report.model_dump(mode="json")
    except _SkipCritic:
        pass  # the generation's in-loop critic report stands
    except Exception as _exc:
        if _not_admitted(_exc):
            logger.info("Outcome critic Pass A for CV %s not run: model work not admitted (%s)", record.id, _exc.code)
        else:
            logger.error(
                "Outcome critic Pass A failed for CV %s — critic_report left NULL (%s)",
                record.id, type(_exc).__name__,
            )
            clog.debug(
                "Outcome critic Pass A failed for CV %s — critic_report left NULL",
                record.id, exc_info=True,
            )
        record.critic_report = _previous_critic
    # ADR-079 clause 8 (E057/US296, #637): the .docx export's OWN ATS audit —
    # NEVER writes ats_report (the PDF's column); the two artefacts can
    # legitimately diverge (ADR-079 clause 2: a second artefact, not a
    # second renderer). Computed HERE rather than in get_cv_docx (a GET must
    # never write) so the persisted report can never be stale relative to
    # tailored_data — every commit that can change tailored_data/
    # content_snapshot/section_overrides runs through this same function.
    # Renders via _prepare_cv_docx_render — the SAME preparation
    # (overrides applied, empty projects stripped, photo/colour/language
    # resolved) get_cv_docx uses to serve the bytes a user actually
    # downloads, so this audits the DELIVERED document, never a
    # differently-prepared stand-in (see that helper's docstring).
    # A SEPARATE try block, deliberately independent of the other three
    # blocks' locals (same rule as the critic block above): a docx-audit
    # failure must never take the PDF audit down, or vice versa.
    try:
        from applire.services.office_export.cv_docx import render_cv_docx
        from applire.services.ats_audit import non_claim_names_for_job
        from applire.services.office_export.extract import audit_cv_docx

        # #563 (D): the .docx report has its own lineage, so it carries its OWN previous
        # check forward (never the PDF report's).
        previous_docx_report = (
            record.docx_ats_report if isinstance(record.docx_ats_report, dict) else None
        )

        (
            docx_tailored,
            docx_lang,
            docx_accent,
            docx_photo_bytes,
            docx_signature_bytes,
            docx_signature_place_date,
        ) = await _prepare_cv_docx_render(record, db)
        docx_bytes = render_cv_docx(
            docx_tailored,
            lang=docx_lang,
            accent_color=docx_accent,
            photo_bytes=docx_photo_bytes,
            signature_bytes=docx_signature_bytes,
            signature_place_date=docx_signature_place_date,
            # ADR-085 / ruling 14: the same origin-derived mark get_cv_docx
            # stamps. This block's own claim is that it audits the DELIVERED
            # document and never a differently-prepared stand-in; leaving the
            # source type off here would make the audited bytes differ from the
            # served bytes for exactly the agent-door rows.
            digital_source_type=digital_source_type_for_origin(record.origin),
        )

        docx_job = await db.get(JobAnalysis, record.job_analysis_id)
        # ADR-048 / US203: same Keyword Ledger bucketing as the PDF audit —
        # recomputed here rather than reused from the ats_report block above,
        # deliberately (see the paragraph comment).
        docx_ledger = await _latest_keyword_ledger(
            db, record.job_analysis_id, user_id=owner
        )
        from applire.services.keyword_ledger import profile_literal_corpus

        docx_profile_row = await db.get(MasterProfile, record.profile_id)
        docx_profile_json = docx_profile_row.profile_json if docx_profile_row else None
        docx_vault_text_norm = profile_literal_corpus(docx_profile_json) or None
        from applire.services.ats_audit import grounding_vault_index
        docx_vault_skill_forms = _vault_skill_forms_for_audit(docx_profile_json)
        # E056/ADR-077: the application's active CV fact pins, loaded the
        # same fail-safe way the ats_report block loads them — a pin load
        # failure audits without pins, never fails the docx audit.
        docx_audit_pins: list = []
        docx_label_app = None
        try:
            from applire.services.application import get_application_for_job
            from applire.services.fact_pins import load_pins

            docx_pin_app = await get_application_for_job(
                record.job_analysis_id, owner, db
            )
            docx_label_app = docx_pin_app
            if docx_pin_app is not None and docx_pin_app.pinned_facts:
                docx_audit_pins = load_pins(docx_pin_app)
        except Exception as _exc:
            logger.error(
                "fact-pin load failed during .docx ATS audit for CV %s — "
                "auditing without pins (ADR-077 fail-safe) (%s)", record.id, type(_exc).__name__,
            )
            clog.debug(
                "fact-pin load failed during .docx ATS audit for CV %s — "
                "auditing without pins (ADR-077 fail-safe)", record.id, exc_info=True,
            )

        record.docx_ats_report = audit_cv_docx(
            docx_bytes,
            docx_tailored,
            list(docx_job.keywords or []) if docx_job else [],
            docx_ledger,
            vault_text_norm=docx_vault_text_norm,
            vault_skill_forms=docx_vault_skill_forms,
            pins=docx_audit_pins,
            terminal_review=terminal_review,
            previous_report=previous_docx_report,
            vault_index=grounding_vault_index(docx_profile_json),  # ADR-090 cl. 4
            non_claim=non_claim_names_for_job(docx_job, docx_label_app),  # WP-R, same names as the PDF report
        ).model_dump()
    except Exception as _exc:
        logger.error(
            "docx ATS audit failed for CV %s — docx_ats_report left NULL (%s)", record.id, type(_exc).__name__
        )
        clog.debug(
            "docx ATS audit failed for CV %s — docx_ats_report left NULL", record.id, exc_info=True
        )
        record.docx_ats_report = None
    # ADR-099 cl. 4(d)/5 (WP-B): every audit door carries the delivery state — the
    # loop's own (``review_degradation``; None on the agent door) and the removals
    # the generation recorded (carried across a re-audit of the same CV).
    from applire.services.finding_registry import apply_delivery

    record.ats_report = apply_delivery(
        record.ats_report, review_degradation=getattr(record, "review_degradation", None),
        previous=previous_report, origin=getattr(record, "origin", None),
    )
    if commit:
        await db.commit()
    return True


async def _update_ats_report_by_id(cv_id: uuid.UUID, *, user_id: uuid.UUID | None = None) -> None:
    """BackgroundTasks entrypoint — opens its own session (the request session is gone by run time).

    The section-editor's post-edit re-audit path: passes NO CondenseContext, so it is
    strictly audit-only and never condenses (ADR-051 amendment §1)."""
    from applire.services.review_state import document_lock  # ADR-090: serialise with review actions

    # ADR-092 cl. 14: the task carries its user and sets the owner context itself.
    owner = resolve_owner(user_id, site="cv._update_ats_report_by_id")
    with ownership.owner_context(owner):
        async with document_lock("cv", cv_id), AsyncSessionLocal() as db:
            try:
                record = await owned_cv(db, cv_id, owner, include_deleted=True)
            except LookupError:
                record = None
            if record is not None and await _update_ats_report(record, db) is not False:
                from applire.services.review_actions import note_audited

                note_audited("cv", record)  # 786:232 — `edited` need not audit it again


async def get_cv_ats_report(cv_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> "ATSReportResponse":
    """Return the persisted ATS report for a CV (ADR-039).

    Raises LookupError if the CV is not found (→ 404 in the router).
    """
    from applire.schemas.ats import ATSReport, ATSReportResponse

    record = await _load_cv(cv_id, db, user_id=user_id)   # LookupError → 404 (missing or foreign)
    # E037 PQ #2 hardening: a non-conforming stored report must degrade to report:null,
    # never raise (which would surface as an HTTP 500 the frontend can't recover from).
    report = None
    if record.ats_report:
        try:
            # MD-G9 (D-8, "one pattern"): a held CV's terminal-review row is served as
            # the joined open-points check — the card, the hold and the agent read one row.
            from applire.services.review_signals import with_open_points_check

            report = ATSReport.model_validate(with_open_points_check(record.ats_report, record))
        except Exception:
            logger.warning(
                "Stored ATS report for CV %s is malformed — returning report=null", record.id
            )
            report = None
    from applire.services.review_state import load_state
    from applire.services import audit_state
    from applire.services.truthfulness_summary import summarize

    return ATSReportResponse(document_id=record.id, status=record.status, report=report,
                             review_state=load_state(record.review_state),
                             # ADR-058 amended 2026-09-26 (ruling A-1): both doors.
                             truthfulness=summarize(record.truthfulness_report,
                                                    record.ats_report),
                             # Sorbet F-8: the saved version's re-check is still running.
                             audit_pending=audit_state.pending(record))


async def get_cv_truthfulness_report(
    cv_id: uuid.UUID, db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> "TruthfulnessReportResponse":
    """Return the persisted truthfulness report for a CV (ADR-052 / US246).

    Raises LookupError if the CV is not found (→ 404 in the router). A
    malformed stored report degrades to report=null, never a 500 (the E037
    PQ #2 hardening pattern).
    """
    from applire.schemas.oracle import TruthfulnessReport, TruthfulnessReportResponse

    record = await _load_cv(cv_id, db, user_id=user_id)
    report = None
    if record.truthfulness_report:
        try:
            report = TruthfulnessReport.model_validate(record.truthfulness_report)
        except Exception:
            logger.warning(
                "Stored truthfulness report for CV %s is malformed — returning report=null",
                record.id,
            )
            report = None
    return TruthfulnessReportResponse(
        document_id=record.id, status=record.status, report=report
    )


async def get_cv_critic_report(
    cv_id: uuid.UUID, db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> "OutcomeCriticReportResponse":
    """Return the persisted Pass A outcome-critic report for a CV (ADR-060
    third amendment / E049 49.6) — the CV-side mirror of
    ``get_cover_letter_critic_report`` (ADR-066: one implementation shape per
    capability, one per document owner).

    Raises LookupError if the CV is not found (→ 404 in the router). A
    malformed stored report degrades to report=null, never a 500.
    """
    from applire.schemas.outcome_critic import (
        OutcomeCriticReport,
        OutcomeCriticReportResponse,
    )

    record = await _load_cv(cv_id, db, user_id=user_id)
    report = None
    if record.critic_report:
        try:
            report = OutcomeCriticReport.model_validate(record.critic_report)
        except Exception:
            logger.warning(
                "Stored critic report for CV %s is malformed — returning report=null",
                record.id,
            )
            report = None
    return OutcomeCriticReportResponse(
        document_id=record.id, status=record.status, report=report
    )


# ---------------------------------------------------------------------------
# Agent door: render_document (E044/US250, ADR-054)
# ---------------------------------------------------------------------------


async def render_agent_cv(
    content: dict,
    job_id: uuid.UUID,
    db: AsyncSession,
    template: CVTemplate = "classic_german",
    target_pages: int | None = None,
    *,
    user_id: uuid.UUID | None = None,
) -> GeneratedCV:
    """Render agent-authored CV content through Applire's templates (ADR-054).

    The caller is the author: content is persisted VERBATIM — no condense loop,
    no deterministic mutators, no language pass (ADR-054 §4). The only change
    Applire makes is the photo strip: ``contact.photo_url`` is never taken from
    the caller (a caller-chosen path would name a stored file that is not the
    profile's photo; ``storage.read`` is confined to the upload directory, not
    to the caller's own files); when ``show_photo`` is
    true the profile's own ``personal_info.photo_url`` is backfilled instead.

    Page-target norms (ADR-051) are applied as ADVISORY only: the resolved
    target (per-call > user setting > region norm) feeds the page-length check
    in the ATS report; an overrun is reported, never fixed.

    Raises LookupError (unknown job / no profile) and ValueError /
    pydantic.ValidationError (content rejected — field paths included) for the
    MCP layer to map. Returns the committed, ready record with both reports
    persisted in the same commit ("ready implies reports available").
    """
    from applire.schemas.strict import find_unknown_fields
    from applire.services.profile import get_profile_for_user

    owner = resolve_owner(user_id, site="cv.render_agent_cv")
    job = await job_for_user(db, job_id, owner)

    profile = await get_profile_for_user(db, owner)
    if profile is None:
        raise LookupError("No profile found — import a CV first")

    unknown = find_unknown_fields(TailoredCVData, content)
    if unknown:
        raise ValueError(
            "Unknown fields for schema cv/1 (see resource schema://cv): "
            + ", ".join(sorted(unknown))
        )
    tailored = TailoredCVData.model_validate(content)

    # Photo strip (security): only the profile's own stored photo is trusted.
    profile_json = profile.profile_json or {}
    trusted_photo = (profile_json.get("personal_info") or {}).get("photo_url")
    tailored = tailored.model_copy(update={
        "contact": tailored.contact.model_copy(update={
            "photo_url": trusted_photo if tailored.show_photo else None
        })
    })

    from applire.services.cv_section_editor import build_content_snapshot

    user_setting = await _user_target_cv_pages(db, owner)

    # E054 clause 3b: agent-door documents pin their language too — the
    # override applies to every employer-facing artifact (clause 2).
    from applire.services.application import get_application_for_job

    _application = await get_application_for_job(job_id, owner, db)
    job_row = job
    record = GeneratedCV(
        job_analysis_id=job_id,
        profile_id=profile.id,
        user_id=owner,
        tailored_data=tailored.model_dump(mode="json"),
        template=template,
        status=CVGenerationStatus.ready.value,
        origin="agent",
        target_pages=resolve_target_pages(target_pages, user_setting),
        content_snapshot=build_content_snapshot(tailored),
        document_language=(
            resolve_document_language(_application, job_row) if job_row else None
        ),
    )
    db.add(record)
    await db.flush()
    # Audit-only tail (never mutates content — #538 moved the condense loop
    # out of the audit entirely): renders, measures, audits, self-audits, and
    # commits status + both reports together.
    await _update_ats_report(record, db)
    await db.refresh(record)
    return record
