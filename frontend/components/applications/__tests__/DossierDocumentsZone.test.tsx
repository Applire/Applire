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

import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { DossierDocumentsZone } from "../DossierDocumentsZone";
import { withIntl } from "@/lib/test-utils/with-intl";
import {
  patchSubmittedCv,
  patchSubmittedCoverLetter,
} from "@/lib/api/applications";
import type { CoverLetterSummary } from "@/app/(shell)/applications/[appId]/page";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

vi.mock("@/lib/api/applications", () => ({
  patchSubmittedCv: vi.fn(),
  patchSubmittedCoverLetter: vi.fn(),
}));

const mockPatchCv = vi.mocked(patchSubmittedCv);
const mockPatchCl = vi.mocked(patchSubmittedCoverLetter);
const mockFetch = vi.fn();

beforeEach(() => {
  vi.stubGlobal("fetch", mockFetch);
  vi.stubGlobal("open", vi.fn());
  mockFetch.mockReset();
  mockPatchCv.mockReset();
  mockPatchCl.mockReset();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function baseApplication(o: Partial<{
  submitted_cv_id: string | null;
  submitted_cv_created_at: string | null;
  submitted_cover_letter_id: string | null;
  flow_session_id: string | null;
}> = {}) {
  return {
    id: "app-1",
    job_analysis_id: "job-1",
    role_title: "Senior Software Engineer",
    company_name: "TechVision GmbH",
    workflow_status: "completed",
    user_status: "tracking",
    notes: null,
    applied_at: null,
    deadline: null,
    source_url: null,
    submitted_cv_id: o.submitted_cv_id ?? null,
    submitted_cv_created_at: o.submitted_cv_created_at ?? null,
    submitted_cover_letter_id: o.submitted_cover_letter_id ?? null,
    stale_cv: null,
    flow_session_id: o.flow_session_id === undefined ? "flow-1" : o.flow_session_id,
    flow_current_step: "complete",
    created_at: "2026-07-01T09:00:00Z",
    updated_at: "2026-07-10T09:00:00Z",
    expires_at: null,
  };
}

const COVER_LETTER: CoverLetterSummary = {
  cover_letter_id: "cl-1",
  status: "ready",
  html_url: "/api/cover-letter/cl-1/html",
  pdf_url: "/api/cover-letter/cl-1/pdf",
  expires_at: "2026-08-01T09:00:00Z",
  letter_data: {},
};

function cvListFetch(items: unknown[]) {
  mockFetch.mockResolvedValue({ ok: true, status: 200, json: async () => items });
}

const THREE_CVS = [
  { cv_id: "cv-mid", status: "generating", template: "classic_german", created_at: "2026-07-06T09:00:00Z" },
  { cv_id: "cv-newest", status: "ready", template: "classic_german", created_at: "2026-07-10T09:00:00Z", pdf_url: "/api/cv/cv-newest/pdf" },
  { cv_id: "cv-failed", status: "failed", template: "modern_swiss", created_at: "2026-07-01T09:00:00Z", error_code: "llm_timeout" },
];

async function renderZone(opts: {
  application: ReturnType<typeof baseApplication>;
  coverLetter?: CoverLetterSummary | null;
  cvItems: unknown[];
  onError?: (msg: string) => void;
  onPinChange?: () => void;
}) {
  cvListFetch(opts.cvItems);
  const onError = opts.onError ?? vi.fn();
  const onPinChange = opts.onPinChange ?? vi.fn();
  render(
    withIntl(
      <DossierDocumentsZone
        application={opts.application}
        coverLetter={opts.coverLetter ?? null}
        onError={onError}
        onPinChange={onPinChange}
      />
    )
  );
  await waitFor(() => expect(mockFetch).toHaveBeenCalled());
  return { onError, onPinChange };
}

describe("DossierDocumentsZone (US252 — agent origin badge)", () => {
  // E044/ADR-054: agent-rendered documents are never presented as
  // Applire-authored; pipeline/legacy rows carry no badge.
  it("shows the agent badge only on origin='agent' CV rows", async () => {
    await renderZone({
      application: baseApplication(),
      cvItems: [
        { cv_id: "cv-agent", status: "ready", template: "classic_german", created_at: "2026-07-11T09:00:00Z", origin: "agent" },
        { cv_id: "cv-pipe", status: "ready", template: "classic_german", created_at: "2026-07-10T09:00:00Z", origin: "pipeline" },
        { cv_id: "cv-legacy", status: "ready", template: "classic_german", created_at: "2026-07-09T09:00:00Z" },
      ],
    });
    expect(screen.getAllByTestId("dossier-origin-agent")).toHaveLength(1);
  });
});

describe("DossierDocumentsZone (US232 — full version recall)", () => {
  it("renders the zone root testid", async () => {
    await renderZone({ application: baseApplication(), cvItems: [] });
    expect(screen.getByTestId("dossier-documents-zone")).toBeInTheDocument();
  });

  it("renders ready/generating/failed rows sorted newest-first, hides expired", async () => {
    const items = [
      ...THREE_CVS,
      { cv_id: "cv-expired", status: "expired", template: "classic_german", created_at: "2026-06-01T09:00:00Z" },
    ];
    await renderZone({ application: baseApplication(), cvItems: items });

    const rows = await screen.findAllByTestId("dossier-doc-row");
    expect(rows).toHaveLength(3); // expired hidden
    // Sorted newest-first: newest, mid (generating), failed
    expect(within(rows[0]).getByText(/classic german/i)).toBeInTheDocument();
    expect(within(rows[1]).getByText(/generating/i)).toBeInTheDocument();
    expect(within(rows[2]).getByText(/timed out|took too long/i)).toBeInTheDocument();
  });

  it("generating row has no PDF or Mark-as-sent action", async () => {
    await renderZone({ application: baseApplication(), cvItems: [THREE_CVS[0]] });
    const row = await screen.findByTestId("dossier-doc-row");
    expect(within(row).queryByTestId("dossier-doc-pdf")).not.toBeInTheDocument();
    expect(within(row).queryByTestId("dossier-doc-mark-sent")).not.toBeInTheDocument();
  });

  it("failed row shows a localized error, no PDF or Mark-as-sent action", async () => {
    await renderZone({ application: baseApplication(), cvItems: [THREE_CVS[2]] });
    const row = await screen.findByTestId("dossier-doc-row");
    expect(within(row).queryByTestId("dossier-doc-pdf")).not.toBeInTheDocument();
    expect(within(row).queryByTestId("dossier-doc-mark-sent")).not.toBeInTheDocument();
  });

  it("789:192: a provider outage names the provider and asks to retry, not the generic failure", async () => {
    await renderZone({
      application: baseApplication(),
      cvItems: [{ ...THREE_CVS[2], error_code: "provider_unavailable" }],
    });
    expect(await screen.findByText("The AI provider could not be reached. Please try again in a moment.")).toBeInTheDocument();
    expect(screen.queryByText("Generation failed.")).not.toBeInTheDocument();
  });

  it("789:174: the version date follows the UI language, not the browser", async () => {
    await renderZone({ application: baseApplication(), cvItems: [THREE_CVS[1]] });
    const row = await screen.findByTestId("dossier-doc-row");
    expect(row.textContent).toContain("10/07/2026");
    expect(row.textContent).not.toContain("7/10/2026");
  });

  it("pinned ready row is highlighted with a sent chip and an unpin action; others offer Mark as sent", async () => {
    await renderZone({
      application: baseApplication({ submitted_cv_id: "cv-newest", submitted_cv_created_at: "2026-07-10T09:00:00Z" }),
      cvItems: THREE_CVS,
    });
    const rows = await screen.findAllByTestId("dossier-doc-row");
    expect(rows).toHaveLength(3);
    const pinnedRow = rows.find((r) => within(r).queryByTestId("dossier-doc-pinned"));
    expect(pinnedRow).toBeDefined();
    expect(within(pinnedRow as HTMLElement).getByTestId("dossier-doc-unpin")).toBeInTheDocument();
    expect(within(pinnedRow as HTMLElement).queryByTestId("dossier-doc-mark-sent")).not.toBeInTheDocument();
  });

  it("Mark as sent PATCHes the row's own cv id and reports the pin change", async () => {
    mockPatchCv.mockResolvedValue({
      id: "app-1",
      user_status: "applied",
      applied_at: null,
      updated_at: "2026-07-11T09:00:00Z",
      submitted_cv_id: "cv-newest",
      submitted_cv_created_at: "2026-07-10T09:00:00Z",
    });
    const { onPinChange } = await renderZone({ application: baseApplication(), cvItems: [THREE_CVS[1]] });

    const row = await screen.findByTestId("dossier-doc-row");
    fireEvent.click(within(row).getByTestId("dossier-doc-mark-sent"));

    await waitFor(() => expect(mockPatchCv).toHaveBeenCalledWith("app-1", "cv-newest"));
    await waitFor(() => expect(onPinChange).toHaveBeenCalled());
  });

  it("Unpin sends an explicit null and reports the pin change", async () => {
    mockPatchCv.mockResolvedValue({
      id: "app-1",
      user_status: "applied",
      applied_at: null,
      updated_at: "2026-07-11T09:00:00Z",
      submitted_cv_id: null,
      submitted_cv_created_at: null,
    });
    const { onPinChange } = await renderZone({
      application: baseApplication({ submitted_cv_id: "cv-newest", submitted_cv_created_at: "2026-07-10T09:00:00Z" }),
      cvItems: [THREE_CVS[1]],
    });

    const row = await screen.findByTestId("dossier-doc-row");
    fireEvent.click(within(row).getByTestId("dossier-doc-unpin"));

    await waitFor(() => expect(mockPatchCv).toHaveBeenCalledWith("app-1", null));
    await waitFor(() => expect(onPinChange).toHaveBeenCalled());
  });

  it("hides an expired cover letter row, mirroring the CV expired rule", async () => {
    await renderZone({
      application: baseApplication(),
      cvItems: [],
      coverLetter: { ...COVER_LETTER, status: "expired" },
    });
    await waitFor(() => expect(mockFetch).toHaveBeenCalled());
    expect(screen.queryByTestId("dossier-cl-row")).not.toBeInTheDocument();
    expect(screen.getByText("No versions yet.")).toBeInTheDocument();
  });

  it("renders a cover-letter row with a link to the flow cover-letter draft", async () => {
    await renderZone({ application: baseApplication(), cvItems: [], coverLetter: COVER_LETTER });
    const clRow = await screen.findByTestId("dossier-cl-row");
    expect(within(clRow).getByRole("link")).toHaveAttribute("href", "/flow/flow-1/cover-letter");
  });

  it("cover-letter pin symmetry: Mark as sent pins the cover letter, unpin clears it", async () => {
    mockPatchCl.mockResolvedValue({
      id: "app-1",
      user_status: "applied",
      applied_at: null,
      updated_at: "2026-07-11T09:00:00Z",
    });
    const { onPinChange } = await renderZone({
      application: baseApplication(),
      cvItems: [],
      coverLetter: COVER_LETTER,
    });

    const clRow = await screen.findByTestId("dossier-cl-row");
    expect(within(clRow).queryByTestId("dossier-doc-pinned")).not.toBeInTheDocument();
    fireEvent.click(within(clRow).getByTestId("dossier-doc-mark-sent"));
    await waitFor(() => expect(mockPatchCl).toHaveBeenCalledWith("app-1", "cl-1"));
    await waitFor(() => expect(onPinChange).toHaveBeenCalled());
  });

  it("cover-letter pinned: shows the sent chip and unpin, PATCHes null on unpin", async () => {
    mockPatchCl.mockResolvedValue({
      id: "app-1",
      user_status: "applied",
      applied_at: null,
      updated_at: "2026-07-11T09:00:00Z",
    });
    const { onPinChange } = await renderZone({
      application: baseApplication({ submitted_cover_letter_id: "cl-1" }),
      cvItems: [],
      coverLetter: COVER_LETTER,
    });

    const clRow = await screen.findByTestId("dossier-cl-row");
    expect(within(clRow).getByTestId("dossier-doc-pinned")).toBeInTheDocument();
    expect(within(clRow).queryByTestId("dossier-doc-mark-sent")).not.toBeInTheDocument();

    fireEvent.click(within(clRow).getByTestId("dossier-doc-unpin"));
    await waitFor(() => expect(mockPatchCl).toHaveBeenCalledWith("app-1", null));
    await waitFor(() => expect(onPinChange).toHaveBeenCalled());
  });

  it("a failed Mark-as-sent PATCH reports the pin-failure message and leaves the row unpinned", async () => {
    mockPatchCv.mockRejectedValue(new Error("application patch 500"));
    const { onError, onPinChange } = await renderZone({
      application: baseApplication(),
      cvItems: [THREE_CVS[1]],
    });

    const row = await screen.findByTestId("dossier-doc-row");
    fireEvent.click(within(row).getByTestId("dossier-doc-mark-sent"));

    await waitFor(() =>
      expect(onError).toHaveBeenCalledWith("This could not be saved. Please try again.")
    );
    // A failed pin must not fake a "sent" state (US219 never-guess) …
    expect(within(row).queryByTestId("dossier-doc-pinned")).not.toBeInTheDocument();
    // … the action stays available, and the page is never asked to refetch.
    expect(within(row).getByTestId("dossier-doc-mark-sent")).toBeInTheDocument();
    expect(onPinChange).not.toHaveBeenCalled();
  });

  it("opens the PDF same-origin when the server returns an absolute URL with a different host (#232)", async () => {
    // Behind a reverse proxy, the backend's own base_url setting can differ
    // from the origin the browser actually reached the app on (wrong host/port
    // dropped by the proxy). Since /api/* is always same-origin-proxied by
    // Next.js (next.config rewrites), the path is trustworthy but the host in
    // a server-provided absolute URL is not — prefer window.location.origin.
    await renderZone({
      application: baseApplication(),
      cvItems: [
        {
          cv_id: "cv-wrong-host",
          status: "ready",
          template: "classic_german",
          created_at: "2026-07-10T09:00:00Z",
          pdf_url: "http://wrong-host:9999/api/cv/cv-wrong-host/pdf",
        },
      ],
    });
    // The click's reads (ADR-107 am. 2026-12-09): a clean review and no count.
    const list = mockFetch.getMockImplementation();
    mockFetch.mockImplementation((url: string, init?: RequestInit) =>
      url.includes("/ats-report")
        ? Promise.resolve({ ok: true, status: 200, json: async () => ({ report: { checks: [] }, review_state: null, audit_pending: false }) })
        : url.includes("/status")
          ? Promise.resolve({ ok: true, status: 200, json: async () => ({ open_points: null }) })
          : list
            ? list(url, init)
            : Promise.resolve({ ok: true, status: 200, json: async () => [] })
    );

    const row = await screen.findByTestId("dossier-doc-row");
    fireEvent.click(within(row).getByTestId("dossier-doc-pdf"));

    // ADR-107 am. 2026-12-09: the click reads the review first (here: nothing open).
    await waitFor(() =>
      expect(window.open).toHaveBeenCalledWith(
        `${window.location.origin}/api/cv/cv-wrong-host/pdf`,
        "_blank",
        "noopener,noreferrer"
      )
    );
  });

  it("calls onError when the CV list fetch fails", async () => {
    mockFetch.mockResolvedValue({ ok: false, status: 500, json: async () => ({}) });
    const onError = vi.fn();
    render(
      withIntl(
        <DossierDocumentsZone
          application={baseApplication()}
          coverLetter={null}
          onError={onError}
          onPinChange={vi.fn()}
        />
      )
    );
    await waitFor(() => expect(onError).toHaveBeenCalled());
  });
});

describe("DossierDocumentsZone (789:252 — create-letter row)", () => {
  const READY = [{ cv_id: "cv-1", status: "ready", template: "classic_german", created_at: "2026-07-10T09:00:00Z" }];

  it("offers 'create cover letter' with a ready CV and no letter", async () => {
    await renderZone({ application: baseApplication(), cvItems: READY });
    const row = await screen.findByTestId("dossier-cover-letter-create");
    expect(within(row).getByRole("link")).toHaveAttribute("href", "/flow/flow-1/cover-letter");
  });

  it("hides it when a letter exists", async () => {
    await renderZone({ application: baseApplication(), cvItems: READY, coverLetter: COVER_LETTER });
    await screen.findAllByTestId("dossier-doc-row");
    expect(screen.queryByTestId("dossier-cover-letter-create")).toBeNull();
  });

  it("hides it with no ready CV", async () => {
    await renderZone({
      application: baseApplication(),
      cvItems: [{ cv_id: "cv-g", status: "generating", template: "classic_german", created_at: "2026-07-10T09:00:00Z" }],
    });
    await screen.findAllByTestId("dossier-doc-row");
    expect(screen.queryByTestId("dossier-cover-letter-create")).toBeNull();
  });
});

describe("DossierDocumentsZone — withdrawn consent", () => {
  it("a CV ended by a withdrawn consent opens the consent dialog once and shows the consent topic", async () => {
    const { LOG_CONSENT_REQUIRED_EVENT } = await import("@/lib/log-consent");
    const seen = vi.fn();
    window.addEventListener(LOG_CONSENT_REQUIRED_EVENT, seen);
    await renderZone({
      application: baseApplication(),
      cvItems: [
        { cv_id: "cv-x", status: "failed", template: "classic_german", created_at: "2026-07-01T09:00:00Z", error_code: "log_consent_required" },
      ],
    });
    expect(await screen.findByText("Logs during the test phase")).toBeInTheDocument();
    expect(screen.queryByText("Generation failed.")).not.toBeInTheDocument();
    expect(seen).toHaveBeenCalledTimes(1);
    window.removeEventListener(LOG_CONSENT_REQUIRED_EVENT, seen);
  });
});

// ADR-107 amended 2026-12-09 (DL-3 shape b at every web door, FMEA SF-WRITE.160): the
// dossier's „PDF öffnen" opens the file through the document page's pre-download notice
// while points are open — read at the click, never from the count the list loaded.
describe("DossierDocumentsZone (SF-WRITE.160 — „PDF öffnen“ goes through notice b)", () => {
  function heldReport(count: number) {
    return {
      report: {
        checks: [
          {
            id: "terminal-review", status: "fail", details_key: "terminal-review-open",
            details_params: { count }, delivery_class: "A", resolver: "decide_open",
            open_points_hash: "h".repeat(16),
            notes: Array.from({ length: count }, (_, i) => ({ kind: "finding", text: `f${i}`, plain: `P${i}.`, point: true })),
          },
        ],
        keywords: { present: [], missing: [], missing_claimable: [], missing_honest_gap: [], present_unsupported: [], claimable_concepts: [] },
      },
      review_state: null,
      audit_pending: false,
    };
  }

  /** The list answers `items`; every at-click review read answers `review`. */
  function serve(items: unknown[], review: unknown) {
    mockFetch.mockImplementation((url: string) =>
      Promise.resolve({
        ok: true,
        status: 200,
        json: async () => (url.includes("/ats-report") ? review : url.includes("/status") ? { open_points: null } : items),
      })
    );
  }

  async function mount(items: unknown[], review: unknown, coverLetter: CoverLetterSummary | null = null) {
    serve(items, review);
    render(
      withIntl(
        <DossierDocumentsZone application={baseApplication()} coverLetter={coverLetter} onError={vi.fn()} onPinChange={vi.fn()} />
      )
    );
  }

  beforeEach(() => push.mockReset());

  it("CV with open points: the notice names them and the file waits", async () => {
    await mount(
      [{ cv_id: "cv-old", status: "ready", template: "classic_german", created_at: "2026-07-10T09:00:00Z", open_points: 2 }],
      heldReport(2)
    );
    fireEvent.click(await screen.findByTestId("dossier-doc-pdf"));
    expect(await screen.findByTestId("predownload-notice")).toHaveAttribute("data-state", "open-points");
    expect(window.open).not.toHaveBeenCalled();
    expect(mockFetch).toHaveBeenCalledWith(expect.stringMatching(/\/api\/cv\/cv-old\/ats-report$/));

    fireEvent.click(screen.getByTestId("predownload-download"));
    expect(window.open).toHaveBeenCalledWith(`${window.location.origin}/api/cv/cv-old/pdf`, "_blank", "noopener,noreferrer");
  });

  it("the list said nothing (count missing) but the click finds points: the notice still stands", async () => {
    await mount([{ cv_id: "cv-1", status: "ready", template: "classic_german", created_at: "2026-07-10T09:00:00Z" }], heldReport(1));
    expect(screen.queryByTestId("dossier-doc-open-points")).not.toBeInTheDocument();
    fireEvent.click(await screen.findByTestId("dossier-doc-pdf"));
    expect(await screen.findByTestId("predownload-notice")).toBeInTheDocument();
    expect(window.open).not.toHaveBeenCalled();
  });

  it("„Punkte ansehen“ and the count link open THIS version's page", async () => {
    await mount(
      [{ cv_id: "cv-old", status: "ready", template: "classic_german", created_at: "2026-07-10T09:00:00Z", open_points: 1 }],
      heldReport(1)
    );
    expect(await screen.findByTestId("dossier-doc-open-points")).toHaveAttribute("href", "/flow/flow-1/cv?cv=cv-old");
    fireEvent.click(screen.getByTestId("dossier-doc-pdf"));
    fireEvent.click(await screen.findByTestId("predownload-show-points"));
    expect(push).toHaveBeenCalledWith("/flow/flow-1/cv?cv=cv-old");
    expect(window.open).not.toHaveBeenCalled();
  });

  it("the letter row's „PDF öffnen“ goes through the same notice", async () => {
    await mount([], heldReport(1), { ...COVER_LETTER, open_points: 1 });
    const row = await screen.findByTestId("dossier-cl-row");
    expect(within(row).getByTestId("dossier-cl-open-points")).toHaveAttribute("href", "/flow/flow-1/cover-letter?letter=cl-1");
    fireEvent.click(within(row).getByTestId("dossier-doc-pdf"));
    expect(await screen.findByTestId("predownload-notice")).toHaveAttribute("data-state", "open-points");
    expect(mockFetch).toHaveBeenCalledWith(expect.stringMatching(/\/api\/cover-letter\/cl-1\/ats-report$/));
    expect(window.open).not.toHaveBeenCalled();
  });
});
