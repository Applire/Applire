// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Pencil } from "lucide-react";
import { paginatePreview } from "@/components/document/previewPages";
import { documentHeight, readEditTargets, sectionAround, type EditTarget } from "@/lib/edit-targets";

/** A4 at 96 dpi — the width the templates lay out at. */
export const PAGE_WIDTH = 794;
/** Below this the document's text cannot be read; a narrow window pans instead of shrinking further. */
const READABLE_SCALE = 0.72;
/** One edit button, and the room it keeps to the window's edge. */
const BUTTON = 32;
const EDGE = 4;
/** A page wider than its window: the buttons stand in a strip of their own, never over text. */
const GUTTER = BUTTON + 2 * EDGE;

interface DocumentPreviewFrameProps {
  html: string;
  title: string;
  iframeTestId: string;
  /** Fires when the preview document is laid out — marks do not survive a reload (ADR-090 cl. 2). */
  onReady?: () => void;
  /** Opens the editor on a section. Absent → no edit buttons (a document that cannot be edited). */
  onEdit?: (sectionId: string) => void;
  /** The section open in the editor — its frame stays drawn. */
  activeSectionId?: string | null;
  /** Bumped when a place was marked in the document: bring it into view. */
  revealNonce?: number;
  /** The panel is folded: show the whole page width, however small, without edit buttons that would overlap. */
  overview?: boolean;
}

/**
 * The document preview of the CV and the letter (ADR-081 amended 2026-12-25).
 *
 * The iframe shows finished HTML in `sandbox="allow-same-origin"`: no script runs
 * inside, and nothing is added to it but the page bands and the marks. It is as
 * tall as its document and THIS element scrolls, so the layer with the edit
 * buttons (in the app's own DOM, reachable by mouse, keyboard and touch) moves
 * with the page. The parent reads the boxes; there is no message channel.
 */
export function DocumentPreviewFrame({
  html,
  title,
  iframeTestId,
  onReady,
  onEdit,
  activeSectionId = null,
  revealNonce,
  overview = false,
}: DocumentPreviewFrameProps) {
  const t = useTranslations("document");
  const tDelivery = useTranslations("documentReview.delivery");
  const scrollerRef = useRef<HTMLDivElement>(null);
  const iframeRef = useRef<HTMLIFrameElement>(null);
  const [box, setBox] = useState({ width: 0, height: 0 });
  const [height, setHeight] = useState(0);
  const [targets, setTargets] = useState<EditTarget[]>([]);
  const [hovered, setHovered] = useState<string | null>(null);
  const [scrollLeft, setScrollLeft] = useState(0);

  useEffect(() => {
    const el = scrollerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setBox({ width: el.clientWidth, height: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const fit = box.width > 0 ? Math.min(1, box.width / PAGE_WIDTH) : 1;
  const scale = overview ? fit : Math.max(fit, READABLE_SCALE);
  // The width of the page on screen; the page is centred while it fits.
  const pageWidth = PAGE_WIDTH * scale;
  const offset = Math.max(0, (box.width - pageWidth) / 2);

  const measure = useCallback((doc: Document) => {
    setHeight(documentHeight(doc));
    setTargets(readEditTargets(doc));
  }, []);

  // Everything read from the frame's document is undone when it is replaced.
  const release = useRef<(() => void) | null>(null);
  useEffect(() => () => release.current?.(), []);

  const handleLoad = () => {
    release.current?.();
    const doc = iframeRef.current?.contentDocument;
    if (!doc) return onReady?.();
    const run = () => {
      try {
        paginatePreview(doc, (page, total) => tDelivery("pageBand", { page, total }));
      } catch {
        // A preview aid only — never block the preview on it.
      }
      measure(doc);
      // A late image or font moves the sections: measure again.
      const root = doc.querySelector(".page") ?? doc.body;
      const ro = root && typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => measure(doc)) : null;
      if (root) ro?.observe(root);
      // Hover is a help only (the button is always there): a browser that does not
      // deliver a scriptless frame's events to the parent just shows no frame.
      const over = (e: Event) => setHovered(sectionAround(e.target as Element | null)?.sectionId ?? null);
      const out = () => setHovered(null);
      doc.addEventListener("mouseover", over);
      doc.documentElement.addEventListener("mouseleave", out);
      release.current = () => {
        ro?.disconnect();
        doc.removeEventListener("mouseover", over);
        doc.documentElement?.removeEventListener("mouseleave", out);
      };
      onReady?.();
    };
    const fonts = (doc as Document & { fonts?: FontFaceSet }).fonts;
    if (fonts?.ready) void fonts.ready.then(run, run);
    else run();
  };

  const reveal = useCallback(
    (left: number, top: number, boxHeight: number) => {
      const el = scrollerRef.current;
      if (!el) return;
      el.scrollTop = Math.max(0, top * scale - Math.max(0, (el.clientHeight - boxHeight * scale) / 2));
      el.scrollLeft = Math.max(0, left * scale - 12);
    },
    [scale],
  );

  // A marked place comes into view, here and only here (never the whole app page).
  useEffect(() => {
    if (revealNonce === undefined || !height) return;
    const mark = iframeRef.current?.contentDocument?.querySelector("mark[data-applire-current]");
    if (!mark) return;
    const r = mark.getBoundingClientRect();
    // On a narrow window the line starts at its section's edge — unless the mark's end would
    // then be cut off: then as far right as the whole mark needs, never past its start.
    const section = mark.closest("[data-applire-section]")?.getBoundingClientRect();
    const start = section ? Math.min(section.left, r.left) : r.left;
    const room = (box.width - GUTTER - 24) / scale;
    reveal(Math.max(start, Math.min(r.left, r.right - room)), r.top, r.height);
  }, [revealNonce, height, scale, box.width, reveal]);

  // So does the section the editor opened on.
  const active = targets.find((x) => x.sectionId === activeSectionId) ?? null;
  const activeTop = active?.top;
  useEffect(() => {
    if (!active) return;
    const el = scrollerRef.current;
    if (!el) return;
    const top = active.top * scale;
    const visible = top >= el.scrollTop && top + active.height * scale <= el.scrollTop + el.clientHeight;
    if (!visible) reveal(active.left, active.top, active.height);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSectionId, activeTop, scale]);

  // A narrow window opens on the text, not on the page's margin.
  const contentLeft = targets.length > 0 ? Math.min(...targets.map((x) => x.left)) : 0;
  useEffect(() => {
    const el = scrollerRef.current;
    if (el && pageWidth > box.width && el.scrollLeft === 0) el.scrollLeft = Math.max(0, contentLeft * scale - 12);
  }, [contentLeft, pageWidth, box.width, scale]);

  // One button per section: in the margin at the end of its box, or — when the page is wider
  // than its window — in the strip at the window's right edge. Never two on top of each other.
  // A section with a column to its right (two-column templates) takes the page's left margin.
  const panned = !overview && pageWidth > box.width;
  const strip = scrollLeft + box.width - GUTTER;
  const contentRight = Math.max(0, ...targets.map((x) => x.left + x.width));
  const onLeft = (x: EditTarget) =>
    !panned && (contentRight - x.left - x.width) * scale > BUTTON && x.left * scale >= BUTTON + 2 * EDGE;
  const buttons = targets
    .map((x) => ({
      target: x,
      left: onLeft(x),
      right: onLeft(x) ? x.left * scale - EDGE : panned ? strip + EDGE + BUTTON : Math.min(pageWidth - EDGE, (x.left + x.width) * scale + EDGE + BUTTON),
      top: panned ? x.top * scale : Math.max(x.top * scale - 4, (x.top + x.height) * scale - BUTTON),
    }))
    .sort((a, b) => a.top - b.top);
  buttons.forEach((b, i) => {
    const above = buttons.slice(0, i).filter((o) => Math.abs(o.right - b.right) < BUTTON);
    for (const o of above) b.top = Math.max(b.top, o.top + BUTTON + 2);
  });

  return (
    <div
      ref={scrollerRef}
      className="absolute inset-0 overflow-auto"
      data-testid="document-preview-scroller"
      onScroll={(e) => setScrollLeft(e.currentTarget.scrollLeft)}
    >
      <div
        className="relative"
        style={{ width: Math.max(pageWidth + (panned ? GUTTER : 0), 1), height: height > 0 ? height * scale : "100%", marginLeft: offset }}
      >
        <iframe
          ref={iframeRef}
          srcDoc={html}
          sandbox="allow-same-origin"
          title={title}
          data-testid={iframeTestId}
          onLoad={handleLoad}
          className="block border-0 bg-white"
          style={{
            width: PAGE_WIDTH,
            height: height > 0 ? height : box.height > 0 ? box.height / scale : "100%",
            transform: `scale(${scale})`,
            transformOrigin: "top left",
          }}
        />
        {onEdit && !overview && (
          <div className="pointer-events-none absolute inset-0" data-testid="document-edit-layer">
            {panned && (
              <div
                aria-hidden="true"
                className="absolute inset-y-0 border-l border-outline-variant bg-surface-dim"
                style={{ left: strip, width: GUTTER }}
              />
            )}
            {buttons.map(({ target: x, left, right, top }) => {
              const isActive = x.sectionId === activeSectionId;
              const shown = isActive || hovered === x.sectionId;
              // In the strip the label has no room without covering text; the name stays for assistive tech.
              const label = panned ? "" : "group-hover:inline group-has-[:focus-visible]:inline";
              const pill = panned ? "" : "group-hover:px-3.5 group-has-[:focus-visible]:px-3.5";
              const wide = !panned && hovered === x.sectionId && !isActive;
              const filled = wide || (panned && isActive);
              return (
                <div key={x.sectionId} className="group" data-testid={`edit-target-${x.sectionId}`}>
                  <div
                    aria-hidden="true"
                    className={`absolute rounded-lg border-2 border-teal bg-teal/5 transition-opacity group-has-[:focus-visible]:opacity-100 group-hover:opacity-100 ${
                      shown ? "opacity-100" : "opacity-0"
                    }`}
                    style={{
                      left: left ? right - BUTTON - 6 : x.left * scale - 6,
                      top: x.top * scale - 4,
                      width: left ? (x.left + x.width) * scale + 12 - (right - BUTTON) : panned ? x.width * scale + 12 : Math.max(x.width * scale + 12, right + 6 - (x.left * scale - 6)),
                      height: x.height * scale + 8,
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => onEdit(x.sectionId)}
                    aria-label={x.place ? t("editPlace", { place: x.place }) : t("editSection")}
                    data-testid={`edit-section-${x.sectionId}`}
                    data-edit-section={x.sectionId}
                    data-active={isActive ? "true" : "false"}
                    className={`pointer-events-auto absolute flex h-8 min-w-8 items-center justify-center gap-1.5 whitespace-nowrap rounded-full border border-teal text-[13px] font-semibold shadow-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary group-hover:bg-teal group-hover:text-white group-has-[:focus-visible]:bg-teal group-has-[:focus-visible]:text-white ${pill} ${
                      filled ? `bg-teal text-white ${wide ? "px-3.5" : ""}` : "bg-surface-bright text-teal"
                    }`}
                    style={{
                      // Anchored at the margin so the label grows into the section.
                      ...(left ? { left: right - BUTTON } : { right: Math.max(0, pageWidth + (panned ? GUTTER : 0) - right) }),
                      top,
                    }}
                  >
                    <Pencil className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span className={`${label} ${wide ? "inline" : "hidden"}`}>
                      {t("tabEdit")}
                    </span>
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
