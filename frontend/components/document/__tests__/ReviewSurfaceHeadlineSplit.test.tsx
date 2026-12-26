// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * GB-20 — the headline names the points to decide (ADR-107: the download always works) and what is only to look at.
 * The counts are ADR-099's (unchanged): the points to decide are the number the download notices,
 * the documents list and the agent door name; the rest of the
 * headline's count is to look at. Served responses: `lib/__tests__/fixtures/served-row-kinds.json`.
 */
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import type { ReactElement } from "react";
import en from "@/messages/en.json";
import de from "@/messages/de.json";

const api = vi.hoisted(() => ({
  addEvidence: vi.fn(), confirmSupported: vi.fn(), takeOut: vi.fn(), undoDecision: vi.fn(),
  markEdited: vi.fn(), markWalked: vi.fn().mockResolvedValue({ review_state: null }),
}));
vi.mock("@/lib/api/document-review", async (orig) => {
  const actual = await orig<typeof import("@/lib/api/document-review")>();
  return { ...actual, ...api };
});
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }), usePathname: () => "/" }));

import { ReviewSurface } from "../ReviewSurface";
import type { ATSReport } from "@/lib/ats-report";
import type { ReviewState } from "@/lib/api/document-review";
import type { TruthfulnessReport } from "@/lib/truthfulness-display";
import { stepKindsInOrder } from "./review-steps-helpers";
import served from "@/lib/__tests__/fixtures/served-row-kinds.json";

type Served = { document: "cv" | "cover_letter"; ats: { report: unknown; review_state: unknown }; truth: unknown };
const SERVED = served as unknown as Record<string, Served>;

function renderKind(kind: string, locale: "en" | "de" = "en", extraCards = 0) {
  const s = SERVED[kind];
  const ui: ReactElement = (
    <ReviewSurface
      documentKind={s.document === "cover_letter" ? "cover-letter" : "cv"}
      documentId="doc-1"
      atsReport={s.ats.report as ATSReport}
      truthReport={s.truth as TruthfulnessReport}
      reviewState={(s.ats.review_state ?? null) as ReviewState | null}
      criticReport={{ ran: true, mount: "cv", advisories: [], dropped_citations: 0 }}
      gapClusters={[]}
      extraCards={Array.from({ length: extraCards }, (_, i) => ({ key: `extra-${i}`, counted: true, node: <div>x</div> }))}
    />
  );
  return render(<NextIntlClientProvider locale={locale} messages={locale === "en" ? en : de}>{ui}</NextIntlClientProvider>);
}

const verdict = () => screen.getByTestId("review-verdict");
const lookMore = () => screen.queryByTestId("review-look-more");

// #892: the headline sentences and `review-verdict-look` are gone. The verdict is the position line
// ("Point i of n" for the points to decide, "To look at" for the rest); its data-* carry the split.
describe("GB-20 / ADR-107 — the verdict names the points to decide and what is only to look at", () => {
  it("only points to decide: the position line, no way to the rows to look at", () => {
    renderKind("truth-points-agent");
    expect(verdict().textContent).toBe("Point 1 of 2");
    expect(verdict().dataset.count).toBe("2");
    expect(verdict().dataset.decide).toBe("2");
    expect(verdict().dataset.look).toBe("0");
    expect(lookMore()).toBeNull();
    expect(screen.queryByTestId("review-verdict-look")).toBeNull();
  });

  it("both kinds: the points to decide first, then the rest to look at — the two add up to the count", () => {
    renderKind("truth-points-agent+language");
    expect(verdict().textContent).toBe("Point 1 of 2");
    expect(lookMore()?.textContent).toBe("More to look at");
    expect(verdict().dataset.count).toBe("3");
    expect(Number(verdict().dataset.decide) + Number(verdict().dataset.look)).toBe(3);
    expect(verdict().dataset.look).toBe("1");
    // the link jumps to the rows only to look at
    fireEvent.click(lookMore()!);
    expect(verdict().textContent).toBe("To look at");
    expect(screen.getByTestId("review-step").dataset.decide).toBe("false");
    expect(lookMore()).toBeNull();
  });

  it("only points to look at: the position line says it is nothing to decide", () => {
    renderKind("language");
    expect(verdict().textContent).toBe("To look at");
    expect(verdict().dataset.count).toBe("1");
    expect(verdict().dataset.decide).toBe("0");
    expect(screen.getByTestId("review-step").dataset.decide).toBe("false");
    expect(lookMore()).toBeNull();
  });

  it("de: the founder's wording of the position and of the way to the rest", () => {
    renderKind("posting-term+employer-sentence", "de");
    expect(verdict().textContent).toBe("Punkt 1 von 1");
    expect(verdict().dataset.look).toBe("1");
    expect(lookMore()?.textContent).toBe("Noch etwas zum Ansehen");
  });

  it("de: page cards only — the cards are to look at", () => {
    renderKind("clean", "de", 2);
    expect(verdict().textContent).toBe("Zum Ansehen");
    expect(verdict().dataset.look).toBe("2");
    expect(verdict().dataset.decide).toBe("0");
  });

  it("de: several to look at next to the points to decide", () => {
    renderKind("truth-points-agent+language", "de", 1);
    expect(verdict().textContent).toBe("Punkt 1 von 2");
    expect(verdict().dataset.decide).toBe("2");
    expect(verdict().dataset.look).toBe("2");
  });

  it("nothing open: today's clear line, no way to more", () => {
    renderKind("clean", "de");
    expect(verdict().textContent).toBe("Nichts braucht dich mehr – das Dokument ist versandbereit.");
    expect(lookMore()).toBeNull();
  });

  it("a lone unverified row: the points to decide never exceed the headline's count", () => {
    renderKind("unverified");
    expect(verdict().dataset.count).toBe("1");
    expect(verdict().dataset.decide).toBe("1");
    // #892: the row's two changed passages are two steps, as many as the download box names (2);
    // the data attribute stays capped at the row count (1) — the headline's number.
    expect(stepKindsInOrder()).toEqual(["passage", "passage"]);
    expect(verdict().textContent).toBe("Point 1 of 2");
    expect(lookMore()).toBeNull();
  });
});
