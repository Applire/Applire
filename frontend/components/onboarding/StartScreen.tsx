// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useEffect, useRef } from "react";
import { cn } from "@/lib/utils";

/**
 * One screen of the guided start: a title, a sentence, one main action. On a
 * phone the action stays at the lower edge, where the thumb is.
 */
export function StartScreen({ title, lead, children, actions, testId }: {
  title: string;
  lead: string;
  children: React.ReactNode;
  actions?: React.ReactNode;
  testId: string;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const first = useRef(true);
  // A new screen replaces the old one without a page load: say so to a screen
  // reader, and start at the top.
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    heading.current?.focus();
  }, [title]);
  return (
    <main data-testid={testId} className="flex w-full flex-1 flex-col">
      <div className="mx-auto flex w-full max-w-[680px] flex-col gap-[18px] px-4 pb-8 pt-6 md:gap-6 md:px-6 md:pb-12 md:pt-14">
        <div className="flex flex-col gap-2">
          <h1
            ref={heading}
            tabIndex={-1}
            className="text-balance font-heading text-2xl font-extrabold leading-tight tracking-[-0.01em] text-on-surface outline-none md:text-[30px]"
          >
            {title}
          </h1>
          <p className="text-pretty text-sm leading-[1.55] text-on-surface-variant md:text-[15px]">{lead}</p>
        </div>
        {children}
      </div>
      {actions && (
        <div
          className={cn(
            "sticky bottom-0 mt-auto flex w-full flex-col-reverse items-stretch gap-1 border-t border-gray-200 bg-white px-4 py-3",
            "md:static md:mx-auto md:-mt-6 md:max-w-[680px] md:flex-row md:items-center md:justify-between md:border-0 md:bg-transparent md:px-6 md:py-0 md:pb-12",
          )}
        >
          {actions}
        </div>
      )}
    </main>
  );
}
