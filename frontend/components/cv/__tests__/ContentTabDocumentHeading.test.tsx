// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

/**
 * TF-9 (2026-12-23): the *Bearbeiten* tab said "Einleitung" while the
 * preview beside it printed "Profile". A static section is named with the
 * heading the document prints (`heading`, from the template's labels); the
 * UI's own word is the fallback only when the response carries none.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { vi, describe, it, expect, afterEach } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { ContentTab, type SectionItem } from "../ContentTab";
import { sectionDisplayLabel } from "../section-label";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

function mockSections(sections: SectionItem[]) {
  vi.spyOn(global, "fetch").mockResolvedValue({
    ok: true,
    json: () => Promise.resolve({ sections, general_gaps: [] }),
  } as Response);
}

function renderTab(locale: "en" | "de") {
  const onUnsavedChange = vi.fn();
  render(
    withIntl(
      <ContentTab
        cvId="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        flowSummary={null}
        onSectionSave={vi.fn()}
        onUnsavedChange={onUnsavedChange}
        variant="sections"
      />,
      locale,
    ),
  );
  return { onUnsavedChange };
}

const ENGLISH_CV: SectionItem[] = [
  { section_id: "introduction", label: "Introduction", heading: "Profile", content: "Ops lead", has_override: false, gaps: [] },
  { section_id: "skills", label: "Skills", heading: "Skills", content: "SAP PP", has_override: false, gaps: [] },
];

describe("ContentTab — the section is named as the document names it (TF-9)", () => {
  afterEach(() => vi.restoreAllMocks());

  it("a German UI over an English CV names the summary 'Profile', never 'Einleitung'", async () => {
    mockSections(ENGLISH_CV);
    const { onUnsavedChange } = renderTab("de");
    fireEvent.click(await screen.findByText("Profile"));
    expect(screen.queryByText("Einleitung")).toBeNull();
    // the unsaved-change dialog names the same section the same way
    fireEvent.change(await screen.findByTestId("section-textarea"), { target: { value: "Ops lead, changed" } });
    expect(onUnsavedChange).toHaveBeenLastCalledWith(true, "Profile");
  });

  it("a German CV names its own headings ('Profil', 'Kenntnisse')", async () => {
    mockSections([
      { ...ENGLISH_CV[0], heading: "Profil" },
      { ...ENGLISH_CV[1], heading: "Kenntnisse" },
    ]);
    renderTab("de");
    expect(await screen.findByText("Profil")).toBeTruthy();
    expect(screen.getByText("Kenntnisse")).toBeTruthy();
    expect(screen.queryByText("Fähigkeiten")).toBeNull();
  });

  it("falls back to the UI word only when the response carries no heading", async () => {
    mockSections([
      { section_id: "introduction", label: "Introduction", content: "Ops lead", has_override: false, gaps: [] },
      { section_id: "skills", label: "Skills", heading: "  ", content: "SAP PP", has_override: false, gaps: [] },
    ]);
    renderTab("de");
    expect(await screen.findByText("Einleitung")).toBeTruthy();
    expect(screen.getByText("Fähigkeiten")).toBeTruthy();
    expect(screen.queryByText("Introduction")).toBeNull();
  });

  it("the shared helper leaves an entry section's own label alone", () => {
    const t = (key: string, values?: Record<string, string>) => `${key}:${values?.name ?? ""}`;
    expect(
      sectionDisplayLabel({ section_id: "position::1", label: "Lead — Weberit", heading: "Profile" }, t),
    ).toBe("Lead — Weberit");
    expect(sectionDisplayLabel({ section_id: "introduction", label: "Introduction", heading: "Profile" }, t)).toBe(
      "Profile",
    );
  });
});
