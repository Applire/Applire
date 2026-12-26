// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// tests/oq/mobile/edit-tab-mobile.spec.ts — #737 (Strawberry build 2, WP-E) at
// 390 px: *Ich bearbeite es selbst* in the review opens the Edit tab with the same
// context strip the desktop shows, and the section list there carries no gap badges.
// #892: one DOM — the review and the editor are tabs of the panel under the preview
// (the command bar and its sheets are gone). Stubbed backend, no provider call.
import { test, expect } from '../../support/auth-fixture';
import { stubDocuments, FLOW_ID } from '../edit-tab-stub';

test.use({
  authUser: {
    id: '00000000-0000-0000-0000-0000000000a2',
    email: 'marcus@example.org',
    role: 'user',
    has_password: true,
    oidc_linked: false,
    ui_language: 'de',
  },
});

test('#737 phone — the Edit tab says why the review sent you', async ({ page }) => {
  await stubDocuments(page);
  await page.goto(`/flow/${FLOW_ID}/cv`);
  await expect(page.getByTestId('sidebar-tab-review')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('mobile-command-bar')).toHaveCount(0);
  const body = page.getByTestId('sidebar-body');
  // ADR-099 / RULING C-1 (2): the editor is offered after a take-out that left the finding listed.
  await body.getByTestId('review-action-takeout').click();
  await expect(body.getByTestId('review-takeout-still')).toBeVisible();
  await body.getByTestId('review-answer-edit').click();
  await expect(page.getByTestId('sidebar-tab-edit')).toHaveAttribute('aria-selected', 'true');
  await expect(body.getByTestId('edit-context-finding')).toContainText('MES-Einführung');
  await expect(body.getByTestId('section-textarea')).toHaveValue(/MES-Einführung/);
  await expect(body.getByText('Verwandte Lücken')).toHaveCount(0);
});

test('#737 phone — the section list shows the edited tag, not gap counts', async ({ page }) => {
  await stubDocuments(page);
  await page.goto(`/flow/${FLOW_ID}/cv`);
  await expect(page.getByTestId('sidebar-tab-edit')).toBeVisible({ timeout: 10_000 });
  await page.getByTestId('sidebar-tab-edit').click();
  const body = page.getByTestId('sidebar-body');
  await expect(body.getByTestId('edit-section-edited-position_w1')).toBeVisible();
  await expect(body.getByTestId('edit-sections-intro')).toBeVisible();
});
