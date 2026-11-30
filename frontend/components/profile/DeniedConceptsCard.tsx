// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

/**
 * G-5 (Hazelnut build 4; ADR-059 amended 2026-10-24) — every denial the
 * candidate gave, with "Zurücknehmen". The withdrawal is the candidate's
 * explicit act (cl. 3): a confirm dialog quotes their own statement and names
 * what changes, then `POST /api/profile/denials/withdraw`. Withdrawn denials
 * stay listed, folded and read-only — the history is never erased (cl. 4).
 * Mock: Documents/Runs/Hazelnut/build-4/v/mock/v5-undenial-de.html (V-5).
 *
 * GB-22 (RULING SG-6, variant A of the mock security-and-gate-2/f/mock-gb22-card.html):
 * a stored no the profile still contradicts — or a "no" asked in the interview and
 * left open — carries the question on its row, with the two answers as buttons
 * (`POST /api/profile/confirmations/resolve`, the confirmation's own option keys).
 * After a confirmed no the row carries "Nie damit gearbeitet" and "Wiederherstellen"
 * (`POST /api/profile/denial-checks/{id}/restore`) instead of "Zurücknehmen".
 */
import { useState } from "react";
import { createPortal } from "react-dom";
import { useLocale, useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "";

export interface DeniedConceptItem {
  concept: string;
  statement: string;
  source: "interview" | "agent_interview" | "testimony";
  date: string;
}

export interface WithdrawnDenialItem extends DeniedConceptItem {
  withdrawn_at: string;
}

/** GB-22 — an open `denial_check` confirmation (v/CONTRACT-GB22.md §1). */
export interface DenialCheckAsk {
  confirmation_id: string;
  question: string;
  options: string[];
  question_i18n?: Record<string, string> | null;
  options_i18n?: Record<string, string>[] | null;
  option_keys?: string[] | null;
  context?: {
    kind?: string;
    state?: string;
    concept?: string;
    quote?: string;
    statement?: string;
    held_at?: unknown[];
  } | null;
}

/** GB-22 — one `metadata.denial_checks[]` history record (v/CONTRACT-GB22.md §3). */
export interface DenialCheckRecord {
  id: string;
  concept: string;
  state: "confirmed_no" | "taken_back" | "restored" | string;
  statement?: string;
  demoted_skill_ids?: string[] | null;
  removed_technologies?: unknown[] | null;
  answered_at?: string | null;
}

/** The open GB-22 questions among a profile's parked confirmations. */
export function denialCheckAsks(pending: unknown): DenialCheckAsk[] {
  if (!Array.isArray(pending)) return [];
  return pending.filter(
    (p): p is DenialCheckAsk =>
      !!p && typeof p === "object" && (p as DenialCheckAsk).context?.kind === "denial_check" &&
      typeof (p as DenialCheckAsk).confirmation_id === "string" && Boolean((p as DenialCheckAsk).context?.concept),
  );
}

const fold = (s: string | undefined | null) => (s ?? "").trim().toLocaleLowerCase();

/** How many places of the profile a confirmed no changed (its record, else the places it was asked about). */
function placesChanged(record: DenialCheckRecord | undefined, ask: DenialCheckAsk | undefined): number {
  if (record) return (record.demoted_skill_ids?.length ?? 0) + (record.removed_technologies?.length ?? 0);
  return ask?.context?.held_at?.length ?? 0;
}

type Receipt = { kind: "confirmedNo" | "takenBack" | "restored"; concept: string; count: number };

function formatDay(iso: string, locale: string): string {
  const d = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(locale === "de" ? "de-DE" : "en-GB");
}

export function DeniedConceptsCard({
  denied,
  withdrawn,
  onWithdrawn,
  asks = [],
  checks = [],
}: {
  denied: DeniedConceptItem[];
  withdrawn: WithdrawnDenialItem[];
  onWithdrawn: () => Promise<void> | void;
  /** GB-22 — the open `denial_check` questions (`metadata.pending_confirmations`). */
  asks?: DenialCheckAsk[];
  /** GB-22 — the history of answered questions (`metadata.denial_checks`). */
  checks?: DenialCheckRecord[];
}) {
  const t = useTranslations("deniedConcepts");
  const tCheck = useTranslations("profile.denialCheck");
  const locale = useLocale();
  const [pending, setPending] = useState<DeniedConceptItem | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [askBusy, setAskBusy] = useState<string | null>(null);
  const [askFailed, setAskFailed] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<Receipt | null>(null);

  // Asks whose concept has no stored no (a "no" asked in the interview, left open)
  // get a row of their own; the others sit on the row of the stored no.
  const deniedFolds = new Set(denied.map((d) => fold(d.concept)));
  const askFor = (concept: string) => asks.find((a) => fold(a.context?.concept) === fold(concept));
  const orphanAsks = asks.filter((a) => !deniedFolds.has(fold(a.context?.concept)));
  // The latest confirmed no per concept carries the badge and "Wiederherstellen".
  const confirmedNoFor = (concept: string) =>
    [...checks].reverse().find((c) => c.state === "confirmed_no" && fold(c.concept) === fold(concept));

  if (denied.length === 0 && withdrawn.length === 0 && asks.length === 0 && !receipt) return null;

  async function answer(ask: DenialCheckAsk, index: number) {
    if (askBusy) return;
    const key = ask.option_keys?.[index] ?? ask.options[index];
    const concept = ask.context?.concept ?? "";
    setAskBusy(ask.confirmation_id);
    setAskFailed(null);
    try {
      const res = await fetch(`${API_BASE}/api/profile/confirmations/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirmation_id: ask.confirmation_id, chosen_option: key }),
      });
      // 409 = already answered elsewhere: the card is stale, refresh it.
      if (!res.ok && res.status !== 409) throw new Error(String(res.status));
      if (res.ok) {
        setReceipt(
          key === "confirm_no"
            ? { kind: "confirmedNo", concept, count: placesChanged(undefined, ask) }
            : { kind: "takenBack", concept, count: 0 },
        );
      }
      await onWithdrawn();
    } catch {
      setAskFailed(ask.confirmation_id);
    } finally {
      setAskBusy(null);
    }
  }

  async function restore(record: DenialCheckRecord) {
    if (askBusy) return;
    setAskBusy(record.id);
    setAskFailed(null);
    try {
      const res = await fetch(`${API_BASE}/api/profile/denial-checks/${encodeURIComponent(record.id)}/restore`, {
        method: "POST",
      });
      // 409 denial_check_not_restorable = restored or changed elsewhere: refresh.
      if (!res.ok && res.status !== 409) throw new Error(String(res.status));
      if (res.ok) setReceipt({ kind: "restored", concept: record.concept, count: 0 });
      await onWithdrawn();
    } catch {
      setAskFailed(record.id);
    } finally {
      setAskBusy(null);
    }
  }

  const receiptLine = (r: Receipt) => (
    <p data-testid="denial-check-receipt" data-kind={r.kind} className="mt-1.5 rounded-lg bg-success-container px-2.5 py-1.5 text-[13px] text-on-surface">
      {r.kind === "confirmedNo"
        ? tCheck("confirmedNo", { term: r.concept, count: placesChanged(confirmedNoFor(r.concept), undefined) || r.count })
        : r.kind === "takenBack"
          ? tCheck("takenBack", { term: r.concept })
          : tCheck("restored", { term: r.concept })}
    </p>
  );

  const askBox = (ask: DenialCheckAsk) => (
    <div
      data-testid="denial-check-ask"
      data-concept={ask.context?.concept ?? ""}
      className="mt-2 rounded-lg border border-warning/40 bg-warning-container px-3 py-2.5"
    >
      <p className="text-[13px] font-semibold text-on-surface">{tCheck("cardLead", { term: ask.context?.concept ?? "" })}</p>
      <p data-testid="denial-check-question" className="mt-1 text-sm leading-snug text-on-surface">
        {ask.question_i18n?.[locale] ?? ask.question}
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        {ask.options.map((option, i) => (
          <Button
            key={ask.option_keys?.[i] ?? option}
            size="sm"
            variant="outline"
            data-testid={`denial-check-${ask.option_keys?.[i] ?? i}`}
            disabled={askBusy !== null}
            onClick={() => void answer(ask, i)}
          >
            {ask.options_i18n?.[i]?.[locale] ?? option}
          </Button>
        ))}
      </div>
      {askFailed === ask.confirmation_id && (
        <p role="alert" className="mt-1.5 text-sm text-critical">
          {t("failed")}
        </p>
      )}
    </div>
  );

  const close = () => {
    if (busy) return;
    setPending(null);
    setFailed(false);
  };

  async function confirm() {
    if (!pending || busy) return;
    setBusy(true);
    setFailed(false);
    try {
      const res = await fetch(`${API_BASE}/api/profile/denials/withdraw`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ concept: pending.concept }),
      });
      // 409 = already withdrawn elsewhere: the list is stale, refresh it.
      if (!res.ok && res.status !== 409) throw new Error(String(res.status));
      setPending(null);
      await onWithdrawn();
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card id="denials" data-testid="denied-concepts" className="p-4 mt-6 scroll-mt-24">
      <h3 className="font-heading text-base font-semibold text-neutral-dark">{t("title")}</h3>
      {denied.length > 0 ? (
        <p className="mt-1 mb-3 text-sm text-on-surface-variant">{t("lead")}</p>
      ) : (
        <p className="mt-1 mb-3 text-sm text-on-surface-variant">{t("none")}</p>
      )}
      <ul>
        {denied.map((d) => {
          const ask = askFor(d.concept);
          const confirmed = ask ? undefined : confirmedNoFor(d.concept);
          return (
          <li
            key={d.concept}
            data-testid="denied-concept"
            className="flex items-start gap-3 border-t border-outline-variant py-2.5 first:border-t-0"
          >
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-on-surface break-words">
                {d.concept}
                {confirmed && (
                  <span
                    data-testid="denial-check-badge"
                    className="ml-1.5 inline-block rounded-full bg-surface-container px-2 py-px align-middle text-[11px] font-semibold text-on-surface-variant"
                  >
                    {tCheck("deniedBadge")}
                  </span>
                )}
              </p>
              {d.statement && (
                <p className="mt-0.5 text-[13px] italic text-on-surface-variant break-words">
                  {t("quoted", { statement: d.statement })}
                </p>
              )}
              <p className="mt-0.5 text-xs text-on-surface-variant">
                {t(`source.${d.source}`, { date: formatDay(d.date, locale) })}
              </p>
              {ask && askBox(ask)}
              {receipt && receipt.kind === "confirmedNo" && fold(receipt.concept) === fold(d.concept) && receiptLine(receipt)}
              {confirmed && askFailed === confirmed.id && (
                <p role="alert" className="mt-1.5 text-sm text-critical">
                  {t("failed")}
                </p>
              )}
            </div>
            {ask ? null : confirmed ? (
              <Button
                size="sm"
                variant="outline"
                data-testid="denial-check-restore"
                disabled={askBusy !== null}
                onClick={() => void restore(confirmed)}
              >
                {tCheck("restore")}
              </Button>
            ) : (
              <Button
                size="sm"
                variant="outline"
                data-testid="denied-concept-withdraw"
                onClick={() => {
                  setFailed(false);
                  setPending(d);
                }}
              >
                {t("withdraw")}
              </Button>
            )}
          </li>
          );
        })}
        {orphanAsks.map((ask) => (
          <li
            key={ask.confirmation_id}
            data-testid="denial-check-row"
            className="flex items-start gap-3 border-t border-outline-variant py-2.5 first:border-t-0"
          >
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-on-surface break-words">{ask.context?.concept}</p>
              {ask.context?.statement && (
                <p className="mt-0.5 text-[13px] italic text-on-surface-variant break-words">
                  {t("quoted", { statement: ask.context.statement })}
                </p>
              )}
              {askBox(ask)}
            </div>
          </li>
        ))}
      </ul>
      {receipt &&
        !(receipt.kind === "confirmedNo" && denied.some((d) => fold(d.concept) === fold(receipt.concept))) &&
        receiptLine(receipt)}
      {withdrawn.length > 0 && (
        <details data-testid="withdrawn-denials" className="mt-2 border-t border-outline-variant pt-2">
          <summary className="cursor-pointer text-[13px] text-on-surface-variant">
            {t("withdrawnTitle", { count: withdrawn.length })}
          </summary>
          <ul className="mt-1">
            {withdrawn.map((w) => (
              <li key={`${w.concept}-${w.withdrawn_at}`} className="py-1 text-[13px] text-on-surface-variant">
                {t("withdrawnLine", { concept: w.concept, date: formatDay(w.withdrawn_at, locale) })}
              </li>
            ))}
          </ul>
        </details>
      )}

      {pending &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label={t("dialogTitle", { concept: pending.concept })}
            data-testid="withdraw-denial-dialog"
            className="fixed inset-0 z-[70] flex items-end md:items-center justify-center bg-black/40 p-0 md:p-4"
            onKeyDown={(e) => {
              if (e.key === "Escape") close();
            }}
          >
            <div className="w-full rounded-t-2xl bg-white p-6 shadow-xl md:max-w-md md:rounded-xl">
              <h3 className="mb-2 text-base font-bold text-on-surface">
                {t("dialogTitle", { concept: pending.concept })}
              </h3>
              {pending.statement ? (
                <p className="text-sm text-on-surface">
                  {t.rich("dialogSaid", {
                    date: formatDay(pending.date, locale),
                    statement: pending.statement,
                    concept: pending.concept,
                    i: (chunks) => <i>{chunks}</i>,
                  })}
                </p>
              ) : (
                <p className="text-sm text-on-surface">
                  {t("dialogSaidNoStatement", { concept: pending.concept })}
                </p>
              )}
              <p className="mt-2 text-sm text-on-surface">{t("dialogEffect", { concept: pending.concept })}</p>
              <p className="mt-2 text-xs text-on-surface-variant">{t("dialogHistory", { concept: pending.concept })}</p>
              {failed && (
                <p role="alert" className="mt-2 text-sm text-critical">
                  {t("failed")}
                </p>
              )}
              <div className="mt-4 flex justify-end gap-2">
                <Button size="sm" variant="outline" onClick={close} disabled={busy}>
                  {t("cancel")}
                </Button>
                <Button size="sm" data-testid="withdraw-denial-confirm" onClick={confirm} disabled={busy}>
                  {t("confirm")}
                </Button>
              </div>
            </div>
          </div>,
          document.body,
        )}
    </Card>
  );
}
