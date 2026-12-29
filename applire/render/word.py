# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The same content as a Word file, for portals and agencies that insist on one."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .. import __version__
from . import Paper

SOFT = RGBColor(0x55, 0x5B, 0x66)


def _colour(value: str) -> RGBColor:
    return RGBColor.from_string(value.lstrip("#").upper())


class _Page:
    def __init__(self, paper: Paper) -> None:
        self.data = paper.data
        self.accent = _colour(paper.data["accent_text"])
        self.doc = Document()
        section = self.doc.sections[0]
        section.page_width, section.page_height = Cm(21), Cm(29.7)
        section.left_margin = section.right_margin = Cm(2.2)
        section.top_margin = section.bottom_margin = Cm(1.8)
        styles: Any = self.doc.styles
        style = styles["Normal"]
        style.font.name = "Calibri"
        style.font.size = Pt(10.5)
        style.paragraph_format.space_after = Pt(0)
        style.paragraph_format.space_before = Pt(0)
        for level in ("Heading 1", "List Bullet"):
            styles[level].font.name = "Calibri"
        # Word reads the East Asian and theme fonts separately and would override the name.
        fonts = styles["Heading 1"].element.rPr.rFonts
        for name in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn(f"w:{name}"), None)
        info = self.doc.core_properties
        info.title, info.author = self.data["title"], self.data["name"]
        info.comments = f"Created with Applire {__version__}, AI-assisted"
        info.keywords = "AI-generated"
        info.created = info.modified = datetime.now(UTC).replace(tzinfo=None)
        language = OxmlElement("w:lang")
        language.set(qn("w:val"), {"de": "de-DE", "en": "en-GB"}[self.data["lang"]])
        style.element.get_or_add_rPr().append(language)

    def text(
        self,
        text: str,
        size: float = 10.5,
        *,
        bold: bool = False,
        colour: RGBColor | None = None,
        before: float = 0,
        after: float = 0,
        style: str | None = None,
    ):
        paragraph = self.doc.add_paragraph(style=style)
        run = paragraph.add_run(text)
        run.font.size, run.bold = Pt(size), bold
        if colour is not None:
            run.font.color.rgb = colour
        paragraph.paragraph_format.space_before = Pt(before)
        paragraph.paragraph_format.space_after = Pt(after)
        return paragraph

    def heading(self, text: str) -> None:
        paragraph = self.doc.add_heading(text, level=1)
        paragraph.paragraph_format.space_before = Pt(14)
        paragraph.paragraph_format.space_after = Pt(4)
        for run in paragraph.runs:
            run.font.size, run.font.color.rgb = Pt(12.5), self.accent

    def with_date(self, left: str, right: str, *, bold: bool = True, before: float = 7) -> None:
        paragraph = self.text(left, bold=bold, before=before)
        paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(16.6), WD_TAB_ALIGNMENT.RIGHT)
        paragraph.paragraph_format.keep_with_next = True
        run = paragraph.add_run(f"\t{right}")
        run.font.size, run.font.color.rgb = Pt(9.5), SOFT

    def head(self) -> None:
        self.text(self.data["name"], 22, bold=True)
        if self.data["doc"] == "cv":
            self.text(self.data["headline"]["text"], 12.5, colour=self.accent, before=2)
        line = "  |  ".join(c["text"] for c in self.data["contact"])
        self.text(line, 9.5, colour=SOFT, before=4)

    def cv(self) -> None:
        data = self.data
        self.text(data["summary"]["text"], before=12)
        if data["skills_first"]:
            self.skills()
        for section in data["sections"]:
            self.heading(section["title"])
            for entry in section["entries"]:
                self.with_date(entry["title"], entry["dates"])
                under = [self.text(entry["place"], colour=SOFT)] if entry["place"] else []
                for line in entry["lines"]:
                    under.append(self.text(line["text"], before=2, style="List Bullet"))
                for paragraph in under[:-1]:  # a station stays on one page
                    paragraph.paragraph_format.keep_with_next = True
        if not data["skills_first"]:
            self.skills()
        if data["languages"]:
            self.heading(data["labels"]["languages"])
            self.text(", ".join(data["languages"]))
        if data["certificates"]:
            self.heading(data["labels"]["certificates"])
            for item in data["certificates"]:
                self.with_date(item["text"], item["date"], bold=False, before=2)

    def skills(self) -> None:
        if self.data["skills"]:
            self.heading(self.data["labels"]["skills"])
        for group in self.data["skills"]:
            paragraph = self.text(f"{group['label']}: ", bold=True, before=2)
            paragraph.add_run(", ".join(group["items"]))

    def letter(self) -> None:
        letter = self.data["letter"]
        self.text("\n".join(letter["recipient"]), before=34)
        self.text(letter["date"], before=20).alignment = WD_ALIGN_PARAGRAPH.RIGHT
        self.text(letter["subject"]["text"], bold=True, before=18, after=14)
        self.text(letter["salutation"]["text"])
        for paragraph in letter["paragraphs"]:
            self.text(paragraph["text"], before=8)
        self.text(letter["closing"], before=14)
        self.text(self.data["name"], before=32)
        if letter["enclosures"]:
            self.text(", ".join(letter["enclosures"]), 9.5, colour=SOFT, before=16)


def to_docx(paper: Paper) -> bytes:
    page = _Page(paper)
    page.head()
    page.cv() if paper.data["doc"] == "cv" else page.letter()
    out = io.BytesIO()
    page.doc.save(out)
    return out.getvalue()
