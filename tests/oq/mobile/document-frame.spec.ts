// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// tests/oq/mobile/document-frame.spec.ts — #892 (ADR-081 amended 2026-12-25): the ONE
// document frame at 390x844. The phone has no second DOM: the same document tabs, the
// same preview with its edit buttons, the same panel tabs below it. Stubs only
// (`page.route`, no provider call). The desktop lane is tests/oq/document-frame.spec.ts.
import type { Page } from '@playwright/test';
import { test, expect } from '../../support/auth-fixture';
import { APP_ID, CV_ID, FLOW_ID, JOB_ID, SETTINGS, ATS, json, stubDocuments } from '../edit-tab-stub';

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

const CV = `/flow/${FLOW_ID}/cv`;
const LETTER = `/flow/${FLOW_ID}/cover-letter`;
const W1 = 'Produktionsleiter, Weberit Kunststofftechnik GmbH';
const panel = (page: Page) => page.getByTestId('sidebar-body');

async function noOverflow(page: Page) {
  const o = await page.evaluate(() => ({ sw: Math.max(document.body.scrollWidth, document.documentElement.scrollWidth), iw: window.innerWidth }));
  expect(o.sw).toBeLessThanOrEqual(o.iw);
}

async function openCv(page: Page) {
  await stubDocuments(page, 'de');
  await page.goto(CV);
  await expect(page.getByTestId('edit-section-position_w1')).toBeVisible({ timeout: 30_000 });
}

test.describe('#892 phone — one DOM, the same frame', () => {
  test('no command bar, no sheet: the document tabs, the preview, the panel tabs and the footer', async ({ page }) => {
    await openCv(page);
    await expect(page.getByTestId('mobile-command-bar')).toHaveCount(0);
    await expect(page.getByTestId('command-sheet')).toHaveCount(0);
    await expect(page.getByTestId('mobile-document-switch')).toHaveCount(0);
    const frame = page.locator('#document-frame');
    await expect(frame.getByTestId('document-nav-cv')).toBeVisible();
    await expect(frame.getByTestId('document-nav-cover-letter')).toBeVisible();
    await expect(frame.getByTestId('cv-iframe')).toBeVisible();
    for (const id of ['review', 'edit', 'actions']) await expect(frame.getByTestId(`sidebar-tab-${id}`)).toBeVisible();
    await expect(frame.getByTestId('document-download-btn')).toBeVisible();
    await expect(page.getByTestId('refinement-sidebar')).toHaveCount(1);
    await noOverflow(page);
    await page.screenshot({ path: test.info().outputPath('document-frame-phone-cv.png') });
  });

  test('tap: the button of a section opens it in the Edit tab', async ({ page }) => {
    await openCv(page);
    await page.getByTestId('edit-section-position_w1').tap();
    await expect(page.getByTestId('sidebar-tab-edit')).toHaveAttribute('aria-selected', 'true');
    await expect(panel(page).getByTestId('edit-section-title')).toHaveText(W1);
    await expect(panel(page).getByTestId('section-textarea')).toHaveValue(/38 Mitarbeitende/);
    await expect(page.getByTestId('edit-section-position_w1')).toHaveAttribute('data-active', 'true');
    await expect(panel(page).getByTestId('section-cancel')).toBeEnabled();
    await noOverflow(page);
    await page.screenshot({ path: test.info().outputPath('document-frame-phone-edit.png') });
  });

  test("a position's bullets are labelled by their number on the phone too", async ({ page }) => {
    const POS = 'position::5f0c2d9e-3b1a-4c7e-9a52-6d8e1f4b7a30';
    await stubDocuments(page, 'de');
    await page.route(`**/api/cv/${CV_ID}/sections`, (r) =>
      json(r, {
        sections: [
          {
            section_id: POS,
            label: 'Produktionsleiter — Weberit Kunststofftechnik GmbH',
            content: '- Führte 38 Mitarbeitende\n- Steigerte die Termintreue',
            has_override: false,
            gaps: [],
          },
        ],
        general_gaps: [],
      }),
    );
    await page.route(`**/api/cv/${CV_ID}/html*`, (r) =>
      r.fulfill({
        status: 200,
        contentType: 'text/html',
        body: `<html><body><div data-applire-section="${POS}" data-applire-place="Berufserfahrung · Weberit Kunststofftechnik GmbH"><h3>Produktionsleiter</h3><ul><li>Führte 38 Mitarbeitende</li></ul></div></body></html>`,
      }),
    );
    await page.goto(CV);
    await page.getByTestId(`edit-section-${POS}`).tap();
    await expect(panel(page).getByTestId('edit-section-title')).toHaveText(W1);
    await expect(panel(page).getByRole('textbox', { name: 'Stichpunkt 1', exact: true })).toHaveValue('Führte 38 Mitarbeitende');
    await expect(panel(page).getByText('Stichpunkt hinzufügen')).toBeVisible();
    await expect(panel(page).getByTestId('section-cancel')).toBeEnabled();
  });

  test('the letter body opens by tap from the letter preview', async ({ page }) => {
    await stubDocuments(page, 'de');
    await page.goto(LETTER);
    await expect(page.getByTestId('edit-section-body')).toBeVisible({ timeout: 30_000 });
    await page.getByTestId('edit-section-body').tap();
    await expect(page.getByTestId('sidebar-tab-edit')).toHaveAttribute('aria-selected', 'true');
    await expect(panel(page).getByTestId('cl-body-textarea')).toBeVisible();
  });

  test('a document tab by tap keeps the panel tab chosen', async ({ page }) => {
    await openCv(page);
    await page.getByTestId('sidebar-tab-actions').tap();
    await page.getByTestId('document-nav-cover-letter').tap();
    await expect(page).toHaveURL(new RegExp(`${LETTER}$`));
    await expect(page.getByTestId('document-nav-cover-letter')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('cover-letter-iframe')).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId('sidebar-tab-actions')).toHaveAttribute('aria-selected', 'true');
  });

  test('a letter that does not exist yet stands inside the frame: tabs stay, no footer, the button is reachable', async ({ page }) => {
    await stubDocuments(page, 'de');
    await page.route(`**/api/flow/${FLOW_ID}/state`, (r) =>
      json(r, {
        flow_id: FLOW_ID,
        current_step: 'complete',
        available_actions: {},
        job_id: JOB_ID,
        application_id: null,
        job_summary: { role_title: 'Leiter Operations' },
        cv_summary: null,
        cover_letter_summary: null,
      }),
    );
    await page.goto(LETTER);
    const frame = page.locator('#document-frame');
    const notFound = frame.getByTestId('cl-not-found');
    await expect(notFound).toBeVisible({ timeout: 30_000 });
    await expect(frame.getByTestId('document-nav-cv')).toBeVisible();
    await expect(frame.getByTestId('document-nav-cover-letter')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('sidebar-pinned-footer')).toHaveCount(0);
    await expect(page.getByTestId('document-download-btn')).toHaveCount(0);
    await expect(notFound.getByTestId('cl-not-found-generate')).toBeInViewport();
    await noOverflow(page);
    await page.screenshot({ path: test.info().outputPath('document-frame-phone-no-letter.png') });
    await notFound.getByTestId('cl-not-found-generate').tap();
    await expect(page.getByTestId('cover-letter-modal')).toBeVisible();
  });
});

test.describe('#892 phone — an unsaved edit is asked about', () => {
  async function startDraft(page: Page) {
    await openCv(page);
    await page.getByTestId('edit-section-position_w1').tap();
    const bullet = panel(page).getByTestId('section-textarea');
    await bullet.fill('Entwurf, der nicht verloren gehen darf');
    return bullet;
  }

  test("another section's button, a panel tab and the other document each ask; stay keeps the text", async ({ page }) => {
    const bullet = await startDraft(page);
    const dialog = page.getByTestId('edit-unsaved-dialog');

    await page.getByTestId('edit-section-position_w2').tap();
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText(W1);
    await expect(dialog.getByTestId('edit-unsaved-discard')).toBeInViewport();
    await page.screenshot({ path: test.info().outputPath('document-frame-phone-unsaved.png') });
    await page.getByTestId('edit-unsaved-stay').tap();
    await expect(dialog).toHaveCount(0);
    await expect(bullet).toHaveValue('Entwurf, der nicht verloren gehen darf');

    await page.getByTestId('sidebar-tab-review').tap();
    await expect(dialog).toBeVisible();
    await page.getByTestId('edit-unsaved-stay').tap();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByTestId('sidebar-tab-edit')).toHaveAttribute('aria-selected', 'true');

    await page.getByTestId('document-nav-cover-letter').tap();
    await expect(dialog).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${CV}$`));
    await page.getByTestId('edit-unsaved-stay').tap();
    await expect(dialog).toHaveCount(0);
    await expect(bullet).toHaveValue('Entwurf, der nicht verloren gehen darf');
  });
});

// ── a review whose points name words in a long document ───────────────────────────────────

const POINT_1 = 'Die Zahl 38 Mitarbeitende steht so nicht im Profil.';
const POINT_2 = 'Der Begriff Reklamationsquote steht so nicht im Profil.';

const TALL_CV = `<html><head><style>.page{padding:20px} .gap{height:2400px}</style></head><body><div class="page">
<h1>Marcus Beispiel</h1>
<div data-applire-section="position_w1" data-applire-place="Berufserfahrung · Weberit Kunststofftechnik GmbH"><h3>Produktionsleiter</h3>
<ul><li>Führte 38 Mitarbeitende über drei Schichtleiter</li></ul></div>
<div class="gap"></div>
<div data-applire-section="position_w2" data-applire-place="Berufserfahrung · Rasselstein Umformtechnik GmbH"><h3>Schichtleiter</h3>
<ul><li>Senkte im zweiten Jahr mit der Qualitätssicherung die Reklamationsquote um die Hälfte</li></ul></div>
</div></body></html>`;

const HELD_ATS = {
  checks: [
    {
      id: 'terminal-review',
      status: 'fail',
      details_key: 'terminal-review-open',
      details_params: { count: 2 },
      delivery_class: 'A',
      resolver: 'decide_open',
      open_points_hash: 'a'.repeat(16),
      notes: [
        { kind: 'finding', text: 'f0', plain: POINT_1, point: true, anchor: '38 Mitarbeitende' },
        { kind: 'finding', text: 'f1', plain: POINT_2, point: true, anchor: 'Reklamationsquote' },
      ],
    },
  ],
  keywords: { ...ATS.keywords, present_unsupported: [], present_unsupported_matches: {}, missing: [], missing_claimable: [], missing_honest_gap: [] },
};

async function openHeldCv(page: Page) {
  await stubDocuments(page, 'de');
  await page.route('**/api/settings', (r) => json(r, { ...SETTINGS, ui_language: 'de', hide_predownload_notice: false }));
  await page.route(`**/api/cv/${CV_ID}/html*`, (r) => r.fulfill({ status: 200, contentType: 'text/html', body: TALL_CV }));
  await page.route(`**/api/cv/${CV_ID}/ats-report`, (r) =>
    json(r, { document_id: CV_ID, status: 'ready', report: HELD_ATS, review_state: {} }),
  );
  await page.goto(CV);
  await expect(page.getByTestId('review-verdict')).toHaveText('Punkt 1 von 2', { timeout: 30_000 });
}

test.describe('#892 phone — a step marks its place and the preview shows it', () => {
  test('point 2 is marked in the iframe and scrolled into the visible part of the scroller', async ({ page }) => {
    await openHeldCv(page);
    const iframe = page.frameLocator('iframe[data-testid="cv-iframe"]');
    const scroller = page.getByTestId('document-preview-scroller');
    const current = iframe.locator('mark[data-applire-current]');
    await expect(current).toHaveText('38 Mitarbeitende');

    await page.getByTestId('review-step-next').tap();
    await expect(page.getByTestId('review-verdict')).toHaveText('Punkt 2 von 2');
    await expect(page.getByTestId('review-step')).toContainText(POINT_2);
    await expect(current).toHaveText('Reklamationsquote');
    await expect(iframe.locator('mark[data-applire-current]')).toHaveCount(1);
    await expect
      .poll(async () => scroller.evaluate((el) => el.scrollTop), { message: 'the preview scrolled to point 2' })
      .toBeGreaterThan(300);
    await expect
      .poll(async () => {
        const m = await current.boundingBox();
        const s = await scroller.boundingBox();
        if (!m || !s) return false;
        // Whole, also sideways: the strip with the edit buttons takes the last 40 px.
        const inside = m.x >= s.x - 1 && m.x + m.width <= s.x + s.width - 40;
        return inside && m.y >= s.y - 1 && m.y + m.height <= s.y + s.height + 1;
      })
      .toBe(true);
    await noOverflow(page);
    await page.screenshot({ path: test.info().outputPath('document-frame-phone-point-2.png') });
  });

  test('the count stands once in the footer; the notice at the click lists every point', async ({ page }) => {
    await openHeldCv(page);
    const line = page.getByTestId('document-download-points');
    await expect(line).toHaveCount(1);
    await expect(line).toHaveAttribute('data-count', '2');
    await expect(line).not.toContainText(POINT_1);
    await page.getByTestId('document-download-btn').tap();
    const items = page.getByTestId('predownload-points-list').locator('li');
    await expect(items).toHaveCount(2);
    await expect(items.nth(0)).toContainText(POINT_1);
    await expect(items.nth(1)).toContainText(POINT_2);
    await expect(page.getByTestId('document-download-points')).toHaveCount(1);
  });
});

test.describe('#892 phone — the preview frame stays sandboxed', () => {
  test('both iframes carry exactly sandbox="allow-same-origin"', async ({ page }) => {
    await openCv(page);
    await expect(page.getByTestId('cv-iframe')).toHaveAttribute('sandbox', 'allow-same-origin');
    await page.getByTestId('document-nav-cover-letter').tap();
    await expect(page.getByTestId('cover-letter-iframe')).toBeVisible({ timeout: 30_000 });
    await expect(page.getByTestId('cover-letter-iframe')).toHaveAttribute('sandbox', 'allow-same-origin');
  });
});

// ── Sorbet release 2, F-4 and F-13 (adversarial pass) ────────────────────────────────────

const DRAFT = 'Entwurf, der noch nicht in der Datei steht';

/** The held CV with its file routes; `saves` decides what the section save answers. */
async function openForDownload(page: Page, saves: { ok: boolean }) {
  const files: string[] = [];
  const patched: string[] = [];
  await openHeldCv(page);
  // Already applied: no "Bewerbung abgeschickt?" between the two downloads.
  await page.route(`**/api/applications/${APP_ID}`, (r) =>
    json(r, { id: APP_ID, user_status: 'applied', applied_at: '2026-12-01', submitted_cv_id: null }),
  );
  for (const ext of ['pdf', 'docx']) {
    await page.route(`**/api/cv/${CV_ID}/${ext}`, (r) => {
      files.push(ext);
      return r.fulfill({ status: 200, headers: { 'Content-Disposition': `attachment; filename="cv.${ext}"` }, contentType: 'application/octet-stream', body: 'x' });
    });
  }
  await page.route(`**/api/cv/${CV_ID}/sections/*`, (r) => {
    if (r.request().method() !== 'PATCH') return r.fallback();
    if (!saves.ok) return json(r, { detail: 'x' }, 500);
    patched.push((JSON.parse(r.request().postData() ?? '{}') as { content: string }).content);
    return r.fallback();
  });
  return { files, patched };
}

test.describe('F-4 phone — a download asks about an unsaved edit', () => {
  test('back, without the change, a failed save, save and download; PDF and Word', async ({ page }) => {
    const saves = { ok: true };
    const { files, patched } = await openForDownload(page, saves);
    await page.getByTestId('edit-section-position_w1').tap();
    const field = panel(page).getByTestId('section-textarea');
    await field.fill(DRAFT);
    const dialog = page.getByTestId('edit-unsaved-dialog');
    const notice = page.getByTestId('predownload-notice');

    // Back: nothing happens.
    await page.getByTestId('document-download-btn').tap();
    await expect(dialog).toContainText(W1);
    await expect(dialog).toContainText('Ohne Speichern steht in der Datei noch der alte Text.');
    for (const id of ['save', 'discard', 'stay']) await expect(page.getByTestId(`edit-unsaved-${id}`)).toBeInViewport({ ratio: 1 });
    await expect(notice).toHaveCount(0);
    await page.screenshot({ path: test.info().outputPath('download-unsaved-phone.png') });
    await page.getByTestId('edit-unsaved-stay').tap();
    await expect(dialog).toHaveCount(0);
    await expect(field).toHaveValue(DRAFT);

    // Without the change (Word): the notice with the points, then the file; the text stays.
    await page.getByTestId('document-download-docx-btn').tap();
    await page.getByTestId('edit-unsaved-discard').tap();
    await expect(notice).toContainText(POINT_1);
    expect(files).toEqual([]);
    await page.getByTestId('predownload-download').tap();
    await expect.poll(() => files).toEqual(['docx']);
    await expect(field).toHaveValue(DRAFT);
    expect(patched).toEqual([]);

    // A save that fails: said, and no file.
    saves.ok = false;
    await page.getByTestId('document-download-btn').tap();
    await page.getByTestId('edit-unsaved-save').tap();
    await expect(dialog).toContainText('Speichern fehlgeschlagen');
    await expect(notice).toHaveCount(0);
    expect(files).toEqual(['docx']);

    // Save and download: saved first, then the notice, then the file.
    saves.ok = true;
    await page.getByTestId('edit-unsaved-save').tap();
    await expect(notice).toBeVisible();
    await expect(dialog).toHaveCount(0);
    expect(patched).toEqual([DRAFT]);
    await page.getByTestId('predownload-download').tap();
    await expect.poll(() => files).toEqual(['docx', 'pdf']);
  });
});

test.describe('F-13 phone — a tap moves nothing', () => {
  test('the heading has the focus (no on-screen keyboard), closing gives it to the edit button', async ({ page }) => {
    await openCv(page);
    const button = page.getByTestId('edit-section-position_w1');
    const at = () =>
      page.evaluate(() => ({
        win: window.scrollY,
        page: document.querySelector('[data-testid="document-preview-scroller"]')!.scrollTop,
        panel: document.querySelector('[data-testid="sidebar-body"]')!.scrollTop,
      }));
    await button.tap();
    const title = panel(page).getByTestId('edit-section-title');
    await expect(title).toBeFocused();
    await expect(panel(page).getByTestId('section-textarea')).not.toBeFocused();
    expect(await title.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe('none');
    // The page brings the open section into view (#892); nothing else moves.
    const opened = await at();
    expect(opened).toMatchObject({ win: 0, panel: 0 });
    await panel(page).getByTestId('back-to-browse').tap();
    await expect(title).toHaveCount(0);
    await expect(button).toBeFocused();
    expect(await button.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe('none');
    expect(await at()).toEqual(opened);
    await noOverflow(page);
  });

  test('a hardware keyboard: Enter goes into the text field, closing back to the button', async ({ page }) => {
    await openCv(page);
    const button = page.getByTestId('edit-section-position_w2');
    await button.focus();
    await page.keyboard.press('Enter');
    await expect(panel(page).getByTestId('section-textarea')).toBeFocused();
    await panel(page).getByTestId('section-cancel').focus();
    await page.keyboard.press('Enter');
    await expect(button).toBeFocused();
  });
});

test.describe('F-13b phone — the question holds the keyboard focus', () => {
  test('Enter on download: focus in the question, Tab stays inside, Escape goes back and downloads nothing', async ({ page }) => {
    const { files, patched } = await openForDownload(page, { ok: true });
    await page.getByTestId('edit-section-position_w1').tap();
    const field = panel(page).getByTestId('section-textarea');
    await field.fill(DRAFT);
    const dialog = page.getByTestId('edit-unsaved-dialog');
    const download = page.getByTestId('document-download-btn');
    await download.focus();
    await page.keyboard.press('Enter');
    await expect(dialog).toBeFocused();
    await page.keyboard.press('Enter'); // answers nothing
    await expect(dialog).toBeVisible();
    for (const id of ['save', 'discard', 'stay', 'save']) {
      await page.keyboard.press('Tab');
      await expect(page.getByTestId(`edit-unsaved-${id}`)).toBeFocused();
    }
    await page.keyboard.press('Shift+Tab');
    await expect(page.getByTestId('edit-unsaved-stay')).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);
    await expect(download).toBeFocused();
    await expect(field).toHaveValue(DRAFT);
    await expect(page.getByTestId('predownload-notice')).toHaveCount(0);
    expect([files, patched]).toEqual([[], []]);

    // Another section by keyboard: discarding ends in its field, not on the button.
    await page.getByTestId('edit-section-position_w2').focus();
    await page.keyboard.press('Enter');
    await expect(dialog).toBeFocused();
    await page.keyboard.press('Tab');
    await page.keyboard.press('Tab');
    await page.keyboard.press('Enter');
    await expect(field).toHaveValue(/14 Mitarbeitenden/);
    await expect(field).toBeFocused();
  });

  test('by touch: no ring and nothing moves', async ({ page }) => {
    await openForDownload(page, { ok: true });
    await page.getByTestId('edit-section-position_w1').tap();
    await panel(page).getByTestId('section-textarea').fill(DRAFT);
    const at = () => page.evaluate(() => [window.scrollY, ...['document-preview-scroller', 'sidebar-body'].map((id) => document.querySelector(`[data-testid="${id}"]`)!.scrollTop)]);
    const ring = (id: string) => page.getByTestId(id).evaluate((el) => getComputedStyle(el).outlineStyle);
    const before = await at();
    await page.getByTestId('document-download-btn').tap();
    await expect(page.getByTestId('edit-unsaved-dialog')).toBeFocused();
    expect(await ring('edit-unsaved-dialog')).toBe('none');
    expect(await at()).toEqual(before);
    await page.getByTestId('edit-unsaved-stay').tap();
    await expect(page.getByTestId('document-download-btn')).toBeFocused();
    expect(await ring('document-download-btn')).toBe('none');
    expect(await at()).toEqual(before);
  });
});
