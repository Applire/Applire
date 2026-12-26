// Copyright (C) 2024-2026 Tobias Rosenbaum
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

import { describe, it, expect, vi, beforeEach } from "vitest";
import { StrictMode } from "react";
import { render, screen, waitFor } from "@testing-library/react";
import { comparison, importFile, importStatus } from "@/lib/test-utils/import-status";
import type { ImportStatus } from "@/lib/import-status";
import FlowIndexPage from "../page";

const mockPush = vi.fn();
const mockReplace = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: mockReplace }),
}));

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string) => key,
}));

// React 19 `use()` reads instrumented promises synchronously — avoids
// Suspense plumbing in jsdom.
function fulfilledParams(flowId: string) {
  const p = Promise.resolve({ flowId });
  return Object.assign(p, { status: "fulfilled", value: { flowId } });
}

describe("FlowIndexPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    mockPush.mockReset();
    mockReplace.mockReset();
  });

  /** A flow at jd_analysis with a job; `later` is the state the poll finds. */
  function mockFlow(opts: { status: ImportStatus; waits?: boolean; next?: string; later?: string }) {
    const posts: string[] = [];
    let stateReads = 0;
    global.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "POST") posts.push(url.replace(/^.*\/api/, "/api"));
      const json = (body: unknown) => ({ ok: true, json: async () => body }) as Response;
      if (url.includes("/api/flow/f1/state")) {
        stateReads += 1;
        return json({
          job_id: "j1",
          current_step: stateReads > 1 && opts.later ? opts.later : "jd_analysis",
          available_actions: { next: opts.next ?? "gap_analysis" },
        });
      }
      if (url.includes("/api/job/j1/gap-jobs")) return json({ gap_job_id: "g1", waits_for_files: opts.waits ?? false });
      if (url.includes("/api/profile/import-status")) return json(opts.status);
      if (url.includes("/api/flow/f1/advance")) return json({ current_step: "cv_import" });
      return { ok: false, status: 404, json: async () => ({}) } as Response;
    }) as unknown as typeof fetch;
    return posts;
  }

  it("orders exactly ONE comparison under StrictMode double-mount, and goes on when the server has moved the flow", async () => {
    const posts = mockFlow({ status: importStatus([], { comparisons: [comparison("running")] }), later: "gap_analysis" });
    render(
      <StrictMode>
        <FlowIndexPage params={fulfilledParams("f1")} />
      </StrictMode>,
    );
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/flow/f1/gaps"), { timeout: 8000 });
    // The step is the server's to advance (ADR-109 cl. 7).
    expect(posts).toEqual(["/api/job/j1/gap-jobs"]);
  }, 10000);

  it("shows the files while they are read, never the empty import form", async () => {
    const posts = mockFlow({
      status: importStatus([importFile("reading")], { comparisons: [comparison("waiting")] }),
      waits: true,
      next: "cv_import",
    });
    render(<FlowIndexPage params={fulfilledParams("f1")} />);
    expect(await screen.findByTestId("start-reading")).toBeInTheDocument();
    expect(screen.getByTestId("import-file")).toHaveTextContent("reading.pdf");
    expect(posts).toEqual(["/api/job/j1/gap-jobs"]);
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("without a profile and without files it leads to the import step", async () => {
    mockFlow({ status: importStatus(), next: "cv_import" });
    render(<FlowIndexPage params={fulfilledParams("f1")} />);
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/flow/f1/import"));
  });

  it("a failed comparison is said, with a way to repeat it", async () => {
    mockFlow({ status: importStatus([], { comparisons: [comparison("failed")] }) });
    render(<FlowIndexPage params={fulfilledParams("f1")} />);
    expect(await screen.findByTestId("comparison-failed")).toBeInTheDocument();
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("never advances a job-less flow into gap_analysis — that step needs an artifact only a job can produce (#789 L23)", async () => {
    // A flow with no job (the CV-only upload) that the backend labels "returning"
    // offers `next: gap_analysis`. Gap analyses are per job, so there is no
    // artifact_id to send, and the backend answers the advance 422 (artifact_id
    // required). The client used to fire it anyway and recover on the failure by
    // bouncing to the dashboard — a 422 on the first thing a new user does.
    const posts: string[] = [];
    global.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/flow/f2/state")) {
        return {
          ok: true,
          json: async () => ({
            flow_id: "f2",
            job_id: null,
            user_type: "returning",
            current_step: "jd_analysis",
            available_actions: { next: "gap_analysis" },
          }),
        } as Response;
      }
      if (init?.method === "POST") {
        posts.push(url);
        return { ok: false, status: 422, json: async () => ({ detail: "artifact_id is required" }) } as Response;
      }
      return { ok: false, status: 404, json: async () => ({}) } as Response;
    }) as unknown as typeof fetch;

    render(<FlowIndexPage params={fulfilledParams("f2")} />);

    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/"));
    expect(posts).toEqual([]);
  });

  it("still advances a job-less NEW flow into cv_import, which records no artifact (#789 L23)", async () => {
    const bodies: unknown[] = [];
    global.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/flow/f3/state")) {
        return {
          ok: true,
          json: async () => ({
            flow_id: "f3",
            job_id: null,
            user_type: "new",
            current_step: "jd_analysis",
            available_actions: { next: "cv_import" },
          }),
        } as Response;
      }
      if (url.includes("/api/flow/f3/advance") && init?.method === "POST") {
        bodies.push(JSON.parse(String(init.body)));
        return { ok: true, json: async () => ({ current_step: "cv_import" }) } as Response;
      }
      return { ok: false, status: 404, json: async () => ({}) } as Response;
    }) as unknown as typeof fetch;

    render(<FlowIndexPage params={fulfilledParams("f3")} />);

    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/flow/f3/import"));
    expect(bodies).toEqual([{ step: "cv_import" }]);
  });
});
