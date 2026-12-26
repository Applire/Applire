# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A recorded denial that the SAME profile contradicts (Sorbet gate-blockers, delivery run 3).

A vault can hold a denial of an item and, at the same time, the item as the person's own:
a skill, or a technology of a position. The interview stored the denial
"Django" from an answer that says the Django monolith remains; the vault kept Django as a
technology of the position. Which side is true is not code's to decide. What code can
compute is the FACT that the two contradict each other (ADR-062 cl. 1):

* a denial is **contradicted** when an item the profile holds names its denied term, read
  with the stance matcher's own declared branch
  (:func:`stance.declared_denial_matches`: the denied term, or its head-noun bare term, at a
  word boundary in the item, with the alias groups). A narrower denial ("PSD2 licence")
  is never contradicted by a broader item ("PSD2");
* the items are the profile's claimable skills (``stance.entry_is_claimable``: an entry
  marked ``denied`` is the denial's own trace, the retraction the interview writes with
  it, and an ``unconfirmed`` one is no claim yet) and the technologies of every position
  and project: the entries that state "the person has X". A line of work is prose and
  is not read: it can name an item the person says was a colleague's ("Ran the Docker
  build pipeline" beside "I have never run Docker myself — that was a colleague's
  work"), and there the denial keeps acting (ruling B-1: an honest denial lowers the
  score; ADR-062 cl. 5: when unsure, claim less).

The writers' view acts on the denials that are NOT contradicted only
(:func:`writer_denials`, :func:`writer_profile`, :func:`writer_ledger`): a contradicted
denial is not offered as a limit to name, does not tell the CV writer to leave the item
out, and does not make the gap analysis treat the item as absent. The positive entry stays
usable. The delivery check that a document states a lack of an item the profile holds
(``limit_grounding.held_item_limits``) holds such a sentence for the person to decide.
The persisted profile is never changed here.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any, Iterable

@dataclass(frozen=True)
class Contradiction:
    """A recorded denial and the profile paths that hold its term."""

    concept: str
    held_at: tuple[str, ...]


def held_items(profile_json: dict[str, Any] | None) -> list[tuple[str, str]]:
    """``[(path, text)]`` of the items the profile holds as the person's own: claimable
    skills and the technologies of positions and projects."""
    from applire.services.profile.reconcile.stance import entry_is_claimable

    pj = profile_json if isinstance(profile_json, dict) else {}
    out: list[tuple[str, str]] = []
    for i, s in enumerate(pj.get("skills") or []):
        name = s.get("name") if isinstance(s, dict) else s
        if entry_is_claimable(s) and isinstance(name, str):
            out.append((f"skills[{i}]", name))
    for section in ("work_experience", "projects"):
        for i, entry in enumerate(pj.get(section) or []):
            if not isinstance(entry, dict):
                continue
            for j, t in enumerate(entry.get("technologies") or []):
                if isinstance(t, str):
                    out.append((f"{section}[{i}].technologies[{j}]", t))
    return out


def _concept(denial: Any) -> str:
    c = denial.get("concept") if isinstance(denial, dict) else getattr(denial, "concept", denial)
    return c.strip() if isinstance(c, str) else ""


def contradicted_denials(profile_json: dict[str, Any] | None) -> list[Contradiction]:
    """Every recorded denial an item of the same profile names, in record order."""
    from applire.services.profile.reconcile.stance import declared_denial_matches

    pj = profile_json if isinstance(profile_json, dict) else {}
    meta = pj.get("metadata") if isinstance(pj.get("metadata"), dict) else {}
    items = held_items(pj)
    out: list[Contradiction] = []
    seen: set[str] = set()
    for d in meta.get("denied_concepts") or []:
        concept = _concept(d)
        key = concept.casefold()
        if not concept or key in seen:
            continue
        held = tuple(path for path, text in items if declared_denial_matches(text, [concept]))
        if held:
            seen.add(key)
            out.append(Contradiction(concept, held))
    return out


def _contradicted_keys(profile_json: dict[str, Any] | None) -> frozenset[str]:
    return frozenset(c.concept.casefold() for c in contradicted_denials(profile_json))


def writer_denials(profile_json: dict[str, Any] | None, denials: Iterable[Any] | None = None) -> list[Any]:
    """The recorded denials a writer acts on: all but the contradicted ones. ``denials``
    defaults to the profile's own ``metadata.denied_concepts``; order kept."""
    pj = profile_json if isinstance(profile_json, dict) else {}
    if denials is None:
        meta = pj.get("metadata") if isinstance(pj.get("metadata"), dict) else {}
        denials = meta.get("denied_concepts") or []
    denials = list(denials)
    off = _contradicted_keys(pj)
    return [d for d in denials if _concept(d).casefold() not in off] if off else denials


def writer_profile(profile_json: dict[str, Any] | None) -> dict[str, Any]:
    """A COPY of the profile whose ``metadata.denied_concepts`` holds the writer denials."""
    pj = dict(profile_json or {})
    meta = pj.get("metadata")
    if not isinstance(meta, dict) or not meta.get("denied_concepts"):
        return pj
    kept = writer_denials(pj)
    if len(kept) == len(meta.get("denied_concepts") or []):
        return pj
    pj["metadata"] = {**meta, "denied_concepts": kept}
    return pj


def _row_held(concept: str, held: list[str]) -> bool:
    """Does an item the profile holds name this ledger row's own term?"""
    from applire.services.profile.reconcile.stance import declared_denial_matches

    return bool(concept) and any(declared_denial_matches(text, [concept]) for text in held)


def writer_ledger(keyword_ledger: list[dict[str, Any]] | None, profile_json: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The keyword ledger a writer reads: a ``denied`` row is an open ``gap`` row again
    when it is bound to a contradicted denial (its ``denied_by``, or its concept), or
    when an item the profile holds names the row's own term (the classifier bound
    "Payment settlement" to the denial "PSD2 licence" while the profile holds the skill
    "payment settlement", delivery run 3). ``reevaluate_gap_ledger_against_vault`` (on
    :func:`writer_profile`) then reads it: it is met when a LISTED item is the requirement
    (ADR-062 amended 2026-12-25), never because the word occurs in a sentence. Other rows untouched; the caller's rows are never changed."""
    ledger = list(keyword_ledger or [])
    if not any(isinstance(r, dict) and r.get("status") == "denied" for r in ledger):
        return ledger
    off = _contradicted_keys(profile_json)
    held = [text for _path, text in held_items(profile_json)]
    out: list[dict[str, Any]] = []
    reopened: list[int] = []
    for row in ledger:
        if isinstance(row, dict) and row.get("status") == "denied":
            bound = str(row.get("denied_by") or row.get("concept") or "").strip().casefold()
            if bound in off or _row_held(str(row.get("concept") or "").strip(), held):
                row = {k: v for k, v in copy.deepcopy(row).items() if k not in ("denied_by", "denial_level")}
                row.update(status="gap", claimable=False, evidence="")
                reopened.append(len(out))
        out.append(row)
    if not reopened:
        return ledger
    from applire.services.keyword_ledger import reevaluate_gap_ledger_against_vault

    # Issue 859 / SF-3 ("code may only lower a grade"): the vault check reads the REOPENED
    # rows only. A row the classifier itself graded "gap" is its judgement and stays as
    # it is — before, every open row of the ledger went through the substring lift here
    # whenever one denial was reopened, so a model "gap" could come back "direct" on a
    # word the vault happened to contain.
    lifted, _changed = reevaluate_gap_ledger_against_vault(
        [out[i] for i in reopened], writer_profile(profile_json)
    )
    for i, row in zip(reopened, lifted, strict=True):
        out[i] = row
    return out
