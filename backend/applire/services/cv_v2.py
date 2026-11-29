# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""E068 / ADR-094 (draft) — CV pipeline v2: the model writes, code checks.

``CV_PIPELINE=v2`` is the default since ruling W3-7 (2026-10-18); ``CV_PIPELINE=v1``
opts out (in ``.env.example``). v1 stays byte-for-byte the 0.43 pipeline (RULING R-3).

What v2 changes, and only that (the per-step inventory is US363's,
``w1/inventory-cv.md``):

* **The writer writes the vault-sourced fields** (US364): each work entry's ``role``
  (a stored or recorded name — ADR-094 cl. 5, ruling W1-2) and ``industry_context``,
  the ``education`` rows (degree/institution as recorded names, field of study in the
  document language) and the ``languages`` rows (name and level in the document
  language). :func:`compose_v2` joins them by id; nothing is translated by code.
* **No compose-tail pen.** :func:`compose_v2` is the join by id only (contact,
  employer, dates, certifications, role figures, photo, the writer's own project
  nesting). No restore, no cap, no skill re-add/drop/dedup/re-spell, no measured-
  outcome rewrite, no project append, no language preseed.
* **The tail's detectors become checks** (US365/US366): :func:`v2_checks` runs the v1
  passes on a COPY and reports what they would have changed as
  :class:`~applire.services.reviewer.CheckFinding`s — one implementation per detector
  (ADR-066), no new heuristic. They feed the terminal review loop through
  ``review_and_refine(checks_fn=…)``; the loop never edits a draft for them.

After the last model call no code changes the document's text (ADR-094 cl. 1). The
only values code chooses are vault values chosen BY ID, and — when the model fails
to supply a field — the stored value (a block, never a rewrite of model text).
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Sequence

from applire.services.reviewer import CheckFinding
from applire.content_log import content_logger

if TYPE_CHECKING:
    from applire.schemas.cv import TailoredCVData
    from applire.services.cv_budget import BudgetResult

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

PIPELINE_V1 = "v1"
PIPELINE_V2 = "v2"

#: The terminal loop's retry budget under v2 (two corrector rounds). v1's terminal
#: budget (CV_TERMINAL_REVIEW_MAX_RETRIES, default 1) assumed the deterministic tail
#: repairs what the loop leaves; v2 has no tail, so the loop gets the drafting loop's
#: budget instead (LLM_REVIEW_MAX_RETRIES' default).
V2_TERMINAL_MAX_RETRIES = 2

#: Bound on findings per round (SF-WRITE.45 draft): enough to cover every class once,
#: never a wall of demands that starves the reviewer's own blocking issues.
MAX_FINDINGS_PER_ROUND = 8
_MAX_ITEMS_PER_FINDING = 6


def cv_pipeline() -> str:
    """``"v1"`` when ``CV_PIPELINE=v1``, else ``"v2"`` (read at call time).

    v2 is the default since ruling W3-7 (founder 2026-10-18, US368 gate re-run at
    5c2f056b); v1 stays the one-setting opt-out until its tails are deleted."""
    raw = (os.environ.get("CV_PIPELINE", PIPELINE_V2) or "").strip().lower()
    return PIPELINE_V1 if raw == PIPELINE_V1 else PIPELINE_V2


# --------------------------------------------------------------------------- #
# names: stored + recorded aliases (ADR-094 cl. 5, ruling W1-2 = B)
# --------------------------------------------------------------------------- #
def norm_name(value: object) -> str:
    """The closed, mechanical normalisation ADR-076 cl. 4 allows: unicode NFKC,
    case, whitespace, surrounding punctuation. Nothing semantic."""
    if not isinstance(value, str):
        return ""
    s = unicodedata.normalize("NFKC", value).casefold()
    s = re.sub(r"\s+", " ", s).strip()
    return s.strip(" .,;:-–—")


def recorded_names(stored: object, aliases: object) -> list[str]:
    """The stored name first, then each recorded alias, deduplicated by norm."""
    out: list[str] = []
    seen: set[str] = set()
    for v in [stored, *(aliases if isinstance(aliases, list) else [])]:
        n = norm_name(v)
        if n and n not in seen:
            seen.add(n)
            out.append(str(v).strip())
    return out


def pick_recorded(model_value: object, stored: object, aliases: object) -> tuple[str, bool]:
    """``(name, member)``: the recorded form the model chose (its recorded spelling),
    or the stored name with ``member=False`` when the model returned anything else
    (a finding; on the last round the stored name stays — a block, not a rewrite).
    An empty model value is not a choice: the stored name, ``member=True``."""
    names = recorded_names(stored, aliases)
    stored_s = str(stored or "").strip()
    n = norm_name(model_value)
    if not n:
        return stored_s, True
    for name in names:
        if norm_name(name) == n:
            return name, True
    return stored_s, False


# --------------------------------------------------------------------------- #
# carry: a later model pass must not silently drop a v2 field
# --------------------------------------------------------------------------- #
_V2_WORK_FIELDS = ("role", "company", "industry_context", "budget_managed")
_V2_TOP_FIELDS = ("education", "languages")


def carry_v2_fields(new: Any, previous: Any) -> Any:
    """Restore v2 fields a later model pass (language pass, attribution round,
    corrector) dropped, from the PREVIOUS model draft — a selection between two model
    outputs, never code-authored text. A no-op for a v1 draft (it has no such field)."""
    if not isinstance(new, dict) or not isinstance(previous, dict):
        return new
    out = dict(new)
    for key in _V2_TOP_FIELDS:
        if key in previous and key not in out:
            out[key] = copy.deepcopy(previous[key])
    prev_by_id = {
        str(w.get("id") or ""): w for w in previous.get("work") or [] if isinstance(w, dict)
    }
    if isinstance(out.get("work"), list):
        work = []
        for w in out["work"]:
            if isinstance(w, dict):
                pw = prev_by_id.get(str(w.get("id") or ""))
                if pw is not None:
                    missing = {f: pw[f] for f in _V2_WORK_FIELDS if f in pw and f not in w}
                    if missing:
                        w = {**w, **missing}
            work.append(w)
        out["work"] = work
    return out


# --------------------------------------------------------------------------- #
# place: a project's container is a vault fact (D-31, Hazelnut build 5 round 9)
# --------------------------------------------------------------------------- #
def lift_standalone_projects(prose: Any, profile_json: dict | None) -> Any:
    """Sorbet WP-Q5 (b), SF-ORACLE.35 — the inverse container move of D-31: a project
    the prose nests under a role while the vault ties it to NO position goes to the
    top-level projects list. Returns a new draft; never mutates.

    Captured (delivery 1b run 3, Katrin, rec 191): the interview created "Einführung
    der Percentage-of-Completion-Bewertung" with ``associated_experience`` null; the
    corrector nested it under w1; the delivered CV stated an employer the profile
    never recorded and the Oracle graded its bullet ``misattributed`` (stop_and_fix).
    The home is the vault's fact, so compose renders it there. Matching is by the
    project's normalised NAME against a vault project whose link is empty — and only
    when no vault project of that name is tied to a position (two same-named projects
    are never guessed apart); a name the vault does not hold stays where the model
    put it (ADR-072 cl. 5). No text authored; a byte-identical (normalised) repeat
    of a bullet already in a top-level copy is the only bullet not carried."""
    if not isinstance(prose, dict) or not isinstance(prose.get("work"), list):
        return prose
    from applire.services.ats_audit import _norm

    standalone: set[str] = set()
    tied: set[str] = set()
    for vp in (profile_json or {}).get("projects") or []:
        if not isinstance(vp, dict):
            continue
        name = _norm(str(vp.get("name") or ""))
        if not name:
            continue
        (tied if str(vp.get("associated_experience") or "").strip() else standalone).add(name)
    standalone -= tied
    if not standalone:
        return prose
    hits = [
        (wi, pi)
        for wi, w in enumerate(prose["work"]) if isinstance(w, dict)
        for pi, p in enumerate(w.get("projects") or []) if isinstance(p, dict)
        and _norm(str(p.get("name") or "")) in standalone
    ]
    if not hits:
        return prose
    out = copy.deepcopy(prose)
    top = out.get("projects") if isinstance(out.get("projects"), list) else []
    for wi, pi in hits:
        entry = out["work"][wi]
        proj = entry["projects"][pi]
        key = _norm(str(proj.get("name") or ""))
        same = next((q for q in top if isinstance(q, dict)
                     and _norm(str(q.get("name") or "")) == key), None)
        if same is None:
            top.append(proj)
        else:
            have = {_norm(b) for b in same.get("bullets") or [] if isinstance(b, str)}
            same["bullets"] = list(same.get("bullets") or []) + [
                b for b in proj.get("bullets") or [] if isinstance(b, str) and _norm(b) not in have
            ]
        logger.info("TAIL_RELOCATE (WP-Q5 b) pass=lift_standalone_projects predicate=role-nested copy "
            "of a project the vault ties to no position role_id=%r merged=%s",
            entry.get("id"), same is not None,
        )
        clog.debug(
            "TAIL_RELOCATE (WP-Q5 b) pass=lift_standalone_projects predicate=role-nested copy "
            "of a project the vault ties to no position role_id=%r project=%r merged=%s",
            entry.get("id"), proj.get("name"), same is not None,
        )
    lifted = {(wi, pi) for wi, pi in hits}
    for wi, w in enumerate(out["work"]):
        if isinstance(w, dict) and isinstance(w.get("projects"), list):
            w["projects"] = [p for pi, p in enumerate(w["projects"]) if (wi, pi) not in lifted]
    out["projects"] = top
    return out


def place_linked_projects(prose: Any, profile_json: dict | None) -> Any:
    """Put every top-level prose project the vault ties to a work entry under that
    entry — whatever slot the model used. Returns a new draft; never mutates.

    A project's home is a vault FACT (``associated_experience``), and the v2 compose is
    the join by id — but it rendered the prose's top-level ``projects`` list as is, so a
    linked project the writer put there was delivered as standalone while the reviewers,
    reading the vault, called it "the nested project under work_history index 3". The
    corrector then wrote a nested copy and kept the top-level one; the duplicate-project
    fold kept both copies' near-twin bullets, and the round cap shipped that round
    (delivery run 7, log 145 → 164 → 168: D-31). v1's ``_nest_projects`` had closed this
    container gap (#672 L100, "the LLM tailors prose; code disposes"); the v2 compose
    never ran it. This is that rule for the prose shape: a container move by name and id,
    no text authored, no bullet dropped except a byte-identical (normalised) repeat of a
    bullet already in the destination copy.

    Matching is by the project's normalised NAME against the vault, and by the vault's
    ``associated_experience`` id against the draft's work ids; a name the vault does not
    hold (a translated heading) or a link to no work entry of the draft stays where the
    model put it — never a guessed owner (ADR-072 cl. 5)."""
    prose = lift_standalone_projects(prose, profile_json)
    if not isinstance(prose, dict) or not isinstance(prose.get("projects"), list):
        return prose
    work = prose.get("work")
    if not isinstance(work, list):
        return prose
    from applire.services.ats_audit import _norm

    work_ids = {str(w.get("id") or "") for w in work if isinstance(w, dict)}
    owner_by_name: dict[str, str] = {}
    for vp in (profile_json or {}).get("projects") or []:
        if not isinstance(vp, dict):
            continue
        parent = str(vp.get("associated_experience") or "").strip()
        name = _norm(str(vp.get("name") or ""))
        if name and parent in work_ids:
            owner_by_name[name] = parent
    moves = [
        (i, owner_by_name[_norm(str(p.get("name") or ""))])
        for i, p in enumerate(prose["projects"])
        if isinstance(p, dict) and _norm(str(p.get("name") or "")) in owner_by_name
    ]
    if not moves:
        return prose
    out = copy.deepcopy(prose)
    by_id = {str(w.get("id") or ""): w for w in out["work"] if isinstance(w, dict)}
    moved_idx = set()
    for i, wid in moves:
        proj = out["projects"][i]
        entry = by_id[wid]
        nested = entry.get("projects") if isinstance(entry.get("projects"), list) else []
        same = next(
            (q for q in nested if isinstance(q, dict)
             and _norm(str(q.get("name") or "")) == _norm(str(proj.get("name") or ""))),
            None,
        )
        if same is None:
            nested.append(proj)
        else:
            have = {_norm(b) for b in same.get("bullets") or [] if isinstance(b, str)}
            same["bullets"] = list(same.get("bullets") or []) + [
                b for b in proj.get("bullets") or []
                if isinstance(b, str) and _norm(b) not in have
            ]
        entry["projects"] = nested
        moved_idx.add(i)
        logger.info("TAIL_RELOCATE (D-31) pass=place_linked_projects predicate=top-level copy "
            "of a role-tied project role_id=%r merged=%s",
            wid, same is not None,
        )
        clog.debug(
            "TAIL_RELOCATE (D-31) pass=place_linked_projects predicate=top-level copy "
            "of a role-tied project role_id=%r project=%r merged=%s",
            wid, proj.get("name"), same is not None,
        )
    out["projects"] = [p for i, p in enumerate(out["projects"]) if i not in moved_idx]
    return out


# --------------------------------------------------------------------------- #
# compose: the join by id, nothing else
# --------------------------------------------------------------------------- #
@dataclass
class ComposeNotes:
    """Facts compose_v2 established while joining — read by :func:`v2_checks`."""

    names_not_recorded: list[tuple[str, str, str, list[str]]] = field(default_factory=list)
    # (location, model value, stored value, recorded names)
    rows_not_returned: list[tuple[str, str]] = field(default_factory=list)
    # (location, what the writer should return)
    levels_code_added: list[tuple[str, str, str, list[str]]] = field(default_factory=list)
    # (location, model level, stored level, codes the vault level does not state)
    twins_settled: list[tuple[str, str, str]] = field(default_factory=list)
    # Ruling Q10-8: (skill left out, ticked term printed, "dropped" | "replaced")


#: CEFR level codes (Council of Europe). A code is a CLAIM about a tested level.
_CEFR_RE = re.compile(r"(?<![A-Za-z0-9])([ABC][12])(?![A-Za-z0-9])")


def cefr_codes_added(model_level: object, stored_level: object) -> list[str]:
    """Codes the model's level carries that the stored level does not — a fact
    (adversarial finding 7: "Fluent" delivered as "Fließend (C1)")."""
    have = set(_CEFR_RE.findall(str(stored_level or "")))
    return sorted(set(_CEFR_RE.findall(str(model_level or ""))) - have)


def cefr_codes_changed(model_level: object, stored_level: object) -> list[str]:
    """Every code on which the two levels differ — added OR dropped. A dropped code
    is an upsell too: "Learning (A2, B1 exam planned)" delivered as "Lernend (B1)"
    states a planned exam as an attained level (measured after the first fix)."""
    have = set(_CEFR_RE.findall(str(stored_level or "")))
    got = set(_CEFR_RE.findall(str(model_level or "")))
    return sorted(have ^ got)


def _by_id(rows: Any) -> dict[str, dict]:
    return {
        str(r.get("id") or ""): r for r in rows or [] if isinstance(r, dict) and r.get("id")
    }


def unique_skill_entries(skills: Sequence[str] | None) -> list[str]:
    """The skills list with every entry that is IDENTICAL to an earlier one dropped
    (NFKC, case and whitespace folded) — the first occurrence keeps its position.

    Sorbet WP-Q3 (bench 2026-11-15, base 956bad2f, luna): "Work preparation" shipped
    twice (marcus cross_de2en run 1) and "Budgetierung & Forecast" twice reached the
    terminal review (emma mixed_de run 1). Both were made by the CV language pass,
    which is told to translate a bilingual twin into the EXACT wording of its sibling
    because "the document's own dedup removes it" (prompts/review_cv_language.py) — a
    consumer v1's ``_dedup_skills`` provided and v2 dropped (ADR-094: that pass became
    a finding). The last language recheck runs after the terminal review, so no round
    sees its output. Two identical strings are one entry: an identity FACT (ADR-062
    cl. 1), not a sameness judgement — near and semantic duplicates stay the writer's
    and the corrector's (``cv.skill_duplicate``)."""
    seen: set[str] = set()
    out: list[str] = []
    for s in skills or []:
        key = " ".join(unicodedata.normalize("NFKC", str(s)).casefold().split())
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def product_module_joins(skills: Sequence[str] | None) -> list[str]:
    """MD-Q7 F3: the joined form of each product the list names beside TWO or more
    of its own modules — "SAP", "SAP PP", "SAP MM" → "SAP (PP, MM)". A module is one
    token after the product's exact name, read by the same shape as
    ``module_chip_parts`` (the Oracle's reader); a product with one extension
    ("Scrum" / "Scrum Master", "Python" / "Python 3") is never offered for joining."""
    from applire.services.oracle.matchers.grounding import module_chip_parts

    names = [str(s).strip() for s in skills or [] if isinstance(s, str) and str(s).strip()]
    folded = {" ".join(n.casefold().split()): n for n in names}
    out: list[str] = []
    for key, base in folded.items():
        mods = []
        for n in names:
            k = " ".join(n.casefold().split())
            if k.startswith(key + " "):
                tail = n.strip()[len(base):].strip()
                if module_chip_parts(f"{base} ({tail})"):
                    mods.append(tail)
        if len(mods) >= 2:
            joined = f"{base} ({', '.join(mods)})"
            if module_chip_parts(joined):
                out.append(joined)
    return out


def compose_v2(
    prose: dict,
    profile_json: dict,
    *,
    raw_profile_json: dict | None = None,
    notes: ComposeNotes | None = None,
    document_language: str | None = None,
) -> "TailoredCVData":
    """The v2 compose: join the writer's draft onto the vault BY ID (ADR-094 cl. 2).

    Vault values joined: contact, employer, dates (``assemble_tailored_cv``),
    certifications, ``team_size`` / ``budget_managed``, photo. Model values joined by
    id: work ``role`` / ``company`` (recorded names only), ``industry_context`` (only
    for a role whose vault entry states one — #229's furniture rule), education
    ``degree`` / ``institution`` (recorded names) and ``field``, language ``language``
    (recorded name or the closed DE/EN table) and ``level``. A field the model did not
    return keeps the stored value and is noted for the checks."""
    from applire.schemas.cv import TailoredCVData
    from applire.services.cv import (
        _apply_certifications,
        _apply_role_facts,
        _dedup_languages,
        assemble_tailored_cv,
    )
    from applire.services.profile.language_names import LANGUAGE_NAME_DE_EN

    from applire.utils.stray_glyphs import strip_stray_glyphs

    notes = notes if notes is not None else ComposeNotes()
    # Sorbet WP-Q3 (#835:277): a tokenizer artefact (U+FFFC) the writer emitted
    # printed as a box glyph; the composed document never carries one.
    prose = strip_stray_glyphs(prose)
    # D-31: the container of a vault-linked project is a fact, not the prose's slot.
    prose = place_linked_projects(prose, profile_json)
    tailored = TailoredCVData.model_validate(assemble_tailored_cv(prose, profile_json))
    tailored = _apply_certifications(tailored, profile_json)
    tailored = _apply_role_facts(tailored, profile_json, preseed=None)
    tailored = tailored.model_copy(update={"skills": unique_skill_entries(tailored.skills)})

    vault_work = _by_id(profile_json.get("work_experience"))
    prose_work = _by_id(prose.get("work"))
    # RULING R-2 / Q3-1 and MD-Q9 R2: a role title recorded in ONE form is the
    # writer's translation; a role with several recorded names prints one of them
    # (``role_title_is_translated``, the predicate the writer's VAULT FIELDS block
    # states too). Employer, degree and institution always keep the check.
    # The waiver holds only where the writer was told to translate: in a document whose
    # language is not the vault's own (the same predicate as its VAULT FIELDS block). In a
    # same-language document a title the vault does not record is replaced by the stored one.
    translated_roles = translated_role_ids(profile_json, document_language)
    work = []
    for i, entry in enumerate(tailored.work_history):
        v = vault_work.get(entry.id) or {}
        p = prose_work.get(entry.id) or {}
        update: dict[str, Any] = {}
        for fld, alias_key in (("role", "role_aliases"), ("company", "company_aliases")):
            picked, member = pick_recorded(p.get(fld), v.get(fld), v.get(alias_key))
            if not member and fld == "role" and str(entry.id) in translated_roles:
                # Ruling R-2 (WP3, ADR-094 cl. 5 amended 2026-11-04): a role title the
                # vault records in ONE form only is TRANSLATED by the writer when the
                # document is in another language ("Leiterin Labor-IT" -> "Head of
                # Laboratory IT"). Membership cannot decide a translation; whether it is
                # faithful and not upgraded is the reviewers' judgement (shape notes in
                # review_cv_tailoring). A title with recorded aliases keeps the check —
                # the candidate's own form in the document language is then the one to
                # pick — and employer, institution and degree always keep it.
                update[fld] = str(p.get(fld)).strip()
                continue
            update[fld] = picked
            if not member:
                notes.names_not_recorded.append(
                    (f"work {entry.id} {fld}", str(p.get(fld)), str(v.get(fld) or ""),
                     recorded_names(v.get(fld), v.get(alias_key)))
                )
        vault_industry = v.get("industry_context")
        if vault_industry:
            model_industry = p.get("industry_context")
            if isinstance(model_industry, str) and model_industry.strip():
                update["industry_context"] = model_industry.strip()
            else:
                notes.rows_not_returned.append(
                    (f"work {entry.id} industry_context",
                     "the role's industry line, in the document language")
                )
        vault_budget = v.get("budget_managed")
        if vault_budget:
            from applire.services.cv import _figures_preserved

            model_budget = p.get("budget_managed")
            if isinstance(model_budget, str) and model_budget.strip() and _figures_preserved(
                vault_budget, model_budget
            ):
                update["budget_managed"] = model_budget.strip()
            elif isinstance(model_budget, str) and model_budget.strip():
                # A figure changed in translation (SF-WRITE.44): the stored line stays.
                notes.names_not_recorded.append(
                    (f"work {entry.id} budget_managed", model_budget, str(vault_budget),
                     [str(vault_budget)])
                )
            else:
                notes.rows_not_returned.append(
                    (f"work {entry.id} budget_managed",
                     "the budget line, words in the document language, every figure unchanged")
                )
        work.append(entry.model_copy(update=update))

    vault_edu = [e for e in profile_json.get("education") or [] if isinstance(e, dict)]
    prose_edu = _by_id(prose.get("education"))
    education = []
    for e_vault, e_out in zip(vault_edu, tailored.education):
        p = prose_edu.get(str(e_vault.get("id") or ""))
        if p is None:
            notes.rows_not_returned.append(
                (f"education {e_vault.get('id')}",
                 "degree, institution and field of study, in the document language")
            )
            education.append(e_out)
            continue
        update = {}
        for fld, alias_key in (("degree", "degree_aliases"), ("institution", "institution_aliases")):
            picked, member = pick_recorded(p.get(fld), e_vault.get(fld), e_vault.get(alias_key))
            update[fld] = picked
            if not member:
                notes.names_not_recorded.append(
                    (f"education {e_vault.get('id')} {fld}", str(p.get(fld)),
                     str(e_vault.get(fld) or ""),
                     recorded_names(e_vault.get(fld), e_vault.get(alias_key)))
                )
        if e_vault.get("field"):
            fld_val = p.get("field")
            if isinstance(fld_val, str) and fld_val.strip():
                update["field"] = fld_val.strip()
            else:
                notes.rows_not_returned.append(
                    (f"education {e_vault.get('id')} field", "the field of study, in the document language")
                )
        education.append(e_out.model_copy(update=update))

    vault_lang = _dedup_languages(
        [l for l in profile_json.get("languages") or [] if isinstance(l, dict)]
    )
    prose_lang = _by_id(prose.get("languages"))
    languages = []
    for l_vault, l_out in zip(vault_lang, tailored.languages):
        p = prose_lang.get(str(l_vault.get("id") or ""))
        if p is None:
            notes.rows_not_returned.append(
                (f"languages {l_vault.get('id')}", "the language name and level, in the document language")
            )
            languages.append(l_out)
            continue
        update = {}
        stored = l_vault.get("language") or ""
        picked, member = pick_recorded(p.get("language"), stored, l_vault.get("aliases"))
        if not member:
            # The closed DE/EN language-name table is a fact (ADR-062 amended 2026-10-07).
            canon = LANGUAGE_NAME_DE_EN.get(norm_name(stored), norm_name(stored))
            if LANGUAGE_NAME_DE_EN.get(norm_name(p.get("language")), norm_name(p.get("language"))) == canon:
                picked, member = str(p.get("language")).strip(), True
        update["language"] = picked
        if not member:
            notes.names_not_recorded.append(
                (f"languages {l_vault.get('id')} language", str(p.get("language")), str(stored),
                 recorded_names(stored, l_vault.get("aliases")))
            )
        added = cefr_codes_changed(p.get("level"), l_vault.get("level"))
        if isinstance(p.get("level"), str) and p["level"].strip() and added:
            # An upsold level is not delivered: the stored level stays (a selection,
            # like a non-recorded name — ruling W1-2's disposition) and the check says why.
            notes.levels_code_added.append(
                (f"languages {l_vault.get('id')} level", p["level"].strip(),
                 str(l_vault.get("level") or ""), added)
            )
        elif isinstance(p.get("level"), str) and p["level"].strip():
            update["level"] = p["level"].strip()
        elif l_vault.get("level"):
            notes.rows_not_returned.append(
                (f"languages {l_vault.get('id')} level", "the level, in the document language")
            )
        languages.append(l_out.model_copy(update=update))

    tailored = tailored.model_copy(
        update={"work_history": work, "education": education, "languages": languages}
    )
    photo_url = ((raw_profile_json or {}).get("personal_info") or {}).get("photo_url")
    if photo_url:
        tailored = tailored.model_copy(
            update={"contact": tailored.contact.model_copy(update={"photo_url": photo_url})}
        )
    return tailored


# --------------------------------------------------------------------------- #
# checks: the v1 passes as detectors on a copy
# --------------------------------------------------------------------------- #
@dataclass
class V2CheckContext:
    profile_json: dict
    keyword_ledger: list[dict]
    job_dict: dict
    language: str
    budget: "BudgetResult | None" = None
    pins: Sequence = ()
    #: (canonical prose of the measured draft, page_count, target) — the page check
    #: fires only for the exact draft that was rendered (a fact, never an estimate).
    measured: tuple[str, int, int] | None = None
    #: MD-Q7 F2: attested quote -> canonical prose of the draft on which
    #: ``cv.scope_evidence_missing`` first named it. A later draft that still
    #: misses it gets the finding as ADVISORY — one corrector round, never a loop.
    scope_first_raised: dict[str, str] = field(default_factory=dict)


def unmentioned_identifiers(texts: Sequence[str], profile_json: dict | None) -> tuple[list[str], list[str]]:
    """786:L136 (Hazelnut build 2): the standard/regulation identifiers ("ISO 4501",
    "DIN EN 9100", "21 CFR") ``texts`` name whose digits the vault never states —
    and, as the remedy's candidates, the identifiers the vault DOES state.

    A FACT (ADR-062 cl. 1: token presence). One implementation (ADR-066): the
    Oracle's #701 predicate ``audit._unmentioned_identifiers`` over the Oracle's own
    vault index, so a draft this check passes is a draft the Oracle will not grade
    ``unbacked`` for an identifier, and vice versa. Measured before the check (H,
    build 1): 3 writer typos of the vault's "ISO 45001" in 1,219 documents, one
    delivered — the Oracle reported them, nothing prevented them."""
    if not isinstance(profile_json, dict):
        return [], []
    from applire.services.oracle.audit import _identifier_label, _unmentioned_identifiers
    from applire.services.oracle.matchers.figures import _identifier_spans
    from applire.services.oracle.matchers.vault import build_vault_index
    from applire.services.profile.reconcile.stance import exclude_unconfirmed

    try:
        # 790:61 (Hazelnut build 8, Lead O's hunk): the same claimable-only index the
        # Oracle grades with (oracle/audit.py `_vault_index`) — an UNCONFIRMED or
        # denied certification backs nothing, so its digits neither silence this
        # check nor become a remedy candidate. Idempotent for an already-filtered
        # profile (the CV path filters at generation start).
        index = build_vault_index(exclude_unconfirmed(profile_json))
    except Exception as _exc:  # noqa: BLE001 — a detector failure loses its finding only
        logger.error("identifier check: vault index failed; finding skipped (%s)", type(_exc).__name__)
        clog.debug("identifier check: vault index failed; finding skipped", exc_info=True)
        return [], []
    named: list[str] = []
    for text in texts:
        if not isinstance(text, str) or not text.strip():
            continue
        for label in _unmentioned_identifiers(text, index):
            if label not in named:
                named.append(label)
    if not named:
        return [], []
    stated: list[str] = []
    for unit in index.units:
        t = unit.text or ""
        for a, b in _identifier_spans(t):
            label = _identifier_label(t, a, b)
            if label not in stated:
                stated.append(label)
    return named, stated


def identifier_finding_text(named: Sequence[str], stated: Sequence[str]) -> str:
    """The remedy for :func:`unmentioned_identifiers` — the same words for CV and letter."""
    candidates = (
        f" The profile states: {_fmt(stated)}." if stated else " The profile states no identifier."
    )
    return (
        f"Names {_fmt(named)} — a standard or regulation identifier the candidate's profile "
        "never states (computed by code)." + candidates + " Write each identifier exactly as "
        "the profile states it, or leave it out; never shorten, re-number or invent one."
    )


def _cv_texts(composed: "TailoredCVData") -> list[str]:
    """Every model-written text of a composed CV (summary, skills, bullets, projects)."""
    texts: list[str] = [composed.summary or ""]
    texts.extend(x for x in composed.skills if isinstance(x, str))
    for w in composed.work_history:
        texts.extend(w.bullets)
        for p in w.projects:
            texts.append(p.name)
            texts.extend(p.bullets)
    for p in composed.projects:
        texts.append(p.name)
        texts.extend(p.bullets)
    return texts


def canonical(d: Any) -> str:
    return json.dumps(d, sort_keys=True, default=str, ensure_ascii=False)


def _fmt(items: Sequence[str]) -> str:
    items = list(items)
    shown = ", ".join(f"“{x}”" for x in items[:_MAX_ITEMS_PER_FINDING])
    more = len(items) - _MAX_ITEMS_PER_FINDING
    return shown + (f" (+{more} more)" if more > 0 else "")


def v2_checks(
    prose: dict,
    composed: "TailoredCVData",
    notes: ComposeNotes,
    ctx: V2CheckContext,
) -> list[CheckFinding]:
    """Every deterministic fact about one composed v2 draft, as loop findings.

    Each detector is the v1 pass itself, run on a COPY: its would-be edit is the
    finding, so the detection logic has one implementation (ADR-066) and the pen
    moves to the corrector (ADR-076 cl. 2's SIGNAL fate). Blocking = complying is
    always right; advisory = the consequence is a judgement (ADR-076 cl. 4)."""
    from applire.services import cv as cv_mod

    findings: list[CheckFinding] = []

    # 1. role budget (US365) — role bullets + nested project bullets, the count
    #    condense_to_budget uses.
    if ctx.budget is not None:
        over = []
        over_companies: list[str] = []
        for w in composed.work_history:
            rb = ctx.budget.roles.get(w.id)
            if rb is None:
                continue
            n = len(w.bullets) + sum(len(p.bullets) for p in w.projects)
            if n > rb.max_bullets:
                over.append(f"{w.id} ({w.company}): {n} bullets, budget {rb.max_bullets}")
                over_companies.append(w.company)
        if over:
            # WP-C (Sorbet invite gate; C-3 recommendation B, pending ruling): the role
            # budget stands in for the page norm (ADR-051 §3). When the rendered draft
            # is measured and fits its target, an over-budget role is a FACT for the
            # loop's judgement, not a blocking finding — measured: 12 of 24 exhausted
            # terminal loops ended on 5 own + 1 nested project bullet against a budget
            # of 5 on CVs that fit their pages, and four replays of the corrector call
            # (captured, reconciled text, project-inclusive table, a named merge pair)
            # complied 0/5, 0/5, 0/5, 1/5.
            fits = (
                ctx.measured is not None
                and ctx.measured[0] == canonical(prose)
                and ctx.measured[1] <= ctx.measured[2]
            )
            findings.append(CheckFinding(
                check="cv.role_budget",
                subjects=tuple(over_companies),
                blocking=not fits,
                text=(
                    "Over the per-role bullet budget (role + nested project bullets): "
                    + "; ".join(over)
                    + (
                        ". The rendered CV fits its page target, so this is not a cut to "
                        "make — merge two related bullets only where they repeat one theme."
                        if fits else
                        ". Swap, do not add: keep the strongest evidence for this job, merge "
                        "two related facts into one bullet, or drop the bullet with the least "
                        "evidence — never a pinned fact, and never a bullet that states a "
                        "measured result while one without such a result remains."
                        + _budget_candidates(composed, ctx)
                    )
                ),
            ))

    # 2. page length (fact only for the draft that was rendered)
    if ctx.measured is not None and ctx.measured[0] == canonical(prose):
        _, pages, target = ctx.measured
        if pages > target:
            findings.append(CheckFinding(
                check="cv.page_length",
                text=(
                    f"The rendered CV is {pages} pages; the target is {target}. Shorten "
                    "older or less relevant roles toward one strong line; keep measured "
                    "outcomes. A role keeps at least one bullet of its own, never only its "
                    "nested project."
                ),
            ))

    # 3. names (ruling W1-2) and 4. vault rows not returned (US364)
    if notes.names_not_recorded:
        parts = [
            f"{loc}: “{got}” is not a recorded name — use one of {_fmt(names)}"
            for loc, got, _stored, names in notes.names_not_recorded[:_MAX_ITEMS_PER_FINDING]
        ]
        findings.append(CheckFinding(
            check="cv.recorded_name",
            subjects=tuple(got for _loc, got, _s, _n in notes.names_not_recorded[:_MAX_ITEMS_PER_FINDING]),
            text=(
                "; ".join(parts)
                + ". Pick the recorded form that is in the document language when one "
                "exists; never translate or invent a name."
            ),
        ))
    if notes.levels_code_added:
        parts = [
            f"{loc}: “{got}” does not carry the profile's level codes as stated (“{stored}”; differs on {', '.join(codes)})"
            for loc, got, stored, codes in notes.levels_code_added[:_MAX_ITEMS_PER_FINDING]
        ]
        findings.append(CheckFinding(
            check="cv.level_code_changed",
            text=(
                "; ".join(parts)
                + ". Translate the level's words only: keep every code and qualifier the "
                "profile states, add none."
            ),
        ))
    if notes.rows_not_returned:
        parts = [f"{loc} ({what})" for loc, what in notes.rows_not_returned[:_MAX_ITEMS_PER_FINDING]]
        findings.append(CheckFinding(
            check="cv.vault_field_missing",
            text=(
                "Return these profile fields, by id, written in the document language: "
                + "; ".join(parts)
            ),
        ))

    # 3b. 786:L136: a standard/regulation identifier the vault never states (a typo
    #     of the vault's own "ISO 45001", or an invented one) — blocking: writing the
    #     identifier as the profile states it is always right.
    named, stated = unmentioned_identifiers(_cv_texts(composed), ctx.profile_json)
    if named:
        findings.append(CheckFinding(
            check="cv.identifier_not_in_profile",
            subjects=tuple(named),
            text=identifier_finding_text(named, stated),
        ))

    # 4b. C5 (ruling W1-1 r1, #234): a claimable concept the vault evidences is absent
    #     from the CV. Detection and the vault-sentence selection are v1's own
    #     (``ledger_restore.select_restore_candidates`` — ADR-066, one definition); the
    #     corrector writes the bullet. No verbatim append; on exhaustion the CV ships
    #     and the ATS ``narrative-evidence`` check reports the absence (ADR-039).
    claim = _claim_missing_findings(composed, ctx)
    findings.extend(claim)
    # 4b'. 786:289 (Hazelnut build 8): the same selection over the CV's NARRATIVE
    #     only — a claimable concept the skills list names, whose vault evidence sits
    #     in a rendered role's own lines, and that no bullet states.
    findings.extend(_skill_without_bullet_findings(composed, ctx, claim))
    # 4c. C2 (ruling W1-1 r2): a vault project neither nested nor mentioned.
    findings.extend(_project_findings(composed, ctx))
    # 4d. Sorbet WP-Q3: the posting's scale question answered by an attested vault
    #     line (ADR-070) that the role does not carry.
    findings.extend(_scope_evidence_findings(composed, ctx, canonical(prose)))
    # 4e. MD-Q7 F3: a merged chip "X (A, B)" joins only modules the vault records.
    findings.extend(_module_chip_findings(composed, ctx))

    # 5–8. the v1 skill passes as detectors — run IN v1's ORDER on one copy, so the
    #    findings describe v1's own final skills decision and can never contradict each
    #    other (v1's echo-drop removes a chip that its narrative-restore re-adds — the
    #    SF-WRITE.37 shape; measured on the first v2 smoke run, where "SLOs" was both
    #    "remove" and "add"). A chip v1 would remove and then re-add yields no finding.
    findings.extend(_skill_findings(composed, ctx, cv_mod))
    findings.extend(_summary_posting_term_findings(composed, ctx))

    # 9. a project heading with nothing under it
    empty = [
        p.name for w in composed.work_history for p in w.projects if not p.bullets
    ] + [p.name for p in composed.projects if not p.bullets]
    if empty:
        findings.append(CheckFinding(
            check="cv.empty_project",
            subjects=tuple(empty),
            text=f"Projects without a single bullet: {_fmt(empty)}. Give each one bullet or leave it out.",
        ))

    blocking = [f for f in findings if f.blocking]
    advisory = [f for f in findings if not f.blocking]
    return (blocking + advisory)[:MAX_FINDINGS_PER_ROUND]


def _scale_values(text: str, kind: str | None, *, spelled: bool = False) -> set[float]:
    """MD-Q7 F2: the scale figures ``text`` states, as parsed numbers.

    One figure instrument (ADR-066): the Oracle's ``extract_figures`` — locale-aware
    ("1.200" DE = "1,200" EN = "1200"; "90,5" = "90.5"; "1.2k" = 1200), and it reads a
    year, a percentage and a duration as their own kinds, so none of them is a scale.
    A team scope's figure is a ``number`` with a people word right after it (the
    MD-Q5 reader ``_PEOPLE_AFTER_RE``: "90 Mitarbeitende", "1,200 employees"); a
    budget's is a currency figure. ``spelled`` adds the spelled small numbers
    ("ninety employees") — on the CV side only."""
    from applire.services.oracle.matchers.figures import extract_figures, extract_spelled_figures
    from applire.services.scope_requirements import _PEOPLE_AFTER_RE, figure_currencies

    figs = list(extract_figures(text))
    if spelled:
        figs += list(extract_spelled_figures(text))
    out: set[float] = set()
    for f in figs:
        start = text.find(f.raw)
        if start < 0:
            continue
        try:
            value = float(f.value)
        except (TypeError, ValueError):
            continue
        people = f.kind == "number" and bool(_PEOPLE_AFTER_RE.match(text[start + len(f.raw):]))
        money = f.kind == "currency" or (f.kind == "number" and bool(figure_currencies(text, f.raw, start)))
        if (kind == "team_size" and people) or (kind == "budget" and money) or (
            kind not in ("team_size", "budget") and (people or money)
        ):
            out.add(value)
    return out


def _scope_evidence_findings(
    composed: "TailoredCVData", ctx: V2CheckContext, draft_key: str = ""
) -> list[CheckFinding]:
    """The ADR-070 scale line the writer was told to carry, checked on the composed CV.

    The writer's SCOPE block says: "EVERY line below is carried in its matching role
    … An 'attested in the vault' line … gets its own statement in that role, never
    dropped" (``scope_requirements.render_scope_positioning_block``, 786:242). Bench
    2026-11-15 (base 956bad2f, luna): marcus' deputy cover of the whole site ("rund 90
    Mitarbeitende", the closest answer to the posting's ~120) was never drafted in 4 of
    6 CVs while every letter stated it — category C, the rule is clear and fails.

    Facts, not judgement (ADR-062 cl. 1), MD-Q7 F2:
    - the scale figure is the attested quote's largest figure OF THE BAR'S KIND
      (``_scale_values``: a headcount next to a people word, or a currency; never a
      year, a percentage or a duration), compared as a parsed number;
    - it is satisfied by one bullet of the owning role (or of its nested projects)
      that states the same number with the same kind of unit;
    - the owning role is the entry ``verify_attested_evidence`` resolved (the
      ledger's ``attested.entry`` label), the first entry holding the quote after;
    - it blocks ONCE: a later draft that still misses a quote gets the finding as
      advisory (``ctx.scope_first_raised``), so no CV exhausts its rounds on it.
    A quote with no figure of the bar's kind yields no finding."""
    from applire.services.scope_requirements import _norm_quote, _work_entry_label

    work = {w.id: w for w in composed.work_history}
    parts: list[str] = []
    subjects: list[str] = []
    blocking = False
    for e in ctx.keyword_ledger or []:
        if not isinstance(e, dict) or e.get("status") != "partial":
            continue
        bar = e.get("bar") or {}
        att = bar.get("attested")
        if not isinstance(att, dict) or not att.get("quote"):
            continue
        quote = str(att["quote"])
        kind = bar.get("kind") if bar.get("kind") in ("team_size", "budget") else None
        scale = _scale_values(quote, kind)
        if not scale:
            continue
        target = max(scale)
        qn = _norm_quote(quote)
        holders = [
            w for w in ctx.profile_json.get("work_experience") or []
            if isinstance(w, dict) and any(
                isinstance(b, str) and qn and qn in _norm_quote(b)
                for k in ("responsibilities", "achievements") for b in (w.get(k) or [])
            )
        ]
        cited = str(att.get("entry") or "")
        holders.sort(key=lambda w: 0 if _work_entry_label(w) == cited else 1)
        owner = holders[0] if holders else None
        if owner is None or str(owner.get("id")) not in work:
            continue
        w = work[str(owner.get("id"))]
        bullets = list(w.bullets) + [b for p in w.projects for b in p.bullets]
        if any(target in _scale_values(b, kind, spelled=True) for b in bullets):
            continue
        parts.append(
            f"the profile attests, under {w.id} ({w.company}): “{quote}” "
            f"({att.get('unit') or 'scale evidence'})"
        )
        # The quote, never the ledger concept: the concept label carries the posting's
        # own figure ("Team scope ~120"), which no candidate-facing line may show (ADR-070).
        subjects.append(quote)
        first = ctx.scope_first_raised.setdefault(quote, draft_key)
        if first == draft_key:
            blocking = True
    if not parts:
        return []
    return [CheckFinding(
        check="cv.scope_evidence_missing",
        blocking=blocking,
        subjects=tuple(subjects),
        text=(
            "The posting asks for a scale the candidate answers with an attested line the CV "
            "leaves out — " + "; ".join(parts[:_MAX_ITEMS_PER_FINDING]) + ". State it in that "
            "role as its own statement in the document language, every figure unchanged and "
            "framed exactly as the profile frames it (a cover, a period, a deputy role stays "
            "one); it is a different fact from the team size beside it, and the letter states "
            "it. If the role is at its bullet budget, replace its weakest bullet."
        ),
    )]


def _module_chip_findings(composed: "TailoredCVData", ctx: V2CheckContext) -> list[CheckFinding]:
    """MD-Q7 F3 / MD-Q9 R5 (Sorbet quality-1): every module inside a merged skills
    chip "X (A, B)" (``module_chip_parts``) is a skill the vault records under its
    own base, "X A" — the Oracle's own reader (``module_backing``, the arm
    ``ground_skill_claim`` uses for the chip).
    A module that is not is an invented skill on page one ("SAP (PP, MM)" over a vault
    holding only "SAP" and "SAP MM"): a blocking FACT (ADR-062 cl. 1). The corrector
    can always meet it — list only the recorded modules, or the product alone."""
    from applire.services.keyword_ledger import claimable_surface_form_groups
    from applire.services.oracle.matchers.grounding import ground_skill_claim, module_backing, module_chip_parts
    from applire.services.oracle.matchers.vault import build_vault_index

    chips = [(s, module_chip_parts(s)) for s in composed.skills if isinstance(s, str)]
    chips = [(s, parts) for s, parts in chips if parts]
    if not chips:
        return []
    try:
        index = build_vault_index(ctx.profile_json)
        forms = claimable_surface_form_groups(ctx.keyword_ledger or [])
    except Exception as _exc:  # noqa: BLE001 — a check must never fail the loop
        logger.error("module chip check: vault index failed; no finding (%s)", type(_exc).__name__)
        clog.debug("module chip check: vault index failed; no finding", exc_info=True)
        return []

    def backed(name: str) -> bool:
        return ground_skill_claim(name, index, forms) is not None

    bad: list[tuple[str, list[str]]] = []
    for chip, parts in chips:
        if backed(chip):
            continue
        # MD-Q9 R5: a module counts only under its own base ("X A" in the vault)
        missing = [m for b, m in parts if module_backing(b, m, index) is None]
        if missing:
            bad.append((chip, missing))
    if not bad:
        return []
    return [CheckFinding(
        check="cv.skill_module_unbacked",
        subjects=tuple(chip for chip, _m in bad[:_MAX_ITEMS_PER_FINDING]),
        text=(
            "Skills entries that join a module the profile does not record: "
            + "; ".join(f"“{chip}” — {_fmt(missing)} is not in the profile" for chip, missing in bad[:_MAX_ITEMS_PER_FINDING])
            + ". List only the modules the profile records, or the product alone; never add a module."
        ),
    )]


def _claim_missing_findings(composed: "TailoredCVData", ctx: V2CheckContext) -> list[CheckFinding]:
    """C5 as a finding: what ``_restore_ledger_bullets`` would append verbatim becomes
    one blocking finding naming the concept, the vault sentence and the role id."""
    if not ctx.keyword_ledger:
        return []
    from applire.services.ledger_restore import select_restore_candidates

    try:
        candidates = select_restore_candidates(
            composed.model_dump(mode="json"), ctx.profile_json, ctx.keyword_ledger, ctx.budget,
        )
    except Exception as _exc:  # noqa: BLE001 — a detector failure loses its finding only
        logger.error("v2 check detector select_restore_candidates raised; finding skipped (%s)", type(_exc).__name__)
        clog.debug("v2 check detector select_restore_candidates raised; finding skipped", exc_info=True)
        return []
    companies = {w.id: w.company for w in composed.work_history}

    def _carrying_phrase(c) -> str:
        """786:241: the surface form the vault sentence itself carries — the
        phrase that satisfies this check in running text (the label alone was
        pasted capitalised mid-sentence: "Provided Backend service operations")."""
        from applire.services.ats_audit import _norm, surface_present

        vb = _norm(c.vault_text)
        for e in ctx.keyword_ledger or []:
            if not isinstance(e, dict) or e.get("concept") != c.concept:
                continue
            for f in e.get("surface_forms") or []:
                if f and f != c.concept and surface_present(f, vb):
                    return f
        return ""

    parts = []
    for eid, cands in candidates.items():
        for c in cands:
            phrase = _carrying_phrase(c)
            parts.append(
                f"claimable concept “{c.concept}” is absent from the CV — the vault says: "
                f"“{c.vault_text}”, under {eid} ({companies.get(eid, '')})"
                + (f"; the vault's own phrase “{phrase}” carries it" if phrase else "")
            )
    if not parts:
        return []
    return [CheckFinding(
        check="cv.claim_missing",
        subjects=tuple(dict.fromkeys(c.concept for cands in candidates.values() for c in cands)),
        text=(
            "; ".join(parts[:_MAX_ITEMS_PER_FINDING])
            + (f" (+{len(parts) - _MAX_ITEMS_PER_FINDING} more)" if len(parts) > _MAX_ITEMS_PER_FINDING else "")
            + ". Write each into that role as one bullet in the document language, stating "
            "what the vault sentence says the candidate did, in ordinary running text (the "
            "vault's own phrase, where one is named, carries the concept): the quoted concept "
            "name is a label, not a phrase to paste — never insert it capitalised "
            "mid-sentence (786:241); "
            "if the role is at its bullet budget, replace its weakest bullet instead of adding."
        ),
    )]


#: 786:289: the share of a vault sentence's content tokens one bullet must carry for the
#: sentence to count as restated. Measured on the 11 concept cases the first version
#: raised on the captured luna drafts (ux-audit-3, b6 delivery): the 4 true omissions
#: share <= 0.25 with every bullet of their role, the restated ones >= 0.5 (or carry
#: every figure of the sentence) — 0.4 sits in the gap.
RESTATED_TOKEN_SHARE = 0.4
#: GB-16 (re-probe efc9890c): the content tokens of a GERMAN vault sentence — its function
#: words are no content, and counted they kept a role that restates the sentence in English
#: below the share ("werden", "sodass" … in the denominator). Closed list.
_GERMAN_FUNCTION_WORDS = frozenset({
    "aber", "aller", "alle", "allen", "auch", "auf", "aus", "beim", "bei", "bis", "damit",
    "dass", "sodass", "dabei", "dadurch", "dann", "dem", "den", "der", "des", "die", "das",
    "durch", "eine", "einem", "einen", "einer", "eines", "für", "gegen", "habe", "haben",
    "hatte", "hier", "ihre", "ihren", "ihrer", "immer", "jede", "jedem", "jeden", "jeder",
    "jeweils", "kein", "keine", "mehr", "mit", "nach", "nicht", "noch", "nur", "oder",
    "ohne", "seit", "sich", "sind", "sowie", "statt", "über", "unter", "und", "vom", "von",
    "vor", "war", "waren", "was", "weil", "wenn", "werden", "wird", "wurde", "wurden",
    "zum", "zur", "zwischen", "sodas", "wie", "als", "ist",
})

_DIGITS_RE = re.compile(r"\d+(?:[.,]\d+)?")


def vault_sentence_restated(vault_text: str, bullets: Sequence[str]) -> bool:
    """A FACT (ADR-062 cl. 1, token presence): one bullet carries EVERY figure of the
    vault sentence (when it has one), or at least :data:`RESTATED_TOKEN_SHARE` of its
    content tokens (a five-character prefix match, so "Managed"/"Manages" and
    "BfArM-Rezertifizierung"/"BfArM" meet; names and figures survive translation)."""
    from applire.services.ats_audit import skill_tokens
    from applire.services.oracle.matchers.grounding import _NARRATIVE_STOPWORDS

    def toks(text: str) -> set[str]:
        return {
            t for t in skill_tokens(text) - _NARRATIVE_STOPWORDS - _GERMAN_FUNCTION_WORDS
            if len(t) >= 4 or any(ch.isdigit() for ch in t)
        }

    vt = toks(vault_text)
    from applire.utils.figure_notation import NUMBER_TOKEN_PATTERN, canonical_number, normalise_figure_text

    def nums(text: str) -> set[str]:  # #855: one figure normaliser
        return {canonical_number(f) for f in re.findall(NUMBER_TOKEN_PATTERN, normalise_figure_text(text))}

    figures = nums(vault_text)
    for b in bullets:
        if figures and figures <= nums(b):
            return True
        if not vt:
            continue
        bt = toks(b)
        hit = sum(1 for t in vt if any((t[:5] == u[:5]) if len(t) >= 5 and len(u) >= 5 else t == u for u in bt))
        if hit / len(vt) >= RESTATED_TOKEN_SHARE:
            return True
    return False


def _skill_without_bullet_findings(
    composed: "TailoredCVData", ctx: V2CheckContext, claim: list[CheckFinding]
) -> list[CheckFinding]:
    """786:289 / u6 (Hazelnut build 8): a skills chip whose claimable concept has a
    recorded line in the OWNING role, and no bullet of the CV carries it.

    Rule 2 of the v2 writer already demands it ("every CLAIMABLE Keyword-Ledger
    concept whose evidence lives in a work entry's own responsibilities or
    achievements must reach that entry's bullets … not only the skills list"), and
    gpt-6-luna violates it in round 1: ux-audit-3 rec 432 (Felix CV #2) dropped
    "Mentor two mid-level engineers" from Cargonaut while the chip "Mentoring" stayed
    — 3/3 luna replays, 0/2 Sonnet 5.5 (build-7 L). ``cv.claim_missing`` cannot see
    it: its presence test reads the WHOLE document, and the chip satisfies it; the
    under-claim signal can, but only at ``REQUIRED_WEIGHT`` and two concepts per
    round, and only in a round something else opened (it demanded "Testing" and
    "Payments" there, never "Mentoring"). Category C (applire-prompt-first).

    One definition (ADR-066): ``ledger_restore.select_restore_candidates`` — the C5
    selection ``cv.claim_missing`` reads — run on the composed CV with its skills list
    and summary emptied, so "absent" means "absent from every bullet"; kept only for
    concepts a skills entry names. A FACT (ADR-062 cl. 1): surface presence of the
    ledger's forms and the vault sentence of a role the CV renders. The corrector
    writes the clause; code never adds or deletes a bullet (ADR-082/094 cl. 1)."""
    if not ctx.keyword_ledger or not (composed.skills or composed.summary):
        return []
    from applire.services.ats_audit import _norm, surface_present
    from applire.services.ledger_restore import select_restore_candidates

    already = {s for f in claim for s in f.subjects}
    doc = composed.model_dump(mode="json")
    narrative = {**doc, "skills": [], "summary": ""}
    try:
        candidates = select_restore_candidates(narrative, ctx.profile_json, ctx.keyword_ledger, ctx.budget)
    except Exception as _exc:  # noqa: BLE001 — a detector failure loses its finding only
        logger.error("v2 check detector select_restore_candidates (narrative) raised; finding skipped (%s)", type(_exc).__name__)
        clog.debug("v2 check detector select_restore_candidates (narrative) raised; finding skipped", exc_info=True)
        return []
    chips = _norm("\n".join(str(x) for x in composed.skills if isinstance(x, str)))
    summary = _norm(str(composed.summary or ""))
    forms_by_concept: dict[str, list[str]] = {}
    for e in ctx.keyword_ledger:
        if isinstance(e, dict) and e.get("concept"):
            forms_by_concept[str(e["concept"])] = [
                f for f in [*(e.get("surface_forms") or []), e["concept"]] if isinstance(f, str) and f.strip()
            ]
    companies = {w.id: w.company for w in composed.work_history}
    role_bullets = {
        w.id: [*w.bullets, *(b for pr in w.projects for b in pr.bullets)] for w in composed.work_history
    }
    parts: list[str] = []
    subjects: list[str] = []
    quoted: set[str] = set()
    for eid, cands in candidates.items():
        for c in cands:
            if c.concept in already or c.concept in subjects or c.vault_text in quoted:
                continue
            if vault_sentence_restated(c.vault_text, role_bullets.get(eid, [])):
                # The role already carries that sentence in other words (or another
                # language): the ledger's form is simply not the bullet's word.
                continue
            forms = forms_by_concept.get(c.concept, [])
            chip = next((f for f in forms if surface_present(f, chips)), None)
            # 786:291 (c): a summary that names it with no bullet behind it is the same fact.
            said = None if chip else next((f for f in forms if surface_present(f, summary)), None)
            if chip is None and said is None:
                continue
            subjects.append(c.concept)
            quoted.add(c.vault_text)
            where = f"the skills list names “{chip}”" if chip else f"the summary names “{said}”"
            parts.append(
                f"{where}, and no bullet shows it — the profile records it "
                f"under {eid} ({companies.get(eid, '')}): “{c.vault_text}”"
            )
    if not parts:
        return []
    return [CheckFinding(
        check="cv.skill_without_bullet",
        subjects=tuple(subjects[:_MAX_ITEMS_PER_FINDING]),
        text=(
            "; ".join(parts[:_MAX_ITEMS_PER_FINDING])
            + ". State each in a bullet of that role, in the document language and in the "
            "candidate's own terms; when the role is at its bullet budget, fold it into a "
            "related bullet there as a compound clause. Never under another employer, never "
            "by dropping a figure, and keep the skills entry or summary phrase."
        ),
    )]


def _project_text(p: dict) -> str:
    parts: list[str] = [str(p.get("name") or ""), str(p.get("description") or "")]
    for key in ("responsibilities", "achievements", "technologies", "highlights", "bullets"):
        parts.extend(str(x) for x in (p.get(key) or []) if isinstance(x, str))
    return "\n".join(x for x in parts if x.strip())


#: Words that name the KIND of a project, not which one ("Implementation of …").
_GENERIC_PROJECT_WORDS = frozenset({
    "implementation", "introduction", "rollout", "roll", "out", "deployment", "project",
    "projekt", "programme", "program", "programm", "einführung", "umsetzung",
    "migration", "of", "the", "for", "der", "die", "das", "des", "von", "zur", "zum",
})


def _parent_role_names_project(project: dict, composed: "TailoredCVData", profile_json: dict) -> bool:
    """D-20 (build 5 run 5): the vault project's parent role is on the CV and one of
    its bullets already names the project — every distinctive token of the project's
    name (generic kind words and the employer's own name removed; at least two left)
    occurs in that bullet. "Implementation of Kestrel Biologics Global QC LIMS" is then
    mentioned by "Spearheaded … the global QC LIMS introduction …". A token fact
    (ADR-062 cl. 1): the advisory asked back a project the corrector had just
    removed as a duplicate of exactly that bullet, and the loop ran to its cap."""
    from applire.services.ats_audit import skill_tokens

    parent = str(project.get("associated_experience") or "")
    if not parent:
        return False
    company = ""
    for w in profile_json.get("work_experience") or []:
        if isinstance(w, dict) and str(w.get("id") or "") == parent:
            company = str(w.get("company") or "")
    distinctive = skill_tokens(str(project.get("name") or "")) - _GENERIC_PROJECT_WORDS - skill_tokens(company)
    if len(distinctive) < 2:
        return False
    for w in composed.work_history:
        if str(getattr(w, "id", "") or "") != parent:
            continue
        for b in w.bullets or []:
            if distinctive <= skill_tokens(b):
                return True
    return False


def _project_budget_fact(
    composed: "TailoredCVData", ctx: V2CheckContext, parents: Sequence[str]
) -> str:
    """D-20 (Hazelnut build 5, round 9): the count a project demand lands on, as a fact.

    ``cv.project_missing`` asks for one or two project bullets under a role; the role
    budget counts those same bullets (``cv.role_budget``: own + nested project). Told
    only "if the role is at its bullet budget", the corrector added the project and
    kept every own bullet — replayed on the delivery-run-7 rounds that carried this
    finding (log 156/167/172, gpt-6-luna, n=15), the next draft was over budget 11/15;
    with the role's own count stated, 6/15. Empty when no parent role is at budget."""
    if ctx.budget is None:
        return ""
    facts: list[str] = []
    for w in composed.work_history:
        if w.id not in parents:
            continue
        rb = ctx.budget.roles.get(w.id)
        if rb is None:
            continue
        n = len(w.bullets) + sum(len(p.bullets) for p in w.projects)
        if n >= rb.max_bullets:
            facts.append(f"{w.id} already holds {n} bullets against its budget of {rb.max_bullets}")
    if not facts:
        return ""
    return (
        " " + "; ".join(facts) + " (own and nested project bullets together), so this is a "
        "rewrite, not an addition: state the concept in one of its existing bullets, or give "
        "the project one bullet in place of the role's weakest."
    )


def _project_findings(composed: "TailoredCVData", ctx: V2CheckContext) -> list[CheckFinding]:
    """C2 as findings (inventory C2, ruling W1-1 r2) — v1's ``_nest_projects`` appended
    an untailored vault project's own text; v2 hands projects to the writer and checks.

    * ``cv.project_missing`` (BLOCKING): a JD-required claimable concept the CV states
      in no bullet (``cv_gap_hints.verified_narrative_underclaim`` — the instrument
      behind the ATS ``narrative-evidence`` row, ADR-066) is evidenced by a vault
      project the CV does not carry. Complying is always right: the claim is the
      posting's own requirement and the project is the candidate's own evidence.
    * ``cv.project_not_mentioned`` (advisory): a vault project whose name is neither a
      project heading nor mentioned anywhere — only when the document is in the vault's
      language (a translated heading cannot be matched by a closed normalisation, and a
      false "missing" would ask for a duplicate)."""
    from applire.services import cv as cv_mod
    from applire.services.ats_audit import _norm, surface_present
    from applire.services.cv_gap_hints import verified_narrative_underclaim

    vault_projects = [p for p in (ctx.profile_json.get("projects") or []) if isinstance(p, dict)]
    if not vault_projects:
        return []
    doc = composed.model_dump(mode="json")
    work_ids = {str(w.get("id") or "") for w in ctx.profile_json.get("work_experience") or []}

    def _where(p: dict) -> str:
        parent = str(p.get("associated_experience") or "")
        return f"under {parent}" if parent in work_ids else "as a standalone project"

    out: list[CheckFinding] = []
    parts: list[str] = []
    missing_concepts: list[str] = []
    parents: list[str] = []
    if ctx.keyword_ledger:
        try:
            under = verified_narrative_underclaim(doc, ctx.keyword_ledger, structured_document=doc)
        except Exception as _exc:  # noqa: BLE001 — a detector failure loses its finding only
            logger.error("v2 check detector verified_narrative_underclaim raised; finding skipped (%s)", type(_exc).__name__)
            clog.debug("v2 check detector verified_narrative_underclaim raised; finding skipped", exc_info=True)
            under = []
        texts = [(p, _norm(_project_text(p))) for p in vault_projects]
        for c in under:
            hit = next((p for p, t in texts if t and any(surface_present(f, t) for f in c.surface_forms)), None)
            if hit is None:
                continue
            desc = str(hit.get("description") or "").strip()
            missing_concepts.append(c.concept)
            parents.append(str(hit.get("associated_experience") or ""))
            parts.append(
                f"“{c.concept}” is required by the posting and no bullet states it — the vault "
                f"project “{hit.get('name')}” ({hit.get('id')}, {_where(hit)}) is its evidence"
                + (f": “{desc[:240]}”" if desc else "")
            )
    if parts:
        shown = parents[:_MAX_ITEMS_PER_FINDING]
        tied = [p for p in shown if p in work_ids]
        # WP-Q5 (b), SF-ORACLE.35: the instruction follows the vault's link. A
        # project the profile ties to no position is written as a standalone project
        # — told "as a project of its role" beside "(…, as a standalone project)",
        # the corrector nested Katrin's POC project under w1 and the Oracle graded it
        # misattributed (delivery 1b run 3, rec 189 -> 191).
        if not tied:
            close = (
                ". Write that project into the CV as a standalone project (the top-level "
                "projects list, one or two bullets in the document language) — never under a "
                "role: the profile ties it to no position."
            )
        elif len(tied) == len(shown):
            close = (
                ". Write that project into the CV (as a project of its role, one or two "
                "bullets in the document language) or state the concept in a bullet of that "
                "role."
            )
        else:
            close = (
                ". Write each project where the profile places it — a project under a role as "
                "a project of that role (or state the concept in a bullet of that role), a "
                "standalone project in the top-level projects list and never under a role — "
                "one or two bullets in the document language."
            )
        budget = _project_budget_fact(composed, ctx, tied) if tied else ""
        out.append(CheckFinding(
            check="cv.project_missing",
            subjects=tuple(missing_concepts[:_MAX_ITEMS_PER_FINDING]),
            text=(
                "; ".join(parts[:_MAX_ITEMS_PER_FINDING])
                + close
                + (budget or (" If the role is at its bullet budget, replace its weakest bullet."
                              if tied else ""))
            ),
        ))

    try:
        same_language = cv_mod._vault_dominant_language(ctx.profile_json) == ctx.language
    except Exception:  # noqa: BLE001
        same_language = False
    if same_language:
        headings = {norm_name(p.name) for w in composed.work_history for p in w.projects}
        headings |= {norm_name(p.name) for p in composed.projects}
        doc_norm = _norm(canonical(doc))
        unmentioned = [
            str(p.get("name"))
            for p in vault_projects
            if p.get("name") and norm_name(p.get("name")) not in headings
            and not surface_present(str(p.get("name")), doc_norm)
            and not _parent_role_names_project(p, composed, ctx.profile_json)
        ]
        if unmentioned:
            out.append(CheckFinding(
                check="cv.project_not_mentioned",
                subjects=tuple(unmentioned),
                text=(
                    f"Vault projects neither on the CV nor mentioned: {_fmt(unmentioned)}. "
                    "Include the ones that are evidence for this job; leaving out an "
                    "unrelated one is fine."
                ),
                blocking=False,
            ))
    return out


def language_shape_checks(handed: dict):
    """Inventory B under v2 (ruling W1-1 r2): the ``cv_language`` refiner must keep
    the shape of the draft it was HANDED (#759: it once nested three work entries in
    the first and dropped the skills). A shape change is a blocking finding — it opens
    a refiner round; on exhaustion the existing settle guard
    (``cv._settle_language_shape``) ships each changed container as the handed MODEL
    draft had it — a selection between two model outputs, no code-authored text. The
    comparison is v1's own (``cv._language_shape_fallbacks``, ADR-066)."""
    from applire.services import cv as cv_mod

    def _checks(draft: dict) -> list[CheckFinding]:
        _, changed = cv_mod._language_shape_fallbacks(draft, handed)
        if not changed:
            return []
        return [CheckFinding(
            check="cv.language_shape",
            text=(
                "The translation changed the document's structure: "
                + ", ".join(changed)
                + ". Translate in place: return every work entry by id at the top level, "
                "with the same number of bullets, the same projects with the same bullet "
                "counts, the same number of skills, and the summary — never add, drop, "
                "merge, nest or reorder an entry."
            ),
        )]

    return _checks


def _summary_posting_term_findings(composed: "TailoredCVData", ctx: V2CheckContext) -> list[CheckFinding]:
    """WP-C (Sorbet invite gate, build step 4): the summary obeys the tick list's
    held-terms rule (ruling Q7-2) that the chips already obey (``cv.skill_posting_term``).
    A form of a posting term the person has not ticked — the SAME stamped unheld forms
    ``chip_posting_term`` reads — that stands in the summary is a FACT for the loop;
    the corrector rewrites the sentence in the person's own words.

    Evidence: Q8's reading check found Stefan's CV summary "Arbeitssicherheitsmanagement
    nach ISO 45001" — a posting word the MD-Q15 gate kept out of the vault, back on the
    page through the summary writer; the Oracle's posting-term detector reads bullets,
    not the summary (0 summary verdicts of that kind over Q7's 126 captured drafts)."""
    from applire.services.ats_audit import _norm, surface_present
    from applire.services.posting_terms import stamped_unheld_forms

    summary = composed.summary if isinstance(composed.summary, str) else ""
    if not summary.strip() or not ctx.keyword_ledger:
        return []
    corpus = _norm(summary)
    hits: list[str] = []
    for entry in ctx.keyword_ledger:
        forms = sorted(stamped_unheld_forms(entry), key=len, reverse=True)
        hit = next((f for f in forms if surface_present(f, corpus)), None)
        if hit is not None and hit not in hits:
            hits.append(hit)
    if not hits:
        return []
    return [CheckFinding(
        check="cv.summary_posting_term",
        subjects=tuple(hits[:_MAX_ITEMS_PER_FINDING]),
        text=(
            f"The summary uses the job posting's words that the candidate never used and "
            f"has not confirmed as theirs: {_fmt(hits[:_MAX_ITEMS_PER_FINDING])}. Say that "
            "part in the profile's own words, or leave it out; never another posting term."
        ),
    )]


def _skill_findings(composed: "TailoredCVData", ctx: V2CheckContext, cv_mod: Any) -> list[CheckFinding]:
    """The v1 skills tail (dedup → echo-drop → JD tailoring → spelling → narrative
    restore, ``_compose_document``'s order) run on a copy; each step's would-be edit,
    filtered against the chain's FINAL list, is one finding."""
    def step(fn, data, *args, **kwargs):
        try:
            return fn(data.model_copy(deep=True), *args, **kwargs)
        except Exception as _exc:  # noqa: BLE001 — a detector failure loses its finding only
            logger.error("v2 check detector %s raised; finding skipped (%s)", getattr(fn, "__name__", fn), type(_exc).__name__)
            clog.debug("v2 check detector %s raised; finding skipped", getattr(fn, "__name__", fn), exc_info=True)
            return data

    s0 = composed.model_copy(deep=True)
    s1 = step(cv_mod._dedup_skills, s0, pins=ctx.pins)
    s2 = step(cv_mod._drop_ungrounded_jd_echo_skills, s1, ctx.profile_json, ctx.job_dict,
              ctx.keyword_ledger, pins=ctx.pins)
    s3 = step(cv_mod._tailor_skills_to_jd, s2, ctx.profile_json, ctx.job_dict,
              ctx.keyword_ledger, pins=ctx.pins)
    s4 = step(cv_mod._restore_skill_spelling, s3, ctx.profile_json)
    s5 = step(cv_mod._restore_narrative_named_skills, s4, ctx.profile_json,
              ctx.keyword_ledger, document_language=ctx.language)
    original = list(s0.skills)
    final = set(s5.skills)

    def removed(a, b):
        return [x for x in a.skills if x not in b.skills and x not in final]

    def added(a, b):
        return [x for x in b.skills if x not in a.skills and x not in original]

    out: list[CheckFinding] = []
    untied = removed(s1, s2)
    # Sorbet WP-Q10 (ruling Q7-2): a chip in a posting term the person has not
    # ticked gets its own finding, so the corrector is told WHY it goes and what
    # stays (the person's own words), and the reviewer cannot defend it as a keep.
    from applire.services.posting_terms import chip_posting_term

    posting = [x for x in untied if chip_posting_term(x, ctx.keyword_ledger) is not None]
    untied = [x for x in untied if x not in posting]
    if posting:
        out.append(CheckFinding(
            check="cv.skill_posting_term",
            subjects=tuple(posting),
            text=(
                f"Skills entries in the job posting's words that the candidate never used "
                f"and has not confirmed as theirs: {_fmt(posting)}. Remove them from the "
                "skills list. The work behind them stays in the bullets, in the profile's "
                "own words; do not replace them with another posting term."
            ),
        ))
    if untied:
        out.append(CheckFinding(
            check="cv.skill_untied",
            subjects=tuple(untied),
            text=(
                f"Skills entries with no tie to the profile (a posting phrase, not a "
                f"competence the profile records): {_fmt(untied)}. Remove them from the "
                "skills list; where the profile backs the substance, say it in the "
                "bullet that owns the evidence."
            ),
        ))
    # D-11 (Hazelnut build 5): the respelling is read PER ENTRY. A positional zip of
    # s3 against s4 misaligned as soon as the spelling pass collapsed one entry into
    # another, and every later pair became a false "the profile's name is X" — the
    # terminal corrector then copied vault names verbatim, a German one into an
    # English CV.
    respelled: list[tuple[str, str]] = []
    for b in s3.skills:
        if not isinstance(b, str) or b not in original:
            continue
        one = step(cv_mod._restore_skill_spelling, s3.model_copy(update={"skills": [b]}), ctx.profile_json)
        a = one.skills[0] if one.skills else b
        if a != b:
            respelled.append((b, a))
    if respelled:
        out.append(CheckFinding(
            check="cv.skill_spelling",
            subjects=tuple(b for b, _a in respelled[:_MAX_ITEMS_PER_FINDING]),
            text=(
                "Skills entries that alter a name the profile records: "
                + "; ".join(f"“{b}” — the profile's name is “{a}”" for b, a in respelled[:_MAX_ITEMS_PER_FINDING])
                + ". Names are copied exactly."
            ),
        ))
    over_cap = removed(s2, s3)
    if over_cap:
        out.append(CheckFinding(
            check="cv.skills_cap",
            subjects=tuple(over_cap),
            text=(
                f"The skills list is over its cap of {cv_mod.CV_MAX_SKILLS} entries; the "
                f"least relevant to this posting are {_fmt(over_cap)}. Drop entries until "
                "it fits; keep every skill the posting requires."
            ),
        ))
    dupes = removed(s0, s1)
    if dupes:
        # Sorbet WP-Q3: the finding named only the dropped side ("“SAP”"), so the
        # corrector could not see which entry it repeats and left both through four
        # rounds (bench 2026-11-15, marcus cross_de2en run 0). The pair is the fact.
        from applire.services.ats_audit import skills_page_dupe

        def _pair(d: str) -> str:
            others = [k for k in s0.skills if k != d and skills_page_dupe(k, d)]
            return f"“{d}” beside {_fmt(others[:3])}" if others else f"“{d}”"

        # MD-Q7 F3: a join is offered ONLY for a product listed beside two or more of
        # its own one-token modules ("SAP", "SAP PP", "SAP MM"). "Scrum" / "Scrum
        # Master", "Lean" / "Lean Six Sigma", "Python" / "Python 3" are not offered
        # for joining — when in doubt, two chips stay two chips.
        joins = product_module_joins(s0.skills)
        offer = (
            " A product listed with its modules may be one entry: "
            + ", ".join(f"“{j}”" for j in joins[:_MAX_ITEMS_PER_FINDING]) + "."
        ) if joins else ""
        out.append(CheckFinding(
            check="cv.skill_duplicate",
            subjects=tuple(dupes),
            blocking=False,
            text=(
                "These skills entries repeat another entry on the page (one is contained "
                f"in the other): {'; '.join(_pair(d) for d in dupes[:_MAX_ITEMS_PER_FINDING])}. "
                "If they name one competence, keep one form; two distinct skills both stay."
                + offer
            ),
        ))
    narrated = added(s4, s5)
    # D-20 (build 5 run 5): never ask to add more chips than the cap leaves room
    # for — at a full list this advisory and the blocking cv.skills_cap asked for
    # opposite edits round after round (a count fact, ADR-062 cl. 1).
    room = max(0, cv_mod.CV_MAX_SKILLS - len(s0.skills))
    narrated = narrated[:room]
    if narrated:
        out.append(CheckFinding(
            check="cv.skill_named_in_bullet",
            subjects=tuple(narrated),
            blocking=False,
            text=(
                f"Named in a bullet but absent from the skills list: {_fmt(narrated)}. Add "
                "the ones a recruiter should find in the list, in the document language — "
                "unless the list already carries the same competence. Add only a "
                "competence, tool or method; a responsibility, an industry or setting, or "
                "a job title stays in the bullet (writer rule 7)."
            ),
        ))
    return out


def _budget_candidates(composed: "TailoredCVData", ctx: V2CheckContext) -> str:
    """ADR-076 cl. 2's split fate for the cap: the deterministic RANKING stays
    (``condense_to_budget`` — sole carriers of a claimable concept last, figure-bearing
    bullets last, later-listed first; the same ``rank_cuts`` ``_cap_bullets`` uses) and
    is handed over as candidates; the corrector decides. Fact: the ranking's output."""
    try:
        from applire.services.cv_budget import condense_to_budget

        before = composed.model_dump(mode="json")
        after, changed = condense_to_budget(before, ctx.budget, 1, pins=ctx.pins)
        if not changed:
            return ""
        kept = {
            b for w in after.get("work_history") or [] for b in (w.get("bullets") or [])
        } | {
            b for w in after.get("work_history") or [] for p in (w.get("projects") or [])
            for b in (p.get("bullets") or [])
        }
        cut = [
            b for w in before.get("work_history") or []
            for b in (w.get("bullets") or []) + [x for p in (w.get("projects") or []) for x in (p.get("bullets") or [])]
            if b not in kept
        ]
        if not cut:
            return ""
        opened = _claims_a_cut_would_open(before, after, cut, ctx)
        held = _results_a_cut_would_drop(before, cut, ctx.profile_json)
        # 786:290(c): a candidate whose removal would open a `cv.claim_missing` finding
        # is offered LAST and says so — never as a plain "drop". #856: so is a result
        # bullet while its role keeps a bullet without a figure.
        ordered = (
            [c for c in cut if c not in opened and c not in held]
            + [c for c in cut if c in opened and c not in held]
            + [c for c in cut if c in held]
        )
        shown = []
        for c in ordered[:_MAX_ITEMS_PER_FINDING]:
            item = f"“{c[:120]}”"
            if c in held:
                item += (
                    " (it states a measured result and this role keeps a bullet without one"
                    " — never drop it: merge a bullet without a figure into a related bullet,"
                    " after that bullet's result, or drop the bullet without a figure that"
                    " carries the least evidence)"
                )
            elif c in opened:
                item += (
                    " (the only bullet carrying "
                    + ", ".join(f"“{x}”" for x in opened[c])
                    + " — merge it into a related bullet, never drop it)"
                )
            shown.append(item)
        more = len(ordered) - _MAX_ITEMS_PER_FINDING
        return (
            " Lowest-ranked by the budget ranking (candidates to merge or drop; your call): "
            + ", ".join(shown) + (f" (+{more} more)" if more > 0 else "")
        )
    except Exception as _exc:  # noqa: BLE001
        logger.error("v2 budget-candidate ranking failed; finding without candidates (%s)", type(_exc).__name__)
        clog.debug("v2 budget-candidate ranking failed; finding without candidates", exc_info=True)
        return ""


def _results_a_cut_would_drop(before: dict, cut: Sequence[str], profile_json: Any = None) -> set[str]:
    """#856 (Sorbet gate blockers, WP-M): the cut candidates that state a result
    figure the profile holds while the same role keeps a bullet without one. A FACT
    (ADR-062 cl. 1): a result figure is a figure that states a change (a percent,
    or both ends of a from-to pair: ``figure_placement.change_figures``, the
    placement check's own predicate), and the profile holds it when each of its
    numbers is a number of the profile.

    The ranking protects the only carrier of a claimable concept above the figure
    criterion, so the figure-free bullets can stay while the strongest result is the
    one candidate. Stored corrector rounds (gb-del 2026-11-29, calls 63 and 171):
    both fresh CVs dropped their latency result next to the sentence "never ... a
    measured outcome". Across the stored logs 141 over-budget rounds offered such a
    result while the role kept a bullet without one; 24 lost it (Luna 20 of 112).
    """
    from applire.services.figure_placement import change_figures

    held_numbers = (
        set(_NUMBER.findall(json.dumps(profile_json, ensure_ascii=False).replace(",", ".")))
        if profile_json is not None else None
    )

    def result(text: object) -> bool:
        if not isinstance(text, str):
            return False
        for raw in change_figures(text):
            nums = _NUMBER.findall(raw.replace(",", "."))
            if nums and (held_numbers is None or all(x in held_numbers for x in nums)):
                return True
        return False

    cut_set = set(cut)
    held: set[str] = set()
    for w in before.get("work_history") or []:
        texts = list(w.get("bullets") or []) + [
            b for p in (w.get("projects") or []) for b in (p.get("bullets") or [])
        ]
        if not any(isinstance(t, str) and not result(t) for t in texts):
            continue
        held |= {t for t in texts if t in cut_set and result(t)}
    return held


#: a number as the profile and a bullet write it (decimal comma read as a point)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _claims_a_cut_would_open(
    before: dict, after: dict, cut: Sequence[str], ctx: V2CheckContext
) -> dict[str, list[str]]:
    """786:290(c) (Hazelnut build 7, WP-L): the claimable concepts that the budget
    ranking's cut would make ABSENT from the document, per cut bullet that carries
    them. A FACT (ADR-062 cl. 1): the `cv.claim_missing` detector's own selection
    (``ledger_restore.select_restore_candidates``, ADR-066) run on the draft before
    and after the ranking's cut, and the shared presence predicate on the bullet.

    UX audit round 3 (LLM log 2026-11-07, record 389): the terminal corrector dropped
    "Schnittstelle zu Einkauf, Qualitätssicherung und Supply Chain …" because
    `cv.role_budget` offered it as the lowest-ranked candidate, while it was the
    CV's only carrier of the posting's "Supply Chain" — the next round's
    `cv.claim_missing` then asked for it back."""
    if not ctx.keyword_ledger:
        return {}
    from applire.services.ats_audit import _norm, surface_present
    from applire.services.ledger_restore import select_restore_candidates

    def _missing(doc: dict) -> set[str]:
        sel = select_restore_candidates(doc, ctx.profile_json, ctx.keyword_ledger, ctx.budget)
        return {c.concept for cands in sel.values() for c in cands}

    opened_concepts = _missing(after) - _missing(before)
    if not opened_concepts:
        return {}
    forms: dict[str, list[str]] = {}
    for e in ctx.keyword_ledger:
        if isinstance(e, dict) and e.get("concept") in opened_concepts:
            forms[e["concept"]] = [e["concept"], *(e.get("surface_forms") or [])]
    out: dict[str, list[str]] = {}
    for bullet in cut:
        nb = _norm(bullet)
        hit = [c for c, fs in forms.items() if any(f and surface_present(f, nb) for f in fs)]
        if hit:
            out[bullet] = hit
    return out


# --------------------------------------------------------------------------- #
# wiring helpers (called from services/cv.py under CV_PIPELINE=v2 only)
# --------------------------------------------------------------------------- #
def v2_writer_schema() -> dict | None:
    """#767: the v2 writer/corrector response schema when ``LLM_STRUCTURED_OUTPUT=auto``
    (the reconcile seam's switch, read at call time), else ``None`` (JSON mode)."""
    try:
        from applire.config import settings

        if (settings.llm_structured_output or "off").lower() != "auto":
            return None
        from applire.prompts.cv_tailoring import V2_WRITER_JSON_SCHEMA

        return V2_WRITER_JSON_SCHEMA
    except Exception:  # noqa: BLE001 — a schema is an optimisation, never a failure
        logger.debug("cv v2: could not build the writer response schema; JSON mode")
        return None


def required_vault_skills(profile_json: dict, job_dict: dict, keyword_ledger: list[dict] | None) -> list[str]:
    """The JD-required skills the vault holds — #192's guarantee SET, handed to the
    writer as a fact instead of re-added after it (US365). Same tier predicate as the
    v1 guarantee (``cv._jd_required_tier_fn``, ADR-066)."""
    from applire.services.cv import _jd_required_tier_fn
    from applire.services.profile.reconcile.stance import claimable_skill_names

    from applire.services.prompt_view import aim_only_skill_names

    tier = _jd_required_tier_fn(job_dict, keyword_ledger)
    # D-12 (Hazelnut build 5): a skill only a not_yet_reached line backs is not
    # demanded as a skills entry — the candidate said it is not reached.
    aims_only = aim_only_skill_names(profile_json or {})
    out: list[str] = []
    for name in claimable_skill_names(profile_json):
        if tier(name) == 0 and name not in out and name not in aims_only:
            out.append(name)
    return out


def build_v2_fields_block_for(
    profile_json: dict,
    job_dict: dict,
    keyword_ledger: list[dict] | None,
    document_language: str | None = None,
) -> str:
    from applire.constants import CV_MAX_SKILLS
    from applire.prompts.cv_tailoring import build_v2_fields_block

    return build_v2_fields_block(
        profile_json,
        required_vault_skills=required_vault_skills(profile_json, job_dict, keyword_ledger),
        skills_cap=CV_MAX_SKILLS,
        translated_roles=translated_role_ids(profile_json, document_language),
    )


def role_title_is_translated(entry: dict, profile_json: dict | None = None,
                             document_language: str | None = None) -> bool:
    """RULING R-2 / Q3-1, MD-Q9 R2 — ONE predicate for compose's waiver and the
    writer's VAULT FIELDS block: a role title recorded in exactly ONE form (a
    " / " title stored as one string is one form) is the writer's to translate; a
    role with several recorded names prints one of them, in every document. No
    language is read from a title or from prose (MD-Q9 R2 removed that reader:
    a German title in English prose read as English, "Head of Controlling /
    Leiter Controlling" as one English string)."""
    return len(recorded_names(entry.get("role"), entry.get("role_aliases"))) == 1


def translated_role_ids(profile_json: dict, document_language: str | None) -> frozenset[str]:
    """The work ids whose title the block marks for translation: only in a document
    whose language is not the vault's own (the pipeline's cross-language predicate;
    a same-language prompt stays unchanged)."""
    from applire.services.cv import _vault_dominant_language

    if not document_language or document_language == _vault_dominant_language(profile_json):
        return frozenset()
    return frozenset(
        str(w["id"]) for w in profile_json.get("work_experience") or []
        if isinstance(w, dict) and w.get("id") and w.get("role")
        and role_title_is_translated(w, profile_json, document_language)
    )


def critic_findings(advisories: list, composed: Any) -> list[CheckFinding]:
    """ADR-099 cl. 8 (UAT-2 fix round, WP-B): the outcome critic's internal /
    numeric inconsistencies as ADVISORY findings for the terminal corrector —
    advisory because the family's corrector compliance is not yet measured
    (ADR-021 amendment; residue is class S). A finding rides only while BOTH
    quoted spans are still in the composed CV (a presence fact, ADR-062 cl. 1) —
    a fixed inconsistency is not re-raised. The critic's spans are the CV's own
    words; vault values are never pasted (the corrector re-reads the profile)."""
    if not advisories:
        return []
    try:
        dumped = composed.model_dump() if hasattr(composed, "model_dump") else composed
        haystack = " ".join(_strings(dumped)).casefold()
    except Exception:  # noqa: BLE001
        return []
    out: list[CheckFinding] = []
    for a in advisories:
        state = (getattr(a, "cv_state", None) or "").strip()
        detail = (getattr(a, "cv_detail", None) or "").strip()
        if not state or state.casefold() not in haystack or (detail and detail.casefold() not in haystack):
            continue
        pair = f'"{state}"' + (f' and "{detail}"' if detail else "")
        out.append(CheckFinding(
            check=f"critic.{a.kind}",
            text=(
                f"The CV contradicts itself: {pair} state the same thing differently. "
                "Re-read the candidate profile and align the statement that differs from "
                "it to what the profile states; never add a fact."
            ),
            blocking=False,
            subjects=(state,),
        ))
    return out


def _cv_max_skills() -> int:
    from applire.services import cv as cv_mod

    return cv_mod.CV_MAX_SKILLS


def _strings(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [x for v in node.values() for x in _strings(v)]
    if isinstance(node, list):
        return [x for v in node for x in _strings(v)]
    return []


@dataclass
class V2Terminal:
    """What the v2 terminal loop needs beyond v1's arguments."""

    ctx: V2CheckContext
    max_retries: int = V2_TERMINAL_MAX_RETRIES
    notes_by_draft: dict[str, ComposeNotes] = field(default_factory=dict)
    open_findings: list = field(default_factory=list)
    #: ADR-099 cl. 8 (WP-B): the in-loop critic's internal / numeric
    #: inconsistencies (``CriticAdvisory``), set once before the terminal review.
    critic_advisories: list = field(default_factory=list)
    #: Sorbet WP-Q10 (precedence, ADR-094 am. 2026-11-17): skills the
    #: ``cv.skills_cap`` finding named in an EARLIER round of this loop.
    cap_removed: list = field(default_factory=list)

    def compose(self, prose: dict, profile_json: dict, raw_profile_json: dict | None) -> "TailoredCVData":
        notes = ComposeNotes()
        composed = compose_v2(prose, profile_json, raw_profile_json=raw_profile_json, notes=notes,
                              document_language=self.ctx.language)
        # Ruling Q10-8 (Sorbet WP-Q10): a deterministic composition rule on a fact
        # the person saw on the card — the skill a ticked term stands in for on
        # THIS posting's CV leaves the list (or yields its slot to the term). Every
        # draft the loop, the reviewer and the delivery read is composed here, so
        # none of them ever sees the left-out skill on the list.
        from applire.services.posting_terms import settle_twin_skills, twin_pairs

        pairs = twin_pairs(self.ctx.keyword_ledger)
        if pairs:
            skills, applied = settle_twin_skills(list(composed.skills or []), pairs)
            if applied:
                composed = composed.model_copy(update={"skills": skills})
                notes.twins_settled.extend(applied)
        self.notes_by_draft[canonical(prose)] = notes
        return composed

    def note_measure(self, prose: dict, measured: Any) -> None:
        if measured is None:
            self.ctx.measured = None
        else:
            self.ctx.measured = (canonical(prose), measured.page_count, measured.target)

    def checks_fn(self, subject_for):
        def _fn(draft: dict) -> list[CheckFinding]:
            composed = subject_for(draft)
            notes = self.notes_by_draft.get(canonical(draft)) or ComposeNotes()
            own = v2_checks(draft, composed, notes, self.ctx)
            own = self._cap_precedence(own, composed)
            critic = critic_findings(self.critic_advisories, composed)
            if not critic:
                return own
            # ADR-099 cl. 4(c): one shared per-round cap; consistency ranks after
            # the blocking checks and before the advisory craft checks.
            ranked = [f for f in own if f.blocking] + critic + [f for f in own if not f.blocking]
            return ranked[:MAX_FINDINGS_PER_ROUND]
        return _fn

    def _cap_precedence(self, own: list[CheckFinding], composed: "TailoredCVData") -> list[CheckFinding]:
        """Sorbet WP-Q10 — a code-check cap finding outranks a reviewer coverage keep.

        Delivery 2b (Daniel): the cap named S3 to drop; the corrector dropped it; the
        next reviewer, which sees only the CURRENT round's code findings, demanded S3
        back as "a verified skill"; the loop oscillated until it ran out and the
        terminal review failed. The skills the cap removed in an earlier round are
        carried forward as an advisory fact, so the reviewer is told they went for
        the cap and must not be asked back (GARH step 2: the check's finding reaches
        the reviewer)."""
        for f in own:
            if f.check == "cv.skills_cap":
                for subject in f.subjects:
                    if subject not in self.cap_removed:
                        self.cap_removed.append(subject)
        on_page = {x for x in (composed.skills or []) if isinstance(x, str)}
        held = [x for x in self.cap_removed if x not in on_page]
        if not held or any(f.check == "cv.skills_cap" for f in own):
            return own
        return [*own, CheckFinding(
            check="cv.skills_cap_held",
            subjects=tuple(held),
            blocking=False,
            text=(
                f"Removed from the skills list for its cap of {_cv_max_skills()} entries in an "
                f"earlier round: {_fmt(held)}. The cap outranks coverage: do not ask for "
                "them to be added back; their evidence stays in the bullets."
            ),
        )]

    def delivered_findings(self, prose: dict, tailored_data: dict) -> list[CheckFinding]:
        """The checks evaluated ONCE on the SHIPPED draft (adversarial finding 6,
        2026-10-17): the last terminal corrector round is unreviewed and unchecked, so
        what the loop settled on is not what ships. No rewrite, no round — a report."""
        from applire.schemas.cv import TailoredCVData

        try:
            composed = TailoredCVData.model_validate(tailored_data)
            notes = self.notes_by_draft.get(canonical(prose)) or ComposeNotes()
            return [f for f in v2_checks(prose, composed, notes, self.ctx) if f.blocking]
        except Exception as _exc:  # noqa: BLE001 — a report failure must never fail delivery
            logger.error("v2 delivered-draft checks raised; nothing reported (%s)", type(_exc).__name__)
            clog.debug("v2 delivered-draft checks raised; nothing reported", exc_info=True)
            return []

    def report_delivered(self, outcome, prose: dict, tailored_data: dict):
        """Attach the delivered draft's open blocking findings to the terminal-review
        outcome as ``notes`` — they reach the ATS ``terminal-review`` row's details on
        every status (the #664 precedent the letter uses)."""
        import dataclasses

        open_ = self.delivered_findings(prose, tailored_data)
        logger.info("CV_V2_DELIVERED_CHECKS open=%s", [f.check for f in open_])
        twin_note = self.twin_note(tailored_data)
        if not open_ and twin_note is None:
            return outcome
        # R2-5 (build 4, WP-T hunk): one structured note per open check, so the
        # review card says each in the UI language; ``details`` folds them into the
        # same EN sentence as before (``terminal_review_outcome._note_texts``).
        from applire.services.terminal_review_outcome import TerminalNote, TerminalReviewOutcome

        new_notes = tuple(
            TerminalNote(kind="code", key=f.check, text=f.text, subjects=tuple(f.subjects))
            for f in open_
        ) + ((twin_note,) if twin_note is not None else ())
        if outcome is None:
            # No terminal verdict ran (review layer off, or a stubbed loop): the row stays
            # "unknown" (path None → not_applicable) and still names the open facts.
            return TerminalReviewOutcome(
                chain_id="cv_terminal_review", path=None, approved=False,
                blocking_issues=(), minor_issues=(), rounds=0, notes=new_notes,
            )
        fresh = tuple(n for n in new_notes if n not in outcome.notes)
        if not fresh:
            return outcome
        return dataclasses.replace(outcome, notes=outcome.notes + fresh)

    def twin_note(self, tailored_data: dict):
        """Ruling Q10-8 (GARH: never a silent drop) — the delivered CV's left-out
        skills, as a structured note on the terminal-review row (class S: the
        report, the agent door and the operator log; ``terminal:note:
        cv.skill_twin_left_out``). One pair is recorded when its term is on the
        delivered list and the skill is not. ``None`` when no pair applies."""
        from applire.services.posting_terms import name_key, twin_pairs

        pairs = twin_pairs(self.ctx.keyword_ledger)
        if not pairs:
            return None
        on_page = {name_key(c) for c in (tailored_data or {}).get("skills") or [] if isinstance(c, str)}
        done = [p for p in pairs
                if name_key(p["skill"]) not in on_page
                and ({name_key(p["term"]), name_key(p.get("holder") or p["term"])} & on_page)]
        logger.info("CV_TWIN_SKILLS delivered left_out=%d of pairs=%d", len(done), len(pairs))
        if not done:
            return None
        from applire.services.terminal_review_outcome import TerminalNote

        return TerminalNote(
            kind="note",
            key="cv.skill_twin_left_out",
            text=(
                "Left out of this CV's skills list because a job-posting term the "
                "candidate confirmed for this posting stands in for it (shown to them "
                "as their own words on the card; the profile keeps both): "
                + "; ".join(f'"{p["skill"]}" for "{p["term"]}"' for p in done) + "."
            ),
            subjects=tuple(p["skill"] for p in done),
        )

    def on_checks_settle(self, report) -> None:
        self.open_findings = list(report.open_findings)
        logger.info(
            "CV_V2_CHECKS_SETTLED path=%s open=%s rounds_with_findings=%d",
            report.path, [f.check for f in report.open_findings], report.rounds_with_findings,
        )


# --------------------------------------------------------------------------- #
# 786:190 (Hazelnut build 8, WP-W): the EXPERIENCE DURATIONS block
# --------------------------------------------------------------------------- #
#: The CV writer and every review round read the vault through
#: ``prompt_profile_view(derived_spans="drop")``: a skill's ``computed`` /
#: ``llm_estimated`` ``years_experience`` is gone from the view, and this block is
#: the ONE place a duration reaches the CV's prompts. Before, the plain view showed
#: ``"years_experience": 11, "source": "computed"`` (a span counted from a student
#: job, rounded) with no rule giving it a meaning, and the writer stated it flat
#: as experience ("11 years of Python … 9 years of PostgreSQL" against the
#: candidate's own "8 years", Sonnet 5.5 ux-audit-4 rec 115; "acht Jahren
#: Werkscontrolling" from a 7.75-year span, luna ux-audit-3 rec 180).
#: The reverted hedge view (14c9f272) taught two things this block keeps:
#: (1) the candidate's own figure is printed AS STATED — a hedge exists only for
#: a span nobody stated (the hedge had replaced Emma's own "9 Jahre" with "über
#: 7 Jahre"); (2) no instruction text sits inside a data row (its ``say`` string
#: was copied into the CV as "abgeleiteter Erfahrung"). Facts only (ADR-062
#: cl. 1): the tool durations are ``letter_v2.tool_duration_facts`` — R-3/R4-1's
#: one producer, the letter reads the same — and the own figures are
#: ``prompt_view.own_duration_statements``.

#: The most own-figure sentences the block quotes (largest first).
OWN_DURATIONS_MAX = 4


def cv_durations_block(
    profile_json: dict | None,
    language: str | None,
    *,
    priority: Sequence[str] | None = None,
) -> str:
    """The EXPERIENCE DURATIONS block for the v2 writer and its review loop.
    ``""`` when the profile states no duration and no tool has a span of a year.

    RULING W-2 (founder, career ceiling): a tool's computed span AT OR ABOVE the
    candidate's own career figure (``prompt_view.own_career_ceiling``, the one
    producer the letter reads too) gets no duration — "9 years of PostgreSQL" beside
    the candidate's "8 years of experience" reads as an inconsistency to a hiring
    reader (786:226), and the candidate's own figure wins (R4-1). No own career
    figure, no cut."""
    if not isinstance(profile_json, dict):
        return ""
    try:
        from applire.services.letter_v2 import tool_duration_facts
        from applire.services.prompt_view import (
            own_career_ceiling,
            own_duration_statements,
            span_above_career,
            span_hedges,
        )

        own = own_duration_statements(profile_json)
        ceiling = own_career_ceiling(profile_json)
        tools = tool_duration_facts(profile_json, None, priority=list(priority or []))
    except Exception as _exc:  # noqa: BLE001 — a prompt input must never fail generation
        logger.error("cv_durations_block failed; the writer runs without it (%s)", type(_exc).__name__)
        clog.debug("cv_durations_block failed; the writer runs without it", exc_info=True)
        return ""
    de = (language or "").strip().lower() == "de"
    lines: list[str] = []
    for o in own[:OWN_DURATIONS_MAX]:
        lines.append(f'  - "{o["sentence"]}"')
    tool_lines: list[str] = []
    for f in tools:
        if f.stated_years is not None:
            allowed = f.allowed_wordings("de" if de else "en")
            tool_lines.append(
                f"  - {f.tool}: the candidate's own figure — "
                + " or ".join(f'"{w}"' for w in allowed)
                + ", or no duration."
            )
            continue
        if f.stated_start is not None:
            # SF-WRITE.113 (ADR-078 amended 2026-11-13): the person's own start.
            allowed = f.allowed_wordings("de" if de else "en")
            tool_lines.append(
                f"  - {f.tool}: the candidate's own start — "
                + " or ".join(f'"{w}"' for w in allowed)
                + ", or no duration."
            )
            continue
        hedge = span_hedges(f.years)
        if hedge is None:
            continue
        counted = ", ".join(label for _pid, label in f.positions if label)
        if f.start_conflict or span_above_career(f.years, ceiling):
            tool_lines.append(
                f"  - {f.tool}: no duration."
            )
            continue
        wordings = hedge["de"] if de else hedge["en"]
        tool_lines.append(
            f"  - {f.tool}: since {f.since} ({counted}) — "
            + " or ".join(f'"{w}"' for w in wordings)
            + "."
        )
    if not lines and not tool_lines:
        return ""
    out = [
        "EXPERIENCE DURATIONS (every duration this CV may state — in the summary, a "
        "bullet or the skills list. How a figure was found is never described in the CV.)"
    ]
    if lines:
        out.append(
            "The candidate's own figures, in their own sentences — state each with the "
            "same number and the same subject, never rounded and never moved to another "
            "subject:"
        )
        out.extend(lines)
    if tool_lines:
        out.append("Per tool or skill — the only wordings for its duration:")
        out.extend(tool_lines)
    out.append(
        "Any other duration is stated nowhere: never a figure from a skills entry, a "
        "ledger or evidence line, never rounded up, never added up across positions, and "
        "never a tool's or skill's span as the candidate's total experience. A tool with "
        "no line here gets no duration."
    )
    return "\n".join(out)
