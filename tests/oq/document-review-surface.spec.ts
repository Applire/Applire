// tests/oq/document-review-surface.spec.ts
//
// E058 / ADR-081, re-cut by ADR-090 — the document review surface, driven in
// a real browser.
//
// Everything here needs a browser to be worth anything, which is why it is not
// a vitest:
//
//  * the #625 height claim. jsdom performs no layout, so the unit test can only
//    pin the MECHANISM (the preview column is not a scroll container and has no
//    sibling). Whether the preview actually keeps its height when the findings
//    grow is a LAYOUT question, and the honest way to answer it is to measure
//    the same element against a short and a long findings payload.
//  * ADR-081 cl. 6's visibility invariant, in the real panel — ADR-090 cl. 1
//    removed the overview/guided pair, so there is now exactly ONE layout to
//    exercise, not two.
//  * cl. 9's *unknown* state, produced the way it actually occurs: an endpoint
//    that answers 404 because the producer never wrote a report.
//  * ADR-090's own contract: *Show me where* highlighting real marks in the
//    preview iframe, *Take it out for me* / *Undo* / *add to my profile*
//    round-tripping through the review endpoints (Contract 2), and a finding
//    with no matched forms saying so instead of fabricating a place.
//
// Every backend call is stubbed with `page.route`, so this spec neither needs
// nor spends a provider call.
import { test, expect } from '../support/auth-fixture';
import { type Locator, type Page } from '@playwright/test';

const FLOW_ID = 'e058e058-e058-e058-e058-e058e058e058';
const CV_ID = 'c058c058-c058-c058-c058-c058c058c058';
const JOB_ID = 'b058b058-b058-b058-b058-b058b058b058';
const CV_PAGE_URL = `/flow/${FLOW_ID}/cv`;

const FLOW_STATE = {
  job_id: JOB_ID,
  job_summary: { role_title: 'Produktionsleiter' },
  gap_summary: { match_score: 0.71, gaps: [], sections: [] },
  cv_summary: {
    cv_id: CV_ID,
    pdf_url: `http://localhost:8001/api/cv/${CV_ID}/pdf`,
    expires_at: new Date(Date.now() + 86_400_000).toISOString(),
  },
};

const CV_HTML = '<html><body><h1>Max Mustermann</h1><p>Produktionsleiter</p></body></html>';

/** A short findings payload: one group-1 finding, nothing else. */
const ATS_SHORT = {
  checks: [
    { id: 'contact-0', status: 'pass' },
    { id: 'headings-0', status: 'pass' },
  ],
  keywords: {
    present: ['SAP'],
    missing: [],
    missing_claimable: [],
    missing_honest_gap: [],
    present_unsupported: ['Kubernetes'],
    claimable_concepts: [],
  },
};

/**
 * A long findings payload. This is the #625 shape: a findings column long
 * enough to scroll. Under the old layout the preview shrank in proportion to
 * exactly this list.
 */
const ATS_LONG = {
  checks: [
    { id: 'contact-0', status: 'pass' },
    { id: 'headings-0', status: 'pass' },
    { id: 'page-length-0', status: 'fail', details: 'Drei Seiten statt zwei' },
    { id: 'dates-0', status: 'fail', details: 'Zwei Einträge ohne Enddatum' },
    { id: 'page-length-1', status: 'not_applicable' },
  ],
  keywords: {
    present: ['SAP'],
    missing: Array.from({ length: 24 }, (_, i) => `Begriff ${i + 1}`),
    missing_claimable: Array.from({ length: 12 }, (_, i) => `Claimable ${i + 1}`),
    missing_honest_gap: Array.from({ length: 12 }, (_, i) => `Honest ${i + 1}`),
    present_unsupported: Array.from({ length: 10 }, (_, i) => `Unsupported ${i + 1}`),
    claimable_concepts: [],
  },
};

const TRUTH_EMPTY = {
  version: '1',
  document_kind: 'cv',
  claims: [],
  counts: {},
  stated_limit: '',
};

const CRITIC_RAN = { ran: true, mount: 'cv', advisories: [], dropped_citations: 0 };

interface StubOptions {
  ats?: unknown | null;
  truth?: unknown | null;
  critic?: unknown | null;
  sections?: unknown | null;
  /** #786 / T-2: the status door's `review_degradation` (absent = not recorded). */
  degradation?: unknown | null;
}

/**
 * `null` for a report means "the producer never wrote one" and is served as a
 * 404 — the real shape of ADR-081 cl. 9's *unknown*, not a synthetic flag.
 */
async function stubBackend(page: Page, opts: StubOptions = {}) {
  const {
    ats = ATS_SHORT,
    truth = TRUTH_EMPTY,
    critic = CRITIC_RAN,
    sections = { sections: [], general_gaps: [] },
    degradation = null,
  } = opts;

  const json = async (route: import('@playwright/test').Route, body: unknown) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });

  await page.route(`**/api/flow/${FLOW_ID}/state`, (r) => json(r, FLOW_STATE));
  await page.route('**/api/flow/*/advance', (r) => json(r, {}));
  await page.route(`**/api/cv/${CV_ID}/html*`, (r) =>
    r.fulfill({ status: 200, contentType: 'text/html', body: CV_HTML }),
  );
  await page.route(`**/api/cv/${CV_ID}/status`, (r) =>
    json(r, {
      document_language: 'de',
      template: 'classic_german',
      // F-4b (founder ruling, 2026-09-11): no signature uploaded in this
      // fixture — the three-state control stays hidden.
      signature_override: null,
      signature_effective: false,
      signature_available: false,
      review_degradation: degradation,
    }),
  );
  await page.route('**/api/settings', (r) =>
    json(r, {
      default_color_profile_id: null,
      default_accent_hex: null,
      ui_language: 'en',
      ui_language_explicit: true,
      hide_predownload_notice: false,
      dismissed_explainers: [],
      target_cv_pages: 2,
    }),
  );

  const reportRoute = (suffix: string, body: unknown | null, key: string) =>
    page.route(`**/api/cv/${CV_ID}/${suffix}`, (r) =>
      body === null ? r.fulfill({ status: 404, body: '' }) : json(r, { [key]: body }),
    );
  await reportRoute('ats-report', ats, 'report');
  await reportRoute('truthfulness-report', truth, 'report');
  await reportRoute('critic-report', critic, 'report');

  await page.route(`**/api/cv/${CV_ID}/sections`, (r) =>
    sections === null ? r.fulfill({ status: 500, body: '' }) : json(r, sections),
  );
  await page.route(`**/api/application/**`, (r) => json(r, {}));
  // The CV page reads /api/applications/{id} only when the flow state has an application_id (FLOW_STATE has none).
  await page.route(`**/api/applications/**`, (r) => json(r, {}));
  // R2-10 (F1-2): the job's gap row — review group 3 shows ITS open count
  // (fit-weighted rows at status gap), never the ATS posting-keyword misses.
  await page.route('**/api/job/*/gaps', (r) =>
    json(r, {
      category_a: [], category_b: [], category_c: [],
      gap_clusters: [],
      keyword_ledger: [
        { concept: 'FastAPI', fit_weight: 1, status: 'gap', surface_forms: ['FastAPI'] },
        { concept: 'Apache Kafka', fit_weight: 1, status: 'gap', surface_forms: ['Apache Kafka'] },
        { concept: 'E-commerce', fit_weight: 0, status: 'gap', surface_forms: ['E-commerce'] },
        { concept: 'Python', fit_weight: 1, status: 'direct', surface_forms: ['Python'] },
      ],
    }),
  );
}

async function previewHeight(page: Page): Promise<number> {
  const box = await page.getByTestId('document-preview-column').boundingBox();
  expect(box).not.toBeNull();
  return Math.round(box!.height);
}

/**
 * #892: the review shows ONE step at a time. Steps forward until `target` is on
 * screen (only the current step is in the DOM; counted extra cards are `hidden`).
 */
async function stepTo(page: Page, target: Locator, max = 25) {
  const next = page.getByTestId('review-step-next');
  const nextFinding = page.getByTestId('review-action-next');
  // The steps exist once the reports are read; before that there is no arrow to follow.
  await expect(page.getByTestId('review-steps')).toBeVisible();
  await expect(page.getByTestId('review-loading')).toHaveCount(0);
  for (let i = 0; i < max; i++) {
    if ((await target.count()) > 0 && (await target.first().isVisible())) return;
    // A row just decided stays on screen with its result until the person moves on.
    if (await nextFinding.isVisible()) await nextFinding.click();
    else if ((await next.count()) > 0 && (await next.isEnabled())) await next.click();
    else break;
  }
  await expect(target.first()).toBeVisible();
}

/** How many steps the review has: from the first one, forward until the arrow is disabled. */
async function countSteps(page: Page): Promise<number> {
  // One step alone has no arrows.
  if ((await page.getByTestId('review-step-next').count()) === 0) return page.getByTestId('review-step').count();
  const prev = page.getByTestId('review-step-prev');
  while (await prev.isEnabled()) await prev.click();
  let n = 1;
  const next = page.getByTestId('review-step-next');
  while (await next.isEnabled()) {
    await next.click();
    n += 1;
    if (n > 60) throw new Error('more than 60 steps');
  }
  return n;
}

test.describe('E058 — the preview takes the height unconditionally (#625)', () => {
  test('a findings payload long enough to scroll does not shrink the preview', async ({ page }) => {
    // Short payload first.
    await stubBackend(page, { ats: ATS_SHORT });
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-surface')).toBeVisible({ timeout: 15_000 });
    const short = await previewHeight(page);

    // Same viewport, same document, ~58 findings instead of 1.
    await page.unrouteAll({ behavior: 'ignoreErrors' });
    await stubBackend(page, { ats: ATS_LONG });
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-surface')).toBeVisible({ timeout: 15_000 });
    const long = await previewHeight(page);

    expect(short).toBeGreaterThan(200);
    // The whole of #625: this used to fall to ~45 px.
    expect(long).toBe(short);
  });

  test('the document-scope chrome: the two documents in the frame header, the exports in the panel, the rest on Actions', async ({
    page,
  }) => {
    await stubBackend(page);
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('refinement-sidebar')).toBeVisible({ timeout: 15_000 });

    await expect(page.locator('[data-testid="document-topbar"]')).toHaveCount(0);
    // #892: the header holds the two documents and the language — no match ring, no validity, no draft badge.
    const header = page.getByTestId('document-frame-header');
    await expect(header.getByTestId('document-nav-cv')).toBeVisible();
    await expect(header.getByTestId('document-nav-cover-letter')).toBeVisible();
    await expect(header.getByTestId('document-language-badge')).toBeVisible();
    await expect(page.getByTestId('document-match-score')).toHaveCount(0);
    await expect(page.getByTestId('document-draft-badge')).toHaveCount(0);
    await expect(page.getByTestId('sidebar-pinned-footer').getByTestId('document-download-btn')).toBeVisible();
    // The match moved to the Actions tab (`document-info`).
    await page.getByTestId('sidebar-tab-actions').click();
    await expect(page.getByTestId('document-info').getByTestId('document-match-score')).toContainText('71');
  });

  test('the app nav is a rail on the document route and the full sidebar elsewhere', async ({ page }) => {
    await stubBackend(page);
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('app-sidebar')).toHaveAttribute('data-variant', 'rail');
    await page.getByTestId('app-sidebar-rail-expand').click();
    await expect(page.getByTestId('app-sidebar')).toHaveAttribute('data-variant', 'full');
  });
});

test.describe('E058/ADR-090 cl. 1 — ONE layout, no mode switch', () => {
  test('the open rows render without any mode interaction', async ({ page }) => {
    await stubBackend(page, { ats: ATS_LONG });
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-surface')).toBeVisible({ timeout: 15_000 });
    // #892: no list of open rows — ONE step at a time, with its position line, rendered without any click.
    await expect(page.getByTestId('review-steps')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('review-step')).toHaveCount(1);
    // The 10 unsupported terms plus the rows the failed checks add: at least the 10 questions.
    await expect
      .poll(async () => Number(await page.getByTestId('review-verdict').getAttribute('data-count')))
      .toBeGreaterThanOrEqual(10);
    await expect(page.locator('[data-testid^="review-item-g1-"]')).toHaveCount(0);
    await expect(page.getByTestId('review-open-points')).toHaveCount(0);
    // ADR-099 cl. 8: groups 2 and 4 left the surface; no group toggle renders.
    for (const id of [2, 4]) await expect(page.getByTestId(`review-group-toggle-${id}`)).toHaveCount(0);
    // ADR-090 cl. 1: the overview/guided pair and its switch are retired.
    await expect(page.getByTestId('review-mode-switch')).toHaveCount(0);
    await expect(page.getByTestId('review-overview')).toHaveCount(0);
    await expect(page.getByTestId('review-guided')).toHaveCount(0);
  });

  test('the position line counts the steps the arrows walk through', async ({ page }) => {
    await stubBackend(page, { ats: ATS_LONG });
    await page.goto(CV_PAGE_URL);
    // The verdict renders immediately, before the reports arrive — wait for the
    // loaded count, or this reads the empty-state sentence and the assertion is a race.
    await expect(page.getByTestId('review-step')).toHaveCount(1, { timeout: 15_000 });
    await expect
      .poll(async () => Number(await page.getByTestId('review-verdict').getAttribute('data-count')))
      .toBeGreaterThanOrEqual(10);
    // ADR-099 cl. 3 / #892: the number counts the rows the steps show — nothing it does not show.
    const stated = Number(await page.getByTestId('review-verdict').getAttribute('data-count'));
    expect(await countSteps(page)).toBe(stated);
    // The last step has no way on; the first has none back.
    await expect(page.getByTestId('review-step-next')).toBeDisabled();
    // GB-20 / ADR-107: the headline's two lines (to decide / to look at) add up to it.
    const decide = Number(await page.getByTestId('review-verdict').getAttribute('data-decide'));
    const look = Number(await page.getByTestId('review-verdict').getAttribute('data-look'));
    expect(decide + look).toBe(stated);
  });
});

test.describe('E058 — clause 9, a producer that did not run', () => {
  // ADR-099 cl. 2 / T-U: one counted "Not checked" row per producer that did not run.
  test('an Oracle that never wrote a report renders as unknown, never as zero', async ({ page }) => {
    await stubBackend(page, { truth: null });
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-surface')).toBeVisible({ timeout: 15_000 });
    const box = page.getByTestId('review-unknown').filter({ hasText: 'Truthfulness Oracle' });
    await stepTo(page, box);
    await expect(box).toBeVisible();
    await expect(box.getByTestId('review-unknown-recheck')).toHaveText('Check now');
  });

  test('an outcome critic that did not run is a counted unknown row with a new-version action', async ({
    page,
  }) => {
    await stubBackend(page, { critic: { ran: false, advisories: [], dropped_citations: 0 } });
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-surface')).toBeVisible({ timeout: 15_000 });
    const box = page.getByTestId('review-unknown').filter({ hasText: 'Coherence advisory' });
    await stepTo(page, box);
    await expect(box).toBeVisible();
    await expect(box).toHaveAttribute('data-resolver', 'regenerate');
  });

  test('#789 line L60 under T-U: an unanswered CV critic is never an all-clear', async ({ page }) => {
    const clean = { ...ATS_SHORT, keywords: { ...ATS_SHORT.keywords, present_unsupported: [] } };
    await stubBackend(page, { ats: clean, critic: { ran: true, reason: 'judgement_error', advisories: [], dropped_citations: 0 } });
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-verdict')).toBeVisible({ timeout: 15_000 });
    const notChecked = page.getByTestId('review-unknown').filter({ hasText: 'Not checked: Coherence advisory' });
    await stepTo(page, notChecked);
    await expect(notChecked).toBeVisible();
    await expect(page.getByTestId('review-verdict')).not.toContainText('ready to send');
  });

  test('with no reports at all the surface says so instead of heading itself with an all-clear', async ({
    page,
  }) => {
    await stubBackend(page, { ats: null, truth: null, critic: null, sections: null });
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-surface')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('review-unknown').first()).toBeVisible();
    await expect(page.getByTestId('review-verdict')).not.toContainText('ready to send');
    await expect(page.locator('[data-testid="review-passed-checks"]')).toHaveCount(0);
  });
});

test.describe('R-2 — the "changed after the last check" card', () => {
  const HASH = '0123456789abcdef';
  // The backend's real ids (review_delta.py): `introduction`, `position::<snapshot position id>`.
  const POSITION_ID = '5f0c2d9e-3b1a-4c7e-9a52-6d8e1f4b7a30';
  const SECTIONS = {
    sections: [
      { section_id: 'introduction', label: 'Introduction', content: 'Led the warehouse team.', has_override: false, gaps: [] },
      {
        section_id: `position::${POSITION_ID}`,
        label: 'Head of Logistics — Nordwind Logistik GmbH',
        content: 'Reduced handling costs.',
        has_override: false,
        gaps: [],
      },
    ],
    general_gaps: [],
  };
  const EARLIER_DRAFT = {
    id: 'terminal-review',
    status: 'warn',
    delivery_class: 'U',
    resolver: 'regenerate',
    details_key: 'terminal-review-unverified',
    notes: [
      { kind: 'finding', plain: 'The 30 % saving in the Nordwind Logistik role reads inflated.' },
      { kind: 'finding', plain: 'The Kranich Systems team size is not in the profile.' },
    ],
    unreviewed_changes: [
      { section_id: 'introduction', before: 'Led the warehouse. Shared sentence.', after: 'Led the warehouse team. Shared sentence.' },
      { section_id: `position::${POSITION_ID}`, before: 'Cut costs by 30 %.', after: 'Reduced handling costs.' },
    ],
    unreviewed_changes_hash: HASH,
  };
  const CLEAN_KEYWORDS = { ...ATS_SHORT.keywords, present_unsupported: [] };

  test('two changes and two notes: hunks, "Looks right" drops the count by one and survives a reload', async ({ page }) => {
    await stubBackend(page, { sections: SECTIONS, ats: { ...ATS_SHORT, keywords: CLEAN_KEYWORDS, checks: [...ATS_SHORT.checks, EARLIER_DRAFT] } });
    // The server remembers the decision, as the real review-state does (basis = the delta's hash).
    let reviewState: unknown = null;
    const kept: unknown[] = [];
    await page.route(`**/api/cv/${CV_ID}/ats-report`, (r) =>
      r.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ report: { ...ATS_SHORT, keywords: CLEAN_KEYWORDS, checks: [...ATS_SHORT.checks, EARLIER_DRAFT] }, review_state: reviewState }),
      }),
    );
    await page.route(`**/api/cv/${CV_ID}/review/kept`, async (r) => {
      const body = r.request().postDataJSON() as { finding_key: string; keep: boolean };
      kept.push(body);
      reviewState = {
        walked_at: null,
        decisions: body.keep
          ? [{ finding_key: body.finding_key, label: 'x', action: 'kept', at: '2026-11-03T10:00:00Z', undo: null, basis: HASH }]
          : [],
      };
      await r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ review_state: reviewState }) });
    });

    await page.goto(CV_PAGE_URL);
    // #892: each changed passage is ONE step — "these 2 passages" became two steps of "this passage".
    const box = page.getByTestId('review-unknown');
    await expect(box).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('review-step')).toHaveAttribute('data-kind', 'passage');
    await expect(box.locator('h4')).toHaveText('Please re-read this passage yourself');
    await expect(box).toContainText('The check had noted:');
    await expect(box).toContainText('The 30 % saving in the Nordwind Logistik role reads inflated.');
    await expect(box).toContainText('The Kranich Systems team size is not in the profile.');
    // The changed passage itself stands under the notes (the "Changed afterwards:" lead line is gone).
    await expect(box.getByTestId('review-unknown-changes')).toBeVisible();
    const changes = box.getByTestId('review-unknown-changes').getByTestId('review-takeout-change');
    await expect(changes).toHaveCount(1);
    await expect(box.getByTestId('review-unknown-changes').getByTestId('review-takeout-hunk')).toHaveCount(1);
    // The headings are the page's section labels, never the raw ids.
    await expect(changes.nth(0)).toContainText('Introduction');
    await page.getByTestId('review-step-next').click();
    await expect(changes).toHaveCount(1);
    await expect(changes.nth(0)).toContainText('Head of Logistics, Nordwind Logistik GmbH');
    await expect(box.getByTestId('review-unknown-changes')).not.toContainText('position::');
    await expect(box.getByTestId('review-open-points-keep')).toBeVisible();
    await expect(box.getByTestId('review-unknown-edit')).toBeVisible();
    // The old "new version" button is gone from a card that has a delta.
    await expect(box.getByTestId('review-unknown-regenerate')).toHaveCount(0);
    await expect(page.getByTestId('review-verdict')).toHaveAttribute('data-count', '1');

    await box.getByTestId('review-open-points-keep').click();
    const line = page.getByTestId('review-unknown-acknowledged');
    await expect(line).toContainText('Re-read by you: 2 passages Applire changed after the last check.');
    // MD-G9 (D-9): Passt so names the delta it read.
    expect(kept).toEqual([{ finding_key: 'send:terminal-review', keep: true, basis: HASH }]);
    // The badge drops by exactly the acknowledged row; the line stays listed, its buttons are gone.
    await expect(page.getByTestId('review-verdict')).toHaveAttribute('data-count', '0');
    await expect(page.getByTestId('review-open-points-keep')).toHaveCount(0);
    await expect(page.getByTestId('review-unknown-edit')).toHaveCount(0);

    // Remembered: the decision comes back with the report after a reload.
    await page.reload();
    await expect(page.getByTestId('review-unknown-acknowledged')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('review-verdict')).toHaveAttribute('data-count', '0');

    // Undo withdraws it: the step is back and counted again.
    await page.getByTestId('review-unknown-ok-undo').click();
    await expect(page.getByTestId('review-open-points-keep')).toBeVisible();
    await expect(page.getByTestId('review-verdict')).toHaveAttribute('data-count', '1');
    expect(kept[kept.length - 1]).toEqual({ finding_key: 'send:terminal-review', keep: false });
  });

  test('an older document without a stored delta keeps the legacy card with "Looks right" and a new version', async ({ page }) => {
    const legacy = { ...EARLIER_DRAFT, unreviewed_changes: null, unreviewed_changes_hash: null };
    await stubBackend(page, { ats: { ...ATS_SHORT, keywords: CLEAN_KEYWORDS, checks: [...ATS_SHORT.checks, legacy] } });
    await page.goto(CV_PAGE_URL);
    const box = page.getByTestId('review-unknown');
    await expect(box).toBeVisible({ timeout: 15_000 });
    await expect(box.locator('h4')).toHaveText('Revised after the last check');
    await expect(box.getByTestId('review-unknown-changes')).toHaveCount(0);
    await expect(box.getByTestId('review-open-points-keep')).toBeVisible();
    await expect(box.getByTestId('review-unknown-regenerate')).toBeVisible();
  });
});

test.describe('#786 / T-2 — a review step of the writing loop that did not run', () => {
  test('the note names the check above the verdict and offers a new version', async ({ page }) => {
    await stubBackend(page, {
      degradation: [{ check: 'cv_language', stage: 'review', reason: 'timeout', attempt: 1, count: 2 }],
    });
    await page.goto(CV_PAGE_URL);
    // #892: the note is a step of its own (the last one to look at), not a block above the verdict.
    const note = page.getByTestId('review-degradation');
    await expect(page.getByTestId('review-verdict')).toBeVisible({ timeout: 15_000 });
    await stepTo(page, note);
    await expect(page.getByTestId('review-step')).toHaveAttribute('data-kind', 'degradation');
    await expect(note).toBeVisible();
    await expect(note).toContainText('Language check: did not run — the AI provider did not answer in time.');
    await expect(note.getByTestId('review-degradation-regenerate')).toBeVisible();
  });

  test('a clean record renders no note', async ({ page }) => {
    await stubBackend(page, { degradation: [] });
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-surface')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('review-degradation')).toHaveCount(0);
    expect(await countSteps(page)).toBe(Number(await page.getByTestId('review-verdict').getAttribute('data-count')));
  });
});

test.describe('ADR-099 cl. 8 — the trade (old group 2) is not on the surface', () => {
  test('a claimable term renders no row, no toggle and no handle', async ({ page }) => {
    await stubBackend(page, {
      ats: {
        checks: [{ id: 'contact-0', status: 'pass' }],
        keywords: {
          present: ['SAP'],
          missing: ['SAP PP'],
          missing_claimable: ['SAP PP'],
          missing_honest_gap: [],
          present_unsupported: [],
          claimable_concepts: [],
        },
      },
    });
    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-verdict')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('review-group-toggle-2')).toHaveCount(0);
    await expect(page.getByTestId('review-group2-trade')).toHaveCount(0);
    await expect(page.getByTestId('review-surface')).not.toContainText('SAP PP');
  });
});

test.describe('E058/ADR-090 — a stubbed end-to-end review flow', () => {
  // One finding the preview can locate (matched twice, once in a <p> and once
  // in an <li>) and two it cannot (no `present_unsupported_matches` entry —
  // Contract 3's "no data" case, ADR-090 cl. 2).
  const AI_GOV_TERM = 'IT Data & AI Governance';
  const AI_GOV_KEY = 'ats:it data & ai governance'; // ADR-070 cl. 1 fold, ported in lib/norm-quote.ts
  const STAKEHOLDER_TERM = 'Stakeholder Management';
  const STAKEHOLDER_KEY = 'ats:stakeholder management';
  const CLOUD_TERM = 'Cloud Architecture';

  const E2E_CV_HTML =
    '<html><body><h1>Max Mustermann</h1>' +
    '<p>Extensive experience in AI governance across global functions.</p>' +
    '<ul><li>Owned AI governance policy end to end.</li></ul>' +
    '</body></html>';

  const ATS_E2E_INITIAL = {
    checks: [{ id: 'contact-0', status: 'pass' }],
    keywords: {
      present: ['SAP'],
      missing: [],
      missing_claimable: [],
      missing_honest_gap: [],
      present_unsupported: [AI_GOV_TERM, STAKEHOLDER_TERM, CLOUD_TERM],
      present_unsupported_matches: { [AI_GOV_TERM]: [{ form: 'AI governance', stem: false }] },
      claimable_concepts: [],
    },
  };

  const ATS_E2E_NO_KEYWORD = {
    checks: [{ id: 'contact-0', status: 'pass' }],
    keywords: {
      present: ['SAP'],
      missing: [],
      missing_claimable: [],
      missing_honest_gap: [],
      present_unsupported: [STAKEHOLDER_TERM, CLOUD_TERM],
      present_unsupported_matches: {},
      claimable_concepts: [],
    },
  };

  const TAKEOUT_CHANGE = {
    section_id: 'experience',
    before:
      'Extensive experience in AI governance across global functions. Owned AI governance policy end to end.',
    after: 'Extensive experience across global functions. Owned policy end to end.',
  };

  test('locate, take out, undo, add to profile, an unmarkable finding, and the group-3 link', async ({
    page,
  }) => {
    await stubBackend(page, { ats: ATS_E2E_INITIAL });
    // Later registrations win (Playwright) — override the generic html/POST
    // stubs `stubBackend` set up with this flow's own fixtures.
    await page.route(`**/api/cv/${CV_ID}/html*`, (r) =>
      r.fulfill({ status: 200, contentType: 'text/html', body: E2E_CV_HTML }),
    );
    await page.route(`**/api/cv/${CV_ID}/review/take-out`, (r) =>
      r.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          report: ATS_E2E_NO_KEYWORD,
          review_state: {
            walked_at: null,
            decisions: [
              {
                finding_key: AI_GOV_KEY,
                label: AI_GOV_TERM,
                action: 'taken_out',
                at: '2026-09-23T10:00:00Z',
                undo: { sections: [{ section_id: 'experience', before: TAKEOUT_CHANGE.before }] },
              },
            ],
          },
          changes: [TAKEOUT_CHANGE],
          still_listed: false,
        }),
      }),
    );
    await page.route(`**/api/cv/${CV_ID}/review/undo`, (r) =>
      r.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          report: ATS_E2E_INITIAL,
          review_state: { walked_at: null, decisions: [] },
        }),
      }),
    );
    await page.route(`**/api/cv/${CV_ID}/review/add-evidence`, (r) =>
      r.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          report: ATS_E2E_NO_KEYWORD,
          review_state: {
            walked_at: null,
            decisions: [
              {
                finding_key: AI_GOV_KEY,
                label: AI_GOV_TERM,
                action: 'added',
                at: '2026-09-23T10:05:00Z',
                undo: null,
              },
            ],
          },
          testimony: { status: 'applied', changes: [{}] },
        }),
      }),
    );
    // #797 (ruling D2-5): *Stimmt* first asks whether the profile already holds
    // the wording; this finding's does not, so the testimony ask opens.
    await page.route(`**/api/cv/${CV_ID}/review/supported`, (r) =>
      r.fulfill({
        status: 409,
        contentType: 'application/json',
        body: JSON.stringify({ detail: { error: 'not_in_profile', message: 'x' } }),
      }),
    );
    await page.route(`**/api/cv/${CV_ID}/review/walked`, (r) =>
      r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ review_state: null }) }),
    );

    await page.goto(CV_PAGE_URL);
    await expect(page.getByTestId('review-surface')).toBeVisible({ timeout: 15_000 });

    // (a) — the card names the document's own wording and how often it occurs.
    await expect(page.getByTestId('review-card-matched')).toHaveText(
      'Your document says “AI governance” in 2 places. Nothing in your profile backs it.',
      { timeout: 15_000 },
    );

    // (b) — the place is marked when the step shows (#892: no "Show me where" button
    // to start): two marks in the preview, the stepper, and the current mark moving on Next.
    await expect(page.getByTestId('review-action-locate')).toHaveCount(0);
    const frame = page.frameLocator('iframe[data-testid="cv-iframe"]');
    await expect(frame.locator('mark[data-applire-hit]')).toHaveCount(2);
    await expect(page.getByTestId('review-locate-stepper')).toHaveText('Showing place 1 of 2');
    await expect(frame.locator('mark[data-applire-hit="0"][data-applire-current]')).toHaveCount(1);
    await page.getByTestId('review-locate-next').click();
    await expect(page.getByTestId('review-locate-stepper')).toHaveText('Showing place 2 of 2');
    await expect(frame.locator('mark[data-applire-hit="0"][data-applire-current]')).toHaveCount(0);
    await expect(frame.locator('mark[data-applire-hit="1"][data-applire-current]')).toHaveCount(1);

    // (c) — Take it out for me.
    await page.getByTestId('review-action-takeout').click();
    await expect(page.getByTestId('review-takeout-done')).toHaveText(
      'Taken out in 2 places. This is what changed:',
    );
    // D-3: the changed sentences, one unit each — struck, then the replacement.
    await expect(page.getByTestId('review-takeout-before')).toHaveText([
      'Extensive experience in AI governance across global functions.',
      'Owned AI governance policy end to end.',
    ]);
    await expect(page.getByTestId('review-takeout-after')).toHaveText([
      'Extensive experience across global functions.',
      'Owned policy end to end.',
    ]);
    await expect(page.getByTestId('review-action-undo')).toBeVisible();
    await expect(page.getByTestId(`review-item-g1-${AI_GOV_KEY}`)).toHaveAttribute('data-status', 'taken_out');
    await expect(
      page.getByTestId(`review-item-g1-${AI_GOV_KEY}`).getByTestId('review-row-status-taken_out'),
    ).toHaveText('Taken out');
    await expect(page.getByTestId('review-verdict')).toHaveAttribute('data-count', '2');

    // (d) — Undo restores the finding to open.
    await page.getByTestId('review-action-undo').click();
    await expect(page.getByTestId('review-card')).toHaveAttribute('data-finding-key', AI_GOV_KEY);
    await expect(page.getByTestId('review-card')).toHaveAttribute('data-status', 'open');
    await expect(page.getByTestId('review-verdict')).toHaveAttribute('data-count', '3');

    // (e) — Add to profile.
    await page.getByTestId('review-action-add').click();
    await page.getByTestId('review-add-text').fill('I led this AI governance policy myself, end to end.');
    await page.getByTestId('review-add-submit').click();
    await expect(page.getByTestId(`review-item-g1-${AI_GOV_KEY}`)).toHaveAttribute('data-status', 'added');
    await expect(
      page.getByTestId(`review-item-g1-${AI_GOV_KEY}`).getByTestId('review-row-status-added'),
    ).toHaveText('Added to profile');

    // (f) — a finding with no matches entry cannot be marked in the preview.
    await stepTo(page, page.locator(`[data-testid="review-card"][data-finding-key="${STAKEHOLDER_KEY}"]`));
    await expect(page.getByTestId('review-locate-not-found')).toHaveText(
      'This place could not be marked in the preview.',
    );
    await expect(page.getByTestId('review-action-locate')).toHaveCount(0);

    // (g) — group 3 links out to the gap view (ruling C-1).
    await expect(page.getByTestId('review-group3-link')).toHaveAttribute('href', `/flow/${FLOW_ID}/gaps`);
    // R2-10: its number is the gaps page's — 2 open requirements, not the ATS misses.
    await expect(page.getByTestId('review-group-count-3')).toHaveText('2');
  });
});

test.describe('GB-6 — a refused "Passt so" reads the card again', () => {
  const OLD = 'fedcba9876543210';
  const NEW = '1111222233334444';
  const openCheck = (hash: string, plains: string[]) => ({
    id: 'terminal-review',
    status: 'fail',
    details_key: 'terminal-review-open',
    details_params: { count: plains.length },
    delivery_class: 'A',
    resolver: 'decide_open',
    notes: plains.map((plain, i) => ({ kind: 'finding', text: `f${i}`, plain, point: true })),
    open_points_hash: hash,
  });
  const CLEAN_KEYWORDS = { ...ATS_SHORT.keywords, present_unsupported: [] };
  const atsWith = (check: unknown) => ({ ...ATS_SHORT, keywords: CLEAN_KEYWORDS, checks: [...ATS_SHORT.checks, check] });
  const BEFORE = ['The 30 % saving in the Nordwind Logistik role reads inflated.', 'A sentence appears twice.'];
  const AFTER = [...BEFORE, 'The Kranich Systems team size is not in the profile.'];

  test('the card shows the current points after the refusal, and the next "Passt so" names them', async ({ page }) => {
    let served = atsWith(openCheck(OLD, BEFORE));
    const sent: unknown[] = [];
    await stubBackend(page, { ats: served });
    // Registered after stubBackend, so it wins: the report the page reads now.
    await page.route(`**/api/cv/${CV_ID}/ats-report`, (r) =>
      r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ report: served, review_state: null }) }),
    );
    await page.route(`**/api/cv/${CV_ID}/review/kept`, (r) => {
      const body = r.request().postDataJSON();
      sent.push(body);
      if (sent.length === 1) {
        // A re-check landed after the card was read: the server holds three points now.
        served = atsWith(openCheck(NEW, AFTER));
        return r.fulfill({
          status: 409,
          contentType: 'application/json',
          body: JSON.stringify({
            detail: { error: 'open_points_changed', message: 'x', reread: `/api/cv/${CV_ID}/ats-report` },
          }),
        });
      }
      return r.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          review_state: { walked_at: null, decisions: [{ finding_key: 'send:terminal-review', label: 'x', action: 'kept', at: 't', undo: null, basis: NEW }] },
        }),
      });
    });

    await page.goto(CV_PAGE_URL);
    // #892: the points are steps ("Point 1 of 2"), one on screen at a time — the same
    // DOM at every width, no command bar's sheet.
    const verdict = page.getByTestId('review-verdict');
    const step = page.getByTestId('review-step');
    await expect(step).toBeVisible({ timeout: 15_000 });
    await expect(verdict).toHaveText('Point 1 of 2');
    await expect(page.getByTestId('review-open-points')).toHaveCount(0);
    await step.getByTestId('review-open-points-keep').click();

    // The refusal re-read the report: the third point is a step now, and the line says so.
    await expect(verdict).toHaveText('Point 1 of 3');
    await expect(page.getByText('The open points have changed in the meantime').locator('visible=true')).toBeVisible();
    await page.getByTestId('review-step-next').click();
    await page.getByTestId('review-step-next').click();
    await expect(step).toContainText(AFTER[2]);
    await page.screenshot({ path: test.info().outputPath('refused-passt-so-card.png') });
    expect(sent[0]).toMatchObject({ finding_key: 'send:terminal-review', keep: true, basis: OLD });

    await step.getByTestId('review-open-points-keep').click();
    await expect.poll(() => sent.length).toBe(2);
    expect(sent[1]).toMatchObject({ finding_key: 'send:terminal-review', keep: true, basis: NEW });
  });
});
