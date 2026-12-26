// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// #894 (ADR-112) — a stateful stub of the certificate routes and the walk both lanes
// share: open the list, add, take back, name in English, go back. Synthetic data; only
// the network is stubbed.

import { expect, type Page } from '@playwright/test';
import { CV_ID, FLOW_ID, json, stubDocuments } from './edit-tab-stub';

type Row = Record<string, unknown> & { certificate_id: string | null; name: string; date: string };
const inCv = (certificate_id: string | null, name: string, date: string, over: object = {}): Row => ({
  certificate_id, name, date, profile_name: null, reason: null, pinned: false, pinned_before: false,
  can_undo: false, missing_wording: null, expired: null, deleted_from_profile: false, ...over,
});
const out = (certificate_id: string, name: string, date: string, over: object = {}): Row => ({
  certificate_id, name, date, why: null, expired: null, ...over,
});

const HTML = (names: string[]) => `<html><body style="font-family:Inter,sans-serif;padding:44px;font-size:13px;color:#12233e">
<h1 style="font-size:24px;margin:0">Jana Berger</h1><p>Musterstadt · jana.berger@example.org</p>
<div data-applire-section="introduction"><h2 style="color:#039;font-size:14px;border-bottom:2px solid #039">Work experience</h2>
<p><b>Transport Project Manager, Hansa Fracht AG</b></p><ul><li>Led the move of two warehouses to one site</li></ul></div>
<h2 style="color:#039;font-size:14px;border-bottom:2px solid #039">Certifications</h2><ul>${names.map((n) => `<li>${n}</li>`).join('')}</ul></body></html>`;

export interface Wire {
  method: string;
  path: string;
  body: unknown;
}

const SHOWN = [
  inCv('c1', 'Certified Supply Chain Professional', '2023', { reason: 'asked' }),
  inCv('c2', 'Dangerous Goods Safety Adviser', '2020', { reason: 'fits', profile_name: 'Gefahrgutbeauftragte' }),
  inCv('c3', 'AdA-Schein (IHK)', '2019', { pinned: true, pinned_before: true, can_undo: true, missing_wording: 'en' }),
];
const LEFT = [
  out('c4', 'Staplerschein', '2015'), out('c5', 'Ersthelferin im Betrieb', '2021-04'),
  out('c6', 'Excel für Fortgeschrittene', '2016'), out('c7', 'Brandschutzhelferin', '2019'),
];

export async function openCertificates(page: Page, shownAtStart = SHOWN, leftAtStart = LEFT): Promise<Wire[]> {
  const wire: Wire[] = [];
  let shown = shownAtStart;
  let left = leftAtStart;
  const body = () => ({
    cv_id: CV_ID, document_language: 'en', state: 'chosen', shown: shown.length,
    total: shown.length + left.length, in_cv: shown, left_out: left,
  });
  await stubDocuments(page, 'de');
  await page.route(`**/api/cv/${CV_ID}/html*`, (r) =>
    r.fulfill({ status: 200, contentType: 'text/html', body: HTML(shown.map((c) => `${c.name}, ${c.date.slice(0, 4)}`)) }),
  );
  await page.route(`**/api/cv/${CV_ID}/certificates**`, async (r) => {
    const req = r.request();
    const [, id, name] = /certificates(?:\/([^/]+))?(\/name)?$/.exec(new URL(req.url()).pathname) ?? [];
    if (req.method() === 'GET') return json(r, body());
    const sent = req.postDataJSON() as { included?: boolean; name?: string };
    wire.push({ method: req.method(), path: new URL(req.url()).pathname, body: sent });
    if (name) {
      shown = shown.map((c) =>
        c.certificate_id === id ? { ...c, name: sent.name!, profile_name: c.name, missing_wording: null } : c,
      );
    } else if (sent.included) {
      const row = left.find((c) => c.certificate_id === id)!;
      left = left.filter((c) => c !== row);
      shown = [...shown, inCv(row.certificate_id, row.name, row.date, { pinned: true, can_undo: true, missing_wording: 'en' })];
    } else {
      const row = shown.find((c) => c.certificate_id === id)!;
      shown = shown.filter((c) => c !== row);
      left = [out(row.certificate_id, row.name, row.date), ...left];
    }
    return json(r, body());
  });
  await page.goto(`/flow/${FLOW_ID}/cv`);
  await page.getByTestId('certificates-open').click({ timeout: 30_000 });
  await expect(page.getByTestId('certificates-panel')).toBeVisible();
  return wire;
}

export async function walkCertificates(page: Page, shot?: (name: string) => Promise<void>): Promise<void> {
  const wire = await openCertificates(page);
  const panel = page.getByTestId('certificates-panel');
  await expect(panel.getByRole('heading', { name: 'Zertifikate' })).toBeFocused();
  await expect(panel.getByTestId('certificates-summary')).toHaveText('3 von 7 stehen im Lebenslauf, ausgewählt für diese Stelle.');
  const rows = panel.getByTestId('certificate-in-cv');
  await expect(rows.nth(0)).toContainText('In der Anzeige verlangt');
  await expect(rows.nth(1)).toContainText('Im Profil: Gefahrgutbeauftragte');
  await expect(rows.nth(2)).toContainText('Von dir festgelegt, bleibt in dieser Bewerbung immer drin. Die englische Bezeichnung fehlt.');
  await expect(rows.nth(2)).toContainText('Gilt auch für spätere Fassungen dieser Bewerbung.');
  await expect(panel.getByTestId('certificate-left-out')).toHaveCount(4);
  await shot?.('1-list');

  // Add: printed in the preview at once, the row carries its way back.
  await panel.getByRole('button', { name: 'Staplerschein aufnehmen' }).click();
  await expect(panel.getByTestId('certificates-summary')).toContainText('4 von 7');
  await expect(page.frameLocator('[data-testid="cv-iframe"]').getByText('Staplerschein, 2015')).toBeAttached();
  await shot?.('2-added');
  await panel.getByRole('button', { name: 'Staplerschein: Rückgängig machen' }).click();
  await expect(panel.getByTestId('certificates-summary')).toContainText('3 von 7');
  await expect(page.frameLocator('[data-testid="cv-iframe"]').getByText('Staplerschein, 2015')).toHaveCount(0);

  // The English name, typed by the person.
  await panel.getByRole('button', { name: 'Englische Bezeichnung eintragen' }).click();
  await expect(panel.getByTestId('certificate-name-save')).toBeDisabled();
  await panel.getByLabel('Offizielle englische Bezeichnung').fill('Trainer Aptitude Certificate (IHK)');
  await shot?.('3-name');
  await page.keyboard.press('Enter');
  await expect(rows.nth(2)).toContainText('Trainer Aptitude Certificate (IHK)');
  await expect(rows.nth(2)).toContainText('Im Profil: AdA-Schein (IHK)');
  await expect(panel.getByText('Die englische Bezeichnung fehlt.')).toHaveCount(0);

  const at = `/api/cv/${CV_ID}/certificates`;
  expect(wire).toEqual([
    { method: 'POST', path: `${at}/c4`, body: { included: true } },
    { method: 'POST', path: `${at}/c4`, body: { included: false } },
    { method: 'PUT', path: `${at}/c3/name`, body: { name: 'Trainer Aptitude Certificate (IHK)' } },
  ]);
  // Every target a finger has to hit is at least 44 px high.
  for (const b of await panel.getByRole('button').all()) {
    expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  }
}

/** An expired one, one deleted from the profile, and one typed over in the editor. */
export async function readStates(page: Page, shot?: (name: string) => Promise<void>): Promise<void> {
  await openCertificates(page, [
    inCv('s1', 'Staplerschein', '2012', { reason: 'asked', expired: '2019-06' }),
    inCv('s2', 'Imkerschein', '2021', { deleted_from_profile: true }),
    inCv(null, 'Kranschein', '2015'),
  ], [out('s3', 'Gefahrgutbeauftragte', '2020', { why: 'by_you' }), out('s4', 'Ersthelferin im Betrieb', '2016', { expired: '2018' })]);
  const panel = page.getByTestId('certificates-panel');
  const rows = panel.getByTestId('certificate-in-cv');
  await expect(rows.nth(0)).toHaveText('StaplerscheinIn der Anzeige verlangt · Laut Profil abgelaufen: Juni 2019');
  await expect(rows.nth(1)).toHaveText('ImkerscheinSteht nicht mehr in deinem Profil');
  await expect(rows.nth(2)).toHaveText('Kranschein');
  const left = panel.getByTestId('certificate-left-out');
  await expect(left.nth(0)).toContainText('2020 · von dir weggelassen');
  await expect(left.nth(1)).toContainText('2016 · Laut Profil abgelaufen: 2018');
  await shot?.('4-states');
}
