// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { type APIRequestContext, expect, type Page, test } from "@playwright/test";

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

/** An agent as it comes in from outside, with the setup Applire shows for it. */
function agentOf(request: APIRequestContext, setup: { url: string; headers: Record<string, string> }) {
  return async (tool: string, args: object) => {
    const answer = await request.post(setup.url, {
      headers: { ...setup.headers, Accept: "application/json, text/event-stream" },
      data: { jsonrpc: "2.0", id: 1, method: "tools/call", params: { name: `applire_${tool}`, arguments: args } },
    });
    const last = (await answer.text()).split("\n").filter((line) => line.startsWith("data: {")).at(-1) ?? "";
    const { content, isError } = JSON.parse(last.slice(6)).result;
    return isError ? { refused: content[0].text } : JSON.parse(content[0].text);
  };
}

/** A new person with the CV above, on their profile page. */
async function freshProfile(page: Page) {
  await page.goto("/new");
  await page.locator("input[type=file]").setInputFiles({ name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(CV) });
  await expect(page.getByRole("link", { name: "Weiter zur Stelle" })).toBeVisible();
  await expect(page.getByText("Drei Auszubildende angeleitet")).toBeVisible();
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

  // The ad rarely gives the address. It is written where it stands.
  await page.getByRole("button", { name: "Anschreiben" }).click();
  await page.getByRole("button", { name: /^Lichtblau Energie eG/ }).click();
  await page.getByLabel("Text der Zeile").fill("Lichtblau Energie eG\nHafenweg 3\n48155 Münster");
  await page.getByRole("button", { name: "Übernehmen" }).click();
  await expect(page.getByRole("button", { name: /Hafenweg 3/ })).toBeAttached();
  await page.getByRole("button", { name: "Lebenslauf" }).click();

  await page.getByRole("button", { name: "Prüfen" }).click();
  await expect(page.getByText("1 Zeile stammt von dir, sonst nichts ohne Beleg gefunden.")).toBeVisible();
  await page.getByRole("button", { name: "Schließen" }).click();

  // Portals want them one by one, whichever of the two is being looked at.
  for (const [entry, file] of [
    ["Lebenslauf, PDF", /Brandt_Lebenslauf_.*\.pdf$/],
    ["Anschreiben, PDF", /Brandt_Anschreiben_.*\.pdf$/],
    ["Alles in einem PDF", /Brandt_Bewerbung_.*\.pdf$/],
  ] as const) {
    await page.getByRole("button", { name: "Herunterladen" }).click();
    const download = page.waitForEvent("download");
    await page.getByRole("link", { name: entry }).click();
    expect((await download).suggestedFilename()).toMatch(file);
  }
  await page.getByRole("button", { name: "Ja, verschickt" }).click();
  await expect(page.locator(".paper .stamp")).toContainText("Verschickt");

  // Asked for a star once, and never again. Both projects share one Applire, and the desktop comes first.
  if (test.info().project.name === "desktop") {
    await expect(page.getByRole("link", { name: "Stern auf GitHub geben" })).toHaveAttribute("href", "https://github.com/Applire/Applire");
    await page.getByRole("button", { name: "Applire weiterempfehlen" }).click();
    await expect(page.getByRole("button", { name: "Link kopiert" })).toBeVisible();
    await noSideScroll(page);
  }
  await page.reload();
  await expect(page.locator(".paper .stamp")).toContainText("Verschickt");
  await expect(page.getByText("Hat Applire dir geholfen?")).toHaveCount(0);
  for (const status of ["Eingeladen", "Verschickt"]) {
    await page.getByRole("button", { name: "Menü" }).click();
    await page.getByRole("button", { name: status, exact: true }).click();
    await expect(page.locator(".paper .stamp")).toContainText(status);
  }
  await expect(page.getByText("Hat Applire dir geholfen?")).toHaveCount(0);
  await page.getByRole("link", { name: "Zur Übersicht" }).click();
  await expect(page.locator(".stamp").first()).toContainText("Verschickt");
  // Every stamp is one line on its card. "Eingeladen" once took its looks from a whole page.
  for (const status of ["Eingeladen", "Zusage!", "Abgeschlossen"]) {
    await page.locator("a", { has: page.locator(".stamp") }).first().click();
    await page.getByRole("button", { name: "Menü" }).click();
    await page.getByRole("button", { name: status, exact: true }).click();
    await expect(page.locator(".paper .stamp")).toContainText(status);
    await page.getByRole("link", { name: "Zur Übersicht" }).click();
    const stamp = page.locator(".stamp").first();
    await expect(stamp).toContainText(status);
    expect((await stamp.boundingBox())?.height, status).toBeLessThan(70);
  }
});

test("an ad that cannot be opened says so and takes the text instead @phone", async ({ page }) => {
  await page.goto("/new");
  await page.locator("input[type=file]").setInputFiles({ name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(CV) });
  await page.getByRole("link", { name: "Weiter zur Stelle" }).click();
  // Nobody is at home there, and the address is as long as those of the job boards.
  await page.getByRole("textbox").fill(`https://www.jobs.invalid/anzeige?id=${"0123456789abcdef".repeat(12)}&seite=2`);
  await page.getByRole("button", { name: "Anzeige lesen" }).click();
  await expect(page.getByRole("heading", { name: "Anzeige nicht gelesen" })).toBeVisible();
  await page.getByRole("link", { name: "Zur Übersicht" }).click();

  const card = page.getByRole("link", { name: /Anzeige nicht gelesen/ });
  await expect(card).toContainText("jobs.invalid");
  await expect(card).toContainText("Text einfügen");
  expect(await card.evaluate((x) => x.scrollWidth - x.clientWidth)).toBeLessThanOrEqual(0);
  await noSideScroll(page);

  await card.click();
  const field = page.getByLabel("Diese Adresse kann ich nicht öffnen.");
  await expect(field).toHaveValue(/jobs\.invalid/); // a typo can be put right
  await field.fill(AD);
  await page.getByRole("button", { name: "Anzeige lesen" }).click();
  await expect(page.getByRole("heading", { name: "Hast du schon mit SAP IS-U gearbeitet?" })).toBeVisible();
});

test("one click leads from an application back to the ad @phone", async ({ page, context }) => {
  await context.route("https://jobs.example.org/**", (route) => route.fulfill({ contentType: "text/html", body: "<h1>Stelle 7</h1>" }));
  await freshProfile(page);
  await page.getByRole("link", { name: "Weiter zur Stelle" }).click();
  await page.getByRole("textbox").fill(AD); // as text, so nobody knows the page yet
  await page.getByRole("button", { name: "Anzeige lesen" }).click();
  await expect(page.getByRole("heading", { name: "Hast du schon mit SAP IS-U gearbeitet?" })).toBeVisible();

  const link = page.getByRole("link", { name: "Zur Anzeige" });
  const field = page.getByLabel("Link zur Anzeige ergänzen");
  const add = async (address: string) => {
    await page.getByRole("button", { name: "Link zur Anzeige ergänzen" }).click();
    await field.fill(address);
    await field.press("Enter");
  };
  await add("javascript://jobs.example.org/%0aalert(1)");
  await expect(page.getByRole("status")).toContainText("Diese Adresse kann ich nicht öffnen.");
  await expect(field).toHaveValue(/^javascript/); // it can be put right
  await noSideScroll(page);
  await field.press("Escape");
  await add("jobs.example.org/falsch");
  await expect(link).toBeVisible();
  await page.getByRole("button", { name: "Rückgängig" }).click();
  await add("jobs.example.org/stelle?id=7");
  await expect(link).toHaveAttribute("href", "https://jobs.example.org/stelle?id=7");
  await page.reload();
  const opens = async (from: typeof link) => {
    const tab = page.waitForEvent("popup");
    await from.click();
    await expect((await tab).getByRole("heading", { name: "Stelle 7" })).toBeVisible();
    await (await tab).close();
  };
  await opens(link);
  await page.getByRole("button", { name: "Menü" }).click();
  await expect(link).toHaveCount(1); // not there a second time
  await page.keyboard.press("Escape");

  // And again when it is needed: the documents are there, now they have to be handed in.
  await page.getByRole("button", { name: "Reicht, jetzt schreiben" }).click();
  await expect(page.locator(".working")).toHaveCount(0);
  await page.getByRole("button", { name: "Herunterladen" }).click();
  await page.getByRole("link", { name: "Lebenslauf, PDF" }).click();
  const toast = page.locator(".toast");
  await expect(toast).toContainText("Schon verschickt?");
  await noSideScroll(page);
  await opens(toast.getByRole("link", { name: "Zur Anzeige" }));
  await toast.getByRole("button", { name: "Ja, verschickt" }).click();
  await expect(page.locator(".paper .stamp")).toContainText("Verschickt");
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
  await page.keyboard.press("Escape");
  await expect(page.locator(".tray")).toHaveCount(0);
});

test("another person above the letter: the greeting is brought up, and the change can be undone", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: /Teamleitung Kundenservice/ }).first().click();
  await page.getByRole("button", { name: "Anschreiben" }).click();
  const change = async (text: string) => {
    await page.locator(".paper").getByRole("button", { name: /^Lichtblau Energie eG/ }).click();
    await page.getByLabel("Text der Zeile").fill(text);
    await page.getByRole("button", { name: "Übernehmen" }).click();
  };
  const address = page.locator(".paper").getByRole("button", { name: /^Lichtblau Energie eG/ });
  await change("Lichtblau Energie eG\nHerr Lars Overbeck");
  await expect(address).toHaveAccessibleName(/Lars Overbeck/);
  await expect(page.getByText("Passt die Anrede noch?")).toHaveCount(0);
  await change("Lichtblau Energie eG\nFrau Julia Brandt");
  await expect(page.getByText("Passt die Anrede noch?")).toBeVisible();
  await page.locator(".toast").getByRole("button", { name: "Rückgängig" }).click();
  await expect(address).toHaveAccessibleName(/Lars Overbeck/);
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
  await page.reload();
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

  const agent = agentOf(request, setup);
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

test("an agent suggests corrections, and only the person takes them over @phone", async ({ page, request }) => {
  await freshProfile(page);
  await page.getByRole("button", { name: "Agent verbinden" }).click();
  await page.getByLabel("Wie heißt er?").fill("kAIle");
  await page.getByRole("button", { name: "Agent verbinden" }).click();
  const agent = agentOf(request, JSON.parse((await page.locator("pre").textContent()) ?? "").mcpServers.applire);
  const suggest = (args: object) => agent("suggest_correction", args);

  const invented = await suggest({ change: "reword", entries: ["f3"], words: "Ja, genau.", values: { text: "30 Auszubildende geführt" } });
  expect(invented.refused).toContain("30");
  const words = "Es waren eher 60 am Tag.";
  const { open } = await suggest({ change: "reword", entries: ["f2"], words, values: { text: "Rund 60 Reklamationen am Tag bearbeitet" } });
  await suggest({ change: "remove", entries: ["f3"], words: "Das war eine Kollegin." });

  await page.goto("/");
  await page.getByRole("link", { name: "2 Vorschläge ansehen" }).click();
  await expect(page).toHaveURL(new RegExp(new URL(open).pathname));
  await expect(page.getByRole("heading", { name: "Vorschläge von kAIle" })).toBeVisible();
  const cards = page.locator(".suggestion");
  await expect(cards.first()).toContainText("Rund 40 Reklamationen am Tag bearbeitet");
  await expect(cards.first()).toContainText("Rund 60 Reklamationen am Tag bearbeitet");
  await expect(cards.first().locator("mark")).toHaveText(words);
  await expect(page.locator(".fact", { hasText: "Rund 40 Reklamationen" })).toBeVisible(); // nothing has changed
  await noSideScroll(page);

  await cards.first().getByRole("button", { name: "Übernehmen" }).click();
  await page.locator(".fact", { hasText: "Rund 60 Reklamationen am Tag bearbeitet" }).click();
  await expect(page.locator(".origin")).toHaveText("aus cv.txt; von dir, über kAIle");
  await page.getByRole("button", { name: "Abbrechen" }).click();
  await page.getByRole("button", { name: "Ablehnen" }).click();
  await expect(cards).toHaveCount(0);
  await expect(page.locator(".fact", { hasText: "Drei Auszubildende angeleitet" })).toBeVisible();

  await suggest({ change: "add", kind: "certificate", words: "Den Ausbilderschein habe ich 2021 gemacht.", values: { name: "Ausbilderschein", date: "2021" } });
  await suggest({ change: "add", entries: ["p1"], words: "Ich habe auch Urlaubspläne gemacht.", values: { text: "Urlaubspläne gemacht" } });
  const own = "Rund 60 Reklamationen am Tag erfolgreich bearbeitet";
  await suggest({ change: "reword", entries: ["f2"], words: "Ja, lief gut.", values: { text: own } });
  await page.reload();
  await expect(cards.last().locator(".own")).toHaveText("erfolgreich (kAIle)"); // the name is for screen readers
  await expect(cards.last()).toContainText("Unterstrichen: Worte von kAIle, einzeln übernehmen.");
  await page.getByRole("button", { name: "Alle übernehmen" }).click();
  await expect(cards).toHaveCount(1);
  await expect(page.locator(".fact", { hasText: own })).toHaveCount(0);
  await cards.getByRole("button", { name: "Übernehmen" }).click();
  await expect(cards).toHaveCount(0);
  await expect(page.locator(".fact", { hasText: own })).toBeVisible();
  await expect(page.locator(".fact", { hasText: "Urlaubspläne gemacht" })).toBeVisible();
  await expect(page.locator(".tag", { hasText: "Ausbilderschein, 2021" })).toBeVisible();
});

test("mistakes in the profile are put right by hand @phone", async ({ page }) => {
  await freshProfile(page);
  const tag = (text: string) => page.locator(".tag", { hasText: text });
  const add = async (section: string, values: Record<string, string>) => {
    await page.getByRole("button", { name: `Ergänzen: ${section}` }).click();
    for (const [name, value] of Object.entries(values)) await page.getByLabel(name).fill(value);
    await page.getByRole("button", { name: "Speichern" }).click();
    // The form closes once it is saved. Until then the next one would be a second one.
    await expect(page.getByRole("button", { name: "Speichern" })).toHaveCount(0);
  };
  await add("Weiterbildung", { Bezeichnung: "Ersthelferin", Datum: "03/2021" });
  await expect(tag("Ersthelferin, 03/2021")).toBeVisible();
  await add("Weiterbildung", { Bezeichnung: "Erste Hilfe", Aussteller: "Rotes Kreuz" });
  await add("Sprachen", { Bezeichnung: "Englisch", Niveau: "B1" });
  await page.getByRole("button", { name: "Englisch, B1", exact: true }).click();
  await page.getByLabel("Niveau").fill("B2");
  await page.getByRole("button", { name: "Speichern" }).click();
  await expect(tag("Englisch, B2")).toBeVisible();

  await page.getByRole("button", { name: "Ersthelferin, 03/2021", exact: true }).click();
  await page.getByRole("button", { name: "Zusammenlegen" }).click();
  await page.getByLabel("Zusammenlegen mit").selectOption({ label: "Erste Hilfe, Rotes Kreuz" });
  await page.getByRole("button", { name: "Zusammenlegen" }).click();
  await expect(tag("Erste Hilfe, Rotes Kreuz, 03/2021")).toBeVisible();
  await expect(tag("Ersthelferin")).toHaveCount(0);

  await page.locator(".fact", { hasText: "Einführung von Zendesk" }).click();
  await page.getByRole("button", { name: "Zusammenlegen" }).click();
  await page.getByLabel("Zusammenlegen mit").selectOption({ label: "Drei Auszubildende angeleitet" });
  await noSideScroll(page);
  await page.getByRole("button", { name: "Zusammenlegen" }).click();
  await expect(page.locator(".fact", { hasText: "Drei Auszubildende angeleitet; Einführung von Zendesk begleitet" })).toBeVisible();

  await page.locator(".station", { hasText: "Modehaus Linde" }).getByRole("button", { name: "Menü" }).click();
  await page.getByRole("button", { name: "Zusammenlegen" }).click();
  await page.getByLabel("Zusammenlegen mit").selectOption({ index: 1 });
  await page.getByRole("button", { name: "Zusammenlegen" }).click();
  await expect(page.locator(".station")).toHaveCount(1);
  await expect(page.locator(".station")).toContainText("Kasse und Beratung");
});

test("what is removed can be taken back, and an unreadable date is not swallowed @phone", async ({ page }) => {
  await freshProfile(page);
  const stations = page.locator(".station");
  const before = await stations.count();
  await stations.first().getByRole("button", { name: "Menü" }).click();
  await page.getByRole("button", { name: "Entfernen", exact: true }).click();
  await expect(stations).toHaveCount(before - 1);
  await page.getByRole("button", { name: "Rückgängig" }).click();
  await expect(stations).toHaveCount(before);

  await stations.first().getByRole("button", { name: "Menü" }).click();
  await page.getByRole("button", { name: "Ändern", exact: true }).click();
  await page.getByLabel("Beginn").fill("irgendwann");
  await page.getByRole("button", { name: "Speichern" }).click();
  await expect(page.getByRole("status")).toContainText("Dieses Datum verstehe ich nicht");
  await page.getByLabel("Beginn").fill("Mai 2019");
  await page.getByLabel("In anderer Sprache").fill("Customer Advisor; Service Agent");
  await page.getByRole("button", { name: "Speichern" }).click();
  await expect(stations.first()).toContainText("05/2019");
  await expect(stations.first()).toContainText("Customer Advisor; Service Agent");
});

test("a broken file among good ones is still named afterwards", async ({ page }) => {
  await page.goto("/new");
  await page.locator("input[type=file]").setInputFiles([
    { name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(CV) },
    { name: "kaputt.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.4 broken") },
  ]);
  await expect(page.getByRole("link", { name: "Weiter zur Stelle" })).toBeVisible();
  await expect(page.getByText("Nicht lesbar: kaputt.pdf")).toBeVisible();
});

test("a link to something deleted leads home", async ({ page }) => {
  await freshProfile(page);
  await page.goto("/p/unknown");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.goto("/a/unknown");
  await expect(page.getByRole("alert")).toContainText("Das gibt es nicht mehr.");
  await page.getByRole("alert").getByRole("link").click();
  await expect(page.getByRole("textbox")).toBeVisible();
});

test("feedback is a mail of one's own @phone", async ({ page }) => {
  await page.goto("/new");
  await page.locator("input[type=file]").setInputFiles({ name: "cv.txt", mimeType: "text/plain", buffer: Buffer.from(CV) });
  await page.getByRole("link", { name: "Weiter zur Stelle" }).click();
  await page.getByRole("button", { name: "Menü" }).click();
  await page.getByRole("button", { name: "Feedback" }).click();

  const mail = page.getByRole("link", { name: "Mail öffnen" });
  const address = decodeURIComponent((await mail.getAttribute("href")) ?? "");
  expect(address).toMatch(/^mailto:kontakt@applire\.de\?subject=Applire \d/);
  expect(address).toContain("scripted"); // the model, and nothing about the person
  expect(address).not.toContain("Brandt");
  await noSideScroll(page);
  await page.getByRole("button", { name: "Schließen" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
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

test("a newer version is offered to whoever wants to know", async ({ page }) => {
  let asked = 0;
  const looked: string[] = [];
  await page.route("**/api/update*", (route) => {
    asked += 1;
    looked.push(new URL(route.request().url()).search);
    return route.fulfill({ json: { newer: { version: "99.0.1", url: "https://github.com/Applire/Applire/releases/tag/v99.0.1" } } });
  });
  await page.goto("/settings");
  const wants = page.getByRole("checkbox", { name: "Täglich bei GitHub nach neuen Versionen sehen" });
  await expect(wants).not.toBeChecked();
  expect(asked).toBe(0);
  await wants.click();
  await expect(wants).toBeChecked();
  await expect(page.getByRole("link", { name: "Applire 99.0.1 herunterladen" })).toHaveAttribute("href", /releases\/tag\/v99/);
  const early = page.getByRole("checkbox", { name: "Auch Vorabversionen zum Ausprobieren" });
  await expect(early).not.toBeChecked();
  expect(new Set(looked)).toEqual(new Set(["?now=true"])); // whoever looks here wants to know now
  const before = asked;
  await early.click();
  await expect(early).toBeChecked();
  await expect.poll(() => asked).toBeGreaterThan(before);
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Applire 99.0.1 herunterladen" })).toBeVisible();
  await page.goto("/settings");
  await wants.click();
  await expect(early).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Applire 99.0.1 herunterladen" })).toHaveCount(0);
});
