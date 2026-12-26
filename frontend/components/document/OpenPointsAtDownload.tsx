"use client";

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

import { useTranslations } from "next-intl";

import type { CheckNote } from "@/lib/ats-report";
import type { DownloadPoints } from "@/lib/review-groups";

/** The `ats.terminalReview` translator, as far as the line needs it. */
type TerminalReviewT = {
  (key: string, values?: Record<string, string | number>): string;
  has: (key: string) => boolean;
};

/** A catalog key may not contain "." (next-intl namespace separator). */
function catalogKey(key: string): string {
  return key.replace(/\./g, "-");
}

/**
 * The one sentence a terminal-review line says to the person, in the UI language.
 * Every surface that lists these lines (the review card, the yellow box, the
 * pre-download notice, the check row) reads this one function.
 *
 * TF-9 (2026-12-23: the notes were English in a German UI):
 * - `code` (a deterministic check) and `note` (something the pipeline did) carry a
 *   key: the catalog sentence in the UI language, with the document's words
 *   (`subjects`) quoted verbatim. A key the catalog lacks reads the generic line,
 *   never the backend's English `text` (that is the agent's diagnostic).
 * - `finding` is the final reviewer's own free text: `plain` (written in the
 *   document's language, R2-5) or its words as written. There is no code to
 *   localise; it is shown as written, never machine-translated.
 */
export function openPointLine(tTR: TerminalReviewT, x: CheckNote): string {
  if (x.key === "more") return tTR("more", { count: x.count ?? 0 });
  const subjects = x.subjects ?? [];
  if (x.kind === "code") {
    const key = `code.${catalogKey(x.key ?? "")}`;
    if (x.key && tTR.has(key)) return tTR(key, { term: subjects[0] ?? "", terms: subjects.join(", ") });
    return tTR("code.generic");
  }
  if (x.kind === "note") {
    const key = `note.${catalogKey(x.key ?? "")}`;
    if (x.key && tTR.has(key)) return tTR(key, { terms: subjects.map((s) => `„${s}“`).join(" ") });
    return tTR("note.generic");
  }
  return x.plain?.trim() || x.text?.trim() || tTR("findingGeneric");
}

/**
 * ADR-107 (founder rulings DL-1, DL-3): a download is never refused; the person is
 * informed. `openPointLine` is one line per point, in the words the review card uses; the
 * pre-download notice at the click (shape b) lists them, the box above the buttons
 * (shape a) says how many.
 */
export function useOpenPointLine(): (x: CheckNote) => string {
  const tTR = useTranslations("ats.terminalReview");
  return (x: CheckNote): string => openPointLine(tTR, x);
}

export function OpenPointsList({ points, testid }: { points: CheckNote[]; testid: string }) {
  const line = useOpenPointLine();
  if (points.length === 0) return null;
  return (
    <ul data-testid={testid} className="my-1 list-disc space-y-0.5 pl-4">
      {points.map((x, i) => (
        <li key={`${x.kind}-${x.key ?? ""}-${i}`} data-kind={x.kind}>
          {line(x)}
        </li>
      ))}
    </ul>
  );
}

/**
 * Shape (a), amended 2026-12-25 (founder ruling R2-2): ONE line above the download
 * buttons — how many points are open, or that the check still runs. The points stand in
 * the review tab; the notice at the click (shape b) names every one of them. Nothing
 * renders when no point is open and no re-check runs.
 */
export function OpenPointsInlineNotice({
  info,
  checking = false,
}: {
  info: DownloadPoints | null | undefined;
  checking?: boolean;
}) {
  const t = useTranslations("document.openPoints");
  if (!checking && !info?.open) return null;
  return (
    <p
      role="status"
      data-testid="document-download-points"
      data-state={checking ? "checking" : "open"}
      data-count={checking ? undefined : info?.count}
      className="text-[13px] leading-snug text-on-surface"
    >
      {checking ? (
        t("checking")
      ) : (
        <>
          <strong className="font-semibold">{t("boxCount", { count: info!.count })}</strong> {t("boxLead")}
        </>
      )}
    </p>
  );
}

/**
 * ADR-107 (adversarial pass dl-1, finding 2): the click must not depend on the review
 * report having loaded. When the page holds no report at the click (still loading, or
 * the read failed), the server's status answer names the undecided count; when that
 * read fails too, the notice says Applire cannot tell. Only a status that says "no open
 * points" lets the download through without the notice of shape (b).
 */
export async function readOpenPointsAtClick(
  statusUrl: string,
): Promise<{ points: DownloadPoints | null; unknown: boolean }> {
  try {
    const res = await fetch(statusUrl);
    if (!res.ok) return { points: null, unknown: true };
    const data = (await res.json()) as { open_points?: unknown };
    const n = typeof data?.open_points === "number" ? data.open_points : 0;
    return n > 0
      ? { points: { open: true, count: n, points: [], unreviewed: false }, unknown: false }
      : { points: null, unknown: false };
  } catch {
    return { points: null, unknown: true };
  }
}

/** Brings the review tab's current point into view after "Punkte ansehen" opened the tab. */
export function scrollToOpenPoints(): void {
  if (typeof window === "undefined") return;
  window.setTimeout(() => {
    document.querySelector<HTMLElement>('[data-testid="review-steps"]')?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }, 80);
}
