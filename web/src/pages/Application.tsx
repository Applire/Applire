// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { type CSSProperties, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "wouter";
import { type Application, api, type Status, siteOf } from "../api";
import { Documents } from "../application/Documents";
import { Talk } from "../application/Talk";
import { useWords } from "../i18n";
import { Confirm, Lost, Menu, useData, useShared, useTask } from "../ui";
import { Dots, Logo } from "../ui/icons";
import { People } from "./People";

const STATUS: Status[] = ["draft", "sent", "talk", "offer", "closed"];

export function ApplicationPage({ id }: { id: string }) {
  const t = useWords();
  const { attempt, say, refresh, state } = useShared();
  const [, go] = useLocation();
  const { data: app, setData, reload, error } = useData<Application>(`/applications/${id}`);
  const [tab, setTab] = useState<"talk" | "docs" | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [reply, setReply] = useState("");
  const asked = useRef(false);

  const task = useTask(app?.task ?? "", (end) => {
    void reload();
    if (end.state === "failed") say(t.errors[end.error] ?? t.errors.internal);
    else if (end.live.reply) setReply(end.live.missed ? `${end.live.reply} ${t.docs.missed}` : end.live.reply);
  });
  const writing = Boolean(task && task.state === "running" && ["listen", "cv", "letter"].includes(task.step));
  const written = Boolean(app?.has.cv || app?.has.letter);

  useEffect(() => {
    if (writing) setTab("docs");
  }, [writing]);
  useEffect(() => {
    if (app && localStorage.getItem("applire.person") !== app.person) {
      localStorage.setItem("applire.person", app.person);
      void refresh();
    }
  }, [app, refresh]);

  if (!app) return error ? <Lost error={error} reload={reload} /> : null;

  const shown = tab ?? (written ? "docs" : "talk");
  const write = async (only?: "cv" | "letter") => {
    if (asked.current) return; // the second click of a double click
    asked.current = true;
    await attempt(async () => {
      const { task } = await api.post<{ task: string }>(`/applications/${id}/write${only ? `?only=${only}` : ""}`);
      setData({ ...app, task });
      setTab("docs");
    });
    asked.current = false;
  };

  return (
    <div style={{ "--accent": app.style.accent } as CSSProperties}>
      <header className="job-top">
        <Link href={`/p/${app.person}`} className="home" aria-label={t.job.home} title={t.job.home}>
          <Logo />
        </Link>
        <div className="grow" style={{ flexBasis: "18rem" }}>
          <h1>{app.job.title || task?.live.title || (app.task ? t.home.reading : t.home.unread)}</h1>
          <p className="soft">{[app.job.client ? t.job.via(app.job.company) : app.job.company || task?.live.company || siteOf(app.url), app.job.location].filter(Boolean).join(", ")}</p>
        </div>
        <nav>
          <div className="row" role="tablist" style={{ gap: "1.6rem" }}>
            <button type="button" className="view" role="tab" aria-selected={shown === "talk"} onClick={() => setTab("talk")}>
              {t.job.talk}
            </button>
            <button type="button" className="view" role="tab" aria-selected={shown === "docs"} disabled={!written && !writing} onClick={() => setTab("docs")}>
              {t.job.documents}
            </button>
          </div>
          <Menu label={t.app.menu} trigger={<Dots />}>
            {written &&
              STATUS.filter((s) => s !== app.status).map((status) => (
                <button key={status} type="button" onClick={() => attempt(() => api.patch<Application>(`/applications/${id}`, { status })).then((next) => next && setData(next))}>
                  {t.home.status[status]}
                </button>
              ))}
            {written && <hr />}
            {app.url && (
              <a href={app.url.includes("://") ? app.url : `https://${app.url}`} target="_blank" rel="noreferrer">
                {t.job.openAd}
              </a>
            )}
            <button type="button" className="danger" onClick={() => setDeleting(true)}>
              {t.job.delete}
            </button>
            <hr />
            <People person={state.people.find((p) => p.id === app.person)} />
          </Menu>
        </nav>
      </header>
      {shown === "talk" ? (
        <Talk app={app} task={task} setApp={setData} reload={reload} onWrite={() => write()} />
      ) : (
        <Documents app={app} task={task} setApp={setData} onWrite={write} reply={reply} setReply={setReply} />
      )}
      {deleting && (
        <Confirm
          text={t.job.deleteSure}
          action={t.job.delete}
          onClose={() => setDeleting(false)}
          onYes={() => attempt(() => api.delete(`/applications/${id}`)).then(() => go(`/p/${app.person}`))}
        />
      )}
    </div>
  );
}
