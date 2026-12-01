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
//
// Sorbet F-9 (adversarial F3/F8): a read belongs to the save it was requested
// under. Every `start()` opens a new generation; an answer requested under an
// older generation (or for another document) is dropped, so a read that left
// before save 2 can never settle save 2. `start()` also restarts the poll at
// 3 s and clears a failed-read state; a settle handler that throws is not a
// failed read.

import { useCallback, useEffect, useRef, useState } from "react";

export const RECHECK_POLL_MS = 3000;
export const RECHECK_POLL_MAX_MS = 30000;

/** The fields of the ATS-report read the poll looks at. */
export interface RecheckReadBody {
  audit_pending?: boolean;
  [key: string]: unknown;
}

/** Which save (generation) and document a page read was requested under. */
export interface RecheckReadToken {
  url: string | null;
  gen: number;
}

export interface AuditRecheck {
  /** The saved version's re-check is queued or running (or a save just happened). */
  pending: boolean;
  /** The last read while pending failed — show "not checked", never the old report. */
  readFailed: boolean;
  /** A save changed the document: hold "ready" until a read requested after it says otherwise. */
  start: () => void;
  /** Take before a page read of the report door; pass it back with its answer. */
  readToken: () => RecheckReadToken;
  /** Feed every successful page read of the report door (its `audit_pending`). */
  noteRead: (body: RecheckReadBody | null | undefined, token?: RecheckReadToken) => void;
  /** Feed every failed page read of the report door. */
  noteReadFailed: (token?: RecheckReadToken) => void;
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
  // Bumped by every start(): restarts the poll (fresh 3 s delay) and outdates every
  // read requested before it.
  const [gen, setGen] = useState(0);
  const pending = reportUrl !== null && pendingFor === reportUrl;
  const readFailed = pending && failedFor === reportUrl;
  const genRef = useRef(0);
  const urlRef = useRef(reportUrl);
  const pendingRef = useRef(false);
  const onSettledRef = useRef(onSettled);
  useEffect(() => {
    onSettledRef.current = onSettled;
    urlRef.current = reportUrl;
    pendingRef.current = pending;
  });

  const setPendingOn = useCallback((url: string | null, next: boolean) => {
    pendingRef.current = next;
    setPendingFor(next ? url : null);
    if (!next) setFailedFor(null);
  }, []);

  const settle = useCallback(
    (url: string | null, body: RecheckReadBody) => {
      setPendingOn(url, false);
      try {
        onSettledRef.current(body);
      } catch {
        // Applying the settled report failed in the page: the next read shows what
        // the server holds. Not a failed read of the door.
      }
    },
    [setPendingOn],
  );

  useEffect(() => {
    if (!reportUrl || !pending) return;
    let cancelled = false;
    let delay = RECHECK_POLL_MS;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      let body: RecheckReadBody;
      try {
        const res = await fetch(reportUrl);
        if (!res.ok) throw new Error(`read ${res.status}`);
        body = (await res.json()) as RecheckReadBody;
      } catch {
        if (cancelled) return;
        setFailedFor(reportUrl);
        delay = Math.min(delay * 2, RECHECK_POLL_MAX_MS);
        timer = setTimeout(tick, delay);
        return;
      }
      // A newer save (or another document, or an unmount) outdated this read.
      if (cancelled) return;
      setFailedFor(null);
      delay = RECHECK_POLL_MS;
      if (body?.audit_pending !== true) {
        settle(reportUrl, body);
        return;
      }
      timer = setTimeout(tick, delay);
    };
    timer = setTimeout(tick, RECHECK_POLL_MS);
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [reportUrl, pending, gen, settle]);

  const start = useCallback(() => {
    genRef.current += 1;
    setGen(genRef.current);
    setFailedFor(null);
    setPendingOn(urlRef.current ?? reportUrl, true);
  }, [reportUrl, setPendingOn]);
  const readToken = useCallback(
    (): RecheckReadToken => ({ url: urlRef.current ?? reportUrl, gen: genRef.current }),
    [reportUrl],
  );
  const noteRead = useCallback(
    (body: RecheckReadBody | null | undefined, token?: RecheckReadToken) => {
      // requested before the latest save, or for another document: dropped
      if (token !== undefined && (token.url !== urlRef.current || token.gen !== genRef.current)) return;
      setFailedFor(null);
      setPendingOn(urlRef.current, body?.audit_pending === true);
    },
    [setPendingOn],
  );
  const noteReadFailed = useCallback((token?: RecheckReadToken) => {
    if (token !== undefined && (token.url !== urlRef.current || token.gen !== genRef.current)) return;
    if (pendingRef.current) setFailedFor(urlRef.current);
  }, []);

  return { pending, readFailed, start, readToken, noteRead, noteReadFailed };
}
