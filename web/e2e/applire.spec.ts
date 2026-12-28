// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, type Page, test } from "@playwright/test";

const CV = `Lena Brandt
lena.brandt@example.org, 0151 5550100

Kundenberaterin, Rheinstrom AG, Köln, 03/2019 bis heute
Reklamationen bearbeitet, rund 40 am Tag
Drei Auszubildende angeleitet
Einführung von Zendesk mit begleitet

Verkäuferin, Modehaus Linde, Bonn, 2015 bis 2019
Kasse und Beratung
`;
const AD = `Teamleitung Kundenservice (m/w/d)

Lichtblau Energie eG, Münster

Deine Aufgaben
- Du führst ein Team von 11 Leuten
- Du bearbeitest schwierige Beschwerden

Dein Profil
- Erste Führungserfahrung
- Kenntnisse in SAP IS-U
`;

/** Nothing may be wrong behind the scenes while everything looks fine. */
test.beforeEach(({ page }) => {
  page.on("pageerror", (error) => {
    throw error;
  });
});

async function noSideScroll(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
}

test("from old files to a sent application @phone", async ({ page }) => {
  await page.goto("/new");
  await expect(page.getByRole("heading", { name: "Leg deine Lebensläufe hier ab" })).toBeVisible();
  await page.locator("input[type=file]").setInputFiles({ name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(CV) });
  await expect(page.getByText("2 Stationen und 4 Angaben gefunden")).toBeVisible();
  await noSideScroll(page);

  await page.getByRole("link", { name: "Weiter zur Stelle" }).click();
  await page.getByRole("textbox").fill(AD);
  await page.getByRole("button", { name: "Anzeige lesen" }).click();
  await expect(page.getByRole("heading", { name: "Hast du schon mit SAP IS-U gearbeitet?" })).toBeVisible();
  await expect(page.locator(".mark.asked")).toHaveText("Kenntnisse in SAP IS-U");
  await noSideScroll(page);

  await page.getByRole("button", { name: "Habe ich nicht" }).click();
  await expect(page.locator(".mark.no").first()).toHaveText("Kenntnisse in SAP IS-U");
  await page.getByRole("textbox").fill("Ja, ich habe die Teamleiterin im Urlaub vertreten.");
  await page.getByRole("button", { name: "Antworten", exact: true }).click();
  await expect(page.getByText("Du hast die Teamleitung vertreten.")).toBeVisible();
  await page.getByRole("button", { name: "Genossenschaft" }).click();
  await page.getByRole("button", { name: "Antworten", exact: true }).click();
  await page.getByRole("button", { name: "Unterlagen schreiben" }).click();

  await expect(page.locator(".working")).toHaveCount(0);
  const line = page.getByRole("button", { name: "Rund 40 Reklamationen am Tag bearbeitet" });
  await line.click();
  await expect(page.getByText("Reklamationen bearbeitet, rund 40 am Tag")).toBeVisible();
  await page.getByLabel("Text der Zeile").fill("Rund 40 Reklamationen am Tag gelöst");
  await page.getByRole("button", { name: "Übernehmen" }).click();
  await expect(page.getByRole("button", { name: "Rund 40 Reklamationen am Tag gelöst" })).toBeAttached();
  await noSideScroll(page);

  await page.getByRole("button", { name: "Prüfen" }).click();
  await expect(page.getByText("1 Zeile stammt von dir, alles andere hat einen Beleg.")).toBeVisible();
  await page.getByRole("button", { name: "Schließen" }).click();

  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Herunterladen" }).click();
  expect((await download).suggestedFilename()).toMatch(/Brandt.*\.pdf$/);
  await page.getByRole("button", { name: "Ja, verschickt" }).click();
  await page.getByRole("link", { name: "Zur Übersicht" }).click();
  await expect(page.locator(".stamp").first()).toContainText("Verschickt");
});

test("a wish, a new look and a step back", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: /Teamleitung Kundenservice/ }).first().click();
  await page.getByLabel("Sag, was anders sein soll").fill("Nenn die Ausbildung in der Überschrift");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Die Überschrift nennt jetzt die Ausbildung.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Kundenberaterin und Ausbilderin" })).toBeAttached();
  await page.getByRole("button", { name: "Rückgängig" }).click();
  await expect(page.getByRole("button", { name: "Kundenberaterin mit Erfahrung in der Anleitung" })).toBeAttached();

  const picture = page.locator(".paper img").first();
  const before = await picture.getAttribute("src");
  await page.getByRole("button", { name: "Aussehen" }).click();
  await page.getByRole("button", { name: "Kante" }).click();
  await expect(picture).not.toHaveAttribute("src", before ?? "");
});

test("typing is not lost when a follow-up arrives or another line is clicked", async ({ page }) => {
  // A slow connection: nobody may type into a field that is about to disappear.
  await page.route("**/applications", async (route) => {
    await new Promise((done) => setTimeout(done, 700));
    await route.continue();
  });
  await page.goto("/");
  await page.getByRole("textbox").fill(AD);
  await page.getByRole("button", { name: "Anzeige lesen" }).click();
  await page.getByRole("textbox").fill("Ich tippe gerade");
  await page.locator(".mark.partly").first().click();
  await page.locator(".note").getByRole("button", { name: "Antworten" }).click();
  await expect(page.getByRole("heading", { name: "Hast du schon ein Team vertreten?" })).toBeVisible();
  await page.locator(".mark.open").first().click();
  await page.locator(".note").getByRole("button", { name: "Antworten" }).click();
  await expect(page.getByRole("textbox")).toHaveValue("Ich tippe gerade");
});

test("everything works with the keyboard alone", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("textbox")).toBeFocused();
  await page.keyboard.type("https://");
  await expect(page.getByRole("textbox")).toHaveValue("https://");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "PDF oder Foto" })).toBeFocused();
  await page.goto("/settings");
  await page.getByRole("button", { name: "English" }).press("Enter");
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await page.getByRole("button", { name: "Deutsch" }).press("Enter");
  await expect(page.getByRole("heading", { name: "Einstellungen" })).toBeVisible();
});

test("an agent takes notes, and only the person can confirm them", async ({ page, request }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Menü" }).click();
  await page.getByRole("link", { name: "Profil" }).click();
  await page.getByRole("button", { name: "Agent verbinden" }).click();
  await page.getByLabel("Wie heißt er?").fill("kAIle");
  await page.getByRole("button", { name: "Agent verbinden" }).click();
  const shown = async () => JSON.parse((await page.locator("pre").textContent()) ?? "").mcpServers.applire;
  const setup = await shown();
  await page.getByRole("button", { name: "Claude Desktop" }).click();
  const program = await shown();
  expect(program.command).toMatch(/[\\/]applire(\.exe)?$/);
  expect(program.env).toEqual({ APPLIRE_URL: new URL(setup.url).origin, APPLIRE_KEY: setup.headers.Authorization.slice(7) });

  const agent = async (tool: string, args: object) => {
    const answer = await request.post(setup.url, {
      headers: { ...setup.headers, Accept: "application/json, text/event-stream" },
      data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: `applire_${tool}`, arguments: args } },
    });
    const last = (await answer.text()).split("\n").filter((line) => line.startsWith("data: {")).at(-1) ?? "";
    return JSON.parse(JSON.parse(last.slice(6)).result.content[0].text);
  };
  const job = await agent("add_job", { ad: AD });
  const question = job.questions.find((q: { ask: string }) => q.ask.includes("Team"));
  await agent("note_answer", { application: job.application, question: question.question, words: "Ja, im Urlaub." });

  await page.goto("/");
  await expect(page.getByText("Eine Antwort bestätigen")).toBeVisible();
  await page.goto(new URL(job.open).pathname);
  await expect(page.getByText("kAIle hat das für dich notiert. Stimmt es?")).toBeVisible();
  await expect(page.getByRole("textbox")).toHaveValue("Ja, im Urlaub.");
  await page.getByRole("textbox").fill("Ja, im Urlaub und bei Krankheit.");
  await expect(page.getByRole("button", { name: "Antworten", exact: true })).toBeVisible();
  await page.getByRole("textbox").fill("Ja, im Urlaub.");
  await page.getByRole("button", { name: "Stimmt so" }).click();
  await expect(page.getByText("Du hast die Teamleitung vertreten.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Hast du schon mit SAP IS-U gearbeitet?" })).toBeVisible();
});

test("the app can be quit from its page", async ({ page }) => {
  await page.goto("/settings");
  await page.getByRole("button", { name: "Menü" }).click();
  await page.getByRole("button", { name: "Applire beenden" }).click();
  await expect(page.getByText("Applire ist beendet. Du kannst diese Seite schließen.")).toBeVisible();
});

test("an unreachable Applire says so and comes back by itself", async ({ page }) => {
  await page.goto("/new");
  await page.locator("input[type=file]").setInputFiles({ name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(CV) });
  await page.getByRole("link", { name: "Weiter zur Stelle" }).click();
  await expect(page.getByRole("textbox")).toBeVisible();
  await page.route("**/api/people/*", (route) => route.abort());
  await page.getByRole("link", { name: "Lena Brandt" }).click();
  await expect(page.getByText("Applire antwortet nicht. Läuft es noch?")).toBeVisible();
  await page.unroute("**/api/people/*");
  await expect(page.getByText("Drei Auszubildende angeleitet")).toBeVisible();
});
