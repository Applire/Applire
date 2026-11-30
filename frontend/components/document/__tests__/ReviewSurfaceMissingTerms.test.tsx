// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * GB-26 — a missing posting term is a hint and a note, never a rejection: the final
 * review's `cv.missing_terms` / `letter.missing_terms` note (l/CONTRACT-GB26.md) shows on
 * the review card in any state, as an optional line, and never enters the headline's
 * count or the hold. Served responses: `lib/__tests__/fixtures/served-row-kinds.json`
 * with the note added to the `terminal-review` row.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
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
import { missingTermsNote } from "@/lib/review-groups";
import served from "@/lib/__tests__/fixtures/served-row-kinds.json";

type Served = { document: "cv" | "cover_letter"; ats: { report: unknown; review_state: unknown }; truth: unknown };
const SERVED = served as unknown as Record<string, Served>;

function withNote(kind: string, key: string | null, subjects: string[]) {
  const s = SERVED[kind];
  const report = structuredClone(s.ats.report) as NonNullable<ATSReport>;
  if (key) {
    const row = report.checks.find((c) => c.id.split("#")[0] === "terminal-review")!;
    row.notes = [...(row.notes ?? []), { kind: "note", key, subjects, text: "diagnostic" }];
  }
  return { s, report };
}

function renderKind(kind: string, key: string | null, subjects: string[], locale: "en" | "de" = "en") {
  const { s, report } = withNote(kind, key, subjects);
  render(
    <NextIntlClientProvider locale={locale} messages={locale === "en" ? en : de}>
      <ReviewSurface
        documentKind={s.document === "cover_letter" ? "cover-letter" : "cv"}
        documentId="doc-1"
        atsReport={report}
        truthReport={s.truth as TruthfulnessReport}
        reviewState={(s.ats.review_state ?? null) as ReviewState | null}
        criticReport={{ ran: true, mount: "cv", advisories: [], dropped_citations: 0 }}
        gapClusters={[]}
      />
    </NextIntlClientProvider>,
  );
}

const note = () => screen.queryByTestId("review-missing-terms");
const verdict = () => screen.getByTestId("review-verdict");

describe("GB-26 — the optional 'still missing' note on the review card", () => {
  it("a clean card shows the note under the clear line, and the count stays 0", () => {
    renderKind("clean", "cv.missing_terms", ["Kubernetes", "Terraform"]);
    expect(verdict().dataset.count).toBe("0");
    expect(verdict().textContent).toBe("Nothing needs you any more – the document is ready to send.");
    expect(note()?.textContent).toBe(
      "Optional: these job-posting terms are backed by your profile, and the CV does not use them word for word: Kubernetes, Terraform.",
    );
  });

  it("a held card: the note is shown and adds nothing to the headline or the hold", () => {
    const before = (() => {
      renderKind("open-card", null, []);
      const out = { count: verdict().dataset.count, hold: verdict().dataset.hold };
      document.body.innerHTML = "";
      return out;
    })();
    renderKind("open-card", "cv.missing_terms", ["Kubernetes"]);
    expect(verdict().dataset.count).toBe(before.count);
    expect(verdict().dataset.hold).toBe(before.hold);
    expect(note()?.dataset.key).toBe("cv.missing_terms");
  });

  it("de, letter: the letter's own line in German", () => {
    renderKind("letter-review-only-truth", "letter.missing_terms", ["Intensivpflege"], "de");
    expect(note()?.textContent).toBe(
      "Optional: Diese Begriffe aus der Stellenanzeige belegt Dein Profil, das Anschreiben verwendet sie aber nicht wörtlich: Intensivpflege.",
    );
  });

  it("no note, an empty note, or another note key: nothing is shown", () => {
    renderKind("clean", null, []);
    expect(note()).toBeNull();
    document.body.innerHTML = "";
    renderKind("clean", "cv.missing_terms", ["  "]);
    expect(note()).toBeNull();
    document.body.innerHTML = "";
    renderKind("clean", "letter.limit_cut", ["x"]);
    expect(note()).toBeNull();
  });

  it("the helper de-duplicates the terms and reads only the terminal-review row", () => {
    const { report } = withNote("clean", "cv.missing_terms", ["SAP", "SAP", "MES"]);
    expect(missingTermsNote(report.checks)).toEqual({ key: "cv.missing_terms", terms: ["SAP", "MES"] });
    expect(missingTermsNote([{ id: "other", status: "pass", notes: [{ kind: "note", key: "cv.missing_terms", subjects: ["X"] }] }] as never)).toBeNull();
  });
});
