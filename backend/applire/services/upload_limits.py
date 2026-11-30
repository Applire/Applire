# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an upload may expand to (MD-SG6).

An uploaded file is capped at the door (10 MB); these bounds cover what the
readers then unpack or render from it:

* a ZIP-based upload (a LinkedIn export, a Word CV) by the sum of the sizes its
  members declare — ``zipfile`` never reads a member past its declared size, so
  the declared sum bounds what any reader can unpack;
* a scanned PDF by the number of pages sent to OCR and the pixels of each
  rendered page (a page larger than the bound is rendered at a lower dpi).

A refused upload raises :class:`UploadTooLarge`, a ``ValueError``: the import
door answers with its existing ``invalid_document`` code and copy.
"""

from __future__ import annotations

import io
import zipfile

#: The most a ZIP-based upload may unpack to, all members together.
MAX_UNPACKED_BYTES = 200 * 1024 * 1024
#: The most members a ZIP-based upload may hold.
MAX_MEMBERS = 5_000
#: The most pages of a scanned PDF sent to OCR (a CV has 1 to 4).
OCR_MAX_PAGES = 20
#: The most pixels one page is rendered to for OCR (A4 at 200 dpi is 3.9 million).
OCR_MAX_PIXELS = 25_000_000
#: The resolution a page is rendered at for OCR when it fits the pixel bound.
OCR_DPI = 200
#: Below this resolution OCR reads nothing useful: a page that needs a lower one
#: to fit the pixel bound (larger than about 100 x 100 inches) is refused.
OCR_MIN_DPI = 50


class UploadTooLarge(ValueError):
    """The upload would expand past one of the bounds above."""


def check_zip(archive: zipfile.ZipFile) -> None:
    """Refuse an archive whose members declare more than the bounds allow."""
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise UploadTooLarge(f"the archive holds more than {MAX_MEMBERS} files")
    if sum(info.file_size for info in infos) > MAX_UNPACKED_BYTES:
        raise UploadTooLarge(f"the archive unpacks to more than {MAX_UNPACKED_BYTES} bytes")


def check_zip_bytes(data: bytes) -> None:
    """:func:`check_zip` on raw bytes; a file that is no ZIP is left to its reader."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return
    with archive:
        check_zip(archive)


def check_ocr_pages(count: int) -> None:
    """Refuse a scan with more pages than OCR reads."""
    if count > OCR_MAX_PAGES:
        raise UploadTooLarge(f"the scan has more than {OCR_MAX_PAGES} pages")


def ocr_dpi(width_pt: float, height_pt: float) -> int:
    """The dpi a page of ``width_pt`` x ``height_pt`` points is rendered at:
    ``OCR_DPI``, lowered so the image stays within ``OCR_MAX_PIXELS`` (rounding
    the dpi down keeps it inside; the renderer adds at most one pixel per side).
    A page that would need less than ``OCR_MIN_DPI`` is refused."""
    inches = max(width_pt, 1.0) / 72 * max(height_pt, 1.0) / 72
    dpi = min(OCR_DPI, int((OCR_MAX_PIXELS / inches) ** 0.5))
    if dpi < OCR_MIN_DPI:
        raise UploadTooLarge("a page of the scan is too large to read")
    return dpi
