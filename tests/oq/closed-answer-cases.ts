// Copyright (C) 2026 Tobias Rosenbaum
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


/**
 * #890 (RULING small-1 = C, small-4 = A) — the question screen's closed answers,
 * the same cases on desktop and phone. page.route() stubs, no backend.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "../support/auth-fixture";
import { FLOW_ID, finalTurn, nextTurn, stubInterview } from "./interview-receipt-fixtures";

const QUESTION = "Have you run Airflow or Dagster in production?";
const RECORDED = { answer: "does_not_apply", concepts: ["Airflow", "Dagster"] };

async function open(page: Page, turn: Record<string, unknown>, stillOpen: () => string[] = () => []): Promise<Record<string, unknown>[]> {
  await stubInterview(page, turn);
  await page.route("**/api/profile/enrichment-history**", (r) =>
    r.fulfill({ status: 200, contentType: "application/json", body: "[]" }),
  );
  await page.route("**/api/session", (r) =>
    r.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        session_id: "f7630000-0000-0000-0000-0000000000b1", mode: "targeted",
        first_question: QUESTION, question: QUESTION, estimated_questions: 5, hard_ceiling: 6,
        gaps_total: 3, gaps_remaining: 3, choices: null, resumed: false, current_gap_id: "c-orch",
        addressed_gap_ids: [], questions_asked: 1, no_figure_allowed: true,
        closed_answers: ["does_not_apply", "skip"], closed_answer_concepts: ["Airflow", "Dagster"], closed_no_open: stillOpen(),
      }),
    }),
  );
  await page.route("**/api/session/*/take-back-no", (r) =>
    r.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ concept: "Airflow", remaining: ["Dagster"], asked_again: true }),
    }),
  );
  const sent: Record<string, unknown>[] = [];
  page.on("request", (r) => {
    if (/\/(message|take-back-no)$/.test(new URL(r.url()).pathname)) sent.push(r.postDataJSON());
  });
  await page.goto(`/flow/${FLOW_ID}/interview`);
  await expect(page.getByTestId("interview-question")).toHaveText(QUESTION);
  return sent;
}

export function closedAnswerCases(): void {
  test("does not apply: each noted requirement is listed and one is taken back", async ({ page }) => {
    const sent = await open(page, {
      ...nextTurn(null), closed_answers: ["skip"], closed_answer_recorded: RECORDED,
    });
    await page.getByTestId("does-not-apply-button").click();
    const items = page.getByTestId("closed-no-item");
    await expect(items).toHaveCount(2);
    await expect(page.getByTestId("interview-question")).toHaveText(/streaming pipeline/);
    await expect(page.getByTestId("closed-no-receipt")).toBeInViewport();
    await expect(page.getByTestId("does-not-apply-button")).toHaveCount(0);
    await items.first().getByRole("button", { name: "Airflow: Take back" }).click();
    await expect(items.first()).toContainText("Airflow: taken back");
    await expect(items.nth(1).getByRole("button")).toBeVisible();
    expect(sent).toEqual([
      { closed_answer: "does_not_apply", question: QUESTION },
      { concept: "Airflow" },
    ]);
  });

  test("nos in words: one line each on the next screen, with what they close (RP-1)", async ({ page }) => {
    await open(page, {
      ...nextTurn(null), closed_answers: ["skip"], denial_recorded: true,
      closed_no_open: ["Airflow", "workflow orchestration in production", "on-call duty"],
      closed_no_requirements: {
        "workflow orchestration in production": ["Operating data pipelines in production", "Dagster"],
      },
    });
    await page.getByTestId("answer-textarea").fill("No, I never ran workflows in production, and no on-call.");
    await page.getByTestId("send-button").click();
    const items = page.getByTestId("closed-no-item");
    await expect(items).toHaveCount(3);
    await expect(page.getByTestId("closed-no-requirements")).toHaveText(
      ["Not met as a result: Operating data pipelines in production, Dagster"]);
    await expect(items.nth(1)).toContainText("workflow orchestration in production");
    // Every line keeps its own way back beside it, at full touch size.
    for (let i = 0; i < 3; i++) {
      const [line, button] = [await items.nth(i).boundingBox(), await items.nth(i).getByRole("button").boundingBox()];
      expect(button!.height).toBeGreaterThanOrEqual(44);
      expect(button!.x + button!.width).toBeLessThanOrEqual(line!.x + line!.width + 1);
    }
    const width = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
    expect(width[0]).toBeLessThanOrEqual(width[1]);
  });

  test("skip: the next question follows, nothing is listed", async ({ page }) => {
    const sent = await open(page, {
      ...nextTurn(null), closed_answers: ["does_not_apply", "skip"],
      closed_answer_recorded: { answer: "skip", concepts: [] },
    });
    await page.getByTestId("skip-button").click();
    await expect(page.getByTestId("interview-question")).toHaveText(/streaming pipeline/);
    await expect(page.getByTestId("closed-no-receipt")).toHaveCount(0);
    expect(sent).toEqual([{ closed_answer: "skip", question: QUESTION }]);
  });

  test("the receipt is on the end screen when the click ended the interview", async ({ page }) => {
    await open(page, { ...finalTurn(null), closed_answer_recorded: RECORDED });
    await page.getByTestId("does-not-apply-button").click();
    await expect(page.getByTestId("completion-screen").getByTestId("closed-no-item")).toHaveCount(2);
  });

  test("the receipt survives a reload, with what can still be taken back", async ({ page }) => {
    let left: string[] = [];
    await open(page, { ...nextTurn(null), closed_answers: ["skip"], closed_answer_recorded: RECORDED }, () => left);
    await page.getByTestId("does-not-apply-button").click();
    await expect(page.getByTestId("closed-no-item")).toHaveCount(2);
    left = ["Dagster"];
    await page.reload();
    const item = page.getByTestId("closed-no-item");
    await expect(item).toHaveCount(1);
    await expect(item).toBeInViewport();
    await item.getByRole("button", { name: "Dagster: Take back" }).click();
    await expect(item).toContainText("taken back");
  });

  test("the finished interview, opened again, still lists it", async ({ page }) => {
    await page.route(`**/api/flow/${FLOW_ID}/state`, (r) =>
      r.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({
          job_id: "f7630000-0000-0000-0000-0000000000a1", current_step: "cv_generation",
          job_summary: { role_title: "Senior Data Engineer" },
          interview_summary: { session_id: "s-done", mode: "targeted", status: "complete" },
        }),
      }),
    );
    await page.route("**/api/profile/enrichment-history**", (r) =>
      r.fulfill({ status: 200, contentType: "application/json", body: "[]" }),
    );
    await page.route("**/api/session/s-done", (r) =>
      r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ closed_no_open: ["Airflow", "Dagster"] }) }),
    );
    await page.route("**/api/session/s-done/take-back-no", (r) =>
      r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ concept: "Airflow", remaining: ["Dagster"], asked_again: false }) }),
    );
    await page.goto(`/flow/${FLOW_ID}/interview`);
    const items = page.getByTestId("reopened-summary-screen").getByTestId("closed-no-item");
    await expect(items).toHaveCount(2);
    await items.first().getByRole("button", { name: "Airflow: Take back" }).click();
    await expect(items.first()).toHaveText("Airflow: taken back");
    const width = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
    expect(width[0]).toBeLessThanOrEqual(width[1]);
  });

  test("the summary is read again after a take-back on the end screen (F-2)", async ({ page }) => {
    let held = ["Airflow", "Dagster"];
    await page.route("**/api/profile/changes/summary**", (r) =>
      r.fulfill({
        status: 200, contentType: "application/json",
        body: JSON.stringify({
          session_id: "s", answers: 1, facts_total: held.length, top: [],
          groups: held.length ? [{ section: "limits", count: held.length, entities: [], preview: held, more: 0 }] : [],
          facts: held.map((text) => ({ key: text, section: "limits", kind: "limit", action: "added", text, entity_label: null, also_in: [], detail: null })),
        }),
      }),
    );
    await open(page, { ...finalTurn(null), closed_answer_recorded: RECORDED });
    await page.getByTestId("does-not-apply-button").click();
    const summary = page.getByTestId("interview-summary-section");
    await expect(summary).toContainText("Airflow, Dagster");
    held = ["Dagster"];
    await page.getByTestId("closed-no-item").first().getByRole("button").click();
    await expect(summary).toContainText("Dagster");
    await expect(summary).not.toContainText("Airflow");
  });

  test("ending with a typed answer asks first (F-7)", async ({ page }) => {
    const sent = await open(page, finalTurn(null));
    await page.getByTestId("answer-textarea").fill("I have run");
    await page.getByTestId("done-button").click();
    await page.getByTestId("done-confirm").getByRole("button").first().click();
    const dialog = page.getByTestId("edit-unsaved-dialog");
    await expect(dialog).toContainText("If you end the questions now, it is lost.");
    await page.getByTestId("edit-unsaved-stay").click();
    await expect(page.getByTestId("answer-textarea")).toHaveValue("I have run");
    expect(sent).toEqual([]);
    await page.getByTestId("done-button").click();
    await page.getByTestId("done-confirm").getByRole("button").first().click();
    await page.getByTestId("edit-unsaved-discard").click();
    await expect(page.getByTestId("completion-screen")).toBeVisible();
    expect(sent).toEqual([{ message: "done" }]);
  });

  test("no side panel; 'I'm done' is in the top bar and in reach", async ({ page }) => {
    await open(page, nextTurn(null));
    await expect(page.locator("aside [data-testid^='gap-cluster-'], [data-testid='match-gauge']")).toHaveCount(0);
    const done = page.getByTestId("topbar-action-slot").getByTestId("done-button");
    await expect(done).toBeInViewport({ ratio: 1 });
    // The step the person is on stays whole beside it (a phone's strip scrolls).
    await expect(page.locator("header [data-state='active']")).toBeInViewport({ ratio: 0.99 });
    await done.click();
    await expect(page.getByTestId("done-confirm")).toBeInViewport();
    const width = await page.evaluate(() => [document.documentElement.scrollWidth, window.innerWidth]);
    expect(width[0]).toBeLessThanOrEqual(width[1]);
  });
}
