// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * SG-18 (ADR-103): a statement the statement check holds as "not backed" shows the
 * fixed sentence, then the check's own reason as plain text. Without a reason the
 * sentence stands alone; a reason with markup characters is shown literally.
 */

import React from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { ReviewSurface, type ReviewSurfaceProps } from "../ReviewSurface";
import type { ATSReport } from "@/lib/ats-report";
import type { TruthfulnessReport } from "@/lib/truthfulness-display";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/api/document-review", async (orig) => {
  const actual = await orig<typeof import("@/lib/api/document-review")>();
  return {
    ...actual,
    markWalked: vi.fn().mockResolvedValue({ review_state: null }),
    listStations: vi.fn().mockResolvedValue([]),
  };
});

import { normQuote } from "@/lib/norm-quote";

type Verdict = NonNullable<TruthfulnessReport>["claims"][number]["verdict"];
type Check = NonNullable<ATSReport>["checks"][number];

const STATEMENT = "Led the migration of the billing platform to Kubernetes for 40 services.";

function truth(params: Record<string, string>): TruthfulnessReport {
  return {
    version: "2", document_kind: "cv", counts: {}, stated_limit: "",
    claims: [{
      claim: { text: STATEMENT, location: "work_history[0].bullets[0]", kind: "bullet" },
      verdict: {
        verdict: "unbacked",
        checker: "statement_check",
        evidence: [],
        detail: "Your profile does not back this statement as written.",
        detail_key: "statementNotBacked",
        detail_params: { statement_check: "not_backed", ...params },
        delivery_class: "A",
        resolver: "ask_true",
      } as unknown as Verdict,
    }],
  };
}

function ats(): ATSReport {
  const open = {
    id: "terminal-review", status: "fail", details_key: "terminal-review-open", details_params: { count: 1 },
    delivery_class: "A", resolver: "decide_open",
    notes: [{ kind: "code", key: "oracle.unbacked", subjects: [STATEMENT], text: STATEMENT, point: true, finding_key: `oracle:${normQuote(STATEMENT)}` }],
    open_points_hash: "aaaabbbbccccdddd",
  } as unknown as Check;
  return {
    checks: [open],
    keywords: { present: [], missing: [], missing_claimable: [], missing_honest_gap: [], present_unsupported: [], claimable_concepts: [] },
    delivery: { loop_clean: true, removals: [], fixed: [] },
  } as unknown as ATSReport;
}

function props(params: Record<string, string>): ReviewSurfaceProps {
  return {
    documentKind: "cv", documentId: "cv-1", atsReport: ats(), truthReport: truth(params),
    criticReport: { ran: true, mount: "cv", advisories: [], dropped_citations: 0 },
    gapClusters: [], onRefresh: vi.fn(),
  };
}

describe("SG-18 — the statement check's line on the card", () => {
  it("DE with a reason: the fixed sentence, a space, the reason", () => {
    render(withIntl(<ReviewSurface {...props({
      reason_known: "yes", reason: "Im Profil steht die Migration, aber nicht für 40 Dienste.",
    })} />, "de"));
    expect(screen.getByTestId("review-card-why").textContent).toBe(
      "Dein Profil belegt diese Aussage so nicht. Im Profil steht die Migration, aber nicht für 40 Dienste.",
    );
  });

  it("EN without a reason: the sentence alone, no trailing space", () => {
    render(withIntl(<ReviewSurface {...props({ reason_known: "no", reason: "" })} />, "en"));
    expect(screen.getByTestId("review-card-why").textContent).toBe(
      "Your profile does not back this statement as written.",
    );
  });

  it("a reason with markup characters is shown as text, never as markup", () => {
    const reason = "The profile says <b>12 services</b> & {count} <script>alert(1)</script>";
    render(withIntl(<ReviewSurface {...props({ reason_known: "yes", reason })} />, "en"));
    const why = screen.getByTestId("review-card-why");
    expect(why.textContent).toBe(`Your profile does not back this statement as written. ${reason}`);
    expect(why.querySelector("b")).toBeNull();
    expect(why.querySelector("script")).toBeNull();
  });
});
