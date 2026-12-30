// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useEffect, useState } from "react";
import { useLocation } from "wouter";
import { api, type State } from "../api";
import { type Locale, useLocale, useWords } from "../i18n";
import { useData, useExplain, useShared } from "../ui";
import { Logo } from "../ui/icons";

/** The very first screen: choose who writes, or look around first. */
export function Setup() {
  const t = useWords();
  const { state, refresh, attempt, quit } = useShared();
  const [, go] = useLocation();
  return (
    <main className="page narrow stack" style={{ gap: "1.6rem" }}>
      <span className="brand">
        <Logo />
        Applire
      </span>
      <div className="stack">
        <h1 className="calm">{t.setup.title}</h1>
        <p className="soft">{t.setup.lead}</p>
      </div>
      <ModelPicker onDone={refresh} />
      <DemoButton
        onOpen={async () => {
          const demo = await attempt(() => api.post<{ application: string }>("/demo"));
          await refresh();
          if (demo) go(`/a/${demo.application}`);
        }}
      />
      {state.app && (
        <footer className="small soft">
          <button type="button" className="link" onClick={quit}>
            {t.app.quit}
          </button>
        </footer>
      )}
    </main>
  );
}

export function DemoButton({ onOpen }: { onOpen: () => void }) {
  const t = useWords();
  return (
    <div>
      <button type="button" className="link" onClick={onOpen}>
        {t.setup.demo}
      </button>
    </div>
  );
}

/** One line: may Applire look for new versions, and if so, what did it find? In the settings it looks right now. */
export function NewVersion({ ask = false, now = false }: { ask?: boolean; now?: boolean }) {
  const t = useWords();
  const { state, refresh, attempt } = useShared();
  const { data, reload } = useData<{ newer: { version: string; url: string } | null }>(now ? "/update?now=true" : "/update");
  // biome-ignore lint: a new answer is the reason to look again
  useEffect(() => void reload(), [state.updates, reload]);
  if (state.updates === "") {
    if (!ask) return null;
    const answer = (updates: "on" | "off") => attempt(() => api.put("/settings", { updates })).then(refresh);
    return (
      <div className="row wrap small">
        <span className="soft">{t.settings.updates}?</span>
        <button type="button" className="link" onClick={() => answer("on")}>
          {t.settings.allow}
        </button>
        <button type="button" className="link" onClick={() => answer("off")}>
          {t.profile.decline}
        </button>
      </div>
    );
  }
  return data?.newer ? (
    <p>
      <a href={data.newer.url} target="_blank" rel="noreferrer">
        {t.settings.newer(data.newer.version)}
      </a>
    </p>
  ) : null;
}

export function SettingsPage() {
  const t = useWords();
  const locale = useLocale();
  const { state, refresh, attempt, say } = useShared();
  const updates = (updates: "on" | "early" | "off") => attempt(() => api.put("/settings", { updates })).then(refresh);
  const looks = state.updates === "on" || state.updates === "early";
  const language = (ui: Locale) => attempt(() => api.put("/settings", { ui })).then(refresh);
  return (
    <main className="page narrow stack" style={{ gap: "3rem" }}>
      <h1 className="calm">{t.settings.title}</h1>
      <section className="stack">
        <h2>{t.settings.ai}</h2>
        {state.fixed ? (
          <p className="soft">{t.setup.fixed}</p>
        ) : (
          <ModelPicker onDone={() => refresh().then(() => say(t.setup.ready.split(".")[0]))} />
        )}
        {state.usage.calls > 0 && <p className="soft small">{t.settings.usage(state.usage.calls, state.usage.cost)}</p>}
      </section>
      <section className="stack">
        <h2>{t.settings.language}</h2>
        <div className="row">
          <button type="button" className="chip" aria-pressed={locale === "de"} onClick={() => language("de")}>
            Deutsch
          </button>
          <button type="button" className="chip" aria-pressed={locale === "en"} onClick={() => language("en")}>
            English
          </button>
        </div>
      </section>
      <section className="stack-s">
        <h2>Applire {state.version}</h2>
        <label className="switch">
          {t.settings.updates}
          <input
            type="checkbox"
            checked={looks}
            onChange={(e) => updates(e.target.checked ? "on" : "off")}
          />
        </label>
        {looks && (
          <label className="switch">
            {t.settings.early}
            <input type="checkbox" checked={state.updates === "early"} onChange={(e) => updates(e.target.checked ? "early" : "on")} />
          </label>
        )}
        {looks && <NewVersion now />}
      </section>
      <footer className="row between small soft">
        <a href="https://github.com/Applire/Applire">GitHub</a>
        {state.password && (
          <button type="button" className="link" onClick={() => api.post("/logout").then(() => window.location.assign("/"))}>
            {t.settings.signOut}
          </button>
        )}
      </footer>
    </main>
  );
}

function ModelPicker({ onDone }: { onDone: () => void }) {
  const t = useWords();
  const explain = useExplain();
  const { state } = useShared();
  const [choice, setChoice] = useState<State["llm"]>(state.llm);
  const [key, setKey] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [suggested, setSuggested] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const provider = state.providers.find((p) => p.id === choice.provider);
  const kept = state.llm.provider === choice.provider && Boolean(state.llm.model);
  const pick = (id: string) => {
    setChoice(id === state.llm.provider ? state.llm : { provider: id, model: "", base_url: "" });
    setModels([]);
    setKey("");
    setError("");
  };

  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (problem) {
      setError(explain(problem));
    }
    setBusy(false);
  };
  const connect = () =>
    run(async () => {
      const found = await api.post<{ models: string[]; suggested: string }>("/models", { ...choice, key });
      setModels(found.models);
      setSuggested(found.suggested);
      setChoice((c) => ({ ...c, model: found.models.includes(c.model) ? c.model : found.suggested }));
    });
  const save = () =>
    run(async () => {
      await api.put("/llm", { ...choice, key });
      setModels([]);
      setKey("");
      onDone();
    });

  return (
    <form
      className="stack"
      onSubmit={(event) => {
        event.preventDefault();
        void (models.length ? save() : connect());
      }}
    >
      <div className="providers">
        {state.providers.map((p) => (
          <button key={p.id} type="button" className="provider" aria-pressed={p.id === choice.provider} onClick={() => pick(p.id)}>
            <strong>
              {p.name}
              {p.beta && <sup className="beta">{t.setup.beta}*</sup>}
            </strong>
            <span className="small soft">{t.setup.region[p.region]}</span>
          </button>
        ))}
      </div>
      <p className="small soft">* {t.setup.betaMeans}</p>
      {provider && (
        <>
          {(provider.id === "custom" || provider.id === "ollama") && (
            <label className="field">
              <span>{t.setup.address}</span>
              <input
                className="input"
                placeholder="http://localhost:11434/v1"
                value={choice.base_url}
                onChange={(e) => {
                  setChoice({ ...choice, base_url: e.target.value });
                  setModels([]);
                }}
              />
            </label>
          )}
          {provider.id !== "ollama" && (
            <label className="field">
              <span>{t.setup.key}</span>
              <input
                className="input"
                type="password"
                autoComplete="off"
                placeholder={kept ? t.setup.keyKept : ""}
                value={key}
                onChange={(e) => {
                  setKey(e.target.value);
                  setModels([]);
                }}
              />
            </label>
          )}
          {models.length > 0 && (
            <label className="field">
              <span>{suggested && suggested === choice.model ? t.setup.ready : t.setup.choose}</span>
              <input className="input" list="models" onFocus={(e) => e.target.select()} value={choice.model} onChange={(e) => setChoice({ ...choice, model: e.target.value })} />
              <datalist id="models">
                {models.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </label>
          )}
          {!models.length && kept && <p className="small soft">{`${t.setup.model}: ${state.llm.model}`}</p>}
          {error && <p className="problem">{error}</p>}
          <div>
            <button type="submit" className="button" disabled={busy || (provider.needs_key && !key && !kept) || (models.length > 0 && !choice.model.trim())}>
              {models.length ? (state.configured ? t.app.save : t.setup.go) : t.setup.check}
            </button>
          </div>
        </>
      )}
    </form>
  );
}
