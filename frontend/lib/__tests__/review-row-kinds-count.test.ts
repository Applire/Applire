// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * Gate-blockers, Lead H2 (delivery re-probe 2): every row kind the review card can
 * show, and the number each surface names for it — one table, today's behaviour.
 *
 * The served responses are CAPTURED by `tests/unit/test_gb_h2_row_kinds_count.py`
 * (`get_cv_ats_report` / `get_cover_letter_ats_report`), together with the three
 * server counts of the same document: the documents list, the PDF 409 and the
 * agent's `open_points.count`. Never written by hand.
 *
 * Two numbers per kind (ADR-099 am. 2026-11-26, "the one count as it is now defined"):
 *  - `hold`: what holds the download. List = 409 = agent (server) and the download
 *    hint + draft badge (`openPointsAtDownload`, web) name it.
 *  - `headline`: the review headline, the tab badge, the phone badge and the card's
 *    "n von m" (`buildDeliveryView().count`) — the hold's points plus the rows the
 *    person should look at that hold nothing (cl. 3: class A and U rows).
 */
import { describe, expect, it } from "vitest";

import type { ATSReport } from "../ats-report";
import type { ReviewState } from "../api/document-review";
import type { TruthfulnessReport } from "../truthfulness-display";
import { buildDeliveryView, countedOpenRows, headlineSplit, openPointsAtDownload, type DeliveryInputs } from "../review-groups";
import served from "./fixtures/served-row-kinds.json";

type Served = {
  document: "cv" | "cover_letter";
  ats: { report: unknown; review_state: unknown };
  truth: unknown;
  server: { list: number | null; http409: number | null; agent: number | null };
};
const SERVED = served as unknown as Record<string, Served>;

/** What the page adds around the served report (status door, page cards). */
type PageInputs = Pick<DeliveryInputs, "degradation" | "extraCounted" | "pageCardFromPage"> & {
  criticAnswered?: boolean;
};

interface Row {
  /** the served document this row reads */
  from: string;
  page?: PageInputs;
  /** list = 409 = agent; null = nothing holds the download */
  server: number | null;
  /** download hint + draft badge (web); null = no hint, no badge */
  web: number | null;
  /** headline = tab badge = phone badge = "n von m" total */
  headline: number;
  /** what the headline adds to the hold (or why the two differ) */
  why: string;
}

const TABLE: Record<string, Row> = {
  // ── nothing open ──────────────────────────────────────────────────────────
  clean: { from: "clean", server: null, web: null, headline: 0, why: "—" },
  "agent-clean": { from: "agent-clean", server: null, web: null, headline: 0, why: "—" },
  "advice-only": { from: "advice-only", server: null, web: null, headline: 0, why: "advice lines are shown, never counted (DH-1)" },
  "open-card-kept": { from: "open-card-kept", server: null, web: null, headline: 0, why: "kept with \"Passt so\" (X-2b)" },
  "oracle-partial": { from: "oracle-partial", server: null, web: null, headline: 0, why: "partial judgement shown, not counted (item 6)" },
  "residue-regenerate-agent": {
    from: "residue-regenerate-agent", server: null, web: null, headline: 0,
    why: "\"Neu erstellen\" on an agent document shown, not counted (D-AG1, 86f17929)",
  },
  "critic-not-answered-agent": {
    from: "agent-clean", page: { criticAnswered: false }, server: null, web: null, headline: 0,
    why: "\"Neu erstellen\" on an agent document shown, not counted (D-AG1)",
  },
  // ── the hold: every surface names the same number ─────────────────────────
  "truth-points-agent": { from: "truth-points-agent", server: 2, web: 2, headline: 2, why: "—" },
  "posting-term": { from: "posting-term", server: 1, web: 1, headline: 1, why: "—" },
  "open-card": { from: "open-card", server: 2, web: 2, headline: 2, why: "—" },
  "open-card+truth-points": { from: "open-card+truth-points", server: 4, web: 4, headline: 4, why: "each truth point once, in the card" },
  incomplete: { from: "incomplete", server: 2, web: 2, headline: 2, why: "—" },
  "unverified-clean": { from: "unverified-clean", server: 1, web: 1, headline: 1, why: "—" },
  "unverified+truth-points": { from: "unverified+truth-points", server: 6, web: 6, headline: 6, why: "—" },
  // RULING G-2: the letter's review-only call read the delivered letter — "reviewed",
  // held only by a point that holds (a coverage finding is advice, a minor one nothing).
  "letter-review-only-truth": { from: "letter-review-only-truth", server: 1, web: 1, headline: 1, why: "—" },
  "letter-review-only-coverage": {
    from: "letter-review-only-coverage", server: null, web: null, headline: 0,
    why: "coverage finding on the delivered letter: advice (DH-1)",
  },
  "letter-review-only-minor": { from: "letter-review-only-minor", server: null, web: null, headline: 0, why: "observation only" },
  // GB-16 on the review-only verdict: a point whose words are not in the delivered letter
  // (anchor_found false, also after one re-ask) is shown and holds nothing.
  "letter-review-only-unanchored": {
    from: "letter-review-only-unanchored", server: null, web: null, headline: 0,
    why: "both points' words are not in the delivered letter: shown, not held (GB-16)",
  },
  "letter-review-only-one-anchored": {
    from: "letter-review-only-one-anchored", server: 1, web: 1, headline: 1,
    why: "the anchored point holds; the unanchored one is shown",
  },
  // ── the hold's surfaces disagree (today's behaviour, reported; same on main f8221f80):
  //    server = the stored blocking findings (3), web = the changed passages (2),
  //    headline = the one "changed after the last check" row (1).
  unverified: {
    from: "unverified", server: 3, web: 2, headline: 1,
    why: "a lone unverified row: server counts its findings, web its changed passages, headline the row",
  },
  // ── shown AND counted in the headline, nothing holds the download ─────────
  language: { from: "language", server: null, web: null, headline: 1, why: "+1 translate card (A, cl. 3; language is advice, X-3)" },
  "language-agent": { from: "language-agent", server: null, web: null, headline: 1, why: "+1 translate card" },
  "truth-points-agent+language": {
    from: "truth-points-agent+language", server: 2, web: 2, headline: 3,
    why: "+1 translate card (daniel4 8ecc7075: 9 / 10)",
  },
  "employer-sentence": { from: "employer-sentence", server: null, web: null, headline: 1, why: "+1 classified employer sentence (A, cl. 6; never held, #803)" },
  "posting-term+employer-sentence": {
    from: "posting-term+employer-sentence", server: 1, web: 1, headline: 2,
    why: "+1 classified employer sentence next to a held posting term",
  },
  "letter-page-length": { from: "letter-page-length", server: null, web: null, headline: 1, why: "+1 page-length card (A, cl. 7)" },
  "cv-page-card": {
    from: "letter-page-length", page: { extraCounted: 1, pageCardFromPage: true }, server: null, web: null, headline: 1,
    why: "+1 the page's own page-length card; the report row is not a second one (cl. 7)",
  },
  "letter-signature": {
    from: "clean", page: { extraCounted: 1 }, server: null, web: null, headline: 1,
    why: "+1 \"Keine Unterschrift hinterlegt\" (page card, counted: true)",
  },
  "letter-signature+unasked": {
    from: "clean", page: { extraCounted: 2 }, server: null, web: null, headline: 2,
    why: "+1 signature +1 unasked requirements (page cards)",
  },
  "not-run": { from: "not-run", server: null, web: null, headline: 1, why: "+1 terminal review not run (U regenerate)" },
  "residue-regenerate": { from: "residue-regenerate", server: null, web: null, headline: 1, why: "+1 class-F residue of a loop not clean (U regenerate)" },
  "critic-not-answered": { from: "clean", page: { criticAnswered: false }, server: null, web: null, headline: 1, why: "+1 critic did not answer (U regenerate)" },
  "oracle-not-run": { from: "oracle-not-run", server: null, web: null, headline: 1, why: "+1 Oracle did not run (U recheck)" },
  "ats-not-run": { from: "ats-not-run", server: null, web: null, headline: 1, why: "+1 ATS audit did not run (U recheck)" },
  degraded: { from: "clean", page: { degradation: [{ stage: "critic" }] }, server: null, web: null, headline: 1, why: "+1 degraded review" },
  "legacy-failed-check": { from: "legacy-failed-check", server: null, web: null, headline: 1, why: "+1 unclassified failed check (fallback)" },
};

function surfaces(row: Row) {
  const s = SERVED[row.from];
  const report = s.ats.report as ATSReport;
  const reviewState = (s.ats.review_state ?? null) as ReviewState | null;
  const page = row.page ?? {};
  const view = buildDeliveryView({
    atsReport: report,
    truthReport: s.truth as TruthfulnessReport,
    reviewState,
    criticReport:
      page.criticAnswered === false
        ? { ran: false, mount: "cv", advisories: [], dropped_citations: 0 }
        : { ran: true, mount: "cv", advisories: [], dropped_citations: 0 },
    gapClusters: [],
    degradation: page.degradation ?? null,
    extraCounted: page.extraCounted,
    pageCardFromPage: page.pageCardFromPage,
  });
  const hold = openPointsAtDownload(report, reviewState);
  return { s, view, web: hold.open ? hold.count : null };
}

describe("every row kind the card shows: hold and headline, one table", () => {
  it("covers every served document", () => {
    const used = new Set(Object.values(TABLE).map((r) => r.from));
    expect([...used].sort()).toEqual(Object.keys(SERVED).sort());
  });

  it.each(Object.entries(TABLE))("%s", (_kind, row) => {
    const { s, view, web } = surfaces(row);
    // the server doors: documents list = PDF 409 = agent
    expect(s.server).toEqual({ list: row.server, http409: row.server, agent: row.server });
    // the web's download hint and draft badge
    expect(web).toBe(row.web);
    // headline = tab badge = phone badge (one number, `view.count`)
    expect(view.count).toBe(row.headline);
    // "n von m": m = max(view.count, counted question cards) — never more than the headline
    expect(countedOpenRows(view.questions).length).toBeLessThanOrEqual(view.count);
    // the headline never names fewer points than hold the download — except the one
    // lone-unverified shape pinned above
    if (row.from !== "unverified") expect(view.count).toBeGreaterThanOrEqual(row.server ?? 0);
  });

  it("the hold surfaces disagree on exactly one kind", () => {
    const split = Object.entries(TABLE).filter(([, r]) => r.server !== r.web).map(([k]) => k);
    expect(split).toEqual(["unverified"]);
  });

  it("the headline adds to the hold on exactly these kinds", () => {
    const adds = Object.entries(TABLE)
      .filter(([, r]) => r.headline !== (r.server ?? 0))
      .map(([k]) => k)
      .sort();
    expect(adds).toEqual(
      [
        "ats-not-run", "critic-not-answered", "cv-page-card", "degraded", "employer-sentence", "language",
        "language-agent", "legacy-failed-check", "letter-page-length", "letter-signature",
        "letter-signature+unasked", "not-run", "posting-term+employer-sentence", "oracle-not-run", "residue-regenerate",
        "truth-points-agent+language", "unverified",
      ].sort(),
    );
  });
});

describe("GB-20 — the headline's two lines, per row kind", () => {
  it.each(Object.entries(TABLE))("%s", (_kind, row) => {
    const { view, s } = surfaces(row);
    const reviewState = (s.ats.review_state ?? null) as ReviewState | null;
    const split = headlineSplit(view.count, openPointsAtDownload(s.ats.report as ATSReport, reviewState));
    // the two lines add up to the headline's count (ADR-099, unchanged)
    expect(split.decide + split.look).toBe(row.headline);
    // "holds the download" exactly when a server door holds it
    expect(split.decide > 0).toBe(row.server !== null);
    // and it names the hint's number, capped at the headline's count
    expect(split.decide).toBe(Math.min(row.web ?? 0, row.headline));
  });
});
