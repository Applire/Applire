// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * #892 (ADR-081 amended 2026-12-25) — the review as ONE sequence: one point at a
 * time, the points to decide first, then the rows only to look at.
 *
 * Pure presentation over `buildDeliveryView` (ADR-081 cl. 2: nothing here is
 * recomputed). The counting rule is unchanged: the points to decide are the ones
 * `openPointsAtDownload` names, and every other row the view counts is a step to
 * look at — `lib/__tests__/review-steps.test.ts` pins that no counted row is
 * without a step.
 */

import type { CheckNote } from "@/lib/ats-report";
import type { SectionChange } from "@/lib/api/document-review";
import type { LocateTarget } from "@/lib/locate-in-preview";
import { changedPassages } from "@/lib/passage-diff";
import {
  isOpenPointNote,
  unknownState,
  type DeliveryView,
  type DownloadPoints,
  type Group1Row,
  type ReviewItem,
  type UnknownRow,
} from "@/lib/review-groups";

export type ReviewStep = { key: string; decide: boolean; targets: LocateTarget[] | null } & (
  | { kind: "question"; row: Group1Row }
  /** A line of the open-points check that is no question of its own. */
  | { kind: "point"; note: CheckNote }
  /** One passage changed after the last check (`change` null = an older document without the passages). */
  | { kind: "passage"; row: UnknownRow; change: SectionChange | null }
  | { kind: "translate"; item: ReviewItem }
  | { kind: "letterPage"; item: ReviewItem }
  /** A counted card the page renders (page length, signature, unasked requirements). */
  | { kind: "extra"; extraKey: string }
  | { kind: "unknown"; row: UnknownRow }
  | { kind: "fallback"; item: ReviewItem }
  | { kind: "degradation" }
);

/** Where an open-points line can be marked: the words the reviewer or the check named. */
export function noteTargets(n: CheckNote): LocateTarget[] | null {
  if (n.kind === "finding") {
    const anchor = n.anchor?.trim();
    return anchor && n.anchor_found !== false ? [{ form: anchor }] : null;
  }
  const subject = n.subjects?.[0]?.trim();
  return subject ? [{ form: subject }] : null;
}

/** The first words of a changed passage as it now reads. */
export function changeTargets(c: SectionChange): LocateTarget[] | null {
  const form = changedPassages(c.before, c.after).find((h) => h.after.length > 0)?.after[0] ?? null;
  return form ? [{ form }] : null;
}

export function buildReviewSteps(
  view: DeliveryView,
  points: DownloadPoints,
  opts: { extraKeys: string[]; letterPage: boolean; degraded: boolean },
): ReviewStep[] {
  const decide: ReviewStep[] = [];
  const look: ReviewStep[] = [];
  const open = view.questions.filter((r) => r.status === "open");
  const asked = new Set<string>();
  const question = (row: Group1Row, isPoint: boolean): ReviewStep => ({
    kind: "question",
    key: row.findingKey,
    decide: isPoint,
    targets: row.item?.targets ?? null,
    row,
  });

  if (view.openPoints && !view.openPoints.acknowledged) {
    const notes = (view.openPoints.check.notes ?? []).filter((n) => n.key === "more" || isOpenPointNote(n));
    notes.forEach((note, i) => {
      const row = note.finding_key ? open.find((r) => r.findingKey === note.finding_key) : undefined;
      if (row) {
        if (asked.has(row.findingKey)) return;
        asked.add(row.findingKey);
        decide.push(question(row, true));
      } else {
        decide.push({ kind: "point", key: `point-${i}`, decide: true, targets: noteTargets(note), note });
      }
    });
    // A stored row without its lines still counts its points: one step says so.
    if (decide.length === 0) {
      decide.push({ kind: "point", key: "point-0", decide: true, targets: null, note: { kind: "note", key: "unlisted" } });
    }
  }

  for (const row of open) if (!asked.has(row.findingKey)) look.push(question(row, false));
  // What was not checked comes before what is a matter of taste (ADR-081 cl. 9).
  for (const u of view.unknown) {
    if (u.counted === false) continue; // information, shown below the steps
    if (unknownState(u) !== "earlierDraft") {
      look.push({ kind: "unknown", key: u.key, decide: false, targets: null, row: u });
      continue;
    }
    if (u.acknowledged) continue; // a decided line below the steps
    const into = points.unreviewed ? decide : look;
    const passage = (key: string, change: SectionChange | null): ReviewStep => ({
      kind: "passage",
      key,
      decide: points.unreviewed,
      targets: change ? changeTargets(change) : null,
      row: u,
      change,
    });
    const changes = u.changes ?? [];
    if (changes.length === 0) into.push(passage(u.key, null));
    else changes.forEach((c, i) => into.push(passage(`${u.key}-${i}`, c)));
  }
  if (opts.degraded) look.push({ kind: "degradation", key: "degradation", decide: false, targets: null });
  for (const f of view.fallback) look.push({ kind: "fallback", key: f.item.key, decide: false, targets: null, item: f.item });
  for (const item of view.translate) look.push({ kind: "translate", key: item.key, decide: false, targets: null, item });
  if (opts.letterPage && view.pageLength) {
    look.push({ kind: "letterPage", key: view.pageLength.key, decide: false, targets: null, item: view.pageLength });
  }
  for (const k of opts.extraKeys) look.push({ kind: "extra", key: `extra-${k}`, decide: false, targets: null, extraKey: k });
  return [...decide, ...look];
}
