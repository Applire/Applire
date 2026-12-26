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

import { render, screen, fireEvent } from "@testing-library/react";
import { vi, describe, it, expect, afterEach } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { RefinementSidebar } from "../RefinementSidebar";

const TABS = [
  { id: "content", label: "Inhalt", body: <div data-testid="body-content">C</div> },
  { id: "design", label: "Design", body: <div data-testid="body-design">D</div> },
  { id: "actions", label: "Aktionen", body: <div data-testid="body-actions">A</div> },
];

const BASE = {
  tabs: TABS,
  collapsed: false,
  onToggleCollapse: vi.fn(),
};

describe("RefinementSidebar", () => {
  afterEach(() => vi.clearAllMocks());

  it("the collapse control is a labelled panel button beside the tabs, not a tab (#789)", () => {
    render(withIntl(<RefinementSidebar {...BASE} />));
    const collapse = screen.getByTestId("sidebar-collapse-btn");
    expect(collapse).toHaveAccessibleName("Collapse panel");
    expect(collapse.getAttribute("role")).toBeNull();
    expect(collapse.getAttribute("aria-expanded")).toBe("true");
    expect(screen.getByRole("tablist").contains(collapse)).toBe(false);
  });

  it("the arrows move between the panel tabs (one tab stop)", () => {
    render(withIntl(<RefinementSidebar {...BASE} />));
    const [a, b, c] = ["content", "design", "actions"].map((x) => screen.getByTestId(`sidebar-tab-${x}`));
    expect([a.tabIndex, b.tabIndex, c.tabIndex]).toEqual([0, -1, -1]);
    a.focus();
    fireEvent.keyDown(a, { key: "ArrowLeft" });
    expect(document.activeElement).toBe(c);
    fireEvent.keyDown(c, { key: "ArrowRight" });
    expect(document.activeElement).toBe(a);
  });

  it("does NOT show any premium / pro-tier framing (E038 decision)", () => {
    render(withIntl(<RefinementSidebar {...BASE} />));
    expect(screen.queryByText(/premium|pro zugang|pro tip/i)).toBeNull();
  });

  it("renders all tab labels and shows the first tab body by default", () => {
    render(withIntl(<RefinementSidebar {...BASE} />));
    expect(screen.getByTestId("sidebar-tab-content")).toBeTruthy();
    expect(screen.getByTestId("sidebar-tab-design")).toBeTruthy();
    expect(screen.getByTestId("sidebar-tab-actions")).toBeTruthy();
    expect(screen.getByTestId("body-content")).toBeTruthy();
    expect(screen.queryByTestId("body-design")).toBeNull();
  });

  it("switches the active body when a tab is clicked", () => {
    render(withIntl(<RefinementSidebar {...BASE} />));
    fireEvent.click(screen.getByTestId("sidebar-tab-design"));
    expect(screen.getByTestId("body-design")).toBeTruthy();
    expect(screen.queryByTestId("body-content")).toBeNull();
  });

  it("folded: an expand control, the body out of sight but still mounted (an unsaved text survives)", () => {
    const tabs = [{ ...TABS[0], body: <input data-testid="body-content" defaultValue="" /> }, ...TABS.slice(1)];
    const { rerender } = render(withIntl(<RefinementSidebar {...BASE} tabs={tabs} />));
    const input = screen.getByTestId("body-content") as HTMLInputElement;
    input.value = "mein Satz";
    rerender(withIntl(<RefinementSidebar {...BASE} tabs={tabs} collapsed />));
    expect(screen.getByTestId("sidebar-expand-btn")).toHaveAccessibleName("Expand panel");
    expect(screen.getByTestId("sidebar-body").className.split(" ")).toContain("hidden");
    rerender(withIntl(<RefinementSidebar {...BASE} tabs={tabs} />));
    expect((screen.getByTestId("body-content") as HTMLInputElement).value).toBe("mein Satz");
  });

  it("folded: a tab opens the panel on that tab", () => {
    render(withIntl(<RefinementSidebar {...BASE} collapsed />));
    fireEvent.click(screen.getByTestId("sidebar-tab-actions"));
    expect(BASE.onToggleCollapse).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId("body-actions")).toBeTruthy();
  });

  // E058/US299 (ADR-081 cl. 1): the dissolved DocumentTopBar's two halves.
  describe("the panel is the ONE document-scope chrome region", () => {
    it("pins the export footer in EVERY tab", () => {
      render(withIntl(<RefinementSidebar {...BASE} pinnedFooter={<div data-testid="slot-exports">exports</div>} />));
      expect(screen.getByTestId("sidebar-pinned-footer")).toBeTruthy();
      fireEvent.click(screen.getByTestId("sidebar-tab-actions"));
      expect(screen.getByTestId("slot-exports")).toBeTruthy();
    });

    it("renders no pinned footer region when no exports are supplied", () => {
      render(withIntl(<RefinementSidebar {...BASE} />));
      expect(screen.queryByTestId("sidebar-pinned-footer")).toBeNull();
    });

    // ADR-081 cl. 6, carried onto the collapse: collapsing the panel must not
    // hide a non-zero count.
    it("carries a tab badge onto the tab strip AND onto the collapsed rail", () => {
      const tabs = [
        { ...TABS[0], badge: <span data-testid="badge-count">3</span> },
        ...TABS.slice(1),
      ];
      const { unmount } = render(withIntl(<RefinementSidebar {...BASE} tabs={tabs} />));
      expect(screen.getByTestId("badge-count")).toBeTruthy();
      unmount();

      render(withIntl(<RefinementSidebar {...BASE} tabs={tabs} collapsed />));
      expect(screen.getByTestId("badge-count")).toBeTruthy();
    });
  });

  // #667 (ADR-081 cl. 3, amended 2026-09-11): the review surface's fourth
  // handle moves the user to *Bearbeiten*, so the page has to be able to own
  // the active tab. The uncontrolled form stays the default — every existing
  // caller and every test above is unchanged.
  describe("controlled tab mode (#667)", () => {
    it("shows the caller's tab and does NOT move on its own when clicked", () => {
      const onTabChange = vi.fn();
      render(
        withIntl(
          <RefinementSidebar {...BASE} activeTabId="design" onTabChange={onTabChange} />,
        ),
      );
      expect(screen.getByTestId("body-design")).toBeTruthy();
      fireEvent.click(screen.getByTestId("sidebar-tab-actions"));
      // The CALLER decides; the panel only reports. Moving itself as well would
      // make the two sources of truth disagree for one render.
      expect(onTabChange).toHaveBeenCalledWith("actions");
      expect(screen.getByTestId("body-design")).toBeTruthy();
    });

    it("follows the caller when the controlled value changes", () => {
      const { rerender } = render(withIntl(<RefinementSidebar {...BASE} activeTabId="content" />));
      expect(screen.getByTestId("body-content")).toBeTruthy();
      rerender(withIntl(<RefinementSidebar {...BASE} activeTabId="actions" />));
      expect(screen.getByTestId("body-actions")).toBeTruthy();
    });

    it("stays uncontrolled — and still reports — when no activeTabId is given", () => {
      const onTabChange = vi.fn();
      render(withIntl(<RefinementSidebar {...BASE} onTabChange={onTabChange} />));
      fireEvent.click(screen.getByTestId("sidebar-tab-design"));
      expect(screen.getByTestId("body-design")).toBeTruthy();
      expect(onTabChange).toHaveBeenCalledWith("design");
    });
  });
});
