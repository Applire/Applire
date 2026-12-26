// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { comparison, importFile, importStatus } from "@/lib/test-utils/import-status";
import type { ImportStatus } from "@/lib/import-status";
import { ImportCard, ImportLine } from "../ImportCard";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }) }));

const realFetch = globalThis.fetch;
let calls: { url: string; body: unknown }[];
let ok: boolean;
beforeEach(() => {
  calls = [];
  ok = true;
  push.mockReset();
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "POST") calls.push({ url: String(input), body: init.body });
    return new Response(JSON.stringify({ import_id: "new" }), { status: ok ? 202 : 500 });
  }) as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = realFetch;
});

const card = (status: ImportStatus, onChanged = vi.fn(async () => undefined)) => {
  render(withIntl(<ImportCard status={status} onChanged={onChanged} />, "de"));
  return onChanged;
};

describe("ImportCard while files are read", () => {
  it("names the count, every file with its state, and what works meanwhile", () => {
    card(importStatus([importFile("read"), importFile("reading"), importFile("waiting")]));
    expect(screen.getByRole("status")).toHaveTextContent("1 von 3 Dateien gelesen");
    expect(screen.getAllByTestId("import-file").map((r) => r.textContent)).toEqual([
      "read.pdfgelesen", "reading.pdfwird gelesen", "waiting.pdfwartet",
    ]);
    expect(screen.getByText("Du kannst schon eine Stelle hinzufügen")).toBeInTheDocument();
    expect(screen.queryByTestId("import-card-close")).toBeNull();
  });

  it("collapsed, it still shows a file that needs the person", () => {
    card(importStatus([importFile("read"), importFile("reading"), importFile("question")]));
    fireEvent.click(screen.getByRole("button", { name: "Dateien ausblenden" }));
    expect(screen.getAllByTestId("import-file")).toHaveLength(1);
    expect(screen.getByTestId("file-take")).toBeInTheDocument();
  });

  it("without files there is no card", () => {
    card(importStatus());
    expect(screen.queryByTestId("import-card")).toBeNull();
  });
});

describe("a held file (ruling R2-4)", () => {
  it.each([
    [{ gate: "not_a_cv" as const }, "In dieser Datei hat Applire keinen Lebenslauf erkannt."],
    [
      { gate: "name_divergence" as const, cv_name: "Maria Klein", account_name: "Jana Berger" },
      "In dieser Datei steht der Name „Maria Klein“, in deinem Profil „Jana Berger“.",
    ],
    [{ gate: "name_divergence" as const }, "In dieser Datei steht kein Name"],
    [{ gate: "review_not_run" as const }, "konnte das Ergebnis aber nicht prüfen"],
  ])("says why: %o", (over, text) => {
    card(importStatus([importFile("question", over)]));
    expect(screen.getByTestId("import-file")).toHaveTextContent(text);
    expect(screen.getByTestId("import-file")).toHaveTextContent("Rückfrage");
  });

  it.each([["file-take", "merge"], ["file-leave-out", "discard"]])("%s answers %s", async (id, action) => {
    const changed = card(importStatus([importFile("question")]));
    fireEvent.click(screen.getByTestId(id));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toContain("/api/profile/import-jobs/question/answer");
    expect(JSON.parse(String(calls[0].body))).toEqual({ action });
  });

  it("the comparison says that it waits for the answer", () => {
    card(importStatus([importFile("question")], { comparisons: [comparison("waiting")] }));
    expect(screen.getByTestId("comparison-waits-for-answer")).toBeInTheDocument();
    expect(screen.queryByTestId("import-card-close")).toBeNull();
  });

  it("a failed take-over keeps the question and says so", () => {
    card(importStatus([importFile("question", { error_code: "llm_timeout" })]));
    expect(screen.getByRole("alert")).toHaveTextContent("Dein Profil ist unverändert");
    expect(screen.getByTestId("file-take")).toBeInTheDocument();
  });
});

describe("a failed file", () => {
  it("is named with its reason; another file stands in for it", async () => {
    const changed = card(importStatus([importFile("read"), importFile("failed", { error_code: "ocr_unavailable" })]));
    const rows = screen.getAllByTestId("import-file");
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("failed.pdf");
    expect(rows[0]).toHaveTextContent("Diese Datei ist ein Scan");
    fireEvent.change(screen.getByTestId("file-replace-input"), {
      target: { files: [new File(["x"], "neu.pdf", { type: "application/pdf" })] },
    });
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(calls[0].url).toContain("replaces=failed");
  });

  it("can be left out", async () => {
    const changed = card(importStatus([importFile("failed")]));
    fireEvent.click(screen.getByTestId("file-go-without"));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(calls[0].url).toContain("/import-jobs/failed/settle");
  });

  it("an action the server refuses is said, not swallowed", async () => {
    ok = false;
    card(importStatus([importFile("failed")]));
    fireEvent.click(screen.getByTestId("file-go-without"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Das hat nicht geklappt");
  });
});

describe("what came of it", () => {
  it("the finished comparison with its numbers and the way to it", () => {
    card(importStatus([importFile("read")], { comparisons: [comparison("ready")], undated_positions: 2 }));
    const row = screen.getByTestId("comparison-ready");
    expect(row).toHaveTextContent("Der Abgleich mit „Projektleitung“ ist fertig");
    expect(row).toHaveTextContent("Dein Profil deckt 8 von 12 Anforderungen ab, 3 sind noch offen.");
    fireEvent.click(within(row).getByRole("button"));
    expect(push).toHaveBeenCalledWith("/flow/f1/gaps?undated=2");
  });

  it("a failed comparison can be started again", async () => {
    const changed = card(importStatus([importFile("read")], { comparisons: [comparison("failed")] }));
    fireEvent.click(within(screen.getByTestId("comparison-failed")).getByRole("button"));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(calls[0].url).toContain("/api/job/j1/gap-jobs");
  });

  it.each([
    ["log_consent_required", "Es fehlt deine Einwilligung, dass dieses Testsystem deine Eingaben protokolliert."],
    ["instance_daily_limit", "Das Tageslimit dieses Systems ist erreicht. Morgen geht es weiter."],
  ])("a refused comparison (%s) says what is missing and not that it failed", async (error_code, reason) => {
    const changed = card(importStatus([importFile("read")], { comparisons: [comparison("failed", { error_code })] }));
    const row = screen.getByTestId("comparison-failed");
    expect(row).toHaveTextContent("Der Abgleich mit „Projektleitung“ ist nicht gestartet");
    expect(row).toHaveTextContent(reason);
    ok = false;
    fireEvent.click(within(row).getByRole("button"));
    await waitFor(() => expect(changed).toHaveBeenCalled());
  });

  it("a failed one does not claim that the profile is as it was", () => {
    card(importStatus([importFile("read")], { comparisons: [comparison("failed", { error_code: "gap_failed" })] }));
    expect(screen.getByTestId("comparison-failed")).toHaveTextContent("Dein Profil ist gespeichert. Versuch den Abgleich noch einmal.");
  });

  it("contradictions: the count, and the end-date example only when it is true", () => {
    card(importStatus([importFile("read")], { conflicts: 2 }));
    expect(screen.getByTestId("import-conflicts")).toHaveTextContent("In 2 Punkten widersprechen sich deine Lebensläufe");
    expect(screen.getByTestId("import-conflicts")).not.toHaveTextContent("Enddaten");
  });

  it("closes only when nothing is open", async () => {
    const changed = card(importStatus([importFile("read")]));
    fireEvent.click(screen.getByTestId("import-card-close"));
    await waitFor(() => expect(changed).toHaveBeenCalled());
    expect(calls[0].url).toContain("/api/profile/import-status/close");
  });
});

describe("ImportLine (profile page)", () => {
  it("one line while files are read, the files on demand, gone afterwards", () => {
    const { rerender } = render(
      withIntl(<ImportLine status={importStatus([importFile("read"), importFile("reading")])} onChanged={vi.fn()} />, "de"),
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "1 von 2 Dateien gelesen. Bearbeiten kannst du dein Profil wieder, sobald alles gelesen ist.",
    );
    expect(screen.queryByTestId("import-files")).toBeNull();
    fireEvent.click(screen.getByTestId("import-line-toggle"));
    expect(screen.getAllByTestId("import-file")).toHaveLength(2);
    rerender(withIntl(<ImportLine status={importStatus([importFile("read")])} onChanged={vi.fn()} />, "de"));
    expect(screen.queryByTestId("import-line")).toBeNull();
  });
});
