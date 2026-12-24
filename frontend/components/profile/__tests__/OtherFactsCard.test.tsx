// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// TF-6 (ADR-099 cl. 11 am. 2026-12-23) — the other facts of a typed dispute
// reply: the card shows only when the reply carried some, and its two buttons
// send only yes or no. Synthetic data.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { ProfileReviewDrawer } from "../ProfileReviewDrawer";
import { withIntl } from "@/lib/test-utils/with-intl";
import type { CurrentConflict } from "@/lib/profile-review";

vi.mock("@/lib/profile-review", async (orig) => {
  const actual = await orig<typeof import("@/lib/profile-review")>();
  return {
    ...actual,
    startReview: vi.fn(),
    answerWithOutcome: vi.fn(),
    answerWithText: vi.fn(),
    requestMergeProposal: vi.fn(),
    answerOtherFacts: vi.fn(),
  };
});
vi.mock("@/lib/profile-merge", () => ({ undoLastMerge: vi.fn() }));

import { answerOtherFacts, answerWithOutcome, answerWithText, startReview } from "@/lib/profile-review";

const startMock = vi.mocked(startReview);
const textMock = vi.mocked(answerWithText);
const outcomeMock = vi.mocked(answerWithOutcome);
const factsMock = vi.mocked(answerOtherFacts);

const FACT_1 = "Parallel war ich von 2021-03 bis 2022-02 Tutor an der Fernhochschule Nord.";
const FACT_2 = "Die IHK-Prüfung habe ich am 2022-05-12 bestanden.";

const DATE_CONFLICT: CurrentConflict = {
  conflict_id: "c-end",
  shape: "scalar",
  outcomes: ["keep_current", "take_new", "keep_both"],
  entity_label: "Head of Data @ Lumen Logistik",
  section: "work_experience",
  field: "end_date",
  existing_value_display: "06/2023",
  incoming_value_display: "09/2023",
  incoming_source: "cv_upload",
};

const NEXT = { ...DATE_CONFLICT, conflict_id: "c-next", field: "start_date" };

function startOnDispute() {
  startMock.mockResolvedValue({
    choices: null,
    follow_up_used: false,
    session_id: "s1",
    first_question: "Two values, which is correct?",
    gaps_total: 2,
    gaps_remaining: 2,
    current_conflict: DATE_CONFLICT,
  });
}

function replyWith(otherFacts: string[] | undefined) {
  textMock.mockResolvedValue({
    choices: null,
    follow_up_used: false,
    complete: false,
    question: null,
    gaps_remaining: 1,
    current_conflict: NEXT,
    current_gap_id: "conflict:c-next",
    interpreted: { outcome: "manual", corrected_value: "07/2023", other_facts: otherFacts },
  });
}

async function typeAnswer(lang: "de" | "en" = "de") {
  render(withIntl(<ProfileReviewDrawer open onClose={vi.fn()} />, lang));
  await waitFor(() => screen.getByTestId("conflict-card"));
  fireEvent.change(screen.getByTestId("profile-review-answer"), {
    target: { value: `Weder noch, es war 07/2023. ${FACT_1} ${FACT_2}` },
  });
  fireEvent.click(screen.getByTestId("profile-review-send"));
  await screen.findByTestId("profile-review-notice");
}

describe("OtherFactsCard in the profile review", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    startOnDispute();
  });
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows no card when the reply carried no other facts", async () => {
    replyWith([]);
    await typeAnswer();
    expect(screen.queryByTestId("other-facts-card")).not.toBeInTheDocument();
  });

  it("shows no card when the field is absent (an older server)", async () => {
    replyWith(undefined);
    await typeAnswer();
    expect(screen.queryByTestId("other-facts-card")).not.toBeInTheDocument();
  });

  it("shows the facts verbatim with the question and both buttons", async () => {
    replyWith([FACT_1, FACT_2]);
    await typeAnswer();
    const card = await screen.findByTestId("other-facts-card");
    expect(card).toHaveTextContent("Deine Antwort enthält noch weitere Angaben");
    expect(card).toHaveTextContent(`„${FACT_1}“`);
    expect(card).toHaveTextContent(`„${FACT_2}“`);
    expect(card).toHaveTextContent("Sollen wir sie in dein Bewerberprofil übernehmen?");
    expect(screen.getByTestId("other-facts-accept")).toHaveTextContent("Übernehmen");
    expect(screen.getByTestId("other-facts-decline")).toHaveTextContent("Nicht übernehmen");
    // the next dispute is asked in the same response; the offer rides beside it
    expect(screen.getByTestId("conflict-card")).toBeInTheDocument();
  });

  it("accept sends yes for this session and shows the receipt, without the buttons", async () => {
    replyWith([FACT_1, FACT_2]);
    factsMock.mockResolvedValue({
      accepted: true,
      changes_applied: true,
      written: ["Tutor, Fernhochschule Nord", FACT_2],
      no_write_receipt: null,
      open_questions: 1,
    });
    await typeAnswer("en");
    fireEvent.click(await screen.findByTestId("other-facts-accept"));
    expect(factsMock).toHaveBeenCalledWith("s1", true);
    const receipt = await screen.findByTestId("other-facts-receipt");
    expect(receipt).toHaveTextContent(`Added: Tutor, Fernhochschule Nord; ${FACT_2}`);
    expect(receipt).toHaveTextContent("One detail still needs your decision.");
    expect(screen.queryByTestId("other-facts-accept")).not.toBeInTheDocument();
    expect(screen.queryByTestId("other-facts-decline")).not.toBeInTheDocument();
  });

  it("accept that recorded nothing shows the interview's no-write line", async () => {
    replyWith([FACT_1]);
    factsMock.mockResolvedValue({ accepted: true, written: [], no_write_receipt: "no_write_already_known" });
    await typeAnswer("en");
    fireEvent.click(await screen.findByTestId("other-facts-accept"));
    expect(await screen.findByTestId("no-write-receipt")).toHaveAttribute("data-reason", "no_write_already_known");
  });

  it("decline sends no and writes nothing", async () => {
    replyWith([FACT_1]);
    factsMock.mockResolvedValue({ accepted: false });
    await typeAnswer();
    fireEvent.click(await screen.findByTestId("other-facts-decline"));
    expect(factsMock).toHaveBeenCalledWith("s1", false);
    expect(await screen.findByTestId("other-facts-declined")).toHaveTextContent(
      "Nicht übernommen. Dein Bewerberprofil bleibt, wie es ist.",
    );
    expect(screen.queryByTestId("other-facts-accept")).not.toBeInTheDocument();
  });

  it("a follow-up on the next dispute keeps the offer; the next resolved one replaces it", async () => {
    replyWith([FACT_1]);
    await typeAnswer("en");
    expect(await screen.findByTestId("other-facts-card")).toBeInTheDocument();
    textMock.mockResolvedValueOnce({
      choices: null,
      follow_up_used: true,
      complete: false,
      question: null,
      gaps_remaining: 1,
      current_conflict: NEXT,
      current_gap_id: "conflict:c-next",
      interpreted: { follow_up: "Which one do you mean?" },
    });
    fireEvent.change(screen.getByTestId("profile-review-answer"), { target: { value: "hmm" } });
    fireEvent.click(screen.getByTestId("profile-review-send"));
    await screen.findByText("Which one do you mean?");
    expect(screen.getByTestId("other-facts-card")).toBeInTheDocument();
    outcomeMock.mockResolvedValueOnce({
      choices: null,
      follow_up_used: false,
      complete: true,
      question: null,
      gaps_remaining: 0,
      current_conflict: null,
      interpreted: { outcome: "keep_current" },
    });
    // the outcome buttons remain after the one follow-up
    fireEvent.click(screen.getByTestId("conflict-outcome-keep_current"));
    await screen.findByTestId("profile-review-done");
    expect(screen.queryByTestId("other-facts-card")).not.toBeInTheDocument();
  });

  it("a failed call keeps both buttons and says so", async () => {
    replyWith([FACT_1]);
    factsMock.mockRejectedValue(new Error("network"));
    await typeAnswer("en");
    fireEvent.click(await screen.findByTestId("other-facts-accept"));
    expect(await screen.findByRole("alert")).toHaveTextContent("That did not work");
    expect(screen.getByTestId("other-facts-accept")).toBeEnabled();
  });
});

describe("answerOtherFacts", () => {
  it("posts only the yes/no to the session's other-facts door", async () => {
    const actual = await vi.importActual<typeof import("@/lib/profile-review")>("@/lib/profile-review");
    const fetchMock = vi.fn(
      async () => new Response(JSON.stringify({ accepted: true, written: [] }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    try {
      await actual.answerOtherFacts("s1", true);
      await actual.answerOtherFacts("s1", false);
    } finally {
      vi.unstubAllGlobals();
    }
    const calls = fetchMock.mock.calls as unknown as [string, RequestInit][];
    const [url, init] = calls[0];
    expect(String(url)).toMatch(/\/api\/session\/s1\/other-facts$/);
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ accept: true });
    expect(JSON.parse(String(calls[1][1].body))).toEqual({ accept: false });
  });

  it("names the 409 no_pending_facts code", async () => {
    const actual = await vi.importActual<typeof import("@/lib/profile-review")>("@/lib/profile-review");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: { error_code: "no_pending_facts" } }), { status: 409 }),
      ),
    );
    try {
      await expect(actual.answerOtherFacts("s1", true)).rejects.toMatchObject({
        status: 409,
        code: "no_pending_facts",
      });
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
