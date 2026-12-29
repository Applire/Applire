// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { defineConfig, devices } from "@playwright/test";

const PORT = 8497;

export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  workers: 1,
  use: { baseURL: `http://localhost:${PORT}`, locale: "de-DE", launchOptions: { executablePath: process.env.CHROMIUM || undefined } },
  webServer: {
    command: `${process.env.PYTHON || "python"} -m tests.serve ${PORT}`,
    cwd: "..",
    url: `http://localhost:${PORT}/api/state`,
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], locale: "de-DE" } },
    { name: "phone", use: { ...devices["Pixel 7"], locale: "de-DE" }, grep: /@phone/ },
  ],
});
