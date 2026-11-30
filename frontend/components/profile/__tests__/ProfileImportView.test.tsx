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

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { ProfileImportView } from "../ProfileImportView";

const mockPush = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
  usePathname: () => "/profile/upload",
}));

vi.mock("next-intl", () => ({
  useTranslations: () => (key: string) => key,
  useLocale: () => "de",
}));

function makeFetchMock(response: object, ok = true, status = 200) {
  return vi.fn().mockResolvedValue({
    ok,
    status,
    json: () => Promise.resolve(response),
    statusText: ok ? "OK" : "Error",
  });
}

/**
 * URL-dispatched fetch mock for the async CV import contract (#114 / US177):
 * POST /api/profile/import-jobs → 202 {import_id}; GET /import-jobs/{id} → poll
 * response. `extra` handles any additional endpoints (flow state, gaps, resolve…).
 */
function importJobsMock(
  pollResponse: object | ((url: string) => object),
  extra?: (url: string) => { ok: boolean; status?: number; body: object } | null
) {
  return vi.fn((url: unknown) => {
    const u = url as string;
    const hit = extra?.(u);
    if (hit)
      return Promise.resolve({
        ok: hit.ok,
        status: hit.status ?? (hit.ok ? 200 : 500),
        statusText: hit.ok ? "OK" : "Error",
        json: () => Promise.resolve(hit.body),
      });
    if (u.includes("/api/profile/uploads"))
      return Promise.resolve({ ok: true, json: () => Promise.resolve([]) });
    if (u.includes("/api/profile/import-jobs/")) {
      const body = typeof pollResponse === "function" ? pollResponse(u) : pollResponse;
      return Promise.resolve({ ok: true, json: () => Promise.resolve(body) });
    }
    if (u.includes("/api/profile/import-jobs"))
      return Promise.resolve({
        ok: true,
        status: 202,
        json: () => Promise.resolve({ import_id: "imp-1", status: "pending" }),
      });
    return Promise.resolve({ ok: true, json: () => Promise.resolve([]) });
  }) as unknown as typeof fetch;
}

const READY = (result: object) => ({ status: "ready", error_code: null, result });

describe("ProfileImportView", () => {
  beforeEach(() => {
    mockPush.mockReset();
    // Default: history endpoint returns empty array
    global.fetch = makeFetchMock([]);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders the dropzone title and browse button", () => {
    render(<ProfileImportView />);
    expect(screen.getByText("dropTitle")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "browse" })).toBeInTheDocument();
  });

  // C9 (UX audit round 3) — a failed import is named in "Letzte Uploads" with a
  // way to upload it again; the retry opens the file picker.
  it("lists a failed import by name with an upload-again action", async () => {
    global.fetch = makeFetchMock([
      {
        id: "job-1",
        original_filename: "linkedin-export.pdf",
        mime_type: "",
        byte_size: 0,
        created_at: "2026-11-07T07:05:00Z",
        completeness_score: null,
        status: "failed",
        error_code: "llm_timeout",
      },
    ]);
    const click = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => {});
    render(<ProfileImportView />);
    const row = await screen.findByTestId("upload-history-failed");
    expect(row).toHaveTextContent("linkedin-export.pdf");
    expect(row).toHaveTextContent("historyFailed");
    fireEvent.click(screen.getByTestId("upload-history-retry"));
    expect(click).toHaveBeenCalledTimes(1);
  });

  it("renders the LinkedIn secondary card", () => {
    render(<ProfileImportView />);
    expect(screen.getByText("linkedinCardTitle")).toBeInTheDocument();
  });

  it("renders its own AppTopbar when used standalone (no flowId)", () => {
    render(<ProfileImportView />);
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
  });

  // US223: the flow layout already renders AppTopbar (mode="flow") for every
  // /flow/[flowId]/* route — a second bar here would stack two bars on one
  // page (the /flow/[flowId]/import route regression this guards against).
  it("suppresses its own AppTopbar when used inside a flow to avoid stacking a second bar", () => {
    render(<ProfileImportView flowId="flow-abc" />);
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
  });

  // #704 (founder UAT, 2026-09-15) — the empty profile page embeds this view
  // inline, standalone (no flowId), but must not stack ITS OWN AppTopbar on
  // top of the profile page's own topbar (the same US223 concern the
  // in-flow case above already handles, triggered a different way: by an
  // explicit flag rather than by the presence of a flowId).
  it("suppresses its own AppTopbar via hideTopbar even with no flowId", () => {
    render(<ProfileImportView hideTopbar />);
    expect(screen.queryByRole("heading", { level: 1 })).toBeNull();
  });

  it("calls onImported after a successful standalone upload, so the caller can re-fetch", async () => {
    global.fetch = importJobsMock(READY({ completeness_score: 0.84 }));
    const onImported = vi.fn();

    render(<ProfileImportView onImported={onImported} />);

    const input = screen.getByTestId("main-file-input");
    const file = new File(["content"], "cv.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => expect(onImported).toHaveBeenCalledTimes(1));
  });

  it("routes a ZIP file through the async import-jobs door, never the sync /api/profile/import (#789 L31)", async () => {
    global.fetch = importJobsMock(READY({ completeness_score: 0.7, status: "COMPLETE" }));

    render(<ProfileImportView />);

    const file = new File(["content"], "linkedin_export.zip", { type: "application/zip" });
    fireEvent.change(screen.getByTestId("main-file-input"), { target: { files: [file] } });

    await waitFor(() => expect(screen.getByTestId("upload-success-strip")).toBeInTheDocument());
    const calls = (global.fetch as ReturnType<typeof vi.fn>).mock.calls as [string, RequestInit?][];
    const post = calls.find(([u, init]) => u.includes("/api/profile/import-jobs") && init?.method === "POST");
    expect(post).toBeDefined();
    expect(post![0]).toContain("source=linkedin");
    expect((post![1]!.body as FormData).get("file")).toBe(file);
    // The synchronous door (300 s proxy cut) is no longer used by this view.
    expect(calls.some(([u]) => /\/api\/profile\/import(\?|$)/.test(u))).toBe(false);
  });

  it("names the LinkedIn import step (not the CV-merge step) while the ZIP job polls (#789 L31)", async () => {
    let polls = 0;
    global.fetch = importJobsMock(() => {
      polls += 1;
      return { status: "processing", error_code: null, result: null };
    });

    render(<ProfileImportView />);
    fireEvent.change(screen.getByTestId("main-file-input"), {
      target: { files: [new File(["c"], "export.zip", { type: "application/zip" })] },
    });

    await waitFor(() => expect(polls).toBeGreaterThan(0));
    const progress = screen.getByTestId("import-progress");
    expect(progress).toHaveTextContent("stepUploading");
    expect(progress).toHaveTextContent("stepImporting");
    expect(progress).not.toHaveTextContent("stepMerging");
  });

  it("opens the merge-gate dialog when the ZIP job resolves GATED (#789 L31)", async () => {
    global.fetch = importJobsMock(
      READY({
        status: "GATED",
        gate: "name_divergence",
        staged_id: "st-1",
        account_name: "Anna",
        cv_name: "Berta",
        completeness_score: 0,
      }),
    );
    render(<ProfileImportView />);
    fireEvent.change(screen.getByTestId("main-file-input"), {
      target: { files: [new File(["c"], "export.zip", { type: "application/zip" })] },
    });
    await waitFor(() => expect(screen.getByTestId("merge-gate-dialog")).toBeInTheDocument());
    expect(screen.queryByTestId("upload-success-strip")).toBeNull();
  });

  it("shows success strip with completeness score after PDF upload", async () => {
    global.fetch = importJobsMock(READY({ completeness_score: 0.84 }));

    render(<ProfileImportView />);

    const input = screen.getByTestId("main-file-input");
    const file = new File(["content"], "cv.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => {
      expect(screen.getByText(/successWithScore/)).toBeInTheDocument();
    });
  });

  it("shows a clean localized error strip when the import job can't be created", async () => {
    global.fetch = importJobsMock(READY({}), (u) =>
      /\/api\/profile\/import-jobs$/.test(u)
        ? { ok: false, status: 422, body: { detail: "Datei konnte nicht verarbeitet werden" } }
        : null
    );

    render(<ProfileImportView />);

    const input = screen.getByTestId("main-file-input");
    const file = new File(["bad"], "bad.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => {
      expect(screen.getByText("uploadFailed")).toBeInTheDocument();
    });
  });

  it("DH item 1: an import the allowance refused adds no 'could not read' line (the shell's dialog explains)", async () => {
    global.fetch = importJobsMock(READY({}), (u) =>
      /\/api\/profile\/import-jobs$/.test(u)
        ? {
            ok: false,
            status: 409,
            body: { detail: { error_code: "allowance_exhausted", action: "profile_import", renews_on: "2026-12-01" } },
          }
        : null
    );
    render(<ProfileImportView />);
    fireEvent.change(screen.getByTestId("main-file-input"), {
      target: { files: [new File(["x"], "li.pdf", { type: "application/pdf" })] },
    });
    await waitFor(() =>
      expect(
        (global.fetch as unknown as { mock: { calls: [string][] } }).mock.calls.some(([u]) => /import-jobs$/.test(String(u))),
      ).toBe(true),
    );
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByText("uploadFailed")).toBeNull();
  });

  describe("OCR capability and size-limit honesty (#789 L12 / L13)", () => {
    it("keeps inviting images while the instance has not said it cannot read them", async () => {
      global.fetch = importJobsMock(READY({}));
      render(<ProfileImportView />);
      expect(screen.getByTestId("main-file-input").getAttribute("accept")).toContain(".jpg");
      expect(screen.getByText("formats")).toBeInTheDocument();
      expect(screen.getByText("subtitle")).toBeInTheDocument();
    });

    it("drops the image extensions and the image promise when image_import is false", async () => {
      global.fetch = importJobsMock(READY({}), (u) =>
        u.includes("/api/profile/import-capabilities")
          ? { ok: true, body: { image_import: false } }
          : null,
      );
      render(<ProfileImportView />);
      await waitFor(() => expect(screen.getByText("formatsNoImage")).toBeInTheDocument());
      const accept = (screen.getByTestId("main-file-input").getAttribute("accept") ?? "").split(",");
      expect(accept).not.toContain(".jpg");
      expect(accept).not.toContain(".png");
      expect(accept).toEqual(expect.arrayContaining([".pdf", ".docx", ".zip"]));
      expect(screen.getByText("subtitleNoImage")).toBeInTheDocument();
      expect(screen.queryByText("formats")).toBeNull();
    });

    it("names the missing OCR when a dropped image fails with ocr_unavailable", async () => {
      global.fetch = importJobsMock({ status: "failed", error_code: "ocr_unavailable", result: null });
      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["x"], "scan.png", { type: "image/png" })] },
      });
      await waitFor(() => expect(screen.getByText("uploadNoOcr")).toBeInTheDocument());
      expect(screen.queryByText("uploadFailed")).toBeNull();
    });

    it("names the size limit when the import door answers 413", async () => {
      global.fetch = importJobsMock(READY({}), (u) =>
        /\/api\/profile\/import-jobs$/.test(u)
          ? { ok: false, status: 413, body: { detail: { error: "file_too_large" } } }
          : null,
      );
      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["x"], "huge.pdf", { type: "application/pdf" })] },
      });
      await waitFor(() => expect(screen.getByText("uploadTooLarge")).toBeInTheDocument());
    });
  });

  // F3 (#72): a standalone update no longer silently bounces the user. It shows a
  // success strip with an explicit "Review what changed" CTA into the merge review.
  it("shows a review CTA after standalone upload success and does not auto-redirect", async () => {
    global.fetch = importJobsMock(READY({ completeness_score: 0.9 }));

    render(<ProfileImportView />);

    const input = screen.getByTestId("main-file-input");
    const file = new File(["content"], "cv.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => {
      expect(screen.getByTestId("review-merge-cta")).toBeInTheDocument();
    });
    // No silent redirect on success — the user chooses to review.
    expect(mockPush).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId("review-merge-cta"));
    expect(mockPush).toHaveBeenCalledWith("/profile#import-summary");
  });

  // F3 (#72): a raw pydantic/UUID validation message must never reach the user.
  // On the async path nothing from a failed POST is rendered at all — only the
  // localized generic copy.
  it("suppresses a leaked UUID validation error behind a friendly message", async () => {
    global.fetch = importJobsMock(READY({}), (u) =>
      /\/api\/profile\/import-jobs$/.test(u)
        ? {
            ok: false,
            status: 422,
            body: {
              detail: [{ msg: "Input should be a valid UUID, invalid character: found `n` at 1" }],
            },
          }
        : null
    );

    render(<ProfileImportView />);

    const input = screen.getByTestId("main-file-input");
    const file = new File(["bad"], "linkedin.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => {
      expect(screen.getByText("uploadFailed")).toBeInTheDocument();
    });
    expect(screen.queryByText(/UUID/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/pydantic/i)).not.toBeInTheDocument();
  });

  // #677: the sync POST /api/job/{id}/gaps was removed with the async gap jobs
  // (97915fc3) — only GET remains, so the old in-flow hand-off answered 405. The
  // previous version of this test mocked that URL for ANY method and so pinned
  // the bug; this one asserts the method and URL of every gap request.
  function inFlowWithJobMock(gapPoll: object | (() => object)) {
    return importJobsMock(READY({ completeness_score: 0.9 }), (u) => {
      if (u.includes("/api/flow/flow-abc/state")) return { ok: true, body: { job_id: "job-123" } };
      if (u.includes("/api/job/job-123/gap-jobs/gj-1"))
        return { ok: true, body: typeof gapPoll === "function" ? gapPoll() : gapPoll };
      if (u.includes("/api/job/job-123/gap-jobs"))
        return { ok: true, status: 202, body: { gap_job_id: "gj-1", status: "pending" } };
      if (u.includes("/api/job/job-123/gaps"))
        return { ok: false, status: 405, body: { detail: "Method Not Allowed" } };
      if (u.includes("/api/flow/flow-abc/advance"))
        return { ok: true, body: { current_step: "gap_analysis" } };
      return null;
    });
  }

  function uploadCv() {
    const input = screen.getByTestId("main-file-input");
    const file = new File(["content"], "cv.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });
  }

  it("starts the async gap job, advances with its id and routes to /flow/:id/gaps (#677)", async () => {
    global.fetch = inFlowWithJobMock({
      status: "ready",
      error_code: null,
      result: { id: "gap-456", match_score: 0.7 },
    });

    render(<ProfileImportView flowId="flow-abc" />);
    uploadCv();

    await waitFor(() => {
      expect(mockPush).toHaveBeenCalledWith("/flow/flow-abc/gaps");
    });

    const calls = (global.fetch as unknown as ReturnType<typeof vi.fn>).mock.calls as [
      string,
      RequestInit | undefined,
    ][];
    const gapCalls = calls.filter(([u]) => /\/api\/job\/job-123\//.test(u));
    expect(gapCalls.map(([u, init]) => `${init?.method ?? "GET"} ${u}`)).toEqual([
      "POST /api/job/job-123/gap-jobs",
      "GET /api/job/job-123/gap-jobs/gj-1",
    ]);
    const adv = calls.find(([u]) => u.includes("/api/flow/flow-abc/advance"));
    expect(adv?.[1]?.method).toBe("POST");
    expect(JSON.parse(adv?.[1]?.body as string)).toEqual({
      step: "gap_analysis",
      artifact_id: "gap-456",
    });
    expect(screen.queryByText("gapAnalysisFailed")).not.toBeInTheDocument();
  });

  // #838 lines 84/111 (WP-Q4 d): a flow left at cv_import (page closed while the
  // dashboard overlay ran) redirects /flow, /gaps and /processing here, and a
  // read CV is already in the profile. The page offers the hand-off without a
  // second upload — the same proceedToGaps path the #677 retry uses.
  function strandedFlowMock(uploads: object[]) {
    return importJobsMock(READY({}), (u) => {
      if (u.includes("/api/profile/uploads")) return { ok: true, body: uploads };
      if (u.includes("/api/flow/flow-abc/state"))
        return { ok: true, body: { job_id: "job-123", created_at: FLOW_STARTED } };
      if (u.includes("/api/job/job-123/gap-jobs/gj-1"))
        return { ok: true, body: { status: "ready", error_code: null, result: { id: "gap-9" } } };
      if (u.includes("/api/job/job-123/gap-jobs"))
        return { ok: true, status: 202, body: { gap_job_id: "gj-1", status: "pending" } };
      if (u.includes("/api/flow/flow-abc/advance"))
        return { ok: true, body: { current_step: "gap_analysis" } };
      return null;
    });
  }
  const FLOW_STARTED = "2026-11-15T07:59:00+00:00";
  const READ_UPLOAD = {
    id: "u1", original_filename: "cv.pdf", mime_type: "application/pdf", byte_size: 10,
    created_at: "2026-11-15T08:00:00Z", completeness_score: 0.8, gate_status: null, status: "read",
  };

  it("offers a stranded flow the hand-off with the profile it already holds (#838:84/111)", async () => {
    global.fetch = strandedFlowMock([READ_UPLOAD]);
    render(<ProfileImportView flowId="flow-abc" />);
    const resume = await screen.findByTestId("flow-resume");
    expect(resume).toHaveTextContent("resumeWithProfile");
    fireEvent.click(screen.getByTestId("flow-resume-button"));
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/flow/flow-abc/gaps"));
    const calls = (global.fetch as unknown as ReturnType<typeof vi.fn>).mock.calls as [string, RequestInit | undefined][];
    expect(calls.some(([u]) => u.includes("/api/profile/import-jobs"))).toBe(false);
    const adv = calls.find(([u]) => u.includes("/api/flow/flow-abc/advance"));
    expect(JSON.parse(adv?.[1]?.body as string)).toEqual({ step: "gap_analysis", artifact_id: "gap-9" });
  });

  it("offers no hand-off when no CV was read yet: a failed, parked or discarded upload is not a profile (#838:84)", async () => {
    global.fetch = strandedFlowMock([
      { ...READ_UPLOAD, id: "u2", status: "failed", error_code: "unreadable" },
      { ...READ_UPLOAD, id: "u3", gate_status: "name_divergence" },
      { ...READ_UPLOAD, id: "u4", gate_status: "resolved_discarded" },
    ]);
    render(<ProfileImportView flowId="flow-abc" />);
    await screen.findByTestId("upload-history-panel");
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("flow-resume")).not.toBeInTheDocument();
  });

  it("offers no hand-off for an upload made before this flow started (MD-Q7 F8)", async () => {
    // adv-1b F8 probe: an earlier read upload in the person's history made a
    // new flow's import step offer "continue with my profile".
    global.fetch = strandedFlowMock([
      { ...READ_UPLOAD, id: "u0", created_at: "2026-11-01T09:00:00Z" },
    ]);
    render(<ProfileImportView flowId="flow-abc" />);
    await screen.findByTestId("upload-history-panel");
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("flow-resume")).not.toBeInTheDocument();
  });

  it("offers no hand-off outside a flow (#838:84)", async () => {
    global.fetch = strandedFlowMock([READ_UPLOAD]);
    render(<ProfileImportView />);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId("flow-resume")).not.toBeInTheDocument();
  });

  it("names the gap step in the progress widget while the gap job runs (#677)", async () => {
    global.fetch = inFlowWithJobMock({ status: "processing", error_code: null, result: null });

    render(<ProfileImportView flowId="flow-abc" />);
    uploadCv();

    await waitFor(() => {
      expect(screen.getByText("stepAnalysingGaps")).toBeInTheDocument();
    });
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("keeps the merge, shows a localized error and retries only the hand-off when the gap job fails (#677)", async () => {
    let ready = false;
    global.fetch = inFlowWithJobMock(() =>
      ready
        ? { status: "ready", error_code: null, result: { id: "gap-789", match_score: 0.5 } }
        : { status: "failed", error_code: "llm_timeout", result: null },
    );

    render(<ProfileImportView flowId="flow-abc" />);
    uploadCv();

    await waitFor(() => {
      expect(screen.getByTestId("upload-success-strip")).toBeInTheDocument();
      expect(screen.getByText("gapAnalysisFailed")).toBeInTheDocument();
    });
    expect(mockPush).not.toHaveBeenCalled();
    const importPosts = () =>
      ((global.fetch as unknown as ReturnType<typeof vi.fn>).mock.calls as [string, RequestInit?][])
        .filter(([u, init]) => u.endsWith("/api/profile/import-jobs") && init?.method === "POST").length;
    expect(importPosts()).toBe(1);

    ready = true;
    fireEvent.click(screen.getByTestId("flow-retry"));

    await waitFor(() => {
      expect(mockPush).toHaveBeenCalledWith("/flow/flow-abc/gaps");
    });
    expect(screen.queryByText("gapAnalysisFailed")).not.toBeInTheDocument();
    // The retry re-ran the hand-off, never the upload.
    expect(importPosts()).toBe(1);
  });

  it("shows success strip and amber flow-error when proceedToGaps fails after upload", async () => {
    global.fetch = importJobsMock(READY({ completeness_score: 0.88 }), (u) =>
      u.includes("/api/flow/flow-xyz/state")
        ? { ok: false, status: 504, body: { detail: "Upstream timeout" } }
        : null
    );

    render(<ProfileImportView flowId="flow-xyz" />);

    const input = screen.getByTestId("main-file-input");
    const file = new File(["content"], "cv.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => {
      // Upload succeeded — green strip must be visible
      expect(screen.getByTestId("upload-success-strip")).toBeInTheDocument();
      // Navigation error — amber/flow error message must be visible
      expect(screen.getByText(/flowNotFound/i)).toBeInTheDocument();
    });

    // User was NOT redirected
    expect(mockPush).not.toHaveBeenCalled();
  });

  // N1 (post-PQ fast-follow): the common first-timer path is an in-flow import
  // WITHOUT a JD. The flow has no job_id, so gap analysis is not applicable. The
  // page must NOT call /api/job/null/gaps (which 422s and surfaces a spurious
  // "Invalid input" warning) and must show the "Review what changed" CTA so the
  // hand-off matches the standalone path.
  it("does not fetch gaps and lands on the import summary on the in-flow no-JD path (V-4 = B)", async () => {
    global.fetch = importJobsMock(READY({ completeness_score: 0.99 }), (u) =>
      u.includes("/api/flow/flow-no-jd/state") ? { ok: true, body: { job_id: null } } : null
    );

    render(<ProfileImportView flowId="flow-no-jd" />);

    const input = screen.getByTestId("main-file-input");
    const file = new File(["content"], "linkedin.pdf", { type: "application/pdf" });
    fireEvent.change(input, { target: { files: [file] } });

    // RULING V-4 = B: no posting → straight to the import summary.
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/profile#import-summary"));

    const calls = (global.fetch as ReturnType<typeof vi.fn>).mock.calls;
    // Must NOT have attempted the gaps request for a null job_id.
    const gapsCall = calls.find((c) => /\/api\/job\/.*\/gaps/.test(c[0] as string));
    expect(gapsCall).toBeUndefined();
    // No spurious flow/"Invalid input" warning.
    expect(screen.queryByText(/Invalid input/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/flowError/i)).not.toBeInTheDocument();
    expect(mockPush).toHaveBeenCalledTimes(1);
  });

  // #114 (blind PQ F10) / US177: the update-profile upload no longer shows a static
  // "Uploading…" label through minutes of LLM merging. The CV path runs through the
  // async import-jobs API and a stepped ProgressWidget names the actual phase.
  describe("async import with stepped progress (#114 / US177)", () => {
    function urlMock(pollResponse: object) {
      return vi.fn((url: unknown) => {
        const u = url as string;
        if (u.includes("/api/profile/uploads"))
          return Promise.resolve({ ok: true, json: () => Promise.resolve([]) });
        if (u.includes("/api/profile/import-jobs/"))
          return Promise.resolve({ ok: true, json: () => Promise.resolve(pollResponse) });
        if (u.includes("/api/profile/import-jobs"))
          return Promise.resolve({
            ok: true,
            status: 202,
            json: () => Promise.resolve({ import_id: "imp-1", status: "pending" }),
          });
        return Promise.resolve({ ok: true, json: () => Promise.resolve([]) });
      }) as unknown as typeof fetch;
    }

    it("routes a PDF through the async import-jobs API, never the sync /upload", async () => {
      global.fetch = urlMock({ status: "ready", error_code: null, result: { completeness_score: 0.9 } });

      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["c"], "resume.pdf", { type: "application/pdf" })] },
      });

      await waitFor(() => expect(screen.getByTestId("upload-success-strip")).toBeInTheDocument());
      const calls = (global.fetch as ReturnType<typeof vi.fn>).mock.calls.map((c) => c[0] as string);
      expect(calls.some((u) => u.includes("/api/profile/import-jobs"))).toBe(true);
      expect(calls.some((u) => /\/api\/profile\/upload$/.test(u))).toBe(false);
    });

    it("#615 shows a not-applied note when the merge is partial, and none when clean", async () => {
      global.fetch = urlMock({
        status: "ready",
        error_code: null,
        result: {
          completeness_score: 0.9,
          merge_status: "partial",
          not_applied: [{ section: "skills", label: "Kubernetes", reason: "no_op_carried_entry" }],
        },
      });

      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["c"], "resume.pdf", { type: "application/pdf" })] },
      });

      await waitFor(() => expect(screen.getByTestId("upload-success-strip")).toBeInTheDocument());
      expect(screen.getByTestId("upload-not-applied-note")).toBeInTheDocument();
    });

    it("#615 renders no not-applied note for a clean merge", async () => {
      global.fetch = urlMock({
        status: "ready",
        error_code: null,
        result: { completeness_score: 0.9, merge_status: "applied", not_applied: [] },
      });

      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["c"], "resume.pdf", { type: "application/pdf" })] },
      });

      await waitFor(() => expect(screen.getByTestId("upload-success-strip")).toBeInTheDocument());
      expect(screen.queryByTestId("upload-not-applied-note")).toBeNull();
    });

    it("R3-2 = B: says how much of an over-long file was read, and nothing when all was read", async () => {
      global.fetch = urlMock({
        status: "ready",
        error_code: null,
        result: {
          completeness_score: 0.65,
          merge_status: "applied",
          source_truncated: { read_chars: 24870, total_chars: 133272 },
        },
      });

      const { unmount } = render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["c"], "huge.txt", { type: "text/plain" })] },
      });
      await waitFor(() => expect(screen.getByTestId("upload-success-strip")).toBeInTheDocument());
      expect(screen.getByTestId("upload-source-truncated-note")).toHaveTextContent("sourceTruncatedNote");
      unmount();

      global.fetch = urlMock({
        status: "ready",
        error_code: null,
        result: { completeness_score: 0.9, merge_status: "applied", source_truncated: null },
      });
      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["c"], "resume.pdf", { type: "application/pdf" })] },
      });
      await waitFor(() => expect(screen.getByTestId("upload-success-strip")).toBeInTheDocument());
      expect(screen.queryByTestId("upload-source-truncated-note")).toBeNull();
    });

    it("shows the merge phase as active while the import job is processing", async () => {
      // Job never finishes in this test — we only assert the honest phase labels.
      global.fetch = urlMock({ status: "processing", error_code: null, result: null });

      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["c"], "resume.pdf", { type: "application/pdf" })] },
      });

      await waitFor(() => {
        // Upload finished (POST returned) — the widget names the real phase now.
        const merging = screen.getByText("stepMerging").closest("[data-step-status]");
        expect(merging).toHaveAttribute("data-step-status", "active");
        const uploading = screen.getByText("stepUploading").closest("[data-step-status]");
        expect(uploading).toHaveAttribute("data-step-status", "done");
      });
      // The old static label is gone.
      expect(screen.queryByText("uploading")).not.toBeInTheDocument();
    });

    it("maps a failed import job to clean localized copy (no raw text)", async () => {
      global.fetch = urlMock({ status: "failed", error_code: "llm_truncated", result: null });

      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["c"], "resume.pdf", { type: "application/pdf" })] },
      });

      await waitFor(() => expect(screen.getByText("uploadTryAgain")).toBeInTheDocument());
    });

    it("SG-9: a timed-out import the backend tried twice says so", async () => {
      global.fetch = urlMock({ status: "failed", error_code: "llm_timeout", retried: true, result: null });

      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["c"], "resume.pdf", { type: "application/pdf" })] },
      });

      await waitFor(() => expect(screen.getByText("uploadTryAgainRetried")).toBeInTheDocument());
      expect(screen.queryByText("uploadTryAgain")).not.toBeInTheDocument();
    });

    it("opens the merge-gate dialog when the async import resolves GATED", async () => {
      global.fetch = urlMock({
        status: "ready",
        error_code: null,
        result: {
          status: "GATED",
          gate: "name_divergence",
          account_name: "Max Muster",
          cv_name: "Markus Brandt",
          staged_id: "staged-1",
          completeness_score: 0,
        },
      });

      render(<ProfileImportView />);
      fireEvent.change(screen.getByTestId("main-file-input"), {
        target: { files: [new File(["c"], "markus.pdf", { type: "application/pdf" })] },
      });

      await waitFor(() => expect(screen.getByTestId("merge-gate-dialog")).toBeInTheDocument());
      expect(mockPush).not.toHaveBeenCalled();
    });
  });

  it("shows empty history state when no uploads", async () => {
    global.fetch = makeFetchMock([]);
    render(<ProfileImportView />);
    await waitFor(() => {
      expect(screen.getByText("historyEmpty")).toBeInTheDocument();
    });
  });

  it("surfaces the review CTA after merging from the gate dialog (F3)", async () => {
    global.fetch = importJobsMock(
      READY({
        status: "GATED",
        gate: "name_divergence",
        account_name: "Max Muster",
        cv_name: "Markus Brandt",
        staged_id: "staged-1",
        completeness_score: 0,
      }),
      (u) =>
        u.includes("/resolve")
          ? { ok: true, body: { action: "merge", profile_id: "p1", completeness_score: 0.9 } }
          : null
    );

    render(<ProfileImportView />);
    fireEvent.change(screen.getByTestId("main-file-input"), {
      target: { files: [new File(["c"], "markus.pdf", { type: "application/pdf" })] },
    });
    await waitFor(() => expect(screen.getByTestId("merge-gate-dialog")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("gate-merge-btn"));
    await waitFor(() => expect(screen.getByTestId("review-merge-cta")).toBeInTheDocument());
    expect(mockPush).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId("review-merge-cta"));
    expect(mockPush).toHaveBeenCalledWith("/profile#import-summary");
  });

  it("R3-2 = B: keeps the read-share note through the gate dialog's merge (re-probe N1)", async () => {
    global.fetch = importJobsMock(
      READY({
        status: "GATED",
        gate: "name_divergence",
        account_name: "Stefan Brandt",
        cv_name: "Lena Vogt",
        staged_id: "staged-3",
        completeness_score: 0,
        source_truncated: { read_chars: 24870, total_chars: 133272 },
      }),
      (u) =>
        u.includes("/resolve")
          ? { ok: true, body: { action: "merge", profile_id: "p1", completeness_score: 0.96 } }
          : null
    );

    render(<ProfileImportView />);
    fireEvent.change(screen.getByTestId("main-file-input"), {
      target: { files: [new File(["c"], "huge.txt", { type: "text/plain" })] },
    });
    await waitFor(() => expect(screen.getByTestId("merge-gate-dialog")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("gate-merge-btn"));
    await waitFor(() => expect(screen.getByTestId("upload-success-strip")).toBeInTheDocument());
    expect(screen.getByTestId("upload-source-truncated-note")).toHaveTextContent("sourceTruncatedNote");
  });

  it("closes the gate dialog and stays put after discarding", async () => {
    global.fetch = importJobsMock(
      READY({
        status: "GATED",
        gate: "not_a_cv",
        staged_id: "staged-2",
        completeness_score: 0,
      }),
      (u) => (u.includes("/resolve") ? { ok: true, body: { action: "discard" } } : null)
    );

    render(<ProfileImportView />);
    fireEvent.change(screen.getByTestId("main-file-input"), {
      target: { files: [new File(["c"], "manual.pdf", { type: "application/pdf" })] },
    });
    await waitFor(() => expect(screen.getByTestId("merge-gate-dialog")).toBeInTheDocument());

    fireEvent.click(screen.getByTestId("gate-discard-btn"));
    await waitFor(() => expect(screen.queryByTestId("merge-gate-dialog")).not.toBeInTheDocument());
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("badges a parked open-gate upload and re-opens the dialog via Review", async () => {
    const historyItems = [
      {
        id: "staged-7",
        original_filename: "Markus_Brandt_CV.pdf",
        mime_type: "application/pdf",
        byte_size: 102400,
        created_at: "2026-06-17T10:00:00Z",
        completeness_score: null,
        gate_status: "name_divergence",
        staged_name: "Markus Brandt",
      },
    ];
    global.fetch = makeFetchMock(historyItems);
    render(<ProfileImportView />);

    await waitFor(() => expect(screen.getByTestId("gate-review-btn")).toBeInTheDocument());
    expect(screen.getByText("badge")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("gate-review-btn"));
    expect(screen.getByTestId("merge-gate-dialog")).toBeInTheDocument();
  });

  it("renders history items from API response", async () => {
    const historyItems = [
      {
        id: "aaa",
        original_filename: "Lebenslauf_2025.pdf",
        mime_type: "application/pdf",
        byte_size: 102400,
        created_at: "2026-05-06T10:00:00Z",
        completeness_score: 0.92,
      },
    ];
    global.fetch = makeFetchMock(historyItems);
    render(<ProfileImportView />);
    await waitFor(() => {
      expect(screen.getByText("Lebenslauf_2025.pdf")).toBeInTheDocument();
    });
  });
});
