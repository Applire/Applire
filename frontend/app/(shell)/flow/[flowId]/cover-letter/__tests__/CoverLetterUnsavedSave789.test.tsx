// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

/**
 * Hazelnut b4 (#789 line 189) — the letter page's unsaved-draft dialog offers
 * Save, like the CV page's section editor guard. Save persists the body, then
 * proceeds with the held-back navigation; Discard and Stay are unchanged.
 */
import { Suspense, forwardRef, useImperativeHandle, useState } from "react";
import { render, screen, waitFor, act, fireEvent } from "@testing-library/react";
import { vi, describe, it, expect, afterEach, beforeEach } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";

const push = vi.hoisted(() => vi.fn());
const saveBody = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));
vi.mock("@/components/cover-letter/CoverLetterDocument", () => ({
  CoverLetterDocument: () => <div data-testid="cl-document" />,
}));
vi.mock("@/components/cover-letter/CoverLetterActionsTab", () => ({
  CoverLetterActionsTab: () => <div data-testid="cl-actions-tab" />,
}));
vi.mock("@/components/cover-letter/GenerateCoverLetterModal", () => ({
  GenerateCoverLetterModal: () => <div data-testid="cl-modal" />,
}));
// A body editor stub: a button makes the draft dirty; its handle is the seam.
vi.mock("@/components/cover-letter/CoverLetterContentTab", () => ({
  CoverLetterContentTab: forwardRef(function Stub(
    { onDirtyChange, onSectionSaved }: { onDirtyChange?: (d: boolean) => void; onSectionSaved?: () => void },
    ref,
  ) {
    const [dirty, setDirty] = useState(false);
    useImperativeHandle(ref, () => ({
      saveBody: async () => {
        const ok = (await saveBody()) as boolean;
        if (ok) {
          setDirty(false);
          onSectionSaved?.();
          onDirtyChange?.(false);
        }
        return ok;
      },
    }));
    return (
      <div data-testid="cl-content-tab" data-dirty={String(dirty)}>
        <button
          data-testid="make-dirty"
          onClick={() => {
            setDirty(true);
            onDirtyChange?.(true);
          }}
        />
        {/* a plain anchor on purpose: the draft guard intercepts document link clicks */}
        {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
        <a href="/flow/other/cv" data-testid="leave-link">leave</a>
      </div>
    );
  }),
}));

import CoverLetterPage from "../page";
import { forgetDocumentPanels } from "@/lib/hooks/use-document-panel";

function mockFetch() {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.includes("/state")) {
      return {
        ok: true,
        json: async () => ({
          cover_letter_summary: { cover_letter_id: "cl-abc", status: "ready", template: "classic_german" },
          job_id: "job-123",
          job_summary: { role_title: "Software Engineer" },
        }),
      } as Response;
    }
    if (url.includes("/status")) {
      return { ok: true, json: async () => ({ status: "ready", letter_data: { header: { name: "Max" } } }) } as Response;
    }
    return { ok: true, json: async () => ({}) } as Response;
  });
}

async function makeDirtyAndLeave() {
  const editTab = screen.queryByTestId("sidebar-tab-edit");
  if (editTab && !screen.queryByTestId("make-dirty")) fireEvent.click(editTab);
  fireEvent.click((await screen.findAllByTestId("make-dirty"))[0]);
  fireEvent.click((await screen.findAllByTestId("leave-link"))[0]);
}

async function openDialog() {
  await act(async () => {
    render(
      withIntl(
        <Suspense fallback={null}>
          <CoverLetterPage params={Promise.resolve({ flowId: "f1" })} />
        </Suspense>,
      ),
    );
  });
  await makeDirtyAndLeave();
  return screen.findByTestId("edit-unsaved-dialog");
}

describe("CoverLetterPage — unsaved body dialog offers Save (#789:189)", () => {
  beforeEach(() => {
    push.mockReset();
    saveBody.mockReset();
    mockFetch();
    window.sessionStorage.clear();
  });
  afterEach(() => {
    vi.restoreAllMocks();
    forgetDocumentPanels();
  });

  it("shows Save beside Discard and Stay", async () => {
    await openDialog();
    expect(screen.getByTestId("edit-unsaved-save")).toBeInTheDocument();
    expect(screen.getByTestId("edit-unsaved-discard")).toBeInTheDocument();
    expect(screen.getByTestId("edit-unsaved-stay")).toBeInTheDocument();
  });

  it("Save persists the body, then proceeds with the pending navigation", async () => {
    saveBody.mockResolvedValue(true);
    await openDialog();
    fireEvent.click(screen.getByTestId("edit-unsaved-save"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/other/cv"));
    expect(saveBody).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("edit-unsaved-dialog")).toBeNull();
  });

  it("a failed Save keeps the dialog open, says so, and does not navigate", async () => {
    saveBody.mockResolvedValue(false);
    await openDialog();
    fireEvent.click(screen.getByTestId("edit-unsaved-save"));
    await waitFor(() => expect(screen.getByText(/Saving failed/)).toBeInTheDocument());
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByTestId("edit-unsaved-dialog")).toBeInTheDocument();
  });

  it("Discard navigates without saving; Stay closes without navigating", async () => {
    await openDialog();
    fireEvent.click(screen.getByTestId("edit-unsaved-stay"));
    expect(push).not.toHaveBeenCalled();
    expect(screen.queryByTestId("edit-unsaved-dialog")).toBeNull();

    await makeDirtyAndLeave();
    fireEvent.click(await screen.findByTestId("edit-unsaved-discard"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/other/cv"));
    expect(saveBody).not.toHaveBeenCalled();
  });
});

// Sorbet release 2, F-4 — the file holds the saved letter, so a download asks as well.
describe.each([
  ["pdf", "document-download-btn"],
  ["docx", "document-download-docx-btn"],
])("CoverLetterPage — a %s download with an unsaved body", (ext, button) => {
  const settled = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });
  const files = () =>
    vi.mocked(globalThis.fetch).mock.calls.map(([u]) => String(u)).filter((u) => /\/(pdf|docx)$/.test(u));
  const dialog = () => screen.queryByTestId("edit-unsaved-dialog");
  const draft = () => screen.getByTestId("cl-content-tab").dataset.dirty;

  beforeEach(() => {
    push.mockReset();
    saveBody.mockReset().mockResolvedValue(true);
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      const body = url.includes("/state")
        ? {
            cover_letter_summary: { cover_letter_id: "cl-abc", status: "ready", template: "classic_german" },
            job_id: "job-123",
            job_summary: { role_title: "Software Engineer" },
          }
        : url.includes("/status")
          ? { status: "ready", letter_data: { header: { name: "Max" } } }
          : url.includes("/settings")
            ? { hide_predownload_notice: true }
            : url.includes("/ats-report")
              ? { report: { checks: [], keywords: { present: [], missing: [], missing_claimable: [], missing_honest_gap: [], present_unsupported: [], present_unsupported_matches: {}, claimable_concepts: [] } }, review_state: {} }
              : {};
      return { ok: true, headers: new Headers(), json: async () => body, blob: async () => new Blob() } as Response;
    });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    forgetDocumentPanels();
  });

  async function ask() {
    await act(async () => {
      render(
        withIntl(
          <Suspense fallback={null}>
            <CoverLetterPage params={Promise.resolve({ flowId: "f1" })} />
          </Suspense>,
          "de",
        ),
      );
    });
    await settled();
    fireEvent.click(screen.getByTestId("sidebar-tab-edit"));
    fireEvent.click(await screen.findByTestId("make-dirty"));
    fireEvent.click(screen.getByTestId(button));
    await settled();
    expect(dialog()?.textContent).toContain("der alte Text");
    expect(files()).toEqual([]);
  }

  it("back: no file, the text stays", async () => {
    await ask();
    fireEvent.click(screen.getByTestId("edit-unsaved-stay"));
    await settled();
    expect(dialog()).toBeNull();
    expect(files()).toEqual([]);
    expect(draft()).toBe("true");
  });

  it("without the change: the file comes and the text is still in the editor", async () => {
    await ask();
    expect(screen.getByTestId("edit-unsaved-discard").textContent).toBe("Ohne die Änderung herunterladen");
    fireEvent.click(screen.getByTestId("edit-unsaved-discard"));
    await waitFor(() => expect(files()).toEqual([expect.stringMatching(new RegExp(`/api/cover-letter/cl-abc/${ext}$`))]));
    expect(saveBody).not.toHaveBeenCalled();
    expect(draft()).toBe("true");
    fireEvent.click(screen.getByTestId("sidebar-tab-review"));
    expect(dialog()?.textContent).toContain("Speichern und wechseln");
  });

  it("save: saved first; the re-check the save started is named before the file", async () => {
    await ask();
    expect(screen.getByTestId("edit-unsaved-save").textContent).toBe("Speichern und herunterladen");
    fireEvent.click(screen.getByTestId("edit-unsaved-save"));
    await screen.findByTestId("predownload-notice");
    expect(saveBody).toHaveBeenCalledTimes(1);
    expect(files()).toEqual([]);
    fireEvent.click(screen.getByTestId("predownload-download"));
    await waitFor(() => expect(files()).toHaveLength(1));
    expect(files()[0]).toMatch(new RegExp(`/${ext}$`));
  });

  it("a save that fails downloads nothing and says so", async () => {
    saveBody.mockResolvedValue(false);
    await ask();
    fireEvent.click(screen.getByTestId("edit-unsaved-save"));
    await waitFor(() => expect(dialog()?.textContent).toContain("Speichern fehlgeschlagen"));
    await settled();
    expect(files()).toEqual([]);
    expect(screen.queryByTestId("predownload-notice")).toBeNull();
    expect(draft()).toBe("true");
  });
});
