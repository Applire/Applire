// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import { useLocation } from "wouter";
import { api, type State } from "../api";
import { type Locale, useLocale, useWords } from "../i18n";
import { useExplain, useShared } from "../ui";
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

export function SettingsPage() {
  const t = useWords();
  const locale = useLocale();
  const { state, refresh, attempt, say } = useShared();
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
      <footer className="row between small soft">
        <a href="https://github.com/Applire/Applire">Applire {state.version}</a>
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
            <strong>{p.name}</strong>
            <span className="small soft">{t.setup.region[p.region]}</span>
          </button>
        ))}
      </div>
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
