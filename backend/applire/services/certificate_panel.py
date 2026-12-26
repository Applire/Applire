# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The certificates of one CV as the person sees and changes them (ADR-112, #894).

:func:`certificates_of` is what the document panel and the agent read: what the CV
prints and why, what it leaves out. Three acts, on both doors, none of them a model's:

* :func:`add` pins the certificate on the application (ADR-077, so the next version keeps
  it) and prints it in this CV.
* :func:`take_back` restores the state before that.
* :func:`name_in_document_language` records the person's wording for the document's
  language in the profile (ADR-110) and prints it here.

After an act the CV is measured at once and audited again, so the page count and the open
points are those of the CV as it now stands.
"""
from __future__ import annotations

import copy
import logging
import uuid
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from applire.models.cv import CVGenerationStatus, GeneratedCV
from applire.models.profile import MasterProfile
from applire.schemas.cv import TailoredCertification
from applire.schemas.cv_certificates import CertificateInCV, CertificateLeftOut, CVCertificatesResponse
from applire.services.certificate_choice import KEEP_AT_LEAST, listable, pinned_certificate_ids
from applire.services.owner_resolution import resolve_owner

logger = logging.getLogger(__name__)

MAX_NAME = 200


class CertificateConflict(ValueError):
    """The act does not fit the CV or the pin list as they stand (409). ``code`` is stable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _fold(text: Any) -> str:
    from applire.services.profile.reconcile.aliases import norm

    return norm(text)


def expired_since(cert: dict[str, Any], today: date | None = None) -> str | None:
    """The recorded expiry date when it has passed, else None (also for one nobody can
    read). A month counts to its last day, a year to 31 December."""
    from applire.schemas.profile import normalise_partial_date
    from applire.services.allowance import _today_local
    from applire.services.skill_enrichment import _parse_partial_date_end

    expiry = normalise_partial_date(cert.get("expiry_date"))
    if expiry is None:
        return None
    return expiry if (today or _today_local()) >= _parse_partial_date_end(expiry) else None


def _match(entry: dict[str, Any], certs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The profile certificate a printed entry is: by id, else (a CV made before the id)
    the ONE certificate that records the printed name."""
    from applire.services.profile.names import is_recorded_name

    cid = entry.get("id")
    if cid:
        return next((c for c in certs if str(c.get("id")) == cid), None)
    hits = [
        c for c in certs
        if _fold(c.get("name")) == _fold(entry.get("name")) or is_recorded_name(c, "name", entry.get("name"))
    ]
    return hits[0] if len(hits) == 1 else None


def _wording(cert: dict[str, Any], language: str) -> str:
    from applire.services.profile.names import recorded

    return recorded(cert, "name").get(language) or str(cert.get("name") or "")


def _certs(profile_json: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in profile_json.get("certifications") or [] if isinstance(c, dict)]


def _printed(record: GeneratedCV) -> list[tuple[dict[str, Any], dict[str, Any] | None]]:
    """``(entry as generated, entry as printed)`` by position; the second is None when
    the person took the entry off this CV in the section editor."""
    from applire.services.cv_section_editor import parse_entry_line

    out = []
    for i, entry in enumerate((record.tailored_data or {}).get("certifications") or []):
        line = (record.section_overrides or {}).get(f"certification::{i}")
        fields = parse_entry_line("certification", line) if line is not None else {}
        out.append((entry, None if fields is None else {**entry, **fields}))
    return out


def _identity(
    entry: dict[str, Any], shown: dict[str, Any] | None, certs: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, str | None, bool]:
    """``(profile certificate, id, typed over)`` of a printed entry. An edit that leaves no
    recorded name of the certificate makes the line the person's own: it is then the
    profile certificate with the typed name, or none."""
    from applire.services.profile.names import is_recorded_name

    cert = _match(entry, certs)
    name = (shown or entry).get("name")
    if _fold(name) != _fold(entry.get("name")) and not (
        cert and (_fold(name) == _fold(cert.get("name")) or is_recorded_name(cert, "name", name))
    ):
        typed = _match({"name": name}, certs)
        return typed, str(typed["id"]) if typed and typed.get("id") else None, True
    return cert, str((cert or entry).get("id") or "") or None, False


def _position(record: GeneratedCV, certs: list[dict[str, Any]], certificate_id: str) -> int | None:
    for i, (entry, shown) in enumerate(_printed(record)):
        if _identity(entry, shown, certs)[1] == certificate_id:
            return i
    return None


def _reason(choice: dict[str, Any], cid: str | None, pinned: bool) -> str | None:
    row = (choice.get("rows") or {}).get(cid or "") or {}
    if row.get("verdict") == "asked":
        return "asked" if row.get("posting") else "fits"
    if row.get("verdict") == "fits" or cid in (choice.get("backing") or []):
        return "fits"
    # The newest fill up to three; more than that were not kept for being new.
    if row.get("verdict") == "other" and len(choice.get("kept") or []) == KEEP_AT_LEAST and not pinned:
        return "newest"
    return None


def _view(record: GeneratedCV, profile_json: dict[str, Any], pins: list[Any], language: str) -> CVCertificatesResponse:
    from applire.services.profile.names import recorded

    stored_choice = record.certificate_choice
    choice: dict[str, Any] = stored_choice if isinstance(stored_choice, dict) else {}
    rows, added, kept = choice.get("rows") or {}, choice.get("added") or {}, choice.get("kept")
    pinned = set(pinned_certificate_ids(pins))
    certs = _certs(profile_json)
    in_cv: list[CertificateInCV] = []
    printed_ids: set[str] = set()
    taken_off: set[str] = set()
    for entry, shown in _printed(record):
        cert, cid, typed_over = _identity(entry, shown, certs)
        if typed_over:
            taken_off.add(str((_match(entry, certs) or entry).get("id") or ""))
        if shown is None:
            taken_off.add(cid or "")
            continue
        printed_ids.add(cid or "")
        deleted = cert is None and cid is not None
        is_pinned = cid in pinned and not deleted
        stored = str(cert.get("name") or "") if cert else ""
        own_name = _fold(shown.get("name")) == _fold(stored)
        in_cv.append(CertificateInCV(
            certificate_id=cid, name=shown.get("name") or "", date=shown.get("date_obtained") or None,
            profile_name=None if own_name or not stored else stored,
            reason=None if deleted or typed_over else _reason(choice, cid, is_pinned), pinned=is_pinned,
            pinned_before=is_pinned and cid not in added, can_undo=is_pinned or cid in added,
            expired=expired_since(cert) if cert else None, deleted_from_profile=deleted,
            missing_wording="en" if (
                language == "en" and cert is not None and own_name and "en" not in recorded(cert, "name")
                and (rows.get(cid or "") or {}).get("language") == "de"
            ) else None,
        ))
    left_out = []
    for c in listable(profile_json, (record.tailored_data or {}).get("education") or []):
        cid = str(c["id"])
        if cid in printed_ids:
            continue
        chosen = cid in rows and (kept is None or cid in kept)
        left_out.append(CertificateLeftOut(
            certificate_id=cid, name=_wording(c, language), date=c.get("date_obtained") or None,
            why="by_you" if cid in taken_off else "length" if chosen else None, expired=expired_since(c),
        ))
    if not choice or choice.get("older"):
        state = "unknown"
    elif not choice.get("judged"):
        state = "not_judged"
    else:
        state = "all" if kept is None else "chosen"
    return CVCertificatesResponse(
        cv_id=record.id, document_language=language, state=state, shown=len(in_cv),
        total=len(in_cv) + len(left_out), in_cv=in_cv, left_out=left_out,
    )


async def _load(cv_id: uuid.UUID, db: AsyncSession, owner: uuid.UUID):
    from applire.services.application import get_application_for_job
    from applire.services.cv_section_editor import _load_cv, _render_language
    from applire.services.fact_pins import load_pins

    record = await _load_cv(cv_id, db, owner)
    if record.status != CVGenerationStatus.ready.value:
        raise CertificateConflict("cv_not_ready", "This CV is not ready yet.")
    profile = await db.get(MasterProfile, record.profile_id)
    app = await get_application_for_job(record.job_analysis_id, owner, db)
    language = ((await _render_language(record, db, owner)) or "de")[:2]
    return record, (profile.profile_json if profile else None) or {}, app, load_pins(app) if app else [], language


async def _view_of(cv_id: uuid.UUID, db: AsyncSession, owner: uuid.UUID) -> CVCertificatesResponse:
    record, profile_json, _app, pins, language = await _load(cv_id, db, owner)
    return _view(record, profile_json, pins, language)


async def certificates_of(
    cv_id: uuid.UUID, db: AsyncSession, *, user_id: uuid.UUID | None = None
) -> CVCertificatesResponse:

    return await _view_of(cv_id, db, resolve_owner(user_id, site="certificate_panel.certificates_of"))


# ── the content of this CV ───────────────────────────────────────────────────


def _set_certifications(record: GeneratedCV, entries: list[dict[str, Any]], overrides: dict[str, str]) -> None:
    """New certificates on the CV: data, the section editor's snapshot and its edits in
    one step. Every other section keeps its ids and texts."""
    from applire.services.cv_section_editor import entry_line

    record.tailored_data = {**(record.tailored_data or {}), "certifications": entries}
    if record.content_snapshot is not None:
        record.content_snapshot = {
            **record.content_snapshot, "certifications": [entry_line("certification", e) for e in entries]
        }
    record.section_overrides = overrides or None


def _overrides_without(overrides: dict[str, str] | None, position: int) -> dict[str, str]:
    """The person's edits after entry ``position`` left the list: an edit of a later
    certificate moves up with it."""
    out: dict[str, str] = {}
    for key, value in (overrides or {}).items():
        kind, _sep, idx = key.partition("::")
        if kind == "certification" and idx.isdigit():
            n = int(idx)
            if n == position:
                continue
            key = f"certification::{n - 1 if n > position else n}"
        out[key] = value
    return out


def _note_added(record: GeneratedCV, certificate_id: str, how: str | None) -> None:
    """What the person added on this CV, and how, so it can be taken back. On a CV made
    before the selection the record holds only that (``older``)."""
    choice = dict(record.certificate_choice or {"older": True})
    added = {k: v for k, v in (choice.get("added") or {}).items() if k != certificate_id}
    if how is not None:
        added[certificate_id] = how
    choice["added"] = added
    record.certificate_choice = None if choice.get("older") and not added else choice


async def _settle(record: GeneratedCV, db: AsyncSession, background_tasks: Any, owner: uuid.UUID) -> None:
    """Commit the new content as awaiting its audit, measure it now, audit it."""
    from applire.services.audit_state import mark_pending
    from applire.services.cv import _measure_current, _update_ats_report, _update_ats_report_by_id

    mark_pending(record)
    await db.commit()
    await db.refresh(record)
    measured = await _measure_current(record, db)
    if measured is not None and record.page_overflow:
        record.page_overflow = {**record.page_overflow, "actual": measured.page_count}
        await db.commit()
        await db.refresh(record)
    if background_tasks is not None:
        background_tasks.add_task(_update_ats_report_by_id, record.id, user_id=owner)
    else:
        await _update_ats_report(record, db, measured=measured)


async def add(
    cv_id: uuid.UUID, certificate_id: str, db: AsyncSession, *,
    user_id: uuid.UUID | None = None, background_tasks: Any = None,
) -> CVCertificatesResponse:
    """"Aufnehmen". ``LookupError`` = no such CV or certificate; repeating it changes nothing."""
    from applire.services.fact_pins import set_certificate_pin
    from applire.services.review_state import document_lock

    owner = resolve_owner(user_id, site="certificate_panel.add")
    async with document_lock("cv", cv_id):
        record, profile_json, app, pins, language = await _load(cv_id, db, owner)
        cert = next(
            (c for c in listable(profile_json, (record.tailored_data or {}).get("education") or [])
             if str(c["id"]) == certificate_id), None,
        )
        if cert is None:
            raise LookupError(f"No certificate {certificate_id} that this CV can print")
        was_pinned = certificate_id in pinned_certificate_ids(pins)
        at = _position(record, _certs(profile_json), certificate_id)
        overrides = dict(record.section_overrides or {})
        entries = copy.deepcopy((record.tailored_data or {}).get("certifications") or [])
        how: str | None = None
        if at is None:
            wording, stored = _wording(cert, language), str(cert["name"])
            entries.append(TailoredCertification.model_validate({
                **cert, "name": wording, "profile_name": stored if wording != stored else None,
            }).model_dump())
            how = "entry"
        elif _printed(record)[at][1] is None:
            overrides.pop(f"certification::{at}")  # the person had taken it off this CV
            how = "restored"
        elif not was_pinned:
            how = "pin"  # already printed: only the pin is new
        if how is None:
            return _view(record, profile_json, pins, language)
        if app is not None and not was_pinned:
            try:
                set_certificate_pin(app, certificate_id, str(cert["name"]))
            except ValueError as exc:
                raise CertificateConflict("pin_limit", str(exc)) from exc
        if how != "pin":
            _set_certifications(record, entries, overrides)
        _note_added(record, certificate_id, how)
        logger.info("CERTIFICATE_ADDED cv_id=%s how=%s", record.id, how)
        await _settle(record, db, background_tasks, owner)
        return await _view_of(cv_id, db, owner)


async def take_back(
    cv_id: uuid.UUID, certificate_id: str, db: AsyncSession, *,
    user_id: uuid.UUID | None = None, background_tasks: Any = None,
) -> CVCertificatesResponse:
    """"Rückgängig machen": the pin goes, and what :func:`add` changed on this CV is
    changed back. A certificate that stood here before stays; without its pin the next
    version decides anew."""
    from applire.services.fact_pins import drop_certificate_pin
    from applire.services.review_state import document_lock

    owner = resolve_owner(user_id, site="certificate_panel.take_back")
    async with document_lock("cv", cv_id):
        record, profile_json, app, pins, language = await _load(cv_id, db, owner)
        how = ((record.certificate_choice or {}).get("added") or {}).get(certificate_id)
        dropped = app is not None and drop_certificate_pin(app, certificate_id)
        if not dropped and how is None:
            return _view(record, profile_json, pins, language)
        at = _position(record, _certs(profile_json), certificate_id)
        if how == "entry" and at is not None:
            entries = copy.deepcopy(record.tailored_data["certifications"])
            del entries[at]
            _set_certifications(record, entries, _overrides_without(record.section_overrides, at))
        elif how == "restored" and at is not None:
            record.section_overrides = {**(record.section_overrides or {}), f"certification::{at}": ""}
        _note_added(record, certificate_id, None)
        logger.info("CERTIFICATE_TAKEN_BACK cv_id=%s how=%s", record.id, how or "pin")
        await _settle(record, db, background_tasks, owner)
        return await _view_of(cv_id, db, owner)


async def name_in_document_language(
    cv_id: uuid.UUID, certificate_id: str, name: str, db: AsyncSession, *,
    user_id: uuid.UUID | None = None, background_tasks: Any = None,
) -> CVCertificatesResponse:
    """The person's wording for this document's language: to the profile, then to this CV.

    ``ValueError`` for an empty or overlong name; ``ImportInProgressError`` while an
    import holds the profile (nothing is written)."""
    from applire.services.cv_section_editor import ENTRY_SEP
    from applire.services.profile import patch_profile_section
    from applire.services.profile.names import KEY
    from applire.services.review_state import document_lock

    wording = " ".join((name or "").split())
    if not wording or len(wording) > MAX_NAME:
        raise ValueError(f"The name must have 1 to {MAX_NAME} characters.")
    owner = resolve_owner(user_id, site="certificate_panel.name_in_document_language")
    async with document_lock("cv", cv_id):
        record, profile_json, _app, _pins, language = await _load(cv_id, db, owner)
        certs = copy.deepcopy(_certs(profile_json))
        cert = next((c for c in certs if str(c.get("id")) == certificate_id), None)
        if cert is None:
            raise LookupError(f"No certificate {certificate_id} in the profile")
        at = _position(record, certs, certificate_id)
        stored, previous = str(cert.get("name") or ""), _wording(cert, language)
        by_field = dict(cert.get(KEY) or {})
        by_field["name"] = {**(by_field.get("name") or {}), language: wording}
        cert[KEY] = by_field
        await patch_profile_section(
            "certifications", certs, db, source="manual_edit", source_session_id=str(cv_id),
            user_id=owner, document_kind="cv", document_id=str(cv_id),
        )
        await db.refresh(record)
        if at is not None:
            entries = copy.deepcopy(record.tailored_data["certifications"])
            entries[at] = TailoredCertification.model_validate({
                **entries[at], "id": certificate_id, "name": wording,
                "profile_name": stored if wording != stored else None,
            }).model_dump()
            overrides = dict(record.section_overrides or {})
            head, sep, rest = (overrides.get(f"certification::{at}") or "").partition(ENTRY_SEP)
            if head and _fold(head) == _fold(previous):  # an edit of date or issuer only
                overrides[f"certification::{at}"] = wording + sep + rest
            _set_certifications(record, entries, overrides)
            await _settle(record, db, background_tasks, owner)
        return await _view_of(cv_id, db, owner)
