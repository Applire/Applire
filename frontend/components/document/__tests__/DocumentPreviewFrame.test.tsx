// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * #892 (ADR-081 amended 2026-12-25) — the preview frame: edit buttons in the app's own
 * layer, nothing of them in the document, the sandbox as strict as before. Boxes, scroll
 * and paint are the browser's: `tests/oq/document-frame.spec.ts` measures them.
 */
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { DocumentPreviewFrame } from "../DocumentPreviewFrame";
import { readEditTargets, sectionAround } from "@/lib/edit-targets";

const HTML = `<html><body><div class="page">
<p data-applire-section="introduction" data-applire-place="Profil">Intro</p>
<div data-applire-section="position::1" data-applire-place="Berufserfahrung · Hansa Fracht AG"><ul><li id="b">Umzug geleitet</li></ul></div>
<p id="free">Englisch C1</p></div></body></html>`;

let resize: Array<() => void> = [];
let width = 800;

beforeEach(() => {
  resize = [];
  width = 800;
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(cb: () => void) {
        resize.push(cb);
      }
      observe = vi.fn();
      disconnect = vi.fn();
    },
  );
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => width });
  Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => 600 });
});
afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(HTMLElement.prototype, "clientWidth");
  Reflect.deleteProperty(HTMLElement.prototype, "clientHeight");
});

/** jsdom does not lay out (or load srcdoc): give the frame a document with boxes. */
function load(html = HTML) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll<HTMLElement>("*").forEach((el, i) => {
    el.getBoundingClientRect = () => ({ left: 40, right: 640, top: i * 40, bottom: i * 40 + 36, width: 600, height: 36, x: 40, y: i * 40, toJSON: () => ({}) });
  });
  const iframe = screen.getByTestId("frame") as HTMLIFrameElement;
  Object.defineProperty(iframe, "contentDocument", { configurable: true, value: doc });
  fireEvent.load(iframe);
  act(() => resize.forEach((cb) => cb()));
  return doc;
}

const frame = (props: Partial<React.ComponentProps<typeof DocumentPreviewFrame>> = {}) =>
  withIntl(<DocumentPreviewFrame html={HTML} title="Preview" iframeTestId="frame" onEdit={vi.fn()} {...props} />);

describe("DocumentPreviewFrame", () => {
  it("one button per editable section, named by its place, opening that section", () => {
    const onEdit = vi.fn();
    render(frame({ onEdit }));
    load();
    const buttons = screen.getAllByRole("button");
    expect(buttons.map((b) => b.getAttribute("aria-label"))).toEqual(["Edit Profil", "Edit Berufserfahrung · Hansa Fracht AG"]);
    fireEvent.click(screen.getByTestId("edit-section-position::1"));
    expect(onEdit).toHaveBeenCalledExactlyOnceWith("position::1");
  });

  it("puts nothing of the buttons into the document, and keeps the sandbox without scripts", () => {
    render(frame());
    const doc = load();
    expect(doc.querySelectorAll("button, script, [onclick]")).toHaveLength(0);
    expect(screen.getByTestId("frame").getAttribute("sandbox")).toBe("allow-same-origin");
    expect(screen.getByTestId("frame").getAttribute("srcdoc")).toBe(HTML);
  });

  it("shows no buttons without an editor, or in the folded overview", () => {
    const { rerender } = render(frame({ onEdit: undefined }));
    load();
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    rerender(frame({ overview: true }));
    expect(screen.queryAllByRole("button")).toHaveLength(0);
  });

  it("keeps the text readable on a narrow window; folded, it shows the whole width", () => {
    width = 358;
    const { rerender } = render(frame());
    load();
    expect(screen.getByTestId("frame").style.transform).toBe("scale(0.72)");
    rerender(frame({ overview: true }));
    expect(screen.getByTestId("frame").style.transform).toMatch(/^scale\(0\.45/);
  });

  it("never enlarges the page beyond its own size", () => {
    width = 1400;
    render(frame());
    load();
    expect(screen.getByTestId("frame").style.transform).toBe("scale(1)");
  });

  it("a section with a column to its right takes the left margin, never the neighbour's text", () => {
    render(frame());
    const doc = load();
    const box = (sel: string, left: number, w: number) => {
      doc.querySelector<HTMLElement>(sel)!.getBoundingClientRect = () => ({ left, right: left + w, top: 100, bottom: 200, width: w, height: 100, x: left, y: 100, toJSON: () => ({}) });
    };
    box('[data-applire-section="position::1"]', 68, 320);
    box('[data-applire-section="introduction"]', 408, 320);
    fireEvent.load(screen.getByTestId("frame"));
    const job = screen.getByTestId("edit-section-position::1").style;
    expect(parseFloat(job.left) + 32).toBeLessThanOrEqual(68);
    expect(job.right).toBe("");
    expect(screen.getByTestId("edit-section-introduction").style.left).toBe("");
  });

  it("on a narrow window no two buttons lie on each other", () => {
    width = 358;
    render(frame());
    load(HTML);
    const tops = screen.getAllByRole("button").map((b) => parseFloat(b.style.top)).sort((a, b) => a - b);
    expect(tops[1] - tops[0]).toBeGreaterThanOrEqual(32);
  });
});

describe("edit targets", () => {
  it("skips sections without a box and names the section around a node", () => {
    const doc = new DOMParser().parseFromString(HTML, "text/html");
    expect(readEditTargets(doc)).toEqual([]); // jsdom: no layout, no box
    expect(sectionAround(doc.getElementById("b"))).toEqual({ sectionId: "position::1", place: "Berufserfahrung · Hansa Fracht AG" });
    expect(sectionAround(doc.getElementById("free"))).toBeNull();
    expect(sectionAround(null)).toBeNull();
  });
});
