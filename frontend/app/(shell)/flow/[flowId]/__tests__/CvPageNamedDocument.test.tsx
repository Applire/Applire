// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

/**
 * Gate-blockers delivery finding 8 (2026-11-28): a CV an agent made sits on a flow
 * the agent keeps at an earlier step, with no CV recorded on it. "Öffnen" in the
 * documents list names the CV (`/flow/<id>/cv?cv=<cv_id>`); the CV page shows THAT
 * CV — its review card is where the person decides its open points — and leaves the
 * flow where it is (no step advance on opening a document).
 */
import { Suspense } from "react";
import { render, screen, act } from "@testing-library/react";
import { vi, describe, it, expect, afterEach, beforeEach } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));
vi.mock("@/components/cv/TemplateSelector", () => ({ TemplateSelector: () => <div data-testid="template-picker" /> }));
vi.mock("@/components/cv/GenerationProgress", () => ({
  GenerationProgress: ({ cvId }: { cvId: string }) => <div data-testid="generation-progress" data-cv={cvId} />,
}));
vi.mock("@/components/cv/CVDocument", async () => {
  const { forwardRef } = await import("react");
  return { CVDocument: forwardRef<unknown, { cvId: string }>(({ cvId }, _ref) => <div data-testid="cv-on-screen" data-cv={cvId} />) };
});

import CVPage from "../cv/page";

const advances: string[] = [];

function mockFetch(step: string, list: Array<{ cv_id: string; status: string }>, cvSummary: { cv_id: string } | null = null) {
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.includes("/advance")) {
      advances.push(String(init?.body ?? ""));
      return { ok: true, json: async () => ({}) } as Response;
    }
    if (url.includes("/state")) {
      return { ok: true, json: async () => ({ job_id: "job-1", current_step: step, cv_summary: cvSummary }) } as Response;
    }
    if (url.includes("/api/cv?job_id=")) return { ok: true, json: async () => list } as Response;
    if (url.includes("/api/profile")) {
      return { ok: true, json: async () => ({ profile: { personal_info: { photo_url: "/p.png" } } }) } as Response;
    }
    return { ok: true, json: async () => ({}) } as Response;
  });
}

async function mount() {
  await act(async () => {
    render(
      withIntl(
        <Suspense fallback={null}>
          <CVPage params={Promise.resolve({ flowId: "f1" })} />
        </Suspense>,
        "de",
      ),
    );
  });
}

function atUrl(search: string) {
  window.history.replaceState(null, "", `/flow/f1/cv${search}`);
}

describe("CVPage — a CV named in the URL", () => {
  beforeEach(() => { advances.length = 0; });
  afterEach(() => { vi.restoreAllMocks(); atUrl(""); });

  it("an agent-made CV on a flow at gap_analysis opens in the preview, the flow is not advanced", async () => {
    atUrl("?cv=cv-agent");
    mockFetch("gap_analysis", [{ cv_id: "cv-agent", status: "ready" }]);
    await mount();
    expect((await screen.findByTestId("cv-on-screen")).dataset.cv).toBe("cv-agent");
    expect(screen.queryByTestId("template-picker")).toBeNull();
    expect(advances).toEqual([]);
  });

  it("the named CV wins over a newer CV of the same posting", async () => {
    atUrl("?cv=cv-older");
    mockFetch("gap_analysis", [{ cv_id: "cv-newer", status: "ready" }, { cv_id: "cv-older", status: "ready" }]);
    await mount();
    expect((await screen.findByTestId("cv-on-screen")).dataset.cv).toBe("cv-older");
  });

  it("the named CV wins over the CV recorded on the flow", async () => {
    atUrl("?cv=cv-older");
    mockFetch("complete", [{ cv_id: "cv-flow", status: "ready" }, { cv_id: "cv-older", status: "ready" }], { cv_id: "cv-flow" });
    await mount();
    expect((await screen.findByTestId("cv-on-screen")).dataset.cv).toBe("cv-older");
    expect(advances).toEqual([]);
  });

  it("a name that is not a ready CV of this posting is ignored (the page opens as before)", async () => {
    atUrl("?cv=cv-elsewhere");
    mockFetch("cv_generation", [{ cv_id: "cv-mine", status: "ready" }]);
    await mount();
    expect((await screen.findByTestId("cv-on-screen")).dataset.cv).toBe("cv-mine");
  });

  it("a named CV that is not ready is not shown as a preview", async () => {
    atUrl("?cv=cv-failed");
    mockFetch("cv_generation", [{ cv_id: "cv-mine", status: "ready" }, { cv_id: "cv-failed", status: "failed" }]);
    await mount();
    expect((await screen.findByTestId("cv-on-screen")).dataset.cv).toBe("cv-mine");
  });
});
