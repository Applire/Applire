// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

/**
 * Gate-blockers delivery finding 8: the flow guard lets a CV named in the URL
 * through at any step (an agent's flow at gap_analysis sent it to /gaps), and still
 * corrects a bare /cv at that step.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import FlowLayout from "../layout";

const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
  usePathname: () => "/flow/f1/cv",
}));
vi.mock("next-intl", () => ({ useTranslations: () => (key: string) => key }));
vi.mock("@/lib/auth/current-user", () => ({
  useCurrentUser: () => ({ user: null, isAdmin: false, signOut: vi.fn() }),
}));

function fulfilledParams(flowId: string) {
  const p = Promise.resolve({ flowId });
  return Object.assign(p, { status: "fulfilled", value: { flowId } });
}

function renderAt(search: string) {
  window.history.replaceState(null, "", `/flow/f1/cv${search}`);
  global.fetch = vi.fn(async () => ({
    ok: true,
    json: async () => ({ flow_id: "f1", user_type: "returning", current_step: "gap_analysis", available_actions: {} }),
  })) as unknown as typeof fetch;
  render(
    <FlowLayout params={fulfilledParams("f1")}>
      <div data-testid="child" />
    </FlowLayout>,
  );
}

describe("FlowLayout guard — a CV named in the URL", () => {
  afterEach(() => { replace.mockClear(); window.history.replaceState(null, "", "/"); });

  it("opens the named CV on a flow at gap_analysis", async () => {
    renderAt("?cv=cv-agent");
    await waitFor(() => screen.getByTestId("child"));
    expect(replace).not.toHaveBeenCalled();
  });

  it("a bare /cv at gap_analysis is still sent to the gaps page", async () => {
    renderAt("");
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/flow/f1/gaps"));
    expect(screen.queryByTestId("child")).toBeNull();
  });
});
