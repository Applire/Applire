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

import type { ReactNode } from "react";
import { useTranslations } from "next-intl";

/**
 * F-4b (founder ruling, 2026-09-11): the per-document signature override —
 * a nullable tri-state read at BOTH render seams of this document's kind
 * (PDF/HTML and DOCX) ahead of the kind-level default on `user_settings`.
 * `null` means "use the kind default"; the caller owns fetching/persisting,
 * this component only renders the three-state control and raises the choice.
 */
export interface DocumentSignatureControlProps {
  /** Whether ANY signature image is on file at all — independent of the
   * toggle/override. `false` hides the control behind a disabled hint
   * pointing at the profile card, since there is nothing to switch on. */
  available: boolean;
  /** The kind-level default (`signature_in_letter` / `signature_in_cv`) —
   * words the "Standard (an|aus)" option so it never claims a state the
   * document would not actually render. */
  kindDefaultOn: boolean;
  /** The document's own stored override. `null` = "use the kind default". */
  override: boolean | null;
  /** Raised with the newly selected value; the caller PATCHes and updates
   * `override` (and `available`/`kindDefaultOn` if they can change). */
  onChange: (value: boolean | null) => void;
  /** True while a PATCH is in flight — disables the control so a second
   * click cannot race the first. */
  saving?: boolean;
}

interface DocumentExportFooterProps {
  onDownloadPdf: () => void;
  /**
   * US298 (E057 task 1.5, ADR-058 cl.2/ADR-066): the ADR-079 editable Word
   * export. Optional — when omitted, no .docx CTA renders. Both document pages
   * supply it. Gated by the SAME pre-download notice as the PDF button
   * (ADR-040 cl.4) — the caller owns that gate, exactly as it already does for
   * `onDownloadPdf`.
   */
  onDownloadDocx?: () => void;
  downloadDisabled?: boolean;
  /**
   * ADR-107 (shape a, amended 2026-12-25): the one line above the buttons that says how
   * many points are open (`OpenPointsInlineNotice`). The buttons are never disabled for a review
   * reason — a download is never refused; the person is informed.
   */
  pointsNotice?: ReactNode;
}

interface SignatureOverrideOption {
  testId: string;
  value: boolean | null;
  label: string;
}

/** The three fixed options the control offers, in order — a plain function
 * (not inlined JSX) so its `value: boolean | null` typing does not fight
 * with `as const`'s literal-type inference. */
function signatureOverrideOptions(
  kindDefaultOn: boolean,
  t: (key: string) => string,
): SignatureOverrideOption[] {
  return [
    {
      testId: "signature-override-default",
      value: null,
      label: kindDefaultOn ? t("signatureDefaultOn") : t("signatureDefaultOff"),
    },
    { testId: "signature-override-on", value: true, label: t("signatureWith") },
    { testId: "signature-override-off", value: false, label: t("signatureWithout") },
  ];
}

/** F-4b: the per-document signature override (on *Aktionen*, `DocumentInfoBlock`). */
export function DocumentSignatureControl(signature: DocumentSignatureControlProps) {
  const t = useTranslations("document");
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs" data-testid="signature-override-section">
      <span className="text-on-surface-variant">{t("signatureControlLabel")}</span>
      <div
        role="group"
        aria-label={t("signatureControlLabel")}
        className="inline-flex overflow-hidden rounded-full border border-outline-variant"
        data-testid="signature-override-control"
      >
        {signatureOverrideOptions(signature.kindDefaultOn, t).map((option) => {
          const selected = signature.override === option.value;
          return (
            <button
              key={option.testId}
              type="button"
              data-testid={option.testId}
              aria-pressed={selected}
              disabled={signature.saving}
              onClick={() => signature.onChange(option.value)}
              className={`min-h-8 px-2.5 py-1 transition disabled:opacity-50 disabled:pointer-events-none ${
                selected ? "bg-primary text-white" : "bg-surface-bright text-on-surface-variant hover:bg-surface-container-high"
              }`}
            >
              {option.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/**
 * The panel's pinned footer: the exports, in every tab (ADR-081 cl. 1). One line
 * about open points, then the two files.
 *
 * ADR-040 clause 4 is untouched: this component raises the caller's handler, and
 * the pre-download notice still stands between that handler and every file.
 */
export function DocumentExportFooter({
  onDownloadPdf,
  onDownloadDocx,
  downloadDisabled = false,
  pointsNotice,
}: DocumentExportFooterProps) {
  const t = useTranslations("document");
  return (
    <div className="flex flex-col gap-2" data-testid="document-export-footer">
      {pointsNotice}
      <div className="flex flex-wrap items-center gap-2.5">
        <button
          type="button"
          onClick={onDownloadPdf}
          disabled={downloadDisabled}
          data-testid="document-download-btn"
          className="inline-flex min-h-11 items-center justify-center whitespace-nowrap rounded-xl bg-teal px-5 text-sm font-semibold text-white transition hover:bg-primary disabled:pointer-events-none disabled:opacity-50"
        >
          {t("downloadPdf")}
        </button>
        {onDownloadDocx && (
          <button
            type="button"
            onClick={onDownloadDocx}
            disabled={downloadDisabled}
            data-testid="document-download-docx-btn"
            className="inline-flex min-h-11 items-center justify-center whitespace-nowrap rounded-xl border border-outline-variant bg-surface-bright px-5 text-sm font-semibold text-on-surface transition hover:bg-surface-container disabled:pointer-events-none disabled:opacity-50"
          >
            {t("downloadDocx")}
          </button>
        )}
      </div>
      {/* ADR-079 cl. 6: the export-scope line stands at every Word export. */}
      {onDownloadDocx && (
        <p data-testid="document-docx-scope" className="text-[11px] leading-snug text-on-surface-variant">
          {t("docxScopeCaption")}
        </p>
      )}
    </div>
  );
}
