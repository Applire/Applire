# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An upload is bounded in what it may expand to (MD-SG6).

Three readers unpack or render what a person uploads: the LinkedIn export
(a ZIP of CSV files), a Word CV (a ZIP of XML parts) and a scanned PDF (each
page rendered to an image for OCR). Each is checked before it unpacks or
renders: a ZIP by the sizes its members declare (``zipfile`` never reads past
a member's declared size), a scan by its page count and each page's pixel
count. A refused upload is a ``ValueError``, so the import door answers with
its existing ``invalid_document`` code and copy.

Bounds against the synthetic fixtures (measured 2026-11-30): 22 fixture PDFs,
at most 4 pages, the largest page 3.9 megapixels at the OCR's 200 dpi; the
ZIP bound is 200 MB unpacked against the 10 MB upload cap.
"""

from __future__ import annotations

import asyncio
import io
import zipfile

import pytest

from applire.services import cv_parser, upload_limits
from applire.services.linkedin import parse_linkedin_zip
from applire.services.office_export.extract import extract_docx_text


def _zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _docx(extra: bytes = b"") -> bytes:
    from docx import Document

    doc = Document()
    doc.add_paragraph("Anna Beispiel, Ingenieurin")
    buf = io.BytesIO()
    doc.save(buf)
    if not extra:
        return buf.getvalue()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as src, zipfile.ZipFile(
        out, "w", compression=zipfile.ZIP_DEFLATED
    ) as dst:
        for info in src.infolist():
            dst.writestr(info, src.read(info))
        dst.writestr("word/media/filler.bin", extra)
    return out.getvalue()


@pytest.fixture
def small_bound(monkeypatch):
    monkeypatch.setattr(upload_limits, "MAX_UNPACKED_BYTES", 1_000_000)


PROFILE = b"First Name,Last Name,Headline\nAnna,Beispiel,Ingenieurin\n"


# --- the LinkedIn export ------------------------------------------------------


def test_a_linkedin_export_within_the_bound_is_read(small_bound):
    assert "Anna Beispiel" in parse_linkedin_zip(_zip({"Profile.csv": PROFILE}))


def test_a_linkedin_export_that_unpacks_past_the_bound_is_refused_unread(small_bound):
    bomb = _zip({"Profile.csv": PROFILE, "Positions.csv": b"a" * 2_000_000})
    assert len(bomb) < 100_000
    with pytest.raises(ValueError):
        parse_linkedin_zip(bomb)


def test_a_linkedin_export_with_more_files_than_the_bound_is_refused(monkeypatch):
    monkeypatch.setattr(upload_limits, "MAX_MEMBERS", 3)
    many = _zip({"Profile.csv": PROFILE, **{f"extra/{i}.csv": b"x" for i in range(3)}})
    with pytest.raises(ValueError):
        parse_linkedin_zip(many)


# --- a Word CV -----------------------------------------------------------------


def test_a_word_cv_within_the_bound_is_read(small_bound):
    assert "Anna Beispiel" in extract_docx_text(_docx())
    assert "Anna Beispiel" in cv_parser.extract_text_from_docx(_docx())


def test_a_word_cv_that_unpacks_past_the_bound_is_refused_unread(small_bound):
    bomb = _docx(extra=b"\0" * 2_000_000)
    assert len(bomb) < 100_000
    with pytest.raises(ValueError):
        extract_docx_text(bomb)
    with pytest.raises(ValueError):
        cv_parser.extract_text_from_docx(bomb)


# --- a scanned PDF ---------------------------------------------------------------


class _Reader:
    """An OCR double that records the size of every page image it is handed."""

    def __init__(self) -> None:
        self.pixels: list[int] = []

    async def extract(self, image: bytes, content_type: str) -> str:
        import fitz

        pix = fitz.Pixmap(image)
        self.pixels.append(pix.width * pix.height)
        return "Seite"


def _scan(pages: int, width: float = 595, height: float = 842) -> bytes:
    import fitz

    doc = fitz.open()
    for _ in range(pages):
        doc.new_page(width=width, height=height)
    return doc.tobytes()


def test_a_scan_within_the_page_bound_is_read_page_by_page():
    reader = _Reader()
    text = asyncio.run(cv_parser._ocr_pdf(_scan(3), reader))
    assert text.count("Seite") == 3 and len(reader.pixels) == 3


def test_a_scan_with_more_pages_than_the_bound_is_refused_before_any_page_is_read(monkeypatch):
    monkeypatch.setattr(upload_limits, "OCR_MAX_PAGES", 5)
    reader = _Reader()
    with pytest.raises(ValueError):
        asyncio.run(cv_parser._ocr_pdf(_scan(6), reader))
    assert reader.pixels == []


def test_an_a4_page_is_read_at_200_dpi_and_a_huge_page_within_the_pixel_bound():
    reader = _Reader()
    asyncio.run(cv_parser._ocr_pdf(_scan(1), reader))
    asyncio.run(cv_parser._ocr_pdf(_scan(1, width=2000, height=2000), reader))
    a4, huge = reader.pixels
    import fitz

    at_200 = fitz.open(stream=_scan(1), filetype="pdf")[0].get_pixmap(dpi=200)
    assert a4 == at_200.width * at_200.height  # 200 dpi, unchanged
    assert huge <= upload_limits.OCR_MAX_PIXELS


def test_a_refused_upload_takes_the_existing_invalid_document_answer():
    from applire.services.profile.import_jobs import classify_import_error

    assert classify_import_error(upload_limits.UploadTooLarge("x")) == "invalid_document"


def test_a_page_that_would_need_less_than_the_lowest_resolution_is_refused():
    side = 72 * (upload_limits.OCR_MAX_PIXELS ** 0.5) / upload_limits.OCR_MIN_DPI  # 7200 pt
    assert upload_limits.ocr_dpi(side, side) == upload_limits.OCR_MIN_DPI
    with pytest.raises(ValueError):
        upload_limits.ocr_dpi(side + 100, side + 100)
    with pytest.raises(ValueError):
        upload_limits.ocr_dpi(75e9, 75e9)  # what a MediaBox with a UserUnit can report


def test_a_scan_with_one_page_too_large_is_refused_before_any_page_is_read():
    import fitz

    doc = fitz.open()
    doc.new_page(width=595, height=842)
    doc.new_page(width=1_000_000, height=1_000_000)
    reader = _Reader()
    with pytest.raises(ValueError):
        asyncio.run(cv_parser._ocr_pdf(doc.tobytes(), reader))
    assert reader.pixels == []
