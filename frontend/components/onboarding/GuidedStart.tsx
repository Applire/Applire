// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { LegalFooter } from "@/components/legal/LegalFooter";
import { resultHref, type GuidedStep, type ImportStatus } from "@/lib/import-status";
import { guardedNavigate } from "@/components/document/useUnsavedDraftGuard";
import { keepSharedPosting, rememberLater } from "@/lib/guided-start";
import { FilesScreen } from "./FilesScreen";
import { JobScreen } from "./JobScreen";
import { ReadingScreen } from "./ReadingScreen";
import { StartHeader } from "./StartHeader";

const askedApplication = () => new URLSearchParams(window.location.search).get("application");

/**
 * The guided start (#887, ruling R2-1): one screen, one action. Which screen is
 * the server's answer, so a reload or another device lands on the same one.
 */
export function GuidedStart({ status, refresh, onStatus }: {
  status: ImportStatus;
  refresh: () => Promise<void>;
  onStatus: (status: ImportStatus) => void;
}) {
  const router = useRouter();
  const [last, setLast] = useState<GuidedStep | null>(status.guided_step);
  if (status.guided_step && status.guided_step !== last) setLast(status.guided_step);
  // The server ends the start when the comparison is done; a person who is
  // looking at the reading screen still gets its result there.
  const [asked, setAsked] = useState(askedApplication);
  const postings = status.waiting_postings;
  // A card without a profile leads here. Files that are still open come first.
  const open = status.active || status.files.some((f) => f.state === "question");
  const chosen = open ? undefined : postings.find((p) => p.application_id === asked);
  const step = chosen ? "files" : (status.guided_step ?? (last === "reading" ? "reading" : null));
  const posting = chosen ?? postings.find((p) => p.flow_id !== null);

  const finished = step === "reading" ? status.comparisons.find((c) => c.state === "ready") : undefined;
  const goTo =
    step === null
      ? "/dashboard"
      : finished && !status.needs_answer && !status.active
        ? resultHref(status, finished)
        : null;
  useEffect(() => {
    if (goTo) router.replace(goTo);
  }, [goTo, router]);

  useEffect(() => keepSharedPosting(), []);

  async function uploaded(taken: number) {
    await refresh();
    if (taken > 0) setAsked(null); // from here the server says where the files stand
  }

  function later() {
    // Files that are chosen and not uploaded are asked about first (FilesScreen).
    guardedNavigate("/dashboard", (href) => {
      rememberLater();
      router.push(href);
    });
  }

  return (
    <div className="flex min-h-dvh flex-col bg-surface-dim" data-testid="guided-start" data-step={step ?? "done"}>
      <StartHeader onLater={later} />
      {step === "files" && <FilesScreen posting={posting} onUploaded={uploaded} onStatus={onStatus} />}
      {(step === "job" || step === "job_without_cv") && (
        <JobScreen key={step} status={status} onChanged={refresh} onStatus={onStatus} withoutCv={step === "job_without_cv"} />
      )}
      {step === "reading" && <ReadingScreen status={status} onChanged={refresh} onDashboard={later} />}
      {/* ADR-097 am. 2026-12-11: the operator's legal links, as in the shell. */}
      <LegalFooter />
    </div>
  );
}
