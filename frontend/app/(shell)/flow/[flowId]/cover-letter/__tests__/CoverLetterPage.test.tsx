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

/**
 * CoverLetterPage — buildClProgressSteps unit tests + polling loop tests (Sprint 31)
 */
import { Suspense } from "react";
import { render, screen, waitFor, act } from "@testing-library/react";
import { vi, describe, it, expect, afterEach } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { buildClProgressSteps } from "../cover-letter-utils";
import type { ProgressStep } from "@/components/ui/progress-widget";

// ─── mocks required for the page component ──────────────────────────────────

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));
vi.mock("@/components/cover-letter/CoverLetterDocument", () => ({
  CoverLetterDocument: ({
    generationInputs,
    profileUpdatedSince,
    motivationDerived,
    onCompleteForm,
  }: {
    generationInputs?: unknown;
    profileUpdatedSince?: boolean;
    motivationDerived?: boolean | null;
    onCompleteForm?: () => void;
  }) => (
    <div
      data-testid="cl-document"
      data-inputs={JSON.stringify(generationInputs ?? null)}
      data-profile-updated={String(profileUpdatedSince)}
      data-derived={JSON.stringify(motivationDerived ?? null)}
    >
      <button type="button" data-testid="cl-doc-complete-form" onClick={onCompleteForm} />
    </div>
  ),
}));
// Sidebar tab bodies are stubbed — the page renders them via the shared
// RefinementSidebar shell (E038); we only exercise page-level behaviour here.
vi.mock("@/components/cover-letter/CoverLetterContentTab", () => ({
  CoverLetterContentTab: ({ onSectionSaved }: { onSectionSaved?: () => void }) => (
    <div data-testid="cl-content-tab">
      <button type="button" data-testid="cl-content-saved" onClick={() => onSectionSaved?.()} />
    </div>
  ),
}));
vi.mock("@/components/cover-letter/CoverLetterActionsTab", () => ({
  CoverLetterActionsTab: () => <div data-testid="cl-actions-tab" />,
}));
vi.mock("@/components/cover-letter/GenerateCoverLetterModal", () => ({
  GenerateCoverLetterModal: () => <div data-testid="cl-modal" />,
}));

// ─── buildClProgressSteps unit tests ─────────────────────────────────────────

const fakeT = (key: string) =>
  ({ stepPreparing: "Preparing", stepGenerating: "Generating", stepReady: "Done" }[key] ?? key);

describe("buildClProgressSteps", () => {
  it("returns three steps", () => {
    const steps = buildClProgressSteps("pending", fakeT);
    expect(steps).toHaveLength(3);
  });

  it("step 0 is active and others pending when status is pending", () => {
    const steps = buildClProgressSteps("pending", fakeT);
    expect(steps[0].status).toBe("active");
    expect(steps[1].status).toBe("pending");
    expect(steps[2].status).toBe("pending");
  });

  it("step 0 done, step 1 active when status is generating", () => {
    const steps = buildClProgressSteps("generating", fakeT);
    expect(steps[0].status).toBe("done");
    expect(steps[1].status).toBe("active");
    expect(steps[2].status).toBe("pending");
  });

  it("steps 0 and 1 done, step 2 active when status is ready", () => {
    const steps = buildClProgressSteps("ready", fakeT);
    expect(steps[0].status).toBe("done");
    expect(steps[1].status).toBe("done");
    expect(steps[2].status).toBe("active");
  });

  it("unknown status defaults to step 0 active", () => {
    const steps = buildClProgressSteps("queued", fakeT);
    expect(steps[0].status).toBe("active");
    expect(steps[1].status).toBe("pending");
  });

  it("uses translated labels from t()", () => {
    const steps = buildClProgressSteps("pending", fakeT);
    expect(steps.map((s: ProgressStep) => s.label)).toEqual(["Preparing", "Generating", "Done"]);
  });
});

// ─── CoverLetterPage polling loop tests ──────────────────────────────────────

import CoverLetterPage from "../page";

const FLOW_STATE_RESPONSE = {
  cover_letter_summary: {
    cover_letter_id: "cl-abc",
    status: "generating",
    template: "classic_german",
  },
  job_id: "job-123",
  job_summary: { role_title: "Software Engineer" },
};

function renderPage(flowId = "test-flow") {
  const params = Promise.resolve({ flowId });
  return render(
    withIntl(
      <Suspense fallback={<div data-testid="suspense-loading">loading</div>}>
        <CoverLetterPage params={params} />
      </Suspense>
    )
  );
}

describe("CoverLetterPage — polling loop", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    // #789: the AI notice is once per set per browser SESSION — each test is
    // a fresh session.
    window.sessionStorage.clear();
  });

  it("shows ProgressWidget while status is generating", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      }
      return {
        ok: true,
        json: async () => ({ status: "generating", letter_data: null }),
      } as Response;
    });

    await act(async () => { renderPage(); });

    await waitFor(
      () => expect(screen.getByText("Creating cover letter")).toBeInTheDocument(),
      { timeout: 5000 }
    );
  });

  it("transitions to ready phase when polling returns status ready", async () => {
    let statusCallCount = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      }
      if (url.includes("/status")) {
        statusCallCount++;
        const status = statusCallCount >= 2 ? "ready" : "generating";
        return {
          ok: true,
          json: async () => ({
            status,
            letter_data: status === "ready" ? { header: { name: "Max" } } : null,
          }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });

    await act(async () => { renderPage(); });

    // Wait for generating phase to appear
    await waitFor(
      () => expect(screen.getByText("Creating cover letter")).toBeInTheDocument(),
      { timeout: 5000 }
    );

    // After poll interval fires, the ready state should show the document panel
    await waitFor(
      () => expect(screen.getByTestId("cl-document")).toBeInTheDocument(),
      { timeout: 8000 }
    );
  });

  it.each([
    ["a stored form row reaches the preview", { availability: "", motivation: "Wechsel", tone: "formal" }, true],
    ["an agent-authored row (no form inputs) reaches it as null", {}, false],
  ])("787 L-1: %s", async (_name, stored, expectInputs) => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      }
      if (url.includes("/status")) {
        return {
          ok: true,
          json: async () => ({
            status: "ready", letter_data: { header: { name: "Max" } }, pre_gen_inputs: stored,
          }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    await act(async () => { renderPage(); });
    const doc = await screen.findByTestId("cl-document", {}, { timeout: 5000 });
    const passed = JSON.parse(doc.getAttribute("data-inputs") ?? "null");
    if (expectInputs) {
      expect(passed).toMatchObject({ availability: "", motivation: "Wechsel" });
    } else {
      expect(passed).toBeNull();
    }
  });

  it("shows the pre-download notice, then downloads on confirm (ADR-040 amended)", async () => {
    const { fireEvent } = await import("@testing-library/react");
    let pdfFetched = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      }
      if (url.includes("/pdf")) {
        pdfFetched = true;
        return {
          ok: true,
          headers: new Headers(),
          blob: async () => new Blob(["pdf"]),
        } as Response;
      }
      if (url.includes("/status")) {
        return {
          ok: true,
          json: async () => ({ status: "ready", letter_data: { header: { name: "Max" } } }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });

    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });

    // Clicking download opens the notice — it does NOT download yet (nudge first).
    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(screen.getByTestId("cl-download-review-overlay")).toBeInTheDocument());
    expect(pdfFetched).toBe(false);

    // Confirming the notice proceeds with the download (nudge, not gate).
    await act(async () => { fireEvent.click(screen.getByTestId("predownload-download")); });
    await waitFor(() => expect(pdfFetched).toBe(true));
  });

  it("#789 (ruling F2-1): the set is the APPLICATION — a notice confirmed on its CV page is not shown again on its letter page", async () => {
    const { fireEvent } = await import("@testing-library/react");
    const { markSeenThisSession } = await import("@/lib/session-once");
    let pdfFetched = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return { ok: true, json: async () => ({ ...FLOW_STATE_RESPONSE, application_id: "app-77" }) } as Response;
      }
      if (url.includes("/pdf")) {
        pdfFetched = true;
        return { ok: true, headers: new Headers(), blob: async () => new Blob(["pdf"]) } as Response;
      }
      if (url.includes("/status")) {
        return { ok: true, json: async () => ({ status: "ready", letter_data: { header: { name: "Max" } } }) } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    // What confirming the notice on the CV page of application app-77 left behind.
    markSeenThisSession("predownload-notice", "app-77");

    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });
    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(pdfFetched).toBe(true));
    expect(screen.queryByTestId("cl-download-review-overlay")).toBeNull();
  });

  it("US298 (E057 doors) — the .docx download is ALSO gated by the pre-download notice, and confirming downloads the docx (not the pdf)", async () => {
    const { fireEvent } = await import("@testing-library/react");
    let docxFetched = false;
    let pdfFetched = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      }
      if (url.includes("/docx")) {
        docxFetched = true;
        return { ok: true, headers: new Headers(), blob: async () => new Blob(["docx"]) } as Response;
      }
      if (url.includes("/pdf")) {
        pdfFetched = true;
        return { ok: true, headers: new Headers(), blob: async () => new Blob(["pdf"]) } as Response;
      }
      if (url.includes("/status")) {
        return {
          ok: true,
          json: async () => ({ status: "ready", letter_data: { header: { name: "Max" } } }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });

    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });

    // Clicking the .docx CTA opens the notice — it must NOT download yet
    // (the notice is a nudge that runs BEFORE the fetch, not after it).
    await act(async () => { fireEvent.click(screen.getByTestId("document-download-docx-btn")); });
    await waitFor(() => expect(screen.getByTestId("cl-download-review-overlay")).toBeInTheDocument());
    expect(docxFetched).toBe(false);
    expect(pdfFetched).toBe(false);

    // The notice states the attestation is scoped to the moment of export.
    expect(screen.getByTestId("predownload-docx-scope")).toBeInTheDocument();

    // Confirming proceeds with the DOCX download specifically — never the PDF.
    await act(async () => { fireEvent.click(screen.getByTestId("predownload-download")); });
    await waitFor(() => expect(docxFetched).toBe(true));
    expect(pdfFetched).toBe(false);

    // #789 (ruling F2-1, rec. A): once per document set per browser session —
    // the next export of this set downloads straight away.
    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(pdfFetched).toBe(true));
    expect(screen.queryByTestId("cl-download-review-overlay")).toBeNull();
  });

  it("issue #246 (NEW-5) — uses the server's Content-Disposition filename for the download, not a hardcoded German default", async () => {
    const { fireEvent } = await import("@testing-library/react");
    let downloadedFilename: string | null = null;
    const originalCreateElement = document.createElement.bind(document);
    const createElementSpy = vi
      .spyOn(document, "createElement")
      .mockImplementation((tag: string) => {
        const el = originalCreateElement(tag);
        if (tag === "a") {
          Object.defineProperty(el, "download", {
            set: (value: string) => { downloadedFilename = value; },
            get: () => downloadedFilename ?? "",
            configurable: true,
          });
        }
        return el;
      });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      }
      if (url.includes("/pdf")) {
        return {
          ok: true,
          headers: new Headers({
            "Content-Disposition":
              'attachment; filename="Max-Muster_Acme_Lead-Engineer_Cover-Letter.pdf"',
          }),
          blob: async () => new Blob(["pdf"]),
        } as Response;
      }
      if (url.includes("/status")) {
        return {
          ok: true,
          json: async () => ({ status: "ready", letter_data: { header: { name: "Max" } } }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });

    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });

    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(screen.getByTestId("cl-download-review-overlay")).toBeInTheDocument());
    await act(async () => { fireEvent.click(screen.getByTestId("predownload-download")); });

    await waitFor(() =>
      expect(downloadedFilename).toBe("Max-Muster_Acme_Lead-Engineer_Cover-Letter.pdf"),
    );
    createElementSpy.mockRestore();
  });

  it("falls back to anschreiben.pdf when the response carries no Content-Disposition header", async () => {
    const { fireEvent } = await import("@testing-library/react");
    let downloadedFilename: string | null = null;
    const originalCreateElement = document.createElement.bind(document);
    const createElementSpy = vi
      .spyOn(document, "createElement")
      .mockImplementation((tag: string) => {
        const el = originalCreateElement(tag);
        if (tag === "a") {
          Object.defineProperty(el, "download", {
            set: (value: string) => { downloadedFilename = value; },
            get: () => downloadedFilename ?? "",
            configurable: true,
          });
        }
        return el;
      });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      }
      if (url.includes("/pdf")) {
        return { ok: true, headers: new Headers(), blob: async () => new Blob(["pdf"]) } as Response;
      }
      if (url.includes("/status")) {
        return {
          ok: true,
          json: async () => ({ status: "ready", letter_data: { header: { name: "Max" } } }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });

    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });

    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(screen.getByTestId("cl-download-review-overlay")).toBeInTheDocument());
    await act(async () => { fireEvent.click(screen.getByTestId("predownload-download")); });

    await waitFor(() => expect(downloadedFilename).toBe("anschreiben.pdf"));
    createElementSpy.mockRestore();
  });

  it("renders the match score as a percentage — gap_summary.match_score is a 0–1 fraction", async () => {
    const stateWithGap = {
      ...FLOW_STATE_RESPONSE,
      gap_summary: {
        gap_analysis_id: "gap-1",
        match_score: 0.39, // backend stores a 0–1 fraction (39%)
        critical_gaps_count: 0,
        category_c_count: 0,
      },
      cv_summary: { cv_id: "cv-1", expires_at: "2026-09-29T00:00:00Z" },
    };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return { ok: true, json: async () => stateWithGap } as Response;
      }
      if (url.includes("/status")) {
        return {
          ok: true,
          json: async () => ({ status: "ready", letter_data: { header: { name: "Max" } } }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });

    await act(async () => { renderPage(); });
    await waitFor(
      () => expect(screen.getByTestId("cl-document")).toBeInTheDocument(),
      { timeout: 8000 }
    );

    // 0.39 → "39%", NOT Math.round(0.39) = "0%"
    expect(screen.getByText("39%")).toBeInTheDocument();
    expect(screen.queryByText("0%")).not.toBeInTheDocument();
  });

  it("shows a 'no letter yet' empty state with a generate CTA when flow has no cover letter summary (F2)", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) {
        return {
          ok: true,
          json: async () => ({ cover_letter_summary: undefined, job_id: "job-123" }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });

    await act(async () => { renderPage("missing-flow"); });

    // Must NOT reuse the "generating" copy — that lies about a job being in flight.
    await waitFor(
      () => expect(screen.getByTestId("cl-not-found")).toBeInTheDocument(),
      { timeout: 5000 }
    );
    expect(screen.queryByText("Generating cover letter…")).not.toBeInTheDocument();

    // Primary CTA opens the same GenerateCoverLetterModal the Actions tab uses.
    const { fireEvent } = await import("@testing-library/react");
    expect(screen.queryByTestId("cl-modal")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("cl-not-found-generate"));
    expect(screen.getByTestId("cl-modal")).toBeInTheDocument();
  });

  it("does not show the not-found CTA when the flow fetch fails outright (still not_found, but no jobId to generate against)", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue({ ok: false } as Response);

    await act(async () => { renderPage("broken-flow"); });

    await waitFor(
      () => expect(screen.getByTestId("cl-not-found")).toBeInTheDocument(),
      { timeout: 5000 }
    );
    // No job_id known — no CTA can be offered, but the page must not hang on fake copy.
    expect(screen.queryByText("Generating cover letter…")).not.toBeInTheDocument();
  });
});

describe("CoverLetterPage — WP-L (#820 cue, failed view)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  function mockStatus(statuses: Array<Record<string, unknown>>) {
    let n = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      if (url.includes("/status")) {
        const body = statuses[Math.min(n++, statuses.length - 1)];
        return { ok: true, json: async () => body } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
  }

  it("#820: passes profile_updated_since + motivation_derived to the document, and the form callback opens the modal", async () => {
    mockStatus([{
      status: "ready", letter_data: { header: { name: "Max" } },
      pre_gen_inputs: { availability: "", motivation: "" },
      profile_updated_since: true, motivation_derived: true,
    }]);
    await act(async () => { renderPage(); });
    const doc = await screen.findByTestId("cl-document", {}, { timeout: 5000 });
    expect(doc.getAttribute("data-profile-updated")).toBe("true");
    expect(doc.getAttribute("data-derived")).toBe("true");
    const { fireEvent } = await import("@testing-library/react");
    expect(screen.queryByTestId("cl-modal")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("cl-doc-complete-form"));
    expect(screen.getByTestId("cl-modal")).toBeInTheDocument();
  });

  it("#820: legacy status without the fields reads as profileUpdatedSince=false, derived=null", async () => {
    mockStatus([{ status: "ready", letter_data: { header: { name: "Max" } } }]);
    await act(async () => { renderPage(); });
    const doc = await screen.findByTestId("cl-document", {}, { timeout: 5000 });
    expect(doc.getAttribute("data-profile-updated")).toBe("false");
    expect(doc.getAttribute("data-derived")).toBe("null");
  });

  it("789:247: a failed status on load shows the failed view (not 'no letter yet'), retry opens the modal", async () => {
    mockStatus([{ status: "failed", error_message: "Internal English detail", error_code: null }]);
    await act(async () => { renderPage(); });
    await screen.findByTestId("cl-failed", {}, { timeout: 5000 });
    expect(screen.queryByTestId("cl-not-found")).not.toBeInTheDocument();
    expect(screen.getByText("The cover letter could not be created.")).toBeInTheDocument();
    expect(screen.getByText("Your inputs are saved – create it again.")).toBeInTheDocument();
    expect(screen.queryByText(/Internal English detail/)).not.toBeInTheDocument();
    const { fireEvent } = await import("@testing-library/react");
    fireEvent.click(screen.getByTestId("cl-failed-retry"));
    expect(screen.getByTestId("cl-modal")).toBeInTheDocument();
  });

  it("789:247: a failure arriving via the poll shows the failed view too", async () => {
    mockStatus([{ status: "generating" }, { status: "failed", error_code: "llm_timeout" }]);
    await act(async () => { renderPage(); });
    await screen.findByTestId("cl-failed", {}, { timeout: 8000 });
    expect(screen.queryByTestId("cl-not-found")).not.toBeInTheDocument();
    expect(screen.getByText("The AI took too long. Your inputs are saved – create it again.")).toBeInTheDocument();
  });

  it.each([
    ["provider_unavailable", "The AI service could not be reached. Your inputs are saved – create it again."],
    ["llm_truncated", "The AI's answer was cut off. Your inputs are saved – create it again."],
    ["generation_failed", "Your inputs are saved – create it again."],
    ["some_future_code", "Your inputs are saved – create it again."],
  ])("error_code %s maps to its localized sentence", async (code, text) => {
    mockStatus([{ status: "failed", error_code: code, error_message: "raw english" }]);
    await act(async () => { renderPage(); });
    await screen.findByTestId("cl-failed", {}, { timeout: 5000 });
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.queryByText(/raw english/)).not.toBeInTheDocument();
  });

  it("a letter ended by a withdrawn consent opens the consent dialog once and offers no retry", async () => {
    const { LOG_CONSENT_REQUIRED_EVENT } = await import("@/lib/log-consent");
    const seen = vi.fn();
    window.addEventListener(LOG_CONSENT_REQUIRED_EVENT, seen);
    mockStatus([{ status: "failed", error_code: "log_consent_required", error_message: "raw english" }]);
    await act(async () => { renderPage(); });
    await screen.findByTestId("cl-failed", {}, { timeout: 5000 });
    expect(screen.getByText("Logs during the test phase")).toBeInTheDocument();
    expect(screen.queryByText(/create it again/)).not.toBeInTheDocument();
    expect(screen.queryByTestId("cl-failed-retry")).not.toBeInTheDocument();
    expect(seen).toHaveBeenCalledTimes(1);
    window.removeEventListener(LOG_CONSENT_REQUIRED_EVENT, seen);
  });
});

describe("CoverLetterPage — ADR-107 (DL-1/DL-3): a letter with open points downloads; the person is informed", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  const HELD_ROW = {
    id: "terminal-review", status: "fail", details_key: "terminal-review-open",
    details_params: { count: 2 }, delivery_class: "A", resolver: "decide_open",
    open_points_hash: "0123456789abcdef",
    notes: [
      { kind: "code", key: "oracle.misattributed", subjects: ["Bei Lindenau senkte ich die Rüstzeit um 30 %."], text: "x" },
      { kind: "code", key: "oracle.unbacked", subjects: ["Ich führte 120 Mitarbeitende."], text: "y" },
    ],
  };
  const report = (checks: unknown[]) => ({
    version: 1, document: "cover_letter", checks, passed: 0, failed: checks.length,
    keywords: { present: [], missing: [] },
  });

  function mockDoors(opts: {
    checks: unknown[]; pdf?: () => Response; reviewState?: unknown; hideNotice?: boolean;
    atsFails?: boolean; statusOpenPoints?: number | null;
  }) {
    const seen = { pdf: 0, failStatus: false };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      if (url.includes("/settings")) {
        return { ok: true, json: async () => ({ hide_predownload_notice: opts.hideNotice ?? false }) } as Response;
      }
      if (url.includes("/ats-report")) {
        if (opts.atsFails) return { ok: false, status: 503, json: async () => ({}) } as Response;
        return {
          ok: true,
          json: async () => ({ report: report(opts.checks), review_state: opts.reviewState ?? null }),
        } as Response;
      }
      if (url.includes("/pdf")) {
        seen.pdf += 1;
        return opts.pdf ? opts.pdf() : ({ ok: true, headers: new Headers(), blob: async () => new Blob(["pdf"]) } as Response);
      }
      if (url.includes("/status")) {
        if (seen.failStatus) return { ok: false, status: 503, json: async () => ({}) } as Response;
        return {
          ok: true,
          json: async () => ({ status: "ready", letter_data: { header: { name: "Max" } }, open_points: opts.statusOpenPoints ?? null }),
        } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    return seen;
  }

  it("(a) the open row names its points above the buttons, the buttons stay on, the letter is a draft", async () => {
    const seen = mockDoors({ checks: [HELD_ROW] });
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("document-download-points")).toBeInTheDocument(), { timeout: 8000 });
    expect(screen.getByTestId("document-download-points").textContent).toContain("2 points are still open");
    expect(screen.getByTestId("document-download-points-list").querySelectorAll("li")).toHaveLength(2);
    expect((screen.getByTestId("document-download-btn") as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByTestId("document-download-docx-btn") as HTMLButtonElement).disabled).toBe(false);
    expect(screen.getByTestId("document-draft-badge").textContent).toContain("2");
    expect(seen.pdf).toBe(0);
  });

  it("a kept decision on THESE points ends the notice and the draft badge", async () => {
    mockDoors({
      checks: [HELD_ROW],
      reviewState: { walked_at: null, decisions: [{ finding_key: "send:terminal-review", label: "x", action: "kept", at: "t", undo: null, basis: "0123456789abcdef" }] },
    });
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });
    await waitFor(() => expect((screen.getByTestId("document-download-btn") as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByTestId("document-download-points")).toBeNull();
    expect(screen.queryByTestId("document-draft-badge")).toBeNull();
  });

  it("(b) the pre-download notice names the points at EVERY click, even after 'don't show again' and an earlier confirmation", async () => {
    const { fireEvent } = await import("@testing-library/react");
    window.sessionStorage.setItem("predownload-notice-seen:test-flow", "1");
    const seen = mockDoors({ checks: [HELD_ROW], hideNotice: true });
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("document-download-points")).toBeInTheDocument(), { timeout: 8000 });
    for (const round of [1, 2]) {
      await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
      await waitFor(() => expect(screen.getByTestId("predownload-notice")).toHaveAttribute("data-state", "open-points"));
      expect(screen.getByTestId("predownload-points-list").querySelectorAll("li")).toHaveLength(2);
      // the "don't show again" control is not offered while points are open
      expect(screen.queryByTestId("predownload-dontshowagain")).toBeNull();
      expect(screen.getByTestId("predownload-download").textContent).toBe("Download anyway");
      await act(async () => { fireEvent.click(screen.getByTestId("predownload-download")); });
      await waitFor(() => expect(seen.pdf).toBe(round));
    }
  });

  it("(b) „Punkte ansehen“ closes the notice without a download", async () => {
    const { fireEvent } = await import("@testing-library/react");
    const seen = mockDoors({ checks: [HELD_ROW] });
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("document-download-points")).toBeInTheDocument(), { timeout: 8000 });
    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(screen.getByTestId("predownload-show-points")).toBeInTheDocument());
    await act(async () => { fireEvent.click(screen.getByTestId("predownload-show-points")); });
    expect(screen.queryByTestId("predownload-notice")).toBeNull();
    expect(seen.pdf).toBe(0);
  });

  it("with no open point the notice behaves as before: once per set, and not at all after 'don't show again'", async () => {
    const { fireEvent } = await import("@testing-library/react");
    const seen = mockDoors({
      checks: [{ id: "terminal-review", status: "pass", details_key: "terminal-review-clean" }],
      hideNotice: true,
    });
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });
    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(seen.pdf).toBe(1));
    expect(screen.queryByTestId("predownload-notice")).toBeNull();
  });

  // dl-1 adversarial finding 2: the click must not depend on the review report having loaded.
  it("no report in hand at the click: the server's count is named, also after 'don't show again'", async () => {
    const { fireEvent } = await import("@testing-library/react");
    const seen = mockDoors({ checks: [HELD_ROW], atsFails: true, statusOpenPoints: 2, hideNotice: true });
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });
    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(screen.getByTestId("predownload-notice")).toHaveAttribute("data-state", "open-points"));
    expect(screen.getByTestId("predownload-notice").textContent).toContain("2 points are open");
    expect(screen.queryByTestId("predownload-dontshowagain")).toBeNull();
    expect(seen.pdf).toBe(0);
    await act(async () => { fireEvent.click(screen.getByTestId("predownload-download")); });
    await waitFor(() => expect(seen.pdf).toBe(1));
  });

  it("no report and no status at the click: the notice says Applire cannot tell, the download still works", async () => {
    const { fireEvent } = await import("@testing-library/react");
    const seen = mockDoors({ checks: [HELD_ROW], atsFails: true, hideNotice: true });
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });
    seen.failStatus = true;
    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(screen.getByTestId("predownload-notice")).toHaveAttribute("data-state", "unknown"));
    expect(screen.getByTestId("predownload-notice").textContent).toContain("could not load the review");
    expect(seen.pdf).toBe(0);
    await act(async () => { fireEvent.click(screen.getByTestId("predownload-download")); });
    await waitFor(() => expect(seen.pdf).toBe(1));
  });

  it("no report at the click and the server says nothing is open: the download goes as before", async () => {
    const { fireEvent } = await import("@testing-library/react");
    const seen = mockDoors({ checks: [HELD_ROW], atsFails: true, statusOpenPoints: null, hideNotice: true });
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("cl-document")).toBeInTheDocument(), { timeout: 8000 });
    await act(async () => { fireEvent.click(screen.getByTestId("document-download-btn")); });
    await waitFor(() => expect(seen.pdf).toBe(1));
    expect(screen.queryByTestId("predownload-notice")).toBeNull();
  });
});

describe("CoverLetterPage — Sorbet F-8: the re-check of a saved edit", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    window.sessionStorage.clear();
  });

  const HELD_ROW = {
    id: "terminal-review", status: "fail", details_key: "terminal-review-open",
    details_params: { count: 1 }, delivery_class: "A", resolver: "decide_open",
    open_points_hash: "0123456789abcdef",
    notes: [{ kind: "code", key: "audit.not_rechecked", point: true, text: "x" }],
  };
  const CLEAN_ROW = { id: "terminal-review", status: "pass", details_key: "terminal-review-clean" };
  const report = (checks: unknown[]) => ({
    version: 1, document: "cover_letter", checks,
    passed: checks.filter((c) => (c as { status: string }).status === "pass").length,
    failed: checks.filter((c) => (c as { status: string }).status === "fail").length,
    keywords: { present: [], missing: [] },
  });
  type Read = { pending: boolean; checks: unknown[] } | "down";

  /** Every ats-report read answers the next entry (the last one repeats). */
  function mockReads(reads: Read[]) {
    const seen = { ats: 0 };
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/state")) return { ok: true, json: async () => FLOW_STATE_RESPONSE } as Response;
      if (url.includes("/ats-report")) {
        const r = reads.length > 1 ? reads.shift()! : reads[0];
        seen.ats += 1;
        if (r === "down") return { ok: false, status: 503, json: async () => ({}) } as Response;
        return {
          ok: true,
          json: async () => ({ report: report(r.checks), review_state: null, audit_pending: r.pending }),
        } as Response;
      }
      if (url.includes("/status")) {
        return { ok: true, json: async () => ({ status: "ready", letter_data: { header: { name: "Max" } } }) } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    });
    return seen;
  }
  // ADR-107: the headline says the check runs; the notice above the buttons adds that
  // the saved version downloads anyway. The buttons stay on.
  const checking = "Applire is still checking your change.";
  const checkingNotice = "Applire is still checking your change. You can download the saved version anyway.";
  const pdfButton = () => screen.getByTestId("document-download-btn") as HTMLButtonElement;
  const docxButton = () => screen.getByTestId("document-download-docx-btn") as HTMLButtonElement;

  it("while the re-check runs: buttons on with the checking notice, the review loads; then the open card, no reload", async () => {
    const seen = mockReads([{ pending: true, checks: [CLEAN_ROW] }, { pending: false, checks: [HELD_ROW] }]);
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("document-download-points").textContent).toBe(checkingNotice), { timeout: 8000 });
    expect(pdfButton().disabled).toBe(false);
    expect(docxButton().disabled).toBe(false);
    expect(screen.getAllByTestId("review-loading").length).toBeGreaterThan(0);
    expect(screen.queryByText(/ready to send|Ready to download/)).toBeNull();
    // the poll (3 s) reads the settled report: the notice names its point
    await waitFor(
      () => expect(screen.getByTestId("document-download-points").textContent).toContain("1 point is still open"),
      { timeout: 8000 },
    );
    expect(pdfButton().disabled).toBe(false);
    await waitFor(() => expect(screen.queryAllByTestId("review-loading")).toHaveLength(0));
    expect(seen.ats).toBeGreaterThanOrEqual(2);
  }, 20000);

  it("a save says 'still checking' at once and drops it when the re-check settled clean", async () => {
    mockReads([
      { pending: false, checks: [CLEAN_ROW] },
      { pending: true, checks: [CLEAN_ROW] },
      { pending: false, checks: [CLEAN_ROW] },
    ]);
    await act(async () => { renderPage(); });
    await waitFor(() => expect(pdfButton().disabled).toBe(false), { timeout: 8000 });
    const { fireEvent } = await import("@testing-library/react");
    await act(async () => { fireEvent.click(screen.getAllByTestId("sidebar-tab-edit")[0]); });
    await act(async () => { fireEvent.click(screen.getAllByTestId("cl-content-saved")[0]); });
    expect(pdfButton().disabled).toBe(false);
    expect(docxButton().disabled).toBe(false);
    expect(screen.getByTestId("document-download-points").textContent).toBe(checkingNotice);
    await waitFor(() => expect(screen.queryByTestId("document-download-points")).toBeNull(), { timeout: 8000 });
    expect(pdfButton().disabled).toBe(false);
  }, 20000);

  it("a read that fails while the re-check runs shows 'not checked', never 'ready'; the buttons stay on", async () => {
    mockReads([{ pending: true, checks: [CLEAN_ROW] }, "down"]);
    await act(async () => { renderPage(); });
    await waitFor(() => expect(screen.getByTestId("document-download-points").textContent).toBe(checkingNotice), { timeout: 8000 });
    await waitFor(() => expect(screen.queryAllByTestId("review-loading")).toHaveLength(0), { timeout: 8000 });
    expect(pdfButton().disabled).toBe(false);
    expect(docxButton().disabled).toBe(false);
    expect(screen.getByTestId("document-download-points").textContent).toBe(checkingNotice);
    // the review's "not checked" state, headed by the same "still checking" line
    const surface = screen.getAllByTestId("review-surface")[0];
    expect(surface.textContent).toContain("Not checked: ATS report");
    expect(screen.getAllByTestId("review-verdict")[0].textContent).toBe(checking);
    expect(screen.queryByText(/ready to send|Ready to download/)).toBeNull();
  }, 20000);
});
