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


import { use, useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { ReadingScreen } from "@/components/onboarding/ReadingScreen";
import { ImportOutcomes } from "@/components/import-status/Outcomes";
import { STEP_ROUTE } from "@/lib/flow-routing";
import { resultHref, useImportStatus } from "@/lib/import-status";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");
const POLL_MS = 2500;

interface FlowState {
  current_step: string;
  job_id?: string | null;
  available_actions?: { next?: string };
}

/**
 * Entry-point page for /flow/[flowId], shown at the jd_analysis step (the
 * layout sends every other step to its own route).
 *
 * The comparison is the server's work (ADR-109): this page orders it, shows
 * what it waits for, and goes on when the flow has moved.
 */
export default function FlowIndexPage({
  params,
}: {
  params: Promise<{ flowId: string }>;
}) {
  const { flowId } = use(params);
  const router = useRouter();
  const t = useTranslations("flow");
  const { status, refresh } = useImportStatus({ pollMs: POLL_MS });
  const [ordered, setOrdered] = useState(false);
  // Once across StrictMode's dev double-mount (Spaghettieis UAT 2026-07-13).
  const started = useRef(false);

  const readFlow = useCallback(async (): Promise<FlowState | null> => {
    const res = await fetch(`${API_BASE}/api/flow/${flowId}/state`);
    return res.ok ? ((await res.json()) as FlowState) : null;
  }, [flowId]);

  const goOn = useCallback(
    (state: FlowState): boolean => {
      const segment = STEP_ROUTE[state.current_step];
      if (!segment) return false;
      router.replace(`/flow/${flowId}/${segment}`);
      return true;
    },
    [flowId, router],
  );

  useEffect(() => {
    async function start() {
      try {
        const state = await readFlow();
        if (state && goOn(state)) return;
        const next = state?.available_actions?.next;
        // #789 L23: a flow with no job has nothing to compare.
        let waits = false;
        if (state?.job_id) {
          const res = await fetch(`${API_BASE}/api/job/${state.job_id}/gap-jobs`, { method: "POST" });
          // Refused without a profile (no key yet, say): the import step says why.
          if (!res.ok && next !== "cv_import") throw new Error(`HTTP ${res.status}`);
          waits = res.ok && ((await res.json()) as { waits_for_files?: boolean }).waits_for_files === true;
        }
        if (next === "cv_import" && !waits) {
          // No profile, and nobody's file is being read: the import step.
          const advanced = await fetch(`${API_BASE}/api/flow/${flowId}/advance`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ step: "cv_import" }),
          });
          if (advanced.ok && goOn((await advanced.json()) as FlowState)) return;
        } else if (state?.job_id) {
          await refresh();
          setOrdered(true);
          return;
        }
      } catch {
        // refused or unreachable: fall through to the dashboard
      }
      router.replace("/");
    }
    if (!started.current) {
      started.current = true;
      void start();
    }
  }, [flowId, goOn, readFlow, refresh, router]);

  const mine = status?.comparisons.find((c) => c.flow_id === flowId);
  const failed = mine?.state === "failed";
  useEffect(() => {
    if (!ordered || failed) return;
    const id = setInterval(() => {
      void readFlow()
        .then((state) => {
          if (state && STEP_ROUTE[state.current_step] === "gaps" && status && mine)
            router.replace(resultHref(status, mine));
          else if (state) goOn(state);
        })
        .catch(() => undefined);
    }, POLL_MS);
    return () => clearInterval(id);
  }, [ordered, failed, readFlow, goOn, status, mine, router]);

  if (!ordered || !status)
    return (
      <div className="flex min-h-[40vh] items-center justify-center text-sm text-gray-600">{t("starting")}</div>
    );

  const own = { ...status, comparisons: mine ? [mine] : [] };
  if (status.active || status.needs_answer)
    return <ReadingScreen status={own} onChanged={refresh} onDashboard={() => router.push("/dashboard")} />;
  return (
    <main className="mx-auto w-full max-w-[680px] px-4 py-14">
      <div role="status" className="rounded-[14px] border border-outline-variant bg-white px-6 py-5">
        {mine ? <ImportOutcomes status={{ ...own, conflicts: 0 }} onChanged={refresh} /> : t("starting")}
      </div>
    </main>
  );
}
