# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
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

"""Runtime instance settings — the admin override store (ADR-093).

The one module that reads and writes ``instance_settings``. It owns:

* **refresh** — read every override row into the process-wide overlay snapshot
  that ``config.Settings`` resolves panel fields through (cl. 5/6). Never raises:
  a missing or unreadable table keeps the last good snapshot (empty at start).
* **pinning** — the web middleware (:class:`InstanceSettingsPin`) and the MCP
  wrapper (:func:`pinned_call`) pin the snapshot for one request / tool call, so
  work started under it — including its background tasks — keeps it (cl. 5,
  ruling C1-4).
* **writes** — validated against the registry's ``PANEL_KEYS``, atomic, audited
  in the same transaction (cl. 7). Secrets are Fernet-encrypted under a key
  purpose-derived from the instance secret and are **never** returned, logged or
  audited by value (cl. 4).
* **boot observation** — env-sourced changes of the tracked keys become audit
  rows (cl. 8).

Logging rule for this module: key NAMES and sources only, never a value of a
secret key — and, to keep the rule simple to review, never any value at all.
"""

from __future__ import annotations

import base64
import contextlib
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Literal, Mapping

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from applire import config as _config
from applire import settings_registry as registry
from applire.config import HAS_CLOUD, has_unprintable_key_char, settings
from applire.models.instance_settings import InstanceSetting

logger = logging.getLogger("applire.instance_settings")

Source = Literal["panel", "env", "default"]
Kind = Literal["enum", "string", "bool", "secret", "int"]

#: ADR-009's selectable providers — ``mock`` is never offered on the panel.
PROVIDERS: tuple[str, ...] = ("mistral", "openrouter", "requesty", "anthropic", "openai", "ollama")
#: A provider whose key is REQUIRED to be ready. ``ollama`` has no key. ``openai``
#: needs one UNLESS ``OPENAI_BASE_URL`` points at a keyless local server — that
#: half is decided at call time by :func:`key_required` (adv-admin ADM-3b: with no
#: base URL the provider calls api.openai.com with the placeholder key "local").
KEY_REQUIRED: dict[str, bool] = {
    "mistral": True,
    "openrouter": True,
    "requesty": True,
    "anthropic": True,
    "openai": False,
    "ollama": False,
}
BOOL_KEYS = frozenset({"SCRAPER_FETCH_LINKEDIN_GUEST_PAGES", "RETENTION_ENABLED"})
#: ADR-104 cl. 7 item 1 (SG-25): whole-number keys, each with its accepted range. The
#: letter word range is also checked as a RANGE: the lower bound stays below the upper
#: one after every write and every reset (either side may be the region norm).
INT_KEYS: dict[str, tuple[int, int]] = {
    "LETTER_BODY_MIN_WORDS": _config.LETTER_BODY_WORDS_BOUNDS,
    "LETTER_BODY_MAX_WORDS": _config.LETTER_BODY_WORDS_BOUNDS,
}


def _probe_modes() -> tuple[str, ...]:
    from applire.services.ops.config import OPS_PROVIDER_PROBE_MODES

    return OPS_PROVIDER_PROBE_MODES


#: The closed choices of each enum key (ADR-093 cl. 2; the probe mode joined
#: 2026-11-06). A panel write outside its key's choices is ``invalid_setting_value``.
ENUM_CHOICES: dict[str, tuple[str, ...]] = {
    "LLM_PROVIDER": PROVIDERS,
    "OPS_PROVIDER_PROBE": _probe_modes(),
    # ADR-096 cl. 1.
    "LLM_KEY_MODE": ("instance", "user"),
}
#: ADR-093 cl. 8 — tracked across boots for the "stayed on" proof.
TRACKED_KEYS: tuple[str, ...] = (
    "LLM_PROVIDER",
    "SCRAPER_FETCH_LINKEDIN_GUEST_PAGES",
    "RETENTION_ENABLED",
)
MAX_STRING_LEN = 200
#: Web workers re-read the table at most this often (cl. 6).
WEB_REFRESH_SECONDS = 2.0


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class SettingsError(Exception):
    """A refused settings write; ``code`` is the contract's ``error_code``."""

    def __init__(self, code: str, status: int, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message
        self.extra = extra


# --------------------------------------------------------------------------
# Metadata per panel key
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class KeyMeta:
    key: str
    field: str
    kind: Kind
    group: Literal["llm", "scraper", "retention", "ops", "letter"]
    provider: str | None
    secret: bool


def _meta_for(key: str) -> KeyMeta:
    entry = registry.get(key)
    if entry is None or not entry.panel:
        raise KeyError(key)
    provider = None
    for family in PROVIDERS:
        if key.startswith(family.upper() + "_"):
            provider = family
    if entry.secret:
        kind: Kind = "secret"
    elif key in ENUM_CHOICES:
        kind = "enum"
    elif key in BOOL_KEYS:
        kind = "bool"
    elif key in INT_KEYS:
        kind = "int"
    else:
        kind = "string"
    if key.startswith(("LLM_",)) or provider:
        group = "llm"
    elif key.startswith("SCRAPER_"):
        group = "scraper"
    elif key.startswith("OPS_"):
        group = "ops"
    elif key.startswith("LETTER_"):
        group = "letter"
    else:
        group = "retention"
    return KeyMeta(key=key, field=key.lower(), kind=kind, group=group, provider=provider, secret=entry.secret)


META: dict[str, KeyMeta] = {k: _meta_for(k) for k in registry.PANEL_KEYS}


def model_key(provider: str) -> str:
    return f"{provider.upper()}_MODEL"


def api_key_key(provider: str) -> str | None:
    key = f"{provider.upper()}_API_KEY"
    return key if key in META else None


# --------------------------------------------------------------------------
# Encryption (ADR-093 cl. 4)
# --------------------------------------------------------------------------


class SecretUnavailable(RuntimeError):
    """The instance secret is not loaded — a secret cannot be encrypted."""


def _fernet():
    from cryptography.fernet import Fernet

    from applire.auth import links

    try:
        raw = links.derive_key("instance-settings")
    except links.InstanceSecretMissing as exc:
        raise SecretUnavailable("instance secret not loaded") from exc
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt_secret(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> str | None:
    """The plaintext, or ``None`` when the token no longer decrypts."""
    from cryptography.fernet import InvalidToken

    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, SecretUnavailable, ValueError):
        return None


# --------------------------------------------------------------------------
# Refresh + pinning (ADR-093 cl. 5/6)
# --------------------------------------------------------------------------


@dataclass
class _ProcessState:
    last_refresh: float = 0.0
    #: Keys whose stored secret did not decrypt at the last refresh.
    unreadable: frozenset[str] = frozenset()
    #: ADR-096 / S0-10 (adv-K F2): whether this process ever read the overrides,
    #: and whether a read failed before it did. A process that tried and never
    #: succeeded does not know the panel's LLM_KEY_MODE.
    ever_loaded: bool = False
    load_failed: bool = False


_state = _ProcessState()


def _session_factory():
    """Indirection so tests can point refresh at their own engine."""
    from applire.db.session import AsyncSessionLocal

    return AsyncSessionLocal


def unreadable_secrets() -> frozenset[str]:
    return _state.unreadable


def _coerce(meta: KeyMeta, value: Any) -> Any:
    if meta.kind == "bool":
        return bool(value)
    if meta.kind == "int":
        return int(value)
    return str(value)


async def _ensure_instance_secret(db: AsyncSession) -> None:
    from applire.auth import links

    try:
        links.derive_key("instance-settings")
    except links.InstanceSecretMissing:
        await links.load_instance_secret(db)


async def load_rows(db: AsyncSession) -> list[InstanceSetting]:
    # populate_existing: an upsert (core INSERT … ON CONFLICT) bypasses the
    # identity map, so a re-read in the same session must refresh loaded rows.
    stmt = select(InstanceSetting).execution_options(populate_existing=True)
    return list((await db.execute(stmt)).scalars().all())


async def _build_snapshot(db: AsyncSession) -> tuple[dict[str, Any], frozenset[str]]:
    rows = await load_rows(db)
    snapshot: dict[str, Any] = {}
    unreadable: set[str] = set()
    if any(r.secret_ciphertext for r in rows):
        await _ensure_instance_secret(db)
    for row in rows:
        meta = META.get(row.key)
        if meta is None:
            logger.warning("instance_settings: ignoring unknown key %s", row.key)
            continue
        if meta.secret:
            plain = decrypt_secret(row.secret_ciphertext or "")
            if plain is None:
                unreadable.add(row.key)
                continue  # reads as unset — never a plain-text fallback
            snapshot[meta.field] = plain
        elif row.value is not None:
            snapshot[meta.field] = _coerce(meta, row.value)
    if HAS_CLOUD:
        snapshot.pop("retention_enabled", None)  # ADR-005: mandatory in Cloud
    return snapshot, frozenset(unreadable)


async def refresh(*, max_age: float = 0.0) -> Mapping[str, Any]:
    """Re-read the overrides into the process-wide snapshot; return it.

    ``max_age`` > 0 skips the read when the last refresh is younger (web
    middleware). Never raises: on any failure the previous snapshot stays.
    """
    if max_age and (time.monotonic() - _state.last_refresh) < max_age:
        return _config.overlay_latest()
    try:
        async with _session_factory()() as db:
            snapshot, unreadable = await _build_snapshot(db)
    except Exception as exc:  # table absent (pre-0080), DB blip — never into a request
        logger.warning(
            "instance_settings refresh failed (%s) — keeping the previous overrides",
            type(exc).__name__,
        )
        _state.last_refresh = time.monotonic()
        _state.load_failed = True
        return _config.overlay_latest()
    _config.set_overlay_latest(snapshot)
    _state.ever_loaded = True
    _state.load_failed = False
    _state.unreadable = unreadable
    _state.last_refresh = time.monotonic()
    return _config.overlay_latest()


def overlay_unknown() -> bool:
    """True while this process tried to read the overrides and never succeeded:
    a panel-set value (``LLM_KEY_MODE=user``) cannot be known (adv-K F2)."""
    return _state.load_failed and not _state.ever_loaded


def invalidate() -> None:
    """Force the next ``refresh(max_age=…)`` to read (after a local write)."""
    _state.last_refresh = 0.0


@contextlib.asynccontextmanager
async def pinned_call() -> AsyncIterator[None]:
    """Refresh, then pin the snapshot for this call (MCP ``_agent_call``)."""
    snapshot = await refresh()
    token = _config.pin_overlay(snapshot)
    try:
        yield
    finally:
        _config.unpin_overlay(token)


class InstanceSettingsPin:
    """Pure ASGI middleware: refresh (≤ every 2 s) and pin per HTTP request.

    Pure ASGI rather than ``BaseHTTPMiddleware`` so the ContextVar set here is
    the context the route — and every ``BackgroundTasks`` job it schedules —
    runs in (ADR-093 cl. 5).
    """

    def __init__(self, app) -> None:  # noqa: ANN001 — ASGI app
        self.app = app

    async def __call__(self, scope, receive, send) -> None:  # noqa: ANN001
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        snapshot = await refresh(max_age=WEB_REFRESH_SECONDS)
        token = _config.pin_overlay(snapshot)
        try:
            await self.app(scope, receive, send)
        finally:
            _config.unpin_overlay(token)


# --------------------------------------------------------------------------
# Effective values and sources
# --------------------------------------------------------------------------


def _env_snapshot() -> dict[str, str]:
    return registry.current_environment()


def _env_source(key: str, env: Mapping[str, str]) -> Source:
    return "env" if key in env else "default"


def effective(field: str) -> Any:
    """The effective value of a panel field in the current context."""
    return getattr(settings, field)


def retention_state() -> tuple[bool, Source]:
    """``(enabled, source)`` of the GDPR retention toggle (#738). Cloud: always on."""
    if HAS_CLOUD:
        return True, "default"
    overlay = _config.active_overlay()
    if "retention_enabled" in overlay:
        return bool(overlay["retention_enabled"]), "panel"
    return bool(settings.env_value("retention_enabled")), _env_source(
        "RETENTION_ENABLED", _env_snapshot()
    )


def _has_effective_key(provider: str) -> bool:
    key = api_key_key(provider)
    if key is None:
        return False
    return bool((effective(key.lower()) or "").strip())


def key_required(provider: str) -> bool:
    """Whether ``provider`` needs an API key to work (ADM-3b: ``openai`` only
    without ``OPENAI_BASE_URL``, which is env-only, never a panel key)."""
    if provider == "openai":
        return not (getattr(settings, "openai_base_url", "") or "").strip()
    return KEY_REQUIRED.get(provider, True)


def provider_ready(provider: str) -> bool:
    return (not key_required(provider)) or _has_effective_key(provider)


def _unready_after(*, set_values: Mapping[str, Any], removed: frozenset[str] = frozenset()) -> tuple[str, str] | None:
    """``(provider, missing_key)`` when the ACTIVE provider would have no usable
    key after a write that sets ``set_values`` and removes the overrides in
    ``removed`` (falling back to env); ``None`` when it would be ready.

    The one readiness rule for PUT and DELETE (adv-admin ADM-3, ruling MD2-17).
    """

    def value(key: str) -> Any:
        if key in set_values:
            return set_values[key]
        field = key.lower()
        return settings.env_value(field) if key in removed else effective(field)

    provider = str(value("LLM_PROVIDER") or "").strip().lower()
    if provider not in PROVIDERS or not key_required(provider):
        return None
    missing = api_key_key(provider)
    if missing is not None and str(value(missing) or "").strip():
        return None
    return provider, missing or f"{provider.upper()}_API_KEY"


def _refuse_unready(unready: tuple[str, str] | None) -> None:
    if unready is not None:
        provider, missing = unready
        raise SettingsError(
            "provider_not_ready", 409, "The provider has no API key.", provider=provider, key=missing
        )


def providers_status() -> list[dict[str, Any]]:
    from applire.services.ops.probes import has_balance_reader

    active = (effective("llm_provider") or "").strip().lower()
    out = []
    for p in PROVIDERS:
        model = str(effective(model_key(p).lower()) or "")
        out.append(
            {
                "id": p,
                "model": model,
                "key_required": key_required(p),
                "has_key": _has_effective_key(p),
                "ready": provider_ready(p),
                "active": p == active,
                # ADR-093 amended 2026-11-06: whether the probe's free `credit`
                # half can read a balance for this family at all.
                "balance_check": has_balance_reader(p),
            }
        )
    return out


def dependencies() -> list[dict[str, Any]]:
    out = []
    if (getattr(settings, "ocr_backend", "") or "").strip().lower() == "mistral_vision":
        out.append(
            {
                "code": "ocr_needs_mistral_key",
                "satisfied": _has_effective_key("mistral"),
                "keys": ["OCR_BACKEND", "MISTRAL_API_KEY"],
            }
        )
    return out


def _env_value(meta: KeyMeta) -> Any:
    value = settings.env_value(meta.field)
    if meta.kind == "bool":
        return bool(value)
    if meta.kind == "int":
        return value  # None = unset (the region norm)
    return "" if value is None else str(value)


async def _emails(db: AsyncSession, ids: set) -> dict[uuid.UUID, str]:
    """Current emails of live accounts (resolved, never stored with the row)."""
    from applire.models.user import User

    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    rows = await db.execute(
        select(User.id, User.email).where(User.id.in_(ids), User.deleted_at.is_(None))
    )
    return {uid: email for uid, email in rows.all()}


async def build_response(db: AsyncSession) -> dict[str, Any]:
    """The ``InstanceSettingsResponse`` payload. Never contains a secret value."""
    rows = {r.key: r for r in await load_rows(db)}
    env = _env_snapshot()
    unreadable = unreadable_secrets()
    emails = await _emails(db, {r.updated_by_user_id for r in rows.values()})
    items = []
    for key in registry.PANEL_KEYS:
        meta = META[key]
        row = rows.get(key)
        if HAS_CLOUD and key == "RETENTION_ENABLED":
            row = None
        source: Source = "panel" if row is not None else _env_source(key, env)
        if meta.secret and row is not None and key in unreadable:
            source = _env_source(key, env)
        env_val = _env_value(meta)
        item: dict[str, Any] = {
            "key": key,
            "group": meta.group,
            "kind": meta.kind,
            "provider": meta.provider,
            "choices": list(ENUM_CHOICES[key]) if meta.kind == "enum" else None,
            "source": source,
            "updated_at": row.updated_at if row is not None else None,
            "updated_by_user_id": row.updated_by_user_id if row is not None else None,
            "updated_by_email": emails.get(row.updated_by_user_id) if row is not None else None,
        }
        if meta.secret:
            item["value"] = None
            item["env_value"] = None
            item["is_set"] = bool((effective(meta.field) or "").strip())
            item["env_is_set"] = bool(str(env_val).strip())
        elif meta.kind == "int":
            # the effective bound: the override, the environment, else the region norm
            item["value"] = letter_word_range()[0 if key == "LETTER_BODY_MIN_WORDS" else 1]
            item["env_value"] = env_val
            item["is_set"] = True
            item["env_is_set"] = env_val is not None
        else:
            item["value"] = effective(meta.field) if meta.kind == "bool" else str(effective(meta.field) or "")
            if meta.kind == "bool":
                item["value"] = bool(item["value"])
            item["env_value"] = env_val
            item["is_set"] = True
            item["env_is_set"] = True
        items.append(item)
    from applire.services import allowance

    return {
        "items": items,
        "providers": providers_status(),
        "dependencies": dependencies(),
        # ADR-096 cl. 1: how many people would meet the onboarding step in `user` mode.
        "key_mode": await allowance.key_mode_summary(db),
    }


# --------------------------------------------------------------------------
# Writes (ADR-093 cl. 7)
# --------------------------------------------------------------------------


def _validate(key: str, value: Any) -> Any:
    meta = META.get(key)
    if meta is None:
        raise SettingsError("unknown_setting", 422, "Unknown setting.", key=key)
    if meta.kind == "bool":
        if not isinstance(value, bool):
            raise SettingsError("invalid_setting_value", 422, "Expected true or false.", key=key)
        if key == "RETENTION_ENABLED" and HAS_CLOUD and value is False:
            raise SettingsError(
                "invalid_setting_value", 422, "Retention is mandatory in the Cloud Edition.",
                key=key, reason="mandatory_in_cloud",
            )
        return value
    if meta.kind == "int":
        lo, hi = INT_KEYS[key]
        if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
            raise SettingsError(
                "invalid_setting_value", 422, f"Expected a whole number from {lo} to {hi}.", key=key
            )
        return value
    if not isinstance(value, str):
        raise SettingsError("invalid_setting_value", 422, "Expected a string.", key=key)
    value = value.strip()
    if meta.secret and has_unprintable_key_char(value):
        # adv-admin ADM-4: an API key is printable ASCII without spaces. Anything
        # else (a pasted control character) would reach an HTTP header, whose
        # library error quotes the header value. The message never names the value.
        raise SettingsError(
            "invalid_setting_value", 422,
            "An API key may contain printable ASCII characters only (no spaces or control characters).",
            key=key,
        )
    if not value or len(value) > MAX_STRING_LEN or any(ch in value for ch in "\r\n\x00"):
        raise SettingsError(
            "invalid_setting_value", 422, f"Expected 1-{MAX_STRING_LEN} characters on one line.", key=key
        )
    if meta.kind == "enum":
        value = value.lower()
        if value not in ENUM_CHOICES[key]:
            message = "Not a selectable provider." if key == "LLM_PROVIDER" else "Not one of the choices."
            raise SettingsError("invalid_setting_value", 422, message, key=key)
    return value


def letter_word_range(
    *, set_values: Mapping[str, Any] | None = None, removed: frozenset[str] = frozenset()
) -> tuple[int, int]:
    """The effective ``(lower, upper)`` letter body bounds — after ``set_values`` and
    with the ``removed`` overrides gone, when given. An unset bound is the region norm
    (``rules.facts.letter_word_range`` is the one reader of the norm)."""
    from applire.rules.facts import letter_word_range as _range

    def bound(key: str) -> int | None:
        if set_values and key in set_values:
            return set_values[key]
        field = key.lower()
        if key in removed:
            return settings.env_value(field)
        return getattr(settings, field)

    return _range(bound("LETTER_BODY_MIN_WORDS"), bound("LETTER_BODY_MAX_WORDS"))


def _refuse_inverted_range(
    *, set_values: Mapping[str, Any], removed: frozenset[str] = frozenset()
) -> None:
    if not (set(set_values) | set(removed)) & set(INT_KEYS):
        return
    from applire.rules.model import RegistryError

    try:
        letter_word_range(set_values=set_values, removed=removed)
    except RegistryError:
        raise SettingsError(
            "invalid_setting_value", 422,
            "The lower word bound must stay below the upper one (an unset bound is the region norm).",
            key=sorted((set(set_values) | set(removed)) & set(INT_KEYS))[0],
            reason="range_inverted",
        ) from None


def _provider_key_secret_set() -> bool:
    from applire.auth.links import provider_key_secret_ok
    from applire.config import settings

    return provider_key_secret_ok(settings.provider_key_secret)


def _recordable(value: Any) -> Any:
    """A non-secret value as an audit detail: scalars only, never email-shaped."""
    from applire.services.audit import _EMAIL_SHAPE

    if isinstance(value, str) and _EMAIL_SHAPE.match(value):
        return None
    return value


async def _audit(db: AsyncSession, actor_id: uuid.UUID | None, action: str, details: dict) -> None:
    from applire.services import audit

    await audit.record(
        db, actor_id=actor_id, action=action, target_type="instance", target_id=None, details=details
    )


async def apply_changes(
    db: AsyncSession, *, actor_id: uuid.UUID, changes: Mapping[str, Any]
) -> None:
    """Validate and upsert ``changes`` atomically, with one audit row per key.

    The caller commits; on any error nothing is written. A secret is encrypted
    before it touches a row; if the instance secret is not loaded the write is
    refused (503), never stored in plain text.
    """
    if not isinstance(changes, Mapping) or not changes:
        raise SettingsError("invalid_setting_value", 422, "No changes given.")
    clean = {key: _validate(key, value) for key, value in changes.items()}
    # ADR-096 cl. 3: `user` mode refuses to run without PROVIDER_KEY_SECRET,
    # so the panel refuses to switch to it (the env-only secret cannot be set here).
    if clean.get("LLM_KEY_MODE") == "user" and not _provider_key_secret_set():
        raise SettingsError(
            "provider_key_secret_missing", 409,
            "Set PROVIDER_KEY_SECRET (at least 32 bytes, e.g. `openssl rand -hex 32`) in the environment and restart before switching to user keys.",
            key="LLM_KEY_MODE",
        )

    # provider_not_ready: judged on the state AFTER this request's own changes,
    # and only when this request switches the provider (a LinkedIn toggle on an
    # instance that is already unready is not refused).
    if "LLM_PROVIDER" in clean:
        _refuse_unready(_unready_after(set_values=clean))
    _refuse_inverted_range(set_values=clean)

    if any(META[k].secret for k in clean):
        await _ensure_instance_secret(db)
        try:
            _fernet()
        except SecretUnavailable:
            raise SettingsError(
                "settings_secret_unavailable", 503, "The instance secret is not loaded."
            ) from None

    env = _env_snapshot()
    rows = {r.key: r for r in await load_rows(db)}
    now = datetime.now(timezone.utc)
    for key, value in clean.items():
        meta = META[key]
        row = rows.get(key)
        from_source: Source = "panel" if row is not None else _env_source(key, env)
        details: dict[str, Any] = {
            "key": key,
            "write_only": meta.secret,
            "from_source": from_source,
            "to_source": "panel",
        }
        if not meta.secret:
            details["from_value"] = _recordable(effective(meta.field))
            details["to_value"] = _recordable(value)
        await _upsert(
            db,
            key=key,
            value=None if meta.secret else value,
            secret_ciphertext=encrypt_secret(value) if meta.secret else None,
            updated_at=now,
            updated_by_user_id=actor_id,
        )
        await _audit(db, actor_id, "settings.changed", details)
    await db.flush()
    logger.info("instance settings changed: %s", ", ".join(sorted(clean)))


async def _upsert(db: AsyncSession, **values: Any) -> None:
    """``INSERT … ON CONFLICT (key) DO UPDATE`` — two concurrent first writes of
    one key end as last-write-wins, both audited, never an IntegrityError
    (adv-admin ADM-7). PostgreSQL and SQLite share the statement shape."""
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:  # pragma: no cover — Core supports Postgres (production) and SQLite (tests)
        raise RuntimeError(f"instance_settings upsert: unsupported dialect {dialect}")
    stmt = insert(InstanceSetting).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=[InstanceSetting.key],
        set_={k: stmt.excluded[k] for k in values if k != "key"},
    )
    await db.execute(stmt)


def provider_relevant(keys: set[str] | frozenset[str]) -> bool:
    """Whether a write of ``keys`` can change what the provider probe measures:
    the provider itself, or the ACTIVE provider's model or key (adv-admin ADM-5)."""
    active = (effective("llm_provider") or "").strip().lower()
    relevant = {"LLM_PROVIDER", model_key(active)}
    if (k := api_key_key(active)) is not None:
        relevant.add(k)
    return bool(relevant & set(keys))


async def reset(db: AsyncSession, *, actor_id: uuid.UUID, key: str) -> None:
    """Remove the override of ``key`` (back to env/default), audited. Caller commits.

    Refused with 409 ``provider_not_ready`` (naming the missing key) when the
    fallback would leave the active provider without a usable key — the state
    the PUT already refuses (adv-admin ADM-3, ruling MD2-17).
    """
    meta = META.get(key)
    if meta is None:
        raise SettingsError("unknown_setting", 404, "Unknown setting.", key=key)
    row = await db.get(InstanceSetting, key)
    if row is not None and meta.kind == "int":
        _refuse_inverted_range(set_values={}, removed=frozenset({key}))
    if row is not None and meta.group == "llm":
        before = _unready_after(set_values={})
        after = _unready_after(set_values={}, removed=frozenset({key}))
        if after is not None and after != before:
            _refuse_unready(after)
    env = _env_snapshot()
    details: dict[str, Any] = {"key": key, "write_only": meta.secret, "to_source": _env_source(key, env)}
    if row is not None:
        if not meta.secret:
            details["from_value"] = _recordable(row.value)
        await db.delete(row)
        await _audit(db, actor_id, "settings.reset", details)
        await db.flush()
        logger.info("instance setting reset to environment: %s", key)


async def after_commit() -> None:
    """Make this process see its own write at once (cl. 6)."""
    invalidate()
    await refresh()


# --------------------------------------------------------------------------
# Boot observation (ADR-093 cl. 8)
# --------------------------------------------------------------------------


def _observed_value(key: str) -> Any:
    meta = META[key]
    return _env_value(meta)


async def observe_boot(db: AsyncSession) -> int:
    """Audit env/default-sourced changes of the tracked keys since the last boot.

    Returns the number of audit rows written. The caller commits. Never raises
    into the lifespan: a failure is logged and the boot continues.
    """
    from applire.models.instance_state import KEY_SETTINGS_OBSERVED
    from applire.services.instance_state import read_state, write_state

    try:
        env = _env_snapshot()
        previous = await read_state(db, KEY_SETTINGS_OBSERVED)
        previous = previous if isinstance(previous, dict) else {}
        current = {key: _observed_value(key) for key in TRACKED_KEYS}
        written = 0
        for key, value in current.items():
            if key in previous and previous[key] == value:
                continue
            details = {
                "key": key,
                "to_value": _recordable(value),
                "to_source": _env_source(key, env),
            }
            if key in previous:
                details["from_value"] = _recordable(previous[key])
            await _audit(db, None, "settings.env_observed", details)
            written += 1
        if written or previous != current:
            await write_state(db, KEY_SETTINGS_OBSERVED, current)
        return written
    except Exception as exc:  # the boot must not fail on an audit trace
        logger.warning("settings boot observation skipped (%s)", type(exc).__name__)
        with contextlib.suppress(Exception):
            await db.rollback()
        return 0
