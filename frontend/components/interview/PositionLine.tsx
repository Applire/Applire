"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * TF-9 (founder ruling 2026-12-23) — the position a question
 * is about, as a fixed line above the question, and the position an answer was
 * saved to, as a receipt under it.
 *
 * A person was asked how many people they led without seeing which position
 * was meant; they answered for another one, and the team size was saved on the
 * position the system meant. The backend now sets the position by code
 * (`position` / `saved_to` on the turn response, read from the vault and from
 * the committed changes); this component only formats it. Nothing here reads
 * the question text.
 */

import { useLocale, useTranslations } from "next-intl";
import { Briefcase, Check } from "lucide-react";
import { cn } from "@/lib/utils";
import { formatEntryPeriod } from "@/lib/profile-entries";
import type { DisplayLocale } from "@/lib/profileDisplay";

/** `schemas/session.py` `QuestionPosition`. */
export interface QuestionPosition {
  entry_id?: string | null;
  role?: string | null;
  company?: string | null;
  start_date?: string | null;
  end_date?: string | null;
  is_current?: boolean | null;
}

type T = ReturnType<typeof useTranslations>;

/** "Teamleiter bei Beispiel GmbH (03/2019 → heute)"; null when the position
 * names neither a role nor a company. */
export function positionLabel(p: QuestionPosition | null | undefined, t: T, locale: DisplayLocale): string | null {
  if (!p) return null;
  const role = (p.role ?? "").trim();
  const company = (p.company ?? "").trim();
  const name = role && company ? t("roleAtCompany", { role, company }) : role || company;
  if (!name) return null;
  const period = formatEntryPeriod(p.start_date, p.end_date, t("present"), p.is_current, locale);
  return period ? `${name} (${period})` : name;
}

function useLabels() {
  const t = useTranslations("interview.position");
  const locale: DisplayLocale = useLocale() === "de" ? "de" : "en";
  return { t, label: (p: QuestionPosition | null | undefined) => positionLabel(p, t, locale) };
}

/** The fixed line above a question about one position. */
export function PositionLine({
  position,
  className,
}: {
  position: QuestionPosition | null | undefined;
  className?: string;
}) {
  const { t, label } = useLabels();
  const text = label(position);
  if (!text) return null;
  return (
    <p
      data-testid="question-position"
      className={cn("flex items-start gap-1.5 text-xs font-medium text-on-surface-variant", className)}
    >
      <Briefcase aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span>{t("line", { position: text })}</span>
    </p>
  );
}

/** The receipt under an answer to a question about a position: where it was saved. */
export function SavedToLine({
  positions,
  className,
  live = false,
}: {
  positions: QuestionPosition[] | null | undefined;
  className?: string;
  /** Announce it (the turn's own receipt), not a history entry re-rendered. */
  live?: boolean;
}) {
  const { t, label } = useLabels();
  const texts = (positions ?? []).map(label).filter((s): s is string => !!s);
  if (texts.length === 0) return null;
  return (
    <p
      data-testid="answer-saved-to"
      role={live ? "status" : undefined}
      className={cn("flex items-start gap-1.5 text-xs leading-relaxed text-on-surface-variant", className)}
    >
      <Check aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <span>{t("savedTo", { positions: texts.join("; ") })}</span>
    </p>
  );
}
