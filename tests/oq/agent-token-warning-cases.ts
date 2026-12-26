// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * ADR-107 amended 2026-12-09 (FMEA SF-MCP.30, founder shape b): the dialog that creates
 * an AGENT token warns that an agent may pass on a CV or letter with open points, and
 * „Erstellen“ stays disabled until „Verstanden“ is ticked. API tokens carry no warning.
 * Shared by the desktop and the 390 px lane. Mocked API — no backend, no provider.
 */

import { test, expect } from "../support/auth-fixture";
import type { Page, Route, TestInfo } from "@playwright/test";

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

const NOW = new Date().toISOString();

async function stub(page: Page, lang: "de" | "en", posts: unknown[]) {
  await page.route("**/api/settings", (route) =>
    json(route, { ui_language: lang, default_accent_hex: "#2b5fa8", target_cv_pages: null }),
  );
  await page.route("**/api/me/agent-door", (route) =>
    json(route, { remote: true, url: "https://bewerbung.example.org/mcp" }),
  );
  await page.route("**/api/me/tokens", (route) => {
    if (route.request().method() === "GET") return json(route, { tokens: [] });
    const req = route.request().postDataJSON() as { name: string; scope: string };
    posts.push(req);
    return json(
      route,
      { id: "t-new", name: req.name, scope: req.scope, prefix: "3kq8x2mz", created_at: NOW, last_used_at: null,
        token: "apl_3kq8x2mz_Vb2nQ8xR4tYk1LmZ0aPc7dEf9gHj3KsWuT6oNiBv5yX" },
      201,
    );
  });
}

async function shoot(page: Page, testInfo: TestInfo, name: string) {
  const file = testInfo.outputPath(`${name}.png`);
  await page.screenshot({ path: file });
  await testInfo.attach(name, { path: file, contentType: "image/png" });
}

const COPY = {
  en: {
    title: "Before your agent sends anything",
    body1: "An agent can pass on a CV or cover letter that still has open points",
    body2: "Applire cannot check whether it does.",
    ask: "Ask your agent to show you the open points before anything is sent.",
    tick: "Understood",
  },
  de: {
    title: "Bevor Dein Agent etwas verschickt",
    body1: "Ein Agent kann einen Lebenslauf oder ein Anschreiben weitergeben, in dem noch offene Punkte stehen",
    body2: "Ob er das tut, kann Applire nicht prüfen.",
    ask: "Bitte Deinen Agenten, Dir die offenen Punkte zu zeigen, bevor etwas verschickt wird.",
    tick: "Verstanden",
  },
} as const;

export function defineAgentTokenWarningCases(lane: "desktop" | "mobile") {
  test.describe(`SF-MCP.30 — the agent-token warning (${lane})`, () => {
    for (const lang of ["de", "en"] as const) {
      test(`${lang}: the warning stands, „${COPY[lang].tick}“ unlocks the create button`, async ({ page }, testInfo) => {
        const posts: unknown[] = [];
        await stub(page, lang, posts);
        await page.goto("/settings");
        await page.getByTestId("tokens-agent-create").click();

        const warning = page.getByTestId("tokens-create-dialog-warning");
        await expect(warning).toBeVisible();
        for (const line of [COPY[lang].title, COPY[lang].body1, COPY[lang].body2, COPY[lang].ask]) {
          await expect(warning).toContainText(line);
        }
        await expect(warning).not.toContainText("open_points");
        await expect(warning).not.toContainText("tell_person_before_sending");

        const submit = page.getByTestId("tokens-create-dialog-submit");
        await page.getByTestId("tokens-create-dialog-name").fill("Claude Desktop");
        await expect(submit).toBeDisabled();
        await page.getByTestId("tokens-create-dialog-name").press("Enter");
        await expect(page.getByTestId("tokens-connect-agent")).toHaveCount(0);
        expect(posts).toHaveLength(0);
        await shoot(page, testInfo, `agent-token-warning-${lang}-${lane}-unticked`);

        const box = page.getByTestId("tokens-create-dialog-understood");
        await expect(page.getByText(COPY[lang].tick, { exact: true })).toBeVisible();
        await box.check();
        await expect(submit).toBeEnabled();
        // The dialog fits the viewport: the page never scrolls sideways.
        const sideways = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(sideways).toBeLessThanOrEqual(0);
        await shoot(page, testInfo, `agent-token-warning-${lang}-${lane}-ticked`);

        await submit.click();
        await expect(page.getByTestId("tokens-connect-agent")).toBeVisible();
        expect(posts).toEqual([{ name: "Claude Desktop", scope: "agent" }]);
      });
    }

    test("an API token (scripts) carries no warning and no box", async ({ page }) => {
      const posts: unknown[] = [];
      await stub(page, "en", posts);
      await page.goto("/settings");
      await page.getByTestId("tokens-api-create").click();
      await page.getByTestId("tokens-create-dialog-name").fill("CI");
      await expect(page.getByTestId("tokens-create-dialog-warning")).toHaveCount(0);
      await expect(page.getByTestId("tokens-create-dialog-understood")).toHaveCount(0);
      await expect(page.getByTestId("tokens-create-dialog-submit")).toBeEnabled();
    });
  });
}
