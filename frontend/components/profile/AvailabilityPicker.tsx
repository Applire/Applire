// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

/**
 * The notice-period choice, shared by the dashboard reminder, My Profile and the
 * cover-letter form (release 1, copy F). Chips for the usual answers plus
 * "Something else …", which reveals the free-text field. A chip sets the text to
 * its label in the current UI language; a stored value equal to a preset label
 * (either language) shows that chip selected, any other value shows the text field.
 */
import { useState } from "react";
import { useTranslations } from "next-intl";

import { AVAILABILITY_PRESET_IDS, presetForValue } from "@/lib/availability-presets";

export function AvailabilityPicker({
  value,
  onChange,
  inputId,
  inputTestId = "availability-picker-input",
  testIdPrefix = "availability-picker",
  maxLength = 500,
  disabled = false,
}: {
  value: string;
  onChange: (next: string) => void;
  inputId?: string;
  inputTestId?: string;
  testIdPrefix?: string;
  maxLength?: number;
  disabled?: boolean;
}) {
  const t = useTranslations("availabilityPicker");
  const selected = presetForValue(value);
  const [otherOpen, setOtherOpen] = useState(() => value.trim() !== "" && selected === null);
  // A value that arrives later (profile prefill) and is no preset opens the text field.
  if (!otherOpen && value.trim() !== "" && selected === null) setOtherOpen(true);
  // The open text field wins over a preset match: "3 Monate zum 15." passes through
  // the preset "3 Monate" while it is typed, and the field must not vanish then.
  const showInput = otherOpen;
  const chip = (checked: boolean) =>
    `rounded-full border px-3 py-1.5 text-sm transition-colors disabled:opacity-60 ${
      checked
        ? "border-primary bg-primary font-medium text-white"
        : "border-outline-variant bg-white text-on-surface hover:bg-surface-container"
    }`;

  return (
    <div data-testid={testIdPrefix}>
      <div role="radiogroup" aria-label={t("groupLabel")} className="flex flex-wrap gap-2">
        {AVAILABILITY_PRESET_IDS.map((id) => (
          <button
            key={id}
            type="button"
            role="radio"
            aria-checked={!showInput && selected === id}
            disabled={disabled}
            data-testid={`${testIdPrefix}-${id}`}
            className={chip(!showInput && selected === id)}
            onClick={() => {
              setOtherOpen(false);
              onChange(t(id));
            }}
          >
            {t(id)}
          </button>
        ))}
        <button
          type="button"
          role="radio"
          aria-checked={showInput}
          disabled={disabled}
          data-testid={`${testIdPrefix}-other`}
          className={chip(showInput)}
          onClick={() => {
            setOtherOpen(true);
            if (!otherOpen && selected !== null) onChange("");
          }}
        >
          {t("other")}
        </button>
      </div>
      {showInput && (
        <input
          id={inputId}
          data-testid={inputTestId}
          type="text"
          autoFocus={selected === null && value.trim() === ""}
          aria-label={t("otherLabel")}
          value={value}
          maxLength={maxLength}
          disabled={disabled}
          placeholder={t("otherPlaceholder")}
          onChange={(e) => onChange(e.target.value)}
          className="mt-2 w-full rounded-md border border-outline-variant bg-white px-3 py-2 text-sm text-on-surface focus:outline-none focus:ring-2 focus:ring-primary"
        />
      )}
    </div>
  );
}
