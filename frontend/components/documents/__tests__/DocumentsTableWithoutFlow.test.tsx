// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

/**
 * RULING H-5 (founder, 2026-11-28): a document whose application has no flow (the
 * agent door's application, not started) opens from My Documents too. "Öffnen"
 * starts the application's guided flow ON THE CLICK (never on list load) through
 * `POST /api/applications/{id}/start` and then opens the named document. A failed
 * start says so and opens nothing.
 */
import { afterEach, describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { DocumentsTable, type DocumentItem } from "../DocumentsTable";

vi.mock("next-intl", () => ({
  useLocale: () => "en",
  useTranslations: () => (key: string) => key,
}));
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const FAR = new Date(Date.now() + 60 * 24 * 36e5).toISOString();
const NOW = new Date().toISOString();

const AGENT_CV: DocumentItem = {
  cv_id: "cv-agent", flow_id: null, application_id: "app-1", role_title: "Head of Backend", company_name: "NovaPay",
  template: "classic_german", status: "ready", created_at: NOW, expires_at: FAR, origin: "agent", open_points: 5,
};
const AGENT_LETTER: DocumentItem = {
  kind: "cover_letter", cv_id: null, flow_id: null, application_id: "app-2", role_title: "QA Lead", company_name: "Varena",
  template: "classic_german", status: "ready", created_at: NOW, expires_at: FAR, origin: "agent",
  cover_letter: { cover_letter_id: "cl-agent", status: "ready", created_at: NOW, expires_at: FAR },
};

type Reply = { status: number; body?: unknown };
function mockFetch(replies: Record<string, Reply>) {
  const calls: string[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = typeof input === "string" ? input : input.toString();
    calls.push(`${init?.method ?? "GET"} ${url}`);
    const key = Object.keys(replies).find((k) => `${init?.method ?? "GET"} ${url}`.endsWith(k));
    const r = key ? replies[key] : { status: 404 };
    return { ok: r.status < 300, status: r.status, json: async () => r.body ?? {} } as Response;
  });
  return calls;
}

function renderRows(items: DocumentItem[]) {
  render(<DocumentsTable items={items} total={items.length} page={1} pageSize={10} onPageChange={vi.fn()} />);
}

describe("DocumentsTable — a document without a flow (H-5)", () => {
  afterEach(() => { vi.restoreAllMocks(); push.mockClear(); });

  it("the row has its Öffnen button, and listing it starts nothing", () => {
    const calls = mockFetch({});
    renderRows([AGENT_CV]);
    expect(screen.getByTestId("documents-table-open-btn")).toBeInTheDocument();
    expect(calls).toEqual([]);
  });

  it("Öffnen starts the flow, then opens the named CV", async () => {
    const calls = mockFetch({ "POST /api/applications/app-1/start": { status: 200, body: { flow_session_id: "flow-new" } } });
    renderRows([AGENT_CV]);
    fireEvent.click(screen.getByTestId("documents-table-open-btn"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/flow-new/cv?cv=cv-agent"));
    expect(calls).toEqual(["POST /api/applications/app-1/start"]);
  });

  it("a letter row without a flow starts the flow, then opens the named letter", async () => {
    mockFetch({ "POST /api/applications/app-2/start": { status: 200, body: { flow_session_id: "flow-l" } } });
    renderRows([AGENT_LETTER]);
    fireEvent.click(screen.getByTestId("documents-table-open-btn"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/flow-l/cover-letter?letter=cl-agent"));
  });

  it("the letter line under a CV row without a flow starts the flow too", async () => {
    mockFetch({ "POST /api/applications/app-1/start": { status: 200, body: { flow_session_id: "flow-new" } } });
    renderRows([{ ...AGENT_CV, cover_letter: { cover_letter_id: "cl-1", status: "ready", created_at: NOW, expires_at: FAR } }]);
    fireEvent.click(screen.getByTestId("documents-letter-open"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/flow-new/cover-letter?letter=cl-1"));
  });

  it("a flow started meanwhile (409) is read back and the document opens", async () => {
    mockFetch({
      "POST /api/applications/app-1/start": { status: 409 },
      "GET /api/applications/app-1": { status: 200, body: { flow_session_id: "flow-meanwhile" } },
    });
    renderRows([AGENT_CV]);
    fireEvent.click(screen.getByTestId("documents-table-open-btn"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/flow-meanwhile/cv?cv=cv-agent"));
  });

  it("a failed start says so and opens nothing", async () => {
    mockFetch({ "POST /api/applications/app-1/start": { status: 500 } });
    renderRows([AGENT_CV]);
    fireEvent.click(screen.getByTestId("documents-table-open-btn"));
    expect(await screen.findByTestId("documents-open-error")).toHaveTextContent("openFailed");
    expect(push).not.toHaveBeenCalled();
  });

  it("another person's application (404) opens nothing", async () => {
    mockFetch({});
    renderRows([AGENT_CV]);
    fireEvent.click(screen.getByTestId("documents-table-open-btn"));
    expect(await screen.findByTestId("documents-open-error")).toBeInTheDocument();
    expect(push).not.toHaveBeenCalled();
  });

  it("a row with a flow opens directly, no start", async () => {
    const calls = mockFetch({});
    renderRows([{ ...AGENT_CV, flow_id: "flow-1" }]);
    fireEvent.click(screen.getByTestId("documents-table-open-btn"));
    expect(push).toHaveBeenCalledWith("/flow/flow-1/cv?cv=cv-agent");
    expect(calls).toEqual([]);
  });
});
