"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// Hazelnut build 5 (UAT-1, U-3/U-3b; ADR-099 cl. 11) — one open conflict as a
// card with its closed answer set. The outcomes are the backend's
// (`current_conflict.outcomes`: list → keep current · take new · keep both ·
// combine; a role entry's scalar → three; other scalars → two). "Combine" asks
// the model for ONE sentence built only from the two items; the candidate
// confirms or edits it before anything is written (no write without
// confirmation), and when no proposal can be made the option disappears.
// When the two give DIFFERENT values for one thing (ADR-099 am. 2026-11-02,
// M-1c), "Combine" first asks which is right — or both — and the sentence is
// built from that answer.
//
// Values are quoted with the reader's own quotation marks and wrap in full —
// U-3b: English '…' inside German text and a chip cut off mid-word.

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { conflictSourceLabel, conflictValueText, describeConflict } from "@/lib/conflict-display";
import {
  type ConflictOutcome,
  type CurrentConflict,
  type MergeChoice,
  type MergeStep,
  visibleOutcomes,
} from "@/lib/profile-review";

/** A role entry's "keep both" is "two different positions" — the F4/#73 words. */
const ROLE_ENTRY_SECTIONS = new Set(["work_experience", "volunteer_activities"]);

export interface ConflictCardProps {
  conflict: CurrentConflict;
  busy: boolean;
  /** No merge proposal could be made for THIS conflict. */
  mergeUnavailable: boolean;
  onOutcome: (outcome: Exclude<ConflictOutcome, "merge">) => void;
  /** Ask for a proposal (with the pick on an earlier value question); resolves
   *  to the text, a value question, or null when no merge is offered. */
  onRequestMerge: (choice?: MergeChoice) => Promise<MergeStep | null>;
  onConfirmMerge: (text: string) => void;
}

function LanguageTag({
  language,
  t,
}: {
  language?: "de" | "en" | null;
  t: (key: string) => string;
}) {
  if (!language) return null;
  return (
    <span
      data-testid={`conflict-language-${language}`}
      className="shrink-0 rounded-full bg-white/70 px-2 py-0.5 text-xs font-semibold text-primary"
    >
      {t(`language.${language}`)}
    </span>
  );
}

export function ConflictCard({
  conflict,
  busy,
  mergeUnavailable,
  onOutcome,
  onRequestMerge,
  onConfirmMerge,
}: ConflictCardProps) {
  const t = useTranslations("profileReview");
  const tHealth = useTranslations("health");
  const tProfile = useTranslations("profile");
  const [mergeText, setMergeText] = useState<string | null>(null);
  const [question, setQuestion] = useState<[string, string] | null>(null);
  const [proposing, setProposing] = useState(false);

  const isDegree = conflict.section === "education" && conflict.field === "degree";
  // "<degree> @ <school>": the degree is what the two values below dispute.
  const school = isDegree ? conflict.entity_label?.split(" @ ").at(-1) : null;
  const heading = school
    ? t("degreeHeading", { school })
    : describeConflict(conflict, tHealth, tProfile).heading;
  const source =
    conflictSourceLabel(tProfile, conflict.incoming_source) || tHealth("conflictSourceUnknown");
  const isRoleScalar =
    conflict.shape === "scalar" && ROLE_ENTRY_SECTIONS.has(conflict.section ?? "");
  // While the value question is open, its answers replace "Combine".
  const outcomes = visibleOutcomes(conflict, mergeUnavailable).filter(
    (o) => !(o === "merge" && question !== null),
  );

  const startMerge = async (choice?: MergeChoice) => {
    setProposing(true);
    try {
      const step = await onRequestMerge(choice);
      setQuestion(step?.kind === "question" ? step.values : null);
      if (step?.kind === "text") setMergeText(step.text);
    } finally {
      setProposing(false);
    }
  };

  const label = (o: ConflictOutcome) =>
    o === "keep_both" && isRoleScalar
      ? t("keepBoth")
      : o === "keep_both" && isDegree
        ? t("keepBothDegree")
        : t(`outcome.${o}`);
  const hint = (o: ConflictOutcome) => {
    if (o === "same_two_languages") return t("outcomeHint.same_two_languages");
    if (o === "keep_both" && isDegree) return t("keepBothDegreeHint");
    if (o === "keep_both" && isRoleScalar) return t("keepBothHint");
    // A scalar's two values replace each other; the list hints talk of points.
    return conflict.shape === "list" ? t(`outcomeHint.${o}`) : null;
  };

  return (
    <div
      data-testid="conflict-card"
      className="flex flex-col gap-3 rounded-xl border border-outline-variant bg-white p-4"
    >
      <span className="w-fit rounded-full bg-warning-container px-2 py-0.5 text-[11px] font-semibold text-on-surface">
        {tHealth("threadConflict")}
      </span>
      <p className="text-sm font-semibold text-on-surface" data-testid="conflict-card-heading">
        {heading}
      </p>

      {mergeText === null ? (
        <>
          <p className="text-sm text-on-surface-variant">
            {conflict.shape === "list"
              ? t("conflictIntro", { source })
              : isDegree
                ? t("conflictIntroDegree", { source: t("quoted", { value: source }) })
                : t("conflictIntroScalar", { source })}
          </p>
          <div className="flex items-center justify-between gap-3 rounded-lg bg-surface-container px-3 py-2 text-sm text-on-surface">
            <div className="min-w-0">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-on-surface-variant">
                {t("currentLabel")}
              </p>
              <p data-testid="conflict-card-current" className="break-words">
                {t("quoted", { value: conflictValueText(tHealth, conflict.field, conflict.existing_value_display) })}
              </p>
            </div>
            <LanguageTag language={conflict.existing_language} t={t} />
          </div>
          <div className="flex items-center justify-between gap-3 rounded-lg bg-surface-container px-3 py-2 text-sm text-on-surface">
            <div className="min-w-0">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-on-surface-variant">
                {t("incomingLabel", { source })}
              </p>
              <p data-testid="conflict-card-incoming" className="break-words">
                {t("quoted", { value: conflictValueText(tHealth, conflict.field, conflict.incoming_value_display) })}
              </p>
            </div>
            <LanguageTag language={conflict.incoming_language} t={t} />
          </div>
          {question !== null && !mergeUnavailable && (
            <div
              data-testid="conflict-merge-question"
              className="flex flex-col gap-2 rounded-lg border border-outline-variant bg-surface-container px-3 py-2"
            >
              <p className="text-sm text-on-surface">{t("mergeQuestion")}</p>
              <div className="flex flex-wrap gap-2">
                {question.map((value, i) => (
                  <Button
                    key={value}
                    type="button"
                    variant="outline"
                    data-testid={`conflict-merge-question-value-${i}`}
                    disabled={busy || proposing}
                    className="h-auto min-h-9 whitespace-normal bg-white py-1.5 text-left"
                    onClick={() =>
                      void startMerge({ kind: "value", value, other: question[1 - i] })
                    }
                  >
                    {value}
                  </Button>
                ))}
              </div>
              <Button
                type="button"
                variant="outline"
                data-testid="conflict-merge-question-both"
                disabled={busy || proposing}
                className="h-auto min-h-9 w-fit whitespace-normal bg-white py-1.5 text-left"
                onClick={() => void startMerge({ kind: "both", values: question })}
              >
                {proposing ? t("mergeLoading") : t("mergeQuestionBoth")}
              </Button>
            </div>
          )}
          {mergeUnavailable && conflict.outcomes.includes("merge") && (
            <p
              data-testid="conflict-merge-unavailable"
              className="rounded-lg border border-outline-variant bg-surface-container px-3 py-2 text-sm text-on-surface"
            >
              {t("mergeUnavailable")}
            </p>
          )}
          <div className="flex flex-col gap-2">
            {outcomes.map((o) => {
              const h = hint(o);
              return (
                <Button
                  key={o}
                  type="button"
                  variant="outline"
                  data-testid={`conflict-outcome-${o}`}
                  disabled={busy || proposing}
                  className="h-auto min-h-10 w-full flex-col items-start justify-start gap-0.5 whitespace-normal py-2 text-left"
                  onClick={() => (o === "merge" ? void startMerge() : onOutcome(o))}
                >
                  <span className="text-sm font-semibold text-on-surface">
                    {o === "merge" && proposing ? t("mergeLoading") : label(o)}
                  </span>
                  {h && <span className="text-xs font-normal text-on-surface-variant">{h}</span>}
                </Button>
              );
            })}
          </div>
        </>
      ) : (
        <div data-testid="conflict-merge-step" className="flex flex-col gap-3">
          <p className="text-sm font-semibold text-on-surface">{t("mergeTitle")}</p>
          <p className="text-sm text-on-surface-variant">{t("mergeLead")}</p>
          <label className="sr-only" htmlFor="conflict-merge-text">
            {t("mergeTextLabel")}
          </label>
          <textarea
            id="conflict-merge-text"
            data-testid="conflict-merge-text"
            className="min-h-[96px] w-full resize-y rounded-md border border-outline-variant bg-white px-3 py-2 text-sm text-on-surface focus:border-teal focus:outline-none focus:ring-2 focus:ring-teal/20"
            value={mergeText}
            onChange={(e) => setMergeText(e.target.value)}
            disabled={busy}
          />
          <p className="text-xs text-on-surface-variant">{t("mergeKeepsOriginals")}</p>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              data-testid="conflict-merge-confirm"
              disabled={busy || mergeText.trim() === ""}
              onClick={() => onConfirmMerge(mergeText.trim())}
            >
              {t("mergeConfirm")}
            </Button>
            <Button
              type="button"
              variant="ghost"
              data-testid="conflict-merge-back"
              disabled={busy}
              onClick={() => setMergeText(null)}
            >
              {t("mergeBack")}
            </Button>
          </div>
          <details className="text-xs text-on-surface-variant">
            <summary>{t("mergeSources")}</summary>
            <p className="mt-1.5 rounded-lg bg-surface-container px-3 py-2 text-sm text-on-surface">
              {t("quoted", { value: conflictValueText(tHealth, conflict.field, conflict.existing_value_display) })}
            </p>
            <p className="mt-1.5 rounded-lg bg-surface-container px-3 py-2 text-sm text-on-surface">
              {t("quoted", { value: conflictValueText(tHealth, conflict.field, conflict.incoming_value_display) })}
            </p>
          </details>
        </div>
      )}
    </div>
  );
}
