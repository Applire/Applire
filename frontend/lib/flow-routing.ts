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

/**
 * Maps the backend flow current_step to its URL sub-route segment.
 * jd_analysis maps to "" — the flow index page, which advances the state
 * machine and routes onward.
 */
export const STEP_ROUTE: Record<string, string> = {
  jd_analysis:   "",
  cv_import:     "import",
  gap_analysis:  "gaps",
  interview:     "interview",
  cv_generation: "cv",
  complete:      "cv",
};

/** Routes that are valid at any flow step and bypass the redirect guard. */
const SIDE_ROUTES = new Set(["cover-letter"]);

/**
 * ADR-090 (ruling C-1, 2026-09-23): the gap view is a side route ONCE the gap
 * analysis exists — the document review's group-3 row takes the user back to
 * it after generation (R-0.6), and without this the guard bounced `/gaps` to
 * `/cv` at `complete`. Before `gap_analysis` there is no analysis to show, so
 * those steps keep redirecting.
 */
const GAP_VIEW_REVISIT_STEPS = new Set(["gap_analysis", "interview", "cv_generation", "complete"]);

/**
 * 783:195 (Hazelnut build 4): once the flow is past the interview, the
 * interview route is a revisit route too — the page shows the finished
 * session's summary, or sends a flow without one (skipped interview) back to
 * the flow index itself, without starting a session.
 */
const INTERVIEW_REVISIT_STEPS = new Set(["cv_generation", "complete"]);

/**
 * Normalises a URL segment to the flow step it should highlight in the stepper.
 * The cover-letter side route is a sub-artifact of the CV result screen, so it
 * lights the same 'cv_generation' node ("4 Lebenslauf") — otherwise the
 * cover-letter page shows no active step and feels outside the flow (E038).
 */
export function activeStepSegment(currentSegment: string): string {
  return currentSegment === "cover-letter" ? "cv" : currentSegment;
}

/**
 * Decides whether the current flow URL must be corrected to match the
 * backend's current_step.
 *
 * Returns the path to redirect to, or null if the URL is already valid.
 * Unknown steps fail open (no redirect) so a newer backend can't trap an
 * older frontend in a redirect loop.
 */
export function resolveFlowRedirect(
  flowId: string,
  pathname: string,
  currentStep: string,
  search = "",
): string | null {
  const expectedSegment = STEP_ROUTE[currentStep];
  if (expectedSegment === undefined) return null;

  const base = `/flow/${flowId}`;
  const rest = pathname.startsWith(base) ? pathname.slice(base.length) : "";
  const currentSegment = rest.replace(/^\//, "").split("/")[0] ?? "";

  if (currentSegment === expectedSegment) return null;
  if (SIDE_ROUTES.has(currentSegment)) return null;
  // Gate-blockers delivery finding 8: a CV named in the URL (`?cv=<id>`, the
  // documents list's link) is a document view, valid at any step. An agent keeps
  // its own flow (AGENT_GUIDE), often at an earlier step with no CV recorded on
  // it; the guard sent its CV to /gaps, or to the index, which advances the flow.
  if (currentSegment === "cv" && new URLSearchParams(search).get("cv")) return null;
  if (currentSegment === "gaps" && GAP_VIEW_REVISIT_STEPS.has(currentStep)) return null;
  if (currentSegment === "interview" && INTERVIEW_REVISIT_STEPS.has(currentStep)) return null;

  return expectedSegment ? `${base}/${expectedSegment}` : base;
}

/**
 * Where a document of the documents list opens: named by its id, so the row opens
 * THAT document (its review card is where the person decides its open points)
 * whatever step the flow is at and whichever document the flow recorded — an
 * agent's letter is never recorded on the flow (RULING H-5).
 */
export function documentHref(flowId: string, kind: "cv" | "cover_letter", documentId: string): string {
  const id = encodeURIComponent(documentId);
  if (kind === "cv") return `/flow/${flowId}/cv?cv=${id}`;
  return id ? `/flow/${flowId}/cover-letter?letter=${id}` : `/flow/${flowId}/cover-letter`;
}

/**
 * A document named in the URL stops being the page's document once the page
 * generates a new one: the name is dropped (other parameters stay) so a reload
 * shows the new document, not the one the list opened.
 */
export function dropDocumentName(param: "cv" | "letter"): void {
  const url = new URL(window.location.href);
  if (!url.searchParams.has(param)) return;
  url.searchParams.delete(param);
  window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
}
