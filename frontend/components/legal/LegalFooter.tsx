// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useTranslations } from "next-intl";

import { useCurrentUser } from "@/lib/auth/current-user";

/**
 * ADR-097 am. 2026-12-11 (LG-1) — the operator's imprint and privacy notice,
 * linked from every page: the signed-out pages and the signed-in shell. The
 * URLs come from `/api/auth/state` (the backend publishes only absolute https
 * URLs). With neither set the footer renders nothing.
 */
export function LegalFooter({ className = "" }: { className?: string }) {
  const t = useTranslations("shell");
  const { authState } = useCurrentUser();
  const links = [
    { href: authState?.legal_imprint_url, label: t("legalImprint"), testId: "legal-imprint-link" },
    { href: authState?.legal_privacy_url, label: t("legalPrivacy"), testId: "legal-privacy-link" },
  ].filter((l): l is { href: string; label: string; testId: string } => Boolean(l.href));
  if (links.length === 0) return null;
  return (
    <footer
      data-testid="legal-footer"
      className={`flex flex-shrink-0 items-center justify-center gap-4 px-4 py-3 text-xs text-on-surface-variant ${className}`}
    >
      <nav aria-label={t("legalNavLabel")} className="flex items-center gap-4">
        {links.map((l) => (
          <a
            key={l.testId}
            href={l.href}
            target="_blank"
            rel="noopener noreferrer"
            data-testid={l.testId}
            className="underline-offset-2 hover:text-on-surface hover:underline"
          >
            {l.label}
          </a>
        ))}
      </nav>
    </footer>
  );
}
