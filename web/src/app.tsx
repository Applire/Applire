// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, Redirect, Route, Switch, useLocation } from "wouter";
import { api, type PersonCard, Problem, type State } from "./api";
import { browserLocale, Language, type Locale, useWords, words } from "./i18n";
import { ApplicationPage } from "./pages/Application";
import { Feedback } from "./pages/Feedback";
import { Home } from "./pages/Home";
import { Login } from "./pages/Login";
import { Face, People } from "./pages/People";
import { ProfilePage } from "./pages/Profile";
import { SettingsPage, Setup } from "./pages/Settings";
import { Menu, type Shared, SharedContext, useExplain, useShared } from "./ui";
import { Dots, Logo } from "./ui/icons";

type Toast = { text: string; action?: { label: string; run: () => void }; link?: { label: string; href: string } } | null;

export function App() {
  const [state, setState] = useState<State | null>(null);
  const [failed, setFailed] = useState("");
  const [closed, setClosed] = useState(false);
  const locale: Locale = state?.ui || browserLocale();

  const refresh = useCallback(async () => {
    try {
      const fresh = await api.get<State>("/state");
      if (!fresh.ui && fresh.inside) {
        fresh.ui = browserLocale();
        await api.put("/settings", { ui: fresh.ui });
      }
      setState(fresh);
      setFailed("");
    } catch (error) {
      setFailed(error instanceof Problem ? error.code : "internal");
    }
  }, []);
  useEffect(() => void refresh(), [refresh]);
  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const t = words[locale];
  if (closed) {
    return (
      <main className="page narrow" role="status">
        <p>{t.app.closed}</p>
      </main>
    );
  }
  if (failed) {
    return (
      <main className="page narrow stack">
        <p>{t.errors[failed] ?? t.errors.internal}</p>
        <div>
          <button type="button" className="button" onClick={refresh}>
            {t.app.again}
          </button>
        </div>
      </main>
    );
  }
  if (!state) return null;
  return (
    <Language value={locale}>{state.inside ? <Inside state={state} refresh={refresh} onQuit={() => setClosed(true)} /> : <Login />}</Language>
  );
}

function Inside({ state, refresh, onQuit }: { state: State; refresh: () => Promise<void>; onQuit: () => void }) {
  const [toast, setToast] = useState<Toast>(null);
  const [writing, setWriting] = useState(false);
  const timer = useRef(0);
  const explain = useExplain();

  const fade = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(null), 7000);
  }, []);
  const say = useCallback<Shared["say"]>((text, action, link) => {
    setToast({ text, action, link });
    fade();
  }, [fade]);
  /** Somebody follows the link to another tab. The question is still there when they come back. */
  const hold = () => {
    window.clearTimeout(timer.current);
    const events = ["focus", "pointerdown"];
    const back = () => {
      for (const name of events) window.removeEventListener(name, back);
      fade();
    };
    for (const name of events) window.addEventListener(name, back);
  };
  const attempt = useCallback(
    async <T,>(work: () => Promise<T>) => {
      try {
        return await work();
      } catch (error) {
        say(explain(error));
        return undefined;
      }
    },
    [say, explain],
  );
  const quit = useCallback(() => void attempt(() => api.post("/quit").then(onQuit)), [attempt, onQuit]);
  const feedback = useCallback(() => setWriting(true), []);
  const shared = useMemo(() => ({ state, refresh, say, attempt, quit, feedback }), [state, refresh, say, attempt, quit, feedback]);

  return (
    <SharedContext value={shared}>
      <Pages />
      {writing && <Feedback onClose={() => setWriting(false)} />}
      {toast && (
        <div className={`toast deep-ink ${document.querySelector(".dock") ? "high" : ""}`} role="status">
          <span>{toast.text}</span>
          {toast.link && (
            <a href={toast.link.href} target="_blank" rel="noreferrer" onClick={hold}>
              {toast.link.label}
            </a>
          )}
          {toast.action && (
            <button
              type="button"
              onClick={() => {
                toast.action?.run();
                setToast(null);
              }}
            >
              {toast.action.label}
            </button>
          )}
        </div>
      )}
    </SharedContext>
  );
}

const LAST = "applire.person";

/** The person whose applications are shown: from the address, else the one from last time. */
function usePerson(id?: string): PersonCard | undefined {
  const { people } = useShared().state;
  const wanted = id ?? localStorage.getItem(LAST);
  const filled = people.filter((p) => !p.empty);
  const person = id ? people.find((p) => p.id === id) : (filled.find((p) => p.id === wanted) ?? filled[0]);
  useEffect(() => {
    if (person && !person.empty) localStorage.setItem(LAST, person.id);
  }, [person]);
  return person;
}

function Pages() {
  const { state } = useShared();
  const [path] = useLocation();
  const person = usePerson(path.match(/^\/p\/([^/]+)/)?.[1]);

  // An example can be looked at without a model. Everything else needs one.
  if (!state.configured && !state.people.length) return <Setup />;
  return (
    <>
      {!path.startsWith("/a/") && <Top person={person} />}
      <Switch>
        <Route path="/settings" component={SettingsPage} />
        <Route path="/new">
          <Home key="new" person={undefined} />
        </Route>
        <Route path="/p/:person/profile">{person ? <ProfilePage key={person.id} id={person.id} /> : <Redirect key="unknown" to="/" />}</Route>
        <Route path="/p/:person">{person ? <Home key={person.id} person={person} /> : <Redirect key="unknown" to="/" />}</Route>
        <Route path="/a/:id">{({ id }) => <ApplicationPage key={id} id={id} />}</Route>
        <Route>{person ? <Redirect key="known" to={`/p/${person.id}`} replace /> : <Home person={undefined} />}</Route>
      </Switch>
    </>
  );
}

function Top({ person }: { person?: PersonCard }) {
  const t = useWords();
  const known = person && !person.empty;
  return (
    <header className="top">
      <Link href={known ? `/p/${person.id}` : "/"} className="brand">
        <Logo />
        Applire
      </Link>
      <span className="grow" />
      {known && (
        <Link href={`/p/${person.id}/profile`} className="plain">
          {person.name || t.app.profile}
        </Link>
      )}
      <Menu label={t.app.menu} className="face-button" trigger={known ? <Face person={person} /> : <span className="icon-button"><Dots /></span>}>
        <People person={person} />
      </Menu>
    </header>
  );
}
