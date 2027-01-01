// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

export type Status = "draft" | "sent" | "talk" | "offer" | "closed";
export type DocName = "cv" | "letter";
export type Standing = "yes" | "partly" | "open" | "no";

export interface PersonCard {
  id: string;
  name: string;
  has_photo: boolean;
  task: string;
  empty: boolean;
  /** The finished example, not somebody using Applire. */
  example: boolean;
}

export interface Provider {
  id: string;
  name: string;
  needs_key: boolean;
  region: string;
  beta: boolean;
}

export interface State {
  version: string;
  ui: "de" | "en" | "";
  password: boolean;
  inside: boolean;
  configured: boolean;
  fixed: boolean;
  app: boolean;
  llm: { provider: string; model: string; base_url: string };
  providers: Provider[];
  people: PersonCard[];
  usage: { calls: number; cost: number | null };
  /** "early" means pre-releases as well. */
  updates: "" | "on" | "early" | "off";
  /** Whether Applire has asked for a star. It does so once. */
  asked: boolean;
  system: string;
}

export interface Evidence {
  source: string;
  quote: string;
}
export interface Fact {
  id: string;
  text: string;
  evidence: Evidence[];
}
export type StationKind = "work" | "education" | "project" | "volunteer" | "other";
export interface Station {
  id: string;
  kind: StationKind;
  title: string;
  aliases: string[]; // the same title in other languages or words
  organisation: string;
  location: string;
  start: string;
  end: string;
  facts: Fact[];
}
export interface Contact {
  name: string;
  email: string;
  phone: string;
  street: string;
  city: string;
  links: string[];
  birth_date: string;
  birth_place: string;
  nationality: string;
}
export interface Conflict {
  id: string;
  field: string;
  question: string;
  options: { value: string; source: string }[];
}
export interface Entry {
  id: string;
  name: string;
  evidence: Evidence[];
}
export interface Shown {
  text: string;
  start: string;
  end: string;
  lines: string[];
}
export interface Suggestion {
  id: string;
  change: "reword" | "merge" | "remove" | "add";
  kind: "fact" | "skill" | "language" | "certificate";
  words: string;
  via: string;
  place: string;
  before: Shown[];
  after: Shown[];
  own: string[];
}
export interface Person extends Omit<PersonCard, "empty"> {
  profile: {
    contact: Contact;
    stations: Station[];
    general: Fact[];
    skills: (Entry & { group: string })[];
    languages: (Entry & { level: string })[];
    certificates: (Entry & { issuer: string; date: string })[];
    limits: { id: string; text: string }[];
    conflicts: Conflict[];
  };
  sources: Record<string, { kind: "file" | "answer" | "note"; name: string; via: string; created: string }>;
  suggestions: Suggestion[];
  attachments: StoredFile[];
  agents: Agent[];
}
export interface Agent {
  id: string;
  name: string;
  used: string;
}
export interface StoredFile {
  id: string;
  name: string;
  size: number;
}

export interface Card {
  id: string;
  status: Status;
  updated: string;
  task: string;
  url: string;
  title: string;
  company: string;
  accent: string;
  ready: boolean;
  sent: string;
  questions: number;
  noted: number;
  /** Nothing is under way and there is nothing to show: reading or comparing did not work out. */
  stuck: boolean;
  problem: string;
}

export interface Requirement {
  id: string;
  label: string;
  text: string;
  quote: string;
  must: boolean;
}
export interface Verdict {
  requirement: string;
  status: Standing;
  facts: string[];
  note: string;
}
export interface Question {
  id: string;
  kind: "gap" | "detail" | "practical" | "motivation" | "terms";
  text: string;
  requirements: string[];
  starters: string[];
  state: "open" | "working" | "answered" | "no" | "skipped" | "failed";
  answer: string;
  heard: string;
  noted: string;
  via: string;
}
export type Template = "klar" | "kante" | "seite" | "satz";
export type Font = "sans" | "plex" | "serif" | "";
export interface Style {
  template: Template;
  accent: string;
  palette: string[];
  font: Font;
  photo: boolean;
}
export interface Application {
  id: string;
  person: string;
  status: Status;
  sent: string;
  job: { title: string; company: string; client: string; recipient: string; location: string; essence: string; papers: string; requirements: Requirement[] };
  job_text: string;
  url: string;
  lang: "de" | "en";
  match: { summary: string; verdicts: Verdict[]; questions: Question[] };
  style: Style;
  swatches: string[];
  attachments: string[];
  task: string;
  problem: string;
  has: Record<DocName, boolean>;
  unbacked: string[];
  undo: Record<DocName, number>;
  sent_files: StoredFile[];
}

export interface Box {
  id: string;
  page: number;
  x: number;
  y: number;
  w: number;
  h: number;
}
export interface PaperLine {
  text: string;
  by: "ai" | "user";
  fixed?: boolean;
  block?: boolean; // several lines that belong together: the address
  facts: { id: string; text: string; quotes: { source: string; kind: string; via: string; quote: string }[] }[];
}
export interface Setting {
  key: string;
  pages: number;
  boxes: Box[];
}
export interface Paper extends Setting {
  lines: Record<string, PaperLine>;
  unused: { station: string; title: string; organisation: string; facts: { id: string; text: string }[] }[];
}
export interface Report {
  readable: boolean;
  problems: string[];
  entries: { title: string; place: string; dates: string; whole: boolean }[];
  terms: { word: string; state: "found" | "could" | "met" | "lacking" }[];
  other_language: boolean;
  own: number;
}

export interface TaskView {
  id: string;
  state: "running" | "done" | "failed";
  step: string;
  error: string;
  detail: string;
  live: {
    ad?: string;
    files?: string[];
    unreadable?: { name: string; code: string }[];
    stations?: { title: string; organisation: string; facts: number }[];
    name?: string;
    added?: { stations: number; facts: number };
    title?: string;
    company?: string;
    requirements?: string[];
    draft?: number;
    reply?: string;
    changed?: number;
    missed?: boolean;
  };
}

/** What went wrong with the page of the ad, not with the model: its text put in by hand helps. */
export const PAGE_PROBLEMS = ["blocked", "gone", "no_text", "bad_url"];

/** "jobs.example.org" instead of an address that is longer than any card. */
export function siteOf(url: string): string {
  try {
    return new URL(url.includes("://") ? url : `https://${url}`).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

/** The address of an ad as a link. Anything but a web page is none, wherever it came from. */
export function adLink(url: string): string {
  try {
    const { protocol, href } = new URL(url.includes("://") ? url : `https://${url}`);
    return protocol === "https:" || protocol === "http:" ? href : "";
  } catch {
    return "";
  }
}

/** An error with a code that `errors` in the word list can explain. */
export class Problem extends Error {
  constructor(
    readonly code: string,
    readonly detail = "",
  ) {
    super(code);
  }
}

async function answered(method: string, path: string, body?: unknown): Promise<Response> {
  const form = body instanceof FormData;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      body: form ? body : body === undefined ? undefined : JSON.stringify(body),
      headers: form || body === undefined ? undefined : { "Content-Type": "application/json" },
    });
  } catch {
    throw new Problem("offline");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    if (response.status === 401 && data.error === "sign_in") window.location.reload();
    throw new Problem(data.error ?? "internal", data.detail ?? "");
  }
  return response;
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const response = await answered(method, path, body);
  return (await response.json().catch(() => ({}))) as T;
}

export const api = {
  get: <T>(path: string) => call<T>("GET", path),
  post: <T>(path: string, body?: unknown) => call<T>("POST", path, body ?? {}),
  put: <T>(path: string, body: unknown) => call<T>("PUT", path, body),
  patch: <T>(path: string, body: unknown) => call<T>("PATCH", path, body),
  delete: <T>(path: string) => call<T>("DELETE", path),
};

export function upload(files: Iterable<File>, field = "file"): FormData {
  const form = new FormData();
  for (const file of files) form.append(field, file);
  return form;
}

/** Follow a task until it ends. Calls back for every step; returns a function that stops listening. */
export function follow(taskId: string, onChange: (view: TaskView) => void): () => void {
  const source = new EventSource(`/api/tasks/${taskId}`);
  source.onmessage = (event) => {
    const view = JSON.parse(event.data) as TaskView;
    if (view.state !== "running") source.close();
    onChange(view);
  };
  source.onerror = () => {
    if (source.readyState !== EventSource.CLOSED) return;
    // The server no longer knows the task, for example after a restart.
    onChange({ id: taskId, state: "failed", step: "", error: "internal", detail: "", live: {} });
  };
  return () => source.close();
}
