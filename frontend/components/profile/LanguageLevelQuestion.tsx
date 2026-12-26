"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// ADR-111 (#895) — "Wie gut ist dein Englisch heute?": raised by a thesis written in a
// foreign language, answered only by these buttons. Used by the profile review and by
// the Health hub, so both ask it the same way.

import { useTranslations } from "next-intl";

/** The option that writes nothing (backend `language_hint.DECLINE`). */
const DECLINE = "none";

export interface LanguageLevelOption {
  key: string;
  label: string;
}

export interface LanguageLevelQuestionProps {
  question: string;
  options: LanguageLevelOption[];
  busy: boolean;
  onPick: (option: LanguageLevelOption) => void;
  entryLabel?: string | null;
  startDate?: string | null;
  endDate?: string | null;
}

export function LanguageLevelQuestion({
  question,
  options,
  busy,
  onPick,
  entryLabel,
  startDate,
  endDate,
}: LanguageLevelQuestionProps) {
  const t = useTranslations("profileReview.languageLevel");
  const start = startDate?.slice(0, 4);
  const end = endDate?.slice(0, 4);
  const period = start && end ? t("period", { start, end }) : (end ?? start ?? null);
  const heading = [entryLabel, period].filter(Boolean).join(" · ");
  const decline = options.find((o) => o.key === DECLINE);
  return (
    <div data-testid="language-level-question" className="flex flex-col gap-3">
      {heading && <p className="text-xs font-semibold text-on-surface-variant">{heading}</p>}
      <p className="text-base font-bold text-on-surface">{question}</p>
      <div className="flex flex-wrap gap-2">
        {options
          .filter((o) => o.key !== DECLINE)
          .map((o) => (
            <button
              key={o.key}
              type="button"
              data-testid={`language-level-${o.key}`}
              disabled={busy}
              onClick={() => onPick(o)}
              className="min-h-11 rounded-xl border border-outline-variant bg-white px-5 text-sm font-semibold text-on-surface hover:bg-surface-container disabled:opacity-50"
            >
              {o.label}
            </button>
          ))}
      </div>
      <p className="text-xs text-on-surface-variant">{t("onlyWhatYouChoose")}</p>
      {decline && (
        <button
          type="button"
          data-testid="language-level-none"
          disabled={busy}
          onClick={() => onPick(decline)}
          className="self-start text-sm font-medium text-primary underline underline-offset-2 disabled:opacity-50"
        >
          {decline.label}
        </button>
      )}
    </div>
  );
}
