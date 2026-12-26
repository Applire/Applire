// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * ADR-103 (GB-27, SG-13), the web twin of the server's narrowing: the statement check's
 * "not backed" on a skill chip the keyword ledger calls claimable is a group-1 row with
 * the SG-18 line and its reason; a word comparison's miss on such a chip stays "related"
 * (ADR-052 §3, #249). Read from a CAPTURED served response, written by
 * `tests/unit/test_sg2_f_served_claimable_chip.py`, never by hand.
 */
import React from "react";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { withIntl } from "@/lib/test-utils/with-intl";
import { ReviewSurface } from "@/components/document/ReviewSurface";
import { buildDeliveryView, isOpenPointNote, openPointsAtDownload } from "../review-groups";
import type { ATSReport } from "../ats-report";
import type { TruthfulnessReport } from "../truthfulness-display";
import served from "./fixtures/served-claimable-chip-cv.json";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/api/document-review", async (orig) => {
  const actual = await orig<typeof import("@/lib/api/document-review")>();
  return {
    ...actual,
    markWalked: vi.fn().mockResolvedValue({ review_state: null }),
    listStations: vi.fn().mockResolvedValue([]),
  };
});

const atsReport = served.ats.report as unknown as ATSReport;
const truthReport = served.truth as unknown as TruthfulnessReport;
const critic = { ran: true, mount: "cv" as const, advisories: [], dropped_citations: 0 };
const CALL_KEY = "oracle:articulate storyline";
const WORD_KEY = "oracle:moodle";

describe("served CV with a claimable chip the statement check holds", () => {
  const view = buildDeliveryView({ atsReport, truthReport, criticReport: critic, gapClusters: [] });

  it("the card lists every point it counts: the held chip is a group-1 question", () => {
    const notes = view.openPoints!.check.notes ?? [];
    expect(view.openPoints!.count).toBe(notes.filter(isOpenPointNote).length);
    expect(openPointsAtDownload(atsReport, null)).toMatchObject({ open: true, count: 5 });
    const questionKeys = view.questions.map((q) => q.findingKey);
    for (const n of notes.filter((x) => x.finding_key)) expect(questionKeys).toContain(n.finding_key);
    expect(questionKeys).toContain(CALL_KEY);
  });

  it("a word comparison's miss on a claimable chip stays related: no row, no count", () => {
    expect(view.questions.map((q) => q.findingKey)).not.toContain(WORD_KEY);
    expect(JSON.stringify(view.openPoints!.check.notes)).not.toContain("Moodle");
  });

  it("the row shows the SG-18 sentence and the call's reason", () => {
    render(withIntl(
      <ReviewSurface documentKind="cv" documentId="cv-1" atsReport={atsReport} truthReport={truthReport}
        criticReport={critic} gapClusters={[]} onRefresh={vi.fn()} />,
      "de",
    ));
    // the surface shows one point at a time: walk to the chip's card
    const at = () => screen.queryByTestId("review-card")?.getAttribute("data-finding-key");
    const seen = [at()];
    while (at() !== CALL_KEY && !(screen.getByTestId("review-step-next") as HTMLButtonElement).disabled) {
      fireEvent.click(screen.getByTestId("review-step-next"));
      seen.push(at());
    }
    expect(seen).not.toContain(WORD_KEY);
    const card = screen.getByTestId("review-card");
    expect(card.getAttribute("data-finding-key")).toBe(CALL_KEY);
    expect(within(card).getByTestId("review-card-why").textContent).toBe(
      "Dein Profil belegt diese Aussage so nicht. The profile names e-learning projects but no authoring tool.",
    );
  });
});
