// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * TF-9 — a question about one position shows that position as a fixed line
 * ABOVE the question (from the response's `position`, never the text), and the
 * answer's receipt names where it was saved (`saved_to`), live and in the history.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import InterviewPage from "../page";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock("next-intl", () => ({
  useLocale: () => "de",
  useTranslations: () => (key: string, params?: Record<string, unknown>) =>
    params ? `${key}(${JSON.stringify(params)})` : key,
}));

const W1 = { entry_id: "w1", role: "Controllerin", company: "Kanzlei Rhein", start_date: "2019-01", end_date: "2022-06", is_current: null };
const Q1 = "Du schreibst: »Fachliche Anleitung von zwei Werkstudierenden.« Wie viele Personen waren das?";
const Q2 = "Welche Software hast du eingesetzt?";

function api(turn: Record<string, unknown>) {
  return vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/api/flow/f1/state"))
      return { ok: true, json: async () => ({ job_id: "j1", current_step: "interview", job_summary: { role_title: "Leitung" } }) };
    if (url.includes("/api/job/j1/gaps")) return { ok: true, json: async () => ({ id: "ga1", match_score: 0.5, gap_clusters: [] }) };
    if (url.includes("/api/session/s1/message")) return { ok: true, json: async () => turn };
    if (url.includes("/api/session"))
      return {
        ok: true,
        json: async () => ({
          session_id: "s1", mode: "targeted", estimated_questions: 5, gaps_total: 2, gaps_remaining: 1,
          resumed: true, questions_asked: 2, current_gap_id: "leadership-kind", addressed_gap_ids: [],
          first_question: Q1, question: Q1, choices: null, position: W1,
        }),
      };
    if (url.includes("/api/flow/f1/advance")) return { ok: false, status: 409, json: async () => ({}), text: async () => "" };
    throw new Error(`unexpected fetch: ${url}`);
  });
}

function params() {
  const p = Promise.resolve({ flowId: "f1" });
  return Object.assign(p, { status: "fulfilled", value: { flowId: "f1" } });
}

beforeEach(() => {
  window.sessionStorage.clear();
  Element.prototype.scrollIntoView = vi.fn();
});

describe("TF-9 — the position of a question and the receipt of its answer", () => {
  it("renders the position line above the question and names where the answer was saved", async () => {
    global.fetch = api({ complete: false, question: Q2, gaps_remaining: 1, position: null, saved_to: [W1] }) as unknown as typeof fetch;
    render(<InterviewPage params={params()} />);

    const line = await screen.findByTestId("question-position");
    const question = screen.getByTestId("interview-question");
    expect(line.textContent).toContain("Controllerin");
    expect(line.textContent).toContain("Kanzlei Rhein");
    expect(line.textContent).toContain("Jan. 2019 → Juni 2022");
    // Above the question: the line precedes the question text in document order.
    expect(line.compareDocumentPosition(question) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(question.textContent).toContain(Q1);

    fireEvent.change(screen.getByTestId("answer-textarea"), { target: { value: "Fachliche Anleitung – 3 Personen" } });
    fireEvent.click(screen.getByTestId("send-button"));

    await waitFor(() => expect(screen.getByTestId("interview-question").textContent).toContain(Q2));
    // The next question is about no position: no line above it.
    const card = screen.getByTestId("question-card");
    expect(card.querySelector('[data-testid="question-position"]')).toBeNull();
    // The receipt names the position the answer was saved to (live + history).
    const receipts = screen.getAllByTestId("answer-saved-to");
    expect(receipts.length).toBeGreaterThanOrEqual(1);
    for (const r of receipts) {
      expect(r.textContent).toContain("savedTo");
      expect(r.textContent).toContain("Kanzlei Rhein");
    }
  });

  it("shows no line for a question that carries no position", async () => {
    const fetchMock = api({ complete: false, question: Q2 });
    global.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const res = await fetchMock(input);
      if (String(input).endsWith("/api/session") || String(input).includes("/api/session?")) {
        const body = await res.json();
        return { ok: true, json: async () => ({ ...body, position: null }) };
      }
      void init;
      return res;
    }) as unknown as typeof fetch;
    render(<InterviewPage params={params()} />);
    await waitFor(() => expect(screen.getByTestId("interview-question").textContent).toContain(Q1));
    expect(screen.queryByTestId("question-position")).toBeNull();
  });
});
