// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Application } from "../api";
import { dayMonth } from "../dates";
import { useLocale, useWords } from "../i18n";

/** Where an application stands, on its card and on its first page. Never in the file. */
export function Stamp({ status, sent, fresh = false }: Pick<Application, "status" | "sent"> & { fresh?: boolean }) {
  const t = useWords();
  const locale = useLocale();
  const when = status === "sent" && sent ? ` ${dayMonth(sent, locale)}` : "";
  return <span className={`stamp is-${status} ${fresh ? "fresh" : ""}`}>{`${t.home.status[status]}${when}`}</span>;
}
