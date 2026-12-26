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
// F-5 — a shared posting (`?jd_text=`) with the REAL tools row: the field takes it over,
// then it leaves the address, so that nobody who signs in next in this tab finds it.

import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import DashboardPage from "../page";
import { importStatus } from "@/lib/test-utils/import-status";
import { withIntl } from "@/lib/test-utils/with-intl";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => "/dashboard",
}));
vi.mock("@/components/dashboard/ProfileStrengthCard", () => ({ ProfileStrengthCard: () => null }));

function answers(statusReadable: boolean) {
  const ok = (body: unknown) => Promise.resolve({ ok: true, status: 200, json: async () => body });
  global.fetch = vi.fn((url: string) => {
    if (url.includes("/api/applications")) return ok({ items: [] });
    if (url.includes("/api/profile/import-status") && statusReadable) return ok(importStatus());
    if (url.includes("/api/profile") && !url.includes("import-status")) return ok({ profile: {} });
    return Promise.resolve({ ok: false, status: 503, json: async () => ({}) });
  }) as unknown as typeof fetch;
}

describe("a shared posting on the dashboard (F-5)", () => {
  afterEach(() => window.history.replaceState(null, "", "/dashboard"));

  it.each([
    ["jd_text=Schreiner%20in%20Fulda", "Schreiner in Fulda"],
    ["jd_url=https%3A%2F%2Fjobs.example%2F1", "https://jobs.example/1"],
  ])("the field takes it over, and it leaves the address (%s)", async (query, value) => {
    window.history.replaceState(null, "", `/dashboard?${query}&x=1`);
    answers(true);
    render(withIntl(<DashboardPage />));
    await waitFor(() => expect(window.location.search).toBe("?x=1"));
    expect(screen.getByDisplayValue(value)).toBeInTheDocument();
  });

  it("while the status is unknown it stays in the address: the start may need it", async () => {
    window.history.replaceState(null, "", "/dashboard?jd_text=Schreiner");
    answers(false);
    render(withIntl(<DashboardPage />));
    expect(await screen.findByDisplayValue("Schreiner")).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 50));
    expect(window.location.search).toBe("?jd_text=Schreiner");
  });
});
