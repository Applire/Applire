"use client";
// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

import { useTranslations } from "next-intl";

import type { ReviewBadge } from "@/lib/review-groups";

/**
 * TF-9 (2026-12-23): the *Prüfung* tab's badge, on the tab strip and the
 * collapsed rail. `decide` = the points to decide, the same number the header's
 * draft badge and the yellow box name (red); `look` = rows only to look at,
 * shown when nothing is to decide (neutral), labelled so it is never read as
 * open points. The visible text is the number alone; the label rides as
 * aria-label and tooltip.
 */
export function ReviewTabBadge({ badge }: { badge: ReviewBadge }) {
  const t = useTranslations("documentReview.delivery");
  const label = t(badge.kind === "look" ? "headlineLook" : "headlineDecide", { count: badge.count });
  return (
    <span
      data-testid="tab-badge-review"
      data-kind={badge.kind}
      aria-label={label}
      title={label}
      className={`inline-flex min-w-4 items-center justify-center rounded-full px-1 text-[10px] font-bold ${
        badge.kind === "look" ? "bg-surface-container-high text-on-surface-variant" : "bg-critical-container text-critical"
      }`}
    >
      {badge.count}
    </span>
  );
}
