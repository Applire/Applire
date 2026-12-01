// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// Adversarial probes for useAuditRecheck: reads in flight while the document state moves.

import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { RECHECK_POLL_MAX_MS, RECHECK_POLL_MS, useAuditRecheck } from "./use-audit-recheck";

const URL_A = "/api/cv/a/ats-report";
const URL_B = "/api/cv/b/ats-report";

function deferred() {
  let resolve!: (r: Response) => void;
  const promise = new Promise<Response>((r) => {
    resolve = r;
  });
  return { promise, resolve };
}
const ok = (body: unknown) => ({ ok: true, json: async () => body }) as Response;
const advance = async (ms: number) => {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
};

describe("useAuditRecheck adversarial", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("a second save while a read is in flight is not settled by that older read", async () => {
    const d = deferred();
    vi.spyOn(globalThis, "fetch").mockImplementation(() => d.promise);
    const onSettled = vi.fn();
    const { result } = renderHook(() => useAuditRecheck(URL_A, onSettled));
    act(() => result.current.start());
    await advance(RECHECK_POLL_MS); // the read is now in flight
    act(() => result.current.start()); // save 2 commits while it is out
    await act(async () => {
      d.resolve(ok({ audit_pending: false })); // the answer was computed before save 2
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(onSettled).not.toHaveBeenCalled();
    expect(result.current.pending).toBe(true);
  });

  it("a read that answers after the page unmounted applies nothing", async () => {
    const d = deferred();
    vi.spyOn(globalThis, "fetch").mockImplementation(() => d.promise);
    const onSettled = vi.fn();
    const { result, unmount } = renderHook(() => useAuditRecheck(URL_A, onSettled));
    act(() => result.current.start());
    await advance(RECHECK_POLL_MS);
    unmount();
    await act(async () => {
      d.resolve(ok({ audit_pending: false }));
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(onSettled).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("a read of document A that answers after navigating to B settles nothing for B", async () => {
    const d = deferred();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((input) =>
      String(input) === URL_A ? d.promise : Promise.resolve(ok({ audit_pending: true })),
    );
    const onSettled = vi.fn();
    const { result, rerender } = renderHook(({ url }) => useAuditRecheck(url, onSettled), {
      initialProps: { url: URL_A as string | null },
    });
    act(() => result.current.start());
    await advance(RECHECK_POLL_MS);
    rerender({ url: URL_B });
    act(() => result.current.start()); // B was saved too
    await act(async () => {
      d.resolve(ok({ audit_pending: false }));
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(onSettled).not.toHaveBeenCalled();
    expect(result.current.pending).toBe(true);
    await advance(RECHECK_POLL_MS);
    expect(fetchMock.mock.calls.map((c) => String(c[0])).filter((u) => u === URL_B).length).toBeGreaterThan(0);
  });

  it("a read that fails forever never shows ready, stays at the cap, and leaves one timer", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new Error("down"));
    const { result, unmount } = renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    act(() => result.current.start());
    await advance(10 * 60 * 1000);
    expect(result.current.pending).toBe(true);
    expect(result.current.readFailed).toBe(true);
    expect(vi.getTimerCount()).toBe(1);
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("the delay falls back to 3 s once the person saves again after a long outage", async () => {
    const calls: number[] = [];
    let healthy = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
      calls.push(Date.now());
      if (!healthy) throw new Error("down");
      return ok({ audit_pending: true });
    });
    const { result } = renderHook(() => useAuditRecheck(URL_A, vi.fn()));
    act(() => result.current.start());
    await advance(5 * 60 * 1000); // delay is at the cap
    healthy = true;
    act(() => result.current.start()); // a new save: the server answers again
    const before = calls.length;
    await advance(RECHECK_POLL_MS + 1);
    expect(calls.length).toBeGreaterThan(before); // not up to RECHECK_POLL_MAX_MS later
    expect(RECHECK_POLL_MAX_MS).toBeGreaterThan(RECHECK_POLL_MS);
  });

  it("a settle handler that throws does not leave the next save looking unread", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(ok({ audit_pending: false }));
    const { result } = renderHook(() =>
      useAuditRecheck(URL_A, () => {
        throw new Error("apply failed");
      }),
    );
    act(() => result.current.start());
    await advance(RECHECK_POLL_MS);
    expect(result.current.pending).toBe(false);
    act(() => result.current.start());
    expect(result.current.readFailed).toBe(false);
  });
});
