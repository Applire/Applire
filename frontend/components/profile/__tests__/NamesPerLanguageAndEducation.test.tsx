// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// #889 — "Dasselbe, nur in zwei Sprachen": the question, the receipt, swap and undo.
// #895 — bullets on education, and the language-level question (buttons only).

import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ProfileReviewDrawer } from "../ProfileReviewDrawer";
import { EducationEditor } from "../EducationEditor";
import { CertificationsEditor } from "../CertificationsEditor";
import { HealthPanel, type HealthIssue, type ProfileHealth } from "../HealthPanel";
import { withIntl } from "@/lib/test-utils/with-intl";
import type { CurrentConflict, ReviewReply } from "@/lib/profile-review";

const DE = "Diplom-Wirtschaftsingenieurin";
const EN = "Graduate Industrial Engineer";
const NAMES = { section: "education", entry_id: "e1", field: "degree", de: DE, en: EN };
const DEGREE: CurrentConflict = {
  conflict_id: "c-degree",
  shape: "scalar",
  outcomes: ["same_two_languages", "keep_current", "take_new", "keep_both"],
  entity_label: `${DE} @ TU Musterstadt`,
  section: "education",
  field: "degree",
  existing_value_display: DE,
  incoming_value_display: EN,
  incoming_source: "cv_upload",
  existing_language: "de",
  incoming_language: "en",
};
const LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2", "Muttersprache", "Nicht eintragen"];
const QUESTION =
  "Du hast deine Diplomarbeit auf Englisch geschrieben. In deinem Profil steht noch kein Englischniveau. Wie gut ist dein Englisch heute?";
const ITEM = {
  kind: "language_level",
  entry_label: `${DE} · TU Musterstadt`,
  start_date: "2008-10",
  end_date: "2014-03",
  option_keys: ["A1", "A2", "B1", "B2", "C1", "C2", "native", "none"],
};

const calls: Array<{ path: string; body: Record<string, unknown> }> = [];
let routes: Record<string, (body: Record<string, unknown>) => unknown>;

function start(extra: Record<string, unknown> = {}) {
  return {
    session_id: "s1", first_question: "?", choices: null, gaps_total: 2, gaps_remaining: 2,
    current_conflict: null, follow_up_used: false, ...extra,
  };
}
function saved(extra: Partial<ReviewReply> = {}) {
  return {
    complete: false, question: "Nächste Frage?", choices: ["Ja", "Nein"], gaps_remaining: 1, current_conflict: null,
    current_gap_id: "x2", profile_updated_at: "t1",
    interpreted: { outcome: "same_two_languages", saved_names: NAMES }, ...extra,
  };
}

beforeEach(() => {
  calls.length = 0;
  routes = {};
  global.fetch = vi.fn(async (url: string, init?: RequestInit) => {
    const path = String(url).replace(/^https?:\/\/[^/]+/, "").replace(/\?.*/, "");
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    calls.push({ path, body });
    const out = routes[path]?.(body);
    return { ok: out !== undefined, status: out === undefined ? 500 : 200, json: async () => out ?? {} } as Response;
  }) as unknown as typeof fetch;
});

const drawer = () => render(withIntl(<ProfileReviewDrawer open onClose={vi.fn()} />, "de"));

async function answerSame(reply = saved()) {
  routes["/api/session/profile-review"] = () => start({ current_conflict: DEGREE });
  routes["/api/session/s1/message"] = () => reply;
  drawer();
  fireEvent.click(await screen.findByTestId("conflict-outcome-same_two_languages"));
  return screen.findByTestId("saved-names-card");
}

describe("one name in two languages (#889)", () => {
  it("offers the four answers in the approved wording, each side with its language", async () => {
    routes["/api/session/profile-review"] = () => start({ current_conflict: DEGREE });
    drawer();
    const card = await screen.findByTestId("conflict-card");
    expect(within(card).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Dasselbe, nur in zwei SprachenApplire behält beide Bezeichnungen und nimmt die in der Sprache des Dokuments.",
      "Aktuellen behalten",
      "Neuen übernehmen",
      "Zwei verschiedene AbschlüsseBeide stehen danach einzeln in deinem Profil.",
    ]);
    expect(screen.getByTestId("conflict-language-de")).toHaveTextContent("Deutsch");
    expect(screen.getByTestId("conflict-language-en")).toHaveTextContent("Englisch");
  });

  it("holds the walk on the receipt until the person goes on", async () => {
    const card = await answerSame();
    expect(calls.at(-1)!.body).toEqual({ outcome: "same_two_languages" });
    expect(card).toHaveTextContent("Gespeichert: derselbe Abschluss in zwei Sprachen");
    expect(screen.getByTestId("saved-names-de")).toHaveTextContent(DE);
    expect(screen.getByTestId("saved-names-en")).toHaveTextContent(EN);
    expect(screen.queryByText("Nächste Frage?")).toBeNull();
    expect(screen.queryByTestId("profile-review-answer")).toBeNull();
    fireEvent.click(screen.getByTestId("saved-names-next"));
    expect(screen.getByText("Nächste Frage?")).toBeInTheDocument();
    expect(screen.queryByTestId("saved-names-card")).toBeNull();
  });

  it.each([
    [true, "„Dipl.-Ing.“ ist als weiterer Name gespeichert."],
    [false, "„Dipl.-Ing.“ ist nicht gespeichert, denn es gibt für jede Sprache nur einen Namen."],
  ])("names a wording that stands under neither language (kept: %s)", async (other_kept, text) => {
    const card = await answerSame(saved({
      interpreted: { outcome: "same_two_languages", saved_names: { ...NAMES, other: "Dipl.-Ing.", other_kept } },
    } as Partial<ReviewReply>));
    expect(within(card).getByTestId("saved-names-note")).toHaveTextContent(text);
    expect(card).not.toHaveTextContent("fragt Applire nicht erneut");
  });

  it("swaps, and binds a later undo to the swap's own write", async () => {
    await answerSame();
    routes["/api/profile/names/swap"] = () => ({ updated_at: "t2" });
    fireEvent.click(screen.getByTestId("saved-names-swap"));
    await waitFor(() => expect(screen.getByTestId("saved-names-de")).toHaveTextContent(EN));
    expect(calls.at(-1)!.body).toEqual({ section: "education", entry_id: "e1", field: "degree" });

    routes["/api/profile/undo-last-merge"] = () => ({ restored: true });
    fireEvent.click(screen.getByTestId("saved-names-undo"));
    await screen.findByTestId("conflict-card");
    expect(calls.slice(-2)).toEqual([
      { path: "/api/profile/undo-last-merge", body: { expected_updated_at: "t2" } },
      { path: "/api/session/profile-review", body: { issue_id: "conflict:c-degree" } },
    ]);
    expect(screen.queryByTestId("saved-names-card")).toBeNull();
  });

  it("keeps the receipt when the undo or the swap fails", async () => {
    await answerSame();
    fireEvent.click(screen.getByTestId("saved-names-undo"));
    await screen.findByText("Das hat nicht geklappt. Bitte versuche es noch einmal.");
    fireEvent.click(screen.getByTestId("saved-names-swap"));
    await waitFor(() => expect(screen.getByTestId("saved-names-swap")).toBeEnabled());
    expect(screen.getByTestId("saved-names-de")).toHaveTextContent(DE);
  });

  it("says Fertig on the last item, then ends", async () => {
    await answerSame(saved({ complete: true, question: null }));
    const next = screen.getByTestId("saved-names-next");
    expect(next).toHaveTextContent("Fertig");
    fireEvent.click(next);
    expect(screen.getByTestId("profile-review-done")).toBeInTheDocument();
  });

  it("writes and removes a certificate's English name without a false mismatch notice", async () => {
    const cert = { id: "c1", name: "Fachkraft für Arbeitssicherheit", status: "confirmed" as const };
    let stored: Record<string, unknown> = cert;
    routes["/api/profile/certifications"] = (b) => {
      const { names_by_language: n, ...rest } = (b as unknown as Array<Record<string, unknown>>)[0];
      stored = n && Object.keys(n as object).length ? { ...rest, names_by_language: n } : rest;
      return { updated_at: "t2", profile: { certifications: [stored] } };
    };
    const ui = (c: unknown) =>
      withIntl(
        <CertificationsEditor entries={[c as never]} apiBase="" profileUpdatedAt="t" onProfileUpdated={vi.fn()} />,
        "de",
      );
    const { rerender } = render(ui(cert));
    const type = async (value: string) => {
      fireEvent.click(screen.getByTestId("certification-edit-0"));
      fireEvent.change(screen.getByLabelText("Englische Bezeichnung eintragen"), { target: { value } });
      fireEvent.click(screen.getByTestId("certification-entry-save"));
      await waitFor(() => expect(screen.queryByTestId("certification-entry-dialog")).toBeNull());
      expect(screen.queryByTestId("certifications-mismatch-notice")).toBeNull();
    };
    await type("Occupational Safety Specialist");
    expect(stored.names_by_language).toEqual({ name: { en: "Occupational Safety Specialist" } });
    rerender(ui(stored));
    await type(" ");
    expect(stored).not.toHaveProperty("names_by_language");
  });
});

describe("education bullets and the language question (#895)", () => {
  it("adds bullets in the editor and shows them on the entry", async () => {
    const entry = { id: "e1", institution: "TU Musterstadt", degree: DE };
    let stored: Record<string, unknown> = entry;
    routes["/api/profile/education"] = (b) => {
      stored = (b as unknown as Array<Record<string, unknown>>)[0];
      return { updated_at: "t2", profile: { education: [stored] } };
    };
    const ui = (e: unknown) =>
      withIntl(<EducationEditor entries={[e as never]} apiBase="" profileUpdatedAt="t" onProfileUpdated={vi.fn()} />, "de");
    const { rerender } = render(ui(entry));
    const save = async () => {
      fireEvent.click(screen.getByTestId("education-entry-save"));
      await waitFor(() => expect(screen.queryByTestId("education-entry-dialog")).toBeNull());
      expect(screen.queryByTestId("education-mismatch-notice")).toBeNull();
    };
    fireEvent.click(screen.getByTestId("education-entry-edit-0"));
    expect(screen.getByText("Was in einer Bewerbung zählt, zum Beispiel Abschlussarbeit, Schwerpunkt oder Auslandssemester.")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Stichpunkt hinzufügen"));
    fireEvent.change(screen.getByTestId("education-bullets-item-0"), { target: { value: " Auslandssemester in Göteborg " } });
    fireEvent.click(screen.getByText("Stichpunkt hinzufügen"));
    await save();
    expect(stored.bullets).toEqual(["Auslandssemester in Göteborg"]);
    rerender(ui(stored));
    expect(screen.getByTestId("education-bullets-0")).toHaveTextContent("Auslandssemester in Göteborg");
    fireEvent.click(screen.getByTestId("education-entry-edit-0"));
    fireEvent.click(screen.getByTestId("education-bullets-remove-0"));
    await save();
    expect(stored).not.toHaveProperty("bullets");
  });

  it("asks the level with buttons only and sends exactly the chosen one", async () => {
    routes["/api/session/profile-review"] = () => start({ first_question: QUESTION, choices: LEVELS, review_item: ITEM });
    routes["/api/session/s1/message"] = () => ({ complete: true, question: null, choices: null, gaps_remaining: 0 });
    drawer();
    const form = await screen.findByTestId("language-level-question");
    expect(form).toHaveTextContent(`${DE} · TU Musterstadt · 2008 bis 2014`);
    expect(form).toHaveTextContent(QUESTION);
    expect(form).toHaveTextContent("Applire trägt nur ein, was du hier auswählst.");
    expect(within(form).getAllByRole("button").map((b) => b.textContent)).toEqual(LEVELS);
    expect(screen.queryByTestId("profile-review-answer")).toBeNull();
    fireEvent.click(screen.getByTestId("language-level-native"));
    await screen.findByTestId("profile-review-done");
    expect(calls.at(-1)!.body).toEqual({ message: "Muttersprache" });
  });

  it("asks it the same way in the Health hub", async () => {
    const options = [...LEVELS.slice(0, 6), "Native", "Don't add it"];
    const issue = {
      id: "confirmation:q", thread: "confirmation", profile_mismatch_severity: "review", summary: "en",
      confirmation_kind: "language_level", confirmation_id: "q", options, question_i18n: { de: QUESTION, en: "en" },
      options_i18n: LEVELS.map((de, i) => ({ de, en: options[i] })),
    } as unknown as HealthIssue;
    const health = {
      issues: [issue],
      completeness: { score: 0.5, gaps: [], field_gaps: [], missing_sections: [] },
    } as unknown as ProfileHealth;
    const onAnswer = vi.fn(async () => true);
    render(withIntl(<HealthPanel health={health} onResolve={vi.fn()} onAnswerConfirmation={onAnswer} />, "de"));
    expect(screen.getAllByText(QUESTION)).toHaveLength(1);
    fireEvent.click(screen.getByTestId("language-level-none"));
    await waitFor(() => expect(onAnswer).toHaveBeenCalledWith(issue, "Don't add it"));
  });
});

describe("a renamed certificate and its English name (ADR-110)", () => {
  const OLD = "Gefahrgutbeauftragte";
  const EN = "Dangerous Goods Safety Adviser";
  const cert = { id: "c1", name: OLD, status: "confirmed" as const, names_by_language: { name: { en: EN } } };

  async function rename(name: string, act?: () => void, entry: unknown = cert) {
    let sent: Record<string, unknown> = {};
    routes["/api/profile/certifications"] = (b) => {
      sent = (b as unknown as Array<Record<string, unknown>>)[0];
      const { keep_names: _k, ...stored } = sent;
      void _k;
      return { updated_at: "t2", profile: { certifications: [stored] } };
    };
    render(withIntl(
      <CertificationsEditor entries={[entry as never]} apiBase="" profileUpdatedAt="t" onProfileUpdated={vi.fn()} />, "de"));
    fireEvent.click(screen.getByTestId("certification-edit-0"));
    fireEvent.change(screen.getByTestId("certification-field-name"), { target: { value: name } });
    act?.();
    const note = screen.queryByTestId("certification-name-en-outdated")?.textContent ?? null;
    fireEvent.click(screen.getByTestId("certification-entry-save"));
    await waitFor(() => expect(screen.queryByTestId("certification-entry-dialog")).toBeNull());
    expect(screen.queryByTestId("certifications-mismatch-notice")).toBeNull();
    return { sent, note };
  }

  it("says before saving that the old English name goes, and takes it off", async () => {
    const { sent, note } = await rename("Ersthelfer");
    expect(note).toBe(
      "Diese Bezeichnung gehörte zu „Gefahrgutbeauftragte“ und wird beim Speichern entfernt, wenn du sie nicht behältst. Behalten");
    expect(sent.names_by_language).toEqual({});
    expect(sent).not.toHaveProperty("keep_names");
  });

  it("keeps it on one click", async () => {
    const { sent, note } = await rename("Gefahrgutbeauftragter", () =>
      fireEvent.click(screen.getByTestId("certification-name-en-keep")));
    expect(note).toBe("Diese Bezeichnung bleibt beim Speichern erhalten.");
    expect(sent.names_by_language).toEqual({ name: { en: EN } });
    expect(sent.keep_names).toEqual(["name"]);
  });

  it("lets a kept entry's German wording follow the new name", async () => {
    const { sent } = await rename("Gefahrgutbeauftragter", () =>
      fireEvent.click(screen.getByTestId("certification-name-en-keep")),
      { ...cert, names_by_language: { name: { de: OLD, en: EN } } });
    expect(sent.names_by_language).toEqual({ name: { de: "Gefahrgutbeauftragter", en: EN } });
  });

  it("takes a newly typed English name without asking", async () => {
    const { sent, note } = await rename("Ersthelfer", () =>
      fireEvent.change(screen.getByTestId("certification-field-name-en"), { target: { value: "First Aider" } }));
    expect(note).toBeNull();
    expect(sent.names_by_language).toEqual({ name: { en: "First Aider" } });
  });

  it("does not speak up for a hyphen", async () => {
    const { sent, note } = await rename("Gefahrgut-Beauftragte");
    expect(note).toBeNull();
    expect(sent.names_by_language).toEqual({ name: { en: EN } });
  });
});
