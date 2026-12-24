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

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { ClipboardCheck, SlidersHorizontal, Download, X } from "lucide-react";

interface MobileCommandBarProps {
  /** The existing ATSChecksPanel, re-presented inside the ATS bottom sheet. */
  atsPanel: ReactNode;
  /**
   * The existing CV editing surface (ContentTab). Mounted only while the
   * Fine-tune sheet is open. Fully editable since US228 — no degraded notice.
   */
  fineTuneSurface: ReactNode;
  /** Wired to the CV page's requestDownload() / PreDownloadNotice path. */
  onDownloadPdf: () => void;
  /**
   * ADR-107 (DL-3, shape a): the lasting notice that names the open points, shown above
   * the bar. The download button is never disabled for a review reason.
   */
  downloadNotice?: ReactNode;
  /** ADR-107: bumped by "Punkte ansehen" — opens the review sheet (the card). */
  openReviewNonce?: number;
  /**
   * #667 (ADR-081 cl. 3 amended 2026-09-11): an increasing counter the CV page
   * bumps when the review surface's fourth handle is used. Switches from the
   * review sheet to the Fine-tune sheet, which is where the section editor
   * lives — on mobile the two are separate sheets, and `fineTuneSurface` is
   * mounted only while its own sheet is open, so without this the preselected
   * editor would never mount at all.
   *
   * A counter rather than a boolean: the same gap may be opened twice, and a
   * boolean that is already `true` is an unchanged value.
   */
  openFineTuneNonce?: number;
  /**
   * ADR-090 cl. 1 (phone): *Show me where* switches to the preview with the
   * review surface's own locate sheet. The review sheet stays MOUNTED but
   * hidden meanwhile, so the surface keeps its state and *Back to review*
   * returns to the same card.
   */
  suspended?: boolean;
  /**
   * ADR-081 cl. 6 / ADR-090 cl. 6: the open group-1 count — the one
   * send-blocking number, shown on the review button (red) when non-zero.
   * `null` while unknown.
   */
  openCount?: number | null;
  /**
   * TF-9 (2026-12-23): what `openCount` counts — `decide` = the points to
   * decide (the header's and the yellow box's number, red), `look` = rows only to
   * look at (neutral). Default `decide`, the pre-TF-9 meaning.
   */
  openKind?: "decide" | "look";
  /**
   * T-1 (ADR-081 cl. 7 amended 2026-10-22): when group 1 is clean, the number of
   * points that need a decision (`decisionCount`) — shown amber. Neither → no
   * badge: never the passed-check count (UX audit 2026-10-20: a green "33" read
   * as 33 things to fix), never a check mark.
   */
  decisionCount?: number | null;
  /**
   * #789 line (mobile Feinschliff draft loss, ADR-081 cl. 7 amended): leaving the
   * Fine-tune sheet (close, backdrop, Escape) goes through the page, which asks
   * its unsaved-draft question first and calls `proceed` once the user chose.
   * Absent → the sheet closes at once (no editor with a draft to lose).
   */
  onLeaveFineTune?: (proceed: () => void) => void;
}

type ActiveSheet = "ats" | "fineTune" | null;

/**
 * E040 / US226 — the mobile CV-review command bar (ADR-050 §2/§5).
 *
 * Below `md` the desktop RefinementSidebar is hidden; this floating bar carries
 * exactly three actions (Versions was cut — ADR-050 amendment 2026-07-14):
 * Prüfung/Review (bottom sheet, pass-count badge), Fine-tune (bottom sheet
 * hosting the existing ContentTab, editable since US228), and Download PDF (primary).
 * It opens the live CV-page components — no forked panels; since E058 the
 * review sheet hosts the SAME `ReviewSurface` instance the desktop panel
 * renders (ADR-081 cl. 7: mobile is unchanged in kind, only the sheet's CONTENT
 * follows the new grouping).
 *
 * Presentation-only: no new panel content, no API surface. Rendered as a
 * `flex-shrink-0` child at the bottom of the fixed-height DocumentWorkspace
 * column, so it needs neither `position: fixed` nor a measured spacer — the
 * preview simply fills the remaining height and the iframe scrolls internally.
 */
export function MobileCommandBar({
  atsPanel,
  fineTuneSurface,
  onDownloadPdf,
  downloadNotice,
  openReviewNonce,
  openFineTuneNonce,
  suspended = false,
  openCount = null,
  openKind = "decide",
  decisionCount = null,
  onLeaveFineTune,
}: MobileCommandBarProps) {
  const t = useTranslations("commandBar");
  const tCommon = useTranslations("common");
  const tReview = useTranslations("documentReview");
  const [sheet, setSheet] = useState<ActiveSheet>(null);
  // Every way out of the Fine-tune sheet passes the page's draft question.
  const changeSheet = useCallback(
    (next: ActiveSheet) => {
      if (sheet === "fineTune" && next !== "fineTune" && onLeaveFineTune) {
        onLeaveFineTune(() => setSheet(next));
        return;
      }
      setSheet(next);
    },
    [sheet, onLeaveFineTune],
  );

  // #667: honour the page's request to move into the section editor. Skips the
  // initial render (`undefined` / the first value) so a freshly-mounted bar
  // does not pop a sheet nobody asked for.
  const seenFineTuneNonce = useRef<number | undefined>(openFineTuneNonce);
  useEffect(() => {
    if (openFineTuneNonce === undefined) return;
    if (seenFineTuneNonce.current === openFineTuneNonce) return;
    seenFineTuneNonce.current = openFineTuneNonce;
    setSheet("fineTune");
  }, [openFineTuneNonce]);

  // ADR-107: "Punkte ansehen" from a download notice opens the review sheet (the card).
  const seenReviewNonce = useRef<number | undefined>(openReviewNonce);
  useEffect(() => {
    if (openReviewNonce === undefined) return;
    if (seenReviewNonce.current === openReviewNonce) return;
    seenReviewNonce.current = openReviewNonce;
    changeSheet("ats");
  }, [openReviewNonce, changeSheet]);

  // Close the open sheet on Escape (parity with the other overlays).
  useEffect(() => {
    if (!sheet || suspended) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") changeSheet(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sheet, suspended, changeSheet]);

  const sheetTitle =
    sheet === "ats" ? t("atsSheetTitle") : sheet === "fineTune" ? t("fineTuneSheetTitle") : "";

  return (
    <>
      {downloadNotice && (
        <div data-testid="mobile-download-notice" className="md:hidden flex-shrink-0 max-h-[30vh] overflow-y-auto border-t border-outline-variant bg-surface-bright px-3 pt-2.5">
          {downloadNotice}
        </div>
      )}
      <div
        data-testid="mobile-command-bar"
        className="md:hidden flex-shrink-0 flex items-stretch gap-2 border-t border-outline-variant bg-surface-bright px-3 pt-2.5 pb-[max(0.75rem,env(safe-area-inset-bottom))]"
      >
        <button
          type="button"
          data-testid="command-ats"
          onClick={() => setSheet("ats")}
          className="relative flex flex-1 flex-col items-center justify-center gap-1 rounded-xl border border-outline-variant bg-surface-bright py-2 text-on-surface hover:bg-surface-container active:scale-95 transition"
        >
          <ClipboardCheck className="w-5 h-5" aria-hidden="true" />
          <span className="text-xs font-heading font-semibold">{t("atsChecks")}</span>
          {openCount !== null && openCount > 0 ? (
            <span
              data-testid="command-ats-open-badge"
              data-kind={openKind}
              aria-label={tReview(openKind === "look" ? "delivery.headlineLook" : "delivery.headlineDecide", { count: openCount })}
              title={tReview(openKind === "look" ? "delivery.headlineLook" : "delivery.headlineDecide", { count: openCount })}
              className={`absolute -top-1.5 -right-1.5 min-w-5 h-5 px-1 flex items-center justify-center rounded-full text-[11px] font-bold border border-surface-bright ${
                openKind === "look" ? "bg-surface-container-high text-on-surface-variant" : "bg-critical-container text-critical"
              }`}
            >
              {openCount}
            </span>
          ) : decisionCount !== null && decisionCount > 0 ? (
            <span
              data-testid="command-ats-decision-badge"
              aria-label={tReview("verdictDecisions", { count: decisionCount })}
              className="absolute -top-1.5 -right-1.5 min-w-5 h-5 px-1 flex items-center justify-center rounded-full bg-warning-container text-warning text-[11px] font-bold border border-surface-bright"
            >
              {decisionCount}
            </span>
          ) : null}
        </button>

        <button
          type="button"
          data-testid="command-finetune"
          onClick={() => setSheet("fineTune")}
          className="flex flex-1 flex-col items-center justify-center gap-1 rounded-xl border border-outline-variant bg-surface-bright py-2 text-on-surface hover:bg-surface-container active:scale-95 transition"
        >
          <SlidersHorizontal className="w-5 h-5" aria-hidden="true" />
          <span className="text-xs font-heading font-semibold">{t("fineTune")}</span>
        </button>

        <button
          type="button"
          data-testid="command-download"
          onClick={onDownloadPdf}
          className="flex flex-[1.4] flex-col items-center justify-center gap-1 rounded-xl bg-primary py-2 text-white shadow-sm hover:shadow-md active:scale-95 transition disabled:opacity-50 disabled:pointer-events-none"
        >
          <Download className="w-5 h-5" aria-hidden="true" />
          <span className="text-xs font-heading font-semibold">{t("downloadPdf")}</span>
        </button>
      </div>

      {sheet && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={sheetTitle}
          data-testid="command-sheet"
          className={`md:hidden fixed inset-0 z-50 items-end justify-center bg-black/40 p-0 ${
            suspended ? "hidden" : "flex"
          }`}
          onClick={() => changeSheet(null)}
        >
          <div
            className="bg-white rounded-t-2xl w-full max-h-[85vh] flex flex-col overflow-hidden shadow-xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div aria-hidden="true" className="mx-auto mt-3 mb-1 h-1 w-10 rounded-full bg-gray-300" />
            <div className="flex items-center justify-between px-4 py-2 border-b border-outline-variant">
              <h3 className="text-sm font-heading font-semibold text-on-surface">{sheetTitle}</h3>
              <button
                type="button"
                data-testid="command-sheet-close"
                aria-label={tCommon("close")}
                onClick={() => changeSheet(null)}
                className="text-on-surface-variant hover:text-on-surface p-1"
              >
                <X className="w-5 h-5" aria-hidden="true" />
              </button>
            </div>

            {/* Extra bottom padding keeps content clear of the sheet edge (mockup nit). */}
            <div className="flex-1 overflow-y-auto px-4 py-4 pb-8">
              {sheet === "ats" && atsPanel}
              {/* E040/US228: the "editing is optimised for a larger screen"
                  notice is GONE. It was honest under US226 and became false
                  here — measured 2026-09-05 at 390x844 and at 390x500 (the
                  height a phone leaves while its keyboard is up): the section
                  editor opens, Save enables only on a real change, the scope
                  prompt covers the whole viewport rather than just this sheet,
                  the PATCH goes out with the right body, and the unsaved flag
                  clears. Telling the user to go to a computer for something
                  that works is worse than saying nothing. */}
              {sheet === "fineTune" && fineTuneSurface}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
