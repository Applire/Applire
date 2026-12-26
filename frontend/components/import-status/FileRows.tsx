// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { CV_UPLOAD_ACCEPT } from "@/components/ui/dropzone";
import { acceptWithoutImages, useImportCapabilities } from "@/lib/import-capabilities";
import { CVImportError, importErrorMessageKey, startCvImport } from "@/lib/import-cv";
import { answerFile, settleFile, type Comparison, type ImportFile, type ImportStatus } from "@/lib/import-status";
import { cn } from "@/lib/utils";
import { useRefusalReason } from "./refusal";
import { StateIcon, type IconState } from "./StateIcon";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export const secondaryButton =
  "inline-flex min-h-11 items-center justify-center rounded-xl border border-gray-300 bg-white px-[22px] text-sm font-semibold text-on-surface transition-colors hover:border-teal hover:text-teal disabled:opacity-60";
export const primaryButton =
  "inline-flex min-h-12 items-center justify-center rounded-xl bg-teal px-[22px] text-sm font-semibold text-white transition-colors hover:bg-primary disabled:opacity-60";
export const linkButton =
  "inline-flex min-h-11 items-center text-sm font-medium text-teal underline underline-offset-[3px] hover:text-primary disabled:opacity-60";

const ICON: Record<ImportFile["state"], IconState> = {
  read: "done",
  reading: "active",
  waiting: "waiting",
  question: "question",
  failed: "failed",
};
const LABEL = {
  read: "stateRead",
  reading: "stateReading",
  waiting: "stateWaiting",
  question: "stateQuestion",
  failed: "stateFailed",
} as const;

/** Why a file was not read, in the person's words. */
export function useFailureText() {
  const t = useTranslations("importStatus");
  const tProcessing = useTranslations("processing");
  const refusal = useRefusalReason();
  return (code: string | null, retried = false): string => {
    if (code === "ocr_unavailable") return t("reasonScan");
    if (code === "interrupted") return t("reasonInterrupted");
    if (code === "allowance_exhausted") return t("refusedImports");
    return refusal(code) ?? tProcessing(importErrorMessageKey(code, retried));
  };
}

export function comparisonTitle(c: Comparison): string {
  return [c.role_title, c.company_name].filter(Boolean).join(", ");
}

function Row({ icon, name, label, tone, children, testId }: {
  icon: IconState;
  name: string;
  label: string;
  tone: ImportFile["state"];
  children?: React.ReactNode;
  testId: string;
}) {
  return (
    <li
      data-testid={testId}
      data-state={tone}
      className={cn(
        "border-b border-surface-container-high px-3.5 py-[11px] last:border-b-0",
        (tone === "reading" || tone === "question") && "bg-[#fff7d6]",
        tone === "failed" && "bg-[#fdf1f1]",
      )}
    >
      <div className="flex items-center gap-3">
        <StateIcon state={icon} />
        <span className="min-w-0 flex-1 text-sm font-medium text-on-surface [overflow-wrap:anywhere]">{name}</span>
        <span
          className={cn(
            "shrink-0 text-[13px] font-semibold",
            tone === "read" && "text-primary",
            (tone === "reading" || tone === "question") && "text-[#6b4e00]",
            tone === "waiting" && "text-on-surface-variant",
            tone === "failed" && "text-[#a32d2d]",
          )}
        >
          {label}
        </span>
      </div>
      {children && <div className="mt-2 flex flex-col gap-2.5 pl-8">{children}</div>}
    </li>
  );
}

function OpenFile({ file, onChanged }: { file: ImportFile; onChanged: () => Promise<void> | void }) {
  const t = useTranslations("importStatus");
  const failureText = useFailureText();
  const input = useRef<HTMLInputElement>(null);
  const { imageImport } = useImportCapabilities();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(e instanceof CVImportError ? failureText(e.errorCode, e.retried) : t("actionFailed"));
    }
    await onChanged();
    setBusy(false);
  }

  const question = file.state === "question";
  const text = !question
    ? failureText(file.error_code, file.retried)
    : file.gate === "not_a_cv"
      ? t("questionNotCv")
      : file.gate === "review_not_run"
        ? t("questionUnchecked")
        : !file.cv_name
          ? t("questionNoName")
          : file.account_name
            ? t("questionName", { cvName: file.cv_name, accountName: file.account_name })
            : t("questionNameOnly", { cvName: file.cv_name });

  return (
    <>
      <p className="text-[13px] leading-normal text-on-surface">{text}</p>
      {question && file.error_code && (
        <p role="alert" className="text-[13px] font-medium text-[#a32d2d]">{t("questionFailed")}</p>
      )}
      {error && <p role="alert" className="text-[13px] font-medium text-[#a32d2d]">{error}</p>}
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {question ? (
          <>
            <button type="button" disabled={busy} className={secondaryButton} data-testid="file-take"
              onClick={() => void run(() => answerFile(file.import_id, "merge"))}>
              {t("takeAnyway")}
            </button>
            <button type="button" disabled={busy} className={secondaryButton} data-testid="file-leave-out"
              onClick={() => void run(() => answerFile(file.import_id, "discard"))}>
              {t("leaveOut")}
            </button>
          </>
        ) : (
          <>
            <input
              ref={input}
              type="file"
              className="hidden"
              data-testid="file-replace-input"
              accept={`${imageImport ? CV_UPLOAD_ACCEPT : acceptWithoutImages(CV_UPLOAD_ACCEPT)},.zip`}
              onChange={(e) => {
                const chosen = e.target.files?.[0];
                e.target.value = "";
                if (chosen)
                  void run(() => startCvImport(chosen, { apiBase: API_BASE, replaces: file.import_id }));
              }}
            />
            <button type="button" disabled={busy} className={secondaryButton} data-testid="file-replace"
              onClick={() => input.current?.click()}>
              {t("chooseOther")}
            </button>
            <button type="button" disabled={busy} className={linkButton} data-testid="file-go-without"
              onClick={() => void run(() => settleFile(file.import_id))}>
              {t("goWithout")}
            </button>
          </>
        )}
      </div>
    </>
  );
}

/** The files, each with its state; a failed or held one with what can be done. */
export function FileRows({ status, onChanged, only = "all", withComparison = false }: {
  status: ImportStatus;
  onChanged: () => Promise<void> | void;
  /** "open": only the files the person has to do something about. */
  only?: "all" | "open";
  /** The posting before the files and the comparison after them (guided start). */
  withComparison?: boolean;
}) {
  const t = useTranslations("importStatus");
  const refusal = useRefusalReason();
  const files = status.files.filter((f) => only === "all" || f.state === "failed" || f.state === "question");
  const comparison = withComparison ? status.comparisons.at(-1) : undefined;
  if (files.length === 0 && !comparison) return null;
  const c = comparison?.state;
  const notDone = refusal(comparison?.error_code) ? "comparisonNotStarted" : "comparisonNotDone";
  return (
    <ul data-testid="import-files" className="overflow-hidden rounded-xl border border-outline-variant bg-white">
      {comparison && (
        <Row testId="import-posting" icon="done" tone="read" label={t("stateRead")}
          name={t("postingRow", { title: comparisonTitle(comparison) || t("untitled") })} />
      )}
      {files.map((f) => (
        <Row key={f.import_id} testId="import-file" icon={ICON[f.state]} tone={f.state} name={f.filename} label={t(LABEL[f.state])}>
          {(f.state === "failed" || f.state === "question") && <OpenFile file={f} onChanged={onChanged} />}
        </Row>
      ))}
      {comparison && (
        <Row
          testId="import-comparison"
          icon={c === "ready" ? "done" : c === "running" ? "active" : c === "failed" ? "failed" : "waiting"}
          tone={c === "ready" ? "read" : c === "running" ? "reading" : c === "failed" ? "failed" : "waiting"}
          name={t("comparisonRow")}
          label={t(
            c === "ready" ? "comparisonDone" : c === "running" ? "comparisonRunning" : c === "failed" ? notDone : "comparisonAfter",
          )}
        />
      )}
    </ul>
  );
}

export function ImportProgress({ status }: { status: ImportStatus }) {
  const share = status.total ? (status.read / status.total) * 100 : 0;
  return (
    <div aria-hidden="true" className="h-2 overflow-hidden rounded-full bg-surface-container-highest">
      <div className="h-full rounded-full bg-primary transition-[width] duration-500" style={{ width: `${share}%` }} />
    </div>
  );
}
