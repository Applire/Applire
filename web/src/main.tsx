// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { Component, type ReactNode, StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app";
import { browserLocale, words } from "./i18n";
import "./styles.css";

/** A fault in one view must not leave an empty window behind. */
class Net extends Component<{ children: ReactNode }, { fell: boolean }> {
  state = { fell: false };

  static getDerivedStateFromError() {
    return { fell: true };
  }

  render() {
    if (!this.state.fell) return this.props.children;
    const t = words[browserLocale()];
    return (
      <main className="page narrow stack" role="alert">
        <p>{t.errors.internal}</p>
        <div>
          <a className="button" href="/">
            {t.app.again}
          </a>
        </div>
      </main>
    );
  }
}

createRoot(document.getElementById("root") as HTMLElement).render(
  <StrictMode>
    <Net>
      <App />
    </Net>
  </StrictMode>,
);
