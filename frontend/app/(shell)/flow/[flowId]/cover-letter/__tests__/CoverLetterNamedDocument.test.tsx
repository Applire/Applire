// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * RULING H-5 (founder, 2026-11-28): My Documents opens a letter by its id
 * (`/flow/<id>/cover-letter?letter=<id>`). An agent's letter is never recorded on
 * the flow, and a flow started on the click records none; the page shows the named
 * letter when it belongs to the flow's posting, else the flow's own letter.
 */
import { Suspense } from "react";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));
vi.mock("@/components/cover-letter/CoverLetterDocument", () => ({
  CoverLetterDocument: () => <div data-testid="cl-document" />,
}));
vi.mock("@/components/cover-letter/CoverLetterContentTab", () => ({
  CoverLetterContentTab: () => <div data-testid="cl-content-tab" />,
}));
// The actions tab renders its pins slot, so the page's slot content is visible.
vi.mock("@/components/cover-letter/CoverLetterActionsTab", () => ({
  CoverLetterActionsTab: ({ pins }: { pins?: React.ReactNode }) => (
    <div data-testid="cl-actions-tab">{pins}</div>
  ),
}));
vi.mock("@/components/cover-letter/GenerateCoverLetterModal", () => ({
  GenerateCoverLetterModal: () => <div data-testid="cl-modal" />,
}));
vi.mock("@/components/pins/PinnedFactsPanel", () => ({
  PinnedFactsPanel: (props: {
    applicationId: string;
    cvId?: string | null;
    coverLetterId?: string | null;
  }) => (
    <div
      data-testid="pinned-facts-panel-stub"
      data-application={props.applicationId}
      data-cv={props.cvId ?? ""}
      data-letter={props.coverLetterId ?? ""}
    />
  ),
}));

import CoverLetterPage from "../page";

const statusFetched: string[] = [];
function mockFetch(flowState: Record<string, unknown>, letters: Record<string, { job_id: string }>) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.includes("/state")) return { ok: true, json: async () => flowState } as Response;
    const m = url.match(/\/api\/cover-letter\/([^/]+)\/status/);
    if (m) {
      statusFetched.push(m[1]);
      const l = letters[m[1]];
      if (!l) return { ok: false, status: 404, json: async () => ({}) } as Response;
      return {
        ok: true,
        json: async () => ({ cover_letter_id: m[1], status: "ready", job_id: l.job_id, template: "modern_swiss",
          letter_data: { header: { name: "Max" } } }),
      } as Response;
    }
    return { ok: true, json: async () => ({}) } as Response;
  });
}

function renderPage() {
  return render(
    withIntl(
      <Suspense fallback={null}>
        <CoverLetterPage params={Promise.resolve({ flowId: "flow-1" })} />
      </Suspense>,
    ),
  );
}

function atUrl(search: string) {
  window.history.replaceState(null, "", `/flow/flow-1/cover-letter${search}`);
}

const FRESH_FLOW = { job_id: "job-1", application_id: "app-1", job_summary: { role_title: "QA Lead" } };

describe("Letter page — a letter named in the URL (H-5)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    statusFetched.length = 0;
    atUrl("");
    window.sessionStorage.clear();
  });

  it("a fresh flow with no letter recorded opens the named letter of its posting", { timeout: 15000 }, async () => {
    atUrl("?letter=cl-agent");
    mockFetch(FRESH_FLOW, { "cl-agent": { job_id: "job-1" } });
    await act(async () => { renderPage(); });
    expect((await screen.findAllByTestId("cl-document", {}, { timeout: 8000 })).length).toBeGreaterThan(0);
    expect(statusFetched).toContain("cl-agent");
  });

  it("the named letter wins over the letter the flow records", { timeout: 15000 }, async () => {
    atUrl("?letter=cl-agent");
    mockFetch(
      { ...FRESH_FLOW, cover_letter_summary: { cover_letter_id: "cl-flow", status: "ready", template: "classic_german" } },
      { "cl-agent": { job_id: "job-1" }, "cl-flow": { job_id: "job-1" } },
    );
    await act(async () => { renderPage(); });
    await screen.findAllByTestId("cl-document", {}, { timeout: 8000 });
    expect(statusFetched).toEqual(["cl-agent"]);
  });

  it("a letter of another posting is not opened under this flow", { timeout: 15000 }, async () => {
    atUrl("?letter=cl-other");
    mockFetch(
      { ...FRESH_FLOW, cover_letter_summary: { cover_letter_id: "cl-flow", status: "ready", template: "classic_german" } },
      { "cl-other": { job_id: "job-2" }, "cl-flow": { job_id: "job-1" } },
    );
    await act(async () => { renderPage(); });
    await screen.findAllByTestId("cl-document", {}, { timeout: 8000 });
    expect(statusFetched).toEqual(["cl-other", "cl-flow"]);
  });
});
