// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import type { Comparison, FileState, ImportFile, ImportStatus } from "@/lib/import-status";

export function importFile(state: FileState, over: Partial<ImportFile> = {}): ImportFile {
  return {
    import_id: over.filename ?? state,
    filename: `${state}.pdf`,
    state,
    error_code: state === "failed" ? "import_failed" : null,
    retried: false,
    gate: state === "question" ? "not_a_cv" : null,
    account_name: null,
    cv_name: null,
    ...over,
  };
}

export function comparison(state: Comparison["state"], over: Partial<Comparison> = {}): Comparison {
  const ready = state === "ready";
  return {
    job_id: "j1",
    flow_id: "f1",
    role_title: "Projektleitung",
    company_name: "Beispielwerk",
    state,
    error_code: null,
    requirements_total: ready ? 12 : null,
    requirements_covered: ready ? 8 : null,
    requirements_open: ready ? 3 : null,
    ...over,
  };
}

/** The status as the server composes it from these files. */
export function importStatus(files: ImportFile[] = [], over: Partial<ImportStatus> = {}): ImportStatus {
  return {
    files,
    read: files.filter((f) => f.state === "read").length,
    total: files.length,
    active: files.some((f) => f.state === "waiting" || f.state === "reading"),
    needs_answer: files.some((f) => f.state === "failed" || f.state === "question"),
    comparisons: [],
    conflicts: 0,
    conflicts_on_end_date: false,
    undated_positions: 0,
    waiting_postings: [],
    guided_step: null,
    ...over,
  };
}
