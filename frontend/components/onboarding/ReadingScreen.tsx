// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useTranslations } from "next-intl";
import { FileRows, ImportProgress, secondaryButton } from "@/components/import-status/FileRows";
import { ImportOutcomes } from "@/components/import-status/Outcomes";
import { comparisonOpen, type ImportStatus } from "@/lib/import-status";
import { StartScreen } from "./StartScreen";

/** Screen 3, also what an application shows while its files are read. */
export function ReadingScreen({ status, onChanged, onDashboard }: {
  status: ImportStatus;
  onChanged: () => Promise<void>;
  onDashboard: () => void;
}) {
  const t = useTranslations("start");
  const tStatus = useTranslations("importStatus");
  const open = status.files.filter((f) => f.state === "failed" || f.state === "question").length;
  const [title, lead] = status.active
    ? [t("readingTitle"), t("readingLead")]
    : open > 0
      ? [t("openTitle", { count: open }), t("openLead", { count: open })]
      : [t("readTitle"), t(comparisonOpen(status) ? "comparingLead" : "readLead")];
  return (
    <StartScreen
      testId="start-reading"
      title={title}
      lead={lead}
      actions={
        <button type="button" data-testid="start-to-dashboard" className={secondaryButton} onClick={onDashboard}>
          {t("toDashboard")}
        </button>
      }
    >
      <div className="flex flex-col gap-2">
        <p role="status" className="sr-only text-sm font-semibold text-on-surface md:not-sr-only">
          {tStatus("title", { done: status.read, total: status.total })}
        </p>
        <ImportProgress status={status} />
      </div>
      <FileRows status={status} onChanged={onChanged} withComparison />
      <ImportOutcomes status={status} onChanged={onChanged} />
      {status.active && (
        <p className="text-pretty text-sm leading-[1.55] text-on-surface-variant">{t("readingNote")}</p>
      )}
    </StartScreen>
  );
}
