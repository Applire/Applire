// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// The guided start at 390x844: the main action stays at the lower edge, the
// account menu has the sign-out, nothing overflows sideways.

import { test, expect, REGULAR_USER } from "../../support/auth-fixture";
import { importStatus } from "../../support/guided-start";

const json = (body: unknown, status = 200) => ({ status, contentType: "application/json", body: JSON.stringify(body) });

test.use({ authUser: REGULAR_USER });

for (const [step, main] of [["files", "start-files"], ["job", "start-job"], ["reading", "start-reading"]] as const) {
  test(`step ${step}: fits the width, the action is in view`, async ({ page }) => {
    const files = step === "files" ? [] : [{ state: "read" as const }, { state: "reading" as const, filename: "Ein_sehr_langer_Dateiname_ohne_Leerzeichen_2024_final.pdf" }];
    const comparisons = step === "reading" ? [{ job_id: "j", flow_id: "f", role_title: "Projektleitung", company_name: null, state: "waiting" }] : [];
    await page.route("**/api/profile/import-status", (r) => r.fulfill(json(importStatus(files, { guided_step: step, comparisons }))));
    await page.goto("/");
    await expect(page.getByTestId(main)).toBeVisible({ timeout: 30_000 });
    if (step === "files")
      await page.getByTestId("file-input").setInputFiles({ name: "cv.pdf", mimeType: "application/pdf", buffer: Buffer.from("x") });
    const action = page.getByTestId({ files: "start-to-job", job: "start-compare", reading: "start-to-dashboard" }[step]);
    await expect(action).toBeInViewport({ ratio: 1 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await page.getByTestId("user-menu-trigger").click();
    await expect(page.getByTestId("user-menu-sign-out")).toBeVisible();
  });
}
