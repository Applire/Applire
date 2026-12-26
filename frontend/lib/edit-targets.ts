// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * #892 (ADR-081 amended 2026-12-25) — the editable sections of a document
 * preview, read from the preview's own document.
 *
 * The backend marks them (`data-applire-section`, only on
 * `GET …/html?edit_targets=true`); this module reads where they are. It never
 * writes into the document: the edit buttons live in the app's layer above the
 * iframe, so nothing of them can reach a PDF, a Word file or the ATS text.
 */

export const SECTION_ATTR = "data-applire-section";
const PLACE_ATTR = "data-applire-place";

export interface EditTarget {
  sectionId: string;
  /** The place in the document's words ("Berufserfahrung · Hansa Fracht AG"); "" on the letter. */
  place: string;
  /** The section's box in the preview document's own px (unscaled). */
  left: number;
  top: number;
  width: number;
  height: number;
}

/** Every marked section with a visible box, in document order. */
export function readEditTargets(doc: Document): EditTarget[] {
  const win = doc.defaultView;
  const out: EditTarget[] = [];
  doc.querySelectorAll<HTMLElement>(`[${SECTION_ATTR}]`).forEach((el) => {
    const r = el.getBoundingClientRect();
    const sectionId = el.getAttribute(SECTION_ATTR);
    if (!sectionId || r.width <= 0 || r.height <= 0) return;
    out.push({
      sectionId,
      place: el.getAttribute(PLACE_ATTR) ?? "",
      left: r.left + (win?.scrollX ?? 0),
      top: r.top + (win?.scrollY ?? 0),
      width: r.width,
      height: r.height,
    });
  });
  return out;
}

/** The marked section a node of the preview sits in, or `null` (header, languages, a CV without sections). */
export function sectionAround(node: Element | null): { sectionId: string; place: string } | null {
  const el = node?.closest?.(`[${SECTION_ATTR}]`);
  if (!el) return null;
  return { sectionId: el.getAttribute(SECTION_ATTR) ?? "", place: el.getAttribute(PLACE_ATTR) ?? "" };
}

/** The document's full height in its own px: the page sheet's end, else the scroll height. */
export function documentHeight(doc: Document): number {
  const page = doc.querySelector<HTMLElement>(".page");
  const end = page ? page.getBoundingClientRect().bottom + (doc.defaultView?.scrollY ?? 0) : 0;
  return Math.ceil(end > 0 ? end : (doc.documentElement?.scrollHeight ?? 0));
}
