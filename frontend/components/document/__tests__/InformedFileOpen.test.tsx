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

// ADR-107 amended 2026-12-09 (FMEA SF-WRITE.160): a place outside the document page opens a
// file through notice (b), read at the click.

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { readAtClick, useInformedFileOpen, type InformedFileTarget } from "../InformedFileOpen";
import { withIntl } from "@/lib/test-utils/with-intl";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const mockFetch = vi.fn();

beforeEach(() => {
  vi.stubGlobal("fetch", mockFetch);
  vi.stubGlobal("open", vi.fn());
  mockFetch.mockReset();
  push.mockReset();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

/** A served `ats-report` whose terminal review has `count` undecided open points. */
function openPointsReport(count: number) {
  return {
    report: {
      checks: [
        {
          id: "terminal-review",
          status: "fail",
          details_key: "terminal-review-open",
          details_params: { count },
          delivery_class: "A",
          resolver: "decide_open",
          open_points_hash: "h".repeat(16),
          notes: Array.from({ length: count }, (_, i) => ({
            kind: "finding",
            text: `f${i}`,
            plain: `Punkt ${i + 1} steht nicht im Profil.`,
            point: true,
          })),
        },
      ],
      keywords: {
        present: [], missing: [], missing_claimable: [], missing_honest_gap: [],
        present_unsupported: [], claimable_concepts: [],
      },
    },
    review_state: null,
    audit_pending: false,
  };
}

const CLEAN = { report: { checks: [], keywords: openPointsReport(0).report.keywords }, review_state: null, audit_pending: false };

const ok = (body: unknown) => Promise.resolve({ ok: true, status: 200, json: async () => body });
const fail = () => Promise.resolve({ ok: false, status: 500, json: async () => ({}) });

/** Routes the at-click reads: `ats-report` → atsReport, `status` → status. */
function serve(atsReport: () => Promise<unknown>, status: () => Promise<unknown> = () => ok({ open_points: null })) {
  mockFetch.mockImplementation((url: string) => (url.endsWith("/ats-report") ? atsReport() : status()));
}

const TARGET: InformedFileTarget = {
  kind: "cv",
  documentId: "cv-1",
  fileUrl: "http://wrong-host:9999/api/cv/cv-1/pdf",
  pageHref: "/flow/flow-1/cv?cv=cv-1",
  setKey: "app-1",
};

function Harness({ target = TARGET }: { target?: InformedFileTarget }) {
  const informed = useInformedFileOpen();
  return (
    <>
      <button data-testid="open" onClick={() => void informed.open(target)} />
      {informed.notice}
    </>
  );
}

describe("readAtClick", () => {
  it("names the points the document page names, from the served review", async () => {
    serve(() => ok(openPointsReport(2)));
    const s = await readAtClick("cv", "cv-1");
    expect(s.points).toMatchObject({ open: true, count: 2 });
    expect(s.points?.points).toHaveLength(2);
    expect(mockFetch).toHaveBeenCalledWith(expect.stringMatching(/\/api\/cv\/cv-1\/ats-report$/));
  });

  it("a running re-check is told, never read as clean", async () => {
    serve(() => ok({ ...CLEAN, audit_pending: true }));
    expect(await readAtClick("cover-letter", "cl-1")).toEqual({ points: null, checking: true, unknown: false });
    expect(mockFetch).toHaveBeenCalledWith(expect.stringMatching(/\/api\/cover-letter\/cl-1\/ats-report$/));
  });

  it("a failed review read falls back to the status count", async () => {
    serve(fail, () => ok({ open_points: 3 }));
    const s = await readAtClick("cv", "cv-1");
    expect(s.points).toMatchObject({ open: true, count: 3 });
    expect(mockFetch).toHaveBeenCalledWith(expect.stringMatching(/\/api\/cv\/cv-1\/status$/));
  });

  it("both reads failing means Applire cannot tell", async () => {
    serve(fail, fail);
    expect(await readAtClick("cv", "cv-1")).toEqual({ points: null, checking: false, unknown: true });
  });

  it("a 200 without the review or the count is never read as clean (adversarial E2E 2026-12-09)", async () => {
    serve(() => ok({}), () => ok({}));
    expect(await readAtClick("cover-letter", "cl-1")).toEqual({ points: null, checking: false, unknown: true });
  });

  it("a malformed count is not a count", async () => {
    serve(fail, () => ok({ open_points: "3" }));
    expect((await readAtClick("cv", "cv-1")).unknown).toBe(true);
  });

  it("the server's count informs even when the review names no point", async () => {
    serve(() => ok(CLEAN), () => ok({ open_points: 2 }));
    const s = await readAtClick("cv", "cv-1");
    expect(s.points).toMatchObject({ open: true, count: 2 });
    expect(s.unknown).toBe(false);
  });

  it("a clean review with an unreadable count is still clean (the review is the authority)", async () => {
    serve(() => ok(CLEAN), fail);
    expect(await readAtClick("cv", "cv-1")).toEqual({ points: null, checking: false, unknown: false });
  });

  it("a clean review lets the file through", async () => {
    serve(() => ok(CLEAN));
    expect(await readAtClick("cv", "cv-1")).toEqual({ points: null, checking: false, unknown: false });
  });

  it("points the person kept on THIS basis are not named again", async () => {
    const body = openPointsReport(1);
    serve(() =>
      ok({
        ...body,
        review_state: {
          walked_at: null,
          decisions: [{ finding_key: "send:terminal-review", action: "kept", basis: "h".repeat(16) }],
        },
      }),
    );
    expect((await readAtClick("cv", "cv-1")).points).toBeNull();
  });
});

describe("useInformedFileOpen", () => {
  it("open points: the notice names them, the file waits for „Trotzdem herunterladen“", async () => {
    serve(() => ok(openPointsReport(2)));
    render(withIntl(<Harness />));
    fireEvent.click(screen.getByTestId("open"));

    const notice = await screen.findByTestId("predownload-notice");
    expect(notice).toHaveAttribute("data-state", "open-points");
    expect(screen.getByTestId("predownload-points-list").querySelectorAll("li")).toHaveLength(2);
    expect(screen.queryByTestId("predownload-dontshowagain")).not.toBeInTheDocument();
    expect(window.open).not.toHaveBeenCalled();

    fireEvent.click(screen.getByTestId("predownload-download"));
    expect(window.open).toHaveBeenCalledWith(
      `${window.location.origin}/api/cv/cv-1/pdf`,
      "_blank",
      "noopener,noreferrer",
    );
    expect(screen.queryByTestId("predownload-notice")).not.toBeInTheDocument();
  });

  it("„Punkte ansehen“ opens the page of this version, not the file", async () => {
    serve(() => ok(openPointsReport(1)));
    render(withIntl(<Harness />));
    fireEvent.click(screen.getByTestId("open"));
    fireEvent.click(await screen.findByTestId("predownload-show-points"));
    expect(push).toHaveBeenCalledWith("/flow/flow-1/cv?cv=cv-1");
    expect(window.open).not.toHaveBeenCalled();
  });

  it("no flow: the notice still stands, with Cancel instead of „Punkte ansehen“", async () => {
    serve(() => ok(openPointsReport(1)));
    render(withIntl(<Harness target={{ ...TARGET, pageHref: null }} />));
    fireEvent.click(screen.getByTestId("open"));
    await screen.findByTestId("predownload-notice");
    expect(screen.queryByTestId("predownload-show-points")).not.toBeInTheDocument();
    fireEvent.click(screen.getByTestId("predownload-cancel"));
    expect(screen.queryByTestId("predownload-notice")).not.toBeInTheDocument();
    expect(window.open).not.toHaveBeenCalled();
  });

  it("a running re-check shows the checking notice", async () => {
    serve(() => ok({ ...CLEAN, audit_pending: true }));
    render(withIntl(<Harness />));
    fireEvent.click(screen.getByTestId("open"));
    expect(await screen.findByTestId("predownload-notice")).toHaveAttribute("data-state", "checking");
    expect(window.open).not.toHaveBeenCalled();
  });

  it("nothing readable: the notice says Applire cannot tell", async () => {
    serve(fail, fail);
    render(withIntl(<Harness />));
    fireEvent.click(screen.getByTestId("open"));
    expect(await screen.findByTestId("predownload-notice")).toHaveAttribute("data-state", "unknown");
    expect(window.open).not.toHaveBeenCalled();
  });

  it("nothing open: the file opens as before, with no notice", async () => {
    serve(() => ok(CLEAN));
    render(withIntl(<Harness />));
    fireEvent.click(screen.getByTestId("open"));
    await waitFor(() =>
      expect(window.open).toHaveBeenCalledWith(
        `${window.location.origin}/api/cv/cv-1/pdf`,
        "_blank",
        "noopener,noreferrer",
      ),
    );
    expect(screen.queryByTestId("predownload-notice")).not.toBeInTheDocument();
  });
});
