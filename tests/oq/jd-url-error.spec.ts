// tests/oq/jd-url-error.spec.ts
/**
 * Branch F — JD URL Fetch Failure (OQ tier)
 *
 * Verifies the full error recovery flow when a job description URL fails.
 * A blocked/invalid JD URL opens the text field on the posting screen of the
 * guided start (#151, #887); nothing continues without a job by itself. All backend calls are mocked — no real LLM or scraper.
 *
 * Run: npx playwright test tests/oq/jd-url-error.spec.ts
 */

import { test, expect } from "../support/auth-fixture";
import { importStatus } from "../support/guided-start";

const FLOW_ID = "mock-flow-sprint26";

test.describe("Branch F — JD URL fetch failure", () => {
  test.beforeEach(async ({ page }) => {
    // Flow state (needed when gaps page loads)
    await page.route(`**/api/flow/${FLOW_ID}/state`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          job_id: null,
          user_type: "new",
          available_actions: {},
          gap_summary: null,
          job_summary: null,
        }),
      });
    });
  });

  test("a page that cannot be read: the text field opens, says why, and the pasted text goes on (#151)", async ({ page }) => {
    let step = "job";
    await page.route("**/api/profile/import-status", (r) =>
      r.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          importStatus([{ state: "reading" }], {
            guided_step: step,
            comparisons: step === "reading"
              ? [{ job_id: "j", flow_id: FLOW_ID, role_title: "QA", company_name: null, state: "waiting" }]
              : [],
          }),
        ),
      }),
    );
    await page.route("**/api/job/analyze", (r) => {
      const body = r.request().postDataJSON() as { url?: string };
      if (body.url)
        return r.fulfill({ status: 422, contentType: "application/json", body: JSON.stringify({ detail: { error_code: "jd_fetch_failed" } }) });
      step = "reading";
      return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ id: "j", flow_session_id: FLOW_ID }) });
    });
    await page.goto("/");
    await page.getByTestId("jd-url-input").fill("https://blocked-job-site.example.com/posting/123");
    await page.getByTestId("start-compare").click();
    await expect(page.getByTestId("jd-error")).toContainText("can't read this page automatically");
    // The import goes on meanwhile, and nothing continues without a posting by itself.
    await expect(page.getByTestId("start-import-line")).toBeVisible();
    await page.getByTestId("jd-text-input").fill("We are hiring a QA lead.");
    await page.getByTestId("start-compare").click();
    await expect(page.getByTestId("start-reading")).toBeVisible();
  });

  test("amber recovery banner is visible on gaps page with correct copy", async ({
    page,
  }) => {
    // Navigate directly to the gaps page with the query param (simulates the redirect)
    await page.goto(`/flow/${FLOW_ID}/gaps?jd_status=fetch_failed`);

    // Banner must appear
    const banner = page.getByTestId("jd-recovery-banner");
    await expect(banner).toBeVisible({ timeout: 5000 });
    await expect(banner).toContainText(
      "We couldn't load that job posting — it may be blocked or taken down."
    );
  });

  test("amber recovery banner shows url_invalid copy for jd_status=url_invalid", async ({
    page,
  }) => {
    await page.goto(`/flow/${FLOW_ID}/gaps?jd_status=url_invalid`);

    const banner = page.getByTestId("jd-recovery-banner");
    await expect(banner).toBeVisible({ timeout: 5000 });
    await expect(banner).toContainText("That URL didn't look valid.");
  });

  test("CTA navigates to dashboard", async ({ page }) => {
    await page.goto(`/flow/${FLOW_ID}/gaps?jd_status=fetch_failed`);

    await expect(page.getByTestId("jd-recovery-cta")).toBeVisible({ timeout: 5000 });
    await page.getByTestId("jd-recovery-cta").click();

    // In-app home actions now route to /dashboard (the logged-in home), not onboarding.
    // 30 s: first compile of /dashboard under a cold `next dev` outlasts 5 s (#789 L52).
    await expect(page).toHaveURL("/dashboard", { timeout: 30_000 });
  });

  test("dismiss button hides the banner", async ({ page }) => {
    await page.goto(`/flow/${FLOW_ID}/gaps?jd_status=fetch_failed`);

    const banner = page.getByTestId("jd-recovery-banner");
    await expect(banner).toBeVisible({ timeout: 5000 });

    await page.getByTestId("jd-recovery-dismiss").click();

    await expect(banner).not.toBeVisible({ timeout: 3000 });
  });
});
