// Copyright (C) 2026 Tobias Rosenbaum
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

import { test, expect } from "@playwright/test";

/**
 * IQ — the sign-in page loads nothing from another host (#877).
 *
 * A visitor who opens /login has not consented to anything. Every request the
 * page makes, fonts and stylesheets included, goes to the instance itself, and
 * the proxy's Content-Security-Policy keeps it that way in the browser.
 *
 * Runs through the reverse proxy (nginx on :80 in CI), not `next dev` on :3000,
 * because the policy header is the proxy's.
 */

const PROXY_URL = process.env.APPLIRE_PROXY_URL ?? "http://localhost";

test.describe("IQ — no request leaves the instance", () => {
  // `next dev` on the CI stack compiles each page on its first visit.
  test.setTimeout(180_000);

  test("the sign-in page loads its fonts and styles from the instance only", async ({ page }) => {
    const origin = new URL(PROXY_URL).origin;
    const foreign: string[] = [];
    const cspViolations: string[] = [];

    page.on("request", (req) => {
      const url = req.url();
      if (/^(data|blob|about):/.test(url)) return;
      if (new URL(url).origin !== origin) foreign.push(url);
    });
    page.on("console", (msg) => {
      if (msg.type() === "error" && msg.text().includes("Content Security Policy")) {
        cspViolations.push(msg.text());
      }
    });

    const response = await page.goto(`${PROXY_URL}/login`, { waitUntil: "load" });
    expect(response?.status()).toBeLessThan(400);

    const csp = (await response?.allHeaders())?.["content-security-policy"] ?? "";
    expect(csp).toContain("font-src 'self'");
    expect(csp).toContain("style-src 'self' 'unsafe-inline'");
    expect(csp).toContain("frame-ancestors 'self'");

    // Ask the browser to load each face; under the policy a face served from
    // another host would fail here. A loaded face also proves the bundled
    // @font-face rules reached the page.
    const loaded = await page.evaluate(async () => {
      await document.fonts.ready;
      const faces = async (spec: string, text: string) =>
        (await document.fonts.load(spec, text)).map((f) => f.status);
      return {
        icons: await faces('24px "Material Symbols Outlined"', "search"),
        body: await faces('16px "Inter Variable"', "Applire"),
        heading: await faces('700 24px "Manrope Variable"', "Applire"),
      };
    });
    expect(loaded.icons).toContain("loaded");
    expect(loaded.body).toContain("loaded");
    expect(loaded.heading).toContain("loaded");

    await page.waitForLoadState("networkidle");
    expect(foreign, `requests to another host: ${foreign.join(", ")}`).toEqual([]);
    expect(cspViolations).toEqual([]);
  });

  test("the app's main pages contact no other host either", async ({ page }) => {
    // On the CI stack the test harness signs every request in, so these pages
    // render with their icons; on an instance with sign-in they redirect to
    // /login, which is checked above.
    const origin = new URL(PROXY_URL).origin;
    const foreign: string[] = [];
    const cspViolations: string[] = [];
    page.on("request", (req) => {
      const url = req.url();
      if (/^(data|blob|about):/.test(url)) return;
      if (new URL(url).origin !== origin) foreign.push(`${page.url()} -> ${url}`);
    });
    page.on("console", (msg) => {
      if (msg.type() === "error" && msg.text().includes("Content Security Policy")) {
        cspViolations.push(msg.text());
      }
    });

    for (const path of ["/", "/dashboard", "/profile", "/applications", "/documents", "/settings"]) {
      await page.goto(`${PROXY_URL}${path}`, { waitUntil: "load" });
      await page.waitForLoadState("networkidle");
    }
    expect(foreign, `requests to another host: ${foreign.join(", ")}`).toEqual([]);
    expect(cspViolations).toEqual([]);
  });
});
