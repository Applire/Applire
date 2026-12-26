// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { withIntl } from "@/lib/test-utils/with-intl";
import type { TokenItem } from "../api";
import { TokensCard } from "../TokensCard";

const SECRET_AGENT = "apl_ab12cd34_SECRETAGENTSECRETAGENTSECRET";
const SECRET_API = "apl_ef56gh78_SECRETAPISECRETAPISECRETAPI";

const tok = (over: Partial<TokenItem>): TokenItem => ({
  id: "t-1",
  name: "Claude Desktop",
  scope: "agent",
  prefix: "ab12cd34",
  created_at: "2026-08-12T10:00:00Z",
  last_used_at: null,
  ...over,
});

let calls: { url: string; method: string; body: unknown }[];
let list: TokenItem[];
/** What `GET /api/me/agent-door` answers; null = the route fails. */
let door: { remote: boolean; url: string | null } | null;
const DOOR_ON = { remote: true, url: "https://applire.example.org/mcp" };
const DOOR_OFF = { remote: false, url: null };
const realFetch = globalThis.fetch;

function mockApi(extra: (url: string, method: string) => Response | undefined = () => undefined) {
  calls = [];
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    const method = init.method ?? "GET";
    calls.push({ url, method, body: init.body ? JSON.parse(String(init.body)) : undefined });
    const custom = extra(url, method);
    if (custom) return custom;
    if (url === "/api/me/tokens" && method === "GET") return new Response(JSON.stringify({ tokens: list }), { status: 200 });
    if (url === "/api/me/agent-door" && door) return new Response(JSON.stringify(door), { status: 200 });
    return new Response(null, { status: 500 });
  }) as unknown as typeof fetch;
}

beforeEach(() => {
  list = [];
  door = DOOR_OFF;
});

/** The local (Docker) way: the note, then its link. */
async function openLocalWay(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByTestId("tokens-agent-create"));
  await user.click(await screen.findByTestId("tokens-agent-off-local"));
}
afterEach(() => {
  cleanup();
  globalThis.fetch = realFetch;
});

describe("TokensCard", () => {
  it("splits the one list into agent and api tables", async () => {
    list = [
      tok({ id: "a1", name: "Agent one", scope: "agent" }),
      tok({ id: "p1", name: "Script one", scope: "api", prefix: "ef56gh78" }),
      tok({ id: "a2", name: "Agent two", scope: "agent", prefix: "zz99yy88" }),
    ];
    mockApi();
    render(withIntl(<TokensCard />));
    const agent = await screen.findByTestId("tokens-agent-table");
    const api = screen.getByTestId("tokens-api-table");
    expect(within(agent).getAllByTestId("tokens-agent-table-row")).toHaveLength(2);
    expect(within(agent).getByText("Agent one")).toBeInTheDocument();
    expect(within(agent).queryByText("Script one")).toBeNull();
    expect(within(api).getAllByTestId("tokens-api-table-row")).toHaveLength(1);
    expect(within(api).getByText("Script one")).toBeInTheDocument();
    expect(calls[0]).toMatchObject({ url: "/api/me/tokens", method: "GET" });
  });

  it("empty state per section", async () => {
    mockApi();
    render(withIntl(<TokensCard />));
    expect(await screen.findByTestId("tokens-agent-table-empty")).toHaveTextContent("No tokens yet.");
    expect(screen.getByTestId("tokens-api-table-empty")).toHaveTextContent("No tokens yet.");
  });

  it("the list shows at most apl_<prefix>_…, never the secret; 'never' for unused", async () => {
    list = [tok({ prefix: "ab12cd34" })];
    mockApi();
    render(withIntl(<TokensCard />));
    const row = await screen.findByTestId("tokens-agent-table-row");
    expect(row).toHaveTextContent("apl_ab12cd34_…");
    expect(row).toHaveTextContent("never");
    expect(row).toHaveTextContent("08/12/2026");
  });

  it("a failed load shows the load error", async () => {
    globalThis.fetch = vi.fn(async () => new Response(null, { status: 500 })) as unknown as typeof fetch;
    render(withIntl(<TokensCard />));
    expect(await screen.findByRole("alert")).toHaveTextContent("The tokens could not be loaded.");
  });

  it("create agent token, local way: POST {name, scope:'agent'}, shown once with the APPLIRE_AGENT_TOKEN snippet, gone after Done", async () => {
    const created = { ...tok({ id: "new", name: "Laptop", prefix: "ab12cd34" }), token: SECRET_AGENT };
    mockApi((url, method) =>
      url === "/api/me/tokens" && method === "POST" ? new Response(JSON.stringify(created), { status: 201 }) : undefined,
    );
    const user = userEvent.setup();
    render(withIntl(<TokensCard />));
    await screen.findByTestId("tokens-agent-table-empty");

    await openLocalWay(user);
    const submit = screen.getByTestId("tokens-create-dialog-submit");
    expect(submit).toBeDisabled();
    await user.type(screen.getByTestId("tokens-create-dialog-name"), "  Laptop  ");
    // ADR-107 am. 2026-12-09 (SF-MCP.30, founder shape b): not before „Understood“ is ticked.
    expect(submit).toBeDisabled();
    await user.click(screen.getByTestId("tokens-create-dialog-understood"));
    await user.click(submit);

    const secret = await screen.findByTestId("tokens-shown-once-secret");
    expect(secret).toHaveTextContent(SECRET_AGENT);
    const post = calls.find((c) => c.method === "POST");
    expect(post).toEqual({ url: "/api/me/tokens", method: "POST", body: { name: "Laptop", scope: "agent" } });

    const dialog = screen.getByTestId("tokens-shown-once");
    expect(dialog).toHaveTextContent("Copy it now — it is shown only this once.");
    expect(dialog).toHaveTextContent("APPLIRE_AGENT_TOKEN");
    expect(dialog.textContent).toContain(`"APPLIRE_AGENT_TOKEN": "${SECRET_AGENT}"`);
    expect(dialog).toHaveTextContent("Restart the client afterwards.");
    // ADR-106: advice on one token per client and on revoking (agent tokens only).
    expect(screen.getByTestId("tokens-shown-once-advice")).toHaveTextContent(
      "Use one token per AI client.",
    );
    // #788 line 41: the snippet starts the agent inside the running backend —
    // `run … mcp` failed on any compose file without the `mcp` service.
    expect(dialog.textContent).toContain('"exec", "-T", "-e", "APPLIRE_AGENT_TOKEN", "backend", "python", "-m", "applire.mcp"');
    expect(dialog.textContent).not.toContain('"run", "--rm"');

    await user.click(screen.getByTestId("tokens-shown-once-done"));
    expect(screen.queryByTestId("tokens-shown-once")).toBeNull();
    expect(document.body.textContent).not.toContain(SECRET_AGENT);
  });

  it("SF-MCP.30: the agent dialog warns about open points and creates nothing until „Understood“ is ticked", async () => {
    mockApi((url, method) =>
      url === "/api/me/tokens" && method === "POST"
        ? new Response(JSON.stringify({ ...tok({ id: "n", name: "X", prefix: "ab12cd34" }), token: SECRET_AGENT }), { status: 201 })
        : undefined,
    );
    const user = userEvent.setup();
    render(withIntl(<TokensCard />));
    await screen.findByTestId("tokens-agent-table-empty");
    await openLocalWay(user);

    const warning = screen.getByTestId("tokens-create-dialog-warning");
    expect(warning).toHaveTextContent("Before your agent sends anything");
    expect(warning).toHaveTextContent("An agent can pass on a CV or cover letter that still has open points");
    expect(warning).toHaveTextContent("Applire cannot check whether it does.");
    expect(warning).toHaveTextContent("Ask your agent to show you the open points before anything is sent.");
    // First-contact copy names the job, never the mechanism.
    expect(warning.textContent).not.toMatch(/open_points|tell_person_before_sending/);

    // Enter in the name field does not get around the box.
    await user.type(screen.getByTestId("tokens-create-dialog-name"), "Laptop{Enter}");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    expect(screen.getByTestId("tokens-create-dialog-submit")).toBeDisabled();

    // Cancel resets the box: a new dialog asks again.
    await user.click(screen.getByTestId("tokens-create-dialog-understood"));
    expect(screen.getByTestId("tokens-create-dialog-submit")).toBeEnabled();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await openLocalWay(user);
    expect(screen.getByTestId("tokens-create-dialog-understood")).not.toBeChecked();
    await user.type(screen.getByTestId("tokens-create-dialog-name"), "Laptop");
    expect(screen.getByTestId("tokens-create-dialog-submit")).toBeDisabled();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  describe("connect an agent (#893, ADR-106 cl. 16-18)", () => {
    const COMMAND =
      `claude mcp add --scope user --transport http applire https://applire.example.org/mcp ` +
      `--header "Authorization: Bearer ${SECRET_AGENT}"`;

    async function openConnected(user: ReturnType<typeof userEvent.setup>) {
      const created = { ...tok({ id: "new", name: "Laptop", prefix: "ab12cd34" }), token: SECRET_AGENT };
      mockApi((url, method) => {
        if (url !== "/api/me/tokens" || method !== "POST") return undefined;
        list = [...list, tok({ id: "new", name: "Laptop" })]; // last: the check must not take the first one
        return new Response(JSON.stringify(created), { status: 201 });
      });
      render(withIntl(<TokensCard />));
      await screen.findByTestId("tokens-agent");
      await user.click(screen.getByTestId("tokens-agent-create"));
      await user.type(await screen.findByTestId("tokens-create-dialog-name"), "Laptop");
      await user.click(screen.getByTestId("tokens-create-dialog-understood"));
      await user.click(screen.getByTestId("tokens-create-dialog-submit"));
      return screen.findByTestId("tokens-connect-agent");
    }

    it("door on: the ready command with the server's address; no Docker entry", async () => {
      door = DOOR_ON;
      const user = userEvent.setup();
      const dialog = await openConnected(user);
      expect(screen.getByTestId("tokens-connect-agent-command").textContent).toBe(COMMAND);
      expect(COMMAND).not.toMatch(/\n/);
      expect(dialog).toHaveTextContent("Copy the access key now. Applire won't show it again after you close this window.");
      expect(dialog).not.toHaveTextContent("docker");
      expect(screen.queryByTestId("tokens-shown-once")).toBeNull();
      // RM-5 / ADR-106 cl. 14 stays on both tabs.
      expect(screen.getByTestId("tokens-connect-agent-advice")).toHaveTextContent("Use one token per AI client.");
    });

    it("the copy button copies the command as one line", async () => {
      door = DOOR_ON;
      const user = userEvent.setup();
      await openConnected(user);
      await user.click(screen.getByTestId("tokens-connect-agent-command-copy"));
      expect(await navigator.clipboard.readText()).toBe(COMMAND);
      expect(screen.getByTestId("tokens-connect-agent-command-copy")).toHaveTextContent("Copied");
    });

    it("another program: address and header, the token never in the address; tabs by arrow key", async () => {
      door = DOOR_ON;
      const user = userEvent.setup();
      await openConnected(user);
      screen.getByTestId("tokens-connect-agent-tab-claude").focus();
      await user.keyboard("{ArrowRight}");
      expect(screen.getByTestId("tokens-connect-agent-tab-other")).toHaveAttribute("aria-selected", "true");
      expect(screen.getByTestId("tokens-connect-agent-url").textContent).toBe("https://applire.example.org/mcp");
      expect(screen.getByTestId("tokens-connect-agent-header").textContent).toBe(`Authorization: Bearer ${SECRET_AGENT}`);
      expect(screen.getByTestId("tokens-connect-agent-advice")).toBeInTheDocument();
    });

    it("the check reads THIS token: another agent's use does not count, its own does and hides the key", async () => {
      door = DOOR_ON;
      list = [tok({ id: "old", name: "Other agent", last_used_at: new Date().toISOString() })];
      const user = userEvent.setup();
      await openConnected(user);
      await user.click(screen.getByTestId("tokens-connect-agent-check"));
      expect(await screen.findByText(/Last checked/)).toBeInTheDocument();
      expect(screen.getByTestId("tokens-connect-agent-status")).toHaveTextContent("Your agent hasn't connected yet.");

      list = list.map((t) => (t.id === "new" ? { ...t, last_used_at: new Date().toISOString() } : t));
      await user.click(screen.getByTestId("tokens-connect-agent-check"));
      expect(await screen.findByTestId("tokens-connect-agent-connected")).toHaveTextContent(
        "Connected. Your agent just got in touch.",
      );
      expect(document.body.textContent).not.toContain(SECRET_AGENT);
      expect(screen.getByTestId("tokens-connect-agent-close")).toHaveFocus();
    });

    it("a revoked key and a failed check are named", async () => {
      door = DOOR_ON;
      const user = userEvent.setup();
      await openConnected(user);
      list = [];
      await user.click(screen.getByTestId("tokens-connect-agent-check"));
      expect(await screen.findByText("This access key has been revoked. Close this window and create a new one.", { exact: false })).toBeInTheDocument();
      mockApi((url) => (url === "/api/me/tokens" ? new Response(null, { status: 500 }) : undefined));
      await user.click(screen.getByTestId("tokens-connect-agent-check"));
      expect(await screen.findByText("Applire couldn't check the connection. Try again.")).toBeInTheDocument();
    });

    it("a click beside it or Escape keeps an unused key and points to the button that closes", async () => {
      door = DOOR_ON;
      const user = userEvent.setup();
      const dialog = await openConnected(user);
      const close = screen.getByTestId("tokens-connect-agent-close");
      for (const leave of [
        () => user.keyboard("{Escape}"),
        () => user.pointer({ keys: "[MouseLeft]", target: dialog.parentElement as HTMLElement }),
      ]) {
        screen.getByTestId("tokens-connect-agent-check").focus();
        await leave();
        await waitFor(() => expect(close).toHaveFocus());
        expect(screen.getByTestId("tokens-connect-agent-command").textContent).toBe(COMMAND);
      }
      // A check without a use changes nothing about it, and takes no focus away.
      await user.click(screen.getByTestId("tokens-connect-agent-check"));
      await screen.findByText(/Last checked/);
      expect(screen.getByTestId("tokens-connect-agent-check")).toHaveFocus();
      await user.keyboard("{Escape}");
      await waitFor(() => expect(close).toHaveFocus());
      // The keyboard's way out.
      await user.keyboard("{Enter}");
      expect(screen.queryByTestId("tokens-connect-agent")).toBeNull();
    });

    it.each(["connected", "revoked"])("Escape closes it once the key is %s", async (state) => {
      door = DOOR_ON;
      const user = userEvent.setup();
      await openConnected(user);
      list = state === "revoked" ? [] : list.map((t) => ({ ...t, last_used_at: new Date().toISOString() }));
      await user.click(screen.getByTestId("tokens-connect-agent-check"));
      await screen.findByText(state === "revoked" ? /has been revoked/ : /just got in touch/);
      await user.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByTestId("tokens-connect-agent")).toBeNull());
    });

    it("closing drops the key from the page", async () => {
      door = DOOR_ON;
      const user = userEvent.setup();
      await openConnected(user);
      await user.click(screen.getByTestId("tokens-connect-agent-close"));
      expect(screen.queryByTestId("tokens-connect-agent")).toBeNull();
      expect(document.body.textContent).not.toContain(SECRET_AGENT);
    });

    it("door off: the note, no token form, no remote way; the local way behind its link", async () => {
      mockApi();
      const user = userEvent.setup();
      render(withIntl(<TokensCard />));
      await screen.findByTestId("tokens-agent-table-empty");
      await user.click(screen.getByTestId("tokens-agent-create"));
      const note = await screen.findByTestId("tokens-agent-off");
      expect(note).toHaveTextContent("Agent access isn't turned on for this Applire instance yet.");
      expect(document.body.textContent).not.toMatch(/claude mcp add|\/mcp/);
      expect(screen.queryByTestId("tokens-create-dialog")).toBeNull();
      await user.click(screen.getByTestId("tokens-agent-off-local"));
      expect(screen.getByTestId("tokens-create-dialog-warning")).toBeInTheDocument();
      expect(screen.queryByTestId("tokens-agent-off")).toBeNull();
    });

    it("an unreadable answer opens nothing and says so; the door is asked again each time", async () => {
      door = null;
      mockApi();
      const user = userEvent.setup();
      render(withIntl(<TokensCard />));
      await screen.findByTestId("tokens-agent-table-empty");
      await user.click(screen.getByTestId("tokens-agent-create"));
      expect(await screen.findByTestId("tokens-agent-door-failed")).toBeInTheDocument();
      expect(screen.queryByRole("dialog")).toBeNull();
      door = DOOR_ON;
      await user.click(screen.getByTestId("tokens-agent-create"));
      expect(await screen.findByTestId("tokens-create-dialog")).toBeInTheDocument();
      expect(screen.queryByTestId("tokens-agent-door-failed")).toBeNull();
    });
  });

  it("create API token: scope 'api', curl snippet, no restart note", async () => {
    const created = { ...tok({ id: "new", name: "CI", scope: "api", prefix: "ef56gh78" }), token: SECRET_API };
    mockApi((url, method) =>
      url === "/api/me/tokens" && method === "POST" ? new Response(JSON.stringify(created), { status: 201 }) : undefined,
    );
    const user = userEvent.setup();
    render(withIntl(<TokensCard />));
    await screen.findByTestId("tokens-api-table-empty");

    await user.click(screen.getByTestId("tokens-api-create"));
    // SF-MCP.30: API tokens (scripts) carry no warning and no box.
    expect(screen.queryByTestId("tokens-create-dialog-warning")).toBeNull();
    expect(screen.queryByTestId("tokens-create-dialog-understood")).toBeNull();
    await user.type(screen.getByTestId("tokens-create-dialog-name"), "CI");
    await user.click(screen.getByTestId("tokens-create-dialog-submit"));

    await screen.findByTestId("tokens-shown-once-secret");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "CI", scope: "api" });
    const dialog = screen.getByTestId("tokens-shown-once");
    expect(dialog.textContent).toContain(`curl -H "Authorization: Bearer ${SECRET_API}"`);
    expect(dialog.textContent).toContain("/api/applications");
    expect(dialog.textContent).not.toContain("APPLIRE_AGENT_TOKEN");
    expect(dialog.textContent).not.toContain("Restart the client");
  });

  it("a failed create shows the generic error and no secret dialog", async () => {
    mockApi((url, method) => (url === "/api/me/tokens" && method === "POST" ? new Response(null, { status: 500 }) : undefined));
    const user = userEvent.setup();
    render(withIntl(<TokensCard />));
    await screen.findByTestId("tokens-agent-table-empty");
    await openLocalWay(user);
    await user.type(screen.getByTestId("tokens-create-dialog-name"), "X");
    await user.click(screen.getByTestId("tokens-create-dialog-understood"));
    await user.click(screen.getByTestId("tokens-create-dialog-submit"));
    expect(await screen.findByRole("alert")).toHaveTextContent("That did not work. Try again.");
    expect(screen.queryByTestId("tokens-shown-once")).toBeNull();
  });

  it("revoke -> confirm: DELETE /api/me/tokens/<id>, then the list is re-read", async () => {
    list = [tok({ id: "a/1", name: "Agent one" })];
    mockApi((url, method) => {
      if (method === "DELETE") {
        list = [];
        return new Response(null, { status: 204 });
      }
      return undefined;
    });
    const user = userEvent.setup();
    render(withIntl(<TokensCard />));
    await user.click(await screen.findByTestId("tokens-agent-table-revoke"));
    const dialog = screen.getByTestId("tokens-revoke-dialog");
    expect(screen.queryByTestId("tokens-shown-once-advice")).toBeNull();
    expect(dialog).toHaveTextContent("Revoke token “Agent one”?");
    expect(dialog).toHaveTextContent("An agent using this token stops at its next step.");
    await user.click(screen.getByTestId("tokens-revoke-dialog-confirm"));

    await waitFor(() => expect(screen.getByTestId("tokens-agent-table-empty")).toBeInTheDocument());
    const del = calls.find((c) => c.method === "DELETE");
    expect(del?.url).toBe("/api/me/tokens/a%2F1");
    expect(calls.filter((c) => c.method === "GET")).toHaveLength(2);
    expect(screen.queryByTestId("tokens-revoke-dialog")).toBeNull();
  });

  it("revoke failing (500) keeps the dialog open with an error", async () => {
    list = [tok({})];
    mockApi((_u, method) => (method === "DELETE" ? new Response(null, { status: 500 }) : undefined));
    const user = userEvent.setup();
    render(withIntl(<TokensCard />));
    await user.click(await screen.findByTestId("tokens-agent-table-revoke"));
    await user.click(screen.getByTestId("tokens-revoke-dialog-confirm"));
    expect(await within(screen.getByTestId("tokens-revoke-dialog")).findByRole("alert")).toHaveTextContent(
      "That did not work. Try again.",
    );
  });
});
