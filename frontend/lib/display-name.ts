// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * Display casing for a person's name (UX audit 2026-10-20: a CV headed
 * "STEFAN BRANDT" greeted the user as "Willkommen zurück, STEFAN").
 *
 * Only a token that is ENTIRELY upper-case and has more than one letter is
 * re-cased; everything else stays exactly as given ("McDonald", "von Weber",
 * "Daniel Kovač", initials like "J."). Hyphens, apostrophes and dots start a
 * new capital: ANNA-LENA → Anna-Lena, O'NEIL → O'Neil.
 */

const LETTER = /\p{L}/gu;
const SEGMENT_SPLIT = /([-'’.])/;

function isShouting(token: string): boolean {
  const letters = token.match(LETTER);
  return !!letters && letters.length > 1 && token === token.toUpperCase() && token !== token.toLowerCase();
}

function recase(token: string): string {
  return token
    .split(SEGMENT_SPLIT)
    .map((seg) => (seg.length ? seg.charAt(0).toUpperCase() + seg.slice(1).toLowerCase() : seg))
    .join("");
}

export function displayName(raw: string | null | undefined): string | null {
  const name = (raw ?? "").trim();
  if (!name) return null;
  return name
    .split(/(\s+)/)
    .map((tok) => (isShouting(tok) ? recase(tok) : tok))
    .join("");
}

// Academic and professional titles that lead a German name ("Dr. Anna Muster",
// "Prof. Dr.-Ing. Jan Kühn", "Dipl.-Kfm. Max Weber", "Dr. rer. nat. Eva Roth").
// A leading token is a title when
// it is one of these words, with or without its dot and hyphenated parts; after
// a title, the faculty parts of a doctorate ("rer.", "nat.", "med.", "h.c.")
// are skipped too. Initials such as "J." are never titles.
// "em." (emeritus) only with its dot: "Em" is a first name.
const TITLE_HEAD = /^(?:(?:dr|prof|dipl|mag|priv|pd|apl|univ|ing|lic)\.?|em\.)(-[\p{L}.()]+)*$/iu;
const DEGREE_PART = /^(?:\((?:fh|th|univ\.?)\)|(?:med|rer|nat|phil|habil|jur|iur|oec|pol|soc|dent|vet|sc|techn|theol|paed|h\.?\s?c|mult|dr)\.)$/iu;

/** The name tokens after any leading academic title; the name itself when
 *  nothing but titles is left. */
export function nameTokensWithoutTitles(raw: string | null | undefined): string[] {
  const name = displayName(raw);
  if (!name) return [];
  const tokens = name.split(/\s+/).filter(Boolean);
  let i = 0;
  let afterTitle = false;
  while (i < tokens.length - 1) {
    const tok = tokens[i];
    if (TITLE_HEAD.test(tok) || (afterTitle && DEGREE_PART.test(tok))) {
      afterTitle = true;
      i += 1;
      continue;
    }
    break;
  }
  return tokens.slice(i);
}

/** The first name token of the display name, past any academic title, or null. */
export function firstNameOf(raw: string | null | undefined): string | null {
  return nameTokensWithoutTitles(raw)[0] || null;
}
