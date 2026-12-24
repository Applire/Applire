// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/** TF-9 — the position line's and the receipt's copy, DE and EN, from the real catalogs. */
import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { PositionLine, SavedToLine } from "../PositionLine";
import { withIntl } from "@/lib/test-utils/with-intl";

const W1 = { entry_id: "w1", role: "Controllerin", company: "Kanzlei Rhein", start_date: "2019-01", end_date: "2022-06" };
const W2 = { entry_id: "w2", role: "Teamleiterin", company: "Stadtwerke Beispiel", start_date: "2022-07", is_current: true };

describe("PositionLine", () => {
  it.each([
    ["de", "Zu deiner Stelle: Controllerin bei Kanzlei Rhein (Jan. 2019 → Juni 2022)"],
    ["en", "About your position: Controllerin at Kanzlei Rhein (Jan 2019 → Jun 2022)"],
  ] as const)("[%s] role, company and period", (locale, text) => {
    render(withIntl(<PositionLine position={W1} />, locale));
    expect(screen.getByTestId("question-position")).toHaveTextContent(text);
  });

  it("a current position reads the present label; a missing role leaves the company alone", () => {
    render(withIntl(<PositionLine position={W2} />, "de"));
    expect(screen.getByTestId("question-position")).toHaveTextContent("Teamleiterin bei Stadtwerke Beispiel (Juli 2022 → heute)");
  });

  it("company only, no dates", () => {
    render(withIntl(<PositionLine position={{ company: "Weberit" }} />, "en"));
    expect(screen.getByTestId("question-position")).toHaveTextContent("About your position: Weberit");
  });

  it("renders nothing without a role or a company", () => {
    const { container } = render(withIntl(<PositionLine position={{ entry_id: "w1" }} />, "de"));
    expect(container.textContent).toBe("");
  });
});

describe("SavedToLine", () => {
  it.each([
    ["de", "Gespeichert unter: Controllerin bei Kanzlei Rhein (Jan. 2019 → Juni 2022); Teamleiterin bei Stadtwerke Beispiel (Juli 2022 → heute)"],
    ["en", "Saved to: Controllerin at Kanzlei Rhein (Jan 2019 → Jun 2022); Teamleiterin at Stadtwerke Beispiel (Jul 2022 → present)"],
  ] as const)("[%s] names every position the answer was saved to", (locale, text) => {
    render(withIntl(<SavedToLine positions={[W1, W2]} />, locale));
    expect(screen.getByTestId("answer-saved-to")).toHaveTextContent(text);
  });

  it("renders nothing for an empty list", () => {
    const { container } = render(withIntl(<SavedToLine positions={[]} />, "de"));
    expect(container.textContent).toBe("");
  });
});
