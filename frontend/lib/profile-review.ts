// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// Hazelnut build 5 (UAT-1, U-2, U-4/U-5; ADR-099 cl. 11) — the profile-review
// client with STRUCTURED conflict outcomes. The conflict on screen arrives as
// `current_conflict` (its own facts + the outcome set the backend allows for its
// shape); an answer chip sends `{outcome}` — never its label through the
// free-text matcher (the build-4 "Beide behalten" defect: the KEEP_BOTH_INTENT
// sentence was read as keep-existing). A typed answer is still `{message}` and
// the response says how it was read (`interpreted`).

import type { QuestionPosition } from "@/components/interview/PositionLine";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ??
  (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export type ConflictOutcome = "keep_current" | "take_new" | "keep_both" | "merge" | "same_two_languages";
/** The wire value a confirmed merge is committed with. */
export type CommitOutcome = Exclude<ConflictOutcome, "merge"> | "merge_confirm";

export interface CurrentConflict {
  conflict_id: string;
  shape: "list" | "scalar";
  outcomes: ConflictOutcome[];
  entity_label?: string | null;
  section?: string | null;
  field?: string | null;
  existing_value_display?: string | null;
  incoming_value_display?: string | null;
  incoming_source?: string | null;
  /** ADR-110 (#889) — the language each side is written in, on a name dispute. */
  existing_language?: "de" | "en" | null;
  incoming_language?: "de" | "en" | null;
}

/** ADR-110 — one name in two languages, as stored after `same_two_languages`. */
export interface SavedNames {
  section: string;
  entry_id: string;
  field: string;
  de: string;
  en: string;
  /** A wording that stands under neither language; `other_kept`: as a further name. */
  other?: string | null;
  other_kept?: boolean;
}

/** ADR-111 (#895) — a code-built question with a form of its own. The keys pair
 *  with the turn's `choices`. */
export interface ReviewItem {
  kind: "language_level";
  entry_label?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  option_keys: string[];
}

/** How the server read and applied an answer (INTERFACE A1, A1-1 applied).
 *  `manual` = the candidate's own words were written as this dispute's
 *  resolution: a typed corrected value (`corrected_value`). A confirmed merge
 *  is always `merge` (ADR-099 am. 2026-11-02, M-1e: no fact re-check). A
 *  `follow_up` means nothing was written. */
export interface Interpreted {
  outcome?: ConflictOutcome | "manual" | null;
  corrected_value?: string | null;
  follow_up?: string | null;
  verifier?: "passed" | "failed" | null;
  /** INTERFACE A1-4 — the dispute was gone already; nothing was written. */
  already_answered?: boolean | null;
  /** TF-6 (ADR-099 cl. 11 am. 2026-12-23) — the typed reply's OTHER career
   *  facts, verbatim. Offered only after a resolved dispute; nothing is saved
   *  until the person answers through `answerOtherFacts`. */
  other_facts?: string[] | null;
  /** ADR-110 — set with `same_two_languages` only. */
  saved_names?: SavedNames | null;
}

/** TF-6 — the receipt of the yes/no to the other facts. */
export interface OtherFactsReceipt {
  accepted: boolean;
  changes_applied?: boolean;
  written?: string[];
  denied_concepts?: string[];
  no_write_receipt?: string | null;
  open_questions?: number;
  profile_updated_at?: string | null;
}

export interface ReviewTurn {
  question?: string | null;
  choices: string[] | null;
  /** TF-9 — the position the question is about (set by code; null otherwise). */
  position?: QuestionPosition | null;
  current_conflict?: CurrentConflict | null;
  follow_up_used?: boolean;
  review_section?: string | null;
  current_gap_id?: string | null;
  review_item?: ReviewItem | null;
}

export interface ReviewStart extends ReviewTurn {
  session_id: string;
  first_question: string | null;
  gaps_total: number;
  gaps_remaining: number;
}

export interface ReviewReply extends ReviewTurn {
  complete: boolean;
  gaps_remaining: number | null;
  interpreted?: Interpreted | null;
  /** ADV-8 — the profile's `updated_at` after this reply's write (the undo basis). */
  profile_updated_at?: string | null;
  /** TF-9 — where the answer to a question about a position was saved. */
  saved_to?: QuestionPosition[] | null;
}

export interface MergeProposal {
  proposal: string | null;
  verifier: "passed" | "failed";
  sources?: string[];
  /** ADR-099 am. 2026-11-02 (M-1c): the two points give different values —
   *  ask which is right before any sentence is proposed. */
  question?: { values: string[] } | null;
}

/** The candidate's answer to a merge `question`, sent with the next proposal request. */
export type MergeChoice =
  | { kind: "value"; value: string; other: string }
  | { kind: "both"; values: [string, string] };

/** What "Combine" yields next: a sentence to confirm, or a value question. */
export type MergeStep =
  | { kind: "text"; text: string }
  | { kind: "question"; values: [string, string] };

/** A request the backend refused with a machine code (`outcome_required`, …). */
export class ReviewApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string | null,
    message: string,
  ) {
    super(message);
  }
}

async function errorOf(res: Response): Promise<ReviewApiError> {
  let code: string | null = null;
  let message = `HTTP ${res.status}`;
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === "string") {
      code = detail;
      message = detail;
    } else if (detail && typeof detail === "object") {
      code =
        typeof detail.code === "string"
          ? detail.code
          : typeof detail.error_code === "string"
            ? detail.error_code
            : null;
      message = typeof detail.message === "string" ? detail.message : (code ?? message);
    }
  } catch {
    /* non-JSON body: keep the status line */
  }
  return new ReviewApiError(res.status, code, message);
}

// Named `postJson` and called WITHOUT a type argument so the route tripwire
// (tests/unit/test_frontend_route_tripwire.py) reads these calls as POST.
async function postJson(path: string, body: unknown): Promise<unknown> {
  const res = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw await errorOf(res);
  return res.json();
}

/** U-2 — start on the issue the user clicked (`HealthIssue.id`); an unknown or
 *  already-closed id falls back to the generic walk on the server. */
export function startReview(issueId?: string | null): Promise<ReviewStart> {
  return postJson("/api/session/profile-review", issueId ? { issue_id: issueId } : {}) as Promise<ReviewStart>;
}

export function answerWithOutcome(
  sessionId: string,
  outcome: CommitOutcome,
  mergedText?: string,
): Promise<ReviewReply> {
  return postJson(
    `/api/session/${sessionId}/message`,
    mergedText !== undefined ? { outcome, merged_text: mergedText } : { outcome },
  ) as Promise<ReviewReply>;
}

export function answerWithText(sessionId: string, message: string): Promise<ReviewReply> {
  return postJson(`/api/session/${sessionId}/message`, { message }) as Promise<ReviewReply>;
}

/** TF-6 — the person's yes/no to the other facts of their last reply. The
 *  server reads the facts from the offer it holds; the body carries none. */
export function answerOtherFacts(sessionId: string, accept: boolean): Promise<OtherFactsReceipt> {
  return postJson(`/api/session/${sessionId}/other-facts`, { accept }) as Promise<OtherFactsReceipt>;
}

/** ADR-110 — "Zuordnung vertauschen": the two recorded wordings change places.
 *  Resolves to the profile's new `updated_at` (the basis a later undo needs). */
export async function swapNameLanguages(names: SavedNames): Promise<string> {
  const body = { section: names.section, entry_id: names.entry_id, field: names.field };
  const profile = (await postJson("/api/profile/names/swap", body)) as { updated_at: string };
  return profile.updated_at;
}

export function requestMergeProposal(
  sessionId: string,
  conflictId: string,
  choice?: MergeChoice,
): Promise<MergeProposal> {
  return postJson(
    `/api/session/${sessionId}/merge-proposal`,
    choice ? { conflict_id: conflictId, choice } : { conflict_id: conflictId },
  ) as Promise<MergeProposal>;
}

/** The next merge step from a proposal response, or null (no merge offered). */
export function mergeStepOf(p: MergeProposal): MergeStep | null {
  if (p.verifier === "passed" && p.proposal) return { kind: "text", text: p.proposal };
  const v = p.question?.values;
  if (v && v.length === 2 && v[0] && v[1]) return { kind: "question", values: [v[0], v[1]] };
  return null;
}

/**
 * The outcomes to render for a conflict. The backend's set is authoritative
 * (list → four, role-entry scalar → three, other scalar → two); `merge` drops
 * out once no proposal could be made (ADR-099 cl. 11 → only the other three).
 */
export function visibleOutcomes(
  conflict: Pick<CurrentConflict, "outcomes">,
  mergeUnavailable: boolean,
): ConflictOutcome[] {
  return conflict.outcomes.filter((o) => !(o === "merge" && mergeUnavailable));
}

/** The outcome a typed answer was read as, normalised to the chip it matches. */
export function interpretedOutcome(i: Interpreted | null | undefined): ConflictOutcome | null {
  const o = i?.outcome ?? null;
  return o === "manual" ? null : o;
}
