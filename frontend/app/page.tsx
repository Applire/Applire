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


import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { GuidedStart } from "@/components/onboarding/GuidedStart";
import { HarnessBanner } from "@/components/shell/HarnessBanner";
import { ShellUserProvider } from "@/components/shell/ShellUserContext";
import { TestPlanNotices } from "@/components/plan/TestPlanNotices";
import { ProviderKeyDialog } from "@/components/shell/ProviderKeyNotices";
import { LogConsentDialog } from "@/components/log-consent/LogConsentDialog";
import { useConsentFirst } from "@/components/log-consent/useConsentFirst";
import { loginPathFor, useCurrentUser } from "@/lib/auth";
import { useImportStatus } from "@/lib/import-status";

/**
 * The start page: the guided start for a person who is in it (#887, ADR-109
 * cl. 10), the dashboard for everyone else.
 */
export default function Home() {
  const router = useRouter();
  // US330 (ADR-091): the first screen is for a signed-in person too.
  const { status: authStatus, authState } = useCurrentUser();
  // Board B2: the same consent check as the (shell) layout — "/" sits outside it.
  const consentFirst = useConsentFirst();
  const authReady = (authStatus === "authenticated" && !consentFirst) || authStatus === "error";

  useEffect(() => {
    if (authStatus !== "unauthenticated") return;
    router.replace(
      authState?.setup_required
        ? "/setup"
        : loginPathFor({ pathname: "/", search: window.location.search }),
    );
  }, [authStatus, authState?.setup_required, router]);

  if (consentFirst) {
    return <div className="min-h-screen bg-surface-dim" data-testid="home-consent-pending" aria-busy="true" />;
  }
  return authReady ? <Start /> : <Loading />;
}

function Loading() {
  const t = useTranslations("common");
  return (
    <div className="flex min-h-screen items-center justify-center bg-surface-dim">
      <p className="text-on-surface-variant">{t("loading")}</p>
    </div>
  );
}

function Start() {
  const router = useRouter();
  const { status, failed, refresh, setStatus } = useImportStatus();
  // The card of an application without a profile leads here by name.
  const [asked] = useState(() => new URLSearchParams(window.location.search).get("application"));
  const here = status !== null && (status.guided_step !== null || status.waiting_postings.some((p) => p.application_id === asked));
  const elsewhere = status ? !here : failed;
  const [begun, setBegun] = useState(false);
  if (here && !begun) setBegun(true);

  // Not in the guided start, or its state cannot be read: the dashboard, which
  // shows its own errors. Once begun, the guided start itself says where to.
  useEffect(() => {
    if (elsewhere && !begun) router.replace("/dashboard");
  }, [elsewhere, begun, router]);

  if (!status || !begun) return <Loading />;
  return (
    <ShellUserProvider userName={null}>
      <HarnessBanner />
      {/* DH item 1: the first import is a metered door too — its refusal opens
          the same dialogs as inside the shell. */}
      <ProviderKeyDialog />
      <LogConsentDialog />
      <TestPlanNotices />
      <GuidedStart status={status} refresh={refresh} onStatus={setStatus} />
    </ShellUserProvider>
  );
}
