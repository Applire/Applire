// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// This file is part of Applire.
//
// Applire is free software: you can redistribute it and/or modify
// it under the terms of the GNU Affero General Public License as published
// by the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// Applire is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
// GNU Affero General Public License for more details.
//
// You should have received a copy of the GNU Affero General Public License
// along with Applire. If not, see <https://www.gnu.org/licenses/>.

// tests/oq/mobile/cover-letter-review.spec.ts — D-4 (ADR-090 delivery run):
// at 390 px the letter's review must be reachable. #892: ONE DOM at every width — the
// panel's tabs stand below the preview, the review is the tab open on arrival, and the
// place of the step on screen is marked in the preview as soon as the step shows (the
// command bar, its sheet and the phone "locate view" are gone).
import { test, expect } from '@playwright/test';
import { FLOW_ID, stubLetter } from '../review-letter-stub';

test.describe('D-4 — the letter review at 390x844', () => {
  test('the review tab shows the live review, and the step marks its place in the letter', async ({ page }) => {
    await stubLetter(page);
    await page.goto(`/flow/${FLOW_ID}/cover-letter`);
    await expect(page.getByTestId('sidebar-tab-review')).toBeVisible();
    await expect(page.getByTestId('mobile-command-bar')).toHaveCount(0);
    // ADR-099 cl. 3 + RULING C-1 (3): two findings plus the letter's counted
    // signature card (this letter has no signature) — one number.
    const badge = page.getByTestId('sidebar-tab-review').getByTestId('tab-badge-review');
    await expect(badge).toHaveText('3');
    // TF-9: no point to decide on this letter, so the badge names the rows to look at.
    await expect(badge).toHaveAttribute('data-kind', 'look');
    const body = page.getByTestId('sidebar-body');
    const card = body.getByTestId('review-card');
    await expect(card).toBeVisible();
    await expect(body.getByTestId('review-verdict')).toHaveAttribute('data-count', '3');
    await expect(card).toHaveAttribute('data-finding-key', 'ats:european e commerce');
    // The counted signature card is mounted but hidden until its step shows.
    await expect(body.getByTestId('review-extra-signature')).toBeHidden();

    // No "Show me where" to tap: the mark is there when the step shows.
    await expect(card.getByTestId('review-action-locate')).toHaveCount(0);
    const marks = page.frameLocator('[data-testid="cover-letter-iframe"]').locator('mark[data-applire-hit]');
    await expect(marks).toHaveCount(1);
    await expect(page.frameLocator('[data-testid="cover-letter-iframe"]').locator('mark[data-applire-current]')).toHaveCount(1);

    // Stepping on to the signature card shows it, and the finding's mark goes with its step.
    await body.getByTestId('review-step-next').click();
    await body.getByTestId('review-step-next').click();
    await expect(body.getByTestId('review-extra-signature')).toBeVisible();
    await body.getByTestId('review-step-prev').click();
    await body.getByTestId('review-step-prev').click();
    await expect(body.getByTestId('review-card')).toHaveAttribute('data-finding-key', 'ats:european e commerce');
    await expect(marks).toHaveCount(1);
  });
});
