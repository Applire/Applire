// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * Sorbet SG2-F OQ (desktop): the review's position line names what is to decide and
 * what is only to look at (GB-20, RULING SG-4; #892: one step at a time, "Punkt 1 von 2",
 * the rows to look at behind "Noch etwas zum Ansehen"); the optional "still
 * missing" note shows on a held and on a clean card (GB-26, SG-8); the denial check
 * sits on the row of the stored "no" with its two answers, then the badge and
 * "Wiederherstellen" (GB-22, SG-2 / SG-6), and in the interview as a plain two-button
 * question; a timed-out import tried twice says so (SG-9); after a section save the
 * review and the download wait for the server's re-check instead of saying "ready"
 * (F-8). page.route() mocks only.
 * The mobile lane runs the same scenes in tests/oq/mobile/sg2-surfaces.spec.ts.
 */
import { ADMIN_USER, expect, test } from "../support/auth-fixture";
import { answerOnce, stubInterview } from "./interview-receipt-fixtures";
import {
  FLOW_ID, denialCheckTurn, shot, stubCvRecheck, stubCvReview, stubDenialProfile, stubImportRetried,
} from "./sg2-surfaces-fixtures";
import { FLOW_ID as EDIT_FLOW_ID, stubDocuments } from "./edit-tab-stub";

const CV_PAGE = `/flow/${FLOW_ID}/cv`;

async function openReview(page: import("@playwright/test").Page) {
  await page.goto(CV_PAGE);
  await expect(page.getByTestId("review-surface")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("review-verdict")).toBeVisible();
}

test.describe("GB-20 — the review's position line (desktop)", () => {
  test("only points to decide: the position, no look-more way on", async ({ page }) => {
    await stubCvReview(page, "truth-points-agent");
    await openReview(page);
    await expect(page.getByTestId("review-verdict")).toHaveText("Point 1 of 2");
    await expect(page.getByTestId("review-verdict")).toHaveAttribute("data-decide", "2");
    await expect(page.getByTestId("review-step")).toHaveAttribute("data-decide", "true");
    await expect(page.getByTestId("review-look-more")).toHaveCount(0);
    await expect(page.getByTestId("review-verdict-look")).toHaveCount(0);
    await shot(page, "sg2-headline-hold-en-desktop");
  });

  test("both kinds: the points to decide first, the rest to look at behind one button", async ({ page }) => {
    await stubCvReview(page, "truth-points-agent+language");
    await openReview(page);
    await expect(page.getByTestId("review-verdict")).toHaveText("Point 1 of 2");
    await expect(page.getByTestId("review-verdict")).toHaveAttribute("data-count", "3");
    await expect(page.getByTestId("review-verdict")).toHaveAttribute("data-look", "1");
    await expect(page.getByTestId("review-look-more")).toBeVisible();
    await page.getByTestId("review-look-more").click();
    await expect(page.getByTestId("review-verdict")).toHaveText(/^To look at/);
    await expect(page.getByTestId("review-step")).toHaveAttribute("data-decide", "false");
    await expect(page.getByTestId("review-look-more")).toHaveCount(0);
    await shot(page, "sg2-headline-both-en-desktop");
  });

  test("only points to look at: the download is ready", async ({ page }) => {
    await stubCvReview(page, "language");
    await openReview(page);
    await expect(page.getByTestId("review-verdict")).toHaveText(/^To look at/);
    await expect(page.getByTestId("review-step")).toHaveAttribute("data-decide", "false");
    await expect(page.getByTestId("review-verdict")).toHaveAttribute("data-decide", "0");
    // Nothing is open: the footer says nothing, and the download is on.
    await expect(page.getByTestId("document-download-points")).toHaveCount(0);
    await expect(page.getByTestId("document-download-btn")).toBeEnabled();
    await shot(page, "sg2-headline-look-en-desktop");
  });

  test.describe("German", () => {
    test.use({ authUser: { ...ADMIN_USER, ui_language: "de" } });

    test("the three states in the founder's wording", async ({ page }) => {
      await stubCvReview(page, "truth-points-agent", { lang: "de" });
      await openReview(page);
      await expect(page.getByTestId("review-verdict")).toHaveText("Punkt 1 von 2");
      await expect(page.getByTestId("review-look-more")).toHaveCount(0);
      await shot(page, "sg2-headline-hold-de-desktop");

      await page.unrouteAll({ behavior: "ignoreErrors" });
      await stubCvReview(page, "truth-points-agent+language", { lang: "de" });
      await openReview(page);
      await expect(page.getByTestId("review-verdict")).toHaveText("Punkt 1 von 2");
      await expect(page.getByTestId("review-look-more")).toBeVisible();
      await page.getByTestId("review-look-more").click();
      await expect(page.getByTestId("review-verdict")).toHaveText(/^Zum Ansehen/);
      await shot(page, "sg2-headline-both-de-desktop");

      await page.unrouteAll({ behavior: "ignoreErrors" });
      await stubCvReview(page, "language", { lang: "de" });
      await openReview(page);
      await expect(page.getByTestId("review-verdict")).toHaveText(/^Zum Ansehen/);
      await expect(page.getByTestId("document-download-points")).toHaveCount(0);
      await shot(page, "sg2-headline-look-de-desktop");
    });
  });
});

test.describe("GB-26 — the optional note on the review card (desktop)", () => {
  const note = { key: "cv.missing_terms", subjects: ["Kubernetes", "Terraform"] };

  test("on a held card: listed, never counted", async ({ page }) => {
    await stubCvReview(page, "truth-points-agent", { note });
    await openReview(page);
    await expect(page.getByTestId("review-missing-terms")).toHaveText(
      "Optional: these job-posting terms are backed by your profile, and the CV does not use them word for word: Kubernetes, Terraform.",
    );
    await expect(page.getByTestId("review-verdict")).toHaveAttribute("data-count", "2");
    await shot(page, "sg2-note-held-en-desktop");
  });

  test.describe("German", () => {
    test.use({ authUser: { ...ADMIN_USER, ui_language: "de" } });

    test("on a clean card: under the clear line, the download stays ready", async ({ page }) => {
      await stubCvReview(page, "clean", { lang: "de", note });
      await openReview(page);
      await expect(page.getByTestId("review-verdict")).toHaveText("Nichts braucht dich mehr – das Dokument ist versandbereit.");
      await expect(page.getByTestId("review-missing-terms")).toHaveText(
        "Optional: Diese Begriffe aus der Stellenanzeige belegt dein Profil, der Lebenslauf verwendet sie aber nicht wörtlich: Kubernetes, Terraform.",
      );
      await shot(page, "sg2-note-clean-de-desktop");
    });
  });
});

test.describe("GB-22 — the denial check on the card of stored no answers (desktop)", () => {
  test.describe("German", () => {
    test.use({ authUser: { ...ADMIN_USER, ui_language: "de" } });

    test("asked → 'Stimmt, nie …' → badge and Wiederherstellen → restored", async ({ page }) => {
      const wire = await stubDenialProfile(page, "de");
      await page.goto("/profile");
      const card = page.getByTestId("denied-concepts");
      await expect(card).toBeVisible({ timeout: 30_000 });
      const ask = card.getByTestId("denial-check-ask");
      await expect(ask).toContainText("Dein Profil widerspricht sich bei Django.");
      await expect(ask.getByTestId("denial-check-question")).toHaveText(
        "Bist Du sicher? Dein Profil nennt Django: „Senior Backend Engineer, Cargonaut: Python, Django, FastAPI“. Hast Du mit Django gearbeitet?",
      );
      await expect(card.getByTestId("denied-concept-withdraw")).toHaveCount(0);
      await card.scrollIntoViewIfNeeded();
      await shot(page, "sg2-denial-asked-de-desktop");

      await ask.getByTestId("denial-check-confirm_no").click();
      await expect(card.getByTestId("denial-check-badge")).toHaveText("Nie damit gearbeitet");
      await expect(card.getByTestId("denial-check-receipt")).toHaveText(
        "Festgehalten: nie mit Django gearbeitet. Django ist aus 2 Stellen Deines Profils herausgenommen.",
      );
      await expect(card.getByTestId("denial-check-restore")).toHaveText("Wiederherstellen");
      await expect(card.getByTestId("denial-check-restore")).toBeEnabled();
      expect(wire.resolved).toEqual([{ confirmation_id: "c-Django", chosen_option: "confirm_no" }]);
      await shot(page, "sg2-denial-confirmed-de-desktop");

      await card.getByTestId("denial-check-restore").click();
      await expect(card.getByTestId("denial-check-receipt")).toHaveText("Django steht wieder in Deinem Profil.");
      expect(wire.restored).toHaveLength(1);
      await shot(page, "sg2-denial-restored-de-desktop");
    });
  });

  test("'No, I did work with …': nothing changed", async ({ page }) => {
    const wire = await stubDenialProfile(page, "en");
    await page.goto("/profile");
    const card = page.getByTestId("denied-concepts");
    await expect(card.getByTestId("denial-check-ask")).toBeVisible({ timeout: 30_000 });
    await expect(card.getByTestId("denial-check-confirm_no")).toHaveText("Right, I never worked with Django");
    await shot(page, "sg2-denial-asked-en-desktop");
    await card.getByTestId("denial-check-worked_with").click();
    await expect(card.getByTestId("denial-check-receipt")).toHaveText("Nothing changed: Django stays in your profile.");
    expect(wire.resolved).toEqual([{ confirmation_id: "c-Django", chosen_option: "worked_with" }]);
    await shot(page, "sg2-denial-takenback-en-desktop");
  });
});

test.describe("GB-22 — the question in the interview (desktop)", () => {
  test.describe("German", () => {
    test.use({ authUser: { ...ADMIN_USER, ui_language: "de" } });

    test("a plain two-button question, without the merge sub-line", async ({ page }) => {
      await page.route("**/api/settings", (r) =>
        r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ui_language: "de", ui_language_explicit: true, dismissed_explainers: [] }) }),
      );
      await stubInterview(page, denialCheckTurn("de"));
      await answerOnce(page);
      await expect(page.getByTestId("interview-question")).toHaveText(
        "Bist Du sicher? Dein Profil nennt Django: „Senior Backend Engineer, Cargonaut: Python, Django, FastAPI“. Hast Du mit Django gearbeitet?",
      );
      const card = page.getByTestId("confirmation-card");
      await expect(card.getByRole("button")).toHaveText([
        "Stimmt, nie mit Django gearbeitet",
        "Doch, ich habe mit Django gearbeitet",
      ]);
      await expect(card).not.toContainText("Kurze Rückfrage");
      await shot(page, "sg2-interview-denial-de-desktop");
    });
  });
});

test.describe("SG-9 — an import tried twice (desktop)", () => {
  test("the file's line says the second try failed too", async ({ page }) => {
    await stubImportRetried(page, "en");
    await page.goto("/profile");
    await expect(page.getByTestId("main-file-input")).toHaveCount(1, { timeout: 30_000 });
    await page.getByTestId("main-file-input").setInputFiles({
      name: "lebenslauf.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 synthetic"),
    });
    await expect(
      page.getByText(
        "We could not finish reading this CV in time, not on a second try either — nothing was changed. Please try again later.",
      ),
    ).toBeVisible({ timeout: 15_000 });
    await shot(page, "sg2-import-retried-en-desktop");
  });
});

test.describe("F-8 — a saved edit waits for its re-check (desktop)", () => {
  test.use({ authUser: { ...ADMIN_USER, ui_language: "de" } });
  // ADR-107 (DL-1): the headline and the notice above the buttons say the check runs;
  // the buttons stay on (a download is never refused).
  const CHECKING = "Applire prüft deine Änderung gerade noch.";
  const CHECKING_NOTICE = "Applire prüft deine Änderung gerade noch. Du kannst die gespeicherte Fassung trotzdem herunterladen.";
  const panel = (page: import("@playwright/test").Page) => page.getByTestId("sidebar-body");

  async function saveIntroduction(page: import("@playwright/test").Page) {
    await page.getByTestId("sidebar-tab-edit").click();
    await panel(page).getByTestId("edit-section-row-introduction").click();
    await panel(page).getByTestId("section-textarea").fill("Produktionsleiter mit 14 Jahren Erfahrung in der Serienfertigung.");
    await panel(page).getByTestId("section-save").click();
    const scope = page.getByRole("button", { name: "Nur für diesen Lebenslauf" });
    if (await scope.isVisible().catch(() => false)) await scope.click();
  }

  test("save → still checking, buttons on, review loading → the open card, no reload", async ({ page }) => {
    await stubDocuments(page, "de");
    const wire = await stubCvRecheck(page, { afterSave: true, pendingReads: 2 });
    // "No reload" = one main-frame document load. `framenavigated` also counts the
    // same-document history entries (the unsaved-draft guard pushes one); a
    // `location.reload()` issues a second navigation request of type document.
    let documentLoads = 0;
    page.on("request", (r) => {
      if (r.isNavigationRequest() && r.resourceType() === "document" && r.frame() === page.mainFrame()) documentLoads += 1;
    });
    await page.goto(`/flow/${EDIT_FLOW_ID}/cv`);
    await expect(page.getByTestId("review-verdict")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("document-download-btn")).toBeEnabled();

    await saveIntroduction(page);
    await expect(page.getByTestId("document-download-points")).toHaveText(CHECKING_NOTICE);
    await expect(page.getByTestId("document-download-btn")).toBeEnabled();
    await expect(page.getByTestId("document-download-docx-btn")).toBeEnabled();
    await page.getByTestId("sidebar-tab-review").click();
    await expect(panel(page).getByTestId("review-loading")).toHaveText("Prüfung wird geladen …");
    await expect(page.getByText("Nichts braucht dich mehr – das Dokument ist versandbereit.")).toHaveCount(0);
    await shot(page, "f8-recheck-running-de-desktop");

    // the poll reads every 3 s; the third read after the save is the settled report with open points
    await expect(panel(page).getByTestId("review-verdict")).toHaveText(/^Punkt 1 von \d+$/, { timeout: 20_000 });
    // #892: the footer's line is the count alone; the points stand in the notice at the click.
    await expect(page.getByTestId("document-download-points")).toHaveAttribute("data-state", "open");
    await expect(page.getByTestId("document-download-points")).toContainText(/Punkte? offen/);
    await expect(page.getByTestId("document-download-btn")).toBeEnabled();
    expect(wire.patches).toBe(1);
    expect(wire.reads.filter((r) => r === "pending")).toHaveLength(2);
    expect(wire.reads).toContain("held");
    expect(documentLoads).toBe(1);
    await shot(page, "f8-recheck-settled-held-de-desktop");
  });

  test("a read that fails during the re-check: 'not checked' under the checking line, never ready", async ({ page }) => {
    await stubDocuments(page, "de");
    const wire = await stubCvRecheck(page, { afterSave: true, pendingReads: 1, failWhilePending: true });
    await page.goto(`/flow/${EDIT_FLOW_ID}/cv`);
    await expect(page.getByTestId("review-verdict")).toBeVisible({ timeout: 30_000 });
    await saveIntroduction(page);
    await page.getByTestId("sidebar-tab-review").click();
    await expect(panel(page).getByTestId("review-verdict")).toHaveText(CHECKING, { timeout: 15_000 });
    await expect(panel(page).getByTestId("review-surface")).toContainText("Nicht geprüft");
    await expect(page.getByTestId("document-download-points")).toHaveText(CHECKING_NOTICE);
    await expect(page.getByTestId("document-download-btn")).toBeEnabled();
    await expect(page.getByTestId("document-download-docx-btn")).toBeEnabled();
    await expect(page.getByText("Nichts braucht dich mehr – das Dokument ist versandbereit.")).toHaveCount(0);
    await expect(page.getByText("Download bereit")).toHaveCount(0);
    expect(wire.reads).toContain("down");
    await shot(page, "f8-recheck-read-failed-de-desktop");
  });
});
