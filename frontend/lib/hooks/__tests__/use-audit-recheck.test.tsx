// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// Sorbet F-8: the re-check poll after a section save. It reads the report door
// every 3 s while `audit_pending` is true and ends when the server says false,
// when the document changes and when the page unmounts; a failed read backs off
// and is reported, so the page never falls back to the pre-edit report.

import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RECHECK_POLL_MAX_MS, RECHECK_POLL_MS, useAuditRecheck } from "../use-audit-recheck";

const URL_A = "/api/cv/a/ats-report";
const ok = (body: unknown) => ({ ok: true, json: async () => body }) as Response;
const down = () => ({ ok: false, status: 503, json: async () => ({}) }) as Response;

function stubReads(answers: Array<() => Response>) {
  const urls: string[] = [];
  const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    urls.push(String(input));
    const next = answers.length > 1 ? answers.shift()! : answers[0];
    return next();
  });
  return { urls, fetchMock };
}

/** Let the poll's timer fire and its read resolve. */
async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("useAuditRecheck (Sorbet F-8)", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("does not read while nothing is pending", async () => {
    const { fetchMock } = stubReads([() => ok({ audit_pending: false })]);
    renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    await advance(RECHECK_POLL_MS * 4);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("reads every 3 s while the re-check runs and stops once it settled", async () => {
    const settled = { audit_pending: false, report: { checks: [] } };
    const { urls } = stubReads([
      () => ok({ audit_pending: true }),
      () => ok({ audit_pending: true }),
      () => ok(settled),
    ]);
    const onSettled = vi.fn();
    const { result } = renderHook(() => useAuditRecheck(URL_A, onSettled));
    act(() => result.current.start());
    expect(result.current.pending).toBe(true);
    await advance(RECHECK_POLL_MS - 1);
    expect(urls).toHaveLength(0);
    await advance(1);
    expect(urls).toEqual([URL_A]);
    await advance(RECHECK_POLL_MS);
    expect(urls).toHaveLength(2);
    expect(result.current.pending).toBe(true);
    await advance(RECHECK_POLL_MS);
    expect(urls).toHaveLength(3);
    expect(result.current.pending).toBe(false);
    expect(onSettled).toHaveBeenCalledTimes(1);
    expect(onSettled).toHaveBeenCalledWith(settled);
    await advance(RECHECK_POLL_MS * 5);
    expect(urls).toHaveLength(3);
  });

  it("a page read that says pending starts the poll; one that says settled ends it", async () => {
    const { urls } = stubReads([() => ok({ audit_pending: true })]);
    const { result } = renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    act(() => result.current.noteRead({ audit_pending: true }));
    expect(result.current.pending).toBe(true);
    await advance(RECHECK_POLL_MS);
    expect(urls).toHaveLength(1);
    act(() => result.current.noteRead({ audit_pending: false }));
    expect(result.current.pending).toBe(false);
    await advance(RECHECK_POLL_MS * 3);
    expect(urls).toHaveLength(1);
    // a backend without the field reads as "nothing pending"
    act(() => result.current.noteRead({}));
    expect(result.current.pending).toBe(false);
  });

  it("a failed read backs off, is reported, and recovers to the loading state", async () => {
    const { urls } = stubReads([down, down, down, () => ok({ audit_pending: true }), () => ok({ audit_pending: false })]);
    const { result } = renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    act(() => result.current.start());
    await advance(RECHECK_POLL_MS);
    expect(urls).toHaveLength(1);
    expect(result.current.readFailed).toBe(true);
    expect(result.current.pending).toBe(true); // never "ready" on a failed read
    await advance(RECHECK_POLL_MS * 2 - 1);
    expect(urls).toHaveLength(1);
    await advance(1);
    expect(urls).toHaveLength(2); // 6 s later
    await advance(RECHECK_POLL_MS * 4);
    expect(urls).toHaveLength(3); // 12 s later
    await advance(RECHECK_POLL_MS * 8);
    expect(urls).toHaveLength(4); // 24 s later: the read answers again
    expect(result.current.readFailed).toBe(false);
    expect(result.current.pending).toBe(true);
    await advance(RECHECK_POLL_MS);
    expect(urls).toHaveLength(5); // back to 3 s
    expect(result.current.pending).toBe(false);
  });

  it("the back-off is capped", async () => {
    const { urls } = stubReads([down]);
    const { result } = renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    act(() => result.current.start());
    await advance(RECHECK_POLL_MS + RECHECK_POLL_MS * 2 + RECHECK_POLL_MS * 4 + RECHECK_POLL_MS * 8 + 24000);
    const n = urls.length;
    await advance(RECHECK_POLL_MAX_MS);
    expect(urls.length).toBe(n + 1);
    expect(result.current.pending).toBe(true);
  });

  it("a failed page read while nothing is pending is not a re-check failure", () => {
    stubReads([down]);
    const { result } = renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    act(() => result.current.noteReadFailed());
    expect(result.current.readFailed).toBe(false);
  });

  it("stops reading when the page unmounts", async () => {
    const { urls } = stubReads([() => ok({ audit_pending: true })]);
    const { result, unmount } = renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    act(() => result.current.start());
    await advance(RECHECK_POLL_MS);
    expect(urls).toHaveLength(1);
    unmount();
    await advance(RECHECK_POLL_MS * 10);
    expect(urls).toHaveLength(1);
  });

  it("a different document starts with nothing pending; no document, no reads", async () => {
    const { urls } = stubReads([() => ok({ audit_pending: true })]);
    const { result, rerender } = renderHook(({ url }) => useAuditRecheck(url, vi.fn()), {
      initialProps: { url: URL_A as string | null },
    });
    act(() => result.current.start());
    rerender({ url: "/api/cv/b/ats-report" });
    expect(result.current.pending).toBe(false);
    act(() => result.current.start());
    rerender({ url: null });
    await advance(RECHECK_POLL_MS * 3);
    expect(urls).toHaveLength(0);
  });

  it("a page read requested before a save does not settle that save (F-9)", () => {
    stubReads([() => ok({ audit_pending: true })]);
    const { result } = renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    const before = result.current.readToken();
    act(() => result.current.start());
    act(() => result.current.noteRead({ audit_pending: false }, before));
    expect(result.current.pending).toBe(true);
    act(() => result.current.noteReadFailed(before));
    expect(result.current.readFailed).toBe(false);
    const after = result.current.readToken();
    act(() => result.current.noteRead({ audit_pending: false }, after));
    expect(result.current.pending).toBe(false);
  });

  it("a page read for another document is dropped (F-9)", () => {
    stubReads([() => ok({ audit_pending: true })]);
    const { result, rerender } = renderHook(({ url }) => useAuditRecheck(url, vi.fn()), {
      initialProps: { url: URL_A as string | null },
    });
    const forA = result.current.readToken();
    rerender({ url: "/api/cv/b/ats-report" });
    act(() => result.current.noteRead({ audit_pending: true }, forA));
    expect(result.current.pending).toBe(false);
  });

  it("a new save clears a failed-read state and polls again after 3 s (F-9)", async () => {
    const { urls } = stubReads([down, () => ok({ audit_pending: true })]);
    const { result } = renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    act(() => result.current.start());
    await advance(RECHECK_POLL_MS);
    expect(result.current.readFailed).toBe(true);
    act(() => result.current.start());
    expect(result.current.readFailed).toBe(false);
    expect(result.current.pending).toBe(true);
    await advance(RECHECK_POLL_MS);
    expect(urls).toHaveLength(2); // 3 s after the new save, not 6 s after the failure
  });
});
