// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import type { KeyboardEvent } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";

/** The one element both document tabs control (`DocumentWorkspace`'s frame). */
export const DOCUMENT_FRAME_ID = "document-frame";

interface DocumentIdentityBarProps {
  flowId: string;
  activeDoc: "cv" | "cover-letter";
  /**
   * E054/US289 (FMEA JF-F-G2.2): the active document's PINNED language.
   * null/undefined (legacy rows, still generating) renders nothing — the bar
   * must not claim a language the generation run never stamped.
   */
  documentLanguage?: "de" | "en" | null;
}

/**
 * CV and letter as the two tabs of one document frame, and the language the
 * document was written in (ADR-081 cl. 1, amended 2026-12-25; #892).
 *
 * Each tab keeps its address (deep links, browser back, open in a new window),
 * so a tab is a link with the tab semantics: ONE tab stop, arrow keys move
 * between the tabs, Enter or Space opens one. Opening loads another document,
 * so the arrows alone never do. A click goes through the page's draft guard
 * (`useUnsavedDraftGuard`), because it is a link; so does the keyboard, which
 * clicks it.
 *
 * On navy at `md` and up, on the light ground above the preview on the phone.
 */
export function DocumentIdentityBar({ flowId, activeDoc, documentLanguage = null }: DocumentIdentityBarProps) {
  const t = useTranslations("document");
  const items = [
    { id: "cv", href: `/flow/${flowId}/cv`, label: t("navCv"), testid: "document-nav-cv" },
    {
      id: "cover-letter",
      href: `/flow/${flowId}/cover-letter`,
      label: t("navCoverLetter"),
      testid: "document-nav-cover-letter",
    },
  ] as const;

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const tabs = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('[role="tab"]'));
    const at = tabs.indexOf(document.activeElement as HTMLElement);
    if (at < 0) return;
    if (e.key === " ") {
      e.preventDefault();
      tabs[at].click();
      return;
    }
    const next =
      e.key === "ArrowRight" ? at + 1 : e.key === "ArrowLeft" ? at - 1 : e.key === "Home" ? 0 : e.key === "End" ? -1 : null;
    if (next === null) return;
    e.preventDefault();
    tabs.at(next % tabs.length)?.focus();
  };

  return (
    <div className="flex items-center justify-between gap-3 min-w-0" data-testid="document-identity-bar">
      <div
        className="flex flex-1 items-center rounded-full bg-surface-container-highest p-[3px] md:flex-none md:bg-white/15"
        role="tablist"
        aria-label={t("navAriaLabel")}
        onKeyDown={onKeyDown}
      >
        {items.map((it) => {
          const active = it.id === activeDoc;
          return (
            <Link
              key={it.id}
              href={it.href}
              role="tab"
              id={`document-tab-${it.id}`}
              aria-selected={active}
              aria-controls={DOCUMENT_FRAME_ID}
              tabIndex={active ? 0 : -1}
              data-testid={it.testid}
              className={`flex min-h-10 flex-1 items-center justify-center whitespace-nowrap rounded-full px-4 text-[13px] font-semibold transition-colors md:min-h-9 md:flex-none ${
                active
                  ? "bg-primary text-white md:bg-white md:text-primary"
                  : "text-primary md:text-white md:hover:bg-white/10"
              }`}
            >
              {it.label}
            </Link>
          );
        })}
      </div>
      {documentLanguage && (
        <span
          data-testid="document-language-badge"
          title={t("languageBadgeTitle")}
          className="shrink-0 text-[13px] font-semibold text-on-surface-variant md:text-white"
        >
          {documentLanguage === "de" ? t("langNameDe") : t("langNameEn")}
        </span>
      )}
    </div>
  );
}
