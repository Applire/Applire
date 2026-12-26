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


import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { formatUiDate } from "@/lib/format-date";
import { AppTopbar } from "@/components/shell/AppTopbar";
import { AvailabilityReminderCard } from "@/components/dashboard/AvailabilityReminderCard";
import { ImportCard } from "@/components/import-status/ImportCard";
import { UpgradeNotice } from "@/components/dashboard/UpgradeNotice";
import { InstanceSignal } from "@/components/dashboard/InstanceSignal";
import { QuickTailorWidget } from "@/components/dashboard/QuickTailorWidget";
import { ProfileStrengthCard } from "@/components/dashboard/ProfileStrengthCard";
import { DashboardApplicationCard } from "@/components/dashboard/DashboardApplicationCard";
import { NextStepCard } from "@/components/onboarding/NextStepCard";
import { choseLater, clearSharedPosting, hasSharedPosting } from "@/lib/guided-start";
import { RequestRefused, accepted, compareAgain, importSignature, useImportStatus } from "@/lib/import-status";
import { firstNameOf } from "@/lib/display-name";
import { USER_STATUS_OPTIONS, countByUserStatus, splitCancelled } from "@/lib/user-status";
import { patchApplicationStatus } from "@/lib/api/applications";
import { cn } from "@/lib/utils";
import type { StaleCVInfo } from "@/lib/stale-cv";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");
const MAX_CARDS = 6;

interface Application {
  id: string;
  job_analysis_id: string;
  role_title: string | null;
  company_name: string | null;
  workflow_status: string;
  user_status?: string;
  flow_session_id: string | null;
  updated_at: string;
  source_url?: string | null;
  submitted_cv_id?: string | null;
  submitted_cv_created_at?: string | null;
  stale_cv?: StaleCVInfo | null;
  /** Removal date of a cancelled application (US222, ADR-005 short clock). */
  expires_at?: string | null;
  /** E12-788:L21 read model — a letter is ready too (WP-F2). */
  cover_letter_ready?: boolean;
  /** ADR-109 — where the comparison with the posting stands. */
  comparison?: "waiting" | "running" | "ready" | "failed" | "no_profile" | null;
  comparison_error?: string | null;
  /** #891 — the gap view's number (0–1); null while there is none to show. */
  match_score?: number | null;
  match_inputs_changed?: boolean;
}

export default function DashboardPage() {
  const t = useTranslations("dashboard");
  const tStart = useTranslations("start");
  const locale = useLocale();
  const router = useRouter();
  const [applications, setApplications] = useState<Application[]>([]);
  const [userName, setUserName] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // Pipeline filter (E039/US218) — null = all statuses.
  const [statusFilter, setStatusFilter] = useState<string | null>(null);
  const { status: importStatus, refresh: refreshImport } = useImportStatus();
  const guidedStep = importStatus?.guided_step ?? null;
  const signature = importSignature(importStatus);
  // The strength card fetches for itself: remounted when a file was read.
  const [profileRefreshKey, setProfileRefreshKey] = useState(0);
  // The first screen is the guided start's own (ruling R2-1), unless the person
  // has just left it.
  // A shared posting belongs into its second screen, not into the hidden tools row.
  const toStart =
    (guidedStep === "files" && !choseLater()) ||
    (guidedStep !== null && guidedStep !== "reading" && hasSharedPosting());

  const load = useCallback(async () => {
    try {
      const [appsRes, profileRes] = await Promise.all([
        fetch(`${API_BASE}/api/applications`),
        fetch(`${API_BASE}/api/profile`),
      ]);
      if (appsRes.ok) {
        const d = await appsRes.json();
        setApplications(d.items ?? []);
      }
      if (profileRes.ok) {
        const d = await profileRes.json();
        setUserName(d.profile?.personal_info?.name ?? null);
      }
    } catch {
      // non-fatal
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // A file was read, or a comparison moved on: what the page shows is old.
  const seen = useRef<string | null>(null);
  useEffect(() => {
    if (importStatus === null) return;
    if (seen.current !== null && seen.current !== signature) {
      void load();
      setProfileRefreshKey((k) => k + 1);
    }
    seen.current = signature;
  }, [importStatus, signature, load]);

  useEffect(() => {
    if (toStart) router.replace(`/${window.location.search}`);
  }, [toStart, router]);

  // F-5 — with a profile the tools row has taken a shared posting over by now (its own
  // effect runs first): an address that still held it would hand it to whoever signs in
  // next in this tab. Not before the status is known: the start still needs it.
  const outsideStart = importStatus !== null && guidedStep === null;
  useEffect(() => {
    if (outsideStart) clearSharedPosting();
  }, [outsideStart]);

  /** #891: the comparison runs on the server (ADR-109); the card follows it from here. */
  async function handleStartComparison(app: Application): Promise<string | null> {
    let problem: string | null = null;
    try {
      // Starting an application is no model work and is never refused; the comparison's
      // own door is, and opens the dialog that says why.
      if (!app.flow_session_id)
        await accepted(fetch(`${API_BASE}/api/applications/${app.id}/start`, { method: "POST" }));
      await compareAgain(app.job_analysis_id);
    } catch (e) {
      problem = (e instanceof RequestRefused && e.code) || "failed";
    }
    // In this order: what changes after the status was read changes its signature.
    await refreshImport();
    await load();
    return problem;
  }

  function handleStatusChange(appId: string, userStatus: string) {
    setApplications((apps) =>
      apps.map((a) => (a.id === appId ? { ...a, user_status: userStatus } : a))
    );
  }

  async function handleRestore(appId: string) {
    try {
      await patchApplicationStatus(appId, "tracking");
      setApplications((apps) =>
        apps.map((a) => (a.id === appId ? { ...a, user_status: "tracking" } : a))
      );
    } catch {
      // non-fatal — the row simply stays in the cancelled section
    }
  }

  // #789 polish g — "MARCUS" from an all-caps CV header greets as "Marcus".
  const firstName = firstNameOf(userName);
  // US222: cancelled applications leave the active portfolio entirely — own
  // collapsed section below, excluded from counts, chips and the grid.
  const { active: activeApplications, cancelled: cancelledApplications } =
    splitCancelled(applications);
  const inProgress = activeApplications.filter((a) => a.workflow_status !== "none").length;
  const statusCounts = countByUserStatus(activeApplications);
  const visibleApplications = statusFilter
    ? activeApplications.filter((a) => (a.user_status ?? "tracking") === statusFilter)
    : activeApplications;

  if (toStart) return <div className="flex-1" data-testid="dashboard-to-start" aria-busy="true" />;

  return (
    <div className="flex flex-col flex-1 overflow-hidden">
      <AppTopbar mode="section" titleKey="shell.dashboard" />

      <main className="flex-1 overflow-y-auto px-4 md:px-8 py-5 md:py-7">
        {/* US310: the operator's surfaces sit above everything the candidate came
            here for. The version-jump notice renders only after an upgrade that
            changed something this environment does not set (or while the LLM debug
            log is on); on a normal day it renders nothing at all.
            WP-O1's OperatorPanel mounts directly below this line. */}
        {/* #694 (Epic C): admin-only one-line instance signal, only while degraded/down. */}
        <InstanceSignal />
        <UpgradeNotice />

        {/* A person in the guided start who left it: how it goes on, then the files. */}
        {guidedStep && (
          <>
            <div className="mb-5" data-testid="dashboard-guided">
              <h1 className="font-heading text-[22px] font-extrabold tracking-tight text-neutral-dark">{tStart("welcome")}</h1>
              {guidedStep !== "files" && <p className="mt-0.5 text-sm text-gray-600">{tStart("begun")}</p>}
            </div>
            {guidedStep !== "reading" && <NextStepCard step={guidedStep} />}
          </>
        )}
        {/* #888: each file, its state, what works meanwhile, what came of it. */}
        <ImportCard status={importStatus} onChanged={refreshImport} />

        {/* Page header */}
        {!guidedStep && <div className="mb-5">
          <h1 className="text-[22px] font-extrabold text-neutral-dark font-manrope tracking-tight">
            {firstName ? t("welcomeBackUser", { name: firstName }) : t("welcomeBack")}
          </h1>
          <p className="text-[13px] text-gray-500 mt-0.5">
            {t("activeApplicationsSubtitle", { count: inProgress })}
          </p>
        </div>}

        {/* Ruling V-4 (WP-F2): notice period missing / out of date —
            below the greeting, as mocked (f2/COPY.md). */}
        {!guidedStep && <AvailabilityReminderCard />}

        {/* #789 "Phone dashboard order": below md the applications a person
            came back for come first; Quick Tailor + Profile Strength follow.
            Desktop keeps the top row. */}
        {(!guidedStep || applications.length > 0) && <div className="flex flex-col">
        {!guidedStep && <div data-testid="dashboard-tools-row" className="order-2 mt-6 md:order-1 md:mt-0 md:mb-6 grid grid-cols-1 md:grid-cols-[1fr_260px] gap-4">
          <QuickTailorWidget />
          <ProfileStrengthCard key={profileRefreshKey} />
        </div>}

        <section data-testid="dashboard-applications" className="order-1 md:order-2">
        {/* Active applications */}
        <div className="flex items-center justify-between mb-3.5">
          <h2 className="text-[15px] font-extrabold text-neutral-dark font-manrope">
            {t("activeApplications", { count: activeApplications.length })}
          </h2>
          {activeApplications.length > MAX_CARDS && (
            <button
              onClick={() => router.push("/documents")}
              className="text-[12px] font-bold text-teal hover:underline"
            >
              {t("viewAllInDocuments")}
            </button>
          )}
        </div>

        {/* Pipeline filter chips (E039/US218) — only statuses that exist get a chip */}
        {activeApplications.length > 0 && (
          <div className="flex items-center gap-1.5 mb-3.5 flex-wrap" data-testid="status-filter-chips">
            <button
              onClick={() => setStatusFilter(null)}
              className={cn(
                "text-[11px] font-bold px-2.5 py-1 rounded-full border transition-colors",
                statusFilter === null
                  ? "bg-neutral-dark text-white border-neutral-dark"
                  : "bg-white text-gray-500 border-gray-200 hover:border-gray-400"
              )}
            >
              {t("filterAll", { count: activeApplications.length })}
            </button>
            {USER_STATUS_OPTIONS.filter((o) => statusCounts[o.value]).map((option) => (
              <button
                key={option.value}
                onClick={() =>
                  setStatusFilter((f) => (f === option.value ? null : option.value))
                }
                className={cn(
                  "text-[11px] font-bold px-2.5 py-1 rounded-full border transition-colors",
                  statusFilter === option.value
                    ? cn(option.className, "border-transparent")
                    : "bg-white text-gray-500 border-gray-200 hover:border-gray-400"
                )}
              >
                {t("filterStatusChip", {
                  label: t(option.labelKey),
                  count: statusCounts[option.value],
                })}
              </button>
            ))}
          </div>
        )}

        {loading ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
            {[...Array(4)].map((_, i) => (
              <div key={i} className="h-36 bg-white rounded-xl border border-gray-200 animate-pulse" />
            ))}
          </div>
        ) : activeApplications.length === 0 && cancelledApplications.length === 0 ? (
          <div className="flex items-center justify-center h-40 bg-white rounded-xl border border-dashed border-gray-300">
            <p className="text-[13px] text-gray-400">{t("noApplications")}</p>
          </div>
        ) : visibleApplications.length === 0 ? (
          <div className="flex items-center justify-center h-40 bg-white rounded-xl border border-dashed border-gray-300">
            <p className="text-[13px] text-gray-400">
              {statusFilter ? t("noApplicationsForFilter") : t("noApplications")}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5" data-testid="applications-grid">
            {visibleApplications.slice(0, MAX_CARDS).map((app) => (
              <DashboardApplicationCard
                key={app.id}
                applicationId={app.id}
                roleTitle={app.role_title}
                companyName={app.company_name}
                workflowStatus={app.workflow_status}
                userStatus={app.user_status}
                updatedAt={app.updated_at}
                sourceUrl={app.source_url}
                submittedCvId={app.submitted_cv_id}
                submittedCvCreatedAt={app.submitted_cv_created_at}
                staleCv={app.stale_cv}
                coverLetterReady={app.cover_letter_ready}
                comparison={app.comparison}
                comparisonError={app.comparison_error}
                matchScore={app.match_score}
                matchInputsChanged={app.match_inputs_changed}
                onStartComparison={() => handleStartComparison(app)}
                onStatusChange={(s) => handleStatusChange(app.id, s)}
              />
            ))}
          </div>
        )}

        {/* Cancelled applications (US222, Branch I) — collapsed, out of the
            active portfolio. Each row announces its removal date (ADR-005
            short clock) and offers Restore until the purge. */}
        {cancelledApplications.length > 0 && (
          <details className="mt-6" data-testid="cancelled-section">
            <summary className="cursor-pointer text-[13px] font-bold text-gray-500 hover:text-gray-700 select-none">
              {t("cancelledSection", { count: cancelledApplications.length })}
            </summary>
            <div className="mt-3 flex flex-col gap-2">
              {cancelledApplications.map((app) => (
                <div
                  key={app.id}
                  data-testid="cancelled-row"
                  className="flex items-center justify-between bg-white rounded-xl border border-gray-200 px-4 py-3"
                >
                  <div className="min-w-0">
                    <p className="text-[13px] font-bold text-gray-700 truncate">
                      {app.role_title ?? t("unknownRole")}
                    </p>
                    <p className="text-[12px] text-gray-400 truncate">
                      {app.company_name ?? ""}
                    </p>
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    {app.expires_at && (
                      <span className="text-[11.5px] text-gray-400">
                        {t("cancelledRemovalDate", {
                          date: formatUiDate(app.expires_at, locale),
                        })}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={() => void handleRestore(app.id)}
                      className="text-[12px] font-bold px-3 py-1.5 rounded-lg border border-primary text-primary hover:bg-primary-container"
                    >
                      {t("cancelledRestore")}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </details>
        )}
        </section>
        </div>}
      </main>
    </div>
  );
}
