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

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import InterviewPage from "../page";
import { guardedNavigate } from "@/components/document/useUnsavedDraftGuard";
import { type GapCluster } from "@/lib/match-utils";

const mockPush = vi.fn();
const mockReplace = vi.fn();
// A real Next.js router is a stable reference across renders. A mock that
// returns a fresh object every call is unstable and (via the init() effect's
// [flowId, router] dependency array) silently re-triggers session creation on
// every re-render — which desyncs any test that drives an answer/response
// cycle after mount (issue #241 item 1 test coverage surfaced this).
const mockRouter = { push: mockPush, replace: mockReplace };

vi.mock("next/navigation", () => ({
  useRouter: () => mockRouter,
}));

vi.mock("next-intl", () => ({
  // Params are appended (JSON) so tests can pin what value a key was
  // interpolated with (issue #245 NEW-4 — "of up to {total}" must receive
  // the real hard_ceiling, not the soft estimate) without needing the real
  // message catalogs loaded.
  useTranslations: () => (key: string, params?: Record<string, unknown>) =>
    params ? `${key}(${JSON.stringify(params)})` : key,
}));

/** The page has settled: the question (#890: no card stands before it), a failed
 * start, the completion screen or a redirect. */
async function settled() {
  await waitFor(() => {
    const done =
      screen.queryByTestId("interview-question") ||
      screen.queryByTestId("interview-start-failed") ||
      screen.queryByTestId("completion-screen") ||
      mockReplace.mock.calls.length > 0;
    if (!done) throw new Error("interview page not settled yet");
  });
}

// React 19 `use()` reads instrumented promises synchronously — avoids
// Suspense plumbing in jsdom.
function fulfilledParams(flowId: string) {
  const p = Promise.resolve({ flowId });
  return Object.assign(p, { status: "fulfilled", value: { flowId } });
}

function mockApi({ currentStep, advanceStatus }: { currentStep: string; advanceStatus: number }) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/api/flow/f1/state")) {
      return {
        ok: true,
        json: async () => ({
          job_id: "j1",
          current_step: currentStep,
          job_summary: { role_title: "Engineer" },
        }),
      };
    }
    if (url.includes("/api/job/j1/gaps")) {
      return { ok: false, status: 404, json: async () => ({}) };
    }
    if (url.includes("/api/session")) {
      return {
        ok: true,
        json: async () => ({
          session_id: "s1",
          mode: "targeted",
          first_question: "What is your Docker experience?",
          question: "What is your Docker experience?",
          estimated_questions: 5,
          gaps_total: 2,
          gaps_remaining: 2,
          choices: null,
          resumed: false,
        }),
      };
    }
    if (url.includes("/api/flow/f1/advance")) {
      return {
        ok: advanceStatus < 400,
        status: advanceStatus,
        json: async () => ({}),
        text: async () => "conflict",
      };
    }
    throw new Error(`unexpected fetch: ${url} ${init?.method ?? "GET"}`);
  });
}

describe("InterviewPage flow-advance guard", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    // jsdom does not implement scrollIntoView (used by the chat auto-scroll)
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("bounces to the flow index when advance 409s and the flow is not at interview", async () => {
    global.fetch = mockApi({ currentStep: "jd_analysis", advanceStatus: 409 }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();

    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/flow/f1"));
  });

  it("treats 409 as benign when the flow is already at interview", async () => {
    global.fetch = mockApi({ currentStep: "interview", advanceStatus: 409 }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();

    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent(
        "What is your Docker experience?",
      ),
    );
    expect(mockReplace).not.toHaveBeenCalled();
  });

  it("renders normally when advance succeeds", async () => {
    global.fetch = mockApi({ currentStep: "gap_analysis", advanceStatus: 200 }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();

    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent(
        "What is your Docker experience?",
      ),
    );
    expect(mockReplace).not.toHaveBeenCalled();
  });
});

const GAP_CLUSTERS = [
  { id: "c1", label: "Cloud", category: "C", gaps: [], jd_skills: [], jd_context: "" },
  { id: "c2", label: "Docker", category: "C", gaps: [], jd_skills: [], jd_context: "" },
  { id: "c3", label: "Kubernetes", category: "C", gaps: [], jd_skills: [], jd_context: "" },
];

function mockClusterApi(messageResponses: Record<string, unknown>[]) {
  const queue = [...messageResponses];
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/api/flow/f1/state")) {
      return {
        ok: true,
        json: async () => ({
          job_id: "j1",
          current_step: "interview",
          job_summary: { role_title: "Engineer" },
        }),
      };
    }
    if (url.includes("/api/job/j1/gaps")) {
      return {
        ok: true,
        json: async () => ({ id: "ga1", match_score: 0.5, gap_clusters: GAP_CLUSTERS }),
      };
    }
    if (url.includes("/api/session/s1/message")) {
      const next = queue.shift();
      if (!next) throw new Error("mockClusterApi: no more queued message responses");
      return { ok: true, json: async () => next };
    }
    if (url.includes("/api/session")) {
      return {
        ok: true,
        json: async () => ({
          session_id: "s1",
          mode: "targeted",
          first_question: "Tell me about your Cloud experience.",
          question: "Tell me about your Cloud experience.",
          estimated_questions: 5,
          gaps_total: 3,
          gaps_remaining: 3,
          choices: null,
          resumed: false,
          current_gap_id: "c1",
          addressed_gap_ids: [],
        }),
      };
    }
    if (url.includes("/api/flow/f1/advance")) {
      return { ok: true, status: 200, json: async () => ({}), text: async () => "" };
    }
    throw new Error(`unexpected fetch: ${url} ${init?.method ?? "GET"}`);
  });
}

async function sendAnswer(user: ReturnType<typeof userEvent.setup>, text: string) {
  const textarea = screen.getByTestId("answer-textarea");
  await user.type(textarea, text);
  await user.click(screen.getByTestId("send-button"));
}

// ---------------------------------------------------------------------------
// issue #245 — hard-ceiling completion auto-advance + honest question-count
// copy. Founder-acceptance NEW-3/NEW-4: a session that hit hard_ceiling=12
// left the page frozen on the last question (no test previously drove a
// `complete: true` message response through sendAnswer at all — the
// mechanism existed in the code but was entirely unpinned); separately, the
// "~7" soft-estimate copy overshot by 70% because the real ceiling is 12.
// ---------------------------------------------------------------------------

function mockCeilingApi(messageResponse: Record<string, unknown>, hardCeiling = 12) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/api/flow/f1/state")) {
      return {
        ok: true,
        json: async () => ({
          job_id: "j1",
          current_step: "interview",
          job_summary: { role_title: "Engineer" },
        }),
      };
    }
    if (url.includes("/api/job/j1/gaps")) return { ok: false, status: 404, json: async () => ({}) };
    if (url.includes("/api/session/s1/message")) {
      return { ok: true, json: async () => messageResponse };
    }
    if (url.includes("/api/session")) {
      return {
        ok: true,
        json: async () => ({
          session_id: "s1",
          mode: "targeted",
          first_question: "Tell me about a recent project.",
          question: "Tell me about a recent project.",
          estimated_questions: 7, // the soft midpoint the ceiling overshot
          hard_ceiling: hardCeiling,
          gaps_total: 1,
          gaps_remaining: 1,
          choices: null,
          resumed: false,
        }),
      };
    }
    if (url.includes("/api/flow/f1/advance")) {
      return { ok: true, status: 200, json: async () => ({}), text: async () => "" };
    }
    throw new Error(`unexpected fetch: ${url} ${init?.method ?? "GET"}`);
  });
}

describe("InterviewPage hard-ceiling completion (#245)", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("shows the honest 'of up to {hard_ceiling}' progress copy, not the soft ~7 estimate", async () => {
    global.fetch = mockCeilingApi({}, 12) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();

    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent(
        "Tell me about a recent project.",
      ),
    );

    // total:12 (the real hard_ceiling) — NOT total:7 (the soft midpoint
    // estimated_questions, which is what the founder-acceptance run overshot).
    // #789 — the header names the question number and topic, never "1 of up
    // to {hard_ceiling}" (the ceiling read as daunting, UX audit 2026-10-20).
    expect(document.body.textContent).toContain('questionNumber({"current":1})');
    expect(document.body.textContent).not.toContain("questionOf");
    expect(document.body.textContent).not.toContain('"total":7');
  });

  it("auto-advances to the completion screen when a hard-ceiling turn completes, without a manual reload", async () => {
    const user = userEvent.setup();
    global.fetch = mockCeilingApi({
      complete: true,
      reason: "max_questions_reached",
      questions_asked: 12,
      gaps_resolved: 3,
      gaps_unresolved: ["Kubernetes"],
      completeness_score: 0.8,
    }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent(
        "Tell me about a recent project.",
      ),
    );

    await sendAnswer(user, "We shipped it to production last quarter.");

    // The completion screen must appear on THIS response — no reload, no
    // second fetch, no lingering on the last question.
    await waitFor(() => expect(screen.getByTestId("completion-screen")).toBeInTheDocument());
    expect(screen.queryByTestId("interview-page")).not.toBeInTheDocument();
    expect(screen.getByText("12")).toBeInTheDocument(); // questions_asked stat
  });

  it("789:L47 (M3): the completion gauge shows the response's completeness and the profile link goes to /profile", async () => {
    const user = userEvent.setup();
    global.fetch = mockCeilingApi({
      complete: true,
      reason: "user_ended",
      questions_asked: 12,
      gaps_resolved: 4,
      completeness_score: 0.94,
    }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent("Tell me about a recent project."),
    );
    await sendAnswer(user, "Ich bin fertig");

    await waitFor(() => expect(screen.getByTestId("completion-screen")).toBeInTheDocument());
    expect(screen.getByTestId("completeness-gauge")).toHaveAttribute("data-pct", "94");
    // Was href="#" with preventDefault — a dead link.
    expect(screen.getByTestId("view-profile-link")).toHaveAttribute("href", "/profile");
  });

  it("789:L47 (M3): a completion without a score renders no gauge instead of a made-up 0 %", async () => {
    const user = userEvent.setup();
    global.fetch = mockCeilingApi({
      complete: true,
      reason: "user_ended",
      questions_asked: 3,
      gaps_resolved: 1,
    }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent("Tell me about a recent project."),
    );
    await sendAnswer(user, "fertig");

    await waitFor(() => expect(screen.getByTestId("completion-screen")).toBeInTheDocument());
    expect(screen.queryByTestId("completeness-gauge")).not.toBeInTheDocument();
  });

  it("#259 run-4 finding 9: a RESUMED session restores the real question count instead of resetting to 1", async () => {
    global.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/flow/f1/state")) {
        return {
          ok: true,
          json: async () => ({
            job_id: "j1",
            current_step: "interview",
            job_summary: { role_title: "Engineer" },
          }),
        };
      }
      if (url.includes("/api/job/j1/gaps")) return { ok: false, status: 404, json: async () => ({}) };
      if (url.includes("/api/session")) {
        return {
          ok: true,
          json: async () => ({
            session_id: "s1",
            mode: "targeted",
            first_question: "Tell me about your Kubernetes experience.",
            question: "Tell me about your Kubernetes experience.",
            estimated_questions: 7,
            hard_ceiling: 12,
            gaps_total: 3,
            gaps_remaining: 2,
            choices: null,
            resumed: true,
            questions_asked: 5,
          }),
        };
      }
      if (url.includes("/api/flow/f1/advance")) {
        return { ok: true, status: 200, json: async () => ({}), text: async () => "" };
      }
      throw new Error(`unexpected fetch: ${url}`);
    }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();

    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent(
        "Tell me about your Kubernetes experience.",
      ),
    );

    // current:5 (the server's real questions_asked) — NOT current:1, the
    // pre-#259 reset every page refresh produced despite real server-side
    // progress.
    expect(document.body.textContent).toContain('questionNumber({"current":5})');
    expect(document.body.textContent).not.toContain('"current":1,');
  });
});

// ---------------------------------------------------------------------------
// issue #256 — a failed turn (provider 503, or any other backend error) must
// never render raw backend text in the chat surface, must re-enable the
// input, and must offer a Retry affordance that re-sends the same answer.
// The pinned vector: apiErrorMessage() used to read body.detail verbatim and
// translateError()'s default branch echoed it straight into the error
// banner — fixed to translate purely from {status, code}, never backend text.
// ---------------------------------------------------------------------------

function mockRetryApi({
  messageResponses,
}: {
  messageResponses: Array<{ ok: true; body: Record<string, unknown> } | { ok: false; status: number; body: unknown }>;
}) {
  const queue = [...messageResponses];
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/api/flow/f1/state")) {
      return {
        ok: true,
        json: async () => ({ job_id: "j1", current_step: "interview", job_summary: { role_title: "Engineer" } }),
      };
    }
    if (url.includes("/api/job/j1/gaps")) {
      return { ok: false, status: 404, json: async () => ({}) };
    }
    if (url.includes("/api/session/s1/message")) {
      const next = queue.shift();
      if (!next) throw new Error("mockRetryApi: no more queued message responses");
      if (next.ok) {
        return { ok: true, status: 200, json: async () => next.body };
      }
      return { ok: false, status: next.status, json: async () => next.body };
    }
    if (url.includes("/api/session")) {
      return {
        ok: true,
        json: async () => ({
          session_id: "s1",
          mode: "targeted",
          first_question: "What is your Docker experience?",
          question: "What is your Docker experience?",
          estimated_questions: 5,
          gaps_total: 2,
          gaps_remaining: 2,
          choices: null,
          resumed: false,
        }),
      };
    }
    if (url.includes("/api/flow/f1/advance")) {
      return { ok: true, status: 200, json: async () => ({}), text: async () => "" };
    }
    throw new Error(`unexpected fetch: ${url} ${init?.method ?? "GET"}`);
  });
}

describe("InterviewPage failed-turn recovery (#256)", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("never renders the raw provider payload — translates a structured provider_unavailable error, re-enables the input, and Retry re-sends the same answer", async () => {
    const user = userEvent.setup();
    const rawProviderText = "mistralai/mistral-large-latest is temporarily unavailable — do not show me";
    global.fetch = mockRetryApi({
      messageResponses: [
        {
          ok: false,
          status: 503,
          body: { detail: { error_code: "provider_unavailable", message: rawProviderText } },
        },
        { ok: true, body: { complete: false, question: "Tell me about Kubernetes.", gaps_remaining: 1 } },
      ],
    }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent("What is your Docker experience?"),
    );

    await sendAnswer(user, "I have used Docker for 3 years.");

    // The raw provider payload must never appear anywhere in the DOM.
    await waitFor(() => expect(screen.getByTestId("retry-answer-button")).toBeInTheDocument());
    expect(document.body.textContent).not.toContain(rawProviderText);

    // The input must be re-enabled (not permanently disabled) after the failure.
    const textarea = screen.getByTestId("answer-textarea") as HTMLTextAreaElement;
    expect(textarea).not.toBeDisabled();

    // A Retry affordance must be present.
    const retryButton = await screen.findByTestId("retry-answer-button");
    await user.click(retryButton);

    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent("Tell me about Kubernetes."),
    );
  });

  it("R2-13: an answer the server could not save goes back into the composer, with the not-saved notice and no follow-up", async () => {
    const user = userEvent.setup();
    const answerText = "Since March I am also Team Lead Payments at Acme.";
    global.fetch = mockRetryApi({
      messageResponses: [
        {
          ok: false,
          status: 503,
          body: {
            detail: {
              error_code: "answer_not_saved",
              turn_state: "not_saved",
              message: "Your answer could not be saved. Please send it again.",
            },
          },
        },
        { ok: true, body: { complete: false, question: "Tell me about Kubernetes.", gaps_remaining: 1 } },
      ],
    }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent("What is your Docker experience?"),
    );

    await sendAnswer(user, answerText);

    // The notice is the UI's own copy for the code, never the backend message.
    await waitFor(() => expect(screen.getByTestId("turn-error")).toHaveTextContent("answerNotSaved"));
    expect(document.body.textContent).not.toContain("Please send it again");
    // The text is back in the composer, word for word, and editable.
    const textarea = screen.getByTestId("answer-textarea") as HTMLTextAreaElement;
    expect(textarea.value).toBe(answerText);
    expect(textarea).not.toBeDisabled();
    // Not-saved is not a generic failure: the composer IS the retry, no second button.
    expect(screen.queryByTestId("retry-answer-button")).not.toBeInTheDocument();
    // The question on screen still stands — no follow-up was asked.
    expect(screen.getByTestId("interview-question")).toHaveTextContent("What is your Docker experience?");

    // Sending again is an ordinary turn.
    await user.click(screen.getByTestId("send-button"));
    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent("Tell me about Kubernetes."),
    );
    expect(screen.queryByTestId("turn-error")).not.toBeInTheDocument();
  });

  it("Q4 (g): an unchanged bridge opening comes back into the composer with its own notice and no retry button", async () => {
    const user = userEvent.setup();
    const opening = "Mengenprognosen in der Personaleinsatzplanung als Schichtleiter:";
    global.fetch = mockRetryApi({
      messageResponses: [
        {
          ok: false,
          status: 422,
          body: {
            detail: {
              error_code: "answer_is_opening",
              turn_state: "not_saved",
              message: "This answer is only the offered opening. Finish the sentence in your own words.",
            },
          },
        },
        { ok: true, body: { complete: false, question: "Tell me about Kubernetes.", gaps_remaining: 1 } },
      ],
    }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent("What is your Docker experience?"),
    );

    await sendAnswer(user, opening);

    await waitFor(() => expect(screen.getByTestId("turn-error")).toHaveTextContent("answerIsOpening"));
    expect(document.body.textContent).not.toContain("Finish the sentence in your own words");
    const textarea = screen.getByTestId("answer-textarea") as HTMLTextAreaElement;
    expect(textarea.value).toBe(opening);
    expect(screen.queryByTestId("retry-answer-button")).not.toBeInTheDocument();
    expect(screen.getByTestId("interview-question")).toHaveTextContent("What is your Docker experience?");
  });

  it("never renders a raw Python exception string leaked as a bare-string detail (defense in depth, any status)", async () => {
    const user = userEvent.setup();
    const rawExceptionText = "'NoneType' object is not subscriptable";
    global.fetch = mockRetryApi({
      messageResponses: [
        { ok: false, status: 500, body: { detail: rawExceptionText } },
        { ok: true, body: { complete: false, question: "Tell me about Kubernetes.", gaps_remaining: 1 } },
      ],
    }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent("What is your Docker experience?"),
    );

    await sendAnswer(user, "I have used Docker for 3 years.");

    await waitFor(() => expect(screen.getByTestId("retry-answer-button")).toBeInTheDocument());
    expect(document.body.textContent).not.toContain(rawExceptionText);
    expect(screen.getByTestId("answer-textarea")).not.toBeDisabled();
  });

  it("session-creation failure shows a Retry affordance instead of silently wedging the interview forever", async () => {
    const user = userEvent.setup();
    let sessionCallCount = 0;
    global.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.includes("/api/flow/f1/state")) {
        return {
          ok: true,
          json: async () => ({ job_id: "j1", current_step: "interview", job_summary: { role_title: "Engineer" } }),
        };
      }
      if (url.includes("/api/job/j1/gaps")) {
        return { ok: false, status: 404, json: async () => ({}) };
      }
      if (url.includes("/api/session")) {
        sessionCallCount += 1;
        if (sessionCallCount === 1) {
          return {
            ok: false,
            status: 503,
            json: async () => ({
              detail: { error_code: "provider_unavailable", message: "raw provider text — must not render" },
            }),
          };
        }
        return {
          ok: true,
          json: async () => ({
            session_id: "s1",
            mode: "targeted",
            first_question: "What is your Docker experience?",
            question: "What is your Docker experience?",
            estimated_questions: 5,
            gaps_total: 2,
            gaps_remaining: 2,
            choices: null,
            resumed: false,
          }),
        };
      }
      if (url.includes("/api/flow/f1/advance")) {
        return { ok: true, status: 200, json: async () => ({}), text: async () => "" };
      }
      throw new Error(`unexpected fetch: ${url}`);
    }) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();

    const retryButton = await screen.findByTestId("retry-session-button");
    expect(document.body.textContent).not.toContain("raw provider text — must not render");

    await user.click(retryButton);
    await settled();

    await waitFor(() =>
      expect(screen.getByTestId("interview-question")).toHaveTextContent("What is your Docker experience?"),
    );
    expect(sessionCallCount).toBe(2);
  });
});
const ms = (pairs: [string, "covered" | "partial" | "gap" | "declined"][]) =>
  pairs.map(([member, status]) => ({ member, status }));

function toneCluster(id: string, category: "B" | "C", over: Partial<GapCluster>): GapCluster {
  return {
    id,
    label: `Cluster ${id}`,
    category,
    gaps: [],
    jd_skills: [],
    jd_context: "",
    outcome: { asked: 1, covered: [], declined: [], session_ids: ["s0"] },
    coverage: "partly_covered",
    budget_remaining: 1,
    member_statuses: [],
    ...over,
  };
}

// ---------------------------------------------------------------------------
// Hazelnut build 3, #789 (UX audit 2026-10-20) — first contact with the
// interview: ONE open-requirement number (ruling F1-2).
// ---------------------------------------------------------------------------

const LEDGER = (gapStatus: "gap" | "direct") => [
  { concept: "Produktionsverantwortung", fit_weight: 1, status: gapStatus },
  { concept: "MES", fit_weight: 1, status: "gap" },
  { concept: "Lean", fit_weight: 1, status: "partial" },
  { concept: "SAP", fit_weight: 1, status: "direct" },
  { concept: "IFS/BRC", fit_weight: 1, status: "denied" },
  // keyword-only ATS term: not a requirement, never counted
  { concept: "PP/MM", fit_weight: 0, status: "gap" },
];

const F1_CLUSTERS: GapCluster[] = [
  toneCluster("q1", "C", {
    label: "Qualität und Standards",
    coverage: "declined",
    outcome: { asked: 1, covered: ["ISO 9001"], declined: ["IFS/BRC"], session_ids: ["s0"] },
    member_statuses: ms([["IFS/BRC", "declined"], ["ISO 9001", "covered"]]),
    jd_skills: ["IFS/BRC", "ISO 9001"],
  }),
  toneCluster("p1", "C", {
    label: "Produktion",
    coverage: "open",
    gaps: ["PP/MM", "Produktionsverantwortung", "MES"],
    outcome: { asked: 0, covered: [], declined: [], session_ids: [] },
    // lead G: PP/MM is a posting TERM (fit_weight 0) — `requirement: false`
    member_statuses: [
      { member: "PP/MM", status: "gap", requirement: false },
      ...ms([["Produktionsverantwortung", "gap"], ["MES", "gap"]]),
    ],
  }),
];

function mockF1Api(opts: {
  resumed?: boolean;
  questionsAsked?: number;
  messageResponses?: Record<string, unknown>[];
  clusters?: GapCluster[];
}) {
  const queue = [...(opts.messageResponses ?? [])];
  let gapsReads = 0;
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/api/flow/f1/state")) {
      return {
        ok: true,
        json: async () => ({ job_id: "j1", current_step: "interview", job_summary: { role_title: "Leiter Operations" } }),
      };
    }
    if (url.includes("/api/job/j1/gaps")) {
      gapsReads += 1;
      // the first read is the page load; every later read follows a turn
      // that closed "Produktionsverantwortung" in the ledger
      const ledger = LEDGER(gapsReads === 1 ? "gap" : "direct");
      return {
        ok: true,
        json: async () => ({
          id: "ga1",
          match_score: 0.44,
          gap_clusters: opts.clusters ?? F1_CLUSTERS,
          keyword_ledger: ledger,
          category_c: ["Produktionsverantwortung", "MES"],
        }),
      };
    }
    if (url.includes("/api/session/s1/message")) {
      const next = queue.shift();
      if (!next) throw new Error("mockF1Api: no more queued message responses");
      return { ok: true, json: async () => next };
    }
    if (url.includes("/api/session")) {
      return {
        ok: true,
        json: async () => ({
          session_id: "s1",
          mode: "targeted",
          first_question: "Wie verantwortest du die Produktion?",
          question: "Wie verantwortest du die Produktion?",
          estimated_questions: 12,
          hard_ceiling: 18,
          gaps_total: 2,
          gaps_remaining: 2,
          choices: null,
          resumed: opts.resumed ?? false,
          questions_asked: opts.questionsAsked ?? 1,
          current_gap_id: "p1",
          addressed_gap_ids: [],
        }),
      };
    }
    if (url.includes("/api/flow/f1/advance")) {
      return { ok: true, status: 200, json: async () => ({}), text: async () => "" };
    }
    throw new Error(`unexpected fetch: ${url} ${init?.method ?? "GET"}`);
  });
  return { fn, gapsReads: () => gapsReads };
}

describe("the first question at once (#890), one count (#789)", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("#890: a fresh session shows its first question at once, with the line and the closed link above it", async () => {
    global.fetch = mockF1Api({}).fn as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    expect(await screen.findByTestId("interview-question")).toHaveTextContent("Wie verantwortest du die Produktion?");
    const notice = screen.getByTestId("start-notice");
    expect(notice).toHaveTextContent("startLine");
    expect(screen.queryByTestId("start-notice-details")).not.toBeInTheDocument();
    expect(notice.compareDocumentPosition(screen.getByTestId("question-card"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(screen.getByTestId("answer-textarea")).toBeEnabled();
  });

  it("#890: what is asked, what is stored and what a no does stand behind the link", async () => {
    global.fetch = mockF1Api({}).fn as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    const toggle = await screen.findByTestId("start-notice-toggle");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    const details = screen.getByTestId("start-notice-details");
    for (const key of ["startAskedBody", "startStoredBody", "startNoBody"]) expect(details).toHaveTextContent(key);
    expect(screen.getByTestId("start-notice-toggle")).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(screen.getByTestId("start-notice-toggle"));
    expect(screen.queryByTestId("start-notice-details")).not.toBeInTheDocument();
  });

  it("#890: after the first answer the line goes, the link and its text stay reachable", async () => {
    const user = userEvent.setup();
    global.fetch = mockF1Api({
      messageResponses: [
        { complete: false, question: "Und MES?", gaps_remaining: 2, current_gap_id: "p1", addressed_gap_ids: [], completeness_score: null },
      ],
    }).fn as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await sendAnswer(user, "Ja, drei Linien.");
    await waitFor(() => expect(screen.getByTestId("interview-question")).toHaveTextContent("Und MES?"));
    expect(screen.getByTestId("start-notice")).not.toHaveTextContent("startLine");
    fireEvent.click(screen.getByTestId("start-notice-toggle"));
    expect(screen.getByTestId("start-notice-details")).toHaveTextContent("startStoredBody");
  });

  it("#890: a resumed session shows the question with the link only", async () => {
    global.fetch = mockF1Api({ resumed: true, questionsAsked: 4 }).fn as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await screen.findByTestId("interview-question");
    expect(screen.getByTestId("start-notice")).toHaveAttribute("data-compact", "true");
    expect(screen.getByTestId("start-notice-toggle")).toBeInTheDocument();
  });

  it("#890: the topic number counts the topics this session walks, not one already settled", async () => {
    global.fetch = mockF1Api({}).fn as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    // F1_CLUSTERS: "Qualität und Standards" was declined before, "Produktion" is asked.
    await waitFor(() =>
      expect(screen.getByTestId("interview-current-topic")).toHaveTextContent(
        'currentTopicOf({"current":1,"total":1,"label":"Produktion"})',
      ),
    );
  });

  it("the header shows ONE number — the ledger's open requirements — and it moves after a turn", async () => {
    const user = userEvent.setup();
    const api = mockF1Api({
      messageResponses: [
        { complete: false, question: "Und MES?", gaps_remaining: 2, current_gap_id: "p1", addressed_gap_ids: [], completeness_score: null },
      ],
    });
    global.fetch = api.fn as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();

    await waitFor(() =>
      expect(screen.getByTestId("interview-open-count")).toHaveTextContent('openRequirements({"count":2})'),
    );
    // never the session's theme counter, never "1 of up to 18"
    expect(document.body.textContent).not.toContain("gapsRemaining");
    expect(document.body.textContent).not.toContain("questionOf");
    expect(screen.getByTestId("interview-current-topic")).toHaveTextContent('"label":"Produktion"})');

    await sendAnswer(user, "Ich leite zwei Fertigungsbereiche.");

    await waitFor(() =>
      expect(screen.getByTestId("interview-open-count")).toHaveTextContent('openRequirements({"count":1})'),
    );
    expect(api.gapsReads()).toBeGreaterThanOrEqual(2);
  });
});

describe("787:205 — a long wait says so", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    Element.prototype.scrollIntoView = vi.fn();
  });
  afterEach(() => vi.useRealTimers());

  it("a turn pending past 25 s shows the 'takes longer' state with the elapsed seconds; none before", async () => {
    const base = mockCeilingApi({});
    global.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes("/api/session/s1/message")) return new Promise(() => {});
      return base(input, init);
    }) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() => expect(screen.getByTestId("interview-question")).toBeInTheDocument());
    fireEvent.change(screen.getByTestId("answer-textarea"), { target: { value: "Meine Antwort" } });
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "Date"] });
    fireEvent.click(screen.getByTestId("send-button"));
    expect(screen.queryByTestId("turn-slow")).not.toBeInTheDocument();
    await act(async () => void vi.advanceTimersByTime(10_000));
    expect(screen.queryByTestId("turn-slow")).not.toBeInTheDocument();
    await act(async () => void vi.advanceTimersByTime(20_000));
    expect(screen.getByTestId("turn-slow").textContent).toContain('turnSlow({"seconds":30})');
  });
});
// #789 "numbers that agree": the interview's duration is ONE phrase on every
// surface that names it: the gaps CTA hint and the line above the first question.
import deCatalog from "@/messages/de.json";
import enCatalog from "@/messages/en.json";
describe("#789 one interview duration across first contact", () => {
  it.each([["de", deCatalog], ["en", enCatalog]] as const)("%s: gaps hint and start line say the same 10 to 20", (_l, c) => {
    const cat = c as unknown as Record<string, Record<string, string>>;
    for (const v of [cat.gaps.gapInterviewHintCount, cat.interview.startLine]) {
      expect(v).toMatch(/10(–| bis | to )20/);
    }
  });
});

describe("#787 L7 — the question number is the server's gap-question count", () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("a confirmation turn the server does not count leaves 'Frage N' where it was", async () => {
    const user = userEvent.setup();
    global.fetch = mockClusterApi([
      // a skill-merge confirmation turn: questions_asked unchanged (1)
      { complete: false, question: "Is SAP PP the same as SAP?", current_gap_id: "c1", addressed_gap_ids: [], questions_asked: 1 },
      { complete: false, question: "Tell me about Docker.", current_gap_id: "c2", addressed_gap_ids: ["c1"], questions_asked: 2 },
    ]) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() => screen.getByTestId("interview-question-number"));
    expect(screen.getByTestId("interview-question-number").textContent).toContain('"current":1');

    await sendAnswer(user, "Yes, three years.");
    await waitFor(() => expect(screen.getByTestId("interview-question")).toHaveTextContent("SAP PP"));
    expect(screen.getByTestId("interview-question-number").textContent).toContain('"current":1');

    await sendAnswer(user, "Same thing.");
    await waitFor(() => expect(screen.getByTestId("interview-question")).toHaveTextContent("Docker"));
    expect(screen.getByTestId("interview-question-number").textContent).toContain('"current":2');
  });
});

// MD3-1 (adversarial A-5, build-2 F-B) — an unsent answer is a draft: the
// shell nav, the browser back button and a reload ask first, the section
// editor's guard.
describe("Hazelnut b3 MD3-1 — unsent interview answer", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    Element.prototype.scrollIntoView = vi.fn();
  });

  function unloadPrevented(): boolean {
    const e = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(e);
    return e.defaultPrevented;
  }

  async function typeDraft(text: string) {
    global.fetch = mockF1Api({}).fn as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    fireEvent.change(screen.getByTestId("answer-textarea"), { target: { value: text } });
  }

  it("no draft, no guard: reload and the shell nav pass", async () => {
    global.fetch = mockF1Api({}).fn as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    expect(unloadPrevented()).toBe(false);
    const push = vi.fn();
    guardedNavigate("/dashboard", push);
    expect(push).toHaveBeenCalledWith("/dashboard");
    expect(screen.queryByTestId("edit-unsaved-dialog")).not.toBeInTheDocument();
  });

  it("a typed answer holds a reload (beforeunload)", async () => {
    await typeDraft("Ich habe die Linie 3 geführt");
    await waitFor(() => expect(unloadPrevented()).toBe(true));
  });

  it("the shell nav asks; stay keeps the answer, discard follows the link", async () => {
    await typeDraft("Ich habe die Linie 3 geführt");
    const push = vi.fn();
    act(() => guardedNavigate("/dashboard", push));
    expect(push).not.toHaveBeenCalled();
    const dialog = await screen.findByTestId("edit-unsaved-dialog");
    expect(dialog.textContent).toContain("unsavedAnswerTitle");
    expect(dialog.textContent).toContain("unsavedAnswerBody");
    fireEvent.click(screen.getByTestId("edit-unsaved-stay"));
    expect(screen.getByTestId("answer-textarea")).toHaveValue("Ich habe die Linie 3 geführt");
    expect(mockPush).not.toHaveBeenCalled();

    act(() => guardedNavigate("/dashboard", push));
    fireEvent.click(await screen.findByTestId("edit-unsaved-discard"));
    expect(mockPush).toHaveBeenCalledWith("/dashboard");
  });

  it("the browser back button asks (popstate on the guard entry)", async () => {
    await typeDraft("Ich habe die Linie 3 geführt");
    await waitFor(() => expect(unloadPrevented()).toBe(true));
    act(() => {
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(await screen.findByTestId("edit-unsaved-dialog")).toBeInTheDocument();
  });

  it("a whitespace-only answer is not a draft", async () => {
    await typeDraft("   ");
    expect(unloadPrevented()).toBe(false);
  });
});

// R2-10 (ruling F1-2, lead G hunk): the completion screen says what the ONE
// open count says — never "Gaps Closed!" next to open requirements (round 2:
// Marcus "Lücken geschlossen!" + "7 Geschlossene Lücken" with 5 of 12 open).
describe("R2-10 — the completion screen agrees with the open count", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    Element.prototype.scrollIntoView = vi.fn();
  });

  function withLedger(open: number) {
    const ledger = [
      { concept: "Python", fit_weight: 1, status: "direct", surface_forms: ["Python"] },
      ...Array.from({ length: open }, (_, i) => ({
        concept: `Req${i}`, fit_weight: 1, status: "gap", surface_forms: [`Req${i}`],
      })),
      // A keyword-only posting term is not a requirement — never counted.
      { concept: "E-commerce", fit_weight: 0, status: "gap", surface_forms: ["E-commerce"] },
    ];
    const base = mockCeilingApi({
      complete: true,
      reason: "gaps_resolved",
      questions_asked: 11,
      gaps_resolved: 7,
      completeness_score: 0.8,
    });
    return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes("/api/job/j1/gaps")) {
        return {
          ok: true,
          json: async () => ({
            id: "ga1", match_score: 0.5, category_a: [], category_b: [], category_c: [],
            gap_clusters: [], keyword_ledger: ledger,
          }),
        };
      }
      return base(input, init);
    });
  }

  it("with requirements still open: names the topics, shows the open count, never 'closed'", async () => {
    const user = userEvent.setup();
    global.fetch = withLedger(5) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() => expect(screen.getByTestId("interview-question")).toBeInTheDocument());
    await sendAnswer(user, "Done.");

    await waitFor(() => expect(screen.getByTestId("completion-screen")).toBeInTheDocument());
    expect(screen.getByRole("heading", { level: 2 }).textContent).toBe("reasonGapsResolved");
    await waitFor(() =>
      expect(screen.getByTestId("completion-open-count").textContent).toContain("5"),
    );
    expect(document.body.textContent).toContain('completionOpenRequirements({"count":5})');
    expect(document.body.textContent).not.toContain("gapsResolved");
    expect(screen.queryByText("7")).not.toBeInTheDocument(); // topics walked is not shown as "closed"
  });

  it("787:207 — names the open requirements it counts, and shows the profile page's completeness", async () => {
    const user = userEvent.setup();
    const inner = withLedger(2);
    // the turn says 0.52 (the audit's end screen); the profile health says 0.92
    global.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).includes("/api/profile/health")) {
        return { ok: true, json: async () => ({ issues: [], completeness: { score: 0.92 } }) };
      }
      return inner(input, init);
    }) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() => expect(screen.getByTestId("interview-question")).toBeInTheDocument());
    await sendAnswer(user, "Done.");

    await waitFor(() => expect(screen.getByTestId("completion-screen")).toBeInTheDocument());
    const names = await screen.findByTestId("completion-open-names");
    expect(names.textContent).toContain('"names":"Req0, Req1"');
    expect(names.textContent).not.toContain("E-commerce"); // a posting term is not a requirement
    await waitFor(() => expect(screen.getByTestId("completeness-gauge")).toHaveAttribute("data-pct", "92"));
  });

  it("787:207 — no open names line when nothing is open", async () => {
    const user = userEvent.setup();
    global.fetch = withLedger(0) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() => expect(screen.getByTestId("interview-question")).toBeInTheDocument());
    await sendAnswer(user, "Done.");
    await waitFor(() => expect(screen.getByTestId("completion-screen")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByTestId("completion-open-count").textContent).toContain("0"));
    expect(screen.queryByTestId("completion-open-names")).not.toBeInTheDocument();
  });

  it("with nothing open: says no requirement is open", async () => {
    const user = userEvent.setup();
    global.fetch = withLedger(0) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await waitFor(() => expect(screen.getByTestId("interview-question")).toBeInTheDocument());
    await sendAnswer(user, "Done.");

    await waitFor(() => expect(screen.getByTestId("completion-screen")).toBeInTheDocument());
    await waitFor(() =>
      expect(screen.getByRole("heading", { level: 2 }).textContent).toBe("reasonNoneOpen"),
    );
    expect(screen.getByTestId("completion-open-count").textContent).toContain("0");
  });
});

describe("787:215 — a profile check is not counted as a question", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    Element.prototype.scrollIntoView = vi.fn();
  });

  it("labels a confirmation turn as a profile check and returns to 'Frage N' after it", async () => {
    const user = userEvent.setup();
    global.fetch = mockClusterApi([
      {
        complete: false,
        question: "Is SAP PP the same as your SAP entry?",
        gaps_remaining: 3,
        questions_asked: 2,
        current_gap_id: "c1",
        addressed_gap_ids: [],
        pending_confirmations: [{ question: "Is SAP PP the same as your SAP entry?", options: ["Yes", "No"] }],
      },
      {
        complete: false,
        question: "Tell me about Docker.",
        gaps_remaining: 2,
        questions_asked: 3,
        current_gap_id: "c2",
        addressed_gap_ids: ["c1"],
      },
    ]) as unknown as typeof fetch;

    render(<InterviewPage params={fulfilledParams("f1")} />);
    await settled();
    await sendAnswer(user, "We use GCP extensively.");
    await waitFor(() =>
      expect(screen.getByTestId("interview-question-number")).toHaveTextContent("confirmationLabel"),
    );
    expect(screen.getByTestId("interview-question-number")).not.toHaveTextContent("questionNumber");

    await sendAnswer(user, "Yes, the same.");
    await waitFor(() =>
      expect(screen.getByTestId("interview-question-number")).toHaveTextContent('questionNumber({"current":3})'),
    );
  });
});

// ---------------------------------------------------------------------------
// #890, RULING small-1 = C / small-4 = A — one column, two closed answers
// ---------------------------------------------------------------------------

describe("#890 — closed answers on the question screen", () => {
  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
  });
  afterEach(() => document.getElementById("topbar-action-slot")?.remove());

  function api(message: Record<string, unknown> | number, closed: string[] = ["does_not_apply", "skip"], stillOpen: string[] = []) {
    const base = mockF1Api({ messageResponses: typeof message === "number" ? [] : [message] }).fn;
    return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/take-back-no"))
        return { ok: true, json: async () => ({ concept: "MES", remaining: [], asked_again: true }) };
      if (typeof message === "number" && url.includes("/message"))
        return { ok: false, status: message, json: async () => ({ detail: "question_changed" }) };
      const res = await base(input, init);
      if (url.endsWith("/api/session")) {
        const body = (await res.json()) as Record<string, unknown>;
        return { ...res, json: async () => ({ ...body, closed_answers: closed, closed_no_open: stillOpen }) };
      }
      return res;
    });
  }
  const posted = (f: ReturnType<typeof api>, end: string) =>
    f.mock.calls.filter(([u]) => String(u).endsWith(end)).map(([, i]) => JSON.parse(String(i?.body)));
  const NEXT = {
    complete: false, question: "Und SAP?", gaps_remaining: 1, current_gap_id: "p1", addressed_gap_ids: [],
    closed_answers: ["skip"],
  };

  it("has no side panel; 'I am done' sits in the top bar's slot", async () => {
    const slot = document.createElement("div");
    slot.id = "topbar-action-slot";
    document.body.appendChild(slot);
    global.fetch = api(NEXT) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    await screen.findByTestId("interview-question");
    expect(slot.querySelector('[data-testid="done-button"]')).not.toBeNull();
    expect(document.querySelector("aside")).toBeNull();
    fireEvent.click(screen.getByTestId("done-button"));
    expect(screen.getByTestId("done-confirm")).toBeInTheDocument();
  });

  it("ending with a typed answer asks first; staying keeps it, discarding ends (F-7)", async () => {
    const f = api({ complete: true, reason: "user_ended", questions_asked: 0, completeness_score: 0.5 });
    global.fetch = f as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    const field = await screen.findByTestId("answer-textarea");
    fireEvent.change(field, { target: { value: "Ich habe" } });
    fireEvent.click(screen.getByTestId("done-button"));
    fireEvent.click(screen.getByText("endInterview"));
    expect(screen.getByTestId("edit-unsaved-dialog")).toHaveTextContent("unsavedAnswerEndBody");
    expect(posted(f, "/message")).toEqual([]);
    fireEvent.click(screen.getByTestId("edit-unsaved-stay"));
    expect(screen.queryByTestId("edit-unsaved-dialog")).not.toBeInTheDocument();
    expect(field).toHaveValue("Ich habe");
    fireEvent.click(screen.getByTestId("done-button"));
    fireEvent.click(screen.getByText("endInterview"));
    fireEvent.click(screen.getByTestId("edit-unsaved-discard"));
    await screen.findByTestId("completion-screen");
    expect(posted(f, "/message")).toEqual([{ message: "done" }]);
  });

  it("ending with an empty field asks nothing more", async () => {
    const f = api({ complete: true, reason: "user_ended", questions_asked: 0, completeness_score: 0.5 });
    global.fetch = f as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.click(await screen.findByTestId("done-button"));
    fireEvent.click(screen.getByText("endInterview"));
    await screen.findByTestId("completion-screen");
  });

  it("a page without the bar still offers 'I am done'", async () => {
    global.fetch = api(NEXT) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    expect(await screen.findByTestId("done-button")).toBeInTheDocument();
  });

  it("'skip' is sent as an action with the question it answers, never as a word", async () => {
    const f = api({ ...NEXT, closed_answer_recorded: { answer: "skip", concepts: [] } });
    global.fetch = f as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.click(await screen.findByTestId("skip-button"));
    await waitFor(() => expect(screen.getByTestId("interview-question")).toHaveTextContent("Und SAP?"));
    expect(posted(f, "/message")).toEqual([
      { closed_answer: "skip", question: "Wie verantwortest du die Produktion?" },
    ]);
    expect(screen.queryByTestId("closed-no-receipt")).not.toBeInTheDocument();
    // the next question offers only what the server says
    expect(screen.queryByTestId("does-not-apply-button")).not.toBeInTheDocument();
    expect(screen.getByTestId("skip-button")).toBeInTheDocument();
  });

  it("'does not apply' lists each noted requirement; one is taken back on its own", async () => {
    const f = api({ ...NEXT, closed_answer_recorded: { answer: "does_not_apply", concepts: ["MES", "SAP"] } });
    global.fetch = f as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.click(await screen.findByTestId("does-not-apply-button"));
    const items = await screen.findAllByTestId("closed-no-item");
    expect(items.map((i) => i.textContent)).toEqual(["MEScloseNo", "SAPcloseNo"].map((x) => x.replace("closeNo", "closedNoTakeBack")));
    fireEvent.click(items[0].querySelector("button")!);
    await waitFor(() => expect(items[0]).toHaveTextContent("closedNoTakenBack"));
    expect(items[0]).toHaveTextContent("closedNoAskedAgain");
    expect(items[1].querySelector("button")).not.toBeNull();
    expect(posted(f, "/take-back-no")).toEqual([{ concept: "MES" }]);
  });

  it("the receipt is there again after a reload, until the next answer", async () => {
    const f = api(NEXT, ["skip"], ["SAP"]);
    global.fetch = f as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    const item = await screen.findByTestId("closed-no-item");
    expect(item).toHaveTextContent("SAP");
    fireEvent.click(item.querySelector("button")!);
    await waitFor(() => expect(item).toHaveTextContent("closedNoTakenBack"));
    expect(posted(f, "/take-back-no")).toEqual([{ concept: "SAP" }]);
    fireEvent.click(screen.getByTestId("skip-button"));
    await waitFor(() => expect(screen.queryByTestId("closed-no-receipt")).not.toBeInTheDocument());
  });

  it("the receipt is on the end screen when the click ended the interview", async () => {
    global.fetch = api({
      complete: true, reason: "gaps_resolved", questions_asked: 1, completeness_score: 0.5,
      closed_answer_recorded: { answer: "does_not_apply", concepts: ["MES"] },
    }) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.click(await screen.findByTestId("does-not-apply-button"));
    const end = await screen.findByTestId("completion-screen");
    expect(end.querySelector('[data-testid="closed-no-item"]')).toHaveTextContent("MES");
  });

  it("a no in words lists what it closed, one line per no; the answer still counts (F-3)", async () => {
    const f = api({
      complete: true, reason: "gaps_resolved", questions_asked: 4, completeness_score: 0.5,
      closed_no_open: ["MES", "SAP"], closed_no_requirements: { MES: ["MES-Systeme", "Industrie 4.0"] },
    });
    global.fetch = f as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.change(await screen.findByTestId("answer-textarea"), { target: { value: "Nein, nie mit MES." } });
    fireEvent.click(screen.getByTestId("send-button"));
    const items = await screen.findAllByTestId("closed-no-item");
    expect(items.map((i) => i.textContent)).toEqual([
      'MESclosedNoCloses({"list":"MES-Systeme, Industrie 4.0"})closedNoTakeBack', "SAPclosedNoTakeBack",
    ]);
    fireEvent.click(items[0].querySelector("button")!);
    await waitFor(() => expect(items[0]).toHaveTextContent("closedNoTakenBack"));
    expect(posted(f, "/take-back-no")).toEqual([{ concept: "MES" }]);
    expect(screen.getByTestId("completion-screen")).toHaveTextContent("4questionsAnswered");
  });

  it("every no in words is on the next screen, also one that closes nothing yet (RP-1)", async () => {
    const f = api({ ...NEXT, closed_no_open: ["MES-Systeme", "Schichtübergabe"], closed_no_requirements: {} });
    global.fetch = f as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.change(await screen.findByTestId("answer-textarea"), { target: { value: "Nein, nie mit MES." } });
    fireEvent.click(screen.getByTestId("send-button"));
    const items = await screen.findAllByTestId("closed-no-item");
    expect(items.map((i) => i.textContent)).toEqual([
      "MES-SystemeclosedNoTakeBack", "SchichtübergabeclosedNoTakeBack",
    ]);
    expect(screen.queryByTestId("closed-no-requirements")).not.toBeInTheDocument();
    expect(screen.queryByTestId("completion-screen")).not.toBeInTheDocument();
  });

  it("taking it back on the end screen: summary, count and headline follow (F-2)", async () => {
    const f = api({
      complete: true, reason: "gaps_resolved", questions_asked: 4, completeness_score: 0.5,
      closed_answer_recorded: { answer: "does_not_apply", concepts: ["MES"] },
    });
    global.fetch = f as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.click(await screen.findByTestId("does-not-apply-button"));
    const end = await screen.findByTestId("completion-screen");
    expect(end).toHaveTextContent("4questionsAnswered");
    const reads = () => f.mock.calls.filter(([u]) => String(u).includes("/api/profile/changes/summary")).length;
    await waitFor(() => expect(reads()).toBe(1));
    fireEvent.click(end.querySelector('[data-testid="closed-no-item"] button')!);
    await waitFor(() => expect(reads()).toBe(2));
    expect(end).toHaveTextContent("3questionsAnswered");
    expect(end).toHaveTextContent("reasonWithSkipped");
  });

  it("after a skip the end screen does not say every topic was talked through", async () => {
    global.fetch = api({
      complete: true, reason: "gaps_resolved", questions_asked: 0, completeness_score: 0.5,
      closed_answer_recorded: { answer: "skip", concepts: [] },
    }) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.click(await screen.findByTestId("skip-button"));
    expect(await screen.findByTestId("completion-screen")).toHaveTextContent("reasonWithSkipped");
  });

  it("a typed answer blocks both buttons, so no text is lost", async () => {
    global.fetch = api(NEXT) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.change(await screen.findByTestId("answer-textarea"), { target: { value: "Ich habe" } });
    expect(screen.getByTestId("skip-button")).toBeDisabled();
    expect(screen.getByTestId("does-not-apply-button")).toBeDisabled();
  });

  it("a click the server refuses because the question changed says so, without a retry button", async () => {
    global.fetch = api(409) as unknown as typeof fetch;
    render(<InterviewPage params={fulfilledParams("f1")} />);
    fireEvent.click(await screen.findByTestId("does-not-apply-button"));
    expect(await screen.findByTestId("turn-error")).toHaveTextContent("questionChanged");
    expect(screen.queryByTestId("retry-answer-button")).not.toBeInTheDocument();
  });
});
