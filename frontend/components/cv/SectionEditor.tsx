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

// frontend/components/cv/SectionEditor.tsx
"use client";

import { useState, useEffect, useRef, forwardRef, useImperativeHandle } from "react";
import { useTranslations } from "next-intl";
import { X } from "lucide-react";
import { GapHint } from "./GapHint";
import { SaveScopePrompt, saveScopeStorageKey } from "./SaveScopePrompt";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

interface GapHintItem {
  id: string;
  label: string;
  kind?: "claimable" | "honest";
}

interface SectionItem {
  section_id: string;
  label: string;
  content: string;
  has_override: boolean;
  gaps: GapHintItem[];
}

// L-3 = A (789:193): a certification / education entry is one line of
// positional fields joined by ENTRY_SEP (backend cv_section_editor.ENTRY_FIELDS);
// the editor shows the fields as single-line inputs. An empty line takes the
// entry off this CV.
const ENTRY_SEP = " · ";
const ENTRY_FIELDS = {
  certification: ["name", "issuing_organization", "date_obtained", "expiry_date"],
  education: ["degree", "field", "institution", "start_date", "end_date"],
} as const;
type EntryKind = keyof typeof ENTRY_FIELDS;

export function isPositionSection(sectionId: string): boolean {
  return sectionId.startsWith("position::");
}

/** The document prints its own bullet: a pasted "- " or "• " is no part of the text. */
const stripMarker = (line: string) => line.replace(/^\s*[-•*]\s+/, "");
const editable = (section: { section_id: string; content: string }) =>
  isPositionSection(section.section_id) ? section.content.split("\n").map(stripMarker).join("\n") : section.content;

function cleanBullets(text: string): string {
  return text
    .split("\n")
    .map((l) => stripMarker(l).trim())
    .filter((l) => l !== "")
    .join("\n");
}

export function entryKindOf(sectionId: string): EntryKind | null {
  const kind = sectionId.split("::")[0];
  return kind === "certification" || kind === "education" ? kind : null;
}

/** ADR-111 — a degree's bullets follow its line, one per line. */
function entryParts(content: string): { line: string; bullets: string } {
  const at = content.indexOf("\n");
  return at < 0 ? { line: content, bullets: "" } : { line: content.slice(0, at), bullets: content.slice(at + 1) };
}

/** The line break stays when the bullets are emptied: it says "none", not "unchanged". */
function entryContent(line: string, bullets: string, hadBullets: boolean): string {
  return bullets || hadBullets ? `${line}\n${bullets}` : line;
}

function splitEntry(kind: EntryKind, line: string): string[] {
  const n = ENTRY_FIELDS[kind].length;
  const parts = line.trim() ? line.split("·").map((p) => p.trim()) : [];
  const head = parts.slice(0, n - 1);
  const tail = parts.slice(n - 1).join(ENTRY_SEP);
  const out = parts.length >= n ? [...head, tail] : parts;
  while (out.length < n) out.push("");
  return out;
}

function joinEntry(values: string[]): string {
  const vals = values.map((v) => v.trim());
  while (vals.length && !vals[vals.length - 1]) vals.pop();
  return vals.join(ENTRY_SEP);
}

/** RULING N-3 (d): what "also in the profile" did, when it is not simply done. */
const PROFILE_SAVE_TOLD = ["replaced", "kept_newer", "saved_kept", "unchanged", "no_entry", "no_name", "import_running"] as const;
const PROFILE_REMOVED = [
  "grade", "thesis_title", "relevant_coursework", "bullets", "expiry_date", "credential_id", "credential_url", "other_names",
] as const;
type ProfileSaveTold = (typeof PROFILE_SAVE_TOLD)[number];

interface SectionEditorProps {
  cvId: string;
  section: SectionItem;
  onSaved: (updatedHtml: string, savedContent: string, resolvedGaps: string[]) => void;
  onUnsavedChange: (hasUnsaved: boolean) => void;
  /** 789:266 — called after "Änderung verwerfen" reset the draft: the caller returns to the list. */
  onDiscarded?: () => void;
  onAddressGap?: (gapId: string) => void;
  onEnrichProfile?: (gapId: string) => void;
  /**
   * #737 (Strawberry build 2, WP-E): the document pages render the gap
   * clusters as review groups 2 and 3 on *Prüfung* — the editor showing them a
   * second time as "Verwandte Lücken" cards is the Inhalt/Prüfung duplication
   * ADR-081 cl. 2 dissolved. `false` hides them; default `true` keeps every
   * other caller unchanged.
   */
  showGapHints?: boolean;
  /**
   * #737: the section heading is rendered by the caller (translated, once).
   * `true` keeps the editor's own heading for callers that do not render one.
   */
  showHeading?: boolean;
}

/** Imperative handle so a sibling (KaileChat) can push a suggestion into the editor. */
export interface SectionEditorHandle {
  /**
   * Load `text` into the textarea. When `autoSave` is true (the "Apply" action)
   * it saves immediately through the usual scope prompt; when false ("Edit
   * first") it leaves the text unsaved and focuses the field so the user can
   * tweak it before saving. (ADR-040-adjacent; completes the Task 11 TODO.)
   */
  injectSuggestion: (text: string, autoSave: boolean) => void;
  /**
   * #737 — save the current text without asking for a scope: the remembered
   * scope of this session when there is one, else "only this CV" (Finetuner
   * design principle 8: a free-text edit defaults to the document, never a
   * silent vault write). Used by the unsaved-change dialog's *Speichern und
   * wechseln*. Resolves `true` when the save landed (or nothing was unsaved).
   */
  saveWithDefaultScope: () => Promise<boolean>;
}

export const SectionEditor = forwardRef<SectionEditorHandle, SectionEditorProps>(
  function SectionEditor(
    { cvId, section, onSaved, onUnsavedChange, onDiscarded, onAddressGap, onEnrichProfile, showGapHints = true, showHeading = true },
    ref,
  ) {
  const t = useTranslations("cv");
  const tEdit = useTranslations("editTab");
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const bulletRefs = useRef<Array<HTMLTextAreaElement | null>>([]);
  const focusBulletRef = useRef<number | null>(null);
  const isPosition = isPositionSection(section.section_id);
  const [content, setContent] = useState(() => editable(section));
  const [savedContent, setSavedContent] = useState(() => editable(section));
  const [visibleGaps, setVisibleGaps] = useState<GapHintItem[]>(section.gaps);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [profileSave, setProfileSave] = useState<ProfileSaveTold | null>(null);
  const [profileRemoved, setProfileRemoved] = useState<(typeof PROFILE_REMOVED)[number][]>([]);
  const [profileKept, setProfileKept] = useState<string[]>([]);
  const [showPreviewStale, setShowPreviewStale] = useState(false);
  const [showScopePrompt, setShowScopePrompt] = useState(false);
  // L-3: the line before a take-out in this session, so the entry can come back.
  const [removedLine, setRemovedLine] = useState<string | null>(null);

  // Reset when section changes
  useEffect(() => {
    setContent(editable(section));
    setSavedContent(editable(section));
    setVisibleGaps(section.gaps);
    setSaveError(null);
    setProfileSave(null);
    setShowPreviewStale(false);
    setRemovedLine(null);
    onUnsavedChange(false);
  }, [section.section_id]);

  function handleContentChange(value: string) {
    setContent(value);
    setProfileSave(null);
    onUnsavedChange(value !== savedContent);
  }

  function handleCancel() {
    setContent(savedContent);
    setSaveError(null);
    onUnsavedChange(false);
    onDiscarded?.();
  }

  // Founder ruling D2-2 = A (#783 L23): an edited tailored introduction stays
  // on this CV — the backend never merges it into the profile summary, so the
  // editor never offers (or remembers) "save to profile" for it.
  const offersProfileScope = section.section_id !== "introduction";

  function handleSaveClick() {
    if (!offersProfileScope) {
      void executeSave(false);
      return;
    }
    const remembered = sessionStorage.getItem(saveScopeStorageKey());
    if (remembered !== null) {
      void executeSave(remembered === "profile");
    } else {
      setShowScopePrompt(true);
    }
  }

  // Push a Kaile suggestion into the editor (US089 handoff / Task 11). Apply →
  // save straight away (honouring any remembered scope, else prompt); Edit first
  // → load unsaved and focus for tweaking. Explicit `contentToSave` avoids the
  // stale-closure trap on the synchronous remembered-scope save.
  function injectSuggestion(text: string, autoSave: boolean) {
    setContent(text);
    onUnsavedChange(text !== savedContent);
    setSaveError(null);
    if (autoSave) {
      const remembered = sessionStorage.getItem(saveScopeStorageKey());
      if (!offersProfileScope) {
        void executeSave(false, text);
      } else if (remembered !== null) {
        void executeSave(remembered === "profile", text);
      } else {
        setShowScopePrompt(true);
      }
    } else {
      (isPosition ? bulletRefs.current[0] : textareaRef.current)?.focus();
    }
  }

  async function saveWithDefaultScope(): Promise<boolean> {
    if (content === savedContent) return true;
    const remembered = sessionStorage.getItem(saveScopeStorageKey());
    return executeSave(offersProfileScope && remembered === "profile");
  }

  useImperativeHandle(ref, () => ({ injectSuggestion, saveWithDefaultScope }));

  async function executeSave(saveToProfile: boolean, rawContent: string = content): Promise<boolean> {
    // 789:265 — a position's empty bullets are dropped on save, never stored.
    const contentToSave = isPosition ? cleanBullets(rawContent) : rawContent;
    setShowScopePrompt(false);
    setSaving(true);
    setSaveError(null);
    setProfileSave(null);
    setShowPreviewStale(false);

    try {
      const res = await fetch(
        `${API_BASE}/api/cv/${cvId}/sections/${section.section_id}`,
        {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ content: contentToSave, save_to_profile: saveToProfile }),
        }
      );

      if (!res.ok) {
        throw new Error(`Save failed: ${res.status}`);
      }

      const data: { html: string; overrides_applied: string[]; resolved_gaps: string[]; profile_save?: string | null; profile_removed?: string[]; profile_kept?: string[] } =
        await res.json();
      setProfileSave(PROFILE_SAVE_TOLD.find((s) => s === data.profile_save) ?? null);
      setProfileRemoved(PROFILE_REMOVED.filter((f) => data.profile_removed?.includes(f)));
      const fields = entryKind ? [...ENTRY_FIELDS[entryKind], "bullets"] : [];
      setProfileKept(
        fields
          .filter((f) => data.profile_kept?.includes(f))
          .map((f) => (f === "bullets" ? t("profileRemoved.bullets") : t(`entryField.${f}`))),
      );
      setSavedContent(contentToSave);
      if (isPosition) setContent((c) => (c === rawContent ? contentToSave : c));
      onUnsavedChange(false);
      // Remove resolved gaps from the visible list
      if (data.resolved_gaps?.length) {
        const resolvedSet = new Set(data.resolved_gaps);
        setVisibleGaps((prev) => prev.filter((g) => !resolvedSet.has(g.id)));
      }
      onSaved(data.html, contentToSave, data.resolved_gaps ?? []);
      return true;
    } catch {
      setSaveError(tEdit("saveFailed"));
      setShowPreviewStale(true);
      return false;
    } finally {
      setSaving(false);
    }
  }

  function handleDismissGap(gapId: string) {
    setVisibleGaps((prev) => prev.filter((g) => g.id !== gapId));
  }

  const hasUnsaved = content !== savedContent;
  const bullets = content.split("\n");

  function setBullets(next: string[]) {
    handleContentChange(next.join("\n"));
  }

  // Focus a freshly added bullet once it is rendered.
  useEffect(() => {
    if (focusBulletRef.current !== null) {
      bulletRefs.current[focusBulletRef.current]?.focus();
      focusBulletRef.current = null;
    }
  }, [content]);
  const entryKind = entryKindOf(section.section_id);
  const keptText = profileKept.length > 0 ? t("profileSave.kept_newer", { details: profileKept.join(", ") }) : null;
  const profileSaveText =
    profileSave === null
      ? null
      : profileSave === "kept_newer"
        ? keptText
        : [
            t(`profileSave.${profileSave}`, { details: profileRemoved.map((f) => t(`profileRemoved.${f}`)).join(", ") }),
            profileSave === "replaced" ? keptText : null,
          ]
            .filter(Boolean)
            .join(" ");

  async function handleRemoveEntry() {
    const before = savedContent;
    if (await executeSave(false, "")) {
      setContent("");
      setRemovedLine(before);
    }
  }

  async function handleRestoreEntry() {
    if (removedLine === null) return;
    const line = removedLine;
    if (await executeSave(false, line)) {
      setContent(line);
      setRemovedLine(null);
    }
  }

  return (
    <div className="p-3 flex flex-col gap-2">
      {showScopePrompt && (
        <SaveScopePrompt
          onConfirm={(saveToProfile) => void executeSave(saveToProfile)}
          onCancel={() => setShowScopePrompt(false)}
        />
      )}

      {showHeading && <p className="text-xs font-semibold text-neutral-dark">{section.label}</p>}

      {/* #789 (Hazelnut build 3): prose is edited in the prose font at a
          readable size — the monospace field fit ~30 characters per line.
          Phones keep the 180 px field: a taller one pushes the Save row
          behind the keyboard (OQ mobile cv-review, US228). */}
      {entryKind !== null && content.trim() === "" && savedContent.trim() === "" ? (
        <div className="flex flex-col gap-2" data-testid="section-entry-removed">
          <p className="text-sm text-on-surface-variant">{t("entryRemoved")}</p>
          {removedLine !== null && (
            <button
              type="button"
              onClick={() => void handleRestoreEntry()}
              disabled={saving}
              data-testid="section-entry-restore"
              className="self-start text-sm font-semibold text-teal underline disabled:opacity-40"
            >
              {t("entryRestore")}
            </button>
          )}
        </div>
      ) : entryKind !== null ? (
        <div className="flex flex-col gap-2" data-testid="section-entry-fields">
          {ENTRY_FIELDS[entryKind].map((field, i) => {
            const { line, bullets: entryBullets } = entryParts(content);
            const values = splitEntry(entryKind, line);
            return (
              <label key={field} className="flex flex-col gap-1 text-xs text-on-surface-variant">
                {t(`entryField.${field}`)}
                <input
                  type="text"
                  value={values[i]}
                  onChange={(e) => {
                    const next = [...values];
                    next[i] = e.target.value.replace(/·/g, "-");
                    handleContentChange(entryContent(joinEntry(next), entryBullets, savedContent.includes("\n")));
                  }}
                  data-testid={`section-entry-${field}`}
                  className="w-full font-sans text-[15px] text-on-surface border border-gray-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-teal"
                />
              </label>
            );
          })}
          {entryKind === "education" && (
            <label className="flex flex-col gap-1 text-xs text-on-surface-variant">
              {t("entryField.bullets")}
              <textarea
                rows={3}
                value={entryParts(content).bullets}
                onChange={(e) =>
                  handleContentChange(
                    entryContent(entryParts(content).line, e.target.value, savedContent.includes("\n")),
                  )
                }
                data-testid="section-entry-bullets"
                className="w-full resize-y font-sans text-[15px] text-on-surface border border-gray-200 rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-teal"
              />
            </label>
          )}
          <button
            type="button"
            onClick={() => void handleRemoveEntry()}
            disabled={saving || hasUnsaved}
            data-testid="section-entry-remove"
            className="self-start text-sm font-semibold text-critical underline disabled:opacity-40"
          >
            {t("entryRemove")}
          </button>
        </div>
      ) : isPosition ? (
        <div className="flex flex-col gap-2" data-testid="section-bullets">
          {bullets.map((bullet, i) => (
            <div key={i} className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-1 gap-y-1">
              <label htmlFor={`section-bullet-${i}`} className="col-span-2 text-[13px] font-semibold text-on-surface">
                {t("bulletField", { n: i + 1 })}
              </label>
              <textarea
                id={`section-bullet-${i}`}
                ref={(el) => {
                  bulletRefs.current[i] = el;
                }}
                rows={2}
                value={bullet}
                onChange={(e) => {
                  const next = [...bullets];
                  next[i] = e.target.value.replace(/\r?\n/g, " ");
                  setBullets(next);
                }}
                data-testid={`section-bullet-${i}`}
                className="flex-1 resize-y font-sans text-[15px] leading-relaxed text-on-surface border border-outline-variant rounded-lg px-3 py-2 focus:outline-none focus:ring-2 focus:ring-teal"
              />
              <button
                type="button"
                onClick={() => {
                  const next = bullets.filter((_, j) => j !== i);
                  setBullets(next.length ? next : [""]);
                }}
                aria-label={t("bulletRemove", { n: i + 1 })}
                data-testid={`section-bullet-remove-${i}`}
                className="mt-1.5 p-1 rounded-lg text-on-surface-variant hover:bg-surface-container"
              >
                <X className="size-4" aria-hidden="true" />
              </button>
            </div>
          ))}
          <button
            type="button"
            onClick={() => {
              focusBulletRef.current = bullets.length;
              setBullets([...bullets, ""]);
            }}
            data-testid="section-bullet-add"
            className="self-start text-sm font-semibold text-teal underline"
          >
            {t("bulletAdd")}
          </button>
        </div>
      ) : (
      <textarea
        ref={textareaRef}
        value={content}
        onChange={(e) => handleContentChange(e.target.value)}
        data-testid="section-textarea"
        placeholder={t("placeholder")}
        className="w-full min-h-[180px] md:min-h-[240px] resize-y font-sans text-[15px] leading-relaxed text-on-surface border border-gray-200 rounded-lg px-3 py-2.5 focus:outline-none focus:ring-2 focus:ring-teal"
      />
      )}

      {saveError && (
        <p className="text-xs text-critical">{saveError}</p>
      )}

      <p role="status" className="text-[13px] text-on-surface-variant empty:-mt-2" data-testid="section-profile-save">
        {profileSaveText}
      </p>

      {showPreviewStale && (
        <p className="text-xs text-warning">{t("previewStale")}</p>
      )}

      <div className="flex gap-2">
        <button
          type="button"
          onClick={handleSaveClick}
          disabled={saving || !hasUnsaved}
          data-testid="section-save"
          className="flex-1 bg-teal text-white font-semibold py-2 rounded-lg text-sm hover:opacity-90 disabled:opacity-40 transition-opacity"
        >
          {saving ? t("saving") : t("save")}
        </button>
        <button
          type="button"
          onClick={handleCancel}
          disabled={saving}
          data-testid="section-cancel"
          className="flex-1 border border-gray-300 text-gray-600 font-semibold py-2 rounded-lg text-sm hover:opacity-90 disabled:opacity-40 transition-opacity"
        >
          {t("discardChange")}
        </button>
      </div>

      {showGapHints && visibleGaps.length > 0 && (
        <div className="mt-1">
          <p className="text-xs text-gray-500 mb-1">{t("gapHints")}</p>
          {visibleGaps.map((gap) => (
            <GapHint
              key={gap.id}
              gap={gap}
              onDismiss={handleDismissGap}
              onAddressGap={onAddressGap ?? (() => {})}
              onEnrichProfile={onEnrichProfile}
            />
          ))}
        </div>
      )}
    </div>
  );
});
