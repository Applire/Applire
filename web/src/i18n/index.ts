// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
import { createContext, useContext } from "react";
import { de, type Words } from "./de";
import { en } from "./en";

export type Locale = "de" | "en";
export const words: Record<Locale, Words> = { de, en };
export const Language = createContext<Locale>("de");

export const useLocale = () => useContext(Language);
export const useWords = () => words[useContext(Language)];

export const browserLocale = (): Locale => (navigator.language.startsWith("de") ? "de" : "en");
export type { Words };
