// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * #891: every application card shows the match value of its comparison, or says
 * why there is none. Shared by the desktop and the 390 px lane. Mocked API.
 */

import { test, expect } from "../support/auth-fixture";
import { importStatus } from "../support/guided-start";
import type { Page, Route, TestInfo } from "@playwright/test";

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

const hoursAgo = (h: number) => new Date(Date.now() - h * 36e5).toISOString();

function application(n: number, over: Record<string, unknown>) {
  return {
    id: `app-${n}`, job_analysis_id: `job-${n}`, flow_session_id: `flow-${n}`,
    workflow_status: "analyzing", user_status: "tracking", updated_at: hoursAgo(n),
    comparison: null, comparison_error: null, match_score: null, match_inputs_changed: false,
    ...over,
  };
}

/** The four cards of the approved mock. */
const MOCK = [
  application(1, {
    role_title: "Projektleitung Logistik", company_name: "Nordhafen GmbH", workflow_status: "completed",
    comparison: "ready", match_score: 0.73, updated_at: hoursAgo(2),
  }),
  application(2, {
    role_title: "Teamleitung Lager", company_name: "Kessel & Söhne KG", workflow_status: "interviewing",
    comparison: "ready", match_score: 0.584, updated_at: hoursAgo(25),
  }),
  application(3, {
    role_title: "Leitung Einkauf", company_name: "Muster Maschinenbau AG", workflow_status: "none",
    flow_session_id: null, updated_at: hoursAgo(73),
  }),
  application(4, {
    role_title: "Supply Chain Managerin", company_name: "Beispiel Pharma GmbH", comparison: "waiting",
    updated_at: hoursAgo(0),
  }),
];

/** What the mock does not draw. */
const OTHER = [
  application(5, {
    role_title: "Leitung Qualitätssicherung und Prozessentwicklung (m/w/d)", company_name: "Beispielwerke Süd GmbH & Co. KG",
    workflow_status: "completed", cover_letter_ready: true, user_status: "applied",
    submitted_cv_id: "cv-1", submitted_cv_created_at: "2026-12-20T10:00:00Z",
    comparison: "ready", match_score: 0.655, match_inputs_changed: true,
  }),
  application(6, { role_title: "Einkäuferin", company_name: "Nordhafen GmbH", comparison: "running" }),
  application(7, {
    role_title: "Disponentin", company_name: "Muster Spedition", comparison: "failed",
    comparison_error: "provider_key_required",
  }),
  application(9, { role_title: "Schichtleitung", company_name: "Beispiel AG", workflow_status: "analyzing", comparison: "no_profile" }),
  application(8, { role_title: "Lagerleitung", company_name: "Beispiel AG", comparison: "ready", match_score: 0 }),
];

async function stub(page: Page, items: Record<string, unknown>[]) {
  const server = { items, comparisons: [] as unknown[], posts: [] as string[] };
  await page.route("**/api/settings", (r) => json(r, { ui_language: "de", ui_language_explicit: true }));
  await page.route("**/api/profile", (r) => json(r, { profile: { personal_info: { name: "Jana Berger" } } }));
  await page.route("**/api/profile/import-status", (r) => json(r, importStatus([], { comparisons: server.comparisons })));
  await page.route("**/api/applications", (r) => json(r, { items: server.items, total: server.items.length }));
  await page.route("**/api/applications/*/start", (r) => {
    server.posts.push(new URL(r.request().url()).pathname);
    server.items = server.items.map((a) =>
      a.id === "app-3" ? { ...a, workflow_status: "analyzing", flow_session_id: "flow-3", comparison: "running", updated_at: hoursAgo(0) } : a,
    );
    server.comparisons = [{ job_id: "job-3", flow_id: "flow-3", role_title: "x", company_name: null, state: "running" }];
    return json(r, server.items.find((a) => a.id === "app-3"));
  });
  await page.route("**/api/job/*/gap-jobs", (r) => {
    server.posts.push(new URL(r.request().url()).pathname);
    return json(r, { gap_job_id: "g", status: "processing", waits_for_files: false });
  });
  return server;
}

async function shoot(page: Page, testInfo: TestInfo, name: string) {
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
    .toBeLessThanOrEqual(0);
  const grid = page.getByTestId("applications-grid");
  const path = testInfo.outputPath(`${name}.png`);
  await grid.screenshot({ path });
  await testInfo.attach(name, { path, contentType: "image/png" });
}

export function defineCardMatchCases(lane: "desktop" | "mobile") {
  test.describe(`#891 match value on the application card (${lane})`, () => {
    const card = (page: Page, title: string) =>
      page.getByTestId("applications-grid").locator(":scope > *").filter({ hasText: title });

    test("number, no comparison, waiting for files", async ({ page }, testInfo) => {
      await stub(page, MOCK);
      await page.goto("/dashboard");
      await expect(card(page, "Projektleitung Logistik")).toContainText(/73 %\s*Übereinstimmung mit der Stelle/);
      await expect(card(page, "Teamleitung Lager").getByTestId("card-match-score")).toHaveText("58 %");
      const none = card(page, "Leitung Einkauf");
      await expect(none).toContainText("Noch kein Abgleich mit deinem Profil");
      await expect(none).not.toContainText("%");
      await expect(card(page, "Supply Chain Managerin")).toContainText("Abgleich startet, sobald deine Dateien gelesen sind");
      const box = await none.getByRole("button", { name: "Abgleich starten" }).boundingBox();
      expect(box!.height).toBeGreaterThanOrEqual(44);
      await shoot(page, testInfo, `cards-${lane}`);
    });

    test("changed profile, running, refused, zero", async ({ page }, testInfo) => {
      await stub(page, OTHER);
      await page.goto("/dashboard");
      const changed = card(page, "Leitung Qualitätssicherung");
      await expect(changed.getByTestId("card-match-score")).toHaveText("66 %");
      await expect(changed).toContainText("Dein Profil hat sich seit dieser Prüfung geändert.");
      await expect(card(page, "Einkäuferin")).toContainText("Abgleich läuft");
      await expect(card(page, "Disponentin")).toContainText("Dafür fehlt ein KI-Anbieter-Schlüssel.");
      await expect(card(page, "Disponentin").getByRole("button", { name: "Abgleich starten" })).toBeVisible();
      await expect(card(page, "Disponentin")).not.toContainText("hat nicht geklappt");
      await expect(card(page, "Schichtleitung")).toContainText("Noch kein Profil. Lade einen Lebenslauf hoch");
      await expect(card(page, "Schichtleitung").getByRole("button", { name: "Profil anlegen" })).toBeVisible();
      await expect(card(page, "Lagerleitung").getByTestId("card-match-score")).toHaveText("0 %");
      await shoot(page, testInfo, `cards-other-${lane}`);
    });

    test("start a comparison by keyboard, stay, see the number arrive", async ({ page }) => {
      const server = await stub(page, MOCK);
      await page.goto("/dashboard");
      const einkauf = card(page, "Leitung Einkauf");
      await einkauf.getByRole("button", { name: "Abgleich starten" }).focus();
      await page.keyboard.press("Enter");
      await expect(einkauf).toContainText("Abgleich läuft");
      expect(server.posts).toEqual(["/api/applications/app-3/start", "/api/job/job-3/gap-jobs"]);
      server.items = server.items.map((a) => (a.id === "app-3" ? { ...a, comparison: "ready", match_score: 0.41 } : a));
      server.comparisons = [];
      await expect(einkauf.getByTestId("card-match-score")).toHaveText("41 %");
      await expect(page).toHaveURL(/\/dashboard$/);
      await einkauf.getByRole("button", { name: "Öffnen" }).click();
      await expect(page).toHaveURL(/\/applications\/app-3$/);
    });
  });
}
