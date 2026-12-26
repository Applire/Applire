// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useTranslations } from "next-intl";
import { useCurrentUser } from "@/lib/auth/current-user";
import { avatarInitials } from "@/components/shell/avatar";
import { UserMenu } from "@/components/shell/UserMenu";
import { cn } from "@/lib/utils";

const STEPS = ["stepProfile", "stepGaps", "stepInterview", "stepCV"] as const;

/** The guided start's only frame: the way, "continue later", the account (R2-1: no sidebar). */
export function StartHeader({ onLater }: { onLater: () => void }) {
  const t = useTranslations("start");
  const tFlow = useTranslations("flow");
  const tShell = useTranslations("shell");
  const { user } = useCurrentUser();
  return (
    <header className="relative z-40 flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-b border-gray-200 bg-white px-4 py-2.5 md:px-7">
      <div className="flex items-center gap-2.5">
        <img src="/applire-icon.png" alt={tShell("appName")} className="h-[34px] w-[34px] rounded-[9px] object-contain" />
        {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx -- brand name not translated */}
        <span aria-hidden="true" className="hidden font-heading text-base font-extrabold text-primary md:inline">Applire</span>
      </div>
      <ol
        aria-label={t("pathLabel")}
        className="order-3 flex w-full gap-1.5 overflow-x-auto md:order-none md:w-auto md:gap-2"
      >
        {STEPS.map((key, i) => (
          <li
            key={key}
            aria-current={i === 0 ? "step" : undefined}
            className={cn(
              "shrink-0 whitespace-nowrap rounded-full px-[9px] py-[5px] text-[11px] font-semibold md:px-[13px] md:text-xs",
              i === 0 ? "bg-primary text-white" : "bg-surface-container text-gray-600",
            )}
          >
            {tFlow(key)}
          </li>
        ))}
      </ol>
      <div className="flex items-center gap-3.5 md:gap-[18px]">
        <button
          type="button"
          data-testid="start-later"
          onClick={onLater}
          className="inline-flex min-h-11 items-center text-sm font-medium text-teal underline underline-offset-[3px] hover:text-primary"
        >
          {t("later")}
        </button>
        <UserMenu triggerClassName="flex h-10 w-10 cursor-pointer items-center justify-center rounded-full bg-surface-container-high text-sm font-bold text-primary">
          <span>{(avatarInitials(null, user?.email) || tShell("topbarUserInitial")).slice(0, 1)}</span>
        </UserMenu>
      </div>
    </header>
  );
}
