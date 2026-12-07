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

"use client";

import { useEffect, useId, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { OpenPointsList } from "@/components/document/OpenPointsAtDownload";
import type { DownloadPoints } from "@/lib/review-groups";
import { markSeenThisSession, seenThisSession } from "@/lib/session-once";

/**
 * Hazelnut build 3 (#789, F2-1): the notice shows ONCE per document set (one
 * application's CV + letter) per browser session. The page asks this before it
 * opens the notice; a confirmed notice marks the set as seen. The .docx scope
 * line additionally sits under the Word button on every export
 * (`DocumentExportFooter`), so it is never lost when the notice is skipped.
 */
export function predownloadNoticeSeen(setKey: string | null | undefined): boolean {
  return seenThisSession("predownload-notice", setKey);
}

/**
 * ADR-040 (amended 2026-07-04) — the pre-download notice.
 *
 * A plain "AI-generated content can have faults" notice with an optional
 * "Don't show this again" control (governed by the shared `hide_predownload_notice`
 * user setting, passed in as `canSuppress`). The former red-flag diff rows were
 * retired (Chocolate UAT: broken references, truncated text); a richer review
 * surface is a later-flavour redesign.
 *
 * `onConfirm(dontShowAgain)` proceeds with the download. A nudge, never a gate
 * (ADR-040 §4).
 *
 * US298 (E057 task 1.5, ADR-079 cl.6): EXTENDED (not duplicated) to gate the
 * office (.docx) export too — `format="docx"` renders one additional line
 * stating that the truthfulness/ATS attestation describes the file AS
 * EXPORTED. It deliberately does not imply any re-check of an edited file:
 * `audit_document` is not offered as a return-path mitigation (ADR-079 cl.6
 * struck that justification) and this notice must not suggest otherwise.
 *
 * ADR-107 (founder rulings DL-1, DL-3, shape b): while points are open (or a re-check of
 * the saved change runs) the notice names them at EVERY download — the page opens it even
 * after "Don't show this again" or an earlier confirmation — with „Punkte ansehen" /
 * „Trotzdem herunterladen". The "don't show again" control is not offered then (it never
 * silences the points). With no open points it behaves exactly as before.
 */
export interface PreDownloadNoticeProps {
  /** The shared preference is not already set — offer the "don't show again" control. */
  canSuppress: boolean;
  /** Which download this gates. Defaults to "pdf" (the original surface,
   *  unchanged). "docx" adds the export-scope line (US298). */
  format?: "pdf" | "docx";
  onConfirm: (dontShowAgain: boolean) => void;
  onCancel: () => void;
  /** The document set this download belongs to (the flow id). A confirm marks
   *  it seen for this session — see `predownloadNoticeSeen`. */
  setKey?: string | null;
  /** ADR-107: the open points this download carries (`openPointsAtDownload`). */
  openPoints?: DownloadPoints | null;
  /** ADR-107: a re-check of the saved change is still running. */
  checking?: boolean;
  /** Which document the points are about (the body's wording). */
  documentKind?: "cv" | "cover-letter";
  /** ADR-107: „Punkte ansehen" — closes the notice and brings the card into view. */
  onShowPoints?: () => void;
  /** ADR-107: the review could not be read at the click (not loaded, or failed) —
   *  Applire cannot say whether points are open, and says so. */
  unknown?: boolean;
}

export function PreDownloadNotice({
  canSuppress,
  format = "pdf",
  onConfirm,
  onCancel,
  setKey,
  openPoints = null,
  checking = false,
  documentKind = "cv",
  onShowPoints,
  unknown = false,
}: PreDownloadNoticeProps) {
  const t = useTranslations("predownload");
  const [dontShowAgain, setDontShowAgain] = useState(false);
  const titleId = useId();
  const bodyId = useId();

  const pointsOpen = !checking && openPoints?.open === true;
  const notKnown = !checking && !pointsOpen && unknown;
  const informing = checking || pointsOpen || notKnown;
  const showCheckbox = canSuppress && !informing;

  // A modal answers Escape like its Cancel button (a11y, #789).
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onCancel();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);

  function confirm() {
    markSeenThisSession("predownload-notice", setKey);
    onConfirm(showCheckbox ? dontShowAgain : false);
  }

  return (
    <section
      data-testid="predownload-notice"
      data-state={checking ? "checking" : pointsOpen ? "open-points" : notKnown ? "unknown" : "plain"}
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      aria-describedby={bodyId}
      className="rounded-xl border border-outline-variant bg-white p-5 shadow-xl"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-warning" />
        <div className="min-w-0">
          {informing && (
            <span className="mb-1.5 inline-block rounded-md bg-primary px-2 py-0.5 text-[11px] font-bold text-white">
              {t("title")}
            </span>
          )}
          <h3 id={titleId} className="text-base font-semibold text-on-surface">
            {checking
              ? t("checkingTitle")
              : pointsOpen
                ? t("pointsTitle", { count: openPoints!.count })
                : notKnown
                  ? t("unknownTitle")
                  : t("title")}
          </h3>
          {checking && <p className="mt-1 text-sm text-on-surface-variant">{t("checkingBody")}</p>}
          {notKnown && <p className="mt-1 text-sm text-on-surface-variant">{t("unknownBody")}</p>}
          {pointsOpen && (
            <div data-testid="predownload-points" className="mt-1 text-sm text-on-surface-variant">
              {openPoints!.unreviewed ? (
                <p>{t("unreviewedBody")}</p>
              ) : (
                <>
                  <p>
                    {documentKind === "cover-letter"
                      ? t("pointsBodyLetter", { count: openPoints!.count })
                      : t("pointsBodyCv", { count: openPoints!.count })}
                  </p>
                  <OpenPointsList points={openPoints!.points} testid="predownload-points-list" />
                </>
              )}
            </div>
          )}
          <p id={bodyId} className="mt-1 text-sm text-on-surface-variant">{t("warning")}</p>
          {format === "docx" && (
            <p
              data-testid="predownload-docx-scope"
              className="mt-1 text-sm text-on-surface-variant"
            >
              {t("docxNotice")}
            </p>
          )}
        </div>
      </div>

      {showCheckbox && (
        <label
          data-testid="predownload-dontshowagain"
          className="mt-4 flex cursor-pointer items-center gap-2 text-sm text-on-surface-variant"
        >
          <input
            type="checkbox"
            data-testid="predownload-dontshowagain-input"
            className="h-4 w-4 rounded border-outline-variant"
            checked={dontShowAgain}
            onChange={(e) => setDontShowAgain(e.target.checked)}
          />
          {t("dontShowAgain")}
        </label>
      )}

      <div className="mt-5 flex flex-wrap items-center justify-end gap-2">
        {(pointsOpen || notKnown) && onShowPoints ? (
          <Button type="button" variant="ghost" data-testid="predownload-show-points" onClick={onShowPoints}>
            {t("showPoints")}
          </Button>
        ) : (
          <Button type="button" variant="ghost" data-testid="predownload-cancel" onClick={onCancel}>
            {t("cancel")}
          </Button>
        )}
        <Button
          type="button"
          variant="primary"
          data-testid="predownload-download"
          autoFocus
          onClick={confirm}
        >
          {informing ? t("downloadAnyway") : t("download")}
        </Button>
      </div>
    </section>
  );
}
