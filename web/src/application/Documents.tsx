// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useRef, useState } from "react";
import { type Application, api, type DocName, type Paper, type TaskView } from "../api";
import { useWords } from "../i18n";
import { useShared } from "../ui";
import { Dock, type Tray } from "./Dock";
import { Pages } from "./Pages";
import { Thanks } from "./Thanks";
import { Check, Look } from "./Trays";

interface Props {
  app: Application;
  task: TaskView | null;
  setApp: (app: Application) => void;
  onWrite: (only?: DocName) => void;
  reply: string;
  setReply: (reply: string) => void;
}

/** One document in front, the other one next to it, and a bar for everything that is not a line of text. */
export function Documents({ app, task, setApp, onWrite, reply, setReply }: Props) {
  const t = useWords();
  const { attempt, state, refresh } = useShared();
  const [doc, setDoc] = useState<DocName>("cv");
  const [tray, setTray] = useState<Tray>("");
  const busy = task?.state === "running";
  const step = busy ? task.step : "";
  const draft = step === "cv" ? (task?.live.draft ?? 0) : 0;
  const other: DocName = doc === "cv" ? "letter" : "cv";
  const front = usePaper(app, doc, step, doc === "cv" ? draft : 0);
  const back = usePaper(app, other, step, other === "cv" ? draft : 0);

  useEffect(() => {
    if (step === "cv") window.scrollTo({ top: 0, behavior: "smooth" });
  }, [step]);

  // The stamp comes down where it can be seen, and only when it is new.
  const status = useRef(app.status);
  const [stamped, setStamped] = useState(false);
  const [thanks, setThanks] = useState(false);
  const example = state.people.some((p) => p.id === app.person && p.example);
  useEffect(() => {
    if (status.current === app.status) return;
    status.current = app.status;
    setStamped(app.status !== "draft");
    if (app.status !== "draft") window.scrollTo({ top: 0, behavior: "smooth" });
    if (app.status !== "sent" || state.asked || example) return;
    setTray("");
    setThanks(true);
    void api.put("/settings", { asked: true }).then(refresh, () => {});
  }, [app.status, state.asked, example, refresh]);

  const act = (work: () => Promise<Application>) =>
    attempt(async () => {
      setReply("");
      setApp(await work());
    });
  const revise = (request: string, line = "") =>
    attempt(async () => {
      const { task } = await api.post<{ task: string }>(`/applications/${app.id}/${doc}/revise`, { request, line });
      setApp({ ...app, task });
    });

  return (
    <>
      <main className="docs">
        {front.paper ? (
          <Pages app={app} doc={doc} paper={front.paper} changed={front.changed} stamped={stamped} locked={busy} act={act} revise={revise} />
        ) : (
          <div className="papers">
            <div className="paper" />
          </div>
        )}
        <aside className={`beside ${tray && !busy ? "" : "idle"}`}>
          {thanks && !tray && <Thanks onClose={() => setThanks(false)} />}
          {busy && (
            <div className="stack">
              <h2 className="working" role="status">
                {t.job.steps[step] ?? ""}
              </h2>
              {step !== "revise" && <p className="soft">{t.job.wait}</p>}
            </div>
          )}
          {!busy && tray === "look" && <Look app={app} act={act} onWrite={onWrite} onClose={() => setTray("")} />}
          {!busy && tray === "check" && <Check app={app} paper={doc === "cv" ? front.paper : back.paper} act={act} onClose={() => setTray("")} />}
          {(busy || !tray) && (
            <button type="button" className="other" onClick={() => setDoc(other)}>
              <span className="leaf">{back.paper && <img src={`/api/paper/${back.paper.key}/1.svg`} alt="" />}</span>
              {t.docs[other]}
            </button>
          )}
        </aside>
      </main>
      <Dock app={app} doc={doc} busy={busy} tray={tray} setTray={setTray} act={act} revise={revise} reply={reply} onRead={() => setReply("")} />
    </>
  );
}

/** A document as it is set right now, and which of its lines just changed. */
function usePaper(app: Application, doc: DocName, step: string, draft: number) {
  const [paper, setPaper] = useState<Paper | null>(null);
  const [changed, setChanged] = useState<Set<string>>(new Set());
  const before = useRef<Paper | null>(null);
  const exists = app.has[doc] || draft > 0;
  // Everything that can change how the document looks. A new value means: load it again.
  const version = JSON.stringify([app.style, app.undo[doc], app.job.recipient, app.lang, app.attachments.length, app.status, step, draft]);

  const load = useCallback(async () => {
    if (!exists) return setPaper(null);
    const next = await api.get<Paper>(`/applications/${app.id}/${doc}/paper`).catch(() => null);
    if (!next) return;
    const ids = Object.keys(next.lines);
    const fresh = ids.filter((id) => before.current?.lines[id]?.text !== next.lines[id].text);
    // Lines light up so that nobody has to hunt for a change. A whole new document is no such change.
    setChanged(new Set(before.current && !draft && fresh.length < ids.length / 2 ? fresh : []));
    before.current = next;
    setPaper(next);
  }, [app.id, doc, exists, draft]);
  // biome-ignore lint: `version` is the reason to load, not an input
  useEffect(() => void load(), [load, version]);
  return { paper, changed };
}
