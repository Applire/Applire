// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
/** ADR-110 am. 2026-12-26 (#889) — names taken from a CV in the other language. */
import type { ProfileSectionsResponse } from "@/lib/profile-entries";
import { getApiErrorMessage } from "./errors";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export interface SecondName {
  section: string;
  entry_id: string;
  field: string;
  entry_label: string;
  de: string;
  en: string;
  /** The language the new wording stands under now; a swap changes it. */
  added: "de" | "en";
  /** The language of the CV it came from; a swap does not change it. */
  came_from: "de" | "en";
}

export type NamesAction = "swap" | "remove";

export async function postNames(
  action: NamesAction,
  name: { section: string; entry_id: string; field: string },
): Promise<ProfileSectionsResponse> {
  const init = {
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ section: name.section, entry_id: name.entry_id, field: name.field }),
  };
  // Address and method in full: the route check reads them from the source.
  const res =
    action === "swap"
      ? await fetch(`${API_BASE}/api/profile/names/swap`, { method: "POST", ...init })
      : await fetch(`${API_BASE}/api/profile/names/remove`, { method: "POST", ...init });
  if (!res.ok) throw new Error(await getApiErrorMessage(res));
  return res.json();
}
