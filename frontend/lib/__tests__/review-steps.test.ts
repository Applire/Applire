// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * #892 — the review as one sequence, over the report shapes the server really serves
 * (`fixtures/served-row-kinds.json`): every open point is a step, no counted row is lost,
 * and the points to decide come first.
 */
import { describe, expect, it } from "vitest";
import { buildDeliveryView, isOpenPointNote, openPointsAtDownload, unknownState } from "@/lib/review-groups";
import { buildReviewSteps } from "@/lib/review-steps";
import type { ATSReport } from "@/lib/ats-report";
import type { ReviewState } from "@/lib/api/document-review";
import type { TruthfulnessReport } from "@/lib/truthfulness-display";
import served from "./fixtures/served-row-kinds.json";

type Served = { ats: { report: unknown; review_state: unknown }; truth: unknown };
const SERVED = served as unknown as Record<string, Served>;

function build(kind: string, extraKeys: string[] = [], degraded = false) {
  const atsReport = SERVED[kind].ats.report as ATSReport;
  const reviewState = (SERVED[kind].ats.review_state ?? null) as ReviewState | null;
  const view = buildDeliveryView({
    atsReport,
    truthReport: SERVED[kind].truth as TruthfulnessReport,
    criticReport: { ran: true, mount: "cv", advisories: [], dropped_citations: 0 },
    gapClusters: [],
    reviewState,
    extraCounted: extraKeys.length,
  });
  const points = openPointsAtDownload(atsReport, reviewState);
  return { atsReport, view, points, steps: buildReviewSteps(view, points, { extraKeys, letterPage: true, degraded }) };
}

describe.each(Object.keys(SERVED))("%s", (kind) => {
  it("has exactly one step per open point, before every other step", () => {
    const { steps, points } = build(kind, ["a"], true);
    expect(steps.filter((s) => s.decide)).toHaveLength(points.count);
    const firstLook = steps.findIndex((s) => !s.decide);
    expect(steps.slice(firstLook).every((s) => !s.decide)).toBe(true);
    expect(new Set(steps.map((s) => s.key)).size).toBe(steps.length);
  });

  it("loses no open question, unknown check, counted card or open line", () => {
    const { steps, view, atsReport } = build(kind, ["a", "b"], true);
    const keys = new Set(steps.map((s) => s.key));
    for (const q of view.questions.filter((r) => r.status === "open")) expect(keys).toContain(q.findingKey);
    for (const t of view.translate) expect(keys).toContain(t.key);
    for (const f of view.fallback) expect(keys).toContain(f.item.key);
    for (const u of view.unknown.filter((x) => x.counted !== false && !x.acknowledged && unknownState(x) !== "earlierDraft"))
      expect(keys).toContain(u.key);
    if (view.pageLength) expect(keys).toContain(view.pageLength.key);
    expect(keys).toContain("extra-a");
    expect(keys).toContain("extra-b");
    expect(keys).toContain("degradation");
    if (view.openPoints && !view.openPoints.acknowledged) {
      const notes = (atsReport.checks ?? []).find((c) => c.details_key === "terminal-review-open")?.notes ?? [];
      for (const n of notes.filter(isOpenPointNote)) {
        const covered = steps.some((s) => s.decide && ((s.kind === "point" && s.note.text === n.text) || s.key === n.finding_key));
        expect(covered).toBe(true);
      }
    }
  });
});

it("a check that did not run stands before the page's own cards", () => {
  const { steps } = build("ats-not-run", ["signature"]);
  const at = (k: string) => steps.findIndex((s) => s.kind === k);
  expect(at("unknown")).toBeGreaterThanOrEqual(0);
  expect(at("unknown")).toBeLessThan(at("extra"));
});
