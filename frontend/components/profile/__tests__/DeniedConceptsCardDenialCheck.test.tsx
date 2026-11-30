// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// GB-22 (RULING SG-6, variant A): the question for a "no" the profile still
// contradicts sits on the row of that stored no, with its two answers as buttons;
// a confirmed no carries "Nie damit gearbeitet" and "Wiederherstellen". The payload
// shape is Lead V's contract (v/CONTRACT-GB22.md §1, §3), mocked here.
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { DeniedConceptsCard, denialCheckAsks, type DenialCheckAsk } from "../DeniedConceptsCard";
import { withIntl } from "@/lib/test-utils/with-intl";

const QUOTE = "Senior Backend Engineer, Cargonaut: Python, Django, FastAPI";
const DENIED = [
  { concept: "Django", statement: "Mit Django habe ich nie gearbeitet.", source: "interview" as const, date: "2026-11-12" },
  { concept: "SAP PP", statement: "SAP PP habe ich nie selbst bedient.", source: "interview" as const, date: "2026-10-12" },
];

function ask(concept = "Django", state = "contradicted", statement = ""): DenialCheckAsk {
  return {
    confirmation_id: `c-${concept}`,
    question: `Are you sure? Your profile names ${concept}: “${QUOTE}”. Have you worked with ${concept}?`,
    options: [`Right, I never worked with ${concept}`, `No, I did work with ${concept}`],
    question_i18n: {
      de: `Bist Du sicher? Dein Profil nennt ${concept}: „${QUOTE}“. Hast Du mit ${concept} gearbeitet?`,
      en: `Are you sure? Your profile names ${concept}: “${QUOTE}”. Have you worked with ${concept}?`,
    },
    options_i18n: [
      { de: `Stimmt, nie mit ${concept} gearbeitet`, en: `Right, I never worked with ${concept}` },
      { de: `Doch, ich habe mit ${concept} gearbeitet`, en: `No, I did work with ${concept}` },
    ],
    option_keys: ["confirm_no", "worked_with"],
    context: {
      kind: "denial_check", state, concept, quote: QUOTE, statement,
      held_at: [{ section: "work_experience" }, { section: "skills" }],
    },
  };
}

afterEach(() => vi.unstubAllGlobals());

describe("GB-22 on the card of stored no answers", () => {
  it("de: the row of the stored no carries the card line, the ruled question and two buttons — and no 'Zurücknehmen'", () => {
    render(withIntl(<DeniedConceptsCard denied={DENIED} withdrawn={[]} onWithdrawn={vi.fn()} asks={[ask()]} />, "de"));
    const row = screen.getAllByTestId("denied-concept")[0];
    const box = within(row).getByTestId("denial-check-ask");
    expect(box.textContent).toContain("Dein Profil widerspricht sich bei Django.");
    expect(within(box).getByTestId("denial-check-question").textContent).toBe(
      `Bist Du sicher? Dein Profil nennt Django: „${QUOTE}“. Hast Du mit Django gearbeitet?`,
    );
    expect(within(box).getByTestId("denial-check-confirm_no").textContent).toBe("Stimmt, nie mit Django gearbeitet");
    expect(within(box).getByTestId("denial-check-worked_with").textContent).toBe("Doch, ich habe mit Django gearbeitet");
    expect(within(row).queryByTestId("denied-concept-withdraw")).toBeNull();
    // the other row is untouched
    expect(within(screen.getAllByTestId("denied-concept")[1]).getByTestId("denied-concept-withdraw")).toBeTruthy();
  });

  it("'Stimmt, nie …' sends the key, refreshes and names the places taken out", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200 });
    vi.stubGlobal("fetch", fetchMock);
    const onWithdrawn = vi.fn();
    render(withIntl(<DeniedConceptsCard denied={DENIED} withdrawn={[]} onWithdrawn={onWithdrawn} asks={[ask()]} />, "de"));
    fireEvent.click(screen.getByTestId("denial-check-confirm_no"));
    await waitFor(() => expect(onWithdrawn).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/api\/profile\/confirmations\/resolve$/);
    expect(JSON.parse(init.body)).toEqual({ confirmation_id: "c-Django", chosen_option: "confirm_no" });
    expect(screen.getByTestId("denial-check-receipt").textContent).toBe(
      "Festgehalten: nie mit Django gearbeitet. Django ist aus 2 Stellen Deines Profils herausgenommen.",
    );
  });

  it("one place taken out reads in the singular, in both languages", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, status: 200 }));
    const one = { ...ask(), context: { ...ask().context, held_at: [{ section: "skills" }] } };
    const { unmount } = render(withIntl(<DeniedConceptsCard denied={DENIED} withdrawn={[]} onWithdrawn={vi.fn()} asks={[one]} />, "de"));
    fireEvent.click(screen.getByTestId("denial-check-confirm_no"));
    await waitFor(() => expect(screen.getByTestId("denial-check-receipt").textContent).toBe(
      "Festgehalten: nie mit Django gearbeitet. Django ist aus 1 Stelle Deines Profils herausgenommen.",
    ));
    unmount();
    render(withIntl(<DeniedConceptsCard denied={DENIED} withdrawn={[]} onWithdrawn={vi.fn()} asks={[one]} />, "en"));
    fireEvent.click(screen.getByTestId("denial-check-confirm_no"));
    await waitFor(() => expect(screen.getByTestId("denial-check-receipt").textContent).toBe(
      "Noted: never worked with Django. Django was taken out of 1 place in your profile.",
    ));
  });

  it("'Doch, …' sends worked_with; the receipt says nothing changed", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200 });
    vi.stubGlobal("fetch", fetchMock);
    render(withIntl(<DeniedConceptsCard denied={DENIED} withdrawn={[]} onWithdrawn={vi.fn()} asks={[ask()]} />, "en"));
    fireEvent.click(screen.getByTestId("denial-check-worked_with"));
    await waitFor(() => expect(screen.getByTestId("denial-check-receipt").textContent).toBe(
      "Nothing changed: Django stays in your profile.",
    ));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).chosen_option).toBe("worked_with");
  });

  it("a confirmed no: badge and 'Wiederherstellen' instead of 'Zurücknehmen'; restore posts the record's id", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200 });
    vi.stubGlobal("fetch", fetchMock);
    const checks = [{
      id: "dc-1", concept: "Django", state: "confirmed_no",
      demoted_skill_ids: ["s1"], removed_technologies: [{ section: "work_experience", entry_id: "w1", index: 1, value: "Django" }],
    }];
    render(withIntl(<DeniedConceptsCard denied={DENIED} withdrawn={[]} onWithdrawn={vi.fn()} checks={checks} />, "de"));
    const row = screen.getAllByTestId("denied-concept")[0];
    expect(within(row).getByTestId("denial-check-badge").textContent).toBe("Nie damit gearbeitet");
    expect(within(row).queryByTestId("denied-concept-withdraw")).toBeNull();
    fireEvent.click(within(row).getByTestId("denial-check-restore"));
    await waitFor(() => expect(screen.getByTestId("denial-check-receipt").textContent).toBe("Django steht wieder in Deinem Profil."));
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/profile\/denial-checks\/dc-1\/restore$/);
  });

  it("a 'no' left open in the interview (no stored no yet) gets a row of its own with the person's words", () => {
    render(withIntl(
      <DeniedConceptsCard denied={[]} withdrawn={[]} onWithdrawn={vi.fn()} asks={[ask("Kafka", "in_flight", "Kafka nie benutzt.")]} />,
      "de",
    ));
    const row = screen.getByTestId("denial-check-row");
    expect(row.textContent).toContain("Kafka");
    expect(row.textContent).toContain("„Kafka nie benutzt.“");
    expect(within(row).getByTestId("denial-check-ask")).toBeTruthy();
  });

  it("a failed answer says so and keeps the question", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 500 }));
    render(withIntl(<DeniedConceptsCard denied={DENIED} withdrawn={[]} onWithdrawn={vi.fn()} asks={[ask()]} />, "de"));
    fireEvent.click(screen.getByTestId("denial-check-confirm_no"));
    await waitFor(() => expect(screen.getByRole("alert")).toBeTruthy());
    expect(screen.getByTestId("denial-check-ask")).toBeTruthy();
    expect(screen.queryByTestId("denial-check-receipt")).toBeNull();
  });

  it("only denial_check records are asks", () => {
    expect(denialCheckAsks([ask(), { confirmation_id: "x", question: "q", options: [], context: { kind: "denial_scope", concept: "y" } }, null]))
      .toHaveLength(1);
    expect(denialCheckAsks(undefined)).toEqual([]);
  });
});
