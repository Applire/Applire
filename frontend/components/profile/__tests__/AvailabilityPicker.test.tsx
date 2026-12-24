// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it } from "vitest";

import { AvailabilityPicker } from "../AvailabilityPicker";
import de from "@/messages/de.json";

function Harness({ initial = "" }: { initial?: string }) {
  const [value, setValue] = useState(initial);
  return (
    <NextIntlClientProvider locale="de" messages={de}>
      <AvailabilityPicker value={value} onChange={setValue} />
      <output data-testid="value">{value}</output>
    </NextIntlClientProvider>
  );
}
const type = (text: string) =>
  fireEvent.change(screen.getByTestId("availability-picker-input"), { target: { value: text } });

describe("AvailabilityPicker", () => {
  it("keeps the text field while the typed text passes through a preset", () => {
    render(<Harness />);
    fireEvent.click(screen.getByTestId("availability-picker-other"));
    type("3 Monate");
    expect(screen.getByTestId("availability-picker-input")).toHaveValue("3 Monate");
    expect(screen.getByTestId("availability-picker-other")).toHaveAttribute("aria-checked", "true");
    expect(screen.getByTestId("availability-picker-months3")).toHaveAttribute("aria-checked", "false");
    type("3 Monate zum 15.");
    expect(screen.getByTestId("value")).toHaveTextContent("3 Monate zum 15.");
  });

  it("a preset chip closes the text field and sets its label", () => {
    render(<Harness initial="ab 1. März" />);
    expect(screen.getByTestId("availability-picker-input")).toHaveValue("ab 1. März");
    fireEvent.click(screen.getByTestId("availability-picker-months3"));
    expect(screen.queryByTestId("availability-picker-input")).toBeNull();
    expect(screen.getByTestId("value")).toHaveTextContent("3 Monate");
  });

  it("a stored preset shows its chip and no text field", () => {
    render(<Harness initial="3 Monate zum Quartalsende" />);
    expect(screen.getByTestId("availability-picker-months3Quarter")).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByTestId("availability-picker-input")).toBeNull();
  });
});
