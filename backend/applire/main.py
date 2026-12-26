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

import logging
import os
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from applire._version import __version__
from applire.config import resolve_static_dir, settings

# Attach a StreamHandler directly to the applire logger so records don't rely on the
# root logger's handler chain (uvicorn's dictConfig only registers handlers for its
# own loggers — propagated records would otherwise be silently dropped).
_applire_logger = logging.getLogger("applire")
_applire_logger.setLevel(settings.log_level.upper())
if not _applire_logger.handlers:
    _applire_handler = logging.StreamHandler()
    _applire_handler.setFormatter(
        logging.Formatter("%(levelname)s [%(name)s] %(message)s")
    )
    _applire_logger.addHandler(_applire_handler)
# One switch (ADR-087 cl. 9 amended 2026-11-18): content lines go to their own
# file at LOG_LEVEL=DEBUG and never to this stream handler.
from applire.content_log import configure_content_logging  # noqa: E402

configure_content_logging(*_applire_logger.handlers)
from applire.db.session import AsyncSessionLocal
from applire.routers import application, cover_letter, cv, cv_color, documents as documents_router, flow, health, job, jobs, ops, profile, profile_enrich, profile_roles, session, signature
from applire.routers import settings as settings_router
from applire.routers import profile_health  # #764
from applire.routers import review as review_router  # ADR-090
from applire.routers.admin import color_schemes as admin_color_schemes
from applire.routers import color_schemes as user_color_schemes
from applire.routers import auth as auth_router
from applire.routers import setup as setup_router
from applire.routers import auth_links, me_account, me_provider_key, me_tokens  # Strawberry W1 (1b, 1c); ADR-096
from applire.routers import me_plan  # ADR-096 phase 2 (plan seam, K-3e)
from applire.routers import me_log_consent  # ADR-091 amended 2026-11-18
from applire.routers import auth_oidc, me_oidc, me_reauth  # Strawberry W3 (1d, US323)
from applire.routers.admin import probe_tokens as admin_probe_tokens  # 1c
from applire.routers.admin import users as admin_users  # 1b
from applire.routers.admin import instance as admin_instance  # Epic C (#694, ADR-093)
from applire.routers.admin import settings as admin_settings  # Epic C (#710 #726 #738)
from applire.services.instance_settings import InstanceSettingsPin  # ADR-093 cl. 5
from applire.auth.deps import require_user
from applire.auth.deps_links import DocumentResponseHeaders
from applire.auth.logfilter import install_access_log_redaction

# ADR-091 cl. 18: the uvicorn access log never carries a link signature or a token.
install_access_log_redaction()

# Error detail hardening: a log record's message and traceback are scrubbed of
# configured secret values before any handler formats them — on the applire
# handler (every ``applire.*`` record) and on uvicorn's error logger (an
# exception that escapes a route is logged there).
from applire.redaction import install_secret_redaction, scrub_detail  # noqa: E402

install_secret_redaction(*_applire_logger.handlers, logging.getLogger("uvicorn.error"))
# ADR-087 cl. 9: an error that reaches the server's own logger (or Python's
# last-resort handler) is shown as its type, route and error id; the detail is
# a content line at DEBUG.
from applire.log_boundary import install_for_web, install_request_boundary  # noqa: E402

install_for_web()
from applire.services.thumbnails import ensure_thumbnails

STATIC_DIR = resolve_static_dir()
STATIC_DIR.mkdir(parents=True, exist_ok=True)


def startup_posture_lines() -> list[str]:
    """The content-logging posture, said at every start (ADR-087 cl. 9 amended
    2026-11-18: LOG_LEVEL is the one switch). Shared with the MCP stdio process."""
    from applire.content_log import content_logging_on
    from applire.services.log_consent import missing_settings, retention_days

    lines: list[str] = []
    if content_logging_on():
        days = retention_days()
        lines.append(
            "LOG_LEVEL=DEBUG: content is logged. What people enter and every AI request "
            f"and reply are written to {settings.content_log_dir}/<date>.jsonl and "
            f"{settings.llm_debug_log_dir}/<date>.jsonl, each line with the user id. "
            + (
                f"Files older than {days} days are deleted by the retention worker "
                "(CONTENT_LOG_RETENTION_DAYS). "
                if days
                else "They are kept until you delete them (CONTENT_LOG_RETENTION_DAYS=0). "
            )
            + "Every person is asked for consent first. Set LOG_LEVEL=INFO to stop."
        )
        missing = missing_settings()
        if missing:
            lines.append(
                "LOG_LEVEL=DEBUG asks people to consent to content logs, and the consent "
                "text names values that are not set: " + ", ".join(missing) + ". "
                "The text shows 'not set by the operator' in their place until you set them."
            )
    elif settings.llm_debug_log:
        lines.append(
            "LLM_DEBUG_LOG=true is no longer a switch and logs nothing: content (the "
            "LLM call log included) is written only at LOG_LEVEL=DEBUG. You can delete "
            "the line LLM_DEBUG_LOG from your .env."
        )
    return lines


def _log_startup_posture() -> None:
    """Say out loud what this instance's configuration means (ADR-087 cl. 9).

    Both of these are conditions an operator sets deliberately and then forgets,
    and both were previously visible nowhere: the debug log records CV PII
    (JF-O-4.1) and the dev topology publishes an unauthenticated API on :8001 and
    Postgres on :5433 with the default credentials (JF-O-1.2).
    """
    for line in startup_posture_lines():
        _applire_logger.warning(line)
    from applire.auth import auth_provider_is_re_meant, provider_name

    try:
        provider_name()  # an unknown AUTH_PROVIDER raises here, before serving (ADR-091 cl. 2)
    except ValueError as exc:  # named in the log like every other start refusal (re-probe 2, S2)
        _applire_logger.error("Start refused: %s", exc)
        raise
    if auth_provider_is_re_meant():
        _applire_logger.warning(
            "AUTH_PROVIDER=none now means AUTH_PROVIDER=local: Applire has accounts and "
            "sign-in is always on. You can delete the line AUTH_PROVIDER=none from your "
            ".env — it changes nothing any more."
        )
    if settings.applire_topology.strip().lower() == "dev":
        _applire_logger.warning(
            "APPLIRE_TOPOLOGY=dev — the development compose override is applied. "
            "This publishes the API on :8001 without authentication and PostgreSQL "
            "on :5433 with the compose default credentials, and runs the backend "
            "with hot reload. For a real install use: "
            "docker compose -f docker-compose.yml up -d"
        )


async def _publish_upgrade_notice() -> None:
    """Compare last-seen against running version and report the difference (US310).

    Runs AFTER `alembic upgrade head`, so `instance_state` is guaranteed to exist.
    `last_seen_version` is written here only for a FRESH install (absent key); on
    every other path it is advanced by the dismissal alone (ADR-087 cl. 7) — a
    message about a silent change must not itself be visible for one boot only.
    """
    from applire.routers.health import set_upgrade_notice
    from datetime import datetime, timezone

    from applire.services.instance_state import (
        KEY_INSTANCE_FIRST_STARTED_AT,
        KEY_LAST_SEEN_VERSION,
        KEY_UPGRADE_NOTICE_DISMISSED_FOR,
        read_state,
        write_state,
    )
    from applire.settings_registry import (
        compute_upgrade_notice,
        current_environment,
        format_upgrade_notice_log,
    )

    async with AsyncSessionLocal() as db:
        last_seen = await read_state(db, KEY_LAST_SEEN_VERSION)
        if not isinstance(last_seen, str) or not last_seen:
            if await _database_holds_data(db):
                # ADR-091 cl. 16: no key but data = an upgrade from before 0062
                # (instance_state did not exist yet), NOT a fresh install —
                # report everything since the first release.
                last_seen = "0.0.0"
            else:
                # Fresh install: record what ran and say nothing. Reporting every
                # setting introduced since 0.31.0 to someone installing today would
                # be noise, and there is no upgrade to describe.
                await write_state(db, KEY_LAST_SEEN_VERSION, __version__)
                # ADR-087 amended 2026-10-20 (R-2): the ops first-run grace is keyed
                # on this; an upgraded instance never gets it (it has been running).
                await write_state(
                    db, KEY_INSTANCE_FIRST_STARTED_AT, datetime.now(timezone.utc).isoformat()
                )
                await db.commit()
                set_upgrade_notice(None)
                return

        dismissed_for = await read_state(db, KEY_UPGRADE_NOTICE_DISMISSED_FOR)

    notice = compute_upgrade_notice(
        last_seen=last_seen,
        running=__version__,
        environ=current_environment(),
    )
    if notice is not None and dismissed_for == __version__:
        notice = None
    if notice is not None:
        _applire_logger.warning(format_upgrade_notice_log(notice))
    set_upgrade_notice(notice)


async def _database_holds_data(db) -> bool:
    """The database holds a vault (ADR-091 cl. 16: ``master_profiles`` non-empty).

    A pre-0062 instance has no ``last_seen_version`` key; if it holds a profile
    it is an upgrade, not a fresh install. (Every profile belongs to a user, so
    "a user with a profile" is the same test.)
    """
    from applire.models.profile import MasterProfile
    from applire.ownership import unscoped

    with unscoped("startup-backfill"):
        count = (await db.execute(select(func.count()).select_from(MasterProfile))).scalar_one()
    return bool(count)


async def _enforce_harness_fences() -> None:
    """ADR-091 cl. 3: with AUTH_HARNESS on, a failed fence ends the process (exit 1)."""
    if not settings.auth_harness:
        return
    from applire.auth.harness import HarnessRefused, enforce_at_startup, log_refusal

    async with AsyncSessionLocal() as db:
        try:
            await enforce_at_startup(db)
        except HarnessRefused as exc:
            log_refusal(exc)
            logging.shutdown()
            os._exit(1)
        from applire.services.audit import record as audit_record

        await audit_record(
            db, actor_id=None, action="harness.boot", target_type="instance",
            target_id=None, details={},
        )
        await db.commit()


async def _prepare_accounts() -> None:
    """Stub row, instance secret, and the setup code (ADR-091 cl. 10, 14, 15)."""
    from applire.auth.setup import (
        ensure_instance_secret,
        ensure_stub_user,
        prepare_boot,
        setup_block,
    )

    from applire.auth.links import load_instance_secret

    async with AsyncSessionLocal() as db:
        await ensure_stub_user(db)
        await ensure_instance_secret(db)
        code = None if settings.auth_harness else await prepare_boot(db)
        await db.commit()
        # cl. 18: the process copy of the secret the doc-link keys derive from.
        await load_instance_secret(db)
    if code is not None:
        _applire_logger.warning(setup_block(code))


class KeyModeWithoutSecret(RuntimeError):
    """ADR-096 cl. 3: ``LLM_KEY_MODE=user`` refuses to start without ``PROVIDER_KEY_SECRET``."""


def _validate_key_mode_env() -> None:
    """Stop the boot when the ENVIRONMENT asks for user keys without the secret.

    A panel-sourced ``user`` (the admin switched it, the secret was later lost)
    does not stop the boot — the admin could not reach the panel to switch it
    back. That case is :func:`_warn_key_mode_effective`'s: every user-paid call
    answers ``provider_key_unreadable`` until the secret is back, and nothing
    falls back to the instance key.
    """
    from applire.auth.links import PROVIDER_KEY_SECRET_MIN_BYTES, provider_key_secret_ok

    if settings.env_value("llm_key_mode") == "user" and not provider_key_secret_ok(
        settings.provider_key_secret
    ):
        raise KeyModeWithoutSecret(
            f"LLM_KEY_MODE=user needs PROVIDER_KEY_SECRET of at least "
            f"{PROVIDER_KEY_SECRET_MIN_BYTES} bytes (ADR-096): generate one with "
            "`openssl rand -hex 32`, put it in your .env and in your password manager, "
            "and restart."
        )


#: adv-K F3 (MD-10); phase 2 (ADR-096 amended 2026-11-23) adds ``allowance``.
_IMPLEMENTED_ALLOWANCE_POLICIES = frozenset({"none", "allowance"})


def _warn_unknown_allowance_policy() -> None:
    """An unknown ``ALLOWANCE_POLICY`` behaves as ``none``; an operator who
    misspells ``allowance`` must not believe a cap is active (adv-K F3)."""
    import os

    raw = (os.environ.get("ALLOWANCE_POLICY") or "").strip().lower()
    if raw and raw not in _IMPLEMENTED_ALLOWANCE_POLICIES:
        _applire_logger.warning(
            "ALLOWANCE_POLICY=%s is not a known policy: no allowance, cap or trial is "
            "enforced (behaves as 'none'). Use 'none' or 'allowance'.",
            raw[:40],
        )


def allowance_env_problems() -> list[str]:
    """ADR-096 amended 2026-11-23: what stops the start under ``allowance``."""
    if settings.allowance_policy != "allowance":
        return []
    problems = []
    if int(settings.allowance_tokens_per_day or 0) <= 0:
        problems.append(
            "ALLOWANCE_POLICY=allowance needs ALLOWANCE_TOKENS_PER_DAY above 0 (the daily cost alarm)."
        )
    if str(settings.embedding_provider or "noop").strip().lower() != "noop":
        problems.append(
            "ALLOWANCE_POLICY=allowance needs EMBEDDING_PROVIDER=noop: embedding calls are not counted yet (ADR-096 cl. 8)."
        )
    from applire.services.ops.config import usage_tracking_enabled

    if not usage_tracking_enabled():
        problems.append(
            "ALLOWANCE_POLICY=allowance needs LLM_USAGE_TRACKING=on: the daily cap counts from it, and "
            "without it every instance-paid AI action is refused (ADR-096 cl. 8, fail closed). "
            "Remove LLM_USAGE_TRACKING=off or set ALLOWANCE_POLICY=none."
        )
    return problems


def _validate_allowance_env() -> None:
    problems = allowance_env_problems()
    if problems:
        message = " ".join(problems) + " Fix your .env and restart."
        # The log boundary keeps only the head of the server's startup
        # traceback, so the exception text alone never reaches the operator.
        _applire_logger.error("Start refused: %s", message)
        raise RuntimeError(message)


def _validate_start_env() -> None:
    """The configuration checks that stop the start, before any migration.

    Each refusal is logged as an ``applire`` record that names the setting to
    change: the log boundary keeps only the head line of the server's startup
    traceback, so a refusal whose text lives only in the exception would stop
    the start without saying why (adv/plans N4)."""
    from applire.auth.oidc import OidcConfigError
    from applire.auth.oidc import validate_config as validate_oidc_config

    for check in (validate_oidc_config, _validate_key_mode_env):
        try:
            check()
        except (OidcConfigError, KeyModeWithoutSecret) as exc:
            _applire_logger.error("Start refused: %s", exc)
            raise
    _warn_unknown_allowance_policy()
    _validate_allowance_env()  # logs its own refusal


def _warn_key_mode_effective() -> None:
    from applire.auth.links import provider_key_secret_ok

    if settings.llm_key_mode == "user" and not provider_key_secret_ok(settings.provider_key_secret):
        _applire_logger.error(
            "LLM_KEY_MODE=user is set in the admin panel but PROVIDER_KEY_SECRET is not "
            "in the environment: stored user keys cannot be read, so people without an "
            "admin grant get 'provider_key_unreadable'. Restore the secret and restart."
        )


async def _prepare_instance_settings() -> None:
    """ADR-093 cl. 6/8: load the admin overrides, audit env-sourced changes."""
    from applire.services import instance_settings

    async with AsyncSessionLocal() as db:
        if await instance_settings.observe_boot(db):
            await db.commit()
    await instance_settings.refresh()


@asynccontextmanager
async def lifespan(app: FastAPI):
    _log_startup_posture()
    # US323 (1d): an OIDC configuration that cannot work stops the boot (no-op
    # while OIDC_ISSUER is empty), before any migration or account work runs.
    _validate_start_env()
    # MD-32: SMTP without APPLIRE_BASE_URL sends no mail — say so at every start.
    from applire.services.admin.links import mail_without_base_url_warning

    if (mail_warning := mail_without_base_url_warning()) is not None:
        _applire_logger.warning(mail_warning)
    # ADR-097 am. 2026-12-11: a legal URL that is set but unpublishable shows no link.
    from applire.services.legal_links import invalid_settings_warning

    if (legal_warning := invalid_settings_warning()) is not None:
        _applire_logger.warning(legal_warning)
    subprocess.run(["alembic", "upgrade", "head"], check=True)
    # ADR-096 amended 2026-11-23: a plan provider's own start (its schema), after Core's.
    from applire.services.allowance_seam import plan_provider

    if (provider := plan_provider()) is not None:
        await provider.startup()
    await _enforce_harness_fences()
    await _publish_upgrade_notice()
    await _prepare_accounts()
    await _prepare_instance_settings()
    _warn_key_mode_effective()
    # ADR-077 clause 1 — one-time entry-id backfill through the committer
    # module. Idempotent (skips fully-migrated profiles), so it rides every
    # startup right after the schema migration, like the migration itself.
    from applire.ownership import unscoped
    from applire.services.profile.commit import backfill_entry_ids

    async with AsyncSessionLocal() as db:
        with unscoped("startup-backfill"):
            await backfill_entry_ids(db)
            await db.commit()
    await ensure_thumbnails(STATIC_DIR)
    # ADR-086 clause 9 — the ops verdict (and the WARNING that follows a change) is
    # computed on a timer, because after hand-over the operator is not watching.
    from applire.services.ops.aggregate import start_ops_refresh, stop_ops_refresh
    start_ops_refresh()
    # A withdrawal recorded by another process reaches this one's running work
    # within seconds (services/log_consent_live.py).
    import asyncio

    from applire.services.log_consent_live import run_refresher

    consent_stop = asyncio.Event()
    consent_task = asyncio.create_task(run_refresher(consent_stop))
    # ADR-109: nothing survives the process that ran it; then whatever is due.
    from applire.services.comparisons import recover_at_start, run_comparison_loop

    await recover_at_start()
    comparison_stop = asyncio.Event()
    comparison_task = asyncio.create_task(run_comparison_loop(comparison_stop))
    # ADR-106: the remote agent door — decided, said, and (when on) served for the
    # life of the process. A refused door never stops the start (cl. 2).
    from applire.mcp.http import serving as mcp_door_serving

    async with mcp_door_serving():
        yield
    # Stop: renders still running or waiting are cancelled (uvicorn's
    # --timeout-graceful-shutdown has passed) and end failed, with the retry.
    from applire.services.render_slots import SHUTDOWN_WAIT_SECONDS, end_renders

    await end_renders(timeout=SHUTDOWN_WAIT_SECONDS)
    comparison_stop.set()
    await comparison_task
    consent_stop.set()
    await consent_task
    await stop_ops_refresh()
    # Usage rows still queued are written before the process ends (a killed
    # process loses them; adv/plans re-probe N2).
    from applire.providers.llm.usage import SHUTDOWN_DRAIN_SECONDS
    from applire.providers.llm.usage import drain as drain_usage

    await drain_usage(timeout=SHUTDOWN_DRAIN_SECONDS)


app = FastAPI(
    title="Applire API",
    description="AI-powered DACH CV tailoring — Community Edition",
    version=__version__,
    lifespan=lifespan,
    # D-6: the API docs are re-mounted below behind a login.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


# Error detail hardening: every HTTP error body passes one scrub on its way
# out, so a ``detail`` built from exception text cannot carry a configured
# secret value. Route-level catch-alls already answer with a static body.
from fastapi.exception_handlers import http_exception_handler  # noqa: E402
from starlette.exceptions import HTTPException as StarletteHTTPException  # noqa: E402


@app.exception_handler(StarletteHTTPException)
async def _scrubbed_http_exception_handler(request, exc: StarletteHTTPException):
    exc.detail = scrub_detail(exc.detail)
    return await http_exception_handler(request, exc)


from applire.services.profile.import_guard import ImportInProgressError  # noqa: E402


@app.exception_handler(ImportInProgressError)
async def _import_in_progress_handler(request, exc: ImportInProgressError):
    # ADR-063 amended 2026-12-23 (TF-5): any door's write to a profile whose
    # import runs. One answer for every route; the frontend's fetch layer shows
    # one notice for it.
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=409,
        content={"detail": {"error_code": exc.error_code, "message": str(exc)}},
    )


# A request the validator refuses answers 422 with the field and the rule, for
# any body a client can send; an error no route caught answers 500 with an id.
install_request_boundary(app)

# A request that is model work answers a refusal at the call seam (a consent
# withdrawn while it ran) as the refusal, never as an error or a half result.
from applire.services.log_consent_live import RefusalBoundary  # noqa: E402

app.add_middleware(RefusalBoundary)


@app.get("/openapi.json", include_in_schema=False)
async def openapi_json(_user=Depends(require_user)) -> JSONResponse:
    return JSONResponse(app.openapi())


@app.get("/docs", include_in_schema=False)
async def swagger_docs(_user=Depends(require_user)):
    return get_swagger_ui_html(openapi_url="/openapi.json", title=f"{app.title} — docs")


@app.get("/redoc", include_in_schema=False)
async def redoc_docs(_user=Depends(require_user)):
    return get_redoc_html(openapi_url="/openapi.json", title=f"{app.title} — ReDoc")


app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
)

# cl. 18: Referrer-Policy + Cache-Control on the six document GETs (pure ASGI).
app.add_middleware(DocumentResponseHeaders)

# ADR-093 cl. 5/6: refresh the admin overrides (<= every 2 s) and pin them per
# request, so a generation's background work keeps the provider it started with.
app.add_middleware(InstanceSettingsPin)

# The access log shows the matched route's template, not the typed path.
from applire.auth.logfilter import AccessPathScope  # noqa: E402

app.add_middleware(AccessPathScope)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# ADR-106: the remote agent door at exactly /mcp (404 below it); its guard answers
# 404 too while the door is off or refused. Authenticated by the door itself.
from applire.mcp.http import pin_sdk_loggers, routes as mcp_door_routes  # noqa: E402

pin_sdk_loggers()
app.router.routes.extend(mcp_door_routes())

app.include_router(health.router)
app.include_router(auth_router.router)
app.include_router(setup_router.router)
app.include_router(ops.router)
app.include_router(job.router)
app.include_router(jobs.router)
app.include_router(profile.router)
app.include_router(signature.router)
app.include_router(profile_health.router)  # #764 Health recompute
app.include_router(profile_enrich.router)
app.include_router(profile_roles.router)
app.include_router(session.router)
app.include_router(flow.router)
app.include_router(cv.router)
app.include_router(cover_letter.router)
app.include_router(review_router.router)
app.include_router(cv_color.router)
app.include_router(settings_router.router)
app.include_router(application.router)
app.include_router(documents_router.router)
app.include_router(admin_color_schemes.router)
app.include_router(user_color_schemes.router)
app.include_router(auth_links.router)
app.include_router(me_account.router)
app.include_router(me_provider_key.router)  # ADR-096 cl. 2
app.include_router(me_log_consent.router)  # ADR-091 amended 2026-11-18 (content-log consent)
app.include_router(me_tokens.router)
app.include_router(me_tokens.door_router)
app.include_router(admin_users.router)
app.include_router(admin_probe_tokens.router)
app.include_router(admin_settings.router)
app.include_router(admin_instance.router)
app.include_router(auth_oidc.router)  # 1d: 404 while OIDC_ISSUER is empty
app.include_router(me_oidc.router)
app.include_router(me_reauth.router)
app.include_router(me_plan.router)  # ADR-096 amended 2026-11-23: allowance, plan, purchases


def _mount_plan_provider_admin(application: FastAPI) -> None:
    """ADR-096 amended 2026-11-23: a registered plan provider's operator API,
    under ``/api/admin/billing`` behind the admin session. Nothing on Community."""
    from fastapi import Depends

    from applire.auth.deps import require_admin_session
    from applire.services.allowance_seam import plan_provider

    provider = plan_provider()
    router = provider.admin_router() if provider is not None else None
    if router is not None:
        application.include_router(
            router, prefix="/api/admin/billing", dependencies=[Depends(require_admin_session)]
        )


_mount_plan_provider_admin(app)
