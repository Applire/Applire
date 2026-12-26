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

import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import { ProfileUpdateChooser } from "../ProfileUpdateChooser";
import { importStatus } from "@/lib/test-utils/import-status";
import { withIntl } from "@/lib/test-utils/with-intl";

const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
  usePathname: () => "/profile/upload",
}));

const realFetch = global.fetch;
afterEach(() => {
  global.fetch = realFetch;
});

function mockStatus(step: "files" | null | "unreadable") {
  replace.mockReset();
  global.fetch = vi.fn((url: string) => {
    if (url.includes("/api/profile/import-status") && step !== "unreadable") {
      return Promise.resolve({ ok: true, json: async () => importStatus([], { guided_step: step }) });
    }
    return Promise.resolve({ ok: false, json: async () => ({}) });
  }) as unknown as typeof fetch;
}

describe("ProfileUpdateChooser", () => {
  it("renders both action cards with i18n labels (en)", async () => {
    mockStatus(null);
    render(withIntl(<ProfileUpdateChooser />, "en"));
    await waitFor(() => screen.getByTestId("profile-update-chooser"));
    expect(screen.getByRole("link", { name: /Upload a new CV/i })).toHaveAttribute(
      "href",
      "/profile/upload?action=upload"
    );
    expect(screen.getByRole("link", { name: /Add work experience/i })).toHaveAttribute(
      "href",
      "/profile/upload?action=add-role&source=manual"
    );
  });

  it("renders German labels under the de locale", async () => {
    mockStatus(null);
    render(withIntl(<ProfileUpdateChooser />, "de"));
    await waitFor(() => screen.getByTestId("profile-update-chooser"));
    expect(screen.getByText(/Neuen Lebenslauf hochladen/)).toBeInTheDocument();
    expect(screen.getByText(/Berufserfahrung hinzufügen/)).toBeInTheDocument();
  });

  // Hazelnut b3 A-11 — first contact through the sidebar entry.
  it("a person without a profile goes to the guided start, never 'Was hat sich geändert?'", async () => {
    mockStatus("files");
    render(withIntl(<ProfileUpdateChooser />, "de"));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
    expect(screen.queryByText(/Was hat sich geändert/)).toBeNull();
    expect(screen.queryByText(/Berufserfahrung hinzufügen/)).toBeNull();
  });

  it("while the check runs, neither frame flashes", () => {
    global.fetch = vi.fn(() => new Promise(() => {})) as unknown as typeof fetch;
    render(withIntl(<ProfileUpdateChooser />, "de"));
    expect(screen.queryByTestId("profile-update-chooser")).toBeNull();
  });

  it("an unreadable check falls back to the chooser", async () => {
    mockStatus("unreadable");
    render(withIntl(<ProfileUpdateChooser />, "de"));
    await waitFor(() => screen.getByTestId("profile-update-chooser"));
  });
});
