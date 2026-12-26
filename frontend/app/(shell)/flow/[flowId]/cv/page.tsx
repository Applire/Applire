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

// frontend/app/flow/[flowId]/cv/page.tsx
"use client";

import { useCallback, useRef } from "react";
import { use, useEffect, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { formatUiDate } from "@/lib/format-date";
import { useRouter } from "next/navigation";
import { TemplateSelector } from "@/components/cv/TemplateSelector";
import { TargetPagesSelect } from "@/components/cv/TargetPagesSelect";
import { GenerationProgress } from "@/components/cv/GenerationProgress";
import { CvLanguageChoice } from "@/components/cv/CvLanguageChoice";
import { CVDocument, type CVDocumentHandle } from "@/components/cv/CVDocument";
import { PageOverflowCard } from "@/components/cv/PageOverflowCard";
import { CertificatesLine, CertificatesPanel } from "@/components/cv/CertificatesPanel";
import { fetchCvCertificates, type CvCertificates } from "@/lib/api/cv-certificates";
import { DocumentWorkspace } from "@/components/document/DocumentWorkspace";
import { DocumentLanguageSwitch } from "@/components/document/DocumentLanguageSwitch";
import { DocumentIdentityBar } from "@/components/document/DocumentIdentityBar";
import { DocumentExportFooter } from "@/components/document/DocumentExportFooter";
import { DocumentInfoBlock } from "@/components/document/DocumentInfoBlock";
import { useDocumentPanel } from "@/lib/hooks/use-document-panel";
import { ReviewSurface, type EditFindingRequest } from "@/components/document/ReviewSurface";
import { RefinementSidebar, type SidebarTab } from "@/components/document/RefinementSidebar";
import { ContentTab, type ContentTabHandle, type GapHintItem, type SectionItem } from "@/components/cv/ContentTab";
import { sectionDisplayLabel } from "@/components/cv/section-label";
import { EditContextStrip, type EditContext, type SaveReceipt } from "@/components/document/EditContextStrip";
import { UnsavedEditDialog } from "@/components/document/UnsavedEditDialog";
import { NewVersionDialog } from "@/components/document/NewVersionDialog";
import { useUnsavedDraftGuard, type DownloadNav, type GuardedNav } from "@/components/document/useUnsavedDraftGuard";

/** Where a held-back navigation goes once the draft question is answered. */
// #892: the edit button of another section on the page is a way off the open one.
type PageNav = { kind: "tab"; id: string } | { kind: "section"; id: string } | DownloadNav | GuardedNav;
import { crossDocumentHandle, letterOnlyFacts } from "@/components/review/CrossDocumentSection";
import { DesignTab } from "@/components/cv/DesignTab";
import { CVActionsTab } from "@/components/cv/CVActionsTab";
import { ClipboardCheck, Info, Palette, Zap } from "lucide-react";
import { WhatNext } from "@/components/cv/WhatNext";
import { PhotoPromptStep } from "@/components/cv/PhotoPromptStep";
import { GenerateCoverLetterModal } from "@/components/cover-letter/GenerateCoverLetterModal";
import { PreDownloadNotice, predownloadNoticeSeen } from "@/components/review/PreDownloadNotice";
import { MarkAppliedPrompt } from "@/components/applications/MarkAppliedPrompt";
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
import { iframeDocument, makePreviewLocator, type LocateTarget } from "@/lib/locate-in-preview";
import { getApplication } from "@/lib/api/applications";
import { extractFilenameFromContentDisposition } from "@/lib/download-filename";
import ATSChecksPanel, { type ATSReport } from "@/components/cv/ATSChecksPanel";
import { PinnedFactsPanel } from "@/components/pins/PinnedFactsPanel";
import { type TruthfulnessReport } from "@/components/cv/TruthfulnessPanel";
import { type OutcomeCriticReport } from "@/components/cv/CriticAdvisoryPanel";
import { PostingTermsGate, PostingTermsReceipt } from "@/components/interview/PostingTermsCard";
import { fetchPostingTerms, termsBeforeGeneration, type PostingTermsState } from "@/lib/posting-terms";
import { decodeGained, formatGained, type StaleCVGained } from "@/lib/stale-cv";
import { dropDocumentName } from "@/lib/flow-routing";

// ADR-090 cl. 2 — Show me where searches the preview iframe, looked up at call time.
const CV_LOCATOR = makePreviewLocator(() => iframeDocument("cv-iframe"));

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

// Non-user-facing Material Symbols identifiers — JS consts to avoid the JSX literal rule
const GROWTH_ICON = "trending_up";
const CLOSE_ICON = "close";

type Phase = "photo_prompt" | "template_select" | "generating" | "preview" | "complete";
type CVTemplate = "classic_german" | "modern_swiss" | "executive" | "tech_developer" | "creative_sidebar" | "academic" | "compact_pro";
const CV_TEMPLATES: readonly CVTemplate[] = ["classic_german", "modern_swiss", "executive", "tech_developer", "creative_sidebar", "academic", "compact_pro"];

interface FlowState {
  job_id: string;
  current_step?: string;
  application_id?: string | null;
  job_summary?: { role_title: string } | null;
  gap_summary?: {
    match_score: number;
    gaps?: Array<{ id: string; label: string }>;
    sections?: Array<{ section_id: string; label: string; content: string; has_override: boolean; gaps: Array<{ id: string; label: string }> }>;
    detected_company?: { name: string; hex: string } | null;
    current_accent_hex?: string | null;
  } | null;
  // D-1: the backend's CVSummary is {cv_id, pdf_url, expires_at} — no sections.
  // Section labels come from GET /api/cv/{id}/sections (`cvSections`).
  // 789:254 (ADR-016 amended 2026-11-07): `predates_interview` — an interview
  // door added a fact after this CV was generated (names the interview in the
  // strip; founder B8-13 dropped the auto-start it used to drive);
  // `profile_updated_since` (F-2 (2)) — the profile's CONTENT changed after it,
  // from any door (drives the strip). Both facts, ADR-062 cl. 1.
  cv_summary?: {
    cv_id: string;
    pdf_url: string;
    expires_at: string;
    predates_interview?: boolean;
    profile_updated_since?: boolean;
  } | null;
  cover_letter_summary?: { cover_letter_id: string } | null;
}

export default function CVPage({
  params,
}: {
  params: Promise<{ flowId: string }>;
}) {
  const { flowId } = use(params);
  const router = useRouter();
  const t = useTranslations("cv");
  const locale = useLocale();
  const tDoc = useTranslations("document");
  const tProfile = useTranslations("profile");
  const tEdit = useTranslations("editTab");
  const tCertificates = useTranslations("cvCertificates");

  const [phase, setPhase] = useState<Phase | null>(null); // null = initializing
  const [cvId, setCvId] = useState<string | null>(null);
  const [template, setTemplate] = useState<CVTemplate>("classic_german");
  const [flowState, setFlowState] = useState<FlowState | null>(null);
  const [isGenerating, setIsGenerating] = useState(false);
  // Why the generation running now is written (its subtitle): the strip's
  // [Neu erstellen] says "interview" when the CV predates interview answers,
  // and is source-neutral otherwise (an import or a manual edit — A-12).
  // Founder B8-13 (2026-11-13): no generation starts without that click.
  const [regenReason, setRegenReason] = useState<"interview" | "profile" | null>(null);
  // MD-G36 (item 5): the newest attempt for this job failed while an older ready
  // version is on screen — the preview says the new version was not created.
  const [newerAttemptFailed, setNewerAttemptFailed] = useState(false);
  const [profilePhotoUrl, setProfilePhotoUrl] = useState<string | null>(null);
  const [showCoverLetterModal, setShowCoverLetterModal] = useState(false);
  // ADR-040 (amended 2026-07-04): the pre-download AI-content notice (nudge, not gate).
  // `null` = closed. US298 (E057 task 1.5): carries WHICH format the notice
  // gates — the same notice, extended (ADR-079 cl.6), not a second surface
  // for the .docx export.
  const [downloadNotice, setDownloadNotice] = useState<{
    canSuppress: boolean;
    format: "pdf" | "docx";
    /** ADR-107: the server's count, read at the click when no report was in hand. */
    points?: DownloadPoints | null;
    unknown?: boolean;
  } | null>(null);
  // E039/US218 natural-moment prompt: after a download, offer to mark the
  // application as applied (only when it's still in `tracking`). `null` = closed.
  // Carries the downloaded CV id so confirming also pins the sent version (US219).
  const [markAppliedPrompt, setMarkAppliedPrompt] = useState<{
    applicationId: string;
    stampAppliedAt: boolean;
    submittedCvId?: string;
  } | null>(null);
  // E039/US221: arrived via one-click re-tailor — the new version explains
  // itself ("changed because your profile gained X"). null = normal visit.
  // Read from window.location on mount (useSearchParams would force a
  // Suspense boundary on this page for no gain).
  const [retailoredGained, setRetailoredGained] = useState<StaleCVGained[] | null>(null);
  // Sorbet WP-Q10 — the posting-terms card before ANY generation started on this
  // page (first generate, regenerate, template switch), and its receipt.
  const [termsGate, setTermsGate] = useState<{ state: PostingTermsState; run: () => void } | null>(null);
  const [termsReceipt, setTermsReceipt] = useState<string[]>([]);
  const { panelOpen, setPanelOpen, activeTab: activeSidebarTab, setActiveTab: setActiveSidebarTab } = useDocumentPanel(flowId);
  // Bumped when the review marked a place: the preview brings it into view.
  const [revealNonce, setRevealNonce] = useState(0);
  const onLocated = useCallback(() => setRevealNonce((n) => n + 1), []);
  // #667 (ADR-081 cl. 3 amended 2026-09-11): the review surface's fourth handle
  // moves the user to *Bearbeiten*, so the active tab stops being the panel's
  // private state. The gap request carries a nonce so the SAME gap can be
  // opened twice — a bare id would be an unchanged value and would not fire.
  const [editorGapRequest, setEditorGapRequest] = useState<
    { gapId: string; nonce: number } | null
  >(null);
  const [atsReport, setAtsReport] = useState<ATSReport>(null);
  // E043/US247: truthfulness self-audit report, fetched alongside the ATS report.
  const [truthReport, setTruthReport] = useState<TruthfulnessReport>(null);
  // ADR-060/E049 49.6: outcome critic advisory report (Pass A, this mount).
  const [criticReport, setCriticReport] = useState<OutcomeCriticReport>(null);
  // #786 / T-2: the writing loop's review steps that did not run (status door).
  // Keyed by the CV it belongs to, so a new version never shows the old record.
  const [degradationFor, setDegradationFor] = useState<{ cvId: string; steps: DegradedReviewStep[] | null } | null>(
    null,
  );
  // E042/US239 (ADR-051 §1): per-generation page-target override, sent as
  // `target_pages` in the generate POST body. Defaults to the user's
  // `target_cv_pages` setting when set, else the DACH standard (2).
  const [targetPages, setTargetPages] = useState<number>(2);
  // Bumping this counter re-fetches the ATS report after a section save (backend re-audits asynchronously)
  const [atsRefresh, setAtsRefresh] = useState(0);
  // E054/US289: the previewed CV's PINNED language (ADR-038 clause 3b) — badge
  // + language-switch state. null = legacy row without a pin (no badge).
  const [docLanguage, setDocLanguage] = useState<"de" | "en" | null>(null);
  // ADR-090 cl. 6: the per-document review decisions, riding on the ATS-report
  // response. `null` = none recorded (or a backend that predates the field).
  const [reviewState, setReviewState] = useState<ReviewState | null>(null);
  // ADR-107 (DL-1): the open points the download notices name — a download is never
  // refused; the person is informed (shape a above the buttons, shape b at the click).
  const downloadPoints = openPointsAtDownload(atsReport, reviewState);
  // ADR-090 cl. 2: bumps on every preview (re)load — marks do not survive one.
  const [previewVersion, setPreviewVersion] = useState(0);
  // ADR-099 cl. 3/7: the page-length card is ONE counted row of the review list while undecided.
  const [pageCardOpen, setPageCardOpen] = useState(false);
  // ADR-090 cl. 3: bumps when a review action rewrote the document, so the
  // section editor re-reads the sections instead of saving stale text over the rewrite.
  const [docVersion, setDocVersion] = useState(0);
  // ADR-090 cl. 5: *Let me edit it* — the section editor opens on the place.
  const [findingEditRequest, setFindingEditRequest] = useState<
    { targets: LocateTarget[] | null; placeIndex: number; nonce: number; sectionId?: string | null } | null
  >(null);
  // The finding the editor was opened from; a save then reports `review/edited`.
  const editFindingKey = useRef<string | null>(null);
  // Monotonic: ContentTab consumes a request once by its nonce, so the request itself
  // is never cleared by a consumer.
  const findingNonce = useRef(0);
  // E058/US300 (ADR-081 cl. 2, group 3): the gap-analysis clusters.
  // `null` means NOT LOADED, and the surface renders that as *unknown* rather
  // than as zero (clause 9) — an empty array is the different statement
  // "loaded, none found".
  const [gapClusters, setGapClusters] = useState<GapHintItem[] | null>(null);
  // R2-8 (8), build 4 (WP-T hunk): the CV whose four review fetches have all
  // settled. Until then a `null` report means "not loaded yet", not "did not
  // run" — the surface shows a loading line, no verdict and no badge count.
  const [reviewLoadedFor, setReviewLoadedFor] = useState<string | null>(null);
  // Sorbet F-8 (MD-G9 D-4): a saved edit is re-checked in the background (minutes);
  // until the read door says it settled, nothing here may look "ready".
  const recheck = useAuditRecheck(
    cvId && phase === "preview" ? `${API_BASE}/api/cv/${cvId}/ats-report` : null,
    (data) => {
      setAtsReport((data.report as ATSReport) ?? null);
      setReviewState(refreshedState({ review_state: (data.review_state as ReviewState | null) ?? null }));
      // the other reports are re-read too; the panel loads until they are in
      setReviewLoadedFor(null);
      setAtsRefresh((n) => n + 1);
    },
  );
  // ADR-112 (#894): the CV's certificates, and whether their list is what the review
  // tab shows. Read again with every report read; an act answers with the new list.
  const [certificates, setCertificates] = useState<CvCertificates | null>(null);
  const [certificatesOpen, setCertificatesOpen] = useState(false);
  useEffect(() => {
    if (!cvId || phase !== "preview") return;
    let cancelled = false;
    fetchCvCertificates(cvId)
      .then((c) => !cancelled && setCertificates(c))
      .catch(() => {
        // Non-fatal: no line, the review tab stays as it is.
      });
    return () => {
      cancelled = true;
    };
  }, [cvId, phase, atsRefresh]);
  // R2-10 (F1-2, lead G hunk): the job's open requirements — review group 3
  // shows the gaps page's number. `undefined` until read / no gap row.
  const [openRequirements, setOpenRequirements] = useState<string[] | null | undefined>(undefined);
  // D-1: the CV's sections as the section editor gets them — labels and
  // override flags for the take-out result and the language switch.
  const [cvSections, setCvSections] = useState<SectionItem[]>([]);
  // F-4b (founder ruling, 2026-09-11): the CV's own signature override
  // (null = use the kind default) plus the resolved effective state and
  // whether a signature is on file at all — all three seeded from the
  // status response, same effect as docLanguage/template below.
  const [signatureOverride, setSignatureOverride] = useState<boolean | null>(null);
  const [signatureEffective, setSignatureEffective] = useState(false);
  const [signatureAvailable, setSignatureAvailable] = useState(false);
  // The CV kind default (`signature_in_cv`, F-0 default OFF) — words the
  // control's "Standard (an|aus)" option; seeded from /api/settings.
  const [signatureKindDefaultOn, setSignatureKindDefaultOn] = useState(false);
  const [signatureSaving, setSignatureSaving] = useState(false);

  const cvDocRef = useRef<CVDocumentHandle>(null);

  // #737 (WP-E) — the Edit tab knows why the user is here and what a save did.
  const [editContext, setEditContext] = useState<EditContext | null>(null);
  const [saveReceipt, setSaveReceipt] = useState<SaveReceipt | null>(null);
  // The label of the finding the editor was opened from, for the receipt.
  const editFindingLabel = useRef<string | null>(null);
  // #737 — an unsaved section draft, and the navigation it is holding back.
  // RefinementSidebar renders only the active tab, so leaving *Bearbeiten*
  // unmounts the editor and the draft is lost (Finetuner Branch B).
  const [editDraft, setEditDraft] = useState<{ dirty: boolean; label: string | null }>({ dirty: false, label: null });
  const [pendingNav, setPendingNav] = useState<PageNav | null>(null);
  const [pendingNavBusy, setPendingNavBusy] = useState(false);
  const [pendingNavFailed, setPendingNavFailed] = useState(false);
  // Adversarial finding 11: the draft also holds back a reload / tab close
  // (beforeunload), every in-app link (shell, stepper) and the browser's back
  // button — not only the tab strip.
  const draftGuard = useUnsavedDraftGuard(editDraft.dirty, (nav) => {
    setPendingNavFailed(false);
    setPendingNav(nav);
  });
  const contentTabRef = useRef<ContentTabHandle>(null);
  // F-4 — the download the dialog released. It starts on the next render, so it sees the
  // re-check a save has just started (ADR-107: the notice names it).
  const [releasedDownload, setReleasedDownload] = useState<DownloadNav | null>(null);
  // #892: the section open in the editor — the preview draws its frame.
  const [editingSection, setEditingSection] = useState<string | null>(null);
  // #737 — the one confirmation in front of every new-version path.
  const [newVersionAction, setNewVersionAction] = useState<(() => void) | null>(null);

  // ADR-090: a review action answered with the refreshed reports and state.
  const applyReviewRefresh = useCallback(
    (refresh: ReviewRefresh, opts: { documentChanged: boolean }) => {
      const report = refreshedReport(refresh);
      if (report !== undefined) setAtsReport(report);
      if (refresh.truthfulness) setTruthReport(refresh.truthfulness);
      setReviewState(refreshedState(refresh));
      if (opts.documentChanged) {
        cvDocRef.current?.refresh();
        setDocVersion((v) => v + 1);
        // The editor remounts on the rewritten text — no draft survives it.
        setEditDraft({ dirty: false, label: null });
        setFindingEditRequest(null);
      }
    },
    [],
  );

  // #702 (RULING R-2 = A, MD2-9): *In den Lebenslauf übernehmen* on the letter's
  // cross-document card lands here with `?tab=edit` — the top of the Edit tab,
  // nothing pre-filled.
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("tab") === "edit") setActiveSidebarTab("edit");
  }, [setActiveSidebarTab]);

  // #737: arrived from the letter's cross-document card with its item key —
  // keep the letter-only facts in view on the Edit tab. Read from the letter's
  // OWN critic report (the same `cross_document` item the card showed), so no
  // document text travels in the URL; a failed read just shows no strip.
  const letterIdForContext = flowState?.cover_letter_summary?.cover_letter_id ?? null;
  useEffect(() => {
    const key = new URLSearchParams(window.location.search).get("xdoc");
    if (!key || !letterIdForContext) return;
    let cancelled = false;
    fetch(`${API_BASE}/api/cover-letter/${letterIdForContext}/critic-report`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { report: OutcomeCriticReport } | null) => {
        // `xdoc` is an opaque handle (finding 9), resolved against the report.
        const item = data?.report?.cross_document?.find((i) => crossDocumentHandle(i.key) === key);
        if (!cancelled && item) setEditContext({ kind: "letter", facts: letterOnlyFacts(item) });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [letterIdForContext]);

  useEffect(() => {
    const param = new URLSearchParams(window.location.search).get("retailored");
    if (param) setRetailoredGained(decodeGained(param));
  }, []);

  // Sorbet WP-Q10 — arrived from the completion screen's card with terms added:
  // the receipt names them (the answer's own record, read back).
  const receiptJobId = flowState?.job_id;
  useEffect(() => {
    if (!receiptJobId) return;
    if (new URLSearchParams(window.location.search).get("postingTerms") !== "added") return;
    let cancelled = false;
    void fetchPostingTerms(receiptJobId).then((s) => {
      if (!cancelled && s) setTermsReceipt(s.confirmed);
    });
    return () => {
      cancelled = true;
    };
  }, [receiptJobId]);

  // E042/US239: seed the page-target selector from the user's saved default.
  // A settings failure just keeps the DACH-standard (2) default — never a gate.
  useEffect(() => {
    let cancelled = false;
    getSettings()
      .then((s) => {
        if (cancelled) return;
        setTargetPages(s.target_cv_pages ?? 2);
        // F-4b: the CV kind default (F-0: off) — a settings failure keeps the
        // founder default rather than claiming "on".
        setSignatureKindDefaultOn(s.signature_in_cv ?? false);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  // Restore state from server on mount — determine correct phase before rendering
  useEffect(() => {
    // Under StrictMode (the dev server) this effect runs twice. Only the run whose effect
    // is still mounted may set state: a cleaned-up run that answered late could put the
    // page back to the photo question after the remembered skip had moved it on.
    let cancelled = false;
    function unlessCancelled<A extends unknown[]>(fn: (...args: A) => void) {
      return (...args: A) => {
        if (!cancelled) fn(...args);
      };
    }
    const live = {
      setPhase: unlessCancelled(setPhase),
      setCvId: unlessCancelled(setCvId),
      setFlowState: unlessCancelled(setFlowState),
      setProfilePhotoUrl: unlessCancelled(setProfilePhotoUrl),
      setNewerAttemptFailed: unlessCancelled(setNewerAttemptFailed),
    };
    async function advanceFlow(cvId: string) {
      // Advance through cv_generation → complete, ignoring errors if already past that step
      try {
        await fetch(`${API_BASE}/api/flow/${flowId}/advance`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ step: "cv_generation", artifact_id: cvId }),
        });
      } catch {}
      try {
        await fetch(`${API_BASE}/api/flow/${flowId}/advance`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ step: "complete", artifact_id: cvId }),
        });
      } catch {}
    }

    async function newestAttemptFailedOver(jobId: string | undefined, shownCvId: string): Promise<boolean> {
      if (!jobId) return false;
      try {
        const r = await fetch(`${API_BASE}/api/cv?job_id=${jobId}`);
        if (!r.ok) return false;
        const list: Array<{ cv_id: string; status: string }> = await r.json();
        return list[0]?.status === "failed" && list[0].cv_id !== shownCvId;
      } catch {
        return false;
      }
    }

    async function init() {
      try {
        const res = await fetch(`${API_BASE}/api/flow/${flowId}/state`);
        if (!res.ok) {
          live.setPhase("template_select");
          return;
        }
        const fs: FlowState = await res.json();
        live.setFlowState(fs);
        // Gate-blockers delivery finding 8: a CV named in the URL (the documents
        // list's "Öffnen") is shown as it is — a ready CV of THIS posting, with
        // its review card — whichever CV the flow recorded and at whatever step
        // the flow stands. An agent keeps its own flow (AGENT_GUIDE); opening a
        // document never advances it.
        const namedCvId = new URLSearchParams(window.location.search).get("cv");
        if (namedCvId && namedCvId !== fs.cv_summary?.cv_id) {
          try {
            const namedRes = await fetch(`${API_BASE}/api/cv?job_id=${fs.job_id}`);
            if (namedRes.ok) {
              const jobCvs: Array<{ cv_id: string; status: string }> = await namedRes.json();
              if (jobCvs.some((c) => c.cv_id === namedCvId && c.status === "ready")) {
                live.setCvId(namedCvId);
                live.setPhase("preview");
                return;
              }
            }
          } catch {
            // Non-fatal — the page opens as it would without the name
          }
        }
        if (fs.cv_summary?.cv_id) {
          live.setCvId(fs.cv_summary.cv_id);
          live.setPhase("preview");
          // MD-G36 (item 5): the newest attempt for the job decides — a failed attempt
          // newer than the CV on screen is said, never hidden behind it.
          void newestAttemptFailedOver(fs.job_id, fs.cv_summary.cv_id).then(live.setNewerAttemptFailed);
          if (fs.current_step === "cv_generation") {
            // The flow never reached `complete` (the page was left before the
            // browser advanced it, or the person came back from the interview).
            // Finish it on the CV on screen. A CV older than interview answers
            // is NOT rewritten on arrival (founder B8-13, 2026-11-13): the strip
            // says so and offers the new version; no provider call without a click.
            void advanceFlow(fs.cv_summary.cv_id);
          }
          return;
        }

        // No CV in flow state — check if there's a ready or in-progress CV for this job
        // (happens when the user navigates away before the flow advance completes)
        try {
          const cvListRes = await fetch(`${API_BASE}/api/cv?job_id=${fs.job_id}`);
          if (cvListRes.ok) {
            const cvList: Array<{ cv_id: string; status: string }> = await cvListRes.json();
            const mostRecent = cvList[0];
            if (mostRecent?.status === "ready") {
              await advanceFlow(mostRecent.cv_id);
              live.setCvId(mostRecent.cv_id);
              live.setPhase("preview");
              return;
            }
            // DH item 6 (Sorbet invite-gate delivery run): a backend stop marks the
            // running render failed; a reload then fell through to the template
            // picker with no trace of it. The newest attempt's failure is shown
            // where the open page showed it ("Generierung fehlgeschlagen. Erneut
            // versuchen →", which leads to the picker).
            if (
              mostRecent?.status === "pending" ||
              mostRecent?.status === "generating" ||
              mostRecent?.status === "failed"
            ) {
                // MD-G36 (item 5, was MD-G32 X-8): a failed newest attempt with an
              // older ready version of the same job shows THAT version, and says
              // the new one was not created (with "Erneut versuchen").
              const earlier = cvList.slice(1).find((c) => c.status === "ready");
              if (mostRecent.status === "failed" && earlier) {
                await advanceFlow(earlier.cv_id);
                live.setCvId(earlier.cv_id);
                live.setNewerAttemptFailed(true);
                live.setPhase("preview");
                return;
              }
              live.setCvId(mostRecent.cv_id);
              live.setPhase("generating");
              return;
            }
          }
        } catch {
          // Non-fatal — fall through
        }

        // No existing CV — check if user has a profile photo
        try {
          const profileRes = await fetch(`${API_BASE}/api/profile`);
          if (profileRes.ok) {
            const profileData = await profileRes.json();
            const photoUrl: string | null =
              profileData?.profile?.personal_info?.photo_url ?? null;
            live.setProfilePhotoUrl(photoUrl);
            live.setPhase(photoUrl ? "template_select" : "photo_prompt");
            return;
          }
        } catch {
          // Non-fatal — fall through to template_select
        }
        live.setPhase("template_select");
      } catch {
        // Non-fatal — user sees template picker
        live.setPhase("template_select");
      }
    }
    void init();
    return () => {
      cancelled = true;
    };
  }, [flowId]);

  // Fetch ATS report once a CV is ready; re-fetch when atsRefresh is bumped (e.g. after section save).
  // Gate on phase === "preview": cvId is set while the CV is still "generating" (the report isn't
  // persisted yet → null), and handleReady reuses the SAME cvId, so a cvId-only dependency would
  // never re-fire after readiness and the panel would stay "unavailable". Re-running on the phase
  // transition (mirrors the cover-letter page's `phase === "ready"` guard) fetches a present report.
  useEffect(() => {
    if (!cvId || phase !== "preview") return;
    async function fetchAtsReport() {
      // Sorbet F-9: the answer counts only for the save it was requested under.
      const reading = recheck.readToken();
      try {
        const res = await fetch(`${API_BASE}/api/cv/${cvId}/ats-report`);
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
        const res = await fetch(`${API_BASE}/api/cv/${cvId}/truthfulness-report`);
        if (!res.ok) return;
        const data: { report: TruthfulnessReport } = await res.json();
        setTruthReport(data.report ?? null);
      } catch {
        // Non-fatal — panel shows unavailable state
      }
    }
    async function fetchCriticReport() {
      try {
        const res = await fetch(`${API_BASE}/api/cv/${cvId}/critic-report`);
        if (!res.ok) return;
        const data: { report: OutcomeCriticReport } = await res.json();
        setCriticReport(data.report ?? null);
      } catch {
        // Non-fatal — advisory panel simply doesn't render
      }
    }
    // ADR-081 cl. 2 group 3 / cl. 9: the gap-analysis clusters. This is the
    // SAME door ContentTab reads for the section editor; the surface reads it
    // for the cluster half of groups 2 and 3. A failure leaves the state at
    // `null`, which renders as *unknown* — never as "no gaps found".
    async function fetchGapClusters() {
      try {
        const res = await fetch(`${API_BASE}/api/cv/${cvId}/sections`);
        if (!res.ok) return;
        const data: { sections?: SectionItem[]; general_gaps?: GapHintItem[] } = await res.json();
        setCvSections(data.sections ?? []);
        const all = [
          ...(data.sections ?? []).flatMap((s) => s.gaps ?? []),
          ...(data.general_gaps ?? []),
        ];
        setGapClusters(all);
      } catch {
        // Non-fatal — the group renders *unknown*, which is the honest state.
      }
    }
    // R2-10: the same row the gaps page counts (a GET — never a recompute).
    async function fetchOpenRequirements() {
      const jobId = flowState?.job_id;
      if (!jobId) return;
      try {
        const res = await fetch(`${API_BASE}/api/job/${jobId}/gaps`);
        if (res.status === 404) return; // no gap row: keep the legacy grouping
        if (!res.ok) {
          setOpenRequirements(null);
          return;
        }
        setOpenRequirements(openRequirementConcepts(await res.json()));
      } catch {
        setOpenRequirements(null); // group 3 renders *unknown*, never zero
      }
    }
    const forCv = cvId;
    void Promise.allSettled([
      fetchAtsReport(),
      fetchTruthReport(),
      fetchCriticReport(),
      fetchGapClusters(),
      fetchOpenRequirements(),
    ]).then(() => setReviewLoadedFor(forCv));
  }, [cvId, phase, atsRefresh, flowState?.job_id]);

  // D-1: after a review action rewrote the document, re-read the sections
  // (labels, override flags) — NOT the reports: the action's response already
  // carried the re-audited ones, and a second GET could only race them.
  useEffect(() => {
    if (!cvId || phase !== "preview" || docVersion === 0) return;
    let cancelled = false;
    fetch(`${API_BASE}/api/cv/${cvId}/sections`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data: { sections?: SectionItem[] } | null) => {
        if (!cancelled && data) setCvSections(data.sections ?? []);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [cvId, phase, docVersion]);

  // E054/US289: read the previewed CV's pinned document_language (badge +
  // switch) and seed the template from the status response — after a reload
  // the local template state would otherwise default to classic_german and
  // "regenerate in the same template" (incl. the language switch) would
  // silently change the template.
  useEffect(() => {
    if (!cvId || phase !== "preview") return;
    let cancelled = false;
    fetch(`${API_BASE}/api/cv/${cvId}/status`)
      .then((res) => (res.ok ? res.json() : null))
      .then(
        (
          data: {
            document_language?: "de" | "en" | null;
            template?: string | null;
            // F-4b (founder ruling, 2026-09-11): the per-document signature
            // override and its resolved state.
            signature_override?: boolean | null;
            signature_effective?: boolean;
            signature_available?: boolean;
            // #786 / T-2 (ADR-081 cl. 9 amended): null = not recorded.
            review_degradation?: DegradedReviewStep[] | null;
          } | null,
        ) => {
          if (cancelled || !data) return;
          setDocLanguage(data.document_language ?? null);
          setDegradationFor({ cvId, steps: data.review_degradation ?? null });
          if (data.template && (CV_TEMPLATES as readonly string[]).includes(data.template)) {
            setTemplate(data.template as CVTemplate);
          }
          setSignatureOverride(data.signature_override ?? null);
          setSignatureEffective(data.signature_effective ?? false);
          setSignatureAvailable(data.signature_available ?? false);
        },
      )
      .catch(() => {
        // Non-fatal — no badge, template keeps its current value
      });
    return () => {
      cancelled = true;
    };
  }, [cvId, phase]);

  // Sorbet WP-Q10 — one dialog element for both render branches of this page.
  const termsGateDialog =
    termsGate && flowState ? (
      <PostingTermsGate
        jobId={flowState.job_id}
        state={termsGate.state}
        onCancel={() => setTermsGate(null)}
        onAnswered={(answered) => {
          const run = termsGate.run;
          setTermsGate(null);
          setTermsReceipt(answered.confirmed);
          run();
        }}
      />
    ) : null;

  async function handleGenerate(tpl: CVTemplate, pages: number = targetPages) {
    if (!flowState) return;
    // Sorbet WP-Q10 (ruling Q7-2): every generation from this page asks the
    // posting-terms question first while terms are unanswered — after the
    // allowance (DH item 5): a refused application stops before the list.
    const terms = await termsBeforeGeneration(flowState.job_id);
    if (terms === "refused") return;
    if (terms) {
      setTermsGate({ state: terms, run: () => void startGeneration(tpl, pages) });
      return;
    }
    await startGeneration(tpl, pages);
  }

  async function startGeneration(tpl: CVTemplate, pages: number) {
    if (!flowState) return;
    setTemplate(tpl);
    setIsGenerating(true);
    try {
      const res = await fetch(`${API_BASE}/api/cv/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: flowState.job_id, template: tpl, target_pages: pages }),
      });
      if (!res.ok) return;
      const data: { cv_id: string; status: string; expires_at: string } = await res.json();
      dropDocumentName("cv");
      setCvId(data.cv_id);
      setPhase("generating");
    } finally {
      setIsGenerating(false);
    }
  }

  function handleReady(readyCvId: string) {
    setCvId(readyCvId);
    setRegenReason(null);
    setNewerAttemptFailed(false);
    fetch(`${API_BASE}/api/flow/${flowId}/advance`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ step: "complete", artifact_id: readyCvId }),
    })
      .then(() => fetch(`${API_BASE}/api/flow/${flowId}/state`))
      .then((r) => r.json())
      .then((fs: FlowState) => setFlowState(fs))
      .catch(() => {});
    setPhase("preview");
  }

  async function handleDownloadPdf() {
    try {
      const res = await fetch(`${API_BASE}/api/cv/${cvId}/pdf`);
      if (!res.ok) return;
      const blob = await res.blob();
      const disposition = res.headers.get("Content-Disposition") ?? "";
      const match = disposition.match(/filename="([^"]+)"/);
      const filename = match?.[1] ?? `lebenslauf-${cvId!.slice(0, 8)}.pdf`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
      void offerMarkApplied();
    } catch {
      // silently fail
    }
  }

  // US298 (E057 task 1.5, ADR-079): the editable Word export. Mirrors
  // handleDownloadPdf exactly — same on-demand REST door
  // (GET /api/cv/{id}/docx, already live), only the extension, fallback
  // filename and the Content-Disposition parser (the shared helper, rather
  // than this file's own inline PDF regex) differ.
  async function handleDownloadDocx() {
    try {
      const res = await fetch(`${API_BASE}/api/cv/${cvId}/docx`);
      if (!res.ok) return;
      const blob = await res.blob();
      const filename =
        extractFilenameFromContentDisposition(res.headers.get("Content-Disposition")) ??
        `lebenslauf-${cvId!.slice(0, 8)}.docx`;
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
      void offerMarkApplied();
    } catch {
      // silently fail
    }
  }

  // The download is the cheapest truthful moment to update the pipeline status
  // (E039/US218, FMEA JF-E-P2.1). Only nudge while the application is still
  // `tracking` — anything later means the user already maintains the status.
  async function offerMarkApplied() {
    const applicationId = flowState?.application_id;
    if (!applicationId) return;
    try {
      const app = await getApplication(applicationId);
      if (app.user_status === "tracking") {
        setMarkAppliedPrompt({
          applicationId,
          stampAppliedAt: app.applied_at == null,
          submittedCvId: cvId ?? undefined,
        });
      }
    } catch {
      // Best-effort — no prompt is fine.
    }
  }

  // F-4b (founder ruling, 2026-09-11): set this CV's per-document signature
  // override. Optimistic — the control repaints from the response rather than
  // waiting for a refetch, so toggling and re-downloading (no regeneration
  // needed) feels immediate. A failed PATCH rolls the control back.
  async function handleSignatureOverrideChange(value: boolean | null) {
    if (!cvId || signatureSaving) return;
    const previous = { override: signatureOverride, effective: signatureEffective };
    setSignatureSaving(true);
    setSignatureOverride(value);
    try {
      const res = await fetch(`${API_BASE}/api/cv/${cvId}/signature`, {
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

  // ADR-040 amendment: show the AI-content notice unless dismissed-forever. A
  // settings failure degrades to "show the notice" — never a gate (ADR-040 §4).
  // US298: the SAME gate now also covers the office (.docx) export —
  // `format` says which download the notice (and a subsequent confirm) is for.
  async function requestDownload(format: "pdf" | "docx" = "pdf") {
    if (!cvId) return;
    const hideNotice = await getSettings()
      .then((s) => s.hide_predownload_notice)
      .catch(() => false);
    // ADR-107 (DL-3, shape b): while points are open or a re-check runs, the notice
    // names them at EVERY download — "don't show again" and the session-once rule
    // apply only when nothing is open.
    let informing = recheck.pending || downloadPoints.open;
    // ADR-107 (dl-1 adversarial finding 2): no report in hand at the click (still loading,
    // or the read failed) — ask the server, never let the file out uninformed.
    let atClick: { points: DownloadPoints | null; unknown: boolean } = { points: null, unknown: false };
    if (!informing && atsReport === null && cvId) {
      atClick = await readOpenPointsAtClick(`${API_BASE}/api/cv/${cvId}/status`);
      informing = atClick.points !== null || atClick.unknown;
    }
    // #789 / F2-1: once per document set (this flow) per browser session.
    if (!informing && (hideNotice || predownloadNoticeSeen(flowState?.application_id ?? flowId))) {
      if (format === "docx") void handleDownloadDocx();
      else void handleDownloadPdf();
      return;
    }
    setDownloadNotice({ canSuppress: true, format, points: atClick.points, unknown: atClick.unknown });
  }
  useEffect(() => {
    if (!releasedDownload) return;
    setReleasedDownload(null);
    void requestDownload(releasedDownload.format);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [releasedDownload]);

  // --- Preview phase: 70/30 split ---
  if (phase === "preview" && cvId) {
    const isExpired = flowState?.cv_summary
      ? new Date(flowState.cv_summary.expires_at) < new Date()
      : false;

    const validity = flowState?.cv_summary
      ? {
          label: isExpired
            ? t("expired")
            : tDoc("validUntil", { date: formatUiDate(flowState.cv_summary.expires_at, locale) }),
          level: (isExpired ? "critical" : "warning") as "critical" | "warning",
        }
      : null;

    const refreshPreviewAndAts = () => {
      cvDocRef.current?.refresh();
      // ADR-090 cl. 5: a save made from a finding asks the server to re-audit
      // (awaited) and record `edited` if the finding cleared.
      const findingKey = editFindingKey.current;
      if (findingKey && cvId) {
        editFindingKey.current = null;
        const label = editFindingLabel.current ?? findingKey;
        markEdited("cv", cvId, findingKey)
          .then((r) => {
            applyReviewRefresh(r, { documentChanged: false });
            // #737: what the re-audit says about the place he came from, read
            // from the refreshed report through the SAME grouping the review
            // tab renders — never a second rule (ADR-081 cl. 2 / cl. 4).
            const rep = refreshedReport(r);
            const g1 = buildReviewGroups({
              // `undefined` = the action did not carry it (keep ours); `null` = no report.
              atsReport: rep === undefined ? atsReport : rep,
              truthReport: r.truthfulness === undefined ? truthReport : r.truthfulness,
              criticReport,
              gapClusters,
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
              openCount: openGroup1Count(g1.items, r.review_state ?? reviewState),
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
      // Sorbet F-8: the save queued a background re-check (minutes, not ~1 s). Hold
      // "ready" from now on; the read below says whether it is still running, and
      // the recheck poll reads again every 3 s until it settled.
      recheck.start();
      setAtsRefresh((n) => n + 1);
    };

    // TF-9: the same name the section editor shows — the document's own heading
    // for a static section, the UI word only when the response has none.
    const sectionLabel = (sectionId: string): string => {
      const section = cvSections.find((s) => s.section_id === sectionId);
      if (section) return sectionDisplayLabel(section, t);
      if (sectionId === "introduction") return t("sectionIntroduction");
      if (sectionId === "skills") return t("sectionSkills");
      return sectionId;
    };

    // #892 — the edit button of a section on the page.
    const openSection = (sectionId: string) => {
      editFindingKey.current = null;
      setEditContext(null);
      setSaveReceipt(null);
      setPanelOpen(true);
      setActiveSidebarTab("edit");
      findingNonce.current += 1;
      setFindingEditRequest({ targets: null, placeIndex: 0, nonce: findingNonce.current, sectionId });
    };

    // #737 — leave *Bearbeiten* only past the unsaved-draft question.
    const proceedNav = (nav: PageNav) => {
      if (nav.kind === "download") {
        setReleasedDownload(nav);
        return;
      }
      if (nav.kind === "section") {
        openSection(nav.id);
        return;
      }
      if (nav.kind === "href") {
        draftGuard.release();
        router.push(nav.href);
        return;
      }
      if (nav.kind === "back") {
        // The guard entry is already popped; one more step leaves the page.
        draftGuard.release();
        window.history.back();
        return;
      }
      setActiveSidebarTab(nav.id);
      setCertificatesOpen(false);
      if (nav.id !== "edit") {
        // The strip belongs to one visit of the Edit tab.
        setEditContext(null);
        setSaveReceipt(null);
      }
    };
    const guardedNav = (nav: PageNav) => {
      // The button of the section that is already open: nothing to leave.
      if (nav.kind === "section" && nav.id === editingSection) {
        setPanelOpen(true);
        contentTabRef.current?.focusEditor();
        return;
      }
      const leavingEdit = activeSidebarTab === "edit" && !(nav.kind === "tab" && nav.id === "edit");
      if (leavingEdit && editDraft.dirty) {
        setPendingNavFailed(false);
        setPendingNav(nav);
        return;
      }
      proceedNav(nav);
    };
    // ADR-107 (DL-3): „Punkte ansehen" at the click — the review tab, on the point.
    const showOpenPoints = () => {
      setDownloadNotice(null);
      setPanelOpen(true);
      guardedNav({ kind: "tab", id: "review" });
      scrollToOpenPoints();
    };
    const handleDraftChange = (dirty: boolean, label?: string | null) =>
      setEditDraft((prev) =>
        prev.dirty === dirty && prev.label === (label ?? null) ? prev : { dirty, label: label ?? null },
      );
    const editContextBack =
      editContext?.kind === "letter"
        ? () => guardedNav({ kind: "href", href: `/flow/${flowId}/cover-letter` })
        : editContext
          ? () => guardedNav({ kind: "tab", id: "review" })
          : undefined;
    const editContextStrip = (
      <EditContextStrip
        context={editContext}
        receipt={saveReceipt}
        onBack={editContextBack}
        onDismiss={editContext ? () => setEditContext(null) : undefined}
      />
    );
    // #737 — every path to a new CV version goes through one confirmation that
    // names the edited sections (the language switch keeps its own notice).
    const editedSectionLabels = cvSections
      .filter((s) => s.has_override)
      .map((s) => sectionLabel(s.section_id));
    const requestNewVersion = (action: () => void) => setNewVersionAction(() => action);

    const handleEditFinding = (req: EditFindingRequest) => {
      // D1: the "changed after the last check" card is not a finding — a save from it
      // is a plain save (the row stays counted until "Passt so"), never a re-audit.
      const unreviewed = req.findingKey === TERMINAL_REVIEW_KEY;
      editFindingKey.current = unreviewed ? null : req.findingKey;
      editFindingLabel.current = req.label;
      setEditContext(
        unreviewed
          ? req.pointText
            ? { kind: "point", label: req.label, text: req.pointText }
            : { kind: "unreviewed", label: req.label }
          : { kind: "finding", label: req.label, form: req.targets?.[0]?.form ?? req.label },
      );
      setSaveReceipt(null);
      setActiveSidebarTab("edit");
      findingNonce.current += 1;
      setFindingEditRequest({
        targets: req.targets,
        placeIndex: req.placeIndex,
        nonce: findingNonce.current,
        sectionId: req.sectionId ?? null,
      });
    };

    const flowSummary = {
      job_summary: flowState?.job_summary?.role_title ?? null,
      gap_summary: {
        gaps: flowState?.gap_summary?.gaps ?? [],
        sections: flowState?.gap_summary?.sections ?? [],
      },
      cv_summary: { sections: cvSections },
    };

    // ADR-081 cl. 2 (E058/US300): the findings, ordered by the user's question.
    // R2-8 (8): see `reviewLoadedFor`.
    // Sorbet F-8: while the saved edit is re-checked the review shows its loading
    // state; a failed read meanwhile shows "not checked" (no report), never the old one.
    const recheckUnread = recheck.pending && recheck.readFailed;
    const reviewLoading = reviewLoadedFor !== cvId || (recheck.pending && !recheck.readFailed);
    const shownCertificates = certificates?.cv_id === cvId ? certificates : null;
    const certificatesView = certificatesOpen && activeSidebarTab === "review" ? shownCertificates : null;
    const openPoints = openPointsAtDownload(recheckUnread ? null : atsReport, reviewState);
    const reviewSurface = (
      <ReviewSurface
        documentKind="cv"
        documentId={cvId}
        degradation={degradationFor?.cvId === cvId ? degradationFor.steps : null}
        onRegenerate={() => requestNewVersion(() => void handleGenerate(template))}
        loading={reviewLoading}
        recheckRunning={recheckUnread}
        atsReport={recheckUnread ? null : atsReport}
        truthReport={recheckUnread ? null : truthReport}
        criticReport={criticReport}
        gapClusters={gapClusters}
        openRequirements={openRequirements}
        reviewState={reviewState}
        onRefresh={applyReviewRefresh}
        locator={CV_LOCATOR}
        previewVersion={previewVersion}
        onLocated={onLocated}
        onEditFinding={handleEditFinding}
        sectionLabel={sectionLabel}
        gapAnalysisHref={`/flow/${flowId}/gaps`}
        extraCards={[
          {
            // ADR-099 cl. 7: page length has ONE place — this card, in the review list.
            key: "page-length",
            counted: pageCardOpen,
            node: (
              <PageOverflowCard
                key={cvId}
                cvId={cvId}
                onOpenChange={setPageCardOpen}
                onContentChanged={() => {
                  cvDocRef.current?.refresh();
                  setAtsRefresh((n) => n + 1);
                }}
              />
            ),
          },
        ]}
        onResolveCluster={(gapId) => {
          // The EXISTING path for a gap cluster, unchanged: an honest gap can
          // only close through profile enrichment (#117 / ADR-019), so the
          // surface routes there rather than inviting a written claim. This is
          // not a new editing pass (ADR-076).
          void gapId;
          router.push("/profile");
        }}
        onOpenPins={() => {
          // 789:26 (founder 2026-10-22): group 2's pin handle, a GROUP-level
          // link — the pin panel lives on Aktionen (#737); nothing pre-filled.
          guardedNav({ kind: "tab", id: "actions" });
          window.setTimeout(() => {
            document
              .querySelector('[data-testid="pinned-facts-title"]')
              ?.scrollIntoView?.({ block: "start", behavior: "smooth" });
          }, 0);
        }}
        onEditGapSection={(gapId) => {
          // #667 / ADR-081 cl. 3 amended 2026-09-11 — the fourth handle. Move
          // the user to *Bearbeiten* and hand ContentTab the gap; ContentTab
          // still owns the routing decision (an honest gap goes to /profile,
          // #117), so this page never second-guesses the gap's kind.
          setActiveSidebarTab("edit");
          const gapLabel = gapClusters?.find((g) => g.id === gapId)?.label;
          setEditContext(gapLabel ? { kind: "gap", label: gapLabel } : null);
          setSaveReceipt(null);
          setEditorGapRequest((prev) => ({ gapId, nonce: (prev?.nonce ?? 0) + 1 }));
        }}
      >
        <CertificatesLine certificates={shownCertificates} onOpen={() => setCertificatesOpen(true)} />
      </ReviewSurface>
    );

    // ADR-081 cl. 6, carried onto the tab strip and the collapsed rail: group
    // 1's count is the one send-blocking number and may never be invisible.
    // ADR-099 cl. 3: the A+U rows the surface's headline counts — one function.
    // The badges read `tabBadge` below (TF-9).
    const group1Count = buildDeliveryView({
      atsReport: recheckUnread ? null : atsReport,
      truthReport: recheckUnread ? null : truthReport,
      criticReport,
      gapClusters,
      openRequirements,
      reviewState,
      degradation: degradationFor?.cvId === cvId ? degradationFor.steps : null,
      extraCounted: pageCardOpen ? 1 : 0,
      pageCardFromPage: true,
    }).count;
    // TF-9 (2026-12-23): ONE number. The tab and the phone badge show the points
    // to decide — what the header's draft badge, the yellow box and the headline's first
    // line name — and only when none is open the rows to look at, labelled apart.
    const tabBadge = reviewBadge(group1Count, openPoints);

    // #892: what the header and the footer used to carry beside the document.
    const infoBlock = (
      <DocumentInfoBlock
        matchScore={flowState?.gap_summary?.match_score != null ? flowState.gap_summary.match_score * 100 : null}
        validity={validity}
        signature={{
          available: signatureAvailable,
          kindDefaultOn: signatureKindDefaultOn,
          override: signatureOverride,
          onChange: (value) => void handleSignatureOverrideChange(value),
          saving: signatureSaving,
        }}
      />
    );

    const sidebarTabs: SidebarTab[] = [
      {
        id: "review",
        label: tDoc("tabReview"),
        icon: <ClipboardCheck className="w-4 h-4" aria-hidden="true" />,
        badge: !reviewLoading && tabBadge ? <ReviewTabBadge badge={tabBadge} /> : undefined,
        body: certificatesView ? (
          <CertificatesPanel
            cvId={certificatesView.cv_id}
            certificates={certificatesView}
            openPoints={openPoints.count}
            onBack={() => setCertificatesOpen(false)}
            onChanged={(next) => {
              setCertificates(next);
              // The server measured the CV and re-checks it now, as after a section save.
              cvDocRef.current?.refresh();
              recheck.start();
              setAtsRefresh((n) => n + 1);
            }}
          />
        ) : (
          reviewSurface
        ),
      },
      {
        id: "edit",
        label: tDoc("tabEdit"),
        icon: <Palette className="w-4 h-4" aria-hidden="true" />,
        body: (
          <div className="flex flex-col gap-3">
            {/* What remains of the old *Inhalt* tab: the section editor. Its
                gap cards moved into groups 2 and 3 of the review surface, which
                is what dissolves the "Inhalt" / "Prüfung" duplication (SF-DOOR.7's
                sibling) without either subsystem losing ownership of its data. */}
            {editContextStrip}
            <ContentTab
              ref={contentTabRef}
              key={`content-${docVersion}`}
              cvId={cvId}
              flowSummary={flowSummary}
              onSectionSave={refreshPreviewAndAts}
              onUnsavedChange={handleDraftChange}
              variant="sections"
              pendingGap={editorGapRequest}
              onPendingGapConsumed={() => setEditorGapRequest(null)}
              pendingFinding={findingEditRequest}
              onActiveSectionChange={setEditingSection}
            />
            {/* #737 (RULING E-1 = A): Bearbeiten changes THIS document — the
                sections and the accent colour. Pins, template and every
                regenerate make a NEW version and live on Aktionen. */}
            <DesignTab
            cvId={cvId}
            templateLabel={template === "classic_german" ? t("templateClassic") : t("templateModern")}
            detectedCompany={flowState?.gap_summary?.detected_company ?? null}
            currentAccentHex={flowState?.gap_summary?.current_accent_hex ?? "#003399"}
            onColorApplied={() => {
              // A colour change re-renders only (Branch E) — no save receipt.
              cvDocRef.current?.refresh();
              // Sorbet F-8: read now; a re-check still running keeps the poll on.
              setAtsRefresh((n) => n + 1);
            }}
            />
            <p className="px-3 pb-3 text-xs text-on-surface-variant" data-testid="edit-new-version-pointer">
              {tEdit("newVersionPointer")}
            </p>
          </div>
        ),
      },
      {
        id: "actions",
        label: t("actionsTab"),
        icon: <Zap className="w-4 h-4" aria-hidden="true" />,
        body: (
          <>
          {infoBlock}
          <CVActionsTab
            flowId={flowId}
            applicationId={flowState?.application_id ?? null}
            coverLetterId={flowState?.cover_letter_summary?.cover_letter_id ?? null}
            cvId={cvId}
            onGenerateCoverLetter={() => setShowCoverLetterModal(true)}
            onRegenerateSame={() => requestNewVersion(() => void handleGenerate(template))}
            onChooseTemplate={() => requestNewVersion(() => setPhase("template_select"))}
            editedSections={editedSectionLabels}
            pins={
              <>
                {/* ADR-081 cl. 3 (amended, #737 / RULING E-1 = A): fact pins
                    live on Aktionen beside the regeneration they feed — still
                    outside the finding groups, application-scoped. No finding
                    row links one as its remedy and no finding's rendering
                    branches on pinned-ness (ADR-077 cl. 2). */}
                {flowState?.application_id && (
                  <PinnedFactsPanel
                    applicationId={flowState.application_id}
                    apiBase={API_BASE}
                    cvId={cvId}
                    coverLetterId={flowState.cover_letter_summary?.cover_letter_id ?? null}
                  />
                )}
                <ATSChecksPanel report={atsReport} variant="pins" />
              </>
            }
            onNext={() => setPhase("complete")}
            languageSwitch={
              flowState?.application_id ? (
                <DocumentLanguageSwitch
                  applicationId={flowState.application_id}
                  documentLanguage={docLanguage}
                  overriddenSectionLabels={
                    cvSections.filter((s) => s.has_override).map((s) => sectionDisplayLabel(s, t))
                  }
                  // ADR-038 clause 6: the switch IS the existing regeneration
                  // path — same template, new GeneratedCV, overrides fall.
                  onSwitched={() => void handleGenerate(template)}
                  apiBase={API_BASE}
                />
              ) : undefined
            }
          />
          </>
        ),
      },
    ];

  return (
      <div data-testid="cv-page">
        {termsGateDialog}
        {termsReceipt.length > 0 && (
          <div className="fixed top-16 left-1/2 z-[55] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 shadow-md">
            <PostingTermsReceipt confirmed={termsReceipt} onDismiss={() => setTermsReceipt([])} />
          </div>
        )}
        {/* E039/US221: the freshly re-tailored version explains itself —
            "changed because your profile gained X" (delta from the nudge). */}
        {retailoredGained !== null && (
          <div
            className="fixed top-16 left-1/2 -translate-x-1/2 z-[55] max-w-xl w-[calc(100%-2rem)] flex items-start gap-2 p-3 rounded-lg bg-primary-container border border-primary/30 shadow-md"
            data-testid="retailored-note"
          >
            <span className="material-symbols-outlined text-primary" aria-hidden="true" style={{ fontSize: 18 }}>
              {GROWTH_ICON}
            </span>
            <p className="flex-1 text-sm text-on-surface">
              {retailoredGained.length > 0
                ? t("retailoredNote", { gained: formatGained(retailoredGained, tProfile) })
                : t("retailoredNotePlain")}
            </p>
            <button
              type="button"
              onClick={() => setRetailoredGained(null)}
              aria-label={t("retailoredNoteClose")}
              className="text-on-surface-variant hover:text-on-surface"
            >
              <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 18 }}>
                {CLOSE_ICON}
              </span>
            </button>
          </div>
        )}
        <DocumentWorkspace
          activeDoc="cv"
          folded={!panelOpen}
          panelFocus={certificatesView !== null && panelOpen}
          identityBar={<DocumentIdentityBar flowId={flowId} activeDoc="cv" documentLanguage={docLanguage} />}
          preview={
            <>
              {/* 789:254 + F-2 (2) — the profile changed after the CV on screen
                  (any door: interview, import, manual edit, agent). Not
                  dismissible: it goes once a newer CV is recorded. B8-13: it
                  names the interview when interview answers are what is new,
                  and its button is the only way a new version starts. */}
              {flowState?.cv_summary?.profile_updated_since && flowState.cv_summary.cv_id === cvId && (
                <div
                  className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-outline-variant bg-surface-container px-3 py-2"
                  data-testid="cv-profile-updated"
                  role="status"
                >
                  <Info className="w-4 h-4 shrink-0 text-primary" aria-hidden="true" />
                  <p className="flex-1 min-w-[12rem] text-sm text-on-surface">
                    {flowState.cv_summary.predates_interview
                      ? t("profileUpdatedByInterview")
                      : t("profileUpdatedSince")}
                  </p>
                  <button
                    type="button"
                    data-testid="cv-profile-updated-action"
                    onClick={() =>
                      requestNewVersion(() => {
                        setRegenReason(flowState.cv_summary?.predates_interview ? "interview" : "profile");
                        void handleGenerate(template);
                      })
                    }
                    className="text-xs font-bold px-3 py-1.5 rounded-full bg-primary text-white hover:opacity-90"
                  >
                    {t("profileUpdatedAction")}
                  </button>
                </div>
              )}
              {/* MD-G36 (item 5): the newest attempt failed; the version on screen is
                  the older ready one. Existing copy: the failure sentence + retry. */}
              {newerAttemptFailed && (
                <div
                  className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-outline-variant bg-surface-container px-3 py-2"
                  data-testid="cv-newer-attempt-failed"
                  role="status"
                >
                  <Info className="w-4 h-4 shrink-0 text-critical" aria-hidden="true" />
                  <p className="flex-1 min-w-[12rem] text-sm text-on-surface">{t("generationFailed")}</p>
                  <button
                    type="button"
                    data-testid="cv-newer-attempt-retry"
                    onClick={() =>
                      requestNewVersion(() => {
                        setNewerAttemptFailed(false);
                        setRegenReason(null);
                        setPhase("template_select");
                      })
                    }
                    className="text-xs font-bold px-3 py-1.5 rounded-full bg-primary text-white hover:opacity-90"
                  >
                    {t("retryGeneration")}
                  </button>
                </div>
              )}
              <CVDocument
                cvId={cvId}
                ref={cvDocRef}
                className="flex-1"
                onPreviewLoad={() => setPreviewVersion((v) => v + 1)}
                onEditSection={(id) => guardedNav({ kind: "section", id })}
                activeSectionId={editingSection}
                revealNonce={revealNonce}
                overview={!panelOpen}
              />
            </>
          }
          panel={
            <RefinementSidebar
              tabs={sidebarTabs}
              collapsed={!panelOpen}
              onToggleCollapse={() => setPanelOpen(!panelOpen)}
              activeTabId={activeSidebarTab}
              onTabChange={(id) => guardedNav({ kind: "tab", id })}
              panelFocus={certificatesView !== null && panelOpen}
              focusFooter={
                <button
                  type="button"
                  onClick={() => setCertificatesOpen(false)}
                  className="min-h-12 w-full rounded-xl bg-teal text-sm font-semibold text-white"
                  data-testid="certificates-done"
                >
                  {tCertificates("done")}
                </button>
              }
              pinnedFooter={
                <DocumentExportFooter
                  onDownloadPdf={() => guardedNav({ kind: "download", format: "pdf" })}
                  onDownloadDocx={() => guardedNav({ kind: "download", format: "docx" })}
                  pointsNotice={<OpenPointsInlineNotice info={downloadPoints} checking={recheck.pending} />}
                />
              }
            />
          }
        />
        <UnsavedEditDialog
          open={pendingNav !== null}
          sectionLabel={editDraft.label}
          forDownload={pendingNav?.kind === "download"}
          busy={pendingNavBusy}
          failed={pendingNavFailed}
          onStay={() => {
            if (pendingNav?.kind === "back") draftGuard.rearmBack();
            setPendingNav(null);
          }}
          onDiscard={() => {
            if (pendingNav?.kind === "download") {
              // The saved version goes out; the draft stays open in the editor.
              setPendingNav(null);
              proceedNav(pendingNav);
              return;
            }
            contentTabRef.current?.discardOpenSection();
            setEditDraft({ dirty: false, label: null });
            const nav = pendingNav;
            setPendingNav(null);
            if (nav) proceedNav(nav);
          }}
          onSave={() => {
            const nav = pendingNav;
            setPendingNavBusy(true);
            setPendingNavFailed(false);
            void Promise.resolve(contentTabRef.current?.saveOpenSection() ?? true)
              .then((ok) => {
                if (!ok) {
                  setPendingNavFailed(true);
                  return;
                }
                setEditDraft({ dirty: false, label: null });
                setPendingNav(null);
                if (nav) proceedNav(nav);
              })
              .finally(() => setPendingNavBusy(false));
          }}
        />
        <NewVersionDialog
          open={newVersionAction !== null}
          editedSections={editedSectionLabels}
          onCancel={() => setNewVersionAction(null)}
          onConfirm={() => {
            const action = newVersionAction;
            setNewVersionAction(null);
            action?.();
          }}
        />
        {downloadNotice && (
          <div
            className="fixed inset-0 z-[60] flex items-start justify-center overflow-y-auto bg-black/40 p-4 py-8"
            onClick={() => setDownloadNotice(null)}
            data-testid="download-review-overlay"
          >
            <div className="max-w-md w-full" onClick={(e) => e.stopPropagation()}>
              <PreDownloadNotice
                canSuppress={downloadNotice.canSuppress}
                format={downloadNotice.format}
                setKey={flowState?.application_id ?? flowId}
                openPoints={downloadNotice.points ?? downloadPoints}
                unknown={downloadNotice.unknown}
                checking={recheck.pending}
                documentKind="cv"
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
        {markAppliedPrompt && (
          <MarkAppliedPrompt
            applicationId={markAppliedPrompt.applicationId}
            stampAppliedAt={markAppliedPrompt.stampAppliedAt}
            submittedCvId={markAppliedPrompt.submittedCvId}
            onClose={() => setMarkAppliedPrompt(null)}
          />
        )}
        {showCoverLetterModal && flowState?.job_id && (
          <GenerateCoverLetterModal
            jobId={flowState.job_id.toString()}
            onClose={() => setShowCoverLetterModal(false)}
            onGenerated={(_clId) => {
              setShowCoverLetterModal(false);
              router.push(`/flow/${flowId}/cover-letter`);
            }}
          />
        )}
      </div>
    );
  }


  if (phase === null) {
    return (
      <div className="p-6 min-h-screen bg-neutral-light flex items-center justify-center" data-testid="cv-page">
        <div className="w-8 h-8 border-4 border-teal border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  return (
    <div className="p-6 min-h-screen bg-neutral-light" data-testid="cv-page">
      {termsReceipt.length > 0 && (
        <div className="mx-auto mb-4 max-w-3xl">
          <PostingTermsReceipt confirmed={termsReceipt} onDismiss={() => setTermsReceipt([])} />
        </div>
      )}
      {termsGateDialog}
      {phase === "photo_prompt" && (
        <PhotoPromptStep
          currentPhotoUrl={profilePhotoUrl}
          onContinue={() => setPhase("template_select")}
          onPhotoChange={(url) => setProfilePhotoUrl(url)}
        />
      )}

      {phase === "template_select" && (
        <TemplateSelector
          onGenerate={handleGenerate}
          isLoading={isGenerating}
          extraControls={
            // 789:264 — two controls in TemplateSelector's one right-aligned row
            // pushed the page-target label off a 390 px screen: stacked on the
            // phone, side by side from `sm`.
            <div className="flex w-full flex-col items-end gap-4 sm:flex-row sm:items-start sm:justify-end sm:gap-6">
              <TargetPagesSelect value={targetPages} onChange={(v) => setTargetPages(v ?? 2)} />
              {/* 789:264 — the language follows the posting unless chosen here. */}
              {flowState?.application_id && flowState.job_id && (
                <CvLanguageChoice
                  applicationId={flowState.application_id}
                  jobId={flowState.job_id}
                  apiBase={API_BASE}
                />
              )}
            </div>
          }
        />
      )}

      {phase === "generating" && cvId && (
        <GenerationProgress
          cvId={cvId}
          flowId={flowId}
          subtitle={
            regenReason === "interview"
              ? t("regeneratingFromInterview")
              : regenReason === "profile"
                ? t("regeneratingFromProfile")
                : undefined
          }
          onReady={handleReady}
          onRetry={() => {
            // The next generation is picked by hand — no inherited reason.
            setRegenReason(null);
            setPhase("template_select");
          }}
        />
      )}

      {phase === "complete" && (
        <WhatNext flowId={flowId} roleTitle={flowState?.job_summary?.role_title} />
      )}
    </div>
  );
}
