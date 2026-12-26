"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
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
 * #890 (RULING small-1 = C, small-4 = A): the two closed answers of a question,
 * and the receipt of a clicked "Trifft nicht zu". One click is a no to every
 * requirement the question names, so the receipt lists each and lets the person
 * take back a single one.
 */

import { useState } from "react";
import { useTranslations } from "next-intl";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export type ClosedAnswer = "does_not_apply" | "skip";

export interface ClosedAnswerRecorded {
  answer: ClosedAnswer;
  concepts?: string[];
}

const LINK =
  "inline-flex min-h-[44px] items-center text-sm font-medium text-teal underline underline-offset-[3px] hover:text-primary disabled:cursor-not-allowed disabled:opacity-40";

export function ClosedAnswerButtons({
  offered,
  disabled,
  onAnswer,
}: {
  offered: ClosedAnswer[];
  disabled: boolean;
  onAnswer: (answer: ClosedAnswer) => void;
}) {
  const t = useTranslations("interview");
  if (offered.length === 0) return null;
  return (
    <div className="flex items-center gap-x-5">
      {(["does_not_apply", "skip"] as const)
        .filter((a) => offered.includes(a))
        .map((a) => (
          <button
            key={a}
            type="button"
            data-testid={a === "skip" ? "skip-button" : "does-not-apply-button"}
            className={LINK}
            disabled={disabled}
            title={disabled ? t("closedNeedsEmpty") : undefined}
            onClick={() => onAnswer(a)}
          >
            {t(a === "skip" ? "skipQuestion" : "doesNotApply")}
          </button>
        ))}
    </div>
  );
}

export function ClosedNoReceipt({
  sessionId,
  concepts,
  requirements = {},
  busy = false,
  onTakenBack,
}: {
  sessionId: string;
  concepts: string[];
  /** RULINGS F-3, RP-1 — the requirements a no closes, where its own name does not
   *  say them all: listed under it, because taking it back reopens them all. */
  requirements?: Record<string, string[]>;
  busy?: boolean;
  /** `whole`: nothing of that click is recorded any more. */
  onTakenBack?: (whole: boolean) => void;
}) {
  const t = useTranslations("interview");
  // concept → whether its question comes again in this interview
  const [takenBack, setTakenBack] = useState<Record<string, boolean>>({});
  const [running, setRunning] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  async function takeBack(concept: string) {
    setRunning(concept);
    setFailed(false);
    try {
      const res = await fetch(`${API_BASE}/api/session/${sessionId}/take-back-no`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ concept }),
      });
      if (!res.ok) throw new Error(String(res.status));
      const body = (await res.json()) as { asked_again?: boolean; remaining?: string[] };
      setTakenBack((prev) => ({ ...prev, [concept]: body.asked_again === true }));
      onTakenBack?.((body.remaining ?? []).length === 0);
    } catch {
      setFailed(true);
    } finally {
      setRunning(null);
    }
  }

  return (
    <div
      data-testid="closed-no-receipt"
      role="status"
      className="mb-3 rounded-xl border border-outline-variant bg-white px-4 py-3 text-sm text-on-surface"
    >
      <p className="text-on-surface-variant">{t("closedNoRecorded")}</p>
      <ul>
        {concepts.map((concept) => (
          <li
            key={concept}
            data-testid="closed-no-item"
            className="flex min-h-[44px] items-center justify-between gap-x-4"
          >
            {concept in takenBack ? (
              <span className="text-on-surface-variant">
                {t("closedNoTakenBack", { concept })}
                {takenBack[concept] && <span className="block text-xs">{t("closedNoAskedAgain")}</span>}
              </span>
            ) : (
              <>
                <span className="min-w-0 flex-1 break-words py-1">
                  <span className="font-semibold">{concept}</span>
                  {requirements[concept]?.length > 0 && (
                    <span data-testid="closed-no-requirements" className="block text-on-surface-variant">
                      {t("closedNoCloses", { list: requirements[concept].join(", ") })}
                    </span>
                  )}
                </span>
                <button
                  type="button"
                  className={`${LINK} shrink-0`}
                  aria-label={t("closedNoTakeBackLabel", { concept })}
                  disabled={busy || running !== null}
                  onClick={() => void takeBack(concept)}
                >
                  {t("closedNoTakeBack")}
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
      {failed && (
        <p role="alert" className="mt-1 text-critical">
          {t("closedNoTakeBackFailed")}
        </p>
      )}
    </div>
  );
}
