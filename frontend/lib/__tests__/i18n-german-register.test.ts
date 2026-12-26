// Copyright (C) 2024-2026 Tobias Rosenbaum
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

import { describe, expect, it } from "vitest";
import de from "@/messages/de.json";
import en from "@/messages/en.json";

/**
 * Guards the two i18n defects the key-parity check structurally cannot see
 * (issue #311): a *value* that is still English, and a *register* mismatch
 * between two correctly-present keys.
 */

function flattenValues(obj: unknown, prefix = ""): Record<string, string> {
  const out: Record<string, string> = {};
  if (obj === null || typeof obj !== "object") return out;
  for (const [k, v] of Object.entries(obj)) {
    const next = prefix ? `${prefix}.${k}` : k;
    if (v !== null && typeof v === "object" && !Array.isArray(v)) {
      Object.assign(out, flattenValues(v, next));
    } else if (typeof v === "string") {
      out[next] = v;
    }
  }
  return out;
}

const deValues = flattenValues(de);
const enValues = flattenValues(en);

/**
 * BRAND.md §2.3: "Du, not Sie" — consistent across product UI. The only
 * documented exceptions are legal pages (Impressum, Datenschutzerklärung) and
 * B2B sales material; neither is served from these catalogs.
 *
 * Matches the capitalised formal pronouns only. Lowercase "sie/ihr" (third
 * person) is untouched; a sentence-initial third-person "Sie" would be a false
 * positive — rephrase rather than weaken this guard.
 */
/** Founder-approved sentences that begin with the third person plural ("sie", the
 *  answers). Pinned to the whole value: any change of the text is checked again. */
const APPROVED_THIRD_PERSON: Record<string, string> = {
  // R2-1, COPY.md #890
  "interview.startStoredBody":
    "Applire speichert sie in deinem Bewerberprofil. Sie helfen auch bei späteren Bewerbungen.",
};

const FORMAL_PRONOUNS = /\b(Sie|Ihnen|Ihr|Ihre|Ihren|Ihrem|Ihrer|Ihres)\b/;

/**
 * Keys whose German value is legitimately identical to the English one:
 * brand names, loanwords that are the normal German term, bare symbols, and
 * ICU patterns that carry no prose of their own. Anything not on this list
 * that matches its English counterpart is an untranslated string.
 */
const IDENTICAL_VALUE_ALLOWLIST = new Set([
  // Brand / product names
  "shell.appName",
  "shell.appLogoAlt",
  // Loanwords that are the ordinary German term
  "nav.dashboard",
  "shell.dashboard",
  "nav.admin",
  "cv.designTab",
  "coverLetter.designTab",
  "cv.statusHeaderMatchLabel",
  "documents.colStatus",
  "applications.details",
  "ats.detailsButton",
  "truthfulness.detailsButton",
  "profile.fieldName",
  "profile.entryEditor.currentStatusLabel",
  "profile.educationEditor.fieldInstitution",
  "profile.skillsEditor.fieldName",
  "profile.certificationsEditor.fieldName",
  "profile.projectsEditor.fieldName",
  "profile.projectsEditor.fieldUrl",
  "profile.publicationsEditor.fieldDoi",
  "profile.publicationsEditor.fieldUrl",
  "profile.publicationsEditor.typePatent",
  "profile.fieldLinkedin",
  "profile.fieldXing",
  "profile.personalInfoEditor.fieldName",
  "profile.personalInfoEditor.fieldLinkedin",
  "profile.personalInfoEditor.fieldXing",
  "coverLetter.recipientNamePlaceholder",
  "importStatus.region",
  "dashboard.jdTabUrl",
  "coverLetter.autoTag",
  "coverLetter.optionalHint",
  // E058/US300: the origin label ADR-081 cl. 2 names verbatim for group 3's
  // coarser granularity ("labels each item with its origin (`Cluster` /
  // `Begriff`)"). "Cluster" is the ordinary German term and the ADR's own word.
  "documentReview.kindCluster",
  // #626 Health-hub field labels — same two words already allowlisted for the
  // structured editors above (profile.educationEditor.fieldInstitution,
  // profile.projectsEditor.fieldUrl): identical in both languages.
  "health.fieldLabel.institution",
  "health.fieldLabel.url",
  "health.fieldLabel.position",
  "health.fieldLabel.name",
  // SG-16: the publication's identifier, already allowlisted for its editor
  // (profile.publicationsEditor.fieldDoi); the backend mirror holds the same.
  "health.fieldLabel.doi",
  // Build 7 operator copy: a pure placeholder template and two loanwords that are
  // the same word in German (nav label "Dashboard", the "Interview" chip).
  "adminAudit.detail.settingFirst",
  "adminAppearance.preview.navDashboard",
  "adminAppearance.preview.interview",
  // Strawberry W0-B COPY.md (founder gate G-1): "Administration", "Admin" and
  // "Monitoring" are the approved German words; the setup-code placeholder is
  // the code's shape, not language.
  "shell.admin",
  "shell.userMenuAdmin",
  "shell.roleAdmin",
  "auth.setupCodePlaceholder",
  // Strawberry 2b (MD-29): approved COPY.md / copy-additions values that are
  // the ordinary German word ("Name", "Admin", "Status", "Administration",
  // "Monitoring") or a symbol ("—" for a value not measured).
  "account.colName",
  "account.roleAdmin",
  "adminUsers.colStatus",
  "adminUsers.notMeasured",
  "adminNav.ariaLabel",
  "adminNav.monitoring",
  // Symbols, separators and pure ICU patterns
  // #786 L-3: "{label}: {items}" — a pure ICU pattern, one cut kind and its items.
  "cv.pageOverflowCutLine",
  "coverLetter.separator",
  "coverLetter.emDash",
  "coverLetter.breadcrumbSeparator",
  "shell.topbarSeparator",
  "shell.topbarUserInitial",
  "shell.backArrowLabel",
  "admin.schemeEditor.iconNewScheme",
  // Hazelnut b3 WP-V (V-1 receipt summary): a placeholder pair and a dash
  // attribution — no German word left to translate.
  "review.summary.entityCount",
  "review.summary.attribution",
  // #789: the match card's title is two placeholders and a middle dot;
  // "Interview" is the same word in both languages (step 4 and the intro eyebrow).
  "gaps.matchRoleAtCompany",
  // E056 UX pass: the merged target/fate chip is nothing but its two
  // placeholders and a middle dot — both halves are themselves catalog values,
  // so there is no German word left to translate here.
  "gaps.pins.chip",
  "interview.matchScorePercent",
  "cv.matchScorePercent",
  "cv.completenessPercent",
  "cv.profileChangeLog",
  "profile.changeLog",
  "dashboard.filterStatusChip",
  "review.storyLabel",
  "profileUpdate.addRole.requiredSuffix",
  // Literal confirmation token — must stay typeable as shown
  "settings.deleteToken",
  // URL example
  "quickTailor.urlPlaceholder",
  // #626 conflict headings — pure ICU placeholder patterns, no prose to translate
  "health.conflictHeadingWithEntity",
  "health.conflictHeadingGeneral",
  // #705 not-applied group heading — same pattern: "{section} ({count})" is
  // pure ICU placeholders with punctuation, no prose to translate.
  "health.notAppliedGroupHeading",
  // C2 Epic C admin (MD2-5): legit identical words, a file name and an ICU pattern
  "adminDashboard.versionTitle",
  "adminDashboard.colPerson",
  "adminAudit.filterPerson",
  "adminUsage.colPerson",
  "adminAudit.colDetail",
  "adminAudit.actorSystem",
  "adminUsage.colTotal",
  "adminSettings.sourceEnv",
  "adminAudit.detail.setting",
]);

describe("German UI register (BRAND.md §2.3)", () => {
  it("de.json addresses the user as 'du', never 'Sie'", () => {
    const offenders = Object.entries(deValues)
      .filter(([key, value]) => FORMAL_PRONOUNS.test(value) && APPROVED_THIRD_PERSON[key] !== value)
      .map(([key, value]) => `${key}: ${value}`);
    expect(offenders).toEqual([]);
  });
});

describe("German catalog completeness", () => {
  it("no de.json value is left as its untranslated English counterpart", () => {
    const offenders = Object.entries(deValues)
      .filter(([key, value]) => enValues[key] === value)
      .filter(([key]) => !IDENTICAL_VALUE_ALLOWLIST.has(key))
      .map(([key, value]) => `${key}: ${value}`);
    expect(offenders).toEqual([]);
  });

  it("the identical-value allowlist has no stale entries", () => {
    const stale = [...IDENTICAL_VALUE_ALLOWLIST].filter(
      (key) => deValues[key] === undefined || deValues[key] !== enValues[key]
    );
    expect(stale).toEqual([]);
  });
});
