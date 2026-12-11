# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sign-in routes (ADR-091 cl. 5, 11–13; contract §3.2): state, login, logout, me, password.

``POST /api/auth/login`` is public, origin-checked and throttled (RD-8): every
attempt on a hot ``(email, client)`` key is delayed, never refused (except past the
30 s queue bound on a shared client key, ruling fix-id-1); unknown
emails and credential-less accounts hash against a dummy so body and timing
match a wrong password (SF-IAM.6). A correct password on a disabled account is
the only path to 403 ``account_disabled`` (founder ruling W0B-3).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from applire.auth import provider_name
from applire.services.audit import record as audit_record
from applire.auth.csrf import require_origin
from applire.auth.deps import require_session_user, require_user
from applire.auth.passwords import (
    check_password_policy,
    hash_password,
    needs_rehash,
    verify_password,
)
from applire.auth.roles import effective_role
from applire.auth.sessions import (
    SESSION_COOKIE,
    clear_session_cookie,
    issue_session,
    resolve_session,
    revoke_session,
    revoke_user_sessions,
)
from applire.auth.setup import setup_required
from applire.auth.throttle import ThrottleSaturated, check_reentered_password, login_key, login_throttle
from applire.config import settings
from applire.db.session import get_db
from applire.services.admin.links import revoke_open_links
from applire.models.user import User
from applire.models.user_settings import UserSettings
from applire.services.log_consent import summary as log_consent_summary
from applire.schemas.auth import (
    AuthStateResponse,
    LoginRequest,
    MeResponse,
    PasswordChangeRequest,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

INVALID_CREDENTIALS_MESSAGE = "Email address or password is incorrect."


#: CONTRACT-CHANGE 1a (accepted 2026-10-03): a delayed failed login says so in a
#: header, identically for known and unknown emails (RD-8 — no enumeration).
THROTTLED_HEADER = "X-Applire-Throttled"


def auth_error(
    status_code: int, code: str, message: str, headers: dict[str, str] | None = None
) -> HTTPException:
    return HTTPException(
        status_code=status_code, detail={"error_code": code, "message": message}, headers=headers
    )


def _harness_on() -> bool:
    try:
        return provider_name() == "harness"
    except ValueError:
        return False


async def _installed_fresh(db: AsyncSession) -> bool:
    """True when the lifespan's fresh-install branch stamped this instance (ADR-087
    amended 2026-10-20, R-2): it had no data at its first start, so there is nothing
    from before accounts to take over (789:267)."""
    from applire.services.instance_state import KEY_INSTANCE_FIRST_STARTED_AT, read_state

    return bool(await read_state(db, KEY_INSTANCE_FIRST_STARTED_AT))


@router.get("/state", response_model=AuthStateResponse)
async def auth_state(db: AsyncSession = Depends(get_db)) -> AuthStateResponse:
    """What the sign-in and setup pages need before anyone is signed in (public)."""
    needs_setup = await setup_required(db)
    from applire.services import legal_links, log_consent

    consent_required = log_consent.content_logging_on()
    return AuthStateResponse(
        log_consent_required=consent_required,
        log_consent_text=log_consent.public_text() if consent_required else None,
        setup_required=needs_setup,
        upgraded_install=needs_setup and not await _installed_fresh(db),
        oidc_enabled=bool(settings.oidc_issuer.strip()),
        oidc_button_label=settings.oidc_button_label,
        smtp_enabled=bool(settings.smtp_host.strip()),
        harness=_harness_on(),
        legal_imprint_url=legal_links.imprint_url(),
        legal_privacy_url=legal_links.privacy_url(),
    )


async def find_user_by_email(db: AsyncSession, email: str) -> User | None:
    """Case-insensitive lookup in SQL with the index's own expression (cl. 6, 9)."""
    return (
        await db.execute(
            select(User).where(
                func.lower(User.email) == func.lower(email.strip()),
                User.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()


@router.post(
    "/login",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    response_model=None,
    dependencies=[Depends(require_origin)],
)
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> None:
    # One normalisation (w4-fix-id): the SQL lower() lookup decides the identity,
    # and a known account is throttled on its id — every spelling that lookup maps
    # to the account shares one bucket. Release the connection before queueing so
    # a waiting attempt never holds a pool connection.
    found = await find_user_by_email(db, body.email)
    key = login_key(body.email, request, account_id=found.id if found else None)
    await db.commit()
    # MD-35: attempts on one key run one at a time (wait → verify → record).
    try:
        async with login_throttle.attempt(key):
            delayed = await login_throttle.wait(key)
            await _verify_and_sign_in(body, request, response, db, key, delayed)
    except ThrottleSaturated:  # queue bound reached: refused, no password check
        raise auth_error(401, "invalid_credentials", INVALID_CREDENTIALS_MESSAGE,
                         headers={THROTTLED_HEADER: "1"}) from None


async def _verify_and_sign_in(
    body: LoginRequest, request: Request, response: Response, db: AsyncSession,
    key: tuple[str, str], delayed: float,
) -> None:
    user = await find_user_by_email(db, body.email)
    ok = await verify_password(body.password, user.password_hash if user else None)
    if not ok or user is None:
        login_throttle.record_failure(key)
        raise auth_error(
            401,
            "invalid_credentials",
            INVALID_CREDENTIALS_MESSAGE,
            headers={THROTTLED_HEADER: "1"} if delayed > 0 else None,
        )
    login_throttle.record_success(key)
    if user.disabled_at is not None:
        raise auth_error(
            403,
            "account_disabled",
            "This account is disabled. Contact the person who runs this Applire instance.",
        )
    if needs_rehash(user.password_hash or ""):
        user.password_hash = await hash_password(body.password)
    # A presented cookie is never adopted (session fixation): retire it, mint fresh.
    presented = await resolve_session(db, request.cookies.get(SESSION_COOKIE))
    if presented is not None:
        await revoke_session(db, presented[0].id)
    await issue_session(db, user, response)
    await db.commit()


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response, response_model=None)
async def logout(
    request: Request,
    response: Response,
    _user: User = Depends(require_session_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    session_id = getattr(request.state, "auth_session_id", None)
    if session_id is not None:
        await revoke_session(db, session_id)
        await db.commit()
    clear_session_cookie(response)


@router.get("/me", response_model=MeResponse)
async def me(
    request: Request,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> MeResponse:
    ui_language = (
        await db.execute(select(UserSettings.ui_language).where(UserSettings.user_id == user.id))
    ).scalar_one_or_none()
    return MeResponse(
        id=user.id,
        email=user.email,
        role=effective_role(user, request),
        has_password=user.password_hash is not None,
        oidc_linked=user.oidc_subject is not None,
        ui_language=ui_language,
        log_consent=log_consent_summary(user),
    )


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT, response_class=Response, response_model=None)
async def change_password(
    body: PasswordChangeRequest,
    request: Request,
    user: User = Depends(require_session_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Self-service change (session only). Other sessions are revoked; this one stays."""
    if not await check_reentered_password(request, db, user, body.current):
        # 403, not 401: the shell's 401 handler must not treat a typo as a lost session.
        raise auth_error(403, "invalid_credentials", "The current password is incorrect.")
    try:
        check_password_policy(body.new, user.email)
    except ValueError as exc:
        raise auth_error(422, "password_policy", str(exc)) from exc
    user.password_hash = await hash_password(body.new)
    # MD-36: an outstanding invite/reset link must not set the password straight back.
    await revoke_open_links(db, user.id)
    await revoke_user_sessions(
        db, user.id, except_session_id=getattr(request.state, "auth_session_id", None)
    )
    await audit_record(
        db,
        actor_id=user.id,
        action="password.changed",
        target_type="user",
        target_id=user.id,
        details={},
    )
    await db.commit()
