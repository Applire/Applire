// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

/**
 * ADR-110 am. 2026-12-26 (#889, ruling R2-12) — the names Applire took from the
 * person's CV in the other language, without a question. `SecondNames` tells it after
 * the import; `EntryNames` is the same pair on the profile entry. Both let the person
 * swap the two or take the new one away; the next import does not add it again.
 */
import { useState } from "react";
import { useTranslations } from "next-intl";
import { postNames, type NamesAction, type SecondName } from "@/lib/api/secondNames";
import type { ProfileSectionsResponse } from "@/lib/profile-entries";

const LANGS = ["de", "en"] as const;
const link = "text-[12px] font-medium text-primary underline underline-offset-2 disabled:opacity-50";

function useNames(onChanged?: (profile: ProfileSectionsResponse) => void) {
  const [busy, setBusy] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  async function run(action: NamesAction, name: { section: string; entry_id: string; field: string }) {
    const key = `${name.entry_id}-${name.field}`;
    setBusy(key);
    setFailed(null);
    try {
      const profile = await postNames(action, name);
      onChanged?.(profile);
    } catch {
      setFailed(key);
    } finally {
      setBusy(null);
    }
  }
  return { busy, failed, run };
}

export function SecondNames({ names, onChanged }: { names: SecondName[]; onChanged?: () => void }) {
  const t = useTranslations("importSummary.secondNames");
  const { busy, failed, run } = useNames(onChanged);
  if (names.length === 0) return null;
  return (
    <>
      {LANGS.filter((from) => names.some((n) => n.came_from === from)).map((from) => (
        <div
          key={from}
          data-testid={`second-names-${from}`}
          className="mt-3 rounded-[10px] border border-outline-variant bg-white px-4 py-3.5"
        >
          <h3 className="font-manrope text-[14px] font-bold text-on-surface">{t(`title.${from}`)}</h3>
          {LANGS.filter((lang) => names.some((n) => n.came_from === from && n.added === lang)).map((lang) => (
            <div key={lang} data-testid={`second-names-${from}-in-${lang}`}>
              <p className="mt-1 mb-2.5 text-[12px] leading-relaxed text-on-surface-variant">{t(`intro.${lang}`)}</p>
              <ul>
                {names.filter((n) => n.came_from === from && n.added === lang).map((n) => {
                  const key = `${n.entry_id}-${n.field}`;
                  return (
                    <li key={key} data-testid="second-name-row" className="border-t border-outline-variant py-2 text-[13px]">
                      <span lang={from} className="block break-words font-semibold text-on-surface">{n[lang]}</span>
                      <span className="block break-words text-[12px] text-on-surface-variant">
                        {t("for", { name: n[lang === "de" ? "en" : "de"] })}
                      </span>
                      <span className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                        <button type="button" data-testid="second-name-swap" disabled={busy !== null} className={link}
                          aria-label={t("swapAria", { name: n[lang] })} onClick={() => void run("swap", n)}>
                          {t("swap")}
                        </button>
                        <button type="button" data-testid="second-name-remove" disabled={busy !== null} className={link}
                          aria-label={t("removeAria", { name: n[lang] })} onClick={() => void run("remove", n)}>
                          {t("remove")}
                        </button>
                      </span>
                      {failed === key && <span role="alert" className="block text-[12px] text-red-700">{t("failed")}</span>}
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
      ))}
    </>
  );
}

type NamedEntry = {
  id?: string;
  names_by_language?: Record<string, Partial<Record<"de" | "en", string>>>;
  [key: string]: unknown;
};

/** The recorded pairs of one entry: "Auf Englisch: …" with the same two actions. */
export function EntryNames({ section, entry, onChanged }: { section: string; entry: NamedEntry; onChanged?: (profile: ProfileSectionsResponse) => void }) {
  const t = useTranslations("importSummary.secondNames");
  const tField = useTranslations("health.fieldLabel");
  const { busy, failed, run } = useNames(onChanged);
  const id = entry.id;
  const pairs = Object.entries(entry.names_by_language ?? {}).filter(([, p]) => p.de && p.en);
  if (!id || pairs.length === 0) return null;
  return (
    <ul data-testid={`entry-names-${section}`} className="mt-1.5 space-y-1 text-[12px] text-on-surface-variant">
      {pairs.map(([field, pair]) => {
        const shown = String(entry[field] ?? "").trim().toLowerCase();
        const lang = pair.en!.trim().toLowerCase() === shown ? "de" : "en";
        return (
          <li key={field} data-testid="entry-name" className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="break-words">
              {field === "thesis_title" && <span className="block">{tField("thesis_title")}</span>}
              {t(`in.${lang}`)} <span lang={lang} className="text-on-surface">{pair[lang]}</span>
            </span>
            <button type="button" data-testid="entry-name-swap" disabled={busy !== null} className={link}
              aria-label={t("swapAria", { name: pair[lang]! })}
              onClick={() => void run("swap", { section, entry_id: id, field })}>
              {t("swap")}
            </button>
            <button type="button" data-testid="entry-name-remove" disabled={busy !== null} className={link}
              aria-label={t("removeAria", { name: pair[lang]! })}
              onClick={() => void run("remove", { section, entry_id: id, field })}>
              {t("remove")}
            </button>
            {failed === `${id}-${field}` && <span role="alert" className="text-red-700">{t("failed")}</span>}
          </li>
        );
      })}
    </ul>
  );
}
