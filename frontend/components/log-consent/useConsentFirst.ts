// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";

import { useCurrentUser } from "@/lib/auth";
import { needsConsent } from "@/lib/log-consent";

/**
 * Board B2: at LOG_LEVEL=DEBUG a signed-in person without a current consent
 * answers first. One check for every signed-in entry point — the (shell) layout
 * and the root page `/` — so a page outside the shell cannot skip it.
 * Returns true while the person must be sent to `/log-consent` (and does the send).
 */
export function useConsentFirst(): boolean {
  const { status, user } = useCurrentUser();
  const router = useRouter();
  const pathname = usePathname();
  const consentFirst = status === "authenticated" && needsConsent(user?.log_consent);

  useEffect(() => {
    if (!consentFirst) return;
    const here = `${pathname ?? "/"}${window.location.search}`;
    router.replace(here === "/" ? "/log-consent" : `/log-consent?next=${encodeURIComponent(here)}`);
  }, [consentFirst, pathname, router]);

  return consentFirst;
}
