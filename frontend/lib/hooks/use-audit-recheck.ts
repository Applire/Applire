// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// Sorbet F-8 (MD-G9 D-4, read side): after a section save the server re-checks the
// saved version in the background, which can take minutes, and the report it serves
// meanwhile still describes the text BEFORE the edit. The read door says so in
// `audit_pending`. While it is true the page must not look "ready": the review tab
// shows its loading state, the download buttons are off with the "still checking"
// line, and the report is read again every few seconds until the re-check settled.
//
// The polling ends when the server answers `audit_pending: false`, when the
// document changes and when the page unmounts. A failed read backs off (3 s → 30 s)
// and is reported as `readFailed` — the page then shows the review's
// "not checked" state, never the old report. A re-check that never reports back
// is bounded server-side (`PENDING_STALE_SECONDS`): the read door then answers
// `false` with the "not re-checked" hold.

import { useCallback, useEffect, useRef, useState } from "react";

export const RECHECK_POLL_MS = 3000;
export const RECHECK_POLL_MAX_MS = 30000;

/** The fields of the ATS-report read the poll looks at. */
export interface RecheckReadBody {
  audit_pending?: boolean;
  [key: string]: unknown;
}

export interface AuditRecheck {
  /** The saved version's re-check is queued or running (or a save just happened). */
  pending: boolean;
  /** The last read while pending failed — show "not checked", never the old report. */
  readFailed: boolean;
  /** A save changed the document: hold "ready" until a read says otherwise. */
  start: () => void;
  /** Feed every successful read of the report door (its `audit_pending`). */
  noteRead: (body: RecheckReadBody | null | undefined) => void;
  /** Feed every failed read of the report door. */
  noteReadFailed: () => void;
}

/**
 * @param reportUrl the document's `/ats-report` read door, or `null` while there is
 *   no ready document (no polling then).
 * @param onSettled called once with the read that answered `audit_pending: false`
 *   after a pending phase — the caller applies it and re-reads its other reports.
 */
export function useAuditRecheck(
  reportUrl: string | null,
  onSettled: (body: RecheckReadBody) => void,
): AuditRecheck {
  // Keyed by the document's read door: a different document starts with nothing pending.
  const [pendingFor, setPendingFor] = useState<string | null>(null);
  const [failedFor, setFailedFor] = useState<string | null>(null);
  const pending = reportUrl !== null && pendingFor === reportUrl;
  const readFailed = pending && failedFor === reportUrl;
  const pendingRef = useRef(false);
  const onSettledRef = useRef(onSettled);
  useEffect(() => {
    onSettledRef.current = onSettled;
    pendingRef.current = pending;
  });

  const setPendingOn = useCallback(
    (next: boolean) => {
      pendingRef.current = next;
      setPendingFor(next ? reportUrl : null);
      if (!next) setFailedFor(null);
    },
    [reportUrl],
  );

  useEffect(() => {
    if (!reportUrl || !pending) return;
    let cancelled = false;
    let delay = RECHECK_POLL_MS;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const res = await fetch(reportUrl);
        if (!res.ok) throw new Error(`read ${res.status}`);
        const body = (await res.json()) as RecheckReadBody;
        if (cancelled) return;
        setFailedFor(null);
        delay = RECHECK_POLL_MS;
        if (body?.audit_pending !== true) {
          pendingRef.current = false;
          setPendingFor(null);
          onSettledRef.current(body);
          return;
        }
      } catch {
        if (cancelled) return;
        setFailedFor(reportUrl);
        delay = Math.min(delay * 2, RECHECK_POLL_MAX_MS);
      }
      if (!cancelled) timer = setTimeout(tick, delay);
    };
    timer = setTimeout(tick, RECHECK_POLL_MS);
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [reportUrl, pending]);

  const start = useCallback(() => setPendingOn(true), [setPendingOn]);
  const noteRead = useCallback(
    (body: RecheckReadBody | null | undefined) => {
      setFailedFor(null);
      setPendingOn(body?.audit_pending === true);
    },
    [setPendingOn],
  );
  const noteReadFailed = useCallback(() => {
    if (pendingRef.current) setFailedFor(reportUrl);
  }, [reportUrl]);

  return { pending, readFailed, start, noteRead, noteReadFailed };
}
