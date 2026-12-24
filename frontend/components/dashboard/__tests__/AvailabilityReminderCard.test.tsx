// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

import { withIntl } from "@/lib/test-utils/with-intl";

import { AvailabilityReminderCard } from "../AvailabilityReminderCard";

type Call = { url: string; method: string; body?: string };
let calls: Call[] = [];
let putStatus = 200;

function stubProfile(body: unknown, ok = true) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), method: init?.method ?? "GET", body: init?.body as string | undefined });
      if (putStatus !== 200 && init?.method === "PUT") return { ok: false, json: async () => ({}) } as Response;
      if (String(url).endsWith("/api/profile")) {
        return { ok, json: async () => body } as Response;
      }
      return { ok: true, json: async () => ({}) } as Response;
    }),
  );
}

describe("AvailabilityReminderCard (ruling V-4)", () => {
  beforeEach(() => {
    calls = [];
    putStatus = 200;
    window.localStorage.clear();
  });
  afterEach(() => vi.unstubAllGlobals());

  it("missing → asks when the user could start, with the choice in the card", async () => {
    stubProfile({ availability_reminder: "missing", profile: { availability: null } });
    render(withIntl(<AvailabilityReminderCard />, "de"));
    const card = await screen.findByTestId("availability-reminder");
    expect(card.textContent).toContain("Ab wann könntest du anfangen?");
    expect(card).toHaveAccessibleName("Hinweis zu deiner Kündigungsfrist");
    expect(screen.getByTestId("availability-reminder-picker-immediate")).toHaveTextContent("Ab sofort");
    expect(screen.getByTestId("availability-reminder-save")).toHaveTextContent("Speichern");
    expect(screen.getByTestId("availability-reminder-save")).toBeDisabled();
  });

  it("a preset + Save → PUT with the label, then the saved line", async () => {
    stubProfile({ availability_reminder: "missing", profile: { availability: null } });
    render(withIntl(<AvailabilityReminderCard />, "en"));
    fireEvent.click(await screen.findByTestId("availability-reminder-picker-months3Quarter"));
    fireEvent.click(screen.getByTestId("availability-reminder-save"));
    const saved = await screen.findByTestId("availability-reminder-saved");
    expect(saved).toHaveTextContent("Saved. You'll find it in your applicant profile.");
    const put = calls.find((c) => c.method === "PUT")!;
    expect(put.url).toBe("/api/profile/availability");
    expect(JSON.parse(put.body!)).toEqual({ text: "3 months, to quarter-end" });
    expect(screen.queryByTestId("availability-reminder-save")).toBeNull();
    expect(screen.queryByTestId("availability-reminder-dismiss")).toBeNull();
  });

  it("'Etwas anderes' + free text → PUT with the typed text", async () => {
    stubProfile({ availability_reminder: "missing", profile: {} });
    render(withIntl(<AvailabilityReminderCard />, "de"));
    fireEvent.click(await screen.findByTestId("availability-reminder-picker-other"));
    fireEvent.change(screen.getByTestId("availability-reminder-input"), { target: { value: " zum 1. April " } });
    fireEvent.click(screen.getByTestId("availability-reminder-save"));
    await screen.findByTestId("availability-reminder-saved");
    expect(JSON.parse(calls.find((c) => c.method === "PUT")!.body!)).toEqual({ text: "zum 1. April" });
  });

  it("a failed save shows an inline error and keeps the card asking", async () => {
    putStatus = 500;
    stubProfile({ availability_reminder: "missing", profile: {} });
    render(withIntl(<AvailabilityReminderCard />, "de"));
    fireEvent.click(await screen.findByTestId("availability-reminder-picker-immediate"));
    fireEvent.click(screen.getByTestId("availability-reminder-save"));
    expect(await screen.findByTestId("availability-reminder-error")).toHaveTextContent("Das hat nicht geklappt");
    expect(screen.queryByTestId("availability-reminder-saved")).toBeNull();
  });

  it("stale → names the stored value and its date in the UI locale", async () => {
    stubProfile({
      availability_reminder: "stale",
      profile: { availability: { text: "3 Monate zum Quartalsende", recorded_at: "2026-07-12T09:00:00Z" } },
    });
    render(withIntl(<AvailabilityReminderCard />, "de"));
    const card = await screen.findByTestId("availability-reminder");
    expect(card.textContent).toContain("Stimmt deine Kündigungsfrist noch?");
    expect(card.textContent).toContain("12. Juli 2026");
    expect(card.textContent).toContain("„3 Monate zum Quartalsende“");
    expect(screen.getByTestId("availability-reminder-dismiss").textContent).toBe("Stimmt noch");
    expect(screen.getByTestId("availability-reminder-action").textContent).toBe("Ändern");
  });

  it("stale → Ändern opens the picker prefilled with the stored preset; Save sends the new one", async () => {
    stubProfile({
      availability_reminder: "stale",
      profile: { availability: { text: "3 Monate zum Quartalsende", recorded_at: "2026-07-12T09:00:00Z" } },
    });
    render(withIntl(<AvailabilityReminderCard />, "de"));
    fireEvent.click(await screen.findByTestId("availability-reminder-action"));
    expect(screen.getByTestId("availability-reminder-picker-months3Quarter")).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByTestId("availability-reminder-picker-months6Quarter"));
    fireEvent.click(screen.getByTestId("availability-reminder-save"));
    await screen.findByTestId("availability-reminder-saved");
    expect(JSON.parse(calls.find((c) => c.method === "PUT")!.body!)).toEqual({ text: "6 Monate zum Quartalsende" });
  });

  it("stale → a non-preset stored value shows in the text field on Ändern", async () => {
    stubProfile({
      availability_reminder: "stale",
      profile: { availability: { text: "ab 1. Mai", recorded_at: "2026-07-12T09:00:00Z" } },
    });
    render(withIntl(<AvailabilityReminderCard />, "de"));
    fireEvent.click(await screen.findByTestId("availability-reminder-action"));
    expect(screen.getByTestId("availability-reminder-input")).toHaveValue("ab 1. Mai");
  });

  it("no reminder → renders nothing", async () => {
    stubProfile({ availability_reminder: null, profile: {} });
    const { container } = render(withIntl(<AvailabilityReminderCard />));
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container.innerHTML).toBe("");
  });

  it("an unreadable profile renders nothing (never a broken dashboard)", async () => {
    stubProfile({}, false);
    const { container } = render(withIntl(<AvailabilityReminderCard />));
    await waitFor(() => expect(calls.length).toBe(1));
    expect(container.innerHTML).toBe("");
  });

  it("the close is stored SERVER-side (POST dismiss), never in browser storage", async () => {
    stubProfile({ availability_reminder: "missing", profile: {} });
    render(withIntl(<AvailabilityReminderCard />));
    fireEvent.click(await screen.findByTestId("availability-reminder-dismiss"));
    await waitFor(() => expect(screen.queryByTestId("availability-reminder")).toBeNull());
    expect(calls).toContainEqual({ url: "/api/profile/availability/reminder/dismiss", method: "POST" });
    expect(window.localStorage.length).toBe(0);
  });
});
