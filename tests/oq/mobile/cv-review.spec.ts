// tests/oq/mobile/cv-review.spec.ts

// Copyright (C) 2024-2026 Tobias Rosenbaum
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

import { test, expect } from "../../support/auth-fixture";

/**
 * Mobile CV review — OQ Tests (US227, 390x844)
 *
 * Covers US226 as rebuilt by #892 (ADR-081 amended 2026-12-25): ONE DOM at every
 * width. The command bar and its bottom sheets are gone; below `md` the same
 * panel stands under the preview with its tabs (Prüfung · Bearbeiten · Aktionen)
 * and the download in its footer. Asserts each tab shows its surface, the download
 * flow runs, and that the document workspace has no horizontal body overflow at 390px.
 *
 * Uses page.route() mocks — does NOT require a running backend.
 */

const FLOW_ID = "flow-mobile-cv-0000-0000-0000-00000001";
const CV_ID = "cv-mobile-0000-0000-0000-000000000002";
const JOB_ID = "job-mobile-cv-0000-0000-0000-00000003";

const MOCK_FLOW_STATE = {
  job_id: JOB_ID,
  job_summary: { role_title: "Senior Software Engineer" },
  gap_summary: {
    match_score: 0.87,
    gaps: [{ id: "gap-1", label: "Cloud Experience" }],
    sections: [
      {
        section_id: "intro",
        label: "Introduction",
        content: "Erfahrener Entwickler",
        has_override: false,
        gaps: [{ id: "gap-1", label: "Cloud Experience" }],
      },
    ],
  },
  cv_summary: {
    cv_id: CV_ID,
    pdf_url: `http://localhost:8001/api/cv/${CV_ID}/pdf`,
    expires_at: new Date(Date.now() + 86_400_000).toISOString(),
  },
};

const MOCK_CV_HTML = `<html><body>
  <h1>Max Mustermann</h1>
  <p>Senior Software Engineer</p>
</body></html>`;

const MOCK_ATS_REPORT = {
  report: {
    checks: [
      { id: "contact-name", status: "pass" },
      { id: "skills", status: "pass" },
      { id: "reading-order", status: "fail", details: null },
    ],
    keywords: {
      present: ["TypeScript", "React"],
      missing: ["Kubernetes"],
      missing_claimable: [],
      missing_honest_gap: ["Kubernetes"],
    },
  },
};

// E057/ADR-079 clause 4 groundwork (#629, story #637): a not_applicable
// check must render distinguishably in the mobile ATS sheet and must never
// inflate the pass-count badge. No producer constructs one in a real report
// yet — this is a synthetic fixture, same status as MOCK_ATS_REPORT above.
const MOCK_ATS_REPORT_WITH_NOT_APPLICABLE = {
  report: {
    checks: [
      { id: "contact-name", status: "pass" },
      { id: "skills", status: "pass" },
      {
        id: "page-length",
        status: "not_applicable",
        details: "page count is not defined for this export format",
      },
    ],
    keywords: {
      present: ["TypeScript", "React"],
      missing: [],
      missing_claimable: [],
      missing_honest_gap: [],
    },
  },
};

// US228: ContentTab(variant="sections") is the only consumer of
// GET /api/cv/{id}/sections, and it was never mocked here — the Fine-tune sheet
// therefore rendered ContentTab's LOAD-ERROR state, and the old assertion
// (a degraded notice sitting above it) passed anyway. Mocking it is what makes
// "the editing surface is real on mobile" a claim this lane can actually check.
const MOCK_SECTIONS = {
  sections: [
    {
      section_id: "intro",
      label: "Introduction",
      content: "Erfahrene Senior Software Engineerin mit zwölf Jahren in verteilten Systemen.",
      has_override: false,
      gaps: [],
    },
    {
      section_id: "pos-1",
      label: "Senior Engineer — SAP",
      content: "Migration von 40 Legacy-Diensten nach Kubernetes.",
      has_override: true,
      gaps: [],
    },
  ],
  general_gaps: [],
};

async function setupCvMocks(page: import("@playwright/test").Page) {
  await page.route(`**/api/cv/${CV_ID}/sections`, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(MOCK_SECTIONS) })
  );
  await page.route(`**/api/flow/${FLOW_ID}/state`, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(MOCK_FLOW_STATE) })
  );
  await page.route(`**/api/cv/${CV_ID}/html*`, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: MOCK_CV_HTML })
  );
  await page.route(`**/api/cv/${CV_ID}/ats-report`, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(MOCK_ATS_REPORT) })
  );
  await page.route(`**/api/cv/${CV_ID}/profile-diff`, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [], grounded: true }) })
  );
  // ADR-099 cl. 2 / T-U: a producer that does not answer is a counted
  // "Nicht geprüft" row — so the fixture says both ran, clean.
  await page.route(`**/api/cv/${CV_ID}/truthfulness-report`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ report: { version: "2", document_kind: "cv", claims: [], counts: {}, stated_limit: "" } }),
    })
  );
  await page.route(`**/api/cv/${CV_ID}/critic-report`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ report: { ran: true, mount: "cv", advisories: [], dropped_citations: 0 } }),
    })
  );
}

test.describe("Mobile CV review — the panel under the preview (390x844)", () => {
  test.beforeEach(async ({ page }) => {
    await setupCvMocks(page);
  });

  test("the panel's tabs and the download render with no horizontal overflow", async ({ page }, testInfo) => {
    await page.goto(`/flow/${FLOW_ID}/cv`);

    await expect(page.getByTestId("sidebar-tab-review")).toBeVisible({ timeout: 10000 });
    await expect(page.getByTestId("sidebar-tab-edit")).toBeVisible();
    await expect(page.getByTestId("sidebar-tab-actions")).toBeVisible();
    await expect(page.getByTestId("document-nav-cv")).toBeVisible();
    await expect(page.getByTestId("document-nav-cover-letter")).toBeVisible();
    await expect(page.getByTestId("document-download-btn")).toBeVisible();
    // The command bar and the second mount of the review are gone: one DOM.
    await expect(page.getByTestId("mobile-command-bar")).toHaveCount(0);
    await expect(page.getByTestId("command-sheet")).toHaveCount(0);
    await expect(page.getByTestId("refinement-sidebar")).toHaveCount(1);
    await expect(page.getByTestId("refinement-sidebar")).toBeVisible();

    const overflow = await page.evaluate(() => ({
      scrollWidth: document.body.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.innerWidth);

    await page.screenshot({ path: testInfo.outputPath("cv-review-mobile-390x844.png"), fullPage: true });
    await testInfo.attach("cv-review-mobile-390x844", {
      path: testInfo.outputPath("cv-review-mobile-390x844.png"),
      contentType: "image/png",
    });
  });

  test("the Review tab shows the decision badge and the report's one step", async ({ page }, testInfo) => {
    await page.goto(`/flow/${FLOW_ID}/cv`);
    await expect(page.getByTestId("sidebar-tab-review")).toBeVisible({ timeout: 10000 });

    // ADR-099 cl. 3: ONE number on the tab badge — the A+U rows the headline
    // counts (here the failed, unclassified reading-order check, counted as its
    // fallback row), never the passed checks; the second amber badge is gone.
    // TF-9: with no point to decide the badge names the rows to look at, marked so.
    const badge = page.getByTestId("sidebar-tab-review").getByTestId("tab-badge-review");
    await expect(badge).toHaveText("1", { timeout: 5000 });
    await expect(badge).toHaveAttribute("data-kind", "look");
    await expect(page.getByTestId("command-ats-decision-badge")).toHaveCount(0);
    await expect(page.getByTestId("command-ats-badge")).toHaveCount(0);

    // E058/ADR-081 cl. 7: the SAME live ReviewSurface at every width — the tab is open on arrival.
    const body = page.getByTestId("sidebar-body");
    await expect(body.getByTestId("review-surface")).toBeVisible();
    await expect(body.getByTestId("review-verdict")).toHaveAttribute("data-count", "1");
    await expect(body.getByTestId("review-step")).toHaveCount(1);

    await page.screenshot({ path: testInfo.outputPath("cv-review-ats-sheet.png"), fullPage: true });
    await testInfo.attach("cv-review-ats-sheet", {
      path: testInfo.outputPath("cv-review-ats-sheet.png"),
      contentType: "image/png",
    });
  });

  // E057/ADR-079 clause 4 groundwork (#629, story #637): the third check
  // state renders distinguishably in the real mobile panel and never inflates the pass-count badge.
  test("the review renders a not_applicable check distinctly and never inflates the pass badge", async ({
    page,
  }, testInfo) => {
    // Overrides the beforeEach mock for this one test — Playwright routes
    // registered later win, so this replaces MOCK_ATS_REPORT for this test only.
    await page.route(`**/api/cv/${CV_ID}/ats-report`, (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(MOCK_ATS_REPORT_WITH_NOT_APPLICABLE),
      })
    );

    await page.goto(`/flow/${FLOW_ID}/cv`);
    await expect(page.getByTestId("sidebar-tab-review")).toBeVisible({ timeout: 10000 });

    // T-1: no failed check and nothing to decide → no badge at all; a
    // not_applicable check never becomes a count (the fold #637 prevents).
    const body = page.getByTestId("sidebar-body");
    // ADR-099: group 4 is gone; a not_applicable check is neither a row nor a
    // pass — it is not counted anywhere (and page length has ONE place, the card).
    await expect(body.getByTestId("review-verdict")).toHaveAttribute("data-count", "0", { timeout: 10000 });
    await expect(page.getByTestId("tab-badge-review")).toHaveCount(0);
    await expect(page.getByTestId("command-ats-decision-badge")).toHaveCount(0);
    await expect(body.getByTestId("review-fallback-page-length")).toHaveCount(0);
    await expect(body.getByTestId("review-step")).toHaveCount(0);

    await page.screenshot({
      path: testInfo.outputPath("cv-review-ats-sheet-not-applicable.png"),
      fullPage: true,
    });
    await testInfo.attach("cv-review-ats-sheet-not-applicable", {
      path: testInfo.outputPath("cv-review-ats-sheet-not-applicable.png"),
      contentType: "image/png",
    });
  });

  // ADR-090 cl. 1 (phone, #892): the place of the step on screen is marked in the
  // preview AS SOON AS the step shows. There is no "Show me where" to tap, no phone
  // locate view and no hidden command sheet — the review stays where it is.
  test("the step marks its place in the preview by itself", async ({ page }) => {
    await page.route(`**/api/cv/${CV_ID}/ats-report`, (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          report: {
            checks: [
              { id: "contact-name", status: "pass" },
              { id: "skills", status: "pass" },
            ],
            keywords: {
              present: ["TypeScript", "React"],
              missing: [],
              missing_claimable: [],
              missing_honest_gap: [],
              present_unsupported: ["Kubernetes"],
              present_unsupported_matches: { Kubernetes: [{ form: "Kubernetes", stem: false }] },
              claimable_concepts: [],
            },
          },
        }),
      })
    );
    await page.route(`**/api/cv/${CV_ID}/html*`, (route) =>
      route.fulfill({
        status: 200,
        contentType: "text/html",
        body: `<html><body><h1>Max Mustermann</h1><p>Senior Software Engineer</p><p>Kubernetes migration lead.</p></body></html>`,
      })
    );

    await page.goto(`/flow/${FLOW_ID}/cv`);
    const body = page.getByTestId("sidebar-body");
    await expect(body.getByTestId("review-card")).toBeVisible({ timeout: 10000 });
    await expect(body.getByTestId("review-action-locate")).toHaveCount(0);

    const frame = page.frameLocator('iframe[data-testid="cv-iframe"]');
    await expect(frame.locator("mark[data-applire-hit]")).toHaveCount(1);
    await expect(frame.locator("mark[data-applire-current]")).toHaveCount(1);
    // The old phone locate view is gone; the review stays on screen.
    await expect(page.getByTestId("review-phone-locate")).toHaveCount(0);
    await expect(page.getByTestId("review-locate-back")).toHaveCount(0);
    await expect(body.getByTestId("review-card")).toBeVisible();
  });

  // US228 (E040): the editing surface on the phone is the real one — the old
  // "editing is optimised for a larger screen" notice stays retired. This asserts
  // its ABSENCE: a leftover would render as its own key name (next-intl does not
  // throw on a missing key) and no other test would see it.
  test("the Edit tab opens the real editing surface with no degraded disclaimer", async ({ page }) => {
    await page.goto(`/flow/${FLOW_ID}/cv`);
    await expect(page.getByTestId("sidebar-tab-edit")).toBeVisible({ timeout: 10000 });

    await page.getByTestId("sidebar-tab-edit").tap();
    const body = page.getByTestId("sidebar-body");
    await expect(body.getByTestId("command-finetune-degraded")).toHaveCount(0);
    await expect(body.getByText("Introduction")).toBeVisible({ timeout: 5000 });
  });

  // #789 line (mobile Feinschliff draft loss, ADR-081 cl. 7 amended 2026-10-22):
  // leaving the Edit tab with an unsaved section draft asks first — Stay keeps the
  // draft in the open editor, Discard goes on to the tab chosen (#892: the tab strip
  // replaces the sheet's close button).
  test("leaving the Edit tab with an unsaved draft asks first", async ({ page }, testInfo) => {
    await page.goto(`/flow/${FLOW_ID}/cv`);
    await expect(page.getByTestId("sidebar-tab-edit")).toBeVisible({ timeout: 10000 });
    await page.getByTestId("sidebar-tab-edit").tap();
    const body = page.getByTestId("sidebar-body");
    await body.getByText("Introduction").first().tap();
    const textarea = page.getByTestId("section-textarea");
    await expect(textarea).toBeVisible({ timeout: 5000 });
    await textarea.fill("Ein Entwurf, der nicht verloren gehen darf.");

    await page.getByTestId("sidebar-tab-review").tap();
    const dialog = page.getByTestId("edit-unsaved-dialog");
    await expect(dialog).toBeVisible({ timeout: 5000 });
    await expect(dialog.getByTestId("edit-unsaved-discard")).toBeInViewport();
    await page.screenshot({ path: testInfo.outputPath("cv-finetune-unsaved-dialog.png") });
    await testInfo.attach("cv-finetune-unsaved-dialog", {
      path: testInfo.outputPath("cv-finetune-unsaved-dialog.png"),
      contentType: "image/png",
    });

    await page.getByTestId("edit-unsaved-stay").tap();
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId("sidebar-tab-edit")).toHaveAttribute("aria-selected", "true");
    await expect(textarea).toHaveValue("Ein Entwurf, der nicht verloren gehen darf.");

    await page.getByTestId("sidebar-tab-review").tap();
    await expect(dialog).toBeVisible({ timeout: 5000 });
    await page.getByTestId("edit-unsaved-discard").tap();
    await expect(dialog).toBeHidden({ timeout: 5000 });
    await expect(page.getByTestId("sidebar-tab-review")).toHaveAttribute("aria-selected", "true");
  });

  // US228 — the whole reason the disclaimer could go. Drives edit -> save at
  // 390 px: the editor opens, Save is inert until something actually changed,
  // the scope prompt covers the VIEWPORT (it is `fixed` and not portalled, so a
  // transform-trapped ancestor would dim only the panel), and the PATCH lands.
  test("a section can be edited and saved from the phone", async ({ page }, testInfo) => {
    let patched: { method: string; body: string | null } | null = null;
    await page.route(`**/api/cv/${CV_ID}/sections/*`, (route) => {
      patched = { method: route.request().method(), body: route.request().postData() };
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ html: MOCK_CV_HTML, overrides_applied: ["intro"], resolved_gaps: [] }),
      });
    });

    await page.goto(`/flow/${FLOW_ID}/cv`);
    await expect(page.getByTestId("sidebar-tab-edit")).toBeVisible({ timeout: 10000 });
    await page.getByTestId("sidebar-tab-edit").tap();
    const body = page.getByTestId("sidebar-body");

    await body.getByText("Introduction").first().tap();
    const textarea = page.getByTestId("section-textarea");
    await expect(textarea).toBeVisible({ timeout: 5000 });

    // Inert until a real change — the guard against a fat-fingered save.
    await expect(page.getByTestId("section-save")).toBeDisabled();
    // #892: "Abbrechen" is never inert.
    await expect(page.getByTestId("section-cancel")).toBeEnabled();
    await textarea.tap();
    await textarea.fill("Auf dem Handy bearbeitet — zwölf Jahre in verteilten Systemen.");
    await expect(page.getByTestId("section-save")).toBeEnabled();

    // The action row must be reachable at the height a 844 px phone actually leaves
    // while its keyboard is up: `vh` does not shrink for the keyboard, so a Save button
    // below the fold at typing time is a Save button behind the keyboard.
    await page.setViewportSize({ width: 390, height: 500 });
    await page.getByTestId("section-save").scrollIntoViewIfNeeded();
    const save = await page.getByTestId("section-save").boundingBox();
    expect(save).not.toBeNull();
    expect(save!.y + save!.height, "Save row sits behind the keyboard").toBeLessThanOrEqual(500);
    await page.setViewportSize({ width: 390, height: 844 });

    await page.getByTestId("section-save").tap();
    const scopeButton = page.getByTestId("save-cv-only-btn");
    await expect(scopeButton).toBeVisible({ timeout: 5000 });
    const overlay = await page.evaluate(() => {
      const el = document.querySelector('[data-testid="save-cv-only-btn"]')?.closest(".fixed");
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { width: Math.round(r.width), height: Math.round(r.height) };
    });
    expect(overlay).toEqual({ width: 390, height: 844 });

    await page.screenshot({ path: testInfo.outputPath("cv-finetune-save-scope.png"), fullPage: true });
    await testInfo.attach("cv-finetune-save-scope", {
      path: testInfo.outputPath("cv-finetune-save-scope.png"),
      contentType: "image/png",
    });

    await scopeButton.tap();
    await expect.poll(() => patched?.method, { timeout: 5000 }).toBe("PATCH");
    expect(patched!.body).toContain("Auf dem Handy bearbeitet");
    // Saved means saved: the unsaved flag clears and Save goes inert again.
    await expect(page.getByTestId("section-save")).toBeDisabled({ timeout: 5000 });
  });

  test("Download PDF triggers the pre-download notice then the download", async ({ page }) => {
    let pdfFetched = false;
    await page.route(`**/api/cv/${CV_ID}/pdf`, (route) => {
      pdfFetched = true;
      route.fulfill({
        status: 200,
        contentType: "application/pdf",
        headers: { "Content-Disposition": 'attachment; filename="lebenslauf-test.pdf"' },
        body: Buffer.from("%PDF-1.4 mock content"),
      });
    });

    await page.goto(`/flow/${FLOW_ID}/cv`);
    await expect(page.getByTestId("document-download-btn")).toBeVisible({ timeout: 10000 });

    await page.getByTestId("document-download-btn").tap();
    const notice = page.getByTestId("predownload-notice");
    await expect(notice).toBeVisible({ timeout: 10000 });

    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByTestId("predownload-download").tap(),
    ]);

    expect(download).toBeTruthy();
    expect(pdfFetched).toBe(true);
  });
});
