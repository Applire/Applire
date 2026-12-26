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

# backend/applire/schemas/cv_sections.py
"""Pydantic schemas for the CV Section Editor API (Sprint 9, ADR-019)."""
import uuid
from typing import Literal, Optional

from pydantic import BaseModel, Field


class SnapshotPosition(BaseModel):
    """One work history entry as stored in content_snapshot."""
    id: str  # stable UUID string assigned at snapshot time — NOT the profile work id
    # #336 — the profile ``WorkEntry.id`` this position was tailored from, carried
    # through so a "save to Master Profile" write can target the right entity.
    # ``id`` above is minted fresh per snapshot (uuid4) and never traced back, which
    # is why the profile write-back had to guess by lowercased company name and
    # collided on two roles at the same employer. Optional: snapshots stored before
    # this field existed have no value, and the caller falls back to the old match.
    work_id: str | None = None
    index: int  # index in tailored_data.work_history — used for override application
    title: str
    company: str
    period: str
    bullets: list[str]


class ContentSnapshot(BaseModel):
    """Structured rendering context captured at CV generation time."""
    introduction: str
    positions: list[SnapshotPosition]
    skills: list[str]
    # L-3 = A (789:193, founder 2026-10-24): one line per certification / education
    # entry (``services.cv_section_editor.entry_line``), section ids
    # ``certification::<i>`` / ``education::<i>`` (i = index in tailored_data).
    # ``None`` = a snapshot stored before these existed: rebuilt lazily from
    # tailored_data at read time (``cv_section_editor.snapshot_entry_lines``).
    certifications: list[str] | None = None
    education: list[str] | None = None


class GapHintItem(BaseModel):
    id: str
    label: str
    # ADR-019 amended 2026-07-03 (#117): the ledger entry's evidence status decides
    # the CTA — "claimable" (profile-backed, offer editor/Kaile) vs "honest" (not in
    # the profile, route to the enrichment interview; never invite a written claim).
    kind: Literal["claimable", "honest"] = "claimable"


class SectionItem(BaseModel):
    section_id: str  # e.g. "introduction", "position::uuid", "skills"
    label: str       # Human-readable, e.g. "Introduction", "Senior Engineer — SAP"
    content: str     # Snapshot content merged with override (override wins)
    has_override: bool
    gaps: list[GapHintItem]
    #: TF-9 (2026-12-23): the heading the rendered document prints above this
    #: section ("Profil" / "Profile", "Kenntnisse" / "Skills"), from the same
    #: language-keyed labels the template renders (ADR-038). Set for the two static
    #: sections; None for entry sections, whose label already is their own text.
    heading: Optional[str] = None


class CVSectionsResponse(BaseModel):
    sections: list[SectionItem]
    general_gaps: list[GapHintItem]


class SectionPatchRequest(BaseModel):
    content: str = Field(..., max_length=10_000)
    save_to_profile: bool = False


class SectionPatchResponse(BaseModel):
    #: The CV re-rendered with the override — on every door (ADR-107, DL-1).
    html: Optional[str] = None
    overrides_applied: list[str]
    resolved_gaps: list[str] = []
    #: With ``save_to_profile``: what happened in the profile (RULING N-3 (d)). The CV
    #: holds the edit in every case. saved_kept = what the edit took out is still in
    #: the profile, the rest is saved; replaced = another certificate or degree took the
    #: entry's place and ``profile_removed`` went with the old one;
    #: kept_newer = ``profile_kept`` was changed in the profile since this CV's last save
    #: and stays so, though the text here differs; no_entry = no such entry there (any more); no_name = an entry
    #: needs a name; import_running = an import holds the profile.
    profile_save: Optional[
        Literal["saved", "saved_kept", "replaced", "kept_newer", "unchanged", "no_entry", "no_name", "import_running"]
    ] = None
    #: ``services/cv_entry_save.py::DETAILS`` and ``other_names`` (RULING N-3c).
    profile_removed: list[str] = []
    #: Fields of the entry line (``cv_section_editor.ENTRY_FIELDS``) and ``bullets``; also
    #: beside "replaced" (RULING N-3d).
    profile_kept: list[str] = []
    #: Always None since ADR-107 (DL-1: no door withholds a document); kept so a
    #: client that reads the field does not break.
    html_withheld: Optional[str] = None


class AssistStartRequest(BaseModel):
    gap_id: str


class AssistStartResponse(BaseModel):
    session_id: str
    question: str


class AssistAnswerRequest(BaseModel):
    session_id: str
    answer: str


class AssistAcceptRequest(BaseModel):
    """783:60 (ruling V-3 = A) — the candidate pressed "Übernehmen". Only the
    session is named: the ANSWER the vault receives is the one the server
    stored with the session, never text the client sends, and never the
    generated suggestion (a paraphrase is not a source)."""

    session_id: str = Field(min_length=1, max_length=100)


class AssistAcceptResponse(BaseModel):
    """What the accepted answer wrote to the profile ("In dein Profil
    übernommen: …"). ``added`` = the new facts in the candidate's words as the
    vault holds them; empty with ``no_write_receipt`` when nothing was new."""

    added: list[str] = Field(default_factory=list)
    denied_concepts: list[str] = Field(default_factory=list)
    no_write_receipt: str | None = None


class AssistAnswerResponse(BaseModel):
    suggestion: str
    #: Sentences the ADR-040 grounding triage withheld because neither the vault nor the
    #: candidate's own fresh answer supports them (M5.7.1, ruling W-2). The UI names the
    #: count; the withheld text is never returned — a flagged-but-visible suggestion is
    #: one paste away from the document.
    withheld_count: int = 0


class RewriteRequest(BaseModel):
    directions: str = Field("", max_length=2000)
    gap_ids: list[str] = Field(default_factory=list)


class RewriteResponse(BaseModel):
    suggestion: str
    #: See :class:`AssistAnswerResponse.withheld_count`.
    withheld_count: int = 0
