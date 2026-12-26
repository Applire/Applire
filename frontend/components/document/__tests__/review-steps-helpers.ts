// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * #892 — the review shows ONE step at a time. Tests that need another open row walk to it
 * with the arrows, as a person does (`review-step-prev` / `review-step-next`).
 */
import { fireEvent, screen } from "@testing-library/react";

/** The `data-finding-key` of the question card on screen, if the current step is one. */
export const currentFindingKey = (): string | null =>
  screen.queryByTestId("review-card")?.getAttribute("data-finding-key") ?? null;

/** Click `review-step-next` until the card of `key` shows (rewinds first). Throws if it never does. */
export function goToFinding(key: string): void {
  for (let guard = 0; guard < 60; guard += 1) {
    const prev = screen.queryByTestId("review-step-prev") as HTMLButtonElement | null;
    if (!prev || prev.disabled) break;
    fireEvent.click(prev);
  }
  for (let guard = 0; guard < 60; guard += 1) {
    if (currentFindingKey() === key) return;
    const next = screen.queryByTestId("review-step-next") as HTMLButtonElement | null;
    if (!next || next.disabled) break;
    fireEvent.click(next);
  }
  if (currentFindingKey() !== key) throw new Error(`step with finding key "${key}" not reachable (on screen: ${currentFindingKey()})`);
}

/** The finding keys of the question steps, in step order (walks the arrows; leaves the first step showing). */
export function questionKeysInOrder(): string[] {
  for (let guard = 0; guard < 60; guard += 1) {
    const prev = screen.queryByTestId("review-step-prev") as HTMLButtonElement | null;
    if (!prev || prev.disabled) break;
    fireEvent.click(prev);
  }
  const keys: string[] = [];
  for (let guard = 0; guard < 60; guard += 1) {
    const k = currentFindingKey();
    if (k) keys.push(k);
    const next = screen.queryByTestId("review-step-next") as HTMLButtonElement | null;
    if (!next || next.disabled) break;
    fireEvent.click(next);
  }
  for (let guard = 0; guard < 60; guard += 1) {
    const prev = screen.queryByTestId("review-step-prev") as HTMLButtonElement | null;
    if (!prev || prev.disabled) break;
    fireEvent.click(prev);
  }
  return keys;
}

/** Click `review-step-next` until the current step satisfies `pred` (rewinds first); returns that step's element. */
export function goToStepWhere(pred: (step: HTMLElement) => boolean): HTMLElement {
  for (let guard = 0; guard < 60; guard += 1) {
    const prev = screen.queryByTestId("review-step-prev") as HTMLButtonElement | null;
    if (!prev || prev.disabled) break;
    fireEvent.click(prev);
  }
  for (let guard = 0; guard < 60; guard += 1) {
    const step = screen.queryByTestId("review-step");
    if (step && pred(step)) return step;
    const next = screen.queryByTestId("review-step-next") as HTMLButtonElement | null;
    if (!next || next.disabled) break;
    fireEvent.click(next);
  }
  throw new Error("no step satisfies the predicate");
}

/** The `data-kind` of every step, in order (leaves the first step showing). */
export function stepKindsInOrder(): string[] {
  for (let guard = 0; guard < 60; guard += 1) {
    const prev = screen.queryByTestId("review-step-prev") as HTMLButtonElement | null;
    if (!prev || prev.disabled) break;
    fireEvent.click(prev);
  }
  const kinds: string[] = [];
  for (let guard = 0; guard < 60; guard += 1) {
    const step = screen.queryByTestId("review-step");
    if (step) kinds.push(step.dataset.kind ?? "");
    const next = screen.queryByTestId("review-step-next") as HTMLButtonElement | null;
    if (!next || next.disabled) break;
    fireEvent.click(next);
  }
  for (let guard = 0; guard < 60; guard += 1) {
    const prev = screen.queryByTestId("review-step-prev") as HTMLButtonElement | null;
    if (!prev || prev.disabled) break;
    fireEvent.click(prev);
  }
  return kinds;
}

/** The text of every `review-point-text` in step order (walks the arrows; leaves the first step showing). */
export function pointTextsInOrder(): string[] {
  for (let guard = 0; guard < 60; guard += 1) {
    const prev = screen.queryByTestId("review-step-prev") as HTMLButtonElement | null;
    if (!prev || prev.disabled) break;
    fireEvent.click(prev);
  }
  const texts: string[] = [];
  for (let guard = 0; guard < 60; guard += 1) {
    const t = screen.queryByTestId("review-point-text");
    if (t) texts.push(t.textContent ?? "");
    const next = screen.queryByTestId("review-step-next") as HTMLButtonElement | null;
    if (!next || next.disabled) break;
    fireEvent.click(next);
  }
  for (let guard = 0; guard < 60; guard += 1) {
    const prev = screen.queryByTestId("review-step-prev") as HTMLButtonElement | null;
    if (!prev || prev.disabled) break;
    fireEvent.click(prev);
  }
  return texts;
}
