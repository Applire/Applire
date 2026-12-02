// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * OperatorPanel (E060 / US312) — the self-hosting operator's dashboard health
 * summary. Covers: the quiet collapsed line when everything is fine, the
 * expanded/attention-coloured view when it is not, that `credit: "unknown"`
 * is a DISPLAYED state (not a field that quietly disappears — founder
 * question O1-6), the `usage: {}` / fetch-failure / missing-component
 * no-crash paths.
 */
import { describe, it, expect, vi, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { OperatorPanel } from "../operator-panel";

vi.mock("next-intl", () => ({
  useLocale: () => "de",
  useTranslations: () => (key: string, params?: Record<string, unknown>) =>
    params ? `${key}:${Object.values(params).join(",")}` : key,
}));

function res(body: unknown): Response {
  return { ok: true, status: 200, json: async () => body } as Response;
}

afterEach(() => vi.restoreAllMocks());

const HEALTHY = {
  status: "ok",
  edition: "community",
  version: "0.41.1",
  llm_provider: "openrouter",
  checked_at: "2026-09-08T19:00:00+00:00",
  components: {
    database: { status: "ok", message: "", detail: { latency_ms: 3 } },
    migrations: { status: "ok", message: "", detail: { code_head: "0063", db_head: "0063" } },
    retention: {
      status: "ok",
      message: "",
      detail: {
        last_run_at: "2026-09-08T10:00:00+00:00",
        age_seconds: 3600,
        expected_interval_seconds: 86400,
        last_run_ok: true,
        deleted: { uploads_deleted: 0 },
      },
    },
    disk: {
      status: "ok",
      message: "",
      detail: {
        free_bytes: 161382166528,
        total_bytes: 271654584320,
        free_percent: 59.4,
        warn_below_percent: 10,
      },
    },
    backup: {
      status: "ok",
      message: "",
      detail: { last_backup_at: "2026-09-01T00:00:00+00:00", age_days: 7, warn_after_days: 30 },
    },
    // credit: "n/a" — most providers (Ollama, any OpenAI-compatible endpoint,
    // Mistral, Anthropic) publish no balance a third party can read. Founder
    // ruling O1-6 makes this its own state: `n/a` means the question does not
    // apply, `unknown` means we do not have the answer. Both must RENDER.
    provider: {
      status: "ok",
      message: "",
      detail: {
        provider: "mistral",
        model: "mistral-small-latest",
        reachability: "ok",
        credit: "n/a",
        credit_reason: "this provider has no balance to read",
        checked_at: "2026-09-08T19:00:00+00:00",
      },
    },
    errors: {
      status: "ok",
      message: "",
      detail: { window_minutes: 60, counts: { total: 0 }, scope: "this backend process since start" },
    },
  },
  usage: {
    today: {
      prompt_tokens: 1200,
      completion_tokens: 800,
      total_tokens: 2000,
      calls: 9,
      estimated_calls: 0,
      fully_measured: true,
    },
    window_days: 7,
    window: {
      prompt_tokens: 50000,
      completion_tokens: 21000,
      total_tokens: 71000,
      calls: 210,
      estimated_calls: 12,
      fully_measured: false,
    },
    by_document: [{ id: "doc-1", kind: "cv", total_tokens: 18000, calls: 41 }],
    by_application: [{ id: "app-1", total_tokens: 42000, calls: 98 }],
  },
};

const DEGRADED = {
  ...HEALTHY,
  status: "degraded",
  components: {
    ...HEALTHY.components,
    retention: {
      status: "degraded",
      message: "no run for 51 h",
      detail: {
        last_run_at: "2026-09-06T16:00:00+00:00",
        age_seconds: 183600,
        expected_interval_seconds: 86400,
        last_run_ok: true,
        deleted: { uploads_deleted: 0 },
      },
    },
    backup: {
      status: "degraded",
      message: "no backup has ever been recorded",
      detail: { last_backup_at: null, age_days: null, warn_after_days: 30 },
    },
  },
};

const EMPTY_USAGE = {
  status: "ok",
  edition: "community",
  version: "0.41.1",
  llm_provider: "openrouter",
  checked_at: "2026-09-08T19:00:00+00:00",
  components: {
    database: { status: "ok", message: "", detail: { latency_ms: 3 } },
  },
  usage: {},
};

const componentsWithoutBackup: Record<string, unknown> = { ...HEALTHY.components };
delete componentsWithoutBackup.backup;
const MISSING_BACKUP = {
  ...HEALTHY,
  components: componentsWithoutBackup,
};

describe("OperatorPanel", () => {
  it("healthy response: collapsed by default, shows the ok summary, rows hidden until toggled", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(res(HEALTHY));
    render(<OperatorPanel />);

    await waitFor(() => expect(screen.getByTestId("operator-panel")).toBeInTheDocument());
    expect(screen.getByText("summaryOk")).toBeInTheDocument();
    expect(screen.queryByTestId("operator-panel-row-database")).toBeNull();

    const toggle = screen.getByTestId("operator-panel-toggle");
    expect(toggle).toHaveAttribute("aria-expanded", "false");

    await userEvent.click(toggle);
    expect(screen.getByTestId("operator-panel-row-database")).toBeInTheDocument();
    expect(toggle).toHaveAttribute("aria-expanded", "true");
  });

  it("degraded response: expanded by default, right count in the summary, retention row shows hours", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(res(DEGRADED));
    render(<OperatorPanel />);

    await waitFor(() =>
      expect(screen.getByTestId("operator-panel-row-retention")).toBeInTheDocument(),
    );
    // Two non-ok components (retention, backup) — degraded summary carries that count.
    expect(screen.getByText("summaryDegraded:2")).toBeInTheDocument();
    expect(screen.getByTestId("operator-panel-toggle")).toHaveAttribute("aria-expanded", "true");

    // age_seconds 183600 -> floor(183600 / 3600) = 51 hours.
    expect(screen.getByTestId("operator-panel-row-retention")).toHaveTextContent(
      "retentionLastRun:51",
    );
  });

  it("backup in first-run grace: neutral 'notSetUp' word + grey dot, due date in the fact line (785:251)", async () => {
    const body = JSON.parse(JSON.stringify(HEALTHY));
    body.components.backup = {
      status: "ok",
      message: "no backup yet",
      detail: { last_backup_at: null, age_days: null, warn_after_days: 30, first_due_by: "2026-12-01T10:00:00+00:00" },
    };
    vi.spyOn(globalThis, "fetch").mockResolvedValue(res(body));
    render(<OperatorPanel />);
    await waitFor(() => expect(screen.getByTestId("operator-panel")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("operator-panel-toggle"));
    const row = screen.getByTestId("operator-panel-row-backup");
    expect(row).toHaveTextContent("status.notSetUp");
    expect(row).not.toHaveTextContent("status.ok");
    expect(row).toHaveTextContent("backupNever:01.12.2026");
    expect(screen.getByTestId("operator-panel-dot-neutral")).toBeInTheDocument();
  });

  it("retention ran under an hour ago: the <1 h variant", async () => {
    const body = JSON.parse(JSON.stringify(DEGRADED));
    body.components.retention.detail = { last_run_at: "2026-09-08T18:50:00+00:00", age_seconds: 600 };
    vi.spyOn(globalThis, "fetch").mockResolvedValue(res(body));
    render(<OperatorPanel />);
    await waitFor(() => expect(screen.getByTestId("operator-panel-row-retention")).toBeInTheDocument());
    expect(screen.getByTestId("operator-panel-row-retention")).toHaveTextContent("retentionLastRunLessThanHour");
  });

  it('credit: "n/a" is rendered, not hidden — this is a displayed state', async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(res(HEALTHY));
    render(<OperatorPanel />);

    await waitFor(() => expect(screen.getByTestId("operator-panel")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("operator-panel-toggle"));

    // The slash cannot live in a JSON key; `n/a` maps to `credit.na`.
    expect(screen.getByTestId("operator-panel-row-provider")).toHaveTextContent(
      "credit.na",
    );
  });

  it('credit: "unknown" is a DIFFERENT rendered state from "n/a"', async () => {
    const body = JSON.parse(JSON.stringify(HEALTHY));
    body.components.provider.detail.provider = "openrouter";
    body.components.provider.detail.credit = "unknown";
    body.components.provider.detail.credit_reason = "credit check switched off";
    vi.spyOn(globalThis, "fetch").mockResolvedValue(res(body));
    render(<OperatorPanel />);

    await waitFor(() => expect(screen.getByTestId("operator-panel")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("operator-panel-toggle"));

    const row = screen.getByTestId("operator-panel-row-provider");
    expect(row).toHaveTextContent("credit.unknown");
    expect(row).not.toHaveTextContent("credit.na");
  });

  it("the provider row names the configured model id (ruling O1-2)", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(res(HEALTHY));
    render(<OperatorPanel />);

    await waitFor(() => expect(screen.getByTestId("operator-panel")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("operator-panel-toggle"));

    expect(screen.getByTestId("operator-panel-row-provider")).toHaveTextContent(
      "mistral-small-latest",
    );
  });

  it("usage: {} shows the no-usage-yet string and does not crash", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(res(EMPTY_USAGE));
    render(<OperatorPanel />);

    await waitFor(() => expect(screen.getByTestId("operator-panel")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("operator-panel-toggle"));

    expect(screen.getByText("tokens.none")).toBeInTheDocument();
  });

  it("fetch rejecting shows the unavailable line and does not crash", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("network error"));
    render(<OperatorPanel />);

    await waitFor(() => expect(screen.getByTestId("operator-panel")).toBeInTheDocument());
    expect(screen.getByText("unavailable")).toBeInTheDocument();
  });

  it("a response missing the backup component entirely does not crash; other rows still render", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(res(MISSING_BACKUP));
    render(<OperatorPanel />);

    await waitFor(() => expect(screen.getByTestId("operator-panel")).toBeInTheDocument());
    await userEvent.click(screen.getByTestId("operator-panel-toggle"));

    expect(screen.queryByTestId("operator-panel-row-backup")).toBeNull();
    expect(screen.getByTestId("operator-panel-row-database")).toBeInTheDocument();
    expect(screen.getByTestId("operator-panel-row-disk")).toBeInTheDocument();
    expect(screen.getByTestId("operator-panel-row-provider")).toBeInTheDocument();
  });
});

describe("OperatorPanel — Strawberry access statuses (S-16)", () => {
  function statusRes(status: number, body: unknown): Response {
    return { ok: status >= 200 && status < 300, status, json: async () => body } as Response;
  }

  it.each([401, 403])("%i renders nothing at all (not an 'unavailable' fact)", async (status) => {
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(statusRes(status, { detail: { error_code: "forbidden" } }));
    const { container } = render(<OperatorPanel />);
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(1));
    // Let the state update land.
    await new Promise((r) => setTimeout(r, 20));
    expect(container).toBeEmptyDOMElement();
    expect(screen.queryByText("unavailable")).toBeNull();
    expect(screen.queryByTestId("operator-panel")).toBeNull();
  });

  it("503 with a down report renders the expanded panel, not 'unavailable'", async () => {
    const down = {
      ...HEALTHY,
      status: "down",
      components: {
        ...HEALTHY.components,
        database: { status: "down", message: "cannot connect", detail: {} },
      },
    };
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(statusRes(503, down));
    render(<OperatorPanel />);

    await waitFor(() => expect(screen.getByTestId("operator-panel-row-database")).toBeInTheDocument());
    expect(spy).toHaveBeenCalledWith(expect.stringContaining("/api/ops/health"), expect.anything());
    expect(screen.getByText("summaryDown:1")).toBeInTheDocument();
    expect(screen.getByTestId("operator-panel-toggle")).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByText("unavailable")).toBeNull();
  });

  it("another failing status (500) is still the unavailable line", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(statusRes(500, {}));
    render(<OperatorPanel />);
    expect(await screen.findByText("unavailable")).toBeInTheDocument();
  });

  describe("remote agent door row (ADR-106)", () => {
    async function openWith(mcp: unknown) {
      const body = JSON.parse(JSON.stringify(HEALTHY));
      if (mcp !== undefined) body.mcp_http = mcp;
      vi.spyOn(globalThis, "fetch").mockResolvedValue(res(body));
      render(<OperatorPanel />);
      await waitFor(() => expect(screen.getByTestId("operator-panel")).toBeInTheDocument());
      await userEvent.click(screen.getByTestId("operator-panel-toggle"));
    }

    it.each(["on", "off"])("state %s shows its word and no reason", async (state) => {
      await openWith({ state, reason: null });
      const row = screen.getByTestId("operator-panel-row-mcp-http");
      expect(row).toHaveTextContent("mcpHttp.label");
      expect(row).toHaveTextContent(`mcpHttp.state.${state}`);
      expect(row).not.toHaveTextContent("mcpHttp.reason");
    });

    it.each(["base_url_unset", "base_url_default", "base_url_not_https", "open_signup_on"])(
      "refused with %s shows the reason sentence",
      async (reason) => {
        await openWith({ state: "refused", reason });
        const row = screen.getByTestId("operator-panel-row-mcp-http");
        expect(row).toHaveTextContent("mcpHttp.state.refused");
        expect(row).toHaveTextContent(`mcpHttp.reason.${reason}`);
      },
    );

    it("an unknown reason code falls back to the generic sentence", async () => {
      await openWith({ state: "refused", reason: "something_new" });
      expect(screen.getByTestId("operator-panel-row-mcp-http")).toHaveTextContent("mcpHttp.reason.unknown");
    });

    it("an older backend without the key shows no row and does not crash", async () => {
      await openWith(undefined);
      expect(screen.getByTestId("operator-panel-row-database")).toBeInTheDocument();
      expect(screen.queryByTestId("operator-panel-row-mcp-http")).toBeNull();
    });
  });
});
