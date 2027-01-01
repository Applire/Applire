// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import { adLink, type Application, api, type DocName } from "../api";
import { useWords } from "../i18n";
import { copy, Menu, useShared } from "../ui";
import { Cross, Down, Send, Undo } from "../ui/icons";

export type Tray = "" | "look" | "check";

interface Props {
  app: Application;
  doc: DocName;
  busy: boolean;
  tray: Tray;
  setTray: (tray: Tray) => void;
  act: (work: () => Promise<Application>) => Promise<unknown>;
  revise: (request: string) => Promise<unknown>;
  reply: string;
  onRead: () => void;
}

export function Dock({ app, doc, busy, tray, setTray, act, revise, reply, onRead }: Props) {
  const t = useWords();
  const [request, setRequest] = useState("");
  const [asking, setAsking] = useState(false);
  const send = (text: string) => {
    if (!text.trim() || busy) return;
    void revise(text.trim());
    setRequest("");
    setAsking(false);
  };
  return (
    <div
      className="dock deep-ink"
      onFocus={(e) => setAsking(e.target instanceof HTMLInputElement || (asking && e.target.classList.contains("chip")))}
      onBlur={(e) => !e.currentTarget.contains(e.relatedTarget as Node | null) && setAsking(false)}
    >
      {reply && !busy && (
        <div className="reply" role="status">
          <p>{reply}</p>
          <button type="button" className="icon-button" aria-label={t.app.close} onClick={onRead}>
            <Cross />
          </button>
        </div>
      )}
      {asking && !request && (
        <div className="chips">
          {t.docs.ideas[doc].map((idea) => (
            <button key={idea} type="button" className="chip" onClick={() => send(idea)}>
              {idea}
            </button>
          ))}
        </div>
      )}
      <div className="bar">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            send(request);
          }}
        >
          <input className="input" aria-label={t.docs.ask} placeholder={t.docs.ask} value={request} disabled={busy} onChange={(e) => setRequest(e.target.value)} />
          {request.trim() && (
            <button type="submit" className="icon-button" aria-label={t.docs.send}>
              <Send />
            </button>
          )}
        </form>
        {app.undo[doc] > 0 && (
          <button
            type="button"
            className="icon-button"
            aria-label={t.docs.undo}
            title={t.docs.undo}
            disabled={busy}
            onClick={() => act(() => api.post(`/applications/${app.id}/${doc}/undo`))}
          >
            <Undo />
          </button>
        )}
        {(["look", "check"] as const).map((name) => (
          <button key={name} type="button" className="button bare" aria-expanded={tray === name} disabled={busy} onClick={() => setTray(tray === name ? "" : name)}>
            {t.docs[name]}
            {name === "check" && app.unbacked.length > 0 && <span className="count">{app.unbacked.length}</span>}
          </button>
        ))}
        <Download app={app} disabled={busy || !app.has.cv} act={act} />
      </div>
    </div>
  );
}

/** Portals want each document on its own, a mail wants one file. So the button asks, every time. */
function Download({ app, disabled, act }: { app: Application; disabled: boolean; act: Props["act"] }) {
  const t = useWords();
  const { say, attempt } = useShared();
  const base = `/api/applications/${app.id}/download`;
  const sent = () => act(() => api.patch(`/applications/${app.id}`, { status: "sent" }));
  const offer = () => {
    const ad = adLink(app.url);
    if (app.status === "draft") say(t.docs.sentYet, { label: t.docs.sent, run: () => void sent() }, ad ? { label: t.job.openAd, href: ad } : undefined);
  };
  if (disabled) {
    return (
      <button type="button" className="button" disabled>
        {t.docs.download}
      </button>
    );
  }
  const docs = (["cv", "letter"] as const).filter((doc) => app.has[doc]);
  const link = (what: DocName | "bundle", ending: "pdf" | "docx", text: string) => (
    <a key={what + ending} href={`${base}/${what}.${ending}`} onClick={offer}>
      {text}
    </a>
  );
  return (
    <Menu
      label={t.docs.download}
      className="button"
      trigger={
        <>
          {t.docs.download}
          <Down />
        </>
      }
      up
    >
      {docs.map((doc) => link(doc, "pdf", `${t.docs[doc]}, ${t.docs.pdf}`))}
      {(app.has.letter || app.attachments.length > 0) && link("bundle", "pdf", t.docs.bundle)}
      <hr />
      {docs.map((doc) => link(doc, "docx", `${t.docs[doc]}, ${t.docs.word}`))}
      {app.has.letter && (
        <button
          type="button"
          onClick={() =>
            attempt(async () => {
              const text = await (await fetch(`${base}/letter.txt`)).text();
              await copy(text);
              say(t.docs.copied);
            })
          }
        >
          {`${t.docs.letter}, ${t.docs.copy}`}
        </button>
      )}
      {app.status === "draft" && (
        <>
          <hr />
          <button type="button" onClick={sent}>
            {t.docs.markSent}
          </button>
        </>
      )}
    </Menu>
  );
}
