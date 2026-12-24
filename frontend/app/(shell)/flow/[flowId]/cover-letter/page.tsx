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


import Link from "next/link";
import { use, useCallback, useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { announceLogConsentRefusal, isLogConsentRefusalCode } from "@/lib/log-consent";
import { formatUiDate } from "@/lib/format-date";
import { CoverLetterDocument } from "@/components/cover-letter/CoverLetterDocument";
import { CoverLetterContentTab, type CoverLetterContentTabHandle } from "@/components/cover-letter/CoverLetterContentTab";
import { LetterLookLine } from "@/components/document/LetterLookLine";
import { EditContextStrip, type EditContext, type SaveReceipt } from "@/components/document/EditContextStrip";
import { NewVersionDialog } from "@/components/document/NewVersionDialog";
import { UnsavedEditDialog } from "@/components/document/UnsavedEditDialog";
import { useUnsavedDraftGuard, type GuardedNav } from "@/components/document/useUnsavedDraftGuard";
import { useRouter } from "next/navigation";
import { CoverLetterActionsTab } from "@/components/cover-letter/CoverLetterActionsTab";
import { DocumentWorkspace } from "@/components/document/DocumentWorkspace";
import { MobileDocumentSwitch } from "@/components/document/MobileDocumentSwitch";
import { MobileCommandBar } from "@/components/cv/MobileCommandBar";
import { DocumentLanguageSwitch } from "@/components/document/DocumentLanguageSwitch";
import { DocumentIdentityBar } from "@/components/document/DocumentIdentityBar";
import { DocumentExportFooter } from "@/components/document/DocumentExportFooter";
import { ReviewSurface, type EditFindingRequest, type ReviewExtraCard } from "@/components/document/ReviewSurface";
import { SignatureHintCard } from "@/components/cover-letter/SignatureHintCard";
import { RefinementSidebar, type SidebarTab } from "@/components/document/RefinementSidebar";
import { ClipboardCheck, Palette, Zap } from "lucide-react";
import { GenerateCoverLetterModal } from "@/components/cover-letter/GenerateCoverLetterModal";
import { ProgressWidget } from "@/components/ui/progress-widget";
import { buildClProgressSteps } from "./cover-letter-utils";
import ATSChecksPanel, { type ATSReport } from "@/components/cv/ATSChecksPanel";
import { PinnedFactsPanel } from "@/components/pins/PinnedFactsPanel";
import { type TruthfulnessReport } from "@/components/cv/TruthfulnessPanel";
import { type OutcomeCriticReport } from "@/components/cv/CriticAdvisoryPanel";
import UnaskedRequirementsPanel, {
  type UnaskedRequirement,
} from "@/components/gaps/UnaskedRequirementsPanel";
import { PreDownloadNotice, predownloadNoticeSeen } from "@/components/review/PreDownloadNotice";
import { getSettings, setHidePredownloadNotice } from "@/lib/api/settings";
import { openGroup1Count, buildReviewGroups, buildDeliveryView, openPointsAtDownload, reviewBadge } from "@/lib/review-groups";
import { ReviewTabBadge } from "@/components/document/ReviewTabBadge";
import {
  OpenPointsInlineNotice,
  readOpenPointsAtClick,
  scrollToOpenPoints,
} from "@/components/document/OpenPointsAtDownload";
import type { DownloadPoints } from "@/lib/review-groups";
import { openRequirementConcepts } from "@/lib/match-utils";
import { useAuditRecheck } from "@/lib/hooks/use-audit-recheck";
import type { DegradedReviewStep } from "@/lib/review-degradation";
import {
  markEdited,
  refreshedReport,
  refreshedState,
  TERMINAL_REVIEW_KEY,
  type ReviewRefresh,
  type ReviewState,
} from "@/lib/api/document-review";
import { iframeDocument, makePreviewLocator } from "@/lib/locate-in-preview";
import { extractFilenameFromContentDisposition } from "@/lib/download-filename";
import { effectiveLetterBody } from "@/lib/letter-body";
import { dropDocumentName } from "@/lib/flow-routing";

type CLTemplate =
  | "classic_german"
  | "modern_swiss"
  | "executive"
  | "tech_developer"
  | "creative_sidebar"
  | "academic"
  | "compact_pro";

type Phase = "loading" | "generating" | "ready" | "not_found" | "failed";

interface CLState {
  coverLetterId: string;
  status: string;
  template: CLTemplate;
  letterData: Record<string, unknown> | null;
  /** D-2: the saved section overrides (the body override is what the letter says now). */
  sectionOverrides: Record<string, unknown> | null;
  preGenInputs: Record<string, unknown> | null;
  jobId: string | null;
  applicationId: string | null;
  /** 786:165: the application's CV — the pin panel measures its fates too. */
  cvId: string | null;
  roleTitle: string | null;
  matchScore: number | null;
  expiresAt: string | null;
  /** E054/US289: the letter's PINNED language (clause 3b); null = legacy row. */
  documentLanguage: "de" | "en" | null;
  /** #820 / ruling F-2: the profile's content changed after this letter was created (any source). */
  profileUpdatedSince: boolean;
  /** #820/789:249: true = no motivation was typed and the writer derived one (RULING G-2); null = unknown (legacy row). */
  motivationDerived: boolean | null;
}

// WP-O error_code -> localized sentence (never the server's raw error_message).
// Unknown / null / "generation_failed" fall back to `failedHint`.
const FAILED_REASON_KEYS: Record<string, string> = {
  llm_timeout: "failedReason_llm_timeout",
  provider_unavailable: "failedReason_provider_unavailable",
  llm_truncated: "failedReason_llm_truncated",
  provider_key_required: "failedReason_provider_key_required",
  provider_key_unreadable: "failedReason_provider_key_unreadable",
};

// ADR-090 cl. 2 — Show me where searches the preview iframe, looked up at call time.
const CL_LOCATOR = makePreviewLocator(() => iframeDocument("cover-letter-iframe"));

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");
const POLL_INTERVAL_MS = 2000;


export default function CoverLetterPage({
  params,
}: {
  params: Promise<{ flowId: string }>;
}) {
  const { flowId } = use(params);
  const t = useTranslations("coverLetter");
  const tLogConsent = useTranslations("logConsent");
  const locale = useLocale();
  const tc = useTranslations("common");
  const tDoc = useTranslations("document");

  const [phase, setPhase] = useState<Phase>("loading");
  const [failedCode, setFailedCode] = useState<string | null>(null);
  const [clState, setClState] = useState<CLState | null>(null);
  const [previewKey, setPreviewKey] = useState(0);
  const [showModal, setShowModal] = useState(false);
  const [downloading, setDownloading] = useState(false);
  // US170 / ADR-040 §3/§4 — pre-download attestation nudge (nudge, not gate).
  // ADR-040 (amended 2026-07-01): pre-download notice. A cover letter is prose, so
  // there are never red flags — only the dismissible AI-content notice. `null` = closed.
  // US298 (E057 task 1.5): carries WHICH format the notice gates — the same
  // notice, extended (ADR-079 cl.6), not a second surface for the .docx export.
  const [downloadNotice, setDownloadNotice] = useState<{
    canSuppress: boolean;
    format: "pdf" | "docx";
    /** ADR-107: the server's count, read at the click when no report was in hand. */
    points?: DownloadPoints | null;
    unknown?: boolean;
  } | null>(null);
  const [panelOpen, setPanelOpen] = useState(true);
  const [atsReport, setAtsReport] = useState<ATSReport>(null);
  // E043/US247: truthfulness self-audit report, fetched alongside the ATS report.
  const [truthReport, setTruthReport] = useState<TruthfulnessReport>(null);
  // ADR-060/E049 49.6: outcome critic advisory report (Pass B, cross-document mount).
  const [criticReport, setCriticReport] = useState<OutcomeCriticReport>(null);
  // R2-8 (8), build 4 (WP-T hunk): the letter whose review fetches have all
  // settled — before that, `null` reports mean "not loaded yet", not "did not run".
  const [reviewLoadedFor, setReviewLoadedFor] = useState<string | null>(null);
  // #786 / T-2: the writing loop's review steps that did not run (status door).
  const [reviewDegradation, setReviewDegradation] = useState<DegradedReviewStep[] | null>(null);
  // ADR-074 (#526): JD hard requirements Applire holds nothing on and never
  // asked about. Derived per APPLICATION from the persisted keyword ledger, so
  // it rides the gap-analysis response the gaps page already reads rather than a
  // report column on this letter — it cannot drift past a post-interview
  // recompute, and it clears itself once the candidate is asked and answers.
  const [unasked, setUnasked] = useState<UnaskedRequirement[]>([]);
  // R2-10 (F1-2, lead G hunk): review group 3 = the job's open requirements.
  const [openRequirements, setOpenRequirements] = useState<string[] | null | undefined>(undefined);
  // ADR-090 cl. 6: the per-document review decisions (rides on the ATS-report response).
  const [reviewState, setReviewState] = useState<ReviewState | null>(null);
  // ADR-107 (DL-1): "Punkte ansehen" on the phone opens the review sheet.
  const [reviewSheetNonce, setReviewSheetNonce] = useState<number | undefined>(undefined);
  // MD-G9 (D-4): bumped to read the reports again (a save, a settled re-check).
  const [atsRefresh, setAtsRefresh] = useState(0);
  // ADR-107 (DL-1): the open points the download notices name — a download is never
  // refused; the person is informed (the CV page's twin).
  const downloadPoints = openPointsAtDownload(atsReport, reviewState);
  // Sorbet F-8 (MD-G9 D-4): a saved edit is re-checked in the background (minutes);
  // until the read door says it settled, nothing here may look "ready".
  const recheck = useAuditRecheck(
    phase === "ready" && clState?.coverLetterId
      ? `${API_BASE}/api/cover-letter/${clState.coverLetterId}/ats-report`
      : null,
    (data) => {
      setAtsReport((data.report as ATSReport) ?? null);
      setReviewState(refreshedState({ review_state: (data.review_state as ReviewState | null) ?? null }));
      // the other reports are re-read too; the panel loads until they are in
      setReviewLoadedFor(null);
      setAtsRefresh((n) => n + 1);
    },
  );
  // While the re-check runs the notices say "still checking"; the buttons stay on (ADR-107).
  const draftOpenCount: number | null = recheck.pending ? 0 : downloadPoints.open ? downloadPoints.count : null;
  // ADR-090 cl. 2: bumps on every preview (re)load — marks do not survive one.
  const [previewVersion, setPreviewVersion] = useState(0);
  // #667-style controlled tab, so *Let me edit it* can move the user to Edit.
  const [activeSidebarTab, setActiveSidebarTab] = useState("review");
  // ADR-090 cl. 5: opens the body editor; cleared when the user leaves Edit.
  const [openBodyNonce, setOpenBodyNonce] = useState<number | undefined>(undefined);
  // D-4: the phone's Fine-tune sheet opens on *Let me edit it*; the review
  // sheet is suspended while the phone locate view shows.
  const [fineTuneNonce, setFineTuneNonce] = useState<number | undefined>(undefined);
  const [mobileLocating, setMobileLocating] = useState(false);
  const editFindingKey = useRef<string | null>(null);
  // #737 (WP-E): why the user is on *Bearbeiten*, and what the save did.
  const editFindingLabel = useRef<string | null>(null);
  const [editContext, setEditContext] = useState<EditContext | null>(null);
  const [saveReceipt, setSaveReceipt] = useState<SaveReceipt | null>(null);
  // #737: one confirmation before a new letter version when the body carries an edit.
  const [confirmNewVersion, setConfirmNewVersion] = useState(false);
  // #737: an unsaved body draft holds back a tab switch (Finetuner Branch B).
  const [bodyDirty, setBodyDirty] = useState(false);
  // #789 (mobile Feinschliff): closing the phone's Fine-tune sheet is guarded too.
  const [pendingNav, setPendingNav] = useState<
    { kind: "tab"; id: string } | { kind: "sheet"; proceed: () => void } | GuardedNav | null
  >(null);
  // Adversarial finding 11: the body draft also holds back a reload / tab
  // close, every in-app link and the browser's back button.
  const draftGuard = useUnsavedDraftGuard(bodyDirty, (nav) => setPendingNav(nav));
  // #789:189 — the dialog's Save goes through the body editor(s); desktop tab
  // and phone sheet may both be mounted, each answers true when it has no draft.
  const bodyEditorRefs = useRef<Partial<Record<"panel" | "sheet", CoverLetterContentTabHandle | null>>>({});
  const [pendingNavBusy, setPendingNavBusy] = useState(false);
  const [pendingNavFailed, setPendingNavFailed] = useState(false);
  const router = useRouter();
  // Remounts the body editor after a review action rewrote the letter, so it
  // never saves stale text over the rewrite.
  const [contentVersion, setContentVersion] = useState(0);
  // F-4b (founder ruling, 2026-09-11): the letter's own signature override
  // (null = use the kind default) plus the resolved effective state and
  // whether a signature is on file at all — seeded from `init()`'s status
  // fetch below, same shape as the CV page's twin state.
  const [signatureOverride, setSignatureOverride] = useState<boolean | null>(null);
  const [signatureEffective, setSignatureEffective] = useState(false);
  const [signatureAvailable, setSignatureAvailable] = useState(false);
  // The letter kind default (`signature_in_letter`, F-0 default ON) — words
  // the control's "Standard (an|aus)" option; seeded from /api/settings.
  const [signatureKindDefaultOn, setSignatureKindDefaultOn] = useState(true);
  const [signatureSaving, setSignatureSaving] = useState(false);
  // ADR-099 cl. 9 (RULING C-1 (3)): "Ohne Unterschrift" on the review card.
  const [signatureHintSaving, setSignatureHintSaving] = useState(false);
  const [signatureHintFailed, setSignatureHintFailed] = useState(false);
  // ADR-099 cl. 9: "Jetzt beantworten" re-reads the unasked list when it ends.
  const [unaskedNonce, setUnaskedNonce] = useState(0);

  useEffect(() => {
    let cancelled = false;
    getSettings()
      .then((s) => {
        if (cancelled) return;
        // F-4b: the letter kind default (F-0: on) — a settings failure keeps
        // the founder default rather than claiming "off".
        setSignatureKindDefaultOn(s.signature_in_letter ?? true);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const init = useCallback(async () => {
    try {
      const flowRes = await fetch(`${API_BASE}/api/flow/${flowId}/state`);
      if (!flowRes.ok) { setPhase("not_found"); return; }
      const flowData = await flowRes.json() as {
        cover_letter_summary?: {
          cover_letter_id: string;
          status: string;
          template: string;
        };
        job_id?: string;
        application_id?: string | null;
        job_summary?: { role_title?: string };
        gap_summary?: { match_score?: number };
        cv_summary?: { cv_id?: string; expires_at?: string };
      };

      // RULING H-5 (founder 2026-11-28): My Documents names the letter it opens
      // (`?letter=<id>`). An agent's letter is never recorded on the flow, and a
      // flow started on that click records none: the named letter is shown when it
      // belongs to this flow's posting, else the flow's own letter as before.
      let clSummary = flowData.cover_letter_summary;
      let named: { id: string; data: unknown } | null = null;
      const namedLetterId = new URLSearchParams(window.location.search).get("letter");
      if (namedLetterId && namedLetterId !== clSummary?.cover_letter_id) {
        try {
          const namedRes = await fetch(`${API_BASE}/api/cover-letter/${namedLetterId}/status`);
          if (namedRes.ok) {
            const data = (await namedRes.json()) as { status: string; job_id?: string | null; template?: string | null };
            if (data.job_id && data.job_id === flowData.job_id) {
              named = { id: namedLetterId, data };
              clSummary = {
                cover_letter_id: namedLetterId,
                status: data.status,
                template: data.template ?? clSummary?.template ?? "classic_german",
              };
            }
          }
        } catch {
          // Non-fatal — the page opens the flow's own letter
        }
      }
      if (!clSummary) {
        // F2 (blind PQ blocker): no letter has been generated yet — this is a
        // legitimate empty state, not an error. Keep jobId so the not_found view can
        // offer a "Generate" CTA via the same modal the sidebar Actions tab uses.
        setClState({
          coverLetterId: "",
          status: "none",
          template: "classic_german",
          letterData: null,
          sectionOverrides: null,
          preGenInputs: null,
          jobId: flowData.job_id ?? null,
          applicationId: flowData.application_id ?? null,
          cvId: flowData.cv_summary?.cv_id ?? null,
          roleTitle: flowData.job_summary?.role_title ?? null,
          matchScore: null,
          expiresAt: null,
          documentLanguage: null,
          profileUpdatedSince: false,
          motivationDerived: null,
        });
        setPhase("not_found");
        return;
      }

      const clId = clSummary.cover_letter_id;
      let statusJson: unknown = named?.id === clId ? named.data : null;
      if (statusJson === null) {
        const statusRes = await fetch(`${API_BASE}/api/cover-letter/${clId}/status`);
        if (!statusRes.ok) { setPhase("not_found"); return; }
        statusJson = await statusRes.json();
      }
      const statusData = statusJson as {
        status: string;
        letter_data?: Record<string, unknown> | null;
        section_overrides?: Record<string, unknown> | null;
        // 787 L-1: the stored generation inputs (null for agent-authored letters).
        pre_gen_inputs?: Record<string, unknown> | null;
        document_language?: "de" | "en" | null;
        // F-4b (founder ruling, 2026-09-11): the per-document signature
        // override and its resolved state.
        signature_override?: boolean | null;
        signature_effective?: boolean;
        signature_available?: boolean;
        // #786 / T-2 (ADR-081 cl. 9 amended): null = not recorded.
        review_degradation?: DegradedReviewStep[] | null;
        profile_updated_since?: boolean;
        motivation_derived?: boolean | null;
        error_code?: string | null;
      };
      setReviewDegradation(statusData.review_degradation ?? null);
      setSignatureOverride(statusData.signature_override ?? null);
      setSignatureEffective(statusData.signature_effective ?? false);
      setSignatureAvailable(statusData.signature_available ?? false);

      setClState({
        coverLetterId: clId,
        status: statusData.status,
        template: clSummary.template as CLTemplate,
        letterData: statusData.letter_data ?? null,
        sectionOverrides: statusData.section_overrides ?? null,
        // 787 L-1: only a row that recorded the form's inputs (the key is there,
        // even when empty) can say "no notice period" — never a guess.
        preGenInputs:
          statusData.pre_gen_inputs && "availability" in statusData.pre_gen_inputs
            ? statusData.pre_gen_inputs
            : null,
        jobId: flowData.job_id ?? null,
        applicationId: flowData.application_id ?? null,
        cvId: flowData.cv_summary?.cv_id ?? null,
        roleTitle: flowData.job_summary?.role_title ?? null,
        // gap_summary.match_score is a 0–1 fraction; the sidebar expects 0–100.
        matchScore:
          flowData.gap_summary?.match_score != null
            ? flowData.gap_summary.match_score * 100
            : null,
        expiresAt: flowData.cv_summary?.expires_at ?? null,
        documentLanguage: statusData.document_language ?? null,
        profileUpdatedSince: statusData.profile_updated_since === true,
        motivationDerived: statusData.motivation_derived ?? null,
      });

      if (statusData.status === "ready") {
        setPhase("ready");
      } else if (statusData.status === "failed") {
        setFailedCode(statusData.error_code ?? null);
        if (isLogConsentRefusalCode(statusData.error_code)) announceLogConsentRefusal();
        setPhase("failed");
      } else {
        setPhase("generating");
        startPolling(clId);
      }
    } catch {
      setPhase("not_found");
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flowId]);

  useEffect(() => {
    init();
    return () => { if (pollRef.current) clearInterval(pollRef.current); };
  }, [init]);

  // Fetch ATS report once cover letter is ready
  useEffect(() => {
    if (phase !== "ready" || !clState?.coverLetterId) return;
    async function fetchAtsReport() {
      // Sorbet F-9: the answer counts only for the save it was requested under.
      const reading = recheck.readToken();
      try {
        const res = await fetch(`${API_BASE}/api/cover-letter/${clState!.coverLetterId}/ats-report`);
        if (!res.ok) {
          recheck.noteReadFailed(reading);
          return;
        }
        const data: { report: ATSReport; review_state?: ReviewState | null; audit_pending?: boolean } =
          await res.json();
        setAtsReport(data.report ?? null);
        setReviewState(refreshedState({ review_state: data.review_state ?? null }));
        recheck.noteRead(data, reading);
      } catch {
        // Non-fatal — panel shows unavailable state
        recheck.noteReadFailed(reading);
      }
    }
    async function fetchTruthReport() {
      try {
        const res = await fetch(
          `${API_BASE}/api/cover-letter/${clState!.coverLetterId}/truthfulness-report`,
        );
        if (!res.ok) return;
        const data: { report: TruthfulnessReport } = await res.json();
        setTruthReport(data.report ?? null);
      } catch {
        // Non-fatal — panel shows unavailable state
      }
    }
    async function fetchCriticReport() {
      try {
        const res = await fetch(
          `${API_BASE}/api/cover-letter/${clState!.coverLetterId}/critic-report`,
        );
        if (!res.ok) return;
        const data: { report: OutcomeCriticReport } = await res.json();
        setCriticReport(data.report ?? null);
      } catch {
        // Non-fatal — advisory panel simply doesn't render
      }
    }
    async function fetchUnaskedRequirements() {
      if (!clState?.jobId) return;
      try {
        const res = await fetch(`${API_BASE}/api/job/${clState.jobId}/gaps`);
        if (!res.ok) {
          // R2-10: a missing row keeps the legacy grouping; a failed read is *unknown*.
          if (res.status !== 404) setOpenRequirements(null);
          return;
        }
        const data: { unasked_requirements?: UnaskedRequirement[] } = await res.json();
        setUnasked(data.unasked_requirements ?? []);
        // R2-10 (F1-2, lead G hunk): the same row the gaps page counts.
        setOpenRequirements(openRequirementConcepts(data as Parameters<typeof openRequirementConcepts>[0]));
      } catch {
        setOpenRequirements(null);
        // Non-fatal — the panel simply doesn't render. The omission itself is
        // recorded server-side on the always-on LETTER_UNASKED_REQUIREMENTS line
        // regardless of whether this fetch succeeds.
      }
    }
    const forLetter = clState.coverLetterId;
    void Promise.allSettled([
      fetchAtsReport(),
      fetchTruthReport(),
      fetchCriticReport(),
      fetchUnaskedRequirements(),
    ]).then(() => setReviewLoadedFor(forLetter));
  }, [phase, clState?.coverLetterId, clState?.jobId, unaskedNonce, atsRefresh]);

  function startPolling(clId: string) {
    if (pollRef.current) clearInterval(pollRef.current);
    // A new letter starts unrecorded until its own status answers.
    setReviewDegradation(null);
    pollRef.current = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/api/cover-letter/${clId}/status`);
        if (!res.ok) return;
        const data = await res.json() as {
          status: string;
          letter_data?: Record<string, unknown> | null;
          section_overrides?: Record<string, unknown> | null;
          document_language?: "de" | "en" | null;
          review_degradation?: DegradedReviewStep[] | null;
          profile_updated_since?: boolean;
          motivation_derived?: boolean | null;
          error_code?: string | null;
        };
        if (data.status === "ready") {
          clearInterval(pollRef.current!);
          setReviewDegradation(data.review_degradation ?? null);
          setPhase("ready");
          setClState((prev) =>
            prev
              ? {
                  ...prev,
                  status: "ready",
                  letterData: data.letter_data ?? null,
                  sectionOverrides: data.section_overrides ?? null,
                  documentLanguage: data.document_language ?? null,
                  profileUpdatedSince: data.profile_updated_since === true,
                  motivationDerived: data.motivation_derived ?? null,
                }
              : prev
          );
        } else {
          setClState((prev) => prev ? { ...prev, status: data.status } : prev);
        }
        if (data.status === "failed") {
          clearInterval(pollRef.current!);
          setFailedCode(data.error_code ?? null);
          if (isLogConsentRefusalCode(data.error_code)) announceLogConsentRefusal();
          setPhase("failed");
        }
      } catch { /* ignore poll errors */ }
    }, POLL_INTERVAL_MS);
  }

  async function handleDownloadPdf() {
    if (!clState) return;
    setDownloading(true);
    try {
      const res = await fetch(`${API_BASE}/api/cover-letter/${clState.coverLetterId}/pdf`);
      if (!res.ok) throw new Error(tc("error"));
      // issue #246 (NEW-5) — use the server's own Content-Disposition filename
      // (jd_language-aware, PR #242) instead of a hardcoded German default that
      // silently overrode it for every letter, English ones included.
      const filename =
        extractFilenameFromContentDisposition(res.headers.get("Content-Disposition")) ??
        "anschreiben.pdf";
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } finally {
      setDownloading(false);
    }
  }

  // US298 (E057 task 1.5, ADR-079): the editable Word export. Mirrors
  // handleDownloadPdf exactly — same on-demand REST door
  // (GET /api/cover-letter/{id}/docx, already live), only the extension and
  // fallback filename differ.
  async function handleDownloadDocx() {
    if (!clState) return;
    setDownloading(true);
    try {
      const res = await fetch(`${API_BASE}/api/cover-letter/${clState.coverLetterId}/docx`);
      if (!res.ok) throw new Error(tc("error"));
      const filename =
        extractFilenameFromContentDisposition(res.headers.get("Content-Disposition")) ??
        "anschreiben.docx";
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } finally {
      setDownloading(false);
    }
  }

  // F-4b (founder ruling, 2026-09-11): set this letter's per-document
  // signature override. Optimistic — see the CV page's twin handler for the
  // full reasoning (same shape, letter-side endpoint).
  async function handleSignatureOverrideChange(value: boolean | null) {
    const clId = clState?.coverLetterId;
    if (!clId || signatureSaving) return;
    const previous = { override: signatureOverride, effective: signatureEffective };
    setSignatureSaving(true);
    setSignatureOverride(value);
    try {
      const res = await fetch(`${API_BASE}/api/cover-letter/${clId}/signature`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ signature_override: value }),
      });
      if (!res.ok) throw new Error(`signature ${res.status}`);
      const data: { signature_override: boolean | null; signature_effective: boolean } =
        await res.json();
      setSignatureOverride(data.signature_override);
      setSignatureEffective(data.signature_effective);
    } catch {
      setSignatureOverride(previous.override);
      setSignatureEffective(previous.effective);
    } finally {
      setSignatureSaving(false);
    }
  }

  // ADR-040 amendment: show the AI-content notice unless dismissed-forever. No red
  // flags for prose. A settings failure degrades to "download directly" (never a gate).
  // US298: the SAME gate now also covers the office (.docx) export — `format`
  // says which download the notice (and a subsequent confirm) is for.
  async function requestDownload(format: "pdf" | "docx" = "pdf") {
    const hideNotice = await getSettings()
      .then((s) => s.hide_predownload_notice)
      .catch(() => false);
    // ADR-107 (DL-3, shape b): while points are open or a re-check runs, the notice
    // names them at EVERY download; "don't show again" / session-once apply only when
    // nothing is open.
    let informing = recheck.pending || downloadPoints.open;
    // ADR-107 (dl-1 adversarial finding 2): no report in hand at the click (still loading,
    // or the read failed) — ask the server, never let the file out uninformed.
    let atClick: { points: DownloadPoints | null; unknown: boolean } = { points: null, unknown: false };
    if (!informing && atsReport === null && clState?.coverLetterId) {
      atClick = await readOpenPointsAtClick(`${API_BASE}/api/cover-letter/${clState.coverLetterId}/status`);
      informing = atClick.points !== null || atClick.unknown;
    }
    // #789 / F2-1: once per document set (this flow) per browser session.
    if (!informing && (hideNotice || predownloadNoticeSeen(clState?.applicationId ?? flowId))) {
      if (format === "docx") void handleDownloadDocx();
      else void handleDownloadPdf();
      return;
    }
    setDownloadNotice({ canSuppress: true, format, points: atClick.points, unknown: atClick.unknown });
  }

  // ADR-107 (DL-3): „Punkte ansehen" — the review tab (desktop) or sheet (phone), on the card.
  function showOpenPoints() {
    setDownloadNotice(null);
    if (window.matchMedia("(min-width: 768px)").matches) {
      setPanelOpen(true);
      if (activeSidebarTab === "edit" && bodyDirty) setPendingNav({ kind: "tab", id: "review" });
      else switchTab("review");
    } else {
      setReviewSheetNonce((n) => (n ?? 0) + 1);
    }
    scrollToOpenPoints();
  }

  // #737: a new letter version drops a body edit (the regenerate modal is a new
  // letter row). Ask once, naming it, when the body carries one.
  function requestRegenerate() {
    if (clState?.sectionOverrides && Object.keys(clState.sectionOverrides).length > 0) setConfirmNewVersion(true);
    else setShowModal(true);
  }

  function handleSectionSaved() {
    setPreviewKey((k) => k + 1);
    // D-2: re-read the saved body so a later remount of the editor starts
    // from it (the open editor already shows the saved text — no remount).
    if (clState?.coverLetterId) void reloadLetterData(clState.coverLetterId, { remount: false });
    // ADR-090 cl. 5: a save made from a finding asks the server to re-audit
    // (awaited) and record `edited` if the finding cleared.
    const findingKey = editFindingKey.current;
    if (findingKey && clState?.coverLetterId) {
      editFindingKey.current = null;
      const label = editFindingLabel.current ?? findingKey;
      markEdited("cover-letter", clState.coverLetterId, findingKey)
        .then((r) => {
          applyReviewRefresh(r, { documentChanged: false });
          // #737: read from the refreshed report through the review tab's own grouping.
          const rep = refreshedReport(r);
          const g1 = buildReviewGroups({
            // `undefined` = the action did not carry it (keep ours); `null` = no report.
            atsReport: rep === undefined ? atsReport : rep,
            truthReport: r.truthfulness === undefined ? truthReport : r.truthfulness,
            criticReport,
            gapClusters: [],
            hasClusterProducer: false,
          }).find((g) => g.id === 1)!;
          // ADR-081 cl. 9: a group-1 producer that did not answer makes the
          // count partial — never turn that into "nichts mehr offen".
          if (g1.unknownProducers.length > 0) {
            setSaveReceipt({ kind: "plain" });
            return;
          }
          setSaveReceipt({
            kind: "finding",
            label,
            stillListed: g1.items.some((it) => it.findingKey === findingKey),
            openCount: openGroup1Count(g1.items, reviewState),
          });
        })
        .catch(() => {
          setSaveReceipt({ kind: "plain" });
          recheck.start();
          setAtsRefresh((n) => n + 1);
        });
      return;
    }
    setSaveReceipt({ kind: "plain" });
    // Sorbet F-8: the save queued a background re-check (minutes). Hold "ready" from
    // now on; the read below says whether it is still running, and the recheck poll
    // reads again every 3 s until it settled.
    recheck.start();
    setAtsRefresh((n) => n + 1);
  }

  // The letter text after a review action rewrote it — the body editor reads it.
  async function reloadLetterData(clId: string, opts: { remount: boolean } = { remount: true }) {
    try {
      const res = await fetch(`${API_BASE}/api/cover-letter/${clId}/status`);
      if (!res.ok) return;
      const data = (await res.json()) as {
        letter_data?: Record<string, unknown> | null;
        section_overrides?: Record<string, unknown> | null;
      };
      setClState((prev) =>
        prev
          ? {
              ...prev,
              letterData: data.letter_data ?? prev.letterData,
              sectionOverrides: data.section_overrides ?? prev.sectionOverrides,
            }
          : prev,
      );
      if (opts.remount) setContentVersion((v) => v + 1);
    } catch {
      // Non-fatal — the editor keeps its text; the preview is still reloaded.
    }
  }

  function applyReviewRefresh(refresh: ReviewRefresh, opts: { documentChanged: boolean }) {
    const report = refreshedReport(refresh);
      if (report !== undefined) setAtsReport(report);
    if (refresh.truthfulness) setTruthReport(refresh.truthfulness);
    setReviewState(refreshedState(refresh));
    if (opts.documentChanged && clState?.coverLetterId) {
      setPreviewKey((k) => k + 1);
      void reloadLetterData(clState.coverLetterId);
    }
  }

  function handleEditFinding(req: EditFindingRequest) {
    // D1: the "changed after the last check" card is not a finding — a save from it
    // is a plain save (the row stays counted until "Passt so"), never a re-audit.
    const unreviewed = req.findingKey === TERMINAL_REVIEW_KEY;
    editFindingKey.current = unreviewed ? null : req.findingKey;
    editFindingLabel.current = req.label;
    setEditContext(
      unreviewed
        ? { kind: "unreviewed", label: req.label }
        : { kind: "finding", label: req.label, form: req.targets?.[0]?.form ?? req.label },
    );
    setSaveReceipt(null);
    setActiveSidebarTab("edit");
    setOpenBodyNonce((n) => (n ?? 0) + 1);
    setFineTuneNonce((n) => (n ?? 0) + 1);
  }

  function handleGenerated(newClId: string, inputs?: object) {
    setShowModal(false);
    dropDocumentName("letter");
    setClState((prev) =>
      prev
        ? { ...prev, coverLetterId: newClId, status: "pending", preGenInputs: (inputs as Record<string, unknown> | undefined) ?? null }
        : prev
    );
    setPhase("generating");
    startPolling(newClId);
  }

  if (phase === "loading") {
    return (
      <div className="flex items-center justify-center min-h-screen text-neutral-400 text-sm">
        {tc("loading")}
      </div>
    );
  }

  if (phase === "not_found") {
    return (
      <div
        className="flex flex-col items-center justify-center min-h-screen gap-4 text-center px-4"
        data-testid="cl-not-found"
      >
        <p className="text-on-surface text-base font-medium">{t("notFoundTitle")}</p>
        <p className="text-on-surface-variant text-sm max-w-sm">{t("notFoundHint")}</p>
        {clState?.jobId && (
          <button
            type="button"
            onClick={() => setShowModal(true)}
            className="btn-pill-primary mt-2"
            data-testid="cl-not-found-generate"
          >
            {t("generateArrow")}
          </button>
        )}
        <Link href={`/flow/${flowId}/cv`} className="text-blue-600 hover:underline text-sm">
          {t("viewCV")}
        </Link>
        {showModal && clState?.jobId && (
          <GenerateCoverLetterModal
            jobId={clState.jobId}
            existingInputs={clState.preGenInputs as GenerateCoverLetterModalProps["existingInputs"]}
            onClose={() => setShowModal(false)}
            onGenerated={handleGenerated}
          />
        )}
      </div>
    );
  }

  if (phase === "failed") {
    const consentRefused = isLogConsentRefusalCode(failedCode);
    const reasonKey = (failedCode && FAILED_REASON_KEYS[failedCode]) || "failedHint";
    return (
      <div
        className="flex flex-col items-center justify-center min-h-screen gap-4 text-center px-4"
        data-testid="cl-failed"
      >
        <p className="text-on-surface text-base font-medium">{t("failedTitle")}</p>
        <p className="text-on-surface-variant text-sm max-w-sm">
          {consentRefused ? tLogConsent("cardTitle") : t(reasonKey)}
        </p>
        {clState?.jobId && !consentRefused && (
          <button
            type="button"
            onClick={() => setShowModal(true)}
            className="btn-pill-primary mt-2"
            data-testid="cl-failed-retry"
          >
            {t("failedRetry")}
          </button>
        )}
        <Link href={`/flow/${flowId}/cv`} className="text-blue-600 hover:underline text-sm">
          {t("viewCV")}
        </Link>
        {showModal && clState?.jobId && (
          <GenerateCoverLetterModal
            jobId={clState.jobId}
            existingInputs={clState.preGenInputs as GenerateCoverLetterModalProps["existingInputs"]}
            onClose={() => setShowModal(false)}
            onGenerated={handleGenerated}
          />
        )}
      </div>
    );
  }

  if (phase === "generating") {
    return (
      <div className="flex items-center justify-center h-[calc(100vh-56px)] p-8">
        <ProgressWidget
          steps={buildClProgressSteps(clState?.status ?? "pending", t)}
          title={t("progressTitle")}
          subtitle={t("progressSubtitle")}
          className="max-w-sm w-full"
        />
      </div>
    );
  }

  const validity =
    clState?.expiresAt != null
      ? {
          label: tDoc("validUntil", { date: formatUiDate(clState.expiresAt, locale) }),
          level: "warning" as const,
        }
      : null;

  // ADR-081 cl. 2 (E058/US300): the findings, grouped by the user's question.
  // The letter has no gap-analysis cluster producer — §5.3.26's clusters are
  // computed against the CV — so that producer is declared absent rather than
  // reported as empty (which would claim there are none) or unknown (which
  // would claim it failed).
  // D-4 (ADR-050 amendment): built per layout so the phone's command-bar sheet
  // mounts the SAME live surface, not a forked panel.
  // R2-8 (8): see `reviewLoadedFor`.
  // Sorbet F-8: while the saved edit is re-checked the review shows its loading
  // state; a failed read meanwhile shows "not checked" (no report), never the old one.
  const recheckUnread = recheck.pending && recheck.readFailed;
  const reviewLoading =
    reviewLoadedFor !== (clState?.coverLetterId ?? null) || (recheck.pending && !recheck.readFailed);
  // ADR-099 cl. 9 / RULING C-1 (3): the letter's signature hint is a counted
  // card — shown while no signature is on file and the letter would carry one.
  const showSignatureCard =
    phase === "ready" && !signatureAvailable && signatureKindDefaultOn && signatureOverride !== false;
  async function chooseNoSignature() {
    if (signatureHintSaving) return;
    setSignatureHintSaving(true);
    setSignatureHintFailed(false);
    try {
      const res = await fetch(`${API_BASE}/api/settings`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ signature_in_letter: false }),
      });
      if (!res.ok) throw new Error(`settings ${res.status}`);
      setSignatureKindDefaultOn(false);
    } catch {
      setSignatureHintFailed(true);
    } finally {
      setSignatureHintSaving(false);
    }
  }
  const reviewExtraCards: ReviewExtraCard[] = [
    ...(unasked.length > 0
      ? [
          {
            key: "unasked",
            counted: true,
            node: (
              <UnaskedRequirementsPanel
                requirements={unasked}
                jobId={clState?.jobId ?? null}
                onAnswered={() => setUnaskedNonce((n) => n + 1)}
              />
            ),
          },
        ]
      : []),
    ...(showSignatureCard
      ? [
          {
            key: "signature",
            counted: true,
            node: (
              <SignatureHintCard
                onWithout={() => void chooseNoSignature()}
                saving={signatureHintSaving}
                failed={signatureHintFailed}
              />
            ),
          },
        ]
      : []),
  ];
  const renderReviewSurface = (layout: "panel" | "sheet") => (
    <ReviewSurface
      documentKind="cover-letter"
      loading={reviewLoading}
      recheckRunning={recheckUnread}
      documentId={clState?.coverLetterId ?? null}
      degradation={reviewDegradation}
      onRegenerate={requestRegenerate}
      atsReport={recheckUnread ? null : atsReport}
      truthReport={recheckUnread ? null : truthReport}
      criticReport={criticReport}
      gapClusters={[]}
      hasClusterProducer={false}
      openRequirements={openRequirements}
      reviewState={reviewState}
      onRefresh={applyReviewRefresh}
      locator={CL_LOCATOR}
      previewVersion={previewVersion}
      layout={layout}
      onLocateModeChange={layout === "sheet" ? setMobileLocating : undefined}
      onEditFinding={handleEditFinding}
      sectionLabel={() => t("bodySection")}
      gapAnalysisHref={`/flow/${flowId}/gaps`}
      extraCards={reviewExtraCards}
    />
  );

  // The letter's section editor — the Edit tab on desktop, the Fine-tune
  // sheet on the phone (D-4). Both start from the EFFECTIVE body (D-2).
  function switchTab(id: string) {
    setActiveSidebarTab(id);
    if (id !== "edit") {
      setOpenBodyNonce(undefined);
      setEditContext(null);
      setSaveReceipt(null);
    }
  }

  function proceedNav(nav: NonNullable<typeof pendingNav>) {
    if (nav.kind === "sheet") nav.proceed();
    else if (nav.kind === "tab") switchTab(nav.id);
    else if (nav.kind === "href") {
      draftGuard.release();
      router.push(nav.href);
    } else {
      // The guard entry is already popped; one more step leaves the page.
      draftGuard.release();
      window.history.back();
    }
  }

  const editContextStrip = (
    <EditContextStrip
      context={editContext}
      receipt={saveReceipt}
      onBack={
        editContext
          ? () => {
              if (bodyDirty) setPendingNav({ kind: "tab", id: "review" });
              else switchTab("review");
            }
          : undefined
      }
      onDismiss={editContext ? () => setEditContext(null) : undefined}
    />
  );

  const renderContentTab = (where: "panel" | "sheet") => (
    <>
    {editContextStrip}
    <CoverLetterContentTab
      key={`cl-content-${where}-${contentVersion}`}
      ref={(h) => {
        bodyEditorRefs.current[where] = h;
      }}
      openBodyNonce={openBodyNonce}
      coverLetterId={clState!.coverLetterId}
      letterData={clState!.letterData as Parameters<typeof CoverLetterContentTab>[0]["letterData"]}
      initialBody={effectiveLetterBody(
        clState!.letterData as Parameters<typeof effectiveLetterBody>[0],
        clState!.sectionOverrides,
      )}
      onSectionSaved={handleSectionSaved}
      onDirtyChange={setBodyDirty}
    />
    </>
  );

  // ADR-099 cl. 3: the A+U rows the surface's headline counts — one function.
  // The badges read `tabBadge` below (TF-9).
  const group1Count = buildDeliveryView({
    atsReport: recheckUnread ? null : atsReport,
    truthReport: recheckUnread ? null : truthReport,
    criticReport,
    gapClusters: [],
    hasClusterProducer: false,
    openRequirements,
    reviewState,
    degradation: reviewDegradation,
    extraCounted: reviewExtraCards.filter((c) => c.counted).length,
  }).count;
  // TF-9 (2026-12-23): ONE number. The tab and the phone badge show the points
  // to decide — what the header's draft badge, the yellow box and the headline's first
  // line name — and only when none is open the rows to look at, labelled apart.
  const tabBadge = reviewBadge(group1Count, openPointsAtDownload(recheckUnread ? null : atsReport, reviewState));

  const sidebarTabs: SidebarTab[] = [
    {
      id: "review",
      label: tDoc("tabReview"),
      icon: <ClipboardCheck className="w-4 h-4" aria-hidden="true" />,
      badge: !reviewLoading && tabBadge ? <ReviewTabBadge badge={tabBadge} /> : undefined,
      body: renderReviewSurface("panel"),
    },
    {
      id: "edit",
      label: tDoc("tabEdit"),
      icon: <Palette className="w-4 h-4" aria-hidden="true" />,
      body: (
        <div className="flex flex-col gap-3">
          {renderContentTab("panel")}
          {/* #737: the letter takes template + colour from the CV — said
              honestly instead of seven buttons that discarded the choice. */}
          <LetterLookLine template={clState!.template} cvEditHref={`/flow/${flowId}/cv?tab=edit`} />
        </div>
      ),
    },
    {
      id: "actions",
      label: t("actionsTab"),
      icon: <Zap className="w-4 h-4" aria-hidden="true" />,
      body: (
        <CoverLetterActionsTab
          onRegenerateCoverLetter={requestRegenerate}
          // ADR-081 cl. 3 (amended, #737 / RULING E-1 = A): pin fates live on
          // Aktionen beside the regeneration they feed, outside the finding groups.
          pins={
            <>
              {/* 786:165 (E-12 walk, founder 2026-10-22): principle-11 parity —
                  the letter's Aktionen offers the same application-scoped pin
                  panel the CV's Aktionen and the gaps page do. */}
              {clState?.applicationId && (
                <PinnedFactsPanel
                  applicationId={clState.applicationId}
                  apiBase={API_BASE}
                  cvId={clState.cvId}
                  coverLetterId={clState.coverLetterId || null}
                />
              )}
              <ATSChecksPanel report={atsReport} variant="pins" />
            </>
          }
          languageSwitch={
            clState?.applicationId ? (
              <DocumentLanguageSwitch
                applicationId={clState.applicationId}
                documentLanguage={clState.documentLanguage}
                // The page does not know WHICH letter sections carry manual
                // overrides — the switch falls back to the generic loss notice.
                // ADR-038 clause 6: after persisting the override, hand off to
                // the letter's existing regeneration path (the modal).
                onSwitched={() => setShowModal(true)}
                apiBase={API_BASE}
              />
            ) : undefined
          }
        />
      ),
    },
  ];

  return (
    <div data-testid="cover-letter-page">
      <DocumentWorkspace
        preview={
          <>
          {/* 789:252 — the phone's way back to the CV (the panel is hidden below md). */}
          <MobileDocumentSwitch flowId={flowId} activeDoc="cover-letter" documentLanguage={clState?.documentLanguage ?? null} />
          <CoverLetterDocument
            key={previewKey}
            coverLetterId={clState!.coverLetterId}
            generationInputs={clState!.preGenInputs as { availability?: string | null; motivation?: string | null } | null}
            profileUpdatedSince={clState!.profileUpdatedSince}
            motivationDerived={clState!.motivationDerived}
            onCompleteForm={requestRegenerate}
            onPreviewLoad={() => setPreviewVersion((v) => v + 1)}
          />
          </>
        }
        sidebar={
          <RefinementSidebar
            matchScore={clState?.matchScore ?? null}
            validity={validity}
            tabs={sidebarTabs}
            collapsed={!panelOpen}
            onToggleCollapse={() => setPanelOpen((o) => !o)}
            initialTabId="review"
            activeTabId={activeSidebarTab}
            onTabChange={(id) => {
              if (activeSidebarTab === "edit" && id !== "edit" && bodyDirty) {
                setPendingNav({ kind: "tab", id });
                return;
              }
              switchTab(id);
            }}
            identityBar={
              <DocumentIdentityBar
                flowId={flowId}
                activeDoc="cover-letter"
                documentLanguage={clState?.documentLanguage ?? null}
                draftOpenCount={draftOpenCount}
              />
            }
            pinnedFooter={
              <DocumentExportFooter
                onDownloadPdf={() => void requestDownload("pdf")}
                onDownloadDocx={() => void requestDownload("docx")}
                downloadDisabled={downloading || phase !== "ready"}
                pointsNotice={
                  <OpenPointsInlineNotice
                    info={downloadPoints}
                    checking={recheck.pending}
                    onShowPoints={showOpenPoints}
                  />
                }
                signature={{
                  available: signatureAvailable,
                  kindDefaultOn: signatureKindDefaultOn,
                  override: signatureOverride,
                  onChange: (value) => void handleSignatureOverrideChange(value),
                  saving: signatureSaving,
                }}
              />
            }
          />
        }
        commandBar={
          /* D-4 (ADR-050 amendment): the letter's phone review — the same
             command bar the CV page uses, hosting the live review surface and
             the live body editor. */
          <MobileCommandBar
            atsPanel={renderReviewSurface("sheet")}
            fineTuneSurface={renderContentTab("sheet")}
            onDownloadPdf={() => void requestDownload("pdf")}
            downloadNotice={
              recheck.pending || downloadPoints.open ? (
                <OpenPointsInlineNotice
                  info={downloadPoints}
                  checking={recheck.pending}
                  onShowPoints={showOpenPoints}
                  testid="mobile-download-points"
                />
              ) : null
            }
            openReviewNonce={reviewSheetNonce}
            openFineTuneNonce={fineTuneNonce}
            suspended={mobileLocating}
            openCount={!reviewLoading && tabBadge ? tabBadge.count : null}
            openKind={tabBadge?.kind ?? "decide"}
            decisionCount={null}
            onLeaveFineTune={(proceed) => {
              if (!bodyDirty) {
                proceed();
                return;
              }
              setPendingNav({ kind: "sheet", proceed });
            }}
          />
        }
      />

      {downloadNotice && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40 p-4"
          onClick={() => setDownloadNotice(null)}
          data-testid="cl-download-review-overlay"
        >
          <div className="max-w-md w-full" onClick={(e) => e.stopPropagation()}>
            <PreDownloadNotice
              canSuppress={downloadNotice.canSuppress}
              format={downloadNotice.format}
              setKey={clState?.applicationId ?? flowId}
              openPoints={downloadNotice.points ?? downloadPoints}
              unknown={downloadNotice.unknown}
              checking={recheck.pending}
              documentKind="cover-letter"
              onShowPoints={showOpenPoints}
              onConfirm={(dontShowAgain) => {
                if (dontShowAgain) void setHidePredownloadNotice(true);
                const format = downloadNotice.format;
                setDownloadNotice(null);
                if (format === "docx") void handleDownloadDocx();
                else void handleDownloadPdf();
              }}
              onCancel={() => setDownloadNotice(null)}
            />
          </div>
        </div>
      )}

      <UnsavedEditDialog
        open={pendingNav !== null}
        sectionLabel={t("bodySection")}
        busy={pendingNavBusy}
        failed={pendingNavFailed}
        onStay={() => {
          setPendingNavFailed(false);
          if (pendingNav?.kind === "back") draftGuard.rearmBack();
          setPendingNav(null);
        }}
        onDiscard={() => {
          // Remounting the editor returns it to the effective body (D-2).
          setContentVersion((v) => v + 1);
          setBodyDirty(false);
          setPendingNavFailed(false);
          const nav = pendingNav;
          setPendingNav(null);
          if (nav) proceedNav(nav);
        }}
        onSave={() => {
          const nav = pendingNav;
          setPendingNavBusy(true);
          setPendingNavFailed(false);
          const saveAll = async () => {
            for (const handle of [bodyEditorRefs.current.panel, bodyEditorRefs.current.sheet]) {
              if (handle && !(await handle.saveBody())) return false;
            }
            return true;
          };
          void saveAll()
            .then((ok) => {
              if (!ok) {
                setPendingNavFailed(true);
                return;
              }
              setBodyDirty(false);
              setPendingNav(null);
              if (nav) proceedNav(nav);
            })
            .finally(() => setPendingNavBusy(false));
        }}
      />
      <NewVersionDialog
        open={confirmNewVersion}
        editedSections={[t("bodySection")]}
        onCancel={() => setConfirmNewVersion(false)}
        onConfirm={() => {
          setConfirmNewVersion(false);
          setShowModal(true);
        }}
      />
      {showModal && clState?.jobId && (
        <GenerateCoverLetterModal
          jobId={clState.jobId}
          existingInputs={clState.preGenInputs as GenerateCoverLetterModalProps["existingInputs"]}
          onClose={() => setShowModal(false)}
          onGenerated={handleGenerated}
        />
      )}
    </div>
  );
}

type GenerateCoverLetterModalProps = Parameters<typeof GenerateCoverLetterModal>[0];
