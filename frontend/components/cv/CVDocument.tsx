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

// frontend/components/cv/CVDocument.tsx
"use client";

import { forwardRef, useEffect, useImperativeHandle, useState } from "react";
import { useTranslations } from "next-intl";
import { DocumentPreviewFrame } from "@/components/document/DocumentPreviewFrame";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export interface CVDocumentHandle {
  refresh: () => void;
}

interface CVDocumentProps {
  cvId: string;
  className?: string;
  /** Fires each time the preview document (re)loads — ADR-090 cl. 2 marks do not survive a reload. */
  onPreviewLoad?: () => void;
  /** #892: the edit button of a section on the page. */
  onEditSection?: (sectionId: string) => void;
  activeSectionId?: string | null;
  revealNonce?: number;
  overview?: boolean;
}

export const CVDocument = forwardRef<CVDocumentHandle, CVDocumentProps>(
  function CVDocument({ cvId, className, onPreviewLoad, onEditSection, activeSectionId, revealNonce, overview }, ref) {
    const t = useTranslations("cv");
    const [htmlContent, setHtmlContent] = useState<string | null>(null);
    const [error, setError] = useState(false);
    const [retryToken, setRetryToken] = useState(0);

    useImperativeHandle(ref, () => ({
      refresh: () => setRetryToken((t) => t + 1),
    }));

    useEffect(() => {
      let cancelled = false;
      setHtmlContent(null);
      setError(false);

      fetch(`${API_BASE}/api/cv/${cvId}/html?edit_targets=true`)
        .then((r) => {
          if (!r.ok) throw new Error("Failed to load preview");
          return r.text();
        })
        .then((html) => {
          if (!cancelled) setHtmlContent(html);
        })
        .catch(() => {
          if (!cancelled) setError(true);
        });

      return () => {
        cancelled = true;
      };
    }, [cvId, retryToken]);

    return (
      <div className={`relative overflow-hidden ${className ?? ""}`}>
        {error ? (
          <div className="flex flex-col items-center justify-center h-full gap-3">
            <p className="text-sm text-gray-500">
              {t("previewLoadFailed")}
            </p>
            <button
              type="button"
              onClick={() => {
                setError(false);
                setRetryToken((prev) => prev + 1);
              }}
              className="text-sm text-teal underline hover:opacity-80"
            >
              {t("retryPreview")}
            </button>
          </div>
        ) : !htmlContent ? (
          <div
            className="w-full h-full animate-pulse bg-gray-100 rounded"
            data-testid="cv-loading"
          />
        ) : (
          <DocumentPreviewFrame
            html={htmlContent}
            title={t("iframeTitle")}
            iframeTestId="cv-iframe"
            onReady={onPreviewLoad}
            onEdit={onEditSection}
            activeSectionId={activeSectionId}
            revealNonce={revealNonce}
            overview={overview}
          />
        )}
      </div>
    );
  }
);
