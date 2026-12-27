// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Template } from "../api";

const GREY = "#c9ced8";
const lines = (x: number, y: number, widths: number[], step = 3.4) =>
  widths.map((w, i) => <rect key={`${x}-${y}-${i}`} x={x} y={y + i * step} width={w} height="1.3" rx="0.6" fill={GREY} />);

/** Each template as a thumbnail, in the colour that is chosen right now. */
export function TemplatePicture({ name, accent }: { name: Template; accent: string }) {
  return (
    <svg viewBox="0 0 42 59.4" aria-hidden="true">
      {name === "klar" && (
        <>
          <rect x="5" y="5" width="17" height="3.4" rx="0.8" fill="#333a48" />
          <rect x="5" y="10.4" width="22" height="1.6" rx="0.8" fill={accent} />
          {lines(5, 15, [32, 30, 18])}
          <rect x="5" y="27" width="32" height="0.7" fill={accent} />
          {lines(5, 31, [6])}
          {lines(13, 31, [22, 24, 20, 23, 16])}
          {lines(5, 50, [6])}
          {lines(13, 50, [21, 17])}
        </>
      )}
      {name === "kante" && (
        <>
          <rect width="42" height="13" fill={accent} />
          <rect x="5" y="4" width="17" height="3" rx="0.8" fill="#fff" />
          <rect x="5" y="8.6" width="12" height="1.3" rx="0.6" fill="#fff" opacity="0.7" />
          {lines(5, 17, [32, 26])}
          <rect x="5" y="26" width="4" height="1.4" fill={accent} />
          {lines(11, 26, [12])}
          {lines(5, 31, [30, 32, 24, 29, 20])}
          {lines(5, 50, [28, 22])}
        </>
      )}
      {name === "seite" && (
        <>
          <rect width="13" height="59.4" fill={accent} opacity="0.13" />
          <rect x="3" y="5" width="7" height="9" rx="1" fill={accent} opacity="0.4" />
          {lines(3, 18, [7, 6, 7])}
          {lines(3, 32, [7, 5, 6, 7])}
          <rect x="17" y="5" width="15" height="3.4" rx="0.8" fill="#333a48" />
          <rect x="17" y="10.4" width="18" height="1.6" rx="0.8" fill={accent} />
          {lines(17, 15, [21, 19, 12])}
          <rect x="17" y="27" width="10" height="1.6" rx="0.8" fill={accent} />
          {lines(17, 31.5, [20, 21, 17, 20, 14, 19, 11])}
        </>
      )}
      {name === "satz" && (
        <>
          <rect x="11" y="6" width="20" height="3" rx="0.8" fill="#333a48" />
          <rect x="14" y="11" width="14" height="1.3" rx="0.6" fill={accent} />
          <rect x="6" y="16" width="30" height="0.6" fill={accent} />
          {lines(6, 19.5, [30, 28, 21])}
          <rect x="6" y="32" width="9" height="1.4" rx="0.6" fill={accent} />
          <rect x="17" y="32.5" width="19" height="0.4" fill={GREY} />
          {lines(6, 36.5, [29, 30, 24, 28, 18])}
        </>
      )}
    </svg>
  );
}
