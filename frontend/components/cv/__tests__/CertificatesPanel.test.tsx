// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// ADR-112 (#894): what the certificate list says, state by state, and what it sends.

import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import type { CertificateInCV, CvCertificates } from "@/lib/api/cv-certificates";
import { CertificatesLine, CertificatesPanel } from "../CertificatesPanel";

const row = (over: Partial<CertificateInCV> = {}): CertificateInCV => ({
  certificate_id: "c1", name: "AdA-Schein (IHK)", date: "2019", profile_name: null, reason: null, pinned: false,
  pinned_before: false, can_undo: false, missing_wording: null, expired: null, deleted_from_profile: false, ...over,
});
const list = (over: Partial<CvCertificates> = {}): CvCertificates => ({
  cv_id: "cv-1", document_language: "en", state: "chosen", shown: 1, total: 2, in_cv: [row()],
  left_out: [{ certificate_id: "c2", name: "Staplerschein", date: "2015-03", why: null, expired: null }], ...over,
});

const show = (c: CvCertificates, props: { openPoints?: number; onChanged?: (n: CvCertificates) => void } = {}, lang: "de" | "en" = "de") =>
  render(withIntl(
    <CertificatesPanel cvId="cv-1" certificates={c} openPoints={props.openPoints ?? 2} onBack={() => {}} onChanged={props.onChanged ?? (() => {})} />,
    lang,
  ));

const reply = (status: number, body: unknown) => {
  const calls: { url: string; init?: RequestInit }[] = [];
  global.fetch = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    return { ok: status < 400, status, json: async () => body } as Response;
  }) as typeof fetch;
  return calls;
};

describe("CertificatesPanel", () => {
  afterEach(() => vi.restoreAllMocks());

  it.each([
    ["chosen", "1 von 2 steht im Lebenslauf, ausgewählt für diese Stelle."],
    ["all", "1 von 2 steht im Lebenslauf."],
    ["unknown", "1 von 2 steht im Lebenslauf."],
    ["not_judged", "1 von 2 steht im Lebenslauf. Applire konnte für diese Stelle keine Auswahl treffen und hat deshalb keines weggelassen."],
  ] as const)("says 'chosen for this job' only after a choice: %s", (state, text) => {
    show(list({ state }));
    expect(screen.getByTestId("certificates-summary").textContent).toBe(text);
  });

  it("says why each certificate is in", () => {
    show(list({
      in_cv: [
        row({ certificate_id: "a", reason: "asked" }),
        row({ certificate_id: "b", reason: "fits", profile_name: "Gefahrgutbeauftragte" }),
        row({ certificate_id: "c", reason: "newest" }),
        row({ certificate_id: "d", pinned: true, can_undo: true, missing_wording: "en" }),
      ],
    }));
    const rows = screen.getAllByTestId("certificate-in-cv").map((r) => r.textContent);
    expect(rows[0]).toContain("In der Anzeige verlangt");
    expect(rows[1]).toContain("Passt zur Stelle · Im Profil: Gefahrgutbeauftragte");
    expect(rows[2]).toContain("Gehört zu deinen neuesten");
    expect(rows[3]).toContain("Von dir festgelegt, bleibt in dieser Bewerbung immer drin. Die englische Bezeichnung fehlt.");
  });

  it("shows why one was left out, and the year only", () => {
    show(list({ left_out: [
      { certificate_id: "x", name: "A", date: "2015-03", why: "length", expired: null },
      { certificate_id: "y", name: "B", date: null, why: "by_you", expired: "2019-06" },
    ] }));
    const rows = screen.getAllByTestId("certificate-left-out").map((r) => r.textContent);
    expect(rows[0]).toContain("2015 · aus Platzgründen");
    expect(rows[1]).toContain("von dir weggelassen · Laut Profil abgelaufen: Juni 2019");
  });

  it.each([
    ["de", "2019-06", "In der Anzeige verlangt · Laut Profil abgelaufen: Juni 2019"],
    ["de", "2019", "In der Anzeige verlangt · Laut Profil abgelaufen: 2019"],
    ["de", "2019-06-15", "In der Anzeige verlangt · Laut Profil abgelaufen: 15.06.2019"],
    ["en", "2019-06", "Required in the job posting · Expired according to your profile: Jun 2019"],
  ] as const)("says beside the reason that it expired (%s, %s)", (lang, expired, text) => {
    show(list({ in_cv: [row({ reason: "asked", expired })] }), {}, lang);
    expect(screen.getByTestId("certificate-in-cv").textContent).toContain(text);
  });

  it("a certificate deleted from the profile says so; a typed one says nothing", () => {
    show(list({ in_cv: [
      row({ name: "Staplerschein", deleted_from_profile: true }),
      row({ certificate_id: null, name: "Kranschein" }),
    ] }));
    const rows = screen.getAllByTestId("certificate-in-cv").map((r) => r.textContent);
    expect(rows).toEqual(["StaplerscheinSteht nicht mehr in deinem Profil", "Kranschein"]);
  });

  it("offers the way back only for what the person set, and names later versions for an older pin", () => {
    show(list({ in_cv: [
      row({ certificate_id: "a", name: "Eins" }),
      row({ certificate_id: "b", name: "Zwei", pinned: true, can_undo: true }),
      row({ certificate_id: "c", name: "Drei", pinned: true, can_undo: true, pinned_before: true }),
    ] }));
    expect(screen.getAllByTestId("certificate-undo").map((b) => b.getAttribute("aria-label"))).toEqual([
      "Zwei: Rückgängig machen", "Drei: Rückgängig machen",
    ]);
    expect(screen.getAllByTestId("certificate-undo-scope")).toHaveLength(1);
  });

  it("a refused act says why and changes nothing", async () => {
    const onChanged = vi.fn();
    for (const [body, text] of [
      [{ detail: { error_code: "pin_limit" } }, /keine weiteren Fakten festlegen/],
      [{ detail: { error_code: "import_in_progress" } }, /werden Dateien für dein Profil gelesen/],
      [null, /hat nicht geklappt/],
    ] as const) {
      reply(409, body);
      const view = show(list(), { onChanged });
      fireEvent.click(screen.getByTestId("certificate-add"));
      expect((await screen.findByRole("alert")).textContent).toMatch(text);
      expect(screen.getByTestId("certificate-add")).toBeEnabled();
      view.unmount();
    }
    expect(onChanged).not.toHaveBeenCalled();
  });

  it("hands the new list to the page", async () => {
    const next = list({ shown: 2 });
    const calls = reply(200, next);
    const onChanged = vi.fn();
    show(list(), { onChanged });
    fireEvent.click(screen.getByTestId("certificate-add"));
    await waitFor(() => expect(onChanged).toHaveBeenCalledWith(next));
    expect(calls[0].url).toMatch(/\/api\/cv\/cv-1\/certificates\/c2$/);
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({ included: true });
  });

  it.each([[0, "Zurück zur Prüfung"], [1, "Zurück zum offenen Punkt"], [2, "Zurück zu den 2 offenen Punkten"]])(
    "the way back with %i open points", (n, text) => {
      show(list(), { openPoints: n });
      expect(screen.getByTestId("certificates-back").textContent).toBe(text);
    },
  );

  it("no line without a certificate", () => {
    const { container } = render(withIntl(<CertificatesLine certificates={list({ total: 0 })} onOpen={() => {}} />, "de"));
    expect(container.textContent).toBe("");
  });
});
