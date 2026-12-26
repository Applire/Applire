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

// frontend/components/cv/ContentTab.tsx
"use client";

import { countInText, type LocateTarget } from "@/lib/locate-in-preview";
import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Pencil } from "lucide-react";
import { focusEditor, returnFocusToEditButton } from "@/lib/editor-focus";
import { useTranslations } from "next-intl";
import { SectionEditor, type SectionEditorHandle } from "./SectionEditor";
import { sectionDisplayLabel } from "./section-label";
import { KaileChat } from "./KaileChat";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8001" : "");

export interface GapHintItem {
  id: string;
  label: string;
  // #117 (ADR-019/048): "claimable" = profile-backed (write/Kaile CTAs);
  // "honest" = not evidenced in the profile (routes to profile enrichment).
  kind?: "claimable" | "honest";
}

export interface SectionItem {
  section_id: string;
  label: string;
  content: string;
  has_override: boolean;
  gaps: GapHintItem[];
  /**
   * TF-9 (2026-12-23): the heading the rendered document prints above this
   * section ("Profil" / "Profile", "Kenntnisse" / "Skills"). Set by the backend
   * for the static sections; absent on older responses.
   */
  heading?: string | null;
}



interface FlowStateSummary {
  job_summary: string | null;
  gap_summary: {
    gaps: GapHintItem[];
    sections: SectionItem[];
  } | null;
  cv_summary: { sections: SectionItem[] } | null;
}

interface ContentTabProps {
  cvId: string;
  flowSummary: FlowStateSummary | null;
  onSectionSave: (updatedHtml: string) => void;
  /**
   * `sectionLabel` (#737) names the open section, already translated, so the
   * page's unsaved-change dialog can say WHICH text would be lost.
   */
  onUnsavedChange: (hasUnsaved: boolean, sectionLabel?: string | null) => void;
  /**
   * E058/US300 (ADR-081 cl. 2). `"full"` is the pre-E058 form — the gap cards
   * AND the section list — and stays the default so existing callers and tests
   * are unchanged. `"sections"` renders the SECTION EDITOR only: on the
   * document pages the gaps are read by `lib/review-groups.ts` and rendered as
   * groups 2 and 3 of the review surface, and this component keeps the half
   * that ADR-081 moves to the *Bearbeiten* tab. Rendering both would restore
   * exactly the "Inhalt" / "Prüfung" duplication the epic exists to remove.
   */
  variant?: "full" | "sections";
  /**
   * #667 (ADR-081 cl. 3, amended 2026-09-11) — the section editor is a FOURTH
   * handle. A claimable gap card on the review surface lands the user HERE with
   * that gap preselected; this prop is how the page hands the request over.
   *
   * Carries a `nonce` rather than a bare id so clicking the SAME gap twice
   * (after navigating away and back) fires again — a bare id would be an
   * unchanged value and the effect would not run. `onPendingGapConsumed` lets
   * the page clear it, so a later re-render cannot re-open the editor by itself.
   *
   * Routing stays this component's own `handleAddressGap`: an honest gap goes
   * to profile enrichment (#117 / ADR-019 — never invite a written claim) and
   * only a claimable one opens the editor. The review surface does not get to
   * re-decide that.
   */
  pendingGap?: { gapId: string; nonce: number } | null;
  onPendingGapConsumed?: () => void;
  /**
   * ADR-090 cl. 5 — *Let me edit it* on a review finding: open the section
   * that holds the place the user was shown, nothing pre-filled. The section is
   * the one whose content holds the `placeIndex`-th place of `targets` (same
   * normalisation as *Show me where*); no match → the section list stays open.
   */
  pendingFinding?: {
    targets: LocateTarget[] | null;
    placeIndex: number;
    nonce: number;
    /** D1: the section the request names; opened before any text matching when it exists. */
    sectionId?: string | null;
  } | null;
  onPendingFindingConsumed?: () => void;
  /** #892: the section open in the editor (`null` = the list) — the preview draws its frame. */
  onActiveSectionChange?: (sectionId: string | null) => void;
}

/**
 * Drop gaps with a duplicate id. The backend maps each gap to a single section,
 * but this guards the aggregate count and the React keys against any duplicate
 * slipping through (bug 4: "16 Lücken gefunden" with repeated chips).
 */
function dedupeById(items: GapHintItem[]): GapHintItem[] {
  const seen = new Set<string>();
  return items.filter((g) => {
    if (seen.has(g.id)) return false;
    seen.add(g.id);
    return true;
  });
}

/**
 * ADR-090 cl. 5 — the section holding the `placeIndex`-th place of `targets`,
 * counted over the sections in order; falls back to the first section with any
 * place. `null` when no section holds the wording (the list stays open).
 */
export function sectionHoldingPlace(
  sections: SectionItem[],
  targets: LocateTarget[] | null,
  placeIndex: number,
): string | null {
  if (!targets || targets.length === 0) return null;
  let seen = 0;
  let first: string | null = null;
  for (const s of sections) {
    const n = countInText(s.content ?? "", targets);
    if (n === 0) continue;
    first ??= s.section_id;
    if (placeIndex < seen + n) return s.section_id;
    seen += n;
  }
  return first;
}

/**
 * #737 — the page's unsaved-change dialog acts on the open section through
 * this handle: *Speichern und wechseln* saves it (default scope, see
 * `SectionEditorHandle.saveWithDefaultScope`), *Verwerfen* drops the draft.
 */
export interface ContentTabHandle {
  saveOpenSection: () => Promise<boolean>;
  discardOpenSection: () => void;
  /** F-13 — the open section's edit button was pressed again. */
  focusEditor: () => void;
}

export const ContentTab = forwardRef<ContentTabHandle, ContentTabProps>(function ContentTab({
  cvId,
  flowSummary,
  onSectionSave,
  onUnsavedChange,
  variant = "full",
  pendingGap = null,
  onPendingGapConsumed,
  pendingFinding = null,
  onPendingFindingConsumed,
  onActiveSectionChange,
}: ContentTabProps, ref) {
  const t = useTranslations("cv");
  const tEdit = useTranslations("editTab");
  const tUnsaved = useTranslations("unsavedChanges");
  const router = useRouter();

  const sectionLabel = (section: SectionItem): string => sectionDisplayLabel(section, t);

  const [mode, setMode] = useState<"browse" | "edit">("browse");
  const [activeSectionId, setActiveSectionId] = useState<string | null>(null);
  const [preSelectedGapIds, setPreSelectedGapIds] = useState<string[]>([]);
  const [hasUnsaved, setHasUnsaved] = useState(false);
  // 789:266 — receipt line after "Änderung verwerfen" returned to the list.
  const [discardedLabel, setDiscardedLabel] = useState<string | null>(null);
  const [sections, setSections] = useState<SectionItem[]>([]);
  const [generalGaps, setGeneralGaps] = useState<GapHintItem[]>([]);
  const [sectionsLoading, setSectionsLoading] = useState(true);
  const [sectionsError, setSectionsError] = useState(false);
  // Handoff from the Kaile suggestion into the section editor (Task 11).
  const sectionEditorRef = useRef<SectionEditorHandle>(null);
  const [kaileResetKey, setKaileResetKey] = useState(0);

  // Fetch sections from the CV sections endpoint
  useEffect(() => {
    if (!cvId) return;
    setSectionsLoading(true);
    setSectionsError(false);
    fetch(`${API_BASE}/api/cv/${cvId}/sections`)
      .then((res) => {
        if (!res.ok) throw new Error("Failed");
        return res.json() as Promise<{ sections: SectionItem[]; general_gaps: GapHintItem[] }>;
      })
      .then((data) => {
        setSections(data.sections);
        setGeneralGaps(data.general_gaps);
      })
      .catch(() => setSectionsError(true))
      .finally(() => setSectionsLoading(false));
  }, [cvId]);

  // Warn before page unload when in edit mode with unsaved changes
  useEffect(() => {
    const handler = (e: BeforeUnloadEvent) => {
      if (hasUnsaved && mode === "edit") {
        e.preventDefault();
      }
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [hasUnsaved, mode]);

  // All gaps = section gaps flattened + general gaps, deduped by id
  const sectionGaps: GapHintItem[] = dedupeById(sections.flatMap((s) => s.gaps));
  const allGaps: GapHintItem[] = dedupeById([...sectionGaps, ...generalGaps]);

  const handleBrowseToEdit = useCallback(
    (sectionId: string, preselectedGaps: string[] = []) => {
      if (hasUnsaved) {
        if (!confirm(tUnsaved("title"))) {
          return;
        }
      }
      setActiveSectionId(sectionId);
      setDiscardedLabel(null);
      setPreSelectedGapIds(preselectedGaps);
      setMode("edit");
      setHasUnsaved(false);
    },
    [hasUnsaved],
  );

  const handleBackToBrowse = useCallback(() => {
    if (hasUnsaved) {
      if (!confirm(tUnsaved("title"))) {
        return;
      }
    }
    if (activeSectionId) returnFocusToEditButton(activeSectionId);
    setMode("browse");
    setActiveSectionId(null);
    setPreSelectedGapIds([]);
    setHasUnsaved(false);
    onUnsavedChange(false, null);
  }, [hasUnsaved, onUnsavedChange, activeSectionId]);

  // #117: an honest gap can only close via profile enrichment — route to the
  // profile hub instead of the CV editor (never invite a written claim).
  const handleEnrichProfile = useCallback(() => {
    router.push("/profile");
  }, [router]);

  const handleAddressGap = useCallback(
    (gapId: string) => {
      const gap =
        sections.flatMap((s) => s.gaps).find((g) => g.id === gapId) ??
        generalGaps.find((g) => g.id === gapId);
      if (gap?.kind === "honest") {
        handleEnrichProfile();
        return;
      }
      const owner = sections.find((s) => s.gaps.some((g) => g.id === gapId));
      if (owner) {
        handleBrowseToEdit(owner.section_id, [gapId]);
      }
    },
    [sections, generalGaps, handleBrowseToEdit, handleEnrichProfile],
  );

  // #667: honour a pending request from the review surface once the sections
  // have loaded. Keyed on the nonce, not the id, so the same gap can be opened
  // twice; consumed exactly once, so a later re-render cannot re-open the
  // editor behind the user's back.
  const consumedGapNonce = useRef<number | null>(null);
  useEffect(() => {
    if (!pendingGap) return;
    if (consumedGapNonce.current === pendingGap.nonce) return;
    // Wait for the section list — `handleAddressGap` resolves the gap's owning
    // section from it, and firing early would silently do nothing.
    if (sectionsLoading) return;
    consumedGapNonce.current = pendingGap.nonce;
    handleAddressGap(pendingGap.gapId);
    onPendingGapConsumed?.();
  }, [pendingGap, sectionsLoading, handleAddressGap, onPendingGapConsumed]);

  // ADR-090 cl. 5: honour *Let me edit it* once the sections have loaded.
  const consumedFindingNonce = useRef<number | null>(null);
  useEffect(() => {
    if (!pendingFinding) return;
    if (consumedFindingNonce.current === pendingFinding.nonce) return;
    if (sectionsLoading) return;
    consumedFindingNonce.current = pendingFinding.nonce;
    const named = pendingFinding.sectionId;
    const sectionId =
      named && sections.some((s) => s.section_id === named)
        ? named
        : sectionHoldingPlace(sections, pendingFinding.targets, pendingFinding.placeIndex);
    if (sectionId) handleBrowseToEdit(sectionId, []);
    onPendingFindingConsumed?.();
  }, [pendingFinding, sectionsLoading, sections, handleBrowseToEdit, onPendingFindingConsumed]);

  const handleSectionEdit = useCallback(
    (sectionId: string) => {
      handleBrowseToEdit(sectionId, []);
    },
    [handleBrowseToEdit],
  );

  // F-13 — the focus follows into the editor and, on closing, back to the page.
  const editorRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  const activeSection = sections.find((s) => s.section_id === activeSectionId) ?? null;
  const editingId = mode === "edit" ? (activeSection?.section_id ?? null) : null;
  useEffect(() => {
    onActiveSectionChange?.(editingId);
    return () => onActiveSectionChange?.(null);
  }, [editingId, onActiveSectionChange]);
  useEffect(() => {
    if (editingId) focusEditor(editorRef.current, headingRef.current);
  }, [editingId]);

  useImperativeHandle(
    ref,
    () => ({
      saveOpenSection: async () => {
        if (!sectionEditorRef.current) return true;
        return sectionEditorRef.current.saveWithDefaultScope();
      },
      discardOpenSection: () => {
        // Remounting the editor (same key trick as the Kaile reset) would keep
        // the draft; leaving edit mode drops it, which is what *Verwerfen* says.
        setMode("browse");
        setActiveSectionId(null);
        setPreSelectedGapIds([]);
        setHasUnsaved(false);
        onUnsavedChange(false, null);
      },
      focusEditor: () => focusEditor(editorRef.current, headingRef.current),
    }),
    [onUnsavedChange],
  );

  if (mode === "edit" && activeSection) {
    return (
      <div className="flex flex-col gap-4 p-3">
        <button
          type="button"
          onClick={handleBackToBrowse}
          className="text-xs text-teal underline hover:opacity-80 self-start"
          data-testid="back-to-browse"
        >
          {t("backToOverview")}
        </button>

        <h3
          ref={headingRef}
          tabIndex={-1}
          className="font-heading text-[15px] font-bold text-on-surface outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
          data-testid="edit-section-title"
        >
          {sectionLabel(activeSection)}
        </h3>

        <div ref={editorRef}>
        <SectionEditor
          key={activeSection.section_id}
          ref={sectionEditorRef}
          cvId={cvId}
          section={activeSection}
          onSaved={(html, savedContent, resolvedGaps) => {
            onSectionSave(html);
            setHasUnsaved(false);
            setSections((prev) =>
              prev.map((s) => {
                if (s.section_id !== activeSectionId) return s;
                const updated = { ...s, content: savedContent, has_override: true };
                if (resolvedGaps.length > 0) {
                  const resolvedSet = new Set(resolvedGaps);
                  return { ...updated, gaps: updated.gaps.filter((g) => !resolvedSet.has(g.id)) };
                }
                return updated;
              })
            );
          }}
          onUnsavedChange={(unsaved) => {
            setHasUnsaved(unsaved);
            onUnsavedChange(unsaved, sectionLabel(activeSection));
          }}
          onDiscarded={() => {
            // "Abbrechen" on an untouched section leaves; nothing was discarded.
            returnFocusToEditButton(activeSection.section_id);
            setDiscardedLabel(hasUnsaved ? sectionLabel(activeSection) : null);
            setMode("browse");
            setActiveSectionId(null);
            setPreSelectedGapIds([]);
            setHasUnsaved(false);
            onUnsavedChange(false, null);
          }}
          onAddressGap={handleAddressGap}
          onEnrichProfile={handleEnrichProfile}
          showHeading={false}
          // #737: on the document pages the clusters are review groups 2/3 —
          // the editor does not repeat them.
          showGapHints={variant === "full"}
        />
        </div>

        <KaileChat
          key={kaileResetKey}
          cvId={cvId}
          sectionId={activeSection.section_id}
          gaps={activeSection.gaps.filter((g) => g.kind !== "honest")}
          preSelectedGapIds={preSelectedGapIds}
          onApply={(suggestion) => {
            // Apply = drop into the editor and save straight away.
            sectionEditorRef.current?.injectSuggestion(suggestion, true);
            setKaileResetKey((k) => k + 1);
          }}
          onEditFirst={(suggestion) => {
            // Edit first = load into the editor unsaved and focus for tweaking.
            sectionEditorRef.current?.injectSuggestion(suggestion, false);
            setKaileResetKey((k) => k + 1);
          }}
          onCancel={() => setKaileResetKey((k) => k + 1)}
        />
      </div>
    );
  }

  // Browse mode
  const pluralGaps = allGaps.length !== 1;

  if (sectionsLoading) {
    return (
      <div className="flex flex-col gap-2 p-3">
        {[1, 2, 3].map((i) => (
          <div key={i} className="h-10 rounded-lg bg-gray-200 animate-pulse" />
        ))}
      </div>
    );
  }

  if (sectionsError) {
    return (
      <div className="p-4 text-center">
        <p className="text-sm text-gray-500 mb-2">{t("sectionsLoadError")}</p>
        <button
          type="button"
          onClick={() => {
            setSectionsError(false);
            setSectionsLoading(true);
            fetch(`${API_BASE}/api/cv/${cvId}/sections`)
              .then((res) => {
                if (!res.ok) throw new Error("Failed");
                return res.json() as Promise<{ sections: SectionItem[]; general_gaps: GapHintItem[] }>;
              })
              .then((data) => {
                setSections(data.sections);
                setGeneralGaps(data.general_gaps);
              })
              .catch(() => setSectionsError(true))
              .finally(() => setSectionsLoading(false));
          }}
          className="text-sm text-teal underline hover:opacity-80"
        >
          {t("retryLoad")}
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3 p-3">
      {variant === "full" && allGaps.length > 0 && (
        <>
          <div className="flex items-center gap-2">
            {/* eslint-disable-next-line formatjs/no-literal-string-in-jsx */}
            <span className="text-lg" aria-hidden="true">🤖</span>
            <p className="text-sm text-neutral-dark">
              {t("gapsFoundFor", {
                count: allGaps.length,
                label: pluralGaps ? t("gapsFoundPlural") : t("gapsFoundSingular"),
                role: flowSummary?.job_summary ?? "",
              })}
            </p>
          </div>
          <div className="flex flex-col gap-2">
            {sectionGaps.map((gap) => (
              <button
                key={gap.id}
                type="button"
                onClick={() => handleAddressGap(gap.id)}
                className="ai-card text-left text-sm cursor-pointer hover:shadow-card transition-shadow"
                data-testid="gap-card"
              >
                <span className="text-xs text-neutral-medium font-medium">{gap.label}</span>
                {gap.kind === "honest" && (
                  <span className="text-[10px] uppercase tracking-wide text-gold-dim bg-gold-container px-1.5 py-0.5 rounded-full ml-2">
                    {t("honestGapTag")}
                  </span>
                )}
              </button>
            ))}
            {generalGaps.length > 0 && (
              <>
                <p className="text-xs font-semibold text-neutral-dark mt-1">{t("generalGaps")}</p>
                {generalGaps.map((gap) => (
                  <button
                    key={gap.id}
                    type="button"
                    onClick={() => handleAddressGap(gap.id)}
                    className="ai-card text-left text-sm cursor-pointer hover:shadow-card transition-shadow"
                    data-testid="gap-card"
                  >
                    <span className="text-xs text-neutral-medium font-medium">{gap.label}</span>
                    {gap.kind === "honest" && (
                      <span className="text-[10px] uppercase tracking-wide text-gold-dim bg-gold-container px-1.5 py-0.5 rounded-full ml-2">
                        {t("honestGapTag")}
                      </span>
                    )}
                  </button>
                ))}
              </>
            )}
          </div>
          <hr className="border-neutral-medium" />
        </>
      )}

      <h4 className="text-xs font-semibold text-neutral-dark uppercase tracking-wide">
        {variant === "sections" ? tEdit("sectionsTitle") : t("sectionsEdit")}
      </h4>
      {variant === "sections" && (
        <p className="text-xs text-on-surface-variant" data-testid="edit-sections-intro">
          {tEdit("sectionsIntro")}
        </p>
      )}
      {sections.length === 0 && (
        <p className="text-xs text-gray-500">
          {t("noSections")}
        </p>
      )}
      {discardedLabel !== null && (
        <p
          role="status"
          className="text-xs text-on-surface-variant"
          data-testid="section-discarded-receipt"
        >
          {t("discardedReceipt", { section: discardedLabel })}
        </p>
      )}
      <div className="flex flex-col gap-1.5">
        {sections.map((section) => (
          <button
            key={section.section_id}
            type="button"
            onClick={() => handleSectionEdit(section.section_id)}
            data-testid={`edit-section-row-${section.section_id}`}
            className="text-left text-sm flex items-center justify-between gap-2 border-l-2 border-transparent rounded-r-lg px-3 py-2 hover:border-gold hover:bg-surface-container transition-colors"
          >
            <span className="text-neutral-darker flex-1">{sectionLabel(section)}</span>
            {variant === "sections" ? (
              // #737: no gap count here — gaps live on *Prüfung* (groups 2/3).
              // What this list says is whether the section carries YOUR edit.
              section.has_override ? (
                <span
                  className="text-[11px] font-semibold bg-surface-container-high text-primary px-2 py-0.5 rounded-full"
                  data-testid={`edit-section-edited-${section.section_id}`}
                >
                  {tEdit("editedTag")}
                </span>
              ) : null
            ) : section.gaps.length > 0 ? (
              <span className="text-xs bg-gold-container text-gold-dim px-1.5 py-0.5 rounded-full">
                {section.gaps.length}
              </span>
            ) : (
              /* eslint-disable-next-line formatjs/no-literal-string-in-jsx */
              <span className="text-xs text-success" aria-hidden="true">✓</span>
            )}
            <span className="flex items-center gap-1 text-xs font-medium text-on-surface-variant shrink-0">
              <Pencil className="size-3.5" aria-hidden="true" />
              {tEdit("editRow")}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
});
