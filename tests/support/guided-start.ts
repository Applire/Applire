// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { expect, type Page } from "@playwright/test";

/**
 * The guided start (#887) as a person without a profile walks it: files, then
 * the posting, then the gaps page, which opens by itself once the server has
 * read the files and compared.
 */
export async function startFirstApplication(page: Page, opts: { cv: string; jdText: string }): Promise<void> {
  await page.goto("/");
  await expect(page.getByTestId("start-files")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("file-input").setInputFiles(opts.cv);
  await page.getByTestId("start-to-job").click();
  await expect(page.getByTestId("start-job")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("jd-mode-text").click();
  await page.getByTestId("jd-text-input").fill(opts.jdText);
  await page.getByTestId("start-compare").click();
}

type FileState = "waiting" | "reading" | "question" | "read" | "failed";

/** `GET /api/profile/import-status` for specs without a backend. */
export function importStatus(
  files: { state: FileState; filename?: string; [key: string]: unknown }[] = [],
  over: Record<string, unknown> = {},
): Record<string, unknown> {
  return {
    files: files.map((f, i) => ({
      import_id: `imp-${i}`, filename: `file-${i}.pdf`, error_code: null, retried: false, gate: null,
      account_name: null, cv_name: null, staged_id: null, created_at: "2026-12-25T10:00:00Z", ...f,
    })),
    read: files.filter((f) => f.state === "read").length,
    total: files.length,
    active: files.some((f) => f.state === "waiting" || f.state === "reading"),
    needs_answer: files.some((f) => f.state === "failed" || f.state === "question"),
    comparisons: [],
    conflicts: 0,
    conflicts_on_end_date: false,
    undated_positions: 0,
    waiting_postings: [],
    guided_step: null,
    ...over,
  };
}
