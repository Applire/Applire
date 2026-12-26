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

// US165 (E033 / ADR-041) — the standalone profile-review interview surface.
// Launched from the Health panel's "Resolve" action: walks the user's open
// Tier-2 conflicts and resolves each through the ADR-013 merge. Drives the real
// session engine (no JD).
//
// Hazelnut build 5 (UAT-1, U-2…U-5; ADR-099 cl. 11): the walk STARTS on the
// issue the user clicked (`issue_id`), a conflict renders as a card with its
// closed answer set (`ConflictCard`) and every chip sends a STRUCTURED outcome —
// never its label through the free-text matcher (build 4's "Beide behalten"
// sent a sentence the matcher read as keep-existing). A typed answer is
// interpreted by the backend into an outcome, a corrected value or ONE
// follow-up; after that follow-up only the outcome buttons remain — the same
// question never comes back verbatim.
//
// UAT 2026-11-06: the thread holds the CURRENT item only. A card was never
// kept in it but the answers to it were, so they read as answers to the last
// plain question still on screen; once an item is answered the thread is
// cleared and a notice names what was saved.

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  type HealthIssue,
  type NotAppliedGroup,
  type Translator,
  describeConflictIssue,
  groupNotAppliedItems,
} from "@/components/profile/HealthPanel";
import { ConflictCard } from "@/components/profile/ConflictCard";
import { LanguageLevelQuestion } from "@/components/profile/LanguageLevelQuestion";
import { OtherFactsCard } from "@/components/profile/OtherFactsCard";
import { SavedNamesCard } from "@/components/profile/SavedNamesCard";
import {
  type CommitOutcome,
  type ConflictOutcome,
  type CurrentConflict,
  type MergeChoice,
  type MergeStep,
  type ReviewItem,
  type ReviewReply,
  type ReviewTurn,
  type SavedNames,
  ReviewApiError,
  answerOtherFacts,
  answerWithOutcome,
  answerWithText,
  interpretedOutcome,
  mergeStepOf,
  requestMergeProposal,
  startReview,
  swapNameLanguages,
} from "@/lib/profile-review";
import { undoLastMerge } from "@/lib/profile-merge";
import { PositionLine, SavedToLine, type QuestionPosition } from "@/components/interview/PositionLine";

interface Message {
  role: "assistant" | "user";
  content: string;
  // TF-9 — a question's position (assistant) / where the answer was saved (user).
  position?: QuestionPosition | null;
  savedTo?: QuestionPosition[] | null;
}

/** ADR-110 — a saved "same in two languages": the walk waits on its receipt. */
interface HeldNames {
  names: SavedNames;
  /** The profile's `updated_at` after the last write — what an undo is bound to. */
  basis: string | null;
  conflictId: string | null;
  /** The server's next turn, shown once the person goes on. */
  next: ReviewReply;
}

interface Notice {
  tone: "ok" | "warn";
  text: string;
  /** A confirmed merge can be undone from the notice (one undo, ADR-099 cl. 11):
   *  the profile's `updated_at` right after the merge — the undo's basis (ADV-8). */
  undo?: string;
}

/**
 * #705 — the full not-retained receipt, grouped by section. A standalone
 * component (rather than an inline `.map()` in `ProfileReviewDrawer`'s own
 * render) because the React Compiler could not preserve `submit`'s existing
 * manual memoization (`[sessionId]`) once that `.map()` was inlined —
 * isolating it here keeps `ProfileReviewDrawer`'s own body analysis
 * unaffected (`react-hooks/preserve-manual-memoization` was clean before and
 * after this extraction).
 */
function NotAppliedGroupsList({
  groups,
  t,
  tHealth,
  onSectionAction,
}: {
  groups: NotAppliedGroup[];
  t: Translator;
  tHealth: Translator;
  onSectionAction?: (section: string, labels: string[]) => void;
}) {
  return (
    <div
      data-testid="profile-review-not-applied-groups"
      className="w-full max-h-[320px] overflow-y-auto flex flex-col gap-3 text-left"
    >
      {groups.map((group) => (
        <div
          key={group.section ?? "none"}
          data-testid="not-applied-group"
          className="rounded-lg border border-outline-variant bg-white p-3"
        >
          <p className="text-sm font-semibold text-neutral-dark">
            {tHealth("notAppliedGroupHeading", {
              section: group.sectionLabel,
              count: group.labels.length,
            })}
          </p>
          <p className="text-xs text-on-surface-variant mt-1">{group.labels.join(", ")}</p>
          <p className="text-xs text-on-surface-variant mt-1 italic">{group.reasonText}</p>
          {group.section && onSectionAction && (
            <Button
              size="sm"
              variant="outline"
              className="mt-2"
              data-testid="profile-review-section-action"
              onClick={() => onSectionAction(group.section!, group.labels)}
            >
              {t("goToSection", { section: group.sectionLabel })}
            </Button>
          )}
        </div>
      ))}
    </div>
  );
}

export interface ProfileReviewDrawerProps {
  open: boolean;
  onClose: () => void;
  // F3b (run3): the health issue the user clicked "Resolve" on. When the
  // conflict-walk has nothing to do (gaps_total 0 — e.g. a merge-loss/accuracy
  // issue), the done state must show THIS issue and an action, not a generic
  // "All done" dead-end. onAction routes to the affected section to fix it.
  issue?: HealthIssue | null;
  onAction?: (issue: HealthIssue) => void;
  // #705 (founder UAT, 2026-09-15) — per-section navigation for a
  // `not_applied` issue carrying the full structured item list
  // (`not_applied_items`): one action per affected section, naming the
  // section and the labels it takes there, instead of `onAction`'s single
  // button landing on "one of the affected sections" chosen at random.
  onSectionAction?: (section: string, labels: string[]) => void;
  // Hazelnut build 7 (WP-V) — the clicked item no longer exists (404
  // `issue_not_found`): the page refreshes the hub so the stale card goes.
  onSettled?: () => void;
  // UX audit round 4 (Emma) — the hub's open review items in hub order. When an
  // answer cannot be applied, "skip" starts the walk on the next one, so the
  // items after a failed one stay reachable.
  reviewIds?: string[];
}

export function ProfileReviewDrawer({
  open,
  onClose,
  issue,
  onAction,
  onSectionAction,
  onSettled,
  reviewIds,
}: ProfileReviewDrawerProps) {
  const t = useTranslations("profileReview");
  // #626 — the same localized composition HealthPanel uses, so a `conflict`
  // issue shown here (the merge-loss/no-conflicts-to-walk state below) never
  // falls back to the backend's raw "section.field: 'x' vs 'y'" summary either.
  const tHealth = useTranslations("health");
  const tProfile = useTranslations("profile");
  const conflictIssue = issue ? describeConflictIssue(issue, tHealth, tProfile) : null;
  // #705 — the full per-item receipt, grouped by section. `[]` for every
  // issue except a `not_applied` one carrying `not_applied_items` (a record
  // from a backend predating #705 falls back to the single summary below).
  const notAppliedGroups =
    issue?.thread === "not_applied" ? groupNotAppliedItems(issue, tHealth, tProfile) : [];
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  // Choices of a NON-conflict question (a parked confirmation's options) —
  // these are still answered in words; a conflict uses `conflict` below.
  const [choices, setChoices] = useState<string[] | null>(null);
  const [conflict, setConflict] = useState<CurrentConflict | null>(null);
  const [reviewItem, setReviewItem] = useState<{ item: ReviewItem; question: string } | null>(null);
  const [held, setHeld] = useState<HeldNames | null>(null);
  const [followUpUsed, setFollowUpUsed] = useState(false);
  // The server refused a typed reply (409 `outcome_required`): only the buttons remain.
  const [outcomeOnly, setOutcomeOnly] = useState(false);
  const [mergeUnavailable, setMergeUnavailable] = useState<Set<string>>(new Set());
  const [notice, setNotice] = useState<Notice | null>(null);
  // TF-6 — the other facts the last typed reply carried (server-held offer);
  // `key` remounts the card for each new offer.
  const [otherFacts, setOtherFacts] = useState<{ key: number; facts: string[] } | null>(null);
  const offerSeq = useRef(0);
  const [progress, setProgress] = useState<{ total: number; remaining: number; first: boolean } | null>(null);
  const [answer, setAnswer] = useState("");
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);
  // The conflict-walk had nothing to do (gaps_total 0). With an `issue` in hand
  // this is the merge-loss/accuracy case → show the issue + action, not all-clear.
  const [noConflicts, setNoConflicts] = useState(false);
  // The clicked item answered 404 `issue_not_found` and nothing else is open:
  // say so in one sentence instead of rendering an empty panel.
  const [settled, setSettled] = useState(false);
  const [error, setError] = useState("");
  const chatEndRef = useRef<HTMLDivElement>(null);
  // The item on screen (`current_gap_id`): a reply naming the same one, or
  // carrying a follow-up, stays in its thread; any other reply moves on.
  const itemIdRef = useRef<string | null>(null);
  // UX audit round 4 — an answer the server could not apply: one localized
  // sentence and one way forward, never the exception text.
  const [applyFailed, setApplyFailed] = useState(false);
  const [currentItemId, setCurrentItemId] = useState<string | null>(null);

  const outcomeLabel = useCallback(
    (o: ConflictOutcome, c: CurrentConflict | null) =>
      o === "keep_both" &&
      c?.shape === "scalar" &&
      ["work_experience", "volunteer_activities"].includes(c.section ?? "")
        ? t("keepBoth")
        : o === "keep_both" && c?.section === "education" && c.field === "degree"
          ? t("keepBothDegree")
          : t(`outcome.${o}`),
    [t],
  );

  // One turn of the walk: the item on screen is the card when the backend names
  // a conflict, otherwise the question bubble + its choices.
  const applyTurn = useCallback((turn: ReviewTurn) => {
    itemIdRef.current = turn.current_gap_id ?? null;
    setCurrentItemId(turn.current_gap_id ?? null);
    setChoices(turn.choices);
    setConflict(turn.current_conflict ?? null);
    setFollowUpUsed(Boolean(turn.follow_up_used));
    setOutcomeOnly(false);
    // ADR-111 — a question with a form of its own is that form, not a chat line.
    const item =
      turn.review_item && turn.question && turn.review_item.option_keys.length === (turn.choices ?? []).length
        ? { item: turn.review_item, question: turn.question }
        : null;
    setReviewItem(item);
    if (!turn.current_conflict && !item && turn.question) {
      setMessages((prev) => [...prev, { role: "assistant", content: turn.question!, position: turn.position ?? null }]);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    setSessionId(null);
    setMessages([]);
    setChoices(null);
    setConflict(null);
    setReviewItem(null);
    setHeld(null);
    setFollowUpUsed(false);
    setOutcomeOnly(false);
    setMergeUnavailable(new Set());
    setNotice(null);
    setOtherFacts(null);
    setProgress(null);
    setAnswer("");
    setDone(false);
    setNoConflicts(false);
    setSettled(false);
    setError("");
    setApplyFailed(false);
    setLoading(true);

    // Hazelnut build 7 (WP-V, 789:255) — a not-applied receipt is not a review
    // item: the session has no question for it (404 issue_not_found). Its drawer
    // is the #705 per-section receipt, shown without starting a session.
    if (issue?.thread === "not_applied") {
      setNoConflicts(true);
      setDone(true);
      setLoading(false);
      return;
    }

    // U-2 — start on the issue the user clicked, not the generic walk.
    // An item closed meanwhile answers 404 issue_not_found → the generic walk.
    let itemGone = false;
    startReview(issue?.id ?? null)
      .catch((e: unknown) => {
        if (issue && e instanceof ReviewApiError && e.status === 404) {
          itemGone = true;
          onSettled?.();
          return startReview(null);
        }
        throw e;
      })
      .then((s) => {
        setSessionId(s.session_id);
        // gaps_total 0 → nothing to review: land straight on the all-clear state.
        if (s.gaps_total === 0) {
          if (itemGone) setSettled(true);
          else setNoConflicts(true);
          setDone(true);
          return;
        }
        setProgress({ total: s.gaps_total, remaining: s.gaps_remaining, first: Boolean(issue) });
        applyTurn({ ...s, question: s.first_question });
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : "Error"))
      .finally(() => setLoading(false));
    // `issue` is read once per opening: the drawer is re-opened per click.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, applyTurn]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView?.({ behavior: "smooth" });
  }, [messages, conflict, notice]);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [open, onClose]);

  const afterReply = useCallback(
    (result: ReviewReply, onScreen: CurrentConflict | null, typed: boolean, userLine: string) => {
      const read = result.interpreted ?? null;
      // TF-9 — the receipt: where the answer to a question about a position was saved.
      const savedTo = result.saved_to?.length ? result.saved_to : null;
      if (savedTo) {
        setMessages((prev) =>
          prev.map((m, i) => (i === prev.length - 1 && m.role === "user" ? { ...m, savedTo } : m)),
        );
      }
      // TF-6 — a resolved dispute (`outcome` set) replaces the offer, exactly
      // as on the server; a follow-up, an already-answered dispute or another
      // kind of question leaves an earlier offer standing.
      if (read?.outcome) {
        const facts = (read?.other_facts ?? []).filter((f) => typeof f === "string" && f.trim());
        offerSeq.current += 1;
        setOtherFacts(facts.length > 0 ? { key: offerSeq.current, facts } : null);
      }
      if (read?.saved_names) {
        setHeld({
          names: read.saved_names,
          basis: result.profile_updated_at ?? null,
          conflictId: onScreen?.conflict_id ?? null,
          next: result,
        });
        setMessages([]);
        setConflict(null);
        setChoices(null);
        return;
      }
      const sameItem =
        Boolean(read?.follow_up) ||
        (result.current_gap_id != null && result.current_gap_id === itemIdRef.current);
      if (read?.already_answered) {
        setNotice({ tone: "warn", text: t("alreadyAnswered") });
      } else if (read?.corrected_value) {
        setNotice({ tone: "ok", text: t("correctedSaved", { value: read.corrected_value }) });
      } else if (read?.follow_up) {
        // On a conflict the card stays and the follow-up is its own bubble; on
        // a plain question `question` already carries follow-up + question.
        if (result.current_conflict || !result.question) {
          setMessages((prev) => [...prev, { role: "assistant", content: read.follow_up! }]);
        }
      } else if (typed && interpretedOutcome(read)) {
        // A TYPED answer is echoed back as the outcome it was read as.
        const o = interpretedOutcome(read)!;
        setNotice({ tone: "ok", text: t("typedUnderstood", { outcome: outcomeLabel(o, onScreen) }) });
      } else if (!sameItem) {
        // The answer leaves the view with its item; a confirmed merge keeps
        // its own notice (with the Undo) set by `sendOutcome`.
        setNotice((prev) => prev ?? { tone: "ok", text: t("answerSaved", { answer: shorten(userLine) }) });
      }
      if (result.complete) {
        setDone(true);
        return;
      }
      if (!sameItem) setMessages([]);
      setProgress((p) => (p ? { ...p, remaining: result.gaps_remaining ?? p.remaining, first: false } : p));
      applyTurn(result);
    },
    [applyTurn, outcomeLabel, t],
  );

  const run = useCallback(
    async (
      userLine: string,
      call: () => Promise<ReviewReply>,
      onScreen: CurrentConflict | null,
      typed: boolean,
    ) => {
      setLoading(true);
      setError("");
      setApplyFailed(false);
      setMessages((prev) => [...prev, { role: "user", content: userLine }]);
      try {
        afterReply(await call(), onScreen, typed, userLine);
      } catch (e: unknown) {
        if (e instanceof ReviewApiError && e.code === "outcome_required" && onScreen?.field === "team_size") {
          // MD-G36 (SZ-1): a team-size dispute never locks the field — the chips or a
          // bare number still answer it. The refusal repeats the server's own re-ask
          // ("… or reply with just the number"), already in this conversation.
          setFollowUpUsed(true);
          setMessages((prev) => {
            const ask = [...prev].reverse().find((m) => m.role === "assistant")?.content;
            return ask ? [...prev, { role: "assistant", content: ask }] : prev;
          });
        } else if (e instanceof ReviewApiError && e.code === "outcome_required") {
          // The ONE follow-up was spent: only the buttons remain (U-4/U-5).
          setFollowUpUsed(true);
          setOutcomeOnly(true);
        } else if (e instanceof ReviewApiError && e.status === 503) {
          // "not saved — send it again": the server's own localized sentence.
          setError(e.message);
        } else {
          // UX audit round 4 — a validation 409, a 5xx, a network error: the
          // detail is an exception string, never shown.
          setApplyFailed(true);
        }
      } finally {
        setLoading(false);
      }
    },
    [afterReply],
  );

  const ids = reviewIds ?? [];
  const nextReviewId =
    ids.slice(currentItemId ? ids.indexOf(currentItemId) + 1 : 0).find((id) => id !== currentItemId) ?? null;

  const skipToNext = () => {
    if (!nextReviewId) return;
    setApplyFailed(false);
    setMessages([]);
    setConflict(null);
    setChoices(null);
    setFollowUpUsed(false);
    setOutcomeOnly(false);
    setNotice(null);
    setOtherFacts(null);
    setLoading(true);
    startReview(nextReviewId)
      .then((s) => {
        setSessionId(s.session_id);
        if (s.gaps_total === 0) {
          setDone(true);
          return;
        }
        setProgress({ total: s.gaps_total, remaining: s.gaps_remaining, first: false });
        applyTurn({ ...s, question: s.first_question });
      })
      .catch(() => setApplyFailed(true))
      .finally(() => setLoading(false));
  };

  const sendOutcome = (outcome: CommitOutcome, line: string, mergedText?: string) => {
    if (!sessionId) return;
    const onScreen = conflict;
    setNotice(null);
    void run(
      line,
      async () => {
        const result = await answerWithOutcome(sessionId, outcome, mergedText);
        // ADV-8: Undo only for a merge the server says it WROTE, and only with
        // its basis; the notice goes with the next answer (the next write).
        if (
          outcome === "merge_confirm" &&
          result.interpreted?.outcome === "merge" &&
          result.profile_updated_at
        ) {
          setNotice({ tone: "ok", text: t("mergeDone"), undo: result.profile_updated_at });
        }
        return result;
      },
      onScreen,
      false,
    );
  };

  const sendText = (text: string) => {
    const value = text.trim();
    if (!sessionId || !value) return;
    setAnswer("");
    setNotice(null);
    void run(value, () => answerWithText(sessionId, value), conflict, true);
  };

  const nextAfterSaved = () => {
    if (!held) return;
    const { next } = held;
    setHeld(null);
    setNotice(null);
    setOtherFacts(null);
    if (next.complete) {
      setDone(true);
      return;
    }
    setProgress((p) => (p ? { ...p, remaining: next.gaps_remaining ?? p.remaining, first: false } : p));
    applyTurn(next);
  };

  const swapSaved = async () => {
    if (!held) return;
    setLoading(true);
    setNotice(null);
    try {
      const basis = await swapNameLanguages(held.names);
      setHeld({ ...held, basis, names: { ...held.names, de: held.names.en, en: held.names.de } });
    } catch {
      setNotice({ tone: "warn", text: t("actionFailed") });
    } finally {
      setLoading(false);
    }
  };

  // Undo brings the question back, so it is asked again right away.
  const undoSaved = async () => {
    if (!held) return;
    if (!held.basis) {
      setNotice({ tone: "warn", text: t("actionFailed") });
      return;
    }
    setLoading(true);
    if (!(await undo(held.basis))) {
      setLoading(false);
      return;
    }
    try {
      const s = await startReview(held.conflictId ? `conflict:${held.conflictId}` : null);
      setHeld(null);
      setOtherFacts(null);
      setSessionId(s.session_id);
      setProgress({ total: s.gaps_total, remaining: s.gaps_remaining, first: false });
      applyTurn({ ...s, question: s.first_question });
    } catch {
      setNotice({ tone: "warn", text: t("actionFailed") });
    } finally {
      setLoading(false);
    }
  };

  const proposeMerge = async (choice?: MergeChoice): Promise<MergeStep | null> => {
    if (!sessionId || !conflict) return null;
    const id = conflict.conflict_id;
    try {
      const step = mergeStepOf(await requestMergeProposal(sessionId, id, choice));
      // after a pick the answer is a sentence or nothing — never a second question
      if (step && !(choice && step.kind === "question")) return step;
    } catch {
      /* a failed proposal call is the same as a failed check: no merge offered */
    }
    setMergeUnavailable((prev) => new Set(prev).add(id));
    return null;
  };

  const undo = async (basis: string): Promise<boolean> => {
    try {
      const r = await undoLastMerge(basis);
      setNotice({ tone: "ok", text: r.restored ? t("undone") : t("undoNothing") });
      return r.restored;
    } catch (e: unknown) {
      setNotice({
        tone: "warn",
        text: e instanceof ReviewApiError && e.status === 409 ? t("undoStale") : t("actionFailed"),
      });
      return false;
    }
  };

  if (!open) return null;

  const current = progress ? progress.total - progress.remaining + 1 : 0;
  // After the one follow-up only the buttons remain — except on a team-size dispute, whose
  // follow-up asks for "just the number": the server reads a bare number there whatever
  // was typed before (MD-G22), so the field never locks (MD-G36 SZ-1).
  const numberDecides = conflict?.field === "team_size";
  const textLocked = conflict !== null && !numberDecides && (outcomeOnly || followUpUsed);
  const otherFactsCard =
    otherFacts && sessionId ? (
      <OtherFactsCard
        key={otherFacts.key}
        facts={otherFacts.facts}
        onAnswer={(accept) => answerOtherFacts(sessionId, accept)}
      />
    ) : null;

  return (
    <>
      {/* Backdrop */}
      <div className="fixed inset-0 z-50 bg-black/50" onClick={onClose} />

      {/* Drawer panel */}
      <div
        data-testid="profile-review-drawer"
        className="fixed inset-y-0 right-0 z-50 w-full sm:w-[600px] md:w-[700px] bg-white border-l border-gray-200 flex flex-col shadow-lg"
      >
        {/* Header */}
        <div className="px-4 py-3 border-b border-gray-200 flex items-center justify-between shrink-0">
          <span className="text-sm font-semibold text-neutral-dark">{t("title")}</span>
          <button
            onClick={onClose}
            className="text-gray-400 hover:text-gray-600 text-lg leading-none"
            aria-label={t("close")}
          >
            {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
            <span aria-hidden="true">✕</span>
          </button>
        </div>

        {loading && !sessionId && (
          <div className="flex-1 flex items-center justify-center text-gray-500 text-sm">
            {t("loading")}
          </div>
        )}

        {error && !sessionId && (
          <div className="flex-1 flex items-center justify-center text-red-600 text-sm px-4 text-center">
            {error}
          </div>
        )}

        {done && settled && (
          <div
            data-testid="profile-review-settled"
            className="flex-1 flex flex-col items-center justify-center gap-4 text-center px-8"
          >
            <p className="text-sm font-medium text-neutral-dark">{t("alreadySettled")}</p>
            <Button variant="outline" onClick={onClose}>{t("close")}</Button>
          </div>
        )}

        {done && issue && noConflicts && (
          // The conflict-walk had nothing to resolve, but the user came here
          // from a real flagged issue (e.g. merge dropped skills). Show the
          // actual problem + an action — never a generic all-clear (F3b run3).
          <div
            data-testid="profile-review-issue"
            className="flex-1 flex flex-col items-center justify-center gap-4 text-center px-8 py-6 overflow-y-auto"
          >
            <p className="text-sm font-medium text-neutral-dark">{t("issueHeading")}</p>
            {conflictIssue ? (
              <div data-testid="profile-review-issue-conflict">
                <p className="text-sm text-on-surface-variant">{conflictIssue.heading}</p>
                <p className="text-xs text-on-surface-variant mt-1">{conflictIssue.existingRow}</p>
                <p className="text-xs text-on-surface-variant">{conflictIssue.incomingRow}</p>
              </div>
            ) : notAppliedGroups.length > 0 ? (
              // #705 — the full receipt, grouped by section: which items, in
              // which section, and why — scrollable when it runs long, with
              // one "go to section" action per group instead of a single
              // button that lands on an unnamed, randomly-chosen section.
              <NotAppliedGroupsList
                groups={notAppliedGroups}
                t={t}
                tHealth={tHealth}
                onSectionAction={onSectionAction}
              />
            ) : (
              <p className="text-sm text-on-surface-variant">{issue.summary}</p>
            )}
            <div className="flex flex-col items-center gap-2">
              {notAppliedGroups.length === 0 && onAction && (
                <Button
                  data-testid="profile-review-action"
                  onClick={() => onAction(issue)}
                >
                  {t("issueAction")}
                </Button>
              )}
              <p className="text-xs text-gray-500">{t("issueActionHint")}</p>
              <Button variant="ghost" size="sm" onClick={onClose}>{t("close")}</Button>
            </div>
          </div>
        )}

        {done && !settled && !(issue && noConflicts) && (
          <div
            data-testid="profile-review-done"
            className="flex-1 flex flex-col items-center justify-center gap-4 text-center px-8"
          >
            {notice && (
              <ReviewNotice notice={notice} onUndo={undo} undoLabel={t("undo")} />
            )}
            {otherFactsCard}
            {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
            <div className="text-3xl text-success" aria-hidden="true">✓</div>
            <p className="text-sm font-medium text-neutral-dark">{t("done")}</p>
            <Button variant="outline" onClick={onClose}>{t("close")}</Button>
          </div>
        )}

        {!done && sessionId && (
          <div className="flex flex-1 flex-col min-h-0">
            {/* Chat panel */}
            <div className="flex-1 overflow-y-auto p-4 flex flex-col gap-3">
              {progress && progress.total > 1 && (
                <p data-testid="profile-review-progress" className="text-xs text-on-surface-variant">
                  {progress.first
                    ? t("progressClicked", { current, total: progress.total })
                    : t("progress", { current, total: progress.total })}
                </p>
              )}
              {notice && <ReviewNotice notice={notice} onUndo={undo} undoLabel={t("undo")} />}
              {otherFactsCard}
              {held && (
                <SavedNamesCard
                  names={held.names}
                  busy={loading}
                  last={held.next.complete}
                  onNext={nextAfterSaved}
                  onSwap={() => void swapSaved()}
                  onUndo={() => void undoSaved()}
                />
              )}
              {reviewItem && !conflict && !held && (
                <div className="rounded-xl border border-outline-variant bg-white p-4">
                  <LanguageLevelQuestion
                    question={reviewItem.question}
                    entryLabel={reviewItem.item.entry_label}
                    startDate={reviewItem.item.start_date}
                    endDate={reviewItem.item.end_date}
                    options={reviewItem.item.option_keys.map((key, i) => ({ key, label: choices?.[i] ?? key }))}
                    busy={loading}
                    onPick={(o) => sendText(o.label)}
                  />
                </div>
              )}
              {conflict && (
                <ConflictCard
                  key={conflict.conflict_id}
                  conflict={conflict}
                  busy={loading}
                  mergeUnavailable={mergeUnavailable.has(conflict.conflict_id)}
                  onOutcome={(o) => sendOutcome(o, outcomeLabel(o, conflict))}
                  onRequestMerge={proposeMerge}
                  onConfirmMerge={(text) => sendOutcome("merge_confirm", text, text)}
                />
              )}
              {messages.map((m, i) => (
                <div
                  key={i}
                  className={cn(
                    "max-w-[85%] rounded-lg px-3 py-2 text-sm leading-relaxed break-words",
                    m.role === "assistant"
                      ? "self-start bg-surface-container border-l-2 border-teal text-neutral-dark"
                      : "self-end bg-teal-container text-neutral-dark text-right",
                  )}
                >
                  {m.role === "assistant" && m.position && <PositionLine position={m.position} className="mb-1" />}
                  {m.content}
                  {m.role === "user" && m.savedTo?.length ? (
                    <SavedToLine positions={m.savedTo} className="mt-1 justify-end text-right" />
                  ) : null}
                </div>
              ))}
              {error && (
                <p role="alert" className="text-sm text-critical">
                  {error}
                </p>
              )}
              {applyFailed && (
                <div data-testid="profile-review-apply-failed" role="alert" className="flex flex-col items-start gap-2">
                  <p className="text-sm text-critical">{t("answerNotApplied")}</p>
                  {nextReviewId && (
                    <Button size="sm" variant="outline" data-testid="profile-review-skip" onClick={skipToNext}>
                      {t("skipItem")}
                    </Button>
                  )}
                </div>
              )}
              <div ref={chatEndRef} />
            </div>

            {/* Input area — a receipt and a buttons-only question take no typed text */}
            {!held && (!reviewItem || conflict) && (
            <div className="shrink-0 border-t border-gray-200 p-3 flex flex-col gap-2">
              {!conflict && choices && choices.length > 0 && (
                <div className="flex flex-col gap-2">
                  {choices.map((choice) => (
                    <Button
                      key={choice}
                      variant="outline"
                      size="sm"
                      className="h-auto min-h-8 justify-start whitespace-normal py-1.5 text-left"
                      onClick={() => sendText(choice)}
                      disabled={loading}
                    >
                      {choice}
                    </Button>
                  ))}
                </div>
              )}
              {textLocked ? (
                <p data-testid="profile-review-outcome-required" className="text-xs text-on-surface-variant">
                  {t("outcomeRequired")}
                </p>
              ) : (
                <>
                  <textarea
                    data-testid="profile-review-answer"
                    className="w-full resize-none rounded-md border border-gray-300 bg-white px-3 py-2 text-sm text-neutral-dark placeholder:text-gray-400 focus:border-teal focus:outline-none focus:ring-2 focus:ring-teal/20 min-h-[56px]"
                    placeholder={
                      conflict
                        ? conflict.shape === "list"
                          ? t("typedPlaceholder")
                          : conflict.outcomes.includes("same_two_languages")
                            ? t("typedPlaceholderName")
                            : t("typedPlaceholderScalar")
                        : t("placeholder")
                    }
                    value={answer}
                    onChange={(e) => setAnswer(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) sendText(answer);
                    }}
                    disabled={loading}
                  />
                  <div className="flex justify-end">
                    <Button
                      size="sm"
                      data-testid="profile-review-send"
                      onClick={() => sendText(answer)}
                      disabled={loading || !answer.trim()}
                    >
                      {loading ? t("sending") : t("send")}
                    </Button>
                  </div>
                </>
              )}
            </div>
            )}
          </div>
        )}
      </div>
    </>
  );
}

/** A long typed answer is named by its start in the saved notice. */
function shorten(line: string, max = 120): string {
  return line.length > max ? `${line.slice(0, max).trimEnd()}…` : line;
}

function ReviewNotice({
  notice,
  onUndo,
  undoLabel,
}: {
  notice: Notice;
  onUndo: (basis: string) => void;
  undoLabel: string;
}) {
  return (
    <div
      role="status"
      data-testid="profile-review-notice"
      className={cn(
        "flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-left text-sm text-on-surface",
        notice.tone === "ok"
          ? "border-success/30 bg-success-container"
          : "border-warning/40 bg-warning-container",
      )}
    >
      <span>{notice.text}</span>
      {notice.undo && (
        <Button size="sm" variant="ghost" data-testid="profile-review-undo" onClick={() => onUndo(notice.undo!)}>
          {undoLabel}
        </Button>
      )}
    </div>
  );
}
