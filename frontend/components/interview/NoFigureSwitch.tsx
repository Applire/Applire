"use client";

// Copyright (C) 2026 Tobias Rosenbaum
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

/**
 * #856 (founder RULING M-5a) — the "no figure" switch under a gap question, and
 * the receipt a turn sent with it gets. Shared by the interview page and the
 * gap view's per-gap answer; whether the chip shows at all is the backend's word
 * (`no_figure_allowed === true`), never derived here.
 */
import { Check } from "lucide-react";
import { useTranslations } from "next-intl";
import { cn } from "@/lib/utils";

/** `no_figure_recorded` on a turn's response. */
export interface NoFigureRecorded {
  recorded: boolean;
  works: string[];
  reason: string | null;
}

/** The toggle chip left of Send; `aria-pressed` carries the on/off state. */
export function NoFigureChip({
  pressed,
  onToggle,
  disabled = false,
  className,
}: {
  pressed: boolean;
  onToggle: () => void;
  disabled?: boolean;
  className?: string;
}) {
  const t = useTranslations("interview.noFigure");
  return (
    <button
      type="button"
      data-testid="no-figure-chip"
      aria-pressed={pressed}
      disabled={disabled}
      onClick={onToggle}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs transition-colors",
        "disabled:cursor-not-allowed disabled:opacity-50",
        pressed
          ? "border-primary bg-primary text-white"
          : "border-outline-variant bg-surface-container text-on-surface hover:bg-primary-container",
        className,
      )}
    >
      {pressed && <Check aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />}
      <span>{t("toggle")}</span>
    </button>
  );
}

/** The receipt sentence for a turn sent with the chip on. */
export function NoFigureReceiptLine({
  receipt,
  className,
  live = false,
}: {
  receipt: NoFigureRecorded | null | undefined;
  className?: string;
  live?: boolean;
}) {
  const t = useTranslations("interview.noFigure");
  // MD-GB11 (1): "asked" — the switch put held lines to the person; the
  // question that follows is the whole answer, so no receipt line.
  if (!receipt || (!receipt.recorded && receipt.reason === "asked")) return null;
  return (
    <p
      data-testid="no-figure-receipt"
      data-recorded={receipt.recorded ? "true" : "false"}
      role={live ? "status" : undefined}
      className={cn("text-xs leading-relaxed text-on-surface-variant", className)}
    >
      {receipt.recorded ? t("noted") : receipt.reason === "figure_in_answer" ? t("notNotedFigure") : t("notNoted")}
    </p>
  );
}

/** #856 — family 8, "no figure for this work, shall I note that?" (``context.kind``).
 *  Its card carries no merge sub-line: it is a yes/no about one note. */
export function isNoFigureConfirmation(confirmation: { context?: Record<string, unknown> }): boolean {
  return confirmation.context?.kind === "no_figure";
}
