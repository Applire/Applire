// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// #889 / #895 — network stubs for the two-language degree question and the education
// bullets, shared by the desktop and the phone lane. Synthetic data. Only the network
// is stubbed; every body the page sends is recorded.

import { expect, type Page } from "@playwright/test";

export const DE = "Diplom-Wirtschaftsingenieurin";
export const EN = "Graduate Industrial Engineer";
const NAMES = { section: "education", entry_id: "edu-1", field: "degree", de: DE, en: EN };
const LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2", "Muttersprache", "Nicht eintragen"];
export const QUESTION =
  "Du hast deine Diplomarbeit auf Englisch geschrieben. In deinem Profil steht noch kein Englischniveau. Wie gut ist dein Englisch heute?";

const PROFILE = {
  id: "profile-1",
  profile: {
    personal_info: { name: "Jana Beispiel" },
    work_experience: [],
    education: [
      {
        id: "edu-1", institution: "TU Musterstadt", degree: DE, field: "Logistik",
        start_date: "2008-10", end_date: "2014-03",
        bullets: ["Diplomarbeit auf Englisch über Lagerstandorte in Nordeuropa"],
      },
    ],
    skills: [], languages: [], projects: [],
  },
  completeness: 0.8, gaps: [], merge_conflicts: [],
  created_at: "2026-12-01T10:00:00Z", updated_at: "2026-12-01T10:00:00Z",
};

const CONFLICT = {
  conflict_id: "c-degree", shape: "scalar",
  outcomes: ["same_two_languages", "keep_current", "take_new", "keep_both"],
  entity_label: `${DE} @ TU Musterstadt`, section: "education", field: "degree",
  existing_value_display: DE, incoming_value_display: EN, incoming_source: "cv_upload",
  existing_language: "de", incoming_language: "en",
};

const HEALTH = {
  issues: [
    {
      id: "conflict:c-degree", thread: "conflict", delivery_class: "A", profile_mismatch_severity: "review",
      summary: "degree", ...CONFLICT,
    },
  ],
  completeness: { score: 0.8, gaps: [], field_gaps: [], missing_sections: [] },
};

export interface Wire {
  path: string;
  body: unknown;
}

interface Kept {
  profile: Record<string, unknown>;
  summary: () => unknown;
  remove: () => unknown;
}

export async function openProfile(page: Page, kept?: Kept): Promise<Wire[]> {
  const wire: Wire[] = [];
  const stub = (path: string, reply: (body: never) => unknown) =>
    page.route(`**${path}`, (route) => {
      const raw = route.request().postData();
      const body = raw ? JSON.parse(raw) : null;
      if (route.request().method() !== "GET") wire.push({ path: path.replace(/\*$/, ""), body });
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(reply(body as never)) });
    });
  await stub("/api/settings", () => ({ ui_language: "de" }));
  await stub("/api/profile", () => (kept ? { ...PROFILE, profile: kept.profile } : PROFILE));
  await stub("/api/profile/enrichment-history", () => []);
  await stub("/api/profile/import-summary", () => kept?.summary() ?? { record_id: null });
  if (kept) await stub("/api/profile/names/remove", kept.remove);
  await stub("/api/profile/health", () => HEALTH);
  await stub("/api/session/profile-review", () => ({
    session_id: "s1", first_question: "?", gaps_total: 2, gaps_remaining: 2, choices: null,
    current_conflict: CONFLICT, current_gap_id: "conflict:c-degree", follow_up_used: false,
  }));
  await stub("/api/session/s1/message", (body: { outcome?: string }) =>
    body.outcome
      ? {
          complete: false, question: QUESTION, choices: LEVELS, gaps_remaining: 1, current_conflict: null,
          current_gap_id: "confirmation:q", profile_updated_at: "t1",
          interpreted: { outcome: "same_two_languages", saved_names: NAMES },
          review_item: {
            kind: "language_level", entry_label: `${DE} · TU Musterstadt`, start_date: "2008-10", end_date: "2014-03",
            option_keys: ["A1", "A2", "B1", "B2", "C1", "C2", "native", "none"],
          },
        }
      : { complete: true, question: null, choices: null, gaps_remaining: 0, current_conflict: null },
  );
  await stub("/api/profile/names/swap", () => ({ ...PROFILE, updated_at: "t2" }));
  await stub("/api/profile/undo-last-merge", () => ({ restored: true, discarded_later_edits: false }));
  await stub("/api/profile/education*", (body) => ({
    ...PROFILE, updated_at: "t3", profile: { ...PROFILE.profile, education: body },
  }));
  await page.goto("/profile");
  await expect(page.getByTestId("health-panel")).toBeVisible({ timeout: 60000 });
  return wire;
}

/** Nothing of ``testId`` is cut off at the right edge. */
export async function fits(page: Page, testId: string) {
  const box = await page.getByTestId(testId).boundingBox();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(page.viewportSize()!.width);
}

export async function shot(page: Page, name: string) {
  const dir = process.env.R2_SHOTS_DIR;
  if (dir) await page.screenshot({ path: `${dir}/${name}.png` });
}

/** The whole walk: question → receipt → swap → undo → again → level question → chosen level. */
export async function walkReview(page: Page, lane: string) {
  const wire = await openProfile(page);
  await page.getByTestId("health-resolve").click();
  await expect(page.getByTestId("conflict-card")).toBeVisible();
  await expect(page.getByTestId("conflict-language-en")).toHaveText("Englisch");
  await fits(page, "conflict-card");
  await shot(page, `same-question-${lane}`);

  await page.getByTestId("conflict-outcome-same_two_languages").click();
  await expect(page.getByTestId("saved-names-de")).toHaveText(DE);
  await fits(page, "saved-names-card");
  await shot(page, `same-saved-${lane}`);

  await page.getByTestId("saved-names-swap").click();
  await expect(page.getByTestId("saved-names-de")).toHaveText(EN);
  await page.getByTestId("saved-names-undo").click();
  await expect(page.getByTestId("conflict-card")).toBeVisible();

  await page.getByTestId("conflict-outcome-same_two_languages").click();
  await page.getByTestId("saved-names-next").click();
  await expect(page.getByTestId("language-level-question")).toContainText(QUESTION);
  await expect(page.getByTestId("profile-review-answer")).toHaveCount(0);
  await fits(page, "language-level-question");
  await shot(page, `level-question-${lane}`);
  await page.getByTestId("language-level-C1").click();
  await expect(page.getByTestId("profile-review-done")).toBeVisible();

  expect(wire).toEqual([
    { path: "/api/session/profile-review", body: { issue_id: "conflict:c-degree" } },
    { path: "/api/session/s1/message", body: { outcome: "same_two_languages" } },
    { path: "/api/profile/names/swap", body: { section: "education", entry_id: "edu-1", field: "degree" } },
    { path: "/api/profile/undo-last-merge", body: { expected_updated_at: "t2" } },
    { path: "/api/session/profile-review", body: { issue_id: "conflict:c-degree" } },
    { path: "/api/session/s1/message", body: { outcome: "same_two_languages" } },
    { path: "/api/session/s1/message", body: { message: "C1" } },
  ]);
}

export async function editEducation(page: Page, lane: string) {
  const wire = await openProfile(page);
  await expect(page.getByTestId("education-bullets-0")).toContainText("Lagerstandorte in Nordeuropa");
  await page.getByTestId("education-entry-edit-0").click();
  await page.getByTestId("education-bullets-add").click();
  await page.getByTestId("education-bullets-item-1").fill("Auslandssemester in Göteborg");
  await page.getByTestId("education-bullets").scrollIntoViewIfNeeded();
  await fits(page, "education-bullets");
  await shot(page, `education-editor-${lane}`);
  await page.getByTestId("education-entry-save").click();
  await expect(page.getByTestId("education-entry-dialog")).toHaveCount(0);
  await expect(page.getByTestId("education-mismatch-notice")).toHaveCount(0);
  const sent = wire.at(-1)!.body as Array<{ bullets: string[] }>;
  expect(sent[0].bullets).toEqual([
    "Diplomarbeit auf Englisch über Lagerstandorte in Nordeuropa",
    "Auslandssemester in Göteborg",
  ]);
}

/** R2-12 — the last import kept two names from the English CV: told after the import and on
 *  the entry; one is swapped, one removed, and the block follows the stored profile. */
export async function walkSecondNames(page: Page, lane: string) {
  const role = {
    section: "work_experience", entry_id: "job-1", field: "role", entry_label: "Leiterin Logistik @ Cargonaut GmbH",
    de: "Leiterin Logistik", en: "Head of Logistics", added: "en", came_from: "en",
  };
  let kept = [{ ...NAMES, entry_label: `${DE} @ TU Musterstadt`, added: "en", came_from: "en" }, role];
  const wire = await openProfile(page, {
    profile: {
      ...PROFILE.profile,
      education: [{ ...PROFILE.profile.education[0], degree_aliases: [EN], names_by_language: { degree: { de: DE, en: EN } } }],
    },
    summary: () => ({
      record_id: "r1", timestamp: "2026-12-26T09:00:00Z", source: "cv_upload", file_name: "CV_Beispiel_EN.pdf",
      added_total: kept.length, groups: [], facts: [], matched: [], kept_separate: [], restated: [], not_applied_total: 0,
      second_names: kept,
    }),
    remove: () => {
      kept = [role];
      return PROFILE;
    },
  });
  const block = page.getByTestId("second-names-en");
  await block.scrollIntoViewIfNeeded();
  await expect(block).toContainText("Aus deinem englischen Lebenslauf übernommen");
  await expect(block).toContainText(EN);
  await fits(page, "second-names-en");
  await shot(page, `second-names-${lane}`);

  const line = page.getByTestId("entry-names-education");
  await line.scrollIntoViewIfNeeded();
  await expect(line).toContainText(`Auf Englisch: ${EN}`);
  await expect(page.getByTestId("alias-chip")).toHaveCount(0); // the line, no chip as well
  await fits(page, "entry-names-education");
  await shot(page, `entry-names-${lane}`);

  await block.getByTestId("second-name-remove").first().click();
  await expect(block).not.toContainText(EN);
  await expect(block).toContainText("Head of Logistics");
  await block.getByTestId("second-name-swap").click();
  await expect.poll(() => wire).toEqual([
    { path: "/api/profile/names/remove", body: { section: "education", entry_id: "edu-1", field: "degree" } },
    { path: "/api/profile/names/swap", body: { section: "work_experience", entry_id: "job-1", field: "role" } },
  ]);
}
