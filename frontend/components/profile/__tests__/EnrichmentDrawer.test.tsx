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

import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { EnrichmentDrawer } from "../EnrichmentDrawer";
import { withIntl } from "@/lib/test-utils/with-intl";

vi.mock("@/lib/api/enrich", () => ({
  startEnrichSession: vi.fn(),
  respondToEnrich: vi.fn(),
  skipGap: vi.fn(),
  markGapNA: vi.fn(),
  // real guard logic — the drawer branches on this
  isEnrichNoGaps: (r: unknown) =>
    typeof r === "object" && r !== null && "noGaps" in r,
  EnrichAnswerNotSavedError: class EnrichAnswerNotSavedError extends Error {},
}));

import {
  startEnrichSession,
  respondToEnrich,
  EnrichAnswerNotSavedError,
} from "@/lib/api/enrich";

const startMock = vi.mocked(startEnrichSession);
const respondMock = vi.mocked(respondToEnrich);

describe("EnrichmentDrawer", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  // US166 — the health hub offers Improve based on section-level gaps, but Mode C
  // keys off work-entry gaps. When none remain the backend 404s (-> noGaps); the
  // drawer must show a friendly "complete" message, never a raw error.
  it("shows a friendly complete state (not an error) when there are no gaps", async () => {
    startMock.mockResolvedValueOnce({ noGaps: true });
    render(withIntl(<EnrichmentDrawer open onClose={vi.fn()} />, "en"));

    await waitFor(() =>
      expect(
        screen.getByText(/Nothing to enrich here right now/i),
      ).toBeInTheDocument(),
    );
    // No raw error, and no chat input offered.
    expect(
      screen.queryByText(/resource was not found/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("renders the first question when gaps exist", async () => {
    startMock.mockResolvedValueOnce({
      session_id: "sess-1",
      first_question: "Tell us about a concrete win.",
      gaps: [{ id: "g1", label: "achievements", status: "active" }],
      estimated_questions: 3,
    });
    render(withIntl(<EnrichmentDrawer open onClose={vi.fn()} />, "en"));

    await waitFor(() =>
      expect(
        screen.getByText("Tell us about a concrete win."),
      ).toBeInTheDocument(),
    );
    expect(screen.getByRole("textbox")).toBeInTheDocument();
  });

  // R2-13 — a failed reconcile: the answer was NOT saved. The chat stays, the
  // notice names it in the UI language, and the typed text is back in the
  // composer so it can be sent again unchanged.
  it.each([
    ["de", /Deine Antwort konnte nicht gespeichert werden — bitte noch einmal senden/],
    ["en", /Your answer could not be saved — please send it again/],
  ])("keeps the answer in the composer and says it was not saved (%s)", async (locale, copy) => {
    startMock.mockResolvedValueOnce({
      session_id: "sess-1",
      first_question: "How big was your team?",
      gaps: [{ id: "g1", label: "team_size", status: "active" }],
      estimated_questions: 3,
    });
    respondMock.mockRejectedValueOnce(new EnrichAnswerNotSavedError("not_saved"));
    render(withIntl(<EnrichmentDrawer open onClose={vi.fn()} />, locale as "de" | "en"));

    await waitFor(() => expect(screen.getByText("How big was your team?")).toBeInTheDocument());
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Six people since 2024." } });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter", ctrlKey: true });

    await waitFor(() => expect(screen.getByTestId("enrich-not-saved")).toBeInTheDocument());
    expect(screen.getByTestId("enrich-not-saved").textContent).toMatch(copy);
    expect(screen.getByRole("textbox")).toHaveValue("Six people since 2024.");
    // the question is still on screen (no error page replaced the chat)
    expect(screen.getByText("How big was your team?")).toBeInTheDocument();
  });

  it("shows the no-gaps message in German under the de locale", async () => {
    startMock.mockResolvedValueOnce({ noGaps: true });
    render(withIntl(<EnrichmentDrawer open onClose={vi.fn()} />, "de"));

    await waitFor(() =>
      expect(
        screen.getByText(/nichts zu ergänzen/i),
      ).toBeInTheDocument(),
    );
  });

  // US185 — when the reconciler is unsure, it surfaces a confirmation; the user
  // resolves it with one tap, and that option is sent back as the answer.
  it("surfaces a confirmation and sends the chosen option", async () => {
    startMock.mockResolvedValueOnce({
      session_id: "sess-1",
      first_question: "Tell us about your current role.",
      gaps: [{ id: "g1", label: "role", status: "active" }],
      estimated_questions: 3,
    });
    respondMock.mockResolvedValueOnce({
      next_question: "Is 'Owner at applire' the same as your 'Founder & Lead Developer' role?",
      gaps: [{ id: "g1", label: "role", status: "active" }],
      done: false,
      profile_updated: false,
      pending_confirmations: [
        {
          question: "Is 'Owner at applire' the same as your 'Founder & Lead Developer' role?",
          options: ["Yes, same role", "No, separate roles"],
        },
      ],
    });
    render(withIntl(<EnrichmentDrawer open onClose={vi.fn()} />, "en"));

    await waitFor(() =>
      expect(screen.getByText("Tell us about your current role.")).toBeInTheDocument(),
    );

    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "I'm the Owner at applire" },
    });
    fireEvent.click(screen.getByRole("button", { name: /send/i }));

    // The confirmation options appear as one-tap buttons.
    const yesBtn = await screen.findByRole("button", { name: "Yes, same role" });
    expect(screen.getByTestId("enrich-confirmation")).toBeInTheDocument();
    expect(screen.getByText(/We won't merge these on our own/i)).toBeInTheDocument();

    respondMock.mockResolvedValueOnce({
      next_question: "What is your current company size?",
      gaps: [{ id: "g1", label: "role", status: "done" }],
      done: false,
      profile_updated: true,
    });
    fireEvent.click(yesBtn);

    await waitFor(() =>
      expect(respondMock).toHaveBeenLastCalledWith("sess-1", "Yes, same role"),
    );
  });

  // TF-9 — the profile-completion question names its position by code, above
  // the question; the receipt names where the answer was saved.
  it("shows the position line above the question and the saved-to receipt under the answer", async () => {
    const w2 = { entry_id: "w2", role: "Teamleiterin", company: "Stadtwerke Beispiel", start_date: "2022-07", is_current: true };
    startMock.mockResolvedValueOnce({
      session_id: "sess-1",
      first_question: "Wie viele Personen hast du disziplinarisch geführt?",
      gaps: [{ id: "g1", label: "team_size: Teamleiterin @ Stadtwerke Beispiel", status: "active" }],
      estimated_questions: 2,
      position: w2,
    });
    respondMock.mockResolvedValueOnce({
      next_question: "In welcher Branche war das?",
      gaps: [{ id: "g1", label: "team_size", status: "done" }],
      done: false,
      profile_updated: true,
      position: w2,
      saved_to: [w2],
    });
    render(withIntl(<EnrichmentDrawer open onClose={vi.fn()} />, "de"));

    const line = await screen.findByTestId("question-position");
    expect(line).toHaveTextContent("Zu deiner Stelle: Teamleiterin bei Stadtwerke Beispiel (Juli 2022 → heute)");
    // The bubble holding the question opens with the line, above the text.
    const bubble = screen.getByText("Wie viele Personen hast du disziplinarisch geführt?");
    expect(bubble.firstElementChild).toBe(line);

    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Sechs Personen." } });
    fireEvent.keyDown(screen.getByRole("textbox"), { key: "Enter", ctrlKey: true });
    const receipt = await screen.findByTestId("answer-saved-to");
    expect(receipt).toHaveTextContent("Gespeichert unter: Teamleiterin bei Stadtwerke Beispiel (Juli 2022 → heute)");
    expect(screen.getAllByTestId("question-position")).toHaveLength(2);
  });
});
