// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// The guided start, the import card and the waiting view (#887, #888), without a
// backend: a stub that behaves like the server, whose state the pages poll.

import { type Page } from "@playwright/test";
import { test, expect } from "../support/auth-fixture";
import { importStatus } from "../support/guided-start";

const json = (body: unknown, status = 200) => ({ status, contentType: "application/json", body: JSON.stringify(body) });
const cv = (name: string) => ({ name, mimeType: "application/pdf", buffer: Buffer.from("x") });
const comparison = (state: string) => ({
  job_id: "job-1", flow_id: "flow-1", role_title: "Projektleitung", company_name: "Beispielwerk", state, error_code: null,
  requirements_total: state === "ready" ? 12 : null, requirements_covered: state === "ready" ? 8 : null, requirements_open: state === "ready" ? 3 : null,
});

async function server(page: Page, first: Record<string, unknown>) {
  const s = { status: first, posts: [] as string[], bodies: [] as unknown[], onPost: (_path: string) => {} };
  await page.route("**/api/**", (r) => {
    const path = new URL(r.request().url()).pathname;
    if (r.request().method() === "POST" && !path.startsWith("/api/auth")) {
      s.posts.push(path + new URL(r.request().url()).search);
      const type = r.request().headers()["content-type"] ?? "";
      if (type.includes("json")) s.bodies.push(r.request().postDataJSON());
      s.onPost(path);
      if (path === "/api/job/analyze") return r.fulfill(json({ id: "job-1", flow_session_id: "flow-1" }));
      if (path === "/api/profile/import-jobs") return r.fulfill(json({ import_id: "new", status: "pending" }, 202));
      return r.fulfill(json(s.status, 202));
    }
    if (path === "/api/profile/import-status") return r.fulfill(json(s.status));
    if (path === "/api/applications") return r.fulfill(json({ items: [] }));
    if (path.endsWith("/state")) return r.fulfill(json({ flow_id: "flow-1", job_id: "job-1", current_step: "gap_analysis", available_actions: {} }));
    return r.fallback();
  });
  return s;
}

test("files, posting, reading, result: every step without a reload", async ({ page }) => {
  const s = await server(page, importStatus([], { guided_step: "files" }));
  const files = [{ state: "read" as const }, { state: "reading" as const }];
  s.onPost = (path) => {
    if (path === "/api/profile/import-jobs") s.status = importStatus(files, { guided_step: "job" });
    if (path === "/api/job/analyze") s.status = importStatus(files, { guided_step: "reading", comparisons: [comparison("waiting")] });
  };
  await page.goto("/");
  await page.getByTestId("file-input").setInputFiles([cv("a.pdf"), cv("b.pdf")]);
  await page.getByTestId("start-to-job").click();
  await expect(page.getByTestId("start-import-line")).toContainText("1 of 2 files read.");
  // Back on the page: the same step.
  await page.reload();
  await expect(page.getByTestId("start-job")).toBeVisible();
  await page.getByTestId("jd-url-input").fill("https://example.org/job");
  await page.getByTestId("start-compare").click();
  await expect(page.getByTestId("import-comparison")).toContainText("starts afterwards");
  s.status = importStatus([{ state: "read" }, { state: "read" }], { comparisons: [comparison("running")], guided_step: "reading" });
  await expect(page.getByTestId("import-comparison")).toContainText("running", { timeout: 10_000 });
  s.status = importStatus([{ state: "read" }, { state: "read" }], { comparisons: [comparison("ready")] });
  await expect(page).toHaveURL(/\/flow\/flow-1\/gaps/, { timeout: 30_000 });
  expect(s.posts).toEqual(["/api/profile/import-jobs", "/api/profile/import-jobs", "/api/job/analyze"]);
  expect(s.bodies).toEqual([{ url: "https://example.org/job", start_workflow: true }]);
});

test("a held and a failed file: named with the reason, answered, and the card closes", async ({ page }) => {
  const held = { state: "question" as const, filename: "zeugnis.pdf", gate: "not_a_cv" };
  const failed = { state: "failed" as const, filename: "scan.pdf", error_code: "ocr_unavailable" };
  const s = await server(page, importStatus([{ state: "read" }, held, failed], { comparisons: [comparison("waiting")] }));
  s.onPost = (path) => {
    if (path.endsWith("/answer")) s.status = importStatus([{ state: "read" }, failed], { comparisons: [comparison("ready")] });
    if (path.endsWith("/settle")) s.status = importStatus([{ state: "read" }], { comparisons: [comparison("ready")] });
    if (path.endsWith("/close")) s.status = importStatus();
  };
  await page.goto("/dashboard");
  const card = page.getByTestId("import-card");
  await expect(card).toContainText("Applire didn't recognize a CV in this file.", { timeout: 30_000 });
  await expect(card).toContainText("This file is a scan");
  await expect(card.getByTestId("comparison-waits-for-answer")).toBeVisible();
  await expect(card.getByTestId("import-card-close")).toHaveCount(0);
  await card.getByTestId("file-leave-out").click();
  await expect(card.getByTestId("comparison-ready")).toContainText("Your profile covers 8 of 12 requirements. 3 are still open.");
  await card.getByTestId("file-go-without").click();
  await card.getByTestId("import-card-close").click();
  await expect(card).toHaveCount(0);
  expect(s.bodies).toEqual([{ action: "discard" }]);
});

test("the profile page shows one line while files are read", async ({ page }) => {
  await server(page, importStatus([{ state: "read" }, { state: "reading" }]));
  await page.goto("/profile");
  await expect(page.getByTestId("import-line")).toContainText("1 of 2 files read.", { timeout: 30_000 });
});
