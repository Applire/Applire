// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * #893 (ADR-106 cl. 16-18): "Agent verbinden" shows only what works on this
 * instance. Shared by the desktop and the 390 px lane. Mocked API.
 */

import { test, expect } from "../support/auth-fixture";
import type { Page, Route, TestInfo } from "@playwright/test";

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

const TOKEN = "apl_7fk2beis_BEISPIELBEISPIELBEISPIELBEISPIELBEISPIEL123";
const URL_ = "https://bewerbung.example.org/mcp";
const COMMAND = `claude mcp add --scope user --transport http applire ${URL_} --header "Authorization: Bearer ${TOKEN}"`;

async function stub(page: Page, remote: boolean) {
  const row = {
    id: "t-new", name: "Claude Code", scope: "agent", prefix: "7fk2beis",
    created_at: new Date().toISOString(), last_used_at: null as string | null,
  };
  const other = { ...row, id: "t-old", name: "Anderer Agent", prefix: "aaaabbbb", last_used_at: new Date().toISOString() };
  let list = [other];
  await page.route("**/api/settings", (r) => json(r, { ui_language: "de", ui_language_explicit: true }));
  await page.route("**/api/me/agent-door", (r) => json(r, { remote, url: remote ? URL_ : null }));
  await page.route("**/api/me/tokens", (r) => {
    if (r.request().method() === "GET") return json(r, { tokens: list });
    list = [row, other];
    return json(r, { ...row, token: TOKEN }, 201);
  });
  return { connect: () => { row.last_used_at = new Date().toISOString(); } };
}

async function shoot(page: Page, testInfo: TestInfo, name: string) {
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
    .toBeLessThanOrEqual(0);
  await testInfo.attach(name, { body: await page.screenshot(), contentType: "image/png" });
}

export function defineConnectAgentCases(lane: "desktop" | "mobile") {
  test.describe(`#893 connect an agent (${lane})`, () => {
    test("door on: the command, the other program, the check, connected", async ({ page }, testInfo) => {
      const agent = await stub(page, true);
      await page.goto("/settings");
      await page.getByTestId("tokens-agent-create").click();
      await page.getByTestId("tokens-create-dialog-name").fill("Claude Code");
      await page.getByTestId("tokens-create-dialog-understood").check();
      await page.getByTestId("tokens-create-dialog-submit").click();

      const dialog = page.getByTestId("tokens-connect-agent");
      await expect(page.getByTestId("tokens-connect-agent-command")).toHaveText(COMMAND);
      await expect(dialog).toContainText("Kopiere den Zugangsschlüssel jetzt.");
      await expect(dialog).not.toContainText("docker");
      await shoot(page, testInfo, `agent-${lane}`);

      // Another agent's token was used today; this one was not.
      await page.getByTestId("tokens-connect-agent-check").click();
      await expect(dialog).toContainText("Zuletzt geprüft:");
      await expect(dialog).toContainText("Dein Agent hat sich noch nicht gemeldet.");

      await page.getByTestId("tokens-connect-agent-tab-other").click();
      await expect(page.getByTestId("tokens-connect-agent-url")).toHaveText(URL_);
      await expect(page.getByTestId("tokens-connect-agent-header")).toHaveText(`Authorization: Bearer ${TOKEN}`);
      await shoot(page, testInfo, `agent-anderes-${lane}`);

      // The key is shown once: neither a click beside the dialog nor Escape loses it.
      await page.mouse.click(3, 3);
      await expect(page.getByTestId("tokens-connect-agent-close")).toBeFocused();
      await page.getByTestId("tokens-connect-agent-check").focus();
      await page.keyboard.press("Escape");
      await expect(page.getByTestId("tokens-connect-agent-close")).toBeFocused();
      await expect(page.getByTestId("tokens-connect-agent-close")).toBeInViewport({ ratio: 0.9 });
      await expect(page.getByTestId("tokens-connect-agent-header")).toHaveText(`Authorization: Bearer ${TOKEN}`);

      agent.connect();
      await page.getByTestId("tokens-connect-agent-check").click();
      await expect(page.getByTestId("tokens-connect-agent-connected")).toHaveText(
        "Verbunden. Dein Agent hat sich gerade gemeldet.",
      );
      await expect(page.getByText(TOKEN)).toHaveCount(0);
      await shoot(page, testInfo, `agent-verbunden-${lane}`);
      await page.getByTestId("tokens-connect-agent-close").click();
      await expect(dialog).toHaveCount(0);
    });

    test("door off: a note and the local way, never the remote one", async ({ page }, testInfo) => {
      await stub(page, false);
      await page.goto("/settings");
      await page.getByTestId("tokens-agent-create").click();
      const note = page.getByTestId("tokens-agent-off");
      await expect(note).toContainText("ist der Zugang für Agenten noch nicht eingeschaltet");
      await expect(page.locator("body")).not.toContainText("claude mcp add");
      await shoot(page, testInfo, `agent-aus-${lane}`);
      await page.getByTestId("tokens-agent-off-local").click();
      await page.getByTestId("tokens-create-dialog-name").fill("Claude Desktop");
      await page.getByTestId("tokens-create-dialog-understood").check();
      await page.getByTestId("tokens-create-dialog-submit").click();
      const shown = page.getByTestId("tokens-shown-once");
      await expect(shown).toContainText('"mcpServers"');
      await expect(shown).not.toContainText("/mcp ");
      await shoot(page, testInfo, `agent-lokal-${lane}`);
    });
  });
}
