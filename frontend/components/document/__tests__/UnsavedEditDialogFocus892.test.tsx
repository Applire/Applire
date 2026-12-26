// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * Sorbet release 2, F-13b — the question about an unsaved text takes the keyboard focus,
 * keeps it while it is open, answers Escape with "stay" and gives it back on closing.
 * Paint and real tab order: `tests/oq/document-frame.spec.ts`.
 */
import { useEffect, useRef, useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { focusEditor } from "@/lib/editor-focus";
import { UnsavedEditDialog } from "../UnsavedEditDialog";

const onSave = vi.fn();
const onDiscard = vi.fn();
const outside = vi.fn();
let focus: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  [onSave, onDiscard, outside].forEach((f) => f.mockReset());
  focus = vi.spyOn(HTMLElement.prototype, "focus");
  document.addEventListener("keydown", outside);
});
afterEach(() => {
  document.removeEventListener("keydown", outside);
  vi.restoreAllMocks();
});

const id = (x: string) => screen.getByTestId(x);
const dialog = () => id("edit-unsaved-dialog");
const press = (key: string, shiftKey = false) =>
  fireEvent.keyDown(document.activeElement ?? document.body, { key, shiftKey });

/** A page with the control that opens the question, and an editor the discard may open. */
function Page({ busy = false, failed = false, save = true, outer = false, editor = false }) {
  const [open, setOpen] = useState(false);
  const [edits, setEdits] = useState(false);
  const field = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (edits) focusEditor(field.current, null);
  }, [edits]);
  const ask = <UnsavedEditDialog
    open={open} busy={busy} failed={failed} sectionLabel="Profil" onSave={save ? onSave : undefined}
    onDiscard={() => { onDiscard(); setOpen(false); if (editor) setEdits(true); }}
    onStay={() => setOpen(false)}
  />;
  return (
    <>
      <button data-testid="opener" onClick={() => setOpen(true)} />
      {edits && <div ref={field}><input data-testid="field" /></div>}
      {outer ? <div className="fixed inset-0"><button disabled /><input data-testid="outer-field" />
        <button data-testid="outer-opener" onClick={() => setOpen(true)} />{ask}</div> : ask}
    </>
  );
}
const show = (props = {}) => render(withIntl(<Page {...props} />, "de"));
const openByKey = (opener = "opener") => {
  id(opener).focus();
  press("Enter");
  fireEvent.click(id(opener));
};

describe("UnsavedEditDialog — keyboard focus", () => {
  it("takes the focus itself, on no button, and says its text", () => {
    show();
    openByKey();
    expect(dialog()).toHaveFocus();
    expect(dialog()).toHaveAccessibleDescription(/Du hast „Profil“ geändert/);
  });

  it("Tab and Shift+Tab stay inside, also from outside of it", () => {
    show();
    openByKey();
    press("Tab");
    expect(id("edit-unsaved-save")).toHaveFocus();
    press("Tab", true);
    expect(id("edit-unsaved-stay")).toHaveFocus();
    press("Tab");
    expect(id("edit-unsaved-save")).toHaveFocus();
    dialog().focus();
    press("Tab", true);
    expect(id("edit-unsaved-stay")).toHaveFocus();
    id("opener").focus();
    press("Tab");
    expect(id("edit-unsaved-save")).toHaveFocus();
    // between the ends the browser moves it
    expect(fireEvent.keyDown(id("edit-unsaved-discard"), { key: "Tab" })).toBe(true);
  });

  it("without a save button the ends are discard and stay", () => {
    show({ save: false });
    openByKey();
    press("Tab");
    expect(id("edit-unsaved-discard")).toHaveFocus();
  });

  it("Escape means stay, only that, and nothing behind hears it", () => {
    show();
    openByKey();
    outside.mockReset();
    press("Escape");
    expect(screen.queryByTestId("edit-unsaved-dialog")).toBeNull();
    expect(onDiscard).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();
    expect(outside).not.toHaveBeenCalled();
    expect(id("opener")).toHaveFocus();
    // closed: keys are the page's again
    press("Escape");
    expect(outside).toHaveBeenCalledTimes(1);
  });

  it("while it saves, Escape and Tab do nothing; a failed save is announced and keeps the focus inside", () => {
    const { rerender } = show();
    openByKey();
    id("edit-unsaved-save").focus();
    rerender(withIntl(<Page busy />, "de"));
    press("Escape");
    expect(dialog()).toBeInTheDocument();
    expect(fireEvent.keyDown(document.body, { key: "Tab" })).toBe(false);
    id("opener").focus(); // the browser drops the focus of a disabled button; jsdom does not
    rerender(withIntl(<Page failed />, "de"));
    expect(dialog()).toHaveFocus();
    expect(screen.getByRole("alert").textContent).toContain("Speichern fehlgeschlagen");
  });

  it("closing gives the focus back to the opener; an editor that opens instead keeps it", () => {
    const { unmount } = show();
    openByKey();
    fireEvent.click(id("edit-unsaved-stay"));
    expect(id("opener")).toHaveFocus();
    unmount();
    show({ editor: true });
    openByKey();
    press("Tab");
    fireEvent.click(id("edit-unsaved-discard"));
    expect(id("field")).toHaveFocus();
  });

  it("a control that took the focus while it closed keeps it", () => {
    show();
    openByKey();
    const other = document.body.appendChild(document.createElement("button"));
    other.focus();
    fireEvent.click(id("edit-unsaved-stay"));
    expect(other).toHaveFocus();
    other.remove();
  });

  it("over another dialog it returns into that one, wherever it was opened from", () => {
    show({ outer: true });
    openByKey("outer-opener");
    press("Escape");
    expect(id("outer-opener")).toHaveFocus();
    openByKey("opener"); // e.g. a link of the shell behind the outer dialog
    press("Escape");
    expect(id("outer-field")).toHaveFocus();
  });

  it("by pointer nothing scrolls and no ring is asked for", () => {
    show();
    id("opener").focus();
    focus.mockClear();
    fireEvent.pointerDown(id("opener"));
    fireEvent.click(id("opener"));
    fireEvent.click(id("edit-unsaved-stay"));
    expect(id("opener")).toHaveFocus();
    expect(focus.mock.calls).toEqual([
      [{ preventScroll: true, focusVisible: false }],
      [{ preventScroll: true, focusVisible: false }],
    ]);
  });
});
