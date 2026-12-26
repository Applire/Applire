// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * #892 — every way out of an open section with an unsaved text asks first: the edit
 * button of another section, a panel tab, a point's *Selbst bearbeiten* aside, the
 * document tab. And the panel's tab outlives the switch between the documents.
 */
import { Suspense, forwardRef, useEffect, useImperativeHandle, useState } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";

const push = vi.hoisted(() => vi.fn());
const save = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a>,
}));
vi.mock("@/components/cv/CVDocument", () => ({
  CVDocument: forwardRef(function Stub(
    { onEditSection, activeSectionId }: { onEditSection?: (id: string) => void; activeSectionId?: string | null },
    ref,
  ) {
    useImperativeHandle(ref, () => ({ refresh: () => {} }));
    return (
      <div data-testid="cv-document" data-active={activeSectionId ?? ""}>
        {["introduction", "skills"].map((id) => (
          <button key={id} data-testid={`pen-${id}`} onClick={() => onEditSection?.(id)} />
        ))}
      </div>
    );
  }),
}));
/** The editor's seam: it opens the requested section and reports its draft. */
vi.mock("@/components/cv/ContentTab", () => ({
  ContentTab: forwardRef(function Stub(
    { pendingFinding, onUnsavedChange, onActiveSectionChange, onSectionSave }: {
      pendingFinding?: { sectionId?: string | null; nonce: number } | null;
      onUnsavedChange?: (dirty: boolean, label: string) => void;
      onActiveSectionChange?: (id: string | null) => void;
      onSectionSave?: (html: string) => void;
    },
    ref,
  ) {
    const open = pendingFinding?.sectionId ?? null;
    const [dirty, setDirty] = useState(false);
    useEffect(() => {
      onActiveSectionChange?.(open);
      return () => onActiveSectionChange?.(null);
    }, [open, onActiveSectionChange]);
    useImperativeHandle(ref, () => ({
      saveOpenSection: async () => {
        const ok = (await save()) as boolean;
        if (ok) {
          setDirty(false);
          onSectionSave?.("");
          onUnsavedChange?.(false, "x");
        }
        return ok;
      },
      focusEditor: () => {},
      discardOpenSection: () => {
        setDirty(false);
        onUnsavedChange?.(false, "x");
      },
    }));
    return (
      <div data-testid="editor" data-open={open ?? ""} data-dirty={String(dirty)}>
        <button
          data-testid="type"
          onClick={() => {
            setDirty(true);
            onUnsavedChange?.(true, "Profil");
          }}
        />
      </div>
    );
  }),
}));
vi.mock("@/components/cv/DesignTab", () => ({ DesignTab: () => <div /> }));
vi.mock("@/components/cv/CVActionsTab", () => ({ CVActionsTab: () => <div data-testid="actions" /> }));
vi.mock("@/components/cv/WhatNext", () => ({ WhatNext: () => <div /> }));
vi.mock("@/components/cover-letter/GenerateCoverLetterModal", () => ({ GenerateCoverLetterModal: () => <div /> }));
vi.mock("@/components/document/ReviewSurface", () => ({ ReviewSurface: () => <div data-testid="review-stub" /> }));

import CVPage from "../cv/page";
import { forgetDocumentPanels } from "@/lib/hooks/use-document-panel";

async function mount() {
  let out!: ReturnType<typeof render>;
  await act(async () => {
    out = render(
      withIntl(
        <Suspense fallback={null}>
          <CVPage params={Promise.resolve({ flowId: "f1" })} />
        </Suspense>,
        "de",
      ),
    );
  });
  await screen.findByTestId("cv-document");
  return out;
}
const openAndType = async () => {
  fireEvent.click(screen.getByTestId("pen-introduction"));
  await waitFor(() => expect(screen.getByTestId("editor").dataset.open).toBe("introduction"));
  fireEvent.click(screen.getByTestId("type"));
};
const dialog = () => screen.queryByTestId("edit-unsaved-dialog");

const REPORT = {
  checks: [],
  keywords: { present: [], missing: [], missing_claimable: [], missing_honest_gap: [], present_unsupported: [], present_unsupported_matches: {}, claimable_concepts: [] },
};
/** The file requests so far, in order. */
const files = () =>
  vi.mocked(globalThis.fetch).mock.calls.map(([u]) => String(u)).filter((u) => /\/(pdf|docx)$/.test(u));

describe("CVPage — the document frame (#892)", () => {
  beforeEach(() => {
    push.mockReset();
    save.mockReset().mockResolvedValue(true);
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      const body = url.includes("/state")
        ? { job_id: "j", job_summary: { role_title: "x" }, cv_summary: { cv_id: "cv-1", pdf_url: "/x", expires_at: "2099-01-01T00:00:00Z" } }
        : {};
      return { ok: true, json: async () => body } as Response;
    });
  });
  afterEach(() => {
    vi.restoreAllMocks();
    forgetDocumentPanels();
  });

  it("the edit button opens the editor on its section and the page shows which one is open", async () => {
    await mount();
    fireEvent.click(screen.getByTestId("pen-skills"));
    await waitFor(() => expect(screen.getByTestId("editor").dataset.open).toBe("skills"));
    expect(screen.getByTestId("sidebar-tab-edit").getAttribute("aria-selected")).toBe("true");
    expect(screen.getByTestId("cv-document").dataset.active).toBe("skills");
  });

  it("another section's button asks while a text is unsaved; staying keeps section and text", async () => {
    await mount();
    await openAndType();
    fireEvent.click(screen.getByTestId("pen-skills"));
    expect(dialog()).not.toBeNull();
    fireEvent.click(screen.getByTestId("edit-unsaved-stay"));
    expect(dialog()).toBeNull();
    expect(screen.getByTestId("editor").dataset).toMatchObject({ open: "introduction", dirty: "true" });
    // the open section's own button has nothing to leave
    fireEvent.click(screen.getByTestId("pen-introduction"));
    expect(dialog()).toBeNull();
    expect(screen.getByTestId("editor").dataset.dirty).toBe("true");
  });

  it("saving or discarding in the dialog then opens the section that was asked for", async () => {
    await mount();
    await openAndType();
    fireEvent.click(screen.getByTestId("pen-skills"));
    fireEvent.click(screen.getByTestId("edit-unsaved-save"));
    await waitFor(() => expect(screen.getByTestId("editor").dataset.open).toBe("skills"));
    expect(save).toHaveBeenCalledTimes(1);
    expect(dialog()).toBeNull();
  });

  it("asks before the panel tab and before the other document", async () => {
    await mount();
    await openAndType();
    fireEvent.click(screen.getByTestId("sidebar-tab-review"));
    expect(dialog()).not.toBeNull();
    fireEvent.click(screen.getByTestId("edit-unsaved-stay"));
    fireEvent.click(screen.getByTestId("document-nav-cover-letter"));
    expect(dialog()).not.toBeNull();
    expect(push).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("edit-unsaved-discard"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/f1/cover-letter"));
  });

  it("folding the panel keeps the unsaved text; the panel's tab outlives leaving the page", async () => {
    const { unmount } = await mount();
    await openAndType();
    fireEvent.click(screen.getByTestId("sidebar-collapse-btn"));
    expect(screen.getByTestId("editor").dataset.dirty).toBe("true");
    fireEvent.click(screen.getByTestId("sidebar-expand-btn"));
    expect(screen.getByTestId("editor").dataset.dirty).toBe("true");
    unmount();
    await mount();
    expect(screen.getByTestId("sidebar-tab-edit").getAttribute("aria-selected")).toBe("true");
  });

  // Sorbet release 2, F-4 — the file holds the saved text, so a download asks as well.
  describe.each([
    ["pdf", "document-download-btn"],
    ["docx", "document-download-docx-btn"],
  ])("a %s download with an unsaved text", (ext, button) => {
    const settled = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });
    beforeEach(() => {
      vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: () => "blob:x", revokeObjectURL: () => {} }));
      vi.mocked(globalThis.fetch).mockImplementation(async (input) => {
        const url = String(input);
        const body = url.includes("/state")
          ? { job_id: "j", job_summary: { role_title: "x" }, cv_summary: { cv_id: "cv-1", pdf_url: "/x", expires_at: "2099-01-01T00:00:00Z" } }
          : url.includes("/settings")
            ? { hide_predownload_notice: true }
            : url.includes("/ats-report")
              ? { report: REPORT, review_state: {} }
              : {};
        return { ok: true, headers: new Headers(), json: async () => body, blob: async () => new Blob() } as Response;
      });
    });
    const ask = async () => {
      await mount();
      await settled();
      await openAndType();
      fireEvent.click(screen.getByTestId(button));
      await settled();
      expect(dialog()?.textContent).toContain("„Profil“");
      expect(dialog()?.textContent).toContain("der alte Text");
      expect(files()).toEqual([]);
    };

    it("without an unsaved text the file comes at once", async () => {
      await mount();
      await settled();
      fireEvent.click(screen.getByTestId(button));
      await waitFor(() => expect(files()).toEqual([expect.stringMatching(new RegExp(`/api/cv/cv-1/${ext}$`))]));
      expect(dialog()).toBeNull();
    });

    it("back: no file, the text stays", async () => {
      await ask();
      expect(screen.getByTestId("edit-unsaved-stay").textContent).toBe("Zurück");
      fireEvent.click(screen.getByTestId("edit-unsaved-stay"));
      await settled();
      expect(dialog()).toBeNull();
      expect(files()).toEqual([]);
      expect(save).not.toHaveBeenCalled();
      expect(screen.getByTestId("editor").dataset).toMatchObject({ open: "introduction", dirty: "true" });
    });

    it("without the change: the file comes and the text is still in the editor", async () => {
      await ask();
      expect(screen.getByTestId("edit-unsaved-discard").textContent).toBe("Ohne die Änderung herunterladen");
      fireEvent.click(screen.getByTestId("edit-unsaved-discard"));
      await waitFor(() => expect(files()).toHaveLength(1));
      expect(files()[0]).toMatch(new RegExp(`/${ext}$`));
      expect(save).not.toHaveBeenCalled();
      expect(screen.getByTestId("editor").dataset).toMatchObject({ open: "introduction", dirty: "true" });
      // and leaving still asks
      fireEvent.click(screen.getByTestId("sidebar-tab-review"));
      expect(dialog()?.textContent).toContain("Speichern und wechseln");
    });

    it("save: saved first; the re-check the save started is named before the file", async () => {
      await ask();
      expect(screen.getByTestId("edit-unsaved-save").textContent).toBe("Speichern und herunterladen");
      fireEvent.click(screen.getByTestId("edit-unsaved-save"));
      const notice = await screen.findByTestId("predownload-notice");
      expect(save).toHaveBeenCalledTimes(1);
      expect(dialog()).toBeNull();
      expect(files()).toEqual([]);
      fireEvent.click(notice.querySelector<HTMLElement>('[data-testid="predownload-download"]')!);
      await waitFor(() => expect(files()).toHaveLength(1));
      expect(files()[0]).toMatch(new RegExp(`/${ext}$`));
    });

    it("a save that fails downloads nothing and says so", async () => {
      save.mockResolvedValue(false);
      await ask();
      fireEvent.click(screen.getByTestId("edit-unsaved-save"));
      await waitFor(() => expect(dialog()?.textContent).toContain("Speichern fehlgeschlagen"));
      await settled();
      expect(files()).toEqual([]);
      expect(screen.queryByTestId("predownload-notice")).toBeNull();
      expect(screen.getByTestId("editor").dataset.dirty).toBe("true");
      // the failure does not follow to the next question
      fireEvent.click(screen.getByTestId("edit-unsaved-stay"));
      fireEvent.click(screen.getByTestId(button));
      expect(dialog()?.textContent).not.toContain("Speichern fehlgeschlagen");
    });
  });
});
