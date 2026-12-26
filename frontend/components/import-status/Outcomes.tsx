// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { PROFILE_HEALTH_HREF } from "@/components/gaps/ProfileDecisionsCard";
import { RequestRefused, compareAgain, resultHref, type Comparison, type ImportStatus } from "@/lib/import-status";
import { cn } from "@/lib/utils";
import { useRefusalReason } from "./refusal";
import { StateIcon } from "./StateIcon";
import { primaryButton, secondaryButton } from "./FileRows";

function Outcome({ title, body, action, testId, first }: {
  title: string;
  body?: string | null;
  action?: React.ReactNode;
  testId: string;
  first: boolean;
}) {
  return (
    <div
      data-testid={testId}
      className={cn(
        "flex flex-wrap items-center justify-between gap-x-5 gap-y-2.5",
        !first && "border-t border-surface-container-high pt-4",
      )}
    >
      <div className="min-w-0 flex-[1_1_260px]">
        <p className="text-sm font-bold text-on-surface">{title}</p>
        {body && <p className="mt-0.5 text-[13px] leading-normal text-on-surface-variant">{body}</p>}
      </div>
      {action}
    </div>
  );
}

/** What came of the files: the comparisons and the contradictions to settle. */
export function ImportOutcomes({ status, onChanged }: {
  status: ImportStatus;
  onChanged: () => Promise<void> | void;
}) {
  const t = useTranslations("importStatus");
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refusal = useRefusalReason();
  const waitsForPerson = status.files.some((f) => f.state === "question");
  const shown = status.comparisons.filter((c) => c.state !== "waiting" && c.state !== "no_profile");
  const waiting = status.comparisons.some((c) => c.state === "waiting");

  async function again(c: Comparison) {
    setBusy(c.job_id);
    setError(null);
    try {
      await compareAgain(c.job_id);
    } catch (e) {
      // A refusal opens its dialog; the line keeps the reason.
      setError(refusal(e instanceof RequestRefused ? e.code : null) ?? t("actionFailed"));
    }
    await onChanged();
    setBusy(null);
  }

  const full = "w-full sm:w-auto";
  return (
    <>
      {waiting && waitsForPerson && (
        <p data-testid="comparison-waits-for-answer" className="text-[13px] text-on-surface-variant">
          {t("waitsForAnswer")}
        </p>
      )}
      {shown.map((c, i) => {
        const title = c.role_title || t("untitled");
        if (c.state === "ready")
          return (
            <Outcome key={c.job_id} testId="comparison-ready" first={i === 0} title={t("readyTitle", { title })}
              body={
                c.requirements_total
                  ? t("readyBody", {
                      covered: c.requirements_covered ?? 0,
                      total: c.requirements_total,
                      open: c.requirements_open ?? 0,
                    })
                  : null
              }
              action={
                <button type="button" className={cn(primaryButton, full)} onClick={() => router.push(resultHref(status, c))}>
                  {t("readyAction")}
                </button>
              }
            />
          );
        if (c.state === "failed") {
          const reason = refusal(c.error_code);
          return (
            <Outcome key={c.job_id} testId="comparison-failed" first={i === 0} title={t(reason ? "refusedTitle" : "failedTitle", { title })}
              body={error ?? reason ?? t("failedBody")}
              action={
                <button type="button" disabled={busy !== null} className={cn(secondaryButton, full)} onClick={() => void again(c)}>
                  {t("failedAction")}
                </button>
              }
            />
          );
        }
        return (
          <Outcome key={c.job_id} testId="comparison-running" first={i === 0} title={t("runningTitle", { title })}
            action={<StateIcon state="active" />} />
        );
      })}
      {!status.active && status.conflicts > 0 && (
        <Outcome testId="import-conflicts" first={shown.length === 0} title={t("conflictsTitle", { count: status.conflicts })}
          body={status.conflicts_on_end_date ? t("conflictsExample") : null}
          action={
            <button type="button" className={cn(secondaryButton, "min-h-12", full)} onClick={() => router.push(PROFILE_HEALTH_HREF)}>
              {t("conflictsAction")}
            </button>
          }
        />
      )}
    </>
  );
}
