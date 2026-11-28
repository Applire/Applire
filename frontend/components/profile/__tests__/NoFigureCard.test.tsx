// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// M-5c (#856) — "Wofür du keine Kennzahl hast": live records only, quoted
// words, source line, withdrawal through a confirm dialog.
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NoFigureCard, type UnquantifiedWorkItem } from "../NoFigureCard";
import { withIntl } from "@/lib/test-utils/with-intl";

const rec = (o: Partial<UnquantifiedWorkItem>): UnquantifiedWorkItem => ({
  id: "u1",
  entry_id: "w1",
  works: ["Fertigungsleitsystem gekoppelt"],
  statement: "Eine Kennzahl dazu habe ich nicht.",
  question: "q",
  source: "interview",
  session_id: null,
  date: "2026-11-25",
  withdrawn_at: null,
  ...o,
});
const WORK = [{ id: "w1", company: "Veltrup Diagnostik GmbH", role: "Leiterin Labor-IT" }];
const PROJECTS = [{ id: "p1", name: "Labor-Migration" }];

afterEach(() => vi.unstubAllGlobals());

describe("NoFigureCard (M-5c)", () => {
  it("shows only live records, with employer · role, quote and source line", () => {
    const records = [rec({}), rec({ id: "u2", withdrawn_at: "2026-11-26", works: ["Versteckt"] })];
    render(withIntl(<NoFigureCard records={records} workExperience={WORK} onWithdrawn={vi.fn()} />, "de"));
    const rows = screen.getAllByTestId("no-figure-record");
    expect(rows).toHaveLength(1);
    expect(rows[0].textContent).toContain("Veltrup Diagnostik GmbH · Leiterin Labor-IT");
    expect(rows[0].textContent).toContain(
      "„Fertigungsleitsystem gekoppelt“ – du sagtest: „Eine Kennzahl dazu habe ich nicht.“",
    );
    expect(rows[0].textContent).toContain("Aus deinem Gespräch am 25.11.2026");
    expect(screen.queryByText(/Versteckt/)).toBeNull();
  });

  it("looks up projects, omits the line for unknown entries, joins and cuts works", () => {
    const long = `${"wort ".repeat(30)}ende`;
    render(
      withIntl(
        <NoFigureCard
          records={[
            rec({ entry_id: "p1", source: "gap", works: ["A", long] }),
            rec({ id: "u2", entry_id: "nope", source: "agent" }),
          ]}
          workExperience={WORK}
          projects={PROJECTS}
          onWithdrawn={vi.fn()}
        />,
        "en",
      ),
    );
    const rows = screen.getAllByTestId("no-figure-record");
    expect(rows[0].textContent).toContain("Labor-Migration");
    expect(rows[0].textContent).toContain("A; wort wort");
    expect(rows[0].textContent).toContain("…”");
    expect(rows[0].textContent).not.toContain("ende");
    expect(rows[0].textContent).toContain("From the gap view on 25/11/2026");
    expect(rows[1].querySelector("p.font-semibold")).toBeNull();
    expect(rows[1].textContent).toContain("Via your assistant on");
  });

  it("asks first, then posts the id and refreshes", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200 });
    vi.stubGlobal("fetch", fetchMock);
    const onWithdrawn = vi.fn();
    render(withIntl(<NoFigureCard records={[rec({})]} workExperience={WORK} onWithdrawn={onWithdrawn} />, "de"));
    fireEvent.click(screen.getByTestId("no-figure-withdraw"));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByTestId("no-figure-dialog").textContent).toContain("Der Eintrag bleibt in deinem Verlauf.");
    fireEvent.click(screen.getByTestId("no-figure-confirm"));
    await waitFor(() => expect(onWithdrawn).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toMatch(/\/api\/profile\/no-figure\/withdraw$/);
    expect(JSON.parse(init.body)).toEqual({ id: "u1" });
    expect(screen.queryByTestId("no-figure-dialog")).toBeNull();
  });

  it("cancel posts nothing", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(withIntl(<NoFigureCard records={[rec({})]} onWithdrawn={vi.fn()} />, "en"));
    fireEvent.click(screen.getByTestId("no-figure-withdraw"));
    fireEvent.click(screen.getByText("Cancel"));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByTestId("no-figure-dialog")).toBeNull();
  });

  it("treats 409 as already taken back: refreshes, no alarm", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 409 }));
    const onWithdrawn = vi.fn();
    render(withIntl(<NoFigureCard records={[rec({})]} onWithdrawn={onWithdrawn} />, "en"));
    fireEvent.click(screen.getByTestId("no-figure-withdraw"));
    fireEvent.click(screen.getByTestId("no-figure-confirm"));
    await waitFor(() => expect(onWithdrawn).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("keeps the dialog open and says so on another error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 500 }));
    const onWithdrawn = vi.fn();
    render(withIntl(<NoFigureCard records={[rec({})]} onWithdrawn={onWithdrawn} />, "en"));
    fireEvent.click(screen.getByTestId("no-figure-withdraw"));
    fireEvent.click(screen.getByTestId("no-figure-confirm"));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(onWithdrawn).not.toHaveBeenCalled();
  });

  it("renders nothing without a live record", () => {
    const { container } = render(
      withIntl(<NoFigureCard records={[rec({ withdrawn_at: "2026-11-26" })]} onWithdrawn={vi.fn()} />),
    );
    expect(container.textContent).toBe("");
  });
});
