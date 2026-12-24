// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

/**
 * TF-9 (2026-12-23): the notes of the open points were English in a German UI.
 * Every line with a code (`code` / `note` kind) reads its catalog sentence in the UI
 * language, the document's words quoted verbatim; a key the catalog lacks reads the
 * generic line, never the backend's English `text`. A `finding` is the final
 * reviewer's own free text and stays as written (no code to localise).
 */
import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import en from "@/messages/en.json";
import de from "@/messages/de.json";

import { OpenPointsInlineNotice } from "../OpenPointsAtDownload";
import { TerminalReviewDetail } from "../TerminalReviewDetail";
import type { ATSCheck, CheckNote } from "@/lib/ats-report";

const QUOTE = "I led a team of 120 people at Nordhafen Logistik.";

const NOTES: CheckNote[] = [
  // a truth point: the catalog sentence around the document's own words
  { kind: "code", key: "oracle.unbacked", subjects: [QUOTE], text: QUOTE, plain: `“${QUOTE}” — the profile does not back this statement.`, point: true },
  // a truth code fact the catalog lacked before TF-9: its EN diagnostic leaked
  { kind: "code", key: "letter.critic_numeric", subjects: ["30 %"], text: "The critic found a figure that differs: 30 % vs 25 %.", point: true },
  // form facts the catalog lacked before TF-9
  { kind: "code", key: "cv.skills_cap_held", subjects: ["Kanban"], text: "Removed from the skills list for its cap of 12 entries", point: true },
  { kind: "code", key: "cv.language_mixed", subjects: [], text: "Items not in the document language: Teamleitung", point: true },
  { kind: "code", key: "cv.language_shape", subjects: [], text: "The translation changed the number of entries", point: true },
  { kind: "code", key: "letter.language", subjects: [], text: "Sentences not in the letter's language", point: true },
  // a key no catalog knows: the generic line, never the English text
  { kind: "code", key: "cv.brand_new_check", subjects: ["x"], text: "An English diagnostic for the agent.", point: true },
];

function renderBox(locale: "de" | "en", points: CheckNote[] = NOTES) {
  return render(
    <NextIntlClientProvider locale={locale} messages={locale === "de" ? de : en}>
      <OpenPointsInlineNotice info={{ open: true, count: points.length, points, unreviewed: false }} />
    </NextIntlClientProvider>,
  );
}

const lines = () =>
  within(screen.getByTestId("document-download-points-list"))
    .getAllByRole("listitem")
    .map((li) => li.textContent ?? "");

describe("TF-9 — open-point notes in the UI language, quotes verbatim", () => {
  it("German UI: every coded line is German; the quoted document text stays as written", () => {
    renderBox("de");
    const [truth, numeric, capHeld, mixed, shape, letterLang, unknown] = lines();
    expect(truth).toBe(`„${QUOTE}“ – diese Aussage belegt Dein Profil nicht.`);
    expect(numeric).toBe(de.ats.terminalReview.code["letter-critic_numeric"]);
    expect(capHeld).toBe(de.ats.terminalReview.code["cv-skills_cap_held"]);
    expect(mixed).toBe(de.ats.terminalReview.code["cv-language_mixed"]);
    expect(shape).toBe(de.ats.terminalReview.code["cv-language_shape"]);
    expect(letterLang).toBe(de.ats.terminalReview.code["letter-language"]);
    expect(unknown).toBe(de.ats.terminalReview.code.generic);
    // no backend English reaches the German box
    for (const l of lines()) {
      expect(l).not.toMatch(/\b(the|profile does not|Removed from|diagnostic|translation changed)\b/);
    }
  });

  it("English UI: the same lines in English (the agent door's words)", () => {
    renderBox("en");
    const [truth, numeric] = lines();
    expect(truth).toBe(`“${QUOTE}” — your profile does not back this statement.`);
    expect(numeric).toBe("A figure in the letter differs from the one your profile records.");
  });

  it("a reviewer finding is free text: shown as written, never machine-translated", () => {
    const finding: CheckNote = { kind: "finding", text: "Summary overstates scope.", plain: "The summary claims more than the roles show.", point: true };
    renderBox("de", [finding]);
    expect(lines()).toEqual(["The summary claims more than the roles show."]);
  });

  it("the check row reads the same lines: a pipeline note in German, quotes verbatim", () => {
    const check: ATSCheck = {
      id: "terminal-review",
      status: "pass",
      details: "",
      details_key: "terminal-review-advice",
      details_params: { count: 0 },
      notes: [
        { kind: "code", key: "letter.critic_numeric", subjects: [], text: "EN diagnostic" },
        { kind: "note", key: "cv.skill_twin_left_out", subjects: [], text: "Left out of this CV's skills list because …" },
        { kind: "note", key: "cv.missing_terms", subjects: ["SAP PP"], text: "EN note" },
      ],
    } as ATSCheck;
    render(
      <NextIntlClientProvider locale="de" messages={de}>
        <TerminalReviewDetail check={check} documentKind="cv" />
      </NextIntlClientProvider>,
    );
    const code = within(screen.getByTestId("terminal-review-code")).getAllByRole("listitem").map((li) => li.textContent);
    expect(code).toEqual([de.ats.terminalReview.code["letter-critic_numeric"]]);
    const notes = within(screen.getByTestId("terminal-review-notes")).getAllByRole("listitem").map((li) => li.textContent);
    expect(notes[0]).toBe(de.ats.terminalReview.note["cv-skill_twin_left_out"]);
    expect(notes[1]).toContain("„SAP PP“");
    expect(notes.join(" ")).not.toContain("EN note");
  });

  it("de and en catalogs carry the same code and note keys", () => {
    expect(Object.keys(de.ats.terminalReview.code).sort()).toEqual(Object.keys(en.ats.terminalReview.code).sort());
    expect(Object.keys(de.ats.terminalReview.note).sort()).toEqual(Object.keys(en.ats.terminalReview.note).sort());
  });
});
