"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * What a person should know before the first answer (#890, mocks Rueckfragen-Start
 * and -Mehr). There is no card before the question any more: one line stands above
 * it, the rest behind "Mehr dazu". What an answer changes and where it is stored
 * must stay reachable at every question, so after the first answer (`compact`) the
 * line goes and the link stays.
 */

import { useId, useState } from "react";
import { useTranslations } from "next-intl";

export function StartNotice({ compact = false }: { compact?: boolean }) {
  const t = useTranslations("interview");
  const [open, setOpen] = useState(false);
  const detailsId = useId();

  const toggle = (
    <button
      type="button"
      data-testid="start-notice-toggle"
      aria-expanded={open}
      aria-controls={open ? detailsId : undefined}
      onClick={() => setOpen((v) => !v)}
      className="inline-flex min-h-[44px] items-center text-sm font-medium text-teal underline underline-offset-[3px] hover:text-primary"
    >
      {open ? t("startLess") : t("startMore")}
    </button>
  );

  if (compact && !open) {
    return (
      <div data-testid="start-notice" data-compact="true" className="-mt-2 mb-1 flex justify-end">
        {toggle}
      </div>
    );
  }

  return (
    <div data-testid="start-notice" className="mb-4 rounded-xl bg-primary-container px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-0.5">
        <p className="flex-[1_1_260px] text-sm leading-normal text-on-surface">{t("startLine")}</p>
        {toggle}
      </div>
      {open && (
        <dl
          id={detailsId}
          data-testid="start-notice-details"
          className="mt-3 flex flex-col gap-2.5 border-t border-outline-variant pt-3"
        >
          {(["Asked", "Stored", "No"] as const).map((topic) => (
            <div key={topic}>
              <dt className="text-sm font-bold text-on-surface">{t(`start${topic}Title`)}</dt>
              <dd className="text-[13px] leading-normal text-on-surface-variant">{t(`start${topic}Body`)}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
