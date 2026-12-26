// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useState } from "react";

interface PanelState {
  open: boolean;
  tab: string;
}

// Per application flow, for this visit: CV and letter are tabs of one frame, so the
// panel keeps its tab and its folded state across them (ADR-081 amended 2026-12-25).
const remembered = new Map<string, PanelState>();
const FRESH: PanelState = { open: true, tab: "review" };

export function useDocumentPanel(flowId: string) {
  const [state, setState] = useState<PanelState>(() => remembered.get(flowId) ?? FRESH);
  const update = useCallback(
    (patch: Partial<PanelState>) =>
      setState((prev) => {
        const next = { ...prev, ...patch };
        remembered.set(flowId, next);
        return next;
      }),
    [flowId],
  );
  return {
    panelOpen: state.open,
    setPanelOpen: useCallback((open: boolean) => update({ open }), [update]),
    activeTab: state.tab,
    setActiveTab: useCallback((tab: string) => update({ tab }), [update]),
  };
}

/** Tests only: a fresh visit. */
export function forgetDocumentPanels(): void {
  remembered.clear();
}
