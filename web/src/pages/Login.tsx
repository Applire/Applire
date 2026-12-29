// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { useState } from "react";
import { api } from "../api";
import { useWords } from "../i18n";
import { useExplain } from "../ui";

export function Login() {
  const t = useWords();
  const explain = useExplain();
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  return (
    <main className="page narrow">
      <form
        className="stack" style={{ gap: "1.6rem", maxWidth: "26rem" }}
        onSubmit={async (event) => {
          event.preventDefault();
          try {
            await api.post("/login", { password });
            window.location.reload();
          } catch (problem) {
            setError(explain(problem));
          }
        }}
      >
        <h1 className="calm">{t.login.title}</h1>
        <label className="field">
          <span>{t.login.password}</span>
          <input className="input" type="password" autoComplete="current-password" autoFocus value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        {error && <p className="problem">{error}</p>}
        <div>
          <button type="submit" className="button" disabled={!password}>
            {t.login.go}
          </button>
        </div>
      </form>
    </main>
  );
}
