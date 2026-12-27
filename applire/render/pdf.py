# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Finishing PDFs: an honest label inside, and several files bound into one."""

from __future__ import annotations

import io
from datetime import UTC, datetime

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from .. import __version__

_XMP = """<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about=""
 xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:xmp="http://ns.adobe.com/xap/1.0/"
{ua_ns} xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02/"
 xmlns:applireAI="https://applire.de/ns/ai-provenance/1.0/">
<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{title}</rdf:li></rdf:Alt></dc:title>
<xmp:CreatorTool>Applire {version}</xmp:CreatorTool>
{ua}<Iptc4xmpExt:DigitalSourceType>http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia</Iptc4xmpExt:DigitalSourceType>
<applireAI:aiGenerated>true</applireAI:aiGenerated>
<applireAI:generator>Applire</applireAI:generator>
<applireAI:generatorVersion>{version}</applireAI:generatorVersion>
<applireAI:generatedAt>{at}</applireAI:generatedAt>
<applireAI:markingSpec>EU AI Act Art. 50(2)</applireAI:markingSpec>
</rdf:Description></rdf:RDF></x:xmpmeta>
<?xpacket end="w"?>"""


def label(pdf: bytes) -> bytes:
    """Say, where only software looks, that AI helped to write this (EU AI Act, Art. 50(2))."""
    writer = PdfWriter(clone_from=io.BytesIO(pdf))
    title = str((writer.metadata or {}).get("/Title", ""))
    for char, entity in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;")):
        title = title.replace(char, entity)
    at = datetime.now(UTC).isoformat(timespec="seconds")
    before = writer.root_object.get("/Metadata")
    accessible = before is not None and b"pdfuaid" in before.get_object().get_data()
    packet = DecodedStreamObject()
    packet.set_data(
        _XMP.format(
            title=title,
            version=__version__,
            at=at,
            ua_ns=' xmlns:pdfuaid="http://www.aiim.org/pdfua/ns/id/"\n' if accessible else "",
            ua="<pdfuaid:part>1</pdfuaid:part>\n" if accessible else "",
        ).encode()
    )
    packet.update(
        {NameObject("/Type"): NameObject("/Metadata"), NameObject("/Subtype"): NameObject("/XML")}
    )
    writer.root_object[NameObject("/Metadata")] = writer._add_object(packet)
    writer.add_metadata({"/Creator": f"Applire {__version__}", "/AIGenerated": "true"})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def bind(parts: list[tuple[str, bytes]]) -> bytes:
    """One file for portals with a single upload field, with a bookmark for each part."""
    writer = PdfWriter()
    for title, content in parts:
        writer.append(PdfReader(io.BytesIO(content)), outline_item=title)
    if parts:
        first = PdfReader(io.BytesIO(parts[0][1]))
        writer.add_metadata({k: str(v) for k, v in (first.metadata or {}).items()})
    writer.compress_identical_objects()
    out = io.BytesIO()
    writer.write(out)
    return label(out.getvalue())
