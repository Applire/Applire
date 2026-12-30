// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { type CSSProperties, useEffect, useRef, useState } from "react";
import { Link, useLocation, useSearch } from "wouter";
import { type Application, api, type Card, PAGE_PROBLEMS, type Person, type PersonCard, siteOf, type TaskView, upload } from "../api";
import { useLocale, useWords } from "../i18n";
import { AD_FILES, CV_FILES, FilePick, Lost, useData, useDrop, useExplain, useShared, useTask } from "../ui";
import { Stamp } from "../ui/Stamp";
import { DemoButton, NewVersion } from "./Settings";

export function Home({ person }: { person?: PersonCard }) {
  // The task is in the address as well: reading may be over before the list of people is loaded.
  const task = new URLSearchParams(useSearch()).get("task") || person?.task;
  if (person && task) return <Importing person={person} task={task} />;
  return person && !person.empty ? <Desk person={person} /> : <Welcome person={person} />;
}

// --- Without a profile: one thing to do --------------------------------------------------------

function Welcome({ person }: { person?: PersonCard }) {
  const t = useWords();
  const { state, refresh, attempt } = useShared();
  const [, go] = useLocation();

  const take = (files: File[]) =>
    attempt(async () => {
      // A first file that could not be read leaves an empty profile behind. Use that one.
      const id = person?.id ?? state.people.find((p) => p.empty && !p.task)?.id ?? (await api.post<Person>("/people", {})).id;
      const { task } = await api.post<{ task: string }>(`/people/${id}/files`, upload(files, "files"));
      await refresh();
      go(`/p/${id}?task=${task}`);
    });
  const drop = useDrop(take);

  return (
    <main className={`hello ${drop.over ? "over" : ""}`} {...drop.handlers}>
      <div>
        <h1>{t.welcome.title}</h1>
        <p className="lead">{t.welcome.lead}</p>
        <div className="row wrap" style={{ gap: "1rem 1.6rem" }}>
          <FilePick accept={CV_FILES} multiple onPick={take} className="button big">
            {t.welcome.choose}
          </FilePick>
          {state.people.every((p) => p.empty) && (
            <DemoButton
              onOpen={async () => {
                const demo = await attempt(() => api.post<{ application: string }>("/demo"));
                await refresh();
                if (demo) go(`/a/${demo.application}`);
              }}
            />
          )}
        </div>
        <p className="soft">{t.welcome.kinds}</p>
      </div>
      <Pile />
    </main>
  );
}

/** Two old CVs, and the one that comes out of them. It fans out when files are held over the page. */
function Pile() {
  const text = (widths: number[]) => widths.map((w, i) => <i key={i} style={{ width: `${w}%` }} />);
  const marked = (width: number) => <i className="y" style={{ width: `${width}%` }} />;
  return (
    <div className="pile" aria-hidden="true">
      <div>
        <b />
        {text([88, 80, 91, 64, 86, 90, 72, 84, 58])}
      </div>
      <div>
        <b />
        {text([82, 90, 76, 88, 60, 85, 92, 70, 80])}
      </div>
      <div>
        <b />
        {text([78])}
        {marked(92)}
        {text([84, 90])}
        {marked(70)}
        {text([88, 60])}
        {marked(82)}
        {text([76, 86])}
        {marked(58)}
        {text([90, 68])}
      </div>
    </div>
  );
}

function Importing({ person, task }: { person: PersonCard; task: string }) {
  const t = useWords();
  const { refresh } = useShared();
  const [, go] = useLocation();
  const [failure, setFailure] = useState<TaskView | null>(null);
  const view = useTask(task, async (end) => {
    if (end.state === "failed") {
      setFailure(end);
      return;
    }
    await refresh();
    const added = end.live.added ?? { stations: 0, facts: 0 };
    const skipped = (end.live.unreadable ?? []).map((f) => `&skipped=${encodeURIComponent(f.name)}`).join("");
    go(`/p/${person.id}/profile?new=${added.stations}-${added.facts}${skipped}`, { replace: true });
  });
  const live = view?.live ?? {};

  if (failure) {
    return (
      <main className="page narrow stack">
        <p className="problem">{t.errors[failure.error] ?? t.errors.internal}</p>
        {failure.detail && <p className="soft small">{failure.detail}</p>}
        <div>
          <button type="button" className="button" onClick={() => refresh().then(() => go(`/p/${person.id}`, { replace: true }))}>
            {t.app.again}
          </button>
        </div>
      </main>
    );
  }
  return (
    <main className="page narrow stack" style={{ gap: "2rem" }}>
      <h1 className="calm">{live.name || t.importing.read}</h1>
      <p className="working" role="status">
        {view?.step === "understand" ? t.importing.understand : t.importing.read}
      </p>
      {live.unreadable?.length ? (
        <p className="small soft">{`${t.importing.skipped} ${live.unreadable.map((f) => f.name).join(", ")}`}</p>
      ) : null}
      {live.stations?.length ? (
        <ol className="sheet paper-ink found">
          {live.stations.map((s, i) => (
            <li key={`${i}-${s.title}`}>
              <span>
                <strong>{s.title}</strong>
                {s.organisation && <span className="soft">{`, ${s.organisation}`}</span>}
              </span>
              {s.facts > 0 && <span className="soft small">{t.importing.facts(s.facts)}</span>}
            </li>
          ))}
        </ol>
      ) : (
        <p className="soft">{t.importing.waiting}</p>
      )}
    </main>
  );
}

// --- With a profile: which job? --------------------------------------------------------------------

function Desk({ person }: { person: PersonCard }) {
  const t = useWords();
  const { attempt, state } = useShared();
  const [, go] = useLocation();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const { data: cards, error: lost, reload } = useData<Card[]>(`/people/${person.id}/applications`);
  const { data: full } = useData<Person>(`/people/${person.id}`);
  const explain = useExplain();
  const [error, setError] = useState("");

  useEffect(() => {
    if (window.matchMedia("(hover: hover)").matches) input.current?.focus();
  }, []);

  const start = async (form: FormData) => {
    if (!state.configured) {
      go("/settings");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const app = await api.post<Application>(`/people/${person.id}/applications`, form);
      go(`/a/${app.id}`);
    } catch (problem) {
      setError(explain(problem));
      setBusy(false);
    }
  };
  const submit = () => {
    const form = new FormData();
    form.append("text", text);
    void start(form);
  };
  const file = (files: File[]) => void attempt(() => start(upload(files.slice(0, 1))));
  const drop = useDrop(file);
  const open = full?.profile.conflicts.length ?? 0;
  const suggested = full?.suggestions.length ?? 0;
  const active = cards?.filter((c) => c.status !== "closed") ?? [];
  const older = cards?.filter((c) => c.status === "closed") ?? [];

  // Something is being read: the card should not go on saying so when it is over.
  const reading = cards?.some((c) => c.task) ?? false;
  useEffect(() => {
    if (!reading) return;
    const timer = window.setInterval(() => void reload(), 3000);
    return () => window.clearInterval(timer);
  }, [reading, reload]);

  if (lost && !cards) return <Lost error={lost} reload={reload} />;
  return (
    <main className="page">
      <section className="ask-job">
        <h1>{t.home.title}</h1>
        <form
          className={`ad-input paper-ink ${drop.over ? "over" : ""}`}
          {...drop.handlers}
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <textarea
            ref={input}
            className="writes"
            aria-label={t.home.placeholder}
            placeholder={t.home.placeholder}
            value={text}
            readOnly={busy} // what is typed now would be lost with the next page
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey || /^\s*(https?:\/\/|www\.)\S+\s*$/.test(text))) {
                e.preventDefault();
                if (!busy) submit();
              }
            }}
          />
          <div className="row between wrap">
            <FilePick accept={AD_FILES} onPick={file} className="button bare">
              {t.home.file}
            </FilePick>
            <button type="submit" className="button" disabled={busy || !text.trim()}>
              {t.home.go}
            </button>
          </div>
        </form>
        {error && <p className="problem">{error}</p>}
        {suggested > 0 && (
          <p>
            <Link href={`/p/${person.id}/profile`}>{t.home.suggested(suggested)}</Link>
          </p>
        )}
        {open > 0 && (
          <p>
            <Link href={`/p/${person.id}/profile`}>{t.home.clarify(open)}</Link>
          </p>
        )}
        <NewVersion ask={active.length > 0} />
      </section>
      {active.length > 0 && <Cards cards={active} />}
      {older.length > 0 && (
        <section className="stack older" style={{ marginTop: "3.5rem", gap: "1.6rem" }}>
          <h2>{t.home.status.closed}</h2>
          <Cards cards={older} />
        </section>
      )}
    </main>
  );
}

function Cards({ cards }: { cards: Card[] }) {
  const t = useWords();
  const locale = useLocale();
  return (
    <ul className="cards">
      {cards.map((card) => (
        <li key={card.id}>
          <Link href={`/a/${card.id}`} className="card paper-ink" style={{ "--accent": card.accent } as CSSProperties} lang={locale}>
            <h3>{card.title || (card.stuck ? t.home.unread : t.home.reading)}</h3>
            <span className="soft">{card.company || siteOf(card.url)}</span>
            {card.status !== "draft" ? (
              <Stamp status={card.status} sent={card.sent} />
            ) : card.noted > 0 ? (
              <span className="state">
                <span className="mark">{t.home.noted(card.noted)}</span>
              </span>
            ) : card.stuck ? (
              <span className="state">
                <span className="mark">{PAGE_PROBLEMS.includes(card.problem) ? t.home.paste : t.app.again}</span>
              </span>
            ) : card.ready ? (
              <span className="state soft">{t.home.ready}</span>
            ) : card.questions > 0 ? (
              <span className="state">
                <span className="mark">{t.home.questions(card.questions)}</span>
              </span>
            ) : null}
          </Link>
        </li>
      ))}
    </ul>
  );
}
