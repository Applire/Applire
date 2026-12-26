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


import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { DocumentPreviewFrame } from "@/components/document/DocumentPreviewFrame";

interface CoverLetterDocumentProps {
  coverLetterId: string;
  /** Fires each time the preview document (re)loads — ADR-090 cl. 2 marks do not survive a reload. */
  onPreviewLoad?: () => void;
  /**
   * What the current letter was generated with. `null`/`undefined` = unknown
   * (e.g. a letter from an earlier session) — then no hint is shown, never a
   * guess.
   */
  generationInputs?: { availability?: string | null; motivation?: string | null } | null;
  /** #820 / ruling F-2: the profile's content changed after this letter was created (any source). */
  profileUpdatedSince?: boolean;
  /** 789:249: true = no motivation was typed and the writer derived one (RULING G-2); null/absent = unknown. */
  motivationDerived?: boolean | null;
  /** 789:253: opens the letter form; the hint's action button renders only when given. */
  onCompleteForm?: () => void;
  /** #892: the edit button of the letter's body on the page. */
  onEditSection?: (sectionId: string) => void;
  activeSectionId?: string | null;
  revealNonce?: number;
  overview?: boolean;
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export function CoverLetterDocument({
  coverLetterId,
  onPreviewLoad,
  generationInputs,
  profileUpdatedSince,
  motivationDerived,
  onCompleteForm,
  onEditSection,
  activeSectionId,
  revealNonce,
  overview,
}: CoverLetterDocumentProps) {
  const t = useTranslations("coverLetter");
  const [srcDoc, setSrcDoc] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!coverLetterId) return;
    let cancelled = false;

    async function load() {
      try {
        const res = await fetch(`${API_BASE}/api/cover-letter/${coverLetterId}/html?edit_targets=true`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const html = await res.text();
        if (!cancelled) setSrcDoc(html);
      } catch (err: unknown) {
        if (!cancelled)
          setError(err instanceof Error ? err.message : t("errorPreviewUnavailable"));
      }
    }

    load();
    return () => {
      cancelled = true;
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [coverLetterId]);

  // L-1: the writer never invents a notice period or a reason for the change,
  // so a letter generated without them simply lacks both. One neutral line says so.
  const noticeMissing = generationInputs != null && !generationInputs.availability?.trim();
  const reasonMissing = generationInputs != null && !generationInputs.motivation?.trim() && motivationDerived !== true;
  const hintKey =
    noticeMissing && reasonMissing
      ? "previewHintBoth"
      : noticeMissing
        ? "previewHintNotice"
        : reasonMissing
          ? "previewHintReason"
          : null;

  return (
    <div className="flex flex-col w-full h-full">
      {profileUpdatedSince && (
        <div
          className="shrink-0 flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs text-on-surface-variant bg-surface-container border-b border-outline-variant"
          data-testid="cover-letter-profile-updated"
        >
          <p className="min-w-0 flex-1">{t("profileUpdatedSince")}</p>
          {onCompleteForm && (
            <button
              type="button"
              onClick={onCompleteForm}
              className="shrink-0 rounded-full border border-outline-variant bg-white px-3 py-1 text-xs font-medium text-on-surface hover:bg-surface-container-high"
              data-testid="cover-letter-profile-updated-action"
            >
              {t("profileUpdatedSinceAction")}
            </button>
          )}
        </div>
      )}
      {hintKey && (
        <div
          className="shrink-0 flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs text-on-surface-variant bg-surface-container border-b border-outline-variant"
          data-testid="cover-letter-preview-hint"
        >
          <p className="min-w-0 flex-1">{t(hintKey)}</p>
          {onCompleteForm && (
            <button
              type="button"
              onClick={onCompleteForm}
              className="shrink-0 rounded-full border border-outline-variant bg-white px-3 py-1 text-xs font-medium text-on-surface hover:bg-surface-container-high"
              data-testid="cover-letter-preview-hint-action"
            >
              {t("previewHintAction")}
            </button>
          )}
        </div>
      )}
    <div
      className="relative w-full flex-1 min-h-0 overflow-hidden"
    >
      {error ? (
        <div className="flex items-center justify-center h-full text-sm text-red-500">
          {error}
        </div>
      ) : !srcDoc ? (
        <div className="flex items-center justify-center h-full text-sm text-neutral-400">
          {t("previewLoading")}
        </div>
      ) : (
        <DocumentPreviewFrame
          html={srcDoc}
          title={t("previewTitle")}
          iframeTestId="cover-letter-iframe"
          onReady={onPreviewLoad}
          onEdit={onEditSection}
          activeSectionId={activeSectionId}
          revealNonce={revealNonce}
          overview={overview}
        />
      )}
    </div>
    </div>
  );
}
