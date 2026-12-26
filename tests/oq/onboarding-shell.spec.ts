// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// The guided start (#887, ruling R2-1) has a frame of its own: the way, "continue
// later", the account. No sidebar. Every /api/* call is stubbed.

import { test, expect, REGULAR_USER } from "../support/auth-fixture";
import { importStatus } from "../support/guided-start";

const json = (body: unknown, status = 200) => ({ status, contentType: "application/json", body: JSON.stringify(body) });

test.beforeEach(async ({ page }) => {
  await page.route("**/api/profile/import-status", (r) => r.fulfill(json(importStatus([], { guided_step: "files" }))));
  await page.route("**/api/profile", (r) => r.fulfill(json({ detail: "No profile" }, 404)));
  await page.route("**/api/applications**", (r) => r.fulfill(json({ items: [] })));
});

test("admin after setup: one action, and the administration through the account menu", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("start-files")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("app-sidebar")).toHaveCount(0);
  await expect(page.getByTestId("start-to-job")).toHaveCount(0);
  await page.getByTestId("user-menu-trigger").click();
  await page.getByTestId("user-menu-admin").click();
  await expect(page).toHaveURL(/\/admin/, { timeout: 30_000 });
});

test("the dashboard sends a new person here, until they choose to continue later", async ({ page }) => {
  await page.goto("/dashboard");
  await expect(page.getByTestId("start-files")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("start-later").click();
  await expect(page.getByTestId("next-step-card")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("next-step-action").click();
  await expect(page.getByTestId("start-files")).toBeVisible();
});

test.describe("invited person", () => {
  test.use({ authUser: REGULAR_USER });

  test("account menu with sign-out, no administration", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByTestId("start-files")).toBeVisible({ timeout: 30_000 });
    await page.getByTestId("user-menu-trigger").click();
    await expect(page.getByTestId("user-menu-sign-out")).toBeVisible();
    await expect(page.getByTestId("user-menu-admin")).toHaveCount(0);
  });
});

test.describe("harness", () => {
  test.use({ authState: { harness: true } });

  test("the test-mode banner shows here too", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByTestId("start-files")).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId("harness-banner")).toBeVisible();
  });
});
