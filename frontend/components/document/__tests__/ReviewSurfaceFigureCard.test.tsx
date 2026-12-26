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

import type { FigureOutProposal } from "@/lib/api/document-review";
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
  proposeFigureOut: vi.fn(),
  applyFigureOut: vi.fn(),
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
    // #892: a note with a finding_key shows that question's card as its step.
    notes: texts.map((t) => ({ kind: "code", key: "oracle.figure_placement", subjects: [t], text: t, point: true, finding_key: `oracle:${t.toLowerCase()}` })),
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

  it("#892: the figure point is a step of its own, named in the person's words (the open-points card is gone)", () => {
    render(withIntl(<ReviewSurface {...props([MES])} />, "de"));
    expect(screen.queryByTestId("review-open-points")).toBeNull();
    const step = screen.getByTestId("review-step");
    expect(step.dataset.kind).toBe("question");
    expect(step.dataset.decide).toBe("true");
    expect(screen.getByTestId("review-verdict").textContent).toBe("Punkt 1 von 1");
    expect(step.textContent).toContain("Stellt 30% als Ergebnis von „the work“ dar.");
    expect(step.textContent).not.toContain("oracle.figure_placement");
  });

  it("#892: a figure point without a question of its own is a point step, in the person's words", () => {
    const check = openCheck([MES]);
    (check as unknown as { notes: Array<Record<string, unknown>> }).notes.forEach((n) => delete n.finding_key);
    render(withIntl(<ReviewSurface {...props([MES], { atsReport: ats([check]), truthReport: null })} />, "de"));
    expect(screen.getByTestId("review-step").dataset.kind).toBe("point");
    expect(screen.getByTestId("review-point-text").textContent).toContain(
      "das Ergebnis und seine Zahl stammen aus einer anderen Aussage deines Profils",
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

describe("#856 RULING M-13 — figure out in two steps", () => {
  const LINE = "Connected the production MES with the laboratory systems.";
  const proposal: FigureOutProposal = { offered: true, before: MES, after: LINE, basis: "basis-12345678" };
  const done = { changes: [], still_listed: false, report: null, truthfulness: null, review_state: null };

  async function propose(locale: "de" | "en", p = proposal) {
    api.proposeFigureOut.mockResolvedValue(p);
    render(withIntl(<ReviewSurface {...props([MES])} />, locale));
    fireEvent.click(screen.getByTestId("review-answer-figure-out"));
    await waitFor(() => expect(api.proposeFigureOut).toHaveBeenCalledWith("cv", "cv-1", expect.stringContaining("connected the production mes")));
  }

  it("propose shows the line with Übernehmen / Abbrechen and does not apply", async () => {
    await propose("de");
    expect((await screen.findByTestId("review-figure-out-line")).textContent).toBe(LINE);
    expect(screen.getByTestId("review-figure-out-proposal").textContent).toContain("So würde die Zeile lauten:");
    expect(screen.getByTestId("review-figure-out-apply").textContent).toBe("Übernehmen");
    expect(screen.getByTestId("review-figure-out-cancel").textContent).toBe("Abbrechen");
    expect(api.applyFigureOut).not.toHaveBeenCalled();
    expect(api.takeOut).not.toHaveBeenCalled();
  });

  it("EN copy of the proposal", async () => {
    await propose("en");
    await screen.findByTestId("review-figure-out-proposal");
    expect(screen.getByTestId("review-figure-out-proposal").textContent).toContain("This is how the line would read:");
    expect(screen.getByTestId("review-figure-out-apply").textContent).toBe("Apply");
    expect(screen.getByTestId("review-figure-out-cancel").textContent).toBe("Cancel");
  });

  it("Übernehmen applies the line with its basis", async () => {
    api.applyFigureOut.mockResolvedValue(done);
    await propose("de");
    fireEvent.click(await screen.findByTestId("review-figure-out-apply"));
    await waitFor(() =>
      expect(api.applyFigureOut).toHaveBeenCalledWith("cv", "cv-1", expect.stringContaining("connected"), LINE, "basis-12345678"),
    );
    await waitFor(() => expect(screen.queryByTestId("review-figure-out-proposal")).toBeNull());
  });

  it("Abbrechen returns to the three answers and calls nothing", async () => {
    await propose("de");
    fireEvent.click(await screen.findByTestId("review-figure-out-cancel"));
    expect(screen.queryByTestId("review-figure-out-proposal")).toBeNull();
    expect(screen.getByTestId("review-answer-keep-figure")).toBeTruthy();
    expect(screen.getByTestId("review-answer-figure-out")).toBeTruthy();
    expect(screen.getByTestId("review-answer-remove")).toBeTruthy();
    expect(api.applyFigureOut).not.toHaveBeenCalled();
  });

  it("not offered: failure copy with Entfernen and Ja, passt so; no take-out button", async () => {
    api.takeOut.mockResolvedValue(done);
    api.keepUnreviewed.mockResolvedValue({ review_state: null });
    await propose("de", { offered: false, before: MES, after: null, basis: null });
    expect((await screen.findByTestId("review-figure-out-failed")).textContent).toBe("Die Zahl ließ sich nicht sauber herausnehmen.");
    expect(screen.queryByTestId("review-answer-figure-out")).toBeNull();
    expect(screen.queryByTestId("review-figure-out-proposal")).toBeNull();
    // RULING M-13: the message first, then [Entfernen] [Ja, passt so], in that order.
    const order = [
      screen.getByTestId("review-figure-out-failed"),
      screen.getByTestId("review-answer-remove"),
      screen.getByTestId("review-answer-keep-figure"),
    ];
    for (let i = 1; i < order.length; i++) {
      expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
    fireEvent.click(screen.getByTestId("review-answer-keep-figure"));
    await waitFor(() => expect(api.keepUnreviewed).toHaveBeenCalledWith("cv", "cv-1", true, HASH));
    fireEvent.click(screen.getByTestId("review-answer-remove"));
    await waitFor(() => expect(api.takeOut).toHaveBeenCalled());
  });

  it("EN copy of the failure", async () => {
    await propose("en", { offered: false, before: MES, after: null, basis: null });
    expect((await screen.findByTestId("review-figure-out-failed")).textContent).toBe("The figure could not be taken out cleanly.");
    expect(screen.getByTestId("review-answer-remove").textContent).toContain("Remove");
    expect(screen.getByTestId("review-answer-keep-figure").textContent).toContain("Yes, keep it");
  });

  it("409 proposal_stale drops the proposal and re-reads the card", async () => {
    const { ReviewActionError } = await import("@/lib/api/document-review");
    api.applyFigureOut.mockRejectedValue(new ReviewActionError(409, "proposal_stale"));
    api.rereadReview.mockResolvedValue({ report: ats([openCheck([MES])]), truthfulness: truth(MES), review_state: null });
    await propose("de");
    fireEvent.click(await screen.findByTestId("review-figure-out-apply"));
    await waitFor(() => expect(api.rereadReview).toHaveBeenCalledWith("cv", "cv-1"));
    await waitFor(() => expect(screen.queryByTestId("review-figure-out-proposal")).toBeNull());
    expect(screen.getByTestId("review-answer-figure-out")).toBeTruthy();
    expect(document.body.textContent).not.toContain(LINE);
  });
});
