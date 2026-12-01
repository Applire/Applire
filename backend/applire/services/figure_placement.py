# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-101 (amended for #856): a figure stays on its own achievement.

The deterministic figure rail grades a figure ``grounded`` once the profile
records it anywhere in the entry. This module adds the achievement grain
(ADR-101 cl. 1 and 7): after the rail, ONE batched judgement per document reads
which piece of work each statement credits with each traced figure; code then
decides, as a fact, whether that work is stated by the figure's own profile
statement (its HOME) or a statement linked to it (a signature story).

Stricter only: a placed figure keeps the verdict it had; a figure credited to
another statement's work becomes ``misattributed`` (a truth point the person
decides, DH-1); a missing or malformed answer makes the audit incomplete for
that claim (MD-G13), never clean and never an accusation.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from applire.prompts.figure_placement import (
    FIGURE_PLACEMENT_SYSTEM_PROMPT,
    build_figure_placement_prompt,
    figure_placement_max_tokens,
)
from applire.schemas.oracle import ClaimResult, ClaimVerdict, EvidenceRef
from applire.services.oracle.matchers.figures import extract_figures
from applire.services.oracle.matchers.grounding import match_figures
from applire.services.oracle.matchers.vault import EvidenceUnit, VaultIndex
from applire.utils.figure_notation import normalise_figure_text

logger = logging.getLogger(__name__)

__all__ = [
    "PlacementItem",
    "CHECKER",
    "collect_items",
    "link_group",
    "decide",
    "resolve_figure_placements",
]

CHECKER = "figure_placement_judgement"
#: Items per call and calls per document (ADR-068 cl. 6 bound).
BATCH_SIZE = 25
MAX_CALLS = 2

#: The profile statements a piece of work can be stated in (no names, dates,
#: skills or technologies).
_CONTENT_PATH = re.compile(
    r"(?:\.responsibilities\[|\.achievements\[|\.description$|\.budget_managed$"
    r"|^signature_stories\[|^professional_summary)"
)
_STORY = re.compile(r"^(signature_stories\[\d+\])\.")
_GRADED_KINDS = {"bullet", "sentence", "clause"}


@dataclass
class PlacementItem:
    result_index: int
    figure_raw: str
    home: list[EvidenceUnit]
    group: frozenset[str]
    listed: list[EvidenceUnit]
    paragraph: str | None = None
    no_figure: list[tuple[str, str]] = field(default_factory=list)  # (id, statement)
    #: Each home's own link group (the home plus its story's other parts).
    groups: dict[str, frozenset[str]] = field(default_factory=dict)
    #: RULING M-12b: the figure states a change in the claim (``change_figures``).
    change: bool = True
    #: MD-GB14: every unit holding the figure -> the home it is (the first unit
    #: with the same statement; a story mirror of an achievement is that home).
    alias: dict[str, str] = field(default_factory=dict)
    #: MD-GB16: for a figure that states no change, the change figures of the
    #: same clause of the line, and the homes holding EVERY figure of that clause.
    partners: frozenset[str] = frozenset()
    joint: frozenset[str] = frozenset()
    #: MD-GB17: when a home is a scope fact of its role, that role's scope facts.
    scope: frozenset[str] = frozenset()
    #: MD-GB19: the figure's own sentence of the statement, when nothing is
    #: written before it (in the bullet or summary sentence; for a letter
    #: sentence, in its paragraph); "" otherwise.
    lead_sentence: str = ""


def link_group(home: list[EvidenceUnit], index: VaultIndex) -> frozenset[str]:
    """The paths that state the figure, plus the other parts of a signature
    story that states it (a story is one recorded achievement, ADR-055)."""
    paths = {u.path for u in home}
    stories = {m.group(1) for u in home if (m := _STORY.match(u.path))}
    for u in index.units:
        m = _STORY.match(u.path)
        if m and m.group(1) in stories:
            paths.add(u.path)
    return frozenset(paths)


def _listed_units(
    home: list[EvidenceUnit], claim_owner: str | None, index: VaultIndex
) -> list[EvidenceUnit]:
    owners: set[str] = set()
    for u in home:
        owners |= set(u.owner_ids)
    if claim_owner:
        owners.add(claim_owner)
    group = link_group(home, index)
    out: list[EvidenceUnit] = []
    for u in index.units:
        if u.path in group or (
            _CONTENT_PATH.search(u.path) and owners & set(u.owner_ids)
        ):
            if u not in out:
                out.append(u)
    return out


def _paragraph_of(location: str, letter_data: dict[str, Any] | None) -> str | None:
    m = re.match(r"body\.paragraphs\[(\d+)\]", location or "")
    if not m or not letter_data:
        return None
    paras = (letter_data.get("body") or {}).get("paragraphs") or []
    i = int(m.group(1))
    if i >= len(paras):
        return None
    p = paras[i]
    return " ".join(p) if isinstance(p, list) else str(p)


def _no_figure_records(profile: Any, owners: set[str]) -> list[tuple[str, str]]:
    raw = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
    meta = (raw or {}).get("metadata") or {}
    out = []
    for i, rec in enumerate(meta.get("unquantified_works") or []):
        if not isinstance(rec, dict):
            continue
        if rec.get("withdrawn_at") or not (rec.get("statement") or "").strip():
            continue  # a withdrawn record stays in the history and is never read (M-5c)
        if rec.get("entry_id") in owners:
            works = "; ".join(w.strip() for w in rec.get("works") or [] if isinstance(w, str) and w.strip())
            said = rec["statement"].strip()
            out.append((f"metadata.unquantified_works[{i}]", f"{works} — {said}" if works else said))
    return out


_ENTRY = re.compile(r"^work_experience\[(\d+)\]")


def _role_scope(profile: Any, index: VaultIndex, entry: int) -> frozenset[str]:
    """MD-GB17: the paths of a role's scope facts, as the profile records them
    (a fact, the schema's own): every ``role_fact_projections`` field of the
    entry — its structured field, and the entry line its recorded quote is."""
    raw = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
    entries = (raw or {}).get("work_experience") or []
    if not (0 <= entry < len(entries)) or not isinstance(entries[entry], dict):
        return frozenset()
    projections = entries[entry].get("role_fact_projections") or {}
    if not isinstance(projections, dict):
        return frozenset()
    prefix = f"work_experience[{entry}]"
    fields = {f"{prefix}.{k}" for k in projections}
    quotes = {_bare_text(p.get("quote")) for p in projections.values() if isinstance(p, dict) and p.get("quote")}
    return frozenset(
        u.path for u in index.units
        if u.path in fields or (u.path.startswith(prefix + ".") and _bare_text(u.text) in quotes)
    )


def _bare_text(text: str) -> str:
    return " ".join(re.sub(r"[^\w%€$.,]+", " ", (text or "").casefold()).split()).strip(" .,")


def _same_statement(units: list[EvidenceUnit]) -> dict[str, str]:
    """MD-GB14: each unit's path -> the path of the first unit stating the same
    text (a fact: equal after the figure normalisation and ``_bare_text``). The
    same statement stored twice (an achievement and its story mirror) is ONE
    home; a pair that differs in a word or a figure stays two."""
    first: dict[str, str] = {}
    return {u.path: first.setdefault(_bare_text(normalise_figure_text(u.text)), u.path) for u in units}


_CLAUSE_END = re.compile(r";|(?<=[.!?])\s+")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def _lead_sentence(raw: str, text: str, paragraph: str | None) -> str:
    """MD-GB19: the sentence of *text* holding *raw* when it is the first thing
    written (the statement's first sentence, and for a letter sentence the
    first sentence of its paragraph); "" when anything comes before it."""
    sentences = _SENTENCE_END.split((text or "").strip())
    if not raw or not sentences or raw not in sentences[0]:
        return ""
    if paragraph is not None and not " ".join(paragraph.split()).startswith(" ".join(sentences[0].split())):
        return ""
    return sentences[0]


def _restated_result(item: "PlacementItem", work: dict[str, Any]) -> bool:
    """MD-GB19 (a fact): a judged "work" that names no unit and whose words are
    the figure's whole lead sentence is the result restated, not a work. The
    judge prompt says a result is never a work and a statement that presents
    the figure by itself has no work; a bare result written AFTER work keeps
    its reading (credited to the work it follows): no lead sentence."""
    return (not (work.get("units") or []) and bool(item.lead_sentence)
            and _bare_text(str(work.get("words") or "")) == _bare_text(item.lead_sentence))


def _clause_of(raw: str, text: str) -> int:
    """The index of the first clause of *text* (split at ";" and sentence ends)
    that holds *raw*; -1 when none does."""
    return next((i for i, c in enumerate(_CLAUSE_END.split(text or "")) if raw and raw in c), -1)


def _in_a_name(raw: str, text: str) -> bool:
    """MD-GB15: every occurrence of *raw* in *text* lies inside a name's number —
    a standard identifier, a designation or a version label ("ISO 45001",
    "IFRS 16", "Industrie 4.0"). ONE implementation: the letter guard's reading
    (ADR-052 am. 2026-10-16, 784:61), which calls the Oracle's own identifier
    exclusion. Such a number is not a measurement and gets no placement item."""
    from applire.services.letter_figure_guard import _fold_punct, _identifier_spans

    folded = _fold_punct(text or "")
    spans = _identifier_spans(folded)
    hits = [m.start() for m in re.finditer(re.escape(raw), folded)] if raw else []
    return bool(hits) and all(any(a <= h < b for a, b in spans) for h in hits)


def collect_items(
    results: list[ClaimResult],
    index: VaultIndex,
    profile: Any,
    letter_data: dict[str, Any] | None = None,
) -> list[PlacementItem]:
    """Every (claim, traced non-year figure) the deterministic pass left
    ``grounded`` on a CV bullet, CV summary sentence or letter sentence."""
    items: list[PlacementItem] = []
    for ri, res in enumerate(results):
        claim, verdict = res.claim, res.verdict
        if verdict.verdict != "grounded" or claim.kind not in _GRADED_KINDS:
            continue
        if claim.location.startswith("work_history") and ".bullets" not in claim.location:
            continue
        matched = match_figures(extract_figures(claim.text), index).matched
        seen: set[str] = set()
        own = _bare_text(claim.text)
        changes = change_figures(claim.text)
        # MD-GB16: every traced figure of the line, by clause, with the paths that hold it.
        held_by: dict[str, tuple[int, frozenset[str]]] = {}
        for fig, units in matched:
            if fig.kind == "year" or fig.raw in held_by or _in_a_name(fig.raw, claim.text):
                continue
            paths = frozenset(u.path for u in units if not _in_a_name(fig.raw, u.text))
            if paths:
                held_by[fig.raw] = (_clause_of(fig.raw, claim.text), paths)
        for fig, units in matched:
            if fig.kind == "year" or fig.raw in seen:
                continue
            seen.add(fig.raw)
            if _in_a_name(fig.raw, claim.text):
                continue  # MD-GB15: a number inside a name measures nothing
            units = [u for u in units if not _in_a_name(fig.raw, u.text)]
            if not units:
                continue
            # A line that IS the unit holding its figure (the same words) has
            # moved nothing: no judgement is needed (a fact, equality).
            if any(_bare_text(u.text) == own for u in units):
                continue
            listed = _listed_units(units, claim.source_experience_id, index)
            alias = _same_statement(units)
            groups: dict[str, frozenset[str]] = {}
            for u in units:
                groups[alias[u.path]] = groups.get(alias[u.path], frozenset()) | link_group([u], index)
            owners = set().union(*(set(u.owner_ids) for u in listed)) if listed else set()
            scope: frozenset[str] = frozenset()
            for i in {int(m.group(1)) for u in units if (m := _ENTRY.match(u.path))}:
                role = _role_scope(profile, index, i)
                if role & {u.path for u in units}:
                    scope |= role
            partners: frozenset[str] = frozenset()
            joint: frozenset[str] = frozenset()
            clause = held_by[fig.raw][0]
            if fig.raw not in changes and clause >= 0:
                same = {r: p for r, (c, p) in held_by.items() if c == clause}
                partners = frozenset(r for r in same if r in changes)
                if partners:
                    joint = frozenset(alias[p] for p in frozenset.intersection(*same.values()))
            paragraph = _paragraph_of(claim.location, letter_data)
            items.append(
                PlacementItem(
                    result_index=ri,
                    figure_raw=fig.raw,
                    home=[u for u in units if alias[u.path] == u.path],
                    group=link_group(list(units), index),
                    groups=groups,
                    listed=listed,
                    paragraph=paragraph,
                    no_figure=_no_figure_records(profile, owners),
                    change=fig.raw in changes,
                    alias=alias,
                    partners=partners,
                    joint=joint,
                    scope=scope,
                    lead_sentence=_lead_sentence(fig.raw, claim.text, paragraph),
                )
            )
    return items


#: Whether the result answer is read for every item (case B, RULING M-12) or
#: only for a figure that more than one profile statement holds (case A).
RESULT_ON_EVERY_ITEM = True

#: RULING M-12b — the result answer counts only for a figure that states a
#: change. Decided by the figure extractor's own kinds (``Figure.kind``:
#: percent | currency | year | number | duration | datasize), never by words:
#: a percent always; any other non-year kind only as one end of a from-to
#: pair. A period, a count, a size, a target or a number inside a name is no
#: change, and the profile giving it for another thing holds nothing.
CHANGE_KINDS = frozenset({"percent"})
#: A pair's first end may be a bare number whose unit the second end states
#: once ("from 45 to 8 minutes", "von 4,1 auf 2,3 %").
_UNIT_KINDS = frozenset({"percent", "currency", "duration", "datasize"})
#: Between the two ends of a pair: at most one word and no figure ("to",
#: "auf", "→", a dash).
_PAIR_GAP = re.compile(r"^[^\w]*(?:[^\W\d]+[^\w]*)?$")


_BARE_NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)?(?![\w])")
_YEAR = re.compile(r"(?:19|20)\d\d")


@dataclass(frozen=True)
class _Bare:
    raw: str
    kind: str = "number"


def change_figures(text: str) -> frozenset[str]:
    """The figures of *text* that state a change (a fact, by the extractor's
    kinds): every percent, and both ends of a from-to pair — two neighbouring
    figures with at most one word between them, of the same kind or a bare
    number followed by a figure with a unit."""
    text = text or ""
    spans: list[tuple[int, int, Any]] = []
    taken: set[int] = set()
    for f in extract_figures(text):
        if f.kind == "year" or not f.raw:
            continue
        start = text.find(f.raw)
        while start in taken and start >= 0:
            start = text.find(f.raw, start + 1)
        if start < 0:
            continue
        taken.add(start)
        spans.append((start, start + len(f.raw), f))
    # A small bare number the extractor leaves out ("from 10 to 7 days") still
    # ends a pair: it reads as kind "number" (never a year, never inside a figure).
    for m in _BARE_NUMBER.finditer(text):
        if not any(a <= m.start() < b for a, b, _ in spans) and not _YEAR.fullmatch(m.group(0)):
            spans.append((m.start(), m.end(), _Bare(m.group(0))))
    spans.sort(key=lambda t: t[0])
    out = {f.raw for _, _, f in spans if f.kind in CHANGE_KINDS}
    for (s1, e1, a), (s2, e2, b) in zip(spans, spans[1:]):
        same = a.kind == b.kind or (a.kind == "number" and b.kind in _UNIT_KINDS)
        if same and s2 >= e1 and _PAIR_GAP.match(text[e1:s2]):
            out |= {a.raw, b.raw}
    return frozenset(out)


def reads_result(item: PlacementItem) -> bool:
    """Case A (several homes) reads the result answer for every figure; case B
    (one home) only for a figure that states a change (RULING M-12b)."""
    return len(item.home) > 1 or (RESULT_ON_EVERY_ITEM and item.change)


def _stating(item: PlacementItem, result_units: Any, ids: dict[str, str]) -> set[str]:
    """The homes the judge's result answer names (a fact: id intersection)."""
    if not isinstance(result_units, list):
        return set()
    named = {ids[u] for u in result_units if isinstance(u, str) and u in ids}
    return {item.alias.get(p, p) for p in named} & {u.path for u in item.home}


def _states_the_figure(text: str, figure_raw: str) -> bool:
    """MD-SG19: *text* states the figure *figure_raw* (kind and canonical value)."""
    wanted = {(f.kind, f.value) for f in extract_figures(figure_raw)}
    return bool(wanted) and bool(wanted & {(f.kind, f.value) for f in extract_figures(text or "")})


def decide(
    item: PlacementItem,
    works: list[dict[str, Any]],
    ids: dict[str, str],
    result_units: Any = None,
) -> str:
    """The fact: ``placed`` / ``other_result`` / ``other_work`` /
    ``unquantified``, or ``unanswered`` when the result answer is missing.

    *works* is the judge's answer for this item (already id-checked); *ids*
    maps the prompt's unit ids to vault paths. When the figure has several
    homes (case A), it is placed only when ONE home states the same result
    (*result_units*, the judge's second answer) and, if the statement names a
    work, that home's own link group states the work: two statements that hold
    the same value are never read as one."""
    allowed = item.group
    if reads_result(item):
        if not isinstance(result_units, list) or any(not isinstance(u, str) or u not in ids for u in result_units):
            return "unanswered"
        stating = _stating(item, result_units, ids)
        if not stating:
            # No statement holding the figure states this result (case A: any
            # figure; case B: a change — another measured thing, the other
            # direction): the figure measures something else.
            return "other_result"
        allowed = frozenset().union(*(item.groups.get(h, frozenset({h})) for h in stating))
        if stating & item.scope:
            allowed |= item.scope  # MD-GB17: the stated home is a scope fact of its role
    elif item.scope:
        allowed |= item.scope
    works = [w for w in works if not _restated_result(item, w)]  # MD-GB19
    if not works:
        return "placed"
    # MD-SG19: a no-figure record whose own stored answer states this very figure is
    # no evidence that the work has none (a fact: same kind, same value).
    nf_paths = {p for p, said in item.no_figure if not _states_the_figure(said, item.figure_raw)}
    outcome = "placed"
    for w in works:
        paths = {ids[u] for u in w.get("units") or [] if u in ids}
        if paths & allowed:
            continue
        outcome = "unquantified" if paths & nf_paths else (
            outcome if outcome == "unquantified" else "other_work"
        )
    return outcome


def _placed_with_its_change(
    n: int, items: list[PlacementItem], decided: dict[int, tuple[str, list[dict[str, Any]], dict[str, Any], dict[str, str]]],
) -> bool:
    """MD-GB16 (a fact): a figure that states no change (a period, a count) is
    placed when ONE profile statement holds every figure of its clause of the
    line and the judge's result answer for every change figure of that clause
    names that statement. The companion then asks no result question of its
    own (the change's own verdict still decides the line: a change credited to
    another work holds it with that card); a period moved next to another
    change has no such statement and keeps its own question."""
    it = items[n]
    if not it.partners or not it.joint:
        return False
    common = set(it.joint)
    for m, other in enumerate(items):
        if other.result_index != it.result_index or other.figure_raw not in it.partners:
            continue
        if m not in decided:
            return False
        _, _, a, ids = decided[m]
        common &= _stating(other, a.get("result_units"), ids)
    return bool(common)


def _result_words(answer_words: Any, statement: str) -> str:
    """The judge's words for the measured thing when they are the statement's
    own (a fact: substring), else the statement itself."""
    w = " ".join(str(answer_words or "").split())
    return w if w and w.casefold() in " ".join(statement.split()).casefold() else statement


def _held_verdict(
    item: PlacementItem, outcome: str, words: str, before: ClaimVerdict, stating: set[str] | None = None,
    result: str = "",
) -> ClaimVerdict:
    # The card names the home that states the claimed result, when one does.
    named = [u for u in item.home if stating and u.path in stating] or item.home
    home_text = named[0].text if named else ""
    common = dict(
        verdict="misattributed",
        checker=CHECKER,
        evidence=[EvidenceRef(kind="profile_path", ref=u.path, excerpt=u.text[:240]) for u in item.home],
        detail_params={"figure": item.figure_raw, "work": words, "recorded": home_text},
        figures=[item.figure_raw],
    )
    if outcome == "other_result":
        return ClaimVerdict(
            detail=(f"The figure {item.figure_raw} is given for \"{result}\"; the profile gives it for "
                    f"another result: \"{home_text}\"."),
            detail_key="figureOnOtherResult",
            **{**common, "detail_params": {"figure": item.figure_raw, "result": result, "recorded": home_text}},
        )
    if outcome == "unquantified":
        return ClaimVerdict(
            detail=(f"The figure {item.figure_raw} is written as the result of work the person said "
                    f"has no figure ({words})."),
            detail_key="figureOnUnquantifiedWork",
            **common,
        )
    return ClaimVerdict(
        detail=(f"The figure {item.figure_raw} belongs to the profile statement \"{home_text}\", "
                f"not to the work it is written as the result of ({words})."),
        detail_key="figureOnOtherWork",
        **common,
    )


async def resolve_figure_placements(
    results: list[ClaimResult],
    index: VaultIndex,
    profile: Any,
    provider: Any,
    *,
    letter_data: dict[str, Any] | None = None,
    log: list[dict[str, Any]] | None = None,
) -> tuple[list[ClaimResult], int]:
    """Return the results with misplaced figures held, and the number of
    claims the judgement could not answer (counted as ``placement_unavailable``)."""
    items = collect_items(results, index, profile, letter_data)
    if not items:
        return results, 0
    unanswered = {it.result_index for it in items}
    if provider is None:
        logger.info("ORACLE_JUDGEMENT_UNAVAILABLE reason=no_provider seam=figure_placement")
        return results, len(unanswered)
    out = list(results)
    held: set[int] = set()
    answered: set[int] = set()
    failed: set[int] = set()
    # item index -> (outcome, works, answer, ids); the holds are written after
    # every batch is decided (MD-GB16 reads a companion with its clause's change).
    decided: dict[int, tuple[str, list[dict[str, Any]], dict[str, Any], dict[str, str]]] = {}
    for start in range(0, len(items), BATCH_SIZE):
        if start // BATCH_SIZE >= MAX_CALLS:
            break
        batch = items[start : start + BATCH_SIZE]
        uid_of: dict[str, str] = {}
        units: list[tuple[str, str]] = []
        for it in batch:
            for u in it.listed:
                if u.path not in uid_of:
                    uid_of[u.path] = f"U{len(uid_of) + 1}"
                    units.append((uid_of[u.path], u.text))
            for path, statement in it.no_figure:
                if path not in uid_of:
                    uid_of[path] = f"U{len(uid_of) + 1}"
                    units.append((uid_of[path], f"(the person, asked for a figure: no figure) {statement}"))
        prompt_items = [
            {
                "id": f"I{k + 1}",
                "kind": "cv_bullet" if ".bullets[" in results[it.result_index].claim.location
                else "letter_sentence" if it.paragraph else "summary_sentence",
                "statement": results[it.result_index].claim.text,
                "figure": it.figure_raw,
                **({"paragraph": it.paragraph} if it.paragraph else {}),
            }
            for k, it in enumerate(batch)
        ]
        prompt = build_figure_placement_prompt(prompt_items, units)
        try:
            response = await provider.aparse_json(
                prompt,
                system=FIGURE_PLACEMENT_SYSTEM_PROMPT,
                temperature=0.0,
                max_tokens=figure_placement_max_tokens(len(batch)),
            )
        except Exception as exc:  # fail-safe: incomplete, never clean
            logger.info("ORACLE_JUDGEMENT_UNAVAILABLE reason=provider_error seam=figure_placement (%s)", type(exc).__name__)
            continue
        if log is not None:
            log.append({"prompt": prompt, "response": response})
        answers = {}
        for a in (response or {}).get("items") or [] if isinstance(response, dict) else []:
            if isinstance(a, dict) and isinstance(a.get("id"), str):
                answers[a["id"]] = a
        ids = {v: k for k, v in uid_of.items()}
        for k, it in enumerate(batch):
            a = answers.get(f"I{k + 1}")
            works = a.get("works") if isinstance(a, dict) else None
            if not isinstance(works, list) or any(
                not isinstance(w, dict) or any(u not in ids for u in (w.get("units") or []))
                for w in works
            ):
                continue
            decided[start + k] = (decide(it, works, ids, a.get("result_units")), works, a, ids)
    for n, it in enumerate(items):
        if n not in decided:  # a malformed answer or a failed call: incomplete
            failed.add(it.result_index)
            continue
        outcome, works, a, ids = decided[n]
        if outcome != "placed" and _placed_with_its_change(n, items, decided):
            outcome = "placed"
        if outcome == "unanswered":
            failed.add(it.result_index)
            continue
        answered.add(it.result_index)
        if outcome != "placed" and it.result_index not in held:
            words = "; ".join(str(w.get("words") or "") for w in works)
            out[it.result_index] = ClaimResult(
                claim=results[it.result_index].claim,
                verdict=_held_verdict(it, outcome, words, results[it.result_index].verdict,
                                      _stating(it, a.get("result_units"), ids),
                                      _result_words(a.get("result_words"), results[it.result_index].claim.text)),
            )
            held.add(it.result_index)
    unavailable = len((failed | (unanswered - answered)) - held)
    return out, unavailable
