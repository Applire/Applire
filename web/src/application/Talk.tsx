// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useMemo, useRef, useState } from "react";
import { type Application, api, follow, PAGE_PROBLEMS, type Question, type TaskView } from "../api";
import { useWords } from "../i18n";
import { useShared } from "../ui";
import { Ad } from "./Ad";

interface Props {
  app: Application;
  task: TaskView | null;
  setApp: (app: Application) => void;
  reload: () => Promise<void>;
  onWrite: () => void;
}

/** The ad on the left fills with marker as the conversation on the right goes on. */
export function Talk({ app, task, setApp, reload, onWrite }: Props) {
  const t = useWords();
  const { attempt } = useShared();
  const [at, setAt] = useState("");
  // Kept in the tab, so that loading the page again does not cost a long answer.
  const draftOf = (question: string) => `applire.draft.${app.id}.${question}`;
  const listening = useRef(new Map<string, () => void>());
  const preparing = Boolean(app.task) || task?.state === "running";
  const questions = app.match.questions;
  // Stay with the question on screen, even if a follow-up to an earlier answer comes in meanwhile.
  // What an agent has noted only needs a nod, so it comes first.
  const open = questions.filter((q) => q.state === "open" || q.state === "failed");
  const waiting = [...open.filter((q) => q.noted), ...open.filter((q) => !q.noted)];
  const current = questions.find((q) => q.id === at) ?? waiting[0];
  const past = questions.filter((q) => q !== current && q.state !== "open").reverse();
  useEffect(() => setAt(current?.id ?? ""), [current?.id]);
  const ready = app.match.verdicts.length > 0;

  useEffect(() => {
    const open = listening.current;
    return () => {
      for (const stop of open.values()) stop();
    };
  }, []);

  const answer = (question: Question, text: string, way: "say" | "no" | "skip") =>
    attempt(async () => {
      const result = await api.post<{ task: string; application: Application }>(`/applications/${app.id}/answer`, {
        question: question.id,
        text,
        way,
      });
      sessionStorage.removeItem(draftOf(question.id));
      setAt("");
      setApp(result.application);
      if (result.task) {
        const stop = follow(result.task, (view) => {
          if (view.state === "running") return;
          listening.current.delete(result.task);
          void reload();
        });
        listening.current.set(result.task, stop);
      }
    });

  return (
    <main className="talk">
      <Ad app={task?.live.ad ? { ...app, job_text: task.live.ad } : app} asked={current?.requirements ?? []} onAsk={setAt} />
      <div className="side">
        {preparing && !ready ? (
          <Preparing task={task} />
        ) : ready ? (
          <>
            {current ? (
              <Ask
                key={current.id + current.noted}
                question={current}
                draft={sessionStorage.getItem(draftOf(current.id)) || current.noted || current.answer}
                onDraft={(text) => sessionStorage.setItem(draftOf(current.id), text)}
                onAnswer={answer}
              />
            ) : (
              <div className="question">
                <h2>{t.job.done}</h2>
                <div>
                  <button type="button" className="button big" disabled={preparing} onClick={onWrite}>
                    {app.has.cv ? t.docs.rewrite : t.job.write}
                  </button>
                </div>
              </div>
            )}
            {current && (
              <p className="soft">
                {t.job.left(waiting.filter((q) => q !== current).length)}{" "}
                <button type="button" className="link" disabled={preparing} onClick={onWrite}>
                  {t.job.enough}
                </button>
              </p>
            )}
            {app.match.summary && past.length === 0 && <p className="soft">{app.match.summary}</p>}
            {past.length > 0 && <Past questions={past} onAgain={setAt} />}
            {app.job.papers && <p className="soft">{app.job.papers}</p>}
          </>
        ) : (
          <Failed app={app} setApp={setApp} />
        )}
      </div>
    </main>
  );
}

function Preparing({ task }: { task: TaskView | null }) {
  const t = useWords();
  const found = task?.live.requirements ?? [];
  return (
    <div className="question">
      <h2 className="working" role="status">
        {t.job.steps[task?.step ?? ""] ?? t.home.reading}
      </h2>
      {found.length === 0 && <p className="soft">{t.job.wait}</p>}
      {found.length > 0 && (
        <ul className="chips">
          {found.map((label) => (
            <li key={label} className="mark fresh">
              {label}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Reading the ad did not work out: say so where the text can be put in by hand. */
function Failed({ app, setApp }: { app: Application; setApp: (app: Application) => void }) {
  const t = useWords();
  const { attempt } = useShared();
  const [text, setText] = useState(app.job_text || (["gone", "bad_url"].includes(app.problem) ? app.url : "")); // a typo can be put right
  const reason = t.errors[app.problem];
  const page = PAGE_PROBLEMS.includes(app.problem);
  return (
    <form
      className="question"
      onSubmit={(event) => {
        event.preventDefault();
        void attempt(async () => {
          const { task } = await api.post<{ task: string }>(`/applications/${app.id}/prepare`, { text });
          setApp({ ...app, problem: "", task });
        });
      }}
    >
      {reason && !page && <p>{reason}</p>}
      {!app.job.title && (
        <label className="field">
          <span>{page ? reason : t.errors.no_ad}</span>
          <textarea className="input" style={{ minHeight: "14rem" }} value={text} onChange={(e) => setText(e.target.value)} />
        </label>
      )}
      <div>
        <button type="submit" className="button" disabled={!text.trim() && !app.url}>
          {page && text.trim() ? t.home.go : t.app.again}
        </button>
      </div>
    </form>
  );
}

function Past({ questions, onAgain }: { questions: Question[]; onAgain: (id: string) => void }) {
  const t = useWords();
  return (
    <ul className="heard">
      {questions.map((q) => {
        const title = q.kind === "motivation" ? q.text || t.job.motivation : q.kind === "terms" ? t.job.terms : q.text;
        const line = {
          working: t.job.listening,
          skipped: t.job.skipped,
          failed: t.job.failed,
          answered: q.heard || q.answer,
          no: q.heard || t.job.no,
          open: "",
        }[q.state];
        return (
          <li key={q.id}>
            <button type="button" onClick={() => onAgain(q.id)} title={title}>
              <i className={`tick ${q.state === "working" ? "busy" : q.state}`} />
              <span className={q.state === "answered" || q.state === "no" ? "" : "soft"}>{line}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function Ask({ question, draft, onDraft, onAnswer }: {
  question: Question;
  draft: string;
  onDraft: (text: string) => void;
  onAnswer: (question: Question, text: string, way: "say" | "no" | "skip") => void;
}) {
  const t = useWords();
  const [text, setText] = useState(draft);
  const [picked, setPicked] = useState<string[]>([]);
  const input = useRef<HTMLTextAreaElement>(null);
  const personal = question.kind === "motivation" || question.kind === "terms";
  const [title, hint] = useMemo(() => {
    if (question.kind === "motivation") return [question.text || t.job.motivation, t.job.motivationHint];
    if (question.kind === "terms") return [t.job.terms, t.job.termsHint];
    return [question.text, t.job.answerHint];
  }, [question, t]);

  // biome-ignore lint: only typing makes a new draft
  useEffect(() => {
    onDraft(text);
  }, [text]);
  useEffect(() => {
    if (window.matchMedia("(hover: hover)").matches) input.current?.focus({ preventScroll: true });
  }, []);

  const starter = (words: string) => {
    if (question.kind === "motivation") {
      setPicked((p) => (p.includes(words) ? p.filter((w) => w !== words) : [...p, words]));
      return;
    }
    setText((old) => (old.trim() ? `${old.trimEnd()} ${words} ` : `${words}: `));
    input.current?.focus();
  };
  const full = [picked.join(". "), text.trim()].filter(Boolean).join(". ");

  return (
    <form
      className="question"
      onSubmit={(event) => {
        event.preventDefault();
        if (full) onAnswer(question, full, "say");
      }}
    >
      <h2 className={title.length > 110 ? "long" : ""}>{title}</h2>
      {question.noted && <p>{t.job.noted(question.via)}</p>}
      {question.starters.length > 0 && !question.noted && (
        <div className="chips">
          {question.starters.map((words) => (
            <button
              key={words}
              type="button"
              className="chip"
              aria-pressed={question.kind === "motivation" ? picked.includes(words) : undefined}
              onClick={() => starter(words)}
            >
              {words}
            </button>
          ))}
        </div>
      )}
      <textarea
        ref={input}
        className="writes"
        aria-label={title}
        placeholder={hint}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            if (full) onAnswer(question, full, "say");
          }
        }}
      />
      <div className="row wrap">
        <button type="submit" className="button" disabled={!full}>
          {question.noted && full === question.noted ? t.job.confirm : t.job.answer}
        </button>
        {!personal && (
          <button type="button" className="button quiet" onClick={() => onAnswer(question, "", "no")}>
            {t.job.no}
          </button>
        )}
        <button type="button" className="button bare" onClick={() => onAnswer(question, "", "skip")}>
          {t.job.skip}
        </button>
      </div>
    </form>
  );
}
