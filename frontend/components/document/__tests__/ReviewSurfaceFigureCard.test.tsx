// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * #856 RULING M-6 (option A) + M-8 (option B) on the review SURFACE: a figure
 * written as the result of other work asks „Hat genau diese Tätigkeit das Ergebnis
 * gebracht?" with three answers — „Ja, passt so" (the document's open-points
 * „Passt so", sent with the basis on the card; with more than one open point it
 * names how many it keeps), „Nein, Zahl herausnehmen" (the figure-out door) and
 * „Entfernen". The label follows the card: 1, 2, and 1 again after a take-out.
 */

import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { ReviewSurface, type ReviewSurfaceProps } from "../ReviewSurface";
import type { ATSReport } from "@/lib/ats-report";
import type { TruthfulnessReport } from "@/lib/truthfulness-display";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const api = vi.hoisted(() => ({
  takeOut: vi.fn(),
  takeFigureOut: vi.fn(),
  keepUnreviewed: vi.fn(),
  rereadReview: vi.fn(),
  markWalked: vi.fn(),
  listStations: vi.fn(),
}));
vi.mock("@/lib/api/document-review", async (orig) => {
  const actual = await orig<typeof import("@/lib/api/document-review")>();
  return { ...actual, ...api };
});

type Verdict = NonNullable<TruthfulnessReport>["claims"][number]["verdict"];
type Check = NonNullable<ATSReport>["checks"][number];

const MES = "Connected the production MES with the laboratory systems; this shortened turnaround by 30%.";
const MAINT = "Introduced maintenance planning for the analysers, which cut their downtime by 25%.";
const HASH = "aaaabbbbccccdddd";

function claim(text: string, i: number, key = "figureOnOtherWork") {
  return {
    claim: { text, location: `work_history[0].bullets[${i}]`, kind: "bullet" },
    verdict: {
      verdict: "misattributed",
      checker: "figure_placement_judgement",
      evidence: [],
      detail: "x",
      detail_key: key,
      detail_params: { figure: i ? "25%" : "30%", work: "the work", result: "the error rate", recorded: "the statement" },
      figures: [i ? "25%" : "30%"],
      delivery_class: "A",
      resolver: "ask_figure_source",
    } as unknown as Verdict,
  };
}

function truth(...texts: string[]): TruthfulnessReport {
  return { version: "2", document_kind: "cv", counts: {}, stated_limit: "", claims: texts.map((t, i) => claim(t, i)) };
}

function truthOtherResult(...texts: string[]): TruthfulnessReport {
  return { version: "2", document_kind: "cv", counts: {}, stated_limit: "",
    claims: texts.map((t, i) => claim(t, i, "figureOnOtherResult")) };
}

function openCheck(texts: string[], hash = HASH): Check {
  return {
    id: "terminal-review",
    status: "fail",
    details_key: "terminal-review-open",
    details_params: { count: texts.length },
    delivery_class: "A",
    resolver: "decide_open",
    notes: texts.map((t) => ({ kind: "code", key: "oracle.figure_placement", subjects: [t], text: t, point: true })),
    open_points_hash: hash,
  } as unknown as Check;
}

function ats(checks: Check[]): ATSReport {
  return {
    checks,
    keywords: { present: [], missing: [], missing_claimable: [], missing_honest_gap: [], present_unsupported: [], claimable_concepts: [] },
    delivery: { loop_clean: true, removals: [], fixed: [] },
  } as unknown as ATSReport;
}

function props(texts: string[], over: Partial<ReviewSurfaceProps> = {}): ReviewSurfaceProps {
  return {
    documentKind: "cv",
    documentId: "cv-1",
    atsReport: ats([openCheck(texts)]),
    truthReport: truth(...texts),
    criticReport: { ran: true, mount: "cv", advisories: [], dropped_citations: 0 },
    gapClusters: [],
    onRefresh: vi.fn(),
    ...over,
  };
}

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.markWalked.mockResolvedValue({ review_state: null });
  api.listStations.mockResolvedValue([]);
});

describe("#856 M-6 — the figure card's question and three answers", () => {
  it("DE: the ruled question, „Ja, passt so“ with one open point, „Nein, Zahl herausnehmen“, „Entfernen“", () => {
    render(withIntl(<ReviewSurface {...props([MES])} />, "de"));
    expect(screen.getByTestId("review-card-question").textContent).toBe("Hat genau diese Tätigkeit das Ergebnis gebracht?");
    const keep = screen.getByTestId("review-answer-keep-figure");
    expect(keep.textContent).toContain("Ja, passt so");
    expect(keep.textContent).not.toContain("für alle");
    expect(keep.textContent).toContain("Nur für dieses Dokument.");
    expect(screen.getByTestId("review-answer-figure-out").textContent).toContain("Nein, Zahl herausnehmen");
    expect(screen.getByTestId("review-answer-remove").textContent).toContain("Entfernen");
    expect(screen.queryByTestId("review-stations-loading")).toBeNull();
  });

  it("EN copy", () => {
    render(withIntl(<ReviewSurface {...props([MES])} />, "en"));
    expect(screen.getByTestId("review-card-question").textContent).toBe("Did exactly this work produce that result?");
    expect(screen.getByTestId("review-answer-keep-figure").textContent).toContain("Yes, keep it");
    expect(screen.getByTestId("review-answer-figure-out").textContent).toContain("No, take the figure out");
  });

  it("M-8: with two open points the keep names the count, and sends the card's basis", async () => {
    api.keepUnreviewed.mockResolvedValue({ review_state: null });
    render(withIntl(<ReviewSurface {...props([MES, MAINT])} />, "de"));
    const keep = screen.getByTestId("review-answer-keep-figure");
    expect(keep.textContent).toContain("Ja, passt so – für alle 2 offenen Punkte");
    fireEvent.click(keep);
    await waitFor(() => expect(api.keepUnreviewed).toHaveBeenCalledWith("cv", "cv-1", true, HASH));
  });

  it("the label follows the card: after one point was taken out it reads for one point again", () => {
    const { rerender } = render(withIntl(<ReviewSurface {...props([MES, MAINT])} />, "en"));
    expect(screen.getByTestId("review-answer-keep-figure").textContent).toContain("Yes, keep it – for all 2 open points");
    rerender(withIntl(<ReviewSurface {...props([MES], { atsReport: ats([openCheck([MES], "1111222233334444")]) })} />, "en"));
    const keep = screen.getByTestId("review-answer-keep-figure");
    expect(keep.textContent).toContain("Yes, keep it");
    expect(keep.textContent).not.toContain("for all");
  });

  it("GB-6: a refused keep (stale basis) reads the card again", async () => {
    const { ReviewActionError } = await import("@/lib/api/document-review");
    api.keepUnreviewed.mockRejectedValue(new ReviewActionError(409, "open_points_changed"));
    api.rereadReview.mockResolvedValue({ report: ats([openCheck([MES], "1111222233334444")]), truthfulness: truth(MES), review_state: null });
    render(withIntl(<ReviewSurface {...props([MES, MAINT])} />, "de"));
    fireEvent.click(screen.getByTestId("review-answer-keep-figure"));
    await waitFor(() => expect(api.rereadReview).toHaveBeenCalledWith("cv", "cv-1"));
  });

  it("„Nein, Zahl herausnehmen“ calls the figure-out door with the row's key", async () => {
    api.takeFigureOut.mockResolvedValue({ changes: [], still_listed: false, report: null, truthfulness: null, review_state: null });
    render(withIntl(<ReviewSurface {...props([MES])} />, "de"));
    fireEvent.click(screen.getByTestId("review-answer-figure-out"));
    await waitFor(() => expect(api.takeFigureOut).toHaveBeenCalledWith("cv", "cv-1", expect.stringContaining("connected the production mes")));
    expect(api.takeOut).not.toHaveBeenCalled();
  });

  it("the open-points card names the figure point in the person's words", () => {
    render(withIntl(<ReviewSurface {...props([MES])} />, "de"));
    expect(screen.getByTestId("review-open-points").textContent).toContain(
      "das Ergebnis und seine Zahl stammen aus einer anderen Aussage Deines Profils",
    );
  });
});

describe("#856 RULING M-12 — the card for a figure given for another result", () => {
  const BARE = "Cut the error rate of the interfaces by 30%.";

  it("DE: the ruled question and sentence, the same three answers", () => {
    render(withIntl(<ReviewSurface {...props([BARE], { truthReport: truthOtherResult(BARE) })} />, "de"));
    expect(screen.getByTestId("review-card-question").textContent).toBe("Misst die Zahl genau dieses Ergebnis?");
    expect(document.body.textContent).toContain(
      "Nennt 30% für „the error rate“. Dein Profil nennt die Zahl für ein anderes Ergebnis: „the statement“.",
    );
    expect(screen.getByTestId("review-answer-keep-figure").textContent).toContain("Ja, passt so");
    expect(screen.getByTestId("review-answer-figure-out").textContent).toContain("Nein, Zahl herausnehmen");
    expect(screen.getByTestId("review-answer-remove").textContent).toContain("Entfernen");
  });

  it("EN copy", () => {
    render(withIntl(<ReviewSurface {...props([BARE], { truthReport: truthOtherResult(BARE) })} />, "en"));
    expect(screen.getByTestId("review-card-question").textContent).toBe("Does the figure measure exactly this result?");
    expect(document.body.textContent).toContain("Gives 30% for “the error rate”.");
  });
});
