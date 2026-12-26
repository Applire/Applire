// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The import status (ADR-109 cl. 8): one read view for the dashboard, the
 * profile page and the guided start. The server composes it; nothing here
 * decides what a state means.
 */

import { useCallback, useEffect, useRef, useState } from "react";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ??
  (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export type FileState = "waiting" | "reading" | "question" | "read" | "failed";
export type GuidedStep = "files" | "job" | "job_without_cv" | "reading";

export interface ImportFile {
  import_id: string;
  filename: string;
  state: FileState;
  error_code: string | null;
  retried: boolean;
  gate: "not_a_cv" | "name_divergence" | "review_not_run" | null;
  account_name: string | null;
  cv_name: string | null;
}

export interface Comparison {
  job_id: string;
  flow_id: string | null;
  role_title: string | null;
  company_name: string | null;
  /** `no_profile`: nothing to wait for, a CV or the questions come first. */
  state: "waiting" | "running" | "ready" | "failed" | "no_profile";
  error_code: string | null;
  requirements_total: number | null;
  requirements_covered: number | null;
  requirements_open: number | null;
}

/** A posting of a person without a profile, before comparison and questions. */
export interface WaitingPosting {
  application_id: string;
  job_id: string;
  /** null: noted, not started. */
  flow_id: string | null;
  role_title: string | null;
}

export interface ImportStatus {
  files: ImportFile[];
  read: number;
  total: number;
  active: boolean;
  needs_answer: boolean;
  comparisons: Comparison[];
  conflicts: number;
  conflicts_on_end_date: boolean;
  undated_positions: number;
  /** Only while there is no profile. */
  waiting_postings: WaitingPosting[];
  guided_step: GuidedStep | null;
}

export async function fetchImportStatus(): Promise<ImportStatus> {
  const res = await fetch(`${API_BASE}/api/profile/import-status`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const status = (await res.json()) as ImportStatus;
  if (!Array.isArray(status?.files)) throw new Error("not an import status");
  return status;
}

const JSON_HEADERS = { "Content-Type": "application/json" };

/** A door said no; `code` is its reason, null when it gave none. */
export class RequestRefused extends Error {
  constructor(public readonly code: string | null) {
    super(code ?? "refused");
  }
}

export async function accepted(request: Promise<Response>): Promise<Response> {
  const res = await request;
  if (!res.ok) {
    const code = (await res.json().catch(() => null))?.detail?.error_code;
    throw new RequestRefused(typeof code === "string" ? code : null);
  }
  return res;
}

export const settleFile = (id: string) =>
  accepted(fetch(`${API_BASE}/api/profile/import-jobs/${id}/settle`, { method: "POST" }));

export const answerFile = (id: string, action: "merge" | "discard") =>
  accepted(
    fetch(`${API_BASE}/api/profile/import-jobs/${id}/answer`, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ action }),
    }),
  );

export const closeImportCard = () =>
  accepted(fetch(`${API_BASE}/api/profile/import-status/close`, { method: "POST" }));

export const compareAgain = (jobId: string) =>
  accepted(fetch(`${API_BASE}/api/job/${jobId}/gap-jobs`, { method: "POST" }));

export async function chooseGuidedStart(
  choice: "profile_only" | "without_cv" | "with_cv",
): Promise<ImportStatus> {
  const res = await accepted(
    fetch(`${API_BASE}/api/profile/guided-start`, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ choice }),
    }),
  );
  return (await res.json()) as ImportStatus;
}

/** The one place where a person without a profile gives a CV or answers the questions. */
export const profileStartHref = (applicationId: string) => `/?application=${applicationId}`;

/** Starts a noted application; one that has a flow is left as it is. */
export async function startedFlow(p: Pick<WaitingPosting, "application_id" | "flow_id">): Promise<string> {
  if (p.flow_id) return p.flow_id;
  const res = await accepted(fetch(`${API_BASE}/api/applications/${p.application_id}/start`, { method: "POST" }));
  return ((await res.json()) as { flow_session_id: string }).flow_session_id;
}

/** The questions that build a profile without a CV, for this posting. Returns their page. */
export async function openQuestions(jobId: string, flowId: string): Promise<string> {
  const session = await accepted(
    fetch(`${API_BASE}/api/session`, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ job_id: jobId, mode: "guided" }),
    }),
  );
  const { session_id } = (await session.json()) as { session_id: string };
  await accepted(
    fetch(`${API_BASE}/api/flow/${flowId}/advance`, {
      method: "POST",
      headers: JSON_HEADERS,
      body: JSON.stringify({ step: "interview", artifact_id: session_id }),
    }),
  );
  return `/flow/${flowId}/interview`;
}

export function comparisonOpen(status: ImportStatus): boolean {
  return status.comparisons.some((c) => c.state === "waiting" || c.state === "running");
}

/** The gap view of a finished comparison; it also says how many positions have no dates. */
export function resultHref(status: ImportStatus, c: Comparison): string {
  const query = status.undated_positions > 0 ? `?undated=${status.undated_positions}` : "";
  return c.flow_id ? `/flow/${c.flow_id}/gaps${query}` : "/dashboard";
}

/** What a page keyed on the import has to load again when it changes. */
export function importSignature(status: ImportStatus | null): string {
  if (!status) return "";
  return [
    ...status.files.map((f) => `${f.import_id}:${f.state}`),
    ...status.comparisons.map((c) => `${c.job_id}:${c.state}`),
  ].join("|");
}

/**
 * Polls while something is under way, slowly while it waits for the person
 * (who may answer in another tab), and not at all when nothing is open.
 */
export function useImportStatus({ pollMs = 3000 }: { pollMs?: number } = {}) {
  const [status, setStatus] = useState<ImportStatus | null>(null);
  const [failed, setFailed] = useState(false);
  const alive = useRef(true);
  const latest = useRef(0);

  const refresh = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const next = await fetchImportStatus();
      // An answer that was asked for earlier never replaces a later one.
      if (alive.current && mine === latest.current) {
        setStatus(next);
        setFailed(false);
      }
    } catch {
      if (alive.current && mine === latest.current) setFailed(true);
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void refresh();
    return () => {
      alive.current = false;
    };
  }, [refresh]);

  const working = status !== null && (status.active || comparisonOpen(status));
  const waitsForPerson = status?.files.some((f) => f.state === "question") ?? false;
  const delay = failed
    ? pollMs * 2
    : working
      ? waitsForPerson && !status?.active
        ? pollMs * 5
        : pollMs
      : waitsForPerson
        ? pollMs * 5
        : null;
  useEffect(() => {
    if (delay === null) return;
    const id = setInterval(() => void refresh(), delay);
    return () => clearInterval(id);
  }, [delay, refresh]);

  return { status, failed, refresh, setStatus };
}
