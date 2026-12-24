// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * TF-5 (ADR-063 amended 2026-12-23) — a write to the profile was refused
 * because an import is running for it. The global fetch patch raises this
 * window event on a `409 import_in_progress` from any `/api/` call; the shell
 * shows one notice for it.
 */

export const IMPORT_IN_PROGRESS_EVENT = "applire:import-in-progress";
export const IMPORT_IN_PROGRESS_CODE = "import_in_progress";
