// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";

import de from "@/messages/de.json";
import en from "@/messages/en.json";
import { AVAILABILITY_PRESET_IDS, AVAILABILITY_PRESET_VALUES, presetForValue } from "../availability-presets";

describe("availability presets", () => {
  it("the stored values equal the chip captions in both catalogs", () => {
    for (const id of AVAILABILITY_PRESET_IDS) {
      expect(de.availabilityPicker[id]).toBe(AVAILABILITY_PRESET_VALUES[id].de);
      expect(en.availabilityPicker[id]).toBe(AVAILABILITY_PRESET_VALUES[id].en);
    }
  });

  it("recognises a label in either language, nothing else", () => {
    expect(presetForValue("Ab sofort")).toBe("immediate");
    expect(presetForValue(" 3 months ")).toBe("months3");
    expect(presetForValue("3 Monate zum Quartalsende")).toBe("months3Quarter");
    expect(presetForValue("ab 1. Mai")).toBeNull();
    expect(presetForValue("")).toBeNull();
  });
});
