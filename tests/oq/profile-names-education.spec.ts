// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { ADMIN_USER, test } from "../support/auth-fixture";
import { editEducation, walkReview, walkSecondNames } from "./profile-names-education-fixtures";

/** #889 / #895 in a real browser (desktop lane), in German, on the approved wording. */
test.use({ authUser: { ...ADMIN_USER, ui_language: "de" } });

test.describe("one degree in two languages, education bullets (desktop)", () => {
  test("same in two languages: receipt, swap, undo, then the level question", async ({ page }) => {
    await walkReview(page, "desktop");
  });

  test("a bullet is added to an education entry", async ({ page }) => {
    await editEducation(page, "desktop");
  });

  test("names kept from the CV in the other language can be swapped and removed", async ({ page }) => {
    await walkSecondNames(page, "desktop");
  });
});
