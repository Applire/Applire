// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire.
//
// Applire is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// Applire is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with Applire. If not, see <https://www.gnu.org/licenses/>.

/**
 * The ATS report's SHAPE and the two pure helpers that read it.
 *
 * Extracted from `components/cv/ATSChecksPanel.tsx` by E058/US300 so the
 * document review surface (`lib/review-groups.ts`, a pure module) can read the
 * same report without importing a React component — and, more importantly, so
 * the check-id and detail-key rules exist ONCE (ADR-066). `ATSChecksPanel`
 * imports them from here and re-exports the types it used to declare, so every
 * existing `import type { ATSReport } from "@/components/cv/ATSChecksPanel"`
 * keeps working.
 *
 * Nothing here computes anything the backend computes. ADR-081 clause 2: the
 * surface reads the producer's populations, it never recomputes them.
 */

export type ATSCheck = {
  id: string;
  // E057/ADR-079 clause 4: a THIRD status for a check that genuinely cannot
  // be evaluated on this artefact (e.g. the page-length band on a .docx
  // export). Counted in its own bucket by the backend's `_finish()` — never
  // a pass, never a fail.
  status: "pass" | "fail" | "not_applicable";
  details?: string | null;
  // E042 follow-up (ADR-038): machine-readable twin of `details` for bands the
  // frontend localises; `details` stays the EN fallback for legacy reports.
  details_key?: string | null;
  details_params?: Record<string, string | number> | null;
  // E056/ADR-077 clause 5: structured driver for a fail band — currently only
  // {"pinned_facts": N} on the page-length check (N present pinned facts).
  driver?: Record<string, number> | null;
  // #703 (ADR-076 amended 2026-10-07): structured, locale-neutral signals —
  // today only `repeated_demand` on the `terminal-review` check. Absent/null on
  // every report that predates it.
  signals?: CheckSignal[] | null;
  // R2-5 (Hazelnut build 4): the `terminal-review` card's items as data — the
  // surface says them in the UI language. Absent/null on every other check and
  // on every report persisted before it (those keep the EN `details`).
  notes?: CheckNote[] | null;
  // ADR-099 cl. 2 — delivery class of this check's kind (backend finding
  // registry) and the one action a class-A/U row offers. Null/absent on
  // reports persisted before the field = unclassified, never "S".
  delivery_class?: DeliveryClass | null;
  resolver?: string | null;
  /**
   * R-2: on the terminal-review check, the passages changed after the last
   * review verdict and never re-reviewed. Absent/null = not measured.
   */
  unreviewed_changes?: { section_id: string; before: string; after: string }[] | null;
  /** R-2 / ruling P-1: 16-hex content hash of `unreviewed_changes`. */
  unreviewed_changes_hash?: string | null;
  /**
   * `terminal-review-open` (class A, resolver `decide_open`): 16-hex hash of the open
   * blocking points. The server stores a "kept" decision with this as its `basis`.
   */
  open_points_hash?: string | null;
};

/** ADR-099 cl. 2 — F fixed before delivery · A one action · U did not run · S silent. */
export type DeliveryClass = "F" | "A" | "U" | "S";

/** ADR-099 cl. 5 — one claim the generation loop removed or narrowed. */
export type DeliveryRemoval = {
  text: string;
  section?: string | null;
  kind: string;
  finding_key?: string | null;
  narrowed_to?: string | null;
  pinned: boolean;
};

/** ADR-099 cl. 4(d)/5 — null `loop_clean` = no loop ran → F kinds fall back to A/U. */
export type DeliveryState = {
  loop_clean?: boolean | null;
  removals: DeliveryRemoval[];
  /** INTERFACE B-2: the kinds the loop fixed — counted in "N Prüfungen bestanden" (ADR-099 cl. 3). */
  fixed?: string[] | null;
  /** RULING D-AG1: the user's own agent wrote the document (`render_document`) — no Applire loop ran. */
  authored_by_agent?: boolean;
};

/**
 * R2-5 — one item of the `terminal-review` card. `finding` = a point the final
 * reviewer raised (`plain` = its own one-sentence note for the candidate, when it
 * gave one); `code` = a deterministic check still open on the delivered document
 * (`key` = the check id, `subjects` = the names it is about); `note` = something
 * the delivery pipeline did. `key: "more"` + `count` = the rest of a long list.
 */
export type CheckNote = {
  kind: "finding" | "code" | "note";
  key?: string | null;
  subjects?: string[];
  count?: number | null;
  text?: string;
  plain?: string | null;
  // ADR-099 cl. 2 / S11.2 (WP-B interface): this note's kind's delivery class
  // + resolver. Absent on older reports = unclassified.
  delivery_class?: DeliveryClass | null;
  resolver?: string | null;
  /**
   * DH item 2: on a held `terminal-review` check, the server marks each line — `true` =
   * a point of the decision (counted in `details_params.count`), `false` = a code fact
   * still open beside them ("also open", not a point). Absent on older rows.
   */
  point?: boolean;
  /**
   * DH-1 (founder ruling 2026-11-25): the final reviewer's class of a finding —
   * `truth` is a point, `coverage` / `form` are advice (`advice: true`, never a point).
   * Absent on rows stored before the class existed (= truth).
   */
  tag?: string | null;
  advice?: boolean;
  /**
   * GB-16: the document words a final-review finding names, and whether code found them
   * in the delivered document. `anchor_found: false` (also after one re-ask) = the point
   * is shown as advice and holds nothing (ruling T-6: one line under it says so).
   */
  anchor?: string | null;
  anchor_found?: boolean | null;
  /**
   * #871 (ADR-107 cl. 3): `"minor"` on a finding taken from a CLEAN verdict's minor issues —
   * untagged and minor, it is advice, not a point. Absent everywhere else (never inferred
   * from the row's status).
   */
  severity?: string | null;
  /** DH item 2: the group-1 row a truth point is (`oracle:…` / `ats:…`), so it is counted once. */
  finding_key?: string | null;
};

/** #703 — a job term the writing loop demanded in `rounds` of `total_rounds`. */
export type CheckSignal = {
  kind: "repeated_demand";
  term: string;
  rounds: number;
  total_rounds: number;
  in_document: boolean;
  /** `open` = still not in the document; `landed` = it arrived late. */
  weight: "open" | "landed";
};

// E056/ADR-077 clauses 3+5: one fact pin's measured fate on THIS document —
// present in the tailored twin, stale (excluded from generation), or removed
// by a truth floor (hierarchy: truth > pin, never silent). Ship-and-report,
// never a gate.
export type PinnedFactReportEntry = {
  pin_id: string;
  entry_type: string;
  quote: string;
  present: boolean;
  stale: boolean;
  removed_by_truth_floor?: boolean;
  // #580: the job's do-not-claim terms this pinned quote carries — a fact
  // about the quote, never a statement about why the pin is absent. Optional
  // for back-compat with reports persisted before this field existed.
  ledger_conflict?: string[];
};

/** ADR-090 cl. 2 — one matched form of a flagged keyword. */
export type KeywordMatch = { form: string; stem: boolean };

export type ATSReport = {
  checks: ATSCheck[];
  // null/absent = audited without pin context (legacy reports, no pins).
  pinned_facts?: PinnedFactReportEntry[] | null;
  // ADR-099 cl. 4–5 — absent on reports persisted before the field.
  delivery?: DeliveryState | null;
  keywords: {
    present: string[];
    missing: string[];
    // US203 (ADR-048): a missing keyword the candidate HAS per the Keyword Ledger
    // (a surfacing miss — fixable) vs one they genuinely lack (an honest gap, never
    // something to fabricate). Optional for back-compat with legacy reports.
    missing_claimable?: string[];
    missing_honest_gap?: string[];
    // #117 (ADR-048 fourth quadrant): present in the document WITHOUT profile backing —
    // an unsupported claim (truthfulness warning). Optional for back-compat.
    present_unsupported?: string[];
    // F-8 (founder UAT 2026-09-20): present in the document AND denied by the candidate
    // on its Keyword Ledger row. Deliberately NOT part of review group 1 — a denial is
    // something the vault DOES cover, so folding it into "what is in the document my
    // vault does not cover?" would change that group's meaning and its verdict count.
    // Optional for back-compat: absent on a report that predates the field.
    present_denied?: string[];
    // ADR-090 cl. 2: per flagged keyword, the forms from `keyword_present`'s
    // search set that passed `surface_present` on THIS document (`stem` = only
    // through the token-stem fallback). An absent keyword = no data (a report
    // older than the field) → *Show me where* says it could not mark the place.
    present_unsupported_matches?: Record<string, KeywordMatch[]>;
    /** D-4c(a): per flagged term, the audit-normalised sentences that still carry a claim-text match after the employer/title/org-unit masks. Absent = older report. */
    present_unsupported_sentences?: Record<string, string[]>;
    present_denied_matches?: Record<string, KeywordMatch[]>;
    // Build-2 delivery F2 (SF-REVIEW.18): for a `present_unsupported` term that one of
    // the candidate's own recorded denials covers, those denials. The review card
    // shows them and offers no add-to-profile handle. Absent = legacy report / none.
    present_unsupported_denials?: Record<string, string[]>;
    // #803 belt (founder ruling T-2 = B, build 4): letter terms whose every
    // occurrence sits in a sentence naming the employer — listed, but neutral:
    // no add-to-profile exit, not counted in the group-1 headline.
    present_unsupported_employer_sentence?: string[];
    // E048/US266 (#249 option b): EVERY claimable Keyword Ledger entry's surface
    // forms (concept name included), regardless of presence in the document.
    claimable_concepts?: string[];
    // ADR-099 cl. 2 (WP-B interface 0d955fa4): bucket field name → the bucket's
    // delivery class + resolver (registry kinds `keyword:<bucket>`). A term in a
    // narrower bucket (employer sentence, covered by a denial) takes THAT
    // bucket's class. Absent/null on older reports = unclassified.
    delivery?: Record<string, BucketDelivery> | null;
  };
} | null;

/** ADR-099 cl. 2 — a keyword bucket's registry class + resolver. */
export type BucketDelivery = { delivery_class: DeliveryClass; resolver?: string | null };

/** Strip a trailing numeric index: `work-1` → `work`, `body-3` → `body`. */
export const baseId = (id: string): string => id.replace(/-\d+$/, "");

// E042 follow-up (ADR-038): detail keys with a translation under
// `ats.checkDetails`. Only whitelisted keys go through `t()` — an unknown key
// from a newer backend falls back to the EN `details` string instead of
// rendering a raw key path.
export const LOCALIZED_DETAIL_KEYS = new Set([
  "page-length-target",
  // #238 (founder-acceptance F4): an explicit page target the condense loop
  // could not hit — a genuine miss, never dressed up as senior-profile advice.
  "page-length-target-missed",
  "page-length-senior",
  // 786:237: the person chose "keep" on the x+1 card — the length is decided.
  "page-length-kept",
  "page-length-exhausted",
  "page-length-exceeds",
  "page-length-letter",
  // ADR-079 cl. 4 (E057): the .docx export has no intrinsic pagination, so the
  // band is neither pass nor fail.
  "page-length-not-applicable",
  // #391 interim (ADR-076 amendment 4 point 6): measurement-only advisory.
  "skills-weak-vault-tie",
  // 786:47: a letter paragraph opening several sentences on one employer name
  // ({employer, paragraph, count, more}) — advisory, the person decides.
  "employer-repetition",
  // #759: a FAILED document-language check, shown in the review surface's
  // "before you send it" block ({language, count, examples}).
  "document-language-mixed",
  // #790 line L10 (ruling D2-1 = A): present terms the keyword check did not
  // verify across languages ({count, terms}) — a neutral not_applicable row.
  "keyword-other-language",
  // R2-5 (build 4): the terminal-review card's lead sentence, one per state
  // ({count}); its items ride `notes` (TerminalReviewDetail).
  "terminal-review-unverified",
  "terminal-review-unverified-clean",
  "terminal-review-open",
  "terminal-review-unnamed",
  "terminal-review-incomplete",
  "terminal-review-not-run",
  "terminal-review-clean-code-open",
  "terminal-review-observations",
  "terminal-review-clean",
  // DH-1: only advice (coverage / form) is open — served as passed, never held.
  "terminal-review-advice",
]);

/**
 * R2-5 — a `terminal-review` pass that says nothing beyond "clean" is a PASSED
 * check, not an advisory row (the card exists only when there is something to
 * read). A legacy report without the key keeps its EN advisory row.
 */
export function isSilentPass(check: ATSCheck): boolean {
  return (
    check.status === "pass" &&
    (!check.details || (check.details_key === "terminal-review-clean" && !(check.notes?.length ?? 0)))
  );
}

/**
 * Should this check's `details` be rendered through `t()`?
 *
 * The params check matters and is not decoration: next-intl does NOT throw on a
 * missing ICU variable — it renders the raw key path — so a keyed check without
 * params (a partially-migrated persisted report) must take the EN fallback.
 */
export function usesLocalizedDetail(check: ATSCheck): boolean {
  return Boolean(
    check.details_key &&
      check.details_params &&
      LOCALIZED_DETAIL_KEYS.has(check.details_key),
  );
}
