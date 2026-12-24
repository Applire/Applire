// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * The notice-period presets (release 1, copy F). A preset is stored as TEXT in
 * the UI language of the moment, so a stored value is recognised as a preset by
 * comparing it against the label in EVERY language. These are stored data values,
 * not UI chrome; the chip captions come from `availabilityPicker.*` in the
 * catalogs (a test keeps both lists identical).
 */
export const AVAILABILITY_PRESET_IDS = [
  "immediate",
  "month1",
  "months3",
  "months3Quarter",
  "months6Quarter",
] as const;

export type AvailabilityPresetId = (typeof AVAILABILITY_PRESET_IDS)[number];

export const AVAILABILITY_PRESET_VALUES: Record<AvailabilityPresetId, { de: string; en: string }> = {
  immediate: { de: "Ab sofort", en: "Immediately" },
  month1: { de: "1 Monat zum Monatsende", en: "1 month, to month-end" },
  months3: { de: "3 Monate", en: "3 months" },
  months3Quarter: { de: "3 Monate zum Quartalsende", en: "3 months, to quarter-end" },
  months6Quarter: { de: "6 Monate zum Quartalsende", en: "6 months, to quarter-end" },
};

/** The preset a stored text equals (in either language), or null. */
export function presetForValue(value: string | null | undefined): AvailabilityPresetId | null {
  const v = (value ?? "").trim();
  if (!v) return null;
  for (const id of AVAILABILITY_PRESET_IDS) {
    const p = AVAILABILITY_PRESET_VALUES[id];
    if (p.de === v || p.en === v) return id;
  }
  return null;
}
