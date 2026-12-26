// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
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

/**
 * E058/US299 — the dissolved `DocumentTopBar`, in its two new homes.
 *
 * These are the assertions the deleted `DocumentTopBar.test.tsx` carried,
 * re-pointed at `DocumentIdentityBar` (the panel header) and
 * `DocumentExportFooter` (the panel's pinned footer). Dissolving a bar is a
 * relocation: nothing it did may be lost, so nothing it was tested for is.
 */

import { render, screen, fireEvent } from "@testing-library/react";
import { vi, describe, it, expect } from "vitest";
import { NextIntlClientProvider } from "next-intl";
import de from "@/messages/de.json";
import { withIntl } from "@/lib/test-utils/with-intl";
import { DocumentIdentityBar } from "../DocumentIdentityBar";
import { DocumentExportFooter } from "../DocumentExportFooter";
import { DocumentInfoBlock } from "../DocumentInfoBlock";
import { OpenPointsInlineNotice } from "../OpenPointsAtDownload";
import type { DownloadPoints } from "@/lib/review-groups";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
}));

describe("DocumentIdentityBar — the document switch and the language badge", () => {
  const BASE = { flowId: "flow-1", activeDoc: "cv" as "cv" | "cover-letter" };

  it("links to both documents with the ids the OQ and PQ specs drive", () => {
    render(withIntl(<DocumentIdentityBar {...BASE} />));
    expect(screen.getByTestId("document-nav-cv").getAttribute("href")).toBe("/flow/flow-1/cv");
    expect(screen.getByTestId("document-nav-cover-letter").getAttribute("href")).toBe(
      "/flow/flow-1/cover-letter",
    );
  });

  it("marks the active document", () => {
    render(withIntl(<DocumentIdentityBar {...BASE} activeDoc="cover-letter" />));
    expect(screen.getByTestId("document-nav-cover-letter").getAttribute("aria-selected")).toBe("true");
    expect(screen.getByTestId("document-nav-cv").getAttribute("aria-selected")).toBe("false");
  });

  // #892: CV and letter are real tabs.
  it("is one tab stop; the arrows move the focus and open nothing; Space opens", () => {
    render(withIntl(<DocumentIdentityBar {...BASE} />));
    const cv = screen.getByTestId("document-nav-cv");
    const letter = screen.getByTestId("document-nav-cover-letter");
    expect(screen.getByRole("tablist")).toBeTruthy();
    expect([cv.tabIndex, letter.tabIndex]).toEqual([0, -1]);
    expect(cv.getAttribute("aria-controls")).toBe("document-frame");
    const opened = vi.fn((e: Event) => e.preventDefault());
    letter.addEventListener("click", opened);
    cv.focus();
    fireEvent.keyDown(cv, { key: "ArrowRight" });
    expect(document.activeElement).toBe(letter);
    expect(opened).not.toHaveBeenCalled();
    fireEvent.keyDown(letter, { key: " " });
    expect(opened).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(letter, { key: "ArrowRight" });
    expect(document.activeElement).toBe(cv);
    fireEvent.keyDown(cv, { key: "ArrowLeft" });
    expect(document.activeElement).toBe(letter);
    fireEvent.keyDown(letter, { key: "Home" });
    expect(document.activeElement).toBe(cv);
    fireEvent.keyDown(cv, { key: "End" });
    expect(document.activeElement).toBe(letter);
  });

  // E054/US289 (JF-F-G2.2): the badge must not claim a language the generation
  // run never stamped.
  it("renders the ADR-038 language badge when the document carries a pinned language", () => {
    render(withIntl(<DocumentIdentityBar {...BASE} documentLanguage="en" />));
    expect(screen.getByTestId("document-language-badge")).toBeTruthy();
  });

  it("renders no badge for a legacy row without a pinned language", () => {
    render(withIntl(<DocumentIdentityBar {...BASE} documentLanguage={null} />));
    expect(screen.queryByTestId("document-language-badge")).toBeNull();
  });
});

describe("DocumentExportFooter — the exports, pinned to the panel", () => {
  it("wires the PDF button to onDownloadPdf", () => {
    const onDownloadPdf = vi.fn();
    render(withIntl(<DocumentExportFooter onDownloadPdf={onDownloadPdf} />));
    fireEvent.click(screen.getByTestId("document-download-btn"));
    expect(onDownloadPdf).toHaveBeenCalledOnce();
  });

  it("disables the PDF button while downloads are disabled", () => {
    render(withIntl(<DocumentExportFooter onDownloadPdf={vi.fn()} downloadDisabled />));
    expect((screen.getByTestId("document-download-btn") as HTMLButtonElement).disabled).toBe(true);
  });

  // US298 (E057 task 1.5): the .docx CTA renders ONLY when a handler is passed.
  it("omits the .docx CTA when no export handler is supplied", () => {
    render(withIntl(<DocumentExportFooter onDownloadPdf={vi.fn()} />));
    expect(screen.queryByTestId("document-download-docx-btn")).toBeNull();
  });

  it("wires the .docx CTA to onDownloadDocx when supplied", () => {
    const onDownloadDocx = vi.fn();
    render(withIntl(<DocumentExportFooter onDownloadPdf={vi.fn()} onDownloadDocx={onDownloadDocx} />));
    fireEvent.click(screen.getByTestId("document-download-docx-btn"));
    expect(onDownloadDocx).toHaveBeenCalledOnce();
  });

  it("disables the .docx CTA with the same flag as the PDF one", () => {
    render(
      withIntl(
        <DocumentExportFooter onDownloadPdf={vi.fn()} onDownloadDocx={vi.fn()} downloadDisabled />,
      ),
    );
    expect((screen.getByTestId("document-download-docx-btn") as HTMLButtonElement).disabled).toBe(
      true,
    );
  });

  // F-4b (founder ruling, 2026-09-11): the per-document signature override —
  // a nullable tri-state control ("Standard (an|aus) / mit / ohne").
  describe("the signature override control (F-4b)", () => {
    it("renders nothing extra when no signature prop is supplied", () => {
      render(withIntl(<DocumentInfoBlock matchScore={78} validity={null} />));
      expect(screen.queryByTestId("signature-override-section")).toBeNull();
    });

    it("renders no signature section and no profile hint when none is on file (RULING C-1 (3))", () => {
      // ADR-099 / RULING C-1 (3): the missing signature is a counted card in the
      // LETTER's review list, never a hint on the export footer (CV or letter).
      const { container } = render(
        withIntl(
          <DocumentInfoBlock
            matchScore={null}
            validity={null}
            signature={{ available: false, kindDefaultOn: true, override: null, onChange: vi.fn() }}
          />,
        ),
      );
      expect(screen.queryByTestId("signature-override-control")).toBeNull();
      expect(screen.queryByTestId("signature-override-unavailable-hint")).toBeNull();
      expect(container.textContent).not.toContain("No signature on file");
      expect(container.querySelector('a[href="/profile"]')).toBeNull();
    });

    it("marks the default option pressed when override is null", () => {
      render(
        withIntl(
          <DocumentInfoBlock
            matchScore={null}
            validity={null}
            signature={{ available: true, kindDefaultOn: true, override: null, onChange: vi.fn() }}
          />,
        ),
      );
      expect(screen.getByTestId("signature-override-default").getAttribute("aria-pressed")).toBe(
        "true",
      );
      expect(screen.getByTestId("signature-override-on").getAttribute("aria-pressed")).toBe("false");
      expect(screen.getByTestId("signature-override-off").getAttribute("aria-pressed")).toBe("false");
    });

    it("words the default option from the kind default — on", () => {
      render(
        withIntl(
          <DocumentInfoBlock
            matchScore={null}
            validity={null}
            signature={{ available: true, kindDefaultOn: true, override: null, onChange: vi.fn() }}
          />,
        ),
      );
      expect(screen.getByTestId("signature-override-default").textContent).toBe("Default (on)");
    });

    it("words the default option from the kind default — off", () => {
      render(
        withIntl(
          <DocumentInfoBlock
            matchScore={null}
            validity={null}
            signature={{ available: true, kindDefaultOn: false, override: null, onChange: vi.fn() }}
          />,
        ),
      );
      expect(screen.getByTestId("signature-override-default").textContent).toBe("Default (off)");
    });

    it("marks the ON option pressed when override is true", () => {
      render(
        withIntl(
          <DocumentInfoBlock
            matchScore={null}
            validity={null}
            signature={{ available: true, kindDefaultOn: false, override: true, onChange: vi.fn() }}
          />,
        ),
      );
      expect(screen.getByTestId("signature-override-on").getAttribute("aria-pressed")).toBe("true");
      expect(screen.getByTestId("signature-override-default").getAttribute("aria-pressed")).toBe(
        "false",
      );
    });

    it("marks the OFF option pressed when override is false", () => {
      render(
        withIntl(
          <DocumentInfoBlock
            matchScore={null}
            validity={null}
            signature={{ available: true, kindDefaultOn: true, override: false, onChange: vi.fn() }}
          />,
        ),
      );
      expect(screen.getByTestId("signature-override-off").getAttribute("aria-pressed")).toBe("true");
    });

    it("raises onChange with true/false/null for the three options", () => {
      const onChange = vi.fn();
      render(
        withIntl(
          <DocumentInfoBlock
            matchScore={null}
            validity={null}
            signature={{ available: true, kindDefaultOn: true, override: null, onChange }}
          />,
        ),
      );
      fireEvent.click(screen.getByTestId("signature-override-on"));
      fireEvent.click(screen.getByTestId("signature-override-off"));
      fireEvent.click(screen.getByTestId("signature-override-default"));
      expect(onChange.mock.calls).toEqual([[true], [false], [null]]);
    });

    it("disables the three options while saving", () => {
      render(
        withIntl(
          <DocumentInfoBlock
            matchScore={null}
            validity={null}
            signature={{ available: true, kindDefaultOn: true, override: null, onChange: vi.fn(), saving: true }}
          />,
        ),
      );
      expect((screen.getByTestId("signature-override-on") as HTMLButtonElement).disabled).toBe(true);
      expect((screen.getByTestId("signature-override-off") as HTMLButtonElement).disabled).toBe(true);
      expect((screen.getByTestId("signature-override-default") as HTMLButtonElement).disabled).toBe(
        true,
      );
    });
  });
});

describe("DocumentExportFooter — ADR-107: a download is never refused; the person is informed", () => {
  const OPEN: DownloadPoints = {
    open: true,
    count: 2,
    unreviewed: false,
    points: [
      { kind: "code", key: "oracle.figure", subjects: ["30 %"], text: "senkte die Produktionszeit um 30 %", point: true },
      { kind: "finding", text: "x", plain: "Dein Profil belegt diese Zahl nicht.", point: true },
    ],
  };

  it("(a) says in one line how many points are open (R2-2), and the buttons stay on", () => {
    const onDownloadPdf = vi.fn();
    render(
      withIntl(
        <DocumentExportFooter
          onDownloadPdf={onDownloadPdf}
          onDownloadDocx={vi.fn()}
          pointsNotice={<OpenPointsInlineNotice info={OPEN} />}
        />,
      ),
    );
    const pdf = screen.getByTestId("document-download-btn") as HTMLButtonElement;
    expect(pdf.disabled).toBe(false);
    expect((screen.getByTestId("document-download-docx-btn") as HTMLButtonElement).disabled).toBe(false);
    const notice = screen.getByTestId("document-download-points");
    expect(notice.textContent).toBe("2 open points. You can still download it.");
    // Which ones: the review tab and the notice at the click, never here.
    expect(notice.textContent).not.toContain("Dein Profil belegt diese Zahl nicht.");
    fireEvent.click(pdf);
    expect(onDownloadPdf).toHaveBeenCalledTimes(1);
  });

  it("shows nothing and enables the buttons with no open point", () => {
    render(
      withIntl(
        <DocumentExportFooter
          onDownloadPdf={vi.fn()}
          pointsNotice={<OpenPointsInlineNotice info={{ open: false, count: 0, points: [], unreviewed: false }} />}
        />,
      ),
    );
    expect((screen.getByTestId("document-download-btn") as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByTestId("document-download-points")).toBeNull();
  });

  it("MD-G9 (D-4): while the saved change is re-checked it says so, and the buttons stay on", () => {
    render(
      withIntl(
        <DocumentExportFooter
          onDownloadPdf={vi.fn()}
          onDownloadDocx={vi.fn()}
          pointsNotice={<OpenPointsInlineNotice info={OPEN} checking />}
        />,
      ),
    );
    expect(screen.getByTestId("document-download-points").textContent).toContain("still checking");
    expect((screen.getByTestId("document-download-btn") as HTMLButtonElement).disabled).toBe(false);
  });

  it("DE: the approved line, one point and several", () => {
    const at = (count: number) => (
      <NextIntlClientProvider locale="de" messages={de}>
        <OpenPointsInlineNotice info={{ ...OPEN, count }} />
      </NextIntlClientProvider>
    );
    const { rerender } = render(at(2));
    expect(screen.getByTestId("document-download-points").textContent).toBe("2 Punkte offen. Herunterladen geht trotzdem.");
    rerender(at(1));
    expect(screen.getByTestId("document-download-points").textContent).toBe("1 Punkt offen. Herunterladen geht trotzdem.");
  });
});

describe("DocumentInfoBlock — what the header and the footer used to carry (#892)", () => {
  it("shows match and storage date with its explanation; nothing at all without data", () => {
    const { container, rerender } = render(
      withIntl(<DocumentInfoBlock matchScore={57.14} validity={{ label: "Kept until 18/01/2027", level: "warning" }} />),
    );
    expect(screen.getByTestId("document-match-score").textContent).toContain("57%");
    expect(screen.getByTestId("document-validity").textContent).toContain("Kept until 18/01/2027");
    expect(screen.getByTestId("document-validity").textContent).toContain("your profile stays");
    rerender(withIntl(<DocumentInfoBlock matchScore={null} validity={null} />));
    expect(container.textContent).toBe("");
  });
});
