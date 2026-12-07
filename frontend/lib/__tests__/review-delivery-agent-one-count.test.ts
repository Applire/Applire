// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * Gate-blockers delivery run (2026-11-28), CV c1fab07c: an agent-made CV (the user's
 * own agent via `render_document`) held by 5 open points. The headline and the tab
 * said 6, the download hint, the 409, the documents list and the agent door said 5.
 * The sixth was the `narrative-evidence` residue: a class-F kind whose residue is
 * silent after Applire's writing loop, stamped "Nicht geprüft · Neu erstellen"
 * (U, regenerate) because no loop ran — on an agent's document no Applire loop ever
 * runs (RULING D-AG1). Such a row is shown but not counted: the person cannot clear
 * it on this document and nothing holds it (the fix round 3 item 6 precedent). The
 * clean agent CV b98a92c2 said "1 Punkt braucht Dich, bevor Du sendest" over a
 * download that worked, for the same row.
 */
import { describe, expect, it } from "vitest";

import { buildDeliveryView, openPointsAtDownload, type DeliveryInputs } from "../review-groups";
import type { ATSReport, CheckNote } from "../ats-report";
import type { TruthfulnessReport } from "../truthfulness-display";

const truth: TruthfulnessReport = { version: "2", document_kind: "cv", counts: {}, stated_limit: "", claims: [] };
const point = (i: number): CheckNote => ({ kind: "code", key: "oracle.unbacked", subjects: [`s${i}`], text: `t${i}`, point: true, finding_key: `oracle:t${i}` });

// The row shapes of c1fab07c as the CV door served them.
const TERMINAL = {
  id: "terminal-review", status: "fail", details_key: "terminal-review-open", details_params: { count: 5 },
  delivery_class: "A", resolver: "decide_open", open_points_hash: "86f1f1bd3ce81846",
  notes: [0, 1, 2, 3, 4].map(point),
};
const NARRATIVE = {
  id: "narrative-evidence", status: "fail", details_key: "narrative-evidence-underclaim",
  details_params: { more: 0, absent: "", tagOnly: "Backend engineering", absentCount: 0, tagOnlyCount: 1 },
  driver: { concepts: 1, unconfirmed: 3 }, delivery_class: "U", resolver: "regenerate", open_points_hash: null,
};

function report(checks: unknown[], byAgent: boolean): NonNullable<ATSReport> {
  return {
    checks,
    keywords: { present: [], missing: [], missing_claimable: [], missing_honest_gap: [], present_unsupported: [], claimable_concepts: [] },
    delivery: { loop_clean: null, removals: [], fixed: [], authored_by_agent: byAgent },
  } as unknown as NonNullable<ATSReport>;
}

const inputs = (atsReport: ATSReport, critic: DeliveryInputs["criticReport"] = { ran: true, mount: "cv", advisories: [], dropped_citations: 0 }): DeliveryInputs => ({
  atsReport, truthReport: truth, criticReport: critic, gapClusters: [],
});

describe("one count on an agent-made CV (c1fab07c)", () => {
  it("held: headline 5 = card 5 = the hold's 5; the residue row is still shown", () => {
    const r = report([TERMINAL, NARRATIVE], true);
    const view = buildDeliveryView(inputs(r));
    expect(view.openPoints?.count).toBe(5);
    expect(openPointsAtDownload(r, null)).toMatchObject({ open: true, count: 5 });
    expect(view.count).toBe(5);
    expect(view.unknown.map((u) => u.key)).toContain("check-narrative-evidence");
  });

  it("clean (b98a92c2): nothing holds, nothing is counted", () => {
    const r = report([NARRATIVE], true);
    const view = buildDeliveryView(inputs(r));
    expect(openPointsAtDownload(r, null).open).toBe(false);
    expect(view.count).toBe(0);
    expect(view.unknown).toHaveLength(1);
  });

  it("a critic that did not answer on an agent's document is shown, not counted", () => {
    const view = buildDeliveryView(inputs(report([TERMINAL], true), { ran: false, mount: "cv", advisories: [], dropped_citations: 0 }));
    expect(view.count).toBe(5);
    expect(view.unknown.map((u) => u.key)).toContain("producer-critic");
  });

  it("a row the person can re-check on an agent's document still counts", () => {
    const recheck = { ...NARRATIVE, id: "keyword-coverage", resolver: "recheck", details_key: "keyword-coverage-unchecked" };
    expect(buildDeliveryView(inputs(report([TERMINAL, recheck], true))).count).toBe(6);
  });
});
