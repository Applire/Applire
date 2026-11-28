// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

/**
 * M-5c (founder ruling, issue #856) — "Wofür du keine Kennzahl hast": every
 * piece of work the candidate said they have no figure for, with "Zurücknehmen".
 * The withdrawal is the candidate's explicit act: a confirm dialog names what
 * changes, then `POST /api/profile/no-figure/withdraw`. Withdrawn records are
 * not listed (they stay in the history on the backend).
 * Mock: Documents/Runs/Sorbet/gate-blockers/m/mock-no-figure.html.
 */
import { useState } from "react";
import { createPortal } from "react-dom";
import { useLocale, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "";

export interface UnquantifiedWorkItem {
  id: string;
  entry_id: string;
  works: string[];
  statement: string;
  question: string;
  source: "interview" | "gap" | "agent";
  session_id: string | null;
  date: string;
  withdrawn_at: string | null;
}

interface EntryRef {
  id?: string;
  company?: string;
  role?: string;
  name?: string;
}

const WORK_MAX = 80;

function formatDay(iso: string, locale: string): string {
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(locale === "de" ? "de-DE" : "en-GB");
}

function cutWork(text: string): string {
  const s = text.trim();
  if (s.length <= WORK_MAX) return s;
  const head = s.slice(0, WORK_MAX);
  const space = head.lastIndexOf(" ");
  return `${(space > 0 ? head.slice(0, space) : head).trimEnd()}…`;
}

function entryLabel(id: string, work: EntryRef[], projects: EntryRef[]): string | null {
  const w = work.find((e) => e.id === id);
  if (w) return [w.company, w.role].filter(Boolean).join(" · ") || null;
  const p = projects.find((e) => e.id === id);
  return p?.name || null;
}

export function NoFigureCard({
  records,
  workExperience = [],
  projects = [],
  onWithdrawn,
}: {
  records: UnquantifiedWorkItem[];
  workExperience?: EntryRef[];
  projects?: EntryRef[];
  onWithdrawn: () => Promise<void> | void;
}) {
  const t = useTranslations("profile.noFigure");
  const locale = useLocale();
  const [pending, setPending] = useState<UnquantifiedWorkItem | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const live = records.filter((r) => !r.withdrawn_at);
  if (live.length === 0) return null;

  const close = () => {
    if (busy) return;
    setPending(null);
    setFailed(false);
  };

  async function confirm() {
    if (!pending || busy) return;
    setBusy(true);
    setFailed(false);
    try {
      const res = await fetch(`${API_BASE}/api/profile/no-figure/withdraw`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: pending.id }),
      });
      // 409 no_figure_not_found = already taken back elsewhere: refresh.
      if (!res.ok && res.status !== 409) throw new Error(String(res.status));
      setPending(null);
      await onWithdrawn();
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card id="no-figure" data-testid="no-figure" className="p-4 mt-6 scroll-mt-24">
      <h3 className="font-heading text-base font-semibold text-neutral-dark">{t("title")}</h3>
      <p className="mt-1 mb-3 text-sm text-on-surface-variant">{t("intro")}</p>
      <ul>
        {live.map((r) => {
          const label = entryLabel(r.entry_id, workExperience, projects);
          return (
            <li
              key={r.id}
              data-testid="no-figure-record"
              className="flex items-start gap-3 border-t border-outline-variant py-2.5 first:border-t-0"
            >
              <div className="min-w-0 flex-1">
                {label && <p className="text-sm font-semibold text-on-surface break-words">{label}</p>}
                <p className="mt-0.5 text-sm text-on-surface break-words">
                  {t("youSaid", {
                    works: r.works.map(cutWork).join("; "),
                    statement: r.statement,
                  })}
                </p>
                <p className="mt-0.5 text-xs text-on-surface-variant">
                  {t(`source.${r.source}`, { date: formatDay(r.date, locale) })}
                </p>
              </div>
              <Button
                size="sm"
                variant="outline"
                data-testid="no-figure-withdraw"
                onClick={() => {
                  setFailed(false);
                  setPending(r);
                }}
              >
                {t("withdraw")}
              </Button>
            </li>
          );
        })}
      </ul>

      {pending &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label={t("title")}
            data-testid="no-figure-dialog"
            className="fixed inset-0 z-[70] flex items-end md:items-center justify-center bg-black/40 p-0 md:p-4"
            onKeyDown={(e) => {
              if (e.key === "Escape") close();
            }}
          >
            <div className="w-full rounded-t-2xl bg-white p-6 shadow-xl md:max-w-md md:rounded-xl">
              <p className="text-sm text-on-surface">{t("confirmBody")}</p>
              {failed && (
                <p role="alert" className="mt-2 text-sm text-critical">
                  {t("error")}
                </p>
              )}
              <div className="mt-4 flex justify-end gap-2">
                <Button size="sm" variant="outline" onClick={close} disabled={busy}>
                  {t("cancel")}
                </Button>
                <Button size="sm" data-testid="no-figure-confirm" onClick={confirm} disabled={busy}>
                  {t("confirmWithdraw")}
                </Button>
              </div>
            </div>
          </div>,
          document.body,
        )}
    </Card>
  );
}
