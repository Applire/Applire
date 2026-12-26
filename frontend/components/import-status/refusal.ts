// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useTranslations } from "next-intl";
import { isLogConsentRefusalCode } from "@/lib/log-consent";

/**
 * Why Applire refused to read a file or to compare: what is missing, in words. The
 * dialogs explain more, but a card and a file row are read without one. Null for a
 * code that is an error and no refusal.
 */
export function useRefusalReason() {
  const t = useTranslations("importStatus");
  const tGaps = useTranslations("gaps");
  return (code: string | null | undefined): string | null => {
    if (isLogConsentRefusalCode(code)) return t("refusedConsent");
    if (code === "provider_key_required") return t("refusedKey");
    if (code === "provider_key_unreadable") return tGaps("analysisKeyUnreadable");
    if (code === "instance_daily_limit") return t("refusedDaily");
    if (code === "allowance_unavailable") return t("refusedCounting");
    if (code === "plan_required") return t("refusedPlan");
    return null;
  };
}
