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

"""The direct ``python-docx`` CV writer (ADR-079, E057, US296).

``render_cv_docx`` is a **pure function**: no DB, no storage, no network —
``TailoredCVData`` plus a resolved accent colour and (optionally) resolved
photo bytes go in, ``.docx`` bytes come out. The caller (``services.cv``)
does all I/O before calling it, mirroring how ``get_cv_pdf`` composes
``get_cv_html`` — the export is rendered on demand from ``tailored_data`` and
no bytes are persisted (ADR-079 clause 8).

No HTML, no template engine, no subprocess anywhere in this module (ADR-079
clause 2): the section content is composed directly with the ``_common``
paragraph helpers.

**Section coverage is schema-driven, not a hand-written call sequence** —
at TWO levels:

1. ``render_cv_docx`` iterates ``TailoredCVData.model_fields`` and dispatches
   each TOP-LEVEL field to a registered renderer in ``_SECTION_RENDERERS``; a
   field with no registered renderer raises rather than being silently
   skipped.
2. ``_iter_leaf_paths`` walks the FULL nested field tree (into
   ``TailoredWorkEntry``, ``TailoredProjectEntry``, etc.), and
   ``test_every_tailored_cv_leaf_field_is_accounted_for`` requires every leaf
   to be in ``_RENDERED_LEAVES`` or ``_NOT_RENDERED_LEAVES`` (with a written
   reason). (1) alone is not enough: it is blind to fields nested inside a
   section's item model — ``work_history[].team_size`` /
   ``budget_managed`` / ``industry_context`` shipped unrendered past a green
   (1)-only suite for exactly that reason (all seven PDF templates render
   them; the .docx silently didn't — an undetected PDF/.docx content
   differential, against ADR-079's own premise that the export carries the
   same content set as the PDF). (2) is the SF-PROFILE.8 lesson applied here:
   the gate must cover the row's shape, not the fix's.
"""

import io
from typing import Callable

from docx.document import Document as DocxDocument
from docx.shared import Cm, RGBColor

from applire.schemas.cv import (
    TailoredCVData,
    TailoredCertification,
    TailoredEducationEntry,
    TailoredLanguage,
    TailoredProjectEntry,
    TailoredWorkEntry,
)
from applire.services.office_export._common import (
    _iter_leaf_paths,
    add_bullet,
    add_heading,
    add_paragraph,
    hex_to_rgb_color,
    new_document,
)
import logging

from applire.templates.filters import education_title, month_year, period, role_facts
from applire.templates.labels import cv_labels

logger = logging.getLogger(__name__)

PHOTO_WIDTH = Cm(3.2)
# #359: a handwritten signature at roughly its real width on paper. Narrower
# than the photo on purpose — a signature scaled to a portrait's width reads as
# a logo, and the letter templates use the same ~5 cm figure.
SIGNATURE_WIDTH = Cm(5.0)

_DASH = " – "  # en dash, date ranges
_JOIN = " — "  # em dash, e.g. "Company — Role"


# ---------------------------------------------------------------------------
# `_iter_leaf_paths` (the nested-field schema walker behind the coverage
# guard below) moved to `_common.py` in E057 task 1.4 (US297, ADR-066) once
# the letter writer needed the identical walk over `LetterData` — it was
# already document-kind agnostic, so this is a pure relocation. Imported
# above; re-used here unchanged.
# ---------------------------------------------------------------------------


def _has_text(*values: str | None) -> bool:
    """True if at least one of `values` is non-blank after stripping."""
    return any(v and v.strip() for v in values)


def _join_nonblank(parts: list[str | None], sep: str = _JOIN) -> str:
    return sep.join(p.strip() for p in parts if p and p.strip())


def _format_date_range(entry, labels: dict, kind: str = "work") -> str:
    """The entry's date range through THE producer every CV template uses
    (``templates.filters.period``, D-14 / ADR-062 clause 1): '01/2020 –
    06/2022', '07/2022 – heute' only when the role is current (or unstated),
    the start date alone when ``is_current`` is False and no end date is
    known, '' when there is no date at all.

    One display rule, not two (ADR-066): the export once emitted the storage
    format (``2017-04``) while the PDF showed ``04/2017`` — SF-EXPORT.2."""
    p = period(entry, labels["present"], kind)
    return f"{p['start']}{_DASH if p['dash'] else ''}{p['end']}"


def _role_facts_line(entry: TailoredWorkEntry, labels: dict, lang: str) -> str:
    """The per-role fact line — THE same producer the PDF templates use
    (``templates.filters.role_facts``, founder ruling P-1): numbers only
    (team size and/or a budget with a digit), no labels, never the industry;
    ``""`` when there is no number, and the caller then adds no paragraph."""
    return role_facts(entry, lang)


def _project_has_content(project: TailoredProjectEntry) -> bool:
    return _has_text(project.name) or any(_has_text(b) for b in project.bullets)


def _work_entry_has_content(entry: TailoredWorkEntry) -> bool:
    if _has_text(entry.company, entry.role, entry.start_date, entry.end_date):
        return True
    # The fact line counts as content exactly when it renders (P-1): a team size
    # of 0, a unit-less budget or an industry alone render nothing.
    if role_facts(entry, "de"):
        return True
    if any(_has_text(b) for b in entry.bullets):
        return True
    return any(_project_has_content(p) for p in entry.projects)


def _education_has_content(entry: TailoredEducationEntry) -> bool:
    return _has_text(
        entry.institution, entry.degree, entry.field, entry.start_date, entry.end_date, *entry.bullets
    )


def _language_has_content(entry: TailoredLanguage) -> bool:
    return _has_text(entry.language, entry.level)


def _certification_has_content(cert: TailoredCertification) -> bool:
    return _has_text(cert.name, cert.issuing_organization, cert.date_obtained, cert.expiry_date)


def _render_project(document: DocxDocument, project: TailoredProjectEntry) -> None:
    add_paragraph(document, project.name, bold=True)
    for bullet in project.bullets:
        add_bullet(document, bullet)


# ---------------------------------------------------------------------------
# Section renderers — one per TailoredCVData field. Every renderer takes the
# same five arguments so the dispatch loop below stays uniform; renderers
# that don't need `photo_bytes` simply ignore it.
# ---------------------------------------------------------------------------


def _render_contact(document, tailored, labels, color, photo_bytes, lang) -> None:
    contact = tailored.contact
    if photo_bytes:
        try:
            document.add_picture(io.BytesIO(photo_bytes), width=PHOTO_WIDTH)
        except Exception:
            # python-docx reads only bmp/gif/jpeg/png/tiff. `services/cv.py`'s
            # _PHOTO_MIME declares **webp** a supported stored-photo type, and
            # Chromium renders it natively on the PDF path — so a candidate
            # with a .webp photo got a correct PDF and an HTTP 500 on every
            # .docx download (routers/cv.py maps any raise to 500). Corrupt or
            # truncated bytes fail the same way. Degrade exactly as the PDF
            # path already does for a missing file: omit the photo, keep the
            # document. Never let an image cost the candidate their text.
            logger.warning("office export: photo omitted, unreadable by python-docx")
    add_heading(document, contact.name, 1, color)
    details = _join_nonblank(
        [contact.location, contact.phone, contact.email, contact.linkedin],
        sep="   |   ",
    )
    add_paragraph(document, details)


def _render_summary(document, tailored, labels, color, photo_bytes, lang) -> None:
    if not _has_text(tailored.summary):
        return
    add_heading(document, labels["summary"], 2, color)
    add_paragraph(document, tailored.summary)


def _render_work_history(document, tailored, labels, color, photo_bytes, lang) -> None:
    if not any(_work_entry_has_content(e) for e in tailored.work_history):
        return
    add_heading(document, labels["experience"], 2, color)
    for entry in tailored.work_history:
        if not _work_entry_has_content(entry):
            continue
        header = _join_nonblank([entry.company, entry.role])
        add_heading(document, header, 3, color)
        add_paragraph(document, _format_date_range(entry, labels), italic=True)
        facts = _role_facts_line(entry, labels, lang)
        if facts:
            add_paragraph(document, facts, italic=True)
        for bullet in entry.bullets:
            add_bullet(document, bullet)
        for project in entry.projects:
            _render_project(document, project)


def _render_skills(document, tailored, labels, color, photo_bytes, lang) -> None:
    if not any(_has_text(s) for s in tailored.skills):
        return
    add_heading(document, labels["skills"], 2, color)
    for skill in tailored.skills:
        add_bullet(document, skill)


def _render_education(document, tailored, labels, color, photo_bytes, lang) -> None:
    if not any(_education_has_content(e) for e in tailored.education):
        return
    add_heading(document, labels["education"], 2, color)
    for entry in tailored.education:
        if not _education_has_content(entry):
            continue
        # `education_title` dedupes a degree that already names its field —
        # "Industriemeister Metall" + field "Metall" renders once, not twice.
        # The filter exists because #548 shipped exactly that redundancy and a
        # blind reviewer flagged it on a real run; every CV template applies it
        # (`{{ edu.degree | education_title(edu.field) }}`), so the export must
        # too or it reintroduces a closed defect on a new surface.
        header = _join_nonblank([entry.institution, education_title(entry.degree, entry.field)])
        add_paragraph(document, header, bold=True)
        add_paragraph(document, _format_date_range(entry, labels, "education"), italic=True)
        for bullet in entry.bullets:
            add_bullet(document, bullet)


def _render_languages(document, tailored, labels, color, photo_bytes, lang) -> None:
    if not any(_language_has_content(e) for e in tailored.languages):
        return
    add_heading(document, labels["languages"], 2, color)
    for entry in tailored.languages:
        add_bullet(document, _join_nonblank([entry.language, entry.level]))


def _render_projects(document, tailored, labels, color, photo_bytes, lang) -> None:
    if not any(_project_has_content(p) for p in tailored.projects):
        return
    add_heading(document, labels["projects"], 2, color)
    for project in tailored.projects:
        _render_project(document, project)


def _render_certifications(document, tailored, labels, color, photo_bytes, lang) -> None:
    if not any(_certification_has_content(c) for c in tailored.certifications):
        return
    add_heading(document, labels["certifications"], 2, color)
    for cert in tailored.certifications:
        # Same shared filter as every other date on this document.
        dates = _join_nonblank(
            [month_year(cert.date_obtained), month_year(cert.expiry_date)], sep=_DASH
        )
        add_bullet(document, _join_nonblank([cert.name, cert.issuing_organization, dates]))


_SECTION_RENDERERS: dict[str, Callable] = {
    "contact": _render_contact,
    "summary": _render_summary,
    "work_history": _render_work_history,
    "skills": _render_skills,
    "education": _render_education,
    "languages": _render_languages,
    "projects": _render_projects,
    "certifications": _render_certifications,
}

# `show_photo` is a boolean modifier of `contact` (whether the caller-resolved
# photo is embedded there), never a section of its own — the caller already
# gates `photo_bytes` on `show_photo` before calling render_cv_docx.
_NON_SECTION_FIELDS: frozenset[str] = frozenset({"show_photo"})


# ---------------------------------------------------------------------------
# Nested-leaf coverage registries. Every leaf `_iter_leaf_paths` finds in
# TailoredCVData's full field tree must be in EXACTLY ONE of these two sets
# (test_every_tailored_cv_leaf_field_is_accounted_for enforces it) — a leaf
# in neither is a silent omission; "structural, not content" is a real
# category (e.g. `show_photo`) but it must be a WRITTEN decision, never an
# absence.
# ---------------------------------------------------------------------------

_RENDERED_LEAVES: frozenset[str] = frozenset({
    "contact.name",
    "contact.email",
    "contact.phone",
    "contact.location",
    "contact.linkedin",
    "summary",
    "work_history[].company",
    "work_history[].role",
    "work_history[].start_date",
    "work_history[].end_date",
    "work_history[].bullets",
    "work_history[].team_size",
    "work_history[].budget_managed",
    "work_history[].projects[].name",
    "work_history[].projects[].bullets",
    "skills",
    "education[].institution",
    "education[].degree",
    "education[].field",
    "education[].start_date",
    "education[].end_date",
    "education[].bullets",
    "languages[].language",
    "languages[].level",
    "projects[].name",
    "projects[].bullets",
    "certifications[].name",
    "certifications[].issuing_organization",
    "certifications[].date_obtained",
    "certifications[].expiry_date",
})

_NOT_RENDERED_LEAVES: dict[str, str] = {
    "work_history[].leadership_kind": (
        "Ruling Q-2 (Sorbet WP-Q1): a structural modifier, never printed as "
        "text — templates.filters.role_facts reads it to choose the phrase of "
        "the team-size line ('Fachliche Anleitung von …' / 'Disziplinarische "
        "Führung von …' / '… im Verantwortungsbereich'). Same producer as the "
        "PDF templates; the line itself is probed through team_size."
    ),
    "certifications[].id": "ADR-112: the certificate's address in the profile, never text.",
    "certifications[].profile_name": (
        "ADR-112: the name the profile stores when the CV prints another recorded "
        "wording; read by the document panel and the evidence checks only."
    ),
    "work_history[].is_current": (
        "D-14 (Hazelnut build 5): a structural modifier, never printed as "
        "text — templates.filters.period reads it to decide whether a missing "
        "end date renders as 'heute'/'Present' (current or unstated) or not at "
        "all (False: ended, end unknown). Same producer as the PDF templates."
    ),
    "work_history[].industry_context": (
        "Founder ruling P-1 (Hazelnut build 5): the industry line read as "
        "template-generated to a blind panel and is dropped from every CV "
        "template; the .docx follows the same producer (templates.filters."
        "role_facts), so PDF, preview and export carry the same content set."
    ),
    "contact.photo_url": (
        "Not read by this pure function at all: the caller "
        "(services.cv.get_cv_docx) resolves it via the existing "
        "_resolve_photo_data_uri storage lookup BEFORE calling "
        "render_cv_docx, and passes the result as the separate "
        "`photo_bytes` parameter. The photo IS embedded (_render_contact, "
        "when photo_bytes is truthy) — just never by this field directly."
    ),
    "work_history[].id": (
        "Internal correlation key carried from the source WorkEntry.id so "
        "services.cv._nest_projects can match a tailored entry back to its "
        "source (schemas/cv.py) — a plumbing id, never user-facing content "
        "on the candidate's own CV."
    ),
    "show_photo": (
        "A boolean modifier of contact.photo_url (whether the caller "
        "resolves and passes photo_bytes at all), not a content field of "
        "its own — consumed one layer up in services.cv.get_cv_docx, "
        "mirrored by _NON_SECTION_FIELDS above for the same reason."
    ),
}


def _render_signature_block(
    document: DocxDocument,
    signature_bytes: bytes | None,
    signature_place_date: str | None,
) -> None:
    """``Ort, Datum`` plus the signature image at the document tail (#359).

    Renders nothing when there is no signature — the CV default. The image
    failure is swallowed exactly as _render_contact swallows the photo's, and
    for the identical reason: python-docx reads only bmp/gif/jpeg/png/tiff,
    the stored set includes webp, and an image must never cost the candidate
    their text (that defect shipped once already, as an HTTP 500 on every
    .docx download for a webp photo).
    """
    if not signature_bytes:
        return
    if signature_place_date:
        add_paragraph(document, signature_place_date)
    try:
        document.add_picture(io.BytesIO(signature_bytes), width=SIGNATURE_WIDTH)
    except Exception:
        logger.warning("office export: signature omitted, unreadable by python-docx")


def _document_title(labels: dict, tailored: TailoredCVData) -> str:
    """``"Lebenslauf – Anna Bauer"`` / ``"Curriculum Vitae – Anna Bauer"``.

    Mirrors the ``<title>`` every CV template renders
    (``{{ labels.document_title }} – {{ cv.contact.name }}``) so the two
    delivered formats identify themselves identically. A blank name degrades to
    the bare document kind rather than a dangling dash.
    """
    name = (getattr(tailored.contact, "name", None) or "").strip()
    kind = labels["document_title"]
    return f"{kind} – {name}" if name else kind


def render_cv_docx(
    tailored: TailoredCVData,
    *,
    lang: str,
    accent_color: str,
    photo_bytes: bytes | None = None,
    signature_bytes: bytes | None = None,
    signature_place_date: str | None = None,
    digital_source_type: str | None = None,
) -> bytes:
    """Render `tailored` as a `.docx` file, returned as bytes.

    Pure function — no I/O. `photo_bytes` is the already-resolved photo (or
    None if absent/unreadable/not shown); the caller decides whether to
    resolve and pass it based on `tailored.show_photo`.

    `signature_bytes` / `signature_place_date` (#359) are the same shape as
    `photo_bytes`: already resolved by the caller, already gated on the user's
    `signature_in_cv` setting, and passed in rather than looked up here — this
    function stays pure. Both are None when the CV carries no signature, which
    is the DEFAULT for a Lebenslauf (founder default F-0).

    `digital_source_type` (ADR-085, ruling 14) is passed straight to the
    provenance seam in ``new_document``; ``None`` keeps the uniform default.
    A caller holding the ``GeneratedCV`` row derives it from ``record.origin``.
    """
    labels = cv_labels(lang)
    # Writer collector #601 / ADR-085 clause 5: the .docx carried no Title at
    # all while the PDF carried a language-correct one (PR #647 gave the seven
    # templates a `document_title` label). Same source, same shape.
    document = new_document(
        title=_document_title(labels, tailored),
        digital_source_type=digital_source_type,
    )
    color: RGBColor = hex_to_rgb_color(accent_color)

    for field_name in TailoredCVData.model_fields:
        if field_name in _NON_SECTION_FIELDS:
            continue
        renderer = _SECTION_RENDERERS.get(field_name)
        if renderer is None:
            raise RuntimeError(
                f"office_export.cv_docx: TailoredCVData field {field_name!r} has no "
                "registered renderer in _SECTION_RENDERERS — a schema field would "
                "silently go unexported from the .docx writer."
            )
        renderer(document, tailored, labels, color, photo_bytes, lang)

    # #359: the DACH convention puts `Ort, Datum` and the signature at the very
    # END of the Lebenslauf, after every section — so this is rendered outside
    # the field-dispatch loop rather than as a section renderer. It is document
    # chrome, not a TailoredCVData field, which is also why it is absent from
    # _RENDERED_LEAVES (there is no schema leaf to cover).
    _render_signature_block(document, signature_bytes, signature_place_date)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
