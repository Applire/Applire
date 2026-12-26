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

import { useEffect, useRef, useState } from "react";
import { CV_UPLOAD_ACCEPT } from "@/components/ui/dropzone";
import { acceptWithoutImages, useImportCapabilities } from "@/lib/import-capabilities";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { announceLogConsentRefusal, isLogConsentRefusalCode } from "@/lib/log-consent";
import { formatUiDate } from "@/lib/format-date";
import { NoCvInFlow } from "@/components/onboarding/NoCv";
import { cn } from "@/lib/utils";
import { AppTopbar } from "@/components/shell/AppTopbar";
import {
  MergeGateDialog,
  type MergeGate,
  type ResolveAction,
  type StagedResolveResult,
} from "@/components/profile/MergeGateDialog";
import { getApiErrorMessage } from "@/lib/api/errors";
import { ProgressWidget, type ProgressStep } from "@/components/ui/progress-widget";
import {
  startCvImport,
  pollCvImport,
  CVImportError,
  importErrorMessageKey,
  isImportAllowanceRefusal,
  sourceTruncatedPercent,
  type CVUploadResult,
  type ImportNotAppliedItem,
  type MatchReceiptItem,
  type RestatedReceiptItem,
  type KeptSeparateItem,
  notAppliedLabel,
} from "@/lib/import-cv";
import { RecognisedMatches } from "@/components/profile/RecognisedMatches";
import { SecondNames } from "@/components/profile/SecondNames";
import { fetchImportSummary } from "@/lib/api/importSummary";
import type { SecondName } from "@/lib/api/secondNames";
import { RestatedBullets } from "@/components/profile/RestatedBullets";
import { analyzeGapsAsync } from "@/lib/gap-analysis";
import { STEP_ROUTE } from "@/lib/flow-routing";

// Open gate states still require the user to merge or discard; resolved_* are inert.
const OPEN_GATES: ReadonlySet<string> = new Set(["not_a_cv", "name_divergence", "review_not_run"]);

/** #838 lines 84/111 — an upload whose CV reached the profile: read, and either
 *  never held at a gate or merged from one. A failed, parked or discarded upload
 *  is not a profile to continue with. */
function reachedProfile(item: { status?: string; gate_status?: string | null }): boolean {
  if (item.status === "failed") return false;
  return !item.gate_status || item.gate_status === "resolved_merged";
}

/** MD-Q7 F8 — this flow's own upload: one that reached the profile and was made
 *  at or after the flow started (both server timestamps are UTC-aware). An
 *  earlier upload in the person's history is not this flow's. */
function reachedProfileInFlow(
  item: { status?: string; gate_status?: string | null; created_at: string },
  flowStartedAt: number | null,
): boolean {
  if (flowStartedAt === null || !reachedProfile(item)) return false;
  const at = Date.parse(item.created_at);
  return Number.isFinite(at) && at >= flowStartedAt;
}

// Empty string default lets Next.js rewrites handle /api/* routing in all environments
const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "";

interface UploadHistoryItem {
  id: string;
  original_filename: string;
  mime_type: string;
  byte_size: number;
  created_at: string;
  completeness_score: number | null;
  gate_status?: string | null;
  staged_name?: string | null;
  /** C9 — a failed import is listed until the same file is read later. */
  status?: "read" | "failed";
  error_code?: string | null;
}

interface GateInfo {
  gate: MergeGate;
  stagedId: string;
  accountName?: string | null;
  cvName?: string | null;
  /** R3-2 = B: the held job's read share, shown once the user merges it. */
  readPercent?: number | null;
}

interface ProfileImportViewProps {
  flowId?: string;
  // #704 (founder UAT, 2026-09-15) — the empty profile page embeds this view
  // inline, standalone (no flowId), and already renders its own AppTopbar;
  // this suppresses this view's OWN bar the same way `flowId` does for the
  // in-flow case (US223), just triggered explicitly rather than by a flowId.
  hideTopbar?: boolean;
  // #704 — lets the caller re-fetch (e.g. the profile page's empty state)
  // after a successful merge, without a full page reload. Called once the
  // merge/import has landed, alongside the existing success-strip state.
  onImported?: () => void;
}

// F3 (#72): route every upload/flow error through the shared sanitiser so raw
// pydantic noise (e.g. "Input should be a valid UUID…") never reaches the user.
async function readApiError(res: Response): Promise<string> {
  return getApiErrorMessage(res);
}

// The current phase of an in-flight update (#114 / US177): honest, stepped labels
// instead of a static "Uploading…" through minutes of LLM merge work.
// "analysing" (#677): the in-flow path with a job runs the async gap analysis
// before it advances the flow — a third, honestly named step.
type UploadPhase = "idle" | "uploading" | "merging" | "importing" | "analysing";

export function ProfileImportView({ flowId, hideTopbar, onImported }: ProfileImportViewProps) {
  const t = useTranslations("profileImport");
  const locale = useLocale();
  const tp = useTranslations("profileUpdate");
  const tg = useTranslations("mergeGate");
  const tproc = useTranslations("processing");
  const tLogConsent = useTranslations("logConsent");
  const router = useRouter();
  // #789 L12: an instance without a runnable OCR backend cannot read images — stop
  // inviting them (picker + format line); a dropped image still fails with its cause.
  const { imageImport } = useImportCapabilities();

  const [loading, setLoading] = useState(false);
  const [phase, setPhase] = useState<UploadPhase>("idle");
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState("");
  const [flowError, setFlowError] = useState("");
  const [completenessScore, setCompletenessScore] = useState<number | null>(null);
  const [uploadSuccess, setUploadSuccess] = useState(false);
  // #615 — the merge's own carried-predicate fact for the strip below.
  const [notApplied, setNotApplied] = useState<ImportNotAppliedItem[]>([]);
  // R3-2 = B: the share of an over-long file the import read (null = all of it).
  const [truncatedPercent, setTruncatedPercent] = useState<number | null>(null);
  // #717 — the merge's recognised pairs ("Schon in deinem Profil").
  const [matched, setMatched] = useState<MatchReceiptItem[]>([]);
  const [restated, setRestated] = useState<RestatedReceiptItem[]>([]);
  // FS-6 — bindings the import kept apart (#801 refusals).
  const [secondNames, setSecondNames] = useState<SecondName[]>([]);
  const [keptSeparate, setKeptSeparate] = useState<KeptSeparateItem[]>([]);
  const [history, setHistory] = useState<UploadHistoryItem[]>([]);
  // MD-Q7 F8 — when this flow started; the resume strip reads only uploads since.
  const [flowStartedAt, setFlowStartedAt] = useState<number | null>(null);
  const [gateInfo, setGateInfo] = useState<GateInfo | null>(null);

  const mainInputRef = useRef<HTMLInputElement>(null);
  const linkedinInputRef = useRef<HTMLInputElement>(null);
  // Aborts an in-flight import poll if the view unmounts, so a long merge can't
  // outlive the component. A fresh controller per mount; handleFile reads the
  // signal lazily at call time (StrictMode-safe — events fire on the live mount).
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    abortRef.current = controller;
    return () => controller.abort();
  }, []);

  // Heartbeat while a step runs — a long LLM merge must never read as a hang.
  useEffect(() => {
    if (!loading) {
      setElapsed(0);
      return;
    }
    const id = setInterval(() => setElapsed((e) => e + 1), 1000);
    return () => clearInterval(id);
  }, [loading]);

  useEffect(() => {
    fetch(`${API_BASE}/api/profile/uploads`)
      .then((r) => (r.ok ? r.json() : []))
      .then(setHistory)
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!flowId) return;
    fetch(`${API_BASE}/api/flow/${flowId}/state`)
      .then((r) => (r.ok ? r.json() : null))
      .then((state: { created_at?: string } | null) => {
        const at = state?.created_at ? Date.parse(state.created_at) : NaN;
        setFlowStartedAt(Number.isFinite(at) ? at : null);
      })
      .catch(() => {});
  }, [flowId]);

  function refreshHistory() {
    fetch(`${API_BASE}/api/profile/uploads`)
      .then((r) => (r.ok ? r.json() : []))
      .then(setHistory)
      .catch(() => {});
  }

  async function handleFile(file: File) {
    setError("");
    setFlowError("");
    setUploadSuccess(false);
    setCompletenessScore(null);
    setNotApplied([]);
    setTruncatedPercent(null);
    setMatched([]);
    setRestated([]);
    setKeptSeparate([]);
    setLoading(true);
    const isZip = file.name.toLowerCase().endsWith(".zip");
    try {
      // Both branches resolve to the async import job's CVUploadResponse.
      let data: CVUploadResult;

      if (isZip) {
        // #789 L31: the LinkedIn archive runs the same full ingest chain as a CV
        // (#367), so it goes through the async import job too — the synchronous
        // POST /api/profile/import is cut by the proxy's 300 s read timeout. Same
        // start → poll as the CV branch; the poll phase keeps its own honest label
        // ("Importing LinkedIn archive…").
        setPhase("uploading");
        const importId = await startCvImport(file, {
          apiBase: API_BASE,
          source: "linkedin",
          signal: abortRef.current?.signal,
        });
        setPhase("importing");
        data = await pollCvImport(importId, {
          apiBase: API_BASE,
          signal: abortRef.current?.signal,
        });
      } else {
        // #114 / US177 (and the E036 follow-up TODO): the CV path runs through the
        // async import job like the onboarding overlay — the POST returns fast (the
        // upload phase), the LLM parse+merge is polled (the merge phase). No more
        // static "Uploading…" through minutes of merge work, and no proxy 504
        // dropping the CV on a slow model.
        setPhase("uploading");
        const importId = await startCvImport(file, {
          apiBase: API_BASE,
          signal: abortRef.current?.signal,
        });
        setPhase("merging");
        data = await pollCvImport(importId, {
          apiBase: API_BASE,
          signal: abortRef.current?.signal,
        });
      }

      // US167: the pre-merge gate held the merge. Park nothing happened to the
      // profile — open the resolve dialog instead of treating it as a success.
      if (data.status === "GATED") {
        setGateInfo({
          gate: data.gate as MergeGate,
          stagedId: data.staged_id as string,
          accountName: data.account_name,
          cvName: data.cv_name,
          readPercent: sourceTruncatedPercent(data.source_truncated),
        });
        refreshHistory();
        return;
      }

      await proceedAfterUpdate(
        data.completeness_score ?? null,
        data.not_applied,
        data.matched,
        sourceTruncatedPercent(data.source_truncated),
        data.restated,
        data.kept_separate,
      );
    } catch (e: unknown) {
      if (e instanceof DOMException && e.name === "AbortError") return; // unmounted
      if (e instanceof CVImportError) {
        // Stable machine code from the import job — localized, never raw text.
        if (isLogConsentRefusalCode(e.errorCode)) {
          announceLogConsentRefusal();
          setError(tLogConsent("cardTitle"));
        } else if (isImportAllowanceRefusal(e.errorCode)) {
          // DH item 1 (adv/plans F9 precedent): the allowance dialog explains a
          // refusal; the file was not "unreadable".
          setError("");
        } else {
          setError(tproc(importErrorMessageKey(e.errorCode, e.retried)));
        }
      } else {
        setError(e instanceof Error ? e.message : t("uploadErrorGeneric"));
      }
    } finally {
      setLoading(false);
      setPhase("idle");
    }
  }

  /** What the import just kept; without the summary the profile page still tells it. */
  function loadSecondNames() {
    fetchImportSummary()
      .then((s) => setSecondNames(s.second_names ?? []))
      .catch(() => setSecondNames([]));
  }

  /** Shared post-merge path: surface the success strip, refresh history, advance. */
  async function proceedAfterUpdate(
    completeness: number | null,
    notAppliedItems?: ImportNotAppliedItem[],
    matchedItems?: MatchReceiptItem[],
    readPercent: number | null = null,
    restatedItems?: RestatedReceiptItem[],
    keptSeparateItems?: KeptSeparateItem[],
  ) {
    setCompletenessScore(completeness);
    setNotApplied(notAppliedItems ?? []);
    setTruncatedPercent(readPercent);
    setMatched(matchedItems ?? []);
    setRestated(restatedItems ?? []);
    setKeptSeparate(keptSeparateItems ?? []);
    loadSecondNames();
    setUploadSuccess(true);
    refreshHistory();
    onImported?.();

    if (flowId) await advanceFlow(flowId);
    // F3 (#72): standalone updates no longer silently bounce the user. We show a
    // success strip with an explicit "Review what changed" CTA into the merge
    // review (/profile#import-summary, R2-8 (9)) instead, so the hand-off is clear.
  }

  /** In-flow hand-off to the gap step; a failure lands in the amber strip with a retry. */
  async function advanceFlow(fId: string) {
    setFlowError("");
    try {
      await proceedToGaps(fId);
    } catch (fe: unknown) {
      if (fe instanceof DOMException && fe.name === "AbortError") return; // unmounted
      setFlowError(fe instanceof Error ? fe.message : t("flowErrorGeneric"));
    }
  }

  function goToReview() {
    // R2-8 (9) — the user-language summary, not the technical log.
    router.push("/profile#import-summary");
  }

  async function handleGateResolved(action: ResolveAction, _data: StagedResolveResult) {
    const readPercent = gateInfo?.readPercent ?? null;
    setGateInfo(null);
    if (action === "merge") {
      await proceedAfterUpdate(
        _data.completeness_score ?? null,
        _data.not_applied,
        _data.matched,
        readPercent,
        _data.restated,
        _data.kept_separate,
      );
    } else {
      refreshHistory();
    }
  }

  function reviewParkedUpload(item: UploadHistoryItem) {
    if (!item.gate_status || !OPEN_GATES.has(item.gate_status)) return;
    setGateInfo({
      gate: item.gate_status as MergeGate,
      stagedId: item.id,
      cvName: item.staged_name,
    });
  }

  async function proceedToGaps(fId: string) {
    const stateRes = await fetch(`${API_BASE}/api/flow/${fId}/state`);
    if (!stateRes.ok) throw new Error(t("flowNotFound"));
    const { job_id } = await stateRes.json();

    // N1: the common first-timer path is an in-flow import WITHOUT a JD. With no
    // job_id, gap analysis isn't applicable — calling /api/job/null/gaps 422s and
    // surfaces a spurious "Invalid input" warning. Skip the gap auto-advance and
    // let the user review what changed (same hand-off as the standalone path).
    // RULING V-4 = B (founder, 2026-11-07): no posting → the import summary.
    if (!job_id) {
      router.push("/profile#import-summary");
      return;
    }

    // #677: the synchronous POST /api/job/{id}/gaps was removed with the async gap
    // jobs (97915fc3, 2026-07-01) — only GET remains, so this path answered 405.
    // Start the gap job and poll it exactly like the flow index does
    // (analyzeGapsAsync), then advance with its id as the step's artifact.
    setLoading(true);
    setPhase("analysing");
    let gapId: string;
    try {
      const gap = await analyzeGapsAsync(job_id, {
        apiBase: API_BASE,
        signal: abortRef.current?.signal,
      });
      gapId = gap.id;
    } catch (e: unknown) {
      if (e instanceof DOMException && e.name === "AbortError") throw e;
      throw new Error(t("gapAnalysisFailed"));
    } finally {
      setLoading(false);
      setPhase("idle");
    }

    const advRes = await fetch(`${API_BASE}/api/flow/${fId}/advance`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ step: "gap_analysis", artifact_id: gapId }),
    });
    if (!advRes.ok) throw new Error(await readApiError(advRes));
    // Route by the step the backend now reports (the flow index's own rule,
    // STEP_ROUTE) rather than a hard-coded segment. Not a push to the bare
    // /flow/{id}: the flow layout keeps `ready` across in-flow navigation, so
    // the index page would mount and advance the flow a second time.
    const newState = await advRes.json().catch(() => ({}));
    const segment = STEP_ROUTE[(newState as { current_step?: string }).current_step ?? ""];
    router.push(segment ? `/flow/${fId}/${segment}` : `/flow/${fId}`);
  }

  return (
    <>
      {/* Standalone (/profile/upload) needs its own bar; inside a flow
          (flowId set) the flow layout already renders AppTopbar (mode="flow")
          — a second bar here would stack two bars on one page (US223).
          #704: the empty profile page embeds this view under ITS OWN topbar
          and passes hideTopbar for the same reason. */}
      {!flowId && !hideTopbar && (
        <AppTopbar
          mode="detail"
          backHref="/profile"
          backLabelKey="shell.profile"
          pageTitle={tp("importTitle")}
        />
      )}
    <div className="p-8 max-w-[1100px] mx-auto">
      <div className="grid grid-cols-1 lg:grid-cols-[1fr_320px] gap-6">
        {/* ── Left column ── */}
        <div>
          <input
            ref={mainInputRef}
            data-testid="main-file-input"
            type="file"
            accept={`${imageImport ? CV_UPLOAD_ACCEPT : acceptWithoutImages(CV_UPLOAD_ACCEPT)},.zip`}
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) handleFile(file);
              e.target.value = "";
            }}
          />
          <input
            ref={linkedinInputRef}
            data-testid="linkedin-file-input"
            type="file"
            accept=".zip,.pdf"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) handleFile(file);
              e.target.value = "";
            }}
          />

          {/* Glass dropzone */}
          <div
            className={cn(
              "bg-white/90 backdrop-blur-md border-2 border-dashed border-outline-variant rounded-xl",
              "p-10 flex flex-col items-center justify-center text-center cursor-pointer",
              "shadow-[0_0_40px_-10px_rgba(0,51,153,0.12)] transition-all duration-200",
              "hover:border-primary hover:border-solid",
              loading && "opacity-60 pointer-events-none"
            )}
            onClick={() => mainInputRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const file = e.dataTransfer.files[0];
              if (file) handleFile(file);
            }}
          >
            <div className="w-[72px] h-[72px] rounded-full bg-gradient-to-br from-primary to-primary-container flex items-center justify-center mb-4 shadow-[0_8px_24px_rgba(0,51,153,0.25)]">
              {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
              <span aria-hidden="true" className="material-symbols-outlined text-white text-[36px]" style={{ fontVariationSettings: "'FILL' 1" }}>cloud_upload</span>
            </div>
            <h3 className="font-manrope text-[18px] font-bold text-primary mb-1.5">
              {t("dropTitle")}
            </h3>
            <p className="text-sm text-on-surface-variant mb-5 leading-relaxed max-w-xs">
              {t(imageImport ? "subtitle" : "subtitleNoImage")}
            </p>
            <button
              type="button"
              data-testid="main-upload-button"
              className="bg-primary-container text-primary px-6 py-2 rounded-full text-sm font-bold hover:bg-primary-fixed-dim transition-colors"
              onClick={(e) => { e.stopPropagation(); mainInputRef.current?.click(); }}
              disabled={loading}
            >
              {t("browse")}
            </button>
            <p className="text-[11px] text-outline-variant mt-3">
              {t(imageImport ? "formats" : "formatsNoImage")}
            </p>
          </div>

          {/* LinkedIn secondary card */}
          <button
            type="button"
            className="w-full mt-4 bg-white border border-outline-variant rounded-xl p-3.5 flex items-center gap-4 hover:shadow-md transition-all hover:-translate-y-px text-left disabled:opacity-60"
            onClick={() => linkedinInputRef.current?.click()}
            disabled={loading}
          >
            <div className="w-11 h-11 rounded-[10px] bg-[#0077b5]/10 flex items-center justify-center flex-shrink-0">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="#0077b5" aria-hidden="true">
                <path d="M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14m-.5 15.5v-5.3a3.26 3.26 0 0 0-3.26-3.26c-.85 0-1.84.52-2.32 1.3v-1.11h-2.79v8.37h2.79v-4.93c0-.77.62-1.4 1.39-1.4a1.4 1.4 0 0 1 1.4 1.4v4.93h2.79M6.88 8.56a1.68 1.68 0 0 0 1.68-1.68c0-.93-.75-1.69-1.68-1.69a1.69 1.69 0 0 0-1.69 1.69c0 .93.76 1.68 1.69 1.68m1.39 9.94v-8.37H5.5v8.37h2.77z" />
              </svg>
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-[13px] font-bold text-primary">{t("linkedinCardTitle")}</p>
              <p className="text-[11px] text-on-surface-variant mt-0.5 leading-snug">{t("linkedinCardDesc")}</p>
            </div>
            {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- Material Symbols icon name */}
            <span aria-hidden="true" className="material-symbols-outlined text-outline-variant text-[20px]">chevron_right</span>
          </button>

          {flowId && <NoCvInFlow flowId={flowId} disabled={loading} />}

          {/* Stepped progress while the update runs (#114 / US177) — the widget
              names the actual phase; the heartbeat keeps a long LLM merge from
              reading as a hang. */}
          {loading && (
            <div
              data-testid="import-progress"
              className="mt-3 bg-white/90 backdrop-blur-md border border-outline-variant rounded-xl p-5 flex flex-col items-center shadow-[0_0_40px_-10px_rgba(0,51,153,0.1)]"
            >
              <ProgressWidget
                steps={
                  phase === "importing"
                    ? ([
                        { label: t("stepUploading"), status: "done" },
                        { label: t("stepImporting"), status: "active" },
                      ] as ProgressStep[])
                    : ([
                        {
                          label: t("stepUploading"),
                          status: phase === "uploading" ? "active" : "done",
                        },
                        {
                          label: t("stepMerging"),
                          status:
                            phase === "merging"
                              ? "active"
                              : phase === "analysing"
                                ? "done"
                                : "pending",
                        },
                        // #677: only on the in-flow path with a job, and only
                        // once it runs — a no-JD import never shows this step.
                        ...(phase === "analysing"
                          ? [{ label: t("stepAnalysingGaps"), status: "active" }]
                          : []),
                      ] as ProgressStep[])
                }
                title={t("progressTitle")}
              />
              <p
                data-testid="import-heartbeat"
                className="text-xs text-on-surface-variant mt-3 text-center"
              >
                {elapsed >= 20
                  ? tproc("stillWorkingElapsed", { seconds: elapsed })
                  : tproc("stillWorking")}
              </p>
            </div>
          )}

          {/* Success strip */}
          {uploadSuccess && !error && (
            <div
              data-testid="upload-success-strip"
              className="mt-3 flex flex-wrap items-center gap-2.5 bg-[#dcfce7] border border-[#86efac] rounded-[10px] px-4 py-3"
            >
              {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
              <span aria-hidden="true" className="material-symbols-outlined text-[#16a34a] text-[20px]" style={{ fontVariationSettings: "'FILL' 1" }}>check_circle</span>
              <span className="text-[13px] font-semibold text-[#166534]">
                {completenessScore !== null
                  ? t("successWithScore", { score: Math.round(completenessScore * 100) })
                  : t("successNoScore")}
              </span>
              {/* F3 (#72): clear post-merge hand-off into the merge review.
                  N1: show whenever there's a merge to review — not only on the
                  standalone path. The in-flow path with a JD redirects to /gaps
                  before this renders, so this CTA only surfaces when there is no
                  onward gap step (standalone, or in-flow without a JD). */}
              <button
                type="button"
                data-testid="review-merge-cta"
                onClick={goToReview}
                className="ml-auto inline-flex items-center gap-1 text-[12px] font-bold text-[#166534] px-3 py-1.5 rounded-full border border-[#16a34a]/40 hover:bg-[#16a34a]/10 transition-colors"
              >
                {t("reviewCta")}
                {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- Material Symbols icon name */}
                <span aria-hidden="true" className="material-symbols-outlined text-[16px]">arrow_forward</span>
              </button>
            </div>
          )}

          {/* #615 — the merge's own carried-predicate fact: some entries did
              not merge automatically. The CTA above already routes into the
              import log where the full per-entry detail lives. */}
          {uploadSuccess && !error && notApplied.length > 0 && (
            <p
              data-testid="upload-not-applied-note"
              className="mt-2 text-[12px] text-on-surface-variant"
            >
              {tproc("notAppliedNote", {
                count: notApplied.length,
                labels:
                  notApplied
                    .slice(0, 3)
                    .map(notAppliedLabel)
                    .join(", ") +
                  (notApplied.length > 3
                    ? " " + tproc("notAppliedMore", { count: notApplied.length - 3 })
                    : ""),
              })}
            </p>
          )}

          {/* R3-2 = B — an over-long file was read only in part; the rest never
              reached the profile. */}
          {uploadSuccess && !error && truncatedPercent !== null && (
            <p
              data-testid="upload-source-truncated-note"
              className="mt-2 text-[12px] text-on-surface-variant"
            >
              {tproc("sourceTruncatedNote", { percent: truncatedPercent })}
            </p>
          )}

          {/* #889 (R2-12) — names kept from a CV in the other language. */}
          {uploadSuccess && !error && (
            <SecondNames names={secondNames} onChanged={() => { loadSecondNames(); onImported?.(); }} />
          )}
          {/* #717 — entries recognised as already in the profile, with undo. */}
          {uploadSuccess && !error && (matched.length > 0 || keptSeparate.length > 0) && (
            <RecognisedMatches matched={matched} keptSeparate={keptSeparate} onSeparated={() => onImported?.()} />
          )}
          {/* D-B3V6 (ruling V-3 = A) — second-source bullets held back as
              restatements of a held bullet; "Trotzdem übernehmen" writes one. */}
          {uploadSuccess && !error && restated.length > 0 && (
            <RestatedBullets restated={restated} onApplied={() => onImported?.()} />
          )}

          {/* #838 lines 84/111 (WP-Q4 d) — a flow left at cv_import (the page was
              closed while the dashboard overlay ran) is routed here from /flow,
              /gaps and /processing, though a read CV is already in the profile.
              Offer the hand-off to the gap step with that profile — the same
              path the #677 retry takes — instead of a second upload. */}
          {flowId && !loading && !uploadSuccess && !flowError && !error && history.some((item) => reachedProfileInFlow(item, flowStartedAt)) && (
            <div
              data-testid="flow-resume"
              className="mt-3 flex flex-col items-start gap-2.5 sm:flex-row sm:items-center bg-surface-container border border-outline-variant rounded-[10px] px-4 py-3"
            >
              <span className="text-[13px] text-on-surface">{t("resumeWithProfile")}</span>
              <button
                type="button"
                data-testid="flow-resume-button"
                onClick={() => void advanceFlow(flowId)}
                className="sm:ml-auto shrink-0 text-[12px] font-bold text-primary px-3 py-1.5 rounded-full border border-primary/40 hover:bg-primary/5 transition-colors"
              >
                {t("resumeWithProfileAction")}
              </button>
            </div>
          )}

          {/* Upload error strip */}
          {error && (
            <div className="mt-3 flex items-center gap-2.5 bg-red-50 border border-red-200 rounded-[10px] px-4 py-3">
              {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
              <span aria-hidden="true" className="material-symbols-outlined text-red-500 text-[20px]" style={{ fontVariationSettings: "'FILL' 1" }}>error</span>
              <span className="text-[13px] font-semibold text-red-700">{error}</span>
            </div>
          )}

          {/* Flow navigation error strip — shown alongside success strip */}
          {flowError && (
            <div className="mt-3 flex items-center gap-2.5 bg-amber-50 border border-amber-200 rounded-[10px] px-4 py-3">
              {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
              <span aria-hidden="true" className="material-symbols-outlined text-amber-500 text-[20px]" style={{ fontVariationSettings: "'FILL' 1" }}>warning</span>
              <span className="text-[13px] font-semibold text-amber-700">{flowError}</span>
              {/* #677: the profile merge already landed — retry only the hand-off
                  to the gap step, never the upload. */}
              {flowId && !loading && (
                <button
                  type="button"
                  data-testid="flow-retry"
                  onClick={() => void advanceFlow(flowId)}
                  className="ml-auto text-[12px] font-bold text-amber-800 px-3 py-1.5 rounded-full border border-amber-400/60 hover:bg-amber-100 transition-colors"
                >
                  {tproc("retry")}
                </button>
              )}
            </div>
          )}
        </div>

        {/* ── Right column ── */}
        <div className="flex flex-col gap-5">
          {/* Upload history */}
          <div
            data-testid="upload-history-panel"
            className="bg-white/90 backdrop-blur-md border border-outline-variant rounded-xl p-[18px] shadow-[0_0_40px_-10px_rgba(0,51,153,0.1)]"
          >
            <div className="flex items-center justify-between mb-3.5">
              <span className="font-manrope text-[15px] font-bold text-primary">{t("historyTitle")}</span>
              {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- Material Symbols icon name */}
              <span aria-hidden="true" className="material-symbols-outlined text-[20px] text-on-surface-variant">history</span>
            </div>
            {history.length === 0 ? (
              <p className="text-[12px] text-outline text-center py-4">{t("historyEmpty")}</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {history.slice(0, 3).map((item) => {
                  const isLinkedIn =
                    item.mime_type === "application/zip" ||
                    item.original_filename.toLowerCase().endsWith(".zip");
                  const isOpenGate =
                    !!item.gate_status && OPEN_GATES.has(item.gate_status);
                  if (item.status === "failed") {
                    return (
                      <li
                        key={item.id}
                        data-testid="upload-history-failed"
                        className="flex items-center gap-2.5 px-2.5 py-2 rounded-lg bg-critical/5 border border-critical/20"
                      >
                        <span
                          aria-hidden="true"
                          className="material-symbols-outlined text-[20px] text-critical"
                          style={{ fontVariationSettings: "'FILL' 0" }}
                        >
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- Material Symbols icon name */}
                          {"error"}
                        </span>
                        <div className="flex-1 min-w-0">
                          <p className="text-[12px] font-semibold text-primary truncate">
                            {item.original_filename}
                          </p>
                          <p className="text-[10px] font-semibold text-critical mt-0.5">
                            {t("historyFailed")}
                          </p>
                        </div>
                        <button
                          type="button"
                          data-testid="upload-history-retry"
                          onClick={() =>
                            (isLinkedIn ? linkedinInputRef : mainInputRef).current?.click()
                          }
                          className="flex-shrink-0 text-[11px] font-bold text-primary px-2 py-1 rounded-md hover:bg-surface-container-low"
                        >
                          {t("historyRetry")}
                        </button>
                      </li>
                    );
                  }
                  return (
                    <li
                      key={item.id}
                      className={cn(
                        "flex items-center gap-2.5 px-2.5 py-2 rounded-lg",
                        isOpenGate
                          ? "bg-amber-50 border border-amber-200"
                          : "bg-surface-container-low"
                      )}
                    >
                      <span
                        aria-hidden="true"
                        className={cn(
                          "material-symbols-outlined text-[20px]",
                          isOpenGate
                            ? "text-amber-600"
                            : isLinkedIn
                              ? "text-[#0077b5]"
                              : "text-primary"
                        )}
                        style={{ fontVariationSettings: "'FILL' 0" }}
                      >
                        {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- Material Symbols icon names */}
                        {isOpenGate ? "error" : isLinkedIn ? "link" : "description"}
                      </span>
                      <div className="flex-1 min-w-0">
                        <p className="text-[12px] font-semibold text-primary truncate">
                          {item.original_filename}
                        </p>
                        {isOpenGate ? (
                          <p className="text-[10px] font-semibold text-amber-700 mt-0.5">
                            {tg("badge")}
                          </p>
                        ) : (
                          <p className="text-[10px] text-on-surface-variant mt-0.5">
                            {formatUiDate(item.created_at, locale)}
                            {item.completeness_score !== null && (
                              <>
                                {" · "}{Math.round(item.completeness_score * 100)}{" %"}
                              </>
                            )}
                          </p>
                        )}
                      </div>
                      {isOpenGate ? (
                        <button
                          type="button"
                          data-testid="gate-review-btn"
                          onClick={() => reviewParkedUpload(item)}
                          className="flex-shrink-0 text-[11px] font-bold text-amber-700 px-2 py-1 rounded-md hover:bg-amber-100"
                        >
                          {tg("reviewAction")}
                        </button>
                      ) : (
                        /* Decorative only — no action */
                        <span className="material-symbols-outlined text-[16px] text-outline-variant" aria-hidden="true">
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- Material Symbols icon names */}
                          {isLinkedIn ? "refresh" : "download"}
                        </span>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
            <button type="button" disabled className="w-full mt-3 py-1.5 text-[12px] font-bold text-primary bg-transparent border-none cursor-pointer hover:underline disabled:cursor-not-allowed disabled:opacity-50">
              {t("viewAll")}
            </button>
          </div>

          {/* AI context card */}
          <div className="rounded-xl p-[18px] bg-primary text-white relative overflow-hidden">
            <svg
              className="absolute inset-0 w-full h-full opacity-10 pointer-events-none"
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              <path d="M0 100 Q 25 0 50 100 T 100 100" fill="none" stroke="white" strokeWidth="0.5" />
            </svg>
            <div className="relative z-10">
              <div className="flex items-center gap-1.5 mb-2">
                {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                <span aria-hidden="true" className="material-symbols-outlined text-[18px] text-secondary-container" style={{ fontVariationSettings: "'FILL' 1" }}>auto_awesome</span>
                <span className="text-[10px] font-semibold tracking-widest uppercase text-primary-fixed-dim">
                  {t("whyTag")}
                </span>
              </div>
              <h4 className="font-manrope text-[15px] font-bold mb-1.5">{t("whyTitle")}</h4>
              <p className="text-[12px] leading-relaxed opacity-85">{t("whyBody")}</p>
            </div>
          </div>
        </div>
      </div>
    </div>

    {gateInfo && (
      <MergeGateDialog
        gate={gateInfo.gate}
        stagedId={gateInfo.stagedId}
        accountName={gateInfo.accountName}
        cvName={gateInfo.cvName}
        onResolved={handleGateResolved}
        onCancel={() => setGateInfo(null)}
      />
    )}
    </>
  );
}
