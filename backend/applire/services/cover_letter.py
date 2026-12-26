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

"""Cover letter generation service — Sprint 25

Mirrors services/cv.py:
  generate_cover_letter:
    Create GeneratedCoverLetter record with status='pending'.
    Update FlowSession.generated_cover_letter_id.
    Enqueue _render_cover_letter_background via BackgroundTasks.
    Return immediately — caller polls GET /api/cover-letter/{id}/status.

  _render_cover_letter_background:
    LLM + Jinja2 + Playwright — runs outside request lifecycle.
    Updates status: pending → generating → ready | failed.
    Creates its own DB session.
"""

import copy
import json
import logging
import re
import uuid
import dataclasses
from dataclasses import dataclass, field as dataclass_field
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING
from pathlib import Path

from fastapi import BackgroundTasks
from applire.prompts import preamble as _prompt_context
from applire.redaction import scrub_secrets
from applire.templates.filters import build_template_env
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from applire.db.session import AsyncSessionLocal
from applire.models.cover_letter import CoverLetterStatus, GeneratedCoverLetter
from applire.models.cv import CVGenerationStatus, GeneratedCV
from applire.models.flow import FlowSession
from applire.models.job import JobAnalysis
from applire.models.profile import MasterProfile
from applire import ownership
from applire.services.cover_letter_positioning import letter_shape_ok
from applire.services.owner_resolution import owned_row, resolve_user_id
from applire.services.render_slots import bounded_render
from applire.services.review_degradation import normalize_stored, review_degradation_record
from applire.services.posting_labels import effective_posting_labels
from applire.constants import (
    CV_GENERATION_MAX_TOKENS,
    LETTER_TERMINAL_REENTRY_MAX,
    LETTER_TERMINAL_REVIEW_MAX_RETRIES,
    LLM_REVIEW_MAX_RETRIES,
)
from applire.prompts.cover_letter import (
    SYSTEM_PROMPT,
    build_condense_prompt,
    build_system_prompt,
    build_cover_letter_prompt,
    render_measure_block,
)
from applire.prompts.review_cover_letter import (
    COVER_LETTER_REFINEMENT_PROMPT,
    REVIEW_SYSTEM_PROMPT,
    TERMINAL_REVIEW_SYSTEM_PROMPT,
    letter_loop_prompts,
    build_retry_prompt,
    build_review_prompt,
    build_terminal_review_prompt,
)
from applire.providers import get_provider
from applire.providers.llm.base import LLMProvider
from applire.providers.llm.debug_log import log_letter_final_floor, log_letter_over_budget
from applire.services.letter_figure_guard import (
    figure_ownership_reviewer_prompt_fn,
    guard_letter_figures,
)
from applire.services.letter_outcome_guard import guard_letter_outcome_preference
from applire.services.load_bearing import load_bearing_fn_from_ledger
from applire.services.reviewer import review_and_refine
from applire.services.subject_identity import subject_hash
from applire.schemas.cover_letter import (
    CoverLetterGenerateRequest,
    CoverLetterGenerateResponse,
    CoverLetterStatusResponse,
    LetterBody,
    LetterData,
    LetterHeader,
    LetterRecipient,
    LetterSignature,
)
from applire.utils.language_detection import resolve_jd_language
from applire.utils.letter_date import format_letter_date
from applire.utils.recipient_extraction import extract_recipient_from_jd
from applire.content_log import content_logger

if TYPE_CHECKING:  # pragma: no cover
    from applire.rules import RuleSet

logger = logging.getLogger(__name__)
clog = content_logger(__name__)


def _letter_pipeline_now() -> str:
    """The ``LETTER_PIPELINE`` switch at call time (ADR-094 clause L)."""
    from applire.services.letter_v2 import letter_pipeline

    return letter_pipeline()


def _critic_report_for_door(raw):
    """#702 — see ``outcome_critic.critic_report_for_door`` (local import: the
    critic module imports the provider layer)."""
    from applire.services.outcome_critic import critic_report_for_door

    return critic_report_for_door(raw)


async def _condense_call(provider, prompt: str, *, stage: str, system: str = SYSTEM_PROMPT) -> dict:
    """The ONE shaping of a letter condense call, with its own stage label.

    Letter collector #673 (build 2, WP-L): the condense call sites inherit
    whichever label the previous chain left in the `llm_log_stage` contextvar,
    so on 2026-09-05 the pre-verdict condense logged as `cover_letter`
    (record 676) and the final-floor condense as `letter_terminal_review`
    (record 681) — a condense record was indistinguishable from a chain member,
    which is exactly the ambiguity per-round attribution has to resolve. The
    restoring context manager is used (never the imperative `set_stage`), so a
    label cannot leak into the calls that follow.

    One helper rather than three wrapped call sites: the three condenses differ
    only in their prompt and their label (ADR-066).
    """
    from applire.providers.llm.debug_log import llm_log_stage

    with llm_log_stage(stage):
        condensed = await _prompt_context.aparse_json(
            provider, "letter_condense:writer", prompt, system=system, max_tokens=CV_GENERATION_MAX_TOKENS
        )
    # Gate re-run 2026-10-18: a condense answered with a recipient-only object and the
    # body was lost. Every caller wraps this call in a keep-the-current-letter except,
    # so a wrong-shape reply is raised into it rather than stored.
    if not letter_shape_ok(condensed):
        logger.warning("LETTER_CONDENSE_SHAPE stage=%s keys=%s", stage,
                       len(condensed) if isinstance(condensed, dict) else type(condensed).__name__)
        clog.debug("LETTER_CONDENSE_SHAPE stage=%s keys=%s", stage,
                   sorted(condensed) if isinstance(condensed, dict) else type(condensed).__name__)
        raise ValueError(f"condense reply has the wrong shape ({stage}); keeping the current letter")
    return condensed

_TEMPLATE_FILES: dict[str, str] = {
    "classic_german": "lebenslauf_letter.html.j2",
    "modern_swiss": "modern_swiss_letter.html.j2",
    "executive": "executive_letter.html.j2",
    "tech_developer": "tech_developer_letter.html.j2",
    "creative_sidebar": "creative_sidebar_letter.html.j2",
    "academic": "academic_letter.html.j2",
    "compact_pro": "compact_pro_letter.html.j2",
}

_TEMPLATES_DIR = Path(__file__).parent.parent / "templates"
_jinja_env = build_template_env(_TEMPLATES_DIR)


async def generate_cover_letter(
    request: CoverLetterGenerateRequest,
    db: AsyncSession,
    provider: LLMProvider,
    background_tasks: BackgroundTasks | None = None,
    base_url: str = "http://localhost:8001",
    *,
    user_id: uuid.UUID | None = None,
) -> CoverLetterGenerateResponse:
    """Create a GeneratedCoverLetter record and render it.

    REST passes a ``BackgroundTasks`` so rendering runs after the response is
    sent. The MCP/agent channel has no request lifecycle, so it omits it
    (``background_tasks=None``) and we render inline before returning — the
    agent polls ``get_cover_letter_status`` and sees a terminal status on the
    first read (mirrors services/cv.py:generate_cv)."""
    uid = resolve_user_id(user_id, site="cover_letter.generate_cover_letter")
    # Resolve the CALLER's flow session for this job (ADR-092: two users may
    # each have a flow on one shared posting).
    flow_result = await db.execute(
        select(FlowSession).where(
            FlowSession.job_id == request.job_id,
            FlowSession.user_id == uid,
            FlowSession.deleted_at.is_(None),
        )
    )
    flow = flow_result.scalar_one_or_none()
    if flow is None:
        raise LookupError(f"No flow session found for job {request.job_id}")

    # Resolve the active CV (for template + color_profile_id)
    cv: GeneratedCV | None = None
    template = "classic_german"
    color_profile_id: uuid.UUID | None = None
    if flow.generated_cv_id is not None:
        cv = await owned_row(db, GeneratedCV, flow.generated_cv_id, uid, live=False)
        if cv is not None:
            template = cv.template
            color_profile_id = cv.color_profile_id

    # Resolve the caller's profile (ADR-092 cl. 2 — the one vault read path)
    from applire.services.profile import get_profile_for_user

    profile = await get_profile_for_user(db, uid)
    if profile is None:
        raise LookupError("No profile found — complete the interview step first")

    # B3-11 + MD3-5: the notice period typed for THIS letter also goes to the
    # profile when the door asks for it and it differs from the stored value.
    # Written in this transaction (the letter row's commit below carries it).
    availability_not_saved = await _save_letter_availability_to_profile(request, profile, db, uid)

    # Build pre_gen_inputs for storage
    pre_gen_inputs = {
        "recipient_name": request.recipient_name,
        "recipient_company": request.recipient_company,
        "salary": request.salary,
        "availability": request.availability,
        "motivation": request.motivation,
        "tone": request.tone,
        # 789:249 (WP-L, build 7): RULING G-2 — with no typed motivation the writer
        # derives one from the grounded fit (REQUIRED content), so the letter view
        # never says "no reason for the change" about it. A fact about this request.
        "motivation_derived": not (request.motivation or "").strip(),
    }

    # E054 / ADR-038 amendment clause 3: resolve the document language ONCE,
    # here, and pin it on the record (mirrors services/cv.generate_cv).
    from applire.services.application import get_application_for_job
    from applire.utils.language_detection import resolve_document_language

    # The caller's own flow (above) already implies their link to the posting.
    job_row = await db.get(JobAnalysis, request.job_id)
    application = await get_application_for_job(request.job_id, uid, db)
    document_language = (
        resolve_document_language(application, job_row) if job_row else "de"
    )

    # ADR-096 cl. 7: the application of this job is counted once (CV or letter,
    # whichever comes first); a no-op under policy none.
    from applire.services.allowance import debit_for_door

    await debit_for_door(db, uid, "application", ref=str(request.job_id))

    # Create the record — flush immediately so cl.id is populated before we
    # assign it to flow.generated_cover_letter_id (SQLAlchemy default=uuid.uuid4
    # is applied at flush time, not at object construction time).
    cl = GeneratedCoverLetter(
        job_analysis_id=request.job_id,
        profile_id=profile.id,
        user_id=uid,
        template=template,
        letter_data={},
        pre_gen_inputs=pre_gen_inputs,
        color_profile_id=color_profile_id,
        status=CoverLetterStatus.pending.value,
        document_language=document_language,
    )
    db.add(cl)
    await db.flush()  # assigns cl.id

    # Update FlowSession pointer
    flow.generated_cover_letter_id = cl.id

    await db.commit()
    await db.refresh(cl)

    # ADR-086 / US313 — attribute the generation's llm_usage rows to the
    # application that requested it (mirrors services/cv.py:generate_cv).
    # `application` was already resolved above for document-language pinning.
    application_id = application.id if application is not None else None

    if background_tasks is None:
        # Agent channel: no request lifecycle to defer to — render inline.
        await _render_cover_letter_background(
            cl_id=cl.id,
            cv_id=flow.generated_cv_id,
            job_id=request.job_id,
            application_id=application_id,
            user_id=uid,
        )
        await db.refresh(cl)
    else:
        # REST: enqueue heavy work — runs after the response is sent.
        background_tasks.add_task(
            _render_cover_letter_background,
            cl_id=cl.id,
            cv_id=flow.generated_cv_id,
            job_id=request.job_id,
            application_id=application_id,
            user_id=uid,
        )

    return CoverLetterGenerateResponse(
        cover_letter_id=cl.id,
        status=CoverLetterStatus(cl.status),
        html_url=f"{base_url}/api/cover-letter/{cl.id}/html",
        pdf_url=f"{base_url}/api/cover-letter/{cl.id}/pdf",
        expires_at=cl.expires_at,
        availability_not_saved=availability_not_saved,
    )


def _availability_key(text: str | None) -> str:
    return " ".join((text or "").split()).casefold()


async def _save_letter_availability_to_profile(
    request: CoverLetterGenerateRequest,
    profile,
    db: AsyncSession,
    uid: uuid.UUID,
) -> str | None:
    """B3-11 (founder 2026-10-23) + MD3-5: "Auch im Profil speichern".

    When ``save_availability_to_profile`` is set and the letter's notice period
    differs from ``profile.availability.text`` (whitespace/case-insensitive), it
    is written through the one availability door (``record_availability`` →
    ``SetAvailability``): ``recorded_at`` today, ``availability.source =
    "letter_form"``, a reminder close cleared (a new value, ruling V-4). The same
    value is NOT re-written — a pre-filled field sent back unchanged is no
    re-confirmation, so it must not reset the 90-day staleness clock. Empty →
    nothing (the letter form never clears the profile). Returns why a save that was due
    did not happen, else ``None``.
    """
    if not request.save_availability_to_profile:
        return None
    text = (request.availability or "").strip()
    if not text:
        return None
    stored = (profile.profile_json or {}).get("availability") or {}
    if _availability_key(text) == _availability_key(stored.get("text")):
        return None
    from applire.services.profile import record_availability
    from applire.services.profile.import_guard import ImportInProgressError

    try:
        await record_availability(
            db, text=text, source="manual_edit", door="letter_form",
            user_id=uid, commit=False,
        )
    except ImportInProgressError as exc:
        # TF-5: the person's import is running; the letter is written anyway,
        # the profile keeps its value (refused before anything changed).
        logger.info("LETTER_AVAILABILITY_SKIPPED_IMPORT_RUNNING user_id=%s", uid)
        return exc.error_code
    logger.info("LETTER_AVAILABILITY_SAVED user_id=%s", uid)
    return None



def _undecided_open_points(record) -> int | None:
    """ADR-107: the record's undecided open points (``review_signals``; lazy import —
    review_signals reads this module's siblings)."""
    from applire.services.review_signals import undecided_open_points as _count

    return _count(record)

async def get_cover_letter_status(
    cl_id: uuid.UUID,
    db: AsyncSession,
    base_url: str,
    *,
    user_id: uuid.UUID | None = None,
) -> CoverLetterStatusResponse:
    uid = resolve_user_id(user_id, site="cover_letter.get_cover_letter_status")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")
    # Inline staleness check, as get_cv_status: a render that stopped without
    # ending its record is shown failed, with the retry — never while its
    # render may still run (render_slots, re-probe 3 R3-1).
    from applire.services.render_slots import unfinished_render_is_stale

    status = cl.status
    if status in (CoverLetterStatus.pending.value, CoverLetterStatus.generating.value):
        if unfinished_render_is_stale("cover_letter", cl.id, cl.created_at):
            status = CoverLetterStatus.failed.value

    html_url = None
    pdf_url = None
    letter_data = None
    section_overrides = None
    if cl.status == CoverLetterStatus.ready.value:
        html_url = f"{base_url}/api/cover-letter/{cl_id}/html"
        pdf_url = f"{base_url}/api/cover-letter/{cl_id}/pdf"
        letter_data = cl.letter_data
        section_overrides = cl.section_overrides or {}  # NOTE C-4

    # F-4b: the effective value accounts for this letter's own override — see
    # services.signature.resolve_signature_effective's own docstring for why
    # this must share the render path's precedence seam.
    from applire.services.signature import resolve_signature_available, resolve_signature_effective

    signature_effective = await resolve_signature_effective(
        db, document="letter", override=cl.signature_override, user_id=uid
    )
    signature_available = await resolve_signature_available(db, user_id=uid)

    # #820 cue, founder ruling F-2: the profile's content changed after this letter
    # was written (any source) — the letter view offers to recreate it.
    from applire.services.profile_freshness import profile_updated_since as _updated_since

    profile_updated_since = False
    if cl.status == CoverLetterStatus.ready.value and cl.profile_id is not None:
        profile_row = await db.get(MasterProfile, cl.profile_id)
        profile_updated_since = _updated_since(
            cl.created_at,
            profile_row.profile_json if profile_row is not None else None,
            # A-5: what this letter's own review card wrote is already in it.
            document_id=cl.id,
        )
    stored_inputs = cl.pre_gen_inputs or {}
    motivation_derived = stored_inputs.get("motivation_derived")

    return CoverLetterStatusResponse(
        cover_letter_id=cl.id,
        status=status,
        job_id=cl.job_analysis_id,
        template=cl.template,
        html_url=html_url,
        pdf_url=pdf_url,
        # MD3-2 (WP-FR): a failed generation always carries an error_message.
        error_message=cl.error_message or (
            "The cover letter could not be generated. Generate it again."
            if status == CoverLetterStatus.failed.value
            else None
        ),
        expires_at=cl.expires_at,
        letter_data=letter_data,
        section_overrides=section_overrides,
        pre_gen_inputs=dict(cl.pre_gen_inputs) if cl.pre_gen_inputs else None,
        origin=cl.origin,
        # #702: through the schema, so `cross_document` reaches the agent door
        # on legacy rows too (derived, never stored-and-trusted).
        critic_report=_critic_report_for_door(cl.critic_report),
        # ADR-081 cl. 9 amended 2026-10-22 (#786, WP-T): the stored record as-is.
        review_degradation=normalize_stored(cl.review_degradation),
        # E054/US289 (clause 3b): pinned language, stored value as-is.
        document_language=cl.document_language,
        # ADR-107: the undecided open points beside the file (the dossier names them).
        open_points=_undecided_open_points(cl),
        # F-4b: the stored per-document override (None/True/False) and the
        # resolved effective state, so the three-state control can render
        # without a second round trip.
        signature_override=cl.signature_override,
        signature_effective=signature_effective,
        signature_available=signature_available,
        profile_updated_since=profile_updated_since,
        motivation_derived=(
            motivation_derived if isinstance(motivation_derived, bool) else None
        ),
    )


# ---------------------------------------------------------------------------
# PATCH /api/cover-letter/{cl_id}/signature — F-4b per-document signature
# override
# ---------------------------------------------------------------------------


async def set_cover_letter_signature_override(
    cl_id: uuid.UUID, override: bool | None, db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> bool:
    """Persist ``signature_override`` on one cover letter and return the
    resulting ``signature_effective``. Letter-side twin of
    ``services.cv.set_cv_signature_override`` — same shape, same precondition
    (ready), same reasoning; see that function's own docstring."""
    from applire.services.signature import resolve_signature_effective

    uid = resolve_user_id(user_id, site="cover_letter.set_cover_letter_signature_override")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")
    if cl.status != CoverLetterStatus.ready.value:
        raise LookupError(f"Cover letter {cl_id} is not ready (status={cl.status})")

    cl.signature_override = override
    await db.commit()
    return await resolve_signature_effective(
        db, document="letter", override=override, user_id=uid
    )


async def get_cover_letter_pdf_filename(cl_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> str:
    """Build the Content-Disposition filename for a cover-letter PDF (E039/US219).

    Format: <name>_<company>_<role>_<suffix>.pdf — same contract as the CV
    filename; the suffix keeps the pair from colliding in a Downloads folder.

    issue #241 item 3 — the suffix must follow the letter's actual output
    language, not be hardcoded to German. Since E054 (ADR-038 amendment
    clause 3b) the letter pins ``document_language`` at generation; the
    filename reads that stored value, with the ``resolve_document_language``
    seam as fallback for pre-migration rows — so the filename can never
    disagree with the document it names.
    """
    from applire.services.cv import compose_document_filename

    uid = resolve_user_id(user_id, site="cover_letter.get_cover_letter_pdf_filename")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")

    profile = await db.get(MasterProfile, cl.profile_id)
    name = ((profile.profile_json or {}).get("personal_info") or {}).get("name") if profile else None
    job = await db.get(JobAnalysis, cl.job_analysis_id)
    # E054 clause 3b: the record's pinned language wins; seam fallback for
    # pre-migration rows — the filename must name the document it renders.
    from applire.services.application import get_application_for_job

    application = await get_application_for_job(cl.job_analysis_id, uid, db)
    language = cl.document_language
    if not language:
        from applire.utils.language_detection import resolve_document_language

        language = (
            resolve_document_language(application, job) if job is not None else "de"
        )
    suffix = "Cover-Letter" if language == "en" else "Anschreiben"
    fallback_stem = "cover-letter" if language == "en" else "anschreiben"
    return compose_document_filename(
        name,
        # ADR-092 cl. 5(f): the filename names the user's own labels.
        effective_posting_labels(job, application)[1] if job else None,
        effective_posting_labels(job, application)[0] if job else None,
        suffix=suffix,
        fallback=f"{fallback_stem}-{str(cl_id)[:8]}",
    )


async def get_cover_letter_html(
    cl_id: uuid.UUID,
    db: AsyncSession,
    require_ready: bool = True,
    *,
    user_id: uuid.UUID | None = None,
    edit_targets: bool = False,
) -> str:
    """Render the cover letter HTML via Jinja2. Only works when status='ready'.

    ``edit_targets`` marks the body with an attribute for the document page's preview
    (ADR-081 amended 2026-12-25); every other caller renders without it.

    ``require_ready`` (E037 PQ #2): the generation path renders the smoke PDF before the
    status flips to 'ready' (so the ATS audit lands BEFORE 'ready' is observable). The
    public download path keeps the default ready-only guard.
    """
    uid = resolve_user_id(user_id, site="cover_letter.get_cover_letter_html")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")
    if require_ready and cl.status != CoverLetterStatus.ready.value:
        raise ValueError(f"Cover letter not ready (status={cl.status})")

    color_ctx = await _letter_color_context(cl, db)

    template_file = _TEMPLATE_FILES.get(cl.template, "lebenslauf_letter.html.j2")
    tmpl = _jinja_env.get_template(template_file)
    # #4 (ADR-038): the subject prefix + html lang follow the document's output language
    # (resolved from the target job, like the CV), not a hardcoded German "Bewerbung".
    from applire.models.job import JobAnalysis
    from applire.templates.labels import cover_letter_labels
    from applire.services.application import get_application_for_job

    job = await db.get(JobAnalysis, cl.job_analysis_id)
    application = await get_application_for_job(cl.job_analysis_id, uid, db)
    # E054 clause 3b: pinned document language first; seam fallback for
    # pre-migration rows.
    lang = cl.document_language
    if not lang:
        from applire.utils.language_detection import resolve_document_language

        lang = resolve_document_language(application, job) if job else "de"
    letter_data = _letter_render_view(cl, lang=lang, profile_json=await _render_profile_json(cl, db))
    # F3 (blind PQ blocker) AC #3: the subject must reference the target role, not
    # just the bare word "Application"/"Bewerbung". Computed at render time (never
    # stored on letter_data) so it always reflects the job's current role_title —
    # role_title lives on JobAnalysis, not in the LLM's letter_data schema.
    labels = cover_letter_labels(lang)
    # ADR-092 cl. 5(f): the user's own posting labels (application wins).
    role_title = effective_posting_labels(job, application)[0] if job is not None else None
    if role_title:
        subject = f"{labels['subject_prefix']}: {role_title}"
    else:
        subject = labels["subject_prefix"]
    # #359: resolved at RENDER time from user_settings (default ON for the
    # letter — the Anschreiben is where DACH practice expects a signature), via
    # the single seam that also serves the .docx path. None when the toggle is
    # off, nothing is on file, or the stored file is gone.
    # F-4b: this letter's own signature_override (None = kind default) wins
    # over the kind-level toggle, ahead of the storage/toggle resolution.
    from applire.services.signature import resolve_signature_data_uri

    signature_image = await resolve_signature_data_uri(
        db, document="letter", override=cl.signature_override, user_id=cl.user_id
    )
    return tmpl.render(
        letter=letter_data,
        color=color_ctx,
        lang=lang,
        labels=labels,
        subject=subject,
        signature_image=signature_image,
        cv_role_line=await _twin_cv_role_line(cl, db),
        edit_targets={"body": [("body", "")]} if edit_targets else None,
    )


async def _twin_cv_role_line(cl: "GeneratedCoverLetter", db: AsyncSession) -> str | None:
    """784:98 (ruling L-2, build 3: a letter twin takes its CV's header): the role
    line the paired CV prints under the name — ``work_history[0].role`` of the CV
    the letter's flow records. ``None`` when no live paired CV exists (an older
    regeneration, a deleted CV); the template then prints no line."""
    flow = (
        await db.execute(
            select(FlowSession).where(
                FlowSession.generated_cover_letter_id == cl.id,
                FlowSession.user_id == cl.user_id,
                FlowSession.deleted_at.is_(None),
            ).limit(1)
        )
    ).scalar_one_or_none()
    if flow is None or flow.generated_cv_id is None:
        return None
    cv = await owned_row(db, GeneratedCV, flow.generated_cv_id, cl.user_id)
    work = ((getattr(cv, "tailored_data", None) or {}).get("work_history")) or []
    role = (work[0] or {}).get("role") if work and isinstance(work[0], dict) else None
    return role.strip() if isinstance(role, str) and role.strip() else None


# ---------------------------------------------------------------------------
# GET /api/cover-letter/{cl_id}/docx  (ADR-079, E057/US297; requires status=ready)
# ---------------------------------------------------------------------------


def _coerce_stored_letter_data(stored: dict) -> LetterData:
    """Validate a persisted ``letter_data`` dict into :class:`LetterData`,
    ignoring keys the schema does not declare — exactly as every existing
    renderer already does.

    This `.docx` path is the FIRST consumer that validates `letter_data` at
    all; `get_cover_letter_html` renders the raw dict straight through Jinja,
    and a template reads only the fields it names. Every nested letter model
    is ``extra="forbid"``, so strict validation turns keys the PDF harmlessly
    ignores into a failed download. Two such keys are known to occur on real
    stored letters, from unrelated causes:

    * **``body.signature``** — a duplicate, half-empty copy of the signature
      that already exists correctly at top level. Found by downloading a real
      generated letter through the proxy: `/docx` answered **409** while
      `/pdf` answered 200 for the same record. The writer prompt asks for
      `signature` at the top level and a `body` holding only `paragraphs`, so
      this is a model deviation — and nothing validates `letter_data` before
      persisting it, which is why it survived. Every stored letter in the dev
      database (n=1) carried it.
    * **``_override``** — ``_apply_section_overrides`` special-cases only a
      ``"body"`` override into a schema-valid shape; for header/recipient/
      signature it stamps ``data[section]["_override"] = content`` onto the
      existing dict, which no renderer reads back (grepped: zero hits across
      all seven ``*_letter.html.j2``). A pre-existing gap in the override
      feature for non-body sections, recorded as a collector line rather than
      fixed here.

    Tolerance is scoped to **unknown** keys only. A missing required field or
    a wrong type on a declared one still raises, so this cannot become a
    blanket "accept anything" that hides real corruption.
    """
    section_models = {
        "header": LetterHeader,
        "recipient": LetterRecipient,
        "body": LetterBody,
        "signature": LetterSignature,
    }
    cleaned: dict = {}
    for key, value in (stored or {}).items():
        if key not in LetterData.model_fields:
            continue                      # unknown section — the PDF ignores it too
        model = section_models.get(key)
        if model is not None and isinstance(value, dict):
            value = {k: v for k, v in value.items() if k in model.model_fields}
        cleaned[key] = value
    return LetterData.model_validate(cleaned)


async def _prepare_cover_letter_docx_render(
    cl: GeneratedCoverLetter, db: AsyncSession
) -> tuple[LetterData, str, str]:
    """Build the three inputs render_letter_docx needs — section overrides
    applied, letter_data coerced to a validated LetterData, colour +
    language resolved — as ONE function so every caller that renders the
    `.docx` for THIS record prepares it identically. E057 adversarial
    review Finding 3 / ADR-079 clause 8: the report a caller persists must
    describe the bytes a user actually downloads; two independently-written
    preparation paths could silently drift apart (one gains a step the
    other doesn't) and audit a document nobody receives. Mirrors
    `services.cv._prepare_cv_docx_render` (same name, same role, same
    reasoning — see that function's own docstring for the fuller version
    of this argument); this is its letter-side twin, not a re-derivation.

    Callers: `get_cover_letter_docx` (the GET endpoint — serves the bytes)
    and `_update_ats_report_letter` (the ADR-039 audit-and-persist seam —
    audits the bytes). Both must render from the SAME letter/lang/colour,
    which is exactly what sharing this function guarantees.

    Takes an ALREADY-LOADED `cl`, never a `cl_id` — mirrors
    `_prepare_cv_docx_render`'s own reasoning: no status re-check here.
    `get_cover_letter_docx` enforces "must be ready" itself before calling
    this; `_update_ats_report_letter`'s three call sites all already hold a
    `cl` whose `letter_data` is populated (the generation background task,
    after the writer chain persisted it; the agent door, after
    constructing the row; the section-editor re-audit, only ever on an
    already-ready row) — re-deriving readiness here would be a redundant
    DB round trip at best, and at worst would make this helper raise in
    the one window (mid-generation, before 'ready' is set) it must never
    fail, violating "an audit failure must NEVER fail or alter generation
    status" for a status check already satisfied by construction.

    Deliberately NOT shared with `get_cover_letter_html`, which renders the
    RAW `letter_data` dict straight through Jinja rather than a validated
    `LetterData` — a template only reads the fields it names; python-docx
    has no such tolerance (see `_coerce_stored_letter_data`'s own docstring
    for the two known-divergent keys real stored letters can carry that
    this coercion must reject rather than pass through). This mirrors
    `services.cv.py`'s own precedent exactly: `get_cv_html` and
    `_prepare_cv_docx_render` stay two separate call paths for the
    identical reason (see that function's own docstring) — keeping this
    addition "a pure insertion next to the existing HTML path", not a
    refactor of it, the same call this file already made once for
    `get_cover_letter_docx` itself (its own prior comment, preserved
    below).

    Returns (letter, lang, accent_color).
    """
    # Same colour resolution as get_cover_letter_html: the CV's own cascade
    # (784:97 / L-2b, via _letter_color_context).
    color_ctx = await _letter_color_context(cl, db)

    # Same PINNED-language-first fallback as get_cover_letter_html (E054
    # clause 3b) — duplicated rather than factored out, to keep this
    # addition a pure insertion next to the existing HTML path rather than a
    # refactor of it (mirrors services.cv.get_cv_docx's own comment for the
    # identical choice on the CV side).
    lang = cl.document_language
    if not lang:
        from applire.services.application import get_application_for_job
        from applire.utils.language_detection import resolve_document_language

        job = await db.get(JobAnalysis, cl.job_analysis_id)
        application = await get_application_for_job(
            cl.job_analysis_id, cl.user_id, db
        )
        lang = resolve_document_language(application, job) if job else "de"
    letter = _coerce_stored_letter_data(
        _letter_render_view(cl, lang=lang, profile_json=await _render_profile_json(cl, db))
    )

    # #359: resolved HERE, in the shared prep, so the ADR-079 clause 8 audit
    # renders the same bytes the user downloads (this function's whole reason).
    # F-4b: same override precedence as get_cover_letter_html — the OTHER of
    # the two render seams a letter's signature_override must reach.
    from applire.services.signature import resolve_signature_bytes

    signature_bytes = await resolve_signature_bytes(
        db, document="letter", override=cl.signature_override, user_id=cl.user_id
    )
    return letter, lang, color_ctx["primary"], signature_bytes


async def get_cover_letter_docx(cl_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> bytes:
    """The editable Word export. Rendered ON DEMAND from letter_data, exactly
    like get_cover_letter_html / get_cover_letter_pdf — no bytes are
    persisted (ADR-079 clause 8; models/cover_letter.py has no
    document-bytes column).

    Reuses the same data-prep steps get_cover_letter_html uses (section
    overrides, colour resolution, pinned-language-first resolution) so the
    export and the PDF carry the same content — only the final rendering
    step (direct python-docx vs the Jinja/Playwright HTML path) differs, per
    ADR-079 clause 2 (no HTML, no template engine, no subprocess on this
    path). Mirrors services.cv.get_cv_docx's shape; see that function's own
    docstring for the CV-side twin.

    The prep steps live in `_prepare_cover_letter_docx_render`, shared with
    `_update_ats_report_letter`'s `.docx` audit block (E057 adversarial
    review Finding 3 / ADR-079 clause 8) — see that function's own
    docstring for why a second, independently-written prep path would risk
    auditing a document this endpoint does not actually serve.
    """
    from applire.services.office_export.letter_docx import render_letter_docx

    uid = resolve_user_id(user_id, site="cover_letter.get_cover_letter_docx")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")
    if cl.status != CoverLetterStatus.ready.value:
        raise ValueError(f"Cover letter not ready (status={cl.status})")
    # ADR-107 (DL-1): served whatever the review says — open points inform, never refuse.

    letter, lang, accent_color, signature_bytes = await _prepare_cover_letter_docx_render(
        cl, db
    )
    # ADR-085 / ruling 14: exported from the PERSISTED row at any later time, so
    # the row's own `origin` (ADR-054) is the only carrier of "who authored this
    # content" that reaches this point. Recorded since migration 0051; the mark
    # simply never read it.
    from applire.services.pdf_provenance import digital_source_type_for_origin

    return render_letter_docx(
        letter, lang=lang, accent_color=accent_color,
        signature_bytes=signature_bytes,
        digital_source_type=digital_source_type_for_origin(cl.origin),
    )


async def get_cover_letter_docx_filename(cl_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> str:
    """Build the Content-Disposition filename for a cover-letter .docx
    export — the same <name>_<company>_<role>_<suffix> contract as
    get_cover_letter_pdf_filename (E039/US219), with a .docx extension.

    No ready-status check, matching get_cover_letter_pdf_filename's own
    existing convention exactly (unlike the CV side's get_docx_filename,
    which routes through _load_cv_ready) — the router always calls
    get_cover_letter_docx first, which already enforces readiness.
    """
    from applire.services.cv import compose_document_filename

    uid = resolve_user_id(user_id, site="cover_letter.get_cover_letter_docx_filename")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")

    profile = await db.get(MasterProfile, cl.profile_id)
    name = ((profile.profile_json or {}).get("personal_info") or {}).get("name") if profile else None
    job = await db.get(JobAnalysis, cl.job_analysis_id)
    # E054 clause 3b: the record's pinned language wins; seam fallback for
    # pre-migration rows — the filename must name the document it renders.
    from applire.services.application import get_application_for_job

    application = await get_application_for_job(cl.job_analysis_id, uid, db)
    language = cl.document_language
    if not language:
        from applire.utils.language_detection import resolve_document_language

        language = (
            resolve_document_language(application, job) if job is not None else "de"
        )
    suffix = "Cover-Letter" if language == "en" else "Anschreiben"
    fallback_stem = "cover-letter" if language == "en" else "anschreiben"
    return compose_document_filename(
        name,
        # ADR-092 cl. 5(f): the filename names the user's own labels.
        effective_posting_labels(job, application)[1] if job else None,
        effective_posting_labels(job, application)[0] if job else None,
        suffix=suffix,
        fallback=f"{fallback_stem}-{str(cl_id)[:8]}",
        extension="docx",
    )


# #641 (section allowlist): the sections the RENDER path actually supports
# for a manual override. Derived from what _apply_section_overrides really
# restructures into a schema-valid shape — today only "body" (it rewrites
# body.paragraphs). For header/recipient/signature it stamps a "_override"
# key onto the existing dict instead, and no *_letter.html.j2 template reads
# that key back (grepped: zero hits across all seven), so an override there
# was accepted and silently dropped. Widening this set means teaching
# _apply_section_overrides AND every relevant template to render the new
# section FIRST — it is not a matter of adding a name here.
SUPPORTED_SECTION_OVERRIDES: frozenset[str] = frozenset({"body"})


_STATED_LIMITS_CONSTRAINT = (
    "These are the candidate's own words about what they cannot claim, and the "
    "ONLY limits the vault holds. A draft must not contradict one — and must not "
    "invent one either. A concept named inside a statement as something the "
    "candidate DOES have is a strength, not a limit: an honest denial names the "
    "adjacent strengths that transfer. Everything the Keyword Ledger marks "
    "claimable stays fully claimable unless a statement here denies it. "
    "A statement that only withholds detail (\"kann ich nicht nennen\", no figure or "
    "example given) is NOT a limit: use the detail it gives, and never write the "
    "withholding into the letter (RULING DEL-1)."
)


# D-32 (Hazelnut build 5, round 9): the entry a posting does NOT ask about. It
# used to carry the shared constraint above verbatim, whose "an honest denial
# names the adjacent strengths that transfer" read as an invitation, and nothing
# in it said the limits are owed nothing — while the writer's own block already
# said "the letter NEVER mentions them". Reviewers called it "the required
# stated_limits positioning" (delivery run 7, log 183/184/198) and the corrector
# wrote both denials in. Replayed on those reviewer rounds (gpt-6-luna, n=37 per arm):
# a demand for a limit sentence 4/37 -> 1/37 (round 184: 4/13 -> 0/13); the
# terminal reviewer on the two-denial draft flagged them 0/5 -> 2/5.
def _stated_limits_not_owed() -> str:
    """ADR-104 bundle L-C (families 5 and 12): the instruction is the ``limits.stated`` and
    ``withheld.detail`` entries' wordings (was the constant ``_STATED_LIMITS_NOT_OWED``)."""
    from applire.rules import block_text

    return (block_text("limits.stated", "block:not_owed", kind="letter") + " "
            + block_text("withheld.detail", "block:not_owed", kind="letter"))


def _constraining_stated_limits_entry(limits: list[str]) -> dict:
    """The pre-ADR-075 entry: every denial the vault holds, constraint only.

    Kept as the fallback for the case ADR-075 does NOT cover — the candidate has
    denials, but none of them is a concept this posting's ledger asked about. The
    letter then owes nothing affirmative and the entry stays what it always was:
    never contradict a limit, never invent one. It carries no ``required`` flag,
    so reviewer check 4 does not demand content that does not exist.
    """
    return {"limits": limits, "instruction": _stated_limits_not_owed()}


# `build_stated_limits_entry` — DELETED 2026-11-04 (RULING G-1, ADR-075 amended).
# It made every JD-relevant recorded statement REQUIRED content, "each one gets ONE
# positioning decision … silence is not one of the options". On the founder's UAT
# (11-04) one statement named seven concepts and the reviewer demanded them one by
# one (log recs 26/28); the corrector bundled all seven. The unit, the count and the
# pick are now code (`cross_document.key_requirement_gaps` / `gaps_to_name`), and the
# entry below names only what the letter owes.


def build_gap_positioning_entry(
    gaps: list, named: list, language: str | None, *, user_id: "uuid.UUID | None" = None
) -> dict | None:
    """RULING G-1 (ADR-075 amended 2026-11-04): the REQUIRED ``gap_positioning`` entry
    of ``positioning_requested`` — the review loop's copy of the writer's
    KEY-REQUIREMENT GAPS block. ``None`` when the posting has no key-requirement gap.

    Three hooks, as ADR-021's 2026-08-13 amendment requires of a ``required`` flag
    (it is not self-enforcing): this entry, reviewer check 4 naming ``gap_positioning``,
    and the corrector's PRESERVE bullet naming it. ``named`` carries per gap the
    label and, when recorded, the candidate's own statement — the reviewer's ground for
    "this gap is the candidate's"; ``not_owed`` the other concepts of a named statement,
    so no round can read them as obligations (MD6-4)."""
    from applire.services.cross_document import GAP_LADDER_NAME_ALL_UP_TO, gap_ladder_rule

    if not named:
        return None
    total = len(gaps)
    not_owed = sorted({c for g in named for c in g.concepts if c != g.label})
    return {
        "required": True,
        "gap_count": total,
        "named": [
            # RULING L-1 / L-2 = B (#820): every named gap is a recorded denial.
            {"gap": g.label, "statement": g.statement or None, "recorded": g.recorded}
            for g in named
        ],
        "not_owed": not_owed,
        "instruction": (
            f"REQUIRED content (RULING G-1). Code counted {total} key requirement(s) of "
            "this posting the candidate has denied (RULING L-1: a recorded no; a requirement "
            "nobody asked about is never named) and chose the gap(s) the letter names: "
            + ("each of them. " if total <= GAP_LADDER_NAME_ALL_UP_TO else
               "from three on, ONLY the most urgent one. ")
            + gap_ladder_rule(language, named)
            + " ``not_owed`` lists further concepts of a named gap's statement: never "
            "demanded, never named — the statement is ONE positioning decision (MD6-4)."
        ),
    }


def build_motivation_entry(
    typed_motivation: str | None, employer_record: list, *, user_id: "uuid.UUID | None" = None
) -> dict:
    """RULING G-2 / MD6-5 (ADR-057 amended 2026-11-04): the REQUIRED ``motivation``
    entry. A typed motivation always wins and is used as given; otherwise the writer
    derives 1–2 sentences from the grounded fit. ``employer_record`` is
    :func:`cover_letter_positioning.employer_stations` (a fact; may be empty)."""
    typed = (typed_motivation or "").strip()
    entry: dict = {"required": True}
    if typed:
        entry["typed"] = typed
        entry["instruction"] = (
            "REQUIRED content: the candidate's own typed motivation, used as given, in 1–2 "
            "sentences of the opening or motivation paragraph. Its absence is a review issue."
        )
        return entry
    entry["instruction"] = (
        "REQUIRED content (RULING G-2): no motivation was typed, so the letter carries 1–2 "
        "sentences of motivation in the opening or motivation paragraph, derived from the "
        "grounded fit — what in this posting meets what the candidate has done"
        + (
            ", and the candidate's own work at this employer (``candidate_record``: only "
            "what the profile records under THAT position, within its dates; an ``ended`` "
            "position is the past and grounds no present-tense knowledge of the employer "
            "today)" if employer_record else ""
        )
        + ". Never an invented feeling, personal history or event. Its absence is a review "
        "issue; a motivation sentence that names the grounded fit is not a finding."
    )
    return entry


# `key_requirement_ledger` — DELETED 2026-11-04 (G-1): the key-tier cut it made for
# the REQUIRED stated-limits entry (RULING L-1 = A) now lives in
# `cross_document.key_requirement_gaps`, which also counts unrecorded gaps.


async def patch_cover_letter_section(
    cl_id: uuid.UUID,
    section: str,
    content: str,
    db: AsyncSession,
    background_tasks: BackgroundTasks | None = None,
    *,
    user_id: uuid.UUID | None = None,
) -> None:
    if section not in SUPPORTED_SECTION_OVERRIDES:
        raise ValueError(
            f"Unsupported section override: {section!r} "
            f"(supported: {sorted(SUPPORTED_SECTION_OVERRIDES)})"
        )

    uid = resolve_user_id(user_id, site="cover_letter.patch_cover_letter_section")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")

    overrides = dict(cl.section_overrides or {})
    overrides[section] = content
    cl.section_overrides = overrides
    # MD-G9 (adv/holds D-4): pending re-audit = held, marked in the save's commit.
    from applire.services.audit_state import mark_pending

    mark_pending(cl)
    await db.commit()

    if background_tasks is not None:
        background_tasks.add_task(_update_ats_report_letter_by_id, cl_id, user_id=uid)


async def get_cover_letter_by_job(
    job_id: uuid.UUID,
    db: AsyncSession,
    base_url: str,
    *,
    user_id: uuid.UUID | None = None,
) -> CoverLetterStatusResponse:
    uid = resolve_user_id(user_id, site="cover_letter.get_cover_letter_by_job")
    # Find the CALLER's active cover letter via their flow session (ADR-092).
    flow_result = await db.execute(
        select(FlowSession).where(
            FlowSession.job_id == job_id,
            FlowSession.user_id == uid,
            FlowSession.deleted_at.is_(None),
        )
    )
    flow = flow_result.scalar_one_or_none()
    if flow is None or flow.generated_cover_letter_id is None:
        raise LookupError(f"No cover letter found for job {job_id}")
    return await get_cover_letter_status(
        flow.generated_cover_letter_id, db, base_url, user_id=uid
    )


async def _letter_color_context(cl: "GeneratedCoverLetter", db: AsyncSession) -> dict:
    """The letter's colours, resolved through the CV's own cascade (ADR-066: one
    implementation — ``color_detection.resolve_color_context``): the letter row's
    profile (copied from its CV), else the company's detected colour, else the
    owner's default colour, else the system default (L-2b, Hazelnut build 4)."""
    from applire.services.color_detection import resolve_color_context

    c = await resolve_color_context(cl, db, user_id=cl.user_id)
    return {
        "primary": c.primary,
        "primary_tint": c.primary_tint,
        "surface": c.surface,
        "surface_text": c.surface_text,
    }


def _default_color_context() -> dict:
    """The letter's colours when no colour profile is set: the CV's own default
    (``color_detection._default_context``), so the two documents of one application
    read as one set (L-2 = A, Hazelnut build 3). Was a separate navy ``#1a1a2e``
    against the CV's blue — and on ``tech_developer`` the name in ``--primary`` sat
    dark-on-dark."""
    from applire.services.color_detection import _default_context

    c = _default_context()
    return {
        "primary": c.primary,
        "primary_tint": c.primary_tint,
        "surface": c.surface,
        "surface_text": c.surface_text,
    }


def _inject_letter_date(
    letter_data: dict, language: str, today: date | None = None, *, location: str | None = None
) -> dict:
    """Set recipient.date from the system clock, overwriting any LLM value —
    the model cannot know today's date and hallucinates one if asked.

    Hazelnut build 3 (784 date-line line, ADR-094 cl. L2 amended 2026-10-22): with
    the sender's recorded ``location`` the line reads "Koblenz, 20. Oktober 2026"
    (DIN 5008) — the same ``Ort, Datum`` helper the CV's closing line uses
    (``signature.format_place_date``, ADR-066), so both documents of one
    application date themselves identically. No location → the bare date."""
    if location is not None:
        from applire.services.signature import format_place_date

        line = format_place_date(location, language, today)
    else:
        line = format_letter_date(language, today)
    letter_data.setdefault("recipient", {})["date"] = line
    return letter_data


def _letter_render_view(cl: "GeneratedCoverLetter", *, lang: str, profile_json: dict | None) -> dict:
    """The stored letter as BOTH renderers read it (the HTML the PDF is printed
    from, and the Word export): the section overrides applied, and the chrome the
    composition site sets filled where the stored letter lacks it — a missing date
    line gets the date of generation (``created_at``) in the letter's language with
    the sender's recorded place (:func:`_inject_letter_date`, DIN 5008 "Ort, Datum"),
    a missing sign-off gets the language's label (:func:`_normalize_signature_closing`).
    A copy; the stored row is not rewritten."""
    view = _apply_section_overrides(cl.letter_data or {}, cl.section_overrides or {})
    recipient = view.get("recipient")
    if not isinstance(recipient, dict) or not str(recipient.get("date") or "").strip():
        from applire.services.letter_v2 import sender_location

        created = getattr(cl, "created_at", None)
        view = _inject_letter_date(
            view, lang, created.date() if isinstance(created, datetime) else None,
            location=sender_location(profile_json or {}, None) or "",
        )
    signature = view.get("signature")
    if signature is None or (isinstance(signature, dict) and not str(signature.get("closing") or "").strip()):
        view = _normalize_signature_closing(view, lang)
    return view


async def _render_profile_json(cl: "GeneratedCoverLetter", db: AsyncSession) -> dict:
    """The owner's vault, read only for the render view's date-line place."""
    profile = await db.get(MasterProfile, cl.profile_id) if cl.profile_id else None
    return (profile.profile_json or {}) if profile else {}


def _normalize_signature_closing(letter_data: dict, language: str) -> dict:
    """Overwrite ``signature.closing`` with the language-routed chrome label (#189).

    The sign-off is CHROME, not LLM content, so per ADR-038 it must follow the
    document's output language deterministically — the same discipline every other
    cover-letter label already uses (subject_prefix/subject_at/email/…). The LLM was
    primed to German by the schema example ("Mit freundlichen Grüßen") and the mock
    hardcodes it, so an English letter closed with the German sign-off. This is a twin
    of :func:`_inject_letter_date`: it overlays a deterministic value after generation
    so the chrome is correct regardless of what the model emitted.
    """
    from applire.templates.labels import cover_letter_labels

    closing = cover_letter_labels(language)["closing"]
    signature = letter_data.get("signature")
    if isinstance(signature, dict):
        signature["closing"] = closing
    elif signature is None:
        letter_data["signature"] = {"closing": closing}
    # A non-dict, non-None signature is a legacy/unexpected shape — leave it untouched
    # rather than clobber it (fail-open; production always uses the nested dict schema).
    return letter_data


# Salutation openers we recognise as "already present" (matched after lowercasing
# and folding punctuation to spaces, so "Sg." → "sg " and "Werter Herr," →
# "werter herr"). German + English formal/semi-formal forms; startswith so an
# inline salutation ("Sehr geehrter Herr Müller, mit …") also counts.
_SALUTATION_OPENERS: tuple[str, ...] = (
    "sehr geehrte",  # geehrte/geehrter/geehrtes Damen und Herren / Herr / Frau
    "werte",  # werte/werter (Werter Herr Schmidt, …)
    "sg ",  # Sg. — the Austrian/Swiss abbreviation of "Sehr geehrte"
    "liebe",  # liebe/lieber
    "hallo",
    "guten tag",
    "dear ",
    "hello",
    "hi ",
    "to whom it may concern",
)


def _salutation_norm(text: str) -> str:
    s = re.sub(r"[^\w\s]", " ", (text or "").strip().lower(), flags=re.UNICODE)
    return re.sub(r"\s+", " ", s).strip()


def _has_salutation(letter_data: dict) -> bool:
    """True if any of the first few non-empty paragraphs opens with a salutation.

    Scans more than paragraphs[0] because an author may put a Betreff/subject
    line first, and tolerates abbreviations/punctuation ("Sg.", "Werte/r …") —
    otherwise the floor injection would DOUBLE a real, author-written salutation.
    """
    body = letter_data.get("body")
    paragraphs = body.get("paragraphs") if isinstance(body, dict) else None
    if not paragraphs:
        return False
    non_empty = [p for p in paragraphs if (p or "").strip()][:2]
    return any(_salutation_norm(p).startswith(_SALUTATION_OPENERS) for p in non_empty)


def _inject_salutation(letter_data: dict, language: str) -> dict:
    """Prepend a norm-conformant Anrede when the author omitted one (#224).

    A twin of :func:`_inject_letter_date` / :func:`_normalize_signature_closing`:
    a missing salutation is a formal defect in both DE and EN business letters
    (flagged by an HR screener in the 2026-07-21 edge hiring-panel run). We only
    inject the generic, always-correct floor ("Sehr geehrte Damen und Herren," /
    "Dear Hiring Manager,") — a capable agent is guided to author the named form
    itself, and injecting a guessed named/gendered Anrede risks getting it wrong.
    """
    from applire.templates.labels import cover_letter_labels

    if _has_salutation(letter_data):
        return letter_data
    salutation = cover_letter_labels(language)["salutation"]
    body = letter_data.setdefault("body", {})
    if not isinstance(body, dict):
        return letter_data
    paragraphs = body.get("paragraphs")
    if not isinstance(paragraphs, list):
        paragraphs = []
    body["paragraphs"] = [salutation, *paragraphs]
    return letter_data


# A salutation is short in BOTH senses, and the word cap is the load-bearing one.
# "Sehr geehrte Frau Prof. Dr. Müller-Lüdenscheidt," is 6 words / 48 chars; a
# collective address like "Liebe Kolleginnen und Kollegen aus der Fertigung, der
# Instandhaltung und ..." clears the character cap at its FIRST comma while being a
# single continuing salutation — splitting there strands "der Instandhaltung ..." as
# a body paragraph. Counting words catches that; counting characters does not.
_MAX_SALUTATION_WORDS = 6
_MAX_SALUTATION_CHARS = 60


def _split_inline_salutation(letter_data: dict) -> dict:
    """Give the Anrede its own paragraph when the model ran it into the opener (#307).

    Charter run #7 delivered a German Anschreiben whose first body paragraph was
    ``"Sehr geehrte Damen und Herren, mit großem Interesse habe ich Ihre
    Stellenausschreibung ... gelesen. Als erfahrener Produktionsleiter ..."`` — one
    justified block. In a German business letter (and an English one) the salutation
    stands on its own line with a blank line after it; running it into the first
    sentence is the most visible formal defect a reader meets on the page.

    The deterministic twin of :func:`_inject_salutation`: that one supplies a missing
    Anrede, this one un-glues a present-but-inline Anrede. Both doors need it — the
    agent door because an agent may write the same shape, the pipeline because the
    writer LLM demonstrably does.

    Note the German casing works out: "Sehr geehrte Damen und Herren," is correctly
    followed by a lowercase continuation, so the split yields conventional prose
    without touching a single word.
    """
    body = letter_data.get("body")
    if not isinstance(body, dict):
        return letter_data
    paragraphs = body.get("paragraphs")
    if not isinstance(paragraphs, list) or not paragraphs:
        return letter_data

    found = _inline_salutation(paragraphs)
    if found is not None:
        index, head, tail = found
        paragraphs[index : index + 1] = [head, tail]

    body["paragraphs"] = paragraphs
    return letter_data


def _inline_salutation(paragraphs: list) -> tuple[int, str, str] | None:
    """The FACT behind :func:`_split_inline_salutation`: ``(index, salutation,
    rest)`` when one of the first two paragraphs opens with a salutation that runs
    into prose, else ``None``. ADR-094 clause L reads the same fact as a finding
    (v2 letter) where v1 splits on it."""
    for index, para in enumerate(paragraphs[:2]):
        text = (para or "").strip() if isinstance(para, str) else ""
        if not text or not _salutation_norm(text).startswith(_SALUTATION_OPENERS):
            continue
        head, sep, tail = text.partition(",")
        # No comma, nothing after it, or a "salutation" too long to be one: leave
        # the paragraph exactly as the author wrote it. Failing closed here costs a
        # cosmetic defect; failing open would cut a real sentence in half.
        if not sep or not tail.strip():
            continue
        if len(head.split()) > _MAX_SALUTATION_WORDS or len(head) > _MAX_SALUTATION_CHARS:
            continue
        return index, f"{head}{sep}", tail.strip()
    return None


# Sign-off formulas, normalised by :func:`_salutation_norm` (lowercase,
# punctuation folded to spaces). A WHOLE body paragraph matching one is a
# sign-off; a sign-off inside a sentence is prose and never matched.
_SIGNOFF_FORMS: frozenset[str] = frozenset(
    {
        "mit freundlichen grüßen", "mit freundlichen grüssen", "freundliche grüße",
        "freundliche grüsse", "mit besten grüßen", "mit besten grüssen", "beste grüße",
        "beste grüsse", "viele grüße", "viele grüsse", "herzliche grüße", "herzliche grüsse",
        "mit herzlichen grüßen", "mit herzlichen grüssen", "hochachtungsvoll",
        "kind regards", "best regards", "regards", "warm regards", "warmest regards",
        "with best regards", "with kind regards", "sincerely", "yours sincerely",
        "sincerely yours", "yours faithfully", "yours truly", "best wishes",
    }
)


def _drop_trailing_signoff(letter_data: dict) -> dict:
    """Drop a final body paragraph that is only a sign-off (ruling K-2, 2026-09-27).

    Every letter template prints ``signature.closing`` (the language-routed
    chrome label, #189) above the name. The writer can ALSO end the body with
    the sign-off as its own paragraph — the K-1 delivery run's letter did
    (``body.paragraphs[-1] == "Mit freundlichen Grüßen"``), and the rendered
    letter printed "Mit freundlichen Grüßen" twice in a row; both blind
    reviewers flagged it. The twin of :func:`_inject_salutation` /
    :func:`_split_inline_salutation` at the other end of the letter.

    Fact-only (ADR-062): the last non-empty paragraph, normalised, IS a known
    sign-off formula — alone, followed by the signature's name in the same
    paragraph, or followed by a paragraph holding only that name. A sign-off
    inside a sentence, or a paragraph with anything else in it, is left
    untouched; the body is never emptied. Trailing blank paragraphs go with it.
    """
    body = letter_data.get("body")
    if not isinstance(body, dict):
        return letter_data
    paragraphs = body.get("paragraphs")
    if not isinstance(paragraphs, list):
        return letter_data
    found = _trailing_signoff(letter_data)
    if found is None:
        return letter_data
    kept, drop = found
    clog.debug(
        "cover letter: dropped a trailing sign-off paragraph the template prints "
        "itself (ruling K-2): %r",
        kept[-drop:],
    )
    body["paragraphs"] = kept[:-drop]
    return letter_data


def _trailing_signoff(letter_data: dict) -> tuple[list, int] | None:
    """The FACT behind :func:`_drop_trailing_signoff`: ``(kept, drop)`` — the body
    with trailing blanks removed and how many final paragraphs are a repeated
    sign-off (1 or 2) — or ``None`` when there is none (or dropping would empty
    the body). ADR-094 clause L reads it as a finding (v2 letter)."""
    body = letter_data.get("body") if isinstance(letter_data, dict) else None
    paragraphs = body.get("paragraphs") if isinstance(body, dict) else None
    if not isinstance(paragraphs, list):
        return None
    signature = letter_data.get("signature")
    name = _salutation_norm(signature.get("name") or "") if isinstance(signature, dict) else ""

    kept = list(paragraphs)
    while kept and not _salutation_norm(kept[-1] if isinstance(kept[-1], str) else ""):
        kept.pop()
    if not kept:
        return None
    last = _salutation_norm(kept[-1] if isinstance(kept[-1], str) else "")
    drop = 0
    if last in _SIGNOFF_FORMS or (name and any(last == f"{form} {name}" for form in _SIGNOFF_FORMS)):
        drop = 1
    elif name and last == name and len(kept) >= 2:
        before = _salutation_norm(kept[-2] if isinstance(kept[-2], str) else "")
        if before in _SIGNOFF_FORMS:
            drop = 2
    if not drop or len(kept) <= drop:
        return None
    return kept, drop


def _backfill_sender_name(letter_data: dict, cv_data: dict, profile) -> dict:
    """Fill an empty ``signature.name`` / ``header.name`` from the candidate's real
    name (#189).

    ``signature.name`` (and ``header.name``) are LLM-owned with no deterministic
    guarantee, so when the fallback cv_data path fed the prompt a blank name (the
    profile_json schema uses ``personal_info``, not ``contact``) the letter shipped
    with no sender name after the sign-off. Source the name robustly from BOTH schemas
    and backfill only when the field is missing (an LLM-provided name still wins).
    """
    profile_json = (getattr(profile, "profile_json", None) or {}) if profile is not None else {}
    name = (
        (cv_data.get("contact") or {}).get("name")
        or (profile_json.get("personal_info") or {}).get("name")
        or (profile_json.get("contact") or {}).get("name")
    )
    if name:
        for key in ("signature", "header"):
            section = letter_data.get(key)
            if isinstance(section, dict):
                if not section.get("name"):
                    section["name"] = name
            elif section is None:
                letter_data[key] = {"name": name}
            # A non-dict, non-None value is a legacy/unexpected shape — leave it
            # untouched (fail-open; production always uses the nested dict schema).
    return letter_data


def _apply_recipient_overrides(letter_data: dict, pre_gen_inputs: dict) -> dict:
    """Overlay the user's own dialog input onto letter_data.recipient — F3 (blind PQ
    blocker): the LLM's JSON solely owns letter_data, so a user who typed a recipient
    name/company in the generate dialog could see it silently dropped (LLM returned
    null, or a different value) with no deterministic guarantee it survives. User input
    always wins over the LLM's value when the user provided one (AC #2); when the user
    left a field blank, the LLM's own extracted/guessed value (e.g. from the JD) is kept.
    """
    data = copy.deepcopy(letter_data)
    recipient = data.setdefault("recipient", {})
    for field, key in (("name", "recipient_name"), ("company", "recipient_company")):
        user_value = pre_gen_inputs.get(key)
        if user_value:
            recipient[field] = user_value
    return data


def _apply_section_overrides(letter_data: dict, overrides: dict) -> dict:
    """Return a copy of letter_data with manual section overrides applied."""
    data = copy.deepcopy(letter_data)
    for section, content in overrides.items():
        if section == "body" and isinstance(content, str):
            # RULING B-2 (ADR-090 run): the body override is the Edit tab's /
            # take-out's text with paragraphs separated by blank lines; every
            # letter template renders one <p> per paragraph, so a single-element
            # list collapsed the delivered letter into one paragraph.
            # Windows / old-Mac line endings normalised first (adversarial finding 3):
            # "\r\n\r\n" never matched the blank-line split and flattened the letter.
            normalised = content.replace("\r\n", "\n").replace("\r", "\n")
            paras = [p.strip() for p in re.split(r"\n[ \t]*\n", normalised) if p.strip()]
            data.setdefault("body", {})["paragraphs"] = paras or [content]
        elif section in data:
            if isinstance(data[section], dict) and isinstance(content, str):
                data[section]["_override"] = content
            else:
                data[section] = content
    return data


@bounded_render("cover_letter")  # adv/plans F2: one per person, few per process
async def _render_cover_letter_background(
    cl_id: uuid.UUID,
    cv_id: uuid.UUID | None,
    job_id: uuid.UUID,
    application_id: uuid.UUID | None = None,
    *,
    user_id: uuid.UUID | None = None,
) -> None:
    """Background task entry point — acts for ``user_id`` (ADR-092 cl. 14).

    The task outlives the request, so it names its owner itself: the caller
    passes ``user_id`` and the whole render runs inside ``owner_context``.
    """
    uid = resolve_user_id(user_id, site="cover_letter._render_cover_letter_background")
    with ownership.owner_context(uid):
        await _render_cover_letter_body(
            cl_id, cv_id, job_id, application_id, user_id=uid
        )


async def _render_cover_letter_body(
    cl_id: uuid.UUID,
    cv_id: uuid.UUID | None,
    job_id: uuid.UUID,
    application_id: uuid.UUID | None,
    *,
    user_id: uuid.UUID,
) -> None:
    """Background task body: LLM → Jinja2 → PDF. Updates status on completion.

    ``application_id`` (ADR-086 / US313, adversarial pass 2026-09-09 — the
    O1/O2 integration had not wired this file at all) is resolved by the
    caller (``generate_cover_letter``) before this task is scheduled, mirroring
    ``services/cv.py::_render_cv_background``. ``None`` when no application row
    exists yet; the row then carries document-only attribution.
    """
    # ADR-086 / US313 — attribute every provider call of this generation to the
    # document (and application, where known) it produced — set-and-restore, so
    # an audit tail cannot inherit it.
    from applire.providers.llm.usage import llm_usage_context

    # ADR-081 cl. 9 amended 2026-10-22 (#786, WP-T): every fail-open exit of the
    # writing loop's review steps reports to this record; persisted in the ready-commit.
    with llm_usage_context(
        stage="cover_letter",
        document_kind="cover_letter",
        document_id=cl_id,
        application_id=application_id,
    ), review_degradation_record() as degradation:
        async with AsyncSessionLocal() as db:
            try:
                # Load cover letter record
                cl = await owned_row(db, GeneratedCoverLetter, cl_id, user_id, live=False)
                if cl is None:
                    return

                cl.status = CoverLetterStatus.generating.value
                await db.commit()

                # Load job
                job_result = await db.execute(
                    select(JobAnalysis).where(JobAnalysis.id == job_id)
                )
                job = job_result.scalar_one_or_none()
                if job is None:
                    raise LookupError("Job not found")
                # ADR-092 cl. 5(f): the user's own labels for this posting —
                # from the application the caller already resolved (no new query).
                from applire.models.application import Application

                label_application = (
                    await db.get(Application, application_id)
                    if application_id is not None else None
                )
                if label_application is not None and getattr(
                    label_application, "user_id", user_id
                ) != user_id:
                    label_application = None
                job_role_title, job_company_name = effective_posting_labels(
                    job, label_application
                )

                # Load CV tailored_data (the owner's CV only)
                cv_data: dict = {}
                if cv_id is not None:
                    cv = await owned_row(db, GeneratedCV, cv_id, user_id, live=False)
                    if cv is not None:
                        cv_data = cv.tailored_data or {}

                # Load the owner's profile (ADR-092 cl. 2)
                from applire.services.profile import get_profile_for_user

                profile = await get_profile_for_user(db, user_id)
                # R-3: whether a CV exists decides the TOOL DURATIONS consistency
                # condition (no CV → nothing to be consistent with).
                tailored_cv = cv_data if cv_data else None
                if profile is not None and not cv_data:
                    # ADR-061 clause 3: no CV exists yet, so this raw profile stands in
                    # as the writer's evidence — an unconfirmed skill/language/
                    # certification must not reach the letter as though established.
                    from applire.services.profile.reconcile.stance import exclude_unconfirmed
                    # ADR-078 (#593): DEFENCE IN DEPTH, not a measured reduction. On this
                    # branch the raw profile IS `cv_data`, the writer's prompt input — but
                    # `build_cover_letter_prompt` builds its CANDIDATE PROFILE block from
                    # NAMED keys (contact/summary/skills/work_history), so `metadata` does
                    # not reach that prompt today and this call changes no prompt. It is
                    # applied because the variable is a prompt input by name and by role:
                    # a builder that later dumps it whole would silently reopen #593 on a
                    # path nobody would think to re-measure. The letter's REVIEWER seam
                    # (`grounding_source`, below) is the one that actually carried it.
                    from applire.services.prompt_view import prompt_profile_view
                    from applire.services.profile.names import for_document

                    cv_data = prompt_profile_view(
                        # ADR-110: a name with a wording in the letter's language is it.
                        for_document(
                            exclude_unconfirmed(profile.profile_json or {}),
                            cl.document_language or resolve_jd_language(job),
                        ),
                        derived_spans="hedge",
                        aims="label",  # ADV-2
                    )

                # Auto-extract recipient if not provided
                pre_gen = dict(cl.pre_gen_inputs or {})
                if not pre_gen.get("recipient_name"):
                    extracted = extract_recipient_from_jd(job.raw_text)
                    if extracted["name"]:
                        pre_gen["recipient_name"] = extracted["name"]
                if not pre_gen.get("recipient_company") and job_company_name:
                    pre_gen["recipient_company"] = job_company_name

                # ADR-038: the letter follows the language the JD is written in —
                # not language_requirement, which is the candidate requirement
                # (e.g. "Bilingual DE/EN") and misroutes. E054 clause 3a: the
                # record's PINNED language wins (resolved once at generate time);
                # NULL pin (pre-migration row) falls back to detection.
                detected_language = cl.document_language or resolve_jd_language(job)

                # ADR-094 clause L (US369 / #779): the letter pipeline, read ONCE per
                # generation. v1 (default) is byte-identical to 0.43 (R-3: the gate
                # reuses the 10-12 v1 baseline).
                from applire.services.letter_v2 import letter_pipeline

                pipeline = letter_pipeline()
                is_v2 = pipeline == "v2"
                # ADR-104 cl. 3: the document rules, compiled ONCE per generation from
                # one DocumentFacts (market = norms.DEFAULT_REGION until the market
                # selector exists); every contributing call below reads this set.
                # ADR-104 family 1 (SG-25): the facts carry the operator's word range
                # (or the region norm), read once here for BOTH pipelines — every word
                # number of this generation (writer, reviewers, corrector, condense,
                # final floor) is this object's.
                from applire.rules import DocumentFacts, compile_rules

                letter_facts = DocumentFacts.for_document(
                    "letter", language=detected_language, pipeline=pipeline)
                letter_rules = compile_rules("letter", letter_facts) if is_v2 else None
                if is_v2:
                    logger.info("LETTER_PIPELINE=v2 cl=%s language=%s", cl_id, detected_language)
                    if tailored_cv is None and profile is not None:
                        # R-3: on v2 the letter's ONLY duration channel is the TOOL
                        # DURATIONS block below; the no-CV vault view carries no
                        # derived span of its own (v1 keeps #747's hedge view).
                        from applire.services.prompt_view import prompt_profile_view
                        from applire.services.profile.reconcile.stance import exclude_unconfirmed

                        from applire.services.profile.names import for_document

                        cv_data = prompt_profile_view(
                            for_document(
                                exclude_unconfirmed(profile.profile_json or {}), detected_language
                            ),
                            derived_spans="drop",
                            aims="label",  # ADV-2
                        )

                # ADR-048 / US201: load the latest Keyword Ledger for this job (read-only,
                # mirrors cv.py) so the prompt surfaces claimable terms with their profile
                # evidence and forbids honest-gap terms. Legacy pre-E037 gap rows have none.
                from applire.models.gap import GapAnalysis
                gap_result = await db.execute(
                    select(GapAnalysis)
                    .where(
                        GapAnalysis.job_analysis_id == job_id,
                        GapAnalysis.user_id == user_id,
                        GapAnalysis.deleted_at.is_(None),
                    )
                    .order_by(GapAnalysis.created_at.desc())
                    .limit(1)
                )
                gap = gap_result.scalar_one_or_none()
                # #592 (ADR-048 amended): the persisted row states what the vault held
                # when the analysis ran. Re-derive it against the vault THIS run was
                # handed, or the DO-NOT-CLAIM block forbids terms the profile beside it
                # carries. Same helper, same seam name discipline as the ATS-report read
                # below (`_latest_keyword_ledger`); no second query — `gap` and `profile`
                # are already loaded.
                # #670 (ADR-048 amended 2026-09-05, founder ruling 9): the read seams
                # PERSIST and RE-SCORE. #592 left them read-only, which let the generated
                # letter and the Gaps screen disagree; the ruling converges them and accepts
                # that a score the candidate has already seen may move.
                from applire.services.keyword_ledger import refresh_persist_and_rescore

                keyword_ledger = (
                    await refresh_persist_and_rescore(
                        gap, profile.profile_json if profile else None, db,
                        seam="letter generation", provider=get_provider(), job=job,
                    )
                    if gap is not None
                    else []
                )
                # Sorbet WP-Q10 (ruling Q7-2): the same stamp as the CV seam.
                from applire.services.posting_terms import stamp_for_generation

                keyword_ledger = stamp_for_generation(
                    keyword_ledger, profile.profile_json if profile else None, detected_language,
                    seam="letter generation", job_id=job_id,
                )

                # E048/US264 (ADR-057 amended 2026-07-24 / ADR-058 exception (a)): deterministic,
                # no-LLM positioning inputs — a blind hiring panel rejected an otherwise-honest
                # letter for (1) never engaging the employer's product/domain, (2) never arguing
                # the candidate's own transfer story for the one true gap even though it sat in
                # the vault as interview testimony, (3) never addressing an obvious
                # concurrent-roles/availability question. All three are found here from data
                # ALREADY loaded above (job, gap, profile) — no new query, no new LLM chain — and
                # threaded into the prompt ONLY when genuinely present (silence over invention).
                from applire.services.cover_letter_positioning import (
                    detect_concurrent_roles,
                    find_availability_testimony,
                    find_gap_testimony,
                )
                profile_json = profile.profile_json if profile is not None else {}
                signature_stories = profile_json.get("signature_stories") or []
                # The gap testimony (E048/US264) is selected below, over the G-1
                # NAMED gaps only (ADR-075 amended 2026-11-04). Until then it picked
                # the first category-C gap of the gap analysis (#270 Fix A filtered
                # claimable concepts out of that list) — a gap of its own, outside any
                # count, which the G-1 ladder cannot admit. A named gap is not
                # claimable by construction, so the #270 regression cannot recur.

                work_experience = profile_json.get("work_experience") or []
                enrichment_history = (
                    (profile_json.get("metadata") or {}).get("enrichment_history") or []
                )
                # #272 Task 1: hoisted above the availability block (was computed further
                # below, after this call site) so find_availability_testimony can search
                # denied_concepts[].statement too — the run-5 ground truth showed the
                # candidate's real availability testimony living as the TAIL of a denial
                # statement, a source this call never searched before.
                denied_concepts = (profile_json.get("metadata") or {}).get("denied_concepts") or []
                # Delivery run 3 (daniel5): the writers' view. A denial the same profile
                # contradicts is not a limit to name (ladder, constraints, review entry)
                # and does not floor the ledger; ``denied_concepts`` (every recorded
                # denial) still grounds a limit sentence (``limit_grounding``), and the
                # held-item check reads the contradiction itself.
                from applire.services.denial_contradiction import writer_denials, writer_ledger

                writer_denied = writer_denials(profile_json, denied_concepts)
                keyword_ledger = writer_ledger(keyword_ledger, profile_json)
                availability_testimony: str | None = None
                if detect_concurrent_roles(work_experience):
                    availability_testimony = find_availability_testimony(
                        signature_stories, enrichment_history, denied_concepts
                    )
                    if availability_testimony is None:
                        logger.info(
                            "Letter positioning: concurrent-roles condition detected for CL %s "
                            "but no vault availability testimony found — no availability claim "
                            "made.",
                            cl_id,
                        )
                    else:
                        logger.info(
                            "Letter positioning: concurrent-roles condition detected for CL %s — "
                            "threading vault availability testimony into the prompt.",
                            cl_id,
                        )
                # 784:L31: the letter has an availability input — the typed field or the
                # threaded vault testimony. Without one, a v2 finding flags any sentence
                # stating when the candidate could start.
                availability_given = bool(
                    str(pre_gen.get("availability") or "").strip() or availability_testimony
                )

                # STATED LIMITS: the candidate's persisted denial statements, verbatim, so the
                # writer never contradicts one. Facts only — which claimable concept a given
                # limit bears on is a question about meaning and is left to the model. The
                # deterministic pairing this replaces (`find_scoped_boundaries`) got that
                # question backwards on real data and made the writer invent limits; see
                # services/cross_document.collect_stated_limits for the run-8 ground truth.
                from applire.services.cross_document import (
                    collect_stated_limits,
                    find_unaddressed_hard_requirements,
                    letter_constraint_only_limits,
                    letter_gap_ladder,
                    named_gap_concepts,
                    render_gap_ladder_block,
                    render_stated_limits_block,
                    render_unaddressed_hard_requirements_block,
                )
                # RULING G-1 / L-1 = B (ADR-075 amended 2026-11-04): ONE deterministic
                # count and pick, shared by the writer block, the review loop's
                # `gap_positioning` entry and the invented-limit fact — so no round can
                # re-litigate which gaps are owed. denied_concepts resolved above.
                # RULING L-1 / L-2 = B (#820, ADR-075 amended 2026-11-07): over the
                # candidate's recorded DENIALS only — one implementation, shared with
                # the letter's keyword audit (`_letter_named_gaps`).
                key_gaps, named_gaps = letter_gap_ladder(
                    keyword_ledger, writer_denied, job.raw_text
                )
                named_concepts = named_gap_concepts(named_gaps)
                # RULING DEL-3 (narrowed by G-1): every statement the ladder does not
                # name, as a never-disclosed constraint; a named one reaches the writer
                # through `gap_ladder_block` alone.
                stated_limits_block = render_stated_limits_block(
                    letter_constraint_only_limits(writer_denied, named_gaps),
                    for_letter=True,
                )
                # #856: the work the person said has no figure (its own header and rule).
                from applire.services.vault_evidence import render_no_figure_block

                stated_limits_block = "\n\n".join(
                    b for b in (stated_limits_block, render_no_figure_block(profile_json)) if b
                )
                gap_ladder_block = render_gap_ladder_block(
                    key_gaps, named_gaps, detected_language
                )
                # RULING G-2 (ADR-057 amended 2026-11-04): the candidate's own recorded
                # position(s) at the target employer — a FACT (name match); what it
                # means for the motivation is the writer's.
                from applire.services.cover_letter_positioning import (
                    employer_stations,
                    render_employer_record,
                )

                employer_record = employer_stations(profile_json, job_company_name)
                # E048/US264 under G-1: the candidate's own transfer testimony is the
                # transfer of a NAMED gap, never a gap of its own — the letter names
                # only what the ladder names. Overrides the category-C pick above.
                gap_testimony = (
                    find_gap_testimony([g.label for g in named_gaps], signature_stories)
                    if named_gaps else None
                )

                # #270(c): unmet JD hard requirements (claimable: false, required) that need
                # an explicit positioning decision. Computed with letter_data=None — no draft
                # exists yet, so every required honest gap is trivially "unaddressed" and the
                # FIRST draft gets a chance to address it (never relies solely on the
                # gap-transfer-argument slot above, which only fires when a signature story
                # happens to token-overlap the gap label — this is the deterministic
                # backstop for when it does not).
                #
                # This is the WRITER's pre-draft use, and the ONLY one that may read a
                # `letter_data=None` computation (ADR-021 amended 2026-08-13, #526). The
                # reviewer's copy is recomputed per round by
                # `unaddressed_requirements_reviewer_prompt_fn` below; it must never be
                # snapshotted into `grounding_source`, which the loop hands unchanged to
                # every round of both the reviewer and the corrector.
                unaddressed_requirements = find_unaddressed_hard_requirements(keyword_ledger, None)
                unaddressed_requirements_block = render_unaddressed_hard_requirements_block(
                    unaddressed_requirements
                )
                # ADR-074 clause 5 (#526): the letter is deliberately written as
                # though these requirements had not been named — every other move is
                # a truthfulness defect. A requirement that leaves no trace in the
                # document is exactly the shape of a control that never fires, so the
                # silence is logged ONCE per generation, always-on and PII-free (the
                # #264 discipline), and told to the candidate on
                # GapAnalysisResponse.unasked_requirements. Logged here rather than in
                # the selector, which the reviewer wrapper re-runs every round.
                from applire.services.keyword_ledger import unasked_hard_requirements

                _unasked = unasked_hard_requirements(keyword_ledger)
                if _unasked:
                    logger.warning("LETTER_UNASKED_REQUIREMENTS cl=%s count=%d — JD hard "
                        "requirement(s) with no evidence, no adjacent capability and no "
                        "stated limit. Never asserted (ADR-074); named only where the G-1 "
                        "gap ladder names it (ADR-075 amended 2026-11-04). Surfaced to the "
                        "candidate.",
                        cl_id,
                        len(_unasked),
                    )
                    clog.debug(
                        "LETTER_UNASKED_REQUIREMENTS cl=%s count=%d concepts=%r — JD hard "
                        "requirement(s) with no evidence, no adjacent capability and no "
                        "stated limit. Never asserted (ADR-074); named only where the G-1 "
                        "gap ladder names it (ADR-075 amended 2026-11-04). Surfaced to the "
                        "candidate.",
                        cl_id,
                        len(_unasked),
                        [e.get("concept", "") for e in _unasked],
                    )

                # ADR-070 clause 2: the candidate's own scale evidence for partial scope
                # entries (bar.attested + typed values) — the ONLY channel scope material
                # takes into the letter (scope entries are excluded from the ledger block
                # AND from the unaddressed-hard-requirements block by is_scope_entry).
                from applire.services.scope_requirements import render_scope_positioning_block

                scope_positioning_block = render_scope_positioning_block(
                    keyword_ledger, detected_language
                ) or None

                # ADR-077 (E056): fact pins — generation-start re-verify (clause 7)
                # + the PINNED FACTS block for the letter writer (clause 3).
                # Fail-safe: a pin-load failure degrades to "no pins".
                letter_pins: list = []
                pinned_facts_block: str | None = None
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
                        cl.job_analysis_id, user_id, db
                    )
                    if pin_application is not None and pin_application.pinned_facts:
                        raw_profile_data = MasterProfileData.model_validate(
                            (profile.profile_json if profile else {}) or {}
                        )
                        refreshed, pins_moved = refresh_pin_staleness(
                            load_pins(pin_application), raw_profile_data
                        )
                        if pins_moved:
                            pin_application.pinned_facts = [
                                pn.model_dump(mode="json") for pn in refreshed
                            ]
                            await db.flush()
                        letter_pins = active_pins(refreshed, "letter")
                        pinned_facts_block = (
                            render_pinned_facts_block(
                                letter_pins,
                                raw_profile_data,
                                target="letter",
                                language=detected_language,
                            )
                            or None
                        )
                except Exception as _exc:
                    logger.error(
                        "fact-pin load failed for cover letter %s — generating "
                        "without pins (ADR-077 fail-safe) (%s)", cl_id, type(_exc).__name__,
                    )
                    clog.debug(
                        "fact-pin load failed for cover letter %s — generating "
                        "without pins (ADR-077 fail-safe)", cl_id, exc_info=True,
                    )
                    letter_pins = []
                    pinned_facts_block = None

                # #255 (ADR-057 amended 2026-07-24): the run-4 ground truth showed the writer
                # received all three POSITIONING blocks (and engaged the domain) but the
                # ADR-021 reviewer/corrector loop never did — so it could not tell a legitimate,
                # requested domain reference / honest gap-transfer argument apart from a
                # forbidden candidate-competence claim, and stripped it. Build the SAME
                # positioning content once here (all three inputs are already resolved above)
                # and thread it into grounding_source below, so every review_and_refine call in
                # this render (including the condense pass) carries it too.
                positioning_requested: dict = {}
                # #272 Task 2: UNCONDITIONAL — unlike the other positioning entries, every
                # letter needs a genuine closing paragraph, so this is never gated on a
                # deterministic condition. Plugs into the SAME machinery: reviewer check 4
                # already flags missing required positioning content, and the corrector
                # prompt already has a PRESERVE REQUIRED POSITIONING CONTENT rule.
                positioning_requested["closing"] = {
                    "required": True,
                    "instruction": (
                        "REQUIRED content: the letter must end with a genuine closing "
                        "paragraph expressing interest and a call to action (e.g. inviting "
                        "further discussion or an interview). Availability/notice-period "
                        "content, when present, is folded INTO this closing paragraph — "
                        "never left as a bare, standalone terminal line. Deleting or "
                        "shrinking this closing paragraph to fix an unrelated issue is "
                        "itself a review issue."
                    ),
                }
                if collect_stated_limits(writer_denied):
                    # G-1: constraint only, always — what the letter owes is
                    # `gap_positioning` (below), never a statement as a whole.
                    positioning_requested["stated_limits"] = _constraining_stated_limits_entry(
                        collect_stated_limits(writer_denied)
                    )
                _gap_entry = build_gap_positioning_entry(
                    key_gaps, named_gaps, detected_language
                )
                if _gap_entry is not None:
                    positioning_requested["gap_positioning"] = _gap_entry
                positioning_requested["motivation"] = build_motivation_entry(
                    pre_gen.get("motivation"), employer_record
                )
                # NOTE (ADR-021 amended 2026-08-13, #526): there is deliberately no
                # `positioning_requested["unaddressed_hard_requirements"]` entry. Every
                # other key here is a STANDING obligation, true of the letter regardless
                # of what any draft says, and each carries its own named rule in the
                # corrector prompt and in reviewer check 4. "Which hard requirements are
                # still unaddressed" is a statement about the CURRENT DRAFT, and
                # `grounding_source` is built once and reused for every round — so the
                # entry was computed against a draft that did not exist yet and then
                # asserted for ten rounds, overruling the per-round wrapper that had
                # correctly gone silent (gate charter run 1, rounds 80 and 88 of
                # backend/logs/llm/2026-08-11.jsonl). Nothing replaces it on the
                # corrector side either: measured across the same ten rounds, the frozen
                # entry never produced content the reviewer's feedback had not already
                # demanded, and in the one round that destroyed a correct honest-gap
                # sentence the recomputed list was empty — a per-round corrector block
                # would have been silent there too.
                if job_company_name:
                    positioning_requested["company_domain_engagement"] = {
                        "target_company": job_company_name,
                        "required": True,
                        "instruction": (
                            "REQUIRED content: the letter must concretely engage this "
                            "employer's product/domain/market in the opening or motivation "
                            "paragraph, grounded ONLY in the job_description text above"
                            + (
                                " or in the candidate's own record of this employer "
                                "(``candidate_record`` and what the profile records under "
                                "THAT position, within its dates — RULING G-2)"
                                if employer_record else ""
                            )
                            + ". Its absence from the letter body is a review issue."
                        ),
                    }
                    if employer_record:
                        positioning_requested["company_domain_engagement"][
                            "candidate_record"
                        ] = employer_record
                if gap_testimony:
                    gt_story = gap_testimony.get("story") or {}
                    gt_testimony_text = " ".join(
                        p for p in (
                            gt_story.get("challenge") or "",
                            gt_story.get("mechanism") or "",
                            gt_story.get("outcome") or "",
                            gt_story.get("benchmark") or "",
                        ) if p
                    )
                    positioning_requested["gap_transfer_argument"] = {
                        "gap": gap_testimony.get("gap", ""),
                        "testimony": gt_testimony_text,
                        "required": True,
                        "instruction": (
                            "REQUIRED content: in the honest-gap paragraph, ONE sentence "
                            "naming this gap (a ``gap_positioning`` gap, RULING G-1) and "
                            "delivering the candidate's OWN transfer argument, grounded "
                            "verbatim in 'testimony' above. Its absence is a review issue. "
                            "Naming the gap itself is honesty, not a forbidden claim."
                        ),
                    }
                if availability_testimony:
                    positioning_requested["availability"] = {
                        "testimony": availability_testimony,
                        "required": True,
                        "instruction": (
                            "REQUIRED content: address availability/commitment using ONLY "
                            "this testimony, grounded verbatim. Its absence is a review issue."
                        ),
                    }
                if scope_positioning_block:
                    # ADR-070 clause 3: the reviewer requires it (check 4), the corrector
                    # preserves it, and the "testimony" field grounds its figures for
                    # check 1 (a positioning testimony is a valid FIGURES source there).
                    from applire.rules import block_text as _block_text

                    positioning_requested["scope_positioning"] = {
                        "testimony": scope_positioning_block,
                        "required": True,
                        "instruction": _block_text(
                            "scope.positioning", "block:scope_instruction", rule_set=letter_rules,
                            kind="letter",
                        ),
                    }

                # E056/ADR-077 clause 3: the pinned-fact positioning entry — the
                # reviewer requires it (check 4 names the key), the corrector
                # preserves it, review_compliance carries a pin cue. Gated like
                # scope_positioning: absent when no active letter pin exists.
                from applire.services.pin_reach import pinned_facts_positioning_entry

                _pin_entry = pinned_facts_positioning_entry(letter_pins)
                if _pin_entry is not None:
                    positioning_requested["pinned_facts"] = _pin_entry

                # Call LLM
                # #177 / ADR-051 §6 amended: feedforward body-word budget from the region
                # norm registry — the CV's guarantee shape, extended to letters. NO
                # component may hard-code a word/page number (ADR-051 §1); this is the
                # sole read of REGION_NORMS for the generation + condense path below.
                # ADR-104 family 1: the generation's facts (above) — the page norm of its
                # market and the word range (setting or norm); never REGION_NORMS here.
                norm = letter_facts
                provider = get_provider()
                # #271 Task 1: the SAME de-chromed JD excerpt the writer AND the
                # reviewer (grounding_source below) both see — never re-sliced
                # independently, so the two can never disagree about what the
                # JD says (applire.services.jd_excerpt module docstring).
                from applire.services.jd_excerpt import build_jd_excerpt
                from applire.services.untrusted_text import fence_inline
                jd_excerpt = build_jd_excerpt(job.raw_text)
                # #271 Tasks 2/3: the vault's strongest JD-relevant evidence,
                # selected independently of what cv_data's tailoring
                # condensation kept — so a fact present in the vault but
                # dropped by tailoring can still reach the letter.
                from applire.services.vault_evidence import (
                    render_vault_evidence_block,
                    select_vault_evidence,
                )
                from applire.services.profile.names import for_document
                from applire.services.profile.reconcile.stance import exclude_unconfirmed

                vault_evidence_block = render_vault_evidence_block(
                    select_vault_evidence(
                        keyword_ledger,
                        jd_excerpt,
                        # ADR-061 clause 3: unconfirmed vault content is not evidence.
                        for_document(exclude_unconfirmed(profile.profile_json), detected_language)
                        if profile else {},
                        # #271: the posting's own leadership-vs-hands-on weighting,
                        # extracted at analyse time. Drives rule 3's trigger, its
                        # sub-cap and the quote the writer positions against; None
                        # on a pre-migration-0056 row falls back to the legacy JD
                        # marker check inside the selector.
                        leadership_emphasis=getattr(job, "leadership_emphasis", None),
                    )
                )
                # ADR-094 clause L: v2's writer system prompt names the document
                # language first and asks only for the body + recipient; v1 gets
                # SYSTEM_PROMPT itself. #709/#716 letter half (RULING W1-2/W2-3):
                # the candidate's recorded alternate names as source material.
                from applire.services.letter_v2 import (
                    recorded_name_forms,
                    render_recorded_name_forms_block,
                    render_tool_durations_block,
                    tool_duration_facts,
                )

                writer_system = build_system_prompt(detected_language, pipeline=pipeline, rule_set=letter_rules)
                recorded_name_forms_block = (
                    render_recorded_name_forms_block(
                        recorded_name_forms(
                            for_document(profile.profile_json if profile else {}, detected_language)
                        ),
                        detected_language,
                    )
                    or None
                    if is_v2
                    else None
                )

                # R-3 (founder, 2026-11-04; WP3-1): per tool, the computed duration,
                # the positions it is counted from and whether the CV shows the tool
                # under them — the writer's, reviewer's and corrector's one duration
                # channel. v2 only; "" (no block) when no tool spans a year.
                # RULING W-2 (founder 2026-11-10): the candidate's own career figure
                # caps a computed tool span — one producer with the CV
                # (``prompt_view.own_career_ceiling``), read from the same view.
                from applire.services.prompt_view import own_career_ceiling

                _tool_profile = exclude_unconfirmed(profile.profile_json) if profile else {}
                tool_facts = (
                    tool_duration_facts(
                        _tool_profile,
                        tailored_cv,
                        priority=[
                            e.get("concept", "") for e in keyword_ledger or []
                            if isinstance(e, dict) and e.get("claimable")
                        ],
                        ceiling_years=own_career_ceiling(_tool_profile),
                    )
                    if is_v2
                    else []
                )
                tool_durations_block = (
                    render_tool_durations_block(tool_facts, detected_language) or None
                    if is_v2
                    else None
                )

                def _compose_v2(d: dict) -> dict:
                    return _compose_letter(
                        d,
                        profile_json=profile.profile_json if profile else {},
                        cv_data=cv_data,
                        profile=profile,
                        pre_gen=pre_gen,
                        language=detected_language,
                        pipeline="v2",
                    )

                user_prompt = build_cover_letter_prompt(
                    cv_data=cv_data,
                    jd_text=job.raw_text,
                    pre_gen_inputs=pre_gen,
                    detected_language=detected_language,
                    keyword_ledger=keyword_ledger,
                    role_title=job_role_title,
                    word_budget=norm.word_budget,
                    letter_pages=norm.letter_pages,
                    company_name=job_company_name,
                    gap_testimony=gap_testimony,
                    availability_testimony=availability_testimony,
                    stated_limits_block=stated_limits_block,
                    # RULING G-1: the gap ladder reaches the WRITER as its own block.
                    # `positioning_requested` is the review loop's `source` and never
                    # reaches this call, so the obligation would otherwise exist only
                    # from round 2 onwards — on the one call that decides whether the
                    # disclosure is ever drafted at all.
                    gap_ladder_block=gap_ladder_block,
                    employer_record=render_employer_record(employer_record, letter_rules) or None,
                    unaddressed_requirements_block=unaddressed_requirements_block,
                    vault_evidence_block=vault_evidence_block,
                    scope_positioning_block=scope_positioning_block,
                    pinned_facts_block=pinned_facts_block,
                    recorded_name_forms_block=recorded_name_forms_block,
                    tool_durations_block=tool_durations_block,
                    rule_set=letter_rules,
                )
                # Explicit budget to match CV generation (cv.py): a signed letter must
                # never close its JSON early under budget pressure (F-B, ADR-009 amendment).
                letter_data = await _prompt_context.aparse_json(
                    provider, "cover_letter:writer", user_prompt, system=writer_system, max_tokens=CV_GENERATION_MAX_TOKENS
                )
                if is_v2:
                    # ADR-094 clause L2: the code-owned fields (sender header from the
                    # vault, signature, date, sign-off, the recipient the user typed)
                    # are assembled BEFORE the first review round, so every reviewer
                    # reads the letter that ships.
                    letter_data = _compose_v2(letter_data)

                # ADR-040 §1 / US170 (JF-M-8.1): the letter is signed and sent, so it carries
                # the same two-tier truthfulness contract as the CV. Prevention tier — a grounding
                # reviewer audits the body for invented dates/employers/achievements before the
                # letter is shown. Source of truth = the grounded CV data + profile + the
                # candidate's OWN inputs (so user-stated facts are not false-flagged).
                from applire.services.profile.reconcile.stance import exclude_unconfirmed
                from applire.services.prompt_view import prompt_profile_view

                grounding_source = json.dumps(
                    {
                        "cv_data": cv_data,
                        # ADR-061 clause 3: an unconfirmed vault entry must not count as
                        # grounding for the reviewer — it cannot back a letter sentence.
                        # ADR-078 (#593): and the vault's BOOKKEEPING is not grounding at
                        # all — `grounding_source` is built once and handed to the reviewer
                        # and the corrector unchanged every round (§5.3.23), so every char
                        # of the audit trail was paid for on each of them.
                        # A-10 (ADR-078 amended 2026-10-23): every entry left is
                        # confirmed, so its `status: "confirmed"` says nothing — and
                        # the reviewer/corrector carried it into the letter as
                        # "Kubernetes is also a confirmed skill." Dropped here only.
                        "profile": (
                            prompt_profile_view(
                                # R-3: v2 reads durations from TOOL DURATIONS only.
                                for_document(
                                    exclude_unconfirmed(profile.profile_json), detected_language
                                ),
                                derived_spans="drop" if is_v2 else "hedge",
                                entry_status="drop_confirmed",
                                aims="label",  # ADV-2: the reviewer + corrector re-read this
                            )
                            if profile is not None
                            else {}
                        ),
                        "candidate_inputs": {
                            k: pre_gen.get(k)
                            for k in ("motivation", "salary", "availability")
                            if pre_gen.get(k)
                        },
                        # E048/US264 (ADR-057 amended 2026-07-24): the letter now engages the
                        # employer's own product/domain concretely (POSITIONING: COMPANY & DOMAIN
                        # ENGAGEMENT above), so the reviewer needs the SAME JD text the generator
                        # saw to judge whether a company/domain claim is grounded — an invented
                        # company fact must still fail review 4 (Oracle discipline unchanged).
                        # #271 Task 1: literally the SAME excerpt string the writer prompt above
                        # was built from (jd_excerpt) — never a second, independently-sliced copy.
                        # ADR-084 embedding point 14 (Form A, inline): this value is
                        # handed unchanged to the letter REVIEWER and the CORRECTOR on
                        # every round (prompts/review_cover_letter.py's
                        # `CANDIDATE SOURCE (source of truth)` block), so one marking
                        # here covers three prompts. Inline rather than block form
                        # because json.dumps(indent=2) escapes the framing's newlines.
                        "job_description": fence_inline(jd_excerpt),
                        # #255 (ADR-057 amended 2026-07-24): the SAME positioning inputs the
                        # writer received — see build above. Without this the reviewer/
                        # corrector cannot distinguish a REQUESTED, grounded domain reference /
                        # honest transfer argument from a forbidden candidate-competence claim,
                        # and cannot flag a requested block's absence either.
                        "positioning_requested": positioning_requested,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                # ADR-048 / US202: ledger to the reviewer for the forbidden-claim check.
                # GB-26 (2026-11-30): no coverage demand in any letter loop — a claimable
                # term the draft does not show is never a reviewer issue; the corrector
                # keeps the terms the draft shows (#306 retention block).
                from applire.services.keyword_ledger import (
                    coverage_corrector_prompt_fn,
                    render_ledger_reviewer_block,
                )
                ledger_block = render_ledger_reviewer_block(keyword_ledger, letter_rules)
                if ledger_block:
                    grounding_source = f"{grounding_source}\n\n{ledger_block}"
                # #321 (ADR-062 clause 2): the vault's own recorded job titles, as
                # FACTS — "this position is recorded as 'Produktionsleiter'". Run #8
                # delivered a letter naming the candidate "Bereichsverantwortlicher"
                # at that position, a noun lifted from the same position's ISO-9001
                # achievement line, so every coverage-based check passed it. Deciding
                # whether a sentence STATES a title is a judgement about prose and
                # stays with the model (no title-marker list exists anywhere).
                # This goes into the grounding SOURCE rather than a reviewer-only
                # wrapper (as FIGURE OWNERSHIP does) for two reasons: it does not
                # depend on the draft, and review_and_refine hands `source` to the
                # CORRECTOR as well — which is the call that has to restate the
                # title. Both letter loops below share this string, so the condense
                # pass carries it too. No new LLM call, no new pass (ADR-058 freeze
                # amended 2026-07-24: threading existing vault data into an existing
                # prompt is bugfix-grade).
                from applire.services.cover_letter_positioning import (
                    render_role_titles_block,
                    vault_role_titles,
                    with_cv_role_forms,
                )
                _vault_profile = profile.profile_json if profile else {}
                role_titles_block = render_role_titles_block(
                    # Ruling R-2: the CV's translated title is the same title.
                    with_cv_role_forms(vault_role_titles(_vault_profile), _vault_profile, tailored_cv),
                    letter_rules,
                )
                if role_titles_block:
                    grounding_source = f"{grounding_source}\n\n{role_titles_block}"
                if recorded_name_forms_block:
                    # v2 only (None on v1): the reviewer and the corrector read the
                    # same recorded forms the writer was given.
                    grounding_source = f"{grounding_source}\n\n{recorded_name_forms_block}"
                if tool_durations_block:
                    # R-3 (v2 only): the same duration fact the writer was given — the
                    # 11-04 durations entered in the review loop, not the first draft.
                    grounding_source = f"{grounding_source}\n\n{tool_durations_block}"
                # #270(c): compose (never replace) coverage_reviewer_prompt_fn with a
                # SECOND deterministic wrapper — each reviewer iteration also carries the JD
                # hard requirements the CURRENT draft has not addressed, recomputed fresh
                # every pass exactly like the verified-coverage check above. No new LLM pass,
                # no new loop. This wrapper used to also append cross-document conflict
                # findings derived from a negation-proximity matcher; ADR-062 deleted them
                # (the matcher read contrastive transfer arguments — "X nicht, doch Y" — as
                # denials, and the reviewer, told the flag was ground truth, could not
                # approve any draft). The cross-document rule is now stated once in the
                # reviewer prompt, which already holds both documents and the ledger.
                from applire.services.cross_document import (
                    stated_limit_adjudication_reviewer_prompt_fn,
                    unaddressed_requirements_reviewer_prompt_fn,
                )
                # ADR-076 clause 6 (#543): rank-gate the demand under the SAME
                # ADR-051 letter_body_word_budget the word-floor/ceiling wrappers
                # below already enforce (one owner, one ranking). This composed
                # closure is reused verbatim by the condense loop further down
                # (reviewer_prompt_fn=reviewer_prompt_fn), so the gate covers both
                # letter loops from this one wiring point — the loop run A's
                # evidence (SAP+Shopfloor -> 5S+Arbeitssicherheit -> ...
                # displacement churn) exhausted 5/5 on.
                # #272 Task 6 / #299 / #531 — see the per-wrapper comments inside
                # ``_wrap_reviewer``. ADR-076 clause 3 (#539): the five-wrapper
                # stack is built by ONE closure so the terminal round further down
                # carries the IDENTICAL deterministic checks over its composed
                # subject — two doors, one stack (the ADR-066 shape), and the
                # clause-6 rank-gating above covers every reviewer invocation of
                # this render from this one wiring point.
                from applire.services.cover_letter_positioning import (
                    body_word_count,
                    has_closing_paragraph,
                    body_words_reviewer_prompt_fn,
                    within_word_budget,
                    word_floor_reviewer_prompt_fn,
                )
                from applire.services.keyword_ledger import (
                    forbidden_presence_reviewer_prompt_fn,
                )

                # #703 (ADR-076 amended 2026-10-07): one record per delivery of what
                # each reviewer round's VERIFIED COVERAGE block demanded. Every letter
                # loop (drafting, condense, terminal, final floor) builds its reviewer
                # prompt through `_wrap_reviewer`, so this one wiring point sees every
                # round in order. A REPORT only — it never reaches a prompt (ADR-021
                # cl. 6); read once, at the audit below.
                from applire.services.terminal_review_outcome import (
                    DemandRecord,
                    with_repeated_demands,
                )

                demand_record = DemandRecord()

                def _wrap_reviewer(base_fn):
                    # GB-26 (2026-11-30): no VERIFIED COVERAGE wrapper — the
                    # demand (#122, its M5.4.2 bound and D-28 paragraph) is gone
                    # from every letter loop; `demand_record` stays empty.
                    fn = unaddressed_requirements_reviewer_prompt_fn(
                        base_fn,
                        keyword_ledger=keyword_ledger,
                    )
                    # #272 Task 6: a THIRD deterministic wrapper — each reviewer
                    # iteration also carries a WORD FLOOR check against the CURRENT
                    # draft's body (ADR-051 norm registry; a thin letter previously
                    # passed silently since only an upper bound existed). Composes
                    # on top of the two wrappers above exactly like they compose
                    # with each other — no new LLM call, no new loop.
                    # ADR-104 family 1 (SG-24): v2 has no floor demand — the reviewer
                    # states the range as a non-blocking point (its system wording) and
                    # reads the count from this per-round line. v1 keeps its copy.
                    if letter_rules is not None:
                        fn = body_words_reviewer_prompt_fn(fn)
                    else:
                        fn = word_floor_reviewer_prompt_fn(fn, word_floor=norm.word_floor)
                    # #299 (ADR-062 clause 2): a FOURTH deterministic wrapper — each
                    # reviewer iteration also carries the vault OWNERSHIP of every
                    # grounded figure in the CURRENT draft ("figure N appears in the
                    # vault only under X"). That is a data-structure lookup, a FACT;
                    # deciding which employer the sentence carrying it is ABOUT is a
                    # judgement about prose, and it now belongs to the reviewer —
                    # which can re-anchor or rewrite the claim, where the
                    # composition-site guard (the floor) can only delete the
                    # sentence. Same composition as the wrappers above: no new LLM
                    # call, no new pass, no new loop (ADR-058 freeze amended
                    # 2026-07-24 — threading existing vault data into an existing
                    # prompt is bugfix-grade).
                    fn = figure_ownership_reviewer_prompt_fn(
                        fn, profile.profile_json if profile else {}, rule_set=letter_rules
                    )
                    # #531 (ADR-021 amended 2026-08-13, clause 4): a FIFTH
                    # deterministic wrapper — which DO-NOT-CLAIM terms the CURRENT
                    # draft actually contains, by the shared presence predicate. The
                    # reviewer's forbidden-claim check is a usage-honesty judgement
                    # that silently presupposes a presence determination, and the
                    # prompt forbids the model from string-matching to answer it: in
                    # gate charter run 1, 2 of 3 DO-NOT-CLAIM findings named a term
                    # appearing nowhere in the graded draft. A prohibition is not a
                    # substitute for supplying the answer. Positive direction only —
                    # the fold is English-only, so a term the scan misses stays
                    # raisable, at the price of a quote.
                    fn = forbidden_presence_reviewer_prompt_fn(fn, keyword_ledger, letter_rules)
                    # #731 (2026-09-20 founder UAT): a SIXTH deterministic wrapper —
                    # the CLAIMABLE-side twin of the wrapper above. A denial of
                    # "vector databases" cannot floor a ledger row labelled "RAG
                    # methods" (no shared token), and must not: pairing a limit with
                    # a concept is a JUDGEMENT, and the matcher that tried it answered
                    # backwards on real data and was deleted (collect_stated_limits).
                    # So the row stays claimable, nothing deterministic names it, and
                    # the delivered letter claimed retrieval work the candidate had
                    # attributed to a colleague. Measured with the reviewer isolated
                    # on that draft, luna, n=5: the claim was demanded removed 0/5 —
                    # and still 0/5 after a check-1 bullet naming the case verbatim,
                    # because the DO-NOT-CLAIM PRESENCE block's "presence is not yours
                    # to determine" reads as settling the whole question. This block
                    # supplies the presence half so the judgement half can be asked at
                    # all — #531's own lesson, applied to the claimable side. Same
                    # composition as the five above: no new LLM call, no new pass, no
                    # new loop.
                    return stated_limit_adjudication_reviewer_prompt_fn(
                        fn,
                        keyword_ledger=keyword_ledger,
                        denied_concepts=denied_concepts,
                    )

                reviewer_prompt_fn = _wrap_reviewer(build_review_prompt)
                # Wave-6 follow-up (charter run #6, Task 2): prefer_if is a SECONDARY,
                # structural-only tie-break over drafts retain_if already accepts.
                # #420 (ADR-021 amended 2026-08-02): it is wired into the CONDENSE
                # loop ONLY. On the primary content loop the writer writes to the
                # feedforward budget and correctors ADD demanded content, so the
                # only draft satisfying the budget preference is structurally the
                # pre-review draft — run 14's settle substituted it, silently
                # discarding the attested scope fact and every reviewer-demanded
                # delivery of five rounds. Budget ownership: the feedforward word
                # budget in the writer prompt, the page-gated condense pass below,
                # and the LETTER_OVER_BUDGET line for an over-budget primary settle.
                def _within_budget(draft: dict) -> bool:
                    return within_word_budget(draft, norm.word_budget)

                # #306 (b): the retain_if/prefer_if substitution must not be
                # evidence-blind — charter run #7 case 2 substituted an earlier
                # round's draft that satisfied BOTH structural predicates but had
                # silently dropped the case's OEE arc (61 % -> 73 %). load_bearing_fn
                # is the SAME keyword_ledger already routed to the reviewer prompt
                # above (coverage_reviewer_prompt_fn) — see services/load_bearing.py
                # for the shared "load-bearing claim" definition.
                load_bearing_fn = load_bearing_fn_from_ledger(keyword_ledger)

                # #306: the CORRECTOR half of the coverage scan. Every round the
                # loop already computes verified_missing_claimable and hands it to
                # the REVIEWER (coverage_reviewer_prompt_fn above); the writer that
                # can act on it was never told the other half — which terms the
                # draft it is patching already holds. So a corrector rewrite of one
                # flagged sentence silently deleted grounded, coverage-bearing
                # content in it, and the loop spent the next rounds re-demanding
                # what an earlier draft already had (2026-08-06 chain=cover_letter:
                # round 1 {Shopfloor-Management, Deutsch, SAP MM, Englisch} →
                # round 2 {Deutsch, Englisch} → round 3 {SMED, KVP}, neither ever
                # demanded before and both present in drafts 0 AND 1 — exhausted
                # 5/5). Same instrument, same ledger, no new LLM call and no new
                # pass (ADR-058 freeze); literal presence is a FACT (ADR-062
                # clause 1) and the block states the SAME grounding-outranks-
                # coverage precedence the reviewer block does (ADR-062 clause 4).
                _ledger_corrector_prompt_fn = coverage_corrector_prompt_fn(
                    build_retry_prompt, keyword_ledger, letter_rules
                )

                # ADR-076 amended 2026-08-29 (3-L1, #547 residual): the DRAFTING
                # mount's RENDER MEASURE wrapper — a per-round, code-computed
                # FACT (body words vs the region budget) appended AFTER the
                # coverage-retention block above, wired the SAME way
                # (per-round facts live in the wrapper, never in the constant
                # ``source`` — ADR-021 2026-08-13). No render exists yet at
                # this mount, so page_count=None; the ceiling is the word
                # budget alone. This SAME corrector_prompt_fn is handed to
                # _terminal_review_letter below, which wraps it ONCE MORE with
                # the real page measure for the terminal mount — replay
                # evidence (record 39, gpt-5.6-luna n=5+5): the block alone
                # roughly halves post-condense growth but does not stop it; a
                # prompt block commands, it cannot enforce (3-L2 is the
                # enforcement half, see _terminal_review_letter's tail).
                def corrector_prompt_fn(
                    previous_draft: dict, feedback: str, source: str
                ) -> str:
                    prompt = _ledger_corrector_prompt_fn(previous_draft, feedback, source)
                    block = render_measure_block(
                        word_count=body_word_count(previous_draft),
                        word_budget=norm.word_budget,
                        page_count=None,
                        letter_pages=norm.letter_pages,
                        rule_set=letter_rules,
                    )
                    if is_v2:
                        from applire.services.letter_v2 import language_name

                        _name = language_name(detected_language)
                        from applire.prompts.cover_letter import V2_CLOSING_RULE

                        from applire.rules import block_text as _block_text

                        _doc_lang = _block_text("language.document", "block:document_language",
                                                rule_set=letter_rules, kind="letter",
                                                values={"name": _name})
                        block = (
                            f"{block}\n\n{_doc_lang}\n\n"
                            f"CLOSING: {V2_CLOSING_RULE}"
                        )
                    return f"{prompt}\n\n{block}"

                # ADR-094 clause L4: the v2 corrector-side signal (language, format,
                # figure ownership, invented limit), on the composed draft.
                v2_signal_fn = (
                    _v2_checks_fn(
                        _compose_v2,
                        profile_json=profile.profile_json if profile else {},
                        keyword_ledger=keyword_ledger,
                        denied_concepts=denied_concepts,
                        language=detected_language,
                        availability_given=availability_given,
                        named_gaps=named_concepts,
                        # ADV-1: the posting + this application's inputs.
                        sources_text=_letter_duration_sources(pre_gen, jd_excerpt),
                        rule_set=letter_rules,
                    )
                    if is_v2
                    else None
                )

                letter_data = await review_and_refine(
                    source=grounding_source,
                    draft=letter_data,
                    generator_prompt_fn=corrector_prompt_fn,
                    generator_system=letter_loop_prompts(is_v2, letter_rules)[2],
                    reviewer_prompt_fn=reviewer_prompt_fn,
                    reviewer_system=letter_loop_prompts(is_v2, letter_rules)[0],
                    provider=provider,
                    max_retries=LLM_REVIEW_MAX_RETRIES,
                    chain_id="cover_letter",
                    # ADR-104 cl. 5(e): an advice entry's tagged point never opens a round.
                    advice_tags=letter_rules.advice_tags() if letter_rules is not None else (),
                    draft_shape_ok=letter_shape_ok,
                    # M5.4.2 (2) (founder, 2026-09-11): the CORRECTOR gets the
                    # writer's own budget. `review_and_refine`'s default is
                    # 4,096 tokens while the letter WRITER above runs at
                    # CV_GENERATION_MAX_TOKENS (16,384) — so every round of the
                    # loop asked a model to re-emit a whole letter, plus the
                    # unchanged paragraphs it must carry forward, into a quarter
                    # of the room the first draft had. A `finish=length` there
                    # is not a shorter letter, it is a truncated JSON object and
                    # a lost round. One number, three call sites, same document.
                    generator_max_tokens=CV_GENERATION_MAX_TOKENS,
                    # #272 Task 3: the ADR-021 loop has no no-regression invariant — a
                    # reviewer mistake (RC-C/RC-E) can erode content a prior round had
                    # right (RC-D: the real closing paragraph, eroded to a bare stub).
                    # retain_if is opt-in and structural-only (never a quality score);
                    # when the settled draft fails it, an earlier round's draft that
                    # passed is substituted instead — no new LLM call.
                    # ADR-094 clause L (ruling W2-1, B6): v2 selects no draft by code —
                    # a missing closing paragraph is a finding (v2_signal_fn) instead.
                    retain_if=None if is_v2 else has_closing_paragraph,
                    load_bearing_fn=None if is_v2 else load_bearing_fn,
                    # ADR-094 L4: v2 findings through W1's checks_fn (a blocking
                    # finding opens a round even after an approval).
                    checks_fn=v2_signal_fn,
                )

                # ADR-099 cl. 6 (UAT-2 fix round, WP-B): the letter's TRUTH round —
                # the CV's attribution round, which the letter never had, widened to
                # the unbacked family. ONE corrector call on the settled draft, the
                # loop's own corrector prompt; its audit is the delivered report's
                # instrument (``_letter_truth_audit``). Never a gate; what it could
                # not fix is class-A residue on the delivered report.
                truth_round = None
                try:
                    from applire.services.attribution_round import run_truth_round

                    truth_round = await run_truth_round(
                        letter_data,
                        report=await _letter_truth_audit(
                            profile.profile_json if profile else {},
                            letter_data,
                            form_inputs=pre_gen or None,
                            document_language=detected_language,
                            keyword_ledger=keyword_ledger,
                            # SG-20: the job context (None before migration 0096)
                            job_context=getattr(job, "job_context", None),
                        ),
                        profile_json=profile.profile_json if profile else {},
                        source_material=grounding_source,
                        provider=provider,
                        system=letter_loop_prompts(is_v2, letter_rules)[2],
                        document="cover_letter",
                        prompt_fn=corrector_prompt_fn,
                    )
                    if truth_round.applied and letter_shape_ok(truth_round.draft):
                        letter_data = truth_round.draft
                    elif truth_round.applied:
                        logger.warning("TRUTH_ROUND (letter): corrected draft failed the shape check — kept the settled draft")
                        truth_round.applied, truth_round.removed = False, []
                except Exception as _exc:
                    logger.error(
                        "ADR-099 letter truth round failed for %s — skipped; generation "
                        "continues with the settled draft (%s)", cl_id, type(_exc).__name__,
                    )
                    clog.debug(
                        "ADR-099 letter truth round failed for %s — skipped; generation "
                        "continues with the settled draft", cl_id, exc_info=True,
                    )

                # #420 (ADR-021 amended 2026-08-02): with prefer_if gone from this
                # loop, an over-budget settle that never trips the page gate below
                # ships wordy — recorded, never resolved by reverting content.
                _settled_word_count = body_word_count(letter_data)
                if _settled_word_count > norm.word_budget:
                    log_letter_over_budget(
                        "cover_letter", _settled_word_count, norm.word_budget
                    )

                # ADR-076 clause 3 (#539): ONE composition site. The seven
                # deterministic guards that used to run here inline — and AGAIN,
                # duplicated verbatim after the condense rewrite (#189's and #307's
                # individually-retrofitted twins) — are extracted into
                # ``_compose_letter`` (a pure function), so the terminal review
                # below closes over the COMPOSED letter and every re-entry is
                # re-composed identically. Pass order and mechanisms are
                # byte-identical to the pre-#539 inline sequence; the duplicated
                # tail is gone because the topology no longer needs it — not
                # because the code was deduplicated.
                _pre_compose = letter_data
                letter_data = _compose_letter(
                    letter_data,
                    profile_json=profile.profile_json if profile else {},
                    cv_data=cv_data,
                    profile=profile,
                    pre_gen=pre_gen,
                    language=detected_language,
                    pipeline=pipeline,
                )
                # ADR-077 clause 2 / SF-PIN.6: a truth floor inside the compose
                # tail (letter_figure_guard et al.) that deletes a pin carrier is
                # correct by hierarchy (truth > pin) — and never silent: the flip
                # is recorded and lands on the report as removed_by_truth_floor.
                pin_floor_hits: set[str] = set()
                if letter_pins:
                    from applire.services.pin_reach import letter_pin_present_in_dict

                    pin_floor_hits = {
                        pn.pin_id
                        for pn in letter_pins
                        if letter_pin_present_in_dict(pn, _pre_compose)
                        and not letter_pin_present_in_dict(pn, letter_data)
                    }

                # Persist + render + measure. E037 PQ #2 (ATS "not available" race):
                # the ATS audit must be persisted BEFORE status flips to 'ready' —
                # status stays 'generating' through every intermediate commit of
                # this pipeline (including the terminal loop's re-compositions), so
                # none of them is observable as done. The render is fail-open: a
                # measurement error must never fail generation (HTML preview still
                # works; PDF download fails gracefully).
                pdf_bytes, measured = await _persist_and_measure(cl, db, letter_data, norm)

                # TERMINAL REVIEW (ADR-076 clause 3, #539; amended 2026-08-29 for
                # the #547 residual): the terminal verdict is rendered over the
                # COMPOSED letter with the real render measure (pages + body
                # words). The bounded pre-verdict condense rewrite (#177 /
                # ADR-051 §6: letters have no bullet model, so condense is a
                # scoped LLM rewrite) RE-ENTERS this same review inside the
                # shared retry budget — the retired ``cover_letter_condense``
                # chain ran as its own 5-round loop with its own verbatim copy of
                # the guard tail (5/5 exhaustion measured on three runs; #525's
                # welded coverage re-insert lived in exactly that seam).
                # LLM_REVIEW_MAX_RETRIES=0 disables the terminal round with the
                # rest of the review layer. Since 2026-08-29, ``_terminal_review_
                # letter`` also runs the FINAL length floor (3-L2) in its own
                # POST-LOOP tail, on this FIRST invocation only (``final_floor``
                # defaults True here; the re-entry call site below passes
                # ``final_floor=False``) — bounds per delivery: <= 2 condenses
                # total (ADR-051 §6 amended), <= 5 terminal ``review_and_refine``
                # invocations (was <= 4), exactly <= 1 final-floor step.
                _reviews_enabled = (
                    LLM_REVIEW_MAX_RETRIES > 0 and LETTER_TERMINAL_REVIEW_MAX_RETRIES > 0
                )
                # ADR-099 cl. 8 (UAT-2 fix round, WP-B): the outcome critic runs HERE,
                # once, before the terminal review; a numeric inconsistency between
                # the letter and the CV rides the terminal rounds as an advisory
                # finding for the corrector (aligned to the profile). The post-commit
                # run is dropped on this path (``critic=False`` below).
                _critic_adv = await _in_loop_letter_critic(cl, db, letter_data)
                if is_v2 and _critic_adv:
                    from applire.services.letter_v2 import combine_signal_fns as _combine

                    v2_signal_fn = _combine(
                        v2_signal_fn,
                        _letter_critic_fn(_critic_adv, tool_facts, detected_language),
                    )
                tr = await _terminal_review_letter(
                    cl, db,
                    draft=letter_data,
                    grounding_source=grounding_source,
                    provider=provider,
                    corrector_prompt_fn=corrector_prompt_fn,
                    wrap_reviewer=_wrap_reviewer,
                    norm=norm,
                    profile=profile,
                    cv_data=cv_data,
                    pre_gen=pre_gen,
                    language=detected_language,
                    load_bearing_fn=load_bearing_fn,
                    within_budget_fn=_within_budget,
                    retain_if_fn=has_closing_paragraph,
                    pdf_bytes=pdf_bytes,
                    measured=measured,
                    reviews_enabled=_reviews_enabled,
                    pins=letter_pins,
                    # #664 / ADR-075 amended 2026-09-11: the two facts the
                    # grounding catch needs — this job's ledger and the
                    # candidate's own persisted denials.
                    keyword_ledger=keyword_ledger,
                    denied_concepts=denied_concepts,
                    named_gaps=named_concepts,
                    # ADR-094 clause L (ruling W2-1, B3): v2 has no post-loop
                    # final length floor — enforced inside, from ``pipeline``.
                    pipeline=pipeline,
                    v2_signal_fn=v2_signal_fn,
                    availability_given=availability_given,
                    duration_sources=_letter_duration_sources(pre_gen, jd_excerpt),
                    rule_set=letter_rules,
                )
                pin_floor_hits |= tr.pin_floor_hits
                letter_data = tr.draft
                pdf_bytes, measured = tr.pdf_bytes, tr.measured
                terminal_rounds = tr.rounds
                reentry_exhausted = tr.reentry_exhausted
                condense_used = tr.condense_used
                # DH-1b: the open findings' class — one separate call, only when the
                # review left blocking issues (services/point_class).
                from applire.services.point_class import classify_open_points

                terminal_outcome = await classify_open_points(tr.outcome, document=tr.draft, provider=provider, profile=profile.profile_json if profile else None)

                # Wave-6 follow-up (charter run #6, Task 3), carried over: the
                # condense rewrite is bounded and retain_if never sacrifices the
                # closing to hit the budget — so the letter CAN still ship over
                # budget (with a genuine closing). That stays countable after the
                # fact, now under the terminal chain's name (the
                # ``cover_letter_condense`` vocabulary is retired with the chain —
                # watch-item counters must read the new chain id).
                if condense_used and measured.word_count > norm.word_budget:
                    log_letter_over_budget(
                        "letter_terminal_review",
                        measured.word_count,
                        norm.word_budget,
                    )

                # SUBJECT-IDENTITY gate (#539 evidence layer 1 — the letter mount
                # of #538's instrument): the content the terminal verdict covered
                # must BE the delivered content. The audit below is measurement-only
                # by contract; a mismatch means a write happened after the terminal
                # verdict — the change re-enters review (clause 3), bounded, then
                # ships loudly (never a gate).
                verdict_hash = subject_hash(cl.letter_data)
                reentered = 0
                # Sorbet invite gate WP-L (GARH, founder ruling 2026-11-17): a letter
                # whose DELIVERED audit still sets stop_and_fix gets ONE more author
                # round over those findings (the truth round's corrector, fed the
                # delivered report), then the terminal reviewer reviews the change and
                # the audit runs again. What is still open after that goes to the
                # person (``LETTER_HELD`` below).
                hold_round_spent = False
                while True:
                    # ADR-039 — persist the ATS audit (commits while status is still
                    # 'generating'). An audit failure is non-fatal: it leaves
                    # ats_report NULL and we still flip ready.
                    await _update_ats_report_letter(
                        cl, db, pdf=pdf_bytes, critic=False,
                        pins=letter_pins, truth_floor_hits=pin_floor_hits,
                        # #703: the delivery's repeated demands, measured against
                        # the letter this audit reads.
                        terminal_review=with_repeated_demands(
                            _with_unreviewed_delta(terminal_outcome, cl),
                            demand_record, cl.letter_data,
                        ),
                    )
                    delivered_hash = subject_hash(cl.letter_data)
                    match = delivered_hash == verdict_hash
                    _log_subject_identity_letter(
                        cl_id=cl.id,
                        verdict_hash=verdict_hash,
                        delivered_hash=delivered_hash,
                        match=match,
                        terminal_rounds=terminal_rounds,
                        reentered=reentered,
                        reentry_exhausted=reentry_exhausted,
                    )
                    if match or reentered >= LETTER_TERMINAL_REENTRY_MAX:
                        if hold_round_spent or not _letter_stop_and_fix(cl):
                            break
                        hold_round_spent = True
                        hold = await _letter_hold_round(
                            cl,
                            profile_json=profile.profile_json if profile else {},
                            grounding_source=grounding_source,
                            provider=provider,
                            system=letter_loop_prompts(is_v2, letter_rules)[2],
                            corrector_prompt_fn=corrector_prompt_fn,
                        )
                        if hold is None:
                            break
                        truth_round = _merge_truth_rounds(truth_round, hold)
                        # The author's corrected draft is a raw draft like every other
                        # re-entry: it goes through the one composition site, so the
                        # code-owned date line, sign-off and sender fields (which the
                        # model never writes) are set on the letter that is persisted.
                        cl.letter_data = _compose_letter(
                            hold.draft,
                            profile_json=profile.profile_json if profile else {},
                            cv_data=cv_data,
                            profile=profile,
                            pre_gen=pre_gen,
                            language=detected_language,
                            pipeline=pipeline,
                        )
                    else:
                        reentered += 1
                    # Re-render + re-measure the mutated content, then re-enter the
                    # terminal review over it (the subject cache seeds from the
                    # record, so the reviewer sees the CHANGE — it is not silently
                    # reverted).
                    pdf_bytes, measured = await _persist_and_measure(
                        cl, db, cl.letter_data, norm
                    )
                    tr = await _terminal_review_letter(
                        cl, db,
                        draft=cl.letter_data,
                        grounding_source=grounding_source,
                        provider=provider,
                        corrector_prompt_fn=corrector_prompt_fn,
                        wrap_reviewer=_wrap_reviewer,
                        norm=norm,
                        profile=profile,
                        cv_data=cv_data,
                        pre_gen=pre_gen,
                        language=detected_language,
                        load_bearing_fn=load_bearing_fn,
                        within_budget_fn=_within_budget,
                        retain_if_fn=has_closing_paragraph,
                        pdf_bytes=pdf_bytes,
                        measured=measured,
                        reviews_enabled=_reviews_enabled,
                        # ADR-051 §6: the ONE bounded condense is a per-DELIVERY
                        # budget — a re-entry must not mint a second rewrite.
                        condense_spent=condense_used,
                        # ADR-076 amended 2026-08-29 (3-L2, #547 residual): the
                        # final length floor cannot fire on the identity
                        # re-entry path — condense_spent=True already blocks its
                        # OWN pre-verdict condense head, and final_floor=False
                        # blocks the post-loop floor tail too, so a still-over-
                        # norm re-entry stays an accepted, logged residual
                        # rather than minting a THIRD condense generation.
                        final_floor=False,
                        keyword_ledger=keyword_ledger,
                        denied_concepts=denied_concepts,
                        named_gaps=named_concepts,
                        # writer collector #601: the re-entry used to pass no
                        # pins= and to drop its own pin_floor_hits, so a pin whose
                        # carrier the compose tail deleted DURING a re-entry was
                        # removed correctly by hierarchy (truth > pin) and never
                        # reported — the one thing ADR-077 clause 2 / SF-PIN.6
                        # forbid. Same pin set as the first invocation: a re-entry
                        # reviews the same document contract.
                        pins=letter_pins,
                        pipeline=pipeline,
                        v2_signal_fn=v2_signal_fn,
                        availability_given=availability_given,
                        duration_sources=_letter_duration_sources(pre_gen, jd_excerpt),
                        rule_set=letter_rules,
                    )
                    pdf_bytes, measured = tr.pdf_bytes, tr.measured
                    # Fold, never replace — the report call at the TOP of this loop
                    # persists the accumulated set on the next iteration.
                    pin_floor_hits |= tr.pin_floor_hits
                    terminal_rounds += tr.rounds
                    reentry_exhausted = reentry_exhausted or tr.reentry_exhausted
                    condense_used = condense_used or tr.condense_used
                    # Fold, never replace (#563 D) — see LetterTerminalReviewResult.outcome.
                    from applire.services.point_class import classify_open_points

                    _classified = await classify_open_points(tr.outcome, document=tr.draft, provider=provider, profile=profile.profile_json if profile else None)
                    # G-2: the re-entry's verdict on the letter that ships supersedes the
                    # first invocation's (the CV's fold, ``TerminalReviewOutcome.after``);
                    # without one, the worse of the two is kept as before.
                    terminal_outcome = (
                        _classified.after(terminal_outcome)
                        if _classified is not None
                        else terminal_outcome
                    )
                    verdict_hash = subject_hash(cl.letter_data)

                # Sorbet invite gate WP-L: the loop ran out with group-1 findings
                # open — the person is asked (what they see: ruling L-1).
                if _letter_stop_and_fix(cl):
                    logger.warning(
                        "LETTER_HELD cl=%s: stop_and_fix after the GARH round "
                        "(hold_round=%s) — the open findings go to the person",
                        cl.id, hold_round_spent,
                    )
                # #786 (WP-T): the degraded review steps ride the ready-commit.
                cl.review_degradation = degradation.as_json()
                # ADR-099 cl. 4(d)/5 (WP-B): the delivery state rides the report.
                from applire.services.finding_registry import delivered_report

                cl.ats_report = delivered_report(
                    cl.ats_report,
                    review_degradation=cl.review_degradation,
                    truthfulness=cl.truthfulness_report,
                    delivered_data=cl.letter_data or {},
                    truth_round=truth_round,
                    pins=letter_pins,
                )
                # Now flip to 'ready' — the report is already committed, so the frontend's
                # single fetch always sees it.
                cl.status = CoverLetterStatus.ready.value
                await db.commit()

            except Exception as exc:
                logger.error("Cover letter generation failed for %s: %s", cl_id, type(exc).__name__)
                clog.debug("Cover letter generation failed for %s: %s", cl_id, exc, exc_info=True)
                # adv/plans R5-2: the render's own transaction may hold this row
                # (a flushed, uncommitted change); let go of it first, or the
                # failure write below waits on it for good.
                try:
                    await db.rollback()
                except Exception:  # noqa: BLE001 — a broken connection holds no lock
                    logger.debug("rollback before the failure write of %s failed", cl_id, exc_info=True)
                async with AsyncSessionLocal() as err_db:
                    err_cl = await owned_row(
                        err_db, GeneratedCoverLetter, cl_id, user_id, live=False
                    )
                    if err_cl is not None:
                        err_cl.status = CoverLetterStatus.failed.value
                        # 788:134 / MD7-5 (Hazelnut build 7, WP-O): the classified
                        # sentence, never the provider's raw text (that stays in
                        # the logger.exception line above); the status door reads
                        # the stable error_code back from it.
                        from applire.services.generation_errors import letter_failure_message

                        err_cl.error_message = letter_failure_message(exc)
                        await err_db.commit()


# ---------------------------------------------------------------------------
# ADR-076 clause 3 (#539): the single composition site + the terminal review
# (letter twin of services/cv.py's #538 machinery — deliberately a twin, not a
# shared generalisation: the shared loop implementation is review_and_refine
# itself (ADR-066); the two mounts differ in measure semantics (pages vs
# pages+words), condense mechanism (deterministic SIGNAL-fated cuts vs a
# bounded LLM rewrite that itself needs review) and persistence (autoflush
# HTML render vs commit+PDF), so a parameterised double-hull would BE the
# second loop implementation, not its avoidance — deviation flagged in the
# ADR-076 migration note.)
# ---------------------------------------------------------------------------


def _compose_letter(
    letter_data: dict,
    *,
    profile_json: dict,
    cv_data: dict,
    profile,
    pre_gen: dict,
    language: str,
    today: date | None = None,
    pipeline: str = "v1",
) -> dict:
    """ADR-076 clause 3 (#539): the letter's ENTIRE deterministic tail as one
    pure, re-runnable function — the EIGHT guards, in the exact pre-#539 inline
    order plus the #564 Anrede floor. Extracted verbatim so the terminal review
    closes over the COMPOSED letter and any re-entry (a condense rewrite, a
    terminal corrector change, a detected post-verdict mutation) is re-composed
    identically. Reordering, never rerouting: no guard changes mechanism or pen
    here, and the duplicated post-condense copy (#189/#307's retrofitted twins
    at the old ~:1345–:1360) is gone because the topology no longer needs it.

    #564: ``_inject_salutation`` is chrome exactly like the date stamp
    (``_inject_letter_date``) and the sign-off label
    (``_normalize_signature_closing``) below — a deterministic, always-correct
    floor value the system supplies when the writer's own content is silent,
    never a judgement call about what the letter should say. Placed
    immediately before ``_split_inline_salutation`` (inject, then split) so an
    author-supplied INLINE Anrede — which ``_has_salutation`` already
    recognises — is left untouched for that guard, and only a genuinely
    missing salutation is filled first.

    Per-pass fates stay with the #540 dispositioning table (canonical per
    ADR-076 amendment 3). When a pass migrates, it leaves this function.

    ``pipeline="v2"`` (ADR-094 clause L, US363 ruling W2-1, 2026-10-16): only the
    CODE-OWNED FIELDS are set — the recipient the user typed, the date, the
    sign-off label, and the sender header + signature name from the vault. No
    step touches a sentence the model wrote: the figure floor, the outcome
    reframe, the salutation inject/split and the sign-off drop become findings
    (:func:`_letter_v2_findings`) or are deleted. v1 is unchanged.
    """
    from applire.utils.stray_glyphs import strip_stray_glyphs

    v1 = pipeline != "v2"
    # Sorbet WP-Q3 (#835:277): the CV's twin — a tokenizer artefact (U+FFFC)
    # never reaches the composed letter.
    letter_data = strip_stray_glyphs(letter_data)
    if not v1 and not isinstance(letter_data.get("recipient"), dict):
        # v2 bench, 2026-10-16 (luna, controlling_emma_de.cross_de2en run 1): a
        # terminal corrector returned ``"recipient": "recipient"`` and the date
        # stamp below raised on the string, failing the generation. The recipient
        # block is assembled by code from the user's input / the posting (the
        # override step), so a malformed one is replaced by an empty block for
        # that step to fill — a shape repair, no prose involved. (v1 keeps its
        # behaviour; the same crash there is a Letter collector line.)
        letter_data = {**letter_data, "recipient": {}}
    if not v1:
        letter_data = _v2_coerce_paragraphs(letter_data)
    # #254 — deterministic figure-attribution guard, run on the settled output
    # of a review/corrector loop (never mid-loop): the ADR-021 corrector sees
    # the whole profile and can mint a figure borrowed from an unrelated
    # role/story. Belt and suspenders with the Oracle's post-hoc detection —
    # this is the generation-path prevention half. (v2: a finding, W2-2.)
    if v1:
        letter_data = guard_letter_figures(letter_data, profile_json)
    # #261 (run-4 blind hiring-panel finding): the letter-side twin of the CV's
    # outcome-preference guard — surface a measured result over a bare
    # target/projection for the same, unambiguously-named initiative.
    # (v2: deleted, W2-1 A2 — 0 of 102 baseline letters changed.)
    if v1:
        letter_data = guard_letter_outcome_preference(letter_data, profile_json, language)
    # F3 (blind PQ blocker): the recipient the user typed in the generate
    # dialog is overlaid deterministically AFTER the LLM/review step — user
    # input always wins (AC #2).
    letter_data = _apply_recipient_overrides(letter_data, pre_gen)
    # The letter date is system-injected — the model never sets it (the prior
    # date-hallucination fix, 2026-06-10).
    # ADR-094 cl. L2 amended (Hazelnut build 3): the v2 date line carries the
    # sender's recorded place — the vault's own location, never invented. v1 keeps
    # the bare date (location=None).
    from applire.services.letter_v2 import sender_location

    letter_data = _inject_letter_date(
        letter_data, language, today,
        location=None if v1 else (sender_location(profile_json, cv_data) or ""),
    )
    # #189: the sign-off is chrome — language-routed label + sender-name
    # backfill from the candidate's real name, so the letter is never unsigned.
    letter_data = _normalize_signature_closing(letter_data, language)
    if not v1:
        # ADR-094 clause L2 / W2-1 A10: the sender header and signature name are
        # the vault's own record — the model is not asked for them.
        from applire.services.letter_v2 import apply_code_owned_fields

        letter_data = apply_code_owned_fields(
            letter_data, profile_json=profile_json, cv_data=cv_data
        )
    letter_data = _backfill_sender_name(letter_data, cv_data, profile)
    # #564: the #224 floor was scoped to the agent door only — the pipeline's
    # writer can omit the Anrede entirely (2026-08-28 run: it did, on every
    # drafting and terminal round), and nothing downstream ever supplied one.
    # Run BEFORE the #307 split so an author-supplied INLINE Anrede (which
    # _has_salutation already recognises) is left for that guard untouched,
    # and only a genuinely missing salutation is filled. This is the single
    # composition site every recomposition (condense, terminal corrector,
    # subject-identity re-entry) runs through, so the floor runs AFTER the
    # last corrector/condense and BEFORE persist/render by construction — the
    # #547 class ("a control outrun by a later stage of the same pipeline")
    # cannot occur here, because a later stage re-enters this SAME function
    # rather than bypassing it.
    # (v2: A7/A8/A9 are findings — ``_letter_format_findings`` — W2-1.)
    if v1:
        letter_data = _inject_salutation(letter_data, language)
    # #307: the Anrede gets its own paragraph — the writer runs it into the
    # opening sentence, the DACH letter's most visible formal defect.
    if v1:
        letter_data = _split_inline_salutation(letter_data)
    # Ruling K-2: the other end — a sign-off the writer repeated as the body's
    # last paragraph goes; the template prints `signature.closing` itself.
    if v1:
        letter_data = _drop_trailing_signoff(letter_data)
    return letter_data


# ---------------------------------------------------------------------------
# ADR-094 clause L (US363 rulings W2-1 / W2-2, 2026-10-16): the v2 letter's
# deterministic CHECKS. Every step v1 runs as a rewrite becomes a finding here —
# computed on the composed draft, handed to the reviewer as a fact block and to
# the corrector as blocking issues (ADR-076 clause 5's transport), and named on
# the delivered letter's report when the loop could not resolve it. None of
# them changes a word.
# ---------------------------------------------------------------------------

#: Per-round cap per finding family on the corrector side — an unbounded
#: deterministic demand is exhaustion fuel (``limit_signal_issues_fn``'s cap).
_V2_FINDINGS_PER_FAMILY = 2


@dataclass(frozen=True)
class LetterFinding:
    """One v2 deterministic finding: ``family`` names the retired v1 step."""

    family: str  # salutation | signoff | closing | figure | limit | names | duration
    text: str
    #: R2-5 (build 4): the names the finding is about — data for the review card.
    subjects: tuple[str, ...] = ()


def _v2_coerce_paragraphs(letter_data: dict) -> dict:
    """v2 shape repair (W3-3 re-measure, 2026-10-17, ministral
    it_backend_daniel.mixed_en run 0): a terminal corrector returned two body
    paragraphs as JSON objects, and the generation failed on ``.split``. A body
    paragraph is a string by schema; an object or list carrying the model's own
    text is flattened to that text (its string values, in order) — no word is
    added or removed — and an empty one is dropped. (v1 keeps its behaviour; the
    same crash there is a Letter collector line.)"""
    body = letter_data.get("body")
    paragraphs = body.get("paragraphs") if isinstance(body, dict) else None
    if not isinstance(paragraphs, list) or all(isinstance(p, str) for p in paragraphs):
        return letter_data

    def _text(v) -> str:
        if isinstance(v, str):
            return v.strip()
        if isinstance(v, dict):
            return " ".join(t for t in (_text(x) for x in v.values()) if t)
        if isinstance(v, (list, tuple)):
            return " ".join(t for t in (_text(x) for x in v) if t)
        return ""

    fixed = [t for t in (_text(p) for p in paragraphs) if t]
    return {**letter_data, "body": {**body, "paragraphs": fixed}}


def _letter_format_findings(letter_data: dict) -> list[LetterFinding]:
    """Salutation present and alone (A7/A8), no repeated sign-off (A9), a
    genuine closing paragraph (B6). The same predicates v1 acts on."""
    from applire.services.cover_letter_positioning import has_closing_paragraph

    out: list[LetterFinding] = []
    body = letter_data.get("body") if isinstance(letter_data, dict) else None
    paragraphs = body.get("paragraphs") if isinstance(body, dict) else None
    paragraphs = paragraphs if isinstance(paragraphs, list) else []
    if not _has_salutation(letter_data):
        out.append(LetterFinding(
            "salutation",
            "The letter has no salutation (Anrede): the first body paragraph must be the "
            "salutation alone, ending with a comma.",
        ))
    else:
        inline = _inline_salutation(paragraphs)
        if inline is not None:
            out.append(LetterFinding(
                "salutation",
                f'The salutation runs into the opening sentence: put "{inline[1]}" alone in '
                "the first paragraph and start the opening sentence in the next one.",
            ))
    signoff = _trailing_signoff(letter_data)
    if signoff is not None:
        kept, drop = signoff
        out.append(LetterFinding(
            "signoff",
            "The last body paragraph repeats the sign-off ("
            + " / ".join(f'"{p}"' for p in kept[-drop:])
            + "); the letter template prints the sign-off and the name itself — remove it "
            "from the body.",
        ))
    # The closing is read on the body WITHOUT a repeated sign-off: "Kind regards" /
    # the name as the last paragraphs is the sign-off finding above, not also a
    # missing closing (one defect, one finding).
    closing_subject = (
        {"body": {"paragraphs": signoff[0][: -signoff[1]]}} if signoff is not None else letter_data
    )
    if paragraphs and not has_closing_paragraph(closing_subject):
        out.append(LetterFinding(
            "closing",
            "The letter does not end with a genuine closing paragraph (interest in the role "
            "and an invitation to talk); the last paragraph must be one.",
        ))
    return out


# ---------------------------------------------------------------------------
# 784:71 (E-12 walk, founder 2026-10-22): the structural check on the terminal
# corrector patch that ships UNREVIEWED. The terminal loop's last patch (the
# re-entry bound reached, or v1's final-floor review round) is never read by a
# reviewer again, and one replay run's last patch merged the closing into the
# body paragraph. Measured on 474 logged letter corrector exchanges (reviewed
# draft = the prompt's PREVIOUS OUTPUT, patch = the reply; 2026-07-27..10-23,
# luna + mistral-medium): 12 prepended body content to the closing paragraph
# (2.5 %), each a genuine merge on reading; 4 added a sign-off paragraph.
# Facts only (ADR-062 cl. 1): sentence positions, word counts, the known
# sign-off forms — never "is this a good closing". Fail-closed: a defect keeps
# the reviewed composition the patch was made from.
# ---------------------------------------------------------------------------

#: Sentence boundary: terminal punctuation, whitespace, then an upper-case
#: letter, a digit or an opening quote/bracket ("z. B. die" never splits).
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ0-9\"„“(])")
#: Two sentences are "the same sentence, edited" from this token-set overlap
#: (Jaccard). The 474-pair scan: an edited closing opener scores >= 0.6, a
#: rewritten one falls below and the check stays silent (fail-open on a
#: closing the corrector rewrote — that is not a merge it can prove).
_SAME_SENTENCE_JACCARD = 0.6


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE_SPLIT.split((text or "").strip()) if s]


def _token_set(text: str) -> set[str]:
    return set(re.findall(r"\w+", (text or "").lower(), flags=re.UNICODE))


def _jaccard(a: str, b: str) -> float:
    ta, tb = _token_set(a), _token_set(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _body_without_signoff(letter_data: dict) -> list[str]:
    body = letter_data.get("body") if isinstance(letter_data, dict) else None
    paragraphs = body.get("paragraphs") if isinstance(body, dict) else None
    if not isinstance(paragraphs, list):
        return []
    found = _trailing_signoff(letter_data)
    kept = found[0][: -found[1]] if found is not None else paragraphs
    return [p for p in kept if isinstance(p, str) and p.strip()]


def _ends_with_signoff(paragraph: str, name: str) -> bool:
    """A sign-off formula closing a paragraph that holds prose before it ("…
    Gespräch. Mit freundlichen Grüßen Max Prober") — the template prints the
    sign-off itself, so this is a second one inside the body."""
    norm = _salutation_norm(paragraph)
    for form in _SIGNOFF_FORMS:
        if norm.endswith(" " + form) or (name and norm.endswith(f" {form} {name}")):
            return True
    return False


def terminal_patch_structure_defects(reviewed: dict, patch: dict, *, user_id: "uuid.UUID | None" = None) -> list[str]:
    """The structural defects ``patch`` introduces against the ``reviewed``
    composition it was made from — ``[]`` when it introduces none (784:71).

    Both arguments are COMPOSED letters (the delivered artefact's shape). A
    defect the reviewed draft already carries is not counted: the check asks
    what the unreviewed patch broke, and the fail-closed fate is the reviewed
    draft itself. Families:

    * ``signature`` — the signature block changed (sign-off label or name), or
      a sign-off now stands in the body (its own last paragraph, or closing a
      prose paragraph);
    * ``salutation`` — the reviewed letter opened with the Anrede alone; the
      patch has none, or runs it into the opening sentence;
    * ``closing_merged`` — body and closing are no longer separate: the reviewed
      closing paragraph's first sentence now sits AFTER other sentences in its
      paragraph, or the body collapsed below salutation + body + closing;
    * ``closing_lost`` — the reviewed letter ended with a genuine closing
      paragraph (``has_closing_paragraph``) and the patch does not.
    """
    from applire.services.cover_letter_positioning import has_closing_paragraph

    defects: list[str] = []
    r_sig = reviewed.get("signature") if isinstance(reviewed, dict) else None
    p_sig = patch.get("signature") if isinstance(patch, dict) else None
    r_sig = r_sig if isinstance(r_sig, dict) else {}
    p_sig = p_sig if isinstance(p_sig, dict) else {}
    name = _salutation_norm(r_sig.get("name") or "")
    r_body = _body_without_signoff(reviewed)
    p_body = _body_without_signoff(patch)

    signature_changed = (
        (r_sig.get("closing") or "") != (p_sig.get("closing") or "")
        or (r_sig.get("name") or "") != (p_sig.get("name") or "")
    )
    signoff_in_body = (
        _trailing_signoff(patch) is not None and _trailing_signoff(reviewed) is None
    ) or (
        bool(p_body) and _ends_with_signoff(p_body[-1], name)
        and not (r_body and _ends_with_signoff(r_body[-1], name))
    )
    if signature_changed or signoff_in_body:
        defects.append("signature")

    r_paragraphs = (reviewed.get("body") or {}).get("paragraphs") or []
    p_paragraphs = (patch.get("body") or {}).get("paragraphs") or []
    r_salutation_alone = _has_salutation(reviewed) and _inline_salutation(r_paragraphs) is None
    p_salutation_alone = _has_salutation(patch) and _inline_salutation(p_paragraphs) is None
    if r_salutation_alone and not p_salutation_alone:
        defects.append("salutation")

    if len(r_body) >= 3:
        merged = len(p_body) < 3
        anchor_sentences = _sentences(r_body[-1])
        if not merged and anchor_sentences:
            anchor = anchor_sentences[0]
            best: tuple[float, int] | None = None
            for paragraph in p_body:
                for index, sentence in enumerate(_sentences(paragraph)):
                    score = _jaccard(anchor, sentence)
                    if best is None or score > best[0]:
                        best = (score, index)
            merged = best is not None and best[0] >= _SAME_SENTENCE_JACCARD and best[1] > 0
        if merged:
            defects.append("closing_merged")

    # A closing is "lost" only where the reviewed letter HAD one of its own: a
    # paragraph after salutation and body (>= 3). A two-paragraph letter's last
    # paragraph is its body, and a patch that rewrites it (a corrector repairing a
    # false sentence, test_664) is content, not structure.
    if (
        len(r_body) >= 3
        and has_closing_paragraph({"body": {"paragraphs": r_body}})
        and not has_closing_paragraph({"body": {"paragraphs": p_body}})
    ):
        defects.append("closing_lost")
    return defects


def _letter_v2_findings(
    letter_data: dict,
    *,
    profile_json: dict,
    keyword_ledger: list | None,
    denied_concepts: list | None,
    availability_given: bool = True,
    named_gaps: list[str] | None = None,
    sources_text: str | None = None,
    rule_set: "RuleSet | None" = None,
) -> list[LetterFinding]:
    """Every v2 deterministic finding except the language one (which has its own
    fact, block and ATS row in ``services/letter_v2``).

    ``sources_text`` (ADV-1): :func:`_letter_duration_sources` — a duration the
    posting or the candidate's input for this application states is not an unbacked
    duration. ``None`` keeps a caller without it on the profile-only reading.

    ``availability_given`` (784:L31): whether this letter has an availability input
    (the typed ``availability`` or the vault's availability testimony). Without one,
    a sentence stating when the candidate could start is a BLOCKING finding. The
    default ``True`` keeps a caller that does not know silent."""
    from applire.services.letter_figure_guard import letter_figure_findings
    from applire.services.limit_grounding import ungrounded_limits

    out = _letter_format_findings(letter_data)
    try:
        # ADR-104 cl. 4: the instruction is the ``anchor.run`` entry's rewriter wording;
        # the row (figure, owners, sentence) stays here.
        from applire.rules import block_text

        fix = block_text("anchor.run", "block:letter_figure_finding", rule_set=rule_set, kind="letter")
        for f in letter_figure_findings(letter_data, profile_json or {}):
            owners = ", ".join(f.get("foreign_owner_labels") or []) or "another position"
            # ADR-104 family 2: say what the predicate found — the sentence (or the
            # letter, naming one employer) places the figure under another employer —
            # never "this sentence does not name that employer", which the corrector
            # read as a demand for the name in a later sentence of an anchored run.
            placed = f.get("placed_label") or "another employer"
            where = (f"this letter names only {placed}, which places it there"
                     if f.get("placed_by") == "letter"
                     else f"this sentence places it under {placed}")
            out.append(LetterFinding(
                "figure",
                f"Figure '{f['raw']}' is recorded in the candidate's profile only under "
                f"{owners}, but {where}. {fix} "
                f'Sentence: "{f["sentence"]}"',
                subjects=(str(f["raw"]),),
            ))
    except Exception as _exc:  # pragma: no cover - a check never breaks generation
        logger.warning("letter v2: figure findings failed (%s)", type(_exc).__name__)
        clog.debug("letter v2: figure findings failed", exc_info=True)
    for limit in ungrounded_limits(
        letter_data, keyword_ledger, denied_concepts, named_gaps=named_gaps
    ):
        out.append(LetterFinding("limit", limit.issue_text(), subjects=(limit.concept,)))
    # Delivery run 3 (daniel5): a sentence that states a lack of an item the profile
    # holds ("Django is new to me" beside Django at the current position) is a truth
    # point, whatever the denials say (a denial the profile contradicts grounds nothing).
    from applire.services.limit_grounding import held_item_limits

    for held in held_item_limits(letter_data, profile_json):
        out.append(LetterFinding("limit_held", held.issue_text(), subjects=(held.item,)))
    try:
        # RULING W2-3: an employer/institution named in the body must be a
        # recorded name (stored or alias); a non-member is a BLOCKING finding.
        from applire.services.letter_v2 import letter_name_findings

        for m in letter_name_findings(letter_data, profile_json or {}):
            out.append(LetterFinding("names", m.text(rule_set), subjects=(m.span,)))
    except Exception as _exc:  # pragma: no cover - a check never breaks generation
        logger.warning("letter v2: name findings failed (%s)", type(_exc).__name__)
        clog.debug("letter v2: name findings failed", exc_info=True)
    # 786:L136: a standard/regulation identifier the vault never states — the CV's
    # check, one implementation (cv_v2.unmentioned_identifiers), BLOCKING.
    from applire.services.cv_v2 import identifier_finding_text, unmentioned_identifiers

    body = letter_data.get("body") if isinstance(letter_data, dict) else None
    paragraphs = body.get("paragraphs") if isinstance(body, dict) else None
    named, stated = unmentioned_identifiers(
        [p for p in paragraphs if isinstance(p, str)] if isinstance(paragraphs, list) else [],
        profile_json,
    )
    if named:
        out.append(LetterFinding(
            "identifier", identifier_finding_text(named, stated), subjects=tuple(named),
        ))
    try:
        # 784:128 (build 8): a duration only as the candidate states it or as its
        # TOOL DURATIONS line allows (W-2 ceiling applied) — BLOCKING, never a rewrite.
        from applire.services.letter_v2 import duration_finding_text, unbacked_letter_durations

        durations = unbacked_letter_durations(
            letter_data, profile_json or {}, sources_text=sources_text,
        )
        if durations:
            out.append(LetterFinding(
                "duration", duration_finding_text(durations, profile_json or {}),
                subjects=tuple(d["raw"] for d in durations),
            ))
    except Exception as _exc:  # pragma: no cover - a check never breaks generation
        logger.warning("letter v2: duration findings failed (%s)", type(_exc).__name__)
        clog.debug("letter v2: duration findings failed", exc_info=True)
    if not availability_given:
        from applire.services.letter_v2 import availability_finding_text, availability_sentences

        stated_availability = availability_sentences(letter_data)
        if stated_availability:
            out.append(LetterFinding("availability", availability_finding_text(stated_availability, rule_set)))
    return out


#: v2 finding families whose CONSEQUENCE is a judgement: the fact is computed by
#: code, but whether the sentence must change is the model's call. They ride the
#: loop as ADVISORY check findings (W1's ``CheckFinding.blocking=False``): shown to
#: the reviewer, handed to the corrector when a round runs, never opening a round by
#: themselves. Measured reason (10-12 baseline): the invented-limit predicate was
#: wrong on 9 of 12 delivered cuts, the figure floor on 11 of 13 firings ("IFRS 16").
_V2_ADVISORY_FAMILIES = frozenset({"figure", "limit"})


def _v2_checks_fn(compose_fn, *, profile_json, keyword_ledger, denied_concepts, language,
                  availability_given: bool = True, named_gaps: list[str] | None = None,
                  sources_text: str | None = None, rule_set: "RuleSet | None" = None):
    """ADR-094 clause L4 through W1's findings interface (``review_and_refine``'s
    ``checks_fn``): every v2 letter finding as a ``CheckFinding`` on the COMPOSED
    draft of the round. Language, salutation, sign-off and closing are BLOCKING
    facts — a round carrying one runs the corrector even after an approval; figure
    ownership and invented limits are ADVISORY. Capped per family (exhaustion fuel)."""
    from applire.services.letter_v2 import letter_language_fact, language_name
    from applire.services.reviewer import CheckFinding

    def fn(draft: dict) -> list:
        try:
            composed = compose_fn(draft)
        except Exception as _exc:  # pragma: no cover - defensive
            logger.warning("letter v2: compose failed for the checks (%s)", type(_exc).__name__)
            clog.debug("letter v2: compose failed for the checks", exc_info=True)
            return []
        out: list = []
        fact = letter_language_fact(composed, language)
        if not fact.clean:
            name = language_name(fact.language)
            quotes = " ".join(f'"{f.sentence}"' for f in fact.foreign[:3])
            from applire.rules import block_text as _block_text

            # ADR-104 bundle L-E: the remedy is the registry entry ``language.document``.
            remedy = (
                _block_text("language.document", "block:language_finding#whole", kind="letter",
                            values={"name": name})
                if fact.majority_foreign
                else _block_text("language.document", "block:language_finding", kind="letter",
                                 values={"name": name, "quotes": quotes})
            )
            out.append(CheckFinding(
                check="letter.language",
                text=(f"{len(fact.foreign)} of {fact.checked} body sentences are not in "
                      f"{name}. {remedy}"),
            ))
        per_family: dict[str, int] = {}
        for f in _letter_v2_findings(
            composed, profile_json=profile_json,
            keyword_ledger=keyword_ledger, denied_concepts=denied_concepts,
            availability_given=availability_given, named_gaps=named_gaps,
            sources_text=sources_text, rule_set=rule_set,
        ):
            if per_family.get(f.family, 0) >= _V2_FINDINGS_PER_FAMILY:
                continue
            per_family[f.family] = per_family.get(f.family, 0) + 1
            out.append(CheckFinding(
                check=f"letter.{f.family}", text=f.text,
                blocking=f.family not in _V2_ADVISORY_FAMILIES,
            ))
        return out

    return fn


def _letter_duration_sources(pre_gen: dict | None, jd_excerpt: str | None) -> str:
    """ADV-1 (build 8 adversarial pass): the text OUTSIDE the vault a letter may take
    a duration from — the posting excerpt the writer read ("seit über 30 Jahren am
    Markt", "mindestens 2 Jahre Erfahrung") and what the candidate entered for this
    application. Deliberately not the whole ``grounding_source``: its CV and ledger
    blocks can carry computed spans, and R-3 / W-2 say the letter reads a span from
    TOOL DURATIONS only. The vault's own durations reach the check through
    ``letter_v2.unbacked_letter_durations`` (own statements, tool wordings, dates)."""
    parts: list[str] = [jd_excerpt] if isinstance(jd_excerpt, str) and jd_excerpt else []
    for key in ("motivation", "salary", "availability"):
        value = (pre_gen or {}).get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
        elif value and not isinstance(value, str):
            parts.append(json.dumps(value, ensure_ascii=False))
    return "\n".join(parts)


def _v2_delivery_notes(findings: list[LetterFinding]) -> tuple:
    """R2-5 (build 4, WP-T hunk): the same statement as :func:`_v2_delivery_note`,
    one structured ``code`` note per finding — the review card says each in the UI
    language, ``details`` folds them back into the EN sentence."""
    from applire.services.terminal_review_outcome import TerminalNote

    return tuple(
        TerminalNote(kind="code", key=f"letter.{f.family}", text=f.text, subjects=f.subjects)
        for f in findings
    )


def _v2_delivery_note(findings: list[LetterFinding]) -> str | None:
    """The ship-and-report half (W2-2): what the loop left unresolved, named on
    the delivered letter's terminal-review check. ``None`` when nothing is open."""
    if not findings:
        return None
    return (
        "Checks the review could not resolve before delivery (nothing was removed or "
        "rewritten for you): " + " ".join(f"[{f.family}] {f.text}" for f in findings)
    )


@dataclass
class MeasuredLetter:
    """The letter render measure, handed forward so the terminal review and the
    over-budget honesty log read the SAME measurement (#539; the letter twin of
    cv.MeasuredRender). ``page_count`` is None when the render or the page
    measurement failed — both are fail-open by contract."""

    page_count: int | None
    letter_pages: int
    word_count: int
    word_budget: int
    #: RULING W3-3 (v2 sizing): words the render put on pages beyond the norm —
    #: this delivery's own words-per-page measure. ``None`` = not measured.
    overflow_words: int | None = None


def _log_letter_data_deviation(cl_id, composed: dict) -> None:
    """Letter collector #673 — the PRODUCER's own view of its output shape.

    Nothing validated `letter_data` before persisting it: the `.docx` export was
    the first strict consumer and answered 409 where `/pdf` answered 200 for the
    same row. The line's remedy is a fail-CLOSED producer gate, and its own
    acceptance condition is *"only if every failure is a key
    `_coerce_stored_letter_data` already drops"*.

    This is the measurement half, not the gate: it validates and REPORTS, and
    never changes what is persisted. Turning it fail-closed is a separate change
    with its own regression risk on legacy rows, and it needs occurrence data
    from real runs rather than from the four this package could afford.

    Measured so far (2026-09-13, four in-process delivery-tier generations on
    `operations_marcus_de`): 3 of 4 persisted rows fail `LetterData`, every one
    on exactly `body.signature` — the stray half-empty duplicate of the top-level
    signature the writer prompt never asks for, and exactly a key
    `_coerce_stored_letter_data` already drops. So the line's condition holds at
    n=4 and the failing key is a single, known one.
    """
    from pydantic import ValidationError

    from applire.schemas.cover_letter import LetterData

    try:
        LetterData.model_validate(composed)
    except ValidationError as exc:
        paths = sorted({
            ".".join(str(p) for p in err.get("loc", ())) for err in exc.errors()
        })
        logger.warning(
            "LETTER_DATA_DEVIATION cl_id=%s fields=%s — the composed letter does "
            "not validate against LetterData and is persisted anyway "
            "(fail-open; #673, the producer gate is not yet closed)",
            cl_id, ",".join(paths) or "?",
        )
    except Exception as exc:  # pragma: no cover - defensive, never fails a render
        logger.warning(
            "LETTER_DATA_DEVIATION cl_id=%s check failed: %s", cl_id, type(exc).__name__
        )
        clog.debug(
            "LETTER_DATA_DEVIATION cl_id=%s check failed: %s", cl_id, exc
        )


async def _persist_and_measure(
    cl: GeneratedCoverLetter,
    db: AsyncSession,
    composed: dict,
    norm,
) -> tuple[bytes | None, MeasuredLetter]:
    """Persist a composed letter state, render it, and measure it (#539).

    The single write+measure step every path shares: the initial composition,
    a condense re-entry, a terminal corrector re-entry, and the
    subject-identity re-entry. Persisting commits (the PDF renderer reads the
    row from its own session); status stays 'generating' throughout the
    pipeline, so intermediate commits are never observable as done (E037 PQ #2).
    Render and page measurement are fail-open — a measurement error must never
    fail generation (the pre-#539 contract, unchanged)."""
    from applire.services.cover_letter_positioning import body_word_count

    _log_letter_data_deviation(cl.id, composed)
    cl.letter_data = composed
    await db.commit()
    pdf_bytes: bytes | None = None
    page_count: int | None = None
    try:
        from applire.services.cover_letter_pdf import render_pdf

        pdf_bytes = await render_pdf(cl.id, allow_unready=True, user_id=cl.user_id)
    except Exception as pdf_err:
        logger.warning("PDF render failed for CL %s: %s", cl.id, type(pdf_err).__name__)
        clog.debug("PDF render failed for CL %s: %s", cl.id, pdf_err)
    if pdf_bytes is not None:
        try:
            from applire.services.ats_audit import extract_text_and_pages

            _, page_count = extract_text_and_pages(pdf_bytes)
        except Exception as measure_err:
            logger.warning(
                "Letter page-count measurement failed for CL %s: %s", cl.id, type(measure_err).__name__
            )
            clog.debug(
                "Letter page-count measurement failed for CL %s: %s", cl.id, measure_err
            )
    overflow_words: int | None = None
    if pdf_bytes is not None and page_count is not None and page_count > norm.letter_pages:
        try:
            from applire.services.ats_audit import extract_page_texts

            overflow_words = sum(
                len(t.split()) for t in extract_page_texts(pdf_bytes)[norm.letter_pages:]
            )
        except Exception:  # fail-open: a sizing measure never fails generation
            overflow_words = None
    return pdf_bytes, MeasuredLetter(
        page_count=page_count,
        letter_pages=norm.letter_pages,
        word_count=body_word_count(composed),
        word_budget=norm.word_budget,
        overflow_words=overflow_words,
    )


def _v2_page_target(m: "MeasuredLetter", all_measures, norm) -> int:
    """RULING W3-3: the body word count THIS render says fits the page norm — the
    over-norm render's body words minus the words it put past the norm, minus a margin
    for line wrap and condense overshoot (8 %, at least 15 words); never above the
    region budget. Only when this render's overflow is unmeasured does the largest
    composition measured on the norm stand in: another composition's fit is a weak
    proxy (W3-3a arm: one fit at 295 words while this one ran to 2 pages at 265 —
    paragraph layout differs). The 300-word budget alone is no page proxy either
    (gate 3a451106: v2 letters of 260–300 words on 2 pages)."""
    if m.overflow_words is not None and m.page_count is not None and m.page_count > norm.letter_pages:
        margin = max(15, round(0.08 * m.word_count))
        return max(1, min(m.word_count - m.overflow_words - margin, norm.word_budget))
    fits = [
        mm.word_count for mm in all_measures
        if mm.page_count is not None and mm.page_count <= norm.letter_pages
    ]
    if fits:
        return min(max(fits), norm.word_budget)
    return norm.word_budget


def _log_subject_identity_letter(
    *,
    cl_id: uuid.UUID,
    verdict_hash: str,
    delivered_hash: str,
    match: bool,
    terminal_rounds: int,
    reentered: int,
    reentry_exhausted: bool,
) -> None:
    """#539 — always-on, structured subject-identity line, letter mount.

    DESIGN DECISION (explicit, not silent): same ``REVIEW_SUBJECT_IDENTITY``
    prefix and fields as the CV mount, discriminated by the id key
    (``cl_id=`` vs ``cv_id=``) — it measures the identical topology property,
    and one capability keeps one vocabulary (ADR-066; the precedent is
    ``REVIEW_VERDICT``'s chain_id discriminator). Per-mount counting stays a
    one-token grep (``cl_id=``). No separate LETTER_SUBJECT_ vocabulary.

    Semantics mirror ``cv._log_subject_identity``: WARNING on mismatch or on a
    bound-exhausted final change (bookkeeping is not testimony — the structured
    field is the countable signal), INFO otherwise; hashes and counts only,
    never content."""
    level = logging.INFO if (match and not reentry_exhausted) else logging.WARNING
    logger.log(
        level,
        "REVIEW_SUBJECT_IDENTITY cl_id=%s verdict_hash=%s delivered_hash=%s "
        "match=%s terminal_rounds=%d reentered=%d reentry_exhausted=%s",
        cl_id, verdict_hash, delivered_hash, match, terminal_rounds, reentered,
        reentry_exhausted,
    )


def _with_unreviewed_delta(outcome, cl: GeneratedCoverLetter):
    """R-2: attach what changed after the last verdict to an outcome whose findings do
    not stand against the delivered letter. Measured against the FINAL
    ``cl.letter_data`` — the post-loop condense, the final floor, a rejected patch and
    the settle-time limit cut all rewrite it after the verdict, and each is an
    unreviewed change. Fail-open: a report line never fails a letter."""
    if (
        outcome is None
        or outcome.findings_stand_against_delivered
        or outcome.reviewed_subject is None
    ):
        return outcome
    try:
        from applire.services.review_delta import letter_unreviewed_changes

        changes = letter_unreviewed_changes(outcome.reviewed_subject, cl.letter_data or {})
        return dataclasses.replace(outcome, unreviewed_changes=changes or None)
    except Exception as _exc:
        logger.error("unreviewed-delta measurement failed for letter %s — not recorded (%s)", cl.id, type(_exc).__name__)
        clog.debug("unreviewed-delta measurement failed for letter %s — not recorded", cl.id, exc_info=True)
        return outcome


@dataclass
class LetterTerminalReviewResult:
    """Outcome of one `_terminal_review_letter` invocation (#539)."""

    draft: dict
    pdf_bytes: bytes | None
    measured: MeasuredLetter
    rounds: int
    reentry_exhausted: bool
    condense_used: bool
    # ADR-077 clause 2 / SF-PIN.6: pins whose carrier a compose-tail truth
    # floor deleted during THIS invocation's re-compositions.
    pin_floor_hits: set = dataclass_field(default_factory=set)
    # ADR-076 amended 2026-08-29 (3-L2, #547 residual): whether the POST-LOOP
    # final length floor fired this invocation, and which composition it
    # selected — see _terminal_review_letter's tail. Defaults reproduce
    # "the floor did not run" for the one construction site that predates it.
    final_floor_fired: bool = False
    final_floor_selection: str = "none"
    # #664 / ADR-075 amended 2026-09-11 (clause 2c): sentences this invocation CUT
    # at settle because they stated a limit the candidate never stated. Empty on
    # every delivery the selection rules above already kept clean — which is the
    # point: the cut is the last resort, not the mechanism.
    limit_cuts: tuple = ()
    # #563 (D): how this delivery's terminal review actually ENDED — approved,
    # exhausted with findings open, or stopped on a cycle — folded across every
    # `review_and_refine` invocation of this method (including the final-length-floor
    # round) via `worse_of`, so a clean later round cannot erase an earlier
    # exhaustion that already shipped content. Reported as the ADR-039
    # `terminal-review` check. `None` only when no settle was produced at all.
    outcome: object | None = None


def _letter_stop_and_fix(cl: GeneratedCoverLetter) -> bool:
    """True when the row's persisted reports leave group-1 findings open — the
    same summary the agent reads (``truthfulness_summary.summarize``)."""
    from applire.services.truthfulness_summary import summarize

    return summarize(cl.truthfulness_report, cl.ats_report).stop_and_fix is True


def _merge_truth_rounds(first, second):
    """One delivery record for the settle-time truth round and the GARH hold
    round: findings and removals of both, applied when either applied."""
    from applire.services.attribution_round import TruthRoundResult

    if first is None:
        return second
    return TruthRoundResult(
        draft=second.draft,
        findings=list(first.findings) + list(second.findings),
        removed=list(first.removed) + list(second.removed),
        applied=bool(first.applied or second.applied),
        llm_calls=first.llm_calls + second.llm_calls,
        late_removed=list(first.late_removed) + list(second.late_removed),
    )


async def _letter_hold_round(
    cl: GeneratedCoverLetter,
    *,
    profile_json: dict,
    grounding_source: str,
    provider,
    system: str,
    corrector_prompt_fn,
):
    """The GARH author round over the DELIVERED audit (Sorbet invite gate WP-L).

    ``run_truth_round`` (ADR-099 cl. 6) with ``cl.truthfulness_report`` as its
    report: at most one corrector call over the misattributed / unbacked claims.
    Returns the round when it produced a corrected, well-shaped letter, else
    ``None`` (nothing to fix, the call failed, or the shape check failed — the
    findings then go to the person as they are). Never raises."""
    try:
        from applire.services.attribution_round import run_truth_round

        round_ = await run_truth_round(
            cl.letter_data or {},
            report=cl.truthfulness_report,
            profile_json=profile_json,
            source_material=grounding_source,
            provider=provider,
            system=system,
            document="cover_letter",
            prompt_fn=corrector_prompt_fn,
        )
    except Exception as _exc:  # noqa: BLE001
        logger.error("LETTER_HOLD_ROUND failed for %s — skipped (%s)", cl.id, type(_exc).__name__)
        return None
    if not round_.applied or not letter_shape_ok(round_.draft):
        logger.info(
            "LETTER_HOLD_ROUND cl=%s: no usable correction (%d finding(s))",
            cl.id, len(round_.findings),
        )
        return None
    logger.info("LETTER_HOLD_ROUND cl=%s: %d finding(s) sent to the author", cl.id, len(round_.findings))
    return round_


async def _terminal_review_letter(
    cl: GeneratedCoverLetter,
    db: AsyncSession,
    *,
    draft: dict,
    grounding_source: str,
    provider: LLMProvider,
    corrector_prompt_fn,
    wrap_reviewer,
    norm,
    profile,
    cv_data: dict,
    pre_gen: dict,
    language: str,
    load_bearing_fn,
    within_budget_fn,
    retain_if_fn,
    pdf_bytes: bytes | None,
    measured: MeasuredLetter,
    reviews_enabled: bool = True,
    condense_spent: bool = False,
    pins: list = (),
    final_floor: bool = True,
    keyword_ledger: list | None = None,
    denied_concepts: list | None = None,
    named_gaps: list[str] | None = None,
    pipeline: str = "v1",
    v2_signal_fn=None,
    availability_given: bool = True,
    duration_sources: str | None = None,
    rule_set: "RuleSet | None" = None,
) -> LetterTerminalReviewResult:
    """ADR-076 clause 3 (#539; amended 2026-08-29 for the #547 residual): the
    letter's TERMINAL review — the verdict that closes over the COMPOSED
    letter (the delivered artifact) with the real render measure attached
    (pages + body words), followed by the FINAL length floor's POST-LOOP tail.

    Topology (the #538 shape, letter mount): the reviewer's subject is built
    per round by COMPOSING the current draft through the single composition
    site (``_compose_letter``); the corrector only ever patches the raw draft,
    and every change is re-composed by code. The bounded pre-verdict condense
    rewrite (page overrun) fires AT MOST ONCE per delivery, BEFORE a verdict
    round, and its output re-enters THIS same review — chain
    ``letter_terminal_review``, shared retry budget — instead of the retired
    ``cover_letter_condense`` chain's own 5-round loop with its own guard-tail
    copy. A corrector change re-composes, re-renders, re-measures and
    re-enters, bounded by ``LETTER_TERMINAL_REENTRY_MAX``; on bound
    exhaustion the letter ships, and (RULING G-2, the CV's shape) ONE review-only
    call reads the delivered letter before the row is written (``_finish``), so the
    person decides on that verdict's findings, never on an unread change.

    Reviewer stack: the SAME five deterministic wrappers as the drafting loop
    (``wrap_reviewer``), over the terminal base prompt — so the clause-6
    rank-gated coverage demand (#543/PR #549) governs the condense re-entry
    too, which is exactly the budget-blind demand that fuelled run A's 5/5
    exhaustion. ``retain_if``/``load_bearing_fn`` guard every terminal
    invocation; ``prefer_if`` (the word-budget tie-break) is wired ONLY into
    the round that reviews a condense rewrite, preserving #420's boundary
    (never a preference for shorter drafts on a content round). The
    corrector prompt itself carries a RENDER MEASURE block (3-L1) — see
    ``_terminal_corrector_prompt_fn`` below.

    The subject cache is seeded with ``cl.letter_data`` AS IS: on the normal
    path that equals ``_compose_letter(draft)``; on a subject-identity re-entry
    it is the mutated content itself — the CHANGE re-enters review, it is not
    silently reverted.

    After the ``while True`` loop above settles, exhausts, or is skipped
    (``reviews_enabled=False``), and BEFORE this function returns — i.e.
    still before the caller computes ``verdict_hash`` — the FINAL length
    floor (3-L2, #547 residual) runs when ``final_floor`` is True: if the
    render STILL exceeds the page norm, the per-delivery condense was
    already spent, and no ``section_overrides`` exist, one further
    calibrated condense of the FINAL composition plus one direct review
    round gives the terminal loop's own regrowth a lever the loop itself no
    longer has (its condense head is not re-visited after the re-entry
    break). ``final_floor=False`` on the subject-identity re-entry call site
    (the caller already threads ``condense_spent=True`` there) means the
    floor structurally cannot fire twice per delivery. Bounds per delivery,
    unchanged by this addition except where noted: <= 2 condenses total
    (ADR-051 §6 amended 2026-08-29, was <= 1), <= 5 terminal
    ``review_and_refine`` invocations (was <= 4: up to 2 per
    ``_terminal_review_letter`` invocation from the loop, x2 invocations,
    +1 from the floor on the first invocation only), exactly <= 1
    final-floor step per invocation. RULING G-2 adds at most one review-only
    ``review_and_refine`` invocation (``max_retries=0``: one reviewer call, no
    corrector) per invocation of this function."""

    def _canon(d: dict) -> str:
        return json.dumps(d, sort_keys=True, default=str)

    floor_hits: set[str] = set()
    # ADR-094 clause L (rulings W2-1/W2-2): on v2 this mount selects no draft by
    # code (no prefer_if / retain_if substitution), cuts no sentence at settle,
    # and runs no post-loop final length floor; its deterministic findings reach
    # the corrector through ``v2_signal_fn`` and the delivered letter's report.
    is_v2 = pipeline == "v2"
    # ADR-104 cl. 3/4: the generation's rule set; the final review's corrector reads
    # its own site's render (one text with the drafting corrector's in step 0a).
    letter_rules = rule_set
    if is_v2:
        from applire.prompts.review_cover_letter import v2_corrector_system_prompt

        terminal_corrector_system = v2_corrector_system_prompt(
            letter_rules, site="letter_terminal_review:corrector")
    else:
        terminal_corrector_system = letter_loop_prompts(False)[2]
    if is_v2:
        final_floor = False

    def _compose(d: dict) -> dict:
        composed = _compose_letter(
            d,
            profile_json=profile.profile_json if profile else {},
            cv_data=cv_data,
            profile=profile,
            pre_gen=pre_gen,
            language=language,
            pipeline=pipeline,
        )
        # ADR-077 clause 2 / SF-PIN.6: record a compose-tail truth-floor
        # deletion of a pin carrier — the flip lands on the report.
        if pins:
            from applire.services.pin_reach import letter_pin_present_in_dict

            floor_hits.update(
                pn.pin_id
                for pn in pins
                if letter_pin_present_in_dict(pn, d)
                and not letter_pin_present_in_dict(pn, composed)
            )
        return composed

    # #664 / ADR-075 amended 2026-09-11: the FACT — which concepts does this
    # composition state as limits, and did the candidate state them? Read on the
    # COMPOSED letter, because that is the delivered artifact. Three consumers
    # below, in escalating order of intervention: the corrector's per-round
    # deterministic issue (clause 2a), the final length floor's selection
    # (clause 2b), and the settle-time cut (clause 2c).
    from applire.services.limit_grounding import (
        cut_ungrounded_limits,
        has_no_ungrounded_limit,
        limit_signal_issues_fn,
        ungrounded_limits,
    )

    def _limits_ok(composed: dict) -> bool:
        return has_no_ungrounded_limit(
            composed, keyword_ledger, denied_concepts, named_gaps=named_gaps
        )

    subject_by_draft: dict[str, dict] = {_canon(draft): cl.letter_data}
    # 784:134 / 784:82 (ADR-076 cl. 3 amended 2026-11-10): the composed letter that
    # ENTERS the terminal review is the reference — the drafting loop reviewed every
    # figure in it. A figure a later step (condense, corrector) adds that no source
    # the loop reads states is a code fact (``introduced_unsourced_figures``).
    # Copied: the record's dict is the persisted truth and later rounds replace it.
    # Residual (stated): a subject-identity re-entry starts a new invocation, so its
    # reference is the re-entered letter, which that invocation's review then reads.
    entry_subject = copy.deepcopy(cl.letter_data)

    def _new_figures(reference: dict | None, composed: dict) -> list:
        from applire.services.letter_figure_guard import introduced_unsourced_figures

        try:
            return introduced_unsourced_figures(reference, composed, [grounding_source])
        except Exception as _exc:  # pragma: no cover - a check never breaks generation
            logger.warning("letter: new-figure check failed (%s)", type(_exc).__name__)
            clog.debug("letter: new-figure check failed", exc_info=True)
            return []
    pdf_cell: dict[str, bytes | None] = {"pdf": pdf_bytes}
    measure_cell: dict[str, MeasuredLetter] = {"measured": measured}
    # ADR-076 amended 2026-08-29 (3-L2, #547 residual): every MeasuredLetter
    # THIS invocation produces (the seed + every _apply() below) — the final
    # length floor's calibrated target is the largest body word count among
    # the ones that measured in-norm, so it needs the full history, not just
    # the latest cell.
    all_measures: list[MeasuredLetter] = [measured]
    # ADR-051 §6's bound is PER DELIVERY, not per invocation: the caller passes
    # ``condense_spent=True`` on a subject-identity re-entry so the second
    # terminal invocation cannot mint a second condense generation (adversarial
    # pre-propagation finding, 2026-08-16 — a fresh per-invocation flag would
    # have allowed two rewrites when a post-verdict mutation coincided with a
    # still-over-norm render).
    condense_state = {"used": condense_spent}

    def _subject_of(d: dict) -> dict:
        key = _canon(d)
        subject = subject_by_draft.get(key)
        if subject is None:
            subject = _compose(d)
            subject_by_draft[key] = subject
        return subject

    async def _apply(d: dict) -> None:
        """Re-compose + persist + re-render + re-measure the current draft;
        refresh the subject cache from the record (the persisted truth)."""
        composed = _subject_of(d)
        pdf, m = await _persist_and_measure(cl, db, composed, norm)
        pdf_cell["pdf"] = pdf
        measure_cell["measured"] = m
        all_measures.append(m)
        subject_by_draft[_canon(d)] = cl.letter_data

    # ADR-076 clause 5 (#542) transport: an ungrounded limit in THIS round's own
    # draft reaches the corrector as a blocking issue, through ADR-083 clause 4's
    # single fold. By that clause's placement in ``review_and_refine`` it can never
    # create a round, flip ``approved``, or supply exhaustion fuel — and on a round
    # the reviewer approves it never fires at all, which is exactly why clause 2c's
    # cut exists underneath it.
    _limit_signal_fn = limit_signal_issues_fn(
        keyword_ledger, denied_concepts, _subject_of, named_gaps=named_gaps
    )
    _v2_checks = None

    def _v2_retained_terms(d: dict) -> str | None:
        """The coverage terms the letter already carries, as the v2 condense's SOFT
        list (F1: never the corrector's must-keep block)."""
        from applire.prompts.cover_letter import render_condense_retained_terms
        from applire.services.keyword_ledger import claimable_present_entries

        try:
            return render_condense_retained_terms([
                e.get("concept") for e in claimable_present_entries(_subject_of(d), keyword_ledger)
                if isinstance(e, dict)
            ]) or None
        except Exception as _exc:  # pragma: no cover - a prompt block never fails a letter
            logger.warning("letter v2: retained-terms block failed (%s)", type(_exc).__name__)
            clog.debug("letter v2: retained-terms block failed", exc_info=True)
            return None

    if is_v2 and v2_signal_fn is not None:
        # The v2 signal carries the ``limit`` family itself (and composes its own
        # subject with the same code-owned-only compose as ``_subject_of``).
        from applire.services.letter_v2 import combine_signal_fns

        def _page_check(_d: dict) -> list:
            """ADR-094 clause L (W2-4, B): a render over the page norm is a BLOCKING
            check finding every terminal round — the measure of the composition under
            review, a fact (ADR-051 §6). Never a rewrite."""
            from applire.services.reviewer import CheckFinding

            m = measure_cell["measured"]
            if m.page_count is None or m.page_count <= norm.letter_pages:
                return []
            target = _v2_page_target(m, all_measures, norm)
            return [CheckFinding(
                check="letter.page_length",
                text=(
                    f"The letter renders to {m.page_count} pages at {m.word_count} body "
                    f"words; the norm is {norm.letter_pages}. Shorten the body to at most "
                    f"{target} words by tightening wording — keep every fact the letter "
                    "needs, never drop the closing, the employer anchors or a requested "
                    "positioning paragraph."
                ),
            )]

        def _new_figure_check(d: dict) -> list:
            """784:134 / 784:82: a figure no source states that the entry letter did not
            carry — BLOCKING every terminal round, and a code fact that fails the
            post-condense review-only round (W3-3c)."""
            from applire.services.letter_figure_guard import new_figure_finding_text
            from applire.services.reviewer import CheckFinding

            found = _new_figures(entry_subject, _subject_of(d))
            if not found:
                return []
            return [CheckFinding(
                check="letter.new_figure",
                text=new_figure_finding_text(found),
                subjects=tuple(f["raw"] for f in found),
            )]

        _v2_checks = combine_signal_fns(v2_signal_fn, _page_check, _new_figure_check)
        _limit_signal_fn = None

    async def _review_only_round(d: dict, *, code_facts: bool = False) -> None:
        """RULING G-2 (founder, 2026-11-28; GB-16): ONE review-only call on the delivered
        letter, the CV's shape (``cv._terminal_review._review_only_round``): the existing
        terminal reviewer reads the draft that ships and gives its verdict; no corrector
        runs after it (ADR-021 / ADR-068 bound), so its open findings go to the person on
        the card. A verdict that arrived is the statement about the delivered letter:
        the earlier rounds' verdicts read drafts that no longer ship and are not folded
        in (the W3-3a precedent; MD-SG14 makes the post-condense round this round). A call that fails or returns no
        verdict records nothing that supersedes them: the letter stays held.

        ``code_facts`` (MD-SG14, the round after the shortening pass): the BLOCKING code
        facts still open on the settled draft (page length, language, names, the truth
        families of ``_letter_v2_findings``, a new figure: every blocking
        ``CheckFinding`` of ``_v2_checks``) are folded into this round's settle as
        ``check_keys``, as W3-3c's round stored them: no corrector runs after it, so
        they are the delivered letter's open facts. Advisory findings stay out. A round
        without a verdict folds nothing in (unknown stays unknown, as before)."""
        recorded: list[int] = []

        def _on_settle(settle) -> None:
            if getattr(settle, "verdict_draft", None) is not None:
                outcome_cell["raw"].clear()
            _record_settle(settle)
            recorded.append(len(outcome_cell["raw"]) - 1)

        def _on_checks_settle(report) -> None:
            keys = tuple(
                (f"[{f.check}] {f.text}", f.check)
                for f in report.open_findings if getattr(f, "blocking", True)
            )
            if not keys or not recorded:
                return
            i = recorded[-1]
            settle, reviewed_draft, reviewed_subject = outcome_cell["raw"][i]
            if settle.path in ("reviewer_call_failed",) or getattr(settle, "verdict_draft", None) is None:
                return
            outcome_cell["raw"][i] = (
                # The path stays the loop's: a blocking check opens the round, so a
                # settle with one open is never ``approved`` / ``minor_only``.
                dataclasses.replace(
                    settle,
                    approved=False,
                    blocking_issues=tuple(settle.blocking_issues) + tuple(t for t, _ in keys),
                    check_keys=tuple(settle.check_keys) + keys,
                ),
                reviewed_draft,
                reviewed_subject,
            )

        await review_and_refine(
            source=grounding_source,
            draft=d,
            generator_prompt_fn=_terminal_corrector_prompt_fn,
            generator_system=terminal_corrector_system,
            reviewer_prompt_fn=_reviewer_prompt,
            reviewer_system=letter_loop_prompts(is_v2, letter_rules)[1],
            provider=provider,
            max_retries=0,
            final_review=True,
            chain_id="letter_terminal_review",
            # ADR-104 cl. 5(e): an advice entry's tagged point never opens a round.
            advice_tags=letter_rules.advice_tags() if letter_rules is not None else (),
            draft_shape_ok=letter_shape_ok,
            generator_max_tokens=CV_GENERATION_MAX_TOKENS,
            signal_issues_fn=_limit_signal_fn,
            checks_fn=_v2_checks,
            on_settle=_on_settle,
            on_checks_settle=_on_checks_settle if code_facts else None,
            # GB-16 (Lead T): the final verdict's anchors are looked up in the letter
            # the reviewer read; a point whose words are not there holds nothing.
            **anchor_kwargs,
        )

    def _read_by_no_verdict(delivered: dict) -> bool:
        """G-2: the folded row would say the delivered letter changed after its last
        review (unverified) or that no review finished on it (incomplete)."""
        from applire.services.terminal_review_outcome import build_terminal_review_check

        folded = _fold_terminal_outcome(delivered)
        if folded is None:
            return False
        return build_terminal_review_check(folded, document="cover_letter").details_key in (
            "terminal-review-unverified", "terminal-review-unverified-clean", "terminal-review-incomplete",
        )

    async def _finish(
        *, current, rounds, reentry_exhausted, condense_state, floor_hits,
        final_floor_fired, final_floor_selection, outcome_cell, pdf_cell, measure_cell,
    ) -> LetterTerminalReviewResult:
        """The ONE exit of this function — and the settle-time grounding catch
        (#664, ADR-075 amended 2026-09-11, clause 2c).

        Placement is the same argument the final length floor makes for its own:
        this runs after the loop and the floor have settled and BEFORE the caller
        computes ``verdict_hash``, so the identity gate's meaning is intact — the
        cut is the terminal verdict's own tail, not a later write.

        Last resort by construction. The corrector was told about the same
        sentence every round (clause 2a) and the floor's selection already
        preferred a composition without one (clause 2b); reaching here means no
        draft this delivery produced could ground it. Then the sentence is CUT —
        deletion only, never a replacement (founder ruling L-1 = A) — and the
        ADR-039 ``terminal-review`` check names what was removed and why, so the
        candidate reads it with their letter. Fail-open throughout: a cut that
        would empty the body keeps the letter and still reports.

        RULING G-2: before the row is folded, a delivered letter no verdict read (the
        corrector's last revision at the re-entry bound, the floor round's patch, a
        selection that restored a composition) gets ONE review-only call — at most one
        per invocation of this function."""
        delivered = cl.letter_data
        if reviews_enabled and _read_by_no_verdict(delivered):
            logger.warning(
                "Letter terminal review for %s after %d rounds: the delivered letter was "
                "not read by a verdict — one review-only round reads it (G-2)", cl.id, rounds,
            )
            rounds += 1
            # v2 reviews the composition of the raw draft (cached: the record); v1's
            # reviewed draft is the dict handed to the reviewer, so it gets the record.
            await _review_only_round(current if is_v2 else cl.letter_data)
            delivered = cl.letter_data
        if is_v2:
            # Ruling W2-2: findings, never deletions. What the loop left open is
            # named on the delivered letter's terminal-review check.
            outcome = _fold_terminal_outcome(delivered)
            delivery_notes = _v2_delivery_notes(
                _letter_v2_findings(
                    delivered,
                    profile_json=profile.profile_json if profile else {},
                    keyword_ledger=keyword_ledger,
                    denied_concepts=denied_concepts,
                    availability_given=availability_given,
                    named_gaps=named_gaps,
                    sources_text=duration_sources,
                    rule_set=letter_rules,
                )
            )
            # 784:134 / 784:82: a figure no source states that a step after the drafting
            # loop added and the loop left standing — named on the delivered letter.
            new_figs = _new_figures(entry_subject, delivered)
            if new_figs:
                from applire.services.letter_figure_guard import new_figure_finding_text
                from applire.services.terminal_review_outcome import TerminalNote

                delivery_notes = delivery_notes + (TerminalNote(
                    kind="code", key="letter.new_figure", text=new_figure_finding_text(new_figs),
                    subjects=tuple(f["raw"] for f in new_figs),
                ),)
            extra = delivery_notes
            if extra:
                from applire.services.terminal_review_outcome import TerminalReviewOutcome

                if outcome is None:
                    outcome = TerminalReviewOutcome(
                        chain_id="letter_terminal_review",
                        path=None,
                        approved=False,
                        blocking_issues=(),
                        minor_issues=(),
                        rounds=rounds,
                        notes=extra,
                    )
                else:
                    outcome = dataclasses.replace(outcome, notes=outcome.notes + extra)
            # GB-26 (ADR-048 am. 2026-11-30 decision 4): the optional missing-terms note,
            # measured on the letter that ships — never a finding, never a hold.
            from applire.services.terminal_review_outcome import with_missing_terms_note

            outcome = with_missing_terms_note(
                outcome, key="letter.missing_terms", document=cl.letter_data,
                keyword_ledger=keyword_ledger,
            )
            return LetterTerminalReviewResult(
                draft=current,
                pdf_bytes=pdf_cell["pdf"],
                measured=measure_cell["measured"],
                rounds=rounds,
                reentry_exhausted=reentry_exhausted,
                condense_used=condense_state["used"],
                pin_floor_hits=floor_hits,
                final_floor_fired=final_floor_fired,
                final_floor_selection=final_floor_selection,
                outcome=outcome,
                limit_cuts=(),
            )
        cut, findings = cut_ungrounded_limits(
            delivered, keyword_ledger, denied_concepts, named_gaps=named_gaps
        )
        # Adversarial finding, 2026-09-20: fold NOW, against whichever draft is
        # ACTUALLY about to ship — this settle-time cut's own output when it
        # fires, `delivered` otherwise — never against a round's own settled
        # draft, which the final-length-floor recondense (or this very cut) may
        # have already superseded.
        final_identity_draft = cut if (findings and cut is not delivered) else delivered
        outcome = _fold_terminal_outcome(final_identity_draft)
        limit_cuts: tuple = ()
        if findings:
            limit_cuts = tuple(dict.fromkeys(f.sentence for f in findings))
            concepts = ", ".join(sorted({f.concept for f in findings}))
            from applire.services.terminal_review_outcome import TerminalNote

            if cut is not delivered:
                note_key = "letter.limit_cut"
                note = (
                    "One sentence was REMOVED from the delivered letter before it was "
                    "rendered: it stated that you lack "
                    f"{concepts}, and nothing you told Applire says so. A letter may "
                    "only disclose a limit you stated yourself. Removed: "
                    + " ".join(f'"{q}"' for q in limit_cuts)
                )
                pdf, m = await _persist_and_measure(cl, db, cut, norm)
                pdf_cell["pdf"] = pdf
                measure_cell["measured"] = m
                current = cut
            else:
                note_key = "letter.limit_kept"
                note = (
                    "The delivered letter states that you lack "
                    f"{concepts}, and nothing you told Applire says so. It could not be "
                    "removed without emptying the letter, so it was left in place and "
                    "reported here instead: "
                    + " ".join(f'"{q}"' for q in limit_cuts)
                )
            # R2-5 (build 4, WP-T hunk): the same note as data — the sentences.
            if note_key == "letter.limit_kept":
                # A kept sentence denying what the person never stated is the same fact
                # as the v2 ``letter.limit`` check: a truth point that holds the
                # download until the person decides (``point_rules.TRUTH_CODE_KEYS``).
                note = TerminalNote(
                    kind="code", key="letter.limit", text=note,
                    subjects=tuple(sorted({f.concept for f in findings})),
                )
            else:
                note = TerminalNote(kind="note", key=note_key, text=note, subjects=tuple(limit_cuts))
            from applire.services.terminal_review_outcome import TerminalReviewOutcome

            if outcome is None:
                outcome = TerminalReviewOutcome(
                    chain_id="letter_terminal_review",
                    path=None,
                    approved=False,
                    blocking_issues=(),
                    minor_issues=(),
                    rounds=rounds,
                    notes=(note,),
                )
            else:
                outcome = dataclasses.replace(outcome, notes=outcome.notes + (note,))
        # GB-26: the optional missing-terms note on the letter that ships.
        from applire.services.terminal_review_outcome import with_missing_terms_note

        outcome = with_missing_terms_note(
            outcome, key="letter.missing_terms", document=cl.letter_data,
            keyword_ledger=keyword_ledger,
        )
        return LetterTerminalReviewResult(
            draft=current,
            pdf_bytes=pdf_cell["pdf"],
            measured=measure_cell["measured"],
            rounds=rounds,
            reentry_exhausted=reentry_exhausted,
            condense_used=condense_state["used"],
            pin_floor_hits=floor_hits,
            final_floor_fired=final_floor_fired,
            final_floor_selection=final_floor_selection,
            outcome=outcome,
            limit_cuts=limit_cuts,
        )

    def _terminal_base(source: str, composed: dict) -> str:
        m = measure_cell["measured"]
        over_norm = m.page_count is not None and m.page_count > norm.letter_pages
        return build_terminal_review_prompt(
            source,
            composed,
            page_count=m.page_count,
            letter_pages=norm.letter_pages,
            word_count=m.word_count,
            word_budget=norm.word_budget,
            # The loop head below spends the single condense BEFORE any verdict
            # round, so an over-norm measure at review time means the bounded
            # rewrite is already spent or unavailable (section overrides /
            # render failure) — stated for honest context, never a mandate.
            condense_exhausted=over_norm,
            # R2-5 (T-1 = A, WP-T hunk): the language of each issue's plain note.
            document_language=cl.document_language,
            rule_set=letter_rules if is_v2 else None,
        )

    _wrapped = wrap_reviewer(_terminal_base)

    # F-4 (#672 line 123, NOTE D-1): the draft the LAST verdict of the current
    # `review_and_refine` invocation was rendered over — the same cell `cv.py`'s
    # terminal mount keeps, so `settle_to_outcome` reports the MEASURED identity
    # fact ("these findings are open against the delivered document" vs "the
    # corrector revised it after this verdict and nobody re-read it") instead of
    # the settle-path inference. Both `review_and_refine` call sites below (the
    # terminal loop and the length-floor round) hand this function the draft.
    # R-2: `subject` = the COMPOSED letter that verdict read (v1's `draft` is the raw
    # prose draft) — the "reviewed" side of the reviewed→delivered delta.
    reviewed_cell: dict[str, dict | None] = {"draft": None, "subject": None}

    def _reviewer_prompt(source: str, d: dict) -> str:
        # v2: the reviewed subject is the COMPOSED letter (code-owned header), the
        # same dict the delivery persists — else F-4's identity check never matches
        # a v2 letter (found building W3-3a). v1 keeps the raw draft (R-3).
        reviewed_cell["draft"] = _subject_of(d) if is_v2 else d
        reviewed_cell["subject"] = copy.deepcopy(_subject_of(d))
        return _wrapped(source, _subject_of(d))

    # GB-16 (v2): a loop run with ``final_review`` looks the final verdict's anchors (a
    # separate anchor call) up in the composed letter the reviewer read; a loop without
    # it carries the kwargs and checks nothing.
    from applire.services.load_bearing import stringify_draft as _stringify

    anchor_kwargs: dict = (
        dict(anchor_text=lambda d: _stringify(_subject_of(d)), anchor_ledger=keyword_ledger)
        if is_v2 else {}
    )

    # ADR-076 amended 2026-08-29 (3-L1, #547 residual): the TERMINAL mount's
    # RENDER MEASURE wrapper — wraps the ALREADY drafting-wrapped
    # corrector_prompt_fn (words vs budget) once more with the REAL page
    # measure, read from the loop's measure cell at CALL time (not closed
    # over at wrap time — the cell updates after every _apply()). Used by
    # BOTH the while-loop's review_and_refine call below AND the final
    # length floor's own review round (3-L2) — the SAME corrector view for
    # every terminal-mount round, loop or floor.
    def _terminal_corrector_prompt_fn(
        previous_draft: dict, feedback: str, source: str
    ) -> str:
        prompt = corrector_prompt_fn(previous_draft, feedback, source)
        m = measure_cell["measured"]
        block = render_measure_block(
            word_count=m.word_count,
            word_budget=norm.word_budget,
            page_count=m.page_count,
            letter_pages=norm.letter_pages,
            rule_set=letter_rules,
        )
        return f"{prompt}\n\n{block}"

    # #563 (D): every `review_and_refine` invocation of this method reports how it
    # settled; `worse_of` folds them into ONE outcome for the delivery, so the ADR-039
    # `terminal-review` check cannot be talked out of an earlier exhaustion by a clean
    # later round. Never raises into the loop (the hook is wrapped there).
    #
    # Adversarial finding (Nougat UAT-fixes batch, 2026-09-20): this used to fold
    # EAGERLY, one `settle_to_outcome(...).worse_of(...)` call per settle, the
    # instant it happened. That freezes `delivered_is_reviewed` at settle time —
    # but the final-length-floor's bare recondense (below, ADR-076 clause 3-L2)
    # can still reassign `cl.letter_data` to a rewrite NO round ever reviewed
    # AFTER the last settle already reported "clean". `outcome_cell["raw"]`
    # retains every settle instead; `_finish` (this function's one exit, reached
    # only once the recondense — if any — has already run) folds them against
    # the ACTUALLY delivered draft, so a recondense correctly demotes a stale
    # `pass`/`delivered_is_reviewed=True` fact rather than shipping it unchecked.
    outcome_cell: dict = {"raw": []}

    def _record_settle(settle) -> None:
        outcome_cell["raw"].append((settle, reviewed_cell["draft"], reviewed_cell["subject"]))

    def _reject_unreviewed_patch(reviewed: dict, patch: dict, *, site: str) -> bool:
        """784:71 — True when the corrector ``patch`` that would ship UNREVIEWED
        breaks the letter's structure against the ``reviewed`` draft it was made
        from (:func:`terminal_patch_structure_defects`, on both compositions).
        The caller then keeps ``reviewed`` — fail-closed to the last reviewed
        draft; its verdict is the one on the delivered letter's report."""
        defects = terminal_patch_structure_defects(_subject_of(reviewed), _subject_of(patch))
        # 784:134 (ADR-076 cl. 3 amended 2026-11-10): a figure the unreviewed patch
        # adds that no source states is a defect of the same fate — the reviewed
        # draft ships. Never a rewrite.
        if _new_figures(_subject_of(reviewed), _subject_of(patch)):
            defects = [*defects, "new_figure"]
        if defects:
            logger.warning(
                "LETTER_TERMINAL_PATCH_REJECTED cl_id=%s site=%s defects=%s — the "
                "unreviewed corrector patch breaks the letter structure; the last "
                "reviewed draft ships (784:71)",
                cl.id, site, ",".join(defects),
            )
        return bool(defects)

    def _fold_terminal_outcome(delivered_draft: dict) -> "TerminalReviewOutcome | None":
        from applire.services.terminal_review_outcome import settle_to_outcome

        outcome = None
        for settle, reviewed_draft, reviewed_subject in outcome_cell["raw"]:
            this = settle_to_outcome(
                settle,
                chain_id="letter_terminal_review",
                # F-4: the measured fact (see `reviewed_cell` above); `None` when no
                # reviewer prompt was ever built, and the report is then unchanged.
                reviewed_draft=reviewed_draft,
                # Adversarial finding, 2026-09-20: the identity check runs against
                # what ACTUALLY shipped, not this round's own settled draft — see
                # `measure_correction`'s `delivered_draft` docstring.
                delivered_draft=delivered_draft,
                reviewed_subject=reviewed_subject,
            )
            outcome = this.worse_of(outcome)
        return outcome

    current = draft
    rounds = 0
    reentry_exhausted = False
    entered_via_condense = False
    while True:
        # Pre-verdict condense (#177 / ADR-051 §6, position changed — pen and
        # bound unchanged): at most ONE bounded rewrite per delivery, fired
        # while the real render exceeds the page norm, skipped over section
        # overrides (the user's edits win; the audit still reports). Fail-OPEN:
        # a condense failure keeps the current composed letter — never fails
        # generation (Review Finding 2 / #181, contract carried over).
        m = measure_cell["measured"]
        if (
            not condense_state["used"]
            and not (cl.section_overrides or {})
            and m.page_count is not None
            and m.page_count > norm.letter_pages
        ):
            condense_state["used"] = True
            previous = current
            try:
                condensed = await _condense_call(
                    provider,
                    build_condense_prompt(
                        _subject_of(current),
                        # W3-3: v2 sizes from this delivery's own render measure.
                        _v2_page_target(m, all_measures, norm) if is_v2
                        else norm.word_budget,
                        m.page_count,
                        letter_pages=norm.letter_pages,
                        # ADR-077 clause 3: the pins survive the shortening —
                        # by instruction here, by measurement on the report.
                        pinned_quotes=[pn.quote for pn in pins] or None,
                        # ADR-094 clause L3 (ruling W2-1, B4): v2's condense names
                        # the document language; v1 passes None (unchanged text).
                        language=language if is_v2 else None,
                        retained_terms_block=_v2_retained_terms(current) if is_v2 else None,
                    ),
                    stage="letter_condense_pre_verdict",
                    system=build_system_prompt(language, pipeline=pipeline, rule_set=letter_rules,
                                               site="letter_condense:writer"),
                )
                current = condensed
                entered_via_condense = True
                await _apply(current)
            except Exception as condense_err:
                logger.warning(
                    "Condense pass failed for CL %s — keeping the composed "
                    "letter: %s", cl.id, type(condense_err).__name__,
                )
                clog.debug(
                    "Condense pass failed for CL %s — keeping the composed "
                    "letter: %s", cl.id, condense_err,
                )
                # #181: if the failure was the persist commit itself, the
                # session needs a rollback before reuse, and cl must be
                # refreshed to the last-committed state (a bare rollback
                # leaves the ORM expired → MissingGreenlet at the next flush).
                try:
                    await db.rollback()
                    await db.refresh(cl)
                    # v2 reads profile.profile_json after the loop (_finish); the rollback
                    # expired it too (MissingGreenlet on the next read) — refresh it with cl.
                    if profile is not None:
                        await db.refresh(profile)
                except Exception as restore_err:  # pragma: no cover - defensive
                    logger.warning(
                        "Condense rollback/restore failed for CL %s: %s",
                        cl.id, type(restore_err).__name__,
                    )
                    clog.debug(
                        "Condense rollback/restore failed for CL %s: %s",
                        cl.id, restore_err,
                    )
                current = previous
                entered_via_condense = False
        if not reviews_enabled:
            # LLM_REVIEW_MAX_RETRIES=0 disables the review layer, not the
            # page-budget mechanism: the bounded condense still applies (via
            # the single composition site), but no verdict round runs —
            # ``rounds`` stays 0 and the identity line reports it honestly
            # (the pre-#539 behaviour, where condense ran while
            # review_and_refine short-circuited itself).
            break
        rounds += 1
        settled = await review_and_refine(
            source=grounding_source,
            draft=current,
            generator_prompt_fn=_terminal_corrector_prompt_fn,
            generator_system=terminal_corrector_system,
            reviewer_prompt_fn=_reviewer_prompt,
            reviewer_system=letter_loop_prompts(is_v2, letter_rules)[1],
            provider=provider,
            max_retries=LETTER_TERMINAL_REVIEW_MAX_RETRIES,
            chain_id="letter_terminal_review",
            # ADR-104 cl. 5(e): an advice entry's tagged point never opens a round.
            advice_tags=letter_rules.advice_tags() if letter_rules is not None else (),
            draft_shape_ok=letter_shape_ok,
            # M5.4.2 (2): the corrector's budget is the writer's — see the
            # drafting mount's call site for the reasoning. The terminal
            # corrector has strictly MORE to carry than the drafting one (it
            # rewrites the COMPOSED letter, chrome included), so it is the call
            # site that could least afford the 4,096 default.
            generator_max_tokens=CV_GENERATION_MAX_TOKENS,
            # #272 Task 3: the structural retention guard covers the terminal
            # round exactly as it covered both retired loops. (v2: no draft is
            # selected by code — ruling W2-1 B5/B6; the closing paragraph is a
            # finding in ``v2_signal_fn``.)
            retain_if=None if is_v2 else retain_if_fn,
            # #306 (b): the evidence-blind-substitution guard too.
            load_bearing_fn=None if is_v2 else load_bearing_fn,
            # #420's boundary, preserved: the word-budget tie-break narrows
            # only among CONDENSE-descendant drafts, never on a content round.
            prefer_if=(within_budget_fn if (entered_via_condense and not is_v2) else None),
            signal_issues_fn=_limit_signal_fn,
            checks_fn=_v2_checks,
            on_settle=_record_settle,
            **anchor_kwargs,
        )
        entered_via_condense = False
        if _canon(settled) == _canon(current):
            # The verdict covers exactly the composition already sitting on
            # the record — the delivered letter.
            break
        if rounds > LETTER_TERMINAL_REENTRY_MAX and _reject_unreviewed_patch(
            current, settled, site="reentry_bound"
        ):
            # 784:71: this patch would ship unreviewed and breaks the letter's
            # structure — the reviewed composition already on the record ships.
            break
        # A terminal corrector round changed the draft → re-compose, persist,
        # re-render, re-measure, and let the CHANGED letter re-enter review
        # (clause 3). The corrector emitted a raw draft; the guards are
        # re-applied by the single composition site.
        current = settled
        await _apply(current)
        if rounds > LETTER_TERMINAL_REENTRY_MAX:
            reentry_exhausted = True
            logger.warning(
                "Letter terminal review re-entry bound reached for %s after %d "
                "rounds — the recomposed letter ships; its final change is read "
                "by one review-only round before the row is written (G-2)",
                cl.id, rounds,
            )
            break

    # ADR-076 amended 2026-08-29 (3-L2, #547 residual) / ADR-051 §6 amended
    # the same day: the FINAL length floor. Placement satisfies the ADR's
    # ordering — it runs AFTER the terminal loop above settles/exhausts and
    # BEFORE the caller (``_render_cover_letter_background``) computes
    # ``verdict_hash``, so the identity gate's meaning ("did a LATER write
    # change the delivered content?") stays intact: this IS the terminal
    # verdict's own tail, not a later write. It is the POST-LOOP tail of
    # THIS function (not a separate top-level ``_final_length_floor``)
    # because it needs the closures above (``_subject_of``, ``_apply``,
    # ``_reviewer_prompt``, ``_terminal_corrector_prompt_fn``, the condense
    # call shape, ``floor_hits``) — extracting it would mean passing all of
    # those out, i.e. a second implementation of the same machinery
    # (ADR-066). ``final_floor=False`` (the subject-identity re-entry call
    # site, which already threads ``condense_spent=True``) skips this
    # entire block — the floor cannot fire twice per delivery, and a
    # still-over-norm re-entry stays an accepted, logged residual.
    final_floor_fired = False
    final_floor_selection = "none"
    if is_v2:
        # ADR-094 clause L (W2-4, C — pending the founder's ruling, built
        # meanwhile): ONE post-loop condense when the delivered render is still over
        # the page norm, calibrated to the largest body word count this delivery
        # measured on one page (else the region budget), followed by ONE review
        # round whose settle ships. No code selection, no revert, no re-condense —
        # the model writes, the loop reviews (v1's B3 tail stays deleted).
        m = measure_cell["measured"]
        pages_before = m.page_count
        if (
            m.page_count is not None
            and m.page_count > norm.letter_pages
            and not (cl.section_overrides or {})
            and reviews_enabled
        ):
            final_floor_fired = True
            target = _v2_page_target(m, all_measures, norm)
            previous = current
            try:
                current = await _condense_call(
                    provider,
                    build_condense_prompt(
                        _subject_of(current),
                        target,
                        m.page_count,
                        letter_pages=norm.letter_pages,
                        pinned_quotes=[pn.quote for pn in pins] or None,
                        language=language,
                        retained_terms_block=_v2_retained_terms(current),
                    ),
                    stage="letter_condense_final_floor",
                    system=build_system_prompt(language, pipeline=pipeline, rule_set=letter_rules,
                                               site="letter_condense:writer"),
                )
                await _apply(current)
            except Exception as floor_err:
                logger.warning(
                    "LETTER_V2_LENGTH condense failed for CL %s — keeping the terminal "
                    "composition: %s", cl.id, type(floor_err).__name__,
                )
                clog.debug(
                    "LETTER_V2_LENGTH condense failed for CL %s — keeping the terminal "
                    "composition: %s", cl.id, floor_err,
                )
                try:
                    await db.rollback()
                    await db.refresh(cl)
                    # v2 reads profile.profile_json after the loop (_finish); the rollback
                    # expired it too (MissingGreenlet on the next read) — refresh it with cl.
                    if profile is not None:
                        await db.refresh(profile)
                except Exception as restore_err:  # pragma: no cover - defensive
                    logger.warning("LETTER_V2_LENGTH rollback failed for CL %s: %s", cl.id, type(restore_err).__name__)
                    clog.debug("LETTER_V2_LENGTH rollback failed for CL %s: %s", cl.id, restore_err)
                current = previous
                final_floor_selection = "condense_failed"
            else:
                rounds += 1
                # RULING W3-3a (= A): the post-condense round is REVIEW-ONLY. The
                # condensed letter the reviewer reads is the letter that ships. No
                # corrector runs after the condense (gate 3a451106: the corrector
                # grew 33 of 33 over-budget letters after a fitting condense, and its
                # patch shipped unreviewed). Supersedes W2-6b's word cap here.
                # MD-SG14 (2026-12-01; ADR-102 GARH step 3, G-2, ADR-099): the round
                # is the one review-only round every delivered letter gets — named
                # findings are classed as everywhere, a rejection that names nothing
                # is asked once for its reason and, still unnamed, is one open point.
                from applire.providers.llm.debug_log import set_stage as _set_stage

                _set_stage("letter_post_condense_review")
                await _review_only_round(current, code_facts=True)
                final_floor_selection = "v2_condensed_then_reviewed"
            logger.info(
                "LETTER_V2_LENGTH cl_id=%s pages_before=%s pages_after=%s target_words=%s "
                "outcome=%s", cl.id, pages_before, measure_cell["measured"].page_count,
                target, final_floor_selection,
            )
    if final_floor:
        m = measure_cell["measured"]
        pages_before = m.page_count
        # ADR-076 clause 3 amended 2026-09-13 (ruling L-5): the trigger no
        # longer requires the pre-verdict condense to have been SPENT. That
        # conjunct was a proxy for "do not mint more condense passes than
        # ADR-051 §6 allows", and the bound is now the condense COUNT itself
        # (three per delivery, §6 amended the same day). Keeping the conjunct
        # left a whole class of over-norm deliveries with both levers shut:
        # measured at delivery tier on 2026-09-13 (arm B of the paired run,
        # `LLM_REVIEW_MAX_RETRIES=5`), a letter that entered the terminal loop
        # IN norm was re-grown to 308 body words / 2 pages by the terminal
        # corrector, `page-length` failed on the delivered PDF, and the floor
        # logged `fired=False pages_before=2` because no head condense had run
        # — the #547 class again, a detected overrun with the lever gated shut.
        # On this path the floor is the delivery's FIRST condense, not its
        # second, and the count bound is still satisfied.
        trigger = (
            m.page_count is not None
            and m.page_count > norm.letter_pages
            and not (cl.section_overrides or {})
        )
        if trigger:
            final_floor_fired = True
            # Calibrated target: the largest body word count THIS invocation
            # measured in-norm (a measured fact, ADR-062 clause 1) — falling
            # back to the region's feedforward budget when nothing fit yet.
            in_norm_words = [
                mm.word_count for mm in all_measures
                if mm.page_count is not None and mm.page_count <= norm.letter_pages
            ]
            target = (
                max(in_norm_words) if in_norm_words else norm.word_budget
            )
            previous = current
            condensed = None
            try:
                condensed = await _condense_call(
                    provider,
                    build_condense_prompt(
                        _subject_of(current),
                        target,
                        m.page_count,
                        letter_pages=norm.letter_pages,
                        # ADR-077 clause 3: the pins survive the shortening —
                        # by instruction here, by measurement on the report.
                        pinned_quotes=[pn.quote for pn in pins] or None,
                    ),
                    stage="letter_condense_final_floor",
                )
                current = condensed
                await _apply(current)
            except Exception as floor_err:
                # Fail-OPEN, exactly like the pre-verdict condense above: on
                # exception keep the pre-floor composition, log, and let the
                # invocation return normally (never fails generation).
                logger.warning(
                    "Final length floor condense failed for CL %s — keeping "
                    "the terminal composition: %s", cl.id, type(floor_err).__name__,
                )
                clog.debug(
                    "Final length floor condense failed for CL %s — keeping "
                    "the terminal composition: %s", cl.id, floor_err,
                )
                try:
                    await db.rollback()
                    await db.refresh(cl)
                    # v2 reads profile.profile_json after the loop (_finish); the rollback
                    # expired it too (MissingGreenlet on the next read) — refresh it with cl.
                    if profile is not None:
                        await db.refresh(profile)
                except Exception as restore_err:  # pragma: no cover - defensive
                    logger.warning(
                        "Final length floor rollback/restore failed for CL "
                        "%s: %s", cl.id, type(restore_err).__name__,
                    )
                    clog.debug(
                        "Final length floor rollback/restore failed for CL "
                        "%s: %s", cl.id, restore_err,
                    )
                current = previous
                condensed = None

            if condensed is not None:
                # ONE direct review round — NOT a fresh _terminal_review_letter
                # (which would reset the round budget and re-open the
                # condense head above). Exactly the terminal round's own
                # arguments; prefer_if always rides this round (#420 — it is
                # a condense-descendant round by construction).
                condensed_draft = current
                rounds += 1
                settled = await review_and_refine(
                    source=grounding_source,
                    draft=current,
                    generator_prompt_fn=_terminal_corrector_prompt_fn,
                    generator_system=terminal_corrector_system,
                    reviewer_prompt_fn=_reviewer_prompt,
                    reviewer_system=letter_loop_prompts(is_v2, letter_rules)[1],
                    provider=provider,
                    max_retries=LETTER_TERMINAL_REVIEW_MAX_RETRIES,
                    chain_id="letter_terminal_review",
                    # ADR-104 cl. 5(e): an advice entry's tagged point never opens a round.
                    advice_tags=letter_rules.advice_tags() if letter_rules is not None else (),
                    draft_shape_ok=letter_shape_ok,
                    # M5.4.2 (2): the floor's own review round runs the same
                    # corrector with the same budget as the two mounts above.
                    generator_max_tokens=CV_GENERATION_MAX_TOKENS,
                    retain_if=retain_if_fn,
                    load_bearing_fn=load_bearing_fn,
                    prefer_if=within_budget_fn,
                    signal_issues_fn=_limit_signal_fn,
                    checks_fn=_v2_checks,
                    on_settle=_record_settle,
                    **anchor_kwargs,
                )
                # 784:71: the floor round's patch ships unreviewed — a structural
                # defect keeps the reviewed condensed draft.
                floor_patch_rejected = _canon(settled) != _canon(
                    current
                ) and _reject_unreviewed_patch(current, settled, site="final_floor")
                if _canon(settled) != _canon(current) and not floor_patch_rejected:
                    current = settled
                    await _apply(current)
                    m2 = measure_cell["measured"]
                    if m2.page_count is not None and m2.page_count > norm.letter_pages:
                        # SELECTION: the post-condense review round re-grew
                        # the letter past the norm again — discard it and
                        # restore the condensed composition (the last
                        # measured in-norm-or-best-effort state this floor
                        # produced). A deterministic choice among
                        # compositions the loop already produced, keyed on a
                        # measured fact (the #420 prefer_if precedent, as new
                        # code — Option B survives only here, scoped to this
                        # one round, per the ADR).
                        #
                        # #664 / ADR-076 clause 3 amended 2026-09-11: the page
                        # count is not the FIRST fact this selection reads. On
                        # the 2026-09-05 delivery run the corrector's draft had
                        # REMOVED a manufactured limit and re-grown the letter
                        # past the norm, and this selection discarded it for the
                        # condensed composition that still carried the false
                        # sentence — that is what shipped. A length preference
                        # may never override a truth repair. Both compositions
                        # already exist; the only change is which fact is read
                        # first.
                        if _limits_ok(cl.letter_data) and not _limits_ok(
                            _subject_of(condensed_draft)
                        ):
                            final_floor_selection = "kept_corrector_limit_grounding"
                            logger.warning("LETTER_FINAL_FLOOR kept the corrector's %s-page draft "
                                "for CL %s over the %s-page norm: the condensed "
                                "composition states a limit the candidate never stated "
                                "and a length preference may not override a truth "
                                "repair (ADR-076 clause 3 amended 2026-09-11, #664)",
                                m2.page_count, cl.id, norm.letter_pages,
                            )
                            clog.debug(
                                "LETTER_FINAL_FLOOR kept the corrector's %s-page draft "
                                "for CL %s over the %s-page norm: the condensed "
                                "composition states a limit the candidate never stated "
                                "(%s), and a length preference may not override a truth "
                                "repair (ADR-076 clause 3 amended 2026-09-11, #664)",
                                m2.page_count, cl.id, norm.letter_pages,
                                ", ".join(sorted({
                                    f.concept for f in ungrounded_limits(
                                        _subject_of(condensed_draft),
                                        keyword_ledger, denied_concepts,
                                        named_gaps=named_gaps,
                                    )
                                })),
                            )
                            log_letter_final_floor(
                                cl.id, True, pages_before,
                                measure_cell["measured"].page_count, target,
                                final_floor_selection,
                            )
                            return await _finish(
                                current=current,
                                rounds=rounds,
                                reentry_exhausted=reentry_exhausted,
                                condense_state=condense_state,
                                floor_hits=floor_hits,
                                final_floor_fired=final_floor_fired,
                                final_floor_selection=final_floor_selection,
                                outcome_cell=outcome_cell,
                                pdf_cell=pdf_cell,
                                measure_cell=measure_cell,
                            )
                        corrector_hash = subject_hash(cl.letter_data)
                        corrector_pages = m2.page_count
                        corrector_draft = current

                        # ADR-076 clause 3 amended 2026-09-13 (#547 letter half,
                        # #673; ADR-051 §6's bound 2 -> 3 for THIS path only,
                        # ruling L-2/L-2b): where the truth key above does not
                        # separate the two compositions, the difference between
                        # them is content the corrector ADDED at the reviewer's
                        # own demand — on 2026-09-10 the floor's round surfaced
                        # Arbeitsvorbereitung, 5S and Supply Chain and this
                        # selection threw all three away to hold the page count
                        # (`target_words=235`; recurred 2026-09-11 with 254).
                        # Two accepted decisions fighting each other is the #547
                        # class, and #547's own resolution applies: act on the
                        # REPAIRED artefact instead of reverting to the
                        # unrepaired one. ONE further condense of the
                        # corrector's own composition — same calibrated target,
                        # same pins, the single composition site — and the
                        # repair and the DACH page norm both survive. Cost: +1
                        # condense call (~8 s) on this path, and the delivered
                        # letter's last write is an instruction-only rewrite
                        # that re-enters no verdict (the same accepted residual
                        # `kept_corrector` already carries; the settle-time cut
                        # in `_finish` still runs over it).
                        #
                        # The 2026-08-29 revert survives as the FALLBACK, on two
                        # conditions only, both of which leave the delivery no
                        # worse than before this change: the re-condense call
                        # raised, or its result is still over the norm AND no
                        # closer to it than the corrector's own draft.
                        #
                        # Guard on the truth fact in the other direction too: if
                        # the CORRECTOR's draft is the one carrying an invented
                        # limit, re-condensing it would carry that sentence
                        # forward, so the old revert is the right answer there.
                        recondensed = None
                        if _limits_ok(cl.letter_data):
                            try:
                                recondensed = await _condense_call(
                                    provider,
                                    build_condense_prompt(
                                        _subject_of(corrector_draft),
                                        target,
                                        corrector_pages,
                                        letter_pages=norm.letter_pages,
                                        pinned_quotes=[pn.quote for pn in pins] or None,
                                    ),
                                    stage="letter_condense_recondense_repair",
                                )
                            except Exception as recondense_err:
                                # Fail-OPEN, exactly like both condenses above.
                                logger.warning(
                                    "LETTER_FINAL_FLOOR re-condense of the corrector's "
                                    "repair failed for CL %s — falling back to the "
                                    "condensed composition: %s",
                                    cl.id, type(recondense_err).__name__,
                                )
                                clog.debug(
                                    "LETTER_FINAL_FLOOR re-condense of the corrector's "
                                    "repair failed for CL %s — falling back to the "
                                    "condensed composition: %s",
                                    cl.id, recondense_err,
                                )
                                try:
                                    await db.rollback()
                                    await db.refresh(cl)
                                    # v2 reads profile.profile_json after the loop (_finish); the rollback
                                    # expired it too (MissingGreenlet on the next read) — refresh it with cl.
                                    if profile is not None:
                                        await db.refresh(profile)
                                except Exception as restore_err:  # pragma: no cover
                                    logger.warning(
                                        "LETTER_FINAL_FLOOR re-condense rollback/restore "
                                        "failed for CL %s: %s", cl.id, type(restore_err).__name__,
                                    )
                                    clog.debug(
                                        "LETTER_FINAL_FLOOR re-condense rollback/restore "
                                        "failed for CL %s: %s", cl.id, restore_err,
                                    )
                                recondensed = None
                                recondense_failed = True
                            else:
                                recondense_failed = False
                        else:
                            recondense_failed = False

                        kept_recondense = False
                        if recondensed is not None:
                            current = recondensed
                            await _apply(current)
                            m3 = measure_cell["measured"]
                            kept_recondense = (
                                m3.page_count is None
                                or m3.page_count <= norm.letter_pages
                                or m3.page_count < corrector_pages
                            )
                            if kept_recondense:
                                # Adversarial finding (Nougat build 3, wt-adv-letter,
                                # probe B(ii)): the re-condense call is a SCOPED LLM
                                # REWRITE like the pre-verdict one above — instructed
                                # to keep "the same factual claims" and the fixed
                                # LETTER_REQUIRED_CONTENT list, but never told WHICH
                                # sentence is the reason this call exists (the
                                # coverage terms the corrector just added at the
                                # reviewer's own demand). Nothing downstream checked
                                # whether they survived: a fake provider whose
                                # re-condense response was in-norm but had silently
                                # dropped the added sentence still shipped labelled
                                # `recondensed_repair` — the exact claim ("the
                                # corrector's added coverage terms survive AND the
                                # norm holds", ruling L-2) the selection's own name
                                # asserts. This is the ADR-077 clause 3 pin pattern
                                # applied to coverage: a FACT check (ADR-062 clause
                                # 1), reusing the ledger's own coverage instrument
                                # (ADR-066), reported honestly rather than silently
                                # assumed. Fail-open is preserved — the recondensed,
                                # in-norm letter still ships (no worse than the
                                # fallback, which never carried these terms either)
                                # — but the selection value stops overclaiming.
                                from applire.services.keyword_ledger import (
                                    claimable_present_entries,
                                )

                                covered_before = {
                                    e.get("concept")
                                    for e in claimable_present_entries(
                                        _subject_of(corrector_draft), keyword_ledger
                                    )
                                }
                                covered_after = {
                                    e.get("concept")
                                    for e in claimable_present_entries(
                                        cl.letter_data, keyword_ledger
                                    )
                                }
                                lost_coverage = sorted(
                                    c for c in (covered_before - covered_after) if c
                                )
                                if lost_coverage:
                                    final_floor_selection = "recondensed_repair_lost_coverage"
                                    logger.warning("LETTER_FINAL_FLOOR re-condense for CL %s "
                                        "dropped %d claimable term(s) the corrector's "
                                        "repair had added — shipped anyway "
                                        "(fail-open, no worse than the pre-repair "
                                        "fallback) but NOT labelled recondensed_repair "
                                        "(#547 letter half, adversarial finding)",
                                        cl.id, len(lost_coverage),
                                    )
                                    clog.debug(
                                        "LETTER_FINAL_FLOOR re-condense for CL %s "
                                        "dropped claimable term(s) the corrector's "
                                        "repair had added: %s — shipped anyway "
                                        "(fail-open, no worse than the pre-repair "
                                        "fallback) but NOT labelled recondensed_repair "
                                        "(#547 letter half, adversarial finding)",
                                        cl.id, ", ".join(lost_coverage),
                                    )
                                else:
                                    final_floor_selection = "recondensed_repair"
                                logger.warning(
                                    "LETTER_FINAL_FLOOR re-condensed the corrector's "
                                    "repair for CL %s instead of discarding it: "
                                    "corrector_hash=%s corrector_pages=%s "
                                    "recondensed_hash=%s recondensed_pages=%s "
                                    "target_words=%s selection=%s (ADR-076 clause 3 "
                                    "amended 2026-09-13, ADR-051 §6 bound 3, #547 "
                                    "letter half)",
                                    cl.id, corrector_hash, corrector_pages,
                                    subject_hash(cl.letter_data),
                                    m3.page_count, target, final_floor_selection,
                                )

                        if not kept_recondense:
                            current = condensed_draft
                            await _apply(current)
                            final_floor_selection = (
                                "reverted_to_condensed_after_failed_recondense"
                                if recondense_failed
                                else "reverted_to_condensed"
                            )
                            logger.warning(
                                "LETTER_FINAL_FLOOR selection reverted CL %s: "
                                "corrector_hash=%s corrector_pages=%s "
                                "condensed_hash=%s condensed_pages=%s selection=%s",
                                cl.id, corrector_hash, corrector_pages,
                                subject_hash(cl.letter_data),
                                measure_cell["measured"].page_count,
                                final_floor_selection,
                            )
                    else:
                        final_floor_selection = "kept_corrector"
                elif floor_patch_rejected:
                    final_floor_selection = "kept_condensed_patch_rejected"
                else:
                    # The review round settled on the condensed draft
                    # unchanged (approved, or every settle path returned it
                    # untouched) — it ships as this floor's result either way.
                    final_floor_selection = "kept_corrector"
                log_letter_final_floor(
                    cl.id, True, pages_before,
                    measure_cell["measured"].page_count, target,
                    final_floor_selection,
                )
            else:
                # The floor's own condense call failed — fail-open, nothing
                # to select between.
                log_letter_final_floor(
                    cl.id, True, pages_before, pages_before, target, "none"
                )
        else:
            log_letter_final_floor(
                cl.id, False, pages_before, pages_before, None, "none"
            )

    return await _finish(
        current=current,
        rounds=rounds,
        reentry_exhausted=reentry_exhausted,
        condense_state=condense_state,
        floor_hits=floor_hits,
        final_floor_fired=final_floor_fired,
        final_floor_selection=final_floor_selection,
        outcome_cell=outcome_cell,
        pdf_cell=pdf_cell,
        measure_cell=measure_cell,
    )


# ---------------------------------------------------------------------------
# ADR-039: ATS audit persistence helpers (letter twin of services/cv.py)
# ---------------------------------------------------------------------------


async def _latest_keyword_ledger(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    profile_json: dict | None = None,
    user_id: uuid.UUID | None = None,
) -> list[dict] | None:
    """Return the latest non-deleted GapAnalysis Keyword Ledger for *job_id* (ADR-048/US203).

    THE ledger read for the whole letter chain — generation and the ATS report
    both come through here (letter twin of ``services/cv.py``); ``None`` for
    legacy pre-E037 rows (then all missing keywords default to honest-gap).

    #592 / ADR-048 amended: re-derived against the CURRENT vault here, so a
    DO-NOT-CLAIM list can never contradict the profile the writer is handed —
    see :func:`keyword_ledger.refresh_persist_and_rescore`. **#670 / ADR-048 amended
    2026-09-05: no longer read-only.** The refreshed row, the match score and the Gaps
    screen are persisted here, so the number the candidate sees matches the letter they
    are about to receive.
    """
    from applire.models.gap import GapAnalysis
    from applire.models.profile import MasterProfile

    # ADR-092: the newest gap analysis of THIS owner on the shared posting.
    uid = resolve_user_id(user_id, site="cover_letter._latest_keyword_ledger")
    result = await db.execute(
        select(GapAnalysis)
        .where(
            GapAnalysis.job_analysis_id == job_id,
            GapAnalysis.user_id == uid,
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
        gap, profile_json, db, seam="letter ledger read"
    )


async def _label_application(db: AsyncSession, cl: GeneratedCoverLetter):
    """The letter owner's application on the letter's posting — the carrier of
    THEIR role/company labels for the audit's non-claim names (ADR-092 cl. 5f).

    Fail-safe like the pin load: a lookup error audits with the posting's own
    names only (``non_claim_names_for_job(job, None)``)."""
    try:
        from applire.services.application import get_application_for_job

        return await get_application_for_job(cl.job_analysis_id, cl.user_id, db)
    except Exception as _exc:
        logger.error("label application lookup failed for cover letter %s (%s)", cl.id, type(_exc).__name__)
        clog.debug("label application lookup failed for cover letter %s", cl.id, exc_info=True)
        return None


async def _letter_truth_audit(
    profile_json: dict,
    letter_data: dict,
    *,
    form_inputs: dict | None,
    document_language: str | None,
    keyword_ledger: list[dict] | None = None,
    job_context: list[str] | None = None,
) -> dict | None:
    """ADR-099 cl. 4(b) — the ONE truthfulness instrument of a letter: the truth
    round in generation and the delivered report call this with the same provider,
    form inputs, document language and (ADR-100 M-3) the job's keyword ledger,
    whose verified backing quotes the Oracle reads. Never raises."""
    from applire.services.oracle.selfaudit import build_self_audit_report

    return await build_self_audit_report(
        profile_json,
        letter_data=letter_data,
        provider=get_provider(),
        form_inputs=form_inputs,
        document_language=document_language,
        keyword_ledger=keyword_ledger,
        # SG-20: the job context of this letter's posting (None before migration 0096)
        job_context=job_context,
    )


async def _in_loop_letter_critic(cl, db: AsyncSession, letter_data: dict) -> list:
    """ADR-099 cl. 8: one Pass-B run on the composed letter before the terminal
    review; persists ``critic_report`` and returns the ``numeric_inconsistency``
    advisories for the corrector. Never raises."""
    from applire.providers.llm.debug_log import current_call_site

    prior = current_call_site()[0]
    try:
        report = await _run_letter_critic(cl, db, letter_data, restore_stage=prior)
        cl.critic_report = report.model_dump(mode="json")
        return [a for a in report.advisories or []
                if a.kind == "numeric_inconsistency" and a.letter_state]
    except Exception as _exc:
        logger.error("in-loop outcome critic failed for cover letter %s — critic_report left NULL (%s)", cl.id, type(_exc).__name__)
        clog.debug("in-loop outcome critic failed for cover letter %s — critic_report left NULL", cl.id, exc_info=True)
        cl.critic_report = None
        return []


def _letter_critic_fn(advisories: list, tool_facts: list | None = None, language: str | None = None):
    """The critic's numeric inconsistencies as ADVISORY letter findings (residue S,
    ADR-099 cl. 8). Rides only while the letter still carries the quoted
    sentence (a presence fact); the profile value is never pasted — the corrector
    re-reads the candidate profile.

    R4-1 (founder 2026-11-07): when the finding is about a tool with a TOOL
    DURATIONS fact (the tool named whole-token in the advisory's concept or the
    quoted sentence), the finding names THAT fact's allowed wording
    (``ToolDuration.allowed_wordings`` — the block's own producer), so the critic
    and the duration line can no longer point the corrector at two figures
    (ux-audit-4 Felix: the reviser kept "over 10 years" "because the system line
    allows" it, against the critic)."""
    from applire.services.ats_audit import _norm, surface_present_whole_token
    from applire.services.reviewer import CheckFinding

    def _duration_rule(concept: str, state: str) -> str:
        hay = _norm(f"{concept} {state}")
        for f in tool_facts or []:
            if not surface_present_whole_token(f.tool, hay):
                continue
            allowed = f.allowed_wordings(language)
            if not allowed:
                return f" For {f.tool} state no duration."
            own = (
                "the candidate's own figure" if f.stated_years is not None
                else "the candidate's own start" if f.stated_start is not None
                else "the duration reference"
            )
            return (
                f" For {f.tool} use {own}: "
                + " or ".join(f'"{w}"' for w in allowed)
                + " — or no duration."
            )
        return ""

    def fn(draft: dict) -> list:
        paras = ((draft or {}).get("body") or {}).get("paragraphs") or []
        hay = " ".join(p for p in paras if isinstance(p, str)).casefold()
        out = []
        for a in advisories[:2]:   # the letter's per-family cap
            state = (a.letter_state or "").strip()
            if not state or state.casefold() not in hay:
                continue
            out.append(CheckFinding(
                check="letter.critic_numeric",
                text=(
                    f'The sentence "{state}" states a figure for {a.concept} that differs '
                    "from the CV. Re-read the candidate profile and state the figure the "
                    "profile records, or drop the figure; never add a fact."
                    + _duration_rule(str(a.concept or ""), state)
                ),
                blocking=False,
                subjects=(state,),
            ))
        return out

    return fn


class _SkipLetterCritic(Exception):
    """Control flow only: the generation path's critic ran in the loop."""


async def _run_letter_critic(cl, db: AsyncSession, letter_for_critic: dict, *, restore_stage: str):
    """ADR-060 Pass B on ``letter_for_critic`` and the CV the user has for this
    job — one implementation for the in-loop run (ADR-099 cl. 8) and the
    re-audit doors. Raises on failure; callers are fail-open."""
    from applire.providers.llm.debug_log import set_stage as _set_llm_log_stage
    from applire.services.outcome_critic import run_pass_b

    from applire.services.application import get_application_for_job

    job_row = await db.get(JobAnalysis, cl.job_analysis_id)
    critic_application = await get_application_for_job(
        cl.job_analysis_id, cl.user_id, db
    )
    ledger = await _latest_keyword_ledger(db, cl.job_analysis_id, user_id=cl.user_id)
    audited_letter = letter_for_critic

    # Pass B needs BOTH documents (ADR-060 amended 2026-07-30). Resolution
    # corrected 2026-07-31 (third amendment / SF-CRITIC.10): resolving the
    # CV EXCLUSIVELY via flow.generated_cv_id starved this pass on every
    # direct-generation path — that field is populated only by an explicit
    # flow-advance-to-complete with the CV as artifact_id, which a direct
    # generate_cv call (charter runs; agent-door runs that never advance
    # the flow) never performs. Run-11 ground truth: `ran:false,
    # reason:missing_cv` persisted while a ready CV for the same job sat
    # two minutes away. Fallback is deterministic: the latest ready
    # GeneratedCV for the SAME job_analysis_id. Both paths log which one
    # resolved, so a starved run is diagnosable from the log alone.
    cv_record = None
    flow_result = await db.execute(
        select(FlowSession).where(
            FlowSession.job_id == cl.job_analysis_id,
            FlowSession.user_id == cl.user_id,
            FlowSession.deleted_at.is_(None),
        )
    )
    flow = flow_result.scalar_one_or_none()
    if flow is not None and flow.generated_cv_id is not None:
        cv_record = await owned_row(
            db, GeneratedCV, flow.generated_cv_id, cl.user_id, live=False
        )
    if cv_record is None:
        fallback_result = await db.execute(
            select(GeneratedCV)
            .where(
                GeneratedCV.job_analysis_id == cl.job_analysis_id,
                GeneratedCV.user_id == cl.user_id,
                GeneratedCV.status == CVGenerationStatus.ready.value,
            )
            .order_by(GeneratedCV.created_at.desc())
            .limit(1)
        )
        cv_record = fallback_result.scalar_one_or_none()
        if cv_record is not None:
            logger.info(
                "outcome critic (letter mount): CV resolved via latest-ready "
                "fallback for job %s (flow link absent — SF-CRITIC.10)",
                cl.job_analysis_id,
            )
    else:
        logger.info(
            "outcome critic (letter mount): CV resolved via flow.generated_cv_id"
        )

    # The critic must judge the CV the user actually has — overrides
    # applied, exactly as the render path does (the letter side already
    # applied its own overrides above; asymmetry found 2026-07-31).
    cv_tailored: dict | None = None
    if cv_record is not None:
        cv_tailored = cv_record.tailored_data
        if cv_record.section_overrides:
            from applire.schemas.cv import TailoredCVData
            from applire.services.cv_section_editor import (
                apply_overrides_to_tailored,
            )

            try:
                cv_tailored = apply_overrides_to_tailored(
                    TailoredCVData.model_validate(cv_record.tailored_data),
                    cv_record.content_snapshot,
                    cv_record.section_overrides,
                ).model_dump(mode="json")
            except Exception:
                # Advisory pass: a row that fails strict validation (legacy
                # shape) is judged un-overridden rather than not at all.
                logger.warning(
                    "outcome critic (letter mount): could not apply CV "
                    "section overrides for %s — judging the raw "
                    "tailored_data instead",
                    cv_record.id,
                )

    from applire.services.jd_excerpt import build_jd_excerpt

    critic_provider = get_provider()
    # Build-2 contract 2 (the stage-label leak, #538/#539 pattern): this
    # function set `letter_audit` at its head (line ~2752) and `set_stage`
    # is imperative — it never restores — so the critic's OWN calls were
    # logged under `letter_audit`. Measured on the 2026-09-05 delivery run:
    # every Pass-B record carried the audit's label, which is why the
    # inventory read 165/165 outcome-critic records mislabelled. Set it
    # here and put the audit's label back afterwards, so anything later in
    # this function stays attributed to the audit.
    _set_llm_log_stage("outcome_critic")
    try:
        critic_report = await run_pass_b(
            cv_tailored=cv_tailored,
            letter_data=audited_letter,
            keyword_ledger=ledger,
            # ADR-092 cl. 5(f): the owner's own label for the posting.
            job_role_title=(
                effective_posting_labels(job_row, critic_application)[0]
                if job_row else None
            ),
            jd_excerpt=build_jd_excerpt(job_row.raw_text) if job_row else None,
            provider=critic_provider,
        )
    finally:
        _set_llm_log_stage(restore_stage)
    return critic_report


def _not_admitted(exc: BaseException) -> bool:
    """See services/cv.py:_not_admitted."""
    from applire.services.allowance import AdmissionRefused

    return isinstance(exc, AdmissionRefused)


async def _update_ats_report_letter(
    cl: GeneratedCoverLetter,
    db: AsyncSession,
    pdf: bytes | None = None,
    pins: list | None = None,
    truth_floor_hits: set | frozenset = frozenset(),
    terminal_review=None,
    critic: bool = True,
    keep_reports_on_failure: bool = False,
) -> bool:
    """ADR-039 — letter twin of services/cv.py:_update_ats_report.

    Engine errors leave ats_report NULL, never raise — an audit failure must
    NEVER fail or alter generation status.

    Deliberately wipes any previous report on error: ADR-039 forbids a persisted
    report describing a document state it was not computed from (no stale reports).
    A NULL report is always preferable to a report computed from old content.

    Args:
        cl:  The cover letter ORM object (already in *db*'s session).
        db:  The active async session.
        pdf: Pre-rendered PDF bytes from the generation path's smoke render.
             When provided, the render is reused and no second Playwright
             launch is needed.  The BackgroundTasks patch path leaves this
             None, triggering a fresh render inside the try block.

    E057 adversarial review Finding 3 (ADR-079 clause 8, the letter mount
    of services/cv.py's own docx_ats_report block): also computes and
    persists `docx_ats_report` — the ADR-039 audit of the `.docx` EXPORT, a
    SEPARATE column from `ats_report` that can legitimately diverge from it
    (ADR-079 clause 2: the `.docx` is a second artefact, not a second
    renderer). This is the single audit-and-persist seam for the letter,
    reached by all three callers (generation, section-editor re-audit,
    agent-authored re-audit), so the stored `.docx` report can never be
    stale relative to `letter_data`/`section_overrides` — and a database
    write stays out of the `GET /docx` endpoint. It is a FOURTH,
    independent try block (own paragraph below): both never-raise rules
    above apply to it exactly as they apply to `ats_report` — an engine
    error leaves `docx_ats_report` NULL and never fails or alters
    generation status, and any previous `docx_ats_report` is wiped on
    error for the same ADR-039 reason.
    """
    # Re-check of unchanged content: see services/cv.py:_update_ats_report.
    _previous_truth = cl.truthfulness_report if keep_reports_on_failure else None
    _previous_critic = cl.critic_report if keep_reports_on_failure else None
    # Stage relabel (#539 evidence-run refuter observation, letter mount of the
    # #538 finding): without this, the audit tail's own LLM calls (Oracle
    # sentence triage, outcome critic Pass B) inherit the LAST chain's stage
    # label from the contextvar — `letter_terminal_review` on the 2026-08-16
    # run — and every log-based per-chain count silently misclassifies them.
    from applire.providers.llm.debug_log import set_stage as _set_llm_log_stage

    _set_llm_log_stage("letter_audit")
    # #563 (D): read the report about to be replaced BEFORE replacing it — the
    # re-audit doors run no terminal review, and dropping the check there would let a
    # later section edit launder a letter that shipped on an exhausted review.
    previous_report = cl.ats_report if isinstance(cl.ats_report, dict) else None
    # MD-G9 (adv/holds D-3/D-5): the hold standing before this audit, and the
    # terminal-review row an earlier ATS failure kept (see services/cv.py).
    from applire.services import audit_state as _audit_state
    from applire.services.cv import _kept_terminal_row
    from applire.services.review_signals import open_points_check as _open_points_check

    _carried = _open_points_check(cl)
    # Sorbet F-9: the pending marker this re-check starts under (see services/cv.py).
    _started_marker = _audit_state.started_marker(cl)
    if previous_report is None and _audit_state.terminal_row(cl) is not None:
        previous_report = {"checks": [_audit_state.terminal_row(cl)]}
    _terminal_kept: dict | None = None
    _audit_reason: str | None = None
    ledger: list[dict] | None = None  # read in the ATS block; the truth audit reuses it
    try:
        from applire.services.ats_audit import audit_cover_letter, non_claim_names_for_job
        from applire.services.cover_letter_pdf import render_pdf

        pdf = pdf if pdf is not None else await render_pdf(cl.id, user_id=cl.user_id)
        job = await db.get(JobAnalysis, cl.job_analysis_id)
        letter_data = _apply_section_overrides(cl.letter_data, cl.section_overrides or {})
        # ADR-048 / US203: the latest Keyword Ledger buckets each MISSING keyword as
        # missing-claimable vs missing-honest-gap (legacy rows have none → all honest-gap).
        ledger = await _latest_keyword_ledger(db, cl.job_analysis_id, user_id=cl.user_id)
        # #249 run-4: same shared-predicate guard as the CV path — a keyword with a
        # literal vault tie never lands in present_unsupported (one vocabulary).
        from applire.services.ats_audit import grounding_vault_index, profile_employer_names
        from applire.services.keyword_ledger import profile_literal_corpus

        profile_row = await db.get(MasterProfile, cl.profile_id)
        vault_text_norm = (
            profile_literal_corpus(profile_row.profile_json if profile_row else None)
            or None
        )
        # E056/ADR-077 clauses 2+3+5: pin presence rides the letter report on
        # every door. The generation door passes its pins (+ any truth-floor
        # hits); the section-edit/agent re-audit doors load them here so no
        # door is forgotten (SF-PIN.5's rule-against-one-of-N, letter mount).
        if pins is None:
            pins = []
            try:
                from applire.services.application import get_application_for_job
                from applire.services.fact_pins import load_pins

                _pin_app = await get_application_for_job(
                    cl.job_analysis_id, cl.user_id, db
                )
                if _pin_app is not None and _pin_app.pinned_facts:
                    pins = load_pins(_pin_app)
            except Exception as _exc:
                logger.error(
                    "fact-pin load failed during letter audit for %s — "
                    "auditing without pins (ADR-077 fail-safe) (%s)", cl.id, type(_exc).__name__,
                )
                clog.debug(
                    "fact-pin load failed during letter audit for %s — "
                    "auditing without pins (ADR-077 fail-safe)", cl.id, exc_info=True,
                )
        cl.ats_report = audit_cover_letter(
            pdf,
            letter_data,
            list(job.keywords or []) if job else [],
            ledger,
            vault_text_norm=vault_text_norm,
            pins=pins,
            truth_floor_hits=set(truth_floor_hits),
            terminal_review=terminal_review,
            previous_report=previous_report,
            vault_index=grounding_vault_index(profile_row.profile_json if profile_row else None),
            # ADR-094 clause L (ruling W2-1b): the v2 letter carries the CV's
            # `document-language` row — red in the pre-download review when the
            # delivered letter is not in its language; never a block. v1 passes
            # None (report unchanged).
            document_language=(
                cl.document_language if _letter_pipeline_now() == "v2" else None
            ),
            # ADR-090 am. 2026-09-26 (WP-R): the posting's title/employer are no claim
            # (the audit adds the letter's own recipient.company).
            non_claim=non_claim_names_for_job(job, await _label_application(db, cl)),
            # 786:47 (WP-T hunk): the employer-name repetition advisory.
            employer_names=profile_employer_names(profile_row.profile_json if profile_row else None),
        ).model_dump()
    except Exception as _exc:
        logger.error("ATS audit failed for cover letter %s — ats_report left NULL (%s)", cl.id, type(_exc).__name__)
        clog.debug("ATS audit failed for cover letter %s — ats_report left NULL", cl.id, exc_info=True)
        cl.ats_report = None
        _audit_reason = "render_failed"
        _terminal_kept = _kept_terminal_row(terminal_review, previous_report)
    # E043/US246 (ADR-052 §4): truthfulness self-audit rides the same commit as
    # the artifact + ATS report (letter twin of services/cv.py). Deterministic-
    # only, non-fatal, never gates delivery.
    try:
        from applire.services.oracle.selfaudit import build_self_audit_report

        profile_row = await db.get(MasterProfile, cl.profile_id)
        audited = _apply_section_overrides(cl.letter_data, cl.section_overrides or {})
        # ADR-068 clause 7: the JD-resolved OUTPUT language (ADR-038,
        # ``resolve_jd_language`` — the same value the writer generated this
        # letter in, see e.g. line ~662's ``detected_language =
        # resolve_jd_language(job)``) is this document's own language for the
        # cross-language judgement seam. A job-less audit (job row missing/
        # deleted) leaves it ``None`` — the seam then stays off, fail-open,
        # exactly like the pre-ADR-068 report.
        judgement_job = await db.get(JobAnalysis, cl.job_analysis_id)
        # ADR-100 M-3: the job ledger (its verified backing quotes). The ATS block
        # above may have failed before reading it (a PDF render error) — the
        # truth audit needs no PDF, so it reads the ledger itself then; a ledger
        # that cannot be read audits against the vault alone.
        if ledger is None:
            try:
                ledger = await _latest_keyword_ledger(db, cl.job_analysis_id, user_id=cl.user_id)
            except Exception as _exc:
                logger.error("letter truth audit: keyword ledger unavailable for %s (%s)", cl.id, type(_exc).__name__)
                clog.debug("letter truth audit: keyword ledger unavailable for %s", cl.id, exc_info=True)
        _new_truth = await _letter_truth_audit(
            profile_row.profile_json if profile_row else {},
            audited,
            # B3-10 (WP-FO): what the candidate typed into THIS letter's form is
            # their own statement for this letter — neutral, never vault evidence.
            form_inputs=cl.pre_gen_inputs or None,
            # E054 clause 3a/3b: the record's PINNED language — never a fresh
            # resolve, which could diverge after a mid-run override flip.
            document_language=(
                cl.document_language
                or (resolve_jd_language(judgement_job) if judgement_job else None)
            ),
            keyword_ledger=ledger,
            # SG-20: the job context of this letter's posting (None before migration 0096)
            job_context=getattr(judgement_job, "job_context", None),
        )
        # None = the self-audit could not run (it never raises).
        cl.truthfulness_report = _new_truth if _new_truth is not None else _previous_truth
        if _new_truth is None:
            _audit_reason = _audit_reason or "audit_unavailable"
        from applire.services.oracle import incomplete_reason as _oracle_incomplete_reason  # MD-G13
        _audit_reason = _audit_reason or _oracle_incomplete_reason(_new_truth)
        # #803 reopened (WP-T build 7, MD7-2): a letter term the Oracle's sentence
        # triage placed in a sentence about the employer joins the neutral
        # employer-sentence row (ats_audit owns the rule; never raises).
        from applire.services.ats_audit import apply_letter_employer_facts

        cl.ats_report = apply_letter_employer_facts(cl.ats_report, cl.truthfulness_report)
    except Exception as _exc:
        _audit_reason = _audit_reason or (_exc.code if _not_admitted(_exc) else "audit_failed")
        if _not_admitted(_exc):
            logger.info("Truthfulness self-audit for cover letter %s not run: model work not admitted (%s)", cl.id, _exc.code)
        else:
            logger.error(
                "Truthfulness self-audit failed for cover letter %s — report left NULL (%s)", cl.id, type(_exc).__name__
            )
            clog.debug(
                "Truthfulness self-audit failed for cover letter %s — report left NULL", cl.id, exc_info=True
            )
        cl.truthfulness_report = _previous_truth
    # MD-G9: the audit seam's last word on this content (see services/cv.py).
    _audit_ran = cl.ats_report is not None and (
        _audit_reason is None
        or (keep_reports_on_failure and _audit_reason not in ("render_failed", "placement_unavailable")
            and cl.truthfulness_report is not None)
    )
    # Sorbet F-9: a newer save replaced the marker this re-check started under —
    # write nothing (that save's re-check is queued; see services/cv.py).
    if not await _audit_state.claim_settle(db, cl, _started_marker):
        _doc_id = cl.id
        await db.rollback()
        await db.refresh(cl)  # the caller holds the stored state (the newer save's)
        logger.info("Cover letter %s: re-check outdated by a newer save, result not written", _doc_id)
        return False
    _audit_state.record_audit(
        cl, ran=_audit_ran, reason=_audit_reason, carried=_carried, terminal=_terminal_kept,
    )
    # ADR-060 Pass B (amended 2026-07-30, #322): the outcome critic's
    # cross-document coherence advisory rides the same commit as the
    # artifact + the two reports above. A SEPARATE try block, deliberately
    # independent of the ats_report block's local variables (like the
    # truthfulness block above it) — a render_pdf/audit failure earlier in
    # this function must never take the critic down with it, or vice versa.
    # Non-fatal, never gates delivery; see run_pass_b's own docstring for the
    # full set of short-circuits (SF-CRITIC.1/.8).
    try:
        # ADR-099 cl. 8 (WP-B): generation runs this critic in the loop, before the
        # terminal review (``critic=False`` here — no extra call); the doors keep it.
        if not critic:
            raise _SkipLetterCritic
        critic_report = await _run_letter_critic(
            cl, db, _apply_section_overrides(cl.letter_data, cl.section_overrides or {}),
            restore_stage="letter_audit",
        )
        if _previous_critic is not None and critic_report.reason == "judgement_error":
            # The re-check's judgement call failed: the stored verdict stands.
            pass
        else:
            cl.critic_report = critic_report.model_dump(mode="json")
    except _SkipLetterCritic:
        pass
    except Exception as _exc:
        if _not_admitted(_exc):
            logger.info("Outcome critic Pass B for cover letter %s not run: model work not admitted (%s)", cl.id, _exc.code)
        else:
            logger.error(
                "Outcome critic Pass B failed for cover letter %s — critic_report left NULL (%s)",
                cl.id, type(_exc).__name__,
            )
            clog.debug(
                "Outcome critic Pass B failed for cover letter %s — critic_report left NULL",
                cl.id, exc_info=True,
            )
        cl.critic_report = _previous_critic
    # ADR-079 clause 8 (E057 adversarial review Finding 3): the .docx
    # export's OWN ATS audit — NEVER writes ats_report (the PDF's column);
    # the two artefacts can legitimately diverge (ADR-079 clause 2: a
    # second artefact, not a second renderer). Computed HERE rather than in
    # get_cover_letter_docx (a GET must never write) so the persisted
    # report can never be stale relative to letter_data/section_overrides
    # — every commit that can change either runs through this same
    # function. Renders via _prepare_cover_letter_docx_render — the SAME
    # preparation get_cover_letter_docx uses to serve the bytes a user
    # actually downloads, so this audits the DELIVERED document, never a
    # differently-prepared stand-in (see that helper's docstring). Mirrors
    # services.cv.py::_update_ats_report's own docx block.
    # A SEPARATE try block, deliberately independent of the other three
    # blocks' locals (same rule as the critic block above): a docx-audit
    # failure must never take the PDF audit down, or vice versa — every
    # value it needs is recomputed fresh here, never read from ats_report's
    # own locals, which may be unset if that block raised before reaching
    # them.
    try:
        from applire.services.ats_audit import non_claim_names_for_job
        from applire.services.office_export.extract import audit_cover_letter_docx

        # #563 (D): own lineage, own carry-forward (never the PDF report's).
        previous_docx_report = (
            cl.docx_ats_report if isinstance(cl.docx_ats_report, dict) else None
        )
        from applire.services.office_export.letter_docx import render_letter_docx

        (
            docx_letter, docx_lang, docx_accent, docx_signature_bytes,
        ) = await _prepare_cover_letter_docx_render(cl, db)
        # ADR-085 / ruling 14: the same origin-derived mark get_cover_letter_docx
        # stamps, so the audited bytes stay the served bytes (see the CV twin).
        from applire.services.pdf_provenance import digital_source_type_for_origin

        docx_bytes = render_letter_docx(
            docx_letter, lang=docx_lang, accent_color=docx_accent,
            signature_bytes=docx_signature_bytes,
            digital_source_type=digital_source_type_for_origin(cl.origin),
        )

        docx_job = await db.get(JobAnalysis, cl.job_analysis_id)
        # ADR-048 / US203: same Keyword Ledger bucketing as the PDF audit —
        # recomputed here rather than reused from the ats_report block
        # above, deliberately (see the paragraph comment).
        docx_ledger = await _latest_keyword_ledger(
            db, cl.job_analysis_id, user_id=cl.user_id
        )
        from applire.services.ats_audit import grounding_vault_index
        from applire.services.keyword_ledger import profile_literal_corpus

        docx_profile_row = await db.get(MasterProfile, cl.profile_id)
        docx_vault_text_norm = (
            profile_literal_corpus(docx_profile_row.profile_json if docx_profile_row else None)
            or None
        )
        # E056/ADR-077: the application's active fact pins, loaded the same
        # fail-safe way the ats_report block loads them when its own
        # `pins` parameter is None — a pin load failure audits without
        # pins, never fails the docx audit.
        docx_pins: list = []
        try:
            from applire.services.application import get_application_for_job
            from applire.services.fact_pins import load_pins

            docx_pin_app = await get_application_for_job(
                cl.job_analysis_id, cl.user_id, db
            )
            if docx_pin_app is not None and docx_pin_app.pinned_facts:
                docx_pins = load_pins(docx_pin_app)
        except Exception as _exc:
            logger.error(
                "fact-pin load failed during .docx ATS audit for cover "
                "letter %s — auditing without pins (ADR-077 fail-safe) (%s)", cl.id, type(_exc).__name__,
            )
            clog.debug(
                "fact-pin load failed during .docx ATS audit for cover "
                "letter %s — auditing without pins (ADR-077 fail-safe)", cl.id, exc_info=True,
            )

        cl.docx_ats_report = audit_cover_letter_docx(
            docx_bytes,
            docx_letter.model_dump(),
            list(docx_job.keywords or []) if docx_job else [],
            docx_ledger,
            vault_text_norm=docx_vault_text_norm,
            pins=docx_pins,
            truth_floor_hits=set(truth_floor_hits),
            terminal_review=terminal_review,
            previous_report=previous_docx_report,
            vault_index=grounding_vault_index(
                docx_profile_row.profile_json if docx_profile_row else None
            ),
            non_claim=non_claim_names_for_job(  # WP-R, same names as the PDF report
                docx_job, await _label_application(db, cl)
            ),
        ).model_dump()
    except Exception as _exc:
        logger.error(
            "docx ATS audit failed for cover letter %s — docx_ats_report left NULL (%s)",
            cl.id, type(_exc).__name__,
        )
        clog.debug(
            "docx ATS audit failed for cover letter %s — docx_ats_report left NULL",
            cl.id, exc_info=True,
        )
        cl.docx_ats_report = None
    # T-7 (ADR-100 am.): a sentence that states a lack of an item the profile holds is a
    # code fact about the delivered TEXT, not about the review that produced it — every
    # audit door (generation, re-check, section edit, take-out, agent render) computes it
    # on the text that ships; the hold reads it (review_signals.held_limit_points).
    cl.ats_report = await _with_held_item_limits(cl, db)
    # ADR-099 cl. 4(d)/5 (WP-B): every audit door carries the delivery state;
    # cl. 7: a "behalten" on the letter's page card decides its length row.
    from applire.services.ats_audit import decide_kept_letter_page_length
    from applire.services.finding_registry import apply_delivery

    cl.ats_report = apply_delivery(
        decide_kept_letter_page_length(cl.ats_report, getattr(cl, "review_state", None)),
        review_degradation=getattr(cl, "review_degradation", None),
        previous=previous_report, origin=getattr(cl, "origin", None),
    )
    await db.commit()
    return True


async def _with_held_item_limits(cl: GeneratedCoverLetter, db: AsyncSession) -> dict | None:
    """The letter's report with ``held_item_limits`` computed on the delivered text and
    the letter's profile. A NULL report stays NULL (the "not re-checked" hold carries
    the points that stood); a profile that cannot be read leaves the field unset —
    never an empty list that would read as "none found"."""
    report = cl.ats_report
    if not isinstance(report, dict):
        return report
    out = {k: v for k, v in report.items() if k != "held_item_limits"}
    try:
        from applire.services.limit_grounding import held_limit_notes

        profile_row = await db.get(MasterProfile, cl.profile_id)
        if profile_row is None:
            return out
        out["held_item_limits"] = held_limit_notes(
            _apply_section_overrides(cl.letter_data, cl.section_overrides or {}),
            profile_row.profile_json,
        )
    except Exception as _exc:
        logger.error("held-item limit check failed for cover letter %s (%s)", cl.id, type(_exc).__name__)
        clog.debug("held-item limit check failed for cover letter %s", cl.id, exc_info=True)
    return out


async def _update_ats_report_letter_by_id(cl_id: uuid.UUID, *, user_id: uuid.UUID | None = None) -> None:
    """BackgroundTasks entrypoint — own session (request session gone by run time)."""
    from applire.services.review_state import document_lock  # ADR-090: serialise with review actions

    uid = resolve_user_id(user_id, site="cover_letter._update_ats_report_letter_by_id")
    with ownership.owner_context(uid):
        async with document_lock("cover_letter", cl_id), AsyncSessionLocal() as db:
            cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid, live=False)
            if cl is not None:
                await _update_ats_report_letter(cl, db)


async def get_cover_letter_ats_report(cl_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None) -> "ATSReportResponse":
    """Return the persisted ATS report for a cover letter (ADR-039).

    Raises LookupError if the cover letter is not found (→ 404 in the router).
    """
    from applire.schemas.ats import ATSReport, ATSReportResponse

    uid = resolve_user_id(user_id, site="cover_letter.get_cover_letter_ats_report")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")
    # E037 PQ #2 hardening: a non-conforming stored report must degrade to report:null,
    # never raise (which would surface as an HTTP 500 the frontend can't recover from).
    report = None
    if cl.ats_report:
        try:
            # WP-L (RULING L-1): a held letter's terminal-review row is served as the
            # joined open-points check — the card, the hold and the agent read one row.
            from applire.services.review_signals import with_open_points_check

            report = ATSReport.model_validate(with_open_points_check(cl.ats_report, cl))
        except Exception:
            logger.warning(
                "Stored ATS report for cover letter %s is malformed — returning report=null",
                cl.id,
            )
            report = None
    from applire.services.review_state import load_state
    from applire.services import audit_state
    from applire.services.truthfulness_summary import summarize

    return ATSReportResponse(document_id=cl.id, status=cl.status, report=report,
                             review_state=load_state(cl.review_state),
                             # ADR-058 amended 2026-09-26 (ruling A-1): both doors.
                             truthfulness=summarize(cl.truthfulness_report,
                                                    cl.ats_report),
                             # Sorbet F-8: the saved version's re-check is still running.
                             audit_pending=audit_state.pending(cl))


async def get_cover_letter_truthfulness_report(
    cl_id: uuid.UUID, db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> "TruthfulnessReportResponse":
    """Return the persisted truthfulness report for a cover letter (ADR-052/US246).

    Raises LookupError if the cover letter is not found (→ 404 in the router).
    A malformed stored report degrades to report=null, never a 500.
    """
    from applire.schemas.oracle import TruthfulnessReport, TruthfulnessReportResponse

    uid = resolve_user_id(user_id, site="cover_letter.get_cover_letter_truthfulness_report")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")
    report = None
    if cl.truthfulness_report:
        try:
            report = TruthfulnessReport.model_validate(cl.truthfulness_report)
        except Exception:
            logger.warning(
                "Stored truthfulness report for cover letter %s is malformed — "
                "returning report=null",
                cl.id,
            )
            report = None
    return TruthfulnessReportResponse(document_id=cl.id, status=cl.status, report=report)


async def get_cover_letter_critic_report(
    cl_id: uuid.UUID, db: AsyncSession,
    *,
    user_id: uuid.UUID | None = None,
) -> "OutcomeCriticReportResponse":
    """Return the persisted ADR-060 Pass B advisory for a cover letter (#322).

    Mirror of :func:`get_cover_letter_truthfulness_report` — same envelope
    shape, same malformed-row degrade-to-null contract. Raises LookupError if
    the cover letter is not found (→ 404 in the router). This is the ONE
    read path both doors use (REST router + MCP tool both call this
    function directly, ADR-066 clause 2) — there is no second implementation
    to drift out of parity.
    """
    from applire.schemas.outcome_critic import OutcomeCriticReport, OutcomeCriticReportResponse

    uid = resolve_user_id(user_id, site="cover_letter.get_cover_letter_critic_report")
    cl = await owned_row(db, GeneratedCoverLetter, cl_id, uid)
    if cl is None:
        raise LookupError(f"Cover letter {cl_id} not found")
    report = None
    if cl.critic_report:
        try:
            report = OutcomeCriticReport.model_validate(cl.critic_report)
        except Exception:
            logger.warning(
                "Stored outcome-critic report for cover letter %s is malformed — "
                "returning report=null",
                cl.id,
            )
            report = None
    return OutcomeCriticReportResponse(document_id=cl.id, status=cl.status, report=report)


# ---------------------------------------------------------------------------
# Agent door: render_document (E044/US250, ADR-054)
# ---------------------------------------------------------------------------


async def render_agent_letter(
    content: dict,
    job_id: uuid.UUID,
    db: AsyncSession,
    template: str = "classic_german",
    *,
    user_id: uuid.UUID | None = None,
) -> GeneratedCoverLetter:
    """Render agent-authored cover-letter content (ADR-054) — letter twin of
    ``services.cv.render_agent_cv``.

    The caller is the author: content is persisted VERBATIM except for
    (a) the chrome rule (US249): caller-supplied ``recipient.date`` /
    ``signature.closing`` are kept verbatim; only when absent does Applire
    inject the norm-conformant defaults — a deliberate deviation from the
    pipeline, which OVERWRITES both (ADR-054 §4: never rewrite agent content).

    Sequencing mirrors the generation path (E037 PQ #2): the row is committed
    while still 'generating' (``render_pdf`` opens its OWN session — an
    in-memory-only row is invisible there), pre-rendered with
    ``allow_unready=True``, audited (reports commit while 'generating'), and
    only then flipped 'ready' — so 'ready' is never observable without reports.
    """
    from applire.schemas.cover_letter import LetterData
    from applire.services.profile import get_profile_for_user

    uid = resolve_user_id(user_id, site="cover_letter.render_agent_letter")
    # Posting ACCESS (ADR-092 cl. 5c) is the MCP door's check (render_document).
    job = await db.get(JobAnalysis, job_id)
    if job is None:
        raise LookupError(f"Job analysis {job_id} not found")

    profile = await get_profile_for_user(db, uid)
    if profile is None:
        raise LookupError("No profile found — import a CV first")

    # extra="forbid" throughout LetterData: unknown fields raise ValidationError
    # with field paths for the MCP layer to surface (US251).
    letter = LetterData.model_validate(content)
    letter_data = letter.model_dump(mode="json")

    # Chrome rule: inject only when the caller left it empty.
    # E054 clause 2: the agent door renders an employer-facing artifact —
    # the user's override applies here exactly as on the pipeline path.
    from applire.services.application import get_application_for_job
    from applire.utils.language_detection import resolve_document_language

    _application = await get_application_for_job(job_id, uid, db)
    language = resolve_document_language(_application, job)
    if not letter_data["recipient"].get("date"):
        # Hazelnut build 3: the door's empty-date fill carries the sender's
        # recorded place too (one helper, ADR-094 cl. L2 amended).
        from applire.services.letter_v2 import sender_location

        letter_data = _inject_letter_date(
            letter_data, language,
            location=sender_location(profile.profile_json or {}, None) or "",
        )
    if not letter_data["signature"].get("closing"):
        letter_data = _normalize_signature_closing(letter_data, language)
    # #224/#564: a missing Anrede is a formal defect — inject the generic
    # floor when the author didn't open with a salutation. BOTH doors run
    # this floor: the pipeline via _compose_letter's single composition site,
    # this door directly (agent-authored content is never routed through
    # _compose_letter). #564 (2026-08-28 run, controlling_emma_de): the
    # pipeline writer's first draft omitted the Anrede and no drafting or
    # terminal round ever supplied one — the prior comment here assumed the
    # pipeline's LLM reliably wrote its own salutation and restricted the
    # floor to this door alone. It did not.
    letter_data = _inject_salutation(letter_data, language)
    # #307: an agent may write the Anrede inline just as the pipeline writer does.
    letter_data = _split_inline_salutation(letter_data)
    # Ruling K-2: an agent may end the body with the sign-off, too.
    letter_data = _drop_trailing_signoff(letter_data)

    cl = GeneratedCoverLetter(
        job_analysis_id=job_id,
        profile_id=profile.id,
        user_id=uid,
        letter_data=letter_data,
        pre_gen_inputs={},
        template=template,
        status=CoverLetterStatus.generating.value,
        origin="agent",
        # E054 clause 3b: agent-door documents pin their language too.
        document_language=language,
    )
    db.add(cl)
    await db.commit()
    await db.refresh(cl)

    pdf_bytes: bytes | None = None
    try:
        from applire.services.cover_letter_pdf import render_pdf

        pdf_bytes = await render_pdf(cl.id, allow_unready=True, user_id=uid)
    except Exception as pdf_err:
        # Fail-open like the pipeline: HTML preview still works; the audit
        # below degrades to a NULL ATS report (truthfulness needs no PDF).
        logger.warning("PDF render failed for agent letter %s: %s", cl.id, type(pdf_err).__name__)
        clog.debug("PDF render failed for agent letter %s: %s", cl.id, pdf_err)

    await _update_ats_report_letter(cl, db, pdf=pdf_bytes)

    cl.status = CoverLetterStatus.ready.value
    await db.commit()
    await db.refresh(cl)
    return cl
