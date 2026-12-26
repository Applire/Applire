// Copyright (C) 2024-2026 Tobias Rosenbaum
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
 * Async CV import (E036 follow-up).
 *
 * A CV upload runs heavy segmented LLM work that, on a slow/output-capped model, used to
 * exceed the request/proxy timeout (504) and silently drop the CV. The backend now runs
 * that work in a background task: POST /api/profile/import-jobs returns a handle (202),
 * GET /api/profile/import-jobs/{id} is polled until ready/failed. This helper hides the
 * POST→poll so callers keep awaiting a single promise that resolves to the same
 * CVUploadResponse the old synchronous /upload returned.
 */

import type { SecondName } from "@/lib/api/secondNames";

/**
 * One incoming CV-import entry the merge's own ops did not carry (#615,
 * ADR-063 amended 2026-08-28). FACTS only — no item here is proof of loss
 * (see the backend's `import_witness.compute_import_not_applied` docstring
 * for the carried-predicate and its named false-positive shapes).
 */
export interface ImportNotAppliedItem {
  section: string | null;
  label: string;
  reason: string;
  /** The stored entry the item was aimed at; `label` is what the document said. */
  entry_label?: string | null;
}

/** An item as the person reads it: the entry, then the text. */
export function notAppliedLabel(item: { label: string; entry_label?: string | null }): string {
  return item.entry_label ? `${item.entry_label}: ${item.label}` : item.label;
}

/**
 * One entry the import recognised as already in the profile under another name
 * (#707 receipt; #717 shows it on the import summary). `basis`: who
 * recognised it — the model, a recorded alternate name, or the closed DE/EN
 * language-name table (a `name_table` pair is a fact and has no undo).
 */
export interface MatchReceiptItem {
  section: string;
  entity_id: string;
  incoming: string;
  existing: string;
  basis?: "model" | "alias" | "name_table";
  aliases_added?: Record<string, string>;
  incoming_entry?: Record<string, unknown> | null;
  undone_at?: string | null;
  /** FS-6 — the candidate answered "Ja, dasselbe"; the question is not asked again. */
  confirmed_at?: string | null;
}

/** FS-6 (ruling V-4 = A) — a binding the import's #801 guard refused: the
 * incoming entry was kept as its own entry, not combined with `existing`. */
export interface KeptSeparateItem {
  section: string;
  entity_id: string;
  incoming: string;
  existing: string;
  reason?: string;
}

/** D-B3V6 (ruling V-3 = A) — a second-source bullet the import's restatement
 * check held back: `text` restates `restates`, a bullet the entry already holds. */
export interface RestatedReceiptItem {
  entity_id: string;
  entity_label?: string | null;
  section: string;
  field: "responsibilities" | "achievements";
  text: string;
  restates: string;
}

/** Subset of the backend CVUploadResponse that callers read; extra fields pass through. */
export interface CVUploadResult {
  profile_id: string | null;
  status: "DRAFT" | "COMPLETE" | "GATED";
  completeness_score: number;
  name_mismatch?: boolean;
  looks_like_cv?: boolean;
  undated_positions?: number;
  gate?: "none" | "not_a_cv" | "name_divergence" | "review_not_run";
  account_name?: string | null;
  cv_name?: string | null;
  staged_id?: string | null;
  /** #615 — "the merge ran AND nothing is known to be missing" vs "the merge
   * ran but the carried-predicate names entries it did not carry". */
  merge_status?: "applied" | "partial";
  not_applied?: ImportNotAppliedItem[];
  /** #717 — the merge's recognised pairs (same receipt the history shows). */
  matched?: MatchReceiptItem[];
  /** D-B3V6 — bullets held back as restatements of a held bullet. */
  restated?: RestatedReceiptItem[];
  /** FS-6 — bindings kept apart (#801 refusals). */
  kept_separate?: KeptSeparateItem[];
  /** #889 — names taken from a CV in the other language. */
  second_names?: SecondName[];
  /** R3-2 = B — the source was longer than one import reads: only the first
   * `read_chars` of `total_chars` characters were extracted. `null` when not. */
  source_truncated?: SourceTruncation | null;
  [key: string]: unknown;
}

export interface SourceTruncation {
  read_chars: number;
  total_chars: number;
}

/**
 * R3-2 = B: the share of an over-long source the import read, as a whole
 * percent kept inside 1..99 (a cut file never reads as "0 %" or "100 %").
 * `null` when nothing was cut or the fact is malformed.
 */
export function sourceTruncatedPercent(t: SourceTruncation | null | undefined): number | null {
  if (!t || !(t.total_chars > 0) || !(t.read_chars >= 0)) return null;
  return Math.min(99, Math.max(1, Math.round((t.read_chars / t.total_chars) * 100)));
}

/** Carries the backend's stable error_code so callers can localize the message. */
export class CVImportError extends Error {
  constructor(
    public readonly errorCode: string | null,
    /** ADR-096: the refusal's renewal day (`renews_on`, ISO) — set on an allowance refusal. */
    public readonly renewsOn: string | null = null,
    /** SG-9: the backend tried the import's merge a second time after a timeout, and that failed too. */
    public readonly retried: boolean = false,
  ) {
    super(errorCode ?? "import_failed");
    this.name = "CVImportError";
  }
}

/** ADR-096 — the allowance refusals the import door answers BEFORE a job exists (409/503). */
const IMPORT_ALLOWANCE_CODES = ["allowance_exhausted", "instance_daily_limit", "plan_required", "allowance_unavailable"] as const;
export type ImportAllowanceCode = (typeof IMPORT_ALLOWANCE_CODES)[number];

export function isImportAllowanceRefusal(code: string | null | undefined): code is ImportAllowanceCode {
  return (IMPORT_ALLOWANCE_CODES as readonly string[]).includes(code ?? "");
}

/**
 * DH item 1 (delivery run 2026-11-25): a refused import cannot succeed on a retry
 * until the month (or the day) turns — only "allowance_unavailable" (the usage could
 * not be counted just now) may work a moment later.
 */
export function importRefusalAllowsRetry(code: ImportAllowanceCode): boolean {
  return code === "allowance_unavailable";
}

/** The refusal of the import door, read from its 409/503 body; null when it is none. */
async function allowanceRefusalOf(res: Response): Promise<CVImportError | null> {
  if (res.status !== 409 && res.status !== 503) return null;
  try {
    const detail = (await res.json())?.detail;
    const code = typeof detail?.error_code === "string" ? detail.error_code : null;
    if (!isImportAllowanceRefusal(code)) return null;
    return new CVImportError(code, typeof detail?.renews_on === "string" ? detail.renews_on : null);
  } catch {
    return null;
  }
}

/**
 * The `processing` catalog key that names an import failure to the user — never the
 * raw backend text. `ocr_unavailable`: an image/scan on an instance without a runnable
 * OCR backend (#789 L12). `file_too_large`: over the 10 MB cap (#789 L13).
 */
export function importErrorMessageKey(
  code: string | null,
  /** SG-9 (v/CONTRACT-IMPORT-RETRY.md): the job's `retried` flag. */
  retried = false,
):
  | "uploadTooLarge"
  | "uploadNeedsKey"
  | "uploadKeyUnreadable"
  | "uploadNoOcr"
  | "uploadTryAgain"
  | "uploadTryAgainRetried"
  | "uploadNotSaved"
  | "uploadFailed" {
  if (code === "file_too_large") return "uploadTooLarge";
  // R2-13 — the merge call failed after its retry; nothing was changed.
  if (code === "not_saved") return "uploadNotSaved";
  // TF-5 — the profile changed twice while this file was merged; nothing was written.
  if (code === "profile_changed") return "uploadNotSaved";
  if (code === "ocr_unavailable") return "uploadNoOcr";
  // ADR-096: no usable AI provider key for this person.
  if (code === "provider_key_required") return "uploadNeedsKey";
  if (code === "provider_key_unreadable") return "uploadKeyUnreadable";
  // RULING SG-9: a timed-out merge is tried once more by the backend; when that
  // failed too, the person is told so. Every other failure keeps its line.
  if (code === "llm_timeout" && retried) return "uploadTryAgainRetried";
  if (code === "llm_truncated" || code === "llm_timeout") return "uploadTryAgain";
  return "uploadFailed";
}

interface StartOptions {
  /**
   * Tells the backend this file is a LinkedIn profile export (#789 L31). A ZIP is a
   * LinkedIn export by construction; a PDF is ambiguous (CV or LinkedIn print), so it
   * only takes the LinkedIn adapter when this is set. Omitted = a CV.
   */
  source?: "linkedin";
  jobId?: string;
  /** The failed import this file stands in for; the backend settles that one (ADR-109). */
  replaces?: string;
  apiBase?: string;
  signal?: AbortSignal;
}

interface PollOptions {
  apiBase?: string;
  /** Poll interval; defaults to 2500ms. */
  pollMs?: number;
  /** Hard ceiling so a never-updating job can't loop forever; defaults to 20 min. */
  maxWaitMs?: number;
  signal?: AbortSignal;
}

type UploadOptions = StartOptions & PollOptions;

function delay(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException("Aborted", "AbortError"));
    const id = setTimeout(resolve, ms);
    signal?.addEventListener(
      "abort",
      () => {
        clearTimeout(id);
        reject(new DOMException("Aborted", "AbortError"));
      },
      { once: true },
    );
  });
}

/**
 * Start an async CV import: POST the file and resolve with the import job's id.
 *
 * Split from the poll (PQ F1) so a multi-file flow can queue EVERY file on the server
 * before any long wait begins — once all POSTs are through, a refresh can no longer
 * lose queued files; the backend finishes the jobs without the client. Rejects with a
 * {@link CVImportError} if the job could not be created.
 */
export async function startCvImport(file: File, opts: StartOptions = {}): Promise<string> {
  const base = opts.apiBase ?? "";
  const form = new FormData();
  form.append("file", file);
  const params = new URLSearchParams();
  if (opts.jobId) params.set("job_id", opts.jobId);
  if (opts.source) params.set("source", opts.source);
  if (opts.replaces) params.set("replaces", opts.replaces);
  const query = params.size > 0 ? `?${params.toString()}` : "";

  const startRes = await fetch(`${base}/api/profile/import-jobs${query}`, {
    method: "POST",
    body: form,
    signal: opts.signal,
  });
  // 413: the REST size cap (backend `file_too_large`) or the reverse proxy's own body
  // limit — either way the file is too big, and the message should say so (#789 L13).
  if (startRes.status === 413) throw new CVImportError("file_too_large");
  if (!startRes.ok) {
    // DH item 1: a refusal of the allowance is not an unreadable file.
    throw (await allowanceRefusalOf(startRes)) ?? new CVImportError("import_failed");
  }
  const { import_id: importId } = (await startRes.json()) as { import_id: string };
  return importId;
}

/**
 * Poll an already-started import job until it finishes.
 *
 * Resolves with the CVUploadResponse on success (including a GATED merge — callers
 * branch on `status === "GATED"`). Rejects with a {@link CVImportError} carrying the
 * backend error_code on a failed import (llm_truncated, llm_timeout, invalid_document…).
 */
export async function pollCvImport(importId: string, opts: PollOptions = {}): Promise<CVUploadResult> {
  const base = opts.apiBase ?? "";
  const pollMs = opts.pollMs ?? 2500;
  const maxWaitMs = opts.maxWaitMs ?? 20 * 60 * 1000;

  const deadline = Date.now() + maxWaitMs;
  for (;;) {
    // Poll immediately (no leading delay) so an already-finished job resolves at once;
    // delay only between subsequent polls.
    const res = await fetch(`${base}/api/profile/import-jobs/${importId}`, { signal: opts.signal });
    if (res.ok) {
      const data = (await res.json()) as {
        status: string;
        error_code: string | null;
        retried?: boolean;
        result: CVUploadResult | null;
      };
      if (data.status === "ready" && data.result) return data.result;
      if (data.status === "failed") throw new CVImportError(data.error_code, null, data.retried === true);
      // pending | processing → keep polling
    }
    if (Date.now() > deadline) throw new CVImportError("import_timeout");
    await delay(pollMs, opts.signal);
  }
}

/**
 * Upload a single CV and resolve once the background import finishes
 * (start + poll in one await — the single-file convenience used by retries
 * and other call sites).
 */
export async function uploadCvAsync(file: File, opts: UploadOptions = {}): Promise<CVUploadResult> {
  const importId = await startCvImport(file, opts);
  return pollCvImport(importId, opts);
}
