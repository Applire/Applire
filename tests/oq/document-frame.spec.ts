// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// tests/oq/document-frame.spec.ts — #892 (ADR-081 amended 2026-12-25): the ONE document
// frame of the CV and the letter, desktop lane. Driven in a real browser against stubs
// (`page.route`, no provider call). The phone lane is tests/oq/mobile/document-frame.spec.ts.
//
//  * A section opens from the preview: by mouse, by keyboard alone, and the letter's body.
//  * The document tabs are a tablist: ArrowRight + Enter goes to the letter, the frame and
//    the chosen panel tab are kept.
//  * A letter that does not exist yet stands inside the frame (tabs stay, no footer).
//  * An unsaved edit holds back another section's button, a panel tab and the other document.
//  * A step marks its place in the preview and brings it into the visible part of the scroller.
//  * The download line carries the count once; the notice at the click lists every point.
//  * The preview iframe stays `sandbox="allow-same-origin"`.
import type { Locator, Page } from '@playwright/test';
import { test, expect } from '../support/auth-fixture';
import { APP_ID, CV_ID, FLOW_ID, JOB_ID, SETTINGS, ATS, json, stubDocuments } from './edit-tab-stub';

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

/** The CV page with its preview laid out: the edit buttons stand in the parent's layer. */
async function openCv(page: Page) {
  await stubDocuments(page, 'de');
  await page.goto(CV);
  await expect(page.getByTestId('edit-section-position_w1')).toBeVisible({ timeout: 30_000 });
}

/** Tab (and Shift+Tab never) until `target` has the focus; the order of the tab stops is the page's. */
async function tabTo(page: Page, target: Locator, max = 40): Promise<number> {
  for (let i = 1; i <= max; i++) {
    await page.keyboard.press('Tab');
    if (await target.evaluate((el) => el === el.ownerDocument.activeElement)) return i;
  }
  throw new Error(`no tab stop on the target within ${max} presses`);
}

test.describe('#892 — a section opens from the preview', () => {
  test('mouse: the button of a section opens it in the Edit tab and keeps its frame', async ({ page }) => {
    await openCv(page);
    // Every marked section has its button; the header and the languages have none.
    for (const id of ['introduction', 'position_w1', 'position_w2', 'skills']) {
      await expect(page.getByTestId(`edit-section-${id}`)).toBeVisible();
    }
    await expect(page.getByTestId('edit-section-position_w1')).toHaveAttribute('data-active', 'false');
    await page.getByTestId('edit-section-position_w1').click();
    await expect(page.getByTestId('sidebar-tab-edit')).toHaveAttribute('aria-selected', 'true');
    await expect(panel(page).getByTestId('edit-section-title')).toHaveText(W1);
    await expect(panel(page).getByTestId('section-textarea')).toHaveValue(/38 Mitarbeitende/);
    await expect(page.getByTestId('edit-section-position_w1')).toHaveAttribute('data-active', 'true');
    // The always-enabled cancel of #892, before the first keystroke.
    await expect(panel(page).getByTestId('section-cancel')).toBeEnabled();
    await expect(panel(page).getByTestId('section-cancel')).toHaveText('Abbrechen');
  });

  test("a position's bullets are labelled by their number; the heading is \"Titel, Firma\"", async ({ page }) => {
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
    await page.getByTestId(`edit-section-${POS}`).click();
    await expect(panel(page).getByTestId('edit-section-title')).toHaveText(W1);
    await expect(panel(page).getByText('Stichpunkt 1', { exact: true })).toBeVisible();
    await expect(panel(page).getByText('Stichpunkt 2', { exact: true })).toBeVisible();
    await expect(panel(page).getByText('Stichpunkt hinzufügen')).toBeVisible();
    // The bullet's field is named by its label.
    await expect(panel(page).getByRole('textbox', { name: 'Stichpunkt 1', exact: true })).toHaveValue('Führte 38 Mitarbeitende');
    await expect(panel(page).getByTestId('section-cancel')).toBeEnabled();
  });

  test('keyboard alone: Tab to the button, Enter opens the section', async ({ page }) => {
    await openCv(page);
    const button = page.getByTestId('edit-section-position_w2');
    // Start at the document tabs and walk the page's own tab order; no pointer is used.
    await page.getByTestId('document-nav-cv').focus();
    const presses = await tabTo(page, button);
    expect(presses).toBeGreaterThan(0);
    await expect(button).toBeFocused();
    // The button names its place for assistive tech.
    await expect(button).toHaveAccessibleName(/Rasselstein Umformtechnik GmbH/);
    await page.keyboard.press('Enter');
    await expect(page.getByTestId('sidebar-tab-edit')).toHaveAttribute('aria-selected', 'true');
    await expect(panel(page).getByTestId('edit-section-title')).toHaveText('Schichtleiter, Rasselstein Umformtechnik GmbH');
    await expect(button).toHaveAttribute('data-active', 'true');
  });

  test('the letter body opens from its button in the letter preview', async ({ page }) => {
    await stubDocuments(page, 'de');
    await page.goto(LETTER);
    await expect(page.getByTestId('edit-section-body')).toBeVisible({ timeout: 30_000 });
    await page.getByTestId('edit-section-body').click();
    await expect(page.getByTestId('sidebar-tab-edit')).toHaveAttribute('aria-selected', 'true');
    await expect(panel(page).getByTestId('cl-body-textarea')).toBeVisible();
  });
});

test.describe('#892 — the document tabs', () => {
  test('ArrowRight + Enter goes to the letter; the frame and the chosen panel tab are kept', async ({ page }) => {
    await openCv(page);
    await page.getByTestId('sidebar-tab-actions').click();
    await expect(page.getByTestId('sidebar-tab-actions')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('document-nav-cv')).toHaveAttribute('aria-selected', 'true');
    await expect(page.locator('#document-frame')).toHaveAttribute('aria-labelledby', 'document-tab-cv');

    await page.getByTestId('document-nav-cv').focus();
    await page.keyboard.press('ArrowRight');
    await expect(page.getByTestId('document-nav-cover-letter')).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(new RegExp(`${LETTER}$`));

    await expect(page.getByTestId('document-nav-cover-letter')).toHaveAttribute('aria-selected', 'true');
    await expect(page.locator('#document-frame')).toHaveAttribute('aria-labelledby', 'document-tab-cover-letter');
    await expect(page.getByTestId('cover-letter-iframe')).toBeVisible({ timeout: 30_000 });
    // The panel tab chosen on the CV is the one open on the letter.
    await expect(page.getByTestId('sidebar-tab-actions')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('cl-new-version')).toBeVisible();

    // …and back: ArrowLeft + Enter.
    await page.getByTestId('document-nav-cover-letter').focus();
    await page.keyboard.press('ArrowLeft');
    await expect(page.getByTestId('document-nav-cv')).toBeFocused();
    await page.keyboard.press('Enter');
    await expect(page).toHaveURL(new RegExp(`${CV}$`));
    await expect(page.getByTestId('sidebar-tab-actions')).toHaveAttribute('aria-selected', 'true');
  });

  test('a letter that does not exist yet stands inside the frame: the tabs stay, there is no footer', async ({ page }) => {
    await stubDocuments(page, 'de');
    // Later routes win: the flow has a CV and no letter.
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
    // The create button is in the frame, and it opens the letter form.
    await expect(notFound.getByTestId('cl-not-found-generate')).toBeVisible();
    // Both document tabs stay, the letter's is the selected one; the CV is one keystroke away.
    await expect(frame.getByTestId('document-nav-cv')).toBeVisible();
    await expect(frame.getByTestId('document-nav-cover-letter')).toHaveAttribute('aria-selected', 'true');
    // No panel tabs, no exports: nothing to download yet.
    await expect(page.getByTestId('sidebar-pinned-footer')).toHaveCount(0);
    await expect(page.getByTestId('document-export-footer')).toHaveCount(0);
    await expect(page.getByTestId('document-download-btn')).toHaveCount(0);
    await expect(page.getByTestId('sidebar-tab-review')).toHaveCount(0);
    await expect(page.getByTestId('cover-letter-iframe')).toHaveCount(0);
    await notFound.getByTestId('cl-not-found-generate').click();
    await expect(page.getByTestId('cover-letter-modal')).toBeVisible();
  });
});

test.describe('#892 — an unsaved edit is asked about at every way off the section', () => {
  /** Opens the first position by its button and types a draft into its first bullet. */
  async function startDraft(page: Page) {
    await openCv(page);
    await page.getByTestId('edit-section-position_w1').click();
    const bullet = panel(page).getByTestId('section-textarea');
    await bullet.fill('Entwurf, der nicht verloren gehen darf');
    return bullet;
  }

  test("another section's edit button asks; stay keeps the text, discard opens the other section", async ({ page }) => {
    const bullet = await startDraft(page);
    await page.getByTestId('edit-section-position_w2').click();
    const dialog = page.getByTestId('edit-unsaved-dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText(W1);
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(dialog).toHaveCount(0);
    await expect(bullet).toHaveValue('Entwurf, der nicht verloren gehen darf');
    await expect(page.getByTestId('edit-section-position_w1')).toHaveAttribute('data-active', 'true');

    // The button of the section that is open asks nothing.
    await page.getByTestId('edit-section-position_w1').click();
    await expect(dialog).toHaveCount(0);

    await page.getByTestId('edit-section-position_w2').click();
    await page.getByTestId('edit-unsaved-discard').click();
    await expect(panel(page).getByTestId('edit-section-title')).toHaveText('Schichtleiter, Rasselstein Umformtechnik GmbH');
    await expect(page.getByTestId('edit-section-position_w2')).toHaveAttribute('data-active', 'true');
  });

  test('a panel tab asks; stay keeps the text', async ({ page }) => {
    const bullet = await startDraft(page);
    await page.getByTestId('sidebar-tab-review').click();
    const dialog = page.getByTestId('edit-unsaved-dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog).toContainText(W1);
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByTestId('sidebar-tab-edit')).toHaveAttribute('aria-selected', 'true');
    await expect(bullet).toHaveValue('Entwurf, der nicht verloren gehen darf');
  });

  test('the other document tab asks; stay keeps the text and the page', async ({ page }) => {
    const bullet = await startDraft(page);
    await page.getByTestId('document-nav-cover-letter').click();
    const dialog = page.getByTestId('edit-unsaved-dialog');
    await expect(dialog).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${CV}$`));
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(dialog).toHaveCount(0);
    await expect(page).toHaveURL(new RegExp(`${CV}$`));
    await expect(bullet).toHaveValue('Entwurf, der nicht verloren gehen darf');
    // By keyboard it asks just the same (Enter on the focused tab).
    await page.getByTestId('document-nav-cv').focus();
    await page.keyboard.press('ArrowRight');
    await page.keyboard.press('Enter');
    await expect(dialog).toBeVisible();
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(bullet).toHaveValue('Entwurf, der nicht verloren gehen darf');
  });
});

// ── a review whose points name words in a long document ───────────────────────────────────

const POINT_1 = 'Die Zahl 38 Mitarbeitende steht so nicht im Profil.';
const POINT_2 = 'Der Begriff Reklamationsquote steht so nicht im Profil.';

/** A CV tall enough to scroll: point 1's words stand near the top, point 2's far below. */
const TALL_CV = `<html><head><style>.page{padding:20px} .gap{height:2400px}</style></head><body><div class="page">
<h1>Marcus Beispiel</h1>
<div data-applire-section="position_w1" data-applire-place="Berufserfahrung · Weberit Kunststofftechnik GmbH"><h3>Produktionsleiter</h3>
<ul><li>Führte 38 Mitarbeitende über drei Schichtleiter</li></ul></div>
<div class="gap"></div>
<div data-applire-section="position_w2" data-applire-place="Berufserfahrung · Rasselstein Umformtechnik GmbH"><h3>Schichtleiter</h3>
<ul><li>Senkte die Reklamationsquote um die Hälfte</li></ul></div>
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

/** The CV page with two open points of the final check, and the notice at the click switched on. */
async function openHeldCv(page: Page) {
  await stubDocuments(page, 'de');
  await page.route('**/api/settings', (r) => json(r, { ...SETTINGS, ui_language: 'de', hide_predownload_notice: false }));
  await page.route(`**/api/cv/${CV_ID}/html*`, (r) =>
    r.fulfill({ status: 200, contentType: 'text/html', body: TALL_CV }),
  );
  await page.route(`**/api/cv/${CV_ID}/ats-report`, (r) =>
    json(r, { document_id: CV_ID, status: 'ready', report: HELD_ATS, review_state: {} }),
  );
  await page.goto(CV);
  await expect(page.getByTestId('review-verdict')).toHaveText('Punkt 1 von 2', { timeout: 30_000 });
}

test.describe('#892 — a step marks its place and the preview shows it', () => {
  test('point 2 is marked in the iframe and scrolled into the visible part of the scroller', async ({ page }) => {
    await openHeldCv(page);
    const iframe = page.frameLocator('iframe[data-testid="cv-iframe"]');
    const scroller = page.getByTestId('document-preview-scroller');
    const current = iframe.locator('mark[data-applire-current]');

    // Point 1 marks its own words, near the top of the document.
    await expect(current).toHaveText('38 Mitarbeitende');
    await expect(page.getByTestId('review-step')).toContainText(POINT_1);

    await page.getByTestId('review-step-next').click();
    await expect(page.getByTestId('review-verdict')).toHaveText('Punkt 2 von 2');
    await expect(page.getByTestId('review-step')).toContainText(POINT_2);
    await expect(current).toHaveText('Reklamationsquote');
    // Exactly one mark is the current one, and point 1's words are no longer marked.
    await expect(iframe.locator('mark[data-applire-current]')).toHaveCount(1);
    await expect(iframe.locator('mark[data-applire-hit]')).toHaveCount(1);

    // The mark stands 2400 px down: the scroller moved, and the mark is inside its visible box.
    await expect
      .poll(async () => scroller.evaluate((el) => el.scrollTop), { message: 'the preview scrolled to point 2' })
      .toBeGreaterThan(500);
    await expect
      .poll(async () => {
        const m = await current.boundingBox();
        const s = await scroller.boundingBox();
        if (!m || !s) return false;
        return m.y >= s.y - 1 && m.y + m.height <= s.y + s.height + 1;
      })
      .toBe(true);

    // And back to point 1: its mark returns and the preview follows.
    await page.getByTestId('review-step-prev').click();
    await expect(current).toHaveText('38 Mitarbeitende');
    await expect
      .poll(async () => {
        const m = await current.boundingBox();
        const s = await scroller.boundingBox();
        return !!m && !!s && m.y >= s.y - 1 && m.y + m.height <= s.y + s.height + 1;
      })
      .toBe(true);
  });
});

test.describe('#892 — the download line and the notice at the click', () => {
  test('the count stands once in the footer; the notice at the click lists every point', async ({ page }) => {
    await openHeldCv(page);
    const line = page.getByTestId('document-download-points');
    await expect(line).toHaveCount(1);
    await expect(line).toHaveAttribute('data-state', 'open');
    await expect(line).toHaveAttribute('data-count', '2');
    await expect(line).toContainText('2 Punkte offen');
    // One line with the count only: no point named, and its old "Punkte ansehen" button is gone.
    await expect(line).not.toContainText(POINT_1);
    await expect(line).not.toContainText(POINT_2);
    await expect(page.getByTestId('document-export-footer').getByRole('button', { name: /Punkte ansehen/ })).toHaveCount(0);
    await expect(page.getByTestId('document-download-btn')).toBeEnabled();

    await page.getByTestId('document-download-btn').click();
    const notice = page.getByTestId('predownload-notice');
    await expect(notice).toBeVisible();
    await expect(notice).toHaveAttribute('data-state', 'open-points');
    const items = page.getByTestId('predownload-points-list').locator('li');
    await expect(items).toHaveCount(2);
    await expect(items.nth(0)).toContainText(POINT_1);
    await expect(items.nth(1)).toContainText(POINT_2);
    // Still one footer line, still the count alone.
    await expect(page.getByTestId('document-download-points')).toHaveCount(1);
    await expect(page.getByTestId('document-download-points')).not.toContainText(POINT_1);
  });
});

test.describe('#892 — the preview frame stays sandboxed', () => {
  test('the CV iframe carries exactly sandbox="allow-same-origin"', async ({ page }) => {
    await openCv(page);
    const frame = page.getByTestId('cv-iframe');
    await expect(frame).toHaveAttribute('sandbox', 'allow-same-origin');
    // The page reads the document through the parent: the frame holds no script of its own.
    const scripts = await page.frameLocator('iframe[data-testid="cv-iframe"]').locator('script').count();
    expect(scripts).toBe(0);
    // The edit buttons are in the app's own layer, never inside the document.
    await expect(page.frameLocator('iframe[data-testid="cv-iframe"]').locator('button')).toHaveCount(0);
    await expect(page.getByTestId('document-edit-layer').getByTestId('edit-section-skills')).toBeVisible();
  });

  test('the letter iframe carries exactly sandbox="allow-same-origin"', async ({ page }) => {
    await stubDocuments(page, 'de');
    await page.goto(LETTER);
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

test.describe('F-4 — a download asks about an unsaved edit', () => {
  test('back, without the change, a failed save, save and download; PDF and Word', async ({ page }) => {
    const saves = { ok: true };
    const { files, patched } = await openForDownload(page, saves);
    await page.getByTestId('edit-section-position_w1').click();
    const field = panel(page).getByTestId('section-textarea');
    await field.fill(DRAFT);
    const dialog = page.getByTestId('edit-unsaved-dialog');
    const notice = page.getByTestId('predownload-notice');

    // Back: nothing happens.
    await page.getByTestId('document-download-btn').click();
    await expect(dialog).toContainText(W1);
    await expect(dialog).toContainText('Ohne Speichern steht in der Datei noch der alte Text.');
    for (const id of ['save', 'discard', 'stay']) await expect(page.getByTestId(`edit-unsaved-${id}`)).toBeInViewport({ ratio: 1 });
    await expect(notice).toHaveCount(0);
    await page.screenshot({ path: test.info().outputPath('download-unsaved.png') });
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(dialog).toHaveCount(0);
    await expect(field).toHaveValue(DRAFT);

    // Without the change (Word): the notice with the points, then the file; the text stays.
    await page.getByTestId('document-download-docx-btn').click();
    await page.getByTestId('edit-unsaved-discard').click();
    await expect(notice).toContainText(POINT_1);
    expect(files).toEqual([]);
    await page.getByTestId('predownload-download').click();
    await expect.poll(() => files).toEqual(['docx']);
    await expect(field).toHaveValue(DRAFT);
    expect(patched).toEqual([]);

    // A save that fails: said, and no file.
    saves.ok = false;
    await page.getByTestId('document-download-btn').click();
    await page.getByTestId('edit-unsaved-save').click();
    await expect(dialog).toContainText('Speichern fehlgeschlagen');
    await expect(notice).toHaveCount(0);
    expect(files).toEqual(['docx']);

    // Save and download: saved first, then the notice, then the file.
    saves.ok = true;
    await page.getByTestId('edit-unsaved-save').click();
    await expect(notice).toBeVisible();
    await expect(dialog).toHaveCount(0);
    expect(patched).toEqual([DRAFT]);
    await page.getByTestId('predownload-download').click();
    await expect.poll(() => files).toEqual(['docx', 'pdf']);
  });
});

test.describe('F-13 — the focus goes into the editor and back', () => {
  test('keyboard: Enter puts it into the first field, closing puts it on the edit button', async ({ page }) => {
    await openCv(page);
    const button = page.getByTestId('edit-section-position_w2');
    await page.getByTestId('document-nav-cv').focus();
    await tabTo(page, button);
    await page.keyboard.press('Enter');
    const field = panel(page).getByTestId('section-textarea');
    await expect(field).toBeFocused();
    await expect(field).toHaveValue(/14 Mitarbeitenden/);
    // The open section's button once more: back into the field.
    await button.focus();
    await page.keyboard.press('Enter');
    await expect(field).toBeFocused();
    await tabTo(page, panel(page).getByTestId('section-cancel'));
    await page.keyboard.press('Enter');
    await expect(panel(page).getByTestId('edit-section-title')).toHaveCount(0);
    await expect(button).toBeFocused();
    await expect(button).toBeInViewport();

    // Through the question about an unsaved text into the other section.
    await page.keyboard.press('Enter');
    await expect(field).toBeFocused();
    await page.keyboard.type('X');
    const other = page.getByTestId('edit-section-introduction');
    await other.focus();
    await page.keyboard.press('Enter');
    await page.getByTestId('edit-unsaved-discard').focus();
    await page.keyboard.press('Enter');
    await expect(panel(page).getByTestId('edit-section-title')).toHaveText('Einleitung');
    await expect(field).toBeFocused();
  });

  test('keyboard, the letter: into the text; after the save the new edit button has it', async ({ page }) => {
    await stubDocuments(page, 'de');
    await page.goto(LETTER);
    const button = page.getByTestId('edit-section-body');
    await expect(button).toBeVisible({ timeout: 30_000 });
    await page.getByTestId('document-nav-cover-letter').focus();
    await tabTo(page, button);
    await page.keyboard.press('Enter');
    await expect(panel(page).getByTestId('cl-body-textarea')).toBeFocused();
    await page.keyboard.type('Neu. ');
    await tabTo(page, panel(page).getByTestId('cl-save-body-btn'));
    const reloaded = page.waitForResponse((r) => r.url().includes('/html'));
    await page.keyboard.press('Enter');
    await reloaded;
    await expect(panel(page).getByTestId('cl-save-body-btn')).toHaveCount(0);
    await page.waitForTimeout(500);
    await expect(button).toBeFocused();
  });

  test('mouse: nothing jumps, no focus ring, the button does not stay unfolded', async ({ page }) => {
    await openCv(page);
    const button = page.getByTestId('edit-section-position_w1');
    const at = () =>
      page.evaluate(() => ({
        win: window.scrollY,
        page: document.querySelector('[data-testid="document-preview-scroller"]')!.scrollTop,
        panel: document.querySelector('[data-testid="sidebar-body"]')!.scrollTop,
      }));
    const before = await at();
    const width = (await button.boundingBox())!.width;
    await button.click();
    const title = panel(page).getByTestId('edit-section-title');
    await expect(title).toBeFocused();
    expect(await title.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe('none');
    expect(await at()).toEqual(before);
    await panel(page).getByTestId('section-textarea').fill('Neu');
    await panel(page).getByTestId('section-cancel').click();
    await expect(button).toBeFocused();
    expect(await at()).toEqual(before);
    expect((await button.boundingBox())!.width).toBeCloseTo(width, 0);
    expect(await button.evaluate((el) => getComputedStyle(el).outlineStyle)).toBe('none');
  });
});

test.describe('F-13b — the question holds the keyboard focus', () => {
  test('Enter on download: focus in the question, Tab stays inside, Escape goes back and downloads nothing', async ({ page }) => {
    const { files, patched } = await openForDownload(page, { ok: true });
    await page.getByTestId('edit-section-position_w1').click();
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

  test('by mouse: no ring and nothing moves', async ({ page }) => {
    await openForDownload(page, { ok: true });
    await page.getByTestId('edit-section-position_w1').click();
    await panel(page).getByTestId('section-textarea').fill(DRAFT);
    const at = () => page.evaluate(() => [window.scrollY, ...['document-preview-scroller', 'sidebar-body'].map((id) => document.querySelector(`[data-testid="${id}"]`)!.scrollTop)]);
    const ring = (id: string) => page.getByTestId(id).evaluate((el) => getComputedStyle(el).outlineStyle);
    const before = await at();
    await page.getByTestId('document-download-btn').click();
    await expect(page.getByTestId('edit-unsaved-dialog')).toBeFocused();
    expect(await ring('edit-unsaved-dialog')).toBe('none');
    expect(await at()).toEqual(before);
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(page.getByTestId('document-download-btn')).toBeFocused();
    expect(await ring('document-download-btn')).toBe('none');
    expect(await at()).toEqual(before);
  });
});
