// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// #786 L-3 (founder ruling 2026-10-22, option A) — mobile lane (390x844): the same
// card (a step of the review since ADR-099 cl. 7, #892: the panel below the preview), short title, buttons reachable, no horizontal overflow,
// and the preview keeps most of the screen. page.route() mocks — no backend.
import { test, expect } from "../../support/auth-fixture";
import type { Page } from "@playwright/test";
import { setupPageOverflowMocks, PO_FLOW_ID, PO_CV_ID } from "../../support/cv-page-overflow-mocks";

/**
 * #892: the preview is fetched as `/html?edit_targets=true`, which the shared mock's exact `/html`
 * glob no longer matches. The review reads three reports the shared mock leaves unrouted; a report
 * that is not served is a counted "not checked" step of its own (ADR-099 cl. 2) and would stand in
 * front of the page-length card. Serve them clean, so the card is the one step under test.
 */
async function stubPreviewAndReports(page: Page) {
  const json = (body: unknown) => ({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  await page.route(`**/api/cv/${PO_CV_ID}/html*`, (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "<html><body><h1>Jörg Müller</h1></body></html>" }),
  );
  await page.route(`**/api/cv/${PO_CV_ID}/ats-report`, (route) =>
    route.fulfill(
      json({
        report: {
          checks: [{ id: "contact-0", status: "pass" }],
          keywords: { present: [], missing: [], missing_claimable: [], missing_honest_gap: [], present_unsupported: [], claimable_concepts: [] },
        },
        review_state: {},
      }),
    ),
  );
  await page.route(`**/api/cv/${PO_CV_ID}/truthfulness-report`, (route) =>
    route.fulfill(json({ report: { version: "2", document_kind: "cv", claims: [], counts: {}, stated_limit: "" } })),
  );
  await page.route(`**/api/cv/${PO_CV_ID}/critic-report`, (route) =>
    route.fulfill(json({ report: { ran: true, mount: "cv", advisories: [], dropped_citations: 0 } })),
  );
}

test.describe("CV x+1 card (mobile 390x844)", () => {
  test("short title, tap to cut, no overflow, preview stays usable", async ({ page }, testInfo) => {
    const { posts } = await setupPageOverflowMocks(page);
    await stubPreviewAndReports(page);
    await page.goto(`/flow/${PO_FLOW_ID}/cv`);

    // The preview keeps its part of the screen; the card is no longer above it. #892: one DOM —
    // the panel's tabs stand below the preview, and Prüfung is the one open on arrival.
    await expect(page.getByTestId("sidebar-tab-review")).toBeVisible({ timeout: 15000 });
    // #892 design: the frame gives the preview its own band (a third of the height, 150 px at least)
    // above the panel's tabs; the card is a step INSIDE the panel and takes nothing from it.
    const column = (await page.getByTestId("document-preview-column").boundingBox())!;
    expect(column.height).toBeGreaterThanOrEqual(150);
    await expect(page.getByTestId("cv-iframe")).toBeVisible();

    // ADR-099 cl. 7: the card is a step of the review — on the phone, the panel below the preview.
    await page.getByTestId("sidebar-tab-review").tap();
    const sheet = page.getByTestId("sidebar-body");
    const card = sheet.getByTestId("cv-page-overflow-card");
    await expect(card).toBeVisible({ timeout: 15000 });
    await expect(card.getByRole("heading")).toHaveText(/3 pages instead of 2$/, { useInnerText: true });
    await sheet.getByTestId("cv-page-overflow-cut").scrollIntoViewIfNeeded();
    await expect(sheet.getByTestId("cv-page-overflow-keep")).toBeInViewport();
    await expect(sheet.getByTestId("cv-page-overflow-cut")).toBeInViewport();

    const overflow = await page.evaluate(() => ({
      scrollWidth: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth),
      innerWidth: window.innerWidth,
    }));
    expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.innerWidth);

    await page.screenshot({ path: testInfo.outputPath("cv-page-overflow-mobile.png") });

    await sheet.getByTestId("cv-page-overflow-cut").tap();
    await expect(sheet.getByTestId("cv-page-overflow-done")).toContainText("Cut to 2 pages");
    expect(posts).toEqual([{ choice: "cut" }]);
    await page.screenshot({ path: testInfo.outputPath("cv-page-overflow-mobile-cut.png") });
  });

  // R-1: the role menu inside the review sheet — reachable, no horizontal overflow.
  test("nothing to cut: role menu in the sheet, preview, apply, no overflow", async ({ page }) => {
    const { posts } = await setupPageOverflowMocks(page, { scenario: "nothing-to-cut" });
    await stubPreviewAndReports(page);
    await page.goto(`/flow/${PO_FLOW_ID}/cv`);
    await expect(page.getByTestId("sidebar-tab-review")).toBeVisible({ timeout: 15000 });
    await page.getByTestId("sidebar-tab-review").tap();
    const sheet = page.getByTestId("sidebar-body");
    const card = sheet.getByTestId("cv-page-overflow-card");
    await expect(card).toBeVisible({ timeout: 15000 });

    await card.getByTestId("cv-page-overflow-pick").tap();
    const roles = card.getByTestId("cv-page-overflow-role");
    await expect(roles).toHaveCount(3);
    await roles.nth(0).scrollIntoViewIfNeeded();
    await roles.nth(0).getByRole("checkbox").check();
    await roles.nth(1).getByRole("checkbox").check();
    await expect(card.getByTestId("cv-page-overflow-preview")).toContainText("With this selection: 2 pages", {
      timeout: 10000,
    });
    await card.getByTestId("cv-page-overflow-apply").scrollIntoViewIfNeeded();
    await expect(card.getByTestId("cv-page-overflow-apply")).toBeInViewport();

    const overflow = await page.evaluate(() => ({
      scrollWidth: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth),
      innerWidth: window.innerWidth,
    }));
    expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.innerWidth);

    await card.getByTestId("cv-page-overflow-apply").tap();
    await expect(sheet.getByTestId("cv-page-overflow-done")).toContainText("Shortened to 2 pages");
    expect(posts).toEqual([{ choice: "cut", roles: [2, 3] }]);
  });
});
