// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { Check, HelpCircle, X } from "lucide-react";

export type IconState = "done" | "active" | "waiting" | "failed" | "question";

/** The round mark in front of a row. Decorative: the row says its state in words. */
export function StateIcon({ state }: { state: IconState }) {
  if (state === "done")
    return (
      <span aria-hidden="true" className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary text-white">
        <Check className="h-3 w-3" strokeWidth={3} />
      </span>
    );
  if (state === "failed")
    return (
      <span aria-hidden="true" className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[#b93636] text-white">
        <X className="h-3 w-3" strokeWidth={3} />
      </span>
    );
  if (state === "question")
    return <HelpCircle aria-hidden="true" className="h-5 w-5 shrink-0 text-gold-dim" />;
  if (state === "active")
    return (
      <span
        aria-hidden="true"
        className="h-5 w-5 shrink-0 animate-spin rounded-full border-[3px] border-[#e6d9a3] border-t-gold-dim"
      />
    );
  return <span aria-hidden="true" className="h-5 w-5 shrink-0 rounded-full border-2 border-outline-variant" />;
}
