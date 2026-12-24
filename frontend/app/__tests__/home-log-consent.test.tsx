// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * "/" lives outside the (shell) layout. It must apply the same log-consent
 * check as the shell (send the person to /log-consent when consent is
 * required) and mount the same dialogs (log consent, provider key).
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CurrentUserProvider } from "@/lib/auth";
import { withIntl } from "@/lib/test-utils/with-intl";
import { LOG_CONSENT_REQUIRED_EVENT } from "@/lib/log-consent";
import Home from "../page";

const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push: vi.fn() }),
  usePathname: () => "/",
}));
vi.mock("@/components/onboarding/FirstRunScreen", () => ({ FirstRunScreen: () => <div data-testid="first-run" /> }));
vi.mock("@/components/shell/AppSidebar", () => ({ AppSidebar: () => null }));
vi.mock("@/components/shell/AppTopbar", () => ({ AppTopbar: () => null }));

const ME = { id: "u", email: "anna.bauer@example.org", role: "user" as const, has_password: true, oidc_linked: false, ui_language: "de" };
const realFetch = globalThis.fetch;

beforeEach(() => {
  replace.mockReset();
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL) =>
    String(input).endsWith("/api/profile/exists")
      ? new Response(JSON.stringify({ exists: false }), { status: 200 })
      : new Response("{}", { status: 404 }),
  ) as unknown as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = realFetch;
});

function renderHome(user: Record<string, unknown>) {
  return render(
    withIntl(
      <CurrentUserProvider value={{ user: user as never, status: "authenticated", authState: { harness: false } as never }}>
        <Home />
      </CurrentUserProvider>,
      "de",
    ),
  );
}

describe("/ — log consent like the rest of the signed-in app", () => {
  it("consent required → sent to /log-consent", async () => {
    renderHome({ ...ME, log_consent: { required: true, state: "missing" } });
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/log-consent"));
  });

  it("a 409 log_consent_required event opens the consent dialog on /", async () => {
    renderHome({ ...ME, log_consent: { required: false, state: "current" } });
    await screen.findByTestId("first-run", {}, { timeout: 5000 });
    await act(async () => {
      window.dispatchEvent(new Event(LOG_CONSENT_REQUIRED_EVENT));
    });
    expect(await screen.findByTestId("log-consent-dialog", {}, { timeout: 5000 })).toBeInTheDocument();
  });
});
