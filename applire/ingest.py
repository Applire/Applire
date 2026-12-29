# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files in, text out. Scans and photos of paper become images for the model to read."""

from __future__ import annotations

import html
import io
import re
import zipfile
from dataclasses import dataclass, field

import pypdfium2 as pdfium
from lxml import etree  # pyright: ignore[reportAttributeAccessIssue]
from PIL import Image as Picture
from PIL import ImageOps, UnidentifiedImageError

from .columns import page_text
from .llm import Image

MAX_FILE = 20 * 1024 * 1024
MAX_UNPACKED = 100 * 1024 * 1024
MAX_PAGES = 40
MAX_SCAN_PAGES = 10
Picture.MAX_IMAGE_PIXELS = 80_000_000


class UnreadableFile(Exception):
    """The file is not one we can read. `code` picks the sentence the person sees."""

    def __init__(self, name: str, code: str = "unreadable") -> None:
        super().__init__(f"{name}: {code}")
        self.name = name
        self.code = code


@dataclass
class Document:
    name: str
    text: str = ""
    scans: list[Image] = field(default_factory=list)
    portrait: bytes | None = None


def read(name: str, content: bytes) -> Document:
    if len(content) > MAX_FILE:
        raise UnreadableFile(name, "too_big")
    try:
        if content.startswith(b"%PDF"):
            return _pdf(name, content)
        if content.startswith(b"PK"):
            return _office(name, content)
        if content[:4] in (b"\x89PNG", b"RIFF") or content[:3] == b"\xff\xd8\xff":
            return Document(name, scans=[_page_image(Picture.open(io.BytesIO(content)))])
    except UnreadableFile:
        raise
    except (
        pdfium.PdfiumError,
        zipfile.BadZipFile,
        etree.XMLSyntaxError,
        UnidentifiedImageError,
        Picture.DecompressionBombError,
        KeyError,
        OSError,
        ValueError,
    ) as error:
        raise UnreadableFile(name) from error
    if content.startswith(b"\xd0\xcf\x11\xe0"):
        raise UnreadableFile(name, "old_word")
    text = _decode(content)
    if text is None:
        raise UnreadableFile(name)
    if re.search(r"<(html|body|div|p)\b", text[:2000], re.IGNORECASE):
        text = html_to_text(text)
    if not text.strip():
        raise UnreadableFile(name, "empty")
    return Document(name, tidy(text))


def _decode(content: bytes) -> str | None:
    if b"\0" in content[:4096] and not content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return None
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeError:
            continue
    return None


def tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00ad", "")
    text = "".join(c for c in text if c in "\n\t" or c >= " ")
    text = re.sub(r"[ \t\u00a0]+", " ", text)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()


# --- PDF -----------------------------------------------------------------------------


def _pdf(name: str, content: bytes) -> Document:
    pdf = pdfium.PdfDocument(content)
    try:
        pages = [pdf[i] for i in range(min(len(pdf), MAX_PAGES))]
        text = tidy("\n\n".join(page_text(page) for page in pages))
        document = Document(name, text, portrait=_pdf_portrait(pages[0]) if pages else None)
        if len(text) < 80 * len(pages):
            document.text = ""
            document.scans = [
                _page_image(page.render(scale=2).to_pil()) for page in pages[:MAX_SCAN_PAGES]
            ]
        return document
    finally:
        pdf.close()


def _pdf_portrait(page: pdfium.PdfPage) -> bytes | None:
    for item in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE], max_depth=4):
        try:
            picture = item.get_bitmap(render=False).to_pil()  # pyright: ignore[reportAttributeAccessIssue]
        except pdfium.PdfiumError:
            continue
        if portrait := as_portrait(picture, strict=True):
            return portrait
    return None


# --- Word and OpenDocument -------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_ODT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def _office(name: str, content: bytes) -> Document:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if sum(info.file_size for info in archive.infolist()) > MAX_UNPACKED:
            raise UnreadableFile(name, "too_big")
        names = archive.namelist()
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        if "word/document.xml" in names:
            parts = [
                *sorted(n for n in names if re.fullmatch(r"word/header\d*\.xml", n)),
                "word/document.xml",
                *sorted(n for n in names if re.fullmatch(r"word/footer\d*\.xml", n)),
            ]
            text = "\n".join(_word_text(etree.fromstring(archive.read(p), parser)) for p in parts)
            media = [n for n in names if re.match(r"word/media/.*\.(png|jpe?g)$", n, re.I)]
        elif "content.xml" in names:
            root = etree.fromstring(archive.read("content.xml"), parser)
            text = "\n".join("".join(p.itertext()) for p in root.iter(f"{_ODT}p", f"{_ODT}h"))
            media = [n for n in names if re.match(r"Pictures/.*\.(png|jpe?g)$", n, re.I)]
        else:
            raise UnreadableFile(name)
        portrait = None
        for item in media[:8]:
            try:
                portrait = as_portrait(Picture.open(io.BytesIO(archive.read(item))), strict=True)
            except (UnidentifiedImageError, OSError):
                continue
            if portrait:
                break
    text = tidy(text)
    if not text:
        raise UnreadableFile(name, "empty")
    return Document(name, text, portrait=portrait)


def _word_text(root: etree._Element) -> str:
    """Paragraphs in reading order, text boxes included, their legacy duplicates left out."""
    lines: list[str] = []

    def walk(node: etree._Element, line: list[str]) -> None:
        for child in node:
            tag = child.tag
            if not isinstance(tag, str) or tag.endswith("}Fallback"):
                continue
            if tag == f"{_W}p":
                inner: list[str] = []
                walk(child, inner)
                lines.append("".join(inner))
            elif tag == f"{_W}t":
                line.append(child.text or "")
            elif tag in (f"{_W}tab", f"{_W}br", f"{_W}cr"):
                line.append("\t" if tag.endswith("tab") else "\n")
            else:
                walk(child, line)

    walk(root, [])
    return "\n".join(lines)


# --- HTML ------------------------------------------------------------------------------


def html_to_text(source: str) -> str:
    source = re.sub(r"(?is)<(script|style|noscript|svg|template|head)\b.*?</\1>", " ", source)
    source = re.sub(r"(?is)<!--.*?-->", " ", source)
    source = re.sub(r"(?i)<li\b[^>]*>", "\n- ", source)
    source = re.sub(
        r"(?i)</?(p|div|br|h[1-6]|ul|ol|tr|section|article|header)\b[^>]*>", "\n", source
    )
    source = re.sub(r"<[^>]+>", " ", source)
    text = tidy(html.unescape(source))
    return re.sub(r"\n[ \t]+", "\n", text)


# --- Pictures --------------------------------------------------------------------------


def _page_image(picture: Picture.Image) -> Image:
    picture = ImageOps.exif_transpose(picture).convert("RGB")
    picture.thumbnail((1800, 2400))
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=82)
    return Image(out.getvalue(), "image/jpeg")


def as_portrait(picture: Picture.Image, strict: bool = False) -> bytes | None:
    """A 3:4 portrait as JPEG. `strict` guesses whether an image found in a CV is a photo at all."""
    width, height = picture.size
    if strict and (min(width, height) < 120 or not 0.6 <= width / height <= 1.05):
        return None
    picture = ImageOps.exif_transpose(picture)
    if picture.mode in ("RGBA", "LA", "P"):
        flat = Picture.new("RGB", picture.size, "white")
        rgba = picture.convert("RGBA")
        flat.paste(rgba, mask=rgba.getchannel("A"))
        picture = flat
    picture = picture.convert("RGB")
    if strict and len(picture.resize((32, 32)).getcolors(1024) or [()] * 1024) < 200:
        return None  # logos and icons have few colours, faces have many
    picture = ImageOps.fit(picture, (720, 960), Picture.Resampling.LANCZOS, centering=(0.5, 0.35))
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=90)
    return out.getvalue()
