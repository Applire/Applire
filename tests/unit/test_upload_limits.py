# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""An upload is bounded in what it may expand to (MD-SG6).

Three readers unpack or render what a person uploads: the LinkedIn export
(a ZIP of CSV files), a Word CV (a ZIP of XML parts) and a scanned PDF (each
page rendered to an image for OCR). Each is checked before it unpacks or
renders: a Word CV by its whole size, each XML part and each member's
compression ratio; a LinkedIn export by each CSV file it reads (bytes, ratio,
rows); a scan by its page count and each page's pixel count. A refused upload
is a ``ValueError``, so the import door answers with its existing
``invalid_document`` code and copy.

Bounds against what real files reach (measured 2026-11-30): the fixture PDFs
read at 200 dpi, at most 4 pages, the largest page 3.9 megapixels; a heavy
synthetic Word CV (four pages of tables, a 1.8 MB photo) unpacks to 2.8 MB,
largest XML part 0.44 MB, highest ratio 32 to 1; a LinkedIn export with 60
long positions has a 0.15 MB Positions.csv. The bounds: 50 MB, 5 MB, 200 to 1,
5 MB and 5,000 rows.
"""

from __future__ import annotations

import asyncio
import io
import zipfile

import pytest

from applire.services import cv_parser, upload_limits
from applire.services.linkedin import parse_linkedin_zip
from applire.services.office_export.extract import extract_docx_text


def _zip(members: dict[str, bytes], *, stored: tuple[str, ...] = ()) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data, compress_type=zipfile.ZIP_STORED if name in stored else None)
    return buf.getvalue()


def _docx(extra: dict[str, bytes] | None = None, *, stored: tuple[str, ...] = ()) -> bytes:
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
        for name, data in extra.items():
            dst.writestr(name, data, compress_type=zipfile.ZIP_STORED if name in stored else None)
    return out.getvalue()


def _random(n: int) -> bytes:
    import random

    return random.Random(n).randbytes(n)  # does not compress: ratio about 1


@pytest.fixture
def small_bounds(monkeypatch):
    monkeypatch.setattr(upload_limits, "WORD_MAX_UNPACKED_BYTES", 3_000_000)
    monkeypatch.setattr(upload_limits, "WORD_MAX_XML_PART_BYTES", 1_000_000)
    monkeypatch.setattr(upload_limits, "LINKEDIN_MAX_CSV_BYTES", 1_000_000)
    monkeypatch.setattr(upload_limits, "LINKEDIN_MAX_CSV_ROWS", 50)
    monkeypatch.setattr(upload_limits, "RATIO_FROM_BYTES", 100_000)


PROFILE = b"First Name,Last Name,Headline\nAnna,Beispiel,Ingenieurin\n"


def _rows(n: int) -> bytes:
    return b"Name\n" + b"".join(b"Skill %d\n" % i for i in range(n))


# --- the LinkedIn export ------------------------------------------------------


def test_a_linkedin_export_within_the_bounds_is_read(small_bounds):
    text = parse_linkedin_zip(_zip({"Profile.csv": PROFILE, "Skills.csv": _rows(50)}))
    assert "Anna Beispiel" in text and "Skill 49" in text


def test_a_file_the_reader_never_opens_is_not_bounded(small_bounds):
    export = _zip({"Profile.csv": PROFILE, "messages.csv": _random(2_000_000)}, stored=("messages.csv",))
    assert "Anna Beispiel" in parse_linkedin_zip(export)


def test_a_linkedin_csv_larger_than_the_bound_is_refused(small_bounds):
    import random

    rng = random.Random(7)
    long_rows = b"Title,Description\n" + b"".join(
        b"Leiter," + bytes(rng.choice(b"abcdefghij ") for _ in range(36_000)) + b"\n" for _ in range(30)
    )  # valid text, 30 rows, about 1.08 MB
    big = _zip({"Profile.csv": PROFILE, "Positions.csv": long_rows}, stored=("Positions.csv",))
    with pytest.raises(upload_limits.UploadTooLarge):
        parse_linkedin_zip(big)


def test_a_linkedin_csv_that_unpacks_past_the_ratio_is_refused_unread(small_bounds):
    bomb = _zip({"Profile.csv": PROFILE, "Positions.csv": b"a" * 900_000})
    assert len(bomb) < 10_000
    with pytest.raises(ValueError):
        parse_linkedin_zip(bomb)


def test_a_linkedin_csv_with_more_rows_than_the_bound_is_refused(small_bounds):
    with pytest.raises(ValueError):
        parse_linkedin_zip(_zip({"Profile.csv": PROFILE, "Skills.csv": _rows(51)}))


def test_a_linkedin_export_with_more_files_than_the_bound_is_refused(monkeypatch):
    monkeypatch.setattr(upload_limits, "MAX_MEMBERS", 3)
    many = _zip({"Profile.csv": PROFILE, **{f"extra/{i}.csv": b"x" for i in range(3)}})
    with pytest.raises(ValueError):
        parse_linkedin_zip(many)


# --- a Word CV -----------------------------------------------------------------


def _both_readers_refuse(data: bytes) -> None:
    with pytest.raises(ValueError):
        extract_docx_text(data)
    with pytest.raises(ValueError):
        cv_parser.extract_text_from_docx(data)


def test_a_word_cv_within_the_bounds_is_read(small_bounds):
    photo = _docx({"word/media/photo.jpg": _random(1_500_000)}, stored=("word/media/photo.jpg",))
    assert "Anna Beispiel" in extract_docx_text(photo)
    assert "Anna Beispiel" in cv_parser.extract_text_from_docx(photo)


def test_a_word_cv_larger_than_the_bound_in_all_is_refused(small_bounds):
    _both_readers_refuse(
        _docx({f"word/media/p{i}.jpg": _random(1_100_000) for i in range(3)},
              stored=tuple(f"word/media/p{i}.jpg" for i in range(3)))
    )


def test_a_word_xml_part_larger_than_the_bound_is_refused(small_bounds):
    _both_readers_refuse(_docx({"word/extra.xml": _random(1_100_000)}, stored=("word/extra.xml",)))


def _renamed_main_part(padding: int, name: str = "word/body.dat") -> bytes:
    """A Word CV whose main document part has a name without ``.xml``: the reader
    finds and parses it by the content type the package declares for it."""
    import random

    src = zipfile.ZipFile(io.BytesIO(_docx()))
    filler = bytes(97 + b % 10 for b in random.Random(5).randbytes(padding))  # letters, ratio about 2
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "word/document.xml":
                head, sep, rest = data.partition(b"?>")
                dst.writestr(name, head + sep + b"<!--" + filler + b"-->" + rest, compress_type=zipfile.ZIP_STORED)
                continue
            if info.filename == "[Content_Types].xml":
                data = data.replace(b'PartName="/word/document.xml"', f'PartName="/{name}"'.encode())
            if info.filename == "_rels/.rels":
                data = data.replace(b"word/document.xml", name.encode())
            dst.writestr(info, data)
    return out.getvalue()


def test_a_main_part_named_without_xml_is_still_read(small_bounds):
    assert "Anna Beispiel" in extract_docx_text(_renamed_main_part(1_000))


def test_a_part_the_package_declares_as_xml_is_bounded_whatever_its_name(small_bounds):
    _both_readers_refuse(_renamed_main_part(1_100_000))
    _both_readers_refuse(_renamed_main_part(1_100_000, name="word/media/image1.png"))


def test_a_content_type_list_larger_than_the_bound_is_refused_before_it_is_read(small_bounds, monkeypatch):
    import random

    src = zipfile.ZipFile(io.BytesIO(_docx()))
    filler = bytes(97 + b % 10 for b in random.Random(6).randbytes(1_100_000))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "[Content_Types].xml":
                data = data.replace(b"?>", b"?><!--" + filler + b"-->", 1)
            dst.writestr(info, data)
    read: list[str] = []
    real_read = zipfile.ZipFile.read
    monkeypatch.setattr(zipfile.ZipFile, "read", lambda self, name, pwd=None: read.append(
        getattr(name, "filename", name)) or real_read(self, name, pwd))
    with pytest.raises(upload_limits.UploadTooLarge):
        upload_limits.check_word_bytes(out.getvalue())
    assert "[Content_Types].xml" not in read


CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
MAIN_XML = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def _package(name: str, padding: int, entries: str = "", *, extra: list[tuple[str, bytes]] = ()) -> bytes:
    """A Word CV whose main part is stored as ``name`` (padded with ``padding``
    letters), with ``entries`` appended to the content-type list and ``extra``
    members written after the package (duplicates allowed)."""
    import random
    import warnings

    src = zipfile.ZipFile(io.BytesIO(_docx()))
    filler = bytes(97 + b % 10 for b in random.Random(9).randbytes(padding))
    out = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns about a duplicate name
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                data = src.read(info)
                if info.filename == "word/document.xml":
                    head, sep, rest = data.partition(b"?>")
                    dst.writestr(name, head + sep + b"<!--" + filler + b"-->" + rest, compress_type=zipfile.ZIP_STORED)
                    continue
                if info.filename == "[Content_Types].xml":
                    data = data.replace(b'<Override PartName="/word/document.xml"', b'<Override PartName="/word/unused.xml"')
                    data = data.replace(b"</Types>", entries.encode() + b"</Types>")
                if info.filename == "_rels/.rels":
                    data = data.replace(b"word/document.xml", name.encode())
                dst.writestr(info, data)
            for member, data in extra:
                dst.writestr(member, data)
    return out.getvalue()


def _override(name: str, content_type: str, ns: str = "") -> str:
    return f'<Override{ns} PartName="/{name}" ContentType="{content_type}"/>'


def test_the_reader_takes_the_last_of_two_entries_and_only_its_own_namespace(small_bounds):
    xml_then_png = _override("word/body.dat", MAIN_XML) + _override("word/body.dat", "image/png")
    png_then_xml = _override("word/body.dat", "image/png") + _override("word/body.dat", MAIN_XML)
    with pytest.raises(ValueError):  # the reader takes the last: an image is no document
        extract_docx_text(_package("word/body.dat", 1_000, xml_then_png))
    assert "Anna Beispiel" in extract_docx_text(_package("word/body.dat", 1_000, png_then_xml))
    foreign = _override("word/body.dat", MAIN_XML) + _override("word/body.dat", "image/png", ' xmlns="urn:other"')
    assert "Anna Beispiel" in extract_docx_text(_package("word/body.dat", 1_000, foreign))


@pytest.mark.parametrize("entries", [
    _override("word/body.dat", MAIN_XML) + _override("word/body.dat", "image/png"),
    _override("word/body.dat", "image/png") + _override("word/body.dat", MAIN_XML),
    _override("word/body.dat", MAIN_XML) + _override("word/body.dat", "image/png", ' xmlns="urn:other"'),
], ids=["xml-then-image", "image-then-xml", "image-in-another-namespace"])
def test_a_part_is_bounded_when_any_entry_for_it_says_xml(small_bounds, entries):
    with pytest.raises(upload_limits.UploadTooLarge):
        upload_limits.check_word_bytes(_package("word/body.dat", 1_100_000, entries))


def test_an_entry_in_another_namespace_does_not_make_a_part_xml(small_bounds):
    entries = _override("word/media/photo.dat", MAIN_XML, ' xmlns="urn:other"')
    entries += f'<Default xmlns="urn:other" Extension="dat" ContentType="{MAIN_XML}"/>'
    upload_limits.check_word_bytes(_package("word/body.xml", 1_000, entries + _override("word/body.xml", MAIN_XML),
                                            extra=[("word/media/photo.dat", _random(1_100_000))]))


def test_an_extension_is_read_as_the_reader_reads_it(small_bounds):
    name = "word/x.d/body"  # no extension for the reader; a naive split gives "d/body"
    entries = f'<Default Extension="" ContentType="{MAIN_XML}"/>'
    assert "Anna Beispiel" in extract_docx_text(_package(name, 1_000, entries))
    with pytest.raises(upload_limits.UploadTooLarge):
        upload_limits.check_word_bytes(_package(name, 1_100_000, entries))


def test_the_reader_reads_the_last_of_two_members_with_one_name(small_bounds):
    second_list = zipfile.ZipFile(io.BytesIO(_package("word/body.dat", 0, _override("word/body.dat", MAIN_XML)))).read(
        "[Content_Types].xml")
    archive = zipfile.ZipFile(io.BytesIO(_package("word/body.dat", 1_000, extra=[("[Content_Types].xml", second_list)])))
    assert archive.read("[Content_Types].xml") == second_list


@pytest.mark.parametrize("duplicate", ["[Content_Types].xml", "word/body.dat", "WORD/Body.DAT"])
def test_an_archive_with_two_members_of_one_name_is_refused(small_bounds, duplicate):
    data = _package("word/body.dat", 1_000, _override("word/body.dat", MAIN_XML), extra=[(duplicate, b"<x/>")])
    with pytest.raises(upload_limits.UploadTooLarge):
        upload_limits.check_word_bytes(data)
    linkedin = _zip({"Profile.csv": PROFILE})
    with pytest.raises(upload_limits.UploadTooLarge):
        parse_linkedin_zip(_package_dup(linkedin, "profile.CSV"))


def _package_dup(data: bytes, name: str) -> bytes:
    import warnings

    out = io.BytesIO(data)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(out, "a") as zf:
            zf.writestr(name, PROFILE)
    return out.getvalue()


def test_a_member_is_never_read_past_the_size_its_listing_declares():
    """Every bound here reads sizes from the archive's listing; zipfile stops a
    member at that size, so a member that holds more is never unpacked further."""
    data = bytearray(_zip({"Positions.csv": b"a" * 100_000}))
    at = data.rindex(b"PK\x01\x02")  # the listing's entry for the member
    data[at + 24:at + 28] = (1_000).to_bytes(4, "little")  # declare 1,000 bytes unpacked
    archive = zipfile.ZipFile(io.BytesIO(bytes(data)))
    assert archive.getinfo("Positions.csv").file_size == 1_000
    try:
        got = archive.read("Positions.csv")
    except zipfile.BadZipFile:
        return  # refused at the checksum
    assert len(got) <= 1_000


def test_a_word_part_that_unpacks_past_the_ratio_is_refused_unread(small_bounds):
    bomb = _docx({"word/media/filler.bin": b"\0" * 900_000})
    assert len(bomb) < 100_000
    _both_readers_refuse(bomb)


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
