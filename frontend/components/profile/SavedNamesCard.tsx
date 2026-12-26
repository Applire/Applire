"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// ADR-110 (#889) — the receipt of "the same, just in two languages": which wording a
// German and an English document uses. The walk waits here until the person goes on,
// so the assignment can be swapped or the answer undone while it is on screen.

import { useTranslations } from "next-intl";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { SavedNames } from "@/lib/profile-review";

export interface SavedNamesCardProps {
  names: SavedNames;
  busy: boolean;
  /** Nothing is left to review after this answer. */
  last: boolean;
  onNext: () => void;
  onSwap: () => void;
  onUndo: () => void;
}

export function SavedNamesCard({ names, busy, last, onNext, onSwap, onUndo }: SavedNamesCardProps) {
  const t = useTranslations("profileReview.savedNames");
  const isDegree = names.section === "education" && names.field === "degree";
  const link = "text-sm font-medium text-primary underline underline-offset-2 disabled:opacity-50";
  return (
    <div
      data-testid="saved-names-card"
      role="status"
      className="flex flex-col gap-3 rounded-xl border border-outline-variant bg-white p-4"
    >
      <p className="flex items-center gap-2 text-base font-bold text-on-surface">
        <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-primary text-white">
          <Check className="size-3" aria-hidden="true" />
        </span>
        {isDegree ? t("titleDegree") : t("title")}
      </p>
      <dl className="flex flex-col gap-2">
        {(["de", "en"] as const).map((lang) => (
          <div
            key={lang}
            className="flex flex-col gap-x-3 rounded-lg bg-surface-container px-3 py-2 text-sm sm:flex-row"
          >
            <dt className="text-on-surface-variant sm:w-52 sm:shrink-0">{t(`row.${lang}`)}</dt>
            <dd
              lang={lang}
              data-testid={`saved-names-${lang}`}
              className="min-w-0 break-words font-semibold text-on-surface"
            >
              {names[lang]}
            </dd>
          </div>
        ))}
      </dl>
      <p data-testid="saved-names-note" className="text-xs text-on-surface-variant">
        {names.other ? t(names.other_kept ? "otherKept" : "otherLeft", { name: names.other }) : t("noRepeat")}
      </p>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
        <Button type="button" data-testid="saved-names-next" disabled={busy} onClick={onNext}>
          {last ? t("finish") : t("next")}
        </Button>
        <button type="button" data-testid="saved-names-swap" disabled={busy} onClick={onSwap} className={link}>
          {t("swap")}
        </button>
        <button type="button" data-testid="saved-names-undo" disabled={busy} onClick={onUndo} className={link}>
          {t("undo")}
        </button>
      </div>
    </div>
  );
}
