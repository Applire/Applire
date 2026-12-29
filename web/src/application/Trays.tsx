// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { type CSSProperties, type ReactNode, useEffect, useState } from "react";
import { type Application, api, type Paper, type Person, type Report, type Template } from "../api";
import { useWords } from "../i18n";
import { useData, useShared } from "../ui";
import { Cross, Plus } from "../ui/icons";
import { TemplatePicture } from "./TemplatePicture";

/** A sheet of paper laid next to the document. */
function Tray({ title, onClose, children }: { title: string; onClose: () => void; children?: ReactNode }) {
  const t = useWords();
  useEffect(() => {
    const escape = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    document.addEventListener("keydown", escape);
    return () => document.removeEventListener("keydown", escape);
  }, [onClose]);
  return (
    <section className="tray paper-ink" aria-label={title}>
      <header className="row between">
        <h2>{title}</h2>
        <button type="button" className="icon-button" aria-label={t.app.close} onClick={onClose}>
          <Cross />
        </button>
      </header>
      {children}
    </section>
  );
}

type Act = (work: () => Promise<Application>) => Promise<unknown>;

// --- Look ---------------------------------------------------------------------------------------

const TEMPLATES: Template[] = ["klar", "kante", "seite", "satz"];
const HOME_FONT = { klar: "sans", kante: "plex", seite: "sans", satz: "serif" } as const;

export function Look({ app, act, onWrite, onClose }: { app: Application; act: Act; onWrite: () => void; onClose: () => void }) {
  const t = useWords();
  const { state } = useShared();
  const { data: person } = useData<Person>(`/people/${app.person}`);
  const patch = (body: object) => act(() => api.patch(`/applications/${app.id}`, body));
  const style = (values: object) => patch({ style: values });
  const [own, setOwn] = useState(app.style.accent);
  const hasPhoto = state.people.find((p) => p.id === app.person)?.has_photo;
  const font = app.style.font || HOME_FONT[app.style.template];

  useEffect(() => {
    if (own === app.style.accent) return;
    const timer = window.setTimeout(() => void style({ accent: own }), 250);
    return () => window.clearTimeout(timer);
    // biome-ignore lint: only a new colour should be sent
  }, [own]);

  return (
    <Tray title={t.docs.look} onClose={onClose}>
        <div className="templates">
          {TEMPLATES.map((name) => (
            <button key={name} type="button" className="template" aria-pressed={app.style.template === name} onClick={() => style({ template: name, font: "" })}>
              <TemplatePicture name={name} accent={app.style.accent} />
              {t.docs.templates[name]}
            </button>
          ))}
        </div>
        <div className="stack-s">
          <span className="small soft">{t.docs.colour(app.style.palette.length ? app.job.company : "")}</span>
          <div className="swatches">
            {app.swatches.map((colour) => (
              <button
                key={colour}
                type="button"
                className="swatch"
                aria-label={colour}
                aria-pressed={app.style.accent === colour}
                style={{ "--c": colour } as CSSProperties}
                onClick={() => {
                  setOwn(colour);
                  void style({ accent: colour });
                }}
              />
            ))}
            <label className="swatch own" title={t.docs.ownColour}>
              <span className="sr">{t.docs.ownColour}</span>
              <input type="color" value={own} onChange={(e) => setOwn(e.target.value)} />
            </label>
          </div>
        </div>
        <div className="stack-s">
          <span className="small soft">{t.docs.font}</span>
          <div className="row wrap" style={{ gap: "0.4rem" }}>
            {(["sans", "plex", "serif"] as const).map((name) => (
              <button key={name} type="button" className="chip" aria-pressed={font === name} onClick={() => style({ font: name })}>
                {t.docs.fonts[name]}
              </button>
            ))}
          </div>
        </div>
        {hasPhoto && (
          <label className="switch">
            {t.docs.photo}
            <input type="checkbox" checked={app.style.photo} onChange={(e) => style({ photo: e.target.checked })} />
          </label>
        )}
        {person?.attachments.map((file) => (
          <label key={file.id} className="switch">
            <span>
              {file.name} <span className="soft small">{t.docs.enclose}</span>
            </span>
            <input
              type="checkbox"
              checked={app.attachments.includes(file.id)}
              onChange={(e) => patch({ attachments: e.target.checked ? [...app.attachments, file.id] : app.attachments.filter((a) => a !== file.id) })}
            />
          </label>
        ))}
        <div className="row between">
          <span>{t.docs.language}</span>
          <div className="row" style={{ gap: "0.4rem" }}>
            {(["de", "en"] as const).map((language) => (
              <button
                key={language}
                type="button"
                className="chip"
                aria-pressed={app.lang === language}
                onClick={async () => {
                  if (language === app.lang) return;
                  await patch({ language });
                  onWrite();
                }}
              >
                {language === "de" ? "Deutsch" : "English"}
              </button>
            ))}
          </div>
        </div>
        <button type="button" className="button quiet small" onClick={() => onWrite()}>
          {t.docs.rewrite}
        </button>
      </Tray>
  );
}

// --- Check --------------------------------------------------------------------------------------

/** What a careful friend would look at before the envelope is closed. */
export function Check({ app, paper, act, onClose }: { app: Application; paper: Paper | null; act: Act; onClose: () => void }) {
  const t = useWords();
  const { data: report, reload } = useData<Report>(`/applications/${app.id}/report`);
  const version = JSON.stringify([app.undo, app.style]);
  // biome-ignore lint: `version` is the reason to load again
  useEffect(() => void reload(), [version, reload]);
  if (!report) return <Tray title={t.docs.check} onClose={onClose} />;
  const words = (state: Report["terms"][number]["state"]) => report.terms.filter((x) => x.state === state).map((x) => x.word);
  const unused = paper?.unused.filter((s) => s.facts.length) ?? [];
  return (
    <Tray title={t.docs.check} onClose={onClose}>
      <ul className="ticks">
        {app.unbacked.length > 0 ? (
          <li>
            <i className="tick bad" />
            <span>
              {t.docs.unbacked}
              {app.unbacked.map((text) => (
                <span key={text} className="excerpt soft small">
                  {text}
                </span>
              ))}
            </span>
          </li>
        ) : (
          <li>
            <i className="tick" />
            {t.docs.truth(report.own)}
          </li>
        )}
        {report.problems.map((problem) => {
          const absent = problem.startsWith("no_");
          return (
            <li key={problem}>
              <i className="tick bad" />
              <span>
                {absent ? t.docs.absent : t.docs.lost} {t.docs.unreadable[absent ? problem.slice(3) : problem] ?? problem}
              </span>
            </li>
          );
        })}
        <li>
          <i className={`tick ${report.readable ? "" : "bad"}`} />
          <span>
            {t.docs.readable}
            {report.entries.map((x) => (
              <span key={`${x.title}${x.dates}${x.place}`} className="soft small" style={{ display: "block", marginTop: "0.4rem", color: x.whole ? undefined : "var(--bad)" }}>
                {[x.title, x.place, x.dates].filter(Boolean).join(" | ")}
              </span>
            ))}
          </span>
        </li>
        <li>
          <i className={`tick ${words("found").length < report.terms.length ? "lack" : ""}`} />
          {t.docs.found(words("found").length, report.terms.length)}
          {report.other_language && ` ${t.docs.otherLanguage}`}
        </li>
      </ul>
      {app.job.papers && <p className="small">{app.job.papers}</p>}
      {(["could", "met", "lacking"] as const).map((state) => {
        const found = words(state);
        return found.length ? (
          <p key={state} className="small">
            {t.docs[state]} <span className="soft">{found.join(", ")}</span>
          </p>
        ) : null;
      })}
      {unused.length > 0 && (
        <div className="unused">
          <h3>{t.docs.unused}</h3>
          <ul style={{ marginTop: "0.6rem" }}>
            {unused.flatMap((s) =>
              s.facts.map((f) => (
                <li key={f.id}>
                  <span>
                    {f.text}
                    <span className="origin">{s.organisation || s.title}</span>
                  </span>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`${t.docs.use}: ${f.text}`}
                    title={t.docs.use}
                    onClick={() => act(() => api.post(`/applications/${app.id}/cv/add`, { station: s.station, fact: f.id }))}
                  >
                    <Plus />
                  </button>
                </li>
              )),
            )}
          </ul>
        </div>
      )}
      {app.sent_files.length > 0 && (
        <div className="stack-s">
          <h3>{t.docs.sentCopy}</h3>
          {app.sent_files.map((file) => (
            <a key={file.id} href={`/api/files/${file.id}`} className="small">
              {file.name}
            </a>
          ))}
        </div>
      )}
    </Tray>
  );
}
