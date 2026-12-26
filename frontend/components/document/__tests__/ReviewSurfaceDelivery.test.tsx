// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * ADR-099 (UAT-2 fix round, WP-C) on the review SURFACE: the card asks the
 * question its resolver names, with exactly that resolver's answers (cl. 6);
 * the headline counts A + U + the page's counted cards (cl. 3); F is hidden
 * only on a clean loop, S never renders (cl. 2/4); the removal line is
 * collapsed unless a pinned fact was removed (cl. 5); no server prose (cl. 12).
 * The rows below carry the class and resolver the producer stamps — the
 * surface never classifies a kind itself.
 */

import React from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { ReviewSurface, type ReviewSurfaceProps } from "../ReviewSurface";
import { ReviewActionError, refreshedReport } from "@/lib/api/document-review";
import type { ATSReport, DeliveryState } from "@/lib/ats-report";
import { normQuote } from "@/lib/norm-quote";
import { goToStepWhere, pointTextsInOrder } from "./review-steps-helpers";
import type { TruthfulnessReport } from "@/lib/truthfulness-display";
import producedU from "@/lib/__tests__/fixtures/adr099-u-states.json";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const api = vi.hoisted(() => ({
  addEvidence: vi.fn(),
  confirmSupported: vi.fn(),
  takeOut: vi.fn(),
  undoDecision: vi.fn(),
  markWalked: vi.fn(),
  listStations: vi.fn(),
  moveToStation: vi.fn(),
  rewriteAsGoal: vi.fn(),
  translateSpans: vi.fn(),
  recheckDocument: vi.fn(),
  removalEvidence: vi.fn(),
  shortenLetter: vi.fn(),
  keepLetterLength: vi.fn(),
  keepUnreviewed: vi.fn(),
  rereadReview: vi.fn(),
}));
vi.mock("@/lib/api/document-review", async (orig) => {
  const actual = await orig<typeof import("@/lib/api/document-review")>();
  return { ...actual, ...api };
});

type Verdict = NonNullable<TruthfulnessReport>["claims"][number]["verdict"];

const SENTENCE = "Automatisierte Integrationstests für 40 Microservices eingeführt.";

function truth(verdict: Partial<Verdict>, text = SENTENCE): TruthfulnessReport {
  return {
    version: "2",
    document_kind: "cv",
    counts: {},
    stated_limit: "",
    claims: [
      {
        claim: { text, location: "work_history[0].bullets[0]", kind: "achievement" },
        verdict: {
          verdict: "unbacked",
          checker: "numbers",
          evidence: [],
          detail: "No vault evidence for figure(s): 40.",
          ...verdict,
        } as Verdict,
      },
    ],
  };
}

function ats(delivery: DeliveryState | undefined = { loop_clean: true, removals: [], fixed: [] }, checks: NonNullable<ATSReport>["checks"] = []): ATSReport {
  return {
    checks,
    keywords: {
      present: [],
      missing: [],
      missing_claimable: [],
      missing_honest_gap: [],
      present_unsupported: [],
      claimable_concepts: [],
    },
    delivery,
  } as ATSReport;
}

function props(over: Partial<ReviewSurfaceProps> = {}): ReviewSurfaceProps {
  return {
    documentKind: "cv",
    documentId: "cv-1",
    atsReport: ats(),
    truthReport: truth({ delivery_class: "A", resolver: "ask_true" } as Partial<Verdict>),
    criticReport: { ran: true, mount: "cv", advisories: [], dropped_citations: 0 },
    gapClusters: [],
    ...over,
  };
}

const count = () => screen.getByTestId("review-verdict").getAttribute("data-count");

beforeEach(() => {
  Object.values(api).forEach((f) => f.mockReset());
  api.markWalked.mockResolvedValue({ review_state: null });
  api.listStations.mockResolvedValue([]);
});

describe("ADR-099 cl. 6 — one question per resolver, with only its answers", () => {
  it("ask_true: „Stimmt das?“ — yes-with-where and no-remove, nothing else (DE)", () => {
    render(withIntl(<ReviewSurface {...props()} />, "de"));
    const card = screen.getByTestId("review-card");
    expect(card.dataset.resolver).toBe("ask_true");
    expect(within(card).getByTestId("review-card-question").textContent).toBe("Stimmt das?");
    expect(within(card).getByTestId("review-card-claim").textContent).toBe(`„${SENTENCE}“`);
    // #892: „Ja, und zwar bei …“ is now „Ja, stimmt“; the sub line says what comes next.
    expect(within(card).getByTestId("review-answer-yes").textContent).toContain("Ja, stimmt");
    expect(within(card).getByTestId("review-answer-yes").textContent).toContain(
      "Im nächsten Schritt sagst du, wo das war. Dann nimmt Applire es in dein Profil auf.",
    );
    expect(within(card).getByTestId("review-answer-remove").textContent).toContain("Nein, entfernen");
    expect(within(card).queryByTestId("review-action-add")).toBeNull();
    expect(within(card).queryByTestId("review-action-takeout")).toBeNull();
    // #892 replaces the old ruling "no editor handle": without an editor wired in there is none, with one the card offers it (below).
    expect(within(card).queryByTestId("review-answer-edit")).toBeNull();
    expect(count()).toBe("1");
  });

  it("ask_true: an answer that did not change the profile offers profile + recheck + remove (U-13), never remove alone", async () => {
    api.addEvidence.mockResolvedValue({
      testimony: { status: "no_change", changes: [] },
      remove_only: true,
      still_listed: true,
      report: null,
      truthfulness: null,
      review_state: null,
    });
    render(withIntl(<ReviewSurface {...props()} />, "de"));
    fireEvent.click(screen.getByTestId("review-answer-yes"));
    fireEvent.change(screen.getByTestId("review-add-text"), { target: { value: "Bei Nordwind, 2021." } });
    fireEvent.click(screen.getByTestId("review-add-submit"));
    // 785:248: wait for the reply's own text — "answer-yes gone" holds as soon as
    // the answer form opens, before the submit resolves (the CI flake, #813 run).
    await waitFor(() => expect(screen.getByTestId("review-card-why").textContent ?? "").toContain("Dein Profil nennt das mit anderen Worten"));
    const card = screen.getByTestId("review-card");
    expect(within(card).getByTestId("review-card-why").textContent).toContain("Dein Profil nennt das mit anderen Worten");
    expect(within(card).getByTestId("review-nochange-profile").getAttribute("href")).toBe("/profile");
    expect(within(card).getByTestId("review-nochange-recheck")).toBeTruthy();
    expect(within(card).getByTestId("review-answer-remove").textContent).toContain("Entfernen");
    expect(api.addEvidence).toHaveBeenCalledWith("cv", "cv-1", expect.any(String), "Bei Nordwind, 2021.");
  });

  // D-10 (delivery re-run 2026-10-28): on a SKILL the producer grounds by its own
  // words, "Entfernen" alone would delete a true skill — the card offers the
  // action that can clear it (the profile in the person's words + a recheck).
  it("ask_true on a skill (skillNoEvidence): no_change offers profile + recheck + remove, never remove alone", async () => {
    const skill = "Software development with Delphi and .NET";
    api.addEvidence.mockResolvedValue({
      testimony: { status: "no_change", changes: [] },
      remove_only: true,
      still_listed: true,
      report: null,
      truthfulness: null,
      review_state: null,
    });
    api.recheckDocument.mockResolvedValue({ review_state: null });
    const skillTruth = truth({ delivery_class: "A", resolver: "ask_true", detail_key: "skillNoEvidence", detail_params: { skill } } as Partial<Verdict>, skill);
    render(withIntl(<ReviewSurface {...props({ truthReport: skillTruth })} />, "de"));
    fireEvent.click(screen.getByTestId("review-answer-yes"));
    fireEvent.change(screen.getByTestId("review-add-text"), { target: { value: "Bei Nordlicht: Delphi 5 auf .NET." } });
    fireEvent.click(screen.getByTestId("review-add-submit"));
    // 785:248 (Hazelnut build 7): "answer-yes gone" is not the signal that the
    // no_change reply has rendered — the pending state hides it too, and CI read
    // the pre-reply `why` (#813 run, 2026-11-03). Wait for the reply's own text.
    await waitFor(() =>
      expect(screen.getByTestId("review-card-why").textContent ?? "").toContain("mit anderen Worten"),
    );
    const card = screen.getByTestId("review-card");
    const why = within(card).getByTestId("review-card-why").textContent ?? "";
    expect(why).not.toContain("Es bleibt nur: entfernen.");
    expect(within(card).getByTestId("review-nochange-profile").getAttribute("href")).toBe("/profile");
    fireEvent.click(within(card).getByTestId("review-nochange-recheck"));
    await waitFor(() => expect(api.recheckDocument).toHaveBeenCalledWith("cv", "cv-1"));
    expect(within(card).getByTestId("review-answer-remove")).toBeTruthy();
  });

  it("ask_station: „Wohin gehört das?“ lists the owning stations as answers, then remove", async () => {
    api.listStations.mockResolvedValue([
      { station_id: "exp-2", title: "Teamleiterin Plattform", organization: "Nordwind Logistik GmbH" },
    ]);
    api.moveToStation.mockResolvedValue({ changes: [], still_listed: false, report: null, truthfulness: null, review_state: null });
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "A", resolver: "ask_station" } as Partial<Verdict>) })} />, "de"));
    expect(screen.getByTestId("review-card-question").textContent).toBe("Wohin gehört das?");
    const station = await screen.findByTestId("review-answer-station");
    expect(station.textContent).toContain("Teamleiterin Plattform · Nordwind Logistik GmbH");
    expect(screen.getByTestId("review-answer-remove")).toBeTruthy();
    fireEvent.click(station);
    await waitFor(() => expect(api.moveToStation).toHaveBeenCalledWith("cv", "cv-1", expect.any(String), "exp-2"));
  });

  it("ask_station, ADV-4: a refused station lookup (409, profile changed) offers a recheck and removal — never a guessed station; after the recheck the stations are asked again", async () => {
    const tr = truth({ delivery_class: "A", resolver: "ask_station" } as Partial<Verdict>);
    api.listStations
      .mockRejectedValueOnce(new Error("409 action_not_applicable"))
      .mockResolvedValueOnce([{ station_id: "exp-2", title: "Buchhalterin", organization: "Nord Spedition AG" }]);
    api.recheckDocument.mockResolvedValue({ report: ats(), truthfulness: tr, review_state: null });
    render(withIntl(<ReviewSurface {...props({ truthReport: tr })} />, "de"));
    const unsure = await screen.findByTestId("review-stations-unsure");
    expect(unsure.textContent).toContain("keiner Station sicher zuordnen");
    expect(screen.queryByTestId("review-answer-station")).toBeNull();
    expect(screen.queryByTestId("review-stations-none")).toBeNull();
    expect(screen.getByTestId("review-answer-remove")).toBeTruthy();
    fireEvent.click(screen.getByTestId("review-stations-recheck"));
    await waitFor(() => expect(api.recheckDocument).toHaveBeenCalledWith("cv", "cv-1"));
    const station = await screen.findByTestId("review-answer-station");
    expect(station.textContent).toContain("Nord Spedition AG");
    expect(api.listStations).toHaveBeenCalledTimes(2);
    expect(screen.queryByTestId("review-stations-unsure")).toBeNull();
  });

  it("ask_achieved: „Ist das erreicht?“ — yes, or rewrite as a goal", async () => {
    api.rewriteAsGoal.mockResolvedValue({ changes: [], still_listed: false, report: null, truthfulness: null, review_state: null });
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "A", resolver: "ask_achieved" } as Partial<Verdict>) })} />, "de"));
    expect(screen.getByTestId("review-card-question").textContent).toBe("Ist das erreicht?");
    expect(screen.getByTestId("review-answer-yes").textContent).toContain("Ja, erreicht");
    fireEvent.click(screen.getByTestId("review-answer-as-goal"));
    await waitFor(() => expect(api.rewriteAsGoal).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId("review-answer-remove")).toBeNull();
  });

  it("remove_only: „Herausnehmen?“ with the one remove answer", () => {
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "A", resolver: "remove_only" } as Partial<Verdict>) })} />, "de"));
    expect(screen.getByTestId("review-card-question").textContent).toBe("Herausnehmen?");
    expect(screen.getAllByRole("button").filter((b) => b.dataset.testid?.startsWith("review-answer-"))).toHaveLength(1);
  });

  it("cl. 12: the card never shows the server's English detail", () => {
    render(withIntl(<ReviewSurface {...props()} />, "de"));
    expect(screen.getByTestId("review-surface").textContent ?? "").not.toContain("No vault evidence");
  });
});

describe("ADR-099 cl. 2 / 4 — classes", () => {
  it("F is hidden on a clean loop and counted in the passed line", () => {
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "F", resolver: "ask_true" } as Partial<Verdict>), atsReport: ats({ loop_clean: true, removals: [], fixed: ["cv-language"] }) })} />, "de"));
    expect(screen.queryByTestId("review-card")).toBeNull();
    expect(count()).toBe("0");
    expect(screen.getByTestId("review-passed-checks").textContent).toMatch(/^2 Prüfungen bestanden/);
  });

  it("F is NOT hidden when the loop did not finish clean (loop_clean null) — it falls back to its card", () => {
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "F", resolver: "ask_true" } as Partial<Verdict>), atsReport: ats({ loop_clean: null, removals: [] }) })} />, "de"));
    expect(screen.getByTestId("review-card")).toBeTruthy();
    expect(count()).toBe("1");
  });

  it("S never renders and never counts", () => {
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "S", resolver: null } as Partial<Verdict>) })} />, "de"));
    expect(screen.queryByTestId("review-card")).toBeNull();
    expect(count()).toBe("0");
    expect(screen.getByTestId("review-verdict").textContent).toBe("Nichts braucht dich mehr – das Dokument ist versandbereit.");
  });

  it("a U check is one counted „Nicht geprüft“ row with „Jetzt prüfen“", async () => {
    api.recheckDocument.mockResolvedValue({ report: null, truthfulness: null, review_state: null });
    // Producer shape (ats_audit `_document_language_check`, registry
    // "ats:document-language@not_applicable" → U recheck): the check did not run.
    const checks = [{ id: "document-language", status: "not_applicable" as const, details: "x", details_key: "document-language-not-applicable", delivery_class: "U" as const, resolver: "recheck" }];
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "S" } as Partial<Verdict>), atsReport: ats(undefined, checks) })} />, "de"));
    const box = screen.getByTestId("review-unknown");
    expect(box.textContent).toContain("Nicht geprüft");
    expect(count()).toBe("1");
    fireEvent.click(within(box).getByTestId("review-unknown-recheck"));
    await waitFor(() => expect(api.recheckDocument).toHaveBeenCalledWith("cv", "cv-1"));
  });
});

describe("ADR-099 cl. 3 — the page's own cards count in the same number", () => {
  it("a counted extra card adds to the headline; an uncounted one does not", () => {
    render(
      withIntl(
        <ReviewSurface
          {...props({
            extraCards: [
              { key: "signature", counted: true, node: <p>signature card</p> },
              { key: "note", counted: false, node: <p>note</p> },
            ],
          })}
        />,
        "de",
      ),
    );
    expect(count()).toBe("2");
    expect(screen.getByTestId("review-extra-signature").dataset.counted).toBe("true");
    expect(screen.getByTestId("review-extra-note").dataset.counted).toBe("false");
    // #892: the headline and the look line are gone; the counted card is a step to look at, the uncounted one is always shown.
    expect(screen.getByTestId("review-verdict").textContent).toBe("Zum Ansehen");
    expect(screen.queryByTestId("review-verdict-look")).toBeNull();
    expect(screen.getByTestId("review-verdict").dataset.look).toBe("2");
    expect(screen.getByTestId("review-verdict").dataset.decide).toBe("0");
    expect(screen.getByTestId("review-step").dataset.kind).toBe("question");
    // the counted card is mounted but hidden until its step; the uncounted one is always shown
    expect(screen.getByTestId("review-extra-signature").hidden).toBe(true);
    expect(screen.getByTestId("review-extra-note").hidden).toBe(false);
    goToStepWhere((s) => s.dataset.kind === "extra");
    expect(screen.getByTestId("review-extra-signature").hidden).toBe(false);
  });
});

describe("ADR-099 cl. 5 — the removal line", () => {
  const removals = (pinned: boolean) => ({
    loop_clean: true,
    removals: [
      { text: "Leitete 12 Personen.", kind: "unbacked", section: "work_history[0]", pinned: false },
      { text: "SAP S/4HANA-Migration verantwortet.", kind: "unbacked", section: "work_history[1]", pinned },
    ],
    fixed: [],
  });

  it("collapsed by default: one line with the count, items hidden, never counted", () => {
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "S" } as Partial<Verdict>), atsReport: ats(removals(false)) })} />, "de"));
    const line = screen.getByTestId("review-removals");
    expect(line.dataset.expanded).toBe("false");
    expect(line.textContent).toContain("2 Stellen");
    expect(screen.queryAllByTestId("review-removal-item")).toHaveLength(0);
    expect(count()).toBe("0");
    fireEvent.click(screen.getByTestId("review-removals-toggle"));
    expect(screen.getAllByTestId("review-removal-item")).toHaveLength(2);
  });

  it("a removed PINNED fact forces the line open and is marked", () => {
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "S" } as Partial<Verdict>), atsReport: ats(removals(true)) })} />, "de"));
    expect(screen.getByTestId("review-removals").dataset.expanded).toBe("true");
    const pinned = screen.getAllByTestId("review-removal-item").find((i) => i.dataset.pinned === "true")!;
    expect(pinned.textContent).toContain("Festgelegter Fakt");
  });

  it("„Doch, stimmt – wo?“ sends the user's own words to the removal-evidence door", async () => {
    api.removalEvidence.mockResolvedValue({ testimony: { status: "applied", changes: [{}] }, review_state: null });
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "S" } as Partial<Verdict>), atsReport: ats(removals(false)) })} />, "de"));
    fireEvent.click(screen.getByTestId("review-removals-toggle"));
    fireEvent.click(screen.getAllByTestId("review-removal-where")[0]);
    fireEvent.change(screen.getByTestId("review-removal-text"), { target: { value: "Bei Nordwind, Team von 12." } });
    fireEvent.click(screen.getByTestId("review-removal-submit"));
    await waitFor(() =>
      expect(api.removalEvidence).toHaveBeenCalledWith("cv", "cv-1", "Leitete 12 Personen.", "Bei Nordwind, Team von 12."),
    );
  });

  // D-9 (delivery run 2026-10-28): the answer's outcome is the PRODUCER's, and it
  // survives a reload — never "Nichts Neues gefunden" over a removal that stands,
  // never the question again.
  const SKILL = "Technical strategy and roadmapping";
  const skillRemoval = { loop_clean: true, removals: [{ text: SKILL, kind: "oracle:skillNoEvidence", section: "skills", pinned: false }], fixed: [] };
  const stateWith = (answer: Record<string, unknown>) => ({ walked_at: null, decisions: [], removal_answers: { [normQuote(SKILL)]: answer } });
  const sRemovalProps = (reviewState: unknown) =>
    props({ truthReport: truth({ delivery_class: "S" } as Partial<Verdict>), atsReport: ats(skillRemoval as DeliveryState), reviewState: reviewState as never });

  it("D-9: a skill answer the producer still does not back says so after a reload, with the way to the profile", () => {
    render(withIntl(<ReviewSurface {...sRemovalProps(stateWith({ status: "no_change", backed: false }))} />, "de"));
    fireEvent.click(screen.getByTestId("review-removals-toggle"));
    const result = screen.getByTestId("review-removal-result");
    expect(result.dataset.backed).toBe("false");
    expect(result.textContent).toContain("Dein Profil nennt „Technical strategy and roadmapping“ nicht in diesen Worten");
    expect(result.textContent).not.toContain("steht schon in deinem Profil");
    expect(screen.getByTestId("review-removal-profile").getAttribute("href")).toBe("/profile");
    expect(screen.queryByTestId("review-removal-where")).toBeNull();
  });

  it("D-9: the fresh answer shows the producer's re-check from the returned state, not the reconcile's words", async () => {
    api.removalEvidence.mockResolvedValue({
      testimony: { status: "applied", changes: [{}] },
      review_state: stateWith({ status: "applied", backed: true }),
    });
    render(withIntl(<ReviewSurface {...sRemovalProps(null)} />, "de"));
    fireEvent.click(screen.getByTestId("review-removals-toggle"));
    fireEvent.click(screen.getByTestId("review-removal-where"));
    fireEvent.change(screen.getByTestId("review-removal-text"), { target: { value: "Technical strategy and roadmapping at Corvane." } });
    fireEvent.click(screen.getByTestId("review-removal-submit"));
    const result = await screen.findByTestId("review-removal-result");
    expect(result.dataset.backed).toBe("true");
    expect(result.textContent).toContain("die nächste Fassung kann es wieder aufnehmen");
  });

  it("D-9: a stored answer that changed nothing stays answered after a reload (no second question)", () => {
    render(withIntl(<ReviewSurface {...props({ truthReport: truth({ delivery_class: "S" } as Partial<Verdict>), atsReport: ats(removals(false)),
      reviewState: { walked_at: null, decisions: [], removal_answers: { [normQuote("Leitete 12 Personen.")]: { status: "no_change" } } } as never })} />, "de"));
    fireEvent.click(screen.getByTestId("review-removals-toggle"));
    const items = screen.getAllByTestId("review-removal-item");
    expect(items[0].textContent).toContain("Deine Antwort ist gespeichert");
    expect(items[0].querySelector('[data-testid="review-removal-where"]')).toBeNull();
    expect(items[1].querySelector('[data-testid="review-removal-where"]')).not.toBeNull();
  });
});

describe("ADR-099 cl. 7 — page length has ONE place, counted once", () => {
  const pageCheck = {
    id: "page-length",
    status: "fail" as const,
    details_key: "page-length-letter",
    details_params: { pages: 2, letterPages: 1 },
    delivery_class: "A" as const,
    resolver: "page_length",
  };
  const clean: TruthfulnessReport = { version: "2", document_kind: "cv", counts: {}, stated_limit: "", claims: [] };

  it("the letter's card: title, both answers labelled, the filled one without a light background, counted once", () => {
    render(withIntl(<ReviewSurface {...props({ documentKind: "cover-letter", documentId: "cl-1", truthReport: clean, atsReport: ats(undefined, [pageCheck]) })} />, "de"));
    const card = screen.getByTestId("review-letter-page");
    expect(screen.getByTestId("review-step").dataset.kind).toBe("letterPage");
    expect(card.textContent).toContain("Dein Anschreiben braucht 2 Seiten statt 1 Seite");
    expect(within(card).getByTestId("review-letter-page-keep").textContent).toBe("2 Seiten behalten");
    const cut = within(card).getByTestId("review-letter-page-cut");
    expect(cut.textContent).toBe("Auf 1 Seite kürzen");
    // Tailwind resolves bg-*/text-* conflicts by stylesheet order: a filled
    // button that also carries the outline's light background renders white on white.
    expect(cut.className).toContain("bg-teal");
    expect(cut.className).not.toMatch(/bg-surface|text-on-surface/);
    expect(count()).toBe("1");
  });

  it("„kürzen“ calls the letter's shorten door; „behalten“ the keep door", async () => {
    api.shortenLetter.mockResolvedValue({ changes: [{ section_id: "body", before: "A. B.", after: "A." }], still_listed: false, report: ats(), truthfulness: null, review_state: null });
    api.keepLetterLength.mockResolvedValue({ report: ats(), truthfulness: null, review_state: null });
    const p = props({ documentKind: "cover-letter", documentId: "cl-1", truthReport: clean, atsReport: ats(undefined, [pageCheck]) });
    const { unmount } = render(withIntl(<ReviewSurface {...p} />, "de"));
    fireEvent.click(screen.getByTestId("review-letter-page-cut"));
    await waitFor(() => expect(api.shortenLetter).toHaveBeenCalledWith("cl-1"));
    await waitFor(() => expect(screen.getByTestId("review-letter-page-result")).toBeTruthy());
    unmount();
    render(withIntl(<ReviewSurface {...p} />, "de"));
    fireEvent.click(screen.getByTestId("review-letter-page-keep"));
    await waitFor(() => expect(api.keepLetterLength).toHaveBeenCalledWith("cl-1"));
  });

  it("on the CV the page's own card is the ONE page card: the report row adds no second card and no second count", () => {
    const pageCard = { key: "page-length", counted: true, node: <div data-testid="cv-page-card-stub" /> };
    render(withIntl(<ReviewSurface {...props({ truthReport: clean, atsReport: ats(undefined, [{ ...pageCheck, details_key: "page-length-cv" }]), extraCards: [pageCard] })} />, "de"));
    expect(screen.queryByTestId("review-letter-page")).toBeNull();
    expect(screen.getAllByTestId("cv-page-card-stub")).toHaveLength(1);
    expect(count()).toBe("1");
  });
});

describe("ADV-10 / ADV-11 — the „Nicht geprüft“ words match the producer's state (fixture generated from the producers)", () => {
  const clean: TruthfulnessReport = { version: "2", document_kind: "cv", counts: {}, stated_limit: "", claims: [] };
  const WORDS: Record<string, { title: string; body: string }> = {
    "terminal-review-not-run": { title: "Nicht geprüft: Schlussprüfung", body: "Die Schlussprüfung lief für dieses Dokument nicht" },
    "terminal-review-incomplete": { title: "Nicht zu Ende geprüft: Schlussprüfung", body: "nicht zu Ende laufen" },
    "terminal-review-unnamed": { title: "Nicht zu Ende geprüft: Schlussprüfung", body: "nicht zu Ende laufen" },
    // R-2: the fixture rows carry no delta (a legacy document) → the reworded legacy card.
    "terminal-review-unverified": { title: "Nach der letzten Prüfung noch überarbeitet", body: "nicht gespeichert" },
    "terminal-review-unverified-clean": { title: "Nach der letzten Prüfung noch überarbeitet", body: "nicht gespeichert" },
    "duplicate-bullets": { title: "Gefunden, aber nicht behoben:", body: "hat etwas gefunden" },
  };

  it.each((producedU as NonNullable<ATSReport>["checks"]).map((r) => [r.details_key as string, r] as const))(
    "%s: state-true title and body, ONE action (the stamped resolver)",
    (key, row) => {
      const onRegenerate = vi.fn();
      const loop = row.id === "duplicate-bullets" ? { loop_clean: false, removals: [], fixed: [] } : { loop_clean: true, removals: [], fixed: [] };
      render(withIntl(<ReviewSurface {...props({ truthReport: clean, atsReport: ats(loop as DeliveryState, [row]), onRegenerate })} />, "de"));
      const box = screen.getByTestId("review-unknown");
      expect(box.querySelector("h4")!.textContent).toContain(WORDS[key].title);
      expect(within(box).getByTestId("review-unknown-body").textContent).toContain(WORDS[key].body);
      if (key !== "terminal-review-not-run") expect(box.textContent).not.toContain("lief für dieses Dokument nicht");
      const legacy = key.startsWith("terminal-review-unverified");
      expect(within(box).getAllByRole("button")).toHaveLength(legacy ? 2 : 1);
      expect(within(box).getByTestId("review-unknown-regenerate")).toBeTruthy();
      // #892: "Passt so" on an unreviewed change is the shared keep button.
      if (legacy) expect(within(box).getByTestId("review-open-points-keep")).toBeTruthy();
      expect(count()).toBe("1");
    },
  );

  it("ADV-11: the critic report NULL (the in-loop critic raised) renders the counted „Nicht geprüft: Kohärenz-Hinweis“ with a new version", () => {
    render(withIntl(<ReviewSurface {...props({ truthReport: clean, criticReport: null, onRegenerate: vi.fn() })} />, "de"));
    const box = screen.getByTestId("review-unknown");
    expect(box.querySelector("h4")!.textContent).toBe("Nicht geprüft: Kohärenz-Hinweis");
    expect(within(box).getByTestId("review-unknown-regenerate")).toBeTruthy();
    expect(count()).toBe("1");
  });
});


describe("R-2 — the „changed after the last check“ card", () => {
  const clean: TruthfulnessReport = { version: "2", document_kind: "cv", counts: {}, stated_limit: "", claims: [] };
  const HASH = "0123456789abcdef";
  const CHANGES = [
    { section_id: "summary", before: "Alt eins. Gemeinsamer Satz.", after: "Neu eins. Gemeinsamer Satz." },
    { section_id: "work_history[0]", before: "Alte Aufgabe.", after: "Neue Aufgabe." },
  ];
  const unverified = (over: Record<string, unknown> = {}) =>
    ({
      id: "terminal-review",
      status: "warn",
      details_key: "terminal-review-unverified",
      delivery_class: "U",
      resolver: "regenerate",
      notes: [{ kind: "finding", plain: "Eine Zahl wirkt aufgebläht." }, { kind: "finding" }],
      unreviewed_changes: CHANGES,
      unreviewed_changes_hash: HASH,
      ...over,
    }) as NonNullable<ATSReport>["checks"][number];
  const withCheck = (check: ReturnType<typeof unverified>, over: Partial<ReviewSurfaceProps> = {}) =>
    props({ truthReport: clean, atsReport: ats(undefined, [check]), onRegenerate: vi.fn(), ...over });
  const keptState = (basis: string | null, action = "kept") => ({
    walked_at: null,
    decisions: [{ finding_key: "send:terminal-review", label: "x", action, at: "t", undo: null, basis }],
  });

  it("with changes: notes, before/after hunks and two actions, no regenerate; counted once", () => {
    render(withIntl(<ReviewSurface {...withCheck(unverified(), { onEditFinding: vi.fn() })} />, "de"));
    // #892: one step per changed passage — two changes, two points to decide, the title in the singular.
    expect(screen.getByTestId("review-verdict").textContent).toBe("Punkt 1 von 2");
    expect(screen.getByTestId("review-step").dataset.kind).toBe("passage");
    const box = screen.getByTestId("review-unknown");
    expect(box.dataset.state).toBe("earlierDraft");
    expect(box.querySelector("h4")!.textContent).toBe("Lies diese Stelle bitte selbst gegen");
    expect(within(box).getByTestId("review-unknown-body").textContent).toContain("deinen Lebenslauf zum Schluss geprüft");
    expect(box.textContent).toContain("Die Prüfung hatte angemerkt:");
    expect(box.textContent).toContain("Eine Zahl wirkt aufgebläht.");
    const changes = within(box).getByTestId("review-unknown-changes");
    expect(within(changes).getAllByTestId("review-takeout-hunk")).toHaveLength(1);
    expect(within(changes).getByTestId("review-takeout-before").textContent).toContain("Alt eins.");
    expect(within(box).getByTestId("review-open-points-keep").textContent).toContain("Alle 2 offenen Punkte so lassen");
    expect(within(box).getByTestId("review-unknown-edit").textContent).toContain("Selbst bearbeiten");
    expect(within(box).queryByTestId("review-unknown-regenerate")).toBeNull();
    expect(count()).toBe("1");
    // the second changed passage is the next step
    fireEvent.click(screen.getByTestId("review-step-next"));
    expect(screen.getByTestId("review-verdict").textContent).toBe("Punkt 2 von 2");
    expect(within(screen.getByTestId("review-unknown-changes")).getByTestId("review-takeout-before").textContent).toContain("Alte Aufgabe.");
  });

  it("786:290 — a passage removed with nothing in its place says so; a rewrite does not", () => {
    const removal = [
      { section_id: "work_history[0]", before: "Schnittstelle zu Einkauf. Führt zwei Bereiche.", after: "Führt zwei Bereiche." },
    ];
    render(withIntl(<ReviewSurface {...withCheck(unverified({ unreviewed_changes: [...removal, CHANGES[1]] }))} />, "de"));
    // #892: each changed passage is its own step.
    const first = within(screen.getByTestId("review-unknown-changes")).getAllByTestId("review-takeout-hunk");
    expect(first).toHaveLength(1);
    expect(within(first[0]).getByTestId("review-takeout-before").textContent).toContain("Schnittstelle zu Einkauf.");
    expect(within(first[0]).getByTestId("review-takeout-removed").textContent).toBe("Diese Stelle wurde gestrichen.");
    fireEvent.click(screen.getByTestId("review-step-next"));
    const second = within(screen.getByTestId("review-unknown-changes")).getAllByTestId("review-takeout-hunk");
    expect(second).toHaveLength(1);
    expect(within(second[0]).queryByTestId("review-takeout-removed")).toBeNull();
  });

  it("no plain note → no „Die Prüfung hatte angemerkt“ block; the letter says „Anschreiben“", () => {
    render(withIntl(<ReviewSurface {...withCheck(unverified({ notes: [{ kind: "finding" }] }), { documentKind: "cover-letter" })} />, "de"));
    const box = screen.getByTestId("review-unknown");
    expect(box.textContent).not.toContain("Die Prüfung hatte angemerkt");
    expect(within(box).getByTestId("review-unknown-body").textContent).toContain("dein Anschreiben");
  });

  it("Passt so calls keepUnreviewed and applies the returned state", async () => {
    const onRefresh = vi.fn();
    api.keepUnreviewed.mockResolvedValue({ review_state: keptState(HASH) });
    render(withIntl(<ReviewSurface {...withCheck(unverified(), { onRefresh })} />, "de"));
    fireEvent.click(screen.getByTestId("review-open-points-keep"));
    await waitFor(() => expect(api.keepUnreviewed).toHaveBeenCalledWith("cv", "cv-1", true, HASH));
    await waitFor(() => expect(onRefresh).toHaveBeenCalledWith({ review_state: keptState(HASH) }, { documentChanged: false }));
  });

  it("acknowledged (state survives a reload): one decided line, no buttons, count 0, never hidden; Rückgängig withdraws", async () => {
    const onRefresh = vi.fn();
    api.keepUnreviewed.mockResolvedValue({ review_state: { walked_at: null, decisions: [] } });
    render(withIntl(<ReviewSurface {...withCheck(unverified(), { reviewState: keptState(HASH), onRefresh })} />, "de"));
    const line = screen.getByTestId("review-unknown-acknowledged");
    expect(line.textContent).toContain("Von dir gegengelesen: 2 Stellen, die Applire nach der letzten Prüfung geändert hat.");
    expect(screen.queryByTestId("review-open-points-keep")).toBeNull();
    expect(screen.queryByTestId("review-unknown-edit")).toBeNull();
    expect(screen.queryByTestId("review-step")).toBeNull();
    expect(count()).toBe("0");
    fireEvent.click(screen.getByTestId("review-unknown-ok-undo"));
    await waitFor(() => expect(api.keepUnreviewed).toHaveBeenCalledWith("cv", "cv-1", false, null));
    await waitFor(() => expect(onRefresh).toHaveBeenCalled());
  });

  it("a decision on another delta (basis differs) does not acknowledge: the card is back and counted", () => {
    render(withIntl(<ReviewSurface {...withCheck(unverified(), { reviewState: keptState("aaaaaaaaaaaaaaaa") })} />, "de"));
    expect(screen.queryByTestId("review-unknown-acknowledged")).toBeNull();
    expect(screen.getByTestId("review-open-points-keep")).toBeTruthy();
    expect(count()).toBe("1");
  });

  it("legacy (no delta): reworded copy, Passt so + regenerate", () => {
    const onRegenerate = vi.fn();
    render(
      withIntl(<ReviewSurface {...withCheck(unverified({ unreviewed_changes: null, unreviewed_changes_hash: null }), { onRegenerate })} />, "de"),
    );
    const box = screen.getByTestId("review-unknown");
    expect(box.querySelector("h4")!.textContent).toBe("Nach der letzten Prüfung noch überarbeitet");
    expect(within(box).queryByTestId("review-unknown-changes")).toBeNull();
    expect(within(box).getByTestId("review-open-points-keep")).toBeTruthy();
    fireEvent.click(within(box).getByTestId("review-unknown-regenerate"));
    expect(onRegenerate).toHaveBeenCalled();
    expect(count()).toBe("1");
  });

  it("legacy acknowledged with basis null → decided line, count 0", () => {
    render(
      withIntl(
        <ReviewSurface {...withCheck(unverified({ unreviewed_changes: null, unreviewed_changes_hash: null }), { reviewState: keptState(null) })} />,
        "de",
      ),
    );
    const line = screen.getByTestId("review-unknown-acknowledged");
    expect(line.textContent).toContain("Von dir gegengelesen.");
    expect(line.textContent).not.toContain("0 Stellen");
    expect(count()).toBe("0");
  });

  it("Selbst bearbeiten (CV) opens the editor with targets from the first after-hunk", () => {
    const onEditFinding = vi.fn();
    render(withIntl(<ReviewSurface {...withCheck(unverified(), { onEditFinding })} />, "de"));
    fireEvent.click(screen.getByTestId("review-unknown-edit"));
    expect(onEditFinding).toHaveBeenCalledTimes(1);
    const req = onEditFinding.mock.calls[0][0];
    expect(req.findingKey).toBe("send:terminal-review");
    expect(req.targets).toEqual([{ form: "Neu eins." }]);
    expect(req.placeIndex).toBe(0);
  });

  it("Selbst bearbeiten carries the delta's section_id so the page opens THAT section (D1)", () => {
    const onEditFinding = vi.fn();
    render(withIntl(<ReviewSurface {...withCheck(unverified(), { onEditFinding })} />, "de"));
    fireEvent.click(screen.getByTestId("review-unknown-edit"));
    expect(onEditFinding.mock.calls[0][0].sectionId).toBe(CHANGES[0].section_id);
  });

  it("Selbst bearbeiten (letter) calls onEditFinding too (the page opens the body)", () => {
    const onEditFinding = vi.fn();
    render(withIntl(<ReviewSurface {...withCheck(unverified(), { documentKind: "cover-letter", documentId: "cl-1", onEditFinding })} />, "de"));
    fireEvent.click(screen.getByTestId("review-unknown-edit"));
    expect(onEditFinding).toHaveBeenCalledTimes(1);
  });

  it("stale delta (the after text is not in the live document) still renders and edit still opens the editor", () => {
    const onEditFinding = vi.fn();
    const stale = [{ section_id: "summary", before: "Vorher ganz anders.", after: "Nachher steht nirgends mehr." }];
    render(withIntl(<ReviewSurface {...withCheck(unverified({ unreviewed_changes: stale }), { onEditFinding })} />, "de"));
    expect(screen.getByTestId("review-unknown-changes")).toBeTruthy();
    fireEvent.click(screen.getByTestId("review-unknown-edit"));
    expect(onEditFinding).toHaveBeenCalledTimes(1);
  });

  it("English copy", () => {
    render(withIntl(<ReviewSurface {...withCheck(unverified())} />, "en"));
    const box = screen.getByTestId("review-unknown");
    expect(box.querySelector("h4")!.textContent).toBe("Please re-read this passage yourself");
    expect(within(box).getByTestId("review-open-points-keep").textContent).toContain("Keep all 2 open points as they are");
    expect(box.textContent).toContain("The check had noted:");
  });
});

describe("WP-C — the open points of a reviewed final draft: one decision card", () => {
  const clean: TruthfulnessReport = { version: "2", document_kind: "cv", counts: {}, stated_limit: "", claims: [] };
  const HASH = "fedcba9876543210";
  const openCheck = (over: Record<string, unknown> = {}) =>
    ({
      id: "terminal-review",
      status: "fail",
      details_key: "terminal-review-open",
      details_params: { count: 2 },
      delivery_class: "A",
      resolver: "decide_open",
      // DH item 2: the server's shape — two points (marked) and one code fact beside them.
      notes: [
        { kind: "finding", text: "raw EN prose", plain: "Eine Zahl wirkt aufgebläht.", point: true },
        { kind: "finding", text: "raw EN prose 2", plain: "Ein Satz steht zweimal da.", point: true },
        { kind: "code", key: "cv.role_budget", subjects: ["Nordwind GmbH"], text: "Over the per-role bullet budget", point: false },
      ],
      open_points_hash: HASH,
      ...over,
    }) as NonNullable<ATSReport>["checks"][number];
  const withOpen = (over: Partial<ReviewSurfaceProps> = {}, check = openCheck()) =>
    props({ truthReport: clean, atsReport: ats(undefined, [check]), onRegenerate: vi.fn(), ...over });
  const keptState = (basis: string | null) => ({
    walked_at: null,
    decisions: [{ finding_key: "send:terminal-review", label: "x", action: "kept", at: "t", undo: null, basis }],
  });

  it("(a) an open check renders the card, lists the points keyed; ONE count everywhere (DH item 2)", () => {
    render(withIntl(<ReviewSurface {...withOpen({ onEditFinding: vi.fn() })} />, "de"));
    // #892: the card with its list is gone — each open point is a step of its own, the title's n is the position line.
    expect(screen.queryByTestId("review-open-points")).toBeNull();
    expect(screen.queryByTestId("review-open-points-list")).toBeNull();
    const card = screen.getByTestId("review-surface");
    expect(screen.getByTestId("review-verdict").textContent).toBe("Punkt 1 von 2");
    // the 2 steps = the 2 points; the code fact is listed apart, not as a point
    expect(screen.getByTestId("review-step").dataset.kind).toBe("point");
    expect(pointTextsInOrder()).toEqual(["Eine Zahl wirkt aufgebläht.", "Ein Satz steht zweimal da."]);
    const also = screen.getByTestId("review-open-points-also");
    expect(also.textContent).toContain("Im fertigen Lebenslauf außerdem offen:");
    expect(also.textContent).toContain("Bei Nordwind GmbH stehen mehr Stichpunkte als vorgesehen.");
    expect(card.textContent).not.toContain("raw EN prose");
    expect(card.textContent).not.toContain("cv.role_budget");
    expect(within(card).getByTestId("review-open-points-keep").textContent).toContain("Alle 2 offenen Punkte so lassen");
    expect(within(card).getByTestId("review-open-points-edit")).toBeTruthy();
    expect(within(card).getByTestId("review-open-points-regenerate")).toBeTruthy();
    // the headline (and the tab / phone badge, same view.count) says what the card says
    expect(count()).toBe("2");
    // GB-20: the two points hold the download
    expect(screen.getByTestId("review-verdict").dataset.decide).toBe("2");
    expect(screen.queryByTestId("review-verdict-look")).toBeNull();
  });

  it("DH-1: advice (coverage / form) sits on the same card under its own heading, uncounted", () => {
    const check = openCheck({
      details_params: { count: 1 },
      notes: [
        { kind: "finding", text: "raw", plain: "Eine Zahl wirkt aufgebläht.", point: true, tag: "truth" },
        { kind: "finding", text: "raw 2", plain: "Mehrschichtbetrieb fehlt im Lebenslauf.", point: false, advice: true, tag: "coverage" },
        { kind: "finding", text: "raw 3", plain: "Die Skill-Liste ist zu lang.", point: false, advice: true, tag: "form" },
      ],
    });
    render(withIntl(<ReviewSurface {...withOpen({}, check)} />, "de"));
    const card = screen.getByTestId("review-surface");
    expect(screen.getByTestId("review-verdict").textContent).toBe("Punkt 1 von 1");
    expect(pointTextsInOrder()).toEqual(["Eine Zahl wirkt aufgebläht."]);
    // one point: the keep names that one point
    expect(within(card).getByTestId("review-open-points-keep").textContent).toContain("Passt so – so lassen");
    const advice = within(card).getByTestId("review-open-points-advice");
    expect(advice.textContent).toContain("Optional – kannst du so lassen:");
    expect(within(advice).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      "Mehrschichtbetrieb fehlt im Lebenslauf.",
      "Die Skill-Liste ist zu lang.",
    ]);
    expect(count()).toBe("1");
  });

  it("DH-1: advice only — a card without a decision, counted 0, nothing to keep", () => {
    const check = {
      id: "terminal-review",
      status: "pass",
      details_key: "terminal-review-advice",
      details_params: { count: 2 },
      delivery_class: "S",
      resolver: null,
      notes: [
        { kind: "finding", text: "raw", plain: "Mehrschichtbetrieb fehlt im Lebenslauf.", point: false, advice: true, tag: "coverage" },
        { kind: "code", key: "cv.skills_cap", subjects: ["S3"], text: "cap", point: false },
      ],
    } as unknown as NonNullable<ATSReport>["checks"][number];
    render(withIntl(<ReviewSurface {...withOpen({}, check)} />, "en"));
    expect(screen.queryByTestId("review-open-points")).toBeNull();
    const card = screen.getByTestId("review-advice");
    expect(card.textContent).toContain("Our final check found nothing you need to change. For your judgement:");
    expect(card.textContent).toContain("Optional – fine to leave as is:");
    expect(card.textContent).toContain("Mehrschichtbetrieb fehlt im Lebenslauf.");
    expect(card.querySelector("button")).toBeNull();
    expect(count()).toBe("0");
  });

  it("ruling T-6: a point whose words are not in the document says so under it, on both cards", () => {
    const unanchored = {
      kind: "finding", text: "raw u", plain: "Der Brief nennt ein Team von 30 Personen.", point: false, advice: true,
      tag: "truth", anchor: "Team von 30", anchor_found: false,
    };
    const check = openCheck({
      details_params: { count: 1 },
      notes: [
        { kind: "finding", text: "raw", plain: "Eine Zahl wirkt aufgebläht.", point: true, tag: "truth", anchor: "40 %" },
        { kind: "finding", text: "raw 2", plain: "Mehrschichtbetrieb fehlt im Lebenslauf.", point: false, advice: true, tag: "coverage", anchor: "Mehrschichtbetrieb" },
        unanchored,
      ],
    });
    const { unmount } = render(withIntl(<ReviewSurface {...withOpen({}, check)} />, "de"));
    const advice = screen.getByTestId("review-open-points-advice");
    const lines = within(advice).getAllByTestId("review-anchor-not-found");
    expect(lines.map((x) => x.textContent)).toEqual([
      "Bezieht sich auf Text, der so nicht in deinem Dokument steht.",
    ]);
    expect(lines[0].closest("li")!.textContent).toContain("Der Brief nennt ein Team von 30 Personen.");
    // a point that holds, and advice whose words were found, carry no such line
    expect(within(screen.getByTestId("review-step")).queryByTestId("review-anchor-not-found")).toBeNull();
    expect(count()).toBe("1");
    unmount();
    const onlyAdvice = {
      id: "terminal-review", status: "pass", details_key: "terminal-review-advice", details_params: { count: 1 },
      delivery_class: "S", resolver: null, notes: [unanchored],
    } as unknown as NonNullable<ATSReport>["checks"][number];
    render(withIntl(<ReviewSurface {...withOpen({}, onlyAdvice)} />, "en"));
    expect(within(screen.getByTestId("review-advice")).getByTestId("review-anchor-not-found").textContent).toBe(
      "Refers to text that is not in your document as written.",
    );
    expect(count()).toBe("0");
  });

  it("the letter says „Anschreiben“ beside its points (the card title with „es“ is gone, #892)", () => {
    render(withIntl(<ReviewSurface {...withOpen({ documentKind: "cover-letter" })} />, "de"));
    expect(screen.queryByTestId("review-open-points")).toBeNull();
    expect(screen.getByTestId("review-open-points-also").textContent).toContain("Im fertigen Anschreiben außerdem offen:");
  });

  it("(b) a kept decision with the same basis: decided line, no buttons, count 0, never hidden", async () => {
    const onRefresh = vi.fn();
    api.keepUnreviewed.mockResolvedValue({ review_state: { walked_at: null, decisions: [] } });
    render(withIntl(<ReviewSurface {...withOpen({ reviewState: keptState(HASH), onRefresh })} />, "de"));
    expect(screen.queryByTestId("review-step")).toBeNull();
    expect(screen.getByTestId("review-open-points-decided").textContent).toContain("2 Punkte von dir so gelassen");
    expect(screen.queryByTestId("review-open-points-keep")).toBeNull();
    expect(count()).toBe("0");
    fireEvent.click(screen.getByTestId("review-open-points-undo"));
    await waitFor(() => expect(api.keepUnreviewed).toHaveBeenCalledWith("cv", "cv-1", false, null));
  });

  it("(c) a kept decision on a different basis is void: the card is back and counted", () => {
    render(withIntl(<ReviewSurface {...withOpen({ reviewState: keptState("aaaaaaaaaaaaaaaa") })} />, "de"));
    expect(screen.getByTestId("review-step").dataset.kind).toBe("point");
    expect(screen.queryByTestId("review-open-points-decided")).toBeNull();
    expect(count()).toBe("2");
  });

  it("(d) Keep as is calls keepUnreviewed with keep=true and applies the state", async () => {
    const onRefresh = vi.fn();
    api.keepUnreviewed.mockResolvedValue({ review_state: keptState(HASH) });
    render(withIntl(<ReviewSurface {...withOpen({ onRefresh })} />, "en"));
    fireEvent.click(screen.getByTestId("review-open-points-keep"));
    await waitFor(() => expect(api.keepUnreviewed).toHaveBeenCalledWith("cv", "cv-1", true, HASH));
    await waitFor(() => expect(onRefresh).toHaveBeenCalledWith({ review_state: keptState(HASH) }, { documentChanged: false }));
  });

  it("(f) a refused Passt so reads the card again, shows the current points, and the next Passt so names them", async () => {
    const NEW = "1111222233334444";
    const changed = openCheck({
      open_points_hash: NEW,
      details_params: { count: 3 },
      notes: [
        { kind: "finding", text: "a", plain: "Eine Zahl wirkt aufgebläht.", point: true },
        { kind: "finding", text: "b", plain: "Ein Satz steht zweimal da.", point: true },
        { kind: "finding", text: "c", plain: "Ein Titel weicht vom Profil ab.", point: true },
      ],
    });
    api.keepUnreviewed
      .mockRejectedValueOnce(new ReviewActionError(409, "open_points_changed"))
      .mockResolvedValueOnce({ review_state: keptState(NEW) });
    api.rereadReview.mockResolvedValue({ report: { report: ats(undefined, [changed]), review_state: null }, review_state: null });
    // The page's part: a refresh replaces the report the surface renders.
    function Page() {
      const [report, setReport] = React.useState<ATSReport>(ats(undefined, [openCheck()]));
      return (
        <ReviewSurface
          {...withOpen({
            atsReport: report,
            onRefresh: (r) => {
              const next = refreshedReport(r);
              if (next) setReport(next);
            },
          })}
        />
      );
    }
    render(withIntl(<Page />, "de"));
    fireEvent.click(screen.getByTestId("review-open-points-keep"));
    await waitFor(() => expect(api.rereadReview).toHaveBeenCalledWith("cv", "cv-1"));
    await waitFor(() => expect(count()).toBe("3"));
    // read the refusal's message before walking: another step drops a transient error
    expect(screen.getByText(/Du siehst jetzt den aktuellen Stand/)).toBeTruthy();
    expect(pointTextsInOrder()).toContain("Ein Titel weicht vom Profil ab.");
    expect(screen.getByTestId("review-open-points-keep").textContent).toContain("Alle 3 offenen Punkte so lassen");
    fireEvent.click(screen.getByTestId("review-open-points-keep"));
    await waitFor(() => expect(api.keepUnreviewed).toHaveBeenLastCalledWith("cv", "cv-1", true, NEW));
  });

  it("(g) another refusal does not read the card again", async () => {
    api.keepUnreviewed.mockRejectedValueOnce(new ReviewActionError(500));
    render(withIntl(<ReviewSurface {...withOpen()} />, "de"));
    fireEvent.click(screen.getByTestId("review-open-points-keep"));
    await waitFor(() => expect(api.keepUnreviewed).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByTestId("review-open-points-keep")).not.toBeDisabled());
    expect(api.rereadReview).not.toHaveBeenCalled();
  });

  it("(e) the check is no longer a fallback row", () => {
    render(withIntl(<ReviewSurface {...withOpen()} />, "de"));
    expect(screen.queryByTestId("review-fallback")).toBeNull();
    expect(screen.queryByTestId("review-fallback-terminal-review")).toBeNull();
  });
});

describe("WP-L (RULING L-1) — a held letter's statements on the same card", () => {
  const clean: TruthfulnessReport = { version: "2", document_kind: "cover_letter", counts: {}, stated_limit: "", claims: [] };
  const MISPLACED = "Bei Lindenau senkte ich die Rüstzeit um 30 %.";
  const heldRow = {
    id: "terminal-review",
    status: "fail",
    details_key: "terminal-review-open",
    details_params: { count: 3 },
    delivery_class: "A",
    resolver: "decide_open",
    open_points_hash: "0123456789abcdef",
    notes: [
      { kind: "code", key: "oracle.misattributed", subjects: [MISPLACED], text: MISPLACED },
      { kind: "code", key: "oracle.unbacked", subjects: ["Ich führte 120 Mitarbeitende."], text: "x" },
      { kind: "code", key: "oracle.posting_term", subjects: ["payments platform"], text: "payments platform" },
    ],
  } as unknown as NonNullable<ATSReport>["checks"][number];
  const letterProps = () =>
    props({ truthReport: clean, atsReport: ats(undefined, [heldRow]), documentKind: "cover-letter", onRegenerate: vi.fn() });

  it("lists each statement in the person's words (DE), counted once, with Passt so", () => {
    render(withIntl(<ReviewSurface {...letterProps()} />, "de"));
    const card = screen.getByTestId("review-surface");
    expect(screen.getByTestId("review-verdict").textContent).toBe("Punkt 1 von 3");
    const items = pointTextsInOrder();
    expect(items).toEqual([
      `„${MISPLACED}“ – dein Profil belegt das bei einer anderen Station als im Satz.`,
      "„Ich führte 120 Mitarbeitende.“ – diese Aussage belegt dein Profil nicht.",
      "„payments platform“ ist ein Wort aus der Stellenanzeige, das dein Profil nicht belegt.",
    ]);
    expect(card.textContent).not.toContain("oracle.");
    expect(within(card).getByTestId("review-open-points-keep")).toBeTruthy();
    expect(count()).toBe("3"); // DH item 2: the headline counts the card's 3 points
  });

  it("says the same in English", () => {
    render(withIntl(<ReviewSurface {...letterProps()} />, "en"));
    const items = pointTextsInOrder();
    expect(items[0]).toBe(`“${MISPLACED}” — your profile backs this under a different role than the sentence names.`);
    expect(items[1]).toBe("“Ich führte 120 Mitarbeitende.” — your profile does not back this statement.");
  });

  it("Passt so on a letter keeps it through the letter's own door", async () => {
    api.keepUnreviewed.mockResolvedValue({ review_state: { walked_at: null, decisions: [] } });
    render(withIntl(<ReviewSurface {...letterProps()} />, "de"));
    fireEvent.click(screen.getByTestId("review-open-points-keep"));
    await waitFor(() => expect(api.keepUnreviewed).toHaveBeenCalledWith("cover-letter", expect.any(String), true, "0123456789abcdef"));
  });
});
