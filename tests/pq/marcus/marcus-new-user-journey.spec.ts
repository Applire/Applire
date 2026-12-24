// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 Tobias Rosenbaum

import { test, expect, Page } from '@playwright/test';
import path from 'path';
import fs from 'fs';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

/**
 * Marcus — New User Journey (PQ)
 *
 * Covers the full happy path for a new Marcus-persona user:
 *   CV upload → JD analysis → gap detection → interview → CV generation
 *
 * PQ tier: requires the full Docker stack (LLM_PROVIDER=mock).
 * Run locally: docker compose -f docker-compose.yml -f docker-compose.ci.yml up -d
 *              npx playwright test --config=playwright.config.pq.ts tests/pq/marcus/marcus-new-user-journey.spec.ts
 * Run in CI:   Trigger the "PQ Tests" workflow in GitHub Actions.
 *
 * DO NOT run this file with the standard `npx playwright test` command.
 */

const CV_PATH = path.join(__dirname, '../../fixtures/profiles/sample_cv.pdf');
const JD_TEXT = fs.readFileSync(path.join(__dirname, '../../fixtures/JDs/sample_jd.txt'), 'utf-8');

// ---------------------------------------------------------------------------
// Helper: navigate to gaps page from scratch
// ---------------------------------------------------------------------------

const API_BASE = 'http://localhost:8001';

async function resetBackendState(page: Page): Promise<void> {
  // Erase all user data so each test starts from the "new user" state.
  // DELETE /api/profile keeps the stub User row (required for FK constraints)
  // but removes uploads, profiles, flows, gap analyses, and generated CVs.
  await page.request.delete(`${API_BASE}/api/profile`).catch(() => {
    // Ignore errors (e.g., nothing to delete on first run)
  });
}

async function navigateToGapsPage(page: Page): Promise<string> {
  await resetBackendState(page);
  await page.goto('/');
  await page.waitForLoadState('load');

  // Switch to "Paste Text" mode for JD and fill it in.
  // Append a unique token so each test gets a fresh job_id (flow creation is idempotent per job_id).
  const uniqueJD = `${JD_TEXT}\n\n<!-- test-run: ${Date.now()} -->`;
  await page.getByTestId('jd-mode-text').click();
  await page.getByTestId('jd-text-input').fill(uniqueJD);

  // Upload CV
  const fileInput = page.getByTestId('file-input');
  await fileInput.setInputFiles(CV_PATH);

  // Submit
  const submitButton = page.getByTestId('submit-button');
  await expect(submitButton).toBeEnabled();
  await submitButton.click();

  // Wait for gaps page
  await expect(page).toHaveURL(/\/flow\/.*\/gaps/, { timeout: 90000 });
  await expect(page.getByTestId('loading-indicator')).not.toBeVisible({ timeout: 30000 });
  await expect(page.getByTestId('gap-analysis-page')).toBeVisible();

  // Extract flowId from URL
  const url = page.url();
  const match = url.match(/\/flow\/([^/]+)\//);
  return match ? match[1] : '';
}

// ---------------------------------------------------------------------------
// Full Interview Mode (19.1, 19.2, 19.6)
// ---------------------------------------------------------------------------

test.describe('Full Interview Mode', () => {

  test('should start interview from gaps page and show first question', async ({ page }) => {
    await navigateToGapsPage(page);

    // Click "Quick Interview" button (only visible for new users with gaps)
    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No gaps present — interview button not shown');
    }
    await interviewButton.click();

    // Should navigate to interview page
    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });

    // Loading spinner should disappear
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }

    // Interview page and first question must be visible
    await expect(page.getByTestId('interview-page')).toBeVisible();
    await expect(page.getByTestId('interview-question')).toBeVisible();
    const questionText = await page.getByTestId('interview-question').textContent();
    expect(questionText?.trim().length).toBeGreaterThan(0);
  });

  test('should answer a question and receive the next question', async ({ page }) => {
    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No gaps present — interview button not shown');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }
    await expect(page.getByTestId('interview-question')).toBeVisible();

    const firstQuestion = await page.getByTestId('interview-question').textContent();

    // Type and send an answer
    const textarea = page.getByTestId('answer-textarea');
    await textarea.fill('I have 6 years of Python experience, primarily with FastAPI and async frameworks.');
    await page.getByTestId('send-button').click();

    // Spinner should show, then next question or completion should appear
    await expect(page.getByTestId('interview-question')).not.toHaveText(firstQuestion ?? '', {
      timeout: 30000,
    }).catch(() => {
      // Might have gone to completion screen — that's also valid
    });

    // Either another question OR the completion screen must be visible
    const completionVisible = await page.getByTestId('completion-screen').isVisible().catch(() => false);
    const questionVisible = await page.getByTestId('interview-question').isVisible().catch(() => false);
    expect(completionVisible || questionVisible).toBe(true);
  });

  test('shows "I\'m done" confirmation before ending early', async ({ page }) => {
    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No gaps present — interview button not shown');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }

    // Click "I'm done" button
    const doneButton = page.getByTestId('done-button');
    await expect(doneButton).toBeVisible();
    await doneButton.click();

    // Confirmation panel must appear
    await expect(page.getByTestId('done-confirm')).toBeVisible();
  });

  test('completion screen shows summary and "Generate Tailored CV" CTA', async ({ page }) => {
    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No gaps present — interview button not shown');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }

    // Fast-path: click "I'm done" and confirm end
    await page.getByTestId('done-button').click();
    await expect(page.getByTestId('done-confirm')).toBeVisible();
    // Click "End interview" button inside the confirmation
    await page.getByRole('button', { name: /End follow-up questions/i }).click();

    // Completion screen must appear
    await expect(page.getByTestId('completion-screen')).toBeVisible({ timeout: 30000 });

    // "Generate Tailored CV" CTA must be visible
    await expect(page.getByTestId('generate-cv-button')).toBeVisible();
  });

  test('"Generate Tailored CV" CTA navigates to cv page', async ({ page }) => {
    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No gaps present — interview button not shown');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }

    // End early to reach completion screen quickly
    await page.getByTestId('done-button').click();
    await expect(page.getByTestId('done-confirm')).toBeVisible();
    await page.getByRole('button', { name: /End follow-up questions/i }).click();
    await expect(page.getByTestId('completion-screen')).toBeVisible({ timeout: 30000 });

    // Click CTA
    await page.getByTestId('generate-cv-button').click();
    await expect(page).toHaveURL(/\/flow\/.*\/cv/, { timeout: 30000 });
  });

  // 19.2 — completion reason: gaps_resolved
  // R2-10: the headline follows the ONE open count — "every topic discussed"
  // while requirements stay open, "no requirement open" only at zero.
  test('completion screen shows the interview-complete headline for gaps_resolved reason', async ({ page }) => {
    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No gaps present — interview button not shown');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }
    await expect(page.getByTestId('interview-question')).toBeVisible();

    // Intercept the next message and inject a gaps_resolved completion
    await page.route('**/api/session/*/message', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          complete: true,
          reason: 'gaps_resolved',
          questions_asked: 3,
          gaps_resolved: 3,
          gaps_unresolved: [],
          completeness_score: 0.75,
          pending_conflicts: null,
        }),
      });
    });

    await page.getByTestId('answer-textarea').fill('I have extensive Python experience with FastAPI.');
    await page.getByTestId('send-button').click();

    await expect(page.getByTestId('completion-screen')).toBeVisible({ timeout: 15000 });
    await expect(page.getByRole('heading', { name: /Follow-up questions finished: (all topics covered|no requirement left open)/i })).toBeVisible();
    await expect(page.getByTestId('completion-open-count')).toBeVisible();
  });

  // 19.2 — completion reason: max_questions_reached
  test('completion screen shows "Interview Limit Reached" for max_questions_reached reason', async ({ page }) => {
    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No gaps present — interview button not shown');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }
    await expect(page.getByTestId('interview-question')).toBeVisible();

    // Intercept the next message and inject a max_questions_reached completion
    await page.route('**/api/session/*/message', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          complete: true,
          reason: 'max_questions_reached',
          questions_asked: 12,
          gaps_resolved: 4,
          gaps_unresolved: ['Docker containerisation', 'CI/CD pipelines'],
          completeness_score: 0.55,
          pending_conflicts: null,
        }),
      });
    });

    await page.getByTestId('answer-textarea').fill('I have worked with various deployment tools.');
    await page.getByTestId('send-button').click();

    await expect(page.getByTestId('completion-screen')).toBeVisible({ timeout: 15000 });
    await expect(page.getByRole('heading', { name: /Question limit reached/i })).toBeVisible();
  });

  // 19.8 — cultural sensitivity badge for category B questions
  test('category B question shows teal cultural sensitivity badge', async ({ page }) => {
    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No gaps present — interview button not shown');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }
    await expect(page.getByTestId('interview-question')).toBeVisible();

    // Badge must NOT be visible on the first question (isCategoryB starts as false)
    await expect(page.getByTestId('cultural-sensitivity-badge')).not.toBeVisible();

    // Intercept: return a next question containing the category-B trigger phrase
    await page.route('**/api/session/*/message', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          complete: false,
          question: 'Based on your background, can you confirm your experience with Kubernetes in production?',
          gaps_remaining: 2,
          pending_conflicts: null,
        }),
      });
    });

    await page.getByTestId('answer-textarea').fill('I have solid experience with container orchestration.');
    await page.getByTestId('send-button').click();

    // Badge must appear for the category B follow-up question
    await expect(page.getByTestId('cultural-sensitivity-badge')).toBeVisible({ timeout: 10000 });
  });
});

// ---------------------------------------------------------------------------
// Gap-Click Mode (19.3, 19.4, 19.11)
// ---------------------------------------------------------------------------

test.describe('Gap-Click Mode', () => {

  test('should show "Answer this gap" trigger for each gap', async ({ page }) => {
    await navigateToGapsPage(page);

    const gapsSection = page.getByTestId('gaps-section');
    if (!(await gapsSection.isVisible())) {
      test.skip(true, 'No gaps section visible — no gaps to click');
    }

    // At least one gap-click trigger must be visible
    const triggers = page.getByTestId('gap-cluster-card');
    await expect(triggers.first()).toBeVisible();
  });

  test('clicking a gap trigger shows a targeted question', async ({ page }) => {
    await navigateToGapsPage(page);

    const gapsSection = page.getByTestId('gaps-section');
    if (!(await gapsSection.isVisible())) {
      test.skip(true, 'No gaps section visible');
    }

    // ADR-089 cl. 8: only an askable card (budget left, not covered/declined) opens a session.
    const trigger = page.locator('[data-testid="gap-cluster-card"][data-askable="true"]').first();
    await expect(trigger).toBeVisible();
    await trigger.click();

    // Loading spinner for the micro-session
    // Then the question should appear
    await expect(trigger.getByTestId('gap-question')).toBeVisible({ timeout: 30000 });
    const questionText = await trigger.getByTestId('gap-question').textContent();
    expect(questionText?.trim().length).toBeGreaterThan(0);

    // Answer textarea and submit button must be visible
    await expect(trigger.getByTestId('gap-answer-textarea')).toBeVisible();
    await expect(trigger.getByTestId('gap-submit-button')).toBeVisible();
  });

  // ADR-089: an answer no longer turns the card green by itself. The turn is
  // recorded server-side; the card then either asks a follow-up inline (the
  // answer covered part of the gap), asks a confirmation, or — once the
  // micro-session completes — shows the recomputed row's coverage.
  test('answering a gap question records the turn: a follow-up inline or the server coverage', async ({ page }) => {
    await navigateToGapsPage(page);

    const gapsSection = page.getByTestId('gaps-section');
    if (!(await gapsSection.isVisible())) {
      test.skip(true, 'No gaps section visible');
    }

    const trigger = page.locator('[data-testid="gap-cluster-card"][data-askable="true"]').first();
    const clusterId = await trigger.getAttribute('data-cluster-id');
    const card = page.locator(`[data-testid="gap-cluster-card"][data-cluster-id="${clusterId}"]`);
    await card.click();

    await expect(card.getByTestId('gap-answer-textarea')).toBeVisible({ timeout: 30000 });
    const firstQuestion = (await card.getByTestId('gap-question').textContent())?.trim();

    await card.getByTestId('gap-answer-textarea').fill(
      'Yes, I have extensive experience with this technology in production environments.'
    );
    await card.getByTestId('gap-submit-button').click();

    await expect(async () => {
      const followUp = (await card.getByTestId('gap-follow-up-label').count()) > 0;
      const closed = (await card.getByTestId('gap-answer-textarea').count()) === 0;
      const nextQuestion =
        !closed &&
        (await card.getByTestId('gap-answer-textarea').inputValue()) === '' &&
        (await card.getByTestId('gap-question').textContent())?.trim() !== firstQuestion;
      expect(followUp || closed || nextQuestion).toBe(true);
    }).toPass({ timeout: 60000 });
    // Whatever happened, the card's state is the server's record.
    await expect(card).toHaveAttribute('data-coverage', /^(open|partly_covered|covered|declined)$/);
  });

  // 19.3/19.4 — match score re-animates after gap resolution
  test('match score refresh is triggered after the micro-session completes', async ({ page }) => {
    await navigateToGapsPage(page);

    const gapsSection = page.getByTestId('gaps-section');
    if (!(await gapsSection.isVisible())) {
      test.skip(true, 'No gaps section visible');
    }

    // Mock micro-session creation
    await page.route('**/api/session', async (route) => {
      if (route.request().method() === 'POST') {
        await route.fulfill({
          status: 201,
          contentType: 'application/json',
          body: JSON.stringify({
            session_id: 'mock-gap-session-score-001',
            mode: 'targeted',
            first_question: 'Can you describe your experience with this skill?',
            estimated_questions: 1,
            question: 'Can you describe your experience with this skill?',
            gaps_total: 1,
            gaps_remaining: 1,
            resumed: false,
          }),
        });
      } else {
        await route.continue();
      }
    });

    // Mock micro-session completion
    await page.route('**/api/session/*/message', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          complete: true,
          reason: 'max_questions_reached',
          questions_asked: 1,
          gaps_resolved: 1,
          gaps_unresolved: [],
          completeness_score: 0.65,
          pending_conflicts: null,
        }),
      });
    });

    // Register a request watcher for the gaps refresh (feature 19.11)
    // The mock LLM always returns 0.68, so we verify the API is called rather than checking
    // the score display value (which stays the same since mock LLM is deterministic).
    const refreshRequestPromise = page.waitForRequest(
      (req) => req.url().includes('/gaps/refresh') && req.method() === 'POST',
      { timeout: 15000 }
    );

    // Trigger gap resolution
    const trigger = page.locator('[data-testid="gap-cluster-card"][data-askable="true"]').first();
    const clusterId = await trigger.getAttribute('data-cluster-id');
    const card = page.locator(`[data-testid="gap-cluster-card"][data-cluster-id="${clusterId}"]`);
    await card.click();
    await expect(card.getByTestId('gap-answer-textarea')).toBeVisible({ timeout: 30000 });
    await card.getByTestId('gap-answer-textarea').fill('Yes, extensive production experience.');
    await card.getByTestId('gap-submit-button').click();

    // The refresh API was called (feature 19.11) and the card left the question state.
    // (The card's coverage is the refreshed row's — this mocked turn wrote no
    // record, so it is not asserted green.)
    await refreshRequestPromise;
    await expect(card.getByTestId('gap-answer-textarea')).toHaveCount(0, { timeout: 30000 });
  });

  // 19.3/19.4 — multiple gap resolution in sequence. ADR-089 cl. 8: the card's
  // state after completion is the refreshed ROW's record, and the page adopts the
  // whole row — so the refresh mock returns the real analysis with each worked
  // cluster's record set to covered.
  test('resolving multiple gaps in sequence shows each as covered from the refreshed row', async ({ page }) => {
    const flowId = await navigateToGapsPage(page);

    const gapsSection = page.getByTestId('gaps-section');
    if (!(await gapsSection.isVisible())) {
      test.skip(true, 'No gaps section visible');
    }

    const askable = page.locator('[data-testid="gap-cluster-card"][data-askable="true"]');
    const askableCount = await askable.count();
    if (askableCount < 2) {
      test.skip(true, 'Fewer than 2 askable gaps present — cannot test sequential resolution');
    }

    // The real row this page is showing — the base the refresh mock builds on.
    const flowState = await (await page.request.get(`${API_BASE}/api/flow/${flowId}/state`)).json();
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const row: any = await (await page.request.get(`${API_BASE}/api/job/${flowState.job_id}/gaps`)).json();
    const worked = new Set<string>();
    let target = '';

    // Mock micro-session creation (handles all session POSTs) — records which cluster was asked.
    await page.route('**/api/session', async (route) => {
      if (route.request().method() === 'POST') {
        target = route.request().postDataJSON()?.target_gap ?? '';
        await route.fulfill({
          status: 201,
          contentType: 'application/json',
          body: JSON.stringify({
            session_id: `mock-gap-session-multi-${target}`,
            mode: 'targeted',
            first_question: 'Can you describe your experience with this skill?',
            estimated_questions: 1,
            question: 'Can you describe your experience with this skill?',
            gaps_total: 1,
            gaps_remaining: 1,
            resumed: false,
          }),
        });
      } else {
        await route.continue();
      }
    });

    // Mock micro-session message completion (handles all message POSTs)
    await page.route('**/api/session/*/message', async (route) => {
      worked.add(target);
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          complete: true,
          reason: 'max_questions_reached',
          questions_asked: 1,
          gaps_resolved: 1,
          gaps_unresolved: [],
          completeness_score: 0.70,
          pending_conflicts: null,
          cluster_coverage: { cluster_id: target, coverage: 'covered', open_concepts: [], budget_remaining: 1 },
        }),
      });
    });

    // Mock gaps refresh: the real row, with every worked cluster's record covered.
    await page.route('**/api/job/*/gaps/refresh', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          ...row,
          // eslint-disable-next-line @typescript-eslint/no-explicit-any
          gap_clusters: (row.gap_clusters ?? []).map((c: any) =>
            worked.has(c.id)
              ? {
                  ...c,
                  gaps: [],
                  outcome: {
                    ...(c.outcome ?? { declined: [], session_ids: [] }),
                    asked: (c.outcome?.asked ?? 0) + 1,
                    covered: [...(c.gaps ?? []), ...(c.outcome?.covered ?? [])],
                  },
                  coverage: 'covered',
                  budget_remaining: Math.max((c.budget_remaining ?? 2) - 1, 0),
                  // Ruling C-1: the card's colour is its worst requirement — all green now
                  // (a declined member stays declined and never colours the card).
                  member_statuses: [
                    ...[...(c.gaps ?? []), ...(c.outcome?.covered ?? [])].map((m: string) => ({
                      member: m,
                      status: 'covered',
                    })),
                    ...(c.outcome?.declined ?? []).map((m: string) => ({ member: m, status: 'declined' })),
                  ],
                }
              : c
          ),
        }),
      });
    });

    // Resolve first gap
    await askable.first().click();
    await expect(page.getByTestId('gap-answer-textarea')).toBeVisible({ timeout: 30000 });
    await page.getByTestId('gap-answer-textarea').fill('Yes, strong experience here.');
    await page.getByTestId('gap-submit-button').click();
    await expect(page.getByTestId('gap-resolved').first()).toBeVisible({ timeout: 30000 });

    // Resolve second gap — the covered card is no longer askable, so .first() is the next one
    await expect(askable.first()).toBeVisible({ timeout: 10000 });
    await askable.first().click();
    await expect(page.getByTestId('gap-answer-textarea')).toBeVisible({ timeout: 30000 });
    await page.getByTestId('gap-answer-textarea').fill('Yes, solid background in this area too.');
    await page.getByTestId('gap-submit-button').click();

    // Both gaps should now be in the covered state — green cards (ruling C-1)
    await expect(page.getByTestId('gap-resolved')).toHaveCount(2, { timeout: 30000 });
    await expect(page.locator('[data-testid="gap-cluster-card"][data-coverage="covered"][data-tone="green"]')).toHaveCount(2);
  });
});

// ---------------------------------------------------------------------------
// Session Resume (19.5)
// ---------------------------------------------------------------------------

test.describe('Session Resume', () => {

  test('navigating back to interview page shows resume banner for active session', async ({ page }) => {
    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No interview button visible');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }

    // Answer one question so the session is *genuinely* in progress. Per issue
    // #44 the resume banner is gated on real progress (questions_asked > 1), not
    // mere session pre-existence (the onboarding overlay pre-creates a session
    // with zero answers) — so a true "resume" requires at least one answer.
    await expect(page.getByTestId('interview-question')).toBeVisible({ timeout: 30000 });
    const answer = page.getByTestId('answer-textarea');
    await answer.fill('I have 6 years of Python experience with FastAPI and async frameworks.');
    // The answer POST is the deterministic signal the question was recorded
    // (questions_asked increments server-side regardless of the next prompt).
    const answerPost = page.waitForResponse(
      (r) => /\/api\/session\/.*\/message$/.test(r.url()) && r.request().method() === 'POST',
      { timeout: 30000 },
    );
    await page.getByTestId('send-button').click();
    await answerPost;
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });

    // Extract flowId
    const url = page.url();
    const match = url.match(/\/flow\/([^/]+)\//);
    const flowId = match ? match[1] : '';
    expect(flowId).toBeTruthy();

    // Navigate away
    await page.goto('/');
    await page.waitForLoadState('load');

    // Navigate back to interview
    await page.goto(`/flow/${flowId}/interview`);
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }

    // Resume banner should appear (session has genuine in-progress work, #44).
    await expect(page.getByTestId('resume-banner')).toBeVisible({ timeout: 10000 });
  });
});

// ---------------------------------------------------------------------------
// Conflict Resolution (19.7, 19.10)
// ---------------------------------------------------------------------------

test.describe('Conflict Resolution', () => {

  test('conflict card is rendered when pending_conflicts are returned', async ({ page }) => {
    // This test verifies that IF a conflict is surfaced by the backend,
    // the ConflictCard renders with both resolution buttons.
    //
    // Because conflicts are non-deterministic (depend on profile state),
    // we inject a mock response via route interception.

    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No interview button visible');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }

    // Intercept the next message POST and inject a conflict
    await page.route('**/api/session/*/message', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          complete: false,
          question: 'Tell me more about your experience.',
          gaps_remaining: 2,
          pending_conflicts: [
            {
              conflict_id: 'test-conflict-001',
              // #604 — the shape the backend actually sends: a bare field name
              // plus the entry the dispute hangs off.
              field: 'end_date',
              old_value: '2021-06',
              new_value: '2022-03',
              entity_label: 'Software Engineer @ Acme Corp',
              section: 'work_experience',
              source: 'cv_upload',
            },
          ],
        }),
      });
    });

    // Send an answer to trigger the intercepted response
    await page.getByTestId('answer-textarea').fill('I have 5 years of relevant experience.');
    await page.getByTestId('send-button').click();

    // Conflict card must appear
    await expect(page.getByTestId('conflict-card')).toBeVisible({ timeout: 10000 });

    // #604 — and it must NAME THE ENTRY. Before this, the card read
    // "end_date: '2021-06' vs '2022-03'": it said which field was disputed but
    // never which job, the same defect #626 fixed in the Health hub and left
    // standing here because this card is fed by a second mechanism.
    const detail = (await page.getByTestId('conflict-detail').innerText()).replace(/\s+/g, ' ');
    expect(detail).toContain('Software Engineer @ Acme Corp');
    expect(detail).toContain('End date');
    expect(detail).not.toContain('end_date');
    expect(detail).toContain('2021-06');
    expect(detail).toContain('2022-03');

    // Both resolution buttons must be present
    await expect(page.getByTestId('conflict-keep-old')).toBeVisible();
    await expect(page.getByTestId('conflict-use-new')).toBeVisible();
  });

  test('clicking "Keep old" on conflict card dismisses it', async ({ page }) => {
    await navigateToGapsPage(page);

    const interviewButton = page.getByTestId('interview-button');
    if (!(await interviewButton.isVisible())) {
      test.skip(true, 'No interview button visible');
    }
    await interviewButton.click();

    await expect(page).toHaveURL(/\/flow\/.*\/interview/, { timeout: 30000 });
    await expect(page.getByTestId('interview-loading')).not.toBeVisible({ timeout: 30000 });
    // #789 — a fresh session opens on the intro before Q1; pass it when shown.
    await page.getByTestId('interview-intro-start').or(page.getByTestId('interview-question')).first().waitFor({ timeout: 30000 });
    if (await page.getByTestId('interview-intro-start').isVisible()) {
      await page.getByTestId('interview-intro-start').click();
    }

    // Inject conflict via route interception
    await page.route('**/api/session/*/message', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          complete: false,
          question: 'What was your role at Acme Corp?',
          gaps_remaining: 1,
          // #604 — deliberately the PRE-#604 shape (no entity_label/section/
          // source): an older backend behind a newer frontend must still render
          // a resolvable card, on the general heading.
          pending_conflicts: [
            {
              conflict_id: 'test-conflict-002',
              field: 'title',
              old_value: 'Software Engineer',
              new_value: 'Senior Software Engineer',
            },
          ],
        }),
      });
    });

    // Also intercept the conflict resolve endpoint
    await page.route('**/api/profile/conflicts/*/resolve', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: '{}' });
    });

    await page.getByTestId('answer-textarea').fill('I was a software engineer there.');
    await page.getByTestId('send-button').click();

    await expect(page.getByTestId('conflict-card')).toBeVisible({ timeout: 10000 });

    // Click "Keep old"
    await page.getByTestId('conflict-keep-old').click();

    // Conflict card should disappear
    await expect(page.getByTestId('conflict-card')).not.toBeVisible({ timeout: 5000 });
  });
});
