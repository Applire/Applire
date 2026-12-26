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

// US224 — mobile dashboard: the applications card grid (grid-cols-2) must
// stack to a single column below md. The Quick Tailor / Profile Strength row
// above it already stacks (US223, a1a6b83) — this covers the remaining grid.

import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import DashboardPage from "../page";
import { importFile, importStatus } from "@/lib/test-utils/import-status";
import { withIntl } from "@/lib/test-utils/with-intl";
import { setStorageUserId } from "@/lib/auth/storage";
import { rememberLater } from "@/lib/guided-start";
import type { ImportStatus } from "@/lib/import-status";

const replace = vi.fn();
const push = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  usePathname: () => "/dashboard",
}));

vi.mock("@/components/dashboard/QuickTailorWidget", () => ({
  QuickTailorWidget: () => null,
}));
vi.mock("@/components/dashboard/ProfileStrengthCard", () => ({
  ProfileStrengthCard: () => null,
}));

const APPLICATIONS = [
  {
    id: "app-1",
    role_title: "Senior QA Manager",
    company_name: "DataCraft GmbH",
    workflow_status: "analyzing",
    user_status: "tracking",
    flow_session_id: "flow-1",
    updated_at: "2026-07-14T09:00:00Z",
  },
  {
    id: "app-2",
    role_title: "Platform Engineer",
    company_name: "Example AG",
    workflow_status: "completed",
    user_status: "tracking",
    flow_session_id: "flow-2",
    updated_at: "2026-07-13T09:00:00Z",
  },
];

function mockFetchOnce() {
  global.fetch = vi.fn((url: string) => {
    if (url.includes("/api/applications")) {
      return Promise.resolve({ ok: true, json: async () => ({ items: APPLICATIONS }) });
    }
    if (url.includes("/api/profile/import-status")) {
      return Promise.resolve({ ok: true, json: async () => importStatus() });
    }
    if (url.includes("/api/profile")) {
      return Promise.resolve({ ok: true, json: async () => ({ profile: {} }) });
    }
    return Promise.resolve({ ok: false, json: async () => ({}) });
  }) as unknown as typeof fetch;
}

describe("DashboardPage (US224 mobile grid)", () => {
  it("stacks the applications grid to one column below md, two at md and up", async () => {
    mockFetchOnce();
    render(withIntl(<DashboardPage />));
    await waitFor(() => screen.getByTestId("applications-grid"));
    const grid = screen.getByTestId("applications-grid");
    expect(grid.className).toContain("grid-cols-1");
    expect(grid.className).toContain("md:grid-cols-2");
  });
});

// Hazelnut b3 #789 — first contact on the dashboard.
function mockProfile(opts: { status?: ImportStatus | "unreadable"; name?: string; applications?: unknown[] }) {
  replace.mockReset();
  sessionStorage.clear();
  global.fetch = vi.fn((url: string) => {
    if (url.includes("/api/applications")) {
      return Promise.resolve({ ok: true, json: async () => ({ items: opts.applications ?? APPLICATIONS }) });
    }
    if (url.includes("/api/profile/import-status")) {
      return opts.status === "unreadable"
        ? Promise.resolve({ ok: false, status: 503, json: async () => ({}) })
        : Promise.resolve({ ok: true, json: async () => opts.status ?? importStatus() });
    }
    if (url.includes("/api/profile")) {
      return Promise.resolve({ ok: true, json: async () => ({ profile: { personal_info: { name: opts.name ?? null } } }) });
    }
    return Promise.resolve({ ok: false, json: async () => ({}) });
  }) as unknown as typeof fetch;
}

describe("DashboardPage and the guided start (#887)", () => {
  it("a new person goes to the first screen", async () => {
    mockProfile({ status: importStatus([], { guided_step: "files" }), applications: [] });
    render(withIntl(<DashboardPage />));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/"));
    expect(screen.queryByTestId("dashboard-tools-row")).toBeNull();
  });

  it.each(["files", "job"] as const)("a shared posting goes along to the start (step %s)", async (guided_step) => {
    window.history.replaceState(null, "", "/dashboard?jd_url=https%3A%2F%2Fjobs.example%2F1");
    mockProfile({ status: importStatus([], { guided_step }), applications: [] });
    setStorageUserId("u1");
    rememberLater();
    render(withIntl(<DashboardPage />));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/?jd_url=https%3A%2F%2Fjobs.example%2F1"));
    window.history.replaceState(null, "", "/dashboard");
  });

  it("having left it, they see how it goes on instead", async () => {
    mockProfile({ status: importStatus([], { guided_step: "files" }), applications: [] });
    setStorageUserId("u1");
    rememberLater();
    render(withIntl(<DashboardPage />));
    expect(await screen.findByTestId("next-step-card")).toBeInTheDocument();
    expect(screen.getByTestId("next-step-action")).toHaveAttribute("href", "/");
    expect(replace).not.toHaveBeenCalled();
  });

  it("with files uploaded: the next step first, then the import card, no tools", async () => {
    mockProfile({ status: importStatus([importFile("read"), importFile("reading")], { guided_step: "job" }), applications: [] });
    render(withIntl(<DashboardPage />));
    const next = await screen.findByTestId("next-step-card");
    const card = screen.getByTestId("import-card");
    expect(next.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByTestId("dashboard-tools-row")).toBeNull();
    expect(replace).not.toHaveBeenCalled();
  });

  it("a person with a profile sees nothing of it", async () => {
    mockProfile({});
    render(withIntl(<DashboardPage />));
    await waitFor(() => screen.getByTestId("applications-grid"));
    expect(screen.queryByTestId("dashboard-guided")).toBeNull();
    expect(screen.getByTestId("dashboard-tools-row")).toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
  });

  it("an unreadable state keeps the dashboard (an outage is not a fresh start)", async () => {
    mockProfile({ status: "unreadable" });
    render(withIntl(<DashboardPage />));
    await waitFor(() => screen.getByTestId("applications-grid"));
    expect(replace).not.toHaveBeenCalled();
  });
});

describe("DashboardPage (#789 first contact)", () => {
  it("greets an all-caps CV name in display casing", async () => {
    mockProfile({ name: "MARCUS WEBER" });
    render(withIntl(<DashboardPage />));
    const greeting = () => screen.getAllByRole("heading", { level: 1 }).map((h) => h.textContent).join(" | ");
    await waitFor(() => expect(greeting()).toContain("Marcus"));
    expect(greeting()).not.toContain("MARCUS");
  });

  it("below md the applications come before the tools row", async () => {
    mockProfile({});
    render(withIntl(<DashboardPage />));
    await waitFor(() => screen.getByTestId("applications-grid"));
    expect(screen.getByTestId("dashboard-applications").className).toContain("order-1");
    expect(screen.getByTestId("dashboard-tools-row").className).toContain("order-2");
    expect(screen.getByTestId("dashboard-tools-row").className).toContain("md:order-1");
  });
});

describe("DashboardPage: the match value on the card (#891)", () => {
  const JOB = "job-1";
  const base = {
    id: "app-1", job_analysis_id: JOB, role_title: "Leitung Einkauf", company_name: "Muster Maschinenbau AG",
    user_status: "tracking", updated_at: "2026-07-14T09:00:00Z",
  };
  const untouched = { ...base, workflow_status: "none", flow_session_id: null, comparison: null, match_score: null };
  const failed = { ...base, workflow_status: "analyzing", flow_session_id: "flow-1", comparison: "failed", comparison_error: "gap_failed", match_score: null };

  /** The server: one application, a door for the comparison, the status that is polled. */
  function server(app: object, opts: { refusal?: string; profile?: boolean } = {}) {
    push.mockReset();
    sessionStorage.clear();
    const state = { app, comparisons: [] as object[], posts: [] as string[], reads: [] as string[] };
    global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
      const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body });
      if (init?.method === "POST") {
        state.reads = [];
        state.posts.push(url.replace(/^https?:\/\/[^/]+/, ""));
        if (opts.refusal && url.endsWith("/gap-jobs")) return { ok: false, status: 409, json: async () => ({ detail: { error_code: opts.refusal } }) };
        const comparison = opts.refusal ? "waiting" : "running"; // the queue has not looked yet
        state.app = { ...state.app, workflow_status: "analyzing", flow_session_id: "flow-1", comparison };
        state.comparisons = [{ job_id: JOB, flow_id: "flow-1", role_title: "x", company_name: null, state: "running" }];
        return ok({ flow_session_id: "flow-1" });
      }
      if (url.includes("/import-status")) {
        state.reads.push("status");
        return ok(importStatus([], { comparisons: state.comparisons as ImportStatus["comparisons"] }));
      }
      if (url.includes("/api/applications")) {
        state.reads.push("applications");
        return ok({ items: [state.app] });
      }
      if (url.includes("/api/profile")) return { ...ok({ profile: {} }), ok: opts.profile !== false };
      return { ok: false, status: 404, json: async () => ({}) };
    }) as unknown as typeof fetch;
    return state;
  }

  it.each([
    // The comparison's own door is asked too: it alone can refuse, with a dialog.
    [untouched, ["/api/applications/app-1/start", `/api/job/${JOB}/gap-jobs`]],
    [failed, [`/api/job/${JOB}/gap-jobs`]],
  ])("starts the comparison, stays here and shows the number when it is there", async (app, doors) => {
    const state = server(app);
    render(withIntl(<DashboardPage />, "de"));
    fireEvent.click(await screen.findByTestId("dashboard-card-start-comparison"));
    await waitFor(() => expect(screen.getByTestId("card-match-none")).toHaveTextContent("Abgleich läuft"));
    expect(state.posts).toEqual(doors);
    // The status is read before the list, or a result in between would go unseen.
    expect(state.reads.slice(0, 2)).toEqual(["status", "applications"]);
    state.app = { ...state.app, comparison: "ready", match_score: 0.73 };
    state.comparisons = [];
    await waitFor(() => expect(screen.getByTestId("card-match")).toHaveTextContent(/73 %\s*Übereinstimmung mit der Stelle/), { timeout: 5000 });
    expect(push).not.toHaveBeenCalled();
  }, 10000);

  it("a refusal is named on the card at the first click", async () => {
    server(untouched, { refusal: "provider_key_required" });
    render(withIntl(<DashboardPage />, "de"));
    fireEvent.click(await screen.findByTestId("dashboard-card-start-comparison"));
    expect(await screen.findByTestId("card-comparison-problem")).toHaveTextContent("KI-Anbieter-Schlüssel");
    expect(push).not.toHaveBeenCalled();
  });

  it("without a profile the card says so and leads to the start, and asks for no comparison", async () => {
    const state = server({ ...untouched, workflow_status: "analyzing", flow_session_id: "flow-1", comparison: "no_profile" });
    render(withIntl(<DashboardPage />, "de"));
    expect(await screen.findByTestId("card-match-none")).toHaveTextContent(
      "Noch kein Profil. Lade einen Lebenslauf hoch oder beantworte ein paar Fragen.",
    );
    expect(screen.getByTestId("card-progress-chip")).not.toHaveTextContent("nicht geklappt");
    expect(screen.queryByTestId("dashboard-card-start-comparison")).toBeNull();
    fireEvent.click(screen.getByTestId("dashboard-card-create-profile"));
    expect(push).toHaveBeenCalledTimes(1);
    expect(push).toHaveBeenCalledWith(`/?application=${untouched.id}`);
    expect(state.posts).toEqual([]);
  });

  it("while the questions run, the card says where the profile comes from", async () => {
    server({ ...untouched, workflow_status: "interviewing", flow_session_id: "flow-1", comparison: "no_profile" });
    render(withIntl(<DashboardPage />, "de"));
    expect(await screen.findByTestId("card-match-none")).toHaveTextContent("Noch kein Profil. Es entsteht aus deinen Antworten.");
    expect(screen.getByTestId("dashboard-card-open-btn")).toBeInTheDocument();
  });
});
