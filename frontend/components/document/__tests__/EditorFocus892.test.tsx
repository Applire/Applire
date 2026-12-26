// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * Sorbet release 2, F-13 — opening a section moves the focus into the editor, closing it
 * gives the focus back to the section's edit button on the page. By keyboard the first
 * field takes it; by pointer the heading does, without scrolling and without an on-screen
 * keyboard. Paint and scroll are measured in `tests/oq/document-frame.spec.ts`.
 */
import { act, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createRef } from "react";
import { withIntl } from "@/lib/test-utils/with-intl";
import { ContentTab, type ContentTabHandle } from "@/components/cv/ContentTab";
import { CoverLetterContentTab } from "@/components/cover-letter/CoverLetterContentTab";

// A busy machine needs longer than a second for the first render.
configure({ asyncUtilTimeout: 5000 });
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const SECTIONS = [
  { section_id: "introduction", label: "Introduction", content: "Ops lead", has_override: false, gaps: [] },
  { section_id: "position::p1", label: "Lead — Acme", content: "A\nB", has_override: false, gaps: [] },
  { section_id: "certification::c1", label: "IHK", content: "", has_override: true, gaps: [] },
];
const key = () => fireEvent.keyDown(document.body, { key: "Enter" });
const pointer = () => fireEvent.pointerDown(document.body);
const wait = (ms: number) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
/** The page's edit button of a section (drawn by DocumentPreviewFrame). */
const Pen = ({ id }: { id: string }) => <button data-edit-section={id} data-testid={`pen-${id}`} />;

let focus: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  focus = vi.spyOn(HTMLElement.prototype, "focus");
  vi.spyOn(globalThis, "fetch").mockResolvedValue({
    ok: true,
    json: async () => ({ sections: SECTIONS, general_gaps: [], html: "" }),
  } as Response);
});
afterEach(() => vi.restoreAllMocks());

describe("the CV section editor", () => {
  const ref = createRef<ContentTabHandle>();
  const tree = (sectionId: string, nonce: number, pens = SECTIONS.map((s) => s.section_id)) =>
    withIntl(
      <>
        {pens.map((id) => <Pen key={id} id={id} />)}
        <button role="tab" data-testid="tab" />
        <ContentTab
          ref={ref}
          cvId="cv-1"
          flowSummary={null}
          onSectionSave={vi.fn()}
          onUnsavedChange={vi.fn()}
          variant="sections"
          pendingFinding={{ targets: null, placeIndex: 0, nonce, sectionId }}
        />
      </>,
      "de",
    );

  it.each([
    ["introduction", "section-textarea"],
    ["position::p1", "section-bullet-0"],
    ["certification::c1", "edit-section-title"], // taken out: no field, the heading
  ])("by keyboard, %s: the focus goes to %s", async (id, target) => {
    key();
    render(tree(id, 1));
    await waitFor(() => expect(screen.getByTestId(target)).toHaveFocus());
    // and is scrolled into view: the person has no pointer to look for it
    expect(focus.mock.lastCall?.[0]).toBeUndefined();
  });

  it("by pointer the heading takes it and nothing scrolls", async () => {
    pointer();
    render(tree("introduction", 1));
    await waitFor(() => expect(screen.getByTestId("edit-section-title")).toHaveFocus());
    expect(focus.mock.calls.every((c: unknown[]) => (c[0] as FocusOptions)?.preventScroll === true)).toBe(true);
  });

  it("switching to another section moves it on; the open section's own button asks again", async () => {
    key();
    const { rerender } = render(tree("introduction", 1));
    await waitFor(() => expect(screen.getByTestId("section-textarea")).toHaveFocus());
    rerender(tree("position::p1", 2));
    await waitFor(() => expect(screen.getByTestId("section-bullet-0")).toHaveFocus());
    screen.getByTestId("pen-position::p1").focus();
    act(() => ref.current!.focusEditor());
    expect(screen.getByTestId("section-bullet-0")).toHaveFocus();
  });

  it("a panel tab that shows the editor again keeps the focus", async () => {
    key();
    const { rerender } = render(withIntl(<button role="tab" data-testid="tab0" />, "de"));
    rerender(tree("introduction", 1));
    screen.getByTestId("tab").focus();
    await screen.findByTestId("section-textarea");
    await wait(30);
    expect(screen.getByTestId("tab")).toHaveFocus();
  });

  it.each(["section-cancel", "back-to-browse"])("closing with %s gives it back to the edit button", async (close) => {
    key();
    render(tree("position::p1", 1));
    await waitFor(() => expect(screen.getByTestId("section-bullet-0")).toHaveFocus());
    screen.getByTestId(close).focus();
    fireEvent.click(screen.getByTestId(close));
    await waitFor(() => expect(screen.getByTestId("pen-position::p1")).toHaveFocus());
  });

  it("an edit button that is only drawn again later still gets it; a key pressed meanwhile ends the wait", async () => {
    key();
    const { rerender } = render(tree("introduction", 1, []));
    // Open means focused: a click before that would be faster than any hand.
    await waitFor(() => expect(screen.getByTestId("section-textarea")).toHaveFocus());
    fireEvent.click(screen.getByTestId("section-cancel"));
    await wait(250);
    rerender(tree("introduction", 1));
    await waitFor(() => expect(screen.getByTestId("pen-introduction")).toHaveFocus());

    // The preview replaces the button (it reloads): the new one takes over …
    rerender(tree("introduction", 1, []));
    expect(document.body).toHaveFocus();
    rerender(tree("introduction", 1));
    await waitFor(() => expect(screen.getByTestId("pen-introduction")).toHaveFocus());
    // … until the person does something.
    key();
    rerender(tree("introduction", 1, []));
    rerender(tree("introduction", 1));
    await wait(300);
    expect(screen.getByTestId("pen-introduction")).not.toHaveFocus();
  });
});

describe("the letter's body editor", () => {
  const tree = (nonce?: number) =>
    withIntl(
      <>
        <Pen id="body" />
        <CoverLetterContentTab
          coverLetterId="cl-1"
          letterData={{ body: { paragraphs: ["Text"] } }}
          onSectionSaved={vi.fn()}
          openBodyNonce={nonce}
        />
      </>,
      "de",
    );

  it("by keyboard the text takes the focus, by pointer its heading, and only when it was opened", async () => {
    key();
    const { rerender } = render(tree());
    await wait(30);
    expect(document.body).toHaveFocus();
    rerender(tree(1));
    expect(screen.getByTestId("cl-body-textarea")).toHaveFocus();
    pointer();
    rerender(tree(2));
    expect(screen.getByTestId("cl-body-title")).toHaveFocus();
  });

  it.each(["cl-cancel-body-btn", "cl-save-body-btn"])("closing with %s gives it back to the edit button", async (close) => {
    key();
    render(tree(1));
    screen.getByTestId(close).focus();
    fireEvent.click(screen.getByTestId(close));
    await waitFor(() => expect(screen.getByTestId("pen-body")).toHaveFocus());
  });

  it("a save that failed closes nothing", async () => {
    vi.mocked(globalThis.fetch).mockResolvedValue({ ok: false, status: 500 } as Response);
    key();
    render(tree(1));
    fireEvent.click(screen.getByTestId("cl-save-body-btn"));
    await wait(300);
    expect(screen.getByTestId("cl-save-body-btn")).toBeInTheDocument();
    expect(screen.getByTestId("pen-body")).not.toHaveFocus();
  });
});
