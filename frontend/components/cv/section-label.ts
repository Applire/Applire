// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

import { entryKindOf } from "./SectionEditor";

/**
 * The backend names the two static sections in English ("Introduction",
 * "Skills") because the section id is the API contract, not display text.
 * Position sections carry user data ("Senior Engineer — SAP") and are shown
 * as "Senior Engineer, SAP". #311 — the static labels used to leak English into the German UI.
 */
const STATIC_SECTION_LABEL_KEYS: Record<string, string> = {
  introduction: "sectionIntroduction",
  skills: "sectionSkills",
};

/**
 * The name a section goes by in the UI. TF-9 (2026-12-23): a static section
 * is named with the heading the document itself prints (the editor said
 * "Einleitung" beside a preview headed "Profile"); the UI's own word is the
 * fallback only when the response carries no heading. Shared by the section
 * editor and the page's dialogs, so both name a section the same way.
 */
export function sectionDisplayLabel(
  section: { section_id: string; label: string; heading?: string | null },
  t: (key: string, values?: Record<string, string>) => string,
): string {
  const key = STATIC_SECTION_LABEL_KEYS[section.section_id];
  if (key) return section.heading?.trim() || t(key);
  // L-3 (789:193): an entry section names its kind before the entry's name.
  const entryKind = entryKindOf(section.section_id);
  if (entryKind) return t(`entrySectionLabel.${entryKind}`, { name: section.label });
  // The API joins a position as "title — company"; the UI names it "title, company".
  const cut = section.label.lastIndexOf(" — ");
  return cut > 0 ? `${section.label.slice(0, cut)}, ${section.label.slice(cut + 3)}` : section.label;
}
