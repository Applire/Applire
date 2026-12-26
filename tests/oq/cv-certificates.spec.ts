// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { ADMIN_USER, expect, test } from '../support/auth-fixture';
import { openCertificates, readStates, walkCertificates } from './cv-certificates-fixtures';

/** #894 (ADR-112) in a real browser, desktop lane, German on the approved wording. */
test.use({ authUser: { ...ADMIN_USER, ui_language: 'de' } });

const SHOTS = process.env.CERT_SHOTS;

test.describe('certificates of a CV (desktop)', () => {
  test('add, take back and name; the preview follows', async ({ page }) => {
    await walkCertificates(page, SHOTS ? async (n) => void (await page.screenshot({ path: `${SHOTS}/desktop-${n}.png` })) : undefined);
  });

  test('the exports stay, the link leads back to the points, a panel tab leaves the list', async ({ page }) => {
    await openCertificates(page);
    await expect(page.getByTestId('document-download-btn')).toBeVisible();
    await expect(page.getByTestId('certificates-done')).toBeHidden();
    await page.getByTestId('certificates-back').click();
    await expect(page.getByTestId('certificates-line')).toBeVisible();
    await page.getByTestId('certificates-open').click();
    await page.getByTestId('sidebar-tab-actions').click();
    await page.getByTestId('sidebar-tab-review').click();
    await expect(page.getByTestId('certificates-panel')).toHaveCount(0);
  });

  test('says what expired, what left the profile, and gives a typed name no reason', async ({ page }) => {
    await readStates(page, SHOTS ? async (n) => void (await page.screenshot({ path: `${SHOTS}/desktop-${n}.png` })) : undefined);
  });
});
