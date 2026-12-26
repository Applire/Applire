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
Applire MCP Server — Iteration 8 — Agent Flow & Ingestion (ADR-010 amended 2026-05-31)

Exposes the full JD → profile → gap-fill → CV tailoring workflow as MCP tools
and resources so AI agents can drive the process autonomously.

Transports: stdio (`python -m applire.mcp`) and, when the operator switches it on,
Streamable HTTP at `/mcp` served by the backend (ADR-106, `mcp/http.py`).

Tools:
  analyze_jd        — analyse a job description text or URL
  get_profile       — retrieve the current MasterProfile
  update_profile    — patch a section of the MasterProfile
  analyze_gaps      — compare profile against a job
  run_interview     — start a gap-fill interview session
  send_message      — advance an active interview session
  generate_cv       — generate a tailored CV
  get_cv_status     — poll CV generation status and retrieve download URLs
  get_cv_ats_report — get the persisted ATS audit report for a generated CV
  generate_cover_letter       — generate a cover letter for a job (#170)
  get_cover_letter_status     — poll cover letter generation status (#170)
  get_cover_letter_ats_report — ATS audit report for a generated cover letter (#170)
  (get_cover_letter_status also carries critic_report — ADR-060 Pass B, #322)
  start_flow        — create or resume a flow session (US109)
  advance_flow      — advance a flow to the next step (US109)
  get_flow_state    — get current flow session state (US109)
  import_cv         — seed or extend the Master Profile from a PDF or CV text
  add_role          — add a new work-experience role to the Master Profile
  get_guide         — the agent-usage guide + honesty contract (ADR-056)
  create_application — create a new job application record
  update_application — update user-managed fields (status, notes, deadline, source_url, submitted documents, stale-CV dismiss, fact pins)
  list_applications  — list all job applications for the current user
  get_application    — retrieve a single job application by ID
  submit_testimony   — reconcile a whole free-text testimony document into the profile (#258)
  get_profile_health — deterministic Master Profile health + the held merges (#58)
  undo_last_merge    — restore the pre-merge snapshot (US168 / ADR-042) (#58)
  swap_name_languages — swap which wording of a name belongs to which language (#889)
  change_cv_certificate — add a left-out certificate to a CV, take that back, or name it in the CV's language (#894)
  resolve_held_merge — relay the human's merge/discard decision for a held import (US167) (#58)

Resources:
  profile://current       — current MasterProfile JSON
  job://{job_id}          — JobAnalysis JSON
  cv://{cv_id}            — GeneratedCV metadata JSON
  flow://{flow_id}        — FlowStateResponse JSON
  schema://cv             — public tailored-CV content contract (ADR-054)
  schema://cover-letter   — public cover-letter content contract (ADR-054)
  schema://claims         — public agent-testimony contract (ADR-054, E045)
  schema://testimony      — public free-text testimony contract (#258)
  guide://usage           — the agent-usage guide + honesty contract (ADR-056)

Prompts:
  how-to-use-applire      — the guide as a prompt (human slash-command discovery)
"""

import asyncio
import base64
import binascii
import functools
import json
import logging
import os
import re
import uuid
from datetime import date, datetime, timedelta
from importlib import resources as importlib_resources

from mcp.server.fastmcp import FastMCP
from mcp.shared.exceptions import McpError
from mcp.types import ErrorData
from sqlalchemy import select

from applire.config import settings
from applire.constants import MAX_TARGET_PAGES
from applire.exceptions import LLMResponseParseError, LLMTruncatedError, ReconcileFailedError
from applire import ownership
from applire.mcp import identity as mcp_identity
from applire.mcp.deps import get_db
from applire.mcp.errors import _INVALID_INPUT as _INVALID_INPUT_CODE
from applire.mcp.errors import (
    admission_refused,
    internal,
    internal_unexpected,
    invalid_input,
    not_found,
    unauthorized,
)

#: R2-13 (P-1): a reconcile that failed after its retry stored nothing. The
#: agent is told so, and told to resend — never handed a follow-up as if the
#: answer had held nothing (I: HTTP 503 `answer_not_saved`; V: `not_saved`).
_ANSWER_NOT_SAVED = (
    "Your answer was not saved (the profile update failed) — resend the same "
    "message to retry."
)
_IMPORT_NOT_SAVED = "The import was not saved — nothing was stored; retry the import."
#: RULING SG-9 — the import's merge timed out, was tried once more
#: automatically, and failed again.
_IMPORT_NOT_SAVED_RETRIED = (
    "The import was not saved — nothing was stored; an automatic second try "
    "also failed. Retry the import later."
)
#: LLMResponseParseError is also a ValueError (json.JSONDecodeError): without
#: its own arm the ValueError arm below would tell the agent its INPUT was bad.
_REPLY_UNREADABLE = (
    "The AI provider's reply could not be read — retry the same call."
)
from applire.services.profile.commit import StaleEditError, VaultWriteRevertedError
from applire.services.profile.import_guard import ImportInProgressError
from applire.models.application import UserStatus
from applire.models.cover_letter import GeneratedCoverLetter
from applire.models.cv import GeneratedCV
from applire.models.job import JobAnalysis
from applire.models.application import Application
from applire.models.flow import FlowSession
from applire.models.profile import MasterProfile
from applire.models.session import InterviewSession
from applire.models.uploads import UploadRecord
from applire.models.user import User
from applire.norms import DEFAULT_REGION, REGION_NORMS
from applire.providers import get_provider
from applire.services import allowance, instance_settings, log_consent_live, point_rules
from applire.storage import get_storage
from applire.schemas.application import (
    AddFactPinRequest,
    ApplicationListResponse,
    ApplicationResponse,
    CreateApplicationRequest,
    PatchApplicationRequest,
)
from applire.schemas.cover_letter import CLTone, CoverLetterGenerateRequest
from applire.schemas.cv import GeneratedCVResponse
from applire.schemas.flow import AdvanceFlowRequest, CreateFlowRequest
from applire.schemas.profile_roles import AddRoleRequest, CloseRoleEntry
from applire.schemas.session import TakeBackNoResponse
from applire.services.profile.role_add import add_role_to_profile, AddRoleValidationError
from applire.services.scraper import ScraperError, scrape_job_url
from applire.services import application as app_svc
from applire.services import certificate_panel
from applire.services import fact_pins as pin_svc
from applire.services import cover_letter as cover_letter_svc
from applire.services import cv as cv_svc
from applire.services import gap as gap_svc
from applire.services import job as job_svc
from applire.services import posting_labels
from applire.services.render_slots import rollback_quietly
from applire.services import oracle as oracle_svc
from applire.utils.language_detection import resolve_jd_language
from applire.services import profile as profile_svc
from applire.services import session as session_svc
from applire.services.flow import orchestrator as flow_svc
from applire.services.flow.orchestrator import (
    ArtifactNotFoundError,
    ArtifactRequiredError,
    InvalidTransitionError,
)
from applire.content_log import content_logger

MAX_CV_BYTES = 10 * 1024 * 1024  # 10 MB pre-encode cap (ADR-010 amendment)

# Date-stamped revision of AGENT_GUIDE.md so callers can cache (ADR-056).
# #603 (agent collector): this constant and the guide's own "*Revision …*"
# header line are ONE fact and had drifted a month apart — `get_guide` reported
# 2026-08-25 while the document it returned said 2026-07-25. An agent that
# caches by version could not tell it had a stale document. Pinned in both
# directions by `test_guide_version_matches_the_guides_own_revision_line`.
GUIDE_VERSION = "2026-12-26"

logger = logging.getLogger(__name__)
clog = content_logger(__name__)


@functools.lru_cache(maxsize=1)
def _load_guide() -> str:
    """The canonical agent-usage guide + honesty contract (ADR-056).

    Package data, not a repo-relative path — must survive a wheel install.
    """
    return (
        importlib_resources.files("applire.mcp")
        .joinpath("AGENT_GUIDE.md")
        .read_text(encoding="utf-8")
    )


# ~120 tokens by design: this string rides the initialize handshake into
# clients that inject server instructions, so even a guide-skipping agent
# sees the honesty core (ADR-056 §1d).
_INSTRUCTIONS = (
    "Applire is the candidate's job-application tool: it keeps their master "
    "profile (the vault), verifies documents against it, and renders "
    "norms-checked CVs and cover letters. Call get_guide before your first "
    "application run — it carries the tool flow and Applire's honesty "
    "contract. Core rule: ground every claim in the candidate's own data; "
    "never fabricate. Surface genuine gaps to the human instead of papering "
    "over them."
)

mcp = FastMCP("Applire", instructions=_INSTRUCTIONS)


# ---------------------------------------------------------------------------
# Agent identity on every call (ADR-091 cl. 17/18, ADR-092 cl. 10, MD-3)
# ---------------------------------------------------------------------------

#: An absolute document URL this door may hand out — CV or letter, html/pdf/docx.
#: Every match is (re-)signed before it leaves the door (ADR-091 cl. 18).
_DOCUMENT_URL_RE = re.compile(
    r"^(?P<prefix>https?://[^\s?#]*?/api/(?P<seg>cv|cover-letter)/)"
    r"(?P<doc_id>[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
    r"/(?:html|pdf|docx)(?:\?.*)?$"
)


def _sign_document_urls(payload, user: User):
    """Return ``payload`` with every document URL in it signed for ``user``.

    One seam for every tool and the ``flow://`` resource: the URLs the services
    build (``get_cv_status``, ``generate_cv``, the flow summary, …) are unsigned
    REST URLs that would 401 without a session; ``render_document`` builds its own.
    A string is re-signed only when the WHOLE value is a document URL; the walk
    covers nested dicts and lists. Fails closed: a document URL that cannot be
    signed (no instance secret) is an error, never an unsigned link.
    """
    from applire.auth.links import InstanceSecretMissing, sign_document_url

    def walk(value):
        if isinstance(value, dict):
            return {k: walk(v) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, str):
            match = _DOCUMENT_URL_RE.match(value)
            if match is None:
                return value
            kind = "cv" if match.group("seg") == "cv" else "cover_letter"
            try:
                return sign_document_url(kind, uuid.UUID(match.group("doc_id")), user, value)
            except InstanceSecretMissing:
                raise internal(
                    "Applire could not sign the document link (instance secret not "
                    "loaded) — restart the MCP server after the backend has started once."
                )
        return value

    return walk(payload)


def _acting_user() -> User:
    """The live user of the running tool call (set by :func:`_agent_call`)."""
    user = mcp_identity.current_user()
    if user is None:  # a tool body reached without the identity wrapper
        raise unauthorized(mcp_identity.UNBOUND_MESSAGE)
    return user


async def _current_user_id(db=None) -> uuid.UUID:  # noqa: ARG001 — kept as the test seam
    """The id of the user this tool call acts for (ADR-092 cl. 10).

    Re-checked at the start of every call by :func:`_agent_call` (MD-3); the
    former ``select(User).limit(1)`` ("the first user") is gone. ``db`` is
    accepted and ignored so existing call sites and test patches keep their shape.
    """
    return _acting_user().id


def _agent_call(fn):
    """Wrap a tool/resource body: re-check the identity, act as that user, sign links.

    * The identity is re-validated in a session of its own **before** the body
      runs — a revoked token or a disabled account refuses this very call (MD-3).
    * The body runs inside the user's owner context (ADR-092 cl. 8).
    * A foreign or missing id (``OwnedNotFound``) becomes ``not_found`` (S-10).
    * Every document URL in the result is signed (ADR-091 cl. 18).
    """

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        # ADR-093 cl. 5/6: refresh the admin overrides and pin them for this whole
        # call, BEFORE the body (analyze_jd resolves its provider before it opens
        # a session) — the agent door uses a switched provider on its next call.
        try:
            async with instance_settings.pinned_call():
                return await _agent_call_body(fn, args, kwargs)
        except McpError:
            raise
        except ImportInProgressError as exc:
            # ADR-063 amended 2026-12-23 (TF-5): the person's import is running.
            raise invalid_input(str(exc))
        except Exception as exc:
            # Error detail hardening: an exception a tool body (or the pin's
            # refresh) let escape would otherwise reach the agent as its raw
            # text through the SDK.
            raise internal_unexpected(exc, where=fn.__name__)

    return wrapper


async def _agent_call_body(fn, args, kwargs):
    """The identity-checked body of :func:`_agent_call` (unchanged by ADR-093)."""
    try:
        door_user = mcp_identity.door_user()
        if door_user is not None:
            # ADR-106 cl. 3: the /mcp guard resolved this request's token a
            # moment ago (one request = one call, MD-3 holds) — not resolved twice.
            user = door_user
        elif mcp_identity.network_door_serving():
            # Fails closed: on the network door the binding is mandatory; never
            # the process binding, never the harness (ADR-106 cl. 3/4).
            raise mcp_identity.AgentCallRefused(mcp_identity.NETWORK_UNBOUND_MESSAGE)
        elif mcp_identity.bound() is None:
            user = await mcp_identity.revalidate(None)
        else:
            async with get_db() as db:
                user = await mcp_identity.revalidate(db)
    except mcp_identity.AgentCallRefused as exc:
        raise unauthorized(str(exc))
    owner_token = ownership.set_owner(user.id)
    user_token = mcp_identity.set_call_user(user)
    try:
        # ADR-096 cl. 4: the payer facts for this call, and — for a tool that
        # starts model work — the admission, BEFORE the body runs. A refusal is
        # the tool's answer (`provider_key_required`), never a half-done write.
        # A tool that IS model work answers a refusal at the call seam (a
        # consent withdrawn while it ran) as the refusal, whatever its body
        # made of it (log_consent_live.watching).
        with allowance.call_scope(), log_consent_live.watching() as watch:
            async with get_db() as db:
                await allowance.load_facts(db, user)
            action = getattr(fn, "__applire_admits__", None)
            if kwargs.get(getattr(fn, "__applire_unless__", None) or ""):
                action = None
            if action is not None:
                try:
                    allowance.admit_from_facts(action)
                except allowance.AdmissionRefused as exc:
                    raise admission_refused(exc)
                log_consent_live.arm()
            try:
                result = await fn(*args, **kwargs)
            except Exception:
                if watch.refused is not None:
                    raise admission_refused(watch.refused) from None
                raise
            if watch.refused is not None:
                raise admission_refused(watch.refused)
    except ownership.OwnedNotFound as exc:
        raise not_found(str(exc.detail))
    finally:
        mcp_identity.reset_call_user(user_token)
        ownership.reset_owner(owner_token)
    return _mark_posting_labels(_sign_document_urls(result, user))


def _mark_posting_labels(payload):
    """Sorbet WP-Q10 (ADR-084): a skill's ``confirmations[].posting`` is the job
    posting's company or role name — untrusted posting text — wherever a tool or
    resource echoes a skill (get_profile, update_profile, a testimony change, …).
    One seam for every door, like the URL signing above: the paths are found in
    the payload itself, so a door that starts returning skills is covered without
    an edit. Added to the door's own ``job_posting`` marking when it has one;
    a payload with no posting label is returned untouched (the marker names only
    what is there). A ``generated_document`` payload never carries a skill
    record, so a different existing kind is left as it is."""
    from applire.services.posting_term_answer import posting_label_paths
    from applire.services.untrusted_text import untrusted_content

    if not isinstance(payload, dict):
        return payload
    try:
        paths = posting_label_paths(payload)
    except Exception as exc:  # a marking helper must never become a way for a door to fail
        logger.error("posting-label marking failed: %s", type(exc).__name__)
        clog.debug("posting-label marking failed", exc_info=True)
        return payload
    if not paths:
        return payload
    current = payload.get("untrusted_content")
    if current is None:
        payload["untrusted_content"] = untrusted_content(paths)
    elif isinstance(current, dict) and current.get("kind") == "job_posting":
        current["fields"] = list(current.get("fields") or []) + [
            f for f in paths if f not in (current.get("fields") or [])
        ]
    return payload


def agent_resource(*args, **kwargs):
    """``@mcp.resource(...)`` for a resource that reads the user's data."""

    def decorate(fn):
        return mcp.resource(*args, **kwargs)(_agent_call(fn))

    return decorate


def agent_tool(*, admits: str | None = None, unless: str | None = None, **kwargs):
    """``@mcp.tool(...)`` for an identity-checked tool — every Applire tool uses it.

    ``admits`` (ADR-096 cl. 4): the action a model-work tool is admitted for
    before its body runs (``"model_work"``). A tool that never builds a
    provider leaves it ``None`` and is never refused — reading needs no admission.
    ``unless``: a parameter that, when set, makes the call one without model work
    (the body refuses it beside anything else), so it is not refused either.
    """

    def decorate(fn):
        fn.__applire_admits__ = admits
        fn.__applire_unless__ = unless
        return mcp.tool(**kwargs)(_agent_call(fn))

    return decorate


async def _owned(db, Model, id_, kind: str):
    """``ownership.get_owned`` for the acting user; foreign = missing (S-10).

    Soft-deleted rows count as missing on this door.
    """
    row = await ownership.get_owned(db, Model, id_, _acting_user().id, kind=kind)
    if getattr(row, "deleted_at", None) is not None:
        raise ownership.OwnedNotFound(kind)
    return row


async def _owned_job(db, job_id: uuid.UUID):
    """The shared posting, reachable only through the user's own link (ADR-092 cl. 5c).

    MD-23: services do not check posting access — every tool taking a
    ``job_id`` and the ``job://`` resource call this at the door.
    """
    return await job_svc.get_job_for_user(db, job_id, _acting_user().id)


@agent_tool(
    description=(
        "Return the Applire agent-usage guide + honesty contract (markdown). "
        "Call this before your first application run; re-fetch on reconnect. "
        "Returns {guide, version}."
    )
)
async def get_guide() -> dict:
    return {"guide": _load_guide(), "version": GUIDE_VERSION}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def warn_if_base_url_unset() -> None:
    """Warn at server startup when APPLIRE_BASE_URL was never set (#168).

    Every MCP tool that returns an artifact link (generate_cv, get_cv_status,
    generate_cover_letter, ...) builds html_url/pdf_url from
    ``settings.applire_base_url``, which defaults to
    ``http://localhost:8001``. Behind a reverse proxy (nginx, Caddy, ...) that
    default silently points agents at an unreachable URL instead of the
    externally-reachable one.

    pydantic-settings can't distinguish "the deployer set it to the default
    value" from "the deployer never set it" — so this checks os.environ
    directly rather than settings.applire_base_url.
    """
    if "APPLIRE_BASE_URL" not in os.environ:
        logger.warning(
            "APPLIRE_BASE_URL is not set — MCP artifact URLs (html_url/pdf_url) "
            "will default to %s, which will be wrong for any non-default "
            "deployment. Set APPLIRE_BASE_URL to the externally-reachable "
            "scheme://host:port of your reverse proxy (see .env.example).",
            settings.applire_base_url,
        )


def _parse_uuid(value: str, param: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise invalid_input(f"{param} must be a valid UUID, got: {value!r}")


def _match_receipt_summary(receipts, *, reveal_existing: bool) -> list[dict]:
    """Door adapter for the `match_existing` receipts of one write (#674 line 72).

    #707/#708 (ADR-046 / ADR-063 amended 2026-09-16) mint a `MatchReceipt`
    whenever the reconciler judged an incoming entry to BE an entry the vault
    already holds under another surface form. It is the receipt for something
    that happened without a write, so it is deliberately not a `FieldChange` —
    which is exactly why it reached no agent-door envelope: the agent saw an
    entry missing from `changes`, sometimes named in `not_applied`, and had no
    statement of WHY (the founder's translated LinkedIn import, edge 2026-09-18).

    Takes receipts as objects or as already-dumped dicts, because the three
    doors reach them differently (two off their own response DTO, one off the
    persisted enrichment record).

    `reveal_existing` is the black-box split — ONE parameter on ONE function
    rather than two adapters (ADR-066 clause 3, the `ExtractionRecipe`
    precedent):

    * ``False`` — `import_cv`, whose invariant is that it returns an extraction
      summary and never vault content the caller did not submit
      (`tests/test_mcp_agent_journey.py`). `incoming` is the caller's own word,
      from the document it just sent, exactly like `not_applied[].label`;
      `existing` is the VAULT's label, and a `match_existing` may legally aim at
      an engagement id (see the op's docstring), which would put work-history
      prose on the one payload that must never carry it.
    * ``True`` — `get_profile_health` and `submit_testimony`, neither of which is
      black-box (the first already returns `account_name`/`cv_name`, the second
      returns `changes` with old and new values). Same doctrine as a held merge:
      the summary door states the FACT, and the agent that needs the vault's own
      wording asks the door that is allowed to give it (`_held_import_summary`).

    `entity_id` is on neither: it is an internal vault id the caller never
    submitted and cannot use through any tool on this surface.
    """
    def _f(receipt, name: str):
        return receipt.get(name) if isinstance(receipt, dict) else getattr(receipt, name)

    out = []
    for r in receipts or []:
        item = {"section": _f(r, "section"), "incoming": _f(r, "incoming")}
        if reveal_existing:
            item["existing"] = _f(r, "existing")
        out.append(item)
    return out


async def _recent_matched(db, user_id: uuid.UUID) -> list[dict]:
    """The `match_existing` receipts of the most recent vault write (#674 L72).

    `get_profile_health` writes nothing of its own, so the honest scope is the
    LAST write — the one whose `changes` the agent just failed to find its
    entries in. The committer APPENDS its `EnrichmentRecord`
    (`services/profile/commit.py`), so "most recent" is the last element.
    A door-level read of an existing public service function, like
    `list_open_gates` beside it (ADR-066: a door may adapt, never branch on a
    business rule).
    """
    history = await profile_svc.get_enrichment_history(db, user_id=user_id)
    if not history:
        return []
    return _match_receipt_summary(history[-1].matched, reveal_existing=True)


#: #861 (F-7): what an import's parked disputes are, and the one way an agent answers
#: them — the profile review walks every open conflict (``run_interview`` without
#: ``job_id``, each pick relayed with ``send_message``). No new resolution path.
_CONFLICTS_NEXT_STEP = (
    "These wait for the person: call run_interview() without job_id to start the "
    "profile review, put each question and its choices to them, and relay their "
    "pick verbatim with send_message."
)


def _conflicts_waiting(conflicts) -> list[dict]:
    """One line per parked dispute: its kind (``summary`` = two texts for the
    profile summary, ``other`` = two values for one fact) and its section. No
    values — the black-box rule of this summary holds; the review shows them."""
    out = []
    for c in conflicts or []:
        if not isinstance(c, dict):
            continue
        section = c.get("section")
        out.append({"kind": "summary" if section == "professional_summary" else "other", "section": section})
    return out


def _second_name_summary(names) -> list[dict]:
    """R2-12 (#889) — the names an import kept from a CV in the other language, in the
    document's own words only: which stored entry they belong to is left out (T-4s)."""
    return [
        {"section": n.section, "field": n.field, "wording": getattr(n, n.added), "language": n.added}
        for n in names
    ]


def _profile_summary(profile_response) -> dict:
    """Non-sensitive extraction summary for agents — never the raw profile.

    #615 (ADR-063 amended 2026-08-28, second entry / ADR-058 note) —
    ``import_cv``'s only caller always hands this a ``ProfileImportResponse``
    (`import_from_pdf`/`import_from_text`, both routed through
    ``_import_from_text``), so ``merge_status``/``not_applied`` are always
    present on ``data`` here — the same import-door fact every other adapter
    carries, added to the existing five fields rather than replacing them.
    """
    from applire.services.profile.receipts import last_import, second_names

    data = profile_response.model_dump(mode="json")
    profile = data.get("profile") or {}
    stats = data.get("stats") or {}
    return {
        "profile_id": data.get("id"),
        "positions": stats.get("positions"),
        "skills_count": len(profile.get("skills") or []),
        "completeness": data.get("completeness"),
        "merge_conflicts": len(data.get("merge_conflicts") or []),
        # #861 (F-7): WHAT waits and HOW to answer it — the count alone left a
        # second import's differing summary parked with no hand-off to the agent.
        "merge_conflicts_waiting": _conflicts_waiting(data.get("merge_conflicts")),
        "merge_conflicts_next_step": _CONFLICTS_NEXT_STEP if data.get("merge_conflicts") else None,
        "merge_status": data.get("merge_status"),
        # Hazelnut build 5 (UAT-3d): `ImportNotApplied` gained the hub's
        # adopt fields (`item_key`, the captured `entry`, `adopted_at`,
        # `adoptable`). "Übernehmen" is a REST/hub act, and the captured entry
        # is the import's own content echoed back — the agent door keeps the
        # three-field receipt it always had (black-box data minimisation).
        # `entry_label` names a STORED entry and is left out for the same reason.
        "not_applied": [
            {k: item.get(k) for k in ("section", "label", "reason")}
            for item in (data.get("not_applied") or [])
            if isinstance(item, dict)
        ],
        "second_names": _second_name_summary(
            second_names(profile_response.profile, last_import(profile_response.profile))
        ),
        # #674 line 72 (ADR-063 door parity) — the other half of the same
        # merge's honesty: `not_applied` says what the merge did not carry,
        # `matched` says which of those entries the vault already holds under
        # another surface form. Without it a translated second CV reads as
        # pure loss to the agent, which the guide then makes it report.
        "matched": _match_receipt_summary(
            data.get("matched"), reveal_existing=False
        ),
        # #367 (ADR-054 amended 2026-09-13) — the outcome, stated on every call so
        # the caller branches on a field instead of on the absence of one.
        "merged": True,
        "gated": False,
        # Build-2 adversarial F-F (ruling R3-2 = B): the import read only the
        # first part of a source longer than the extraction cap — the rest never
        # reached the profile. ``None`` when nothing was cut. Character counts
        # only, no content (the black-box property of this summary holds).
        "source_truncated": data.get("source_truncated"),
    }


def _held_import_summary(gated) -> dict:
    """`import_cv`'s payload when the US167 gate HELD the merge (#367).

    Additive and name-free. The two names behind a `name_divergence` hold are
    deliberately absent: this tool's black-box invariant (no candidate name,
    contact or work history — `tests/test_mcp_agent_journey.py`) is why it returns
    a summary at all, and a hold is not a licence to break it. An agent putting
    "is this CV yours?" to the human reads `get_profile_health().held_merges[]`,
    which carries `account_name`/`cv_name` for exactly that, and relays the answer
    through `resolve_held_merge`. AGENT_GUIDE.md states the sequence.
    """
    return {
        "merged": False,
        "gated": True,
        "staged_id": str(gated.staged_id),
        "hold_reason": gated.gate,
    }


# ── ADR-084 clause 4 / threat-model SEC-12 — the agent door's untrusted marking ──
#
# Applire's internal LLM is tool-less. The product's PRIMARY consumer of its
# outputs is not: under BYOI (ADR-054) the user's own agent reads these payloads
# and DOES have tools — Applire's 27 plus whatever its harness grants. A hostile
# job posting is therefore a classic indirect prompt-injection payload against a
# system Applire neither controls nor sees. Applire's duty is the CHANNEL, not
# the agent: never launder untrusted text as trusted tool output. The agent's own
# hardening belongs to its vendor (threat model §4.2b).
#
# The marking is an ADDITIVE top-level `untrusted_content` key naming the field
# paths that carry job-posting text. It costs NOTHING against the ADR-056 §4
# tool-surface budget (15,951 / 16,000): that budget measures tool names,
# descriptions and input schemas, never return payloads — which is exactly why
# the explanation lives in AGENT_GUIDE.md and not in a tool description.
#
# Tools NOT in this map carry no JD-derived string and are deliberately unmarked
# (get_guide, get_profile, update_profile, import_cv, submit_testimony, add_role,
# generate_cv, generate_cover_letter, get_cv_status, get_cover_letter_status,
# audit_document). Marking everything would make the marker mean nothing.
# Sorbet WP-Q10: a skill's `confirmations[].posting` label (the posting's company
# or role name) is marked on EVERY door that echoes it, by `_mark_posting_labels`
# in `_agent_call` — found in the payload, not listed here, so get_profile,
# update_profile, a testimony receipt and profile://current are all covered.
# (The two status doors DO mark the generated document's own text, with the
# separate `generated_document` kind — `_GENERATED_DOCUMENT_FIELDS` below.)
_JD_DERIVED_FIELDS: dict[str, list[str]] = {
    "analyze_jd": [
        "role_title", "company_name", "required_skills", "nice_to_have_skills",
        "keywords", "company_culture_signals", "language_requirement",
        # Founder ruling B-2 / migration 0068: the posting's own wording of an
        # education bar is posting text like every other entry here — a hostile
        # advertisement can put an instruction in its "Master's degree in …"
        # sentence exactly as easily as in a requirement.
        "education_requirement",
        "scope_requirements[].quote", "leadership_emphasis.quote",
        # SG-20 / migration 0096: the facts the posting states about the employer
        # are the extraction's reading of posting text, like every field here.
        "job_context",
        # SG-20 review: the extraction's free-text label of the KldB code (only the
        # code is checked against the lookup), and the duplicate hint's labels (the
        # caller's application labels, posting text like `application` below).
        "berufsbild_label", "duplicate_of.company_name", "duplicate_of.role_title",
        # 788:L2 (the MCP injection canary lane): the model's free-text reading
        # of the posting's seniority is stored unconstrained (models/job.py
        # `Text`, no closed set) — an obedient extraction put the canary there
        # and it reached the agent unmarked. Pinned by
        # tests/unit/test_mcp_injection_canary.py.
        "seniority_level",
    ],
    "analyze_gaps": [
        "critical_gaps", "minor_gaps", "keyword_gaps", "category_a", "category_b",
        "category_c", "keyword_ledger[].concept", "keyword_ledger[].surface_forms",
        "keyword_ledger[].evidence", "requirement_breakdown[].requirement",
        "requirement_breakdown[].reason", "gap_clusters[].label",
        "gap_clusters[].jd_skills", "gap_clusters[].jd_context",
        "keyword_liabilities", "unasked_requirements",
    ],
    # The person's labels for a posting are the posting's own text.
    "get_import_status": [
        "comparisons[].role_title", "comparisons[].company_name", "waiting_postings[].role_title",
    ],
    "ats_report": [
        "keywords.present", "keywords.missing", "keywords.missing_claimable",
        "keywords.missing_honest_gap", "keywords.present_unsupported",
        "keywords.present_denied",
        "keywords.claimable_concepts", "keywords.keyword_liability_concepts",
        # ADR-090 cl. 2/6: matched forms come from the JD's Keyword Ledger, and a
        # decision's label is the flagged keyword or claim text.
        "keywords.present_unsupported_matches", "keywords.present_denied_matches",
        "review_state.decisions[].label",
    ],
    "session": [
        "current_gap_id", "addressed_gap_ids", "gaps_unresolved", "first_question",
        # ADR-089 — the cluster's open members are the posting's own terms.
        "cluster_coverage.open_concepts",
        # ADR-089 am. 2026-12-26 — so are the requirements a clicked no is about.
        "closed_answer_concepts", "closed_answer_recorded.concepts", "closed_no_open",
        "closed_no_requirements",
        "concept", "remaining",
    ],
    "resolve_gap": ["gap_id", "question_asked", "open_concepts", "follow_up_question"],
    # Sorbet WP-Q10: the terms are the posting's words; `their_words` is the
    # person's own vault text and is not marked.
    "posting_terms": ["terms[].term", "left_open", "confirmed"],
    "submit_claims": ["ledger_upgraded", "results[].detail"],
    "flow": ["job_summary.role_title"],
    "application": ["company_name", "role_title"],
    "render_document": [
        "ats_report.keywords.present", "ats_report.keywords.missing",
        "ats_report.keywords.missing_claimable", "ats_report.keywords.missing_honest_gap",
        "ats_report.keywords.present_unsupported", "ats_report.keywords.present_denied",
        "ats_report.keywords.present_unsupported_matches",
        "ats_report.keywords.present_denied_matches",
    ],
}


# 788:L22 (ADR-084 cl. 4 amended, Hazelnut build 2) — a GENERATED document's
# text is a second, distinct exposure: Applire's writer model produced it from
# the vault AND the job posting, and the writer is required to reproduce posting
# surface forms verbatim, so posting text can survive into it word for word.
# Its own `kind` ("generated_document") and notice, never the job-posting one:
# that notice says "neither you nor Applire authored", which is false here.
# Marked only when the text is actually present (status ready).
#: The open points' and the advice lines' words in an ``open_points`` envelope: ``text``
#: (a document sentence or a posting term) and ``plain`` (the reviewer's own note, or a
#: catalog sentence that quotes the statement or names the terms; point_rules.plain_sentence).
_POINT_TEXT = (
    "open_points.findings[].text", "open_points.findings[].plain",
    "open_points.advice[].text", "open_points.advice[].plain",
)

_GENERATED_DOCUMENT_FIELDS: dict[str, list[str]] = {
    "get_cv_status": ["tailored_data", *_POINT_TEXT],
    "get_cover_letter_status": ["letter_data", "section_overrides", *_POINT_TEXT],
    # Sorbet SG2-F: every door that returns the open points returns their text (a
    # document sentence, or a posting term the document uses), marked like the
    # document; the take-out also shows the document's own sections before and after.
    "take_out_point": ["changes[].before", "changes[].after", *_POINT_TEXT],
    "decide_open_points": list(_POINT_TEXT),
    "change_cv_certificate": list(_POINT_TEXT),
    "apply_figure_out": list(_POINT_TEXT),
    # ADR-107: the inline letter generation answers ready with its open points.
    "generate_cover_letter": list(_POINT_TEXT),
}


def _field_present(payload: dict, path: str) -> bool:
    """A declared field path (``a.b[].c``) names text that is in ``payload``."""
    nodes: list = [payload]
    for part in path.split("."):
        many = part.endswith("[]")
        name = part[:-2] if many else part
        nxt: list = []
        for node in nodes:
            value = node.get(name) if isinstance(node, dict) else None
            if many:
                nxt.extend(value if isinstance(value, list) else [])
            elif value is not None:
                nxt.append(value)
        nodes = nxt
    return any(bool(n) for n in nodes)


def _marked_document(payload, tool: str):
    """Attach the generated-document `untrusted_content` object when *tool*'s
    document text is present; otherwise return the payload untouched."""
    from applire.services.untrusted_text import mark_tool_result

    if not isinstance(payload, dict):
        return payload
    fields = [f for f in _GENERATED_DOCUMENT_FIELDS[tool] if _field_present(payload, f)]
    if not fields:
        return payload
    return mark_tool_result(payload, fields, kind="generated_document")


def _with_retry_advice(payload):
    """788:134 (Hazelnut build 7, WP-O): a failed generation tells the agent, as a
    typed field, whether sending the same request again can help — ``retryable``
    beside the status door's stable ``error_code`` (``llm_timeout`` /
    ``provider_unavailable`` / ``llm_truncated`` = the provider's side; the guide
    says: retry once, unchanged). Untouched on every other status."""
    from applire.services.generation_errors import is_retryable

    if isinstance(payload, dict) and payload.get("status") == "failed":
        payload["retryable"] = is_retryable(payload.get("error_code"))
    return payload


# Final review I-2 — an ats-report check can carry `unreviewed_changes[]`: the
# verbatim before/after text of the sections Applire changed after its last
# check. That is the writer's output (kind `generated_document`), on a payload
# that ALREADY carries the job-posting `untrusted_content` (keywords). The
# single-object `untrusted_content` cannot hold two kinds without changing its
# shape for every client that reads it today, so the second kind rides in a
# sibling top-level key of the SAME object shape. Added only when a delta is
# actually present.
_UNREVIEWED_DELTA_FIELDS = [
    "report.checks[].unreviewed_changes[].before",
    "report.checks[].unreviewed_changes[].after",
]


def _with_unreviewed_delta_marking(payload):
    from applire.services.untrusted_text import untrusted_content

    if not isinstance(payload, dict):
        return payload
    checks = ((payload.get("report") or {}).get("checks")) or []
    if any(isinstance(c, dict) and c.get("unreviewed_changes") for c in checks):
        payload["untrusted_generated_content"] = untrusted_content(
            _UNREVIEWED_DELTA_FIELDS, "generated_document"
        )
    return payload


def _with_statement_reason_marking(payload, prefix: str = ""):
    """ADR-103 / founder ruling SG-18: a held statement's card line carries the
    statement call's own analysis (``verdict.detail`` and ``detail_params.reason``) —
    model-written text, marked as document content like every point text. Rides in
    the sibling ``untrusted_generated_content`` key (the I-2 shape); added only when a
    reason is present, extended when that key is already there."""
    from applire.services.untrusted_text import untrusted_content

    if not isinstance(payload, dict):
        return payload
    report = payload.get(prefix[:-1]) if prefix else payload
    claims = (report or {}).get("claims") if isinstance(report, dict) else None
    if not any(
        isinstance(c, dict) and ((c.get("verdict") or {}).get("detail_params") or {}).get("reason")
        for c in claims or []
    ):
        return payload
    fields = [f"{prefix}claims[].verdict.detail", f"{prefix}claims[].verdict.detail_params.reason"]
    have = payload.get("untrusted_generated_content")
    if isinstance(have, dict) and isinstance(have.get("fields"), list):
        have["fields"].extend(x for x in fields if x not in have["fields"])
    else:
        payload["untrusted_generated_content"] = untrusted_content(fields, "generated_document")
    return payload


def _marked(payload, kind: str):
    """Attach the ADR-084 `untrusted_content` object for *kind*.

    One line at each door's `return`; a non-dict payload passes through
    untouched, because a marking helper must never become a new way for a door
    to fail.
    """
    from applire.services.untrusted_text import mark_tool_result

    return mark_tool_result(payload, _JD_DERIVED_FIELDS[kind])


# ---------------------------------------------------------------------------
# Tools (7.2 – 7.8)
# ---------------------------------------------------------------------------


async def _count_agent_import(db, uid) -> None:
    """ADR-096 cl. 7: the agent's import counts like the upload door's job row.

    Committed here, BEFORE the extraction: the per-subject lock of the debit
    (``pg_advisory_xact_lock``) ends with this transaction, so it is not held
    across minutes of model work (which would stall the person's other debited
    doors). As at the upload door, an import that then fails still counts (no
    refund — RULING A-2 (f)); each call is one import, as each upload is one job.
    A refusal reaches the agent as ``admission_refused`` (-32004, the code
    first) through the wrapper's ``internal_unexpected``.
    """
    await allowance.debit_for_door(db, uid, "profile_import", ref=f"mcp-{uuid.uuid4()}")
    await db.commit()


@agent_tool(
    admits="model_work",
    description=(
        "Seed or extend the Master Profile from a CV. Provide file_base64 "
        "(base64 PDF, <=10 MB) or text (extracted CV text). Call once per CV "
        "to merge several. If the "
        "pre-merge integrity gate HOLDS it, nothing is merged: gated=true with "
        "a staged_id — put the choice to the human, then resolve_held_merge."
    )
)
async def import_cv(
    file_base64: str | None = None,
    filename: str | None = None,
    text: str | None = None,
) -> dict:
    # `filename` names the stored source document (#367 — it used to be reserved
    # and ignored, because this door persisted no source document at all).
    provider = get_provider()
    storage = get_storage()
    if file_base64:
        try:
            raw = base64.b64decode(file_base64, validate=True)
        except (binascii.Error, ValueError):
            raise invalid_input("file_base64 is not valid base64")
        if len(raw) > MAX_CV_BYTES:
            raise invalid_input(
                "CV exceeds 10 MB after decoding — "
                "upload large files via REST POST /api/profile/import-jobs "
                "(async; poll GET /api/profile/import-jobs/{import_id}) instead."
            )
        async with get_db() as db:
            uid = await _current_user_id(db)
            await _count_agent_import(db, uid)
            try:
                result = await profile_svc.import_from_pdf(
                    raw, db, provider,
                    storage=storage,
                    filename=filename or "import.pdf",
                    user_id=uid,
                )
            except ReconcileFailedError as exc:
                raise internal(
                    _IMPORT_NOT_SAVED_RETRIED if getattr(exc, "retried", False) else _IMPORT_NOT_SAVED
                )
            except LLMResponseParseError:
                raise internal(_REPLY_UNREADABLE)
            except ValueError as exc:
                raise invalid_input(str(exc))
            except VaultWriteRevertedError as exc:
                # ADR-063 amended 2026-08-28 (#597) — mirrors the
                # LLMTruncatedError idiom `send_message`/`resolve_gap` use
                # below: nothing was stored, name the retry.
                raise internal(f"{exc} Nothing was stored — retry the import.")
            except ownership.OwnedNotFound:
                raise  # foreign = missing: the wrapper answers not_found (S-10)
            except Exception as exc:
                raise internal_unexpected(exc, where="import_cv")
    elif text and text.strip():
        async with get_db() as db:
            uid = await _current_user_id(db)
            await _count_agent_import(db, uid)
            try:
                result = await profile_svc.import_from_text(
                    text.strip(), db, provider,
                    storage=storage,
                    filename=filename or "import.txt",
                    user_id=uid,
                )
            except ReconcileFailedError as exc:
                raise internal(
                    _IMPORT_NOT_SAVED_RETRIED if getattr(exc, "retried", False) else _IMPORT_NOT_SAVED
                )
            except LLMResponseParseError:
                raise internal(_REPLY_UNREADABLE)
            except ValueError as exc:
                raise invalid_input(str(exc))
            except VaultWriteRevertedError as exc:
                raise internal(f"{exc} Nothing was stored — retry the import.")
            except ownership.OwnedNotFound:
                raise  # foreign = missing: the wrapper answers not_found (S-10)
            except Exception as exc:
                raise internal_unexpected(exc, where="import_cv")
    else:
        raise invalid_input("Provide either file_base64 (base64 PDF) or text")
    # #367 — the US167/ADR-041 gate now fires on this door too. A HOLD is not an
    # error: nothing was merged, the extraction is parked, and the human decides.
    if getattr(result, "status", None) == "GATED":
        return _held_import_summary(result)
    return _profile_summary(result)


@agent_tool(
    admits="model_work",
    description=(
        "Analyse a job description and return a structured JobAnalysis. "
        "Provide exactly one of: text (the JD body) or url (scraped "
        "server-side). Pass role_title/company_name to override the values "
        "inferred from the body. duplicate_of and jd_language: see guide."
    )
)
async def analyze_jd(
    text: str | None = None,
    url: str | None = None,
    role_title: str | None = None,
    company_name: str | None = None,
) -> dict:
    if not text and not url:
        raise invalid_input("Provide either text or url")
    if text and url:
        raise invalid_input("Provide only one of text or url")
    provider = get_provider()
    source_url = None
    if url:
        try:
            jd_text = await scrape_job_url(url)
        except ScraperError as exc:
            # #726 / ADR-058 door parity: a machine-readable reason beside the text.
            # FastMCP wraps any exception raised in a tool body into text-only
            # ToolError content, so ``data`` never reaches the agent over the
            # door; the reason therefore leads the message as ``[<code>]`` too.
            raise McpError(
                ErrorData(
                    code=_INVALID_INPUT_CODE,
                    message=f"[{exc.code}] Could not scrape {url}: {exc}",
                    data={"reason": exc.code},
                )
            )
        source_url = url
    else:
        jd_text = text.strip()
        if not jd_text:
            raise invalid_input("text must not be empty")
    uid = await _current_user_id()
    async with get_db() as db:
        try:
            # RD-2 / ADR-092 cl. 5(b): the service get-or-creates THIS user's
            # application link to the shared posting and returns their labels.
            result = await job_svc.analyze_jd(
                jd_text,
                db,
                provider,
                source_url=source_url,
                role_title_override=role_title,
                company_name_override=company_name,
                user_id=uid,
            )
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="analyze_jd")
        # Branch F (E039/US220): the service computes `duplicate_of` BEFORE it
        # creates the caller's link (a recognised repost gets a hidden link,
        # ruling 4a-1) — a post-hoc lookup here would always match the link the
        # analysis itself just created. The result is returned as-is.
    return _marked(result.model_dump(mode="json"), "analyze_jd")


@agent_tool(description="Return the current MasterProfile.")
async def get_profile() -> dict:
    uid = await _current_user_id()
    async with get_db() as db:
        result = await profile_svc.get_profile(db, user_id=uid)
    if result is None:
        # #603 (agent collector): the message used to name a REST path the agent
        # cannot call. An error an agent reads must name the TOOL that fixes it.
        raise not_found(
            "No profile found — call import_cv first with the candidate's CV "
            "(base64 PDF or plain text)."
        )
    return result.model_dump(mode="json")


@agent_tool(
    description=(
        "Update one MasterProfile section. "
        f"section: one of {', '.join(sorted(profile_svc._VALID_SECTIONS))}. "
        "Lists REPLACED WHOLESALE, objects PATCHED. "
        "basis_updated_at: get_profile's updated_at; stale → refused."
    )
)
async def update_profile(
    section: str, data: dict | list, basis_updated_at: str | None = None
) -> dict:
    # #337 / ADR-058 clause 2 — the REST route passes a provider and this tool
    # did not, so `patch_profile_section`'s `if provider is not None` gate meant
    # a skills edit was enriched through the UI and silently not through the
    # agent door. Same intake, different vault state, decided by entry path.
    # Ruling C-1: the edit itself needs no admission; the estimate layered on it
    # runs only for an admitted person (the REST door's ``_get_optional_provider``).
    provider = get_provider() if allowance.admitted_or_none() is not None else None
    # ADR-063 amended 2026-08-25 (ADR-058 parity): the same OPTIONAL basis the
    # REST door takes; omitted = last-write-wins exactly as before.
    basis: datetime | None = None
    if basis_updated_at:
        try:
            basis = datetime.fromisoformat(basis_updated_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise invalid_input(f"basis_updated_at is not an ISO datetime: {exc}")
    uid = await _current_user_id()
    async with get_db() as db:
        try:
            # Sorbet WP-Q10: the confirmation record is not agent-writable here —
            # confirm_posting_terms is the agent's door to it.
            result = await profile_svc.patch_profile_section(
                section, data, db, provider=provider, basis_updated_at=basis,
                keep_stored_confirmations=True,
                user_id=uid,
            )
        except StaleEditError as exc:
            raise invalid_input(str(exc))
        except ValueError as exc:
            raise invalid_input(str(exc))
        except LookupError as exc:
            raise not_found(str(exc))
    return result.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Master Profile Health — the E033 Branch-H surfaces on the agent door (#58)
#
# ADR-054 amended 2026-09-11. Three reads/writes the UI has had since E033 and
# the agent channel had not: the deterministic health assessment (US160), the
# single-level merge undo (US168 / ADR-042), and the relay of a merge the
# pre-merge integrity gate held (US167).
#
# The STANDALONE PROFILE REVIEW (US165) is deliberately NOT mirrored as a
# question loop here. ADR-058 clause 5 settles the shape: on the agent door the
# elicitation front-end is the CALLER's model, so Applire publishes the AGENDA
# (`completeness.field_gaps` — the same `gap_detector_mode_c` list Mode C walks,
# US179) and the agent asks in its own words, writing back through the doors
# that already exist (`submit_testimony`, `submit_claims`, `update_profile`,
# `add_role`). Mode C stays the human door's front-end.
# ---------------------------------------------------------------------------


def _held_merge_summary(record, account_name: str | None) -> dict:
    """Door adapter for one upload the US167 gate is holding.

    ADR-066 permits a door to ADAPT; it forbids a door to branch on a business
    rule. The rule here is `list_open_gates` (shared, in the service); what a
    given door shows of a parked row is presentation — the REST door builds
    `UploadHistoryItem` from the same two fields (`routers/profile.py:604-616`).
    Both are pinned to one source by
    `test_held_merge_summary_reads_the_same_name_as_the_rest_door`.
    """
    staged = record.staged_extraction or {}
    return {
        "staged_id": str(record.id),
        "gate": record.gate_status,
        "original_filename": record.original_filename,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "account_name": account_name,
        "cv_name": (staged.get("personal_info") or {}).get("name"),
    }


@agent_tool(
    description=(
        "Read Master Profile health: severity-tagged integrity issues, a "
        "completeness score with field-level gaps, and every import the "
        "pre-merge gate is HOLDING. field_gaps is the "
        "no-JD review agenda (guide)."
    )
)
async def get_profile_health() -> dict:
    uid = await _current_user_id()
    async with get_db() as db:
        health = await profile_svc.get_profile_health(db, user_id=uid)
        profile = await profile_svc.get_profile(db, user_id=uid)
        account_name = (
            profile.profile.personal_info.name if profile is not None else None
        ) or None
        held = await profile_svc.list_open_gates(db, user_id=uid)
        # #674 line 72 (ADR-063 door parity) — the hub's third fact beside the
        # issues and the held merges: what the last write RECOGNISED as already
        # present. An agent whose import came back `partial` reads the reason
        # here, the same way it reads a hold's two names here and not off the
        # black-box import summary.
        recent_matched = await _recent_matched(db, uid)
    payload = health.model_dump(mode="json")
    payload["held_merges"] = [_held_merge_summary(r, account_name) for r in held]
    payload["recent_matched"] = recent_matched
    return payload


@agent_tool(
    description=(
        "Undo the last Master Profile merge (restores the pre-merge snapshot). "
        "Single-level and idempotent: nothing left to undo returns "
        "restored=false. Relay discarded_later_edits (guide)."
    )
)
async def undo_last_merge() -> dict:
    from applire.services.profile.snapshots import undo_last_merge as undo_svc

    uid = await _current_user_id()
    async with get_db() as db:
        result = await undo_svc(db, user_id=uid)
    return {
        "restored": result.restored,
        "discarded_later_edits": result.discarded_later_edits,
    }


@agent_tool(
    description=(
        "Swap the German and the English wording of a profile name (guide)."
    )
)
async def swap_name_languages(section: str, entry_id: str, field: str) -> dict:
    """ADR-110 (#889) — the agent form of „Zuordnung vertauschen“."""
    from applire.services.profile.names import recorded, swap_name_languages as swap_svc

    uid = await _current_user_id()
    async with get_db() as db:
        try:
            result = await swap_svc(db, section=section, entry_id=entry_id, field=field, user_id=uid)
        except LookupError:
            raise not_found("This entry and field hold no name recorded in two languages.")
    entry = next(e for e in getattr(result.profile, section) if e.id == entry_id)
    return {"section": section, "entry_id": entry_id, "field": field, **recorded(entry, field)}


@agent_tool(
    description=(
        "Resolve an import the pre-merge integrity gate held (staged_id from "
        "get_profile_health.held_merges). decision: 'merge' or 'discard'. "
        "RELAY ONLY — put the choice to the human and pass their answer; "
        "identity is never the agent's call."
    )
)
async def resolve_held_merge(staged_id: str, decision: str) -> dict:
    from applire.services.profile import (
        StagedExtractionAlreadyResolved,
        StagedExtractionNotFound,
    )

    sid = _parse_uuid(staged_id, "staged_id")
    if decision not in ("merge", "discard"):
        raise invalid_input(
            f"decision must be 'merge' or 'discard', got: {decision!r}"
        )
    # 'merge' is model work (the reconcile merge); 'discard' is not (ruling C-1).
    provider = None
    if decision == "merge":
        try:
            allowance.admit_from_facts("model_work")
        except allowance.AdmissionRefused as exc:
            raise admission_refused(exc)
        log_consent_live.arm()
        provider = get_provider()
    uid = await _current_user_id()
    async with get_db() as db:
        try:
            await _owned(db, UploadRecord, sid, "held merge")
        except ownership.OwnedNotFound:
            raise not_found(
                f"No held merge with staged_id {staged_id} — call "
                "get_profile_health and read held_merges for the open ones."
            )
        try:
            result = await profile_svc.resolve_staged_extraction(
                db, sid, action=decision, user_id=uid, provider=provider
            )
        except StagedExtractionNotFound:
            raise not_found(
                f"No held merge with staged_id {staged_id} — call "
                "get_profile_health and read held_merges for the open ones."
            )
        except StagedExtractionAlreadyResolved as exc:
            raise invalid_input(f"That held merge was already resolved ({exc}).")
        except ValueError as exc:
            raise invalid_input(str(exc))
    # The stored entry an item was aimed at stays with the profile's own doors.
    return {
        **result.model_dump(mode="json", exclude={"not_applied": {"__all__": {"entry_label"}}}),
        "second_names": _second_name_summary(result.second_names),
    }


@agent_tool(
    description=(
        "Status of the files uploaded in Applire and of the comparisons waiting "
        "for them: per file state and reason, open contradictions (guide)."
    )
)
async def get_import_status() -> dict:
    from applire.services.profile.import_status import get_import_status as status_svc

    uid = await _current_user_id()
    async with get_db() as db:
        result = await status_svc(db, user_id=uid)
    return _marked(result.model_dump(mode="json"), "get_import_status")


@agent_tool(
    description=(
        "Go on without a file that could not be read (import_id from "
        "get_import_status, state failed). Only on the human's word."
    )
)
async def settle_import_file(import_id: str) -> dict:
    from applire.services.profile import import_jobs

    iid = _parse_uuid(import_id, "import_id")
    uid = await _current_user_id()
    async with get_db() as db:
        try:
            await import_jobs.settle_failed_file(db, iid, user_id=uid)
        except import_jobs.ImportFileNotFound:
            raise not_found(f"No import with id {import_id}")
        except import_jobs.ImportFileNotOpen:
            raise invalid_input("Only a file in state 'failed' can be left out this way.")
    return {"import_id": import_id, "settled": True}


@agent_tool(
    admits="model_work",
    description=(
        "Submit facts elicited from the candidate, in their own words; "
        "Applire reconciles them into the profile with receipts. Recorded, "
        "not verified — the vault stays self-attested. Read schema://claims "
        "first (max 20/call). Optional `gap` = "
        "EXACT concept string from analyze_gaps (requires job_id). Ambiguous/"
        "conflicting claims are parked in the profile Health hub, reported "
        "per claim."
    )
)
async def submit_claims(claims: list[dict], job_id: str | None = None) -> dict:
    from pydantic import ValidationError

    from applire.schemas.claims import ClaimsSubmission
    from applire.services.profile.reconcile.agent_bridge import submit_agent_claims

    try:
        submission = ClaimsSubmission.model_validate({"claims": claims})
    except ValidationError as exc:
        raise invalid_input(str(exc))
    jid = _parse_uuid(job_id, "job_id") if job_id is not None else None
    provider = get_provider()
    uid = await _current_user_id()
    async with get_db() as db:
        # MD-23: posting access is the door's check (ADR-092 cl. 5c).
        if jid is not None:
            await _owned_job(db, jid)
        try:
            result = await submit_agent_claims(submission, jid, db, provider, user_id=uid)
        except ValueError as exc:
            raise invalid_input(str(exc))
        except LookupError as exc:
            raise not_found(str(exc))
    return _marked(result.model_dump(mode="json"), "submit_claims")


@agent_tool(
    admits="model_work",
    description=(
        "Reconcile ONE whole free-text testimony document into the profile "
        "with receipts (itemized claims: use submit_claims instead). Read "
        "schema://testimony first."
    )
)
async def submit_testimony(text: str) -> dict:
    from pydantic import ValidationError

    from applire.schemas.testimony import TestimonyRequest
    from applire.services.profile.reconcile.testimony_bridge import (
        submit_testimony as submit_testimony_svc,
    )

    try:
        request = TestimonyRequest(text=text)
    except ValidationError as exc:
        raise invalid_input(str(exc))
    provider = get_provider()
    uid = await _current_user_id()
    async with get_db() as db:
        try:
            result = await submit_testimony_svc(request.text, db, provider, user_id=uid)
        except LookupError as exc:
            raise not_found(str(exc))
    # #674 line 72 — `matched` rides the result DTO (ADR-063 door parity); this
    # door is not black-box (it returns `changes` with old and new values), so
    # the vault's own surface form is included.
    payload = result.model_dump(mode="json")
    payload["matched"] = _match_receipt_summary(
        payload.get("matched"), reveal_existing=True
    )
    payload["summary"] = _testimony_summary(payload)
    return payload


def _testimony_summary(payload: dict) -> str:
    """788:133 (Hazelnut build 7, WP-O): one sentence that separates "what landed"
    from "what waits". ``status`` names the single most actionable outcome
    (precedence error > needs_confirmation > conflict > partial > applied …), so
    a submission whose 12 changes all landed beside one parked conflict reads
    ``conflict`` — Kaile took that for "not accepted". The counts come from the
    same payload; nothing is re-judged here."""
    if payload.get("status") == "error":
        return "Nothing was saved — see detail."
    applied = len(payload.get("changes") or [])
    waiting = []
    if payload.get("confirmations"):
        waiting.append(f"{len(payload['confirmations'])} confirmation(s) for the person")
    if payload.get("conflicts"):
        waiting.append(f"{len(payload['conflicts'])} conflict(s) for the person")
    if payload.get("not_applied"):
        waiting.append(f"{len(payload['not_applied'])} part(s) not applied (see not_applied)")
    if payload.get("follow_up_questions"):
        # #853 shape 2 — the person said they have no example; ask them once.
        waiting.append(
            f"{len(payload['follow_up_questions'])} question(s) for the person "
            "(see follow_up_questions)"
        )
    head = f"{applied} change(s) saved to the profile."
    if not waiting:
        return head
    return f"{head} Waiting: {', '.join(waiting)} — the saved changes stay either way."


@agent_tool(admits="model_work", description="Analyse gaps between the current profile and the specified job.")
async def analyze_gaps(job_id: str) -> dict:
    jid = _parse_uuid(job_id, "job_id")
    provider = get_provider()
    uid = await _current_user_id()
    async with get_db() as db:
        # MD-23: posting access is the door's check (ADR-092 cl. 5c).
        await _owned_job(db, jid)
        try:
            # 788:L24 (ADR-089/090 amended): the UI's path — first analysis
            # once, then the answer-scoped refresh (per-requirement merge).
            result = await gap_svc.analyze_or_refresh_gaps(jid, db, provider, user_id=uid)
        except LookupError as exc:
            raise not_found(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="analyze_gaps")
    return _marked(result.model_dump(mode="json"), "analyze_gaps")


@agent_tool(
    admits="model_work",
    description=(
        "Start a gap-fill interview session for the given job (call "
        "analyze_gaps first). Omit job_id to start the profile review that "
        "answers the vault's parked confirmations and conflicts. Returns "
        "session_id and the first question."
    )
)
async def run_interview(job_id: str | None = None) -> dict:
    provider = get_provider()
    uid = await _current_user_id()
    if job_id is None:
        # A-1 (788:L13/L20/L23/L29/L37, ADR-058 amended): the UI's Health-hub
        # "Resolve" button starts exactly this session (POST
        # /api/session/profile-review); its answers go through `send_message`
        # like any interview turn. It walks only the parked conflicts and
        # confirmations — deterministic option picks, no LLM question per turn —
        # never the field-gap agenda (`completeness.field_gaps`), which stays the
        # agent's own to ask (ADR-058 note 2026-09-11). Its payload carries no
        # job-posting text, so it is not marked.
        async with get_db() as db:
            try:
                result = await session_svc.create_profile_review_session(
                    db, provider, user_id=uid
                )
            except LookupError as exc:
                raise not_found(str(exc))
            except ownership.OwnedNotFound:
                raise
            except Exception as exc:
                raise internal_unexpected(exc, where="run_interview")
        return result.model_dump(mode="json")
    jid = _parse_uuid(job_id, "job_id")
    async with get_db() as db:
        # MD-23: posting access is the door's check (ADR-092 cl. 5c).
        await _owned_job(db, jid)
        try:
            from applire.schemas.session import SessionCreateRequest as _SCR
            result = await session_svc.create_session(
                _SCR(job_id=jid), db, provider, user_id=uid
            )
        except LookupError as exc:
            raise not_found(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="run_interview")
    return _marked(result.model_dump(mode="json"), "session")


@agent_tool(
    admits="model_work", unless="take_back",
    description=(
        "Answer an interview. Returns next question or {complete: true}; "
        "'done' ends it. 'pending_confirmations': send one 'option' "
        "VERBATIM. On a dispute send 'outcome', not choice text."
    )
)
async def send_message(
    session_id: str, message: str = "", no_figure: bool = False, outcome: str | None = None,
    closed_answer: str = "", take_back: str = "",
) -> dict:
    sid = _parse_uuid(session_id, "session_id")
    if take_back:
        # The web receipt's "Zurücknehmen": the same service as
        # POST /api/session/{id}/take-back-no. No model work.
        if message.strip() or no_figure or outcome or closed_answer:
            raise invalid_input("take_back goes alone: leave the other fields empty")
        uid = await _current_user_id()
        async with get_db() as db:
            await _owned(db, InterviewSession, sid, "interview session")
            try:
                taken = await session_svc.take_back_closed_no(sid, take_back, db, user_id=uid)
            except session_svc.closed_answer_undo.NothingToTakeBack:
                raise invalid_input(
                    "nothing_to_take_back: this interview holds no does_not_apply on "
                    "that requirement; closed_no_open lists what can be taken back."
                )
            except LookupError as exc:
                raise not_found(str(exc))
        return _marked(TakeBackNoResponse(**taken).model_dump(mode="json"), "session")
    if closed_answer and closed_answer not in ("does_not_apply", "skip"):
        raise invalid_input("closed_answer must be 'does_not_apply' or 'skip'")
    if not (message.strip() or outcome or closed_answer):
        raise invalid_input("message must not be empty")
    provider = get_provider()
    uid = await _current_user_id()
    async with get_db() as db:
        await _owned(db, InterviewSession, sid, "interview session")
        try:
            result = await session_svc.send_message(
                sid, message.strip(), db, provider, user_id=uid,
                no_figure=bool(no_figure), door="agent", outcome=outcome or None,
                closed_answer=closed_answer or None,
            )
        except LookupError as exc:
            raise not_found(str(exc))
        except session_svc.OutcomeNotOffered:
            raise invalid_input("outcome_not_offered: use one of current_conflict.outcomes.")
        except session_svc.NoFigureNotOffered as exc:
            # #856 RULING M-5a — a gap question only; nothing was read or written.
            raise invalid_input(str(exc))
        except ReconcileFailedError:
            raise internal(_ANSWER_NOT_SAVED)
        except LLMResponseParseError:
            raise internal(_REPLY_UNREADABLE)
        except ValueError as exc:
            raise invalid_input(str(exc))
        except LLMTruncatedError as exc:
            raise internal(
                f"{exc} The turn was rolled back — resend the same message to retry."
            )
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="send_message")
    return _marked(result.model_dump(mode="json"), "session")


@agent_tool(
    admits="model_work",
    description=(
        "Answer send_message's interpreted.other_facts: show them to the person, "
        "ask whether to add them to their profile, pass their yes/no as accept. "
        "Never decide for them. Returns the receipt."
    )
)
async def answer_other_facts(session_id: str, accept: bool) -> dict:
    """TF-6 (ADR-099 cl. 11 am. 2026-12-23; ADR-054 parity) — the agent form of
    the review card's „Übernehmen“ / „Nicht übernehmen“: the same service as
    ``POST /api/session/{id}/other-facts``. The facts come from the session's
    held offer only; this tool carries no text."""
    sid = _parse_uuid(session_id, "session_id")
    provider = get_provider()
    uid = await _current_user_id()
    async with get_db() as db:
        await _owned(db, InterviewSession, sid, "interview session")
        try:
            result = await session_svc.answer_other_facts(
                sid, bool(accept), db, provider, user_id=uid
            )
        except session_svc.NoPendingFacts:
            raise invalid_input(
                "no_pending_facts: this session holds no other facts to answer "
                "(none were offered, or they were already answered)."
            )
        except LookupError as exc:
            raise not_found(str(exc))
        except ReconcileFailedError:
            raise internal(_ANSWER_NOT_SAVED)
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="answer_other_facts")
    return result.model_dump(mode="json")


@agent_tool(
    admits="model_work",
    description=(
        "Resolve ONE gap cluster in a single call — the agent-channel form of "
        "the UI's targeted gap fill. Pass job_id, a gap_id from analyze_gaps' "
        "gap_clusters, and the candidate's own testimony. Returns {status, "
        "coverage, open_concepts, budget_remaining, follow_up_question?}. "
        "Stateless (see guide)."
    )
)
async def resolve_gap(job_id: str, gap_id: str, answer: str) -> dict:
    from applire.services.interview.signals import is_termination_signal

    jid = _parse_uuid(job_id, "job_id")
    gap_id = (gap_id or "").strip()
    answer = (answer or "").strip()
    if not gap_id:
        raise invalid_input("gap_id must not be empty")
    if not answer:
        raise invalid_input("answer must not be empty")
    # The answer is TESTIMONY, not a control word: a bare 'skip'/'done'/… would
    # be read as ending the session (and report a bogus 0.0 completeness). To
    # skip a gap, simply don't call resolve_gap for it.
    if is_termination_signal(answer):
        raise invalid_input(
            "answer must be the candidate's testimony about this gap, not a "
            "control word like 'skip'/'done'. To skip a gap, don't resolve it."
        )
    provider = get_provider()
    uid = await _current_user_id()
    async with get_db() as db:
        # MD-23: posting access is the door's check (ADR-092 cl. 5c).
        await _owned_job(db, jid)
        valid_ids = await session_svc.gap_cluster_ids(jid, db, user_id=uid)
        if valid_ids is None:
            raise not_found(
                "No gap analysis found for this job — call analyze_gaps first."
            )
        if not valid_ids:
            raise invalid_input(
                "This job's gap analysis has no gap clusters to resolve "
                "(near-complete match) — proceed to generate/render."
            )
        if gap_id not in valid_ids:
            raise invalid_input(
                f"Unknown gap_id {gap_id!r}. Valid gap cluster ids: "
                f"{', '.join(valid_ids)}"
            )
        # Don't stomp an in-progress full interview (guided OR targeted):
        # _create_micro_session completes any active session wholesale,
        # discarding its remaining question plan. A leftover Gap-Click
        # micro-session is safe to reap — active_full_interview_exists is the
        # predicate that tells one apart from a full MODE A targeted run
        # (#627: both persist mode="targeted", so a plain mode comparison
        # here used to protect only a guided run, not a half-finished
        # targeted one).
        if await session_svc.active_full_interview_exists(jid, db, user_id=uid):
            raise invalid_input(
                "A full interview is in progress for this job — finish it "
                "(reply 'done') before resolving gaps one at a time."
            )
        # ADR-089 clause 7 — a retried call is not a new answer. When the
        # testimony is identical (after normalisation) to the answer this gap
        # last recorded, the earlier call's turn already committed: refuse it
        # BEFORE a session is opened, so the retry charges no budget.
        last_answer = await session_svc.last_recorded_answer(jid, gap_id, db, user_id=uid)
        if session_svc.same_testimony(last_answer, answer):
            lang = await session_svc.get_conversation_language(db, job_id=jid, user_id=uid)
            raise invalid_input(
                session_svc.gap_record_copy("identical_retry", lang, gap_id=repr(gap_id))
            )
        from applire.schemas.session import SessionCreateRequest as _SCR

        try:
            created = await session_svc.create_session(
                _SCR(job_id=jid, mode="targeted", target_gap=gap_id), db, provider,
                user_id=uid,
            )
            result = await session_svc.send_message(
                created.session_id, answer, db, provider, user_id=uid
            )
        except session_svc.GapNotAskableError as exc:
            # ADR-089 clause 7 — budget spent, or already covered/declined.
            raise invalid_input(exc.message)
        except LookupError as exc:
            raise not_found(str(exc))
        except ReconcileFailedError:
            raise internal(_ANSWER_NOT_SAVED)
        except LLMResponseParseError:
            raise internal(_REPLY_UNREADABLE)
        except ValueError as exc:
            raise invalid_input(str(exc))
        except LLMTruncatedError as exc:
            raise internal(
                f"{exc} The turn was rolled back (nothing saved) — call "
                "resolve_gap again with the same arguments to retry."
            )
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="resolve_gap")

        # The turn's own record decides the status; a turn that wrote none
        # (a legacy analysis row) keeps the pre-ADR-089 status and reports the
        # cluster as the latest row carries it.
        turn_coverage = result.cluster_coverage
        coverage = turn_coverage or await session_svc.cluster_coverage_for(
            jid, gap_id, db, user_id=uid
        )
        completeness = result.completeness_score
        if completeness is None:
            # A follow-up turn is not a completion, so it carries no score of
            # its own; the profile's current completeness is the same fact.
            try:
                completeness = (
                    await session_svc.get_session_state(created.session_id, db, user_id=uid)
                ).completeness_score
            except Exception:
                completeness = None
    # A clean, honest status rather than the internal completion reason:
    #   needs_confirmation — the reconciler flagged an ambiguity it won't guess
    #     (the answer WAS applied, but a refinement is parked for the human);
    #   addressed — the testimony wrote a change into the vault and the gap is
    #     now covered (ADR-089: every requirement in it is backed);
    #   partly_covered (ADR-089) — the testimony wrote a change, but some of
    #     the gap's requirements are still open (`open_concepts`);
    #   denial_recorded (#231) — the testimony explicitly denied a skill and
    #     nothing else changed; the denial IS recorded (metadata.denied_concepts
    #     + a receipt) so a later analyze_gaps run cannot re-infer it via
    #     adjacency — never silently "no_change";
    #   no_change — a valid answer that added nothing AND denied nothing.
    pending = [c.model_dump(mode="json") for c in (result.pending_confirmations or [])]
    conflicts = [c.model_dump(mode="json") for c in (result.pending_conflicts or [])]
    coverage_status = coverage.coverage if coverage is not None else None
    turn_status = turn_coverage.coverage if turn_coverage is not None else None
    if pending or conflicts:
        status = "needs_confirmation"
    elif result.changes_applied:
        if turn_status in (None, "covered"):
            status = "addressed"
        elif turn_status == "declined":
            status = "denial_recorded"
        else:
            status = "partly_covered"
    elif result.denial_recorded:
        status = "denial_recorded"
    else:
        status = "no_change"
    out = {
        "gap_id": gap_id,
        "question_asked": created.first_question,
        "status": status,
        "profile_completeness": completeness,
        "coverage": coverage_status or "open",
        "open_concepts": list(coverage.open_concepts) if coverage is not None else [],
        "budget_remaining": coverage.budget_remaining if coverage is not None else 0,
    }
    # ADR-089 clause 7 — calling resolve_gap again on the same gap_id IS the
    # follow-up turn: the question below is waiting in the gap's session, and
    # the next call's testimony answers it (and counts against the same
    # per-gap budget).
    if not result.complete and result.question:
        out["follow_up_question"] = result.question
    if pending:
        out["pending_confirmations"] = pending
    if conflicts:
        out["pending_conflicts"] = conflicts
    return _marked(out, "resolve_gap")


@agent_tool(
    admits="model_work",
    description=(
        "Generate a tailored CV for the given job; blocks until done. "
        "'needs_confirmation': ask the person, then confirm_posting_terms. "
        "'ready' is not 'verified': "
        "read get_cv_ats_report. Optional target_pages pins the page count "
        f"for this generation ({DEFAULT_REGION}: "
        f"{REGION_NORMS[DEFAULT_REGION].cv_standard_pages} standard, "
        f"{REGION_NORMS[DEFAULT_REGION].cv_max_pages} max); omitted = user "
        "default, then region standard."
    )
)
async def generate_cv(job_id: str, target_pages: int | None = None) -> dict:
    jid = _parse_uuid(job_id, "job_id")
    if target_pages is not None and not (1 <= target_pages <= MAX_TARGET_PAGES):
        raise invalid_input(f"target_pages must be between 1 and {MAX_TARGET_PAGES}")
    provider = get_provider()
    uid = await _current_user_id()
    async with get_db() as db:
        # MD-23: posting access is the door's check (ADR-092 cl. 5c).
        await _owned_job(db, jid)
        # Sorbet WP-Q10 (ruling Q10-6): the posting's terms the person never
        # used are put to the person before the CV — through their agent.
        envelope = await _posting_terms_envelope(db, jid, uid)
        if envelope is not None:
            return _marked(envelope, "posting_terms")
        try:
            result = await cv_svc.generate_cv(
                jid,
                db,
                provider,
                base_url=settings.applire_base_url,
                target_pages=target_pages,
                user_id=uid,
            )
        except LookupError as exc:
            raise not_found(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="generate_cv")
    return result.model_dump(mode="json")


_POSTING_TERMS_ASK = (
    "The job posting uses these terms. They never used them, but their profile "
    "covers them. Which would they name as their own skill? "
    # Ruling Q10-3 = C (founder 2026-11-18): the card footnote's sentence, for the
    # agent to tell the person before confirming (ruling Q10-8).
    "If one of their skills is shown beside a term (in their_words), the CV for "
    "this job names the term in its place."
)


async def _posting_terms_envelope(db, jid, uid) -> dict | None:
    """The `needs_confirmation` result while posting terms are unanswered and not
    left open by the agent; ``None`` when generation may proceed."""
    from applire.services.posting_term_answer import posting_terms_state

    try:
        state = await posting_terms_state(db, jid, uid)
    except Exception as exc:  # noqa: BLE001
        # Fail OPEN to today's generation: the generation seam stamps every
        # unanswered term on its own (stamp_for_generation), so no unticked term
        # can be printed as a skill whether or not this question was asked.
        logger.error(
            "agent door: posting-terms read failed for job %s — generating: %s",
            jid, type(exc).__name__,
        )
        clog.debug("agent door: posting-terms read failed for job %s — generating", jid, exc_info=True)
        return None
    ask = state.agent_must_ask
    if not ask:
        return None
    return {
        "status": "needs_confirmation",
        "kind": "posting_terms",
        "job_id": str(jid),
        "ask_the_person": _POSTING_TERMS_ASK,
        "terms": ask,
        "next": "confirm_posting_terms",
    }


@agent_tool(
    description=(
        "Answer generate_cv's posting_terms question. confirmed: only terms "
        "the PERSON said are theirs (profile skills, origin agent). declined: "
        "only terms the PERSON said are not theirs (not asked again). "
        "leave_open=true, alone: you could not ask; the web app still asks."
    )
)
async def confirm_posting_terms(
    job_id: str,
    confirmed: list[str] | None = None,
    leave_open: bool = False,
    declined: list[str] | None = None,
) -> dict:
    from applire.services.posting_term_answer import (
        ConflictingAnswer,
        UnknownTerms,
        answer_posting_terms,
    )

    jid = _parse_uuid(job_id, "job_id")
    uid = await _current_user_id()
    async with get_db() as db:
        await _owned_job(db, jid)
        try:
            state = await answer_posting_terms(
                db, jid, uid, confirmed=list(confirmed or []), via="agent",
                leave_open=leave_open, declined=list(declined or []),
            )
        except (UnknownTerms, ConflictingAnswer) as exc:
            raise invalid_input(str(exc))
        except LookupError as exc:
            raise not_found(str(exc))
    out = state.as_dict()
    out["may_generate"] = not state.agent_must_ask
    return _marked(out, "posting_terms")


@agent_tool(
    description=(
        "Poll the status of a CV generation. "
        "Returns {cv_id, status, html_url?, pdf_url?, expires_at?, "
        "tailored_data?, open_points?} — tailored_data is the CV's text once ready; "
        "open_points.tell_person_before_sending: tell the human the points first. "
        "status: 'pending' | 'generating' | 'ready' | 'failed'."
    )
)
async def get_cv_status(cv_id: str) -> dict:
    cid = _parse_uuid(cv_id, "cv_id")
    uid = await _current_user_id()
    async with get_db() as db:
        record = await _owned(db, GeneratedCV, cid, "CV")
        try:
            # ADR-091 cl. 18: the URLs inside are the REST service's unsigned
            # ones; the identity wrapper re-signs them for this user.
            result = await cv_svc.get_cv_status(
                cid, db, settings.applire_base_url, user_id=uid
            )
        except LookupError as exc:
            raise not_found(str(exc))
        payload = _with_retry_advice(result.model_dump(mode="json"))
        # 788:L22/L30 — the CV's own text, the twin of the letter status's
        # `letter_data`: without it an agent judged a CV it could not read.
        payload["tailored_data"] = (
            _cv_readback(record) if payload.get("status") == "ready" else None
        )
        # ADR-107 (DL-1): the links are always given; the open points inform — the
        # agent tells the human before sending and relays their answer (decide_open_points).
        payload["open_points"] = _open_points_envelope(record)
        # ADR-112 (#894): which certificates this CV prints and why, and what it left out.
        payload["certificates"] = (
            (await certificate_panel.certificates_of(cid, db, user_id=uid)).model_dump(mode="json")
            if payload.get("status") == "ready" else None
        )
    return _marked_document(payload, "get_cv_status")


@agent_tool(
    description=(
        "Certificates of a CV (get_cv_status.certificates). action: 'add', 'undo', or "
        "'name' with the human's wording for the CV's language. Only on their word; see guide."
    )
)
async def change_cv_certificate(cv_id: str, certificate_id: str, action: str, name: str = "") -> dict:
    """ADR-112 cl. 11 — the agent form of the panel's „Aufnehmen“, „Rückgängig machen“
    and „Englische Bezeichnung eintragen“."""
    cid = _parse_uuid(cv_id, "cv_id")
    uid = await _current_user_id()
    async with get_db() as db:
        record = await _owned(db, GeneratedCV, cid, "CV")
        try:
            if action == "add":
                out = await certificate_panel.add(cid, certificate_id, db, user_id=uid)
            elif action == "undo":
                out = await certificate_panel.take_back(cid, certificate_id, db, user_id=uid)
            elif action == "name":
                out = await certificate_panel.name_in_document_language(cid, certificate_id, name, db, user_id=uid)
            else:
                raise invalid_input("action must be 'add', 'undo' or 'name'")
        except LookupError as exc:
            raise not_found(str(exc))
        except ValueError as exc:
            raise invalid_input(str(exc))
        await db.refresh(record)
        return _marked_document({
            "cv_id": str(cid),
            "certificates": out.model_dump(mode="json"),
            "open_points": _open_points_envelope(record),
        }, "change_cv_certificate")


def _open_points_envelope(record) -> dict | None:
    """What the agent tells the human about a document before handing it over
    (ADR-107, DL-1: information, never a refusal — every link is always given).

    ``{count, decided, basis, findings, advice?, audit_pending,
    tell_person_before_sending}`` when the document's last review left open points
    (the reviewed final draft, statements the profile does not back, a version not
    re-checked), when only advice is open, or while a re-check of the saved content
    runs; else None. ``tell_person_before_sending`` is true while undecided points
    exist or the re-check runs: the agent puts the points (or "still being checked")
    to the human before sending the file. ``decided`` = the human kept THESE points
    (``decide_open_points``); ``findings`` still lists them."""
    from applire.services import audit_state, review_signals

    pending = audit_state.pending(record)
    check = review_signals.open_points_check(record)
    advice = [_advice_line(n) for n in review_signals.advice_notes(record)] + _field_advice(record)
    advice += _optional_note_lines(record, advice)
    if check is None:
        if not advice and not pending:
            return None
        # DH-1 (founder ruling 2026-11-25): only advice is open — nothing to decide;
        # the lines are suggestions to relay.
        envelope = {"count": 0, "decided": True, "basis": None, "findings": []}
        if advice:
            envelope["advice"] = advice
    else:
        envelope = {
            "count": review_signals.open_points_count(check),
            "decided": review_signals.open_points_pending(record) is None,
            # MD-G9 (D-9): the set the human is shown — decide_open_points names it back.
            "basis": review_signals.decision_basis(check),
            # Sorbet SG2-F: every door that names the count names the points too — the
            # agent puts THESE to the human (the web card's lines), never a bare number.
            "findings": _point_findings(check),
        }
        if advice:
            envelope["advice"] = advice
    # ADR-107: a re-check of the saved content is running — the points may change.
    envelope["audit_pending"] = pending
    envelope["tell_person_before_sending"] = pending or (
        envelope["count"] > 0 and not envelope["decided"]
    )
    return envelope


def _point_findings(check: dict) -> list[dict]:
    """The open points of ``check`` as the agent relays them: ``key``, the statement or
    term in ``text``, a sentence for the person in ``plain``, and ``point: true``
    (DH-1: advice lines ride ``advice``, never here)."""
    return [
        {"key": n.get("key") or n.get("kind"), "text": n.get("text"),
         "plain": point_rules.plain_sentence(n), "point": True}
        for n in (check.get("notes") or []) if isinstance(n, dict)
        # a served note carries its mark; an unmarked one is classed by the same rules
        # (a `note` line — a cut, the optional missing terms — is never a point)
        and (n["point"] if isinstance(n.get("point"), bool) else point_rules.is_point(n))
    ]


def _field_advice(record) -> list[dict]:
    """RULING T-1 (ADR-101): a title translated into a document in another language
    than the profile is not compared; the agent relays it as advice with the title
    the profile records (``blocks: false``)."""
    from applire.services.claim_placement import advice_rows

    report = getattr(record, "truthfulness_report", None)
    return [
        {
            "key": "oracle.titleNotCompared",
            "text": row["text"],
            "plain": (f"“{row['text']}” — a translated title is not compared with the profile, "
                      f"which records “{row['recorded']}” for this position: check that it says the same."),
            "tag": None,
            "blocks": False,
        }
        for row in advice_rows(report if isinstance(report, dict) else None)
    ]


#: Ruling T-6 (GB-16): why a final-review finding whose words are not in the delivered
#: document is advice — the card's line, in English, for the agent to relay.
ANCHOR_NOT_FOUND_WHY = "Refers to text that is not in your document as written."


#: GB-26 (founder ruling 2026-11-30): the final review's optional "still missing" note.
_OPTIONAL_NOTE_KEYS = ("cv.missing_terms", "letter.missing_terms")


def _optional_note_lines(record, have: list[dict]) -> list[dict]:
    """GB-26: the optional "still missing" note as an advice line on EVERY card state —
    also a clean one, where nothing else reaches the agent — exactly as the web card
    shows it; never a point, never holding. A key already among ``have`` (a held card
    serves it as a marked note) is not repeated."""
    report = getattr(record, "ats_report", None)
    checks = report.get("checks") if isinstance(report, dict) else None
    seen = {line.get("key") for line in have}
    out: list[dict] = []
    for c in checks or []:
        if not (isinstance(c, dict) and str(c.get("id") or "").split("#")[0] == "terminal-review"):
            continue
        for n in c.get("notes") or []:
            if (isinstance(n, dict) and n.get("kind") == "note" and n.get("key") in _OPTIONAL_NOTE_KEYS
                    and n["key"] not in seen and any(str(x).strip() for x in n.get("subjects") or [])):
                out.append(_advice_line(n))
                seen.add(n["key"])
        break
    return out


def _advice_line(note: dict) -> dict:
    """DH-1: one advice line for the agent — a sentence to relay, and ``blocks: false``
    (coverage/form points and code facts are not points to decide). A finding whose words
    the anchor check did not find in the document (``anchor_found: false``) carries
    ``why``: the card's line."""
    line = {
        "key": note.get("key") or note.get("kind"),
        "text": note.get("text"),
        # MD-G32 (X-9): a sentence for the person — never the corrector's instruction.
        "plain": point_rules.plain_sentence(note),
        "tag": note.get("tag"),
        "blocks": False,
    }
    if note.get("kind") == "finding" and note.get("anchor_found") is False:
        line["why"] = ANCHOR_NOT_FOUND_WHY
    return line


@agent_tool(
    description=(
        "Relay the human's answer on open review points (status .open_points, "
        "with its basis). keep=true: kept; false withdraws. RELAY ONLY."
    )
)
async def decide_open_points(
    cv_id: str = "", keep: bool = True, cover_letter_id: str = "", basis: str = "",
) -> dict:
    from applire.services import review_signals

    # WP-L (RULING L-1): the letter twin rides the same tool — additive, cv_id stays first.
    if bool(cv_id) == bool(cover_letter_id):
        raise invalid_input("Pass exactly one of cv_id or cover_letter_id.")
    if cover_letter_id:
        kind, Model, label, id_name, raw = (
            "cover_letter", GeneratedCoverLetter, "cover letter", "cover_letter_id", cover_letter_id,
        )
        status_tool = "get_cover_letter_status"
    else:
        kind, Model, label, id_name, raw = "cv", GeneratedCV, "CV", "cv_id", cv_id
        status_tool = "get_cv_status"
    refusal = (
        f"This {label} has no open review points to decide — read "
        f"{status_tool}.open_points first."
    )
    cid = _parse_uuid(raw, id_name)
    uid = await _current_user_id()
    async with get_db() as db:
        record = await _owned(db, Model, cid, label)
        _env = _open_points_envelope(record)
        if keep and (_env is None or not _env.get("count")):  # DH-1: advice alone is no decision
            raise invalid_input(refusal)
        try:
            out = await review_signals.keep(
                kind, cid, review_signals.TERMINAL_REVIEW_KEY, db, keep=keep, user_id=uid,
                basis=basis or None, check_basis=keep,
            )
        except ValueError:
            raise invalid_input(refusal)
        except review_signals.OpenPointsChanged:
            # MD-G9 (D-9): the human decided on a set that is no longer the current
            # one. GB-6: the refusal names where to read the card again and carries
            # no state of it; the human decides on what the agent shows them next.
            raise invalid_input(
                f"The open points changed since they were read. Read "
                f"{status_tool}.open_points again, put the current points to the "
                "human, and relay their answer with the basis from that read."
            )
        return _marked_document(
            {id_name: str(cid), "open_points": _open_points_envelope(out.record)}, "decide_open_points",
        )


def _figure_kind(cv_id: str, cover_letter_id: str):
    """The (kind, Model, label, id_name, raw, status_tool) of the one document a
    figure take-out tool addresses (exactly one of cv_id / cover_letter_id)."""
    if bool(cv_id) == bool(cover_letter_id):
        raise invalid_input("Pass exactly one of cv_id or cover_letter_id.")
    if cover_letter_id:
        return "cover_letter", GeneratedCoverLetter, "cover letter", "cover_letter_id", cover_letter_id, "get_cover_letter_status"
    return "cv", GeneratedCV, "CV", "cv_id", cv_id, "get_cv_status"


def _figure_finding_key(record, text: str, status_tool: str) -> str:
    """#856 M-13: the key of the figure-placement point whose ``text`` is the one
    ``open_points.findings[].text`` shows. Anything else is no figure point."""
    from applire.services import review_actions, review_state

    text = (text or "").strip()
    for f in review_actions.findings_of(record):
        if f.claim_text and f.claim_text.strip() == text and f.claim_detail_key in review_state.FIGURE_PLACEMENT_KEYS:
            return f.key
    raise invalid_input(
        f"No open figure point has that text. Read {status_tool}.open_points again and "
        "pass the text of a figure point exactly as it shows."
    )


@agent_tool(
    admits="model_work",
    description=(
        "Step 1 of a figure point's \"no\": PROPOSES the line without the result; writes "
        "nothing. text = the point's text exactly."
    ),
)
async def propose_figure_out(cv_id: str = "", cover_letter_id: str = "", text: str = "") -> dict:
    from applire.services import review_actions

    kind, Model, label, id_name, raw, status_tool = _figure_kind(cv_id, cover_letter_id)
    cid = _parse_uuid(raw, id_name)
    uid = await _current_user_id()
    provider = get_provider()
    async with get_db() as db:
        record = await _owned(db, Model, cid, label)
        key = _figure_finding_key(record, text, status_tool)
        try:
            p = await review_actions.figure_out(kind, cid, key, db, provider, user_id=uid)
        except (review_actions.FindingNotListed, review_actions.ResolverNotApplicable):
            raise invalid_input(
                f"That point is no longer open. Read {status_tool}.open_points again."
            )
    offered = p.after is not None
    out: dict = {"offered": offered, "before": p.before, "line": p.after if offered else None,
                 "basis": p.basis if offered else None}
    if offered:
        out["next"] = (
            "Show the human the line exactly as it would read. Only on their yes call "
            "apply_figure_out with this line and basis; nothing in the document has changed yet."
        )
    else:
        out["plain"] = "The figure could not be taken out cleanly."
        # SG2-F: the web card then offers "Entfernen"; so does this door.
        out["next"] = (
            "The human either takes the line out (take_out_point with the same text) or "
            "keeps it (decide_open_points with keep=true)."
        )
    return out


@agent_tool(
    description=(
        "Step 2, only on the human's yes: write the proposed line with its basis."
    )
)
async def apply_figure_out(
    cv_id: str = "", cover_letter_id: str = "", text: str = "", line: str = "", basis: str = "",
) -> dict:
    from applire.services import review_actions

    kind, Model, label, id_name, raw, status_tool = _figure_kind(cv_id, cover_letter_id)
    cid = _parse_uuid(raw, id_name)
    uid = await _current_user_id()
    # GB-6: the refusal names what to do and carries no state of the line or the card.
    stale = invalid_input(
        "The line changed since the proposal was read. Call propose_figure_out again, "
        "show the human the new line, and apply only what they accept."
    )
    async with get_db() as db:
        record = await _owned(db, Model, cid, label)
        try:
            key = _figure_finding_key(record, text, status_tool)
        except Exception:
            raise stale
        try:
            out = await review_actions.figure_out_apply(kind, cid, key, line, basis, db, user_id=uid)
        except (review_actions.ProposalStale, review_actions.FindingNotListed,
                review_actions.ResolverNotApplicable):
            raise stale
        return _marked_document({
            id_name: str(cid),
            "open_points": _open_points_envelope(out.record),
            "still_listed": out.still_listed,
        }, "apply_figure_out")


def _point_finding_key(record, text: str, status_tool: str) -> str:
    """Sorbet SG2-F: the key of the open point whose ``text`` is the one
    ``open_points.findings[].text`` shows (a statement or a posting term the check
    holds). A line the final review raised, advice, or anything else is no point
    that can be taken out."""
    from applire.services import review_signals, review_state

    want = review_state.norm_quote(text)
    if want:
        for n in review_signals.truth_points(record):
            if review_state.norm_quote(n.get("text")) == want and n.get("finding_key"):
                return n["finding_key"]
    raise invalid_input(
        f"No open point with that text can be taken out. Read {status_tool}.open_points "
        "again and pass the text of a statement point exactly as it shows."
    )


@agent_tool(
    admits="model_work",
    description=(
        "Only on the human's yes: take an open point's statement out of the document "
        "(the web card's Remove). text = the point's text exactly."
    ),
)
async def take_out_point(cv_id: str = "", cover_letter_id: str = "", text: str = "") -> dict:
    from applire.services import review_actions

    kind, Model, label, id_name, raw, status_tool = _figure_kind(cv_id, cover_letter_id)
    cid = _parse_uuid(raw, id_name)
    uid = await _current_user_id()
    provider = get_provider()
    by_hand = invalid_input(
        "Applire cannot take this point out by itself: the human edits the line in the "
        "document, or you render it again without the statement, or they keep it "
        "(decide_open_points with keep=true)."
    )
    async with get_db() as db:
        record = await _owned(db, Model, cid, label)
        key = _point_finding_key(record, text, status_tool)
        try:
            out = await review_actions.take_out(kind, cid, key, db, provider, user_id=uid)
        except review_actions.FindingNotListed:
            raise invalid_input(f"That point is no longer open. Read {status_tool}.open_points again.")
        except (review_actions.TakeOutStemOnly, review_actions.TakeOutProtectedName):
            raise by_hand
        except review_actions.RewriteUnavailable:
            raise by_hand
        except LookupError as exc:
            raise not_found(str(exc))
        result = {
            id_name: str(cid),
            "taken_out": bool(out.changes),
            # The web card's "This is what changed": each section before and after.
            "changes": [
                {"section_id": c["section_id"], "before": c["before"], "after": c["after"]}
                for c in out.changes
            ],
            "still_listed": out.still_listed,
            "open_points": _open_points_envelope(out.record),
        }
        if not out.changes:
            result["plain"] = "Nothing in the document held this point's words; nothing was changed."
        return _marked_document(result, "take_out_point")


def _cv_readback(record: GeneratedCV) -> dict | None:
    """The CV content as the human's preview shows it (schema://cv shape).

    The same two steps ``services.cv.get_cv_html`` applies before it renders —
    the human's saved section edits on top of the stored ``tailored_data``, then
    no project with nothing under its heading — so the agent reads the document
    the human sees, not a draft the edits have since replaced. ``photo_url`` is
    dropped: it is a storage path resolved only at render time, not content.
    A row whose stored data no longer validates reads as ``None`` rather than
    failing the status poll (the poll is the door's liveness read).
    """
    from applire.schemas.cv import TailoredCVData
    from applire.services.cv_section_editor import apply_overrides_to_tailored

    try:
        tailored = TailoredCVData.model_validate(record.tailored_data or {})
        tailored = apply_overrides_to_tailored(
            tailored, record.content_snapshot, record.section_overrides
        )
        tailored = cv_svc.strip_empty_projects(tailored)
    except Exception as exc:
        logger.error(
            "agent door: CV %s readback failed — returning no text: %s",
            getattr(record, "id", None), type(exc).__name__,
        )
        clog.debug(
            "agent door: CV %s readback failed — returning no text",
            getattr(record, "id", None), exc_info=True,
        )
        return None
    data = tailored.model_dump(mode="json")
    data.get("contact", {}).pop("photo_url", None)
    return data


@agent_tool(
    description=(
        "Get the persisted ATS audit report for a generated CV. Returns "
        "{document_id, status, report, review_state, truthfulness}; report is "
        "null while pending."
    )
)
async def get_cv_ats_report(cv_id: str) -> dict:
    cid = _parse_uuid(cv_id, "cv_id")
    uid = await _current_user_id()
    async with get_db() as db:
        await _owned(db, GeneratedCV, cid, "CV")
        try:
            result = await cv_svc.get_cv_ats_report(cid, db, user_id=uid)
        except LookupError as exc:
            raise not_found(str(exc))
    return _with_unreviewed_delta_marking(_marked(result.model_dump(mode="json"), "ats_report"))


async def _audit_stored_document(record, kind: str, db) -> dict:
    """Persisted-or-fresh truthfulness report for a generated CV/letter row.

    The FRESH branch is a second call site of the same audit the generation
    path runs, and a second call site is where a door-parity defect lives.
    Measured on the dev stack 2026-09-19, with the skill-chip fix already
    live: nulling ``truthfulness_report`` on ``generated_cvs 1b581b82…`` and
    re-auditing over this door returned "Produktionscontrolling" ``unbacked``
    again, because this call did not hand the Oracle the job's Keyword Ledger
    and the generation-time self-audit does. Same input, same vault, two
    doors, two verdicts.

    ``entailment`` IS mirrored since founder ruling D2-4 (Hazelnut build 2,
    ADR-068 cl. 7 parity): the door used to keep the narrow LLM entailment arm
    on (``audit_document``'s default) while ``build_self_audit_report`` passes
    ``False``, so one document could carry two different reports depending on
    the channel that asked. Both now grade deterministically plus the two
    bounded judgement seams only.
    ``document_language`` is mirrored too (788:106): the record's PINNED
    language, falling back to the JD's detected one, exactly as the
    generation-time self-audit derives it (``cv._update_ats_report`` /
    ``cover_letter._update_ats_report``) — without it the cross-language
    judgement seam stayed off on this door. A letter is audited with its
    ``section_overrides`` applied, as the self-audit does, so the report
    describes the text the candidate actually sees.
    """
    if record.truthfulness_report:
        return _with_statement_reason_marking({"document_id": str(record.id), **record.truthfulness_report})
    profile = await db.get(MasterProfile, record.profile_id)
    profile_json = (profile.profile_json if profile else {}) or {}
    # THE ledger read of the whole CV chain (``cv._latest_keyword_ledger``,
    # ADR-048/US203; it persists and re-scores per the 2026-09-05 amendment,
    # exactly as the generation-time read does). Fail-safe: a ledger that
    # cannot be loaded audits against the vault alone, never fails the audit.
    # ADR-100 M-3: a letter reads the ledger too (its verified backing quotes),
    # through the letter chain's own read — the one its delivered report uses.
    keyword_ledger: list[dict] | None = None
    try:
        if kind == "cv":
            keyword_ledger = await cv_svc._latest_keyword_ledger(
                db, record.job_analysis_id, profile_json=profile_json or None,
                user_id=record.user_id,
            )
        else:
            keyword_ledger = await cover_letter_svc._latest_keyword_ledger(
                db, record.job_analysis_id, user_id=record.user_id,
            )
    except Exception as exc:
        logger.error(
            "agent door: keyword ledger unavailable for %s %s — auditing "
            "against the vault alone: %s",
            kind, record.id, type(exc).__name__,
        )
        clog.debug(
            "agent door: keyword ledger unavailable for %s %s — auditing "
            "against the vault alone",
            kind, record.id, exc_info=True,
        )
    # 788:106: the self-audit's own derivation (record's pinned language, else
    # the JD's; job-less -> None keeps the seam off, fail-open).
    document_language = getattr(record, "document_language", None)
    # SG-20: the posting's job context for the statement check (None = the rule alone).
    try:
        job = await db.get(JobAnalysis, record.job_analysis_id)
    except Exception:
        job = None
    job_context = getattr(job, "job_context", None) if job else None
    if not document_language:
        try:
            document_language = resolve_jd_language(job) if job else None
        except Exception:
            document_language = None
    try:
        if kind == "cv":
            report = await oracle_svc.audit_document(
                "cv", profile_json, tailored_data=record.tailored_data or {},
                provider=get_provider(),
                document_language=document_language,
                keyword_ledger=keyword_ledger,
                entailment=False,  # D2-4: the self-audit's setting (selfaudit.py)
                statement_check=True,  # ADR-103: the self-audit's setting
                placement=True,  # ADR-101: the delivered report's comparison
                job_context=job_context,  # SG-20
            )
        else:
            report = await oracle_svc.audit_document(
                "cover_letter", profile_json,
                letter_data=cover_letter_svc._apply_section_overrides(
                    record.letter_data or {},
                    getattr(record, "section_overrides", None) or {},
                ),
                provider=get_provider(),
                document_language=document_language,
                # B3-10: the letter's own form inputs, as the self-audit reads them.
                form_inputs=getattr(record, "pre_gen_inputs", None) or None,
                keyword_ledger=keyword_ledger,
                entailment=False,  # D2-4: the self-audit's setting (selfaudit.py)
                statement_check=True,  # ADR-103: the self-audit's setting
                job_context=job_context,  # SG-20
            )
    except ownership.OwnedNotFound:
        raise  # foreign = missing: the wrapper answers not_found (S-10)
    except Exception as exc:
        raise internal_unexpected(exc, where="_audit_stored_document")
    record.truthfulness_report = report.model_dump(mode="json")
    await db.commit()
    return _with_statement_reason_marking({"document_id": str(record.id), **record.truthfulness_report})


@agent_tool(
    admits="model_work",
    description=(
        "Audit a document against the vault: per-claim verdicts grounded | "
        "inflated | misattributed | unbacked | unverifiable, with evidence "
        "refs. Pass EXACTLY ONE of document_id (generated CV/letter — "
        "persisted report) or document_text (raw text; no position anchors, "
        "misattribution skipped)."
    )
)
async def audit_document(
    document_id: str | None = None, document_text: str | None = None
) -> dict:
    if (document_id is None) == (document_text is None):
        raise invalid_input("Pass exactly one of document_id or document_text")
    async with get_db() as db:
        if document_text is not None:
            if not document_text.strip():
                raise invalid_input("document_text is empty")
            profile = await profile_svc.get_profile_for_user(db, _acting_user().id)
            if profile is None:
                raise not_found("No profile found — import a CV first")
            try:
                report = await oracle_svc.audit_document(
                    "external", profile.profile_json or {},
                    text=document_text, provider=get_provider(),
                    # Founder ruling D2-4b: the narrow entailment arm is off on
                    # the whole tool — it graded TRUE claims "inflated", caught
                    # nothing true and flipped on identical input.
                    entailment=False,
                    statement_check=True,  # ADR-103: the call decides here too
                )
            except ownership.OwnedNotFound:
                raise  # foreign = missing: the wrapper answers not_found (S-10)
            except Exception as exc:
                raise internal_unexpected(exc, where="audit_document")
            return _with_statement_reason_marking(report.model_dump(mode="json"))

        did = _parse_uuid(document_id, "document_id")
        # ADR-092 cl. 10: owned reads — a foreign id is the same miss as none.
        uid = _acting_user().id
        for model, kind in ((GeneratedCV, "cv"), (GeneratedCoverLetter, "cover_letter")):
            try:
                record = await ownership.get_owned(db, model, did, uid)
            except ownership.OwnedNotFound:
                continue
            if record.deleted_at is None:
                return await _audit_stored_document(record, kind, db)
        raise not_found(f"No generated CV or cover letter with id {document_id}")


async def _precheck_agent_render(db, uid, document_kind: str, content: dict) -> None:
    """The checks ``render_agent_cv`` / ``render_agent_letter`` would fail on, run
    before the job's application is counted (re-probe N-8): the person needs a
    profile, and the content must be valid against its schema (unknown fields, types).
    The same answers the render gives — ``not_found`` / ``invalid_input``."""
    from pydantic import ValidationError

    from applire.schemas.cover_letter import LetterData
    from applire.schemas.cv import TailoredCVData
    from applire.schemas.strict import find_unknown_fields
    from applire.services.profile import get_profile_for_user

    try:
        if document_kind == "cv":
            unknown = find_unknown_fields(TailoredCVData, content)
            if unknown:
                raise ValueError(
                    "Unknown fields for schema cv/1 (see resource schema://cv): "
                    + ", ".join(sorted(unknown))
                )
            TailoredCVData.model_validate(content)
        else:
            LetterData.model_validate(content)
    except (ValidationError, ValueError) as exc:
        raise invalid_input(str(exc))
    if await get_profile_for_user(db, uid) is None:
        raise not_found("No profile found — import a CV first")


async def _count_agent_render(db, uid, job_id) -> None:
    """ADR-096 cl. 7 (adv/plans F1): an agent-written CV or letter is the job's
    application, exactly as a generated one — the same action and ref as
    ``generate_cv`` / ``generate_cover_letter`` (``str(job_id)``), so a job already
    counted (by either door, also a re-render) is free. ``render_document`` always
    names a job, so there is no job-less render to count. Committed here, BEFORE the
    render and its audit (the model work), as ``_count_agent_import`` does (MD-G8): the
    subject lock ends with this transaction. A refusal (``plan_required``,
    ``allowance_exhausted``) reaches the agent as ``admission_refused``."""
    await allowance.debit_for_door(db, uid, "application", ref=str(job_id))
    await db.commit()


def _with_open_points(result: dict, record) -> None:
    """ADR-107 (DL-1; RULING D-2 kept: an agent-written document is checked like any
    other): the rendered row's open points ride the result beside every link and the
    inline Word file — information the agent relays, never a refusal."""
    envelope = _open_points_envelope(record)
    if envelope is not None:
        result["open_points"] = envelope



async def _flow_with_open_points(db, payload: dict) -> dict:
    """ADR-107: the flow summary carries the CV's ``pdf_url`` — the same link
    ``get_cv_status`` gives, so the same ``open_points`` envelope rides beside it
    (adversarial pass dl-1, finding 1: ``get_flow_state`` handed out a signed CV link
    without it). The letter summary carries no link."""
    summary = payload.get("cv_summary")
    if not isinstance(summary, dict) or not summary.get("cv_id"):
        return payload
    try:
        cid = uuid.UUID(str(summary["cv_id"]))
    except ValueError:
        return payload
    record = await db.get(GeneratedCV, cid)
    if record is not None:
        envelope = _open_points_envelope(record)
        if envelope is not None:
            summary["open_points"] = envelope
    return payload


#: 788:L38 — accepted spellings of a `document_kind`, mapped to the canonical one.
_DOCUMENT_KIND_ALIASES = {"cover-letter": "cover_letter"}


@agent_tool(
    description=(
        "Render YOUR content into a norms-checked PDF; NEVER rewrites it. "
        "Read schema://cv or schema://cover-letter first; unknown fields "
        "rejected. Returns document_id, pdf_url/html_url, schema_version, "
        "ATS + truthfulness reports, open_points (tell the human first); "
        "format='docx' adds the Word export."
    )
)
async def render_document(
    document_kind: str,
    content: dict,
    job_id: str,
    template: str | None = None,
    target_pages: int | None = None,
    format: str | None = None,
) -> dict:
    from typing import get_args

    from pydantic import ValidationError

    from applire.schemas.cv import CV_SCHEMA_VERSION, CVTemplate
    from applire.schemas.cover_letter import LETTER_SCHEMA_VERSION

    # 788:L38 — the letter's resource and schema_version spell it with a hyphen
    # (`schema://cover-letter`, `cover-letter/1`), so an agent that copies that
    # spelling must not be refused. `cover_letter` stays canonical: the result's
    # `document_kind` is always the underscore form.
    document_kind = _DOCUMENT_KIND_ALIASES.get(document_kind, document_kind)
    if document_kind not in ("cv", "cover_letter"):
        raise invalid_input(
            "document_kind must be 'cv' or 'cover_letter' ('cover-letter' is accepted as an alias)"
        )
    jid = _parse_uuid(job_id, "job_id")
    if not isinstance(content, dict) or not content:
        raise invalid_input(
            f"content must be a non-empty object matching resource schema://"
            f"{'cv' if document_kind == 'cv' else 'cover-letter'}"
        )
    tmpl = template or "classic_german"
    valid_templates = get_args(CVTemplate)
    if tmpl not in valid_templates:
        raise invalid_input(
            f"Unknown template {tmpl!r}. Valid templates: {', '.join(valid_templates)}"
        )
    if target_pages is not None:
        if document_kind == "cover_letter":
            raise invalid_input("target_pages only applies to document_kind='cv'")
        if not (1 <= target_pages <= MAX_TARGET_PAGES):
            raise invalid_input(f"target_pages must be between 1 and {MAX_TARGET_PAGES}")
    # US298 (E057 task 1.5): the office-format door. 'pdf' is the (explicit
    # or implicit) status quo; 'docx' is the only office format ADR-079
    # clause 1 defines. Validated up front with the other fail-fast checks,
    # before any DB access, matching this tool's existing style.
    fmt = format or "pdf"
    if fmt not in ("pdf", "docx"):
        raise invalid_input(f"Unknown format {fmt!r}. Valid formats: pdf, docx")

    base = settings.applire_base_url
    uid = await _current_user_id()
    async with get_db() as db:
        # MD-23: posting access is the door's check (ADR-092 cl. 5c).
        await _owned_job(db, jid)
        # Re-probe N-8: refuse what the render would refuse BEFORE the debit — a
        # rejected render counts nothing; the debit still precedes the model work.
        await _precheck_agent_render(db, uid, document_kind, content)
        await _count_agent_render(db, uid, jid)
        try:
            # ADR-091 cl. 18: the html/pdf/docx URLs below are signed by the
            # identity wrapper on the way out.
            if document_kind == "cv":
                record = await cv_svc.render_agent_cv(
                    content, jid, db, template=tmpl, target_pages=target_pages,
                    user_id=uid,
                )
                result = {
                    "document_id": str(record.id),
                    "document_kind": "cv",
                    "status": record.status,
                    "schema_version": CV_SCHEMA_VERSION,
                    "html_url": f"{base}/api/cv/{record.id}/html",
                    "pdf_url": f"{base}/api/cv/{record.id}/pdf",
                    "expires_at": record.expires_at.isoformat(),
                    "ats_report": record.ats_report,
                    "truthfulness_report": record.truthfulness_report,
                }
                # ADR-107: the points ride beside the file (RULING D-2: checked like any other).
                _with_open_points(result, record)
                if fmt == "docx":
                    # ADR-058 clause 2 (reachability) / ADR-066 (one writer,
                    # both doors), US298: calls the EXACT function
                    # GET /api/cv/{id}/docx calls (services.cv.get_cv_docx,
                    # which itself is the one caller of the one writer,
                    # office_export.cv_docx.render_cv_docx) — never a
                    # parallel construction. Rendered on demand, like the
                    # REST route; no bytes persisted (ADR-079 clause 8).
                    docx_bytes = await cv_svc.get_cv_docx(record.id, db, user_id=uid)
                    result["docx_url"] = f"{base}/api/cv/{record.id}/docx"
                    result["docx_base64"] = base64.b64encode(docx_bytes).decode("ascii")
                    result["docx_filename"] = await cv_svc.get_docx_filename(
                        record.id, db, user_id=uid
                    )
                return _with_statement_reason_marking(_marked(result, "render_document"), "truthfulness_report.")
            cl = await cover_letter_svc.render_agent_letter(
                content, jid, db, template=tmpl, user_id=uid
            )
            result = {
                "document_id": str(cl.id),
                "document_kind": "cover_letter",
                "status": cl.status,
                "schema_version": LETTER_SCHEMA_VERSION,
                "html_url": f"{base}/api/cover-letter/{cl.id}/html",
                "pdf_url": f"{base}/api/cover-letter/{cl.id}/pdf",
                "expires_at": cl.expires_at.isoformat(),
                "ats_report": cl.ats_report,
                "truthfulness_report": cl.truthfulness_report,
            }
            _with_open_points(result, cl)  # ADR-107, the letter twin
            if fmt == "docx":
                # Letter twin of the CV branch above — same function the
                # REST door calls (services.cover_letter.get_cover_letter_docx
                # → office_export.letter_docx.render_letter_docx).
                docx_bytes = await cover_letter_svc.get_cover_letter_docx(
                    cl.id, db, user_id=uid
                )
                result["docx_url"] = f"{base}/api/cover-letter/{cl.id}/docx"
                result["docx_base64"] = base64.b64encode(docx_bytes).decode("ascii")
                result["docx_filename"] = await cover_letter_svc.get_cover_letter_docx_filename(
                    cl.id, db, user_id=uid
                )
            return _with_statement_reason_marking(_marked(result, "render_document"), "truthfulness_report.")
        except LookupError as exc:
            raise not_found(str(exc))
        except (ValidationError, ValueError) as exc:
            # Pydantic errors carry agent-actionable field paths in str().
            raise invalid_input(str(exc))
        except ownership.OwnedNotFound:
            await rollback_quietly(db)
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            # GB-2b: a render that failed (a PDF render over its time limit
            # included) leaves no open transaction: the flushed, uncommitted
            # document row is rolled back, its lock released.
            await rollback_quietly(db)
            raise internal_unexpected(exc, where="render_document")
        except asyncio.CancelledError:  # the agent cancelled, or the process is stopping
            await rollback_quietly(db)
            raise


@agent_tool(
    admits="model_work",
    description=(
        "Generate a cover letter for a job (needs its flow: start_flow(job_id) or "
        "create_application(start_workflow=true)). Returns "
        "cover_letter_id, status, html_url, pdf_url. Optional inputs: the "
        "user's own words only (get_guide)."
    )
)
async def generate_cover_letter(
    job_id: str,
    recipient_name: str = "",
    recipient_company: str = "",
    salary: str = "",
    availability: str = "",
    motivation: str = "",
    tone: CLTone = "formal",
    save_availability_to_profile: bool = False,
) -> dict:
    # 788:L1 (Hazelnut build 3): the six REST inputs, additive and optional,
    # handed to the SAME request model the web form posts — no MCP-only path.
    # Plain `str = ""` (empty = not given, mapped to None below) keeps the input
    # schema inside the ADR-056 §4 surface budget (L-4): a nullable union costs
    # ~30 schema chars per input.
    from pydantic import ValidationError

    jid = _parse_uuid(job_id, "job_id")
    try:
        request = CoverLetterGenerateRequest(
            job_id=jid,
            recipient_name=recipient_name.strip() or None,
            recipient_company=recipient_company.strip() or None,
            salary=salary.strip() or None,
            availability=availability.strip() or None,
            motivation=motivation.strip() or None,
            tone=tone,
            # MD3-5: an agent writes the profile's notice period only when it
            # asks to (default false); the caps (MD3-4) are the request model's.
            save_availability_to_profile=save_availability_to_profile,
        )
    except ValidationError as exc:
        raise invalid_input(str(exc))
    provider = get_provider()
    uid = await _current_user_id()
    async with get_db() as db:
        # MD-23: posting access is the door's check (ADR-092 cl. 5c).
        await _owned_job(db, jid)
        try:
            result = await cover_letter_svc.generate_cover_letter(
                request,
                db,
                provider,
                base_url=settings.applire_base_url,
                user_id=uid,
            )
        except LookupError as exc:
            raise not_found(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="generate_cover_letter")
        payload = result.model_dump(mode="json")
        if payload.get("status") == "failed":
            # 788:134: generation blocks inline on this door, so a failure is
            # already final here — answer with the status door's code, sentence
            # and retry advice instead of a bare "failed" (Kaile had to poll to
            # learn "Requesty call timed out after 180s").
            failed = await cover_letter_svc.get_cover_letter_status(
                result.cover_letter_id, db, settings.applire_base_url, user_id=uid
            )
            payload["error_code"] = failed.error_code
            payload["error_message"] = failed.error_message
            _with_retry_advice(payload)
        elif payload.get("status") == "ready":
            # ADR-107: this door generates inline and can answer ready — the links
            # come with the open points the agent tells the human before sending.
            record = await _owned(db, GeneratedCoverLetter, result.cover_letter_id, "cover letter")
            await db.refresh(record)
            payload["open_points"] = _open_points_envelope(record)
    return _marked_document(payload, "generate_cover_letter")


@agent_tool(
    description=(
        "Poll the status of a cover letter generation. "
        "Returns {cover_letter_id, status, html_url?, pdf_url?, expires_at?, "
        "letter_data?, open_points?} — tell the human open points before sending. "
        "status: 'pending' | 'generating' | 'ready' | 'failed'."
    )
)
async def get_cover_letter_status(cover_letter_id: str) -> dict:
    cid = _parse_uuid(cover_letter_id, "cover_letter_id")
    uid = await _current_user_id()
    async with get_db() as db:
        record = await _owned(db, GeneratedCoverLetter, cid, "cover letter")
        try:
            result = await cover_letter_svc.get_cover_letter_status(
                cid, db, settings.applire_base_url, user_id=uid
            )
        except LookupError as exc:
            raise not_found(str(exc))
        payload = _with_retry_advice(result.model_dump(mode="json"))
        # ADR-107 (DL-1): the letter twin — links always, the open points inform.
        payload["open_points"] = _open_points_envelope(record)
    return _marked_document(payload, "get_cover_letter_status")


@agent_tool(
    description=(
        "Get the persisted ATS audit report for a generated cover letter. "
        "Returns {document_id, status, report, review_state, truthfulness}; "
        "report is null while pending."
    )
)
async def get_cover_letter_ats_report(cover_letter_id: str) -> dict:
    cid = _parse_uuid(cover_letter_id, "cover_letter_id")
    uid = await _current_user_id()
    async with get_db() as db:
        await _owned(db, GeneratedCoverLetter, cid, "cover letter")
        try:
            result = await cover_letter_svc.get_cover_letter_ats_report(cid, db, user_id=uid)
        except LookupError as exc:
            raise not_found(str(exc))
    return _with_unreviewed_delta_marking(_marked(result.model_dump(mode="json"), "ats_report"))


@agent_tool(
    description=(
        "Create or resume a flow session. Pass job_id to bind the flow to a job "
        "(idempotent per user+job); omit it for a CV-only flow. Returns flow_id + state."
    )
)
async def start_flow(job_id: str | None = None) -> dict:
    jid = _parse_uuid(job_id, "job_id") if job_id else None
    uid = await _current_user_id()
    async with get_db() as db:
        # MD-23: posting access is the door's check (ADR-092 cl. 5c).
        if jid is not None:
            await _owned_job(db, jid)
        try:
            result = await flow_svc.create_flow(
                CreateFlowRequest(job_id=jid), uid, db, settings.applire_base_url
            )
        except LookupError as exc:
            raise not_found(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="start_flow")
        payload = await _flow_with_open_points(db, result.model_dump(mode="json"))
    return _marked(payload, "flow")


@agent_tool(
    description=(
        "Advance a flow to the next step (a completed flow may also return to "
        "interview, see guide). artifact_id is recorded at "
        "gap_analysis→gap_analysis_id, interview→interview_session_id, "
        "cv_generation/complete→generated_cv_id (required except at "
        "cv_generation); elsewhere it returns a notice. See the guide."
    )
)
async def advance_flow(flow_id: str, step: str, artifact_id: str | None = None) -> dict:
    fid = _parse_uuid(flow_id, "flow_id")
    aid = _parse_uuid(artifact_id, "artifact_id") if artifact_id else None
    uid = await _current_user_id()
    async with get_db() as db:
        await _owned(db, FlowSession, fid, "flow")
        try:
            # The artifact's owner check is the orchestrator's (MD-24 (5)): it
            # runs before the transition check, identically for both doors.
            result = await flow_svc.advance_flow(
                fid, AdvanceFlowRequest(step=step, artifact_id=aid), db,
                settings.applire_base_url, user_id=uid,
            )
        except (InvalidTransitionError, ArtifactRequiredError, ArtifactNotFoundError) as exc:
            raise invalid_input(str(exc))
        except LookupError as exc:
            raise not_found(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="advance_flow")
        payload = await _flow_with_open_points(db, result.model_dump(mode="json"))
    return _marked(payload, "flow")


@agent_tool(
    description=(
        "Get the current state of a flow session, including available actions. "
        "cv_summary.open_points: as in get_cv_status."
    )
)
async def get_flow_state(flow_id: str) -> dict:
    fid = _parse_uuid(flow_id, "flow_id")
    uid = await _current_user_id()
    async with get_db() as db:
        await _owned(db, FlowSession, fid, "flow")
        try:
            result = await flow_svc.get_flow_state(
                fid, db, settings.applire_base_url, user_id=uid
            )
        except LookupError as exc:
            raise not_found(str(exc))
        payload = await _flow_with_open_points(db, result.model_dump(mode="json"))
    return _marked(payload, "flow")


# Valid user_status values, derived from the enum so tool descriptions and
# error messages can never go stale again (the old literal lacked 'hired').
_USER_STATUS_VALUES = ", ".join(m.value for m in UserStatus)


def _parse_user_status(raw: str, field: str) -> UserStatus:
    try:
        return UserStatus(raw)
    except ValueError:
        raise invalid_input(
            f"Invalid {field}: {raw!r}. Must be one of: {_USER_STATUS_VALUES}."
        )


@agent_tool(
    description=(
        "List the user's application pipeline. "
        "Optional status_filter: a user_status (see update_application)."
    )
)
async def list_applications(status_filter: str | None = None) -> list[dict]:
    user_status = None
    if status_filter:
        user_status = _parse_user_status(status_filter, "status_filter")
    uid = await _current_user_id()
    async with get_db() as db:
        try:
            result = await app_svc.list_applications(
                user_id=uid,
                db=db,
                workflow_status=None,
                user_status=user_status,
            )
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="list_applications")
    return [
        _marked(item.model_dump(mode="json"), "application") for item in result.items
    ]


@agent_tool(
    description=(
        "Get one application by ID. A non-null stale_cv means the profile "
        "grew since the newest CV: offer a re-tailor, never regenerate "
        "without asking (guide)."
    )
)
async def get_application(application_id: str) -> dict:
    aid = _parse_uuid(application_id, "application_id")
    uid = await _current_user_id()
    async with get_db() as db:
        await _owned(db, Application, aid, "application")
        try:
            result = await app_svc.get_application(aid, uid, db)
        except LookupError as exc:
            raise not_found(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="get_application")
    return _marked(result.model_dump(mode="json"), "application")


@agent_tool(
    description=(
        "Log an application to the user's pipeline. job_id is the JobAnalysis "
        "id; company_name/role_title/source_url default from the job when "
        "omitted. start_workflow=true atomically creates the flow session."
    )
)
async def create_application(
    job_id: str,
    start_workflow: bool = False,
    company_name: str | None = None,
    role_title: str | None = None,
    deadline: str | None = None,
    source_url: str | None = None,
) -> dict:
    jid = _parse_uuid(job_id, "job_id")
    dl = None
    if deadline:
        try:
            dl = datetime.fromisoformat(deadline)
        except ValueError:
            raise invalid_input("deadline must be ISO 8601 (e.g. 2026-07-01T00:00:00)")
    req = CreateApplicationRequest(
        job_analysis_id=jid,
        start_workflow=start_workflow,
        company_name=company_name,
        role_title=role_title,
        deadline=dl,
        source_url=source_url,
    )
    uid = await _current_user_id()
    async with get_db() as db:
        # MD-23: posting access is the door's check (ADR-092 cl. 5c).
        await _owned_job(db, jid)
        try:
            result = await app_svc.create_application(uid, req, db)
        except app_svc.ConflictError as exc:
            raise invalid_input(str(exc))
        except LookupError as exc:
            raise not_found(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="create_application")
    return _marked(_with_pin_reminder(result.model_dump(mode="json")), "application")


def _with_pin_reminder(payload: dict) -> dict:
    """788:135 (Hazelnut build 7, WP-O): ``workflow_status: completed`` means a
    ready CV exists, not that one was sent — the sent document is pinned only by
    ``update_application`` (the UI's pin is explicit too). Say so at the moment
    the agent logs the application, instead of relying on a guide paragraph."""
    if payload.get("workflow_status") == "completed" and not payload.get("submitted_cv_id"):
        payload["pin_reminder"] = (
            "No sent CV is pinned. When the person sends it, call update_application("
            "submitted_cv_id=…, submitted_cover_letter_id=…) — a pinned document is "
            "kept while the application is active."
        )
    return payload


@agent_tool(
    description=(
        "Update user-managed fields (omitted ones stay unchanged). "
        f"user_status: one of {_USER_STATUS_VALUES}. deadline: ISO 8601. "
        "submitted_*_id: the sent document. dismiss_stale_cv, "
        "language_override (de/en/auto), add_fact_pin / remove_fact_pin: see guide."
    )
)
async def update_application(
    application_id: str,
    user_status: str | None = None,
    company_name: str | None = None,
    role_title: str | None = None,
    notes: str | None = None,
    deadline: str | None = None,
    source_url: str | None = None,
    submitted_cv_id: str | None = None,
    submitted_cover_letter_id: str | None = None,
    dismiss_stale_cv: bool | None = None,
    language_override: str | None = None,
    add_fact_pin: dict | None = None,
    remove_fact_pin: str | None = None,
) -> dict:
    aid = _parse_uuid(application_id, "application_id")
    # Build the request from provided fields only, so PatchApplicationRequest's
    # model_fields_set semantics stay honest (E039: omitted ≠ explicit null).
    fields: dict = {}
    if user_status is not None:
        fields["user_status"] = _parse_user_status(user_status, "user_status")
    if company_name is not None:
        fields["company_name"] = company_name
    if role_title is not None:
        fields["role_title"] = role_title
    if notes is not None:
        fields["notes"] = notes
    if deadline is not None:
        try:
            fields["deadline"] = datetime.fromisoformat(deadline)
        except ValueError:
            raise invalid_input("deadline must be ISO 8601 (e.g. 2026-07-01T00:00:00)")
    if source_url is not None:
        fields["source_url"] = source_url
    if submitted_cv_id is not None:
        fields["submitted_cv_id"] = _parse_uuid(submitted_cv_id, "submitted_cv_id")
    if submitted_cover_letter_id is not None:
        fields["submitted_cover_letter_id"] = _parse_uuid(
            submitted_cover_letter_id, "submitted_cover_letter_id"
        )
    if dismiss_stale_cv is not None:
        fields["dismiss_stale_cv"] = dismiss_stale_cv
    if language_override is not None:
        # E054 / ADR-038 amendment clause 5: this tool builds its request by
        # skipping None, so an explicit null can never reach the clearable
        # PATCH semantics from this channel — 'auto' is the clear sentinel.
        if language_override == "auto":
            fields["language_override"] = None
        elif language_override in ("de", "en"):
            fields["language_override"] = language_override
        else:
            raise invalid_input("language_override must be 'de', 'en' or 'auto'")
    # ADR-077 clause 6 — fact-pin ops share this tool (hard ADR-058 parity
    # with the REST pins subresource: additive add, idempotent remove).
    pin_request: AddFactPinRequest | None = None
    if add_fact_pin is not None:
        try:
            pin_request = AddFactPinRequest.model_validate(add_fact_pin)
        except Exception as exc:
            raise invalid_input(f"add_fact_pin: {exc}")
    if not fields and pin_request is None and remove_fact_pin is None:
        raise invalid_input(
            "At least one field must be provided (user_status, company_name, "
            "role_title, notes, deadline, source_url, submitted_cv_id, "
            "submitted_cover_letter_id, dismiss_stale_cv, language_override, "
            "add_fact_pin, remove_fact_pin)."
        )
    uid = await _current_user_id()
    async with get_db() as db:
        await _owned(db, Application, aid, "application")
        # A submitted document must be one of the caller's own (S-10).
        if "submitted_cv_id" in fields and fields["submitted_cv_id"] is not None:
            await _owned(db, GeneratedCV, fields["submitted_cv_id"], "CV")
        if fields.get("submitted_cover_letter_id") is not None:
            await _owned(
                db, GeneratedCoverLetter, fields["submitted_cover_letter_id"], "cover letter"
            )
        try:
            if pin_request is not None:
                await pin_svc.add_fact_pin(aid, uid, pin_request, db)
            if remove_fact_pin is not None:
                await pin_svc.remove_fact_pin(aid, uid, remove_fact_pin, db)
            if fields:
                req = PatchApplicationRequest(**fields)
                result = await app_svc.patch_application(aid, uid, req, db)
            else:
                result = await app_svc.get_application(aid, uid, db)
        except LookupError as exc:
            raise not_found(str(exc))
        except ValueError as exc:
            raise invalid_input(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="update_application")
    return _marked(result.model_dump(mode="json"), "application")


@agent_tool(
    description=(
        "Add a new ongoing role to the Master Profile (post-hire update). "
        "close_role_ids lists prior open roles to close; each is closed the day "
        "before start_date. Dates are YYYY-MM-DD."
    )
)
async def add_role(
    title: str,
    company: str,
    start_date: str,
    location: str | None = None,
    industry: str | None = None,
    close_role_ids: list[str] | None = None,
) -> dict:
    try:
        start = date.fromisoformat(start_date)
    except ValueError:
        raise invalid_input("start_date must be YYYY-MM-DD")
    close_end = (start - timedelta(days=1)).isoformat()
    close_roles = [CloseRoleEntry(role_id=rid, end_date=close_end) for rid in (close_role_ids or [])]
    req = AddRoleRequest(
        title=title, company=company, start_date=start_date,
        location=location, industry=industry, close_roles=close_roles, source="manual",
    )
    uid = await _current_user_id()
    async with get_db() as db:
        try:
            result = await add_role_to_profile(req, db, user_id=uid)
        except AddRoleValidationError as exc:
            raise invalid_input(str(exc))
        except LookupError as exc:
            raise not_found(str(exc))
        except ownership.OwnedNotFound:
            raise  # foreign = missing: the wrapper answers not_found (S-10)
        except Exception as exc:
            raise internal_unexpected(exc, where="add_role")
    return result.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Resources (7.9 – 7.11)
# ---------------------------------------------------------------------------


@agent_resource(
    "profile://current",
    mime_type="application/json",
    description="Current MasterProfile JSON.",
)
async def resource_profile() -> str:
    uid = await _current_user_id()
    async with get_db() as db:
        result = await profile_svc.get_profile(db, user_id=uid)
    if result is None:
        raise not_found("No profile found")
    # Sorbet WP-Q10: the resource is a string by the time `_agent_call` sees it,
    # so the posting-label marking is applied here, on the dict.
    return json.dumps(_mark_posting_labels(result.model_dump(mode="json")))


@mcp.resource(
    "schema://cv",
    mime_type="application/json",
    description=(
        "The public versioned tailored-CV content contract (ADR-054): "
        "{schema_version, json_schema}. Read this before calling "
        "render_document(document_kind='cv')."
    ),
)
async def resource_schema_cv() -> str:
    from applire.schemas.cv import CV_SCHEMA_VERSION, TailoredCVData

    return json.dumps(
        {
            "schema_version": CV_SCHEMA_VERSION,
            "json_schema": TailoredCVData.model_json_schema(),
        }
    )


@mcp.resource(
    "schema://cover-letter",
    mime_type="application/json",
    description=(
        "The public versioned cover-letter content contract (ADR-054): "
        "{schema_version, json_schema}. Read this before calling "
        "render_document(document_kind='cover_letter')."
    ),
)
async def resource_schema_cover_letter() -> str:
    from applire.schemas.cover_letter import LETTER_SCHEMA_VERSION, LetterData

    return json.dumps(
        {
            "schema_version": LETTER_SCHEMA_VERSION,
            "json_schema": LetterData.model_json_schema(),
        }
    )


@mcp.resource(
    "guide://usage",
    mime_type="text/markdown",
    description=(
        "The Applire agent-usage guide + honesty contract (ADR-056). "
        "Same content as the get_guide tool."
    ),
)
async def resource_guide_usage() -> str:
    return _load_guide()


@mcp.resource(
    "schema://claims",
    mime_type="application/json",
    description=(
        "The public versioned agent-testimony contract (ADR-054, E045): "
        "{schema_version, json_schema}. Read this before calling "
        "submit_claims."
    ),
)
async def resource_schema_claims() -> str:
    from applire.schemas.claims import CLAIMS_SCHEMA_VERSION, ClaimsSubmission

    return json.dumps(
        {
            "schema_version": CLAIMS_SCHEMA_VERSION,
            "json_schema": ClaimsSubmission.model_json_schema(),
        }
    )


@mcp.resource(
    "schema://testimony",
    mime_type="application/json",
    description=(
        "The public versioned free-text testimony contract (#258): "
        "{schema_version, json_schema}. Read this before calling "
        "submit_testimony."
    ),
)
async def resource_schema_testimony() -> str:
    from applire.schemas.testimony import TESTIMONY_SCHEMA_VERSION, TestimonyRequest

    return json.dumps(
        {
            "schema_version": TESTIMONY_SCHEMA_VERSION,
            "json_schema": TestimonyRequest.model_json_schema(),
        }
    )


@agent_resource(
    "job://{job_id}",
    mime_type="application/json",
    description="JobAnalysis JSON for the given job_id.",
)
async def resource_job(job_id: str) -> str:
    jid = _parse_uuid(job_id, "job_id")
    async with get_db() as db:
        # ADR-092 cl. 5(c)/10: the shared posting only through the caller's link.
        try:
            record = await _owned_job(db, jid)
        except ownership.OwnedNotFound:
            record = None
        link = (
            await job_svc.caller_link(db, record.id, _acting_user().id)
            if record is not None else None
        )
    if record is None or record.deleted_at is not None:
        raise not_found(f"Job analysis {job_id} not found")
    # ADR-084 cl. 4: the resource form of `analyze_jd` — same payload, same
    # marking, and (MD-31) the same per-caller builder: labels and source_url
    # from the caller's own row, never the shared posting's.
    return json.dumps(
        _marked(posting_labels.posting_response(record, link).model_dump(mode="json"), "analyze_jd")
    )


@agent_resource(
    "flow://{flow_id}",
    mime_type="application/json",
    description="FlowStateResponse JSON for the given flow_id.",
)
async def resource_flow(flow_id: str) -> str:
    fid = _parse_uuid(flow_id, "flow_id")
    uid = await _current_user_id()
    async with get_db() as db:
        try:
            await _owned(db, FlowSession, fid, "flow")
        except ownership.OwnedNotFound:
            raise not_found(f"Flow session {flow_id} not found")
        try:
            result = await flow_svc.get_flow_state(
                fid, db, settings.applire_base_url, user_id=uid
            )
        except LookupError as exc:
            raise not_found(str(exc))
        payload = await _flow_with_open_points(db, result.model_dump(mode="json"))
    # ADR-091 cl. 18: the flow summary's CV link is signed like a tool's.
    return json.dumps(_sign_document_urls(payload, _acting_user()))


@agent_resource(
    "cv://{cv_id}",
    mime_type="application/json",
    description="GeneratedCV metadata JSON for the given cv_id.",
)
async def resource_cv(cv_id: str) -> str:
    cid = _parse_uuid(cv_id, "cv_id")
    async with get_db() as db:
        try:
            record = await _owned(db, GeneratedCV, cid, "CV")
        except ownership.OwnedNotFound:
            record = None
    if record is None:
        raise not_found(f"Generated CV {cv_id} not found")
    return json.dumps(GeneratedCVResponse.model_validate(record).model_dump(mode="json"))


# ---------------------------------------------------------------------------
# Prompts (ADR-056)
# ---------------------------------------------------------------------------


@mcp.prompt(
    name="how-to-use-applire",
    description=(
        "How to drive Applire well over MCP — tool flow, path choice, and "
        "the honesty contract (same content as the get_guide tool)."
    ),
)
async def prompt_how_to_use_applire() -> str:
    return _load_guide()
