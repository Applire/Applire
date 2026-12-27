// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Locale } from "./i18n";

const NOW = { de: "heute", en: "now" };

export function shortDate(value: string, locale: Locale): string {
  if (value === "now") return NOW[locale];
  const [year, month] = value.split("-");
  return month ? `${month}/${year}` : year;
}

export function period(start: string, end: string, locale: Locale): string {
  const parts = [start, end].filter(Boolean).map((d) => shortDate(d, locale));
  return [...new Set(parts)].join(" – ");
}

/** A moment from the server as day and month, the way it is stamped on a letter. */
export function dayMonth(value: string, locale: Locale): string {
  const date = new Date(value);
  return locale === "de"
    ? `${date.getDate()}.${date.getMonth() + 1}.`
    : date.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

/** A full date written out, or what the person typed if it is none. */
export function longDate(value: string, locale: Locale): string {
  const found = value.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!found) return value;
  const [, year, month, day] = found;
  return locale === "de" ? `${day}.${month}.${year}` : new Date(`${value}T12:00`).toLocaleDateString("en-GB", { dateStyle: "long" });
}
