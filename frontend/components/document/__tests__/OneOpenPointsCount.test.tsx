// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

/**
 * TF-9 (2026-12-23): the *Prüfung* tab showed 4 while the header and the yellow
 * box showed 2. The tab counted every A and U row (ADR-099 cl. 3); the header and the
 * box the points to decide (ADR-107). One number now: the badges show the points to
 * decide, the header's, the box's and the headline's first line's number; only when
 * none is open do they show the rows to look at, labelled and styled apart.
 *
 * The pieces are composed exactly as the CV and letter pages compose them
 * (`buildDeliveryView().count`, `openPointsAtDownload`, `reviewBadge`), from served
 * report shapes (`lib/__tests__/fixtures/served-row-kinds.json`).
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import en from "@/messages/en.json";
import de from "@/messages/de.json";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }), usePathname: () => "/" }));

import { RefinementSidebar } from "../RefinementSidebar";
import { DocumentIdentityBar } from "../DocumentIdentityBar";
import { OpenPointsInlineNotice } from "../OpenPointsAtDownload";
import { ReviewTabBadge } from "../ReviewTabBadge";
import { ReviewSurface } from "../ReviewSurface";
import { buildDeliveryView, openPointsAtDownload, reviewBadge } from "@/lib/review-groups";
import type { ATSReport } from "@/lib/ats-report";
import type { ReviewState } from "@/lib/api/document-review";
import type { TruthfulnessReport } from "@/lib/truthfulness-display";
import served from "@/lib/__tests__/fixtures/served-row-kinds.json";

type Served = { document: "cv" | "cover_letter"; ats: { report: unknown; review_state: unknown }; truth: unknown };
const SERVED = served as unknown as Record<string, Served>;
const CRITIC = { ran: true, mount: "cv" as const, advisories: [], dropped_citations: 0 };

/** The panel as the CV page builds it: header, tab badge, review body, yellow box. */
function renderPanel(kind: string, extraCounted: number, locale: "de" | "en" = "de") {
  const s = SERVED[kind];
  const atsReport = s.ats.report as ATSReport;
  const truthReport = s.truth as TruthfulnessReport;
  const reviewState = (s.ats.review_state ?? null) as ReviewState | null;
  const downloadPoints = openPointsAtDownload(atsReport, reviewState);
  const draftOpenCount = downloadPoints.open ? downloadPoints.count : null;
  const group1Count = buildDeliveryView({
    atsReport, truthReport, criticReport: CRITIC, gapClusters: [], reviewState, extraCounted,
  }).count;
  const tabBadge = reviewBadge(group1Count, downloadPoints);
  const extraCards = Array.from({ length: extraCounted }, (_, i) => ({ key: `extra-${i}`, counted: true, node: <div>x</div> }));
  return render(
    <NextIntlClientProvider locale={locale} messages={locale === "de" ? de : en}>
      <RefinementSidebar
        matchScore={80}
        collapsed={false}
        onToggleCollapse={vi.fn()}
        identityBar={<DocumentIdentityBar flowId="f" activeDoc="cv" documentLanguage="en" draftOpenCount={draftOpenCount} />}
        tabs={[
          {
            id: "review",
            label: "Prüfung",
            badge: tabBadge ? <ReviewTabBadge badge={tabBadge} /> : undefined,
            body: (
              <ReviewSurface
                documentKind="cv"
                documentId="doc-1"
                atsReport={atsReport}
                truthReport={truthReport}
                reviewState={reviewState}
                criticReport={CRITIC}
                gapClusters={[]}
                extraCards={extraCards}
              />
            ),
          },
        ]}
        pinnedFooter={<OpenPointsInlineNotice info={downloadPoints} />}
      />
    </NextIntlClientProvider>,
  );
}

describe("TF-9 — one count of open points across tab, header and yellow box", () => {
  it("two of each kind (2 to decide, 2 to look at): tab, header, box and headline all say 2", () => {
    renderPanel("truth-points-agent+language", 1);
    const verdict = screen.getByTestId("review-verdict");
    // the surface's own count stays ADR-099's: 2 to decide + 2 to look at
    expect(verdict.dataset.count).toBe("4");
    expect(verdict.dataset.decide).toBe("2");

    const tab = screen.getByTestId("tab-badge-review");
    expect(tab.textContent).toBe("2");
    expect(tab.dataset.kind).toBe("decide");
    expect(tab.getAttribute("aria-label")).toBe("2 Punkte zum Entscheiden");
    expect(screen.getByTestId("document-draft-badge").textContent).toBe("Entwurf · 2 offene Punkte");
    expect(screen.getByTestId("document-download-points").dataset.count).toBe("2");
    expect(verdict.textContent).toBe("2 Punkte zum Entscheiden");
  });

  it("nothing to decide: no draft badge, no box, and the tab shows the rows to look at, labelled apart", () => {
    renderPanel("language", 0);
    expect(screen.queryByTestId("document-draft-badge")).toBeNull();
    expect(screen.queryByTestId("document-download-points")).toBeNull();
    const tab = screen.getByTestId("tab-badge-review");
    expect(tab.textContent).toBe("1");
    expect(tab.dataset.kind).toBe("look");
    expect(tab.getAttribute("aria-label")).toBe("1 Punkt zum Ansehen");
    expect(tab.className).not.toContain("bg-critical-container");
    expect(screen.getByTestId("review-verdict-look").textContent).toBe("1 Punkt zum Ansehen");
  });

  it("nothing open at all: no badge anywhere", () => {
    renderPanel("clean", 0);
    expect(screen.queryByTestId("tab-badge-review")).toBeNull();
    expect(screen.queryByTestId("document-draft-badge")).toBeNull();
    expect(screen.queryByTestId("document-download-points")).toBeNull();
  });

  it("reviewBadge: the points to decide win; the rows to look at only without them", () => {
    expect(reviewBadge(4, { open: true, count: 2 })).toEqual({ kind: "decide", count: 2 });
    expect(reviewBadge(3, { open: false, count: 0 })).toEqual({ kind: "look", count: 3 });
    expect(reviewBadge(0, { open: false, count: 0 })).toBeNull();
    // a lone unverified row: the header and the box name its passages; the tab names them too
    expect(reviewBadge(1, { open: true, count: 3 })).toEqual({ kind: "decide", count: 3 });
  });

  it("TF-9 header: the identity row wraps, so the draft status is never clipped", () => {
    render(
      <NextIntlClientProvider locale="de" messages={de}>
        <DocumentIdentityBar flowId="f" activeDoc="cv" documentLanguage="de" draftOpenCount={2} />
      </NextIntlClientProvider>,
    );
    expect(screen.getByTestId("document-identity-bar").className).toContain("flex-wrap");
    expect(screen.getByTestId("document-draft-badge").className).not.toContain("shrink-0");
  });
});
