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


import { useEffect, useRef, useState, Suspense } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { use } from "react";
import { useTranslations } from "next-intl";
import { Check, ChevronDown, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ChoiceLeadIn, choiceButtonLabel } from "@/components/interview/ChoiceLeadIn";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ScoreCircle } from "@/components/ui/score-circle";
import { JobEchoCard } from "@/components/gaps/JobEchoCard";
import { DocumentLanguageControl } from "@/components/gaps/DocumentLanguageControl";
import { CancelApplicationButton } from "@/components/flow/CancelApplicationButton";
import { PinnedFactsPanel } from "@/components/pins/PinnedFactsPanel";
import { markRegradedNoteSeen, regradedNoteSeen } from "@/lib/gap-regraded-seen";
import { cn } from "@/lib/utils";
import { GapClusterCard } from "@/components/gaps/GapClusterCard";
import { CvParseBanner } from "@/components/gaps/CvParseBanner";
import { NoWriteReceiptLine } from "@/components/interview/NoWriteReceipt";
import { NoFigureChip, NoFigureReceiptLine, type NoFigureRecorded } from "@/components/interview/NoFigureSwitch";
import { LiabilityPanel, type LiabilityEntry } from "@/components/gaps/LiabilityPanel";
import { ProfileDecisionsCard } from "@/components/gaps/ProfileDecisionsCard";
import { getProfileChanges, hasMergeReview, type ProfileChanges } from "@/lib/api/review";
import { analyzeGapsAsync, gapErrorText, GapAnalysisError } from "@/lib/gap-analysis";
import {
  canonicalRequirementChips,
  clusterCoverageCounts,
  clusterView,
  gapCounts,
  isGapRefusalCode,
  openThemeCount,
  requirementTopics,
  requirementCounts,
  scoreToPercent,
  type GapCluster,
  type GapRefusalCode,
  type LedgerChipEntry,
  type TurnClusterCoverage,
} from "@/lib/match-utils";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface GapAnalysis {
  id: string;
  match_score: number;
  category_a: string[];
  category_b: string[];
  category_c: string[];
  strengths: string[];
  gap_clusters: GapCluster[];
  // ADR-048 fit-slice — the canonical requirement set all counts derive from (#111)
  keyword_ledger?: LedgerChipEntry[];
  // #260 — derived server-side: required + claimable + no narrative anywhere.
  keyword_liabilities?: LiabilityEntry[];
  // ADR-090 clause 8 — derived server-side on the read: the profile's
  // gap-relevant part changed after this analysis was computed.
  inputs_changed?: boolean;
  // R2-8 — requirements this comparison rates lower because their earlier
  // rating came from a word match that nothing backed.
  regraded_requirements?: string[];
}

interface FlowState {
  job_id: string | null;
  user_type: "new" | "returning";
  /** R2-3: past `gap_analysis` the CTAs reopen the interview / open the documents. */
  current_step?: string;
  /** R2-3: an interview already taken reads "continue", a skipped one "take it now". */
  interview_summary?: { status: string } | null;
  available_actions: Record<string, string>;
  gap_summary?: { gap_analysis_id: string } | null;
  job_summary?: { role_title: string } | null;
  /** Linked Application — enables the walk-away action (US222, Branch I). */
  application_id?: string | null;
  /** Flow creation time — scopes the merge pointer to THIS run's imports. */
  created_at?: string | null;
  /** #580: feeds PinnedFactsPanel's per-document fate markers. */
  cv_summary?: { cv_id: string } | null;
  cover_letter_summary?: { cover_letter_id: string } | null;
}

/** #789 "Summary tiles after import" — what the one profile line names,
 * counted from the profile itself; a zero is left out, never shown big. */
interface ProfileCounts {
  positions: number;
  education: number;
  skills: number;
  certifications: number;
  projects: number;
}

function profileCountsOf(profileData: unknown): ProfileCounts {
  const p = ((profileData as { profile?: Record<string, unknown> } | null)?.profile ?? {}) as Record<string, unknown>;
  const len = (k: string) => (Array.isArray(p[k]) ? (p[k] as unknown[]).length : 0);
  return {
    positions: len("work_experience"),
    education: len("education"),
    skills: len("skills"),
    certifications: len("certifications"),
    projects: len("projects"),
  };
}

// Gap-Click micro-session state per cluster. There is no "resolved" status:
// whether a gap is covered is the server's record (ADR-089 clause 8), read
// from the analysis row — this state only tracks the open conversation.
// Anything but "idle" holds the page's one micro-session (clause 8: while one
// card has it, no other card may open one).
type GapStatus = "idle" | "loading" | "question" | "answering" | "refreshing";

interface GapClickState {
  status: GapStatus;
  sessionId: string | null;
  question: string | null;
  choices: string[] | null;
  /** UAT-2b/2c — index-aligned button questions; concepts with no literal profile mention. */
  choiceAsks: (string | null)[] | null;
  choiceUnmentioned: string[] | null;
  answer: string;
  sending: boolean;
  error: string;
  /** The open members a follow-up turn is aimed at (contract item 4); null on
   * an opening question or a confirmation question. */
  followUpOpen: string[] | null;
  /** The record the last turn wrote (`cluster_coverage`), shown until the page
   * re-reads the analysis row that carries it. */
  overlay: TurnClusterCoverage | null;
  /** `POST /api/session` refused this cluster (HTTP 409, contract item 5). */
  refusal: GapRefusalCode | null;
  /** #763 (ruling ADV-1) — the last answer wrote nothing: the receipt's reason. */
  receipt: string | null;
  /** #856 (M-5a) — the backend allows the "no figure" chip under this question. */
  noFigureAllowed: boolean;
  /** The chip is on for the next send. */
  noFigureOn: boolean;
  /** What the last turn sent with the chip recorded (inline note). */
  noFigureReceipt: NoFigureRecorded | null;
}

/** The slice of `SessionMessageResponse` the gaps page reads. */
interface SessionTurnResponse {
  complete: boolean;
  question?: string | null;
  choices?: string[] | null;
  choice_asks?: (string | null)[] | null;
  choice_unmentioned?: string[] | null;
  pending_conflicts?: unknown[] | null;
  pending_confirmations?: unknown[] | null;
  cluster_coverage?: TurnClusterCoverage | null;
  /** Ruling M-1b — what a partial-coverage follow-up asks about. */
  follow_up_concepts?: string[] | null;
  /** #763 — the turn stated something and wrote nothing (the receipt's reason). */
  no_write_receipt?: string | null;
  /** #856 — whether the chip belongs under the next question; what a chip turn noted. */
  no_figure_allowed?: boolean | null;
  no_figure_recorded?: NoFigureRecorded | null;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/** R2-13 (Lead I's 503 shape): a turn the server could not save answers
 * `detail: {error_code: "answer_not_saved", turn_state: "not_saved", message}`.
 * The caller passes the localized `errors.answerNotSaved`; the English
 * `message` and the status text never reach the page (lead G hunk). */
const ANSWER_NOT_SAVED = "answer_not_saved";

async function apiErrorMessage(res: Response, notSavedMessage?: string): Promise<string> {
  try {
    const body = await res.json();
    const detail = body.detail;
    if (typeof detail === "string") return detail;
    if (
      notSavedMessage &&
      detail &&
      typeof detail === "object" &&
      (detail as { error_code?: unknown }).error_code === ANSWER_NOT_SAVED
    )
      return notSavedMessage;
    if (Array.isArray(detail))
      return detail.map((e: { msg?: string }) => e.msg ?? JSON.stringify(e)).join("; ");
    return res.statusText || `HTTP ${res.status}`;
  } catch {
    return res.statusText || `HTTP ${res.status}`;
  }
}

const EMPTY_GAP_STATE: GapClickState = {
  status: "idle",
  sessionId: null,
  question: null,
  choices: null,
  choiceAsks: null,
  choiceUnmentioned: null,
  answer: "",
  sending: false,
  error: "",
  followUpOpen: null,
  overlay: null,
  refusal: null,
  receipt: null,
  noFigureAllowed: false,
  noFigureOn: false,
  noFigureReceipt: null,
};

/** #856 — a 422 whose detail says the chip was sent on a turn that is not a gap question. */
async function noFigureRefused(res: Response): Promise<boolean> {
  try {
    const body = await res.clone().json();
    const d = body?.detail;
    return d === "no_figure_not_offered" || d?.error_code === "no_figure_not_offered" || d?.detail === "no_figure_not_offered";
  } catch {
    return false;
  }
}

/** The contract's 409 `error_code`, when the body carries one. */
async function refusalCodeOf(res: Response): Promise<GapRefusalCode | null> {
  try {
    const body = await res.clone().json();
    const code = body?.detail?.error_code;
    return isGapRefusalCode(code) ? code : null;
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// JD Recovery Banner — shown when jd_status query param is present (Sprint 26)
// ---------------------------------------------------------------------------

function JdRecoveryBannerInner() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const t = useTranslations("gaps");
  const tc = useTranslations("common");
  const [dismissed, setDismissed] = useState(false);

  const jdStatus = searchParams.get("jd_status");

  if (!jdStatus || dismissed) return null;

  const copy =
    jdStatus === "url_invalid"
      ? t("jdMissingBannerUrl")
      : t("jdMissingBannerFetch");

  return (
    <div
      data-testid="jd-recovery-banner"
      className="mb-6 flex items-start gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3"
    >
      <svg
        className="mt-0.5 h-4 w-4 shrink-0 text-amber-600"
        fill="none"
        stroke="currentColor"
        viewBox="0 0 24 24"
        aria-hidden="true"
      >
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={2}
          d="M12 9v2m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"
        />
      </svg>
      <div className="flex-1 min-w-0">
        <p className="text-sm text-amber-800">{copy}</p>
        <button
          data-testid="jd-recovery-cta"
          type="button"
          className="mt-1 text-sm font-medium text-amber-700 underline hover:no-underline"
          onClick={() => router.push("/dashboard")}
        >
          {t("addJobDescription")}
        </button>
      </div>
      <button
        data-testid="jd-recovery-dismiss"
        type="button"
        aria-label={tc("ariaDismiss")}
        className="shrink-0 text-amber-500 hover:text-amber-700 transition-colors"
        onClick={() => setDismissed(true)}
      >
        {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- decorative close symbol */}
        {"×"}
      </button>
    </div>
  );
}

// Suspense boundary required by Next.js 15 for useSearchParams()
function JdRecoveryBanner() {
  return (
    <Suspense fallback={null}>
      <JdRecoveryBannerInner />
    </Suspense>
  );
}

// ---------------------------------------------------------------------------
// Input Warnings Banner — name-mismatch (US155/2.4), document-type (US154/2.3)
// and per-CV completeness (US157/2.7), surfaced via query params from upload.
// ---------------------------------------------------------------------------

function InputWarningsBannerInner() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const t = useTranslations("gaps");
  const tc = useTranslations("common");
  const [dismissed, setDismissed] = useState(false);

  const nameWarning = searchParams.get("name_warning") === "1";
  const docWarning = searchParams.get("doc_warning") === "1";
  const undatedRaw = searchParams.get("undated");
  const undated = undatedRaw ? Number(undatedRaw) : 0;
  const hasUndated = Number.isFinite(undated) && undated > 0;

  if (dismissed || (!nameWarning && !docWarning && !hasUndated)) return null;

  return (
    <div
      data-testid="input-warnings-banner"
      className="mb-6 flex items-start gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3"
    >
      <svg
        className="mt-0.5 h-4 w-4 shrink-0 text-amber-600"
        fill="none"
        stroke="currentColor"
        viewBox="0 0 24 24"
        aria-hidden="true"
      >
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={2}
          d="M12 9v2m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"
        />
      </svg>
      <div className="min-w-0 flex-1 space-y-1">
        {nameWarning && (
          <p data-testid="warn-name" className="text-sm text-amber-800">{t("nameMismatchWarning")}</p>
        )}
        {docWarning && (
          <p data-testid="warn-doc" className="text-sm text-amber-800">{t("docTypeWarning")}</p>
        )}
        {hasUndated && (
          <p data-testid="warn-undated" className="text-sm text-amber-700">
            {t("undatedPositionsNote", { count: undated })}
          </p>
        )}
        {(nameWarning || docWarning) && (
          <button
            data-testid="input-warnings-review"
            type="button"
            className="text-sm font-medium text-amber-700 underline hover:no-underline"
            onClick={() => router.push("/profile")}
          >
            {t("reviewProfile")}
          </button>
        )}
      </div>
      <button
        data-testid="input-warnings-dismiss"
        type="button"
        aria-label={tc("ariaDismiss")}
        className="shrink-0 text-amber-500 transition-colors hover:text-amber-700"
        onClick={() => setDismissed(true)}
      >
        {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- decorative close symbol */}
        {"×"}
      </button>
    </div>
  );
}

function InputWarningsBanner() {
  return (
    <Suspense fallback={null}>
      <InputWarningsBannerInner />
    </Suspense>
  );
}

// ---------------------------------------------------------------------------
// GapClickPanel — inline micro-session for a single cluster
// ---------------------------------------------------------------------------

function GapClickPanel({
  state,
  onUpdate,
  onSubmit,
  onCancel,
}: {
  state: GapClickState;
  onUpdate: (patch: Partial<GapClickState>) => void;
  onSubmit: () => void;
  onCancel: () => void;
}) {
  const t = useTranslations("gaps");
  const tc = useTranslations("common");

  if (state.status === "idle") {
    // The card click starts the session; an idle card only speaks when the
    // server refused it or the start failed.
    if (state.refusal) {
      return (
        <p data-testid="gap-refusal" className="mt-2 text-xs text-on-surface-variant">
          {state.refusal === "gap_budget_spent"
            ? t("refusalBudgetSpent")
            : state.refusal === "gap_left_open"
              ? t("refusalLeftOpen")
              : t("refusalAlreadyCovered")}
        </p>
      );
    }
    if (state.error) {
      return <p data-testid="gap-error" className="mt-2 text-xs text-critical">{state.error}</p>;
    }
    // #763 (ruling ADV-1): the session ended and the last answer wrote nothing.
    return state.receipt || state.noFigureReceipt ? (
      <div data-testid="gap-receipt" className="mt-2 space-y-1">
        {state.receipt && <NoWriteReceiptLine reason={state.receipt} live />}
        <NoFigureReceiptLine receipt={state.noFigureReceipt} live />
      </div>
    ) : null;
  }

  if (state.status === "loading" || state.status === "refreshing") {
    return (
      <div className="mt-2 flex items-center gap-2">
        <div className="animate-spin h-3 w-3 border-2 border-teal border-t-transparent rounded-full" />
        <span className="text-xs text-on-surface-variant">
          {state.status === "loading" ? t("loadingQuestion") : t("refreshingAnalysis")}
        </span>
      </div>
    );
  }

  return (
    <div className="mt-3 rounded-lg border border-teal/30 bg-teal/5 p-3 space-y-2">
      {state.receipt && (
        <div data-testid="gap-receipt">
          <NoWriteReceiptLine reason={state.receipt} live />
        </div>
      )}
      {state.noFigureReceipt && <NoFigureReceiptLine receipt={state.noFigureReceipt} live />}
      {state.followUpOpen && state.followUpOpen.length > 0 && (
        <p data-testid="gap-follow-up-label" className="text-xs font-medium text-teal">
          {t("followUpLabel", { items: state.followUpOpen.join(", ") })}
        </p>
      )}
      <p data-testid="gap-question" className="text-sm font-medium text-neutral-dark">{state.question}</p>
      {state.error && <p className="text-xs text-critical">{state.error}</p>}
      {state.choices && state.choices.length > 0 && (
        <div className="space-y-1.5">
          <ChoiceLeadIn namespace="gaps" asks={state.choiceAsks} unmentioned={state.choiceUnmentioned} />
          <div className="flex flex-col gap-1">
            {state.choices.map((choice, i) => (
              <button
                key={choice}
                type="button"
                data-testid="gap-choice"
                className={cn(
                  "w-full text-left rounded border border-teal/30 px-3 py-2 text-xs text-neutral-dark",
                  "hover:bg-teal/5 transition-colors",
                  state.answer === choice ? "bg-teal/10 border-teal/60 font-medium" : "bg-white",
                )}
                onClick={() => onUpdate({ answer: choice, status: "answering" })}
              >
                {choiceButtonLabel(state.choices ?? [], state.choiceAsks, i)}
              </button>
            ))}
          </div>
        </div>
      )}
      <textarea
        data-testid="gap-answer-textarea"
        className={cn(
          "w-full resize-none text-xs font-body border border-gray-200 rounded px-2 py-1.5",
          "focus:outline-none focus:ring-1 focus:ring-teal/50 focus:border-teal",
          "disabled:opacity-50 min-h-[72px]",
        )}
        placeholder={t("answerPlaceholder")}
        value={state.answer}
        onChange={(e) => onUpdate({ answer: e.target.value, status: "answering" })}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); onSubmit(); }
        }}
        disabled={state.sending}
        rows={2}
      />
      <div className="flex flex-wrap items-center justify-end gap-2">
        {state.noFigureAllowed && (
          <NoFigureChip
            pressed={state.noFigureOn}
            onToggle={() => onUpdate({ noFigureOn: !state.noFigureOn })}
            disabled={state.sending}
            className="mr-auto"
          />
        )}
        <Button size="sm" variant="outline" className="text-xs py-1 h-auto"
          disabled={state.sending}
          onClick={onCancel}>
          {tc("cancel")}
        </Button>
        <Button data-testid="gap-submit-button" size="sm" className="text-xs py-1 h-auto"
          disabled={!state.answer.trim() || state.sending}
          onClick={onSubmit}>
          {state.sending ? t("savingAnswer") : t("submitAnswer")}
        </Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export default function GapsPage({
  params,
}: {
  params: Promise<{ flowId: string }>;
}) {
  const { flowId } = use(params);
  // #686 — bumped after every answered gap so the decisions card re-reads.
  const [decisionsToken, setDecisionsToken] = useState(0);
  const router = useRouter();
  const t = useTranslations("gaps");
  const tLogConsent = useTranslations("logConsent");
  const tErrors = useTranslations("errors");

  const [gaps, setGaps] = useState<GapAnalysis | null>(null);
  const [flowState, setFlowState] = useState<FlowState | null>(null);
  const [profileCounts, setProfileCounts] = useState<ProfileCounts | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionLoading, setActionLoading] = useState(false);
  const [error, setError] = useState("");
  // R2-3: a refused move is said next to the buttons, in the UI language —
  // never the server's `allowed_transitions` text, never below the fold.
  const [advanceError, setAdvanceError] = useState("");
  // #67: the slim merge-review pointer needs the trail; whether it shows is
  // derived below, scoped to THIS flow's imports (Spaghettieis UAT).
  const [profileTrail, setProfileTrail] = useState<ProfileChanges | null>(null);

  // Gap-Click state keyed by cluster ID — the open conversation only; a card's
  // coverage is the server's record (ADR-089 clause 8).
  const [gapStates, setGapStates] = useState<Record<string, GapClickState>>({});
  // The liability panel's "tell the story" opens the SAME kind of micro-session;
  // while it holds one, no card may open another (and vice versa).
  const [liabilityActive, setLiabilityActive] = useState(false);
  // ADR-089 clause 8 — the page holds at most ONE open micro-session: a card
  // whose state is anything but idle, or the liability panel's story. The lock
  // is the render itself: a locked card has no click handler, and a click is a
  // discrete event React commits before the next one, so a double click cannot
  // reach a second handler (pinned by the "double click" test).
  const openClusterId =
    Object.keys(gapStates).find((id) => gapStates[id].status !== "idle") ?? null;
  const sessionOpen = openClusterId !== null || liabilityActive;
  // Ruling K-1 — which part of the list a card sits in: the open list, or the
  // folded Done section (covered, declined, budget spent, left open by hand).
  // Fixed per card for this visit when the card is first seen, so a card an
  // answer closes stays in place showing its result until the page is left or
  // reloaded; "Leave this gap open" / "Pick it up again" move it at once. This
  // is placement only — whether a gap is covered is still the server's record
  // (ADR-089 clause 8).
  const [placement, setPlacement] = useState<Record<string, "open" | "done">>({});
  const [doneExpanded, setDoneExpanded] = useState(false);
  const [leaveOpenState, setLeaveOpenState] = useState<
    Record<string, { busy: boolean; error: string }>
  >({});
  // ADR-090 clause 8 — the analysis never re-runs by itself when the profile
  // changed elsewhere; the row says so (`inputs_changed`) and the user asks
  // for the re-check.
  const [rechecking, setRechecking] = useState(false);
  const [recheckError, setRecheckError] = useState("");
  // R2-8 — the analysis whose "rated lower" note was closed here; a new
  // comparison has a new id (and, normally, nothing left to say).
  const [regradedSeenHere, setRegradedSeenHere] = useState<string | null>(null);
  // Animated match score (refreshed after gap resolution)
  const [matchScore, setMatchScore] = useState(0);
  // Parsed-JD echo for the pre-interview review surface (US158, FMEA 4.3/4.4)
  const [jobEcho, setJobEcho] = useState<{
    role_title: string;
    company_name: string | null;
    education_requirement: string | null;
    required_skills: string[];
    nice_to_have_skills: string[];
    jd_language: "de" | "en" | null;
  } | null>(null);
  // E054/US288: the application's persisted document-language override.
  // undefined = still loading (control hidden), null = loaded, no override.
  const [appLanguageOverride, setAppLanguageOverride] = useState<
    "de" | "en" | null | undefined
  >(undefined);
  // US225: below md the decision bar (interview/generate/explore/cancel)
  // becomes `fixed` at the viewport bottom; this spacer reserves the same
  // height in normal flow so the fixed bar never permanently covers the
  // match-score/gap cards above it. Measured (not hard-coded) because the
  // bar's content varies across the three flow-context modes (Case 1/2/3)
  // and with/without the cancel action.
  const decisionBarRef = useRef<HTMLDivElement>(null);
  // M4 — the phone's decisions row docks at the top of the fixed bar.
  const [decisionsSlot, setDecisionsSlot] = useState<HTMLDivElement | null>(null);
  const [decisionBarHeight, setDecisionBarHeight] = useState(0);
  useEffect(() => {
    const el = decisionBarRef.current;
    if (!el) return;
    const measure = () => setDecisionBarHeight(el.offsetHeight);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
    // `loading` matters here, not just its usual suspects: decisionBarRef only
    // attaches once the loading branch (an early return, above) stops
    // rendering — without it in the deps, the one re-run triggered by `gaps`
    // arriving can land on the render where `loading` is still true and the
    // ref is still null, and never fires again.
  }, [gaps, flowState, actionLoading, loading]);

  // #67: fetch the trail once; the merge pointer derives from it per flow context.
  useEffect(() => {
    let cancelled = false;
    getProfileChanges()
      .then((trail) => { if (!cancelled) setProfileTrail(trail); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    async function load() {
      try {
        const fsRes = await fetch(`${API_BASE}/api/flow/${flowId}/state`);
        if (!fsRes.ok) throw new Error("Flow not found");
        const fs: FlowState = await fsRes.json();
        setFlowState(fs);

        // CV-only ingestion run (no job on the flow): there is nothing to
        // analyze — the page shows the profile summary + merge review only.
        // Fetching /api/job/null/gaps here used to surface a raw 422 error.
        if (!fs.job_id) {
          try {
            const profileRes = await fetch(`${API_BASE}/api/profile`);
            if (profileRes.ok) {
              setProfileCounts(profileCountsOf(await profileRes.json()));
            }
          } catch {
            // Keep defaults
          }
          return;
        }

        // Best-effort: echo what we read from the job ad (US158, FMEA 4.3/4.4).
        if (fs.job_id) {
          try {
            const jRes = await fetch(`${API_BASE}/api/job/${fs.job_id}`);
            if (jRes.ok) {
              const j = await jRes.json();
              setJobEcho({
                role_title: j.role_title ?? "",
                company_name: j.company_name ?? null,
                education_requirement: j.education_requirement ?? null,
                required_skills: j.required_skills ?? [],
                nice_to_have_skills: j.nice_to_have_skills ?? [],
                jd_language: j.jd_language ?? null,
              });
            }
          } catch {
            // echo is non-critical; never block gap analysis on it
          }
          // E054/US288: current document-language override for the control's
          // prefill. Best-effort like the echo above.
          if (fs.application_id) {
            try {
              const aRes = await fetch(
                `${API_BASE}/api/applications/${fs.application_id}`
              );
              if (aRes.ok) {
                const a = await aRes.json();
                setAppLanguageOverride(a.language_override ?? null);
              }
            } catch {
              // control simply stays hidden
            }
          }
        }

        // E037 PQ #3 (match-score stability): a screen load READS the cached
        // analysis — it must never recompute, or the deterministic score wobbles
        // across mounts. GET returns the latest stored row; only when none exists
        // yet (404) do we create exactly one with a POST. (The backend POST is
        // now idempotent too, so even a stray POST returns the same row — this is
        // belt-and-braces.) Recompute is reserved for the explicit retry button
        // and the post-interview-answer /gaps/refresh path.
        let gapData: GapAnalysis;
        const gRes = await fetch(`${API_BASE}/api/job/${fs.job_id}/gaps`);
        if (gRes.ok) {
          gapData = await gRes.json();
        } else if (gRes.status === 404) {
          // No cached analysis yet — kick off the async job and poll instead of blocking
          // on a synchronous ~2-min LLM call. Resilient: a 504 mid-analysis no longer
          // wedges the screen (it lands as a failed poll → retry state). Idempotency is
          // preserved — the background task reuses a fingerprint-matching row, no re-run.
          // analyzeGapsAsync resolves the loose GapAnalysisResult envelope; the
          // backend result is a full gap analysis, so bridge through unknown.
          gapData = (await analyzeGapsAsync(fs.job_id, {
            apiBase: API_BASE,
          })) as unknown as GapAnalysis;
        } else {
          throw new Error(await apiErrorMessage(gRes));
        }
        setGaps(gapData);
        setMatchScore(scoreToPercent(gapData.match_score, 0));

        try {
          const profileRes = await fetch(`${API_BASE}/api/profile`);
          if (profileRes.ok) {
            setProfileCounts(profileCountsOf(await profileRes.json()));
          }
        } catch {
          // Keep defaults
        }
      } catch (e: unknown) {
        setError(
          e instanceof GapAnalysisError
            ? gapErrorText(t, e, tLogConsent)
            : e instanceof Error
              ? e.message
              : "Failed to load analysis",
        );
      } finally {
        setLoading(false);
      }
    }
    void load();
  }, [flowId]);

  // Belt-and-braces for a legacy half-built analysis row (clusters written in
  // a second commit before this fix): when items exist but clusters haven't
  // landed, re-read the analysis a few times instead of showing a dead
  // "Analyzing your profile…" forever. New rows always publish clustered.
  const clusterPolls = useRef(0);
  useEffect(() => {
    const jobId = flowState?.job_id;
    if (!jobId || !gaps) return;
    if ((gaps.gap_clusters?.length ?? 0) > 0) return;
    const items = (gaps.category_b?.length ?? 0) + (gaps.category_c?.length ?? 0);
    if (items === 0 || clusterPolls.current >= 10) return;
    let cancelled = false;
    const id = setTimeout(async () => {
      clusterPolls.current += 1;
      try {
        const res = await fetch(`${API_BASE}/api/job/${jobId}/gaps`);
        if (res.ok && !cancelled) {
          setGaps(await res.json());
        }
      } catch {
        // transient — the next poll (if any) retries
      }
    }, 3000);
    return () => { cancelled = true; clearTimeout(id); };
  }, [flowState?.job_id, gaps]);

  // Ruling K-1 — a card seen for the first time is placed by its record; a
  // card already placed keeps its place for the rest of the visit.
  useEffect(() => {
    const clusters = gaps?.gap_clusters ?? [];
    if (clusters.length === 0) return;
    setPlacement((prev) => {
      let changed = false;
      const next = { ...prev };
      for (const cluster of clusters) {
        if (next[cluster.id]) continue;
        next[cluster.id] = clusterView(cluster).closed ? "done" : "open";
        changed = true;
      }
      return changed ? next : prev;
    });
  }, [gaps?.gap_clusters]);

  /** Ruling K-1 — "Leave this gap open" (`true`) / "Pick it up again"
   * (`false`): the record's `outcome.left_open`, then the whole row adopted. */
  async function setGapLeftOpen(clusterId: string, leftOpen: boolean) {
    if (!flowState?.job_id || sessionOpen) return;
    setLeaveOpenState((prev) => ({ ...prev, [clusterId]: { busy: true, error: "" } }));
    const seq = beginAnalysisRead();
    try {
      const res = await fetch(
        `${API_BASE}/api/job/${flowState.job_id}/gaps/${encodeURIComponent(clusterId)}/left-open`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ left_open: leftOpen }),
        },
      );
      if (!res.ok) {
        setLeaveOpenState((prev) => ({
          ...prev,
          [clusterId]: { busy: false, error: t("leaveOpenFailed") },
        }));
        // A 409 means the card's state moved under it (e.g. another window):
        // show the row as it is now.
        void reReadAnalysis();
        return;
      }
      replaceAnalysis((await res.json()) as GapAnalysis, seq);
      setPlacement((prev) => ({ ...prev, [clusterId]: leftOpen ? "done" : "open" }));
      setLeaveOpenState((prev) => ({ ...prev, [clusterId]: { busy: false, error: "" } }));
    } catch {
      setLeaveOpenState((prev) => ({
        ...prev,
        [clusterId]: { busy: false, error: t("leaveOpenFailed") },
      }));
    }
  }

  function updateGapState(clusterId: string, patch: Partial<GapClickState>) {
    setGapStates((prev) => ({
      ...prev,
      [clusterId]: { ...(prev[clusterId] ?? EMPTY_GAP_STATE), ...patch },
    }));
  }

  // ADR-089 clause 8 — the page shows the analysis ROW, whole: score, category
  // lists, clusters with their coverage record. Every re-read replaces all of
  // it (never only the score, which is how the old page kept rendering the
  // pre-answer cluster list until the user navigated away and back). The
  // per-turn overlays are dropped with it: the row now carries those turns.
  // Reads can overlap (a follow-up turn's re-read, then the completion's
  // refresh): only a response to a read STARTED after the last applied one may
  // replace the page — an older row landing late must never undo a newer one.
  const analysisReadSeq = useRef(0);
  const analysisAppliedSeq = useRef(0);
  function beginAnalysisRead(): number {
    analysisReadSeq.current += 1;
    return analysisReadSeq.current;
  }

  function replaceAnalysis(next: GapAnalysis, seq: number) {
    if (seq < analysisAppliedSeq.current) return;
    analysisAppliedSeq.current = seq;
    setGaps(next);
    setMatchScore((prev) => scoreToPercent(next.match_score, prev));
    setGapStates((prev) => {
      const out: Record<string, GapClickState> = {};
      for (const [id, st] of Object.entries(prev)) out[id] = { ...st, overlay: null };
      return out;
    });
  }

  /** GET the latest row — a DB read, never a recompute (E037 PQ #3). A turn's
   * outcome is written onto that row in the turn's own transaction. */
  async function reReadAnalysis() {
    if (!flowState?.job_id) return;
    const seq = beginAnalysisRead();
    try {
      const res = await fetch(`${API_BASE}/api/job/${flowState.job_id}/gaps`);
      if (res.ok) replaceAnalysis((await res.json()) as GapAnalysis, seq);
    } catch {
      // Non-critical — the card keeps the turn's own record meanwhile.
    }
  }

  /** POST /gaps/refresh (answer-driven, ADR-089 clause 5) and adopt the whole
   * recomputed row; a failed refresh falls back to re-reading the latest row
   * (the session's completion already recomputed it). */
  async function refreshAnalysis() {
    if (!flowState?.job_id) return;
    const seq = beginAnalysisRead();
    try {
      const res = await fetch(`${API_BASE}/api/job/${flowState.job_id}/gaps/refresh`, {
        method: "POST",
      });
      if (res.ok) {
        replaceAnalysis((await res.json()) as GapAnalysis, seq);
        return;
      }
    } catch {
      // fall through to the plain re-read
    }
    await reReadAnalysis();
  }

  /** ADR-090 clause 8 — the user's re-check after a profile change made
   * elsewhere: POST /gaps/refresh (ADR-089 clause 5 semantics: merged per
   * requirement, clusters and their record carried) and adopt the whole row.
   * Never while a micro-session is open (clause 8's single-open-session rule):
   * the render disables the button, and the handler refuses too. */
  async function recheckGaps() {
    if (!flowState?.job_id || sessionOpen || rechecking) return;
    setRechecking(true);
    setRecheckError("");
    const seq = beginAnalysisRead();
    try {
      const res = await fetch(`${API_BASE}/api/job/${flowState.job_id}/gaps/refresh`, {
        method: "POST",
      });
      if (!res.ok) {
        setRecheckError(t("recheckFailed"));
        return;
      }
      replaceAnalysis((await res.json()) as GapAnalysis, seq);
    } catch {
      setRecheckError(t("recheckFailed"));
    } finally {
      setRechecking(false);
    }
  }

  // #260: dropping/storying a liability changes the ledger's claimable/gap
  // split, so the headline match score can genuinely move (down for a drop,
  // up for a story) — POST /gaps/refresh, same as an ordinary gap-cluster
  // answer. Idempotency (E037 PQ #3) makes this safe for BOTH exits: a drop
  // mutates the ledger directly without touching profile_json, so the
  // fingerprint is unchanged and refresh just re-reads the already-downgraded
  // row (no LLM re-run); a story answer reconciles into the vault's narrative
  // fields, which DOES change the fingerprint, so refresh genuinely
  // recomputes narrative_backed from the fresh profile — the only path that
  // can honestly clear a liability.
  async function refreshAfterLiabilityAction() {
    setDecisionsToken((n) => n + 1);
    await refreshAnalysis();
  }

  async function startMicroSession(clusterId: string, jobId: string) {
    // Clause 8: one open micro-session per page — enforced by the render (a
    // locked card has no click handler): `_create_micro_session` completes
    // any active session, which would silently end a pending follow-up.
    updateGapState(clusterId, { ...EMPTY_GAP_STATE, status: "loading" });
    try {
      const res = await fetch(`${API_BASE}/api/session`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: jobId, mode: "targeted", target_gap: clusterId }),
      });
      if (res.status === 409) {
        const code = await refusalCodeOf(res);
        if (code) {
          // The server's word on this cluster — say it inline, then re-read
          // the row so the card shows the record behind the refusal.
          updateGapState(clusterId, { ...EMPTY_GAP_STATE, refusal: code });
          void reReadAnalysis();
          return;
        }
      }
      if (!res.ok) throw new Error(await apiErrorMessage(res));
      const data = await res.json();
      // Ruling B-3: a click on a cluster whose micro-session is waiting on a
      // follow-up RESUMES it (same session, the waiting follow-up as
      // `question`). Its open members are the row's `gaps` — the same record
      // the answer turn reported — so the follow-up header is honest here too.
      const cluster = gaps?.gap_clusters?.find((c) => c.id === clusterId);
      const resumedFollowUp =
        data.resumed === true && (cluster?.outcome?.asked ?? 0) > 0 && (cluster?.gaps?.length ?? 0) > 0;
      updateGapState(clusterId, {
        status: "question",
        sessionId: data.session_id,
        question: data.question ?? data.first_question,
        choices: data.choices ?? null,
        choiceAsks: data.choice_asks ?? null,
        choiceUnmentioned: data.choice_unmentioned ?? null,
        noFigureAllowed: data.no_figure_allowed === true,
        followUpOpen: resumedFollowUp && cluster ? (data.follow_up_concepts ?? cluster.gaps) : null,
      });
    } catch (e: unknown) {
      updateGapState(clusterId, {
        status: "idle",
        error: e instanceof Error ? e.message : "Failed to start",
      });
    }
  }

  async function sendGapAnswer(clusterId: string) {
    const st = gapStates[clusterId];
    if (!st?.sessionId || !st.answer.trim() || st.sending) return;
    // #856 — the chip rides this one turn only; it is off again after each send.
    const sendNoFigure = st.noFigureOn && st.noFigureAllowed;
    updateGapState(clusterId, { sending: true, error: "", receipt: null, noFigureOn: false, noFigureReceipt: null });
    let data: SessionTurnResponse;
    try {
      const res = await fetch(`${API_BASE}/api/session/${st.sessionId}/message`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(sendNoFigure ? { message: st.answer.trim(), no_figure: true } : { message: st.answer.trim() }),
      });
      // ADR-089 E2: opening another gap elsewhere (a second window, the agent
      // channel) closes this micro-session; the server then answers 409. Say
      // so in the UI language and keep the draft — never the raw English
      // backend detail.
      if (res.status === 409) throw new Error(t("sessionClosedElsewhere"));
      // R2-13: "not saved" (503) — localized, the draft stays in the box.
      if (!res.ok) {
        // #856 — the chip was refused on a non-gap turn: the generic error, then the chip goes.
        if (res.status === 422 && (await noFigureRefused(res))) {
          updateGapState(clusterId, { noFigureAllowed: false });
        }
        throw new Error(await apiErrorMessage(res, tErrors("answerNotSaved")));
      }
      data = (await res.json()) as SessionTurnResponse;
    } catch (e: unknown) {
      updateGapState(clusterId, {
        sending: false,
        error: e instanceof Error ? e.message : "Failed to send",
      });
      return;
    }

    // #686 (JF-M-3.5) — a turn can park a dispute (`pending_conflicts`) or owe
    // a confirmation (`pending_confirmations`). Both reach the candidate
    // through the decisions stack, which reads `/api/profile/health` (the
    // durable surface, so a reload still shows them) — re-read it every turn.
    setDecisionsToken((n) => n + 1);

    const turn =
      data.cluster_coverage && data.cluster_coverage.cluster_id === clusterId
        ? data.cluster_coverage
        : null;

    if (!data.complete) {
      // A follow-up (ADR-089 clause 2) or a confirmation question — asked
      // inline, in the same card, with the same textarea flow.
      const isConfirmation = (data.pending_confirmations?.length ?? 0) > 0;
      updateGapState(clusterId, {
        status: "question",
        sending: false,
        answer: "",
        question: data.question ?? st.question,
        choices: data.choices ?? null,
        choiceAsks: data.choice_asks ?? null,
        choiceUnmentioned: data.choice_unmentioned ?? null,
        // Ruling M-1b: the label names what the follow-up ASKS; the chips
        // keep showing the strict record.
        followUpOpen: !isConfirmation && turn ? (data.follow_up_concepts ?? turn.open_concepts) : null,
        overlay: turn ?? st.overlay,
        receipt: data.no_write_receipt ?? null,
        noFigureAllowed: data.no_figure_allowed === true,
        noFigureOn: false,
        noFigureReceipt: sendNoFigure ? (data.no_figure_recorded ?? null) : null,
      });
      void reReadAnalysis();
      return;
    }

    // The micro-session is complete: adopt the whole recomputed analysis.
    updateGapState(clusterId, { ...EMPTY_GAP_STATE, status: "refreshing", overlay: turn });
    await refreshAnalysis();
    // #763 (ruling ADV-1): a session that ended with nothing written says so.
    updateGapState(clusterId, {
      status: "idle",
      receipt: data.no_write_receipt ?? null,
      noFigureReceipt: sendNoFigure ? (data.no_figure_recorded ?? null) : null,
    });
  }

  function cancelGapSession(clusterId: string) {
    // The turn record already written stays (it is the server's); only the
    // open conversation is closed on this page.
    setGapStates((prev) => ({
      ...prev,
      [clusterId]: { ...EMPTY_GAP_STATE, overlay: prev[clusterId]?.overlay ?? null },
    }));
  }

  async function advance(target: "interview" | "cv_generation") {
    if (!gaps) return;
    setError("");
    setAdvanceError("");
    // R2-3 (ADR-016 amended 2026-10-24): past the gaps step the documents
    // already exist — the second action OPENS them instead of advancing (an
    // advance from `complete` to `cv_generation` is refused by the graph).
    if (target === "cv_generation" && pastGapsStep) {
      router.push(`/flow/${flowId}/cv`);
      return;
    }
    setActionLoading(true);
    try {
      if (target === "interview") {
        const sessionRes = await fetch(`${API_BASE}/api/session`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ job_id: flowState?.job_id }),
        });
        if (!sessionRes.ok) throw new Error(t("interviewOpenFailed"));
        const sessionData = await sessionRes.json();
        const sessionId = sessionData.id || sessionData.session_id;

        // R2-3: on a finished flow this is the reopen edge (complete →
        // interview); the recorded CV and letter stay on the flow.
        const advRes = await fetch(`${API_BASE}/api/flow/${flowId}/advance`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ step: target, artifact_id: sessionId }),
        });
        if (!advRes.ok) throw new Error(t("interviewOpenFailed"));
        router.push(`/flow/${flowId}/interview`);
      } else {
        // cv_generation does not require an artifact_id — the CV is generated
        // from the CV page.  Advance the flow first so the layout guard allows
        // the navigation (otherwise it snaps back to /gaps).
        const advRes = await fetch(`${API_BASE}/api/flow/${flowId}/advance`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ step: "cv_generation" }),
        });
        if (!advRes.ok) throw new Error(t("cvAdvanceFailed"));
        router.push(`/flow/${flowId}/cv`);
      }
    } catch (e: unknown) {
      setAdvanceError(e instanceof Error && e.message ? e.message : t("interviewOpenFailed"));
    } finally {
      setActionLoading(false);
    }
  }

  async function retryGapAnalysis() {
    if (!flowState?.job_id) return;
    setError("");
    setLoading(true);
    try {
      const data = (await analyzeGapsAsync(flowState.job_id, {
        apiBase: API_BASE,
      })) as unknown as GapAnalysis;
      setGaps(data);
      setMatchScore(scoreToPercent(data.match_score, 0));
    } catch (e: unknown) {
      setError(
        e instanceof GapAnalysisError
          ? gapErrorText(t, e, tLogConsent)
          : e instanceof Error
            ? e.message
            : "Failed to load analysis",
      );
    } finally {
      setLoading(false);
    }
  }

  // -------------------------------------------------------------------------
  // Loading
  // -------------------------------------------------------------------------

  if (loading) {
    return (
      <div data-testid="loading-indicator" className="flex items-center justify-center min-h-[60vh]">
        <div className="text-center">
          <div className="animate-spin h-8 w-8 border-4 border-teal border-t-transparent rounded-full mx-auto mb-4" />
          <p className="text-sm text-gray-500">{t("analyzing")}</p>
        </div>
      </div>
    );
  }

  const roleTitle = flowState?.job_summary?.role_title ?? null;
  // One source for every gap count so the badge and the heading never disagree
  // (F1): `gaps` is the canonical gap number; `itemsToAddress` (partials + gaps)
  // still gates the section and the interview CTA. All of it is the server's
  // row (ADR-089 clause 8) — no client-side "resolved" set.
  const counts = gapCounts(gaps);
  const clusterCounts = clusterCoverageCounts(gaps?.gap_clusters);
  // #789 (ruling F1-2) — ONE requirement tally for the bar, the section lead
  // and the CTA hint; the interview reads the same helper from the same row.
  const req = requirementCounts(gaps);
  const themeCount = openThemeCount(gaps?.gap_clusters);
  const companyName = jobEcho?.company_name ?? null;
  const profileParts = profileCounts
    ? (
        [
          ["profilePositions", profileCounts.positions],
          ["profileEducation", profileCounts.education],
          ["profileSkills", profileCounts.skills],
          ["profileCertifications", profileCounts.certifications],
          ["profileProjects", profileCounts.projects],
        ] as const
      )
        .filter(([, n]) => n > 0)
        .map(([key, n]) => t(key, { count: n }))
    : [];
  // Ruling K-1 — the open list holds the cards that can still be asked;
  // closed ones sit in the folded Done section. Order is by severity only
  // (C before B), never by coverage: a card stays where it was while its
  // state changes, so re-entry shows the same list the user left (ADR-089
  // clause 4).
  // R2-10: a cluster of posting terms only is not a topic — never listed.
  const orderedClusters = [...requirementTopics(gaps?.gap_clusters)].sort((a, b) => {
    if (a.category === "C" && b.category !== "C") return -1;
    if (a.category !== "C" && b.category === "C") return 1;
    return 0;
  });
  const placeOf = (cluster: GapCluster) =>
    placement[cluster.id] ?? (clusterView(cluster).closed ? "done" : "open");
  const openClusters = orderedClusters.filter((c) => placeOf(c) === "open");
  const doneClusters = orderedClusters.filter((c) => placeOf(c) === "done");

  // Flow context cases (Spaghettieis UAT, ADR-016 amended 2026-07-13):
  //   Case 1  JD + CVs (first run, "new")  → hero + this-run merge pointer + analysis
  //   Case 2  CVs only (no job)            → profile summary + merge pointer only
  //   Case 3  JD only (follow-up)          → analysis only; no onboarding chrome
  const hasJob = Boolean(flowState?.job_id);
  const isIngestionRun = !hasJob || flowState?.user_type === "new";
  // Merge pointer: only on ingestion runs, and only when THIS run merged
  // (the trail is user-global — an onboarding merge must not haunt follow-ups).
  const hasMerge =
    isIngestionRun && profileTrail
      ? hasMergeReview(profileTrail, { since: flowState?.created_at ?? undefined })
      : false;
  // The interview offer is gap-driven, never user-type-driven: gaps detected →
  // the user gets the mitigation option; a clean sweep goes straight to CV.
  const offerInterview = hasJob && counts.itemsToAddress > 0;
  // R2-3: documents exist once the flow is past the gaps step (skip → CV →
  // letter leaves it `complete`); the interview is then a reopen, not a start.
  const pastGapsStep =
    flowState?.current_step === "cv_generation" || flowState?.current_step === "complete";
  const interviewTaken = Boolean(flowState?.interview_summary);

  return (
    <div data-testid="gap-analysis-page" className="max-w-4xl mx-auto">
      {/* #686 — a profile dispute raised from a gap answer reaches the user.
          M4 (ruling UX-2, amends V-1): ONE notice top-right on desktop that
          shrinks to a chip; on a phone a row portaled into the top of the
          fixed decision bar below — never an overlay on the content, always
          an entry point. This mount point only decides WHEN it is alive. */}
      <ProfileDecisionsCard
        apiBase={API_BASE}
        flowId={flowId}
        refreshToken={decisionsToken}
        mobileSlot={decisionsSlot}
      />
      <JdRecoveryBanner />
      <CvParseBanner flowId={flowId} />
      <InputWarningsBanner />
      {/* #789 "Summary tiles after import" — ONE line instead of four big
          tiles and a merge box: what the profile holds (zeros left out, no
          "Datenpunkte"), and where to see what was combined. Ingestion runs
          only (cases 1+2): a JD-only follow-up imported nothing. */}
      {isIngestionRun && (
        <div
          data-testid="profile-summary-line"
          className="mb-5 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-on-surface"
        >
          <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-success text-white">
            <Check aria-hidden="true" className="h-3.5 w-3.5" />
          </span>
          <span className="font-semibold">
            {flowState?.user_type === "new" ? t("masterProfileCreated") : t("masterProfileUpdated")}
          </span>
          {profileParts.length > 0 && (
            <span className="text-on-surface-variant">{profileParts.join(" · ")}</span>
          )}
          {hasMerge ? (
            <span data-testid="profile-review-section" className="inline-flex flex-wrap items-center gap-x-2">
              <span className="text-on-surface-variant">{t("mergeMovedShort")}</span>
              <button
                type="button"
                data-testid="merge-review-link"
                onClick={() => router.push("/profile#import-summary")}
                className="text-teal underline hover:no-underline"
              >
                {t("mergeMovedLink")}
              </button>
            </span>
          ) : (
            <button
              type="button"
              data-testid="profile-summary-link"
              onClick={() => router.push("/profile")}
              className="text-teal underline hover:no-underline"
            >
              {t("profileSummaryLink")}
            </button>
          )}
        </div>
      )}
      {/* #789 (ruling F1-1 A, mock b): the decision comes first — the
          posting read-back and the document language follow it. */}
      {/* Section 2: the match card carries the decision (#789 "Gaps page is
          5 viewports long", mock F1-1 b): the ONE requirement bar (ruling
          F1-2) and the two decisive actions right under it — above the fold
          on desktop; below md the same actions form the fixed bottom bar. */}
      {hasJob && gaps && (
      <Card className="p-5 md:p-6 mb-8" data-testid="match-card">
        <div className="flex flex-row items-center gap-4 md:gap-6">
          <ScoreCircle score={matchScore} size={88} />
          <div className="flex-1 min-w-0">
            <h3 className="font-heading text-lg font-bold text-neutral-dark">
              {roleTitle && companyName
                ? t("matchRoleAtCompany", { role: roleTitle, company: companyName })
                : (roleTitle ?? t("matchRoleFallback"))}
            </h3>
            <p data-testid="match-score-display" className="text-sm text-on-surface-variant mt-0.5">
              {t("matchWithJob", { score: matchScore })}
            </p>
            {req.total > 0 && (
              <div data-testid="requirement-bar" className="mt-2.5">
                <div className="flex h-2.5 overflow-hidden rounded-full bg-surface-container" aria-hidden="true">
                  <span className="bg-success" style={{ width: `${(req.shown / req.total) * 100}%` }} />
                  <span className="bg-warning" style={{ width: `${(req.likely / req.total) * 100}%` }} />
                  <span className="bg-outline-variant" style={{ width: `${(req.declined / req.total) * 100}%` }} />
                </div>
                <p className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-xs text-on-surface">
                  <span data-testid="req-shown" className="inline-flex items-center gap-1">
                    <span aria-hidden="true" className="h-2 w-2 rounded-full bg-success" />
                    {t("reqShown", { count: req.shown })}
                  </span>
                  {req.likely > 0 && (
                    <span data-testid="req-likely" className="inline-flex items-center gap-1">
                      <span aria-hidden="true" className="h-2 w-2 rounded-full bg-warning" />
                      {t("reqLikely", { count: req.likely })}
                    </span>
                  )}
                  <span data-testid="req-open" className="inline-flex items-center gap-1 font-semibold">
                    <span aria-hidden="true" className="h-2 w-2 rounded-full border border-teal bg-surface-container" />
                    {t("reqOpen", { count: req.open })}
                  </span>
                  {req.declined > 0 && (
                    <span data-testid="req-declined" className="inline-flex items-center gap-1 text-on-surface-variant">
                      {t("reqDeclined", { count: req.declined })}
                    </span>
                  )}
                  <span className="text-on-surface-variant">{t("reqOfTotal", { count: req.total })}</span>
                  {clusterCounts.covered > 0 && (
                    <span data-testid="covered-badge" className="text-success font-medium">
                      {t("resolvedBadge", { count: clusterCounts.covered })}
                    </span>
                  )}
                </p>
              </div>
            )}
          </div>
        </div>

        {/* The decision. Desktop: static, in the card. Below md: a FIXED
            bottom bar (US225) holding only the decisions row (M4) and the two
            actions side by side — the explanations stay in the scroll flow
            just below, and explore/cancel moved to the end of the page. */}
        <div
          ref={decisionBarRef}
          data-testid="gaps-decision-bar"
          className={cn(
            "fixed inset-x-0 bottom-0 z-30 px-4 pt-3",
            "pb-[max(0.75rem,env(safe-area-inset-bottom))]",
            "bg-surface-dim/95 backdrop-blur-sm border-t border-gray-200",
            "md:static md:z-auto md:mt-5 md:px-0 md:pt-5 md:pb-0",
            "md:bg-transparent md:backdrop-blur-none md:border-t md:border-outline-variant/60",
          )}
        >
          <div ref={setDecisionsSlot} data-testid="gaps-decisions-slot" className="md:hidden" />
          {/* R2-3 (ruling G-1): on a finished application the interview is a
              reopen — say first that the documents stay. */}
          {pastGapsStep && offerInterview && (
            <p
              data-testid="gaps-reopen-note"
              className="mb-3 rounded-lg border border-primary/20 bg-primary/5 px-3 py-2 text-xs md:text-sm text-on-surface"
            >
              {t("reopenNote")}
            </p>
          )}
          <div className={cn("grid gap-3 md:gap-4 items-start", offerInterview ? "grid-cols-2" : "grid-cols-1")}>
            {offerInterview && (
              <div className="flex flex-col gap-1.5 min-w-0">
                <Button
                  variant={pastGapsStep || flowState?.user_type === "new" ? "primary" : "secondary"}
                  size="lg"
                  onClick={() => void advance("interview")}
                  disabled={actionLoading}
                  className="w-full h-12 px-3 md:px-6"
                  data-testid="interview-button"
                >
                  {pastGapsStep
                    ? interviewTaken
                      ? t("reopenInterviewContinue")
                      : t("reopenInterview")
                    : t("startInterview")}
                </Button>
                <p className="hidden md:block text-xs text-on-surface-variant">
                  {req.open > 0
                    ? t("gapInterviewHintCount", { count: req.open })
                    : t("gapInterviewHint")}
                </p>
              </div>
            )}
            <div className="flex flex-col gap-1.5 min-w-0">
              <Button
                variant={
                  pastGapsStep
                    ? offerInterview ? "secondary" : "primary"
                    : flowState?.user_type === "returning" || counts.itemsToAddress === 0 ? "primary" : "secondary"
                }
                size="lg"
                onClick={() => void advance("cv_generation")}
                disabled={actionLoading}
                className="w-full h-12 px-3 md:px-6"
                data-testid="generate-cv-button"
              >
                {pastGapsStep ? (
                  t("goToDocuments")
                ) : (
                  <>
                    <span className="md:hidden">{t("generateCVShort")}</span>
                    <span className="hidden md:inline">{t("generateCV")}</span>
                  </>
                )}
              </Button>
              {pastGapsStep && (
                <p data-testid="go-to-documents-hint" className="hidden md:block text-xs text-on-surface-variant">
                  {t("goToDocumentsHint")}
                </p>
              )}
              {/* Ruling UX-3 (M7): before skipping the interview, say what it
                  costs — no new count, the open points are on this page. */}
              {offerInterview && !pastGapsStep && (
                <p
                  data-testid="generate-cv-skip-cost"
                  className="hidden md:block text-xs text-on-surface-variant"
                >
                  {t("generateWithoutInterviewCost")}
                </p>
              )}
            </div>
          </div>
          {/* R2-3: a refused move is said HERE, beside the buttons, in the UI
              language — never the server's allowed-transitions text. */}
          {advanceError && (
            <p
              role="alert"
              data-testid="gaps-advance-error"
              className="mt-2 rounded-lg bg-critical/10 px-3 py-2 text-sm text-critical"
            >
              {advanceError}
            </p>
          )}
        </div>
        {/* Below md the two explanations sit in the flow, under the card's
            numbers — the fixed bar carries only the buttons. */}
        {offerInterview && (
          <div data-testid="gaps-cta-hints-mobile" className="md:hidden mt-4 space-y-1.5 text-xs text-on-surface-variant">
            <p>
              {req.open > 0 ? t("gapInterviewHintCount", { count: req.open }) : t("gapInterviewHint")}
            </p>
            <p>{pastGapsStep ? t("goToDocumentsHint") : t("generateWithoutInterviewCost")}</p>
          </div>
        )}
      </Card>
      )}
      {/* Section 1c: Parsed-JD echo — what we read from the job ad (US158, FMEA 4.3/4.4).
          Chips + count come from the ledger fit-slice so the echo total always
          equals the badge math below (#111); raw JD lists only pre-ledger. */}
      {jobEcho &&
        (() => {
          const echoChips = canonicalRequirementChips(
            gaps?.keyword_ledger,
            jobEcho.required_skills,
            jobEcho.nice_to_have_skills,
          );
          return (
            <>
              <JobEchoCard
                companyName={jobEcho.company_name}
                roleTitle={jobEcho.role_title}
                educationRequirement={jobEcho.education_requirement}
                requiredSkills={echoChips.required}
                niceToHaveSkills={echoChips.niceToHave}
              />
              {/* E054/US288: leading document language — detection prefills,
                  the user decides (ADR-038 amendment 2026-08-23). Rendered
                  once the persisted override finished loading so the
                  control's initial state is honest. */}
              {flowState?.application_id && appLanguageOverride !== undefined && (
                <div className="-mt-6 mb-8">
                  <DocumentLanguageControl
                    applicationId={flowState.application_id}
                    detectedLanguage={jobEcho.jd_language}
                    initialOverride={appLanguageOverride}
                    apiBase={API_BASE}
                  />
                </div>
              )}
            </>
          );
        })()}

      {/* ADR-090 clause 8 — a stored analysis older than the profile says so;
          it never re-runs by itself. */}
      {hasJob && gaps?.inputs_changed && (
        <div
          data-testid="gaps-stale-hint"
          role="status"
          className="mb-8 rounded-lg border border-warning/40 bg-warning-container p-4 flex flex-col sm:flex-row sm:items-center gap-3"
        >
          <div className="flex-1">
            <p className="text-sm font-semibold text-on-surface">{t("inputsChangedTitle")}</p>
            <p data-testid="gaps-stale-detail" className="text-xs text-on-surface-variant mt-1">
              {recheckError || (sessionOpen ? t("recheckLockedHint") : t("inputsChangedBody"))}
            </p>
          </div>
          <Button
            data-testid="gaps-recheck"
            variant="outline"
            disabled={sessionOpen || rechecking}
            onClick={recheckGaps}
          >
            {rechecking ? t("recheckingGaps") : t("recheckGaps")}
          </Button>
        </div>
      )}

      {/* R2-8 — why the score went down although nothing got worse. Closed by the
          person, or gone with the next comparison. */}
      {hasJob && gaps && (gaps.regraded_requirements?.length ?? 0) > 0 &&
        regradedSeenHere !== gaps.id && !regradedNoteSeen(gaps.id) && (
        <div
          data-testid="gaps-regraded-note"
          role="status"
          className="mb-8 rounded-lg border border-outline-variant bg-surface-container p-4 flex flex-col sm:flex-row sm:items-center gap-3"
        >
          <p className="flex-1 text-sm text-on-surface">
            {t("regradedNote", { items: gaps.regraded_requirements!.join(", ") })}
          </p>
          <Button
            data-testid="gaps-regraded-close"
            variant="outline"
            onClick={() => {
              markRegradedNoteSeen(gaps.id);
              setRegradedSeenHere(gaps.id);
            }}
          >
            {t("regradedClose")}
          </Button>
        </div>
      )}

      {/* Section 3: Cluster-based gap display. Also shown when every cluster
          is finished: a worked cluster stays in the list with its coverage so
          the user sees what was worked (ADR-089 clause 4). */}
      {hasJob && (counts.itemsToAddress > 0 || orderedClusters.length > 0) && (
        <div data-testid="gaps-section" className="mb-8">
          <div className="flex items-center justify-between mb-4">
            <h3 className="font-heading text-lg font-bold text-neutral-dark">
              {t("gapsSectionTitle")}
            </h3>
            {sessionOpen ? (
              <p data-testid="gaps-locked-hint" className="text-xs text-on-surface-variant">
                {t("gapsLockedHint")}
              </p>
            ) : (
              clusterCounts.askable > 0 && (
                <p className="text-xs text-gray-400">{t("clickGapHint")}</p>
              )
            )}
          </div>

          {/* Cluster-based gap display — ruling K-1: the open list holds the
              cards that can still be asked; closed ones sit in a folded Done
              section below. */}
          {orderedClusters.length > 0 ? (
              <div className="space-y-3">
                {openClusters.length > 0 ? (
                  <p data-testid="gaps-section-lead" className="text-xs text-on-surface-variant mb-3">
                    {req.open > 0
                      ? t("gapsSectionLead", { count: req.open, topics: themeCount })
                      : t("gapsSectionLeadNoneOpen", { count: req.likely, topics: themeCount })}
                  </p>
                ) : (
                  <p
                    data-testid="gaps-none-open"
                    className="rounded-lg border border-dashed border-outline-variant bg-white p-5 text-sm text-on-surface-variant"
                  >
                    {t("noOpenTopics")}
                  </p>
                )}
                {openClusters.map((cluster) => {
                  const clusterState = gapStates[cluster.id] ?? EMPTY_GAP_STATE;
                  const view = clusterView(cluster, clusterState.overlay);
                  const clickable =
                    view.askable &&
                    !sessionOpen &&
                    clusterState.status === "idle" &&
                    !clusterState.refusal;
                  const action = leaveOpenState[cluster.id];
                  return (
                    <GapClusterCard
                      key={cluster.id}
                      cluster={cluster}
                      view={view}
                      locked={sessionOpen && openClusterId !== cluster.id}
                      onClick={
                        clickable
                          ? () => void startMicroSession(cluster.id, flowState?.job_id ?? "")
                          : undefined
                      }
                      onLeaveOpen={clickable ? () => void setGapLeftOpen(cluster.id, true) : undefined}
                      actionBusy={action?.busy ?? false}
                      actionError={action?.error ?? ""}
                    >
                      <div onClick={(e) => e.stopPropagation()}>
                        <GapClickPanel
                          state={clusterState}
                          onUpdate={(patch) => updateGapState(cluster.id, patch)}
                          onSubmit={() => void sendGapAnswer(cluster.id)}
                          onCancel={() => cancelGapSession(cluster.id)}
                        />
                      </div>
                    </GapClusterCard>
                  );
                })}
                {doneClusters.length > 0 && (
                  <div data-testid="gaps-done-section">
                    <button
                      type="button"
                      data-testid="gaps-done-toggle"
                      aria-expanded={doneExpanded}
                      onClick={() => setDoneExpanded((v) => !v)}
                      className="mt-5 flex w-full items-start gap-2 border-t border-gray-200 px-1 py-3 text-left"
                    >
                      {doneExpanded ? (
                        <ChevronDown aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-on-surface-variant" />
                      ) : (
                        <ChevronRight aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-on-surface-variant" />
                      )}
                      <span className="flex flex-col gap-0.5">
                        <span className="text-sm font-semibold text-on-surface">
                          {t("doneSection", { count: doneClusters.length })}
                        </span>
                        <span className="text-xs text-on-surface-variant">{t("doneSubtitle")}</span>
                      </span>
                    </button>
                    {doneExpanded && (
                      <div className="space-y-3">
                        {doneClusters.map((cluster) => {
                          const view = clusterView(cluster);
                          const action = leaveOpenState[cluster.id];
                          return (
                            <GapClusterCard
                              key={cluster.id}
                              cluster={cluster}
                              view={view}
                              onReopen={
                                view.reopenable && !sessionOpen
                                  ? () => void setGapLeftOpen(cluster.id, false)
                                  : undefined
                              }
                              actionBusy={action?.busy ?? false}
                              actionError={action?.error ?? ""}
                            />
                          );
                        })}
                      </div>
                    )}
                  </div>
                )}
              </div>
          ) : (
            /* No clusters yet (analysis still running) */
            ((gaps?.category_c && gaps.category_c.length > 0) || (gaps?.category_b && gaps.category_b.length > 0)) ? (
              <p className="text-sm text-gray-500">{t("analyzing")}</p>
            ) : null
          )}
        </div>
      )}

      {/* #260: pre-generation keyword-liability summary — a JD hard
          requirement the profile can claim but has no narrative anywhere.
          Placed after the gap clusters (real gaps first) and before the
          detailed A/B/C breakdown, so both honest exits are visible
          BEFORE the user moves on to CV generation. */}
      {/* Mounted whenever there is a job (it renders nothing without a card):
          #763 R2 — a receipt must outlive the refresh that empties the list. */}
      {hasJob && flowState?.job_id && gaps && (
        <LiabilityPanel
          jobId={flowState.job_id}
          liabilities={gaps.keyword_liabilities ?? []}
          clusters={gaps.gap_clusters ?? []}
          apiBase={API_BASE}
          onDropped={() => void refreshAfterLiabilityAction()}
          onStoryAdded={() => void refreshAfterLiabilityAction()}
          onFollowUpTurn={() => {
            setDecisionsToken((n) => n + 1);
            void reReadAnalysis();
          }}
          locked={openClusterId !== null}
          onActiveChange={setLiabilityActive}
        />
      )}

      {/* Detailed breakdown */}
      {hasJob && gaps && (
      <details className="mb-8">
        <summary className="cursor-pointer text-sm text-teal hover:underline mb-2">
          {t("viewBreakdown")}
        </summary>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mt-4">
          <Card className="p-4 border-t-4 border-t-success">
            <h4 className="font-semibold text-sm mb-2 text-success">{t("categoryALabel")}</h4>
            <div className="flex flex-wrap gap-1">
              {gaps?.category_a?.length ? (
                gaps.category_a.map((item, i) => (
                  <Badge key={i} variant="success" className="text-xs">{item}</Badge>
                ))
              ) : (
                <span className="text-xs text-gray-400 italic">{t("none")}</span>
              )}
            </div>
          </Card>
          <Card className="p-4 border-t-4 border-t-warning">
            <h4 className="font-semibold text-sm mb-2 text-warning">{t("categoryBLabel")}</h4>
            <div className="flex flex-wrap gap-1">
              {gaps?.category_b?.length ? (
                gaps.category_b.map((item, i) => (
                  <Badge key={i} variant="warning" className="text-xs">{item}</Badge>
                ))
              ) : (
                <span className="text-xs text-gray-400 italic">{t("none")}</span>
              )}
            </div>
          </Card>
          <Card className="p-4 border-t-4 border-t-critical">
            <h4 className="font-semibold text-sm mb-2 text-critical">{t("categoryCLabel")}</h4>
            <div className="flex flex-wrap gap-1">
              {gaps?.category_c?.length ? (
                gaps.category_c.map((item, i) => (
                  <Badge key={i} variant="critical" className="text-xs">{item}</Badge>
                ))
              ) : (
                <span className="text-xs text-gray-400 italic">{t("none")}</span>
              )}
            </div>
          </Card>
        </div>
      </details>
      )}

      {/* Error */}
      {error && (
        <div data-testid="error-message" className="mb-6 p-4 rounded-lg bg-critical/10 border border-critical/20">
          <p className="text-sm text-critical">{error}</p>
          {!gaps && (
            <Button variant="outline" size="sm" onClick={retryGapAnalysis} className="mt-2">
              {t("retryAnalysis")}
            </Button>
          )}
        </div>
      )}

      {flowState?.application_id && (
        <PinnedFactsPanel
          variant="teaser"
          applicationId={flowState.application_id}
          apiBase={API_BASE}
          cvId={flowState.cv_summary?.cv_id ?? null}
          coverLetterId={flowState.cover_letter_summary?.cover_letter_id ?? null}
        />
      )}


      {/* Tertiary actions — out of the decision bar (#789: they competed
          with the two decisive CTAs), at the end of the page. */}
      <div data-testid="gaps-tertiary-actions" className="mt-2 mb-6 flex flex-col sm:flex-row items-center justify-center gap-4">
        <a
          href="/profile"
          className="text-sm text-teal underline hover:no-underline"
          onClick={(e) => { e.preventDefault(); router.push("/profile"); }}
        >
          {t("exploreProfile")}
        </a>
        {/* US222 (Branch I): the honest walk-away at the match-score decision —
            a quiet tertiary action; the score may tell Emma this isn't worth it. */}
        {flowState?.application_id && (
          <CancelApplicationButton applicationId={flowState.application_id} variant="inline" />
        )}
      </div>

      {/* US225 — reserves the fixed bar's measured height at the end of the
          flow below md, so the last card is never hidden under it. */}
      {hasJob && gaps && (
        <div aria-hidden="true" className="md:hidden" style={{ height: decisionBarHeight }} />
      )}
    </div>
  );
}
