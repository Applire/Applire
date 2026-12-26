// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * Sorbet release 2, F-13 — where the keyboard focus is while a section is edited beside
 * its page: into the editor when it opens, back to the section's edit button when it
 * closes. A person who points sees none of it: no scrolling, no on-screen keyboard.
 */

const RETURN_WINDOW_MS = 10_000;
const RETURN_TICK_MS = 100;

let byKeyboard = false;
let stopReturn: (() => void) | null = null;

if (typeof window !== "undefined") {
  // Capture: before the click it leads to. Either one also ends a pending return.
  window.addEventListener("keydown", () => { byKeyboard = true; stopReturn?.(); }, true);
  window.addEventListener("pointerdown", () => { byKeyboard = false; stopReturn?.(); }, true);
}

function put(el: HTMLElement, keyboard: boolean) {
  if (keyboard) el.focus();
  else el.focus({ preventScroll: true, focusVisible: false } as FocusOptions);
}

/** Moves the focus the way the person works: visibly by keyboard, unseen by pointer. */
export function moveFocus(el: HTMLElement) {
  put(el, byKeyboard);
}

/**
 * The editor opened: by keyboard its first field takes the focus, otherwise (or when it
 * has no field) its heading. A panel tab that shows an open editor again keeps the focus.
 */
export function focusEditor(fields: HTMLElement | null, heading: HTMLElement | null) {
  stopReturn?.();
  if (document.activeElement?.closest('[role="tab"]')) return;
  const field = byKeyboard ? fields?.querySelector<HTMLElement>("input:not(:disabled), textarea:not(:disabled)") : null;
  const target = field ?? heading;
  if (target) put(target, byKeyboard);
}

/**
 * The editor closed: the focus goes to the section's edit button on the page. After a save
 * the preview loads again and replaces the button, so the new one is waited for, until the
 * person presses a key, points, or the focus is somewhere else.
 */
export function returnFocusToEditButton(sectionId: string) {
  stopReturn?.();
  const from = document.activeElement;
  // The person is already typing again (a save takes a moment).
  if (from instanceof HTMLTextAreaElement && from.isConnected && !byKeyboard) return;
  const keyboard = byKeyboard;
  const until = Date.now() + RETURN_WINDOW_MS;
  const tick = () => {
    const button = Array.from(document.querySelectorAll<HTMLElement>("[data-edit-section]")).find(
      (el) => el.dataset.editSection === sectionId,
    );
    const active = document.activeElement;
    const free = !active || active === document.body || active === from || active === button;
    if (!free || Date.now() > until) return stopReturn?.();
    if (button && active !== button) put(button, keyboard);
  };
  const first = setTimeout(tick, 0);
  const timer = setInterval(tick, RETURN_TICK_MS);
  stopReturn = () => {
    clearTimeout(first);
    clearInterval(timer);
    stopReturn = null;
  };
}
