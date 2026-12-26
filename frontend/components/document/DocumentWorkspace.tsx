// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import type { ReactNode } from "react";
import { DOCUMENT_FRAME_ID } from "@/components/document/DocumentIdentityBar";

interface DocumentWorkspaceProps {
  /** Which document tab this frame shows — names the frame for a screen reader. */
  activeDoc: "cv" | "cover-letter";
  /** The two document tabs and the language (`DocumentIdentityBar`). */
  identityBar: ReactNode;
  /** The document, or what stands in its place (no letter yet, being written, failed). */
  preview: ReactNode;
  /** The panel (`RefinementSidebar`): its tabs, the active tab, the exports. */
  panel: ReactNode;
  /** The panel is folded: the preview takes its room. */
  folded?: boolean;
  /** A view of the panel takes the whole screen on the phone. The preview stays laid
   *  out (its height is measured) and is only not shown. */
  panelFocus?: boolean;
}

/**
 * The one frame of the CV and the letter (ADR-081 cl. 1, amended 2026-12-25).
 *
 * From `md` up: the document on the left, the panel with its navy header on the
 * right. Below: one column, document tabs, preview, panel. It is ONE tree for
 * both sizes; nothing is mounted twice, so a draft exists once.
 *
 * #625 stays closed by construction: the preview's room never depends on how
 * much the panel holds. Beside it, the panel scrolls inside itself; above it on
 * the phone, the preview has a fixed share of the height. (86px = the top bar
 * and the flow layout's cancel strip, which stands above the frame below `md`.)
 */
export function DocumentWorkspace({ activeDoc, identityBar, preview, panel, folded = false, panelFocus = false }: DocumentWorkspaceProps) {
  return (
    <div
      id={DOCUMENT_FRAME_ID}
      role="tabpanel"
      aria-labelledby={`document-tab-${activeDoc}`}
      className={`grid h-[calc(100dvh-86px)] md:h-[calc(100dvh-56px)] grid-cols-[minmax(0,1fr)] bg-surface-dim md:grid-rows-[auto_minmax(0,1fr)] ${
        panelFocus
          ? "grid-rows-[0_0_minmax(0,1fr)] md:grid-cols-[minmax(0,1fr)_400px]"
          : folded
          ? "grid-rows-[auto_minmax(0,1fr)_auto] md:grid-cols-[minmax(0,1fr)_56px]"
          : "grid-rows-[auto_minmax(150px,30%)_minmax(0,1fr)] md:grid-cols-[minmax(0,1fr)_400px]"
      }`}
      data-testid="document-workspace"
    >
      <div
        className={`px-4 pt-3 pb-2 md:col-start-2 md:row-start-1 md:bg-primary md:px-4 md:py-3 ${folded ? "md:hidden" : ""} ${panelFocus ? "max-md:invisible max-md:overflow-hidden max-md:py-0" : ""}`}
        data-testid="document-frame-header"
      >
        {identityBar}
      </div>
      <div
        className={`flex min-h-0 min-w-0 flex-col px-4 md:col-start-1 md:row-start-1 md:row-span-2 md:px-6 md:py-4 ${panelFocus ? "max-md:invisible max-md:overflow-hidden" : ""}`}
        data-testid="document-preview-column"
      >
        <div className="relative flex min-h-0 flex-1 flex-col overflow-hidden">{preview}</div>
      </div>
      <div className={`flex min-h-0 min-w-0 flex-col md:col-start-2 ${folded ? "md:row-start-1 md:row-span-2" : "md:row-start-2"}`}>
        {panel}
      </div>
    </div>
  );
}
