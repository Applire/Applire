"use client";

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

import { useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { PanelRightClose, PanelRightOpen } from "lucide-react";

export interface SidebarTab {
  id: string;
  label: string;
  body: ReactNode;
  /** Small icon shown on the collapsed rail. */
  icon?: ReactNode;
  /**
   * E058/US301 (ADR-081 cl. 6): a count badge that stays visible on the tab
   * strip AND on the collapsed rail. The review tab uses it to carry group 1's
   * count, so collapsing the panel cannot hide the one send-blocking number.
   */
  badge?: ReactNode;
}

interface RefinementSidebarProps {
  tabs: SidebarTab[];
  collapsed: boolean;
  onToggleCollapse: () => void;
  initialTabId?: string;
  /** ADR-081 cl. 1: the exports, pinned to the panel's bottom in EVERY tab. */
  pinnedFooter?: ReactNode;
  /**
   * #667 (ADR-081 cl. 3, amended 2026-09-11): optional CONTROLLED mode for the
   * tab strip. The panel stays uncontrolled when these are omitted — every
   * existing caller and test is unchanged — but a page that needs to move the
   * user between tabs programmatically (the review surface's section-editor
   * handle lands the user on *Bearbeiten*) owns the state instead.
   *
   * Controlled rather than a one-shot `requestTabId`: the user can still click
   * a tab afterwards, and a page that both reads and writes the active tab has
   * no way to observe a click through a write-only prop.
   */
  activeTabId?: string;
  /** On the phone a view of the panel takes the whole screen: no tab strip, and its
   *  own button in place of the exports (mock "Zertifikate-Handy"). */
  panelFocus?: boolean;
  focusFooter?: ReactNode;
  onTabChange?: (tabId: string) => void;
}

/**
 * The panel of the document frame (ADR-081 cl. 1): the tab strip (Prüfung /
 * Bearbeiten / Aktionen), the active tab, the pinned exports, and the fold icon.
 * The same tree on every size: beside the document from `md` up, below it on the
 * phone. Folded it is a rail beside the document, or just the tab strip below it.
 */
export function RefinementSidebar({
  tabs,
  collapsed,
  onToggleCollapse,
  initialTabId,
  pinnedFooter,
  activeTabId,
  onTabChange,
  panelFocus = false,
  focusFooter,
}: RefinementSidebarProps) {
  const t = useTranslations("document");
  const [internalId, setInternalId] = useState<string>(initialTabId ?? tabs[0]?.id ?? "");
  // #667: controlled when the caller supplies `activeTabId`, otherwise the
  // pre-existing internal state. Both paths notify `onTabChange` so a caller
  // can observe a click without taking ownership of the state.
  const activeId = activeTabId ?? internalId;
  const setActiveId = (tabId: string) => {
    if (activeTabId === undefined) setInternalId(tabId);
    onTabChange?.(tabId);
  };
  const active = tabs.find((tab) => tab.id === activeId) ?? tabs[0];

  const open = (tabId: string) => {
    setActiveId(tabId);
    if (collapsed) onToggleCollapse();
  };

  return (
    <aside
      className={`flex min-h-0 w-full flex-1 flex-col border-outline-variant bg-surface-dim md:border-l md:bg-surface-bright ${
        collapsed ? "md:items-center md:py-2" : ""
      }`}
      data-testid="refinement-sidebar"
      data-collapsed={collapsed ? "true" : "false"}
    >
      <div
        className={`flex shrink-0 items-stretch border-b border-outline-variant ${panelFocus ? "max-md:hidden" : ""} ${
          collapsed ? "border-t md:flex-col-reverse md:items-center md:justify-end md:gap-2 md:border-0" : ""
        }`}
      >
        <div
          className={`flex flex-1 items-stretch ${collapsed ? "md:flex-none md:flex-col md:gap-2" : ""}`}
          role="tablist"
          aria-label={t("panelTabs")}
          onKeyDown={(e) => {
            const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
            if (!step) return;
            const list = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]'));
            const at = list.indexOf(document.activeElement as HTMLElement);
            if (at < 0) return;
            e.preventDefault();
            list.at((at + step) % list.length)?.focus();
          }}
        >
          {tabs.map((tab) => {
            const isActive = active?.id === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => open(tab.id)}
                role="tab"
                aria-selected={isActive && !collapsed}
                tabIndex={isActive ? 0 : -1}
                title={collapsed ? tab.label : undefined}
                className={`relative flex min-h-11 flex-1 items-center justify-center gap-1.5 px-2 text-[13px] font-semibold transition-colors ${
                  collapsed ? "md:min-h-9 md:w-9 md:flex-none md:rounded" : "border-b-2"
                } ${
                  isActive && !collapsed
                    ? "border-primary text-primary"
                    : "border-transparent text-on-surface-variant hover:text-on-surface"
                }`}
                data-testid={`sidebar-tab-${tab.id}`}
              >
                {tab.icon && collapsed && <span className="hidden md:inline">{tab.icon}</span>}
                <span className={collapsed ? "md:sr-only" : undefined}>{tab.label}</span>
                {/* ADR-081 cl. 6: folding the panel never hides the count. */}
                {tab.badge && <span className={collapsed ? "md:absolute md:-right-1 md:-top-1" : undefined}>{tab.badge}</span>}
              </button>
            );
          })}
        </div>
        <button
          type="button"
          onClick={onToggleCollapse}
          className="flex min-h-11 min-w-11 shrink-0 items-center justify-center text-on-surface-variant hover:text-on-surface"
          title={collapsed ? t("panelExpand") : t("panelCollapse")}
          aria-label={collapsed ? t("panelExpand") : t("panelCollapse")}
          aria-expanded={!collapsed}
          data-testid={collapsed ? "sidebar-expand-btn" : "sidebar-collapse-btn"}
        >
          {collapsed ? (
            <PanelRightOpen className="h-4 w-4 -rotate-90 md:rotate-0" aria-hidden="true" />
          ) : (
            <PanelRightClose className="h-4 w-4 rotate-90 md:rotate-0" aria-hidden="true" />
          )}
        </button>
      </div>

      {/* Folded it stays mounted: an unsaved draft survives folding the panel. */}
      <div className={collapsed ? "hidden" : "min-h-0 flex-1 overflow-y-auto"} role="tabpanel" data-testid="sidebar-body">
        {active?.body}
      </div>

      {/* The exports, in every tab (ADR-081 cl. 1). ADR-040 cl. 4's pre-download
          notice still stands between these and any file. */}
      {pinnedFooter && (
        <div
          className={`shrink-0 border-t border-outline-variant bg-surface-dim px-4 pt-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] md:bg-surface-bright ${
            collapsed ? "md:hidden" : ""
          }`}
          data-testid="sidebar-pinned-footer"
        >
          {panelFocus && focusFooter ? (
            <>
              <div className="md:hidden">{focusFooter}</div>
              <div className="hidden md:block">{pinnedFooter}</div>
            </>
          ) : (
            pinnedFooter
          )}
        </div>
      )}
    </aside>
  );
}
