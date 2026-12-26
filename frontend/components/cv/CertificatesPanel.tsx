"use client";

// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useLocale, useTranslations } from "next-intl";
import {
  CertificateActionError,
  setCertificateIncluded,
  setCertificateName,
  type CertificateInCV,
  type CvCertificates,
} from "@/lib/api/cv-certificates";
import { formatDisplayDate } from "@/lib/profileDisplay";

const LINK = "min-h-11 text-left text-sm text-teal underline underline-offset-4 hover:text-primary disabled:opacity-50";
const ROW = "border-b border-outline-variant py-2.5";

/** "2 von 7 stehen im Lebenslauf": "ausgewählt" only where something was left out by a choice. */
function useSummary() {
  const t = useTranslations("cvCertificates");
  return (c: CvCertificates) =>
    t(c.state === "chosen" ? "summaryChosen" : "summary", { shown: c.shown, total: c.total });
}

/** "Laut Profil abgelaufen: Juni 2019": a fact of the profile, no reason to leave it out. */
function useExpired() {
  const t = useTranslations("cvCertificates");
  const locale = useLocale() === "en" ? "en" : "de";
  return (date: string | null) => (date ? t("expired", { date: formatDisplayDate(date, locale) }) : null);
}

/** The way into the list, below the current point of the review tab. */
export function CertificatesLine({ certificates, onOpen }: { certificates: CvCertificates | null; onOpen: () => void }) {
  const t = useTranslations("cvCertificates");
  const summary = useSummary();
  if (!certificates || certificates.total === 0) return null;
  return (
    <div className="mt-4 border-t border-outline-variant pt-3" data-testid="certificates-line">
      <p className="text-sm font-semibold text-on-surface">{t("title")}</p>
      <p className="text-[13px] text-on-surface-variant">{summary(certificates)}</p>
      <button type="button" className={LINK} onClick={onOpen} data-testid="certificates-open">
        {t("open")}
      </button>
    </div>
  );
}

interface CertificatesPanelProps {
  cvId: string;
  certificates: CvCertificates;
  /** Open points of the CV, for the way back. */
  openPoints: number;
  onBack: () => void;
  /** An act changed the CV: the new list; the page reloads preview and report. */
  onChanged: (next: CvCertificates) => void;
}

/** ADR-112 (#894), mock "Zertifikate": the second view of the review tab. */
export function CertificatesPanel({ cvId, certificates, openPoints, onBack, onChanged }: CertificatesPanelProps) {
  const t = useTranslations("cvCertificates");
  const summary = useSummary();
  const expired = useExpired();
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<{ id: string; code: string | null } | null>(null);
  const [naming, setNaming] = useState<string | null>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);

  // The view replaces the points: keyboard and screen reader land on its title.
  useEffect(() => titleRef.current?.focus(), []);

  const act = async (id: string, run: () => Promise<CvCertificates>) => {
    setBusy(id);
    setFailed(null);
    try {
      onChanged(await run());
      setNaming(null);
    } catch (e) {
      setFailed({ id, code: e instanceof CertificateActionError ? e.code : null });
    } finally {
      setBusy(null);
    }
  };

  const error = (id: string) =>
    failed?.id === id && (
      <p className="pt-1 text-[13px] text-critical" role="alert" data-testid="certificate-error">
        {failed.code === "pin_limit" ? t("pinLimit") : failed.code === "import_in_progress" ? t("importRunning") : t("failed")}
      </p>
    );

  return (
    <section className="px-4 py-5" data-testid="certificates-panel" aria-busy={busy !== null}>
      <button type="button" className={LINK} onClick={onBack} data-testid="certificates-back">
        {openPoints > 0 ? t("backToPoints", { count: openPoints }) : t("back")}
      </button>
      <h2 ref={titleRef} tabIndex={-1} className="mt-3 text-lg font-bold text-on-surface outline-none">
        {t("title")}
      </h2>
      <p className="mt-2 text-[13px] text-on-surface-variant" data-testid="certificates-summary">
        {[summary(certificates), certificates.state === "not_judged" ? t("notJudged") : ""].join(" ").trim()}
      </p>
      <p className="sr-only" role="status">
        {busy !== null ? t("working") : ""}
      </p>

      {certificates.in_cv.length > 0 && (
        <>
          <h3 className="mt-4 text-sm font-bold text-on-surface">{t("inCv")}</h3>
          <ul>
            {certificates.in_cv.map((c, i) => (
              <li key={`${c.certificate_id ?? "typed"}-${i}`} className={ROW} data-testid="certificate-in-cv">
                <p className="text-sm font-semibold text-on-surface break-words">{c.name}</p>
                <Why certificate={c} />
                {c.missing_wording === "en" && c.certificate_id && naming !== c.certificate_id && (
                  <button
                    type="button"
                    className={LINK}
                    disabled={busy !== null}
                    onClick={() => {
                      setFailed(null);
                      setNaming(c.certificate_id);
                    }}
                    data-testid="certificate-name-open"
                  >
                    {t("enterEnglish")}
                  </button>
                )}
                {c.certificate_id && naming === c.certificate_id && (
                  <NameForm
                    busy={busy !== null}
                    onCancel={() => setNaming(null)}
                    onSave={(name) => void act(c.certificate_id!, () => setCertificateName(cvId, c.certificate_id!, name))}
                  />
                )}
                {c.can_undo && c.certificate_id && (
                  <div>
                    <button
                      type="button"
                      className={LINK}
                      disabled={busy !== null}
                      onClick={() => void act(c.certificate_id!, () => setCertificateIncluded(cvId, c.certificate_id!, false))}
                      aria-label={t("undoNamed", { name: c.name })}
                      data-testid="certificate-undo"
                    >
                      {t("undo")}
                    </button>
                    {c.pinned_before && (
                      <p className="text-xs text-on-surface-variant" data-testid="certificate-undo-scope">
                        {t("undoScope")}
                      </p>
                    )}
                  </div>
                )}
                {c.certificate_id && error(c.certificate_id)}
              </li>
            ))}
          </ul>
        </>
      )}

      {certificates.left_out.length > 0 && (
        <>
          <h3 className="mt-5 text-sm font-bold text-on-surface">{t("leftOut")}</h3>
          <ul>
            {certificates.left_out.map((c) => (
              <li key={c.certificate_id} className={ROW} data-testid="certificate-left-out">
                <div className="flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-on-surface break-words">{c.name}</p>
                    <p className="text-[13px] text-on-surface-variant">
                      {[c.date?.slice(0, 4), c.why === "length" ? t("whyLength") : c.why === "by_you" ? t("whyByYou") : null, expired(c.expired)]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  </div>
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() => void act(c.certificate_id, () => setCertificateIncluded(cvId, c.certificate_id, true))}
                    aria-label={t("addNamed", { name: c.name })}
                    className="min-h-11 shrink-0 rounded-xl border border-outline-variant bg-white px-5 text-sm font-semibold text-on-surface hover:bg-surface-container disabled:opacity-50"
                    data-testid="certificate-add"
                  >
                    {t("add")}
                  </button>
                </div>
                {error(c.certificate_id)}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function Why({ certificate: c }: { certificate: CertificateInCV }) {
  const t = useTranslations("cvCertificates");
  const expired = useExpired();
  const reason = c.reason === "asked" ? t("asked") : c.reason === "fits" ? t("fits") : c.reason === "newest" ? t("newest") : null;
  const first = [reason, c.deleted_from_profile ? t("deleted") : null, expired(c.expired), c.profile_name ? t("inProfile", { name: c.profile_name }) : null].filter(Boolean).join(" · ");
  const second = [c.pinned ? t("pinned") : null, c.missing_wording === "en" ? t("englishMissing") : null]
    .filter(Boolean)
    .join(" ");
  return (
    <>
      {first && <p className="text-[13px] text-on-surface-variant break-words">{first}</p>}
      {second && <p className="text-[13px] text-on-surface-variant">{second}</p>}
    </>
  );
}

function NameForm({ busy, onSave, onCancel }: { busy: boolean; onSave: (name: string) => void; onCancel: () => void }) {
  const t = useTranslations("cvCertificates");
  const [name, setName] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (name.trim()) onSave(name.trim());
  };
  return (
    <form onSubmit={submit} className="mt-2 flex flex-col gap-2" data-testid="certificate-name-form">
      <label className="flex flex-col gap-1 text-[13px] font-semibold text-on-surface">
        {t("englishLabel")}
        <input
          type="text"
          value={name}
          maxLength={200}
          autoFocus
          onChange={(e) => setName(e.target.value)}
          className="min-h-11 rounded-lg border border-outline-variant bg-white px-3 text-sm font-normal text-on-surface"
          data-testid="certificate-name-input"
        />
      </label>
      <p className="text-xs text-on-surface-variant">{t("englishHint")}</p>
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={busy || !name.trim()}
          className="min-h-11 rounded-xl bg-teal px-5 text-sm font-semibold text-white disabled:opacity-50"
          data-testid="certificate-name-save"
        >
          {t("save")}
        </button>
        <button type="button" disabled={busy} onClick={onCancel} className="min-h-11 px-3 text-sm font-semibold text-on-surface-variant">
          {t("cancel")}
        </button>
      </div>
    </form>
  );
}
