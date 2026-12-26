// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { ADMIN_USER, expect, test } from '../../support/auth-fixture';
import { openCertificates, readStates, walkCertificates } from '../cv-certificates-fixtures';

/** #894 (ADR-112) at 390 px: the list takes the screen, "Fertig" leads back. */
test.use({ authUser: { ...ADMIN_USER, ui_language: 'de' } });

const SHOTS = process.env.CERT_SHOTS;

test.describe('certificates of a CV (phone)', () => {
  test('add, take back and name', async ({ page }) => {
    await walkCertificates(page, SHOTS ? async (n) => void (await page.screenshot({ path: `${SHOTS}/phone-${n}.png` })) : undefined);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(wide).toBeLessThanOrEqual(0);
  });

  test('the list has the screen to itself; Fertig brings the document back', async ({ page }) => {
    await openCertificates(page);
    await expect(page.getByTestId('cv-iframe')).toBeHidden();
    await expect(page.getByTestId('sidebar-tab-review')).toBeHidden();
    await expect(page.getByTestId('document-download-btn')).toBeHidden();
    await page.getByTestId('certificates-done').click();
    await expect(page.getByTestId('certificates-panel')).toHaveCount(0);
    await expect(page.getByTestId('cv-iframe')).toBeVisible();
    await expect(page.getByTestId('document-download-btn')).toBeVisible();
  });

  test('says what expired, what left the profile, and gives a typed name no reason', async ({ page }) => {
    await readStates(page, SHOTS ? async (n) => void (await page.screenshot({ path: `${SHOTS}/phone-${n}.png` })) : undefined);
  });
});
