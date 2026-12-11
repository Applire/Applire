// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CurrentUserProvider, type CurrentUserValue } from "@/lib/auth/current-user";
import { withIntl } from "@/lib/test-utils/with-intl";

import { LegalFooter } from "../LegalFooter";

const BASE = { setup_required: false, oidc_enabled: false, oidc_button_label: "SSO", smtp_enabled: false, harness: false };

function renderFooter(state: Record<string, unknown> | null, locale: "de" | "en" = "de") {
  const auth: Partial<CurrentUserValue> = {
    status: "unauthenticated",
    authState: state === null ? null : ({ ...BASE, ...state } as CurrentUserValue["authState"]),
  };
  return render(withIntl(<CurrentUserProvider value={auth}><LegalFooter /></CurrentUserProvider>, locale));
}

describe("LegalFooter (ADR-097 am. 2026-12-11)", () => {
  it("links both configured pages in a new tab, imprint first", () => {
    renderFooter({ legal_imprint_url: "https://applire.de/impressum.html", legal_privacy_url: "https://applire.de/datenschutz-beta.html" });
    const imprint = screen.getByTestId("legal-imprint-link");
    const privacy = screen.getByTestId("legal-privacy-link");
    expect(imprint.getAttribute("href")).toBe("https://applire.de/impressum.html");
    expect(privacy.getAttribute("href")).toBe("https://applire.de/datenschutz-beta.html");
    expect(imprint.textContent).toBe("Impressum");
    expect(privacy.textContent).toBe("Datenschutz");
    for (const a of [imprint, privacy]) {
      expect(a.getAttribute("target")).toBe("_blank");
      expect(a.getAttribute("rel")).toContain("noopener");
    }
    expect(imprint.compareDocumentPosition(privacy) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("shows only the link that is set", () => {
    renderFooter({ legal_imprint_url: "https://example.org/imprint", legal_privacy_url: null });
    expect(screen.getByTestId("legal-imprint-link")).toBeTruthy();
    expect(screen.queryByTestId("legal-privacy-link")).toBeNull();
  });

  it("renders nothing when neither is set (a self-hosted instance looks as before)", () => {
    renderFooter({});
    expect(screen.queryByTestId("legal-footer")).toBeNull();
  });

  it("renders nothing before the auth state has loaded", () => {
    renderFooter(null);
    expect(screen.queryByTestId("legal-footer")).toBeNull();
  });

  it("speaks English on an English instance", () => {
    renderFooter({ legal_imprint_url: "https://example.org/i", legal_privacy_url: "https://example.org/p" }, "en");
    expect(screen.getByTestId("legal-imprint-link").textContent).toBe("Imprint");
    expect(screen.getByTestId("legal-privacy-link").textContent).toBe("Privacy notice");
  });
});
