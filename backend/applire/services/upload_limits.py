# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an upload may expand to (MD-SG6).

An uploaded file is capped at the door (10 MB); these bounds cover what the
readers then unpack or render from it. ``zipfile`` never reads a member past
the size it declares, so declared sizes bound what a reader can unpack.

* A Word CV: python-docx keeps every part of the archive in memory and parses
  each XML part, so the whole archive is bounded (50 MB unpacked), each part
  it parses as XML (5 MB; chosen by the content type the package declares, as
  the reader chooses it) and each member's compression ratio (200 to 1 above 1 MB).
* A LinkedIn export: only four CSV files are read, so each of those is bounded
  (5 MB, same ratio) and its row count (5,000);
  the members the reader never opens are never unpacked.
* Both: at most 5,000 members, no two of one name (also differing only in
  case), since a reader asking for a name gets the last of them.
* A scanned PDF: the number of pages sent to OCR and the pixels of each
  rendered page (a page larger than the bound is rendered at a lower dpi; one
  that would need less than 50 dpi is refused).

Measured on synthetic heavy files (2026-11-30): a four-page tabular Word CV
with a 1.8 MB photo unpacks to 2.8 MB in 18 members, its largest XML part is
0.44 MB, its highest member ratio 32 to 1; a LinkedIn export with 60 positions
of 2,000 characters each has a 0.15 MB Positions.csv. LinkedIn lists at most
100 skills.

A refused upload raises :class:`UploadTooLarge`, a ``ValueError``: the import
door answers with its existing ``invalid_document`` code and copy.
"""

from __future__ import annotations

import io
import posixpath
import zipfile

#: The most members a ZIP-based upload may hold.
MAX_MEMBERS = 5_000
#: The most a Word CV may unpack to, all parts together.
WORD_MAX_UNPACKED_BYTES = 50 * 1024 * 1024
#: The most one XML part of a Word CV may unpack to.
WORD_MAX_XML_PART_BYTES = 5 * 1024 * 1024
#: The most one CSV file of a LinkedIn export may unpack to.
LINKEDIN_MAX_CSV_BYTES = 5 * 1024 * 1024
#: The most rows one CSV file of a LinkedIn export may hold.
LINKEDIN_MAX_CSV_ROWS = 5_000
#: The highest compression ratio of a member larger than ``RATIO_FROM_BYTES``.
MAX_RATIO = 200
RATIO_FROM_BYTES = 1024 * 1024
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


def _check_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise UploadTooLarge(f"the archive holds more than {MAX_MEMBERS} files")
    # Two members of one name (also differing only in case): a reader asks for a
    # name and gets the last of them, so every name must mean one member.
    if len({info.filename.lower() for info in infos}) != len(infos):
        raise UploadTooLarge("the archive holds two files of one name")
    return infos


def _check_ratio(info: zipfile.ZipInfo) -> None:
    if info.file_size > RATIO_FROM_BYTES and info.file_size > MAX_RATIO * max(info.compress_size, 1):
        raise UploadTooLarge("a file in the archive is compressed beyond any real document")


_CONTENT_TYPES = "[Content_Types].xml"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


def _is_xml(content_type: str) -> bool:
    content_type = content_type.strip().lower()
    return content_type.endswith("+xml") or content_type in ("application/xml", "text/xml")


def _extension(name: str) -> str:
    """The extension as the Word reader takes it (``PackURI.ext``)."""
    raw = posixpath.splitext("/" + name)[1]
    return raw[1:].lower() if raw.startswith(".") else raw.lower()


def _xml_parts(archive: zipfile.ZipFile, infos: list[zipfile.ZipInfo]) -> list[zipfile.ZipInfo]:
    """The members the Word reader may parse as XML.

    The reader picks a part's parser by the content type the package declares
    for it: an ``Override`` for the part's name, else a ``Default`` for its
    extension, each read only from the content-types namespace, the last entry
    for a key winning. This check is stricter on purpose: a part is counted
    when ANY entry for its name or its extension says XML. The content-type
    list, the relationship parts and every ``.xml`` name are counted by name.
    """
    by_name = [
        i for i in infos
        if i.filename == _CONTENT_TYPES or i.filename.lower().endswith((".rels", ".xml"))
    ]
    try:
        listing = archive.getinfo(_CONTENT_TYPES)  # the same call the reader makes
    except KeyError:
        return by_name  # no package: the reader refuses it before parsing a part
    if listing.file_size > WORD_MAX_XML_PART_BYTES:
        raise UploadTooLarge("a part of the document is larger than the bound")
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    try:
        root = etree.fromstring(archive.read(listing), parser)
    except etree.XMLSyntaxError:
        return by_name  # unreadable list: the reader refuses the package
    xml_defaults: set[str] = set()
    xml_overrides: set[str] = set()
    for entry in root.findall(f"{{{_CT_NS}}}Default"):
        if _is_xml(entry.get("ContentType", "")):
            xml_defaults.add(entry.get("Extension", "").lower())
    for entry in root.findall(f"{{{_CT_NS}}}Override"):
        if _is_xml(entry.get("ContentType", "")):
            xml_overrides.add(entry.get("PartName", "").lstrip("/").lower())
    parsed = list(by_name)
    for info in infos:
        name = info.filename.lower()
        if (name in xml_overrides or _extension(name) in xml_defaults) and info not in parsed:
            parsed.append(info)
    return parsed


def check_word(archive: zipfile.ZipFile) -> None:
    """Refuse a Word archive whose parts declare more than the bounds allow."""
    infos = _check_members(archive)
    if sum(info.file_size for info in infos) > WORD_MAX_UNPACKED_BYTES:
        raise UploadTooLarge("the document unpacks to more than the bound")
    for info in infos:
        _check_ratio(info)
    for info in _xml_parts(archive, infos):
        if info.file_size > WORD_MAX_XML_PART_BYTES:
            raise UploadTooLarge("a part of the document is larger than the bound")


def check_word_bytes(data: bytes) -> None:
    """:func:`check_word` on raw bytes; a file that is no ZIP is left to its reader."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return
    with archive:
        check_word(archive)


def check_linkedin(archive: zipfile.ZipFile) -> None:
    """Refuse a LinkedIn export with more members than the bound."""
    _check_members(archive)


def read_linkedin_csv(archive: zipfile.ZipFile, name: str) -> str:
    """The text of one CSV file of a LinkedIn export, refused above its bounds."""
    info = archive.getinfo(name)
    if info.file_size > LINKEDIN_MAX_CSV_BYTES:
        raise UploadTooLarge("a file of the export is larger than the bound")
    _check_ratio(info)
    with archive.open(info) as handle:  # reads exactly the declared size, checked above
        return handle.read().decode("utf-8-sig")  # strip a BOM if present


def check_csv_rows(count: int) -> None:
    """Refuse a CSV file of a LinkedIn export with more rows than the bound."""
    if count > LINKEDIN_MAX_CSV_ROWS:
        raise UploadTooLarge(f"a file of the export has more than {LINKEDIN_MAX_CSV_ROWS} rows")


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
