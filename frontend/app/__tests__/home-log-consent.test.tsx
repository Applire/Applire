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
import { importStatus } from "@/lib/test-utils/import-status";
import Home from "../page";

const replace = vi.fn();
vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace, push: vi.fn() }),
  usePathname: () => "/",
}));

const ME = { id: "u", email: "anna.bauer@example.org", role: "user" as const, has_password: true, oidc_linked: false, ui_language: "de" };
const realFetch = globalThis.fetch;

beforeEach(() => {
  replace.mockReset();
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL) =>
    String(input).endsWith("/api/profile/import-status")
      ? new Response(JSON.stringify(importStatus([], { guided_step: "files" })), { status: 200 })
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

describe("/ — who gets the guided start", () => {
  it("a person outside it goes to the dashboard and never sees a screen of it", async () => {
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify(importStatus()), { status: 200 })) as unknown as typeof fetch;
    renderHome({ ...ME, log_consent: { required: false, state: "current" } });
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
    expect(screen.queryByTestId("guided-start")).toBeNull();
  });

  it("an unreadable state goes to the dashboard, not to an empty upload form", async () => {
    globalThis.fetch = vi.fn(async () => new Response("{}", { status: 503 })) as unknown as typeof fetch;
    renderHome({ ...ME, log_consent: { required: false, state: "current" } });
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
    expect(screen.queryByTestId("guided-start")).toBeNull();
  });
});

describe("/ — log consent like the rest of the signed-in app", () => {
  it("consent required → sent to /log-consent", async () => {
    renderHome({ ...ME, log_consent: { required: true, state: "missing" } });
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/log-consent"));
  });

  it("a 409 log_consent_required event opens the consent dialog on /", async () => {
    renderHome({ ...ME, log_consent: { required: false, state: "current" } });
    await screen.findByTestId("start-files", {}, { timeout: 5000 });
    // The listener is added in an effect, which can run after the screen is
    // visible: repeat the event until it is heard.
    const dialog = await waitFor(
      () => {
        act(() => {
          window.dispatchEvent(new Event(LOG_CONSENT_REQUIRED_EVENT));
        });
        return screen.getByTestId("log-consent-dialog");
      },
      { timeout: 5000 },
    );
    expect(dialog).toBeInTheDocument();
  }, 15_000); // both waits above fit into it on a busy machine
});
