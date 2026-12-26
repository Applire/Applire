"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire (AGPL-3.0-or-later). See LICENSE.

// #737 (WP-E) — leaving *Bearbeiten* with an unsaved section draft. The tab
// strip renders only the active body (RefinementSidebar), so a switch unmounts
// the editor and the draft is gone; Finetuner Branch B promises this question.
// Portalled to <body> — inside the sidebar a fixed overlay is transform-trapped
// (applire-i18n styling rule 5).
import { useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";
import { useTranslations } from "next-intl";
import { moveFocus } from "@/lib/editor-focus";

const CONTROLS = "button:not(:disabled), input:not(:disabled), textarea:not(:disabled), select:not(:disabled), a[href]";

/**
 * Sorbet release 2, F-13b — the open question holds the keyboard focus. It starts on the
 * dialog itself (no button: Enter must not answer), Tab stays inside, Escape is `onStay`.
 * Closing returns it to the control it was opened from, or, when the question stood over
 * another dialog and that control is not part of it, into that dialog. Whoever takes the
 * focus meanwhile (the notice, an editor that opens) keeps it.
 */
function useDialogFocus(open: boolean, busy: boolean, failed: boolean, onStay: () => void) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const placeRef = useRef<HTMLSpanElement>(null);
  const latest = useRef({ busy, onStay });
  useEffect(() => {
    latest.current = { busy, onStay };
  });

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!open || !dialog) return;
    const opener = document.activeElement as HTMLElement | null;
    const outer = placeRef.current?.closest<HTMLElement>('[role="dialog"], .fixed.inset-0') ?? null;
    // On the document, first: the focus may be on nothing while the buttons are disabled.
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        if (!latest.current.busy) latest.current.onStay();
        return;
      }
      if (e.key !== "Tab") return;
      const stops = Array.from(dialog.querySelectorAll<HTMLElement>(CONTROLS));
      const at = stops.indexOf(document.activeElement as HTMLElement);
      const next = e.shiftKey ? at - 1 : at + 1;
      if (at >= 0 && stops[next]) return;
      e.preventDefault();
      stops.at(e.shiftKey ? -1 : 0)?.focus();
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      const active = document.activeElement;
      if (active && active !== document.body && !dialog.contains(active)) return;
      const back = outer && !outer.contains(opener) ? outer.querySelector<HTMLElement>(CONTROLS) : opener;
      if (back?.isConnected && back !== document.body) moveFocus(back);
    };
  }, [open]);

  // On opening, and again when a button that was disabled while it saved lost the focus.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (open && dialog && !dialog.contains(document.activeElement)) moveFocus(dialog);
  }, [open, busy, failed]);

  return { dialogRef, placeRef };
}

interface UnsavedEditDialogProps {
  open: boolean;
  sectionLabel: string | null;
  busy?: boolean;
  failed?: boolean;
  /** Absent → no "save and switch". */
  onSave?: () => void;
  onDiscard: () => void;
  onStay: () => void;
  /** Hazelnut b3 MD3-1 — a draft that is not a section (an unsent interview
   * answer, the letter form) names itself; translated by the caller. */
  title?: string;
  body?: string;
  /** Sorbet release 2, F-4 — a download is waiting: nothing is lost, but the file holds
   * the saved text. The middle way out downloads and keeps the draft open. */
  forDownload?: boolean;
}

export function UnsavedEditDialog({ open, sectionLabel, busy = false, failed = false, onSave, onDiscard, onStay, title, body, forDownload = false }: UnsavedEditDialogProps) {
  const t = useTranslations("editTab");
  const bodyId = useId();
  const { dialogRef, placeRef } = useDialogFocus(open, busy, failed, onStay);
  if (!open || typeof document === "undefined") return null;
  const heading = title ?? t("unsavedTitle");
  const dialog = createPortal(
    <div
      ref={dialogRef}
      tabIndex={-1}
      role="dialog"
      aria-modal="true"
      aria-label={heading}
      aria-describedby={bodyId}
      data-testid="edit-unsaved-dialog"
      className="fixed inset-0 z-[70] flex items-end md:items-center justify-center bg-black/40 p-0 outline-none md:p-4"
    >
      <div className="bg-white rounded-t-2xl md:rounded-xl p-6 shadow-xl w-full md:max-w-md">
        <h3 className="text-base font-bold text-on-surface mb-2">{heading}</h3>
        <p id={bodyId} className="text-sm text-on-surface-variant mb-4 leading-relaxed">
          {body ?? t(forDownload ? "unsavedDownloadBody" : "unsavedBody", { section: sectionLabel ?? "" })}
        </p>
        {failed && <p role="alert" className="mb-3 text-[13px] font-semibold text-critical">{t("saveFailed")}</p>}
        <div className="flex flex-col gap-2">
          {onSave && (
          <button
            type="button"
            onClick={onSave}
            disabled={busy}
            data-testid="edit-unsaved-save"
            className="w-full rounded-lg bg-primary px-4 py-2.5 text-[13px] font-bold text-white hover:opacity-90 disabled:opacity-50"
          >
            {t(forDownload ? "unsavedDownloadSave" : "unsavedSave")}
          </button>
          )}
          <div className={forDownload ? "flex flex-col gap-2" : "flex gap-2"}>
            <button
              type="button"
              onClick={onDiscard}
              disabled={busy}
              data-testid="edit-unsaved-discard"
              className={`${forDownload ? "text-on-surface" : "flex-1 text-critical"} rounded-lg border border-outline-variant px-4 py-2 text-[13px] font-bold hover:bg-surface-container disabled:opacity-50`}
            >
              {t(forDownload ? "unsavedDownloadWithout" : "unsavedDiscard")}
            </button>
            <button
              type="button"
              onClick={onStay}
              disabled={busy}
              data-testid="edit-unsaved-stay"
              className={`${forDownload ? "" : "flex-1 "}rounded-lg border border-outline-variant px-4 py-2 text-[13px] font-bold text-on-surface hover:bg-surface-container disabled:opacity-50`}
            >
              {t(forDownload ? "unsavedDownloadBack" : "unsavedStay")}
            </button>
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
  return (
    <>
      {/* Where the question stands in the page: the dialog itself hangs on <body>. */}
      <span ref={placeRef} hidden />
      {dialog}
    </>
  );
}
