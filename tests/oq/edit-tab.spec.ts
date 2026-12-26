// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// tests/oq/edit-tab.spec.ts — #737 (Strawberry build 2, WP-E): the Edit tab
// next to the ADR-090 review panel, driven in a real browser against stubs.
//
// What needs a browser here: the tab strip unmounting the editor (the draft
// guard), the portalled dialogs, the review card → Edit tab hand-over, and the
// letter's cross-document card landing on the CV page with its facts.
// Every backend call is a `page.route` (tests/oq/edit-tab-stub.ts) — no
// provider call.
import { test, expect } from '../support/auth-fixture';
import { stubDocuments, FLOW_ID, EDITED_LETTER_BODY } from './edit-tab-stub';
import type { Page } from '@playwright/test';

// The panel. #892: one DOM at every width (the phone's second editor in a sheet is gone);
// every editor locator is still scoped here, away from the preview's own edit buttons.
const panel = (page: Page) => page.getByTestId('sidebar-body');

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

/** ADR-099 / RULING C-1 (2): the editor is offered after a take-out that left the finding
 *  listed. #892: its handle is the card's own "Selbst bearbeiten" (`review-answer-edit`);
 *  the separate `review-action-edit-after` button is gone. */
async function openEditorFromCard(page: import('@playwright/test').Page) {
  await page.getByTestId('review-action-takeout').click();
  await expect(page.getByTestId('review-takeout-still')).toBeVisible();
  await page.getByTestId('review-answer-edit').click();
}

test.describe('#737 — CV Edit tab', () => {
  test('lists sections without gap counts and marks the edited one', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(CV);
    await page.getByTestId('sidebar-tab-edit').click();
    await expect(panel(page).getByTestId('edit-sections-intro')).toBeVisible();
    await expect(panel(page).getByTestId('edit-section-edited-position_w1')).toHaveText('bearbeitet');
    await expect(panel(page).getByTestId('edit-section-edited-skills')).toHaveCount(0);
    // The section list carries no gap badge; the gap lives on Prüfung (group 2/3).
    await panel(page).getByRole('button', { name: /Weberit/ }).click();
    await expect(panel(page).getByTestId('section-textarea')).toBeVisible();
    await expect(panel(page).getByText('Verwandte Lücken')).toHaveCount(0);
    await expect(panel(page).getByTestId('write-myself-btn')).toHaveCount(0);
  });

  test('the editor after a take-out that left the finding listed lands with the reason, and the save says what the review found', async ({ page }) => {
    const server = await stubDocuments(page);
    await page.goto(CV);
    await openEditorFromCard(page);
    await expect(panel(page).getByTestId('edit-context-finding')).toContainText('MES-Einführung');
    await expect(panel(page).getByTestId('edit-context-label')).toHaveText('Industrie 4.0');
    const textarea = panel(page).getByTestId('section-textarea');
    await expect(textarea).toHaveValue(/MES-Einführung/);
    await textarea.fill('- Führte 38 Mitarbeitende\n- Leitete die Einführung eines Maschinendatensystems');
    await panel(page).getByTestId('section-save').click();
    // First save asks for the scope (unchanged SaveScopePrompt).
    await page.getByRole('button', { name: 'Nur für diesen Lebenslauf' }).click();
    await expect(panel(page).getByTestId('edit-receipt-cleared')).toContainText('„Industrie 4.0“ ist in der Prüfung nicht mehr markiert.');
    await expect(panel(page).getByTestId('edit-receipt-cleared')).toContainText('Keine Stelle mehr offen.');
    expect(server.edited).toHaveLength(1);
    await panel(page).getByTestId('edit-receipt-back').click();
    await expect(page.getByTestId('sidebar-tab-review')).toHaveAttribute('aria-selected', 'true');
  });

  test('a still-flagged place is said as still flagged', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(CV);
    await openEditorFromCard(page);
    const textarea = panel(page).getByTestId('section-textarea');
    await textarea.fill('- Leitete die MES-Einführung an 14 Spritzgussmaschinen (neu formuliert)');
    await panel(page).getByTestId('section-save').click();
    await page.getByRole('button', { name: 'Nur für diesen Lebenslauf' }).click();
    await expect(panel(page).getByTestId('edit-receipt-still')).toContainText('weiterhin markiert');
    await expect(panel(page).getByTestId('edit-receipt-cleared')).toHaveCount(0);
  });

  test('a re-audit without a report never reads as "nothing open" (ADR-081 cl. 9)', async ({ page }) => {
    await stubDocuments(page, 'de', { editedReportMissing: true });
    await page.goto(CV);
    await openEditorFromCard(page);
    await panel(page).getByTestId('section-textarea').fill('- Leitete die Einführung eines Maschinendatensystems');
    await panel(page).getByTestId('section-save').click();
    await page.getByRole('button', { name: 'Nur für diesen Lebenslauf' }).click();
    await expect(panel(page).getByTestId('edit-receipt-plain')).toBeVisible();
    await expect(panel(page).getByTestId('edit-receipt-cleared')).toHaveCount(0);
  });

  test('leaving Edit with a draft asks; stay keeps it, discard drops it', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(CV);
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByRole('button', { name: /Weberit/ }).click();
    await panel(page).getByTestId('section-textarea').fill('- Entwurf');
    await page.getByTestId('sidebar-tab-review').click();
    const dialog = page.getByTestId('edit-unsaved-dialog');
    await expect(dialog).toContainText('Produktionsleiter, Weberit Kunststofftechnik GmbH');
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(panel(page).getByTestId('section-textarea')).toHaveValue('- Entwurf');
    await page.getByTestId('sidebar-tab-review').click();
    await page.getByTestId('edit-unsaved-discard').click();
    await expect(page.getByTestId('sidebar-tab-review')).toHaveAttribute('aria-selected', 'true');
    await page.getByTestId('sidebar-tab-edit').click();
    await expect(panel(page).getByTestId('section-textarea')).toHaveCount(0);
  });

  test('save-and-switch writes the draft to THIS CV and switches', async ({ page }) => {
    const server = await stubDocuments(page);
    await page.goto(CV);
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByRole('button', { name: /Weberit/ }).click();
    await panel(page).getByTestId('section-textarea').fill('- Entwurf gespeichert');
    await page.getByTestId('sidebar-tab-actions').click();
    await page.getByTestId('edit-unsaved-save').click();
    await expect(page.getByTestId('cv-actions-regenerate')).toBeVisible();
    expect(server.patches).toHaveLength(1);
    expect(server.patches[0].body).toEqual({ content: '- Entwurf gespeichert', save_to_profile: false });
  });

  test('every new-version path asks first and names the edited section', async ({ page }) => {
    const server = await stubDocuments(page);
    await page.goto(CV);
    await page.getByTestId('sidebar-tab-actions').click();
    await page.getByTestId('cv-actions-regenerate').click();
    const dialog = page.getByTestId('edit-new-version-dialog');
    await expect(page.getByTestId('edit-new-version-loss')).toContainText('Produktionsleiter, Weberit Kunststofftechnik GmbH');
    await page.getByTestId('edit-new-version-cancel').click();
    await expect(dialog).toHaveCount(0);
    expect(server.generates).toHaveLength(0);
    await page.getByTestId('cv-actions-regenerate').click();
    await page.getByTestId('edit-new-version-confirm').click();
    await expect.poll(() => server.generates.length).toBe(1);
  });
});

test.describe('#737 — RULING E-1 = A: Bearbeiten edits this CV, Aktionen makes a new one', () => {
  test('Bearbeiten holds sections and colour only, and points to Aktionen', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(CV);
    await page.getByTestId('sidebar-tab-edit').click();
    await expect(panel(page).getByTestId('design-tab')).toBeVisible();
    await expect(panel(page).getByTestId('regenerate-current-template-btn')).toHaveCount(0);
    await expect(panel(page).getByTestId('change-template-btn')).toHaveCount(0);
    await expect(panel(page).getByText('Fakt aus dem Profil auswählen')).toHaveCount(0);
    await expect(panel(page).getByTestId('edit-new-version-pointer')).toContainText('unter Aktionen');
  });

  test('Aktionen: "Neue Fassung erstellen" holds regenerate, other template, language and pins', async ({ page }) => {
    const server = await stubDocuments(page);
    await page.goto(CV);
    await page.getByTestId('sidebar-tab-actions').click();
    const block = panel(page).getByTestId('cv-new-version');
    await expect(block).toContainText('Neue Fassung erstellen');
    await expect(block.getByTestId('cv-actions-regenerate')).toBeVisible();
    await expect(block.getByTestId('doc-language-switch')).toBeVisible();
    await expect(block.getByTestId('cv-new-version-pins')).toContainText('kommt in jede neue Fassung');
    await expect(block.getByText('Fakt aus dem Profil auswählen')).toBeVisible();
    await expect(block.getByTestId('cv-new-version-loss')).toContainText('Produktionsleiter, Weberit Kunststofftechnik GmbH');
    // Other template: asks first, then opens the template picker — no generate yet.
    await block.getByTestId('cv-actions-other-template').click();
    await page.getByTestId('edit-new-version-confirm').click();
    await expect(page.getByTestId('template-option').first()).toBeVisible();
    expect(server.generates).toHaveLength(0);
  });
});

test.describe('#737 — cover letter', () => {
  test('Edit tab states the inherited look instead of seven template buttons', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(LETTER);
    await page.getByTestId('sidebar-tab-edit').click();
    await expect(page.getByTestId('letter-look')).toContainText('übernimmt das Anschreiben von deinem Lebenslauf: Klassisch.');
    await expect(page.locator('[data-testid^="cl-template-"]')).toHaveCount(0);
  });

  test('letter Aktionen: one new-version block; Bearbeiten has no pin list', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(LETTER);
    await page.getByTestId('sidebar-tab-actions').click();
    await expect(panel(page).getByTestId('cl-new-version')).toContainText('Neue Fassung erstellen');
    await page.getByTestId('sidebar-tab-edit').click();
    await expect(panel(page).getByTestId('cl-fixed-line')).toBeVisible();
    await expect(panel(page).getByTestId('cl-new-version')).toHaveCount(0);
  });

  test('letter Abbrechen returns to the edited body, never the generated one (D2)', async ({ page }) => {
    const server = await stubDocuments(page, 'de', { letterBodyEdited: true });
    await page.goto(LETTER);
    await page.getByTestId('sidebar-tab-edit').click();
    const body = panel(page).getByTestId('cl-body-textarea');
    await expect(body).toHaveValue(EDITED_LETTER_BODY);
    await body.fill('Entwurf');
    await panel(page).getByTestId('cl-cancel-body-btn').click();
    await expect(body).toHaveValue(EDITED_LETTER_BODY);
    await body.fill(`${EDITED_LETTER_BODY}!`);
    await panel(page).getByTestId('cl-save-body-btn').click();
    await expect.poll(() => server.patches.length).toBe(1);
    expect(JSON.stringify(server.patches[0].body)).not.toContain('in der diskreten Fertigung');
  });

  test('leaving the letter Edit tab with a body draft asks; discard returns to the saved body', async ({ page }) => {
    await stubDocuments(page, 'de', { letterBodyEdited: true });
    await page.goto(LETTER);
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByTestId('cl-body-textarea').fill('Entwurf');
    await page.getByTestId('sidebar-tab-review').click();
    await expect(page.getByTestId('edit-unsaved-dialog')).toContainText('Anschreiben-Text');
    // 789:189: the letter's dialog offers Save, like the CV's (was: no Save)
    await expect(page.getByTestId('edit-unsaved-save')).toBeVisible();
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(panel(page).getByTestId('cl-body-textarea')).toHaveValue('Entwurf');
    await page.getByTestId('sidebar-tab-review').click();
    await page.getByTestId('edit-unsaved-discard').click();
    await expect(page.getByTestId('sidebar-tab-review')).toHaveAttribute('aria-selected', 'true');
    await page.getByTestId('sidebar-tab-edit').click();
    await expect(panel(page).getByTestId('cl-body-textarea')).toHaveValue(EDITED_LETTER_BODY);
  });

  test('789:189 — Save in the letter dialog saves the draft and then switches', async ({ page }) => {
    const server = await stubDocuments(page, 'de', { letterBodyEdited: true });
    await page.goto(LETTER);
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByTestId('cl-body-textarea').fill('Entwurf');
    await page.getByTestId('sidebar-tab-review').click();
    await page.getByTestId('edit-unsaved-save').click();
    await expect.poll(() => server.patches.length).toBe(1);
    expect(JSON.stringify(server.patches[0].body)).toContain('Entwurf');
    await expect(page.getByTestId('edit-unsaved-dialog')).toHaveCount(0);
    await expect(page.getByTestId('sidebar-tab-review')).toHaveAttribute('aria-selected', 'true');
  });

  test('regenerating a letter with an edited body asks first', async ({ page }) => {
    await stubDocuments(page, 'de', { letterBodyEdited: true });
    await page.goto(LETTER);
    await page.getByTestId('sidebar-tab-actions').click();
    await page.getByTestId('cl-regenerate-btn').click();
    await expect(page.getByTestId('edit-new-version-loss')).toContainText('Anschreiben-Text');
    await page.getByTestId('edit-new-version-confirm').click();
    await expect(page.getByTestId('cover-letter-modal')).toBeVisible();
  });
  // ADR-099 cl. 8: the cross-document section (and its "In den Lebenslauf
  // übernehmen" entry) left the review surface; its spec was removed.
});

// Adversarial finding 11 — an unsaved draft holds back EVERY way off the page,
// not only the tab strip: in-app links (shell, stepper, document switch), the
// browser's back button, and a reload / tab close (beforeunload).
/** Wait until some unload guard holds the draft (the page hook arms one render after the editor's). */
async function unloadGuardArmed(page: import('@playwright/test').Page) {
  await expect
    .poll(() =>
      page.evaluate(() => {
        const e = new Event('beforeunload', { cancelable: true });
        window.dispatchEvent(e);
        return e.defaultPrevented;
      }),
    )
    .toBe(true);
}

test.describe('#737 adv-review 11 — leaving the page with a draft', () => {
  test('CV: an in-app link asks; stay keeps the draft, discard follows the link', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(CV);
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByRole('button', { name: /Weberit/ }).click();
    await panel(page).getByTestId('section-textarea').fill('- Entwurf');
    await page.getByTestId('document-nav-cover-letter').click();
    await expect(page.getByTestId('edit-unsaved-dialog')).toBeVisible();
    expect(page.url()).toContain('/cv');
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(panel(page).getByTestId('section-textarea')).toHaveValue('- Entwurf');
    await page.getByTestId('document-nav-cover-letter').click();
    await page.getByTestId('edit-unsaved-discard').click();
    await expect(page).toHaveURL(new RegExp(`${LETTER}$`));
  });

  test('CV: the browser back button asks; stay keeps the draft and the page', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(LETTER);
    await expect(page.getByTestId('document-nav-cv')).toBeVisible({ timeout: 30_000 });
    await page.getByTestId('document-nav-cv').click();
    await expect(page).toHaveURL(new RegExp(`${CV}$`));
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByRole('button', { name: /Weberit/ }).click();
    await panel(page).getByTestId('section-textarea').fill('- Entwurf');
    await page.goBack();
    await expect(page.getByTestId('edit-unsaved-dialog')).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${CV}$`));
    await page.getByTestId('edit-unsaved-stay').click();
    await expect(panel(page).getByTestId('section-textarea')).toHaveValue('- Entwurf');
    // Re-armed: a second back press asks again; discard leaves for the letter.
    await page.goBack();
    await page.getByTestId('edit-unsaved-discard').click();
    await expect(page).toHaveURL(new RegExp(`${LETTER}$`));
  });

  test('CV: no draft, no question — links and back behave normally', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(LETTER);
    await expect(page.getByTestId('document-nav-cv')).toBeVisible({ timeout: 30_000 });
    await page.getByTestId('document-nav-cv').click();
    await expect(page).toHaveURL(new RegExp(`${CV}$`));
    await page.goBack();
    await expect(page).toHaveURL(new RegExp(`${LETTER}$`));
    await expect(page.getByTestId('edit-unsaved-dialog')).toHaveCount(0);
  });

  test('CV: after the draft is saved, one back press leaves the page (the guard entry is gone)', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(LETTER);
    await expect(page.getByTestId('document-nav-cv')).toBeVisible({ timeout: 30_000 });
    await page.getByTestId('document-nav-cv').click();
    await expect(page).toHaveURL(new RegExp(`${CV}$`));
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByRole('button', { name: /Weberit/ }).click();
    await panel(page).getByTestId('section-textarea').fill('- Entwurf');
    // The guard drops its entry with an async history.back() in an effect after
    // the save renders. A back press inside that window traverses to the same
    // /cv entry, so both land there (lane flake, 2/17 under 6x CPU throttle,
    // 0/17 with this wait). The user's press comes after the guard's pop.
    await page.evaluate(() => {
      const w = window as unknown as { __guardPops: number };
      w.__guardPops = 0;
      window.addEventListener('popstate', () => { w.__guardPops++; });
    });
    await panel(page).getByTestId('section-save').click();
    await page.getByRole('button', { name: 'Nur für diesen Lebenslauf' }).click();
    await expect(panel(page).getByTestId('edit-receipt-plain')).toBeVisible();
    await page.waitForFunction(() => (window as unknown as { __guardPops: number }).__guardPops > 0);
    await page.goBack();
    await expect(page).toHaveURL(new RegExp(`${LETTER}$`));
    await expect(page.getByTestId('edit-unsaved-dialog')).toHaveCount(0);
  });

  test('letter: an in-app link and back both ask with the body draft', async ({ page }) => {
    await stubDocuments(page, 'de', { letterBodyEdited: true });
    await page.goto(CV);
    await expect(page.getByTestId('document-nav-cover-letter')).toBeVisible({ timeout: 30_000 });
    await page.getByTestId('document-nav-cover-letter').click();
    await expect(page).toHaveURL(new RegExp(`${LETTER}$`));
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByTestId('cl-body-textarea').fill('Entwurf');
    await page.getByTestId('document-nav-cv').click();
    await expect(page.getByTestId('edit-unsaved-dialog')).toContainText('Anschreiben-Text');
    await page.getByTestId('edit-unsaved-stay').click();
    await page.goBack();
    await expect(page.getByTestId('edit-unsaved-dialog')).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${LETTER}$`));
    await page.getByTestId('edit-unsaved-discard').click();
    await expect(page).toHaveURL(new RegExp(`${CV}$`));
  });

  test('letter + CV: closing or reloading the tab with a draft raises the browser prompt', async ({ page }) => {
    await stubDocuments(page, 'de', { letterBodyEdited: true });
    await page.goto(LETTER);
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByTestId('cl-body-textarea').fill('Entwurf');
    await unloadGuardArmed(page);
    const dialog = page.waitForEvent('dialog');
    await page.close({ runBeforeUnload: true });
    const d = await dialog;
    expect(d.type()).toBe('beforeunload');
    await d.dismiss();
  });

  test('CV: closing with a section draft raises the browser prompt', async ({ page }) => {
    await stubDocuments(page);
    await page.goto(CV);
    await page.getByTestId('sidebar-tab-edit').click();
    await panel(page).getByRole('button', { name: /Weberit/ }).click();
    await panel(page).getByTestId('section-textarea').fill('- Entwurf');
    await unloadGuardArmed(page);
    const dialog = page.waitForEvent('dialog');
    await page.close({ runBeforeUnload: true });
    expect((await dialog).type()).toBe('beforeunload');
  });
});
