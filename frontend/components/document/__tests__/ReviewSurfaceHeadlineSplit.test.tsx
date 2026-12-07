// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * GB-20 — the headline names the points to decide (ADR-107: the download always works) and what is only to look at.
 * The counts are ADR-099's (unchanged): the points to decide are the number the download notices,
 * the documents list and the agent door name; the rest of the
 * headline's count is to look at. Served responses: `lib/__tests__/fixtures/served-row-kinds.json`.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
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
const look = () => screen.queryByTestId("review-verdict-look");

describe("GB-20 / ADR-107 — the headline names the points to decide and what is only to look at", () => {
  it("only points to decide: the count, no second line", () => {
    renderKind("truth-points-agent");
    expect(verdict().textContent).toBe("2 points to decide");
    expect(verdict().dataset.count).toBe("2");
    expect(verdict().dataset.decide).toBe("2");
    expect(verdict().dataset.look).toBe("0");
    expect(look()).toBeNull();
  });

  it("both kinds: the points to decide first, then the rest to look at — the two add up to the count", () => {
    renderKind("truth-points-agent+language");
    expect(verdict().textContent).toBe("2 points to decide");
    expect(look()?.textContent).toBe("1 more point to look at");
    expect(verdict().dataset.count).toBe("3");
    expect(Number(verdict().dataset.decide) + Number(verdict().dataset.look)).toBe(3);
  });

  it("only points to look at: the download is ready, never 'needs you before you send'", () => {
    renderKind("language");
    expect(verdict().textContent).toBe("Ready to download");
    expect(look()?.textContent).toBe("1 point to look at");
    expect(verdict().dataset.count).toBe("1");
    expect(verdict().dataset.decide).toBe("0");
  });

  it("de: the founder's wording, singular and plural", () => {
    renderKind("posting-term+employer-sentence", "de");
    expect(verdict().textContent).toBe("1 Punkt zum Entscheiden");
    expect(look()?.textContent).toBe("1 weiterer Punkt zum Ansehen");
  });

  it("de: page cards only — the download is ready, the cards are to look at", () => {
    renderKind("clean", "de", 2);
    expect(verdict().textContent).toBe("Download bereit");
    expect(look()?.textContent).toBe("2 Punkte zum Ansehen");
  });

  it("de: several to look at next to the points to decide", () => {
    renderKind("truth-points-agent+language", "de", 1);
    expect(verdict().textContent).toBe("2 Punkte zum Entscheiden");
    expect(look()?.textContent).toBe("2 weitere Punkte zum Ansehen");
  });

  it("nothing open: today's clear line, no second line", () => {
    renderKind("clean", "de");
    expect(verdict().textContent).toBe("Nichts braucht Dich mehr – das Dokument ist versandbereit.");
    expect(look()).toBeNull();
  });

  it("a lone unverified row: the points to decide never exceed the headline's count", () => {
    renderKind("unverified");
    expect(verdict().dataset.count).toBe("1");
    expect(verdict().dataset.decide).toBe("1");
    expect(verdict().textContent).toBe("1 point to decide");
    expect(look()).toBeNull();
  });
});
