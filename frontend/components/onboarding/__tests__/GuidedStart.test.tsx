// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { withIntl } from "@/lib/test-utils/with-intl";
import { comparison, importFile, importStatus } from "@/lib/test-utils/import-status";
import { setStorageUserId } from "@/lib/auth/storage";
import { choseLater } from "@/lib/guided-start";
import type { ImportStatus } from "@/lib/import-status";
import { GuidedStart } from "../GuidedStart";

const push = vi.fn();
const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace }), usePathname: () => "/" }));

type Answer = { status?: number; body?: unknown };
const realFetch = globalThis.fetch;
let posts: { path: string; body: unknown }[];
let answers: Record<string, Answer>;

beforeEach(() => {
  posts = [];
  answers = {};
  push.mockReset();
  replace.mockReset();
  sessionStorage.clear();
  setStorageUserId("u1");
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), "http://t").pathname;
    if (init?.method === "POST") {
      posts.push({ path, body: typeof init.body === "string" ? JSON.parse(init.body) : init.body });
      const a = answers[path] ?? {};
      return new Response(JSON.stringify(a.body ?? {}), { status: a.status ?? 200 });
    }
    return new Response("{}", { status: 404 });
  }) as typeof fetch;
});
afterEach(() => {
  globalThis.fetch = realFetch;
  setStorageUserId(null);
  window.history.replaceState(null, "", "/");
});

function show(status: ImportStatus) {
  const refresh = vi.fn(async () => undefined);
  const onStatus = vi.fn();
  const ui = (s: ImportStatus) => withIntl(<GuidedStart status={s} refresh={refresh} onStatus={onStatus} />, "de");
  const { rerender } = render(ui(status));
  return { refresh, onStatus, next: (s: ImportStatus) => rerender(ui(s)) };
}
const at = (step: ImportStatus["guided_step"], files = [] as ReturnType<typeof importFile>[], over = {}) =>
  importStatus(files, { guided_step: step, ...over });
const pdf = (name: string) => new File(["x"], name, { type: "application/pdf" });

describe("screen 1, the files", () => {
  it("one main action before and one after files were chosen; no sidebar, no job field", () => {
    show(at("files"));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Fang mit deinem Lebenslauf an");
    expect(screen.getByText("1 Unterlagen").closest("li")).toHaveAttribute("aria-current", "step");
    expect(screen.queryByTestId("start-to-job")).toBeNull();
    expect(screen.queryByTestId("app-sidebar")).toBeNull();
    expect(screen.queryByTestId("jd-url-input")).toBeNull();
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [pdf("a.pdf"), pdf("b.pdf")] } });
    expect(screen.getAllByTestId("start-file")).toHaveLength(2);
    expect(screen.getByTestId("start-to-job")).toHaveTextContent("Weiter zur Stelle");
    expect(posts).toEqual([]); // nothing leaves the browser before that button
  });

  it("the button uploads every file and asks the server for the next step", async () => {
    answers["/api/profile/import-jobs"] = { status: 202, body: { import_id: "x" } };
    const { refresh } = show(at("files"));
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [pdf("a.pdf"), pdf("b.pdf")] } });
    fireEvent.click(screen.getByTestId("start-to-job"));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(posts.map((p) => p.path)).toEqual(["/api/profile/import-jobs", "/api/profile/import-jobs"]);
  });

  it("a file refused at the door stays here with its reason", async () => {
    answers["/api/profile/import-jobs"] = { status: 413, body: { detail: { error_code: "file_too_large" } } };
    show(at("files"));
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [pdf("gross.pdf")] } });
    fireEvent.click(screen.getByTestId("start-to-job"));
    const alert = await screen.findByRole("alert");
    expect(alert.closest("li")).toHaveTextContent("gross.pdf");
    expect(alert.textContent).not.toBe("");
  });

  it("the monthly import limit is named as what it is", async () => {
    answers["/api/profile/import-jobs"] = { status: 409, body: { detail: { error_code: "allowance_exhausted", renews_on: "2027-01-01" } } };
    show(at("files"));
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [pdf("a.pdf")] } });
    fireEvent.click(screen.getByTestId("start-to-job"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Deine Lebenslauf-Importe für diesen Monat sind aufgebraucht.");
  });

  it("no CV at hand is a choice the server keeps", async () => {
    answers["/api/profile/guided-start"] = { body: at("job_without_cv") };
    const { onStatus } = show(at("files"));
    fireEvent.click(screen.getByTestId("no-cv-button"));
    await waitFor(() => expect(onStatus).toHaveBeenCalled());
    expect(posts).toEqual([{ path: "/api/profile/guided-start", body: { choice: "without_cv" } }]);
  });
});

describe("screen 2, the posting", () => {
  const files = [importFile("read"), importFile("reading"), importFile("waiting")];

  it("orders the comparison in one request, even while files are read", async () => {
    answers["/api/job/analyze"] = { body: { id: "j1", flow_session_id: "f1" } };
    const { refresh } = show(at("job", files));
    expect(screen.getByTestId("start-import-line")).toHaveTextContent("1 von 3 Dateien gelesen.");
    expect(screen.getByTestId("start-compare")).toBeDisabled();
    fireEvent.change(screen.getByTestId("jd-url-input"), { target: { value: " https://example.org/1 " } });
    fireEvent.click(screen.getByTestId("start-compare"));
    await waitFor(() => expect(refresh).toHaveBeenCalled());
    expect(posts).toEqual([{ path: "/api/job/analyze", body: { url: "https://example.org/1", start_workflow: true } }]);
  });

  it("a page that cannot be read switches to the text field and says why", async () => {
    answers["/api/job/analyze"] = { status: 422, body: { detail: { error_code: "jd_fetch_failed" } } };
    show(at("job", files));
    fireEvent.change(screen.getByTestId("jd-url-input"), { target: { value: "https://example.org/1" } });
    fireEvent.click(screen.getByTestId("start-compare"));
    expect(await screen.findByTestId("jd-error")).toHaveTextContent("nicht automatisch lesen");
    expect(screen.getByTestId("jd-text-input")).toBeInTheDocument();
    expect(screen.queryByTestId("jd-url-input")).toBeNull();
  });

  it("a shared posting survives the files screen and is filled in, never sent", () => {
    window.history.replaceState(null, "", "/?jd_url=https%3A%2F%2Fjobs.example%2F1");
    const { next } = show(at("files"));
    window.history.replaceState(null, "", "/");
    next(at("job", files));
    expect(screen.getByTestId("jd-url-input")).toHaveValue("https://jobs.example/1");
    expect(posts).toEqual([]);
  });

  it("a file that needs an answer is asked about here too", () => {
    show(at("job", [importFile("read"), importFile("question")]));
    expect(screen.getByTestId("file-take")).toBeInTheDocument();
  });

  it("without a CV the questions follow: session, then the interview", async () => {
    answers["/api/job/analyze"] = { body: { id: "j1", flow_session_id: "f1" } };
    answers["/api/session"] = { body: { session_id: "s1" } };
    show(at("job_without_cv"));
    fireEvent.click(screen.getByTestId("jd-mode-text"));
    fireEvent.change(screen.getByTestId("jd-text-input"), { target: { value: "Anzeige" } });
    fireEvent.click(screen.getByTestId("start-compare"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/f1/interview"));
    expect(posts.slice(1)).toEqual([
      { path: "/api/session", body: { job_id: "j1", mode: "guided" } },
      { path: "/api/flow/f1/advance", body: { step: "interview", artifact_id: "s1" } },
    ]);
  });
});

describe("screen 3, reading", () => {
  const read = [importFile("read")];

  it("goes to the result when the comparison is there", async () => {
    const { next } = show(at("reading", [importFile("reading")], { comparisons: [comparison("waiting")] }));
    expect(screen.getByTestId("import-comparison")).toHaveTextContent("startet danach");
    expect(replace).not.toHaveBeenCalled();
    next(at(null, read, { comparisons: [comparison("ready")] })); // the server ended the start
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/flow/f1/gaps"));
    expect(replace).not.toHaveBeenCalledWith("/dashboard");
  });

  it.each([
    ["reading", [importFile("reading")], comparison("waiting"), "Applire liest deine Unterlagen"],
    ["a file is open", [importFile("read"), importFile("failed")], comparison("ready"), "Eine Datei braucht deine Entscheidung"],
    ["comparing", [importFile("read")], comparison("running"), "Deine Unterlagen sind gelesen"],
    ["refused", [importFile("read")], comparison("failed", { error_code: "log_consent_required" }), "Deine Unterlagen sind gelesen"],
  ] as const)("the title says where it stands: %s", (_, files, c, title) => {
    show(at("reading", [...files], { comparisons: [c] }));
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(title);
    expect(screen.queryByText(/Du musst nicht warten/) !== null).toBe(title.startsWith("Applire liest"));
  });

  it("stays while a file still needs the person", () => {
    const { next } = show(at("reading", [importFile("reading")], { comparisons: [comparison("waiting")] }));
    next(at(null, [importFile("read"), importFile("failed")], { comparisons: [comparison("ready")] }));
    expect(replace).not.toHaveBeenCalled();
    expect(screen.getByTestId("comparison-ready")).toBeInTheDocument();
    expect(screen.getByTestId("file-go-without")).toBeInTheDocument();
  });
});

it("'Später weitermachen' leads to the dashboard and is remembered for this visit", () => {
  show(at("job", [importFile("reading")]));
  fireEvent.click(screen.getByTestId("start-later"));
  expect(push).toHaveBeenCalledWith("/dashboard");
  expect(choseLater()).toBe(true);
});

it("a start that is over leads to the dashboard", async () => {
  show(at(null));
  await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
});

describe("a posting that waits for a profile", () => {
  const waiting = (id: string, over = {}) => ({ application_id: id, job_id: `j-${id}`, flow_id: `f-${id}`, role_title: `Stelle ${id}`, ...over });
  const paths = () => posts.map((p) => p.path);
  beforeEach(() => {
    answers["/api/session"] = { status: 201, body: { session_id: "s1" } };
    window.history.replaceState(null, "", "/");
  });

  it("no CV at hand leads to its questions and asks for no posting again", async () => {
    show(at("files", [], { waiting_postings: [waiting("a")] }));
    expect(screen.getByText(/vergleicht es mit der Stelle „Stelle a“/)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("no-cv-button"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/f-a/interview"));
    expect(posts).toEqual([
      { path: "/api/session", body: { job_id: "j-a", mode: "guided" } },
      { path: "/api/flow/f-a/advance", body: { step: "interview", artifact_id: "s1" } },
    ]);
  });

  it("questions that do not start say so and can be asked for again", async () => {
    answers["/api/session"] = { status: 503 };
    show(at("files", [], { waiting_postings: [waiting("a")] }));
    fireEvent.click(screen.getByTestId("no-cv-button"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Die Fragen ließen sich nicht starten.");
    answers["/api/session"] = { status: 201, body: { session_id: "s1" } };
    fireEvent.click(screen.getByTestId("no-cv-button"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/f-a/interview"));
  });

  it("the card's application is the one that counts, and it is started first if need be", async () => {
    window.history.replaceState(null, "", "/?application=b");
    answers["/api/applications/b/start"] = { body: { flow_session_id: "f-new" } };
    answers["/api/profile/import-jobs"] = { status: 202, body: { import_id: "x" } };
    show(at(null, [], { waiting_postings: [waiting("a"), waiting("b", { flow_id: null })] }));
    expect(screen.getByText(/Stelle b/)).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [pdf("a.pdf")] } });
    expect(screen.getByTestId("start-to-job")).toHaveTextContent("Hochladen und vergleichen");
    fireEvent.click(screen.getByTestId("start-to-job"));
    await waitFor(() => expect(paths()).toEqual(["/api/applications/b/start", "/api/profile/import-jobs"]));
    // The files are the server's now: it says where they stand.
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
  });

  it("an open file comes before the card's wish", () => {
    window.history.replaceState(null, "", "/?application=a");
    show(at("reading", [importFile("reading")], { waiting_postings: [waiting("a")] }));
    expect(screen.getByTestId("start-reading")).toBeInTheDocument();
  });

  it("without a CV a posting that is stored is not read twice when the questions fail", async () => {
    answers["/api/job/analyze"] = { body: { id: "j1", flow_session_id: "f1" } };
    answers["/api/session"] = { status: 503 };
    show(at("job_without_cv"));
    fireEvent.change(screen.getByTestId("jd-url-input"), { target: { value: "https://example.org/job" } });
    fireEvent.click(screen.getByTestId("start-compare"));
    expect(await screen.findByTestId("jd-error")).toHaveTextContent("Die Fragen ließen sich nicht starten.");
    answers["/api/session"] = { status: 201, body: { session_id: "s1" } };
    fireEvent.click(screen.getByTestId("start-compare"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/flow/f1/interview"));
    expect(paths().filter((p) => p === "/api/job/analyze")).toHaveLength(1);
  });
});

describe("what is typed and not sent", () => {
  const typed = () => fireEvent.change(screen.getByTestId("jd-text-input"), { target: { value: "Wir suchen eine Projektleitung" } });

  it("the pasted posting is there again after a reload, on its own tab, until it is sent", async () => {
    const first = render(withIntl(<GuidedStart status={at("job")} refresh={vi.fn()} onStatus={vi.fn()} />, "de"));
    fireEvent.click(screen.getByTestId("jd-mode-text"));
    typed();
    first.unmount();
    show(at("job"));
    expect(screen.getByTestId("jd-text-input")).toHaveValue("Wir suchen eine Projektleitung");
    answers["/api/job/analyze"] = { body: { id: "j1", flow_session_id: "f1" } };
    fireEvent.click(screen.getByTestId("start-compare"));
    await waitFor(() => expect(Object.keys(sessionStorage)).toEqual([]));
  });

  it("an emptied field is not kept", () => {
    show(at("job"));
    fireEvent.change(screen.getByTestId("jd-url-input"), { target: { value: "https://x.example" } });
    expect(Object.keys(sessionStorage)).toEqual(["applire.guidedStart.posting.u.u1"]);
    fireEvent.change(screen.getByTestId("jd-url-input"), { target: { value: "" } });
    expect(Object.keys(sessionStorage)).toEqual([]);
  });

  it("another person in the same tab gets neither the posting nor the \"later\"", () => {
    window.history.replaceState(null, "", "/?jd_text=Anzeige%20von%20u1&x=1");
    const first = render(withIntl(<GuidedStart status={at("files")} refresh={vi.fn()} onStatus={vi.fn()} />, "de"));
    expect(window.location.search).toBe("?x=1"); // a sign-in after this carries nothing of u1
    fireEvent.click(screen.getByTestId("start-later"));
    expect(choseLater()).toBe(true);
    first.unmount();
    setStorageUserId("u2");
    expect(choseLater()).toBe(false);
    show(at("job"));
    expect(screen.queryByTestId("jd-text-input")).toBeNull();
    expect(screen.getByTestId("jd-url-input")).toHaveValue("");
  });

  it("while nobody is known nothing is kept", () => {
    setStorageUserId(null);
    window.history.replaceState(null, "", "/?jd_text=Anzeige");
    show(at("job"));
    expect(Object.keys(sessionStorage)).toEqual([]);
    expect(window.location.search).toBe("?jd_text=Anzeige"); // the next sign-in in this navigation
  });

  it("chosen files are asked about before \"later\"", () => {
    show(at("files"));
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: [pdf("a.pdf")] } });
    fireEvent.click(screen.getByTestId("start-later"));
    expect(push).not.toHaveBeenCalled();
    expect(screen.getByTestId("edit-unsaved-dialog")).toHaveTextContent("Die ausgewählte Datei ist noch nicht hochgeladen.");
    fireEvent.click(screen.getByTestId("edit-unsaved-stay"));
    expect(screen.getAllByTestId("start-file")).toHaveLength(1);
    expect(choseLater()).toBe(false);
    fireEvent.click(screen.getByTestId("start-later"));
    fireEvent.click(screen.getByTestId("edit-unsaved-discard"));
    expect(push).toHaveBeenCalledWith("/dashboard");
    expect(choseLater()).toBe(true);
  });
});
