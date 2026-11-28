// Copyright (C) 2026 Tobias Rosenbaum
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

/** #856 (M-5a) — the chip's copy and state, and the receipt for each outcome. */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { NoFigureChip, NoFigureReceiptLine } from "../NoFigureSwitch";
import { withIntl } from "@/lib/test-utils/with-intl";

describe("NoFigureChip", () => {
  it.each([
    ["de", "Dazu habe ich keine Kennzahl"],
    ["en", "I have no figure for this"],
  ] as const)("%s copy, aria-pressed follows the prop and a click toggles", (locale, copy) => {
    const onToggle = vi.fn();
    const { rerender } = render(withIntl(<NoFigureChip pressed={false} onToggle={onToggle} />, locale));
    const chip = screen.getByTestId("no-figure-chip");
    expect(chip).toHaveTextContent(copy);
    expect(chip).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(chip);
    expect(onToggle).toHaveBeenCalledTimes(1);
    rerender(withIntl(<NoFigureChip pressed onToggle={onToggle} />, locale));
    expect(screen.getByTestId("no-figure-chip")).toHaveAttribute("aria-pressed", "true");
  });
});

describe("NoFigureReceiptLine", () => {
  it.each([
    ["en", true, "Noted: no figure for this work."],
    ["de", true, "Notiert: für diese Tätigkeit keine Kennzahl."],
    ["en", false, "Not noted: the answer names no work from your profile."],
    ["de", false, "Nicht notiert: Die Antwort nennt keine Tätigkeit aus deinem Profil."],
  ] as const)("%s recorded=%s", (locale, recorded, copy) => {
    render(
      withIntl(
        <NoFigureReceiptLine
          receipt={{ recorded, works: recorded ? ["Acme"] : [], reason: recorded ? null : "no_work_in_answer" }}
        />,
        locale,
      ),
    );
    expect(screen.getByTestId("no-figure-receipt")).toHaveTextContent(copy);
  });

  it.each([
    ["en", "Not noted: your answer itself gives a figure."],
    ["de", "Nicht notiert: Deine Antwort nennt selbst eine Zahl."],
  ] as const)("%s: a figure in the answer is said as such (MD-GB11)", (locale, copy) => {
    render(
      withIntl(<NoFigureReceiptLine receipt={{ recorded: false, works: [], reason: "figure_in_answer" }} />, locale),
    );
    expect(screen.getByTestId("no-figure-receipt")).toHaveTextContent(copy);
  });

  it("renders nothing when the switch put held lines to the person (the question follows)", () => {
    render(withIntl(<NoFigureReceiptLine receipt={{ recorded: false, works: [], reason: "asked" }} />));
    expect(screen.queryByTestId("no-figure-receipt")).toBeNull();
  });

  it("renders nothing without a receipt", () => {
    render(withIntl(<NoFigureReceiptLine receipt={null} />));
    expect(screen.queryByTestId("no-figure-receipt")).toBeNull();
  });
});
