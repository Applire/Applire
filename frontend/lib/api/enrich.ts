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

import { getApiErrorMessage, translateApiError } from "./errors";
import type { QuestionPosition } from "@/components/interview/PositionLine";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export interface GapItem {
  id: string;
  label: string;
  status: "pending" | "active" | "done" | "na" | "skipped";
}

export interface EnrichSession {
  session_id: string;
  first_question: string;
  gaps: GapItem[];
  estimated_questions: number;
  // TF-9 — the position the question is about (set by code; null otherwise).
  position?: QuestionPosition | null;
}

// US179 — the health hub now gates the enrich button on field_gaps (role-aware
// work-entry gaps), so the panel never launches enrichment when none exist.
// The backend still 404s if called without gaps, so we keep the sentinel for
// defensive coverage and any other call sites (e.g. the EnrichmentDrawer).
export interface EnrichNoGaps {
  noGaps: true;
}

export function isEnrichNoGaps(
  result: EnrichSession | EnrichNoGaps,
): result is EnrichNoGaps {
  return "noGaps" in result;
}

export interface PendingConfirmation {
  question: string;
  options: string[];
  context?: Record<string, unknown>;
}

export interface EnrichRespondResult {
  next_question: string | null;
  gaps: GapItem[];
  done: boolean;
  profile_updated: boolean;
  // The reconciler flagged an ambiguity it will not guess (US185).
  pending_confirmations?: PendingConfirmation[];
  // TF-9 — the position the next question is about, and where this answer
  // was saved (read from the committed changes).
  position?: QuestionPosition | null;
  saved_to?: QuestionPosition[] | null;
}

export interface EnrichActionResult {
  next_question: string | null;
  gaps: GapItem[];
  done: boolean;
  position?: QuestionPosition | null;
  saved_to?: QuestionPosition[] | null;
}

export async function startEnrichSession(
  scope?: string,
): Promise<EnrichSession | EnrichNoGaps> {
  const res = await fetch(`${API_BASE}/api/profile/enrich/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ scope: scope ?? null }),
  });
  // 404 = no field-level gaps to enrich (or no profile): a benign state, not
  // an error to surface in red. Every other non-2xx is a genuine failure.
  if (res.status === 404) {
    return { noGaps: true };
  }
  if (!res.ok) {
    const errorMsg = await getApiErrorMessage(res);
    throw new Error(errorMsg);
  }
  return res.json();
}

/**
 * R2-13 — the answer was NOT saved (the reconcile call failed after its retry);
 * the same text can be sent again. The caller renders its own copy for it.
 */
export class EnrichAnswerNotSavedError extends Error {
  constructor() {
    super("not_saved");
    this.name = "EnrichAnswerNotSavedError";
  }
}

export async function respondToEnrich(
  sessionId: string,
  answer: string
): Promise<EnrichRespondResult> {
  const res = await fetch(`${API_BASE}/api/profile/enrich/${sessionId}/respond`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ answer }),
  });
  if (!res.ok) {
    if (res.status === 503) {
      const body = await res.json().catch(() => null);
      // R2-13 — WP-I's turn shape (`error_code: "answer_not_saved"`,
      // `turn_state: "not_saved"`) is the one the enrich door answers with.
      if (body?.detail?.error_code === "answer_not_saved") throw new EnrichAnswerNotSavedError();
      throw new Error(translateApiError(503));
    }
    const errorMsg = await getApiErrorMessage(res);
    throw new Error(errorMsg);
  }
  return res.json();
}

export async function skipGap(sessionId: string): Promise<EnrichActionResult> {
  const res = await fetch(`${API_BASE}/api/profile/enrich/${sessionId}/skip`, {
    method: "POST",
  });
  if (!res.ok) {
    const errorMsg = await getApiErrorMessage(res);
    throw new Error(errorMsg);
  }
  return res.json();
}

export async function markGapNA(sessionId: string): Promise<EnrichActionResult> {
  const res = await fetch(`${API_BASE}/api/profile/enrich/${sessionId}/na`, {
    method: "POST",
  });
  if (!res.ok) {
    const errorMsg = await getApiErrorMessage(res);
    throw new Error(errorMsg);
  }
  return res.json();
}
