// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { linkButton } from "@/components/import-status/FileRows";
import { fetchImportStatus, openQuestions, type WaitingPosting } from "@/lib/import-status";

/** "Keinen Lebenslauf zur Hand?" and what happens then. */
export function NoCv({ disabled, onChoose }: { disabled: boolean; onChoose: () => void }) {
  const t = useTranslations("start");
  return (
    <div className="flex flex-col items-center text-center">
      <button type="button" data-testid="no-cv-button" disabled={disabled} className={linkButton} onClick={onChoose}>
        {t("noCv")}
      </button>
      <p className="text-[13px] leading-[1.55] text-on-surface-variant">{t("noCvBody")}</p>
    </div>
  );
}

/** The same way out on the files step of an application, while there is no profile. */
export function NoCvInFlow({ flowId, disabled }: { flowId: string; disabled: boolean }) {
  const t = useTranslations("start");
  const router = useRouter();
  const [posting, setPosting] = useState<WaitingPosting | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    fetchImportStatus()
      .then((s) => alive && setPosting(s.waiting_postings.find((p) => p.flow_id === flowId) ?? null))
      .catch(() => undefined); // the upload stays the way on
    return () => {
      alive = false;
    };
  }, [flowId]);

  async function choose(jobId: string) {
    setBusy(true);
    setFailed(false);
    try {
      router.push(await openQuestions(jobId, flowId));
    } catch {
      setFailed(true);
      setBusy(false);
    }
  }

  if (!posting) return null;
  return (
    <div className="mt-5">
      <NoCv disabled={busy || disabled} onChoose={() => void choose(posting.job_id)} />
      {failed && <p role="alert" className="mt-2 text-center text-[13px] text-[#a32d2d]">{t("questionsFailed")}</p>}
    </div>
  );
}
