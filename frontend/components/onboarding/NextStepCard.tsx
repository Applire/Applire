// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import type { GuidedStep } from "@/lib/import-status";

/** The dashboard of a person who left the guided start: how it goes on. */
export function NextStepCard({ step }: { step: Exclude<GuidedStep, "reading"> }) {
  const t = useTranslations("start");
  const files = step === "files";
  return (
    <section
      data-testid="next-step-card"
      className="mb-5 flex flex-wrap items-center justify-between gap-x-5 gap-y-3.5 rounded-[14px] bg-primary px-6 py-5 text-white"
    >
      <div className="min-w-0 flex-[1_1_300px]">
        <h2 className="font-heading text-lg font-extrabold leading-snug">{t(files ? "nextFilesTitle" : "nextJobTitle")}</h2>
        <p className="mt-1 text-sm leading-normal text-[#dce1ff]">
          {t(files ? "nextFilesBody" : step === "job" ? "nextJobBody" : "nextJobBodyNoCv")}
        </p>
      </div>
      <Link
        href="/"
        data-testid="next-step-action"
        className="inline-flex min-h-12 w-full items-center justify-center rounded-xl bg-white px-[22px] text-sm font-bold text-primary hover:bg-surface-container sm:w-auto"
      >
        {t(files ? "nextFilesAction" : "nextJobAction")}
      </Link>
    </section>
  );
}
