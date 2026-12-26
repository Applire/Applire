// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// tests/oq/sg2-surfaces-fixtures.ts — page.route stubs for the Sorbet SG2-F surfaces
// (desktop and mobile OQ): the review card's headline (GB-20 / RULING SG-4), its optional
// "still missing" note (GB-26 / SG-8), the denial check on the card of stored "no"
// answers and in the interview (GB-22 / SG-2, SG-6), an import tried twice (SG-9), and
// the re-check of a saved edit (F-8).
// Served review payloads come from frontend/lib/__tests__/fixtures/served-row-kinds.json.
// Synthetic personas only; no backend is reached. Not a spec.
import { readFileSync } from "node:fs";
import type { Page, Route } from "@playwright/test";
import { CV_ID as EDIT_CV_ID } from "./edit-tab-stub";

const SERVED = JSON.parse(
  readFileSync(new URL("../../frontend/lib/__tests__/fixtures/served-row-kinds.json", import.meta.url), "utf-8"),
) as Record<string, { document: string; ats: { report: Record<string, unknown>; review_state: unknown }; truth: unknown }>;

export const FLOW_ID = "5c2f0000-0000-0000-0000-000000000001";
export const CV_ID = "5c2f0000-0000-0000-0000-0000000000c1";
const JOB_ID = "5c2f0000-0000-0000-0000-0000000000a1";

export const json = (r: Route, body: unknown, status = 200) =>
  r.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

export const settings = (lang: "de" | "en") => ({
  default_color_profile_id: null,
  default_accent_hex: null,
  ui_language: lang,
  ui_language_explicit: true,
  hide_predownload_notice: false,
  dismissed_explainers: [],
  target_cv_pages: 2,
});

/** Optional screenshots for the run folder (SG2_SHOTS_DIR); a no-op in CI. */
export async function shot(page: Page, name: string) {
  const dir = process.env.SG2_SHOTS_DIR;
  if (dir) await page.screenshot({ path: `${dir}/${name}.png`, fullPage: true });
}

export interface ReviewOpts {
  lang?: "de" | "en";
  /** GB-26: the final review's optional note on the `terminal-review` row. */
  note?: { key: string; subjects: string[] } | null;
}

/** The CV page with one served review payload (`kind` of served-row-kinds.json). */
export async function stubCvReview(page: Page, kind: string, opts: ReviewOpts = {}) {
  const lang = opts.lang ?? "en";
  const s = SERVED[kind];
  const report = structuredClone(s.ats.report) as { checks: Record<string, unknown>[] };
  if (opts.note) {
    let row = report.checks.find((c) => String(c.id).split("#")[0] === "terminal-review");
    if (!row) {
      row = { id: "terminal-review", status: "pass", details_key: "terminal-review-clean", notes: [] };
      report.checks.push(row);
    }
    row.notes = [
      ...((row.notes as unknown[]) ?? []),
      { kind: "note", key: opts.note.key, subjects: opts.note.subjects, text: "diagnostic" },
    ];
  }
  await page.route("**/api/settings", (r) => json(r, settings(lang)));
  await page.route(`**/api/flow/${FLOW_ID}/state`, (r) =>
    json(r, {
      job_id: JOB_ID,
      job_summary: { role_title: "Produktionsleiter" },
      gap_summary: { match_score: 0.71, gaps: [], sections: [] },
      cv_summary: { cv_id: CV_ID, pdf_url: "", expires_at: new Date(Date.now() + 86_400_000).toISOString() },
    }),
  );
  await page.route("**/api/flow/*/advance", (r) => json(r, {}));
  await page.route(`**/api/cv/${CV_ID}/html*`, (r) =>
    r.fulfill({ status: 200, contentType: "text/html", body: "<html><body><h1>Jonas Beispiel</h1><p>Produktionsleiter</p></body></html>" }),
  );
  await page.route(`**/api/cv/${CV_ID}/status`, (r) =>
    json(r, {
      document_language: lang, template: "classic_german", signature_override: null,
      signature_effective: false, signature_available: false,
    }),
  );
  await page.route(`**/api/cv/${CV_ID}/ats-report`, (r) =>
    json(r, { document_id: CV_ID, status: "ready", report, review_state: s.ats.review_state ?? {} }),
  );
  await page.route(`**/api/cv/${CV_ID}/truthfulness-report`, (r) => json(r, { report: s.truth }));
  await page.route(`**/api/cv/${CV_ID}/critic-report`, (r) =>
    json(r, { report: { ran: true, mount: "cv", advisories: [], dropped_citations: 0 } }),
  );
  await page.route(`**/api/cv/${CV_ID}/profile-diff`, (r) => json(r, { items: [], grounded: true }));
  await page.route(`**/api/cv/${CV_ID}/sections`, (r) => json(r, { sections: [], general_gaps: [] }));
  await page.route("**/api/applications/**", (r) => json(r, {}));
  await page.route("**/api/job/*/gaps", (r) =>
    json(r, { category_a: [], category_b: [], category_c: [], gap_clusters: [], keyword_ledger: [] }),
  );
}

// ── GB-22: the card of stored "no" answers ──────────────────────────────────────

const QUOTE = "Senior Backend Engineer, Cargonaut: Python, Django, FastAPI";

export function denialAsk(concept = "Django", state = "contradicted", statement = "") {
  return {
    confirmation_id: `c-${concept}`,
    source: "denial_check",
    question: `Are you sure? Your profile names ${concept}: “${QUOTE}”. Have you worked with ${concept}?`,
    options: [`Right, I never worked with ${concept}`, `No, I did work with ${concept}`],
    question_i18n: {
      de: `Bist Du sicher? Dein Profil nennt ${concept}: „${QUOTE}“. Hast Du mit ${concept} gearbeitet?`,
      en: `Are you sure? Your profile names ${concept}: “${QUOTE}”. Have you worked with ${concept}?`,
    },
    options_i18n: [
      { de: `Stimmt, nie mit ${concept} gearbeitet`, en: `Right, I never worked with ${concept}` },
      { de: `Doch, ich habe mit ${concept} gearbeitet`, en: `No, I did work with ${concept}` },
    ],
    option_keys: ["confirm_no", "worked_with"],
    context: {
      kind: "denial_check", state, concept, quote: QUOTE, statement,
      held_at: [
        { section: "work_experience", entry_id: "we-1", label: "Senior Backend Engineer, Cargonaut", value: concept },
        { section: "skills", entry_id: "sk-1", label: concept, value: concept },
      ],
    },
  };
}

const DENIAL = {
  concept: "Django",
  statement: "Mit Django habe ich nie gearbeitet.",
  source: "interview",
  date: "2026-11-12",
};

function profileWith(metadata: Record<string, unknown>) {
  return {
    id: "profile-sg2",
    profile: {
      personal_info: { name: "Jonas Beispiel" },
      work_experience: [
        {
          id: "we-1", role: "Senior Backend Engineer", company: "Cargonaut",
          start_date: "2019-01", end_date: null, technologies: ["Python", "Django", "FastAPI"],
          achievements: ["Built the booking service."],
        },
      ],
      education: [], skills: [{ id: "sk-1", name: "Django", status: "confirmed" }], languages: [], projects: [],
      metadata,
    },
    completeness: 0.8,
    gaps: [],
    merge_conflicts: [],
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
  };
}

/** States of the card as the server holds them; each answer moves to the next. */
export const DENIAL_STATES = {
  asked: { denied_concepts: [DENIAL], withdrawn_denials: [], pending_confirmations: [denialAsk()], denial_checks: [] },
  confirmedNo: {
    denied_concepts: [DENIAL], withdrawn_denials: [], pending_confirmations: [],
    denial_checks: [{
      id: "dc-1", concept: "Django", state: "confirmed_no", statement: DENIAL.statement, quote: QUOTE,
      demoted_skill_ids: ["sk-1"],
      removed_technologies: [{ section: "work_experience", entry_id: "we-1", index: 1, value: "Django" }],
    }],
  },
  restoredOrTakenBack: {
    denied_concepts: [], pending_confirmations: [],
    withdrawn_denials: [{ ...DENIAL, withdrawn_at: "2026-11-30" }],
    denial_checks: [],
  },
};

export interface ProfileWire {
  resolved: unknown[];
  restored: string[];
}

/** The profile page with the GB-22 card; `start` picks the first state. */
export async function stubDenialProfile(
  page: Page,
  lang: "de" | "en",
  start: keyof typeof DENIAL_STATES = "asked",
): Promise<ProfileWire> {
  const wire: ProfileWire = { resolved: [], restored: [] };
  let state: keyof typeof DENIAL_STATES = start;
  await page.route("**/api/settings", (r) => json(r, settings(lang)));
  await page.route("**/api/profile", (r) => json(r, profileWith(DENIAL_STATES[state])));
  await page.route("**/api/profile/enrichment-history", (r) => json(r, []));
  await page.route("**/api/profile/import-summary", (r) => json(r, { record_id: null }));
  await page.route("**/api/profile/import-jobs**", (r) => json(r, []));
  await page.route("**/api/profile/health", (r) =>
    json(r, { issues: [], completeness: { score: 0.8, gaps: [], field_gaps: [] } }),
  );
  await page.route("**/api/profile/confirmations/resolve", (r) => {
    const body = JSON.parse(r.request().postData() ?? "{}");
    wire.resolved.push(body);
    state = body.chosen_option === "confirm_no" ? "confirmedNo" : "restoredOrTakenBack";
    return json(r, { ok: true });
  });
  await page.route("**/api/profile/denial-checks/*/restore", (r) => {
    wire.restored.push(r.request().url());
    state = "restoredOrTakenBack";
    return json(r, { ok: true });
  });
  return wire;
}

/** The interview's turn that asks the GB-22 question (in flight). */
export function denialCheckTurn(lang: "de" | "en") {
  const ask = denialAsk("Django", "in_flight", "Mit Django habe ich nie gearbeitet.");
  return {
    complete: false,
    question: ask.question_i18n[lang],
    gaps_remaining: 2,
    choices: ask.options_i18n.map((o) => o[lang]),
    current_gap_id: "c-orch",
    addressed_gap_ids: [],
    changes_applied: false,
    denial_recorded: false,
    no_write_receipt: null,
    pending_confirmations: [{
      ...ask,
      question: ask.question_i18n[lang],
      options: ask.options_i18n.map((o) => o[lang]),
    }],
  };
}

// ── SG-9: an import tried twice ─────────────────────────────────────────────────

/** The profile page's import: the job fails on a timeout the backend retried. */
export async function stubImportRetried(page: Page, lang: "de" | "en") {
  await page.route("**/api/settings", (r) => json(r, settings(lang)));
  await page.route("**/api/profile", (r) => json(r, { detail: "Profile not found" }, 404));
  await page.route("**/api/profile/import-summary", (r) => json(r, { record_id: null }));
  await page.route("**/api/profile/enrichment-history", (r) => json(r, []));
  await page.route("**/api/profile/import-jobs/imp-sg9", (r) =>
    json(r, { import_id: "imp-sg9", status: "failed", error_code: "llm_timeout", retried: true, result: null }),
  );
  await page.route("**/api/profile/import-jobs", (r) =>
    r.request().method() === "POST"
      ? json(r, { import_id: "imp-sg9", status: "pending" }, 202)
      : json(r, []),
  );
}

// ── F-8: the re-check of a saved edit (MD-G9 D-4, read side) ─────────────────────

type ServedDoc = { ats: Record<string, unknown> & { report: unknown }; truth: unknown };
const servedDoc = (name: string) =>
  JSON.parse(
    readFileSync(new URL(`../../frontend/lib/__tests__/fixtures/${name}`, import.meta.url), "utf-8"),
  ) as ServedDoc;

export interface RecheckWire {
  /** Every read of the CV's ats-report door, in order: what it answered. */
  reads: Array<"ready" | "pending" | "held" | "down">;
  patches: number;
}

/**
 * The CV page of tests/oq/edit-tab-stub.ts (every call stubbed) with its ats-report
 * door driven through a re-check: a decided ("kept") report until a section save
 * (`afterSave: true`) or from the start, then `pendingReads` reads of
 * `audit_pending: true` carrying the pre-edit report, then the served held report
 * (or, with `failWhilePending`, a 503 on every read after the first pending one).
 * The served payloads are the backend-written fixtures (served-kept-cv.json,
 * served-held-cv.json), so `audit_pending` has the real response shape.
 */
export async function stubCvRecheck(
  page: Page,
  opts: { afterSave: boolean; pendingReads?: number; failWhilePending?: boolean },
): Promise<RecheckWire> {
  const kept = servedDoc("served-kept-cv.json");
  const held = servedDoc("served-held-cv.json");
  const wire: RecheckWire = { reads: [], patches: 0 };
  let pendingLeft = opts.pendingReads ?? 2;
  let started = !opts.afterSave;
  let settled = false;
  await page.route(`**/api/cv/${EDIT_CV_ID}/ats-report`, (r) => {
    if (!started) {
      wire.reads.push("ready");
      return json(r, kept.ats);
    }
    if (opts.failWhilePending && wire.reads.includes("pending")) {
      wire.reads.push("down");
      return json(r, { detail: "unavailable" }, 503);
    }
    if (pendingLeft > 0) {
      pendingLeft -= 1;
      wire.reads.push("pending");
      return json(r, { ...kept.ats, audit_pending: true });
    }
    settled = true;
    wire.reads.push("held");
    return json(r, held.ats);
  });
  await page.route(`**/api/cv/${EDIT_CV_ID}/truthfulness-report`, (r) =>
    json(r, { report: settled ? held.truth : kept.truth }),
  );
  await page.route(`**/api/cv/${EDIT_CV_ID}/sections/*`, (r) => {
    if (r.request().method() !== "PATCH") return r.fallback();
    wire.patches += 1;
    started = true;
    const id = r.request().url().split("/").pop()!;
    return json(r, { html: "<html><body><p>saved</p></body></html>", overrides_applied: [id], resolved_gaps: [] });
  });
  return wire;
}
