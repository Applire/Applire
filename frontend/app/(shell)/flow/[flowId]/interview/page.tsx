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


import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { use } from "react";
import { createPortal } from "react-dom";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { ProgressLinear } from "@/components/ui/progress";
import { DecisionTrailReview } from "@/components/review/DecisionTrailReview";
import { cn, displayValue } from "@/lib/utils";
import { describeConflict } from "@/lib/conflict-display";
import { NoWriteReceipt, NoWriteReceiptLine } from "@/components/interview/NoWriteReceipt";
import {
  NoFigureChip,
  NoFigureReceiptLine,
  isNoFigureConfirmation,
  type NoFigureRecorded,
} from "@/components/interview/NoFigureSwitch";
import { PostingTermsCard } from "@/components/interview/PostingTermsCard";
import {
  answerPostingTerms,
  hasOpenTerms,
  termsBeforeGeneration,
  type PostingTermsState,
} from "@/lib/posting-terms";
import {
  ClosedAnswerButtons,
  ClosedNoReceipt,
  type ClosedAnswer,
  type ClosedAnswerRecorded,
} from "@/components/interview/ClosedAnswers";
import { TOPBAR_ACTION_SLOT_ID } from "@/components/shell/AppTopbar";
import { ChoiceLeadIn, choiceButtonLabel } from "@/components/interview/ChoiceLeadIn";
import { StartNotice } from "@/components/interview/StartNotice";
import { PositionLine, SavedToLine, type QuestionPosition } from "@/components/interview/PositionLine";
import { isPastInterview, reopenedSummarySessionId } from "@/components/interview/reopened-summary";
import { UnsavedEditDialog } from "@/components/document/UnsavedEditDialog";
import { useUnsavedDraftGuard, type GuardedNav } from "@/components/document/useUnsavedDraftGuard";
import { SLOW_TURN_AFTER_SECONDS, useTurnElapsed } from "@/components/interview/useSlowTurn";
import {
  clusterView,
  openRequirementConcepts,
  requirementCounts,
  requirementTopics,
  type GapCluster,
  type LedgerChipEntry,
} from "@/lib/match-utils";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface FlowState {
  job_id: string;
  current_step: string;
  job_summary?: { role_title: string; required_skills?: string[] } | null;
  interview_summary?: { session_id: string; mode: string; status?: string; questions_asked?: number } | null;
}


interface GapAnalysisData {
  id: string;
  match_score: number;
  gap_clusters: GapCluster[];
  // #789 (ruling F1-2) — the open-requirement count reads the same row the
  // gaps page reads: the ledger's fit-weighted rows, updated per turn.
  keyword_ledger?: LedgerChipEntry[];
  category_a?: string[];
  category_b?: string[];
  category_c?: string[];
}

/** What the last no noted and can still be taken back. */
interface ClosedNoOpen {
  closed_no_open?: string[];
  closed_no_requirements?: Record<string, string[]>;
}

interface SessionCreateResponse extends ClosedNoOpen {
  session_id: string;
  mode: "targeted" | "guided";
  first_question: string;
  question: string;
  estimated_questions: number;
  // issue #245 (NEW-4) — the real configured ceiling (InterviewState.
  // hard_ceiling). estimated_questions is a soft midpoint that a real
  // session can legitimately overshoot by a wide margin; the progress
  // copy/bar now derives its total from this honest field instead.
  hard_ceiling?: number;
  gaps_total: number;
  gaps_remaining: number;
  choices: string[] | null;
  // UAT-2b/2c — index-aligned button questions + the concepts with no literal
  // profile mention (lead-in); both optional, additive (ADR-095).
  choice_asks?: (string | null)[] | null;
  choice_unmentioned?: string[] | null;
  // TF-9 — the position the question is about (set by code; null otherwise).
  position?: QuestionPosition | null;
  // #856 (M-5a) — the backend's word on whether the "no figure" chip belongs under this question.
  no_figure_allowed?: boolean | null;
  // #890 — which closed answers belong under this question.
  closed_answers?: ClosedAnswer[] | null;
  // #856 delivery finding 9 — a session resumed while it waits on a confirmation.
  pending_confirmations?: PendingConfirmation[] | null;
  resumed: boolean;
  // issue #241 item 1 — the cluster-tracker anchor the backend actually
  // tracks (InterviewState.current_gap_index / addressed_gaps). current_gap_id
  // is the critical_gaps entry being asked about right now; for a real MODE A
  // gap-cluster session it is exactly the gap-cluster id used below. It is
  // undefined/null for degenerate sessions (no critical gaps) — treated the
  // same as "unknown" by the tracker.
  current_gap_id?: string | null;
  addressed_gap_ids?: string[];
  // #259 run-4 finding 9 — the server-tracked question count. On a fresh
  // session this is 1; on a RESUMED session (page refresh mid-interview) it
  // is the real count, so the counter doesn't reset to "1 of up to N" while
  // the server has already tracked real progress.
  questions_asked?: number;
}

interface ConflictSummary {
  conflict_id: string;
  field: string;
  old_value: string;
  new_value: string;
  // #604 — the entry the dispute hangs off, so this card can say WHICH job.
  // Optional: absent for a profile-level conflict, for a stale entity id, and
  // for any response produced before the backend carried them.
  entity_label?: string | null;
  section?: string | null;
  source?: string | null;
}

interface PendingConfirmation {
  question: string;
  options: string[];
  context?: Record<string, unknown>;
}

interface MessageResponse extends ClosedNoOpen {
  complete: boolean;
  question?: string;
  gaps_remaining?: number;
  choices?: string[] | null;
  choice_asks?: (string | null)[] | null;
  choice_unmentioned?: string[] | null;
  no_figure_allowed?: boolean | null;
  // #890 — which closed answers belong under this question.
  closed_answers?: ClosedAnswer[] | null;
  no_figure_recorded?: NoFigureRecorded | null;
  closed_answer_recorded?: ClosedAnswerRecorded | null;
  reason?: "gaps_resolved" | "user_ended" | "max_questions_reached";
  questions_asked?: number;
  gaps_resolved?: number;
  completeness_score?: number;
  pending_conflicts?: ConflictSummary[];
  pending_confirmations?: PendingConfirmation[];
  // issue #241 item 1 — see SessionCreateResponse; same honest anchor, per-turn.
  current_gap_id?: string | null;
  addressed_gap_ids?: string[] | null;
  // #763 — the turn stated something and wrote nothing: the receipt's reason
  // (the same item the profile's Health hub shows). Absent/null = no receipt.
  no_write_receipt?: string | null;
  // TF-9 — the position the next question is about, and where the answer to
  // a question about a position was saved (read from the committed changes).
  position?: QuestionPosition | null;
  saved_to?: QuestionPosition[] | null;
}

interface Message {
  role: "assistant" | "user";
  content: string;
  // #763 — the no-write receipt this answer got, kept under it in the history.
  receipt?: string | null;
  // #856 — what the "no figure" chip recorded for this answer.
  noFigure?: NoFigureRecorded | null;
  // TF-9 — a question's position (assistant) / where the answer was saved (user).
  position?: QuestionPosition | null;
  savedTo?: QuestionPosition[] | null;
}

interface CompletionData {
  reason: "gaps_resolved" | "user_ended" | "max_questions_reached";
  questions_asked: number;
  gaps_resolved: number;
  // null = the response carried no score: render no gauge rather than a
  // made-up "0 %" (789:L47, M3).
  completeness_score: number | null;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

// issue #256 — the backend's `detail` (whether a bare string, an array of
// Pydantic validation errors, or the structured `{error_code, message}` body
// routers now emit for provider failures) must NEVER be rendered verbatim:
// a raw Python exception message (the run-4 `'NoneType' object is not
// subscriptable` traceback) and a raw provider-JSON error payload have both
// reached the chat surface this way. Only the HTTP status and a structured
// `error_code` (never free text) are read off the response — translateError
// below maps those to a fully local, translated string. ADR-038: chrome UI
// text is `labels[lang]`, never backend-authored prose.
interface ApiErrorInfo {
  status: number;
  code?: string;
}

/** R2-13 — the backend's `error_code` for a turn whose answer was not saved. */
const ANSWER_NOT_SAVED = "answer_not_saved";
// WP-Q4 (g), ADR-064 amended 2026-11-15 — a bridge answer idea inserts an
// opening to finish; sent unchanged the server refuses it and saves nothing.
const ANSWER_IS_OPENING = "answer_is_opening";
/** #856 — the chip was sent on a turn that is not a gap question. */
const NO_FIGURE_NOT_OFFERED = "no_figure_not_offered";
/** #890 — the question on screen is no longer the one the click answers. */
const QUESTION_CHANGED = "question_changed";

/** A failed turn carrying its parsed error, so the catch below can tell
 * "not saved — the text goes back into the composer" from any other failure. */
class TurnError extends Error {
  code?: string;
  constructor(message: string, code?: string) {
    super(message);
    this.code = code;
  }
}

async function parseApiError(res: Response): Promise<ApiErrorInfo> {
  let code: string | undefined;
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (detail && typeof detail === "object" && !Array.isArray(detail) && typeof detail.error_code === "string") {
      code = detail.error_code;
    }    // #856 — the refusal of the chip on a non-gap turn: a bare string detail.
    if (detail === NO_FIGURE_NOT_OFFERED || detail === QUESTION_CHANGED) code = detail;
  } catch {
    // No body / invalid JSON — fall back to status-only classification below.
  }
  return { status: res.status, code };
}

function translateError(info: ApiErrorInfo, t: ReturnType<typeof useTranslations>): string {
  if (info.code === "provider_unavailable") return t("providerUnavailable");
  // R2-13 (P-1) — the answer reached the server but could not be merged into
  // the profile; nothing was saved and no follow-up was asked.
  if (info.code === ANSWER_NOT_SAVED) return t("answerNotSaved");
  if (info.code === QUESTION_CHANGED) return t("questionChanged");
  if (info.code === ANSWER_IS_OPENING) return t("answerIsOpening");
  switch (info.status) {
    case 504: return t("http504");
    case 503: return t("http503");
    case 502: return t("http502");
    default:  return t("generic", { status: info.status });
  }
}

const OPEN_NAMES_SHOWN = 6;

function getReasonLabel(
  reason: string,
  t: ReturnType<typeof useTranslations>,
  openCount: number,
  skipped: boolean,
): string {
  // #890 — a skipped topic was not talked through: the headline says only that it is over.
  if (skipped && reason === "gaps_resolved" && openCount > 0) return t("reasonWithSkipped");
  // R2-10 (lead G hunk): "gaps_resolved" means the PLAN of topics is walked,
  // not that every requirement is shown — the headline names the topics, and
  // only an empty open count may say nothing is open (round 2: "Gaps Closed!"
  // next to 5–7 open requirements).
  if (reason === "gaps_resolved") return openCount === 0 ? t("reasonNoneOpen") : t("reasonGapsResolved");
  if (reason === "user_ended") return t("reasonUserEnded");
  return t("reasonMaxReached");
}

// ---------------------------------------------------------------------------
// Animated completion gauge (SVG circle)
// ---------------------------------------------------------------------------

function ScoreGauge({
  score,
  label,
  note,
  testId,
}: {
  score: number;
  /** What the number IS — #789 "Interview sidebar ring": the match value is
   * never labelled as profile completeness, and vice versa. */
  label: string;
  note?: string;
  testId: string;
}) {
  const [displayed, setDisplayed] = useState(0);
  const pct = Math.round(score * 100);
  const radius = 54;
  const circumference = 2 * Math.PI * radius;

  useEffect(() => {
    let frame: number;
    const start = performance.now();
    const duration = 1200;
    function tick(now: number) {
      const progress = Math.min((now - start) / duration, 1);
      setDisplayed(Math.round(progress * pct));
      if (progress < 1) frame = requestAnimationFrame(tick);
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [pct]);

  const filled = circumference * (1 - displayed / 100);

  return (
    <div className="flex flex-col items-center gap-2" data-testid={testId} data-pct={pct}>
      <svg width="128" height="128" viewBox="0 0 128 128">
        <circle cx="64" cy="64" r={radius} fill="none" stroke="#e5e7eb" strokeWidth="10" />
        <circle
          cx="64" cy="64" r={radius}
          fill="none"
          stroke="#C9A84C"
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={filled}
          transform="rotate(-90 64 64)"
          style={{ transition: "stroke-dashoffset 0.05s linear" }}
        />
        {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
        <text x="64" y="68" textAnchor="middle" fontSize="22" fontWeight="700" fill="#1B4F72" fontFamily="Poppins, sans-serif">{displayed}%</text>
      </svg>
      <p className="text-xs font-semibold text-on-surface font-body text-center">{label}</p>
      {note && <p className="-mt-1 text-xs text-on-surface-variant font-body text-center">{note}</p>}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Conflict card
// ---------------------------------------------------------------------------

function ConflictCard({
  conflict,
  onResolved,
}: {
  conflict: ConflictSummary;
  onResolved: () => void;
}) {
  const t = useTranslations("interview");
  // #604 — the conflict wording is shared with the Health hub's card, so both
  // surfaces name the entry the same way; the strings live in the `health`
  // namespace where #626 defined the convention (`lib/conflict-display.ts`).
  const tHealth = useTranslations("health");
  const tProfile = useTranslations("profile");
  const described = describeConflict(
    {
      entity_label: conflict.entity_label,
      section: conflict.section,
      field: conflict.field,
      existing_value_display: displayValue(conflict.old_value),
      incoming_value_display: displayValue(conflict.new_value),
      incoming_source: conflict.source,
    },
    tHealth,
    tProfile,
  );
  const [resolving, setResolving] = useState(false);

  async function resolve(resolution: "existing" | "incoming") {
    setResolving(true);
    try {
      await fetch(`${API_BASE}/api/profile/conflicts/${conflict.conflict_id}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ resolution }),
      });
    } catch {
      // best-effort
    } finally {
      setResolving(false);
      onResolved();
    }
  }

  return (
    <div data-testid="conflict-card" className="rounded-lg border border-warning/40 bg-warning/5 p-4 mt-3">
      <p className="text-sm font-semibold text-neutral-dark mb-1">{t("discrepancyDetected")}</p>
      {/* #604: was `conflictDetail` — the raw "end_date: 'x' vs 'y'" shape,
          which named the field but never WHICH entry. Same composition the
          Health hub has shown since #626. */}
      <div data-testid="conflict-detail" className="mb-3">
        <p className="text-xs font-medium text-neutral-dark">{described.heading}</p>
        <p className="text-xs text-gray-600 mt-1">{described.existingRow}</p>
        <p className="text-xs text-gray-600">{described.incomingRow}</p>
      </div>
      <div className="flex gap-2">
        <Button
          data-testid="conflict-keep-old"
          size="sm"
          variant="outline"
          onClick={() => void resolve("existing")}
          disabled={resolving}
          className="text-xs"
        >
          {t("keepOld", { value: displayValue(conflict.old_value) })}
        </Button>
        <Button
          data-testid="conflict-use-new"
          size="sm"
          variant="outline"
          onClick={() => void resolve("incoming")}
          disabled={resolving}
          className="text-xs"
        >
          {t("useNew", { value: displayValue(conflict.new_value) })}
        </Button>
      </div>
    </div>
  );
}

// US185 — the reconciler is unsure whether a fact matches an existing profile
// entry (synonym role, project-vs-position, DE↔EN employer). It asks; it never
// guesses. The question itself shows as the current question; this card turns
// the engine's options into one-tap answers.
function ConfirmationCard({
  confirmation,
  onChoose,
  disabled,
}: {
  confirmation: PendingConfirmation;
  onChoose: (option: string) => void;
  disabled: boolean;
}) {
  const t = useTranslations("interview");
  return (
    <div data-testid="confirmation-card" className="mt-4 space-y-2">
      {/* #856 delivery finding 9 — the merge sub-line belongs to the merge questions;
          the no-figure question is a plain yes/no about one note. */}
      {/* GB-22: the denial check is a plain two-button question too (RULING SG-2). */}
      {!isNoFigureConfirmation(confirmation) && confirmation.context?.kind !== "denial_check" && (
        <p className="text-xs text-gray-400">{t("confirmHint")}</p>
      )}
      <div className="flex flex-wrap gap-2">
        {confirmation.options.map((option) => (
          <Button
            key={option}
            type="button"
            size="sm"
            variant="outline"
            disabled={disabled}
            onClick={() => onChoose(option)}
            className="text-xs"
          >
            {option}
          </Button>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main page
// ---------------------------------------------------------------------------

export default function InterviewPage({
  params,
}: {
  params: Promise<{ flowId: string }>;
}) {
  const { flowId } = use(params);
  const router = useRouter();
  const t = useTranslations("interview");
  const tErrors = useTranslations("errors");
  const tCommon = useTranslations("common");
  const headerRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const [flowState, setFlowState] = useState<FlowState | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [estimatedQuestions, setEstimatedQuestions] = useState(5);
  const [questionsAsked, setQuestionsAsked] = useState(1);
  const [resumed, setResumed] = useState(false);
  const [showResumeBanner, setShowResumeBanner] = useState(false);
  const [isCategoryB, setIsCategoryB] = useState(false);

  const [answer, setAnswer] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  // 787:205 — a long reconcile wait is named, never a bare spinner.
  const turnElapsed = useTurnElapsed(sending);
  const [error, setError] = useState("");
  // #256 — the exact user text a failed turn tried to send, so the Retry
  // affordance can re-send it verbatim instead of forcing a re-type. null
  // once there is nothing to retry (no failure yet, or it just succeeded).
  const [retryMessage, setRetryMessage] = useState<string | null>(null);

  const [completion, setCompletion] = useState<CompletionData | null>(null);
  // 787:207 — the profile page's completeness (`/api/profile/health`), read at
  // completion so the end screen shows the number the profile shows; the
  // turn's own score is only the fallback if that read fails.
  const [profileCompleteness, setProfileCompleteness] = useState<number | null>(null);
  const [advancingToCV, setAdvancingToCV] = useState(false);
  // Sorbet WP-Q10 — the posting-terms tick list on the completion screen:
  // nothing ticked at the start; the CV button applies the ticks.
  const [postingTerms, setPostingTerms] = useState<PostingTermsState | null>(null);
  const [tickedTerms, setTickedTerms] = useState<string[]>([]);
  const [postingTermsError, setPostingTermsError] = useState<string | null>(null);

  const [pendingConflicts, setPendingConflicts] = useState<ConflictSummary[]>([]);
  const [pendingConfirmations, setPendingConfirmations] = useState<PendingConfirmation[]>([]);
  const [showDoneConfirm, setShowDoneConfirm] = useState(false);
  // #763 — the last answer and its no-write receipt, shown between that answer
  // and the next question until the candidate answers again.
  const [lastReceipt, setLastReceipt] = useState<{ answer: string; reason: string } | null>(null);

  // MD3-1 (adversarial A-5, build-2 F-B) — an answer typed and not yet sent
  // is a draft: the sidebar, the back button and a reload ask first, the same
  // guard the section editor has.
  const [pendingNav, setPendingNav] = useState<GuardedNav | null>(null);
  // RULING F-7 — ending the questions drops a typed answer too: the same question.
  const [endAsked, setEndAsked] = useState(false);
  const draftGuard = useUnsavedDraftGuard(
    answer.trim().length > 0 && !completion,
    (nav) => setPendingNav(nav),
  );

  // Split-screen state
  const [gapAnalysis, setGapAnalysis] = useState<GapAnalysisData | null>(null);
  const [resolvedClusterIds, setResolvedClusterIds] = useState<Set<string>>(new Set());
  const [currentClusterId, setCurrentClusterId] = useState<string | null>(null);
  // #890 — the topics this session walks, fixed when it opens ("Thema 1 von 4"):
  // one already settled on the gaps page is not counted, and the numbers do not
  // move when an answer settles one.
  const [walkedTopicIds, setWalkedTopicIds] = useState<string[] | null>(null);
  const [choices, setChoices] = useState<string[] | null>(null);
  const [choiceAsks, setChoiceAsks] = useState<(string | null)[] | null>(null);
  const [choiceUnmentioned, setChoiceUnmentioned] = useState<string[] | null>(null);
  // #856 (M-5a) — the chip shows only while the backend says the question allows it.
  const [noFigureAllowed, setNoFigureAllowed] = useState(false);
  const [noFigureOn, setNoFigureOn] = useState(false);
  const [lastNoFigure, setLastNoFigure] = useState<NoFigureRecorded | null>(null);
  // TF-9 — where the last answer to a question about a position was saved.
  const [lastSavedTo, setLastSavedTo] = useState<QuestionPosition[] | null>(null);
  // #890 — "Trifft nicht zu" / "Überspringen", as the backend offers them; what
  // the last click noted, until the next answer.
  const [closedAnswers, setClosedAnswers] = useState<ClosedAnswer[]>([]);
  const [skippedOne, setSkippedOne] = useState(false);
  const [lastClosedNo, setLastClosedNo] = useState<string[] | null>(null);
  const [closedRequirements, setClosedRequirements] = useState<Record<string, string[]>>({});
  // A clicked no that is taken back whole was no answer; one in words still was.
  const [noWasClicked, setNoWasClicked] = useState(false);
  // "Ich bin fertig" sits in the top bar; without that bar it stays on the page.
  const [actionSlot, setActionSlot] = useState<HTMLElement | null>(null);
  useEffect(() => setActionSlot(document.getElementById(TOPBAR_ACTION_SLOT_ID)), []);
  // 783:195 — the finished interview's session, when the page is reopened later.
  const [reopenedSessionId, setReopenedSessionId] = useState<string | null>(null);
  // Counts what was taken back after the end: the summary below is read again.
  const [takenBackCount, setTakenBackCount] = useState(0);

  // #256 — extracted from the mount effect so the "couldn't start the
  // interview" screen below can call it again from a Retry button. Before
  // this fix a session-creation failure (e.g. a provider 503 on the very
  // first LLM call) left `sessionId` permanently null: the page rendered
  // normally with the error banner, but sendAnswer() silently no-ops forever
  // on a null sessionId — a full page reload was the only way out. Retry now
  // re-runs exactly the flow the initial mount ran.
  const initSession = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      // Load flow state
      const fsRes = await fetch(`${API_BASE}/api/flow/${flowId}/state`);
      if (!fsRes.ok) throw new Error(tErrors("flowNotFound"));
      const fs: FlowState = await fsRes.json();
      setFlowState(fs);
      const reopened = reopenedSummarySessionId(fs);
      if (reopened) {
        setReopenedSessionId(reopened);
        // #890 — what the last "Trifft nicht zu" noted can still be taken back.
        fetch(`${API_BASE}/api/session/${reopened}`)
          .then((r) => (r.ok ? r.json() : null))
          .then((s: ClosedNoOpen | null) => {
            setClosedRequirements(s?.closed_no_requirements ?? {});
            if (s?.closed_no_open?.length) setLastClosedNo(s.closed_no_open);
          })
          .catch(() => {});
        return;
      }
      if (isPastInterview(fs)) {
        // Skipped interview (no complete session): nothing to show and nothing
        // to start — the flow index routes onward, as the layout guard did.
        router.replace(`/flow/${flowId}`);
        return;
      }

      // Fetch gap analysis for cluster tracker
      fetch(`${API_BASE}/api/job/${fs.job_id}/gaps`)
        .then((r) => (r.ok ? r.json() : null))
        .then((data: GapAnalysisData | null) => {
          if (data) setGapAnalysis(data);
        })
        .catch(() => {});

      // Create or resume interview session
      const sessionRes = await fetch(`${API_BASE}/api/session`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: fs.job_id }),
      });
      if (!sessionRes.ok) {
        const info = await parseApiError(sessionRes);
        throw new Error(translateError(info, tErrors));
      }
      const sessionData: SessionCreateResponse = await sessionRes.json();

      setSessionId(sessionData.session_id);
      // #259 run-4 finding 9 — restore the real server-tracked count on
      // resume (page refresh mid-interview), instead of leaving the "1" the
      // state was initialised with. A fresh session's own questions_asked is
      // already 1, so this is a no-op on first creation.
      setQuestionsAsked(sessionData.questions_asked ?? 1);
      // issue #245 (NEW-4) — prefer the real hard_ceiling over the soft
      // "~7" midpoint estimate so "Question X of …" cannot be honestly
      // overshot by a session that legitimately runs to the true ceiling.
      setEstimatedQuestions(sessionData.hard_ceiling || sessionData.estimated_questions || 5);
      setMessages([
        {
          role: "assistant",
          content: sessionData.question ?? sessionData.first_question,
          position: sessionData.position ?? null,
        },
      ]);
      setChoices(sessionData.choices ?? null);
      setChoiceAsks(sessionData.choice_asks ?? null);
      setChoiceUnmentioned(sessionData.choice_unmentioned ?? null);
      setNoFigureAllowed(sessionData.no_figure_allowed === true);
      setClosedAnswers(sessionData.closed_answers ?? []);
      setClosedRequirements(sessionData.closed_no_requirements ?? {});
      setLastClosedNo(sessionData.closed_no_open?.length ? sessionData.closed_no_open : null);
      setNoFigureOn(false);
      // #856 delivery finding 9 — after a reload the waiting confirmation is a card
      // again, never its options as editable answer ideas.
      setPendingConfirmations(sessionData.pending_confirmations ?? []);

      // issue #241 item 1 — anchor the cluster tracker to the server's own
      // current_gap_id / addressed_gap_ids (InterviewState.current_gap_index /
      // addressed_gaps) rather than guessing from array index arithmetic. On
      // resume this also correctly restores already-resolved clusters instead
      // of starting the tracker's resolved set empty.
      if (sessionData.current_gap_id) {
        setCurrentClusterId(sessionData.current_gap_id);
      }
      if (sessionData.addressed_gap_ids?.length) {
        setResolvedClusterIds(new Set(sessionData.addressed_gap_ids));
      }

      if (sessionData.resumed) {
        setResumed(true);
        setShowResumeBanner(true);
      }

      // Advance flow to 'interview' step
      const advRes = await fetch(`${API_BASE}/api/flow/${flowId}/advance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ step: "interview", artifact_id: sessionData.session_id }),
      });
      // 409 is benign only when the flow really is at the interview step
      // (resume).  Otherwise the transition was rejected — the flow is on a
      // different step, so let the flow index re-route to the real one.
      if (advRes.status === 409 && fs.current_step !== "interview") {
        router.replace(`/flow/${flowId}`);
        return;
      }
      if (!advRes.ok && advRes.status !== 409) {
        console.warn("advance_flow:", await advRes.text());
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : tErrors("failedToStart"));
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- tErrors is not identity-stable; re-running would re-create sessions
  }, [flowId, router]);

  useEffect(() => {
    void initSession();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- initSession is stable enough for mount-only; re-running would re-create sessions
  }, [flowId]);

  async function refreshGapAnalysis() {
    const jobId = flowState?.job_id;
    if (!jobId) return;
    try {
      const r = await fetch(`${API_BASE}/api/job/${jobId}/gaps`);
      if (r.ok) setGapAnalysis((await r.json()) as GapAnalysisData);
    } catch {
      // best-effort: the count keeps the last row it read
    }
  }

  async function refreshProfileCompleteness() {
    try {
      const r = await fetch(`${API_BASE}/api/profile/health`);
      if (!r.ok) return;
      const body = (await r.json()) as { completeness?: { score?: unknown } };
      const score = body?.completeness?.score;
      if (typeof score === "number") setProfileCompleteness(score);
    } catch {
      // best-effort: the turn's score stays
    }
  }

  // Fallback only: if the session response didn't supply a current_gap_id
  // (e.g. a degenerate/legacy session), default to the first cluster once gap
  // analysis loads. The init() effect above sets the real server-supplied
  // value unconditionally once it arrives, so this never overrides it.
  useEffect(() => {
    if (gapAnalysis && gapAnalysis.gap_clusters.length > 0 && !currentClusterId) {
      setCurrentClusterId(gapAnalysis.gap_clusters[0].id);
    }
  }, [gapAnalysis, currentClusterId]);

  useEffect(() => {
    if (walkedTopicIds !== null || !gapAnalysis || !sessionId) return;
    setWalkedTopicIds(
      requirementTopics(gapAnalysis.gap_clusters)
        .filter((c) => c.id === currentClusterId || resolvedClusterIds.has(c.id) || clusterView(c).askable)
        .map((c) => c.id),
    );
  }, [walkedTopicIds, gapAnalysis, sessionId, currentClusterId, resolvedClusterIds]);

  // The next question starts at the top of the page, with what became of the last
  // answer above it. Scrolling to the end hid the question's first line on a phone.
  // Two boxes scroll here (the shell's <main>, the left column on a wide screen).
  useEffect(() => {
    if (messages.length <= 1) return;
    for (let el = headerRef.current?.parentElement; el; el = el.parentElement) {
      if (el.scrollTop > 0) el.scrollTo({ top: 0, behavior: "smooth" });
    }
  }, [messages]);

  async function sendAnswer(messageOverride?: string, closed?: ClosedAnswer) {
    const userMsg = closed ? "" : (messageOverride ?? answer).trim();
    if (!sessionId || (!userMsg && !closed) || sending) return;

    setAnswer("");
    setError("");
    setRetryMessage(null);
    setShowDoneConfirm(false);
    setSending(true);
    setPendingConflicts([]);
    setPendingConfirmations([]);
    setLastReceipt(null);
    setLastSavedTo(null);
    // #856 — the chip rides this one turn only; it is off again after each send.
    const sendNoFigure = noFigureOn && noFigureAllowed;
    setNoFigureOn(false);
    setLastNoFigure(null);
    setLastClosedNo(null);
    setMessages((prev) => [
      ...prev,
      { role: "user", content: closed ? t(closed === "skip" ? "skippedInHistory" : "doesNotApply") : userMsg },
    ]);

    try {
      const res = await fetch(`${API_BASE}/api/session/${sessionId}/message`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          closed
            ? {
                closed_answer: closed,
                // The question this click answers: a second click cannot answer the next one.
                question: messages.filter((m) => m.role === "assistant").at(-1)?.content,
              }
            : sendNoFigure
              ? { message: userMsg, no_figure: true }
              : { message: userMsg },
        ),
      });
      if (!res.ok) {
        const info = await parseApiError(res);
        throw new TurnError(translateError(info, tErrors), info.code);
      }
      const data: MessageResponse = await res.json();

      if (sendNoFigure && data.no_figure_recorded) {
        const nf = data.no_figure_recorded;
        setLastNoFigure(nf);
        setMessages((prev) =>
          prev.map((m, i) => (i === prev.length - 1 && m.role === "user" ? { ...m, noFigure: nf } : m)),
        );
      }
      setNoFigureAllowed(!data.complete && data.no_figure_allowed === true);
      setClosedAnswers(data.complete ? [] : data.closed_answers ?? []);
      if (closed === "skip") setSkippedOne(true);
      setClosedRequirements(data.closed_no_requirements ?? {});
      // RULING F-3 — a no in the person's own words closed these requirements.
      if (data.closed_no_open?.length) setLastClosedNo(data.closed_no_open);
      const noted = data.closed_answer_recorded?.concepts ?? [];
      setNoWasClicked(noted.length > 0);
      if (noted.length > 0) {
        setLastClosedNo(noted);
        setMessages((prev) =>
          prev.map((m, i) =>
            i === prev.length - 1 && m.role === "user"
              ? { ...m, content: t("doesNotApplyInHistory", { concepts: noted.join(", ") }) }
              : m,
          ),
        );
      }

      if (data.no_write_receipt) {
        const reason = data.no_write_receipt;
        setLastReceipt({ answer: userMsg, reason });
        setMessages((prev) =>
          prev.map((m, i) => (i === prev.length - 1 && m.role === "user" ? { ...m, receipt: reason } : m)),
        );
      }

      if (data.saved_to?.length) {
        const savedTo = data.saved_to;
        setLastSavedTo(savedTo);
        setMessages((prev) =>
          prev.map((m, i) => (i === prev.length - 1 && m.role === "user" ? { ...m, savedTo } : m)),
        );
      }

      if (data.complete) {
        // R2-10: the completion recompute moved the ledger — re-read the row
        // so the completion screen shows the SAME open count as the gaps page.
        void refreshGapAnalysis();
        void refreshProfileCompleteness();
        setCompletion({
          reason: data.reason ?? "gaps_resolved",
          questions_asked: data.questions_asked ?? questionsAsked,
          gaps_resolved: data.gaps_resolved ?? 0,
          completeness_score: data.completeness_score ?? null,
        });
      } else {
        const nextQ = data.question ?? "";
        setMessages((prev) => [...prev, { role: "assistant", content: nextQ, position: data.position ?? null }]);
        // #787 L7 (V): the server counts gap questions only and sends the
        // count on every turn — a confirmation / skill-merge turn does not
        // move it. Count client-side only against an older server.
        setQuestionsAsked((q) => data.questions_asked ?? q + 1);

        // Detect cultural sensitivity hint (category B) from question tone
        const lowerQ = nextQ.toLowerCase();
        setIsCategoryB(lowerQ.includes("confirm") || lowerQ.includes("likely") || lowerQ.includes("based on your background"));

        if (data.pending_conflicts?.length) {
          setPendingConflicts(data.pending_conflicts);
        }

        if (data.pending_confirmations?.length) {
          setPendingConfirmations(data.pending_confirmations);
        }

        // Update choices
        setChoices(data.choices ?? null);
        setChoiceAsks(data.choice_asks ?? null);
        setChoiceUnmentioned(data.choice_unmentioned ?? null);

        // #789 (ruling F1-2) — a turn updates the ledger rows in place; re-read
        // the row so the one open-requirement count moves with the answers.
        void refreshGapAnalysis();

        // Advance cluster tracker (issue #241 item 1) — driven by the server's
        // own current_gap_id / addressed_gap_ids, never by re-deriving progress
        // from gaps_remaining via array-index arithmetic (that conflated
        // fine-grained gap counts with coarse cluster indices: a follow-up
        // question on the SAME gap was marking it ✓, and skipped/gate/conflict
        // entries desynced the count from the cluster array). A turn that
        // stays on the current gap (follow-up) reports the same current_gap_id
        // and an unchanged addressed_gap_ids — so the tracker correctly leaves
        // that cluster un-resolved instead of guessing it moved on.
        if (data.addressed_gap_ids?.length) {
          setResolvedClusterIds((prev) => {
            const next = new Set(prev);
            for (const id of data.addressed_gap_ids ?? []) next.add(id);
            return next;
          });
        }
        if (data.current_gap_id) {
          setCurrentClusterId(data.current_gap_id);
        }

      }
    } catch (e: unknown) {
      // #256 — the backend confirmed a failed turn never partially commits
      // (single commit per turn, #179/#245 pattern — see the interview
      // service's resumability tests), so the exact same message is always
      // safe to resend as-is. Drop the optimistic user bubble the retry will
      // re-add, rather than leaving a duplicate once it succeeds.
      setMessages((prev) => (prev.at(-1)?.role === "user" ? prev.slice(0, -1) : prev));
      if (e instanceof TurnError && e.code === NO_FIGURE_NOT_OFFERED) setNoFigureAllowed(false);
      if (e instanceof TurnError && (e.code === ANSWER_NOT_SAVED || e.code === ANSWER_IS_OPENING)) {
        // R2-13 (P-1) — "not saved" is not "changed nothing": the answer goes
        // back into the composer, word for word, and the candidate sends it
        // again (no follow-up was asked; the question on screen still stands).
        // An edit the candidate typed meanwhile is never overwritten.
        setAnswer((current) => (current.trim() ? current : userMsg));
        setRetryMessage(null);
        textareaRef.current?.focus();
      } else if (!closed) {
        // A closed answer needs no retry button: its own button is still there.
        setRetryMessage(userMsg);
      }
      setError(e instanceof Error ? e.message : tErrors("failedToStart"));
    } finally {
      setSending(false);
    }
  }

  async function advanceToCV() {
    setAdvancingToCV(true);
    // Sorbet WP-Q10: the ticks are the answer — stored before the CV page opens,
    // so the generation it starts reads them. A failed save stops here.
    let receipt = false;
    const jobId = flowState?.job_id;
    if (jobId && hasOpenTerms(postingTerms)) {
      try {
        const answered = await answerPostingTerms(jobId, tickedTerms);
        receipt = answered.confirmed.length > 0;
        setPostingTermsError(null);
      } catch {
        setPostingTermsError(t("postingTerms.saveFailed"));
        setAdvancingToCV(false);
        return;
      }
    }
    try {
      await fetch(`${API_BASE}/api/flow/${flowId}/advance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ step: "cv_generation" }),
      });
    } catch {
      // best-effort
    }
    router.push(receipt ? `/flow/${flowId}/cv?postingTerms=added` : `/flow/${flowId}/cv`);
  }

  // Sorbet WP-Q10 — read the list once the interview is complete.
  const completionJobId = completion ? flowState?.job_id : undefined;
  useEffect(() => {
    if (!completionJobId) return;
    let cancelled = false;
    // DH item 5: the allowance before the tick list — a refused application opens
    // its dialog here and the list is not put to the person.
    void termsBeforeGeneration(completionJobId).then((state) => {
      if (!cancelled) setPostingTerms(state === "refused" ? null : state);
    });
    return () => {
      cancelled = true;
    };
  }, [completionJobId]);

  // #789 (ruling F1-2) — ONE count, the same helper the gaps page reads: the
  // row's open requirements (the ledger, re-read after every turn).
  const openCount = requirementCounts(gapAnalysis).open;
  const openRequirementNames = openRequirementConcepts(gapAnalysis);
  const currentClusterLabel =
    (currentClusterId && gapAnalysis?.gap_clusters.find((c) => c.id === currentClusterId)?.label) || null;
  const topicNumber = currentClusterId ? (walkedTopicIds?.indexOf(currentClusterId) ?? -1) + 1 : 0;
  // Progress by topic, not by the hard question ceiling ("1 of up to 18"):
  // the share of the page's topics this session has moved past.
  // R2-10 (lead G hunk): a cluster of posting terms only is not a topic.
  const topicClusters = requirementTopics(gapAnalysis?.gap_clusters);
  const totalTopics = topicClusters.length;
  const progressPct =
    totalTopics > 0
      ? Math.min(Math.round((resolvedClusterIds.size / totalTopics) * 100), 100)
      : Math.min(Math.round((questionsAsked / Math.max(estimatedQuestions, 1)) * 100), 100);

  // -------------------------------------------------------------------------
  // Loading
  // -------------------------------------------------------------------------

  if (loading) {
    return (
      <div data-testid="interview-loading" className="flex items-center justify-center min-h-[60vh]">
        <div className="text-center">
          <div className="animate-spin h-8 w-8 border-4 border-teal border-t-transparent rounded-full mx-auto mb-4" />
          <p className="text-sm text-gray-500 font-body">{t("loading")}</p>
        </div>
      </div>
    );
  }

  // -------------------------------------------------------------------------
  // Session-start failure (#256) — a provider outage on the very first LLM
  // call (session creation) used to leave sessionId permanently null: the
  // interview screen below rendered anyway with only an error banner, and
  // sendAnswer() silently no-ops on a null sessionId — no error, no recovery
  // affordance, wedged until a manual reload (the pinned run-4 vector 3).
  // ------------------------------------------------------------------------
  if (!sessionId && error) {
    return (
      <div
        data-testid="interview-start-failed"
        className="flex items-center justify-center min-h-[60vh] px-4"
      >
        <div className="text-center max-w-sm">
          <div className="inline-flex items-center justify-center w-12 h-12 rounded-full bg-critical/10 mb-4">
            <svg className="w-6 h-6 text-critical" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v3.75m9-.75a9 9 0 11-18 0 9 9 0 0118 0zm-9 3.75h.008v.008H12v-.008z" />
            </svg>
          </div>
          <p className="font-heading text-lg font-semibold text-neutral-dark mb-2">
            {tErrors("failedToStart")}
          </p>
          <p className="text-sm text-gray-500 font-body mb-6">{error}</p>
          <Button data-testid="retry-session-button" onClick={() => void initSession()}>
            {tCommon("retry")}
          </Button>
        </div>
      </div>
    );
  }

  // -------------------------------------------------------------------------
  // 783:195 — the finished interview's summary, reopened after the flow moved on
  // -------------------------------------------------------------------------

  if (reopenedSessionId) {
    return (
      <div data-testid="reopened-summary-screen" className="max-w-2xl mx-auto animate-fade-in">
        <Card className="p-8">
          <h2 className="font-heading text-2xl font-bold text-neutral-dark mb-2 text-center">
            {t("reopenedSummaryTitle")}
          </h2>
          <p className="text-sm text-gray-500 font-body mb-6 text-center">
            {t("reopenedSummaryLead")}
          </p>
          {lastClosedNo && (
            <ClosedNoReceipt
              sessionId={reopenedSessionId}
              concepts={lastClosedNo}
              requirements={closedRequirements}
              onTakenBack={() => setTakenBackCount((n) => n + 1)}
            />
          )}
          <div className="mb-8" data-testid="interview-summary-section">
            <DecisionTrailReview
              key={takenBackCount}
              mode="interview"
              sessionId={reopenedSessionId}
              onFix={() => router.push("/profile")}
            />
          </div>
          <div className="flex flex-col sm:flex-row gap-3 justify-center">
            <Button
              data-testid="back-to-cv-button"
              size="lg"
              onClick={() => router.push(`/flow/${flowId}/cv`)}
              className="min-w-[220px]"
            >
              {t("backToCV")}
            </Button>
            <Link
              href="/profile"
              data-testid="view-profile-link"
              className="inline-flex items-center justify-center text-sm text-teal underline hover:no-underline px-4 py-2"
            >
              {t("viewProfile")}
            </Link>
          </div>
        </Card>
      </div>
    );
  }

  // -------------------------------------------------------------------------
  // Completion screen (19.2)
  // -------------------------------------------------------------------------

  if (completion) {
    return (
      <div data-testid="completion-screen" className="max-w-2xl mx-auto animate-fade-in">
        <Card className="p-8 text-center">
          {/* #763 — the final answer's receipt must survive the completion
              screen, or the last turn reads as "nothing changed". */}
          {lastSavedTo && (
            <div className="text-left">
              <SavedToLine positions={lastSavedTo} live className="mb-3 px-1" />
            </div>
          )}
          {lastClosedNo && sessionId && (
            <div className="text-left">
              <ClosedNoReceipt
                sessionId={sessionId}
                concepts={lastClosedNo}
                requirements={closedRequirements}
                onTakenBack={(whole) => {
                  // RULING F-2 — everything below tells what is recorded now.
                  setTakenBackCount((n) => n + 1);
                  setSkippedOne(true);
                  if (whole && noWasClicked) {
                    setCompletion((c) => c && { ...c, questions_asked: Math.max(0, c.questions_asked - 1) });
                  }
                  void refreshGapAnalysis();
                  void refreshProfileCompleteness();
                }}
              />
            </div>
          )}
          {lastReceipt && (
            <div className="text-left">
              <NoWriteReceipt answer={lastReceipt.answer} reason={lastReceipt.reason} />
            </div>
          )}
          <div className="mb-6">
            <div className="inline-flex items-center justify-center w-16 h-16 rounded-full bg-success/10 mb-4">
              {completion.reason === "gaps_resolved" ? (
                <svg className="w-8 h-8 text-success" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M5 13l4 4L19 7" />
                </svg>
              ) : (
                <svg className="w-8 h-8 text-primary" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12l2 2 4-4m6 2a9 9 0 11-18 0 9 9 0 0118 0z" />
                </svg>
              )}
            </div>
            <h2 className="font-heading text-2xl font-bold text-neutral-dark mb-2">
              {getReasonLabel(completion.reason, t, openCount, skippedOne)}
            </h2>
            <p className="text-sm text-gray-500 font-body">
              {completion.reason === "gaps_resolved"
                ? openCount > 0
                  ? t("completionOpenRequirements", { count: openCount })
                  : t("completionGapsResolved")
                : t("completionOther")}
            </p>
            {/* 787:207 — "1 requirement still open" names it. The same rows the
                count counts (`openRequirementConcepts`). */}
            {openCount > 0 && openRequirementNames.length > 0 && (
              <p data-testid="completion-open-names" className="mt-2 text-sm text-on-surface">
                {t("completionOpenNames", {
                  names: openRequirementNames.slice(0, OPEN_NAMES_SHOWN).join(", "),
                  more: Math.max(0, openRequirementNames.length - OPEN_NAMES_SHOWN),
                })}
              </p>
            )}
          </div>

          {/* Stats row */}
          <div className="flex justify-center gap-8 mb-8">
            <div className="text-center">
              <p className="text-3xl font-bold font-heading text-primary">{completion.questions_asked}</p>
              <p className="text-xs text-gray-500 font-body mt-1">{t("questionsAnswered")}</p>
            </div>
            {/* R2-10 (lead G hunk): the one open count (F1-2), never the
                number of topics walked ("7 Geschlossene Lücken" next to 5
                open requirements in round 2). */}
            <div className="text-center" data-testid="completion-open-count">
              <p className={cn("text-3xl font-bold font-heading", openCount > 0 ? "text-primary" : "text-success")}>
                {openCount}
              </p>
              <p className="text-xs text-gray-500 font-body mt-1">{t("openRequirementsStat", { count: openCount })}</p>
            </div>
          </div>

          {/* Animated gauge */}
          {(profileCompleteness ?? completion.completeness_score) !== null && (
            <div className="flex justify-center mb-8">
              <ScoreGauge
                score={(profileCompleteness ?? completion.completeness_score) as number}
                label={t("profileCompleteness")}
                testId="completeness-gauge"
              />
            </div>
          )}

          {/* What we added from your answers — before generation (ADR-040, US148 / JF-M-5.2) */}
          <div className="mb-8" data-testid="interview-summary-section">
            <DecisionTrailReview
              key={takenBackCount}
              mode="interview"
              sessionId={sessionId}
              onFix={() => router.push("/profile")}
            />
          </div>

          {/* Sorbet WP-Q10 (ruling Q7-2): between the summary and the CV button,
              only when the posting uses terms the person never used. */}
          {hasOpenTerms(postingTerms) && (
            <div className="mb-8">
              <PostingTermsCard
                terms={postingTerms.terms}
                selected={tickedTerms}
                onChange={setTickedTerms}
                language={postingTerms.language}
                error={postingTermsError}
                disabled={advancingToCV}
              />
            </div>
          )}

          {/* CTAs */}
          <div className="flex flex-col sm:flex-row gap-3 justify-center">
            <Button
              data-testid="generate-cv-button"
              size="lg"
              onClick={() => void advanceToCV()}
              disabled={advancingToCV}
              className="min-w-[220px]"
            >
              {advancingToCV ? t("advancingToCV") : t("generateCV")}
            </Button>
            <Link
              href="/profile"
              data-testid="view-profile-link"
              className="inline-flex items-center justify-center text-sm text-teal underline hover:no-underline px-4 py-2"
            >
              {t("viewProfile")}
            </Link>
          </div>
        </Card>
      </div>
    );
  }

  // -------------------------------------------------------------------------
  // Interview screen (19.1) — one column (#890)
  // -------------------------------------------------------------------------

  const currentAssistant = messages.filter((m) => m.role === "assistant").at(-1);
  const currentQuestion = currentAssistant?.content ?? "";
  const currentPosition = currentAssistant?.position ?? null;
  const exchangeCount = messages.length - 1;

  const doneButton = (
    <button
      data-testid="done-button"
      className="inline-flex min-h-[44px] items-center whitespace-nowrap text-[13px] font-medium text-teal underline underline-offset-[3px] hover:text-primary disabled:cursor-not-allowed disabled:opacity-40"
      onClick={() => setShowDoneConfirm(true)}
      disabled={sending}
      type="button"
    >
      {t("iAmDone")}
    </button>
  );

  return (
    <div data-testid="interview-page" className="mx-auto w-full max-w-[760px] md:px-6">
      {actionSlot ? createPortal(doneButton, actionSlot) : <div className="flex justify-end">{doneButton}</div>}
          {/* Resume banner (19.5) */}
          {showResumeBanner && (
            <div data-testid="resume-banner" className="mb-4 flex items-center justify-between px-4 py-3 rounded-lg bg-teal/10 border border-teal/30">
              <div className="flex items-center gap-2">
                <svg className="w-4 h-4 text-teal shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 16h-1v-4h-1m1-4h.01M12 2a10 10 0 100 20A10 10 0 0012 2z" />
                </svg>
                <p className="text-sm text-teal font-medium">{t("resumeBanner")}</p>
              </div>
              <button
                onClick={() => setShowResumeBanner(false)}
                className="text-teal hover:text-teal/70 text-lg leading-none"
                aria-label={tCommon("close")}
              >
                {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                <span aria-hidden="true">×</span>
              </button>
            </div>
          )}

          {/* Header — #789: one number (open requirements, ruling F1-2) and
              the topic being asked, instead of "Frage 1 von bis zu 18" and a
              fourth gap count. */}
          <div ref={headerRef} className="mb-4" data-testid="interview-header">
            <div className="mb-2 flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
              <p className="text-[13px] text-on-surface-variant font-body min-w-0">
                {/* 787:215 — a profile check (a confirmation) is not gap elicitation:
                    `questions_asked` does not move for it (RULING 787:L7), so it
                    gets its own label instead of repeating "Frage N". */}
                <span data-testid="interview-question-number" className="font-bold text-on-surface">
                  {pendingConfirmations.length > 0
                    ? t("confirmationLabel")
                    : t("questionNumber", { current: questionsAsked })}
                </span>
                {currentClusterLabel && (
                  <>
                    {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                    <span aria-hidden="true">{" · "}</span>
                    <span data-testid="interview-current-topic">
                      {topicNumber > 0
                        ? t("currentTopicOf", {
                            current: topicNumber,
                            total: walkedTopicIds?.length ?? 0,
                            label: currentClusterLabel,
                          })
                        : t("currentTopic", { label: currentClusterLabel })}
                    </span>
                  </>
                )}
              </p>
              {gapAnalysis && (
                <p data-testid="interview-open-count" className="shrink-0 text-[13px] text-on-surface-variant font-body">
                  {t("openRequirements", { count: openCount })}
                </p>
              )}
            </div>
            <ProgressLinear value={progressPct} className="h-1.5" />
          </div>

          {/* The key closes the details with the first answer: the next question is the point then. */}
          <StartNotice key={messages.length > 1 ? "later" : "first"} compact={resumed || messages.length > 1} />

          {/* #763 — what became of the last answer, before the next question. */}
          {lastNoFigure && (
            <NoFigureReceiptLine receipt={lastNoFigure} live className="mb-3 px-1" />
          )}
          {lastSavedTo && <SavedToLine positions={lastSavedTo} live className="mb-3 px-1" />}
          {lastClosedNo && sessionId && (
            <ClosedNoReceipt
              sessionId={sessionId}
              concepts={lastClosedNo}
              requirements={closedRequirements}
              busy={sending}
              onTakenBack={() => void refreshGapAnalysis()}
            />
          )}
          {lastReceipt && <NoWriteReceipt answer={lastReceipt.answer} reason={lastReceipt.reason} />}

          {/* Question card */}
          <Card data-testid="question-card" className="mb-4 border border-outline-variant p-4 shadow-none md:p-6">
            {/* Cultural sensitivity badge (19.8) */}
            {isCategoryB && (
              <div data-testid="cultural-sensitivity-badge" className="flex items-center gap-2 mb-3 px-3 py-2 rounded-md bg-teal/10 border border-teal/20">
                <svg className="w-4 h-4 text-teal shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M13 16h-1v-4h-1m1-4h.01M12 2a10 10 0 100 20A10 10 0 0012 2z" />
                </svg>
                <p className="text-xs text-teal font-medium">
                  {t("categoryBBadge")}
                </p>
              </div>
            )}

            {/* TF-9 — the position the question is about, set by code, above it. */}
            {currentPosition && <PositionLine position={currentPosition} className="mb-2" />}
            <p data-testid="interview-question" className="font-heading text-lg font-semibold text-neutral-dark leading-relaxed">
              {currentQuestion}
            </p>

            {/* Conflict card (19.7) */}
            {pendingConflicts.map((conflict) => (
              <ConflictCard
                key={conflict.conflict_id}
                conflict={conflict}
                onResolved={() => setPendingConflicts((prev) => prev.filter((c) => c.conflict_id !== conflict.conflict_id))}
              />
            ))}

            {/* Reconciliation confirmation (US185) — ask, never guess identity */}
            {pendingConfirmations.length > 0 && (
              <ConfirmationCard
                confirmation={pendingConfirmations[0]}
                disabled={sending}
                onChoose={(option) => void sendAnswer(option)}
              />
            )}

          {/* Error (#256) — a failed turn's translated message, plus a Retry
              affordance that re-sends the exact same answer (the backend
              guarantees a failed turn never partially commits, so this is
              always safe — see the interview service's resumability tests). */}
          {error && (
            <div
              data-testid="turn-error"
              role="alert"
              className="mb-3 px-3 py-2 rounded-lg bg-critical/10 border border-critical/20 flex items-center justify-between gap-3"
            >
              <p className="text-sm text-critical">{error}</p>
              {retryMessage && (
                <Button
                  data-testid="retry-answer-button"
                  size="sm"
                  variant="outline"
                  disabled={sending}
                  onClick={() => void sendAnswer(retryMessage)}
                  className="shrink-0"
                >
                  {tCommon("retry")}
                </Button>
              )}
            </div>
          )}

          {/* Done-signal confirmation (19.6) */}
          {showDoneConfirm && (
            <div data-testid="done-confirm" className="mb-3 px-4 py-3 rounded-lg bg-amber/10 border border-amber/30">
              <p className="text-sm font-medium text-neutral-dark mb-2">
                {openCount > 0
                  ? t("openRequirementsConfirm", { count: openCount })
                  : t("endConfirm")}
              </p>
              <div className="flex gap-2">
                <Button size="sm" variant="outline" onClick={() => (answer.trim() ? setEndAsked(true) : void sendAnswer("done"))}
                >
                  {t("endInterview")}
                </Button>
                <Button size="sm" variant="secondary" onClick={() => setShowDoneConfirm(false)}>
                  {t("continue")}
                </Button>
              </div>
            </div>
          )}

          {/* Choice cards — shown when backend provides choices and session is active.
              Suppressed while a confirmation is pending (its options render in the card). */}
          {choices && choices.length > 0 && !completion && pendingConfirmations.length === 0 && (
            <div className="mt-4 space-y-2">
              <ChoiceLeadIn namespace="interview" asks={choiceAsks} unmentioned={choiceUnmentioned} />
              {choices.map((choice, i) => (
                <button
                  key={choice}
                  type="button"
                  className={cn(
                    "w-full text-left rounded-lg border px-4 py-3 text-sm transition-colors",
                    answer === choice
                      ? "border-teal bg-teal/5 font-medium text-neutral-dark"
                      : "border-gray-200 bg-white text-gray-700 hover:border-teal/50 hover:bg-gray-50",
                  )}
                  onClick={() => {
                    setAnswer(choice);
                    // WP-Q4 (g) — a bridge idea is an opening ending in a colon:
                    // put the caret after it so the candidate writes on.
                    if (choice.trimEnd().endsWith(":")) {
                      requestAnimationFrame(() => {
                        const el = textareaRef.current;
                        if (!el) return;
                        el.focus();
                        el.setSelectionRange(el.value.length, el.value.length);
                      });
                    }
                  }}
                >
                  {choiceButtonLabel(choices, choiceAsks, i)}
                </button>
              ))}
            </div>
          )}

          {/* Input area */}
          <div className="mt-4">
            <label htmlFor="interview-answer" className="mb-1.5 block text-[13px] font-semibold text-on-surface">
              {t("answerLabel")}
            </label>
            <textarea
              id="interview-answer"
              data-testid="answer-textarea"
              ref={textareaRef}
              aria-describedby="interview-answer-keys"
              className={cn(
                "block w-full resize-y rounded-xl border border-gray-400 bg-white px-3.5 py-2.5 font-body text-sm leading-normal text-on-surface placeholder-gray-500",
                "focus:outline-none focus:ring-2 focus:ring-primary/30 focus:border-primary",
                "disabled:opacity-50 disabled:cursor-not-allowed transition-colors",
              )}
              placeholder={t("answerPlaceholder")}
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendAnswer();
                }
              }}
              disabled={sending}
              rows={3}
            />
            <p id="interview-answer-keys" className="mt-1 text-xs text-on-surface-variant">
              {t("answerKeys")}
            </p>
            {noFigureAllowed && (
              <div className="mt-3 flex">
                <NoFigureChip pressed={noFigureOn} onToggle={() => setNoFigureOn((v) => !v)} disabled={sending} />
              </div>
            )}
            <div className="mt-3 flex flex-col gap-x-5 gap-y-2 sm:flex-row sm:flex-wrap sm:items-center">
              <Button
                data-testid="send-button"
                size="lg"
                className="h-12 w-full px-6 text-sm sm:w-auto"
                onClick={() => void sendAnswer()}
                disabled={!answer.trim() || sending}
              >
                {t("sendAnswer")}
              </Button>
              {sending && (
                <div className="h-4 w-4 animate-spin rounded-full border-2 border-primary border-t-transparent" />
              )}
              <ClosedAnswerButtons
                offered={closedAnswers}
                disabled={sending || answer.trim().length > 0}
                onAnswer={(closed) => void sendAnswer(undefined, closed)}
              />
            </div>
          </div>
          {sending && turnElapsed >= SLOW_TURN_AFTER_SECONDS && (
            <p
              data-testid="turn-slow"
              role="status"
              className="mt-2 px-1 text-xs text-on-surface-variant"
            >
              {t("turnSlow", { seconds: turnElapsed })}
            </p>
          )}
          </Card>

          {/* Message history (collapsed, scrollable) */}
          {messages.length > 2 && (
            <details className="mb-4">
              <summary className="cursor-pointer text-xs text-teal hover:underline mb-2">
                {t("viewHistory", { count: exchangeCount })}
              </summary>
              <div className="max-h-48 overflow-y-auto space-y-2 px-1 py-2">
                {messages.slice(0, -1).map((msg, i) => (
                  <div key={i}>
                    {msg.role === "assistant" && msg.position && (
                      <PositionLine position={msg.position} className="mb-1 max-w-[85%]" />
                    )}
                    <div
                      className={cn(
                        "max-w-[85%] rounded-xl px-3 py-2 text-sm",
                        msg.role === "user"
                          ? "ml-auto bg-primary text-white rounded-br-sm"
                          : "bg-gray-100 text-neutral-dark rounded-bl-sm",
                      )}
                    >
                      {msg.content}
                    </div>
                    {msg.role === "user" && msg.noFigure && (
                      <NoFigureReceiptLine receipt={msg.noFigure} className="ml-auto mt-1 max-w-[85%] text-right" />
                    )}
                    {msg.role === "user" && msg.savedTo && (
                      <SavedToLine positions={msg.savedTo} className="ml-auto mt-1 max-w-[85%] justify-end text-right" />
                    )}
                    {msg.role === "user" && msg.receipt && (
                      <NoWriteReceiptLine
                        reason={msg.receipt}
                        className="ml-auto mt-1 max-w-[85%] justify-end text-right"
                      />
                    )}
                  </div>
                ))}
              </div>
            </details>
          )}

      <UnsavedEditDialog
        open={pendingNav !== null || endAsked}
        sectionLabel={null}
        title={t("unsavedAnswerTitle")}
        body={t(endAsked ? "unsavedAnswerEndBody" : "unsavedAnswerBody")}
        onStay={() => {
          if (pendingNav?.kind === "back") draftGuard.rearmBack();
          setPendingNav(null);
          if (endAsked) setShowDoneConfirm(false);
          setEndAsked(false);
          requestAnimationFrame(() => textareaRef.current?.focus());
        }}
        onDiscard={() => {
          const nav = pendingNav;
          setPendingNav(null);
          setEndAsked(false);
          if (!nav) {
            if (endAsked) void sendAnswer("done");
            return;
          }
          draftGuard.release();
          if (nav.kind === "href") router.push(nav.href);
          // The guard entry is already popped; one more step leaves the page.
          else window.history.back();
        }}
      />
    </div>
  );
}
