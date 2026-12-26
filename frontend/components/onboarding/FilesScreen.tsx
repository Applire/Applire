// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { FileText, Upload, X } from "lucide-react";
import { UnsavedEditDialog } from "@/components/document/UnsavedEditDialog";
import { useUnsavedDraftGuard, type GuardedNav } from "@/components/document/useUnsavedDraftGuard";
import { rememberLater } from "@/lib/guided-start";
import { formatFileSize } from "@/components/ui/file-chip";
import { CV_UPLOAD_ACCEPT } from "@/components/ui/dropzone";
import { primaryButton, secondaryButton, useFailureText } from "@/components/import-status/FileRows";
import { acceptWithoutImages, useImportCapabilities } from "@/lib/import-capabilities";
import { CVImportError, startCvImport } from "@/lib/import-cv";
import { chooseGuidedStart, openQuestions, startedFlow, type ImportStatus, type WaitingPosting } from "@/lib/import-status";
import { useFileUpload } from "@/lib/hooks/use-file-upload";
import { cn } from "@/lib/utils";
import { NoCv } from "./NoCv";
import { StartScreen } from "./StartScreen";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

/**
 * Screen 1. The files are the server's from the moment "Weiter zur Stelle" is pressed.
 * With a `posting` that waits for a profile, no posting is asked for again: the files
 * lead to its comparison, and "no CV at hand" leads to its questions.
 */
export function FilesScreen({ posting, onUploaded, onStatus }: {
  posting?: WaitingPosting;
  /** How many files the server has taken from this screen so far. */
  onUploaded: (taken: number) => Promise<void>;
  onStatus: (status: ImportStatus) => void;
}) {
  const t = useTranslations("start");
  const tStatus = useTranslations("importStatus");
  const locale = useLocale();
  const router = useRouter();
  const failureText = useFailureText();
  const { imageImport } = useImportCapabilities();
  const { files, addFiles, removeFile } = useFileUpload();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const taken = useRef(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Refused at the door (too large, no allowance): no file on the server, so it
  // is named here.
  const [refused, setRefused] = useState<Record<string, string>>({});
  const waiting = files.filter(({ id }) => !refused[id]);
  // A browser cannot keep chosen files: leaving asks first.
  const [leaving, setLeaving] = useState<GuardedNav | null>(null);
  const guard = useUnsavedDraftGuard(waiting.length > 0, setLeaving);
  function leave() {
    const nav = leaving;
    setLeaving(null);
    if (!nav) return;
    guard.release();
    if (nav.kind === "back") return window.history.back();
    rememberLater();
    router.push(nav.href);
  }

  async function upload() {
    if (busy) return;
    setBusy(true);
    setError(null);
    if (posting) {
      try {
        await startedFlow(posting);
      } catch {
        setError(tStatus("actionFailed"));
        setBusy(false);
        return;
      }
    }
    let accepted = 0;
    let kept = 0;
    for (const { id, file } of waiting) {
      try {
        await startCvImport(file, { apiBase: API_BASE });
        accepted += 1;
        taken.current += 1;
        removeFile(id);
      } catch (e) {
        kept += 1;
        const code = e instanceof CVImportError ? e.errorCode : null;
        setRefused((prev) => ({ ...prev, [id]: failureText(code) }));
      }
    }
    // With a file refused the person reads why before going on.
    if (kept === 0 || accepted === 0) await onUploaded(taken.current);
    setBusy(false);
  }

  async function withoutCv() {
    setBusy(true);
    setError(null);
    try {
      if (posting) {
        router.push(await openQuestions(posting.job_id, await startedFlow(posting)));
        return;
      }
      onStatus(await chooseGuidedStart("without_cv"));
    } catch {
      setError(posting ? t("questionsFailed") : tStatus("actionFailed"));
    }
    setBusy(false);
  }

  const has = files.length > 0;
  return (
    <StartScreen
      testId="start-files"
      title={t("filesTitle")}
      lead={posting ? t("filesLeadWithJob", { title: posting.role_title || tStatus("untitled") }) : t("filesLead")}
      actions={
        has ? (
          <button
            type="button"
            data-testid="start-to-job"
            disabled={busy}
            className={cn(primaryButton, "md:ml-auto")}
            onClick={() => void (waiting.length > 0 ? upload() : onUploaded(taken.current))}
          >
            {t(busy ? "uploading" : posting ? "toComparison" : "toJob")}
          </button>
        ) : undefined
      }
    >
      {has && (
        <ul className="flex flex-col gap-2">
          {files.map(({ id, file }) => (
            <li
              key={id}
              data-testid="start-file"
              className={cn("rounded-xl px-4 py-1", refused[id] ? "bg-[#fdf1f1]" : "bg-surface-container-high")}
            >
              <div className="flex items-center gap-3">
                <FileText aria-hidden="true" className="h-[18px] w-[18px] shrink-0 text-teal" />
                <span className="min-w-0 flex-1 text-sm font-medium text-on-surface [overflow-wrap:anywhere]">
                  {file.name} <span className="text-[13px] font-normal text-on-surface-variant">{formatFileSize(file.size, locale)}</span>
                </span>
                <button
                  type="button"
                  disabled={busy}
                  aria-label={t("removeFile", { name: file.name })}
                  onClick={() => removeFile(id)}
                  className="-mr-2.5 flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-on-surface-variant hover:bg-white disabled:opacity-50"
                >
                  <X aria-hidden="true" className="h-4 w-4" />
                </button>
              </div>
              {refused[id] && <p role="alert" className="pb-2 pl-[30px] text-[13px] text-[#a32d2d]">{refused[id]}</p>}
            </li>
          ))}
        </ul>
      )}
      <div
        data-testid="upload-area"
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          if (!busy && e.dataTransfer.files.length > 0) addFiles(e.dataTransfer.files);
        }}
        className={cn(
          "flex flex-col items-center justify-center gap-3 rounded-xl border-2 border-dashed border-teal p-5 text-center",
          over ? "bg-surface-container" : "bg-white",
          !has && "min-h-[250px]",
        )}
      >
        <input
          ref={input}
          type="file"
          multiple
          data-testid="file-input"
          className="hidden"
          accept={imageImport ? CV_UPLOAD_ACCEPT : acceptWithoutImages(CV_UPLOAD_ACCEPT)}
          onChange={(e) => {
            if (e.target.files?.length) addFiles(e.target.files);
            e.target.value = "";
          }}
        />
        {!has && (
          <>
            <Upload aria-hidden="true" className="h-[30px] w-[30px] text-teal" />
            <p className="text-base font-semibold text-on-surface">{t("drop")}</p>
          </>
        )}
        <button type="button" disabled={busy} className={has ? secondaryButton : primaryButton} onClick={() => input.current?.click()}>
          {t(has ? "chooseMore" : "choose")}
        </button>
        <p className="text-[13px] text-on-surface-variant">{t(imageImport ? "formats" : "formatsNoImage")}</p>
      </div>
      {!has && (
        <>
          <p className="text-pretty text-sm leading-[1.55] text-on-surface-variant">{t("oneIsEnough")}</p>
          <NoCv disabled={busy} onChoose={() => void withoutCv()} />
        </>
      )}
      <UnsavedEditDialog
        open={leaving !== null}
        sectionLabel={null}
        title={t("filesUnsentTitle")}
        body={t("filesUnsentBody", { count: waiting.length })}
        onStay={() => {
          if (leaving?.kind === "back") guard.rearmBack();
          setLeaving(null);
        }}
        onDiscard={leave}
      />
      {error && <p role="alert" className="text-center text-[13px] text-[#a32d2d]">{error}</p>}
    </StartScreen>
  );
}
