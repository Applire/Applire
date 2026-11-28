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

import { describe, it, expect } from "vitest";
import { resolveFlowRedirect, activeStepSegment, documentHref, dropDocumentName } from "../flow-routing";

const FLOW = "f1";

describe("activeStepSegment", () => {
  it("maps the cover-letter side route onto the cv step so the stepper stays lit", () => {
    // The cover letter is generated from the CV — both belong to the final
    // 'cv_generation' step (STEP_ROUTE.cv_generation === 'cv').
    expect(activeStepSegment("cover-letter")).toBe("cv");
  });

  it("leaves real step segments unchanged", () => {
    expect(activeStepSegment("cv")).toBe("cv");
    expect(activeStepSegment("gaps")).toBe("gaps");
    expect(activeStepSegment("interview")).toBe("interview");
    expect(activeStepSegment("")).toBe("");
  });
});

describe("resolveFlowRedirect", () => {
  // Gate-blockers delivery finding 8: a document the list opens by its id is a
  // document view, valid at any step — an agent keeps its own flow at an earlier
  // step, and the guard bounced its CV to /gaps (or to the index, which advances).
  it("a CV named in the URL opens at any step", () => {
    for (const step of ["jd_analysis", "cv_import", "gap_analysis", "interview"]) {
      expect(resolveFlowRedirect(FLOW, "/flow/f1/cv", step, "?cv=cv-7")).toBeNull();
    }
    expect(resolveFlowRedirect(FLOW, "/flow/f1/cv", "gap_analysis", "?tab=edit")).toBe("/flow/f1/gaps");
    expect(resolveFlowRedirect(FLOW, "/flow/f1/cv", "gap_analysis", "?cv=")).toBe("/flow/f1/gaps");
    expect(resolveFlowRedirect(FLOW, "/flow/f1/gaps", "jd_analysis", "?cv=cv-7")).toBe("/flow/f1");
  });

  it("a new generation drops the document name and keeps other parameters", () => {
    window.history.replaceState(null, "", "/flow/f1/cv?cv=cv-7&tab=edit");
    dropDocumentName("cv");
    expect(window.location.pathname + window.location.search).toBe("/flow/f1/cv?tab=edit");
    window.history.replaceState(null, "", "/flow/f1/cover-letter?letter=cl-3");
    dropDocumentName("letter");
    expect(window.location.pathname + window.location.search).toBe("/flow/f1/cover-letter");
    window.history.replaceState(null, "", "/");
  });

  it("documentHref names the document: the CV and the letter", () => {
    expect(documentHref("f1", "cv", "cv-7")).toBe("/flow/f1/cv?cv=cv-7");
    expect(documentHref("f1", "cover_letter", "cl-3")).toBe("/flow/f1/cover-letter?letter=cl-3");
  });

  // ── URL matches the backend step → no redirect ───────────────────────────

  it("returns null when the URL already matches the step", () => {
    expect(resolveFlowRedirect(FLOW, "/flow/f1/import", "cv_import")).toBeNull();
    expect(resolveFlowRedirect(FLOW, "/flow/f1/gaps", "gap_analysis")).toBeNull();
    expect(resolveFlowRedirect(FLOW, "/flow/f1/interview", "interview")).toBeNull();
    expect(resolveFlowRedirect(FLOW, "/flow/f1/cv", "cv_generation")).toBeNull();
    expect(resolveFlowRedirect(FLOW, "/flow/f1/cv", "complete")).toBeNull();
  });

  it("returns null on the flow index while at jd_analysis", () => {
    expect(resolveFlowRedirect(FLOW, "/flow/f1", "jd_analysis")).toBeNull();
  });

  // ── Mismatched URL → redirect to the step's route ────────────────────────

  it("redirects a mismatched sub-route to the backend step", () => {
    expect(resolveFlowRedirect(FLOW, "/flow/f1/interview", "cv_import")).toBe(
      "/flow/f1/import",
    );
    expect(resolveFlowRedirect(FLOW, "/flow/f1", "interview")).toBe(
      "/flow/f1/interview",
    );
    expect(resolveFlowRedirect(FLOW, "/flow/f1", "complete")).toBe("/flow/f1/cv");
  });

  // ── jd_analysis hole (UAT bug): sub-routes must bounce to the index ──────

  it("redirects any sub-route to the flow index while at jd_analysis", () => {
    expect(resolveFlowRedirect(FLOW, "/flow/f1/interview", "jd_analysis")).toBe(
      "/flow/f1",
    );
    expect(resolveFlowRedirect(FLOW, "/flow/f1/import", "jd_analysis")).toBe(
      "/flow/f1",
    );
    expect(resolveFlowRedirect(FLOW, "/flow/f1/cv", "jd_analysis")).toBe("/flow/f1");
  });

  // ── ADR-090 ruling C-1: the gap view is revisitable once it exists ───────

  it("lets the gap view open after the analysis exists (review group-3 link)", () => {
    expect(resolveFlowRedirect(FLOW, "/flow/f1/gaps", "complete")).toBeNull();
    expect(resolveFlowRedirect(FLOW, "/flow/f1/gaps", "cv_generation")).toBeNull();
    expect(resolveFlowRedirect(FLOW, "/flow/f1/gaps", "interview")).toBeNull();
  });

  it("still bounces the gap view before the analysis exists", () => {
    expect(resolveFlowRedirect(FLOW, "/flow/f1/gaps", "cv_import")).toBe("/flow/f1/import");
    expect(resolveFlowRedirect(FLOW, "/flow/f1/gaps", "jd_analysis")).toBe("/flow/f1");
  });

  // ── Side routes are valid at any step ────────────────────────────────────

  it("never redirects side routes", () => {
    expect(resolveFlowRedirect(FLOW, "/flow/f1/cover-letter", "jd_analysis")).toBeNull();
    expect(resolveFlowRedirect(FLOW, "/flow/f1/cover-letter", "interview")).toBeNull();
    expect(resolveFlowRedirect(FLOW, "/flow/f1/cover-letter", "complete")).toBeNull();
  });

  // ── Unknown steps: fail open (no redirect loop) ──────────────────────────

  it("returns null for unknown steps", () => {
    expect(resolveFlowRedirect(FLOW, "/flow/f1/interview", "some_future_step")).toBeNull();
  });

  it("783:195: past the interview, the interview route is a revisit route (the summary)", () => {
    expect(resolveFlowRedirect(FLOW, "/flow/f1/interview", "cv_generation")).toBeNull();
    expect(resolveFlowRedirect(FLOW, "/flow/f1/interview", "complete")).toBeNull();
    // Before the interview it still redirects.
    expect(resolveFlowRedirect(FLOW, "/flow/f1/interview", "gap_analysis")).toBe("/flow/f1/gaps");
  });
});
