// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * What the guided start keeps for one person in this browser tab: that they left it
 * ("Später weitermachen") and the posting they have not sent yet. The step itself is
 * the server's (ADR-109 cl. 10). Both keys carry the user id (D-9) and nothing is
 * kept while nobody is known.
 */
import { getStorageUserId, userScopedKey } from "@/lib/auth/storage";

const LATER = "applire.guidedStart.later";
const POSTING = "applire.guidedStart.posting";

function read(key: string): string | null {
  if (getStorageUserId() === null) return null;
  try {
    return sessionStorage.getItem(userScopedKey(key));
  } catch {
    return null; // storage unavailable: the person types it again
  }
}

function keep(key: string, value: string | null): void {
  if (getStorageUserId() === null) return;
  try {
    if (value === null) sessionStorage.removeItem(userScopedKey(key));
    else sessionStorage.setItem(userScopedKey(key), value);
  } catch {
    // storage unavailable: nothing is kept
  }
}

/** Keeps the dashboard from sending the person who just left back to the first screen. */
export const rememberLater = () => keep(LATER, "1");
export const choseLater = () => read(LATER) === "1";

export interface PostingDraft {
  mode: "url" | "text";
  url: string;
  text: string;
}

/** The posting a share sheet or deep link handed over (`?jd_url=`, `?jd_text=`,
 * ADR-050 cl. 4b), or null. */
function postingInUrl(): PostingDraft | null {
  const params = new URLSearchParams(window.location.search);
  const url = (params.get("jd_url") ?? "").trim();
  if (/^https?:\/\//i.test(url)) return { mode: "url", url, text: "" };
  const text = (params.get("jd_text") ?? "").trim();
  return text ? { mode: "text", url: "", text } : null;
}

export function hasSharedPosting(): boolean {
  return postingInUrl() !== null;
}

/**
 * A shared posting belongs to the person who is signed in when it is read here. It
 * leaves the address at that moment: an address that still held it would hand it to
 * whoever signs in next in this tab.
 */
export function keepSharedPosting(): void {
  const posting = postingInUrl();
  if (!posting || getStorageUserId() === null) return;
  keepPosting(posting);
  clearSharedPosting();
}

/** Takes the shared posting out of the address, once a field or the storage holds it. */
export function clearSharedPosting(): void {
  const url = new URL(window.location.href);
  url.searchParams.delete("jd_url");
  url.searchParams.delete("jd_text");
  window.history.replaceState(window.history.state, "", url.pathname + url.search + url.hash);
}

/** Kept until it is sent or the fields are empty (a reload, "continue later"). */
export function keepPosting(posting: PostingDraft): void {
  keep(POSTING, posting.url.trim() || posting.text.trim() ? JSON.stringify(posting) : null);
}

export function keptPosting(): PostingDraft | null {
  try {
    return JSON.parse(read(POSTING) ?? "null") as PostingDraft | null;
  } catch {
    return null;
  }
}

export const forgetPosting = () => keep(POSTING, null);
