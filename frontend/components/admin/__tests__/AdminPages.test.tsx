// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CurrentUserProvider, type CurrentUser } from "@/lib/auth";
import { withIntl } from "@/lib/test-utils/with-intl";
import en from "@/messages/en.json";
import de from "@/messages/de.json";
import { InstanceSignal } from "@/components/dashboard/InstanceSignal";
import { AdminOverview } from "../overview/AdminOverview";
import { HealthStrip } from "../overview/HealthStrip";
import { UsageView } from "../usage/UsageView";
import { AuditLog } from "../audit/AuditLog";
import { AuditRowCompact } from "../audit/AuditRow";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/admin/overview" }));

const mockFetch = vi.fn();
const res = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const ZERO = { calls: 0, failed_calls: 0, estimated_calls: 0, prompt_tokens: 0, completion_tokens: 0, reasoning_tokens: 0, total_tokens: 0 };
const tot = (n: number, calls = 10) => ({ ...ZERO, calls, prompt_tokens: Math.round(n * 0.8), completion_tokens: n - Math.round(n * 0.8), total_tokens: n });

const ADMIN: CurrentUser = { id: "u-1", email: "anna@example.org", role: "admin", has_password: true, oidc_linked: false, ui_language: null };
const USER: CurrentUser = { ...ADMIN, id: "u-2", email: "jonas@example.org", role: "user" };

const DASH = {
  health: {
    status: "degraded",
    version: "0.44.0b0",
    edition: "community",
    topology: "prod",
    debug_log_on: false,
    llm_provider: "requesty",
    llm_model: "openai/gpt-5.6-luna",
    checked_at: "2026-10-07T12:05:00Z",
    components: [
      { name: "database", status: "ok" },
      { name: "retention", status: "degraded" },
      { name: "backup", status: "degraded" },
      { name: "provider", status: "ok", checked_at: "2026-10-07T11:50:00Z" },
    ],
  },
  users: { total: 3, active: 2, pending: 1, disabled: 0, admins: 1 },
  usage_30d: tot(740_000, 350),
  failed_jobs: {
    window_days: 7,
    count: 1,
    items: [{ kind: "import", id: "j1", user_id: "u-2", user_email: "jonas@example.org", failed_at: "2026-10-07T09:41:00Z", error_code: "llm_timeout" }],
  },
  upgrade_notice: null,
  retention: { enabled: false, source: "panel", last_run_at: null, last_run_ok: null, last_run_skipped: true },
  notices: [],
};

const USAGE = {
  window_days: 30,
  since: "2026-09-07T00:00:00Z",
  totals: tot(700_000, 300),
  users: [
    { user_id: "u-1", email: "anna@example.org", role: "admin", status: "active", totals: tot(400_000), last_call_at: "2026-10-07T11:00:00Z" },
    { user_id: "u-2", email: "jonas@example.org", role: "user", status: "active", totals: tot(300_000), last_call_at: null },
    { user_id: "u-3", email: "mira@example.org", role: "user", status: "pending", totals: ZERO, last_call_at: null },
  ],
  unattributed: ZERO,
  by_provider: [{ provider: "requesty", model: "openai/gpt-5.6-luna", totals: tot(700_000) }],
};

beforeEach(() => {
  vi.stubGlobal("fetch", mockFetch);
  mockFetch.mockReset();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const as = (u: CurrentUser, el: React.ReactElement, locale: "en" | "de" = "en") =>
  render(withIntl(<CurrentUserProvider value={{ user: u }}>{el}</CurrentUserProvider>, locale));

describe("dashboard instance signal (#694)", () => {
  it("a non-admin never asks for notices and sees nothing", async () => {
    as(USER, <InstanceSignal />);
    await new Promise((r) => setTimeout(r, 20));
    expect(mockFetch).not.toHaveBeenCalled();
    expect(screen.queryByTestId("instance-signal")).toBeNull();
  });

  it("an admin sees one line with the count, linking to the overview", async () => {
    mockFetch.mockResolvedValue(res(200, { count: 2, items: [{ code: "health_degraded", severity: "warning" }, { code: "failed_jobs", severity: "warning" }] }));
    as(ADMIN, <InstanceSignal />, "de");
    const s = await screen.findByTestId("instance-signal");
    expect(s).toHaveTextContent("Instanz: 2 Hinweise");
    expect(s).toHaveAttribute("data-critical", "false");
    expect(screen.getByTestId("instance-signal-link")).toHaveAttribute("href", "/admin/overview");
    expect(mockFetch.mock.calls[0][0]).toBe("/api/admin/notices");
  });

  it("a critical notice switches to the problem wording; no notices = nothing", async () => {
    mockFetch.mockResolvedValueOnce(res(200, { count: 1, items: [{ code: "health_down", severity: "critical" }] }));
    as(ADMIN, <InstanceSignal />, "de");
    expect(await screen.findByTestId("instance-signal")).toHaveTextContent("Instanz: 1 Problem");
    cleanup();
    mockFetch.mockResolvedValueOnce(res(200, { count: 0, items: [] }));
    as(ADMIN, <InstanceSignal />);
    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId("instance-signal")).toBeNull();
  });
});

function routeAdmin() {
  mockFetch.mockImplementation(async (url: string) => {
    if (url === "/api/admin/dashboard") return res(200, DASH);
    if (url.startsWith("/api/admin/usage")) return res(200, USAGE);
    if (url === "/api/admin/settings") return res(200, { items: [], providers: [], dependencies: [] });
    if (url.startsWith("/api/admin/audit"))
      return res(200, {
        items: [{ id: "a1", at: "2026-10-07T11:52:00Z", action: "user.role_changed", actor_user_id: "u-1", actor_email: "anna@example.org", target_user_id: "u-2", target_email: "jonas@example.org", detail: { from_role: "user", to_role: "admin" } }],
        next_cursor: null,
        actions: ["user.role_changed", "settings.changed"],
      });
    if (url === "/api/admin/users") return res(200, { users: [] });
    if (url === "/api/ops/health") return res(403, {});
    return res(404, {});
  });
}

describe("Administration → Übersicht", () => {
  it("renders health, tiles, failed job without content, config and latest audit row", async () => {
    routeAdmin();
    as(ADMIN, <AdminOverview />);
    expect(await screen.findByTestId("admin-health-strip")).toHaveAttribute("data-status", "degraded");
    expect(screen.getByTestId("admin-health-verdict")).toHaveTextContent("2 notices");
    expect(screen.getByTestId("admin-health-chip-retention")).toBeInTheDocument();
    expect(screen.queryByTestId("admin-health-chip-database")).toBeNull();
    // ADM-5: the provider state is the last background check, with its time.
    expect(screen.getByTestId("admin-health-provider-checked")).toHaveTextContent(
      en.adminDashboard.providerCheckedAt.split("{time}")[0].trim(),
    );
    expect(screen.getByTestId("admin-overview-tile-version")).toHaveTextContent("v0.44.0-beta");
    expect(screen.getByTestId("admin-overview-tile-people")).toHaveTextContent("3");
    expect(screen.getByTestId("admin-overview-failed-row")).toHaveTextContent(en.adminDashboard.reasonTimeout);
    expect(screen.getByTestId("admin-overview-failed-row")).toHaveTextContent(en.adminDashboard.kindImport);
    expect(screen.getByTestId("admin-overview-retention-off")).toHaveTextContent("2 other people");
    expect(await screen.findByTestId("admin-audit-card")).toHaveTextContent("Role: User → Admin");
    expect(await screen.findAllByTestId("admin-overview-top-user")).toHaveLength(2);
  });
});

describe("Administration → Übersicht: calls set aside for an implausible token figure (GB-1)", () => {
  it("shows one warning line and the call's who, when, stage and figure", async () => {
    mockFetch.mockImplementation(async (url: string) => {
      if (url === "/api/admin/dashboard")
        return res(200, {
          ...DASH,
          usage_set_aside: [
            { at: "2026-11-27T10:00:00Z", user_id: "u-2", user_email: "jonas@example.org", stage: "cv.write", document_kind: "cv", provider: "mistral", model: "m", field: "prompt_tokens", figure: 1073741824 },
          ],
        });
      if (url.startsWith("/api/admin/usage")) return res(200, USAGE);
      if (url === "/api/admin/settings") return res(200, { items: [], providers: [], dependencies: [] });
      if (url.startsWith("/api/admin/audit")) return res(200, { items: [], next_cursor: null, actions: [] });
      return res(404, {});
    });
    as(ADMIN, <AdminOverview />);
    const banner = await screen.findByTestId("admin-overview-set-aside");
    expect(banner).toHaveTextContent("One AI call reported an implausible token figure");
    const row = screen.getByTestId("admin-overview-set-aside-row");
    expect(row).toHaveTextContent("jonas@example.org");
    expect(row).toHaveTextContent("cv.write");
    expect(row).toHaveTextContent("1,073,741,824");
  });

  const SET_ASIDE = [
    { at: "2026-11-27T10:00:00.123456Z", user_id: "u-2", user_email: "jonas@example.org", stage: "cv.write", document_kind: "cv", provider: "mistral", model: "m", field: "prompt_tokens", figure: 1073741824 },
    { at: "2026-11-26T08:00:00Z", user_id: "u-2", user_email: "jonas@example.org", stage: "cover_letter.write", document_kind: "cover_letter", provider: "mistral", model: "m", field: "total_tokens", figure: -5 },
  ];
  const routeSetAside = (readStatus: number) => {
    const reads: unknown[] = [];
    mockFetch.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url === "/api/admin/dashboard/usage-set-aside/read") {
        reads.push({ method: init?.method, body: JSON.parse(String(init?.body)) });
        return res(readStatus, readStatus === 200 ? { read_through: SET_ASIDE[0].at } : {});
      }
      if (url === "/api/admin/dashboard")
        return res(200, { ...DASH, usage_set_aside: SET_ASIDE, notices: [...DASH.notices, { code: "usage_row_set_aside", severity: "warning" }] });
      if (url.startsWith("/api/admin/usage")) return res(200, USAGE);
      if (url === "/api/admin/settings") return res(200, { items: [], providers: [], dependencies: [] });
      if (url.startsWith("/api/admin/audit")) return res(200, { items: [], next_cursor: null, actions: [] });
      return res(404, {});
    });
    return reads;
  };

  it("\"Mark as read\" sends the newest call shown and hides the warning", async () => {
    const reads = routeSetAside(200);
    as(ADMIN, <AdminOverview />);
    const button = await screen.findByTestId("admin-overview-set-aside-read");
    expect(button).toHaveTextContent(en.admin.usageSetAside.markRead);
    await userEvent.click(button);
    await waitFor(() => expect(screen.queryByTestId("admin-overview-set-aside")).toBeNull());
    expect(reads).toEqual([{ method: "POST", body: { through: SET_ASIDE[0].at } }]);
  });

  it("keeps the warning when the server does not save the mark", async () => {
    const reads = routeSetAside(500);
    as(ADMIN, <AdminOverview />);
    await userEvent.click(await screen.findByTestId("admin-overview-set-aside-read"));
    await waitFor(() => expect(reads).toHaveLength(1));
    expect(screen.getByTestId("admin-overview-set-aside")).toBeInTheDocument();
    expect(screen.getByTestId("admin-overview-set-aside-read")).not.toBeDisabled();
  });

  it("reads \"Gelesen\" in German", async () => {
    routeSetAside(200);
    as(ADMIN, <AdminOverview />, "de");
    expect(await screen.findByTestId("admin-overview-set-aside-read")).toHaveTextContent("Gelesen");
    expect(de.admin.usageSetAside.markRead).toBe("Gelesen");
  });

  it("is absent when nothing was set aside", async () => {
    routeAdmin();
    as(ADMIN, <AdminOverview />);
    await screen.findByTestId("admin-overview");
    expect(screen.queryByTestId("admin-overview-set-aside")).toBeNull();
  });
});

describe("Administration → Übersicht: a check the operator switched off (ADR-086 amended 2026-11-06)", () => {
  it("an `off` provider check is no problem chip and the strip reads healthy", () => {
    const health = {
      ...DASH.health,
      status: "ok",
      components: [
        { name: "database", status: "ok", checked_at: null },
        { name: "provider", status: "off", checked_at: null },
      ],
    };
    render(withIntl(<HealthStrip health={health as never} />));
    expect(screen.getByTestId("admin-health-strip")).toHaveAttribute("data-status", "ok");
    expect(screen.getByTestId("admin-health-verdict")).toHaveTextContent(en.adminDashboard.healthOk);
    expect(screen.queryByTestId("admin-health-chip-provider")).toBeNull();
  });
});

describe("Administration → Übersicht: healthy but something waits for the operator (785:251)", () => {
  const health = {
    ...DASH.health,
    status: "ok",
    components: [
      { name: "database", status: "ok", checked_at: null },
      { name: "backup", status: "ok", checked_at: null, not_set_up: true, due_by: "2026-12-01T00:00:00+00:00" },
    ],
  };
  it("verdict 'Alle Teile laufen', green dot, neutral chips for the backup and failed jobs", () => {
    render(withIntl(<HealthStrip health={health as never} failedJobs={1} />, "de"));
    expect(screen.getByTestId("admin-health-verdict")).toHaveTextContent("Alle Teile laufen");
    const backup = screen.getByTestId("admin-health-chip-backup-pending");
    expect(backup).toHaveTextContent("Sicherung — noch nicht eingerichtet");
    expect(backup.querySelector("span")).toHaveClass("bg-outline-variant");
    expect(backup.querySelector("span")).not.toHaveClass("bg-warning");
    const failed = screen.getByTestId("admin-health-chip-failed-jobs");
    expect(failed).toHaveTextContent("1 fehlgeschlagener Auftrag — siehe unten");
    expect(failed.querySelector("span")).toHaveClass("bg-outline-variant");
  });
  it("no chips when nothing waits", () => {
    render(withIntl(<HealthStrip health={{ ...health, components: [{ name: "database", status: "ok" }] } as never} failedJobs={0} />));
    expect(screen.queryByTestId("admin-health-chip-backup-pending")).toBeNull();
    expect(screen.queryByTestId("admin-health-chip-failed-jobs")).toBeNull();
  });
});

describe("Protokoll: first .env observation (789:267i)", () => {
  const ev = (detail: Record<string, unknown>) => ({ id: "e1", at: "2026-11-01T10:00:00Z", action: "settings.env_observed", actor_user_id: null, actor_email: null, target_user_id: null, target_email: null, detail });
  it("no previous value: own label, no arrow", () => {
    render(withIntl(<AuditRowCompact event={ev({ key: "RETENTION_ENABLED", from_value: null, to_value: true }) as never} />, "de"));
    const card = screen.getByTestId("admin-audit-card");
    expect(card).toHaveTextContent("Wert aus der .env übernommen (erster Start)");
    expect(card).toHaveTextContent("RETENTION_ENABLED: an");
    expect(card).not.toHaveTextContent("→");
  });
  it("a real change keeps the arrow", () => {
    render(withIntl(<AuditRowCompact event={ev({ key: "RETENTION_ENABLED", from_value: false, to_value: true }) as never} />, "de"));
    expect(screen.getByTestId("admin-audit-card")).toHaveTextContent("RETENTION_ENABLED: aus → an");
  });
});

describe("Administration → Nutzung", () => {
  it("lists every account incl. zero rows with a share, and switches the window", async () => {
    routeAdmin();
    const u = userEvent.setup();
    as(ADMIN, <UsageView />);
    const rows = await screen.findAllByTestId("admin-usage-row");
    expect(rows.map((r) => r.getAttribute("data-email"))).toEqual(["anna@example.org", "jonas@example.org", "mira@example.org"]);
    expect(screen.getByTestId("admin-usage-provider-row")).toHaveTextContent("openai/gpt-5.6-luna");
    expect(screen.queryByTestId("admin-usage-by-kind")).toBeNull(); // optional field absent → card absent
    await u.click(screen.getByTestId("admin-usage-period-90"));
    await waitFor(() => expect(mockFetch.mock.calls.map((c) => c[0])).toContain("/api/admin/usage?days=90"));
  });
});

describe("Administration → Protokoll", () => {
  it("renders rows and filters a category by the server's own action names", async () => {
    routeAdmin();
    const u = userEvent.setup();
    as(ADMIN, <AuditLog />, "de");
    expect(await screen.findByTestId("admin-audit-row")).toHaveTextContent(de.adminAudit.action.user_role_changed);
    await u.click(screen.getByTestId("admin-audit-filter-settings"));
    await waitFor(() => expect(mockFetch.mock.calls.map((c) => c[0])).toContain("/api/admin/audit?action=settings.changed&limit=50"));
  });
});
