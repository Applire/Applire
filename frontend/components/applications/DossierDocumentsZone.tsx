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

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { announceLogConsentRefusal, isLogConsentRefusalCode } from "@/lib/log-consent";
import { formatUiDate } from "@/lib/format-date";
import { Bot, CheckCircle2, FileText, Loader2, AlertTriangle, Send, X } from "lucide-react";
import { Card } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { patchSubmittedCv, patchSubmittedCoverLetter } from "@/lib/api/applications";
import { DocumentLanguageBadge } from "@/components/document/DocumentLanguageBadge";
import { useInformedFileOpen } from "@/components/document/InformedFileOpen";
import { documentHref } from "@/lib/flow-routing";
import type { ApplicationDetail, CoverLetterSummary } from "@/app/(shell)/applications/[appId]/page";

const API_BASE =
  process.env.NEXT_PUBLIC_API_URL ??
  (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

/** Shape of a row in GET /api/cv?job_id (CVStatusResponse, US232 fields). */
interface CvListItem {
  cv_id: string;
  status: "pending" | "generating" | "ready" | "failed" | "expired";
  template?: string | null;
  created_at?: string | null;
  pdf_url?: string | null;
  error_code?: string | null;
  /** E044/US252 (ADR-054): 'pipeline' | 'agent' — agent-rendered documents carry a badge. */
  origin?: string | null;
  /** E054/US289 (clause 3b): the pinned language; null/absent = legacy row, no chip. */
  document_language?: "de" | "en" | null;
  /** ADR-107: the undecided open points of a ready CV (the card's count), else null. */
  open_points?: number | null;
}

/**
 * ADR-107 (DL-1): a place outside the document page that opens the file names the open
 * points and links to the document, where the card and the notices are (FMEA SF-WRITE.160).
 * Passive; the click on „PDF öffnen" itself goes through notice (b) (ADR-107 am. 2026-12-09).
 */
function OpenPointsLink({ count, href, testid }: { count?: number | null; href: string | null; testid: string }) {
  const t = useTranslations("document.openPoints");
  if (!count || count <= 0) return null;
  const cls =
    "text-xs font-bold px-3 py-1.5 rounded-lg border border-warning/40 bg-warning-container text-on-surface hover:underline";
  return href ? (
    <Link href={href} data-testid={testid} className={cls}>
      {t("elsewhere", { count })}
    </Link>
  ) : (
    <span data-testid={testid} className={cls}>
      {t("elsewhere", { count })}
    </span>
  );
}

// Template id → next-intl key in the `cv` namespace — the same mapping
// TemplateSelector.tsx uses, so labels stay localized (de/en) and consistent.
// (DocumentsTable.tsx's hardcoded-English Record is pre-existing debt, not
// the precedent.)
const TEMPLATE_NAME_KEYS: Record<string, string> = {
  classic_german: "templateClassic",
  modern_swiss: "templateModern",
  executive: "templateExecutive",
  tech_developer: "templateTech",
  creative_sidebar: "templateCreative",
  academic: "templateAcademic",
  compact_pro: "templateCompact",
};

interface DossierDocumentsZoneProps {
  application: ApplicationDetail;
  coverLetter: CoverLetterSummary | null;
  onError: (message: string) => void;
  onPinChange: () => void;
}

/**
 * Documents zone (E041/US232) — "what exactly do THEY have?" for the FULL
 * version history, not just the last one. Every generated CV version is
 * listed (expired ones hidden); the pin (`submitted_cv_id`) is an explicit
 * user act, never guessed (US219 never-guess boundary). The cover letter
 * mirrors the same pin symmetry via `submitted_cover_letter_id`.
 *
 * Pin identity lives entirely in the `application` prop — this component
 * holds no local pin state, so it can never drift from what the page (and
 * therefore the backend) actually knows. `onPinChange` asks the page to
 * refetch the application after a successful PATCH.
 */
export function DossierDocumentsZone({
  application,
  coverLetter,
  onError,
  onPinChange,
}: DossierDocumentsZoneProps) {
  const t = useTranslations("applications");
  const locale = useLocale();
  const tCv = useTranslations("cv");
  const tLogConsent = useTranslations("logConsent");
  const tDocs = useTranslations("documents");

  const [cvs, setCvs] = useState<CvListItem[]>([]);
  const [savingId, setSavingId] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function loadCvs() {
      try {
        const res = await fetch(`${API_BASE}/api/cv?job_id=${application.job_analysis_id}`);
        if (!res.ok) {
          if (!cancelled) onError(t("documentsLoadFailed"));
          return;
        }
        const list: CvListItem[] = await res.json();
        if (!cancelled) setCvs(Array.isArray(list) ? list : []);
      } catch {
        if (!cancelled) onError(t("documentsLoadFailed"));
      }
    }
    void loadCvs();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [application.job_analysis_id]);

  // One announcement per failed document, not per render.
  const announcedConsent = useRef<Set<string>>(new Set());
  useEffect(() => {
    for (const cv of cvs) {
      if (cv.status === "failed" && isLogConsentRefusalCode(cv.error_code) && !announcedConsent.current.has(cv.cv_id)) {
        announcedConsent.current.add(cv.cv_id);
        announceLogConsentRefusal();
      }
    }
  }, [cvs]);

  function failedCvMessage(errorCode: string | null | undefined): string {
    if (isLogConsentRefusalCode(errorCode)) return tLogConsent("cardTitle");
    if (errorCode === "llm_truncated") return tCv("generationFailedTruncated");
    if (errorCode === "llm_timeout") return tCv("generationFailedTimeout");
    // ADR-096: the person has no usable AI key (no key, no grant, or unreadable).
    if (errorCode === "provider_key_required") return tCv("generationFailedKeyRequired");
    if (errorCode === "provider_key_unreadable") return tCv("generationFailedKeyUnreadable");
    // 789:192 (B4-8): the writer call's provider outage (MD3-2) has its own
    // retryable copy — it fell through to the generic "Generation failed."
    if (errorCode === "provider_unavailable") return tCv("generationFailedUnavailable");
    return tCv("generationFailed");
  }

  // ADR-107 amended 2026-12-09 (DL-3 shape b, FMEA SF-WRITE.160): „PDF öffnen" goes
  // through the document page's pre-download notice while points are open — read at the
  // click, never from the count this list loaded (#232's same-origin open lives there too).
  const informed = useInformedFileOpen();

  async function handleMarkCvSent(cvId: string) {
    setSavingId(cvId);
    try {
      await patchSubmittedCv(application.id, cvId);
      onPinChange();
    } catch {
      onError(t("pinActionFailed"));
    } finally {
      setSavingId(null);
    }
  }

  async function handleUnpinCv() {
    setSavingId("unpin-cv");
    try {
      await patchSubmittedCv(application.id, null);
      onPinChange();
    } catch {
      onError(t("pinActionFailed"));
    } finally {
      setSavingId(null);
    }
  }

  async function handleMarkClSent(clId: string) {
    setSavingId(clId);
    try {
      await patchSubmittedCoverLetter(application.id, clId);
      onPinChange();
    } catch {
      onError(t("pinActionFailed"));
    } finally {
      setSavingId(null);
    }
  }

  async function handleUnpinCl() {
    setSavingId("unpin-cl");
    try {
      await patchSubmittedCoverLetter(application.id, null);
      onPinChange();
    } catch {
      onError(t("pinActionFailed"));
    } finally {
      setSavingId(null);
    }
  }

  const visibleCvs = cvs
    .filter((cv) => cv.status !== "expired")
    .slice()
    .sort((a, b) => new Date(b.created_at ?? 0).getTime() - new Date(a.created_at ?? 0).getTime());

  // Row rendering rules mirror the CV list: expired → hidden.
  const showCoverLetter = !!coverLetter && coverLetter.status !== "expired";
  const hasReadyCv = visibleCvs.some((cv) => cv.status === "ready");
  const isEmpty = visibleCvs.length === 0 && !showCoverLetter;

  return (
    <Card className="p-6" data-testid="dossier-documents-zone">
      <h2 className="font-heading text-xl font-bold text-neutral-dark mb-4">
        {t("documentsZoneTitle")}
      </h2>

      {isEmpty ? (
        <p className="text-sm text-on-surface-variant">{t("noDocumentsYet")}</p>
      ) : (
        <div className="space-y-3">
          {visibleCvs.map((cv) => {
            const isPinned = application.submitted_cv_id === cv.cv_id;
            const isReady = cv.status === "ready";
            const isGenerating = cv.status === "pending" || cv.status === "generating";
            const isFailed = cv.status === "failed";
            const dateLabel = cv.created_at
              ? t("versionFrom", { date: formatUiDate(cv.created_at, locale) })
              : "";
            const templateKey = cv.template ? TEMPLATE_NAME_KEYS[cv.template] : undefined;
            // Unknown/legacy template ids fall back to the raw id string.
            const templateLabel = templateKey ? tCv(templateKey) : cv.template ?? "";
            const readyLabel = [dateLabel, templateLabel].filter(Boolean).join(" · ");
            const pdfUrl = cv.pdf_url ?? `${API_BASE}/api/cv/${cv.cv_id}/pdf`;
            // ADR-107 am. 2026-12-09: the page of THIS version, not the flow's newest CV.
            const cvPageHref = application.flow_session_id
              ? documentHref(application.flow_session_id, "cv", cv.cv_id)
              : null;

            return (
              <div
                key={cv.cv_id}
                data-testid="dossier-doc-row"
                className={cn(
                  // US230 (E040): below `sm` the row STACKS. Measured at 390 px,
                  // the `shrink-0` action group (Open PDF + Mark as sent) plus the
                  // padding left 31 px for a 66 px label, so the row said which
                  // buttons it had and not which document it was — the language
                  // chip rendered as "Engli". The body never grew (the shell clips),
                  // so no overflow assertion could see it.
                  "flex flex-col items-stretch gap-2 rounded-lg border px-4 py-3",
                  "sm:flex-row sm:items-center sm:justify-between sm:gap-3",
                  isPinned
                    ? "bg-success/10 border-success/20"
                    : "bg-surface-container border-outline-variant"
                )}
              >
                <div className="min-w-0 flex items-center gap-2">
                  {isPinned ? (
                    <span
                      data-testid="dossier-doc-pinned"
                      className="inline-flex items-center gap-1.5 text-sm font-bold text-success shrink-0"
                    >
                      <CheckCircle2 className="w-4 h-4 shrink-0" aria-hidden="true" />
                      {t("sentChipLabel")}
                    </span>
                  ) : (
                    <>
                      {isReady && <FileText className="w-4 h-4 text-on-surface-variant shrink-0" aria-hidden="true" />}
                      {isGenerating && (
                        <Loader2 className="w-4 h-4 text-on-surface-variant shrink-0 animate-spin" aria-hidden="true" />
                      )}
                      {isFailed && <AlertTriangle className="w-4 h-4 text-critical shrink-0" aria-hidden="true" />}
                    </>
                  )}
                  <div className="min-w-0">
                    {isReady && (
                      <div className="flex items-center gap-2 min-w-0">
                        {/* Badge is a non-truncating SIBLING of the label — inside the
                            truncate <p> it gets clipped away entirely (pixel check, E044). */}
                        <p className="text-sm font-medium text-on-surface truncate">{readyLabel}</p>
                        {/* E054/US289 (JF-F-G2.2): after a language switch, older
                            versions keep their language BY DESIGN — the chip is what
                            keeps a mixed list from reading as a bug. */}
                        {cv.document_language && (
                          <DocumentLanguageBadge
                            lang={cv.document_language}
                            testid="dossier-doc-language"
                          />
                        )}
                        {cv.origin === "agent" && (
                          <span
                            data-testid="dossier-origin-agent"
                            className="inline-flex items-center gap-1 shrink-0 text-[11px] font-semibold px-2 py-0.5 rounded-md bg-primary/10 text-primary"
                          >
                            <Bot className="w-3 h-3 shrink-0" aria-hidden="true" />
                            {tDocs("agentAuthored")}
                          </span>
                        )}
                      </div>
                    )}
                    {isGenerating && (
                      <p className="text-sm text-on-surface-variant">{t("docGeneratingLabel")}</p>
                    )}
                    {isFailed && (
                      <p className="text-sm text-critical">{failedCvMessage(cv.error_code)}</p>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 sm:shrink-0">
                  {isReady && (
                    <OpenPointsLink
                      count={cv.open_points}
                      href={cvPageHref}
                      testid="dossier-doc-open-points"
                    />
                  )}
                  {isReady && (
                    <button
                      type="button"
                      onClick={() =>
                        void informed.open({
                          kind: "cv",
                          documentId: cv.cv_id,
                          fileUrl: pdfUrl,
                          pageHref: cvPageHref,
                          setKey: application.id,
                        })
                      }
                      data-testid="dossier-doc-pdf"
                      className="text-xs font-bold px-3 py-1.5 rounded-lg bg-white border border-outline-variant text-on-surface hover:bg-surface-container"
                    >
                      {t("openPdf")}
                    </button>
                  )}
                  {isReady && isPinned && (
                    <button
                      type="button"
                      onClick={() => void handleUnpinCv()}
                      disabled={savingId === "unpin-cv"}
                      aria-label={t("submittedRemove")}
                      title={t("submittedRemove")}
                      data-testid="dossier-doc-unpin"
                      className="text-on-surface-variant hover:text-on-surface disabled:opacity-50"
                    >
                      <X className="w-4 h-4" aria-hidden="true" />
                    </button>
                  )}
                  {isReady && !isPinned && (
                    <button
                      type="button"
                      onClick={() => void handleMarkCvSent(cv.cv_id)}
                      disabled={savingId === cv.cv_id}
                      data-testid="dossier-doc-mark-sent"
                      className="inline-flex items-center gap-1.5 text-xs font-bold px-3 py-1.5 rounded-lg bg-teal-dim text-white hover:bg-primary disabled:opacity-50"
                    >
                      <Send className="w-3.5 h-3.5" aria-hidden="true" />
                      {t("markSentAction")}
                    </button>
                  )}
                </div>
              </div>
            );
          })}

          {/* 789:252 — "create" is offered only once a CV exists and no letter does. */}
          {!showCoverLetter && hasReadyCv && application.flow_session_id && (
            <div
              data-testid="dossier-cover-letter-create"
              className={cn(
                "flex flex-col items-stretch gap-2 rounded-lg border px-4 py-3",
                "sm:flex-row sm:items-center sm:justify-between sm:gap-3",
                "bg-surface-container border-outline-variant"
              )}
            >
              <p className="text-sm font-medium text-on-surface">{t("coverLetterNone")}</p>
              <Link
                href={`/flow/${application.flow_session_id}/cover-letter`}
                className="text-xs font-bold px-3 py-1.5 rounded-lg bg-white border border-outline-variant text-on-surface hover:bg-surface-container"
              >
                {t("coverLetterCreate")}
              </Link>
            </div>
          )}

          {showCoverLetter && coverLetter && (
            (() => {
              const isClPinned = application.submitted_cover_letter_id === coverLetter.cover_letter_id;
              const isClReady = coverLetter.status === "ready";
              const isClGenerating = coverLetter.status === "pending" || coverLetter.status === "generating";
              const isClFailed = coverLetter.status === "failed";
              const clPdfUrl = coverLetter.pdf_url ?? `${API_BASE}/api/cover-letter/${coverLetter.cover_letter_id}/pdf`;
              const clPageHref = application.flow_session_id
                ? documentHref(application.flow_session_id, "cover_letter", coverLetter.cover_letter_id)
                : null;

              return (
                <div
                  data-testid="dossier-cl-row"
                  className={cn(
                    // US230 — same stack as the CV rows above; this row carries one
                    // more action (Draft link), so it is the tighter of the two.
                    "flex flex-col items-stretch gap-2 rounded-lg border px-4 py-3",
                    "sm:flex-row sm:items-center sm:justify-between sm:gap-3",
                    isClPinned
                      ? "bg-success/10 border-success/20"
                      : "bg-surface-container border-outline-variant"
                  )}
                >
                  <div className="min-w-0 flex items-center gap-2">
                    {isClPinned ? (
                      <span
                        data-testid="dossier-doc-pinned"
                        className="inline-flex items-center gap-1.5 text-sm font-bold text-success shrink-0"
                      >
                        <CheckCircle2 className="w-4 h-4 shrink-0" aria-hidden="true" />
                        {t("sentChipLabel")}
                      </span>
                    ) : (
                      <>
                        {isClReady && <FileText className="w-4 h-4 text-on-surface-variant shrink-0" aria-hidden="true" />}
                        {isClGenerating && (
                          <Loader2 className="w-4 h-4 text-on-surface-variant shrink-0 animate-spin" aria-hidden="true" />
                        )}
                        {isClFailed && <AlertTriangle className="w-4 h-4 text-critical shrink-0" aria-hidden="true" />}
                      </>
                    )}
                    <div className="min-w-0">
                      <div className="flex items-center gap-2 min-w-0">
                        <p className="text-sm font-medium text-on-surface truncate">{t("coverLetterAction")}</p>
                        {/* E054/US289 (JF-F-G2.2): same language chip as the CV rows. */}
                        {isClReady && coverLetter.document_language && (
                          <DocumentLanguageBadge
                            lang={coverLetter.document_language}
                            testid="dossier-cl-language"
                          />
                        )}
                      </div>
                      {isClGenerating && (
                        <p className="text-sm text-on-surface-variant">{t("docGeneratingLabel")}</p>
                      )}
                      {isClFailed && <p className="text-sm text-critical">{tCv("generationFailed")}</p>}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 sm:shrink-0">
                    {application.flow_session_id && (
                      <Link
                        href={`/flow/${application.flow_session_id}/cover-letter`}
                        className="text-xs font-bold px-3 py-1.5 rounded-lg bg-white border border-outline-variant text-on-surface hover:bg-surface-container"
                      >
                        {t("coverLetterDraftLink")}
                      </Link>
                    )}
                    {isClReady && (
                      <OpenPointsLink
                        count={coverLetter.open_points}
                        href={clPageHref}
                        testid="dossier-cl-open-points"
                      />
                    )}
                    {isClReady && (
                      <button
                        type="button"
                        onClick={() =>
                          void informed.open({
                            kind: "cover-letter",
                            documentId: coverLetter.cover_letter_id,
                            fileUrl: clPdfUrl,
                            pageHref: clPageHref,
                            setKey: application.id,
                          })
                        }
                        data-testid="dossier-doc-pdf"
                        className="text-xs font-bold px-3 py-1.5 rounded-lg bg-white border border-outline-variant text-on-surface hover:bg-surface-container"
                      >
                        {t("openPdf")}
                      </button>
                    )}
                    {isClReady && isClPinned && (
                      <button
                        type="button"
                        onClick={() => void handleUnpinCl()}
                        disabled={savingId === "unpin-cl"}
                        aria-label={t("submittedRemove")}
                        title={t("submittedRemove")}
                        data-testid="dossier-doc-unpin"
                        className="text-on-surface-variant hover:text-on-surface disabled:opacity-50"
                      >
                        <X className="w-4 h-4" aria-hidden="true" />
                      </button>
                    )}
                    {isClReady && !isClPinned && (
                      <button
                        type="button"
                        onClick={() => void handleMarkClSent(coverLetter.cover_letter_id)}
                        disabled={savingId === coverLetter.cover_letter_id}
                        data-testid="dossier-doc-mark-sent"
                        className="inline-flex items-center gap-1.5 text-xs font-bold px-3 py-1.5 rounded-lg bg-teal-dim text-white hover:bg-primary disabled:opacity-50"
                      >
                        <Send className="w-3.5 h-3.5" aria-hidden="true" />
                        {t("markSentAction")}
                      </button>
                    )}
                  </div>
                </div>
              );
            })()
          )}
        </div>
      )}
      {informed.notice}
    </Card>
  );
}
