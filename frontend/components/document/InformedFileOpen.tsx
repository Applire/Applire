"use client";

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

import { useCallback, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useRouter } from "next/navigation";

import { PreDownloadNotice } from "@/components/review/PreDownloadNotice";
import { refreshedState, type ReviewState } from "@/lib/api/document-review";
import type { ATSReport } from "@/lib/ats-report";
import { openPointsAtDownload, type DownloadPoints } from "@/lib/review-groups";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ??
  (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

/** What a place outside the document page opens. */
export interface InformedFileTarget {
  kind: "cv" | "cover-letter";
  documentId: string;
  /** The file to open (a `/api/…/pdf` path or the server's `pdf_url`). */
  fileUrl: string;
  /** The document page of THIS version (`documentHref`), where the card is; null when the
   *  document has no flow (then the notice offers no „Punkte ansehen"). */
  pageHref: string | null;
  /** The document set (the application) — what a confirm marks seen for the session. */
  setKey?: string | null;
}

/** What the click found: the points open on the document, a running re-check, or nothing known. */
export interface AtClickState {
  points: DownloadPoints | null;
  checking: boolean;
  unknown: boolean;
}

/**
 * The server's own count of undecided points (`GET …/status` → `open_points`, the list's
 * predicate). Strict: a number is the count, `null` is "none"; a missing key, another type,
 * a failed request or unreadable JSON is "cannot tell" (adversarial E2E 2026-12-09: a 200
 * without the key must never read as "nothing open").
 */
async function readStatusCount(statusUrl: string): Promise<number | "unknown"> {
  try {
    const res = await fetch(statusUrl);
    if (!res.ok) return "unknown";
    const data = (await res.json()) as Record<string, unknown> | null;
    if (!data || typeof data !== "object" || !("open_points" in data)) return "unknown";
    const n = data.open_points;
    if (n === null) return 0;
    return typeof n === "number" && Number.isFinite(n) && n >= 0 ? n : "unknown";
  } catch {
    return "unknown";
  }
}

/**
 * ADR-107 amended 2026-12-09 (FMEA SF-WRITE.160): what a place outside the document page
 * knows at the click — never the count the list loaded earlier (it can be missing or stale).
 * Two reads, side by side:
 * - the served review (`ats-report`: report, `review_state`, `audit_pending`) through the
 *   document page's own predicate (`openPointsAtDownload`), so every web door names the same
 *   points in the same words;
 * - the server's count (`status` → `open_points`), the predicate of the list and the agent.
 * A running re-check is told. Points from either read inform (the review's lines when it
 * has them, else the count). Clean only when a read SAYS clean and neither names a point;
 * when neither read can be read, "cannot tell".
 */
export async function readAtClick(kind: "cv" | "cover-letter", documentId: string): Promise<AtClickState> {
  const id = encodeURIComponent(documentId);
  // Spelled out per kind, so the route tripwire (tests/unit/test_frontend_route_tripwire.py)
  // reads each path against the backend's routes.
  const reportUrl =
    kind === "cv" ? `${API_BASE}/api/cv/${id}/ats-report` : `${API_BASE}/api/cover-letter/${id}/ats-report`;
  const statusUrl = kind === "cv" ? `${API_BASE}/api/cv/${id}/status` : `${API_BASE}/api/cover-letter/${id}/status`;

  const readReport = async (): Promise<{ points: DownloadPoints | null; pending: boolean } | "unknown"> => {
    try {
      const res = await fetch(reportUrl);
      if (!res.ok) return "unknown";
      const data = (await res.json()) as {
        report?: ATSReport | null;
        review_state?: ReviewState | null;
        audit_pending?: boolean;
      } | null;
      if (data?.audit_pending === true) return { points: null, pending: true };
      if (!data?.report || !Array.isArray(data.report.checks)) return "unknown";
      const points = openPointsAtDownload(data.report, refreshedState({ review_state: data.review_state ?? null }));
      return { points: points.open ? points : null, pending: false };
    } catch {
      return "unknown";
    }
  };

  const [review, count] = await Promise.all([readReport(), readStatusCount(statusUrl)]);
  if (review !== "unknown" && review.pending) return { points: null, checking: true, unknown: false };
  if (review !== "unknown" && review.points) return { points: review.points, checking: false, unknown: false };
  if (typeof count === "number" && count > 0) {
    return { points: { open: true, count, points: [], unreviewed: false }, checking: false, unknown: false };
  }
  if (review === "unknown" && count === "unknown") return { points: null, checking: false, unknown: true };
  return { points: null, checking: false, unknown: false };
}

/** Opens an API path same-origin (#232: the backend's configured origin can differ from
 *  the one the browser reached; the path is trustworthy, the host is not). */
export function openFileSameOrigin(url: string): void {
  const resolved = new URL(url, window.location.origin);
  const target = resolved.pathname.startsWith("/api/")
    ? `${window.location.origin}${resolved.pathname}${resolved.search}`
    : url;
  window.open(target, "_blank", "noopener,noreferrer");
}

/**
 * ADR-107 amended 2026-12-09 (DL-3 shape b at every web door, FMEA SF-WRITE.160): the
 * application dossier's „PDF öffnen" and the application page's letter button open a file
 * through the SAME pre-download notice as the document page. While points are open, a
 * re-check runs or the state cannot be read, the notice names them („Punkte ansehen" →
 * that version's document page, „Trotzdem herunterladen" → the file); with nothing open
 * the file opens as before.
 */
export function useInformedFileOpen(): { open: (target: InformedFileTarget) => Promise<void>; notice: ReactNode } {
  const router = useRouter();
  const [pending, setPending] = useState<{ target: InformedFileTarget; state: AtClickState } | null>(null);

  const open = useCallback(async (target: InformedFileTarget) => {
    const state = await readAtClick(target.kind, target.documentId);
    if (state.points || state.checking || state.unknown) {
      setPending({ target, state });
      return;
    }
    openFileSameOrigin(target.fileUrl);
  }, []);

  const close = () => setPending(null);

  const notice =
    pending && typeof document !== "undefined"
      ? createPortal(
          <div
            className="fixed inset-0 z-[70] flex items-start justify-center overflow-y-auto bg-black/40 p-4 py-8"
            onClick={close}
            data-testid="informed-open-overlay"
          >
            <div className="max-w-md w-full" onClick={(e) => e.stopPropagation()}>
              <PreDownloadNotice
                canSuppress={false}
                format="pdf"
                setKey={pending.target.setKey ?? null}
                openPoints={pending.state.points}
                checking={pending.state.checking}
                unknown={pending.state.unknown}
                documentKind={pending.target.kind}
                onShowPoints={
                  pending.target.pageHref
                    ? () => {
                        const href = pending.target.pageHref!;
                        close();
                        router.push(href);
                      }
                    : undefined
                }
                onConfirm={() => {
                  const url = pending.target.fileUrl;
                  close();
                  openFileSameOrigin(url);
                }}
                onCancel={close}
              />
            </div>
          </div>,
          document.body,
        )
      : null;

  return { open, notice };
}
