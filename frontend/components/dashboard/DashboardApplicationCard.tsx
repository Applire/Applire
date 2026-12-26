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


import { useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { formatUiDate } from "@/lib/format-date";
import { cn } from "@/lib/utils";
import { markApplicationHired } from "@/lib/profile-roles";
import { patchApplicationStatus } from "@/lib/api/applications";
import { UserStatusChipSelect } from "@/components/applications/UserStatusChipSelect";
import { useRefusalReason } from "@/components/import-status/refusal";
import { scoreToPercent } from "@/lib/match-utils";
import { profileStartHref } from "@/lib/import-status";
import type { StaleCVInfo } from "@/lib/stale-cv";

export type CardStatus = "in_progress" | "cv_ready" | "interrupted" | "tracking";

// Non-user-facing Material Symbols identifiers — JS consts to avoid the JSX literal rule
const SOURCE_LINK_ICON = "open_in_new";
const SENT_BADGE_ICON = "send";
const STALE_CV_ICON = "trending_up";
const STALE_CV_LIMIT_ICON = "info";

export interface DashboardApplicationCardProps {
  applicationId: string;
  roleTitle: string | null;
  companyName: string | null;
  workflowStatus: string;
  userStatus?: string;
  updatedAt: string;
  sourceUrl?: string | null;
  /** Pinned submitted CV (E039/US219) — presence drives the sent badge. */
  submittedCvId?: string | null;
  /** The pin's version identity: its creation date (see ApplicationResponse). */
  submittedCvCreatedAt?: string | null;
  /** Stale-CV hint (E039/US221): profile grew after the newest CV — badge only;
      the full nudge (delta + re-tailor + dismiss) lives on the detail page. */
  staleCv?: StaleCVInfo | null;
  /** E12-788:L21 read model: a letter is ready too — the chip names both documents (#789). */
  coverLetterReady?: boolean;
  /** ADR-109 — where the comparison with the posting stands, before the interview. */
  comparison?: "waiting" | "running" | "ready" | "failed" | "no_profile" | null;
  /** The code of a failed comparison: a refusal (consent, key, limit) or an error. */
  comparisonError?: string | null;
  /** #891 — the stored score of the current comparison (0–1), the gap view's number. */
  matchScore?: number | null;
  /** #891 — profile or posting changed since that comparison. */
  matchInputsChanged?: boolean;
  /** Starts the comparison; answers with the code of a refusal or error, else null. */
  onStartComparison?: () => Promise<string | null>;
  /** Notifies the dashboard after a successful status PATCH (filter chips re-count). */
  onStatusChange?: (userStatus: string) => void;
}

function deriveCardStatus(workflowStatus: string, updatedAt: string): CardStatus {
  if (workflowStatus === "completed") return "cv_ready";
  if (workflowStatus === "none") return "tracking";
  const hoursAgo = (Date.now() - new Date(updatedAt).getTime()) / 36e5;
  if (workflowStatus === "analyzing" || workflowStatus === "interviewing" || workflowStatus === "cv_generating") {
    return hoursAgo > 48 ? "interrupted" : "in_progress";
  }
  return "in_progress";
}

type ChipKey = "chipInProgress" | "chipCvReady" | "chipCvAndLetterReady" | "chipInterrupted" | "chipTracking" | "chipComparisonReady" | "chipComparisonFailed";

const CHIP: Record<CardStatus, { labelKey: ChipKey; className: string }> = {
  in_progress:  { labelKey: "chipInProgress",  className: "bg-teal-container text-primary" },
  cv_ready:     { labelKey: "chipCvReady",     className: "bg-[#dcfce7] text-[#166534]" },
  interrupted:  { labelKey: "chipInterrupted", className: "bg-[#fef9c3] text-[#854d0e]" },
  tracking:     { labelKey: "chipTracking",    className: "bg-[#f1f5f9] text-[#64748b]" },
};

const COMPARISON_CHIP: Partial<Record<string, ChipKey>> = {
  ready: "chipComparisonReady",
  failed: "chipComparisonFailed",
};

const ACTION_CLASS =
  "min-h-11 rounded-xl border border-outline-variant bg-white px-5 text-sm font-semibold text-on-surface hover:bg-surface-container disabled:opacity-50";

export function DashboardApplicationCard({
  applicationId,
  roleTitle,
  companyName,
  workflowStatus,
  userStatus,
  updatedAt,
  sourceUrl,
  submittedCvId,
  submittedCvCreatedAt,
  staleCv,
  coverLetterReady = false,
  comparison = null,
  comparisonError = null,
  matchScore = null,
  matchInputsChanged = false,
  onStartComparison,
  onStatusChange,
}: DashboardApplicationCardProps) {
  const router = useRouter();
  const tDash = useTranslations("dashboard");
  const locale = useLocale();
  const status = deriveCardStatus(workflowStatus, updatedAt);
  const refusalText = useRefusalReason();
  const refusedBecause = refusalText(comparisonError);
  // #789: "LEBENSLAUF BEREIT" while the letter is ready too undersold the set.
  // While the comparison is the newest thing there is, the chip names it.
  // A refused one did not fail: it has not started.
  const comparisonChip = workflowStatus === "analyzing" && comparison && !refusedBecause ? COMPARISON_CHIP[comparison] : undefined;
  const chip = comparisonChip
    ? { ...CHIP.in_progress, labelKey: comparisonChip }
    : status === "cv_ready" && coverLetterReady
      ? { ...CHIP.cv_ready, labelKey: "chipCvAndLetterReady" as ChipKey }
      : CHIP[status];
  // #891: one line says the match value, or why there is none.
  const noComparison = matchScore == null && (comparison === null || comparison === "failed");
  const beforeQuestions = workflowStatus === "none" || workflowStatus === "analyzing";
  // Nothing to compare with: a CV or the questions come first, both on the start page.
  const needsProfile = comparison === "no_profile" && beforeQuestions;
  // Past that step "Öffnen" stays too: the questions and documents are the next step.
  const canStart = noComparison;
  const canOpen = !needsProfile && !(canStart && beforeQuestions);
  const waitingLine = noComparison
    ? "matchNone"
    : comparison === "no_profile"
      ? beforeQuestions
        ? "noProfile"
        : "noProfileYet"
    : comparison === "waiting"
      ? "matchWaits"
      : comparison === "running"
        ? "matchRunning"
        : null;

  const tHired = useTranslations("profileUpdate.markHired");
  const [hiring, setHiring] = useState(false);
  const tGaps = useTranslations("gaps");
  const tImport = useTranslations("importStatus");
  const [starting, setStarting] = useState(false);
  const [startError, setStartError] = useState<string | null>(null);
  // The button is the way out of a refusal: the same door answers it with the
  // dialog for the consent, the key or the limit.
  const settled = matchScore != null || comparison === "running" || comparison === "ready";
  const problem = settled
    ? null
    : startError !== null
      ? (refusalText(startError) ?? tImport("actionFailed"))
      : refusedBecause;

  // Pipeline status (E039/US218) — optimistic local state, reverted on PATCH failure.
  const [userStatusValue, setUserStatusValue] = useState(userStatus ?? "tracking");
  // #789 (Hazelnut build 3): the card's secondary action is the NEXT pipeline
  // step — right after generating (still "tracking") that is "applied", not
  // "hired"; "Als eingestellt markieren" only once the application went out
  // (applied / interviewing / offer). Terminal statuses get none.
  const nextStep: "applied" | "hired" | null =
    workflowStatus !== "completed"
      ? null
      : userStatusValue === "tracking"
        ? "applied"
        : ["applied", "interviewing", "offer"].includes(userStatusValue)
          ? "hired"
          : null;

  async function handleStatusChange(next: string) {
    const previous = userStatusValue;
    setUserStatusValue(next);
    try {
      await patchApplicationStatus(applicationId, next);
      onStatusChange?.(next);
    } catch {
      setUserStatusValue(previous);
    }
  }

  const relativeTime = (() => {
    const h = Math.floor((Date.now() - new Date(updatedAt).getTime()) / 36e5);
    if (h < 1) return tDash("relativeJustNow");
    if (h < 24) return tDash("relativeHoursAgo", { h });
    return tDash("relativeDaysAgo", { d: Math.floor(h / 24) });
  })();

  async function handleStart(e: React.MouseEvent) {
    e.stopPropagation();
    setStarting(true);
    setStartError(null);
    try {
      setStartError((await onStartComparison?.()) ?? null);
    } catch {
      setStartError("failed");
    } finally {
      setStarting(false);
    }
  }

  async function handleMarkHired(e: React.MouseEvent) {
    e.stopPropagation();
    setHiring(true);
    try {
      const res = await markApplicationHired(applicationId);
      router.push(res.redirect_url);
    } finally {
      setHiring(false);
    }
  }

  return (
    <div
      className={cn(
        "flex flex-col bg-white rounded-xl border-[1.5px] p-4 cursor-pointer transition-all",
        status === "interrupted" ? "border-dashed border-gray-300" : "border-gray-200",
        status === "cv_ready" ? "border-green-200 bg-green-50/30" : "",
        "hover:shadow-md hover:border-primary-container"
      )}
      onClick={() => router.push(`/applications/${applicationId}`)}
    >
      {/* 789:188: a long chip moves under the title as a whole, it never breaks inside. */}
      <div data-testid="card-chips" className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
        <p className="min-w-0 flex-[1_1_10rem] font-heading text-[15px] font-bold leading-snug text-on-surface line-clamp-2">
          {roleTitle ?? tDash("unknownRole")}
        </p>
        <span
          data-testid="card-progress-chip"
          className={cn("shrink-0 whitespace-nowrap text-[11.5px] font-semibold px-2.5 py-0.5 rounded-full", chip.className)}
        >
          {tDash(chip.labelKey)}
        </span>
      </div>
      <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[13px] text-on-surface-variant">
        <span className="min-w-0 truncate">{companyName ?? ""}</span>
        {submittedCvId && (
          <span
            data-testid="sent-badge"
            title={
              submittedCvCreatedAt
                ? tDash("sentBadgeAriaLabel", {
                    date: formatUiDate(submittedCvCreatedAt, locale),
                  })
                : undefined
            }
            className="shrink-0 inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-[#dcfce7] text-[#166534]"
          >
            <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 12 }}>
              {SENT_BADGE_ICON}
            </span>
            {submittedCvCreatedAt
              ? tDash("sentBadge", {
                  date: formatUiDate(submittedCvCreatedAt, locale),
                })
              : tDash("sentBadgePlain")}
          </span>
        )}
        {staleCv && (
          <span
            data-testid="stale-cv-badge"
            data-reason={staleCv.reason ?? "profile_grew"}
            title={staleCv.reason === "new_limit" ? tDash("staleCvBadgeLimitTitle") : tDash("staleCvBadgeTitle")}
            className="shrink-0 inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-full bg-primary-container text-primary"
          >
            <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 12 }}>
              {staleCv.reason === "new_limit" ? STALE_CV_LIMIT_ICON : STALE_CV_ICON}
            </span>
            {staleCv.reason === "new_limit" ? tDash("staleCvBadgeLimit") : tDash("staleCvBadge")}
          </span>
        )}
        {sourceUrl && (
          <a
            href={sourceUrl}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={tDash("sourceLinkLabel")}
            title={tDash("sourceLinkLabel")}
            onClick={(e) => e.stopPropagation()}
            className="shrink-0 text-primary hover:text-teal-dim flex items-center"
          >
            <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 14 }}>
              {SOURCE_LINK_ICON}
            </span>
          </a>
        )}
      </div>

      {matchScore != null ? (
        <div data-testid="card-match" className="mt-2.5">
          <p className="flex flex-wrap items-baseline gap-x-2">
            <span data-testid="card-match-score" className="whitespace-nowrap font-heading text-2xl font-extrabold text-primary">
              {tDash("matchScore", { score: scoreToPercent(matchScore, 0) })}
            </span>
            <span className="text-[13px] text-on-surface-variant">{tDash("matchScoreLabel")}</span>
          </p>
          {matchInputsChanged && (
            <p data-testid="card-match-changed" className="mt-0.5 text-[13px] text-on-surface-variant">
              {tGaps("inputsChangedTitle")}
            </p>
          )}
        </div>
      ) : (
        waitingLine && (
          <p data-testid="card-match-none" className="mt-3.5 text-[13px] text-on-surface-variant">
            {tDash(waitingLine)}
          </p>
        )
      )}
      {problem && (
        <p role="alert" data-testid="card-comparison-problem" className="mt-1 text-[13px] text-[#a32d2d]">
          {problem}
        </p>
      )}

      <div className="mt-auto flex flex-wrap items-center justify-between gap-x-3 gap-y-2 pt-3">
        <div className="flex items-center gap-2">
          <span className="text-[13px] text-on-surface-variant">{relativeTime}</span>
          {/* Pipeline status control (E039/US218, extracted E041/US231) — editable right on the card */}
          <UserStatusChipSelect
            value={userStatusValue}
            onChange={(next) => void handleStatusChange(next)}
            stopClickPropagation
          />
        </div>
        <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
          {nextStep === "applied" && (
            <button
              type="button"
              data-testid="dashboard-card-mark-applied"
              onClick={(e) => {
                e.stopPropagation();
                void handleStatusChange("applied");
              }}
              className="min-h-11 text-[12px] font-bold px-3 rounded-xl border border-primary text-primary hover:bg-primary-container"
            >
              {tDash("markAppliedAction")}
            </button>
          )}
          {nextStep === "hired" && (
            <button
              type="button"
              data-testid="dashboard-card-mark-hired"
              onClick={handleMarkHired}
              disabled={hiring}
              className="min-h-11 text-[12px] font-bold px-3 rounded-xl border border-primary text-primary hover:bg-primary-container disabled:opacity-50"
            >
              {hiring ? tHired("confirming") : tHired("button")}
            </button>
          )}
          {needsProfile ? (
            <button
              type="button"
              data-testid="dashboard-card-create-profile"
              onClick={(e) => {
                e.stopPropagation();
                router.push(profileStartHref(applicationId));
              }}
              className={ACTION_CLASS}
            >
              {tDash("createProfile")}
            </button>
          ) : null}
          {canStart && (
            <button
              type="button"
              data-testid="dashboard-card-start-comparison"
              disabled={starting}
              onClick={(e) => void handleStart(e)}
              className={ACTION_CLASS}
            >
              {tDash("startComparison")}
            </button>
          )}
          {canOpen && (
            // Same destination as the card body (E041/US235).
            <button
              type="button"
              data-testid="dashboard-card-open-btn"
              onClick={(e) => {
                e.stopPropagation();
                router.push(`/applications/${applicationId}`);
              }}
              className={ACTION_CLASS}
            >
              {tDash("actionOpen")}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
