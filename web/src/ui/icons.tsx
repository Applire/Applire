// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ReactNode } from "react";

const icon = (path: ReactNode) => () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {path}
  </svg>
);

export const Down = icon(<path d="m6 9 6 6 6-6" />);
export const ArrowUp = icon(<path d="M12 19V5m-6 6 6-6 6 6" />);
export const ArrowDown = icon(<path d="M12 5v14m6-6-6 6-6-6" />);
export const Trash = icon(<path d="M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7" />);
export const Undo = icon(<path d="M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3" />);
export const Plus = icon(<path d="M12 5v14M5 12h14" />);
export const Dots = icon(<path d="M5 12h.01M12 12h.01M19 12h.01" strokeWidth="3" />);
export const Cross = icon(<path d="m6 6 12 12M18 6 6 18" />);
export const Send = icon(<path d="M5 12h14m-6-6 6 6-6 6" />);

/** The logo as it lies on the blue ground: a white sheet with one corner marked. */
export const Logo = () => (
  <svg viewBox="0 0 28 32" aria-hidden="true">
    <path d="M0 3a3 3 0 0 1 3-3h16l9 9v20a3 3 0 0 1-3 3H3a3 3 0 0 1-3-3z" fill="#fff" />
    <path d="M19 0l9 9h-9z" fill="#ffe04a" />
    <path d="M8 25l5.2-15h1.8L20 25M10 20.2h8" fill="none" stroke="#2036a0" strokeWidth="3" />
  </svg>
);
