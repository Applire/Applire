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

"""Playwright PDF renderer for cover letters.

Separated from cover_letter.py to keep the main service file testable
without a Playwright dependency.
"""
import uuid
from typing import Any

from playwright.async_api import async_playwright
from sqlalchemy import select

from applire.db.session import AsyncSessionLocal
from applire.models.cover_letter import CoverLetterStatus, GeneratedCoverLetter
from applire.services.bounded_chromium import render_in_page
from applire.services.cover_letter import get_cover_letter_html
from applire.services.pdf_provenance import (
    current_provenance,
    digital_source_type_for_origin,
    render_marked_pdf,
)


async def render_pdf(
    cl_id: uuid.UUID, allow_unready: bool = False, *, user_id: uuid.UUID | None = None
) -> bytes:
    """Render the cover letter to PDF using Playwright. Returns raw PDF bytes.

    ``allow_unready`` (E037 PQ #2): the generation path renders the smoke PDF while the
    letter is still 'generating' — the ATS audit must complete BEFORE status flips to
    'ready' so "ready implies report available". Pass-through to the HTML renderer's
    status guard. Default False keeps the public download path ready-only.

    ADR-085 / founder ruling 14 (2026-09-05): the row's ``origin`` (ADR-054,
    ``"agent"`` for a BYOI verbatim render through ``render_agent_letter``)
    decides the mark's ``DigitalSourceType`` — Applire only rendered that
    content and cannot attest its authorship. Read here, at the ONE letter PDF
    seam, so the pre-audit render inside the agent door and every later download
    of the same row agree.

    ADR-092 cl. 14 (Strawberry W2, 3c catch-all): opens its own session, so it
    names its user — explicit ``user_id``, else the user owner context (ruling
    3d-1, counted) — and reads the letter owner-keyed.
    """
    from applire.services.owner_resolution import resolve_user_id

    owner = resolve_user_id(user_id, "cover_letter_pdf.render_pdf")
    async with AsyncSessionLocal() as db:
        html = await get_cover_letter_html(
            cl_id, db, require_ready=not allow_unready, user_id=owner
        )
        origin = await db.scalar(
            select(GeneratedCoverLetter.origin).where(
                GeneratedCoverLetter.id == cl_id, GeneratedCoverLetter.user_id == owner
            )
        )

    provenance = current_provenance(digital_source_type=digital_source_type_for_origin(origin))

    async def _render(page: Any) -> bytes:
        await page.set_content(html, wait_until="networkidle")
        # ADR-085: the AI-provenance mark is applied at this one seam (see
        # services/pdf_provenance.py — no module may call page.pdf() itself).
        return await render_marked_pdf(
            page,
            format="A4",
            margin={"top": "0", "bottom": "0", "left": "0", "right": "0"},
            print_background=True,
            provenance=provenance,
        )

    # GB-2b: the render and Playwright's stop each have a time limit.
    pdf_bytes = await render_in_page(async_playwright(), _render)
    return pdf_bytes
