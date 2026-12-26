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

/**
 * Gaps page context cases (Spaghettieis UAT follow-up-flow findings):
 *
 *   Case 1 — JD + CVs (first run, user_type "new"):       hero + merge pointer
 *            (only if THIS run merged) + gaps + interview offer.
 *   Case 2 — CVs only (no job on the flow):               profile summary +
 *            merge pointer; no score / gaps / interview / generate.
 *   Case 3 — JD only (follow-up, user_type "returning"):  no hero, no merge
 *            pointer; gaps if they exist; interview OFFERED because gaps
 *            exist (gap-driven, ADR-016 amended 2026-07-13).
 */

import { markRegradedNoteSeen } from "@/lib/gap-regraded-seen";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import GapsPage from "../page";

const mockPush = vi.fn();
const mockReplace = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: mockReplace }),
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock("next-intl", () => ({
  // The follow-up label's `items` are rendered so ruling M-1b can be asserted;
  // every other key renders as its bare name.
  useTranslations: (ns: string) => (key: string, vars?: { items?: string }) =>
    key === "followUpLabel" && vars?.items !== undefined ? `${ns}.${key}:${vars.items}` : `${ns}.${key}`,
  useLocale: () => "en",
}));

function fulfilledParams(flowId: string) {
  const p = Promise.resolve({ flowId });
  return Object.assign(p, { status: "fulfilled", value: { flowId } });
}

const FLOW_CREATED_AT = "2026-07-13T10:00:00Z";

interface ApiConfig {
  userType: "new" | "returning";
  jobId: string | null;
  categoryB?: string[];
  categoryC?: string[];
  clusters?: object[];
  changes?: object;
  /** R2-3: the flow's step (default gap_analysis) and its interview, if any. */
  currentStep?: string;
  interviewSummary?: { status: string } | null;
  /** R2-3: status the advance POST answers (default 200). */
  advanceStatus?: number;
}

function mockApis(cfg: ApiConfig) {
  const gaps = {
    id: "ga1",
    match_score: 0.5,
    category_a: ["Python"],
    category_b: cfg.categoryB ?? [],
    category_c: cfg.categoryC ?? [],
    strengths: [],
    gap_clusters:
      cfg.clusters ??
      (cfg.categoryC ?? []).map((g, i) => ({
        id: `cl-${i}`,
        label: g,
        category: "C",
        gaps: [g],
        jd_skills: [g],
        jd_context: `Context for ${g}`,
      })),
    keyword_ledger: [],
  };
  global.fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/api/flow/f1/state")) {
      return {
        ok: true,
        json: async () => ({
          flow_id: "f1",
          job_id: cfg.jobId,
          user_type: cfg.userType,
          current_step: cfg.currentStep ?? "gap_analysis",
          interview_summary: cfg.interviewSummary ?? null,
          available_actions: {},
          job_summary: cfg.jobId ? { role_title: "Engineer" } : null,
          application_id: null,
          created_at: FLOW_CREATED_AT,
        }),
      } as Response;
    }
    if (cfg.jobId && url.endsWith(`/api/job/${cfg.jobId}`)) {
      return {
        ok: true,
        json: async () => ({
          role_title: "Engineer",
          company_name: "Acme",
          required_skills: [],
          nice_to_have_skills: [],
        }),
      } as Response;
    }
    if (cfg.jobId && url.includes(`/api/job/${cfg.jobId}/gaps`)) {
      return { ok: true, json: async () => gaps } as Response;
    }
    if (url.endsWith("/api/session")) {
      return { ok: true, json: async () => ({ id: "s1" }) } as Response;
    }
    if (url.includes("/api/flow/f1/advance")) {
      const status = cfg.advanceStatus ?? 200;
      return {
        ok: status < 400,
        status,
        json: async () =>
          status === 409
            ? { detail: { current_step: "complete", target_step: "interview", allowed_transitions: [] } }
            : {},
      } as Response;
    }
    if (url.includes("/api/profile/changes")) {
      return {
        ok: true,
        json: async () => cfg.changes ?? { enrichment_history: [], pending_conflicts: [] },
      } as Response;
    }
    if (url.includes("/api/profile")) {
      return {
        ok: true,
        json: async () => ({
          stats: { positions: 2, projects: 1, certifications: 0, data_points: 17 },
        }),
      } as Response;
    }
    return { ok: false, status: 404, json: async () => ({}) } as Response;
  }) as unknown as typeof fetch;
}

function mergedChanges(timestamp: string) {
  return {
    enrichment_history: [
      {
        source: "cv_upload",
        timestamp,
        changes: [
          { section: "skills", field: "skills", action: "merged", new_value: "X" },
        ],
      },
    ],
    pending_conflicts: [],
  };
}

async function renderPage() {
  render(<GapsPage params={fulfilledParams("f1")} />);
  await waitFor(() =>
    expect(screen.getByTestId("gap-analysis-page")).toBeInTheDocument(),
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  mockPush.mockReset();
});

describe("Case 3 — JD-only follow-up (returning + job)", () => {
  it("hides the onboarding hero and the merge pointer, even with an old merge in the trail", async () => {
    mockApis({
      userType: "returning",
      jobId: "j1",
      categoryC: ["Kubernetes"],
      changes: mergedChanges("2026-07-01T00:00:00Z"),
    });
    await renderPage();

    expect(screen.queryByText("gaps.masterProfileCreated")).not.toBeInTheDocument();
    expect(screen.queryByText("gaps.masterProfileUpdated")).not.toBeInTheDocument();
    expect(screen.queryByTestId("profile-review-section")).not.toBeInTheDocument();
  });

  it("offers the interview when gaps exist (gap-driven, not user-type-driven)", async () => {
    mockApis({ userType: "returning", jobId: "j1", categoryC: ["Kubernetes"] });
    await renderPage();

    expect(screen.getByTestId("gaps-section")).toBeInTheDocument();
    expect(screen.getByTestId("interview-button")).toBeInTheDocument();
    expect(screen.getByTestId("generate-cv-button")).toBeInTheDocument();
    // Ruling UX-3 (M7): skipping the interview says what it costs, before generating.
    expect(screen.getByTestId("generate-cv-skip-cost")).toHaveTextContent("gaps.generateWithoutInterviewCost");
    // M4: the phone's decisions row docks at the TOP of the fixed decision bar.
    const bar = screen.getByTestId("gaps-decision-bar");
    expect(bar.firstElementChild).toBe(screen.getByTestId("gaps-decisions-slot"));
  });

  it("goes straight to generation when no gaps exist — no interview button", async () => {
    mockApis({ userType: "returning", jobId: "j1" });
    await renderPage();

    expect(screen.queryByTestId("gaps-section")).not.toBeInTheDocument();
    expect(screen.queryByTestId("interview-button")).not.toBeInTheDocument();
    expect(screen.getByTestId("generate-cv-button")).toBeInTheDocument();
    // Nothing is skipped when there is no interview to skip.
    expect(screen.queryByTestId("generate-cv-skip-cost")).not.toBeInTheDocument();
  });
});

describe("Case 1 — first run (new + job)", () => {
  it("shows the hero and the merge pointer when THIS run merged", async () => {
    mockApis({
      userType: "new",
      jobId: "j1",
      categoryC: ["Kubernetes"],
      changes: mergedChanges("2026-07-13T10:00:30Z"),
    });
    await renderPage();

    expect(screen.getByText("gaps.masterProfileCreated")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByTestId("profile-review-section")).toBeInTheDocument(),
    );
    expect(screen.getByTestId("interview-button")).toBeInTheDocument();
  });

  it("hides the merge pointer when the only merge predates this flow", async () => {
    mockApis({
      userType: "new",
      jobId: "j1",
      categoryC: ["Kubernetes"],
      changes: mergedChanges("2026-07-01T00:00:00Z"),
    });
    await renderPage();

    expect(screen.getByText("gaps.masterProfileCreated")).toBeInTheDocument();
    expect(screen.queryByTestId("profile-review-section")).not.toBeInTheDocument();
  });
});

describe("Case 2 — CV-only ingestion (no job on the flow)", () => {
  it("shows the profile summary without score/gaps/interview/generate — and no error", async () => {
    mockApis({
      userType: "returning",
      jobId: null,
      changes: mergedChanges("2026-07-13T10:00:30Z"),
    });
    await renderPage();

    expect(screen.getByText("gaps.masterProfileUpdated")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByTestId("profile-review-section")).toBeInTheDocument(),
    );
    expect(screen.queryByTestId("error-message")).not.toBeInTheDocument();
    expect(screen.queryByTestId("match-score-display")).not.toBeInTheDocument();
    expect(screen.queryByTestId("gaps-section")).not.toBeInTheDocument();
    expect(screen.queryByTestId("interview-button")).not.toBeInTheDocument();
    expect(screen.queryByTestId("generate-cv-button")).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// ADR-089 clause 8 — the gaps page renders server truth
// ---------------------------------------------------------------------------

type Json = Record<string, unknown>;

function outcome(asked = 0, covered: string[] = [], declined: string[] = []) {
  return { asked, covered, declined, session_ids: asked ? ["s-old"] : [] };
}

function cl(id: string, over: Json = {}): Json {
  return {
    id,
    label: `Label ${id}`,
    category: "C",
    gaps: [`${id}-a`, `${id}-b`],
    jd_skills: [],
    jd_context: "",
    outcome: outcome(),
    coverage: "open",
    budget_remaining: 2,
    ...over,
  };
}

function analysis(clusters: Json[], over: Json = {}): Json {
  return {
    id: "ga1",
    match_score: 0.5,
    category_a: ["Python"],
    category_b: [],
    category_c: clusters.flatMap((c) => (c.gaps as string[]) ?? []),
    strengths: [],
    gap_clusters: clusters,
    keyword_ledger: [],
    ...over,
  };
}

interface Server {
  row: Json;
  /** POST /api/session — a body, or a {status, body} pair. */
  session?: (body: Json) => { status: number; body: Json };
  /** POST /api/session/{id}/message — one response per turn, in order. */
  turns?: Json[];
  /** HTTP status per message turn (default 200). */
  turnStatus?: number[];
  /** POST /gaps/refresh — the recomputed row. */
  refreshed?: Json;
  /** Mutation the message turn applies to the row (the turn's own record). */
  onTurn?: (row: Json, turnIndex: number) => Json;
  /** POST /gaps/{id}/left-open — HTTP status (default 200: the row with the
   * cluster's `outcome.left_open` set as asked). */
  leftOpenStatus?: number;
}

function serve(server: Server) {
  let turn = 0;
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const ok = (body: unknown, status = 200) =>
      ({ ok: status < 400, status, statusText: "", json: async () => body, clone() { return this; } }) as unknown as Response;
    if (url.includes("/api/flow/f1/state")) {
      return ok({
        flow_id: "f1",
        job_id: "j1",
        user_type: "returning",
        current_step: "gap_analysis",
        available_actions: {},
        job_summary: { role_title: "Engineer" },
        application_id: null,
        created_at: FLOW_CREATED_AT,
      });
    }
    const leftOpen = url.match(/\/api\/job\/j1\/gaps\/([^/]+)\/left-open$/);
    if (leftOpen && method === "POST") {
      const status = server.leftOpenStatus ?? 200;
      if (status >= 400) return ok({ detail: { error_code: "gap_not_askable" } }, status);
      const value = JSON.parse(String(init?.body ?? "{}")).left_open === true;
      server.row = {
        ...server.row,
        gap_clusters: (server.row.gap_clusters as Json[]).map((c) =>
          c.id === decodeURIComponent(leftOpen[1])
            ? { ...c, outcome: { ...(c.outcome as Json), left_open: value } }
            : c,
        ),
      };
      return ok(server.row);
    }
    if (url.endsWith("/api/job/j1/gaps/refresh") && method === "POST") {
      server.row = server.refreshed ?? server.row;
      return ok(server.row);
    }
    if (url.endsWith("/api/job/j1/gaps")) return ok(server.row);
    if (url.endsWith("/api/job/j1")) return ok({ role_title: "Engineer", required_skills: [], nice_to_have_skills: [] });
    if (url.endsWith("/api/session") && method === "POST") {
      const body = JSON.parse(String(init?.body ?? "{}"));
      const r = server.session
        ? server.session(body)
        : { status: 200, body: { session_id: "s1", question: "Q1?", choices: null } };
      return ok(r.body, r.status);
    }
    if (/\/api\/session\/[^/]+\/message$/.test(url)) {
      const body = server.turns?.[turn] ?? { complete: true };
      const status = server.turnStatus?.[turn] ?? 200;
      if (server.onTurn) server.row = server.onTurn(server.row, turn);
      turn += 1;
      return ok(body, status);
    }
    if (url.includes("/api/profile/changes")) return ok({ enrichment_history: [], pending_conflicts: [] });
    if (url.includes("/api/profile/health")) return ok({ issues: [] });
    if (url.includes("/api/profile")) return ok({ stats: {} });
    return ok({}, 404);
  });
  global.fetch = fetchMock as unknown as typeof fetch;
  return fetchMock;
}

function card(id: string): HTMLElement {
  const el = document.querySelector(`[data-cluster-id="${id}"]`);
  if (!el) throw new Error(`no card ${id}`);
  return el as HTMLElement;
}

function calls(fetchMock: ReturnType<typeof vi.fn>, pred: (url: string, method: string) => boolean) {
  return fetchMock.mock.calls.filter(([u, init]) => pred(String(u), (init as RequestInit | undefined)?.method ?? "GET"));
}

async function answer(id: string, text: string) {
  fireEvent.change(within(card(id)).getByTestId("gap-answer-textarea"), { target: { value: text } });
  fireEvent.click(within(card(id)).getByTestId("gap-submit-button"));
}

describe("ADR-089 cl. 8 — card state is the server's record", () => {
  it("renders all four coverage states and a spent budget straight from the row on load (reload persistence)", async () => {
    serve({
      row: analysis([
        cl("open"),
        cl("partly", { gaps: ["Terraform"], outcome: outcome(1, ["Ansible"]), coverage: "partly_covered", budget_remaining: 1 }),
        cl("covered", { gaps: [], outcome: outcome(1, ["Jenkins"]), coverage: "covered", budget_remaining: 1 }),
        cl("declined", { gaps: [], outcome: outcome(1, [], ["Go"]), coverage: "declined", budget_remaining: 1 }),
        cl("spent", { gaps: ["Prometheus"], outcome: outcome(2, ["Grafana"]), coverage: "partly_covered", budget_remaining: 0 }),
      ]),
    });
    await renderPage();
    await waitFor(() => expect(card("open")).toBeInTheDocument());
    // Ruling K-1 — closed cards load into the folded Done section.
    expect(document.querySelector('[data-cluster-id="covered"]')).toBeNull();
    fireEvent.click(screen.getByTestId("gaps-done-toggle"));

    expect(card("open")).toHaveAttribute("data-coverage", "open");
    expect(card("partly")).toHaveAttribute("data-coverage", "partly_covered");
    expect(within(card("partly")).getByTestId("gap-partly-covered")).toBeInTheDocument();
    expect(within(card("covered")).getByTestId("gap-resolved")).toBeInTheDocument();
    expect(within(card("declined")).getByTestId("gap-declined")).toBeInTheDocument();
    expect(within(card("spent")).getByTestId("gap-budget-spent")).toBeInTheDocument();

    // Clickable exactly when askable.
    for (const id of ["open", "partly"]) expect(card(id).className).toContain("cursor-pointer");
    for (const id of ["covered", "declined", "spent"]) expect(card(id).className).not.toContain("cursor-pointer");

    // Badge + "to address" count from the record, not from clicks.
    expect(screen.getByTestId("covered-badge")).toHaveTextContent("gaps.resolvedBadge");
    // #789 — the section names the open requirements and the topics they are
    // grouped in (one number, ruling F1-2), never "N topics to address".
    expect(screen.getByTestId("gaps-section-lead")).toHaveTextContent(/gaps\.gapsSectionLead/);
    expect(screen.queryByText("gaps.clustersToAddress")).toBeNull();
  });

  it("keeps the gaps section (with the worked cards) when every cluster is finished", async () => {
    serve({
      row: analysis(
        [cl("covered", { gaps: [], outcome: outcome(1, ["Jenkins"]), coverage: "covered" })],
        { category_c: [], category_b: [] },
      ),
    });
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("gaps-section")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByTestId("gaps-none-open")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("gaps-done-toggle"));
    expect(within(card("covered")).getByTestId("gap-resolved")).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Ruling K-1 — closed cards leave the open list; a gap can be left open
// ---------------------------------------------------------------------------

function inDone(id: string): boolean {
  const done = screen.queryByTestId("gaps-done-section");
  return Boolean(done?.querySelector(`[data-cluster-id="${id}"]`));
}

describe("ruling K-1 — closed cards leave the open list", () => {
  it("loads covered, declined, spent and left-open cards into a folded Done section with their count", async () => {
    serve({
      row: analysis([
        cl("open"),
        cl("covered", { gaps: [], outcome: outcome(1, ["Jenkins"]), coverage: "covered", budget_remaining: 1 }),
        cl("declined", { gaps: [], outcome: outcome(1, [], ["Go"]), coverage: "declined", budget_remaining: 1 }),
        cl("spent", { gaps: ["Prometheus"], outcome: outcome(2), budget_remaining: 0 }),
        cl("left", { outcome: { ...outcome(), left_open: true } }),
      ]),
    });
    await renderPage();
    await waitFor(() => expect(card("open")).toBeInTheDocument());

    const toggle = screen.getByTestId("gaps-done-toggle");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveTextContent("gaps.doneSection");
    for (const id of ["covered", "declined", "spent", "left"]) {
      expect(document.querySelector(`[data-cluster-id="${id}"]`)).toBeNull();
    }
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    for (const id of ["covered", "declined", "spent", "left"]) expect(inDone(id)).toBe(true);
    expect(inDone("open")).toBe(false);
    // Done is read-only: nothing opens a question there.
    for (const id of ["covered", "declined", "spent", "left"]) {
      expect(card(id).className).not.toContain("cursor-pointer");
      expect(within(card(id)).queryByTestId("gap-leave-open")).toBeNull();
    }
    // Only the card left open by hand offers the way back, and says why it is there.
    expect(within(card("left")).getByTestId("gap-left-open")).toHaveTextContent("gaps.leftOpenLine");
    expect(within(card("left")).getByTestId("gap-pick-up-again")).toBeInTheDocument();
    for (const id of ["covered", "declined", "spent"]) {
      expect(within(card(id)).queryByTestId("gap-pick-up-again")).toBeNull();
    }
    // The spent card keeps its lock line and its colour (red = the gap stayed open).
    expect(within(card("spent")).getByTestId("gap-budget-spent")).toBeInTheDocument();
    expect(card("spent")).toHaveAttribute("data-tone", "red");
  });

  it("'Leave this gap open' records the fact and moves the card to Done at once; 'Pick it up again' brings it back", async () => {
    const fetchMock = serve({ row: analysis([cl("k8s"), cl("iac")]) });
    await renderPage();
    await waitFor(() => expect(card("k8s")).toBeInTheDocument());
    expect(screen.queryByTestId("gaps-done-section")).toBeNull();

    fireEvent.click(within(card("k8s")).getByTestId("gap-leave-open"));
    await waitFor(() => expect(screen.getByTestId("gaps-done-section")).toBeInTheDocument());
    const posts = calls(fetchMock, (u, m) => u.endsWith("/api/job/j1/gaps/k8s/left-open") && m === "POST");
    expect(posts).toHaveLength(1);
    expect(JSON.parse(String((posts[0][1] as RequestInit).body))).toEqual({ left_open: true });
    // Leaving a card open never opens a question on it.
    expect(calls(fetchMock, (u, m) => u.endsWith("/api/session") && m === "POST")).toHaveLength(0);
    expect(document.querySelector('[data-cluster-id="k8s"]')).toBeNull();
    expect(card("iac")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("gaps-done-toggle"));
    fireEvent.click(within(card("k8s")).getByTestId("gap-pick-up-again"));
    await waitFor(() => expect(screen.queryByTestId("gaps-done-section")).toBeNull());
    expect(card("k8s").className).toContain("cursor-pointer");
    const back = calls(fetchMock, (u, m) => u.endsWith("/api/job/j1/gaps/k8s/left-open") && m === "POST");
    expect(JSON.parse(String((back[1][1] as RequestInit).body))).toEqual({ left_open: false });
  });

  it("a card an answer closes during the visit stays in place showing its result", async () => {
    serve({
      row: analysis([cl("k8s", { gaps: ["Kubernetes"] }), cl("iac")]),
      turns: [{ complete: true }],
      onTurn: (row) => ({
        ...row,
        gap_clusters: (row.gap_clusters as Json[]).map((c) =>
          c.id === "k8s"
            ? { ...c, gaps: [], outcome: outcome(1, ["Kubernetes"]), coverage: "covered", budget_remaining: 1 }
            : c,
        ),
      }),
    });
    await renderPage();
    await waitFor(() => expect(card("k8s")).toBeInTheDocument());
    fireEvent.click(card("k8s"));
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-answer-textarea")).toBeInTheDocument());
    await answer("k8s", "Five years of Kubernetes in production.");

    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-resolved")).toBeInTheDocument());
    expect(inDone("k8s")).toBe(false);
    expect(screen.queryByTestId("gaps-done-section")).toBeNull();
    expect(within(card("k8s")).queryByTestId("gap-leave-open")).toBeNull();
  });

  it("offers 'Leave this gap open' only on a card that can be asked, and not while a question is open", async () => {
    serve({ row: analysis([cl("k8s"), cl("iac")]) });
    await renderPage();
    await waitFor(() => expect(card("k8s")).toBeInTheDocument());
    expect(within(card("k8s")).getByTestId("gap-leave-open")).toBeInTheDocument();

    fireEvent.click(card("k8s"));
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-answer-textarea")).toBeInTheDocument());
    expect(within(card("k8s")).queryByTestId("gap-leave-open")).toBeNull();
    expect(within(card("iac")).queryByTestId("gap-leave-open")).toBeNull();
  });

  it("a failed leave-open keeps the card in the open list and says so", async () => {
    serve({ row: analysis([cl("k8s")]), leftOpenStatus: 409 });
    await renderPage();
    await waitFor(() => expect(card("k8s")).toBeInTheDocument());
    fireEvent.click(within(card("k8s")).getByTestId("gap-leave-open"));
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-action-error")).toHaveTextContent("gaps.leaveOpenFailed"));
    expect(inDone("k8s")).toBe(false);
  });

  it("says so in one line when nothing is open any more", async () => {
    serve({ row: analysis([cl("spent", { outcome: outcome(2), budget_remaining: 0 })]) });
    await renderPage();
    await waitFor(() => expect(screen.getByTestId("gaps-none-open")).toHaveTextContent("gaps.noOpenTopics"));
    expect(screen.queryByTestId("gaps-section-lead")).toBeNull();
  });
});

describe("ADR-089 cl. 8 — the answer turn's response is read", () => {
  it("complete=false: the follow-up question and choices appear inline in the SAME card; no refresh; the row is re-read", async () => {
    const fetchMock = serve({
      row: analysis([cl("k8s", { gaps: ["Kubernetes", "Helm"] }), cl("iac")]),
      turns: [
        {
          complete: false,
          question: "And Helm — own charts?",
          choices: ["Own charts", "Adapted charts"],
          cluster_coverage: { cluster_id: "k8s", coverage: "partly_covered", open_concepts: ["Helm"], budget_remaining: 1 },
        },
      ],
      onTurn: (row) => ({
        ...row,
        gap_clusters: (row.gap_clusters as Json[]).map((c) =>
          c.id === "k8s"
            ? {
                ...c,
                gaps: ["Helm"],
                outcome: outcome(1, ["Kubernetes"]),
                coverage: "partly_covered",
                budget_remaining: 1,
                member_statuses: [
                  { member: "Helm", status: "partial" },
                  { member: "Kubernetes", status: "covered" },
                ],
              }
            : c,
        ),
      }),
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-question")).toHaveTextContent("Q1?"));

    await answer("k8s", "Ran a 40-service cluster for three years.");

    await waitFor(() =>
      expect(within(card("k8s")).getByTestId("gap-question")).toHaveTextContent("And Helm — own charts?"),
    );
    expect(within(card("k8s")).getByTestId("gap-follow-up-label")).toBeInTheDocument();
    expect(within(card("k8s")).getAllByTestId("gap-choice").map((b) => b.textContent)).toEqual([
      "Own charts",
      "Adapted charts",
    ]);
    expect(within(card("k8s")).getByTestId("gap-answer-textarea")).toHaveValue("");
    // Not green: the card shows the partial record, Kubernetes covered, Helm open.
    await waitFor(() => expect(card("k8s")).toHaveAttribute("data-coverage", "partly_covered"));
    const chips = within(card("k8s")).getAllByTestId("gap-member");
    // (the sr-only state label is stripped — it is asserted by the card's own tests)
    const term = (c: HTMLElement) => (c.textContent ?? "").replace(/gaps\.\w+/g, "");
    expect(chips.map((c) => [term(c), c.getAttribute("data-state")])).toEqual([
      ["Helm", "partial"],
      ["Kubernetes", "covered"],
    ]);
    // Ruling C-1: the worst requirement (Helm, partial) colours the card.
    expect(card("k8s")).toHaveAttribute("data-tone", "yellow");
    expect(within(card("k8s")).queryByTestId("gap-resolved")).not.toBeInTheDocument();
    // No refresh while the micro-session is still open.
    expect(calls(fetchMock, (u, m) => u.endsWith("/gaps/refresh") && m === "POST")).toHaveLength(0);
    // The decisions stack re-reads the durable health surface after the turn.
    expect(calls(fetchMock, (u) => u.includes("/api/profile/health")).length).toBeGreaterThanOrEqual(2);
  });

  it("complete=true: POST /gaps/refresh and the WHOLE analysis is replaced — new cluster list, new score", async () => {
    const fetchMock = serve({
      row: analysis([cl("k8s"), cl("iac")], { match_score: 0.5 }),
      turns: [{ complete: true, cluster_coverage: { cluster_id: "k8s", coverage: "covered", open_concepts: [], budget_remaining: 1 } }],
      refreshed: analysis(
        [
          cl("k8s", { gaps: [], outcome: outcome(1, ["k8s-a", "k8s-b"]), coverage: "covered", budget_remaining: 1 }),
          cl("iac"),
          cl("new-one", { label: "Appended cluster" }),
        ],
        { match_score: 0.64 },
      ),
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() => within(card("k8s")).getByTestId("gap-answer-textarea"));
    await answer("k8s", "Yes, three years of it.");

    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-resolved")).toBeInTheDocument());
    expect(card("new-one")).toBeInTheDocument(); // the list itself was replaced, not only the score
    expect(calls(fetchMock, (u, m) => u.endsWith("/api/job/j1/gaps/refresh") && m === "POST")).toHaveLength(1);
    await waitFor(() =>
      expect(screen.getByTestId("match-score-display")).toHaveTextContent("gaps.matchWithJob"),
    );
    expect(within(card("k8s")).queryByTestId("gap-question")).not.toBeInTheDocument();
  });

  it("a failed refresh falls back to re-reading the latest row", async () => {
    let refreshCalls = 0;
    const server: Server = {
      row: analysis([cl("k8s")]),
      turns: [{ complete: true }],
      onTurn: (row) => ({
        ...row,
        gap_clusters: [cl("k8s", { gaps: [], outcome: outcome(1, ["k8s-a", "k8s-b"]), coverage: "covered" })],
      }),
    };
    const fetchMock = serve(server);
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith("/gaps/refresh")) {
        refreshCalls += 1;
        return { ok: false, status: 504, statusText: "", json: async () => ({}) } as Response;
      }
      return base(input, init);
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() => within(card("k8s")).getByTestId("gap-answer-textarea"));
    await answer("k8s", "Yes.");
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-resolved")).toBeInTheDocument());
    expect(refreshCalls).toBe(1);
  });
});

describe("ADR-089 cl. 8 — one open micro-session per page", () => {
  it("while one card holds a session, no other card is clickable and the lock hint shows; cancel releases it", async () => {
    const fetchMock = serve({ row: analysis([cl("a"), cl("b")]) });
    await renderPage();
    fireEvent.click(await waitFor(() => card("a")));
    await waitFor(() => within(card("a")).getByTestId("gap-question"));

    expect(screen.getByTestId("gaps-locked-hint")).toBeInTheDocument();
    expect(card("b").className).not.toContain("cursor-pointer");
    expect(card("b").className).toContain("opacity-60");
    fireEvent.click(card("b"));
    expect(calls(fetchMock, (u, m) => u.endsWith("/api/session") && m === "POST")).toHaveLength(1);

    fireEvent.click(within(card("a")).getByText("common.cancel"));
    await waitFor(() => expect(card("b").className).toContain("cursor-pointer"));
    expect(screen.queryByTestId("gaps-locked-hint")).not.toBeInTheDocument();
  });

  it("a double click on one card opens exactly one session", async () => {
    const fetchMock = serve({ row: analysis([cl("a")]) });
    await renderPage();
    const target = await waitFor(() => card("a"));
    fireEvent.click(target);
    fireEvent.click(target);
    await waitFor(() => within(card("a")).getByTestId("gap-question"));
    expect(calls(fetchMock, (u, m) => u.endsWith("/api/session") && m === "POST")).toHaveLength(1);
  });
});

describe("ADR-089 contract item 5 — a 409 refusal is said inline", () => {
  for (const [code, key] of [
    ["gap_budget_spent", "gaps.refusalBudgetSpent"],
    ["gap_already_covered", "gaps.refusalAlreadyCovered"],
  ] as const) {
    it(`${code}: inline message on the card, no question, row re-read`, async () => {
      const fetchMock = serve({
        row: analysis([cl("a")]),
        session: () => ({ status: 409, body: { detail: { error_code: code, message: "server words" } } }),
      });
      await renderPage();
      fireEvent.click(await waitFor(() => card("a")));
      await waitFor(() => expect(within(card("a")).getByTestId("gap-refusal")).toHaveTextContent(key));
      expect(within(card("a")).queryByTestId("gap-question")).not.toBeInTheDocument();
      expect(screen.queryByText("server words")).not.toBeInTheDocument();
      // Not clickable again after the server said no.
      expect(card("a").className).not.toContain("cursor-pointer");
      // The row behind the refusal is re-read (GET, never a recompute).
      await waitFor(() =>
        expect(calls(fetchMock, (u, m) => u.endsWith("/api/job/j1/gaps") && m === "GET").length).toBeGreaterThanOrEqual(2),
      );
      expect(calls(fetchMock, (u) => u.endsWith("/gaps/refresh"))).toHaveLength(0);
    });
  }
});

describe("ADR-089 E2 — a micro-session closed elsewhere", () => {
  it("a 409 on the answer says so in the UI language and keeps the draft", async () => {
    serve({
      row: analysis([cl("a")]),
      turns: [{ detail: "Session is already complete" }],
      turnStatus: [409],
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("a")));
    await waitFor(() => expect(within(card("a")).getByTestId("gap-question")).toBeInTheDocument());
    await answer("a", "My typed answer.");
    await waitFor(() =>
      expect(within(card("a")).getByText("gaps.sessionClosedElsewhere")).toBeInTheDocument(),
    );
    expect(screen.queryByText("Session is already complete")).not.toBeInTheDocument();
    expect(within(card("a")).getByTestId("gap-answer-textarea")).toHaveValue("My typed answer.");
  });
});

describe("R2-13 — a turn the server could not save", () => {
  it("a 503 answer_not_saved says errors.answerNotSaved in the UI language and keeps the draft", async () => {
    serve({
      row: analysis([cl("a")]),
      turns: [{ detail: { error_code: "answer_not_saved", turn_state: "not_saved", message: "Your answer was not saved." } }],
      turnStatus: [503],
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("a")));
    await waitFor(() => expect(within(card("a")).getByTestId("gap-question")).toBeInTheDocument());
    await answer("a", "My typed answer.");
    await waitFor(() => expect(within(card("a")).getByText("errors.answerNotSaved")).toBeInTheDocument());
    expect(screen.queryByText("Your answer was not saved.")).not.toBeInTheDocument();
    expect(screen.queryByText(/Service Unavailable/)).not.toBeInTheDocument();
    expect(within(card("a")).getByTestId("gap-answer-textarea")).toHaveValue("My typed answer.");
  });
});

describe("ruling B-3 — a click on a cluster waiting on a follow-up resumes it", () => {
  it("shows the waiting follow-up with its header, from the row's open members", async () => {
    const fetchMock = serve({
      row: analysis([
        cl("k8s", {
          gaps: ["Helm"],
          outcome: outcome(1, ["Kubernetes"]),
          coverage: "partly_covered",
          budget_remaining: 1,
        }),
      ]),
      session: () => ({
        status: 200,
        body: { session_id: "s-waiting", question: "And Helm — own charts?", choices: ["Own", "Adapted"], resumed: true },
      }),
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() =>
      expect(within(card("k8s")).getByTestId("gap-question")).toHaveTextContent("And Helm — own charts?"),
    );
    expect(within(card("k8s")).getByTestId("gap-follow-up-label")).toBeInTheDocument();
    expect(within(card("k8s")).getAllByTestId("gap-choice")).toHaveLength(2);
    // The resumed session is the one the next answer goes to.
    fireEvent.change(within(card("k8s")).getByTestId("gap-answer-textarea"), { target: { value: "Own charts." } });
    fireEvent.click(within(card("k8s")).getByTestId("gap-submit-button"));
    await waitFor(() => expect(calls(fetchMock, (u) => u.endsWith("/api/session/s-waiting/message"))).toHaveLength(1));
  });

  it("a fresh (not resumed) opening question has no follow-up header", async () => {
    serve({
      row: analysis([cl("k8s", { outcome: outcome(1, ["x"]), coverage: "partly_covered", budget_remaining: 1 })]),
      session: () => ({ status: 200, body: { session_id: "s-new", question: "Opening?", choices: null, resumed: false } }),
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() => within(card("k8s")).getByTestId("gap-question"));
    expect(within(card("k8s")).queryByTestId("gap-follow-up-label")).not.toBeInTheDocument();
  });
});

describe("ruling M-1b — the follow-up label names what the follow-up asks", () => {
  const partialRow = () =>
    analysis([cl("k8s", { gaps: ["Kubernetes", "Helm", "ArgoCD"] })]);

  it("lists follow_up_concepts, not the record's whole open list", async () => {
    serve({
      row: partialRow(),
      turns: [
        {
          complete: false,
          question: "And ArgoCD — did you run it?",
          choices: null,
          follow_up_concepts: ["ArgoCD"],
          cluster_coverage: {
            cluster_id: "k8s", coverage: "partly_covered",
            open_concepts: ["Kubernetes", "Helm", "ArgoCD"], budget_remaining: 1,
          },
        },
      ],
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() => within(card("k8s")).getByTestId("gap-question"));
    await answer("k8s", "I ran our clusters and packaged every service as a chart.");

    await waitFor(() =>
      expect(within(card("k8s")).getByTestId("gap-follow-up-label")).toHaveTextContent(
        "gaps.followUpLabel:ArgoCD",
      ),
    );
    expect(within(card("k8s")).getByTestId("gap-follow-up-label")).not.toHaveTextContent("Helm");
  });

  it("falls back to the record's open list when the turn carries no follow_up_concepts", async () => {
    serve({
      row: partialRow(),
      turns: [
        {
          complete: false,
          question: "Anything more specific?",
          choices: null,
          cluster_coverage: {
            cluster_id: "k8s", coverage: "partly_covered",
            open_concepts: ["Helm", "ArgoCD"], budget_remaining: 1,
          },
        },
      ],
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() => within(card("k8s")).getByTestId("gap-question"));
    await answer("k8s", "Kubernetes in production.");

    await waitFor(() =>
      expect(within(card("k8s")).getByTestId("gap-follow-up-label")).toHaveTextContent(
        "gaps.followUpLabel:Helm, ArgoCD",
      ),
    );
  });

  it("a resumed follow-up keeps its own label", async () => {
    serve({
      row: analysis([
        cl("k8s", {
          gaps: ["Helm", "ArgoCD"],
          outcome: outcome(1, ["Kubernetes"]),
          coverage: "partly_covered",
          budget_remaining: 1,
        }),
      ]),
      session: () => ({
        status: 200,
        body: {
          session_id: "s-waiting", question: "And ArgoCD?", choices: null, resumed: true,
          follow_up_concepts: ["ArgoCD"],
        },
      }),
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() =>
      expect(within(card("k8s")).getByTestId("gap-follow-up-label")).toHaveTextContent(
        "gaps.followUpLabel:ArgoCD",
      ),
    );
  });
});

describe("ADR-089 cl. 8 — an older analysis read never undoes a newer one", () => {
  it("a follow-up's slow re-read landing after the completion refresh is ignored", async () => {
    let releaseSlowRead: () => void = () => {};
    let getCount = 0;
    const stale = analysis([cl("k8s", { gaps: ["Helm"], outcome: outcome(1, ["Kubernetes"]), coverage: "partly_covered", budget_remaining: 1 })]);
    const server: Server = {
      row: analysis([cl("k8s", { gaps: ["Kubernetes", "Helm"] })]),
      turns: [
        {
          complete: false,
          question: "And Helm?",
          cluster_coverage: { cluster_id: "k8s", coverage: "partly_covered", open_concepts: ["Helm"], budget_remaining: 1 },
        },
        { complete: true },
      ],
      refreshed: analysis([
        cl("k8s", { gaps: [], outcome: outcome(2, ["Kubernetes", "Helm"]), coverage: "covered", budget_remaining: 0 }),
      ]),
    };
    const fetchMock = serve(server);
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/job/j1/gaps") && (init?.method ?? "GET") === "GET") {
        getCount += 1;
        if (getCount === 2) {
          // The follow-up turn's re-read: held until after the refresh landed.
          await new Promise<void>((resolve) => (releaseSlowRead = resolve));
          return { ok: true, status: 200, json: async () => stale } as Response;
        }
      }
      return base(input, init);
    });

    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() => within(card("k8s")).getByTestId("gap-answer-textarea"));
    await answer("k8s", "Ran Kubernetes for three years.");
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-question")).toHaveTextContent("And Helm?"));
    await answer("k8s", "Wrote our own charts.");
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-resolved")).toBeInTheDocument());

    releaseSlowRead();
    await new Promise((r) => setTimeout(r, 20));
    // Still the refreshed (newer) row, not the stale partial one.
    expect(card("k8s")).toHaveAttribute("data-coverage", "covered");
    expect(getCount).toBe(2);
  });
});

describe("ADR-090 cl. 8 — a stale analysis says so and re-checks only on request", () => {
  it("a fresh analysis shows no hint", async () => {
    serve({ row: analysis([cl("k8s")], { inputs_changed: false }) });
    await renderPage();
    await waitFor(() => card("k8s"));
    expect(screen.queryByTestId("gaps-stale-hint")).not.toBeInTheDocument();
  });

  it("a stale analysis is shown as stored, never re-run on load; one click re-checks and replaces it", async () => {
    const fetchMock = serve({
      row: analysis([cl("k8s")], { match_score: 0.5, inputs_changed: true }),
      refreshed: analysis([cl("k8s"), cl("new-one", { label: "Appended cluster" })], {
        match_score: 0.7,
        inputs_changed: false,
      }),
    });
    await renderPage();
    const hint = await waitFor(() => screen.getByTestId("gaps-stale-hint"));
    expect(hint).toHaveTextContent("gaps.inputsChangedTitle");
    expect(screen.getByTestId("gaps-stale-detail")).toHaveTextContent("gaps.inputsChangedBody");
    expect(calls(fetchMock, (u, m) => u.endsWith("/gaps/refresh") && m === "POST")).toHaveLength(0);

    fireEvent.click(screen.getByTestId("gaps-recheck"));
    await waitFor(() => expect(card("new-one")).toBeInTheDocument());
    expect(calls(fetchMock, (u, m) => u.endsWith("/gaps/refresh") && m === "POST")).toHaveLength(1);
    expect(screen.queryByTestId("gaps-stale-hint")).not.toBeInTheDocument();
  });

  it("while a card holds a micro-session the re-check is disabled and says why", async () => {
    const fetchMock = serve({ row: analysis([cl("a"), cl("b")], { inputs_changed: true }) });
    await renderPage();
    fireEvent.click(await waitFor(() => card("a")));
    await waitFor(() => within(card("a")).getByTestId("gap-question"));

    const button = screen.getByTestId("gaps-recheck");
    expect(button).toBeDisabled();
    expect(screen.getByTestId("gaps-stale-detail")).toHaveTextContent("gaps.recheckLockedHint");
    fireEvent.click(button);
    expect(calls(fetchMock, (u, m) => u.endsWith("/gaps/refresh") && m === "POST")).toHaveLength(0);

    fireEvent.click(within(card("a")).getByText("common.cancel"));
    await waitFor(() => expect(screen.getByTestId("gaps-recheck")).not.toBeDisabled());
  });

  it("a failed re-check says so and keeps the hint", async () => {
    const fetchMock = serve({ row: analysis([cl("k8s")], { inputs_changed: true }) });
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith("/gaps/refresh")) {
        return { ok: false, status: 504, statusText: "", json: async () => ({}) } as Response;
      }
      return base(input, init);
    });
    await renderPage();
    fireEvent.click(await waitFor(() => screen.getByTestId("gaps-recheck")));
    await waitFor(() =>
      expect(screen.getByTestId("gaps-stale-detail")).toHaveTextContent("gaps.recheckFailed"),
    );
    expect(screen.getByTestId("gaps-stale-hint")).toBeInTheDocument();
    expect(screen.getByTestId("gaps-recheck")).not.toBeDisabled();
  });
});

// ---------------------------------------------------------------------------
// Hazelnut b3 #789 (UX audit 2026-10-20, mock F1-1 b) — one profile line, one
// requirement bar from the ledger, the decision above the topics, the
// posting's sentence labelled.
// ---------------------------------------------------------------------------

describe("#789 gaps page re-cut", () => {
  function mockRecut(profile: Record<string, unknown[]>) {
    const gaps = {
      id: "ga1",
      match_score: 0.44,
      category_a: ["SAP"],
      category_b: [],
      category_c: ["MES"],
      strengths: [],
      gap_clusters: [
        {
          id: "cl-p", label: "Produktion", category: "C", gaps: ["MES"], jd_skills: ["MES"],
          jd_context: "Die Stelle verantwortet die Produktion.",
          outcome: { asked: 0, covered: [], declined: [], session_ids: [] },
          coverage: "open", budget_remaining: 2,
          member_statuses: [{ member: "MES", status: "gap" }],
        },
      ],
      keyword_ledger: [
        { concept: "SAP", fit_weight: 1, status: "direct" },
        { concept: "Lean", fit_weight: 1, status: "partial" },
        { concept: "MES", fit_weight: 1, status: "gap" },
        { concept: "OEE", fit_weight: 1, status: "gap" },
        { concept: "PP/MM", fit_weight: 0, status: "gap" },
      ],
    };
    global.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/flow/f1/state")) {
        return { ok: true, json: async () => ({
          flow_id: "f1", job_id: "j1", user_type: "new", current_step: "gap_analysis",
          available_actions: {}, job_summary: { role_title: "Leiter Operations" },
          application_id: null, created_at: FLOW_CREATED_AT,
        }) } as Response;
      }
      if (url.endsWith("/api/job/j1")) {
        return { ok: true, json: async () => ({ role_title: "Leiter Operations", company_name: "Rheinwerk", required_skills: [], nice_to_have_skills: [] }) } as Response;
      }
      if (url.includes("/api/job/j1/gaps")) return { ok: true, json: async () => gaps } as Response;
      if (url.includes("/api/profile/changes")) {
        return { ok: true, json: async () => ({ enrichment_history: [], pending_conflicts: [] }) } as Response;
      }
      if (url.includes("/api/profile")) {
        return { ok: true, json: async () => ({ profile, stats: { positions: 3, projects: 0, certifications: 0, data_points: 33 } }) } as Response;
      }
      return { ok: false, status: 404, json: async () => ({}) } as Response;
    }) as unknown as typeof fetch;
  }

  it("one profile line: non-zero sections only, no data points, no big zero tiles", async () => {
    mockRecut({ work_experience: [{}, {}, {}], education: [{}, {}, {}], skills: [{}], projects: [], certifications: [] });
    await renderPage();
    const line = await screen.findByTestId("profile-summary-line");
    await waitFor(() => expect(line).toHaveTextContent("gaps.profilePositions"));
    expect(line).toHaveTextContent("gaps.profileEducation");
    expect(line).toHaveTextContent("gaps.profileSkills");
    expect(line.textContent).not.toContain("gaps.profileProjects");
    expect(line.textContent).not.toContain("gaps.profileCertifications");
    expect(document.body.textContent).not.toContain("gaps.statDataPoints");
    expect(document.body.textContent).not.toContain("gaps.statProjects");
  });

  it("the requirement bar partitions the ledger's fit-weighted rows; keyword-only terms are not counted", async () => {
    mockRecut({});
    await renderPage();
    const bar = await screen.findByTestId("requirement-bar");
    const segs = bar.querySelectorAll("div[aria-hidden] > span");
    // 4 requirements (PP/MM is keyword-only): 1 shown, 1 likely, 0 declined
    expect((segs[0] as HTMLElement).style.width).toBe("25%");
    expect((segs[1] as HTMLElement).style.width).toBe("25%");
    expect((segs[2] as HTMLElement).style.width).toBe("0%");
    expect(screen.getByTestId("req-open")).toHaveTextContent("gaps.reqOpen");
    expect(screen.getByTestId("req-likely")).toBeInTheDocument();
    expect(screen.queryByTestId("req-declined")).toBeNull();
    // the old competing counts are gone
    expect(document.body.textContent).not.toContain("gaps.gapsIdentified");
    expect(document.body.textContent).not.toContain("gaps.gapsToAddress");
  });

  it("the decision sits in the match card, above the topics; explore/cancel live at the end", async () => {
    mockRecut({});
    await renderPage();
    const matchCard = await screen.findByTestId("match-card");
    const bar = screen.getByTestId("gaps-decision-bar");
    expect(matchCard.contains(bar)).toBe(true);
    expect(bar.contains(screen.getByTestId("interview-button"))).toBe(true);
    expect(bar.contains(screen.getByTestId("generate-cv-button"))).toBe(true);
    const section = screen.getByTestId("gaps-section");
    expect(bar.compareDocumentPosition(section) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const tertiary = screen.getByTestId("gaps-tertiary-actions");
    expect(bar.contains(tertiary)).toBe(false);
    expect(tertiary).toHaveTextContent("gaps.exploreProfile");
    expect(section.compareDocumentPosition(tertiary) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("the theme card labels the posting's sentence as what the role expects", async () => {
    mockRecut({});
    await renderPage();
    const ctx = await screen.findByTestId("gap-jd-context");
    expect(ctx).toHaveTextContent("gaps.jdContextLabel");
    expect(ctx).toHaveTextContent("Die Stelle verantwortet die Produktion.");
  });
});

// ---------------------------------------------------------------------------
// R2-3 (ruling G-1, ADR-016 amended 2026-10-24) — a finished flow reopens the
// interview from the gap view; the documents stay; nothing reads as engineer text.
// ---------------------------------------------------------------------------

describe("R2-3 — the gap view on a finished application", () => {
  it("offers 'take the interview now' + 'go to my documents' with the documents-stay note", async () => {
    mockApis({ userType: "returning", jobId: "j1", categoryC: ["Kafka"], currentStep: "complete" });
    await renderPage();

    expect(screen.getByTestId("gaps-reopen-note").textContent).toBe("gaps.reopenNote");
    expect(screen.getByTestId("interview-button").textContent).toBe("gaps.reopenInterview");
    expect(screen.getByTestId("generate-cv-button").textContent).toBe("gaps.goToDocuments");
    // The M7 skip cost line is about skipping — it does not belong here.
    expect(screen.queryByTestId("generate-cv-skip-cost")).not.toBeInTheDocument();
  });

  it("names a reopened interview 'continue' when one was already taken", async () => {
    mockApis({
      userType: "returning", jobId: "j1", categoryC: ["Kafka"],
      currentStep: "complete", interviewSummary: { status: "complete" },
    });
    await renderPage();
    expect(screen.getByTestId("interview-button").textContent).toBe("gaps.reopenInterviewContinue");
  });

  it("'go to my documents' opens the CV page WITHOUT an advance (complete → cv_generation is refused)", async () => {
    mockApis({ userType: "returning", jobId: "j1", categoryC: ["Kafka"], currentStep: "complete" });
    await renderPage();
    fireEvent.click(screen.getByTestId("generate-cv-button"));
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/flow/f1/cv"));
    const calls = (global.fetch as ReturnType<typeof vi.fn>).mock.calls.map((c) => String(c[0]));
    expect(calls.some((u) => u.includes("/advance"))).toBe(false);
  });

  it("the interview reopen advances into 'interview' with the session id and opens the interview", async () => {
    mockApis({ userType: "returning", jobId: "j1", categoryC: ["Kafka"], currentStep: "complete" });
    await renderPage();
    fireEvent.click(screen.getByTestId("interview-button"));
    await waitFor(() => expect(mockPush).toHaveBeenCalledWith("/flow/f1/interview"));
    const adv = (global.fetch as ReturnType<typeof vi.fn>).mock.calls.find((c) =>
      String(c[0]).includes("/advance"),
    );
    expect(JSON.parse((adv![1] as RequestInit).body as string)).toEqual({ step: "interview", artifact_id: "s1" });
  });

  it("a refused advance is said beside the buttons in the UI language — never 'Invalid step. Allowed:'", async () => {
    mockApis({
      userType: "returning", jobId: "j1", categoryC: ["Kafka"],
      currentStep: "complete", advanceStatus: 409,
    });
    await renderPage();
    fireEvent.click(screen.getByTestId("interview-button"));
    const err = await screen.findByTestId("gaps-advance-error");
    expect(err.textContent).toBe("gaps.interviewOpenFailed");
    expect(screen.getByTestId("gaps-decision-bar").contains(err)).toBe(true);
    expect(document.body.textContent).not.toContain("Invalid step");
    expect(mockPush).not.toHaveBeenCalled();
  });

  it("before the CV step the page keeps 'start the interview' and the skip cost line", async () => {
    mockApis({ userType: "returning", jobId: "j1", categoryC: ["Kafka"] });
    await renderPage();
    expect(screen.getByTestId("interview-button").textContent).toBe("gaps.startInterview");
    expect(screen.queryByTestId("gaps-reopen-note")).not.toBeInTheDocument();
    expect(screen.getByTestId("generate-cv-skip-cost")).toBeInTheDocument();
  });
});

// R2-10 (ruling F1-2) — a topic of posting terms only is never a card.
describe("R2-10 — topics are requirements", () => {
  it("does not list a cluster the server marks requirement_topic=false", async () => {
    mockApis({
      userType: "returning",
      jobId: "j1",
      categoryC: ["Kafka"],
      clusters: [
        { id: "cl-k", label: "Kafka", category: "C", gaps: ["Kafka"], jd_skills: ["Kafka"], jd_context: "" },
        {
          id: "cl-c", label: "Commerce Domain", category: "C", gaps: ["E-commerce"],
          jd_skills: ["E-commerce"], jd_context: "", requirement_topic: false,
        },
      ],
    });
    await renderPage();
    const labels = screen.getAllByTestId("gap-cluster-card").map((el) => el.textContent ?? "");
    expect(labels.some((l) => l.includes("Kafka"))).toBe(true);
    expect(labels.some((l) => l.includes("Commerce Domain"))).toBe(false);
  });
});

describe("UAT-2b/2c — an answer idea's button reads its ask, a click inserts its text", () => {
  it("shows the ask, inserts the statement, and leads in once with the unmentioned-concept line", async () => {
    serve({
      row: analysis([cl("k8s", { gaps: ["Kubernetes", "Helm"] })]),
      session: () => ({
        status: 200,
        body: {
          session_id: "s1",
          question: "Q1?",
          choices: ["As platform lead I also wrote Helm charts.", "Plain statement without an ask."],
          choice_asks: ["As platform lead, did you also write Helm charts?", null],
          choice_unmentioned: ["Helm"],
        },
      }),
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-question")).toHaveTextContent("Q1?"));
    const buttons = within(card("k8s")).getAllByTestId("gap-choice");
    expect(buttons.map((b) => b.textContent)).toEqual([
      "As platform lead, did you also write Helm charts?",
      "Plain statement without an ask.",
    ]);
    expect(within(card("k8s")).getAllByTestId("choice-lead-in")).toHaveLength(1);
    expect(within(card("k8s")).getByTestId("choice-lead-in")).toHaveTextContent("gaps.choiceLeadUnmentioned");
    fireEvent.click(buttons[0]);
    expect(within(card("k8s")).getByTestId("gap-answer-textarea")).toHaveValue("As platform lead I also wrote Helm charts.");
  });
});

describe("#856 (M-5a) — the no-figure switch under a gap question", () => {
  const msgBodies = (fm: ReturnType<typeof vi.fn>) =>
    calls(fm, (u, m) => /\/api\/session\/[^/]+\/message$/.test(u) && m === "POST").map(([, init]) =>
      JSON.parse(String((init as RequestInit).body)),
    );
  const open = async (session: Json) => {
    const fm = serve({
      row: analysis([cl("k8s")]),
      session: () => ({ status: 200, body: { session_id: "s1", question: "Q1?", choices: null, ...session } }),
      turns: [
        { complete: false, question: "Q2?", no_figure_allowed: true, no_figure_recorded: { recorded: true, works: ["Acme"], reason: null } },
        { complete: false, question: "Q3?", no_figure_allowed: true },
      ],
    });
    await renderPage();
    fireEvent.click(await waitFor(() => card("k8s")));
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-question")).toBeInTheDocument());
    return fm;
  };

  it("renders no chip unless the backend says no_figure_allowed", async () => {
    await open({ no_figure_allowed: false });
    expect(within(card("k8s")).queryByTestId("no-figure-chip")).toBeNull();
  });

  it("sends no_figure:true with the text unchanged, resets after the send, shows the receipt", async () => {
    const fm = await open({ no_figure_allowed: true });
    const chip = within(card("k8s")).getByTestId("no-figure-chip");
    expect(chip).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(chip);
    expect(chip).toHaveAttribute("aria-pressed", "true");
    await answer("k8s", "Ich habe Kubernetes betrieben.");
    await waitFor(() => expect(within(card("k8s")).getByTestId("gap-question")).toHaveTextContent("Q2?"));
    expect(msgBodies(fm)[0]).toEqual({ message: "Ich habe Kubernetes betrieben.", no_figure: true });
    expect(within(card("k8s")).getByTestId("no-figure-receipt")).toHaveTextContent("interview.noFigure.noted");
    expect(within(card("k8s")).getByTestId("no-figure-chip")).toHaveAttribute("aria-pressed", "false");
    // the next send without the chip carries no flag
    await answer("k8s", "Noch etwas.");
    await waitFor(() => expect(msgBodies(fm)).toHaveLength(2));
    expect(msgBodies(fm)[1]).toEqual({ message: "Noch etwas." });
  });
});

describe("R2-8 — a requirement rated lower than before is named", () => {
  it("names the requirements, and closing the note hides it for this analysis only", async () => {
    window.localStorage.clear();
    serve({ row: analysis([cl("k8s")], { regraded_requirements: ["Kubernetes", "SAP IS-H"] }) });
    const view = await renderPage();
    const note = await waitFor(() => screen.getByTestId("gaps-regraded-note"));
    expect(note).toHaveTextContent("gaps.regradedNote");
    fireEvent.click(screen.getByTestId("gaps-regraded-close"));
    expect(screen.queryByTestId("gaps-regraded-note")).not.toBeInTheDocument();
    expect(Object.keys(window.localStorage).some((k) => k.includes("regradedSeen"))).toBe(true);
    void view;
  });

  it("stays closed on the next visit", async () => {
    markRegradedNoteSeen("SEEN");
    serve({ row: analysis([cl("k8s")], { id: "SEEN", regraded_requirements: ["Kubernetes"] }) });
    await renderPage();
    await waitFor(() => card("k8s"));
    expect(screen.queryByTestId("gaps-regraded-note")).not.toBeInTheDocument();
  });

  it("a comparison that lowered nothing says nothing", async () => {
    serve({ row: analysis([cl("k8s")], { regraded_requirements: [] }) });
    await renderPage();
    await waitFor(() => card("k8s"));
    expect(screen.queryByTestId("gaps-regraded-note")).not.toBeInTheDocument();
  });
});
