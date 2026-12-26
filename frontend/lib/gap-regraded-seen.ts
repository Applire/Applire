// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

// Ruling R2-8 (issue 859) — the note that names requirements rated lower than
// before was closed for THIS analysis in THIS browser. Same shape as
// `lib/gap-decisions-dismissed.ts`: user-scoped key, every access wrapped,
// "still show it" when storage is unavailable.

import { userScopedKey } from "@/lib/auth/storage";

const KEY = "applire.gaps.regradedSeen";

export function regradedNoteSeen(analysisId: string): boolean {
  try {
    return window.localStorage.getItem(userScopedKey(`${KEY}.${analysisId}`)) === "1";
  } catch {
    return false;
  }
}

export function markRegradedNoteSeen(analysisId: string): void {
  try {
    window.localStorage.setItem(userScopedKey(`${KEY}.${analysisId}`), "1");
  } catch {
    // Best effort: a failure costs one extra click.
  }
}
