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


import { useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { cn } from "@/lib/utils";
import { formatUiDate } from "@/lib/format-date";
import { documentHref } from "@/lib/flow-routing";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export interface DocumentItem {
  /** 789:187 (additive): "cover_letter" for a letter whose posting has no CV —
   *  then `cv_id` is null and `cover_letter` names the letter itself. */
  kind?: "cv" | "cover_letter";
  cv_id: string | null;
  flow_id: string | null;
  /** RULING H-5 (additive): the row's application — a row without a flow starts it on "Öffnen". */
  application_id?: string | null;
  role_title: string | null;
  company_name: string | null;
  template: string;
  status: "ready" | "generating" | "expired" | "pending" | "failed";
  created_at: string;
  expires_at: string;
  /** E044/US252 (ADR-054): 'pipeline' | 'agent' — agent-rendered documents carry a badge. */
  origin?: string;
  /** #789: the posting's newest letter, on its newest CV row only (additive). */
  cover_letter?: {
    cover_letter_id: string;
    status: string;
    created_at: string;
    expires_at: string;
    /** DH item 3: the letter's undecided open points (ADR-107: informs), else null. */
    open_points?: number | null;
  } | null;
  /**
   * DH item 3 (Sorbet invite-gate): the undecided open points of this row's document
   * (the server's open-points predicate and count), else null. A document with open
   * points is a draft, never "Bereit" ("nothing open"); its download still works (ADR-107).
   */
  open_points?: number | null;
}

/** DH item 3: a ready document whose open points are still undecided. */
function openPointsCount(item: { status: string; open_points?: number | null }): number {
  return item.status === "ready" && typeof item.open_points === "number" && item.open_points > 0 ? item.open_points : 0;
}

type StatusFilter = "all" | "ready" | "generating" | "expiring";
type SortMode = "newest" | "oldest" | "company";

// Template id → next-intl key in the `cv` namespace — the same mapping
// TemplateSelector.tsx and DossierDocumentsZone.tsx use. #311: this was a
// hard-coded English Record, so the German documents table showed
// "Compact Pro" beside otherwise-German prose.
const TEMPLATE_NAME_KEYS: Record<string, string> = {
  classic_german:   "templateClassic",
  modern_swiss:     "templateModern",
  executive:        "templateExecutive",
  tech_developer:   "templateTech",
  creative_sidebar: "templateCreative",
  academic:         "templateAcademic",
  compact_pro:      "templateCompact",
};

function daysUntilExpiry(expiresAt: string): number {
  return Math.ceil((new Date(expiresAt).getTime() - Date.now()) / 864e5);
}

// #789: the date follows the UI language (was a hard-coded "de-DE").
function formatDate(iso: string, locale: string): string {
  return formatUiDate(iso, locale, { day: "numeric", month: "short", year: "numeric" });
}

// Material Symbols identifier — not user-facing text.
const LETTER_ICON = "mail";

interface DocumentsTableProps {
  items: DocumentItem[];
  total: number;
  page: number;
  pageSize: number;
  onPageChange: (p: number) => void;
}

export function DocumentsTable({ items, total, page, pageSize, onPageChange }: DocumentsTableProps) {
  const t = useTranslations("documents");
  const tApp = useTranslations("applications");
  const tCv = useTranslations("cv");
  const tDoc = useTranslations("document");
  const router = useRouter();
  const locale = useLocale();

  const templateLabel = (template: string): string => {
    const key = TEMPLATE_NAME_KEYS[template];
    return key ? tCv(key) : template;
  };

  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [sort, setSort] = useState<SortMode>("newest");
  const [openFailed, setOpenFailed] = useState(false);

  // RULING H-5 (founder 2026-11-28): a document whose application has no flow (an
  // agent's application, not started) opens too — the click starts the guided
  // flow (`POST /applications/{id}/start`, bookkeeping only: no work, no model
  // call) and then opens the named document. Never on list load. A flow started
  // meanwhile (409) is read back; any other failure says so and opens nothing.
  async function openDocument(item: DocumentItem, kind: "cv" | "cover_letter", documentId: string) {
    setOpenFailed(false);
    let flowId = item.flow_id;
    if (!flowId && item.application_id) {
      const app = `${API_BASE}/api/applications/${encodeURIComponent(item.application_id)}`;
      try {
        let res = await fetch(`${app}/start`, { method: "POST" });
        if (res.status === 409) res = await fetch(app);
        if (res.ok) flowId = ((await res.json()) as { flow_session_id?: string | null }).flow_session_id ?? null;
      } catch {
        flowId = null;
      }
    }
    if (!flowId) {
      setOpenFailed(true);
      return;
    }
    router.push(documentHref(flowId, kind, documentId));
  }
  const canOpen = (item: DocumentItem) => Boolean(item.flow_id || item.application_id);

  const filtered = useMemo(() => {
    let rows = [...items];

    if (statusFilter === "ready")      rows = rows.filter((r) => r.status === "ready" && openPointsCount(r) === 0);
    if (statusFilter === "generating") rows = rows.filter((r) => r.status === "generating" || r.status === "pending");
    if (statusFilter === "expiring")   rows = rows.filter((r) => r.status === "ready" && daysUntilExpiry(r.expires_at) <= 7);

    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      rows = rows.filter(
        (r) =>
          (r.role_title ?? "").toLowerCase().includes(q) ||
          (r.company_name ?? "").toLowerCase().includes(q)
      );
    }

    if (sort === "oldest")  rows.sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime());
    if (sort === "company") rows.sort((a, b) => (a.company_name ?? "").localeCompare(b.company_name ?? ""));

    return rows;
  }, [items, statusFilter, searchQuery, sort]);

  const totalPages = Math.ceil(total / pageSize);
  const from = (page - 1) * pageSize + 1;
  const to = Math.min(page * pageSize, total);

  return (
    <div>
      {/* Filter bar */}
      <div className="flex items-center gap-2.5 mb-3.5 flex-wrap">
        {(["all", "ready", "generating", "expiring"] as StatusFilter[]).map((f) => (
          <button
            key={f}
            onClick={() => setStatusFilter(f)}
            className={cn(
              "px-3.5 py-1 rounded-full text-[12px] font-bold border-[1.5px] transition-colors",
              statusFilter === f
                ? "bg-primary text-white border-primary"
                : "bg-white text-gray-500 border-gray-200 hover:border-primary-container hover:text-primary"
            )}
          >
            {t(f === "all" ? "filterAll" : f === "ready" ? "filterReady" : f === "generating" ? "filterGenerating" : "filterExpiring")}
          </button>
        ))}

        {/* Text search */}
        <div className="flex items-center gap-1.5 bg-white border-[1.5px] border-gray-200 rounded-full px-3.5 py-1 focus-within:border-primary transition-all">
          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
          <span className="material-symbols-outlined text-gray-400" aria-hidden="true" style={{ fontSize: 15 }}>search</span>
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder={t("searchPlaceholder")}
            className="border-none outline-none bg-transparent text-[12px] text-gray-800 placeholder:text-gray-400 w-36"
          />
        </div>

        <div className="flex-1" />

        <select
          value={sort}
          onChange={(e) => setSort(e.target.value as SortMode)}
          className="text-[12px] text-gray-500 border-[1.5px] border-gray-200 rounded-lg px-2.5 py-1 bg-white outline-none cursor-pointer"
        >
          <option value="newest">{t("sortNewest")}</option>
          <option value="oldest">{t("sortOldest")}</option>
          <option value="company">{t("sortCompany")}</option>
        </select>
      </div>

      {/* Table — US230 (E040, ADR-050 §1/§5): at 390 px the five columns do not
          fit, and the wrapper's `overflow-hidden` did not squeeze them, it CLIPPED
          them: measured 324 px of box against 446 px of content, which put the
          Expires column and the row's own Open button outside the viewport with no
          way to reach either. Nothing reported it, because `document.body` never
          grew — the (shell) layout wraps every page in `overflow-hidden` too, so
          the mobile lane's inherited body-width assertion is structurally unable to
          fire here. The AC's remedy is the literal one: wide content scrolls inside
          its own container. `min-w` keeps the columns at a readable width instead of
          letting auto-layout wrap "Senior Software Engineer" over three lines. */}
      {openFailed && (
        <p role="alert" data-testid="documents-open-error" className="mb-3 text-[12.5px] text-red-700">
          {t("openFailed")}
        </p>
      )}
      <div className="bg-white rounded-[14px] border-[1.5px] border-gray-200 overflow-x-auto">
        <table className="w-full min-w-[680px] border-collapse">
          <thead>
            <tr className="bg-surface-dim border-b-[1.5px] border-gray-100">
              <th className="text-left px-4 py-2.5 text-[11px] font-bold text-gray-500 uppercase tracking-wider">{t("colDocument")}</th>
              <th className="text-left px-4 py-2.5 text-[11px] font-bold text-gray-500 uppercase tracking-wider">{t("colTemplate")}</th>
              <th className="text-left px-4 py-2.5 text-[11px] font-bold text-gray-500 uppercase tracking-wider">{t("colStatus")}</th>
              <th className="text-left px-4 py-2.5 text-[11px] font-bold text-gray-500 uppercase tracking-wider">{t("colExpires")}</th>
              <th className="px-4 py-2.5" />
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={5} className="text-center py-12 text-[13px] text-gray-400">
                  {t("noDocuments")}
                </td>
              </tr>
            ) : (
              filtered.map((item) => {
                const days = daysUntilExpiry(item.expires_at);
                const isReady = item.status === "ready";
                const held = openPointsCount(item);
                const isGenerating = item.status === "generating" || item.status === "pending";
                // 789:187: a letter with no CV for its posting is its own row.
                const isLetter = item.kind === "cover_letter";
                // Material icon names stored as variables — not user-facing text
                const docIcon = isLetter ? LETTER_ICON : "description";
                return (
                  <tr
                    key={item.cv_id ?? item.cover_letter?.cover_letter_id ?? `${item.flow_id}-${item.created_at}`}
                    data-testid="documents-row"
                    data-kind={item.kind ?? "cv"}
                    className="border-b border-gray-50 last:border-none hover:bg-surface-container transition-colors cursor-pointer"
                  >
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-3">
                        <div className={cn(
                          "w-9 h-9 rounded-lg flex items-center justify-center flex-shrink-0",
                          isGenerating ? "bg-amber-50" : "bg-teal-container"
                        )}>
                          <span
                            className="material-symbols-outlined"
                            aria-hidden="true"
                            style={{ fontSize: 20, color: isGenerating ? "#8b5000" : "var(--color-primary)" }}
                          >
                            {docIcon}
                          </span>
                        </div>
                        <div>
                          <p className="text-[13.5px] font-semibold text-gray-900 leading-tight">
                            {item.role_title ?? tApp("unknownRole")}
                          </p>
                          <p className="text-[11.5px] text-gray-500 mt-0.5">
                            {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                            {item.company_name ?? ""} · {t("generatedOn", { date: formatDate(item.created_at, locale) })}
                          </p>
                          {/* #789: the letter that belongs with this CV — My
                              Documents listed CVs only, so a ready letter had
                              no home here. */}
                          {item.cover_letter && !isLetter && (
                            <LetterLine
                              status={item.cover_letter.status}
                              onOpen={
                                item.cover_letter.status === "ready" && canOpen(item)
                                  ? () => void openDocument(item, "cover_letter", item.cover_letter!.cover_letter_id)
                                  : null
                              }
                              label={
                                item.cover_letter.status === "ready" && openPointsCount(item.cover_letter) > 0
                                  ? `${t("typeLetter")} · ${tDoc("draftBadge", { count: openPointsCount(item.cover_letter) })}`
                                  : item.cover_letter.status === "ready"
                                  ? t("letterReady")
                                  : item.cover_letter.status === "failed"
                                    ? t("letterFailed")
                                    : item.cover_letter.status === "expired"
                                      ? t("letterExpired")
                                      : t("letterGenerating")
                              }
                              openLabel={t("letterOpen")}
                            />
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <span className="text-[11px] font-semibold px-2 py-1 rounded-md bg-surface-container text-gray-600">
                        {isLetter ? t("typeLetter") : templateLabel(item.template)}
                      </span>
                      {item.origin === "agent" && (
                        <span
                          data-testid="documents-origin-agent"
                          className="ml-1.5 inline-flex items-center gap-1 text-[11px] font-semibold px-2 py-1 rounded-md bg-primary/10 text-primary"
                        >
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                          <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 13 }}>smart_toy</span>
                          {t("agentAuthored")}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3.5">
                      {held > 0 && (
                        <span
                          data-testid="documents-status-draft"
                          className="inline-flex items-center gap-1 text-[11px] font-bold px-2 py-1 rounded-full bg-amber-50 text-amber-700"
                        >
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                          <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 13 }}>rate_review</span>
                          {tDoc("draftBadge", { count: held })}
                        </span>
                      )}
                      {isReady && held === 0 && (
                        <span className="inline-flex items-center gap-1 text-[11px] font-bold px-2 py-1 rounded-full bg-[#e6f4ea] text-[#1e6b3a]">
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                          <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 13 }}>check_circle</span>
                          {t("statusReady")}
                        </span>
                      )}
                      {isGenerating && (
                        <span className="inline-flex items-center gap-1 text-[11px] font-bold px-2 py-1 rounded-full bg-amber-50 text-amber-700">
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                          <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 13 }}>hourglass_top</span>
                          {t("statusGenerating")}
                        </span>
                      )}
                      {item.status === "expired" && (
                        <span className="inline-flex items-center gap-1 text-[11px] font-bold px-2 py-1 rounded-full bg-gray-100 text-gray-500">
                          {t("statusExpired")}
                        </span>
                      )}
                      {/* #604 — a `failed` row rendered NOTHING here: the status
                          column was simply blank, so My Documents was the one
                          surface that did not say a generation had died (the
                          dossier already showed "Generation failed."). Found in
                          edge UAT 2026-08-29. */}
                      {item.status === "failed" && (
                        <span
                          data-testid="documents-status-failed"
                          className="inline-flex items-center gap-1 text-[11px] font-bold px-2 py-1 rounded-full bg-critical/10 text-critical"
                        >
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                          <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 13 }}>error</span>
                          {t("statusFailed")}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3.5">
                      {isReady && days <= 7 ? (
                        <span className="flex items-center gap-1 text-[12px] font-semibold text-amber-600">
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                          <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 14 }}>warning</span>
                          {days <= 0 ? t("expiresToday") : t("expiresIn", { days })}
                        </span>
                      ) : isReady ? (
                        <span className="text-[12px] text-gray-500">{formatDate(item.expires_at, locale)}</span>
                      ) : (
                        // eslint-disable-next-line formatjs/no-literal-string-in-jsx
                        <span className="text-[12px] text-gray-300">—</span>
                      )}
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      {isReady && canOpen(item) ? (
                        <button
                          data-testid="documents-table-open-btn"
                          onClick={(e) => {
                            e.stopPropagation();
                            void (isLetter || !item.cv_id
                              ? openDocument(item, "cover_letter", item.cover_letter?.cover_letter_id ?? "")
                              : openDocument(item, "cv", item.cv_id));
                          }}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 border-[1.5px] border-gray-200 rounded-lg text-[12px] font-semibold text-gray-600 hover:border-primary hover:text-primary hover:bg-surface-container transition-all"
                        >
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                          <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 15 }}>open_in_new</span>
                          {t("openButton")}
                        </button>
                      ) : isGenerating ? (
                        <button
                          disabled
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 border-[1.5px] border-gray-200 rounded-lg text-[12px] font-semibold text-gray-400 opacity-50 cursor-not-allowed"
                        >
                          {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                          <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 15 }}>hourglass_top</span>
                          {t("generatingButton")}
                        </button>
                      ) : null}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>

        {/* Pagination */}
        {total > pageSize && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-gray-100 text-[12px] text-gray-500">
            <span>{t("showing", { from, to, total })}</span>
            <div className="flex items-center gap-1">
              <button
                onClick={() => onPageChange(page - 1)}
                disabled={page === 1}
                className="w-[30px] h-[30px] rounded-md border-[1.5px] border-gray-200 flex items-center justify-center disabled:opacity-40 hover:border-primary hover:text-primary transition-colors"
              >
                {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 16 }}>chevron_left</span>
              </button>
              {[...Array(totalPages)].map((_, i) => (
                <button
                  key={i}
                  onClick={() => onPageChange(i + 1)}
                  className={cn(
                    "w-[30px] h-[30px] rounded-md border-[1.5px] text-[12px] font-semibold transition-colors",
                    page === i + 1
                      ? "bg-primary text-white border-primary"
                      : "border-gray-200 text-gray-500 hover:border-primary hover:text-primary"
                  )}
                >
                  {i + 1}
                </button>
              ))}
              <button
                onClick={() => onPageChange(page + 1)}
                disabled={page === totalPages}
                className="w-[30px] h-[30px] rounded-md border-[1.5px] border-gray-200 flex items-center justify-center disabled:opacity-40 hover:border-primary hover:text-primary transition-colors"
              >
                {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
                <span className="material-symbols-outlined" aria-hidden="true" style={{ fontSize: 16 }}>chevron_right</span>
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

function LetterLine({
  status,
  label,
  openLabel,
  onOpen,
}: {
  status: string;
  label: string;
  openLabel: string;
  onOpen: (() => void) | null;
}) {
  return (
    <p
      data-testid="documents-letter"
      data-status={status}
      className="mt-1 flex items-center gap-1.5 text-[11.5px] text-gray-600"
    >
      <span className="material-symbols-outlined text-primary" aria-hidden="true" style={{ fontSize: 14 }}>
        {LETTER_ICON}
      </span>
      <span>{label}</span>
      {onOpen && (
        <button
          type="button"
          data-testid="documents-letter-open"
          onClick={(e) => {
            e.stopPropagation();
            onOpen();
          }}
          className="font-semibold text-primary hover:underline"
        >
          {openLabel}
        </button>
      )}
    </p>
  );
}
