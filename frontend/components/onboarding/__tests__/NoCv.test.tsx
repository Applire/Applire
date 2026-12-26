// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { importStatus } from "@/lib/test-utils/import-status";
import { NoCvInFlow } from "../NoCv";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));

const realFetch = globalThis.fetch;
let status = importStatus();
beforeEach(() => {
  push.mockReset();
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL) =>
    new Response(JSON.stringify(String(input).includes("import-status") ? status : { session_id: "s1" })),
  ) as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = realFetch;
});

it("the files step of an application offers the questions while there is no profile", async () => {
  status = importStatus([], { waiting_postings: [{ application_id: "a", job_id: "j", flow_id: "f", role_title: null }] });
  render(withIntl(<NoCvInFlow flowId="f" disabled={false} />, "de"));
  fireEvent.click(await screen.findByTestId("no-cv-button"));
  await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/f/interview"));
});

it("with a profile it offers nothing", async () => {
  status = importStatus();
  render(withIntl(<NoCvInFlow flowId="f" disabled={false} />, "de"));
  await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
  await Promise.resolve();
  expect(screen.queryByTestId("no-cv-button")).toBeNull();
});
