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
 * informed. These pieces name the open points wherever a download starts — the lasting
 * notice above the buttons (shape a) and the pre-download notice at the click (shape b).
 * One line per point, in the words the review card uses.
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
 * Shape (a): the lasting notice above the download buttons (desktop footer and the
 * phone's command bar). Nothing renders when no point is open and no re-check runs.
 */
export function OpenPointsInlineNotice({
  info,
  checking = false,
  onShowPoints,
  testid = "document-download-points",
}: {
  info: DownloadPoints | null | undefined;
  checking?: boolean;
  onShowPoints?: () => void;
  /** The phone's copy sits in the same DOM as the desktop footer: its own test id. */
  testid?: string;
}) {
  const t = useTranslations("document.openPoints");
  if (checking) {
    return (
      <p
        role="status"
        data-testid={testid}
        data-state="checking"
        className="rounded-[10px] border border-warning/40 bg-warning-container px-3 py-2 text-[12.5px] leading-snug text-on-surface"
      >
        {t("checking")}
      </p>
    );
  }
  if (!info?.open) return null;
  return (
    <div
      role="status"
      data-testid={testid}
      data-state="open"
      data-count={info.count}
      className="rounded-[10px] border border-warning/40 bg-warning-container px-3 py-2 text-[12.5px] leading-snug text-on-surface"
    >
      <p>
        <strong className="font-semibold">{t("title", { count: info.count })}</strong> {t("lead")}
      </p>
      {info.unreviewed ? (
        <p className="mt-0.5">{t("unreviewed")}</p>
      ) : (
        <OpenPointsList points={info.points} testid={`${testid}-list`} />
      )}
      {onShowPoints && (
        <button
          type="button"
          data-testid={`${testid}-show`}
          onClick={onShowPoints}
          className="font-semibold text-primary underline-offset-2 hover:underline"
        >
          {t("show")}
        </button>
      )}
    </div>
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

/**
 * Brings the open-points card into view after the review tab (desktop) or the review
 * sheet (phone) opened. The first VISIBLE card wins: the desktop panel and the phone
 * sheet can both be mounted, one of them hidden.
 */
export function scrollToOpenPoints(): void {
  if (typeof window === "undefined") return;
  window.setTimeout(() => {
    const firstVisible = (sel: string) =>
      Array.from(document.querySelectorAll<HTMLElement>(sel)).find((el) => el.offsetParent !== null);
    const target = firstVisible('[data-testid="review-open-points"]') ?? firstVisible('[data-testid="review-verdict"]');
    target?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, 80);
}
