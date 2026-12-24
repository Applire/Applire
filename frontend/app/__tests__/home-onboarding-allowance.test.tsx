// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * DH item 1 (Sorbet invite-gate delivery run, 2026-11-25): a signed-in person without
 * a profile onboards on "/" — outside the (shell) layout. Its first CV import is a
 * metered door, so an allowance refusal there must open the same dialog as inside
 * the shell (it said "Wir konnten diese Datei nicht lesen" with no dialog).
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CurrentUserProvider } from "@/lib/auth";
import { withIntl } from "@/lib/test-utils/with-intl";
import { ALLOWANCE_REFUSED_EVENT } from "@/components/plan/events";
import { ME, community, mockApi } from "@/components/plan/__tests__/fixtures";
import Home from "../page";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
  usePathname: () => "/",
}));
vi.mock("@/components/onboarding/FirstRunScreen", () => ({ FirstRunScreen: () => <div data-testid="first-run" /> }));
vi.mock("@/components/shell/AppSidebar", () => ({ AppSidebar: () => null }));
vi.mock("@/components/shell/AppTopbar", () => ({ AppTopbar: () => null }));

let api: ReturnType<typeof mockApi> | null = null;
afterEach(() => {
  api?.restore();
  api = null;
});

describe("onboarding on / (in the shell frame)", () => {
  it("shows the imports dialog when the first import is refused by the allowance", async () => {
    api = mockApi({ current: community({ imports: { limit: 3, used: 3, remaining: 0, purchased_remaining: 0 } }) });
    const inner = globalThis.fetch;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith("/api/profile/exists")) return new Response(JSON.stringify({ exists: false }), { status: 200 });
      return inner(input, init);
    }) as typeof fetch;
    render(
      withIntl(
        <CurrentUserProvider value={{ user: ME, status: "authenticated", authState: { harness: false } as never }}>
          <Home />
        </CurrentUserProvider>,
        "de",
      ),
    );
    await screen.findByTestId("onboarding-in-shell");
    // The listener is added in an effect, which can run after the frame is
    // visible: repeat the event until it is heard (a busy machine lost it).
    const dlg = await waitFor(() => {
      act(() => {
        window.dispatchEvent(
          new CustomEvent(ALLOWANCE_REFUSED_EVENT, {
            detail: { code: "allowance_exhausted", action: "profile_import", renews_on: "2026-12-01" },
          }),
        );
      });
      return screen.getByTestId("imports-zero-dialog");
    });
    expect(dlg.textContent).toContain("Deine Lebenslauf-Importe für November sind aufgebraucht");
  });
});

describe("onboarding on / shows the operator's legal links (ADR-097 am. 2026-12-11)", () => {
  it("links imprint and privacy notice in the shell frame", async () => {
    api = mockApi({ current: community({}) });
    const inner = globalThis.fetch;
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith("/api/profile/exists")) return new Response(JSON.stringify({ exists: false }), { status: 200 });
      return inner(input, init);
    }) as typeof fetch;
    const authState = {
      harness: false,
      legal_imprint_url: "https://example.org/imprint",
      legal_privacy_url: "https://example.org/privacy",
    } as never;
    render(
      withIntl(
        <CurrentUserProvider value={{ user: ME, status: "authenticated", authState }}>
          <Home />
        </CurrentUserProvider>,
        "de",
      ),
    );
    await screen.findByTestId("onboarding-in-shell");
    expect(screen.getByTestId("legal-imprint-link").getAttribute("href")).toBe("https://example.org/imprint");
    expect(screen.getByTestId("legal-privacy-link").getAttribute("href")).toBe("https://example.org/privacy");
  });
});
