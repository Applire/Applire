// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
/** ADR-110 am. 2026-12-26 (#889, R2-12) — names kept from a CV in the other language. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { EntryNames, SecondNames } from "../SecondNames";
import { withIntl } from "@/lib/test-utils/with-intl";
import type { SecondName } from "@/lib/api/secondNames";

const DEGREE: SecondName = {
  section: "education", entry_id: "e1", field: "degree", entry_label: "Diplom @ TU Musterstadt",
  de: "Diplom-Logistikerin", en: "Graduate Logistics Engineer", added: "en", came_from: "en",
};
const ROLE: SecondName = {
  section: "work_experience", entry_id: "w1", field: "role", entry_label: "Head of Logistics",
  de: "Leiterin Logistik", en: "Head of Logistics", added: "de", came_from: "de",
};

let fetchMock: ReturnType<typeof vi.fn>;
beforeEach(() => {
  fetchMock = vi.fn().mockImplementation(async () => new Response(JSON.stringify({ id: "p" }), { status: 200 }));
  vi.stubGlobal("fetch", fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

const sent = () => [String(fetchMock.mock.calls[0][0]), JSON.parse(fetchMock.mock.calls[0][1].body)];

describe("SecondNames", () => {
  it("says in plain words which CV the names came from, per language", () => {
    render(withIntl(<SecondNames names={[DEGREE, ROLE]} />, "de"));
    const en = screen.getByTestId("second-names-en");
    expect(en).toHaveTextContent("Aus deinem englischen Lebenslauf übernommen");
    expect(en).toHaveTextContent("Graduate Logistics Engineer");
    expect(en).toHaveTextContent("zu „Diplom-Logistikerin“");
    const de = screen.getByTestId("second-names-de");
    expect(de).toHaveTextContent("Aus deinem deutschen Lebenslauf übernommen");
    expect(de).toHaveTextContent("Leiterin Logistik");
    expect(de).not.toHaveTextContent("Graduate");
  });

  // RP-3: the heading names the CV it came from, only the line about the documents follows a swap.
  it.each([
    ["de", "Aus deinem englischen Lebenslauf übernommen", "in deinen deutschen Dokumenten", "in deinen englischen Dokumenten"],
    ["en", "Taken from your English CV", "Your German documents", "Your English documents"],
  ] as const)("keeps the source after a swap (%s)", (ui, title, now, before) => {
    const swapped: SecondName = { ...ROLE, came_from: "en", added: "de", de: "Head of Logistics", en: "Leiterin Logistik" };
    render(withIntl(<SecondNames names={[swapped, DEGREE]} />, ui));
    expect(screen.queryByTestId("second-names-de")).toBeNull();
    expect(screen.getByTestId("second-names-en")).toHaveTextContent(title);
    const inGerman = screen.getByTestId("second-names-en-in-de");
    expect(inGerman).toHaveTextContent(now);
    expect(inGerman).toHaveTextContent("Head of Logistics");
    expect(inGerman).not.toHaveTextContent("Graduate");
    expect(screen.getByTestId("second-names-en-in-en")).toHaveTextContent(before);
  });

  it("shows nothing when nothing was kept", () => {
    const { container } = render(withIntl(<SecondNames names={[]} />, "en"));
    expect(container).toBeEmptyDOMElement();
  });

  it.each([["swap", "second-name-swap"], ["remove", "second-name-remove"]])("%s calls its route and reloads", async (action, id) => {
    const onChanged = vi.fn();
    render(withIntl(<SecondNames names={[DEGREE]} onChanged={onChanged} />, "en"));
    fireEvent.click(screen.getByTestId(id));
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith({ id: "p" }));
    expect(sent()[0]).toContain(`/api/profile/names/${action}`);
    expect(sent()[1]).toEqual({ section: "education", entry_id: "e1", field: "degree" });
  });

  it("says when it did not work", async () => {
    fetchMock.mockResolvedValue(new Response("{}", { status: 500 }));
    const onChanged = vi.fn();
    render(withIntl(<SecondNames names={[DEGREE]} onChanged={onChanged} />, "de"));
    fireEvent.click(screen.getByTestId("second-name-remove"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Das hat nicht geklappt");
    expect(onChanged).not.toHaveBeenCalled();
  });
});

describe("EntryNames", () => {
  const entry = { id: "e1", degree: "Diplom-Logistikerin", names_by_language: { degree: { de: DEGREE.de, en: DEGREE.en } } };

  it("names the wording the entry does not show, with both actions", async () => {
    const onChanged = vi.fn();
    render(withIntl(<EntryNames section="education" entry={entry} onChanged={onChanged} />, "de"));
    expect(screen.getByTestId("entry-name")).toHaveTextContent("Auf Englisch: Graduate Logistics Engineer");
    expect(screen.getByTestId("entry-name-swap")).toHaveTextContent("Vertauschen");
    fireEvent.click(screen.getByTestId("entry-name-remove"));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(sent()[0]).toContain("/api/profile/names/remove");
  });

  it("says which name it is when it is the thesis title, not the degree", () => {
    const thesis = { id: "e1", thesis_title: "Lagerstandorte", names_by_language: { thesis_title: { de: "Lagerstandorte", en: "Warehouse Sites" } } };
    render(withIntl(<EntryNames section="education" entry={thesis} />, "de"));
    expect(screen.getByTestId("entry-name")).toHaveTextContent("Titel der AbschlussarbeitAuf Englisch: Warehouse Sites");
  });

  it("shows the German one when the entry reads English, and nothing for half a pair", () => {
    const { rerender } = render(withIntl(<EntryNames section="education" entry={{ ...entry, degree: DEGREE.en }} />, "en"));
    expect(screen.getByTestId("entry-name")).toHaveTextContent("In German: Diplom-Logistikerin");
    rerender(withIntl(<EntryNames section="education" entry={{ ...entry, names_by_language: { degree: { de: DEGREE.de } as { de: string } } }} />, "en"));
    expect(screen.queryByTestId("entry-name")).toBeNull();
  });
});
