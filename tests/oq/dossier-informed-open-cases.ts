// tests/oq/dossier-informed-open-cases.ts

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire.
//
// Applire is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// Applire is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with Applire. If not, see <https://www.gnu.org/licenses/>.


import { test, expect } from "../support/auth-fixture";
import type { Page, TestInfo } from "@playwright/test";

/**
 * ADR-107 amended 2026-12-09 (DL-3 shape b at every web door, FMEA SF-WRITE.160): the
 * application dossier's „PDF öffnen" and the application page's letter button open a file
 * through the document page's pre-download notice while points are open, read at the
 * click (`ats-report`), never from the count the list loaded. Shared by the desktop spec
 * (`tests/oq/dossier-informed-open.spec.ts`) and the 390 px spec
 * (`tests/oq/mobile/dossier-informed-open.spec.ts`).
 */

const JOB_ID = "job-informed-0000-0000-0000-000000000001";
const APP_ID = "app-informed-0000-0000-0000-000000000001";
const FLOW_ID = "flow-informed-0000-0000-0000-000000000001";
const CV_HELD = "cv-informed-0000-0000-0000-000000000002";
const CV_CLEAN = "cv-informed-0000-0000-0000-000000000001";
const CL_ID = "cl-informed-0000-0000-0000-000000000001";

const APPLICATION = {
  id: APP_ID,
  job_analysis_id: JOB_ID,
  workflow_status: "completed",
  user_status: "tracking",
  company_name: "Rheinwerk Verpackungen GmbH",
  role_title: "Senior Software Engineer",
  notes: null,
  applied_at: null,
  deadline: null,
  source_url: null,
  submitted_cv_id: null,
  submitted_cover_letter_id: null,
  language_override: null,
  pinned_facts: [],
  flow_session_id: FLOW_ID,
  flow_current_step: "complete",
  created_at: "2026-09-01T10:00:00Z",
  updated_at: "2026-09-01T10:05:00Z",
  expires_at: "2028-09-01T10:05:00Z",
};

// The held CV's list count is MISSING (an older row, a re-check): only the click's read finds the points.
const CVS = [
  { cv_id: CV_HELD, status: "ready", template: "classic_german", created_at: "2026-09-01T10:04:00Z", document_language: "de", origin: "pipeline" },
  { cv_id: CV_CLEAN, status: "ready", template: "modern_swiss", created_at: "2026-08-30T09:00:00Z", document_language: "de", origin: "pipeline" },
];

const LETTER = {
  cover_letter_id: CL_ID,
  status: "ready",
  html_url: `/api/cover-letter/${CL_ID}/html`,
  pdf_url: `/api/cover-letter/${CL_ID}/pdf`,
  expires_at: "2028-09-01T10:05:00Z",
  letter_data: {},
  document_language: "de",
  open_points: 1,
};

const JOB = {
  id: JOB_ID,
  role_title: "Senior Software Engineer",
  company_name: "Rheinwerk Verpackungen GmbH",
  required_skills: ["Python"],
  nice_to_have_skills: [],
  keywords: [],
  seniority_level: "senior",
  company_culture_signals: [],
  language_requirement: "de",
  jd_language: "de",
  scope_requirements: [],
  raw_text_hash: "hash-informed-0001",
  source_url: null,
};

const KEYWORDS = { present: [], missing: [], missing_claimable: [], missing_honest_gap: [], present_unsupported: [], claimable_concepts: [] };

function held(lines: string[]) {
  return {
    document_id: CV_HELD,
    status: "ready",
    report: {
      checks: [
        {
          id: "terminal-review", status: "fail", details_key: "terminal-review-open",
          details_params: { count: lines.length }, delivery_class: "A", resolver: "decide_open",
          open_points_hash: "h".repeat(16),
          notes: lines.map((plain, i) => ({ kind: "finding", text: `f${i}`, plain, point: true })),
        },
      ],
      keywords: KEYWORDS,
    },
    review_state: null,
    audit_pending: false,
  };
}
const CLEAN = { document_id: CV_CLEAN, status: "ready", report: { checks: [], keywords: KEYWORDS }, review_state: null, audit_pending: false };

const json = (body: unknown) => ({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
const PDF = { status: 200, contentType: "application/pdf", body: "%PDF-1.4\n%mock\n" };

async function mockDossier(page: Page) {
  await page.route("**/api/profile/import-jobs**", (r) => r.fulfill(json([])));
  await page.route("**/api/profile/exists", (r) => r.fulfill(json({ exists: true, completeness_score: 0.86 })));
  await page.route("**/api/applications", (r) => r.fulfill(json({ items: [APPLICATION] })));
  await page.route(`**/api/applications/${APP_ID}`, (r) => r.fulfill(json(APPLICATION)));
  await page.route("**/api/cv?job_id=*", (r) => r.fulfill(json(CVS)));
  await page.route("**/api/cover-letter/by-job/**", (r) => r.fulfill(json(LETTER)));
  await page.route(`**/api/job/${JOB_ID}`, (r) => r.fulfill(json(JOB)));
  await page.route(`**/api/cv/${CV_HELD}/ats-report`, (r) =>
    r.fulfill(json(held(["Das Budget von 6 Mio. EUR steht so nicht im Profil.", "„SAP PP\" belegt das Profil nicht."]))),
  );
  await page.route(`**/api/cv/${CV_CLEAN}/ats-report`, (r) => r.fulfill(json(CLEAN)));
  await page.route(`**/api/cover-letter/${CL_ID}/ats-report`, (r) =>
    r.fulfill(json({ ...held(["Die Teamgröße steht so nicht im Profil."]), document_id: CL_ID })),
  );
  await page.route("**/api/cv/*/pdf", (r) => r.fulfill(PDF));
  await page.route("**/api/cover-letter/*/pdf", (r) => r.fulfill(PDF));
}

async function shoot(page: Page, testInfo: TestInfo, name: string) {
  const file = testInfo.outputPath(`${name}.png`);
  await page.screenshot({ path: file });
  await testInfo.attach(name, { path: file, contentType: "image/png" });
}

/** The row of the given CV version (the newest is first). */
const cvRow = (page: Page, index: number) => page.getByTestId("dossier-doc-row").nth(index);

export function defineInformedOpenCases(lane: "desktop" | "mobile") {
  const tap = lane === "mobile" ? "tap" : "click";

  test.describe(`SF-WRITE.160 — a dossier file opens through notice (b) (${lane})`, () => {
    test.beforeEach(async ({ page }) => {
      await mockDossier(page);
      await page.goto(`/applications/${APP_ID}`);
      await expect(page.getByTestId("dossier-documents-zone")).toBeVisible({ timeout: 15000 });
      await expect(page.getByTestId("dossier-doc-row")).toHaveCount(2);
    });

    test("CV with open points the list did not name: the notice names them, the file waits", async ({ page }, testInfo) => {
      const popups: string[] = [];
      page.on("popup", (p) => popups.push(p.url()));
      await cvRow(page, 0).getByTestId("dossier-doc-pdf")[tap]();

      const notice = page.getByTestId("predownload-notice");
      await expect(notice).toBeVisible();
      await expect(notice).toHaveAttribute("data-state", "open-points");
      await expect(page.getByTestId("predownload-points-list").locator("li")).toHaveCount(2);
      await shoot(page, testInfo, `dossier-cv-notice-${lane}`);
      expect(popups).toEqual([]);

      const popup = page.waitForEvent("popup");
      await page.getByTestId("predownload-download")[tap]();
      expect((await popup).url()).toContain(`/api/cv/${CV_HELD}/pdf`);
      await expect(notice).toHaveCount(0);
    });

    test("„Punkte ansehen\" opens THIS version's page, not the file", async ({ page }) => {
      await cvRow(page, 0).getByTestId("dossier-doc-pdf")[tap]();
      await page.getByTestId("predownload-show-points")[tap]();
      await page.waitForURL(`**/flow/${FLOW_ID}/cv?cv=${CV_HELD}`);
    });

    test("a clean version opens as before, with no notice", async ({ page }) => {
      const popup = page.waitForEvent("popup");
      await cvRow(page, 1).getByTestId("dossier-doc-pdf")[tap]();
      expect((await popup).url()).toContain(`/api/cv/${CV_CLEAN}/pdf`);
      await expect(page.getByTestId("predownload-notice")).toHaveCount(0);
    });

    test("the letter row's „PDF öffnen\" goes through the same notice", async ({ page }) => {
      const popups: string[] = [];
      page.on("popup", (p) => popups.push(p.url()));
      await page.getByTestId("dossier-cl-row").getByTestId("dossier-doc-pdf")[tap]();
      await expect(page.getByTestId("predownload-notice")).toHaveAttribute("data-state", "open-points");
      expect(popups).toEqual([]);
    });

    test("the application page's letter button goes through the same notice", async ({ page }, testInfo) => {
      const popups: string[] = [];
      page.on("popup", (p) => popups.push(p.url()));
      await page.getByTestId("application-cover-letter-open")[tap]();
      const notice = page.getByTestId("predownload-notice");
      await expect(notice).toHaveAttribute("data-state", "open-points");
      await shoot(page, testInfo, `application-letter-notice-${lane}`);
      expect(popups).toEqual([]);
      await page.getByTestId("predownload-show-points")[tap]();
      await page.waitForURL(`**/flow/${FLOW_ID}/cover-letter?letter=${CL_ID}`);
    });
  });
}
