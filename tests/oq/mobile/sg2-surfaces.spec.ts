// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * Sorbet SG2-F OQ (mobile, 390x844): the scenes of tests/oq/sg2-surfaces.spec.ts on a
 * phone — the review's position line in the panel under the preview (GB-20, SG-4; #892: no
 * command bar, no sheet, one step at a time) with the optional
 * note (GB-26, SG-8), the denial check on the card of stored no answers and in the
 * interview (GB-22, SG-2 / SG-6), an import tried twice (SG-9), and a document whose
 * saved edit is still being re-checked (F-8). No horizontal overflow. page.route()
 * mocks only.
 */
import { ADMIN_USER, expect, test } from "../../support/auth-fixture";
import type { Page } from "@playwright/test";
import { answerOnce, stubInterview } from "../interview-receipt-fixtures";
import {
  FLOW_ID, denialCheckTurn, shot, stubCvRecheck, stubCvReview, stubDenialProfile, stubImportRetried,
} from "../sg2-surfaces-fixtures";
import { FLOW_ID as EDIT_FLOW_ID, stubDocuments } from "../edit-tab-stub";

async function openSheet(page: Page) {
  await page.goto(`/flow/${FLOW_ID}/cv`);
  await expect(page.getByTestId("sidebar-tab-review")).toBeVisible({ timeout: 30_000 });
  // #892: ONE DOM — the review is the tab open on arrival, below the preview.
  const sheet = page.getByTestId("sidebar-body");
  await expect(sheet.getByTestId("review-verdict")).toBeVisible({ timeout: 10_000 });
  return sheet;
}

async function noOverflow(page: Page) {
  const o = await page.evaluate(() => ({ sw: document.body.scrollWidth, iw: window.innerWidth }));
  expect(o.sw).toBeLessThanOrEqual(o.iw);
}

test.describe("GB-20 — the position line in the phone's review", () => {
  test("both kinds: the points to decide, then the rest to look at behind one button", async ({ page }) => {
    await stubCvReview(page, "truth-points-agent+language");
    const sheet = await openSheet(page);
    await expect(sheet.getByTestId("review-verdict")).toHaveText("Point 1 of 2");
    await expect(sheet.getByTestId("review-look-more")).toBeVisible();
    await sheet.getByTestId("review-look-more").tap();
    await expect(sheet.getByTestId("review-verdict")).toHaveText(/^To look at/);
    await noOverflow(page);
    await shot(page, "sg2-headline-both-en-mobile");
  });

  test.describe("German", () => {
    test.use({ authUser: { ...ADMIN_USER, ui_language: "de" } });

    test("only to decide, and only to look at", async ({ page }) => {
      await stubCvReview(page, "truth-points-agent", { lang: "de" });
      let sheet = await openSheet(page);
      await expect(sheet.getByTestId("review-verdict")).toHaveText("Punkt 1 von 2");
      await expect(sheet.getByTestId("review-look-more")).toHaveCount(0);
      await shot(page, "sg2-headline-hold-de-mobile");

      await page.unrouteAll({ behavior: "ignoreErrors" });
      await stubCvReview(page, "language", { lang: "de", note: { key: "cv.missing_terms", subjects: ["Kubernetes", "Terraform"] } });
      sheet = await openSheet(page);
      await expect(sheet.getByTestId("review-verdict")).toHaveText(/^Zum Ansehen/);
      await expect(sheet.getByTestId("review-step")).toHaveAttribute("data-decide", "false");
      await expect(sheet.getByTestId("review-missing-terms")).toContainText("verwendet sie aber nicht wörtlich: Kubernetes, Terraform.");
      await noOverflow(page);
      await shot(page, "sg2-headline-look-note-de-mobile");
    });
  });
});

test.describe("GB-22 — the denial check on a phone", () => {
  test.describe("German", () => {
    test.use({ authUser: { ...ADMIN_USER, ui_language: "de" } });

    test("asked, then confirmed with badge and Wiederherstellen", async ({ page }) => {
      await stubDenialProfile(page, "de");
      await page.goto("/profile");
      const card = page.getByTestId("denied-concepts");
      await expect(card.getByTestId("denial-check-ask")).toBeVisible({ timeout: 30_000 });
      await card.scrollIntoViewIfNeeded();
      await expect(card.getByTestId("denial-check-confirm_no")).toHaveText("Stimmt, nie mit Django gearbeitet");
      await noOverflow(page);
      await shot(page, "sg2-denial-asked-de-mobile");
      await card.getByTestId("denial-check-confirm_no").tap();
      await expect(card.getByTestId("denial-check-badge")).toHaveText("Nie damit gearbeitet");
      await expect(card.getByTestId("denial-check-restore")).toBeEnabled();
      await noOverflow(page);
      await shot(page, "sg2-denial-confirmed-de-mobile");
    });

    test("the interview's question with its two buttons", async ({ page }) => {
      await page.route("**/api/settings", (r) =>
        r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ui_language: "de", ui_language_explicit: true, dismissed_explainers: [] }) }),
      );
      await stubInterview(page, denialCheckTurn("de"));
      await answerOnce(page);
      const card = page.getByTestId("confirmation-card");
      await expect(card.getByRole("button")).toHaveText([
        "Stimmt, nie mit Django gearbeitet",
        "Doch, ich habe mit Django gearbeitet",
      ]);
      await noOverflow(page);
      await shot(page, "sg2-interview-denial-de-mobile");
    });
  });

  test("'No, I did work with …' on a phone: nothing changed", async ({ page }) => {
    await stubDenialProfile(page, "en");
    await page.goto("/profile");
    const card = page.getByTestId("denied-concepts");
    await expect(card.getByTestId("denial-check-ask")).toBeVisible({ timeout: 30_000 });
    await card.getByTestId("denial-check-worked_with").tap();
    await expect(card.getByTestId("denial-check-receipt")).toHaveText("Nothing changed: Django stays in your profile.");
    await noOverflow(page);
    await shot(page, "sg2-denial-takenback-en-mobile");
  });
});

test.describe("SG-9 — an import tried twice, on a phone", () => {
  test.use({ authUser: { ...ADMIN_USER, ui_language: "de" } });

  test("the German line names the second try", async ({ page }) => {
    await stubImportRetried(page, "de");
    await page.goto("/profile");
    await expect(page.getByTestId("main-file-input")).toHaveCount(1, { timeout: 30_000 });
    await page.getByTestId("main-file-input").setInputFiles({
      name: "lebenslauf.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 synthetic"),
    });
    await expect(
      page.getByText(
        "Wir konnten diesen Lebenslauf nicht rechtzeitig fertig einlesen, auch nicht beim zweiten Versuch — es wurde nichts geändert. Bitte versuche es später erneut.",
      ),
    ).toBeVisible({ timeout: 15_000 });
    await noOverflow(page);
    await shot(page, "sg2-import-retried-de-mobile");
  });
});

test.describe("F-8 — a re-check still running, on a phone", () => {
  test("download on with the checking line, the review loads, then the open step without a reload", async ({ page }) => {
    await stubDocuments(page, "en");
    const wire = await stubCvRecheck(page, { afterSave: false, pendingReads: 2 });
    // "No reload" = one main-frame document load. `framenavigated` also counts the
    // same-document history entries (the unsaved-draft guard pushes one); a
    // `location.reload()` issues a second navigation request of type document.
    let documentLoads = 0;
    page.on("request", (r) => {
      if (r.isNavigationRequest() && r.resourceType() === "document" && r.frame() === page.mainFrame()) documentLoads += 1;
    });
    await page.goto(`/flow/${EDIT_FLOW_ID}/cv`);
    await expect(page.getByTestId("sidebar-tab-review")).toBeVisible({ timeout: 30_000 });
    const download = page.getByTestId("document-download-btn");
    // ADR-107 (DL-1): the button stays on; the line above it says the check runs.
    await expect(download).toBeEnabled();
    await expect(page.getByTestId("document-download-points")).toHaveText(
      "Applire is still checking your change. You can download the saved version anyway.",
    );
    const sheet = page.getByTestId("sidebar-body");
    await expect(sheet.getByTestId("review-loading")).toHaveText("Loading the review …");
    await noOverflow(page);
    await shot(page, "f8-recheck-running-en-mobile");

    await expect(sheet.getByTestId("review-verdict")).toHaveText(/^Point 1 of \d+$/, { timeout: 20_000 });
    await expect(download).toBeEnabled();
    // #892: the line is the count alone; the notice at the click names every point.
    await expect(page.getByTestId("document-download-points")).toHaveAttribute("data-state", "open");
    await expect(page.getByTestId("document-download-points")).toContainText(/open points?/);
    expect(wire.reads.filter((r) => r === "pending")).toHaveLength(2);
    expect(documentLoads).toBe(1);
    await noOverflow(page);
    await shot(page, "f8-recheck-settled-held-en-mobile");
  });
});
