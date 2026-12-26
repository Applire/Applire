// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Check, ChevronDown, ChevronUp, Lock, X } from "lucide-react";
import { closeImportCard, comparisonOpen, type ImportStatus } from "@/lib/import-status";
import { cn } from "@/lib/utils";
import { FileRows, ImportProgress, linkButton } from "./FileRows";
import { ImportOutcomes } from "./Outcomes";
import { StateIcon } from "./StateIcon";

interface Props {
  status: ImportStatus | null;
  onChanged: () => Promise<void> | void;
}

const iconButton =
  "-mr-2 flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-primary hover:bg-surface-container";

/** The import on the dashboard: files, what works meanwhile, what came of it (#888). */
export function ImportCard({ status, onChanged }: Props) {
  const t = useTranslations("importStatus");
  const [open, setOpen] = useState(true);
  const [error, setError] = useState(false);
  if (!status || status.total === 0) return null;
  const { active } = status;
  const closable = !active && !status.needs_answer && !comparisonOpen(status);

  async function close() {
    setError(false);
    try {
      await closeImportCard();
    } catch {
      setError(true);
    }
    await onChanged();
  }

  return (
    <section
      aria-label={t("region")}
      data-testid="import-card"
      data-active={active}
      className="mb-5 flex flex-col gap-4 rounded-[14px] border border-outline-variant bg-white px-4 py-5 sm:px-6"
    >
      <div className="flex min-h-6 items-center justify-between gap-3">
        <h2 role="status" className="font-heading text-base font-extrabold leading-snug text-on-surface">
          {t("title", { done: status.read, total: status.total })}
        </h2>
        {active && (
          <button type="button" className={cn(iconButton, "-my-2.5")} aria-expanded={open}
            aria-label={t(open ? "hideFiles" : "showFiles")} onClick={() => setOpen((o) => !o)}>
            {open ? <ChevronUp className="h-5 w-5" /> : <ChevronDown className="h-5 w-5" />}
          </button>
        )}
        {closable && (
          <button type="button" className={cn(iconButton, "-my-2.5")} data-testid="import-card-close"
            aria-label={t("close")} onClick={() => void close()}>
            <X className="h-5 w-5" />
          </button>
        )}
      </div>
      {error && <p role="alert" className="text-[13px] text-[#a32d2d]">{t("actionFailed")}</p>}
      {active && <ImportProgress status={status} />}
      <FileRows status={status} onChanged={onChanged} only={active && open ? "all" : "open"} />
      {active && open && (
        <>
          <p className="text-[13px] text-on-surface-variant">{t("duration")}</p>
          <div className="grid gap-4 border-t border-surface-container-high pt-4 sm:grid-cols-2">
            {([[Check, "canTitle", "canBody"], [Lock, "waitTitle", "waitBody"]] as const).map(([Icon, title, body]) => (
              <div key={title} className="flex gap-3">
                <Icon aria-hidden="true" className="mt-0.5 h-5 w-5 shrink-0 text-primary" />
                <div>
                  <p className="text-sm font-bold text-on-surface">{t(title)}</p>
                  <p className="text-[13px] leading-normal text-on-surface-variant">{t(body)}</p>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
      <ImportOutcomes status={status} onChanged={onChanged} />
    </section>
  );
}

/** The short form on the profile page: only while files are open. */
export function ImportLine({ status, onChanged }: Props) {
  const t = useTranslations("importStatus");
  const [open, setOpen] = useState(false);
  if (!status || (!status.active && !status.needs_answer)) return null;
  const meanwhile = status.active ? ` ${t("shortBody")}` : null;
  return (
    <section
      aria-label={t("region")}
      data-testid="import-line"
      className="flex flex-col gap-3 rounded-[14px] border border-outline-variant bg-white px-4 py-3 sm:px-5"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <StateIcon state={status.active ? "active" : "question"} />
        <p role="status" className="min-w-0 flex-[1_1_220px] text-sm text-on-surface">
          <strong className="font-bold">{t("shortTitle", { done: status.read, total: status.total })}</strong>
{meanwhile}
        </p>
        <button type="button" className={linkButton} aria-expanded={open} data-testid="import-line-toggle"
          onClick={() => setOpen((o) => !o)}>
          {t(open ? "hideFiles" : "showFiles")}
        </button>
      </div>
      {open && <FileRows status={status} onChanged={onChanged} />}
    </section>
  );
}
