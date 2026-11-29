// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
// #856 delivery finding 9: after a reload the no-figure confirmation rendered as
// "Wähle einen Startpunkt (editierbar)" answer ideas (the resumed session carried
// only its options as choices), and on the live turn its sub-line was the merge
// family's „Wir führen das nicht eigenmächtig zusammen." Now the resumed session
// carries the confirmation, the page shows the card again, and the no-figure card
// has no merge sub-line.
import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import InterviewPage from "../page";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock("next-intl", () => ({
  useLocale: () => "de",
  useTranslations: () => (key: string, params?: Record<string, unknown>) =>
    params ? `${key}(${JSON.stringify(params)})` : key,
}));

const Q = "Für „die Stammdatenbereinigung für die Arbeitspläne“ hast du keine Kennzahl – so festhalten?";
const NO_FIGURE = { question: Q, options: ["Ja, festhalten", "Nein"], context: { kind: "no_figure" }, option_keys: ["yes", "no"] };
const MERGE = { question: "Ist SAP PP dasselbe wie Dein SAP-Eintrag?", options: ["Ja", "Nein"], context: { kind: "merge" } };

function api(resumed: Record<string, unknown>, turn?: Record<string, unknown>) {
  const sent: string[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/api/flow/f1/state"))
      return { ok: true, json: async () => ({ job_id: "j1", current_step: "interview", job_summary: { role_title: "Leitung" } }) };
    if (url.includes("/api/job/j1/gaps")) return { ok: true, json: async () => ({ id: "ga1", match_score: 0.5, gap_clusters: [] }) };
    if (url.includes("/api/session/s1/message")) {
      sent.push(JSON.parse(String(init?.body)).message);
      return { ok: true, json: async () => turn ?? { complete: false, question: "Nächste Frage", gaps_remaining: 1 } };
    }
    if (url.includes("/api/session"))
      return {
        ok: true,
        json: async () => ({
          session_id: "s1", mode: "targeted", estimated_questions: 5, gaps_total: 2, gaps_remaining: 1,
          resumed: true, questions_asked: 4, current_gap_id: "c1", addressed_gap_ids: [], ...resumed,
        }),
      };
    if (url.includes("/api/flow/f1/advance")) return { ok: false, status: 409, json: async () => ({}), text: async () => "" };
    throw new Error(`unexpected fetch: ${url}`);
  });
  return { fetchMock, sent };
}

function params() {
  const p = Promise.resolve({ flowId: "f1" });
  return Object.assign(p, { status: "fulfilled", value: { flowId: "f1" } });
}

beforeEach(() => {
  window.sessionStorage.clear();
  Element.prototype.scrollIntoView = vi.fn();
});

describe("#856 finding 9 — the no-figure confirmation after a reload", () => {
  it("is the confirmation card again, never editable answer ideas, and a tap answers it", async () => {
    const { fetchMock, sent } = api({ first_question: Q, question: Q, choices: NO_FIGURE.options, pending_confirmations: [NO_FIGURE] });
    global.fetch = fetchMock as unknown as typeof fetch;
    render(<InterviewPage params={params()} />);
    const card = await screen.findByTestId("confirmation-card");
    expect(card.textContent).toContain("Ja, festhalten");
    expect(screen.queryByText(/choiceCardHint/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Ja, festhalten" }));
    await waitFor(() => expect(sent).toEqual(["Ja, festhalten"]));
  });

  it("carries no merge sub-line; a merge confirmation keeps it", async () => {
    const { fetchMock } = api({ first_question: Q, question: Q, choices: NO_FIGURE.options, pending_confirmations: [NO_FIGURE] });
    global.fetch = fetchMock as unknown as typeof fetch;
    const { unmount } = render(<InterviewPage params={params()} />);
    const card = await screen.findByTestId("confirmation-card");
    expect(card.textContent).not.toContain("confirmHint");
    unmount();

    const merge = api({ first_question: MERGE.question, question: MERGE.question, choices: MERGE.options, pending_confirmations: [MERGE] });
    global.fetch = merge.fetchMock as unknown as typeof fetch;
    render(<InterviewPage params={params()} />);
    expect((await screen.findByTestId("confirmation-card")).textContent).toContain("confirmHint");
  });

  it("a resumed session without a confirmation still shows its answer ideas", async () => {
    const { fetchMock } = api({ first_question: "Erzähl von SAP MM.", question: "Erzähl von SAP MM.", choices: ["Bei Rasselstein …"] });
    global.fetch = fetchMock as unknown as typeof fetch;
    render(<InterviewPage params={params()} />);
    await waitFor(() => expect(screen.getByTestId("interview-question").textContent).toContain("Erzähl von SAP MM."));
    expect(screen.queryByTestId("confirmation-card")).toBeNull();
  });
});
