// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The import card's numbers come from the server, the gap view's from
 * `requirementCounts`. Both rules read the same cases: the other side is
 * `tests/unit/test_adr109_comparisons.py::test_the_numbers_are_the_gap_views`.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { requirementCounts } from "@/lib/match-utils";

const cases = JSON.parse(
  readFileSync(join(__dirname, "../../../tests/fixtures/requirement_counts.json"), "utf8"),
) as { name: string; analysis: never; total: number; covered: number; open: number }[];

describe("requirement counts, client = server", () => {
  it.each(cases)("$name", ({ analysis, total, covered, open }) => {
    const c = requirementCounts(analysis) as unknown as Record<string, number>;
    expect(c.total).toBe(total);
    expect(c.shown + c.likely).toBe(covered);
    expect(c.open).toBe(open);
  });
});
