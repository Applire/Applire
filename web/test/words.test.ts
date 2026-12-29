// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// People told us the old Applire buried them in text. So there is a budget. If this fails, the
// answer is to say less, not to raise the number.
import assert from "node:assert/strict";
import { test } from "node:test";
import { de } from "../src/i18n/de.ts";
import { en } from "../src/i18n/en.ts";

const BUDGET = 900;

function texts(node: unknown): string[] {
  if (typeof node === "string") return [node];
  if (typeof node === "function") return [String(node(2, 3))];
  return node && typeof node === "object" ? Object.values(node).flatMap(texts) : [];
}

for (const [name, words] of Object.entries({ de, en })) {
  test(`${name} stays within its ${BUDGET} words`, () => {
    const count = texts(words).join(" ").split(/\s+/).length;
    console.log(`${name}: ${count} words`);
    assert.ok(count <= BUDGET, `${count} words`);
  });
  test(`${name} never warns, only explains`, () => {
    assert.equal(texts(words).filter((t) => /achtung|warnung|warning|!!/i.test(t)).length, 0);
  });
}

test("both languages say the same things", () => {
  const keys = (node: object, path = ""): string[] =>
    Object.entries(node).flatMap(([k, v]) => (v && typeof v === "object" ? keys(v, `${path}${k}.`) : [`${path}${k}`]));
  assert.deepEqual(keys(en).sort(), keys(de).sort());
});
