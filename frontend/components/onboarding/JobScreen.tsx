// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useEffect, useId, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { AllowanceStartLine, offerPlanChoice } from "@/components/plan/AllowanceStartLine";
import { FileRows, linkButton, primaryButton } from "@/components/import-status/FileRows";
import { StateIcon } from "@/components/import-status/StateIcon";
import { chooseGuidedStart, openQuestions, type ImportStatus } from "@/lib/import-status";
import { forgetPosting, keepPosting, keepSharedPosting, keptPosting, type PostingDraft } from "@/lib/guided-start";
import { cn } from "@/lib/utils";
import { StartScreen } from "./StartScreen";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

async function postJson(path: string, body: unknown): Promise<Response> {
  return fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** Screen 2: the posting. Without a CV the guided questions follow instead. */
export function JobScreen({ status, onChanged, onStatus, withoutCv }: {
  status: ImportStatus;
  onChanged: () => Promise<void>;
  onStatus: (status: ImportStatus) => void;
  withoutCv: boolean;
}) {
  const t = useTranslations("start");
  const tStatus = useTranslations("importStatus");
  const router = useRouter();
  const ids = useId();
  const [posting, setPosting] = useState<PostingDraft>({ mode: "url", url: "", text: "" });
  const { mode, url, text } = posting;
  function change(over: Partial<PostingDraft>) {
    const next = { ...posting, ...over };
    setPosting(next);
    keepPosting(next);
  }
  // Filled in, never submitted: a share must not spend anything (ADR-050 cl. 4c).
  useEffect(() => {
    keepSharedPosting();
    const kept = keptPosting();
    if (kept) setPosting(kept);
  }, []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The posting is stored and only the questions did not start: the next press
  // asks for them alone.
  const [stored, setStored] = useState<{ value: string; jobId: string; flowId: string } | null>(null);
  const meanwhile = status.active ? ` ${t("jobStatusBody")}` : null;
  const value = mode === "url" ? url.trim() : text.trim();

  async function submit() {
    if (!value || busy) return;
    offerPlanChoice();
    setBusy(true);
    setError(null);
    if (stored?.value === value) return questions(stored.jobId, stored.flowId);
    try {
      // One request makes the application and orders the comparison: closing the
      // page now loses nothing (ADR-109 cl. 11).
      const res = await postJson("/api/job/analyze", {
        [mode]: value,
        start_workflow: true,
      });
      if (!res.ok) {
        const detail = (await res.json().catch(() => null))?.detail;
        const code = typeof detail === "object" ? detail?.error_code : null;
        if (code === "jd_fetch_failed" || code === "linkedin_guest_fetch_disabled") {
          change({ mode: "text" });
          setError(t("linkBlocked"));
        } else if (mode === "url" && res.status === 422) {
          setError(t("linkInvalid"));
        } else {
          setError(t("jobFailed"));
        }
        setBusy(false);
        return;
      }
      forgetPosting();
      const job = (await res.json()) as { id: string; flow_session_id: string };
      if (withoutCv) {
        setStored({ value, jobId: job.id, flowId: job.flow_session_id });
        return questions(job.id, job.flow_session_id);
      }
      await onChanged();
    } catch {
      setError(t("jobFailed"));
    }
    setBusy(false);
  }

  async function questions(jobId: string, flowId: string) {
    try {
      router.push(await openQuestions(jobId, flowId));
    } catch {
      setError(t("questionsFailed"));
      setBusy(false);
    }
  }

  async function choose(choice: "profile_only" | "with_cv") {
    setBusy(true);
    setError(null);
    try {
      onStatus(await chooseGuidedStart(choice));
    } catch {
      setError(tStatus("actionFailed"));
    }
    setBusy(false);
  }

  const tab = (m: "url" | "text", label: string) => (
    <button
      type="button"
      role="tab"
      id={`${ids}-${m}`}
      aria-selected={mode === m}
      aria-controls={`${ids}-panel`}
      tabIndex={mode === m ? 0 : -1}
      data-testid={`jd-mode-${m}`}
      onClick={() => change({ mode: m })}
      onKeyDown={(e) => {
        if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
        const other = m === "url" ? "text" : "url";
        change({ mode: other });
        document.getElementById(`${ids}-${other}`)?.focus();
      }}
      className={cn(
        "min-h-11 flex-1 border-b-2 text-sm font-semibold transition-colors",
        mode === m ? "border-teal text-teal" : "border-gray-200 text-gray-600 hover:text-on-surface",
      )}
    >
      {label}
    </button>
  );

  return (
    <StartScreen
      testId="start-job"
      title={t("jobTitle")}
      lead={t(withoutCv ? "jobLeadNoCv" : "jobLead")}
      actions={
        <>
          <button type="button" disabled={busy} data-testid={withoutCv ? "start-with-cv" : "start-profile-only"}
            className={cn(linkButton, "justify-center")} onClick={() => void choose(withoutCv ? "with_cv" : "profile_only")}>
            {t(withoutCv ? "withCv" : "profileOnly")}
          </button>
          <button type="button" data-testid="start-compare" disabled={busy || !value} className={primaryButton} onClick={() => void submit()}>
            {t(busy ? "comparing" : withoutCv ? "toQuestions" : "compare")}
          </button>
        </>
      }
    >
      {status.total > 0 && !withoutCv && (
        <>
          <div data-testid="start-import-line" className="flex gap-3 rounded-xl border border-outline-variant bg-white px-3.5 py-3">
            <StateIcon state={status.active ? "active" : status.needs_answer ? "question" : "done"} />
            <p role="status" className="text-sm leading-normal text-on-surface">
              <strong className="font-bold">{t("jobStatusTitle", { done: status.read, total: status.total })}</strong>
{meanwhile}
            </p>
          </div>
          <FileRows status={status} onChanged={onChanged} only="open" />
        </>
      )}
      <div className="rounded-xl border border-gray-200 bg-white p-5 pt-3">
        <div role="tablist" className="flex">
          {tab("url", t("tabLink"))}
          {tab("text", t("tabText"))}
        </div>
        <div role="tabpanel" id={`${ids}-panel`} aria-labelledby={`${ids}-${mode}`} className="mt-4 flex flex-col gap-1.5">
          <label htmlFor={`${ids}-field`} className="text-sm font-semibold text-on-surface">
            {t(mode === "url" ? "linkLabel" : "textLabel")}
          </label>
          {mode === "url" ? (
            <input
              id={`${ids}-field`}
              type="url"
              inputMode="url"
              data-testid="jd-url-input"
              value={url}
              disabled={busy}
              onChange={(e) => change({ url: e.target.value })}
              onKeyDown={(e) => e.key === "Enter" && void submit()}
              className="min-h-12 w-full rounded-xl border border-gray-400 bg-white px-3.5 text-[15px] text-on-surface outline-none focus:border-teal focus:ring-2 focus:ring-teal/30"
            />
          ) : (
            <textarea
              id={`${ids}-field`}
              data-testid="jd-text-input"
              rows={8}
              value={text}
              disabled={busy}
              onChange={(e) => change({ text: e.target.value })}
              className="w-full resize-y rounded-xl border border-gray-400 bg-white px-3.5 py-2.5 text-[15px] text-on-surface outline-none focus:border-teal focus:ring-2 focus:ring-teal/30"
            />
          )}
          {error && <p role="alert" data-testid="jd-error" className="text-[13px] font-medium text-[#a32d2d]">{error}</p>}
        </div>
        <AllowanceStartLine />
      </div>
    </StartScreen>
  );
}
