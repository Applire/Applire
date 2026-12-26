"use client";

// Copyright (C) 2024-2026 Tobias Rosenbaum
//
// This file is part of Applire.
//
// Applire is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// Applire is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with Applire. If not, see <https://www.gnu.org/licenses/>.

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";
import { MobileNavDrawer } from "./MobileNavDrawer";
import { useShellUser } from "./ShellUserContext";
import { useCurrentUser } from "@/lib/auth/current-user";
import { avatarInitials, avatarLetter } from "./avatar";
import { UserMenu } from "./UserMenu";

type IntlKey = string;

interface SectionMode {
  mode: "section";
  titleKey: IntlKey;
  showSearch?: boolean;
  searchValue?: string;
  onSearchChange?: (q: string) => void;
  searchPlaceholderKey?: IntlKey;
}

interface DetailMode {
  mode: "detail";
  backHref: string;
  backLabelKey: IntlKey;
  pageTitle: string;
}

interface FlowStep {
  key: string;
  labelKey: IntlKey;
  /** "skipped" (M7): passed without being done — drawn like "pending". */
  state: "done" | "active" | "pending" | "skipped";
  /** R2-3 (G-1): a passed step the person may go back to renders as a link. */
  href?: string;
}

interface FlowMode {
  mode: "flow";
  steps: FlowStep[];
  trailingBadge?: string;
  /** md and up: a quiet flow-level action in the bar itself (the document
   * routes' walk-away — #789: as a strip above the workspace it covered the
   * panel's tab row). */
  trailing?: React.ReactNode;
}

type AppTopbarProps = SectionMode | DetailMode | FlowMode;

/** The top bar's slot for a page's persistent notice entry point (desktop). */
export const TOPBAR_NOTICE_SLOT_ID = "topbar-notice-slot";
/** The top bar's slot for a page's one quiet action, on every width (#890:
 * "Ich bin fertig" on the question screen). */
export const TOPBAR_ACTION_SLOT_ID = "topbar-action-slot";

export function AppTopbar(props: AppTopbarProps) {
  const t = useTranslations();
  const { userName } = useShellUser();
  const { user } = useCurrentUser();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const activeStepRef = useRef<HTMLSpanElement | null>(null);

  // US330: the avatar is the account menu now (W0-B user-menu mock). Below md:
  // two initials (US223); md and up: one letter (A for Anna, J for Jonas, M from
  // an e-mail when there is no profile yet).
  const initials = avatarInitials(userName, user?.email) || null;
  const letter = avatarLetter(userName, user?.email) || null;

  // US225: at 390px four full-text step pills don't all fit next to the
  // hamburger + bell + avatar — the strip scrolls horizontally (overflow-x-auto
  // below), so make sure the ACTIVE step is the one in view instead of
  // whichever one happened to render first.
  const activeStepKey = props.mode === "flow"
    ? props.steps.find((s) => s.state === "active")?.key
    : undefined;
  useEffect(() => {
    // jsdom (unit tests) doesn't implement scrollIntoView — guard defensively
    // rather than assume every render environment has it.
    const show = () => {
      if (activeStepKey && typeof activeStepRef.current?.scrollIntoView === "function") {
        activeStepRef.current.scrollIntoView({ inline: "center", block: "nearest" });
      }
    };
    show();
    // #890: a page's action fills its slot after this ran and narrows the strip.
    const strip = activeStepRef.current?.parentElement;
    if (!strip || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(show);
    observer.observe(strip);
    return () => observer.disconnect();
  }, [activeStepKey]);

  return (
    <>
      <header className="relative z-40 h-[52px] bg-white/90 backdrop-blur border-b border-gray-200 flex items-center px-6 gap-4 flex-shrink-0">
        {/* US223: below md the persistent AppSidebar is hidden — this hamburger
            opens the equivalent drawer navigation (MobileNavDrawer). */}
        <button
          type="button"
          aria-label={t("shell.openNavAriaLabel")}
          data-testid="mobile-nav-hamburger"
          onClick={() => setDrawerOpen(true)}
          className="md:hidden -ml-2 w-8 h-8 rounded-full flex items-center justify-center text-gray-600 hover:bg-surface-container hover:text-primary transition-colors flex-shrink-0"
        >
          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- Material Symbols icon name */}
          <span className="material-symbols-outlined" style={{ fontSize: 22 }}>menu</span>
        </button>

        <div className="flex items-center gap-3 flex-1 min-w-0">
          {props.mode === "section" && (
            <h1 className="text-[15px] font-extrabold text-neutral-dark font-manrope truncate">
              {t(props.titleKey)}
            </h1>
          )}

          {props.mode === "detail" && (
            <>
              <Link
                href={props.backHref}
                className="text-[13px] text-teal hover:underline flex-shrink-0"
              >
                {t("shell.backArrowLabel", { label: t(props.backLabelKey) })}
              </Link>
              <span className="text-gray-300" aria-hidden>{t("shell.topbarSeparator")}</span>
              <h1 className="text-[15px] font-extrabold text-neutral-dark font-manrope truncate">
                {props.pageTitle}
              </h1>
            </>
          )}

          {props.mode === "flow" && (
            // US225: below md the pills shrink and the trailing role-title
            // badge (decorative context, not a step) is dropped so the active
            // step stays reachable within 390px instead of relying solely on
            // the horizontal scroll for every pill.
            <div className="flex items-center gap-1 sm:gap-1.5 overflow-x-auto">
              {props.steps.map((s) => {
                const pillClass = cn(
                  "px-2 md:px-3 py-0.5 md:py-1 rounded-full text-[11px] md:text-[12px] font-semibold whitespace-nowrap shrink-0",
                  s.state === "done"   && "bg-success text-white",
                  s.state === "active" && "bg-primary text-white",
                  (s.state === "pending" || s.state === "skipped") && "bg-surface-container text-gray-500",
                );
                const content = (
                  <>
                    {t(s.labelKey)}
                    {s.state === "skipped" && <span className="sr-only">{t("flow.stepSkippedSr")}</span>}
                  </>
                );
                // R2-3 (ruling G-1): a passed step the person may go back to
                // (the gap view, a skipped interview) is a link; the skipped
                // one is drawn outlined so it reads as "still to do".
                if (s.href && s.state !== "active") {
                  return (
                    <Link
                      key={s.key}
                      href={s.href}
                      data-state={s.state}
                      data-testid={`flow-step-link-${s.key}`}
                      title={s.state === "skipped" ? t("flow.stepSkippedReopen", { label: t(s.labelKey) }) : undefined}
                      className={cn(
                        pillClass,
                        "underline-offset-2 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary",
                        s.state === "skipped" && "bg-white text-primary border border-dashed border-primary",
                      )}
                    >
                      {content}
                    </Link>
                  );
                }
                return (
                  <span
                    key={s.key}
                    ref={s.state === "active" ? activeStepRef : undefined}
                    className={pillClass}
                    data-state={s.state}
                    title={s.state === "skipped" ? t("flow.stepSkipped", { label: t(s.labelKey) }) : undefined}
                  >
                    {content}
                  </span>
                );
              })}
              {props.trailingBadge && (
                <span
                  className="hidden md:inline-block ml-2 px-2.5 py-1 rounded-full text-[12px] text-gray-600 bg-gray-100 max-w-[260px] truncate shrink-0"
                  title={props.trailingBadge}
                >
                  {props.trailingBadge}
                </span>
              )}
            </div>
          )}
        </div>

        {props.mode === "section" && props.showSearch && (
          <div className="flex items-center gap-2 bg-surface-container border border-gray-200 rounded-full px-3.5 py-1.5 w-52">
            {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- Material Symbols icon name */}
            <span className="material-symbols-outlined text-gray-400" style={{ fontSize: 16 }}>search</span>
            <input
              type="text"
              value={props.searchValue ?? ""}
              onChange={(e) => props.onSearchChange?.(e.target.value)}
              placeholder={props.searchPlaceholderKey ? t(props.searchPlaceholderKey) : ""}
              className="bg-transparent border-none outline-none text-[12.5px] text-gray-800 placeholder:text-gray-400 w-full"
            />
          </div>
        )}

        {props.mode === "flow" && props.trailing && (
          <div data-testid="topbar-flow-trailing" className="hidden md:flex items-center flex-shrink-0">
            {props.trailing}
          </div>
        )}

        {/* M4 / F-2 — a page's persistent notice entry point (the gaps
            page's "N Entscheidungen offen") is portaled here on desktop, so it
            never floats over the content. Empty → takes no space. */}
        <div
          id={TOPBAR_NOTICE_SLOT_ID}
          data-testid="topbar-notice-slot"
          className="hidden md:flex md:empty:hidden items-center flex-shrink-0"
        />
        <div
          id={TOPBAR_ACTION_SLOT_ID}
          data-testid="topbar-action-slot"
          className="flex empty:hidden items-center flex-shrink-0"
        />
        <div className="flex items-center gap-2 flex-shrink-0">
          <UserMenu triggerClassName="w-[30px] h-[30px] rounded-full bg-gradient-to-br from-primary-container to-surface-container-highest flex items-center justify-center text-[12px] font-bold text-primary cursor-pointer">
            <span className="md:hidden" data-testid="topbar-avatar-mobile">
              {initials ?? t("shell.topbarUserInitial")}
            </span>
            <span className="hidden md:inline" data-testid="topbar-avatar-desktop">
              {letter ?? t("shell.topbarUserInitial")}
            </span>
          </UserMenu>
        </div>
      </header>
      <MobileNavDrawer open={drawerOpen} onOpenChange={setDrawerOpen} />
    </>
  );
}
