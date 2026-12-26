// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useTranslations } from "next-intl";
import { DocumentSignatureControl, type DocumentSignatureControlProps } from "./DocumentExportFooter";

/**
 * What the panel's header and footer used to carry beside the document itself
 * (#892): the profile match, until when the document is stored, the signature
 * switch. They stand on *Aktionen*, so the header holds the two documents and the
 * footer the download.
 */
export function DocumentInfoBlock({
  matchScore,
  validity,
  signature,
}: {
  /** 0–100, `null` = not measured (no line). */
  matchScore: number | null;
  validity: { label: string; level: "warning" | "critical" } | null;
  signature?: DocumentSignatureControlProps;
}) {
  const t = useTranslations("document");
  if (matchScore === null && !validity && !signature?.available) return null;
  return (
    <section
      className="mx-4 mt-4 flex flex-col gap-2 rounded-xl bg-surface-container px-3.5 py-3 text-[13px] text-on-surface"
      data-testid="document-info"
    >
      <h3 className="text-xs font-semibold uppercase tracking-wide text-on-surface-variant">{t("infoTitle")}</h3>
      {matchScore !== null && (
        <p className="flex justify-between gap-3" data-testid="document-match-score">
          <span className="text-on-surface-variant">{t("matchScoreLabel")}</span>
          <strong className="font-semibold">{t("matchValue", { score: Math.round(Math.max(0, Math.min(100, matchScore))) })}</strong>
        </p>
      )}
      {validity && (
        <p data-testid="document-validity" className={validity.level === "critical" ? "text-critical" : undefined}>
          {validity.label}
          {validity.level === "warning" && (
            <span className="block text-xs text-on-surface-variant">{t("validUntilHint")}</span>
          )}
        </p>
      )}
      {signature?.available && <DocumentSignatureControl {...signature} />}
    </section>
  );
}
