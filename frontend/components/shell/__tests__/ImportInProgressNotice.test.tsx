// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, render, screen, fireEvent } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { describe, expect, it } from "vitest";

import de from "../../../messages/de.json";
import { ImportInProgressNotice } from "../ImportInProgressNotice";

describe("ImportInProgressNotice (TF-5)", () => {
  it("opens on the import-in-progress event, says the change was not saved, and closes", () => {
    render(
      <NextIntlClientProvider locale="de" messages={de}>
        <ImportInProgressNotice />
      </NextIntlClientProvider>,
    );
    expect(screen.queryByTestId("import-in-progress-dialog")).toBeNull();
    act(() => {
      window.dispatchEvent(new CustomEvent("applire:import-in-progress"));
    });
    const dialog = screen.getByTestId("import-in-progress-dialog");
    expect(dialog.textContent).toContain(de.importGuard.body);
    fireEvent.click(screen.getByTestId("import-in-progress-dialog-close"));
    expect(screen.queryByTestId("import-in-progress-dialog")).toBeNull();
  });
});
