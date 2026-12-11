// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi, beforeAll } from "vitest";

import { CurrentUserProvider, type CurrentUserValue } from "@/lib/auth/current-user";
import { withIntl } from "@/lib/test-utils/with-intl";

vi.mock("@/components/profile/PhotoCropDialog", () => ({
  FramedPhoto: () => null,
  PhotoCropDialog: () => <div data-testid="crop-dialog-stub" />,
}));

import { PhotoManager } from "../PhotoManager";

beforeAll(() => {
  // jsdom has no object URLs.
  (URL as unknown as { createObjectURL: () => string }).createObjectURL = () => "blob:x";
  (URL as unknown as { revokeObjectURL: () => void }).revokeObjectURL = () => {};
});

function pick(file: File) {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [file] } });
}

describe("PhotoManager (#789 — consent order, the held file)", () => {
  it("consent comes BEFORE the drop zone", () => {
    render(withIntl(<PhotoManager />));
    const consent = screen.getByTestId("photo-consent");
    const dropzone = screen.getByTestId("photo-dropzone");
    expect(consent.compareDocumentPosition(dropzone) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("a file picked before consent is held, not discarded — ticking consent continues with it", () => {
    render(withIntl(<PhotoManager />));
    pick(new File(["x"], "portrait.jpg", { type: "image/jpeg" }));
    expect(screen.getByTestId("photo-held").textContent).toContain("portrait.jpg");
    expect(screen.queryByText(/Please tick the consent checkbox before uploading/)).toBeNull();
    expect(screen.queryByTestId("crop-dialog-stub")).toBeNull();

    fireEvent.click(screen.getByTestId("photo-consent"));
    expect(screen.getByTestId("crop-dialog-stub")).toBeTruthy();
    expect(screen.queryByTestId("photo-held")).toBeNull();
  });

  it("with consent given first, a pick opens the framing straight away", () => {
    render(withIntl(<PhotoManager />));
    fireEvent.click(screen.getByTestId("photo-consent"));
    pick(new File(["x"], "portrait.jpg", { type: "image/jpeg" }));
    expect(screen.getByTestId("crop-dialog-stub")).toBeTruthy();
  });
});

describe("PhotoManager — the consent links the operator's privacy notice (ADR-097 am. 2026-12-11)", () => {
  const BASE = { setup_required: false, oidc_enabled: false, oidc_button_label: "SSO", smtp_enabled: false, harness: false };
  function withState(state: Record<string, unknown>) {
    const auth: Partial<CurrentUserValue> = {
      status: "authenticated",
      authState: { ...BASE, ...state } as CurrentUserValue["authState"],
    };
    return render(withIntl(<CurrentUserProvider value={auth}><PhotoManager /></CurrentUserProvider>));
  }

  it("links LEGAL_PRIVACY_URL in a new tab, never the old /privacy route", () => {
    withState({ legal_privacy_url: "https://applire.de/datenschutz-beta.html" });
    const link = screen.getByTestId("photo-privacy-link");
    expect(link.getAttribute("href")).toBe("https://applire.de/datenschutz-beta.html");
    expect(link.getAttribute("target")).toBe("_blank");
    expect(document.querySelector('a[href="/privacy"]')).toBeNull();
  });

  it("shows no link when the instance has no privacy notice", () => {
    withState({ legal_privacy_url: null });
    expect(screen.queryByTestId("photo-privacy-link")).toBeNull();
    expect(document.querySelector('a[href="/privacy"]')).toBeNull();
    expect(screen.getByTestId("photo-consent")).toBeTruthy();
  });
});
