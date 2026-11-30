# Copyright (C) 2024-2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""
Deterministic Keyword Ledger builder (ADR-048, E037/US198).

The ledger is the single source of truth for every JD expectation. Each entry
carries a ``concept`` (drives the fit score via ADR-035) and its literal
``surface_forms`` (drive ATS coverage via ADR-039), classified ``direct`` /
``partial`` / ``gap`` against the profile with supporting ``evidence``.

The LLM supplies only the status, evidence, and surface forms. Python is
authoritative for ``sources`` (which JD list each expectation came from) and the
derived ``fit_weight`` — never the LLM (mirrors ADR-035's slot-weight rule).
"""

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from applire.services.profile.reconcile.stance import (
    containment_release_form,
    declared_denial_matches,
    denial_release_corpus,
    entry_is_claimable,
    exclude_unconfirmed,
    is_denied_concept,
)
from applire.content_log import content_logger
from applire.content_log import label

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

# fit_weight by the strongest source a concept belongs to.
REQUIRED_WEIGHT = 1.0
NICE_TO_HAVE_WEIGHT = 0.5
KEYWORD_ONLY_WEIGHT = 0.0

# ADR-048 amended 2026-07-27 (driven by ADR-059's amendment of the same date):
# four values, not three. ``gap`` narrowed to mean UNKNOWN — no signal, never
# asked, or asked and unanswered; ``denied`` means the candidate was asked and
# stated they do not have it. ``claimable`` is unchanged (``status in {direct,
# partial}``) so a denial is still never claimable — but "we do not know" and
# "they told us no" stop being the same value, which is what the interview, the
# writers and the ADR-060 critic each need in order to behave differently.
#
# NOTE the wire name: ``gap`` now means "unknown". The clearer rename was
# deliberately not taken mid-flavour (recorded as debt in the ADR).
_VALID_STATUS = {"direct", "partial", "gap", "denied"}

#: ADR-100 M-2 — the ledger row's key for the persisted denial the gap
#: classifier bound it to (the record's own ``DeniedConcept.concept``).
DENIED_BY_KEY = "denied_by"

# The one place the honest marker is spelled, so the floor and every write seam
# that records a denial cite identical evidence text.
DENIED_EVIDENCE = "Candidate explicitly stated a limit here (interview)."

# ADR-059 amended 2026-08-08 (#486) — the floor's OTHER outcome, and the reason
# it needs its own marker. A concept reached only by CONTAINMENT in a denied
# compound ("CSS" inside a denied "Tailwind CSS") is floored — never claimable —
# but the candidate never named it, so writing DENIED_EVIDENCE for it would put
# testimony in the ledger that was never given (and render it verbatim into a
# letter: "THE CANDIDATE WAS ASKED AND STATED THEY DO NOT HAVE THIS"). This
# marker states exactly what is known: no evidence, and a related limit — a fact
# about the ledger, not a quotation of the candidate.
DENIAL_FLOOR_EVIDENCE = (
    "Not claimable: no vault evidence for this concept outside a related limit "
    "the candidate stated (no statement was made about this term itself)."
)


def join_evidence_parts(parts: list[str]) -> str:
    """Join several members' evidence into one readable text (Hazelnut build 3 / WP-G).

    The merged row's evidence is SHOWN — the gaps page's "Schlagworte" card and the
    writers' ledger block both render it — and the old ``"; ".join`` glued whole
    sentences into ``"…in der Fertigung.; SAP-Erfahrung…"`` (10 of 12 baseline-matrix
    gap analyses carried the ``.;`` seam). Each part becomes a sentence of its own:
    trailing separators are dropped, a part without closing punctuation gets a full
    stop, and the parts are joined by a space. Pure formatting — no part is dropped,
    reordered or reworded, so #434's every-member guarantee and
    :func:`verified_adjacent_material` (span-based, punctuation-blind) are unaffected.
    """
    sentences: list[str] = []
    for part in parts:
        text = (part or "").strip().rstrip(";,").rstrip()
        if not text:
            continue
        if text[-1] not in ".!?…\"'»“”":
            text += "."
        sentences.append(text)
    return " ".join(sentences)


def _norm(s: str) -> str:
    return (s or "").strip().casefold()


def is_denial_floored(entry: dict[str, Any] | None) -> bool:
    """G-4 (founder, Hazelnut build 4): a row the ADR-059 containment floor
    wrote — ``gap``, not claimable, :data:`DENIAL_FLOOR_EVIDENCE` — because the
    candidate's own "no" covers it. The floor is unchanged (no credit, never
    claimed); every SURFACE counts the row as handled by the candidate's answer
    (the declined bucket), never as open. A fact about the row (ADR-062 cl. 1)."""
    return (
        isinstance(entry, dict)
        and entry.get("status") == "gap"
        and entry.get("evidence") == DENIAL_FLOOR_EVIDENCE
    )


def _matches(a_norm: str, b_norm: str) -> bool:
    """Exact or substring (either direction) — mirrors compute_match_score()."""
    if not a_norm or not b_norm:
        return False
    return a_norm == b_norm or a_norm in b_norm or b_norm in a_norm


#: The posting's own sentence is quoted to the writer at most this long. The writer
#: already holds the whole posting's derivatives; this line exists to say WHICH evidence
#: answers the requirement, not to re-deliver the JD.
_JD_PHRASE_MAX_CHARS = 220

#: Sentence-ish boundaries in a scraped posting: real punctuation, bullet markers and the
#: line breaks a bullet list is actually made of.
_JD_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;:])\s+|\n+|(?:^|\s)[-–—•*]\s+")


def jd_qualifying_phrase(
    concept: str,
    surface_forms: list[str] | None,
    jd_text: str | None,
) -> str | None:
    """The posting's OWN sentence naming this concept, verbatim — or ``None`` (#415).

    **Why a ledger entry needs one.** `HGB` is graded `direct` and claimable, the document
    says "HGB" repeatedly, and every coverage instrument is therefore satisfied — while
    the specific evidence answering the posting's actual sentence ("Eigenverantwortliche
    Erstellung von Monats- und **Jahresabschluss**-Reporting (HGB)") is never selected.
    The delivered CV contained neither `Jahresabschluss` nor `Wirtschaftsprüfer`, both of
    which the vault held. The concept's GRANULARITY is what fails, not the writer's
    honesty: a coarse token cannot tell the writer *which* HGB evidence answers the
    requirement, because by the time the ledger is built the posting's sentence is gone
    and only the extracted term survives.

    Ruling W-4 (2026-09-13) takes the cheaper of #415's own two directions: carry the
    posting's qualifying phrase now, leave ADR-065 decomposition (splitting `HGB` into
    sub-capabilities) to Strawberry. The phrase changes no concept identity, so nothing
    keyed on `concept` moves — not `compute_match_score`, not the coverage instruments,
    not a published `docs/llm-models.md` matrix row.

    **Verbatim, and that is load-bearing** (W-4's own note; PR #623's grounding rule).
    The returned string is a contiguous span of ``jd_text``, never a paraphrase and never
    assembled from pieces — so the phrase cannot itself become an inflated requirement.
    A purely deterministic substring lookup: a FACT under ADR-062 clause 1, not a
    judgement about what the posting means.

    **Status, stated honestly (ruling W-4b, 2026-09-13): SHIPPED, UNEXERCISED ON ITS
    TARGET POPULATION** — a coarse concept with no fine-grained sibling in the ledger.
    Measured n=5 per arm on the captured 2026-08-01 `controlling_emma_de` writer call
    (charter run 13, the run #415 reports): `Jahresabschluss` and `Wirtschaftsprüfer`
    reach the draft **5/5 with the phrase and 5/5 without it**. The reason is not that
    the phrase fails — it is that THAT run's ledger already carried `Jahresabschluss` as
    its own claimable concept with the Wirtschaftsprüfer evidence, so the coarse-concept
    mechanism #415 describes was not what the run exercised. Per-round attribution over
    the same log (records 55-69) shows the writer emitting both terms in round 1 and
    every corrector round through `cv_language` keeping them, so **the delivered loss
    #415 measured happened after the writer chain** — see the Writer collector's
    `_cap_bullets` TAIL_DELETE line. Keep-vs-revert is an open founder triage item; until
    a run with a genuinely coarse concept is measured, this is recorded as *intended*,
    not as *in force*.

    Selection: among the posting's sentences that contain the concept or one of its
    surface forms (case-insensitively, as a substring — the same predicate the union is
    built with), the one carrying the MOST words, capped at ``_JD_PHRASE_MAX_CHARS``;
    ties go to the first occurrence.

    Most words, not fewest, and the first draft of this function had it backwards. On the
    `HGB` posting the shortest matching sentence is *"Wir bieten HGB."* — a benefits line
    — while the sentence the defect is actually about is *"Eigenverantwortliche Erstellung
    von Monats- und Jahresabschluss-Reporting (HGB) für die Unternehmensgruppe."* The
    whole point of #415 is that the bare token is not enough, so the useful sentence is
    the one that QUALIFIES it. The cap is what keeps that from degenerating into a
    paragraph, and a candidate sentence over the cap is skipped rather than truncated: a
    truncated quote is no longer verbatim.
    """
    if not jd_text:
        return None
    probes = [p for p in ([concept] + list(surface_forms or [])) if p and p.strip()]
    if not probes:
        return None
    probes_norm = [_norm(p) for p in probes]
    best: tuple[int, str] | None = None
    for raw in _JD_SENTENCE_SPLIT.split(jd_text):
        # Leading list markers are the posting's FORMATTING, not its words — a scraped
        # bullet arrives as "- Eigenverantwortliche …". Stripping them keeps the quoted
        # span verbatim in content while not shipping a stray dash into the writer's
        # input view. Nothing else is edited: no truncation, no re-casing, no joining of
        # two sentences.
        sentence = " ".join((raw or "").split()).lstrip("-–—•*\u00b7 ").strip()
        if not sentence or len(sentence) > _JD_PHRASE_MAX_CHARS:
            continue
        low = sentence.casefold()
        if not any(p in low for p in probes_norm):
            continue
        # A sentence that IS the bare term adds nothing the `concept` field does not
        # already say — the whole defect is that the bare term is not enough.
        if low.strip(".!?;:,()[] ") in probes_norm:
            continue
        words = len(sentence.split())
        if best is None or words > best[0]:
            best = (words, sentence)
    return best[1] if best else None


def _fit_weight(sources: set[str]) -> float:
    if "required" in sources:
        return REQUIRED_WEIGHT
    if "nice_to_have" in sources:
        return NICE_TO_HAVE_WEIGHT
    return KEYWORD_ONLY_WEIGHT  # keyword-only


def _tokens(s: str) -> list[str]:
    """Normalised word tokens of a concept, e.g. "CI/CD pipelines" -> ["ci", "cd", "pipelines"].

    Splits on non-word-character sequences, treating Unicode letters (including umlauts
    and accented characters) as word characters. Fixes #408: German umlauts (ä, ö, ü, ß)
    and other diacritics are now correctly recognized as part of tokens, not as separators.
    """
    return [t for t in re.split(r"[^\w]+", _norm(s)) if t]


def _is_token_prefix_dup(a_tokens: list[str], b_tokens: list[str]) -> bool:
    """True when the shorter token list is a leading slice of the longer one.

    This catches the LLM emitting both a short keyword and the JD's full phrase
    ("Kubernetes" vs "Kubernetes (production at scale)" -> ["kubernetes"] is a
    prefix of ["kubernetes", "production", "at", "scale"]). It deliberately does
    NOT treat a sub-token ("java" in "javascript") or a mid-phrase token ("saas"
    inside "multi tenant saas platform scaling") as a duplicate.
    """
    if not a_tokens or not b_tokens:
        return False
    short, long = (a_tokens, b_tokens) if len(a_tokens) <= len(b_tokens) else (b_tokens, a_tokens)
    return long[: len(short)] == short


def _surface_norm_set(entry: dict[str, Any]) -> set[str]:
    """Normalised surface forms of an entry, including its own concept name."""
    forms = entry.get("surface_forms") or [entry.get("concept", "")]
    s = {_norm(f) for f in forms if _norm(f)}
    s.add(_norm(entry.get("concept", "")))
    s.discard("")
    return s


def _surface_forms_norm(entry: dict[str, Any]) -> set[str]:
    """Normalised surface forms only — WITHOUT the concept name folded in."""
    forms = entry.get("surface_forms") or [entry.get("concept", "")]
    return {_norm(f) for f in forms if _norm(f)}


def _is_mirror_surface_dup(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """True when two entries are clearly the same concept via their surface forms.

    Two independent signals, both conservative:

    1. **Mutual concept membership** — each entry's canonical name appears among
       the other's surface forms (``AI`` ↔ ``Artificial Intelligence``). A
       one-directional overlap (``Collaborative Research`` lists ``Research`` but
       not vice versa) is deliberately NOT enough.
    2. **Identical surface-form sets** — the LLM emitted the same concept twice
       under different canonical names (``Artificial Intelligence (AI)`` vs
       ``AI``) where neither name is the other's surface form, but both list the
       exact same forms. Distinct concepts never share an identical multi-form
       set (``Algorithm design`` and ``Algorithm development`` do not), so this
       stays safe from false merges.
    """
    a_c, b_c = _norm(a.get("concept", "")), _norm(b.get("concept", ""))
    if not a_c or not b_c:
        return False
    if a_c in _surface_norm_set(b) and b_c in _surface_norm_set(a):
        return True
    a_sf = _surface_forms_norm(a)
    return bool(a_sf) and a_sf == _surface_forms_norm(b)


def _attested_skill_labels(profile_json: dict[str, Any] | None) -> set[str]:
    """Normalized ``skills[].name`` labels the candidate has ATTESTED —
    claimable entries only (via the shared :func:`entry_is_claimable`
    predicate, so denied and unconfirmed entries never testify). The fact
    source for #555's collapse narrowing."""
    labels: set[str] = set()
    for skill in (profile_json or {}).get("skills") or []:
        if not isinstance(skill, dict) or not entry_is_claimable(skill):
            continue
        norm = _norm(skill.get("name", ""))
        if norm:
            labels.add(norm)
    return labels


def _collapse_prefix_duplicates(
    ledger: list[dict[str, Any]],
    attested_skills: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Collapse duplicate concepts that share the same status (E037 F2 + follow-up).

    The LLM often emits the same skill twice — either as a short keyword and the
    JD's full requirement phrase (``Kubernetes`` vs ``Kubernetes (production at
    scale)``, a *token prefix*), or as an acronym and its expansion that each list
    the other as a surface form (``AI`` ↔ ``Artificial Intelligence``, a *mirror
    surface-form* duplicate). Left as two entries they clutter the gap list and
    double-count the fit slot. Merge each such pair into one entry keyed by the
    *shorter* concept (the cleaner ATS label), unioning surface forms and sources,
    recomputing ``fit_weight`` from the merged sources, and keeping the first
    non-empty evidence. Merging is confined to entries with an identical status so
    a claimable form can never absorb a gap form (or vice versa). Group order
    follows first appearance; downstream consumers count entries, never assume a
    fixed count.
    #555 narrowing (run 2026-08-15): two concepts that BOTH exist as distinct
    ATTESTED vault skills (``attested_skills``, normalized) are never merged —
    the candidate twice explicitly confirmed "SAP PP"/"SAP MM" as skills
    separate from "SAP", and the JD-extraction prompt itself mandates that
    decomposition (job_analysis.py, qualified-requirement disposition), yet
    the post-interview status alignment let this pass collapse all three into
    one generic row. Distinctness-by-attestation is a fact, not a judgement
    (ADR-062 clause 1); candidate testimony outranks the dedup heuristic
    (ADR-059 line). An entry the vault does NOT attest (a JD-phrase
    restatement, a mirror surface-form alias) merges exactly as before —
    E037 F2 stays closed.
    """
    attested = attested_skills or set()
    groups: list[dict[str, Any]] = []
    for entry in ledger:
        toks = _tokens(entry.get("concept", ""))
        concept_norm = _norm(entry.get("concept", ""))
        home = None
        for g in groups:
            if g["status"] != entry.get("status"):
                continue
            if concept_norm in attested and any(
                _norm(m.get("concept", "")) in attested
                and _norm(m.get("concept", "")) != concept_norm
                for m in g["members"]
            ):
                # Both sides are the candidate's own attested, distinct
                # skills — testimony wins, never merge (#555).
                continue
            if _is_token_prefix_dup(toks, g["tokens"]) or any(
                _is_mirror_surface_dup(entry, m) for m in g["members"]
            ):
                home = g
                break
        if home is None:
            groups.append({"status": entry.get("status"), "tokens": toks, "members": [entry]})
        else:
            home["members"].append(entry)
            # Keep the shortest member's tokens as the group's canonical anchor.
            if len(toks) < len(home["tokens"]):
                home["tokens"] = toks

    merged: list[dict[str, Any]] = []
    for g in groups:
        members = g["members"]
        if len(members) == 1:
            merged.append(members[0])
            continue
        # Canonical concept = the member with the fewest tokens (shortest label).
        canonical = min(members, key=lambda m: len(_tokens(m.get("concept", ""))))
        surface_forms: list[str] = []
        seen_forms: set[str] = set()
        sources: set[str] = set()
        # #434 (charter run 15): keep EVERY member's evidence, not the first
        # non-empty one. The merged entry stands for all its members' surface
        # forms, so dropping a member's evidence drops support for a term the
        # entry still claims to cover. Run-15 ground truth: the classifier
        # correctly emitted `SAP` (declared basic), `SAP PP` and `SAP MM` (both
        # intermediate, from Key-User testimony); all three are `partial`, so
        # the merge collapsed them and kept whichever came first — discarding
        # the evidence for the two sub-terms the JD actually asks for. The
        # ADR-061 ceiling was honoured per entry and defeated across entries.
        # Deduped by normalized text (members frequently restate one fact) and
        # ordered by member appearance, so the result is order-stable.
        evidence_parts: list[str] = []
        seen_evidence: set[str] = set()
        for m in members:
            for sf in m.get("surface_forms") or [m.get("concept", "")]:
                if _norm(sf) and _norm(sf) not in seen_forms:
                    seen_forms.add(_norm(sf))
                    surface_forms.append(sf)
            sources |= set(m.get("sources", []))
            ev = (m.get("evidence") or "").strip()
            if ev and _norm(ev) not in seen_evidence:
                seen_evidence.add(_norm(ev))
                evidence_parts.append(ev)
        evidence = join_evidence_parts(evidence_parts)
        # ADR-100 cl. 4 — the merged row keeps a verified-quote path to the
        # vault when any member carried one (the canonical's own first).
        backing = next((m["backing"] for m in [canonical, *members] if m.get("backing")), None)
        # ADR-100 M-2 — a member the classifier bound to a recorded denial keeps
        # the merged row bound (the denial floor below verifies the id; a denial
        # outranks the merge exactly as it outranks a claim).
        denied_by = next(
            (m[DENIED_BY_KEY] for m in [canonical, *members] if m.get(DENIED_BY_KEY)), None
        )
        # ADR-048 amended 2026-08-13 (#526): start from the canonical entry and
        # OVERRIDE. This used to be a fixed key literal, which silently dropped
        # every field outside it — `adjacent_evidence` among them, so a JD naming
        # both "Digitalisierung" and "Digitalisierung der Fertigung" collapsed an
        # adjacent partial into a below-the-bar partial and lost the over-claim
        # protection and the positioning obligation together, unlogged. A
        # whitelist here is a list that grows by construction: the field it drops
        # next is invisible in the diff.
        merged.append(
            {
                **canonical,
                "concept": canonical.get("concept", ""),
                "surface_forms": surface_forms,
                "sources": sorted(sources),
                "fit_weight": _fit_weight(sources),
                "status": g["status"],
                "evidence": evidence if canonical.get("claimable") else "",
                "claimable": canonical.get("claimable", False),
                **({"backing": backing} if backing and canonical.get("claimable") else {}),
                **({DENIED_BY_KEY: denied_by} if denied_by else {}),
            }
        )
    return merged


def _enforce_gap_stance(ledger: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The ledger's own honest-gap verdict outranks claimable aliasing (F4, blind
    PQ 2026-07-02 — trust-critical).

    The LLM classified the JD's compound requirement "Cloud environment
    qualification (AWS, Azure)" as partial on AWS-only evidence but echoed
    "Azure" among its surface forms, while the SAME response classified "Azure"
    itself as a gap. Every claimable-surface-form consumer (ATS audit buckets,
    generator/reviewer prompt blocks) then presented Azure as "supported by your
    profile" — inverting the truthfulness promise for a skill the user had
    explicitly denied. Two deterministic rules, applied after duplicate collapse:

    1. A claimable entry whose CONCEPT the ledger elsewhere classifies "gap" is
       dropped — the honest side wins a direct contradiction (never-claim
       outranks claim, ADR-040/ADR-048).
    2. A claimable entry's surface forms are stripped of any form norm-EQUAL to
       an honest-gap concept (exact match only — never substrings, so "Docker"
       survives a "Docker Swarm" gap). If nothing survives, the entry keeps its
       own concept (builder invariant: surface_forms is never empty).
    """
    gap_concepts = {
        _norm(e.get("concept", "")) for e in ledger if not e.get("claimable")
    }
    gap_concepts.discard("")
    if not gap_concepts:
        return ledger

    result: list[dict[str, Any]] = []
    for entry in ledger:
        if entry.get("claimable"):
            if _norm(entry.get("concept", "")) in gap_concepts:
                logger.warning("_enforce_gap_stance: dropped claimable duplicate of honest-gap "
                    "concept (gap verdict wins)"
                )
                clog.debug(
                    "_enforce_gap_stance: dropped claimable duplicate of honest-gap "
                    "concept %r (gap verdict wins)",
                    entry.get("concept"),
                )
                continue
            forms = [
                f
                for f in (entry.get("surface_forms") or [entry.get("concept", "")])
                if _norm(f) not in gap_concepts
            ]
            if len(forms) != len(entry.get("surface_forms") or []):
                logger.info("_enforce_gap_stance: stripped honest-gap surface forms from "
                    "claimable concept"
                )
                clog.debug(
                    "_enforce_gap_stance: stripped honest-gap surface forms from "
                    "claimable concept %r",
                    entry.get("concept"),
                )
            entry = {**entry, "surface_forms": forms or [entry.get("concept", "")]}
        result.append(entry)
    return result


def _denied_concept_entries(
    denied_concepts: list[dict[str, Any]] | list[str] | None,
) -> list[tuple[str, str]]:
    """Normalise the two accepted ``denied_concepts`` shapes into
    ``(concept, denial_level)`` pairs (ADR-064).

    ``dict`` items are the raw ``DeniedConcept`` shape (``ProfileMetadata.
    denied_concepts``, #231): ``concept`` and ``denial_level`` are read off
    it, with ``denial_level`` defaulting to ``"direct"`` when the key is
    absent (a row persisted before ADR-064, or ``model_dump()``'d without the
    field) or holds anything other than the two known levels. A bare ``str``
    item (every caller/test before ADR-064) is treated as level ``"direct"``
    — back-compat path so existing callers never have to change at once.
    """
    out: list[tuple[str, str]] = []
    for d in denied_concepts or []:
        if isinstance(d, dict):
            concept = d.get("concept", "")
            level = d.get("denial_level")
        else:
            concept = d
            level = None
        if not _norm(concept):
            continue
        if level not in ("direct", "partial"):
            level = "direct"
        out.append((concept, level))
    return out


def _declared_denial_level(
    concept: str,
    forms: list[str],
    entries: list[tuple[str, str]],
) -> str | None:
    """The ``denial_level`` to assert for this ledger entry, or ``None`` when
    NO denied concept declares it (ADR-059 amended 2026-08-08, #486).

    ``None`` is the whole point: it is the answer "this entry is floored by
    containment, and the candidate never named it" — the case in which a
    denial may be *refused* but never *asserted*.

    The entry's concept and every surface form are probed against the persisted
    ``DeniedConcept.concept`` strings through
    :func:`applire.services.profile.reconcile.stance.declared_denial_matches`
    (declared branch only, longest match first). Among the declared matches
    ``"partial"`` wins over ``"direct"`` — the pre-existing
    ``_enforce_denial_stance`` tie-break, kept verbatim: the product rule is
    EXACTLY ONE PROBE PER CONCEPT and it is terminal, so once any matching
    denial was probed to exhaustion the concept is treated as exhausted. That
    rule is about elicitation, not about which term was declared, so
    longest-match-first orders the matches without overriding it.
    """
    if not entries:
        return None
    by_concept: dict[str, str] = {}
    for d_concept, level in entries:
        by_concept.setdefault(_norm(d_concept), level)
    all_denied = [d_concept for d_concept, _level in entries]
    probes = list(dict.fromkeys([concept, *(forms or [])]))
    matched: list[str] = []
    for probe in probes:
        for match in declared_denial_matches(probe, all_denied):
            if match not in matched:
                matched.append(match)
    if not matched:
        return None
    matched_levels = [by_concept.get(_norm(m), "direct") for m in matched]
    return "partial" if "partial" in matched_levels else "direct"


def _declared_denial_record(
    concept: str,
    forms: list[str],
    entries: list[tuple[str, str]],
) -> str | None:
    """The recorded denial's OWN wording that declares this entry — the longest
    declared match over the concept and every surface form, verbatim
    ``DeniedConcept.concept`` — or ``None`` (#821, founder ruling G-1).

    Same matcher as :func:`_declared_denial_level` (``declared_denial_matches``,
    longest first), so the two can never disagree about WHETHER the entry is
    declared; this one answers WHICH record, so every surface can quote the
    candidate's scoped words instead of the requirement's bare concept."""
    if not entries:
        return None
    all_denied = [d_concept for d_concept, _level in entries]
    matched: list[str] = []
    for probe in dict.fromkeys([concept, *(forms or [])]):
        if isinstance(probe, str) and probe.strip():
            matched.extend(declared_denial_matches(probe, all_denied))
    if not matched:
        return None
    return sorted(dict.fromkeys(matched), key=lambda d: len(_norm(d)), reverse=True)[0]


def denial_scope_wording(entry: dict[str, Any] | None) -> str | None:
    """#821 (ruling G-1) — the candidate's own wording of the limit a ``denied``
    row records, when it differs from the row's concept; else ``None``.

    The writers and every surface state THIS scope ("no PSD2 licence"), never
    the bare requirement ("PSD2"). A fact read off the row (ADR-062 cl. 1)."""
    if not isinstance(entry, dict) or entry.get("status") != "denied":
        return None
    wording = entry.get(DENIED_BY_KEY)
    if not isinstance(wording, str) or not wording.strip():
        return None
    if _norm(wording) == _norm(entry.get("concept", "")):
        return None
    return wording.strip()


def _bound_denial(
    entry: dict[str, Any],
    entries: list[tuple[str, str]],
) -> tuple[str, str] | None:
    """The live persisted denial the row is BOUND to by id, as
    ``(record concept, denial_level)`` — or ``None`` (ADR-100 amended
    2026-11-04, M-2).

    The gap classifier sees the candidate's active recorded denials, each keyed
    by its record's ``concept`` (``prompts/gap_analysis.py`` RECORDED DENIALS),
    and cites one in ``denied_by`` for a requirement that denial rules out —
    which requirement a denial rules out is a Judgment, made in any language.
    This function is the Fact half: the cited id must equal (``_norm``) the
    ``concept`` of a denial in ``entries`` — the live list, so a withdrawn
    record (G-5, moved to ``withdrawn_denials``) binds nothing. Never a
    reading of the denial's words: an unknown id is no binding, and the row
    falls back to the string matcher.
    """
    cited = entry.get(DENIED_BY_KEY)
    if not isinstance(cited, str) or not _norm(cited):
        return None
    key = _norm(cited)
    for concept, level in entries:
        if _norm(concept) == key:
            return concept, level
    return None


def _denied_row(
    entry: dict[str, Any], denial_level: str, record: str | None = None
) -> dict[str, Any]:
    """THE one shape a denied ledger row is written in — the assert half of the
    floor (ADR-059 amended 2026-08-08 clause (b), #486).

    Three writers record a denial: the rebuild floor
    (:func:`_enforce_denial_stance`), the in-place upgrade seam
    (:func:`upgrade_ledger_for_concepts`) and #318's persist-seam heal
    (:func:`assert_claimable_backed`). They used to hold three copies of this
    dict literal, and the copies had ALREADY diverged — the heal never wrote
    ``denial_level``, so a rebuild and a heal of the same row produced
    different entries. One function, one shape, and a lockstep test that fails
    the moment a fourth copy appears.

    Never called for a containment-only match: writing :data:`DENIED_EVIDENCE`
    is testimony, and testimony needs a declared term (:func:`_floored_row` is
    that case's write).
    """
    out = {
        **entry,
        # ADR-059 amended 2026-07-27: the floor writes the STATUS, not merely
        # the flag. Forcing "gap" here discarded the reason the concept is
        # unclaimable — downstream could no longer tell a requirement nobody
        # asked about from one the candidate refused.
        "status": "denied",
        "claimable": False,
        "evidence": DENIED_EVIDENCE,
        # ADR-064 — mirror the durable denial's level onto the ledger (the
        # ledger is rebuilt from scratch every run; the DeniedConcept is the
        # durable home).
        "denial_level": denial_level,
    }
    # ADR-048 amended 2026-08-13 (#526): the adjacency pointer lives only on a
    # claimable `partial`. A denial is the candidate's own position on the term
    # itself, so there is no substitute to promote — and the letter's UNADDRESSED
    # block reads the field unconditionally.
    out.pop("adjacent_evidence", None)
    out.pop("backing", None)  # ADR-100 cl. 7: a denial outranks a quote
    # #821 (ruling G-1): the row carries the candidate's own wording of the
    # limit, so surfaces and writers quote the scope, never the bare concept. A
    # row the classifier bound keeps its binding (the same record by id).
    if record and not (isinstance(out.get(DENIED_BY_KEY), str) and out[DENIED_BY_KEY].strip()):
        out[DENIED_BY_KEY] = record
    return out


def _floored_row(entry: dict[str, Any]) -> dict[str, Any]:
    """THE one shape a CONTAINMENT-floored ledger row is written in — the
    never-upgrade half without the assert half (ADR-059 amended 2026-08-08).

    The concept is reached only by containment in a denied compound and nothing
    affirms it independently, so it must not be claimed — and the candidate
    never named it, so nothing may be stated about their testimony. ``gap``
    (ADR-048's "unknown"), not claimable, with :data:`DENIAL_FLOOR_EVIDENCE`
    instead of :data:`DENIED_EVIDENCE`.

    ``denial_level`` is deliberately absent (and stripped if the row carried
    one): the level describes a denial the candidate gave, and this row records
    none. The row stays eligible for the corpus-aware vault re-evaluation,
    which keeps its own containment floor — it can only be upgraded by real
    vault evidence outside the denied compound.
    """
    out = {**entry, "status": "gap", "claimable": False, "evidence": DENIAL_FLOOR_EVIDENCE}
    out.pop("denial_level", None)
    # ADR-048 amended 2026-08-13 (#526) — same reason as `_denied_row`: the row
    # has left the claimable adjacent-partial shape, so the pointer leaves too.
    out.pop("adjacent_evidence", None)
    out.pop("backing", None)  # ADR-100 cl. 7: a denial floor outranks a quote
    return out


def _enforce_denial_stance(
    ledger: list[dict[str, Any]],
    denied_concepts: list[dict[str, Any]] | list[str] | None,
    vault_corpus: str | None = None,
) -> list[dict[str, Any]]:
    """The candidate's PERSISTED denials (#231, ProfileMetadata.denied_concepts)
    are a hard floor the classifier's own adjacency inference can never
    override.

    Blind acceptance run 2026-07-23 (F8): a candidate denied hands-on
    LegalTech/embedding-model/vector-store/reranker work in testimony, the
    denial vanished (never persisted — fixed separately), and the NEXT
    ``analyze_gaps`` run upgraded the denied concept via adjacency ("RAG
    experience typically involves embeddings") from ``{gap, claimable: false}``
    to ``{partial, claimable: true}``. This is the deterministic backstop once
    the denial IS persisted: any ledger entry whose concept OR surface forms
    match a denied concept is forced to ``gap``/``claimable: false`` regardless
    of what the classifier said, its evidence replaced with an honest marker.

    Matching reuses THE SAME instrument ``enforce_stance`` uses for the
    same-turn op guard (``stance.is_denied_concept`` — alias groups,
    word-boundary, unicode-normalized) — one predicate for both the reconcile-
    time guard and this durable ledger floor, never a second matcher that
    could quietly disagree (concept-scoped, NOT topic-radius: denying
    "hands-on embeddings config" does not touch an unrelated "RAG" entry).

    TWO ACTS, TWO WIDTHS (ADR-059 amended 2026-08-08, #486). One predicate was
    serving two acts of opposite polarity:

      * **refusing the claim** (``claimable: False``) keeps ``is_denied_concept``
        whole, containment branch included. A false positive here claims LESS,
        which is ADR-062 clause 5's sanctioned failure direction;
      * **asserting the denial** (``status="denied"`` + :data:`DENIED_EVIDENCE`)
        is *testimony* — the ledger stating the candidate said they lack this,
        rendered verbatim into a letter ("THE CANDIDATE WAS ASKED AND STATED
        THEY DO NOT HAVE THIS"). It narrows to the DECLARED term
        (:func:`_declared_denial_level` → ``stance.declared_denial_matches``),
        never the compound-containment branch. A declared "Tailwind CSS" keeps
        its own row's ``denied``/``DENIED_EVIDENCE``; a "CSS" row reached only
        by containment is floored to a non-claimable ``gap`` with
        :data:`DENIAL_FLOOR_EVIDENCE` (:func:`_floored_row`) — floored, never
        asserted. Fabricated testimony about a term the candidate never named
        is the failure that closes.

    ``vault_corpus`` (#249 run-4, 2026-07-24; narrowed by #480 step 1,
    2026-08-08, and again by #480 §7.5(a), 2026-08-09): the vault's ATTESTED
    ENTITY LABELS
    (:func:`applire.services.profile.reconcile.stance.denial_release_corpus`),
    threaded through to ``is_denied_concept`` so its compound-containment rule
    ("RAG" is a whole word strictly inside the denied "RAG pipeline") can
    independently affirm a BROAD term against real vault evidence instead of
    always fail-closing (the #207 CSS/Tailwind-CSS default, correct when there
    is nothing attested to check). A broad term is downgraded only if it is
    itself denied, or has no independent ATTESTATION outside the denied
    compound — never both classified `direct` and presented as an unsupported
    claim by the ATS panel on the very same document.

    ``denied_concepts`` accepts either the raw ``DeniedConcept`` dicts (which
    carry ``denial_level``, ADR-064) or a plain ``list[str]`` (every caller
    before ADR-064, treated as level ``"direct"``) — see
    :func:`_denied_concept_entries`. Whichever denied concept DECLARES an
    entry, its level is mirrored onto ``denial_level`` on the forced row; when
    more than one denied concept declares the same ledger entry, ``"partial"``
    wins (the stronger signal — elicitation was exhausted on at least one of
    the matching denials).

    Neither an ``unconfirmed`` vault entry (#480 step 1, ADR-061 clause 3 —
    the reconciler's own inference backs nothing) nor editor-typed prose (#480
    §7.5(a) — a sentence typed into a document is not an attested vault entity)
    ever reaches ``vault_corpus``: neither may be the independent affirmation
    that releases a persisted denial.

    THE RELEASE IS JUDGED AT THE ENTRY'S FULL WIDTH (ADR-059 amended
    2026-09-11, SF-GAP.10 / E-4). The denial question above is asked of the
    concept AND of every surface form; the release question inside
    ``is_denied_concept`` is asked of the ONE probe it was handed. So every
    alias could pull an entry into the floor and none could carry it out.
    2026-09-10 delivery run: a denial of ``"direkte Produktion für
    Lebensmittelkunden"`` floored the JD's bare ``Produktion`` — the German
    compound ``produktionsleiter``, an attested ``work_experience[].role``, is
    not the token ``produktion`` at a word boundary — and a met, ``direct``,
    narrative-backed requirement shipped in ``category_c`` while the same
    response still listed it under ``strengths``. Reconcile rule 9's principle
    ("A DENIAL IS ABOUT ITS OWN ITEM AND NOTHING ELSE") is restored by
    :func:`applire.services.profile.reconcile.stance.containment_release_form`,
    applied at all four floor seams. It refuses a DECLARED denial itself, so
    the release can only ever reach the containment-only case.
    """
    entries = _denied_concept_entries(denied_concepts)
    if not entries:
        # M-2: with no live denial, no binding can be live either.
        return [
            {k: v for k, v in e.items() if k != DENIED_BY_KEY} if DENIED_BY_KEY in e else e
            for e in ledger
        ]

    result: list[dict[str, Any]] = []
    for entry in ledger:
        concept = entry.get("concept", "")
        forms = entry.get("surface_forms") or [concept]
        # ADR-100 amended 2026-11-04 (M-2) — the BOUND arm, first. The gap
        # classifier cited a recorded denial by id for this requirement (a
        # Judgment, any language); the id is a live record (a Fact). The row
        # is the candidate's own "no": `denied`, at the record's level —
        # partial wins over any denial the string matcher also declares
        # (ADR-064's tie-break, unchanged). No release: a bound denial is
        # declared by the candidate's own record, and a declared denial is
        # never released (`containment_release_form`).
        bound = _bound_denial(entry, entries)
        if (
            bound is not None
            # the record's words reach this row literally at all (corpus None:
            # the pure string relation, before any release is considered)
            and _entry_is_denied(concept, forms, [bound[0]], None)
            and containment_release_form(concept, forms, [bound[0]], vault_corpus)
            is not None
        ):
            # The release the string matcher carried (SF-GAP.10 / #486): the
            # record's words contain this requirement as a PART, and the vault
            # attests it outside that compound — the record is no "no" on this
            # requirement, whatever the citation says. Same-language only by
            # construction; it keeps the one NO the old arm said there.
            logger.info("_enforce_denial_stance: ignored a binding — the vault "
                "attests it outside the denied compound (SF-GAP.10, ADR-100 M-2)"
            )
            clog.debug(
                "_enforce_denial_stance: ignored binding of %r to %r — the vault "
                "attests it outside the denied compound (SF-GAP.10, ADR-100 M-2)",
                concept,
                bound[0],
            )
            bound = None
        if bound is not None and entry.get("status") not in ("gap", "denied"):
            # The classifier's output contradicts itself: it cites a denial AND
            # grades the requirement claimable (the prompt binds only with
            # "gap"). Which half is wrong is unknowable here, so the fail-safe
            # direction (ADR-062 cl. 5): the claim is refused, the testimony is
            # NOT asserted — the containment floor's shape, `_floored_row`. (A
            # same-language too-broad citation — "CSS" cited to "no Tailwind
            # CSS" while the vault attests CSS — was already released above.)
            logger.warning("_enforce_denial_stance: floored a concept without asserting a denial — "
                "the classifier cited the recorded denial but graded it %r "
                "(ADR-100 M-2)",
                label(entry.get("status")),
            )
            clog.debug(
                "_enforce_denial_stance: floored %r without asserting a denial — "
                "the classifier cited the recorded denial %r but graded it %r "
                "(ADR-100 M-2)",
                concept,
                bound[0],
                entry.get("status"),
            )
            result.append(
                _floored_row({k: v for k, v in entry.items() if k != DENIED_BY_KEY})
            )
            continue
        if bound is not None:
            record_concept, level = bound
            declared = _declared_denial_level(concept, forms, entries)
            if declared == "partial":
                level = "partial"
            logger.info("_enforce_denial_stance: recorded a concept as denied (was %r/claimable=%r) — "
                "the classifier bound it to the recorded denial (ADR-100 M-2)",
                label(entry.get("status")),
                label(entry.get("claimable")),
            )
            clog.debug(
                "_enforce_denial_stance: recorded %r as denied (was %r/claimable=%r) — "
                "the classifier bound it to the recorded denial %r (ADR-100 M-2)",
                concept,
                entry.get("status"),
                entry.get("claimable"),
                record_concept,
            )
            result.append(
                _denied_row({**entry, DENIED_BY_KEY: record_concept}, level)
            )
            continue
        if DENIED_BY_KEY in entry:
            # A cited id that names no live record binds nothing — the row takes
            # the string matcher's path exactly as before M-2.
            if entry.get(DENIED_BY_KEY):
                logger.info("_enforce_denial_stance: dropped a binding — no live, "
                    "unreleased recorded denial has that id (ADR-100 M-2)"
                )
                clog.debug(
                    "_enforce_denial_stance: dropped binding %r on %r — no live, "
                    "unreleased recorded denial has that id (ADR-100 M-2)",
                    entry.get(DENIED_BY_KEY),
                    concept,
                )
            entry = {k: v for k, v in entry.items() if k != DENIED_BY_KEY}
        # #821 (founder ruling G-1, ADR-059 amended 2026-11-07): A DENIAL FLOORS
        # ONLY THE CONCEPT IT NAMES. The compound-containment branch that used
        # to floor here ("ECMO" inside a denied "ECMO certification",
        # "Security" inside "formal security certification") is withdrawn: the
        # row keeps the classifier's grade. Whether a narrower denial rules out
        # a broader requirement is the classifier's `denied_by` Judgment (the
        # bound arm above), never a string relation.
        record = _declared_denial_record(concept, forms, entries)
        if record is None:
            if is_denial_floored(entry):
                # A row the withdrawn containment floor wrote on an earlier run
                # (a carried merge row, a stored ledger): it was never the
                # candidate's "no", so it goes back to an honest unknown, which
                # the vault re-evaluation may lift on real evidence.
                logger.info("_enforce_denial_stance: released the containment floor — "
                    "no recorded denial names it (G-1, #821)"
                )
                clog.debug(
                    "_enforce_denial_stance: released the containment floor on %r — "
                    "no recorded denial names it (G-1, #821)",
                    concept,
                )
                result.append({**entry, "status": "gap", "claimable": False, "evidence": ""})
                continue
            result.append(entry)
            continue
        if entry.get("claimable"):
            logger.warning("_enforce_denial_stance: forced a claimable concept to denied — "
                "the candidate explicitly denied it in testimony (#231, "
                "ADR-040 never-claim-beats-claim outranks adjacency inference)"
            )
            clog.debug(
                "_enforce_denial_stance: forced claimable concept %r to denied — "
                "the candidate explicitly denied it in testimony (#231, "
                "ADR-040 never-claim-beats-claim outranks adjacency inference)",
                concept,
            )
        level = _declared_denial_level(concept, forms, entries) or "direct"
        result.append(_denied_row(entry, level, record))
    return result


#: D-12 (Hazelnut build 5): the evidence an aim-only row carries.
AIM_ONLY_EVIDENCE = (
    "Not claimable as held: only a goal the candidate said is not reached yet backs it "
    "— state it only as that aim."
)


def is_aim_only(entry: dict[str, Any] | None) -> bool:
    """A row :func:`enforce_aim_only_stance` demoted (D-12)."""
    return isinstance(entry, dict) and entry.get("aim_only") is True


#: Sorbet WP-Q7 (RULINGS Q7-1 / MD-Q15, ADR-048 amended 2026-11-16): the row key
#: :func:`stamp_posting_word_only` writes. Absent = no marker.
POSTING_WORD_ONLY_KEY = "posting_word_only"


from applire.services.posting_terms import (  # noqa: E402 — Sorbet WP-Q10 readers
    is_posting_term_open,
    stamped_unheld_forms,
)


def is_posting_word_partial(entry: dict[str, Any] | None) -> bool:
    """A claimable BELOW-THE-BAR ``partial`` whose words are the posting's only:
    no form of the row (concept or surface form) occurs anywhere in the person's
    own vault text (stamped by :func:`stamp_posting_word_only`).

    The classifier graded the requirement only partly met and gave no adjacent
    capability, so the row's label is the posting's word for something the person
    holds only part of ("Wertschätzende Führung", "Führung und Entwicklung",
    "Exactly-once processing" — delivery 2a). Printed as the person's own, it is a
    claim they never made. Readers that act on it: the writers' ledger block (the
    word is never written; the evidence is, in the profile's own words), the
    coverage demand (never demanded literally — :func:`_coverage_split`,
    :func:`underclaim_candidate_entries`), and the Oracle (its quote backs no chip;
    a sentence naming the word is not grounded). The predicate is a fact (ADR-062
    cl. 1): whole-token presence, ``ats_audit.surface_present_whole_token``, the
    predicate the Oracle's posting-term check uses (MD-Q17 F1)."""
    return isinstance(entry, dict) and entry.get(POSTING_WORD_ONLY_KEY) is True


def posting_word_partial_rows(
    ledger: list[dict[str, Any]] | None,
    profile_json: dict[str, Any] | None,
    *,
    with_denial_wording: bool = False,
) -> list[dict[str, Any]]:
    """The rows of *ledger* that are posting-word-only partials against
    *profile_json* — computed, never read from a stamp (the Oracle's reader: it
    holds the profile and must not trust a persisted row). ``[]`` without a
    profile (no vault text → nothing is known to be absent, fail open).

    Presence is WHOLE-TOKEN (``ats_audit.surface_present_whole_token``, the
    predicate the Oracle's posting-term check and its skill grounding use) —
    MD-Q17 F1: "Führung" inside "Betriebsführung" is not the person's word, and
    the two ends of one fact may not disagree on it.

    ``with_denial_wording`` (MD-Q17 F2): the Oracle's reader passes True and
    reads the person's denial statements as their own wording (Daniel's "That is
    the infrastructure as code I did there", filed under a denial of cluster
    provisioning). The stamp passes False: a word that occurs only inside a
    denial is not held. Real ledgers reach this — delivery 2a run 2 cross,
    "Assertive leadership" over the denial "I have no concrete assertive-
    leadership example …", and Katrin's "Projektcontrolling" over "keine eigenen
    Projektcontrolling-Projekte geleitet" (6 ledgers) — and an unstamped row is
    demanded by the coverage scan and written as the person's."""
    if not ledger or not isinstance(profile_json, dict):
        return []
    from applire.services.ats_audit import surface_present_whole_token as surface_present

    corpus = (
        _posting_word_corpus(profile_json)
        if with_denial_wording
        else profile_literal_corpus(profile_json)
    )
    if not corpus:
        return []
    out: list[dict[str, Any]] = []
    for e in ledger:
        if (
            not isinstance(e, dict) or e.get("claimable") is not True
            or e.get("status") != "partial"
            or is_positioning_only(e) or is_scope_entry(e) or is_aim_only(e)
        ):
            continue
        forms = [f for f in [e.get("concept"), *(e.get("surface_forms") or [])]
                 if isinstance(f, str) and f.strip()]
        if forms and not any(surface_present(f, corpus) for f in _with_acronym_equivalents(forms)):
            out.append(e)
    return out


def _with_acronym_equivalents(forms: list[str]) -> list[str]:
    """*forms* plus their spellings from the Oracle's closed acronym table
    (``oracle.matchers.acronyms``, U-13): "Continuous integration and delivery"
    is the person's own word when the vault says "CI/CD" — the Oracle grounds the
    chip on that table, so the posting-word fact must read the same name. Without
    it a ledger row that happened to list no bare "CI/CD" sibling was stamped and
    its chip went grounded → unverifiable (WP-Q7 final gate,
    ``test_u13_acronym_expansion_is_one_skill``). More forms can only remove a
    stamp, never add one."""
    from applire.services.oracle.matchers.acronyms import acronym_equivalents

    out = list(forms)
    for f in forms:
        out.extend(acronym_equivalents(f))
    return out


def _posting_word_corpus(profile_json: dict[str, Any]) -> str:
    """The text the posting-word predicate searches: the coverage corpus
    (:func:`profile_literal_corpus`) plus the person's own denial statements.

    The coverage corpus strips a denial's statement so a denied word never counts
    as grounding. This predicate asks a different question — has the person ever
    used the word? — and a denial statement is their own sentence: "Helm charts
    for all 12 services in Git, rolled out by ArgoCD GitOps … That is the
    infrastructure as code I did there; I did not write the cluster provisioning
    itself" (delivery 2a, Daniel, filed under the denial "cluster provisioning").
    Without it the row "Infrastructure as code" was stamped and three bullets
    that use the person's own phrase went grounded → unverifiable (WP-Q7 re-audit,
    the one false red of 33 changed verdicts). Adding text can only remove a
    stamp, never add one. Read by the Oracle only (``with_denial_wording``);
    the stamp reads the coverage corpus alone (MD-Q17 F2)."""
    from applire.services.ats_audit import _norm as ats_norm

    base = profile_literal_corpus(profile_json)
    meta = profile_json.get("metadata")
    denials = meta.get("denied_concepts") if isinstance(meta, dict) else None
    said = [
        d.get("statement") for d in denials or []
        if isinstance(d, dict) and isinstance(d.get("statement"), str)
    ]
    return f"{base} {ats_norm(' '.join(said))}".strip() if said else base


def stamp_posting_word_only(
    ledger: list[dict[str, Any]], profile_json: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Stamp ``posting_word_only: True`` on every posting-word-only partial
    (:func:`posting_word_partial_rows`) and drop a stale stamp from every other
    row. Run at the ledger's build and at its read seam
    (:func:`refresh_ledger_against_vault`), so the writers, the coverage demand
    and the Oracle read the stamp against today's vault. ``profile_json`` None →
    the ledger unchanged. Pure."""
    if not ledger or not isinstance(profile_json, dict):
        return list(ledger or [])
    hits = {id(e) for e in posting_word_partial_rows(ledger, profile_json)}
    out: list[dict[str, Any]] = []
    for e in ledger:
        if not isinstance(e, dict):
            out.append(e)
        elif id(e) in hits:
            out.append(e if e.get(POSTING_WORD_ONLY_KEY) is True else {**e, POSTING_WORD_ONLY_KEY: True})
        elif POSTING_WORD_ONLY_KEY in e:
            out.append({k: v for k, v in e.items() if k != POSTING_WORD_ONLY_KEY})
        else:
            out.append(e)
    return out


TITLE_UNHELD_EVIDENCE = (
    "Not claimable: a position title the candidate's profile does not hold — "
    "never write it as the candidate's title or role."
)


def enforce_title_stance(
    ledger: list[dict[str, Any]], profile_json: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Sorbet WP-Q1 (c): a CLAIMABLE row whose concept IS a position title
    ("Bereichsleiter", "Head of Department") the vault's own text never holds is
    not claimable — a title is the person's word or it is not theirs
    (``position_terms.unheld_title_term``, the T-1 vocabulary; ADR-062 cl. 1).
    It becomes ``gap``/unclaimable with ``title_unheld: True``, so the writer's
    block lists it under DO NOT CLAIM and the reviewer's VERIFIED COVERAGE never
    demands it. A duty phrase that only contains a title is untouched. Pure."""
    if not ledger or not profile_json:
        return list(ledger or [])
    from applire.services.profile.reconcile.position_terms import unheld_title_term

    out: list[dict[str, Any]] = []
    for entry in ledger:
        if (
            not isinstance(entry, dict) or not entry.get("claimable") or is_scope_entry(entry)
            or not unheld_title_term(str(entry.get("concept") or ""), profile_json)
        ):
            out.append(entry)
            continue
        row = {k: v for k, v in entry.items()
               if k not in ("jd_phrase", "adjacent_evidence", "backing")}
        row.update(status="gap", claimable=False, evidence=TITLE_UNHELD_EVIDENCE,
                   title_unheld=True)
        logger.info("enforce_title_stance: a title the vault does not hold — unclaimable")
        clog.debug("enforce_title_stance: %r is a title the vault does not hold — unclaimable",
                    entry.get("concept"))
        out.append(row)
    return out


def enforce_aim_only_stance(
    ledger: list[dict[str, Any]], profile_json: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """D-12 (main, Hazelnut build 5): a CLAIMABLE row whose every backing is the
    candidate's own "not reached yet" answer — a ``not_yet_reached`` line or a skill
    only such a line backs (:func:`prompt_view.aim_only_skill_names`) — is not
    claimable as held. It becomes ``gap``/unclaimable with ``aim_only: True``; the
    writer block lists it under AIMS ONLY. A row one more narrative line or another
    claimable skill backs stays as it is. Token presence (ADR-062 cl. 1). Pure."""
    if not ledger or not profile_json:
        return list(ledger or [])
    from applire.services.ats_audit import skill_tokens
    from applire.services.profile.reconcile.stance import claimable_skill_names
    from applire.services.prompt_view import aim_and_other_lines, aim_only_skill_names

    nyr, other = aim_and_other_lines(profile_json)
    if not nyr:
        return list(ledger)
    aim_skills = aim_only_skill_names(profile_json)
    nyr_t = [skill_tokens(x) for x in nyr] + [skill_tokens(x) for x in aim_skills]
    other_t = [skill_tokens(x) for x in other] + [
        skill_tokens(x) for x in claimable_skill_names(profile_json) if x not in aim_skills
    ]
    out: list[dict[str, Any]] = []
    for entry in ledger:
        if not isinstance(entry, dict) or not entry.get("claimable") or is_scope_entry(entry):
            out.append(entry)
            continue
        forms = [t for t in (skill_tokens(f) for f in [entry.get("concept") or "", *(entry.get("surface_forms") or [])]) if t]
        backs_aim = any(f <= t for f in forms for t in nyr_t)
        backs_other = any(f <= t for f in forms for t in other_t)
        if backs_aim and not backs_other:
            row = {k: v for k, v in entry.items() if k not in ("jd_phrase", "adjacent_evidence")}
            row.update(status="gap", claimable=False, evidence=AIM_ONLY_EVIDENCE, aim_only=True)
            logger.info("enforce_aim_only_stance: backed only by a not-yet-reached aim — unclaimable")
            clog.debug("enforce_aim_only_stance: %r backed only by a not-yet-reached aim — unclaimable", entry.get("concept"))
            out.append(row)
        else:
            out.append(entry)
    return out


def split_ledger_for_prompt(
    keyword_ledger: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Split a Keyword Ledger into the two lists a generator prompt needs (ADR-048 §8).

    Returns ``(claimable, forbidden)`` where:
      * ``claimable`` — entries the candidate truthfully supports (``claimable`` True,
        i.e. status direct/partial). Each carries ``concept``, ``surface_forms`` and the
        profile ``evidence`` so the generator surfaces the term ONLY where supported.
      * ``forbidden`` — the honest-gap concepts (``claimable`` False). These are NOT in
        the profile and must NEVER be claimed — surfaced to the prompt as a do-not-claim
        list only.

    Pure; tolerant of ``None``/empty (legacy pre-E037 gap rows have no ledger).

    ADR-069: scope entries (:func:`is_scope_entry`) appear in NEITHER list.
    Their synthesised concept embeds the JD's own figure — rendering one as
    claimable instructs the writer to surface that number as the candidate's
    fact (the run-#7 pathology, found live by the 2026-08-01 adversarial pass:
    ``render_ledger_prompt_block``'s ``or [concept]`` fallback re-created it),
    and rendering one as forbidden burns the do-not-claim list on a label no
    writer would produce. Scope material reaches documents only through the
    testimony the interview probe elicits, never through this block.
    """
    claimable: list[dict[str, Any]] = []
    forbidden: list[str] = []
    for entry in keyword_ledger or []:
        if is_scope_entry(entry) or is_aim_only(entry):
            continue  # D-12: an aim-only row is neither — the AIMS ONLY line names it
        if entry.get("claimable"):
            claimable.append(entry)
        else:
            concept = entry.get("concept")
            if concept:
                forbidden.append(concept)
    return claimable, forbidden


def is_positioning_only(entry: dict[str, Any] | None) -> bool:
    """True for a claimable entry the candidate does NOT actually hold (ADR-048
    amended 2026-07-27): an ADJACENT ``partial`` whose ``adjacent_evidence``
    names the capability that stands in for the JD's term.

    THE single definition of that exemption. Three instruments have to agree on
    it or they pull the document apart: the coverage reviewer must not demand
    the term (that is a demand to over-claim), the ATS panel must not grade its
    absence as a surfacing miss, and the page budget must protect the
    SUBSTITUTE rather than the term. Charter run #7 is what happens when only
    the first of the three knows (#122's "the loop that grades is the loop that
    heals", stated the other way round).

    **The status guard is load-bearing (ADR-048 amended 2026-08-13, #526).** This
    used to be a bare ``bool(entry.get("adjacent_evidence"))``, so ANY row that
    kept the pointer read as positioning-only — including rows that had left the
    claimable-partial shape and had no business claiming the exemption. That is
    not cosmetic: the exemption switches off the ADR-061 vault-evidence floor
    (:func:`_claimable_backing_violation` clause 3), the coverage demand, the
    outcome critic's presence facts and the load-bearing veto, all at once. Two
    live paths produced such rows — :func:`downgrade_ledger_for_concepts` (the
    candidate DECLINING a keyword liability) and the denial/heal writes — and a
    third silently deleted the pointer instead (:func:`_collapse_prefix_duplicates`).
    All three are fixed at the writer; this is the reader half, so a stale
    pointer arriving from anywhere is inert rather than load-bearing.
    """
    e = entry or {}
    if not e.get("claimable") or e.get("status") != "partial":
        return False
    return bool(e.get("adjacent_evidence"))


def is_unasked_requirement(entry: dict[str, Any] | None) -> bool:
    """True for a JD hard requirement Applire holds NOTHING on and never asked
    about — ADR-074's *Restfall*, and THE single definition of it.

    All of: not ``claimable`` · ``"required" in sources`` · no
    ``adjacent_evidence`` · no ``evidence`` · ``status != "denied"`` · not a
    scope entry.

    Such a row has no truthful expression in a cover letter, and that is why it
    is named rather than handled: asserting the term is ungrounded (it is on the
    clause-6 DO-NOT-CLAIM list), staying silent breaks the UNADDRESSED HARD
    REQUIREMENTS block's own instruction, and denying it is an INVENTED LIMIT —
    ``gap`` means *nobody asked*, not *the candidate said no*, so no stated limit
    grounds the denial. Gate charter run 1 spent 37 of 68 blocking issues and ten
    reviewer rounds on two rows of exactly this shape.

    Every conjunct is load-bearing:

    * ``evidence == ""`` is what separates this from the ADR-059/#486
      **containment-floored** gap, which carries :data:`DENIAL_FLOOR_EVIDENCE`
      and therefore *does* have a related stated limit to build on. Since G-1
      (#821, ADR-059 am. 2026-11-07) no seam writes that floor any more (older
      rows are released to a plain gap), so a row related to a recorded no by
      containment alone now reads as unasked HERE; the candidate-facing notice
      (``GapAnalysisResponse.unasked_requirements``) additionally drops every row
      an asked gap cluster speaks for (790:78).
    * ``status != "denied"`` is implied today — :func:`_denied_row` always writes
      :data:`DENIED_EVIDENCE` — and is kept as an explicit fail-safe. A control's
      correctness must not depend on the spelling of a sentinel, and the failure
      it prevents is reclassifying the candidate's own testimony as "we never
      asked you".
    * :func:`is_scope_entry` is excluded because a scope row's concept is a
      synthesised label carrying the JD's own figure; ADR-070 records that a
      persistent scope gap is positioned nowhere, deliberately.

    The predicate presumes the adjacency-pointer lifecycle invariant (ADR-048
    amended 2026-08-13). Without it, :func:`downgrade_ledger_for_concepts` leaves
    a stale ``adjacent_evidence`` on a concept the candidate has just DECLINED,
    and this predicate would then exclude that row from the Restfall — letting
    the letter promote the declined capability.

    Pure; ``None``/malformed tolerant.
    """
    e = entry if isinstance(entry, dict) else None
    if not e:
        return False
    if e.get("claimable"):
        return False
    if "required" not in (e.get("sources") or []):
        return False
    if e.get("status") == "denied":
        return False
    if (e.get("adjacent_evidence") or "").strip():
        return False
    if (e.get("evidence") or "").strip():
        return False
    return not is_scope_entry(e)


def unasked_hard_requirements(
    keyword_ledger: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Every :func:`is_unasked_requirement` row, in ledger order (ADR-074).

    Two consumers, one definition: the letter excludes these from generation
    (:func:`applire.services.cross_document.find_unaddressed_hard_requirements`),
    and ``GapAnalysisResponse`` derives the user-facing notice from the same rows
    — per application, on the response the gaps page and the ``analyze_gaps`` MCP
    tool already return, so the notice cannot drift from the ledger it summarises
    and needs no new endpoint or tool (the #260 ``keyword_liabilities`` pattern).
    """
    return [e for e in (keyword_ledger or []) if is_unasked_requirement(e)]


def is_scope_entry(entry: dict[str, Any] | None) -> bool:
    """True for a quantified-scope ledger entry (ADR-069 — a ``bar`` facet).

    THE single definition of the scope exemption, parallel to
    :func:`is_positioning_only`. A scope entry's concept is a synthesised
    label ("Führungsspanne ~120 MA") carrying the JD's own number — a thing
    to ASK about, never a string a writer must force into the document.
    Every coverage instrument excludes it: an empty ``surface_forms`` list
    is NOT sufficient, because every consumer falls back to the bare concept
    (``entry.get("surface_forms") or [concept]``), and
    :func:`verified_missing_claimable` would otherwise drive the ADR-021
    retry loop to insert the JD's own figure (the run-#7 pathology). Its
    status also never moves via literal corpus presence — see
    :func:`reevaluate_gap_ledger_against_vault` and
    :func:`upgrade_ledger_for_concepts`.
    """
    return bool((entry or {}).get("bar"))


def underclaim_candidate_entries(
    keyword_ledger: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """The ledger entries the ADR-076 clause-5 under-claim signal is allowed to demand.

    Filtered exactly as ``_coverage_split`` filters the coverage universe, so the
    demand can never name something the coverage gate has already ruled out: honest
    gaps (they must stay absent), an ADJACENT ``partial`` (ADR-048 amended
    2026-07-27 — the candidate does not hold the JD's term, so demanding it
    literally is a demand to over-claim), and an ADR-069 scope entry (its concept
    embeds the JD's own figure).

    **Why it lives here (#666, 2026-09-08).** The universe moved out of
    ``cv_gap_hints`` when the ADR-072 clause-4 cap exemption became a second reader of
    the same question — "may this concept be demanded at all?". A cap that decides
    which demands it honours must not be able to disagree with the mechanism that
    raises them: a limit reconciled with its producer by construction rather than by a
    comment (ADR-066, one implementation per capability). ``cv_gap_hints`` re-exports
    it under its original private name so that module's callers and tests are
    unchanged.
    """
    return [
        e
        for e in (keyword_ledger or [])
        if e.get("claimable")
        and not is_positioning_only(e)
        and not is_scope_entry(e)
        and not is_posting_word_partial(e)  # Sorbet WP-Q7, as _coverage_split
        and not is_posting_term_open(e)  # Sorbet WP-Q10, as _coverage_split
        and (e.get("concept") or "").strip()
    ]


#: How the model's LIST of adjacent capability names is joined into the one string the
#: ledger carries (``KeywordLedgerEntry.adjacent_evidence: str``).
_ADJACENT_JOIN = ", "


def adjacent_evidence_text(raw: Any) -> str:
    """The classifier's ``adjacent_evidence`` as ONE display string.

    The prompt asks for "the profile's own name(s)", and the model sometimes answers
    with a JSON list. ``str()`` of that list put its Python repr
    (``"['Jahresabschluss (HGB)']"``) into the writer prompt and into
    :func:`retention_forms`, where it matches no bullet (Hazelnut build 4 / WP-G:
    7 of 233 adjacent rows over the build-3/4 matrices). A list is joined, a string is
    stripped, anything else is empty.
    """
    if isinstance(raw, (list, tuple)):
        parts = [str(x).strip() for x in raw if isinstance(x, str) and x.strip()]
        return _ADJACENT_JOIN.join(dict.fromkeys(parts))
    if isinstance(raw, str):
        return raw.strip()
    return ""


def retention_forms(entry: dict[str, Any]) -> list[str]:
    """The surface forms that mark a CV bullet as carrying this entry's evidence.

    ``surface_forms ∪ {concept}`` for a normal entry. For a positioning-only
    entry the JD's own term is REPLACED by ``adjacent_evidence``: the candidate
    has no bullet containing "TOGAF", so retaining that form protects nothing,
    while the arc42 bullet it is meant to promote would otherwise score as a
    no-hit. (Corrected 2026-08-01, ADR-070 recon: since #377/ADR-067 clause 4,
    ``condense_to_budget``'s per-bullet CUT order is ``bullet_carries_figure``,
    not these forms — this function feeds the role-level relevance/tier signal
    via ``cv_budget._flatten_claimable_forms``/``_hit_count`` only.)

    Never widens what may be CLAIMED — this feeds bullet RETENTION only. The
    adjacent term deliberately stays out of ``surface_forms`` so it can never
    make the JD's term read as present (:func:`claimable_surface_forms`).
    """
    if is_positioning_only(entry):
        adjacent = str(entry["adjacent_evidence"])
        # A joined list (adjacent_evidence_text) is several names: each one alone
        # marks a bullet — the joined string as a whole is in no bullet.
        parts = [p.strip() for p in adjacent.split(_ADJACENT_JOIN) if p.strip()]
        return list(dict.fromkeys([adjacent, *parts]))
    forms = [f for f in (entry.get("surface_forms") or []) if isinstance(f, str)]
    concept = entry.get("concept")
    if concept:
        forms.append(str(concept))
    return forms


#: Founder ruling V-1 = B (Hazelnut build 2, 787:L11), narrowed by V-1b — the
#: marker a claimable ledger row carries in the writers' KEYWORD LEDGER block
#: when its only vault backing is a bare list entry (row field
#: ``listed_only: true``, stamped by the vault re-check that lifted it on a
#: skill / certification / degree / language name). Writers key their "name it,
#: never narrate it" rule on this exact string.
LISTED_ONLY_MARKER = "[listed only — no role bullet or story states it]"


def _in_place_of_line(entry: dict[str, Any], audience: str) -> str:
    """Ruling Q10-8 (Sorbet WP-Q10): the term the candidate ticked for THIS posting
    stands in for the skill its card showed as their words — the writer lists the
    term, the reviewer never asks for the skill back (the compose settles it either
    way). "" for a row without the stamp."""
    from applire.services.posting_terms import twin_pairs

    pairs = twin_pairs([entry])
    if not pairs:
        return ""
    said = "; ".join(f'"{p["term"]}" in place of their skill "{p["skill"]}"' for p in pairs)
    if audience == "reviewer":
        return (
            f" [the candidate confirmed {said} for this posting: a skills list without "
            f"the skill is correct — never ask to add it]"
        )
    return (
        f" — the candidate confirmed {said} for this posting: the skills list names the "
        f"term, never that skill"
    )


def render_ledger_prompt_block(
    keyword_ledger: list[dict[str, Any]] | None, *, audience: str = "cv"
) -> str:
    """Render the Keyword Ledger as a prompt fragment shared by the CV and cover-letter
    generators (ADR-048 §8 / US200/US201).

    States the grounding-outranks-coverage precedence, lists each CLAIMABLE concept with
    its literal surface forms + the profile evidence that supports it, and lists the
    honest-gap concepts under an explicit DO NOT CLAIM heading. Returns "" when the ledger
    is empty so legacy callers and pre-E037 rows add nothing.

    ``audience`` ("cv" | "letter") selects the EXPLICITLY DENIED header's variant
    (Hazelnut build 6 fix round, adversarial MD6-3): the letter's names the G-1
    KEY-REQUIREMENT GAPS block, which exists only in the letter prompt; the CV's is
    the pre-build-6 text, byte for byte (RULING MD6-3: the CV is unchanged).
    """
    claimable, forbidden = split_ledger_for_prompt(keyword_ledger)
    aims = [e.get("concept", "") for e in keyword_ledger or [] if is_aim_only(e) and e.get("concept")]
    if not claimable and not forbidden and not aims:
        return ""

    # ADR-084 embedding point 15 (Form B). Every `concept`, `surface_forms`
    # entry and `evidence` string below is the posting's derivative arriving at
    # the writer AS THE CANDIDATE'S OWN GROUND TRUTH — the amplification
    # `SF-GAP.4` describes and `SF-UNTRUSTED.2` scores. Form B, not a fence:
    # this block's own sentences are OUR instructions, and its surface forms are
    # strings the writer must reproduce VERBATIM into the delivered document, so
    # a per-item delimiter would ship the delimiter inside the candidate's CV.
    from applire.services.untrusted_text import items_note

    lines: list[str] = [
        "KEYWORD LEDGER (ADR-048) — grounding strictly OUTRANKS coverage:",
        items_note("concept terms, surface forms and evidence quotes"),
        "Surface a claimable keyword ONLY where the listed profile evidence supports it; "
        "if surfacing it would need any stretch, drop it. These are estimates of an "
        "unknowable target, so do NOT over-stuff. NEVER claim a do-not-claim term.",
        "",
        "CLAIMABLE (supported by the profile — surface these, using the evidence as your basis):",
    ]
    if claimable:
        for entry in claimable:
            forms = ", ".join(entry.get("surface_forms") or [entry.get("concept", "")])
            evidence = entry.get("evidence", "") or "(no extra evidence given)"
            concept = entry.get("concept", "")
            adjacent = entry.get("adjacent_evidence")
            if adjacent:
                # ADR-048 am. 2026-07-27: the candidate does NOT have this one.
                # Naming the substitute is the only actionable instruction here;
                # without it the writer is simply told to "surface TOGAF".
                lines.append(
                    f"  - {concept} [forms: {forms}] — the candidate does NOT have "
                    f"{concept} itself; the profile's adjacent capability is "
                    f"{adjacent}. Give {adjacent} prominence in its own right and "
                    f"NEVER present {concept} as something the candidate has. "
                    # #391 (adversarial pass 2026-08-28, M1): the prominence
                    # instruction must not re-open rule 7 — an adjacent
                    # capability that is itself a requirement phrase takes
                    # the summary or a bullet, never a skills-list position.
                    f"If {adjacent} is itself a requirement phrase (a duration, an "
                    f"industry or sector name, a degree requirement), it belongs in "
                    f"the summary or in the bullet that states it, never in the "
                    f"skills list. "
                    f"evidence: {evidence}"
                )
            elif is_posting_word_partial(entry):
                # Sorbet WP-Q7 (MD-Q15): the posting's word for a requirement the
                # person meets only in part, and a word their profile never uses.
                # Before this the row read exactly like a `direct` one ("surface
                # these", forms = the posting's label), and the writer printed the
                # label as the person's ("übernahm Führung und Entwicklung der
                # Mitarbeitenden", "Exactly-once processing" — delivery 2a). The
                # evidence shown is the verified profile quote when the row has one.
                # MD-Q17 F4: "the profile never uses it" is a same-language fact.
                # Across languages the person's own word ("über drei Schichtleiter")
                # may be exactly what the posting's word translates ("shift
                # managers", 2a re-run cross and the WP-Q7 fresh cross run, where
                # both documents dropped the three shift leaders the DE ones kept).
                # The translation exception is the model's judgement; the coverage
                # demand stays off either way (no literal demand of the label).
                backing = entry.get("backing")
                quote = backing.get("quote") if isinstance(backing, dict) else None
                shown = (f'the profile\'s own words: "{quote}"' if isinstance(quote, str)
                         and quote.strip() else f"evidence: {evidence}")
                lines.append(
                    f"  - {concept} [PARTLY MET — the posting's word, not the profile's] — "
                    f"write what the profile shows in the profile's own words, under the "
                    f"position that owns it; never write {forms} as the candidate's skill, "
                    f"quality or responsibility, unless it is the faithful translation of "
                    f"words the profile itself uses. {shown}"
                )
            elif is_posting_term_open(entry):
                # Sorbet WP-Q10 (ruling Q7-2, ADR-048 am. 2026-11-17): met, but the
                # posting's word is one the person never used and has not ticked.
                # Rendered as "[forms: <label>] — evidence" it read as an
                # invitation to print the label (delivery 2b, writer rec 390: five
                # posting-label chips, 5 of Daniel's 24 skill slots).
                unheld = stamped_unheld_forms(entry)
                held = [f for f in entry.get("surface_forms") or []
                        if isinstance(f, str) and f.strip() and f not in unheld]
                backing = entry.get("backing")
                quote = backing.get("quote") if isinstance(backing, dict) else None
                own = [*held, *([quote] if isinstance(quote, str) and quote.strip() else [])]
                shown = ("; ".join(f'"{w}"' for w in own) if own else f"evidence: {evidence}")
                lines.append(
                    f"  - {concept} [MET IN THE PROFILE'S WORDS — the posting's word, not the "
                    f"candidate's: they have not confirmed it as theirs] — write the work in "
                    f"the profile's own words, under the position that owns it; never write "
                    f"{', '.join(unheld)} as a skills-list entry or as a skill the candidate "
                    f"names. The profile's own words: {shown}"
                )
            else:
                # #415 (ruling W-4): the posting's OWN sentence, verbatim, so the writer
                # knows WHICH evidence answers this requirement. A coarse concept
                # ("HGB") satisfies every coverage instrument while the specific
                # evidence the posting actually asked about (year-end close, auditor
                # liaison) is never selected — the concept's granularity fails, not the
                # writer's honesty.
                phrase = entry.get("jd_phrase")
                qualifier = f' — the posting asks for it as: "{phrase}"' if phrase else ""
                # Founder ruling V-1 = B (787:L11), narrowed by V-1b: a claimable
                # row whose only backing is a list entry is marked, so the
                # writers can tell a NAMED skill from a NARRATED one. The marker
                # is a fact; what a writer may do with it is the writer prompts'
                # rule (D1). Absent key = no marker.
                # V-1b: only a row the vault re-check lifted on a bare list
                # label carries the marker (`listed_only`, stamped there) — not
                # every row #260's literal `narrative_backed` misses: that
                # predicate is literal by design and misses testimony stated in
                # another language or a coordinated form ("SAP PP und MM").
                listed = f" {LISTED_ONLY_MARKER}" if entry.get("listed_only") is True else ""
                lines.append(
                    f"  - {concept} [forms: {forms}]{listed}{qualifier} — evidence: {evidence}"
                    f"{_in_place_of_line(entry, 'writer')}"
                )
    else:
        lines.append("  (none)")

    # A denial and an unknown are both unclaimable, but they are not the same
    # thing and the document cannot treat them the same way (ADR-059 amended
    # 2026-07-27). An unknown is simply absent. A denial is a position the
    # CANDIDATE took, in their own words — which is exactly what makes it
    # positionable rather than merely forbidden.
    denied_rows = [
        e for e in (keyword_ledger or []) if e.get("status") == "denied" and e.get("concept")
    ]
    denied = [e.get("concept", "") for e in denied_rows]
    denied_norms = {_norm(c) for c in denied}
    # ADR-100 cl. 6 — each list says what the system actually knows: the
    # analysis found no evidence, or the evidence it named could not be verified
    # against the profile. Never "NOT in the profile" — no check here can know that.
    unverified_norms = {
        _norm(e.get("concept", ""))
        for e in (keyword_ledger or [])
        if e.get("unbacked") == UNBACKED_NO_VERIFIABLE_QUOTE
    }
    unknown = [c for c in forbidden if _norm(c) not in denied_norms]
    unverified = [c for c in unknown if _norm(c) in unverified_norms]
    unknown = [c for c in unknown if _norm(c) not in unverified_norms]

    lines += [
        "",
        "DO NOT CLAIM (the analysis found no evidence for these in the profile; never present "
        "these as something the candidate has, has done, or knows):",
    ]
    if unknown:
        for concept in unknown:
            lines.append(f"  - {concept}")
    else:
        lines.append("  (none)")
    if unverified:
        lines += [
            "",
            "DO NOT CLAIM (no verifiable profile quote backs these — the analysis named "
            "evidence, but no span of the profile could be checked; never present these as "
            "something the candidate has, has done, or knows):",
        ]
        for concept in unverified:
            lines.append(f"  - {concept}")

    if denied:
        lines += [
            "",
            "EXPLICITLY DENIED BY THE CANDIDATE (they were asked and stated they do NOT "
            "have these). Never claim them, and never soften or walk back the denial. "
            "Unlike the list above these are the candidate's OWN stated position, so a "
            + (
                "cover letter MAY name one honestly — ONLY where its KEY-REQUIREMENT GAPS "
                "block names it, in that block's one-sentence form (RULING G-1); "
                "otherwise the letter, like a CV, simply omits them:"
                if audience == "letter" else
                "cover letter MAY name one honestly — ONLY where a REQUIRED: STATED LIMITS "
                "block lists it, with what they do bring in the same sentence (RULING L-1); "
                "otherwise the letter, like a CV, simply omits them:"
            ),
        ]
        for row in denied_rows:
            concept = row.get("concept", "")
            scope = denial_scope_wording(row) if audience == "letter" else None
            if scope:
                # #821 (founder ruling G-1): the writer states the candidate's
                # OWN scope, never the bare requirement. The CV variant is
                # byte-unchanged (RULING MD6-3): a CV never names a limit.
                lines.append(
                    f'  - {concept} — the candidate\'s own words for this limit: "{scope}"; '
                    f"name only that scope, never the bare {concept}"
                )
            else:
                lines.append(f"  - {concept}")

    lines += _aims_only_lines(aims)
    return "\n".join(lines)


def _aims_only_lines(aims: list[str]) -> list[str]:
    """D-12: the AIMS ONLY section — both ledger blocks render it the same way."""
    if not aims:
        return []
    return [
        "",
        "AIMS ONLY (the candidate said these are not reached yet): name one only as the aim "
        "or mandate the profile's not_yet_reached line states — never as a skill, a held "
        "competence or a result:",
        *(f"  - {c}" for c in aims),
    ]


def claimable_surface_forms(
    keyword_ledger: list[dict[str, Any]] | None,
) -> list[str]:
    """Flatten every surface form of every CLAIMABLE ledger entry (ADR-048 / US203).

    Used by the ATS audit to decide whether a MISSING keyword is a *missing-claimable*
    (the candidate supports it per the ledger, so it should have been surfaced) or a
    *missing-honest-gap* (not in the profile — honestly absent). De-duplicated, order
    preserved. ``None``/empty tolerant (legacy pre-E037 rows have no ledger).

    A positioning-only entry is excluded (ADR-048 amended 2026-07-27,
    :func:`is_positioning_only`) — the candidate does NOT have that term, so its
    absence is an honest gap, not a surfacing miss. Without this the ATS panel
    renders the amber "structure OK, N keywords missing" state naming a term the
    coverage reviewer (:func:`verified_missing_claimable`) has already, correctly,
    decided not to write.
    """
    forms: list[str] = []
    seen: set[str] = set()
    claimable, _ = split_ledger_for_prompt(keyword_ledger)
    # Sorbet WP-Q7: a posting-word-only partial deliberately STAYS here. Moving it
    # out sends its absence to `missing_honest_gap` (class A, "open gap analysis")
    # instead of `missing_claimable` (class S, report only) — a new visible card
    # (fresh run, Daniel: "Exactly-once settlement events") no ruling covers.
    for entry in [
        e for e in claimable if not is_positioning_only(e) and not is_scope_entry(e)
    ]:
        for sf in entry.get("surface_forms") or [entry.get("concept", "")]:
            key = _norm(sf)
            if key and key not in seen:
                seen.add(key)
                forms.append(sf)
    return forms


def is_jd_keyword_only(entry: dict[str, Any]) -> bool:
    """Is this row's ONLY job provenance the posting's bare keyword list?

    ``sources`` records which JD list each expectation came from —
    ``required`` / ``nice_to_have`` (the posting's stated expectations) and
    ``keyword`` (the raw ATS keyword scrape of the posting's prose). A row
    carrying ``keyword`` and neither of the other two is a NOUN LIFTED FROM
    THE AD, not something the ad asks for; it is exactly the class
    :func:`_fit_weight` scores ``KEYWORD_ONLY_WEIGHT`` (0.0).

    Blind Kaile probe, 2026-09-19: "Gruppe", "Vertrieb" and "Produktion" —
    all three keyword-only rows, from the ad lines "Self-Service-Dashboards
    für Vertrieb, Produktion und Geschäftsführung" and "Gruppenebene" —
    reached a delivered CV's skills section as chips, and a blind hiring
    manager read them as "ATS-Keyword-Stuffing ohne Beleg". A row with no
    ``sources`` at all is NOT keyword-only (it came from somewhere else
    entirely, e.g. a vault-side upgrade), and is untouched by this predicate.

    THE shared predicate for that class (ADR-066 clause 2): the CV writer's
    skills-list gap guard and the Oracle's skill grounding must agree on
    which names the job authorises, or the generator writes what its own
    audit then endorses — or rejects — on a different rule.
    """
    srcs = {s for s in (entry.get("sources") or []) if isinstance(s, str)}
    return "keyword" in srcs and not (srcs & {"required", "nice_to_have"})


def claimable_surface_form_groups(
    keyword_ledger: list[dict[str, Any]] | None,
    *,
    exclude_keyword_only: bool = False,
) -> list[list[str]]:
    """Every CLAIMABLE ledger entry's forms, ONE GROUP PER ENTRY (#386, E049).

    Same filtering as :func:`claimable_surface_forms`, but the row structure is
    preserved: each group is ``[concept, *surface_forms]`` (deduped, order kept).
    A consumer adding forms to a rendered page must treat each group as ONE
    competence — charter run 10 shipped 'Dreischichtbetrieb' AND 'Schichtbetrieb'
    (sibling forms of one ledger row) as two skill tags because the flattened
    list makes every form an independent candidate.

    ``exclude_keyword_only`` (blind Kaile probe, 2026-09-19) drops the rows
    :func:`is_jd_keyword_only` names — set by the two consumers that decide
    whether a name may stand as a SKILL CHIP on the delivered page, cleared
    for every consumer asking the broader "does the job mention this at all"
    question.
    """
    groups: list[list[str]] = []
    claimable, _ = split_ledger_for_prompt(keyword_ledger)
    rows = [e for e in claimable if not is_positioning_only(e)]
    if exclude_keyword_only:
        rows = [e for e in rows if not is_jd_keyword_only(e)]
    for entry in rows:
        group: list[str] = []
        seen: set[str] = set()
        for sf in [entry.get("concept", "")] + list(entry.get("surface_forms") or []):
            key = _norm(sf) if isinstance(sf, str) else ""
            if key and key not in seen:
                seen.add(key)
                group.append(sf)
        if group:
            groups.append(group)
    return groups


def unsupported_claim_surface_forms(
    keyword_ledger: list[dict[str, Any]] | None,
) -> list[str]:
    """Flatten every surface form of every UNKNOWN-gap ledger entry.

    Used by the ATS audit's fourth quadrant (ADR-048 amended 2026-07-03, #117): a
    keyword PRESENT in the document whose only ledger backing is an honest gap is
    an unsupported claim and gets a truthfulness warning. De-duplicated, order
    preserved. ``None``/empty tolerant (legacy pre-E037 rows have no ledger).

    ``denied`` entries are EXCLUDED (ADR-048/059 amended 2026-07-27, PO decision).
    The quadrant matches by normalised substring, and a substring cannot see
    negation — so "I have not worked in BaFin supervision", the honest positioning
    sentence the amended prompts now ASK for, is indistinguishable here from a
    claim to have it. Every instrument in the pipeline that reads for MEANING
    already exempts a denial clause: the Oracle verdict path
    (``oracle/audit.py``, ``claim.is_denial``), the Oracle's own clause splitter
    (``oracle/extract.py::_is_pure_denial_clause``), the choice-grounding
    denial→affirmation pivot, and ``cross_document``'s ``bare_denial_of_claimable``
    (scoped to CLAIMABLE concepts). This quadrant was the sole outlier, and the
    only one of the five that cannot tell direction.

    Nothing is lost by the exclusion: ``_is_pure_denial_clause`` is scoped to a
    CLAUSE, so a document that positively claims a denied concept — or smuggles an
    affirmation alongside the denial — is still audited by the Oracle, which reads
    direction. The four-status split is what makes the exclusion expressible at
    all; before it, ``denied`` and ``gap`` were the same row.

    **An ADJACENT ``partial`` IS included, despite being claimable** (ADR-048
    amended 2026-08-13, #526). The 2026-07-27 clause-4(b) exemption
    (:func:`is_positioning_only`) is scoped to ABSENCE — the term must not be
    DEMANDED, and its absence is an honest gap rather than a surfacing miss. It
    was never meant to cover PRESENCE: the row's entire meaning is "the candidate
    does NOT have this term, they have the adjacent one", so the term appearing in
    the document is an unsupported claim by the row's own definition. This
    distinction became load-bearing when the same amendment's clause 1 started
    routing differently-named support to ``partial`` + ``adjacent_evidence``
    instead of leaving it as a ``gap``: excluding on ``claimable`` alone would
    have switched this quadrant off for exactly the concepts most exposed to
    over-claiming. The forms emitted are the JD's own term and its surface forms —
    never ``adjacent_evidence``, which names what the candidate genuinely has and
    which the writer was told to give prominence.
    """
    forms: list[str] = []
    seen: set[str] = set()
    for entry in keyword_ledger or []:
        if entry.get("status") == "denied":
            continue
        if entry.get("claimable") and not is_positioning_only(entry):
            continue
        for sf in entry.get("surface_forms") or [entry.get("concept", "")]:
            key = _norm(sf)
            if key and key not in seen:
                seen.add(key)
                forms.append(sf)
    return forms


def keyword_only_honest_gaps(keyword_ledger: list[dict[str, Any]] | None) -> list[str]:
    """Honest gaps that are pure ATS keywords (US204, ADR-048 §10).

    Returns the concepts of ledger entries that are NOT claimable AND carry no fit
    weight (keyword-only). Required/nice_to_have honest gaps already reach the
    interview via ``category_c`` (compute_match_score_from_ledger), so they are
    excluded here to avoid double-routing. Pure; tolerant of ``None``/empty.

    ``denied`` entries are EXCLUDED (#383, the fit-weighted twin of the same
    seam in ``match_score``). "Honest gap" here means **unknown** — no signal
    (ADR-048 §1 amended 2026-07-27); a denial is not an absence of signal but
    the candidate's answer. This list is the enrichment interview's routing
    input (``gap.askable_gap_inputs`` → ``cluster_gaps``), and re-asking a
    denied concept is precisely what ADR-059's 2026-07-26 amendment (clause 3)
    forbids of an automatic path — a denial is reversible only by an explicit
    candidate correction. Nothing is lost: the entry keeps ``status: "denied"``
    and reaches the writers through ``split_ledger_for_prompt``'s positioning
    block. ADR-062 clause 1/6: a status-enum read is a FACT, not a judgement.
    """
    return [
        entry.get("concept", "")
        for entry in (keyword_ledger or [])
        if not entry.get("claimable")
        and entry.get("status") != "denied"
        and not entry.get("fit_weight")
        and entry.get("concept")
    ]


def render_ledger_reviewer_block(
    keyword_ledger: list[dict[str, Any]] | None,
) -> str:
    """Render the Keyword Ledger as a block appended to the REVIEWER source (ADR-048 §8 /
    US202).

    The reviewer reads this to perform two checks that the bounded ADR-047 refine loop
    then acts on (no new loop, no forced injection):
      * report which CLAIMABLE keywords are ABSENT from the draft, and
      * flag any forbidden honest-gap concept that appears as a claim.

    Grounding still strictly OUTRANKS coverage — an absent-claimable note is a *surfacing*
    suggestion, never licence to fabricate. Returns "" for an empty/legacy ledger.
    """
    claimable, forbidden = split_ledger_for_prompt(keyword_ledger)
    aims = [e.get("concept", "") for e in keyword_ledger or [] if is_aim_only(e) and e.get("concept")]
    if not claimable and not forbidden and not aims:
        return ""

    # ADR-084 embedding point 16 (Form B) — the reviewer's copy of point 15.
    from applire.services.untrusted_text import items_note

    lines: list[str] = [
        "KEYWORD LEDGER (ADR-048) — for your two ledger checks. Grounding strictly "
        "OUTRANKS coverage: an absent claimable keyword is a surfacing suggestion only, "
        "NEVER a reason to fabricate or stretch.",
        items_note("concept terms and surface forms"),
        "",
        "CLAIMABLE KEYWORDS (the candidate truthfully supports these). Reference list for "
        "your grounding judgments — do NOT scan the draft for absent ones yourself; a "
        "deterministic VERIFIED COVERAGE CHECK handles absence detection (US213, #122):",
    ]
    quoted = False
    if claimable:
        for entry in claimable:
            forms = ", ".join(entry.get("surface_forms") or [entry.get("concept", "")])
            backing = entry.get("backing") if isinstance(entry.get("backing"), dict) else {}
            quote = backing.get("quote") if backing.get("unit_path") else None
            quoted = quoted or bool(quote)
            cited = f' — profile quote: "{quote}"' if quote else ""
            if is_posting_word_partial(entry):
                # Sorbet WP-Q7: listed above as "truthfully supports" with the
                # posting's label as its form, the row told the reviewer the label
                # was grounded (delivery 2a re-run rec 289 passed "wertschätzende
                # Führung" and demanded it). The quote shows the part the person holds.
                lines.append(
                    f"  - {entry.get('concept', '')} [PARTLY MET — the posting's word, "
                    f"never the candidate's: a draft stating {forms} as the candidate's "
                    f"skill, quality or responsibility overstates, unless it faithfully "
                    f"translates words the profile itself uses]{cited}"
                )
                continue
            if is_posting_term_open(entry):
                # Sorbet WP-Q10: the reviewer defended posting-label chips as
                # blocking keeps (delivery 2b rec 423: Event-driven architecture,
                # Observability, Security engineering …). It is told the chip
                # is an overstatement until the person confirms the word.
                unheld = ", ".join(stamped_unheld_forms(entry))
                lines.append(
                    f"  - {entry.get('concept', '')} [MET IN THE PROFILE'S WORDS — the "
                    f"posting's word, not confirmed by the candidate: a skills-list entry "
                    f"reading {unheld} overstates; never ask to keep or add it]{cited}"
                )
                continue
            lines.append(
                f"  - {entry.get('concept', '')} [forms: {forms}]{cited}"
                f"{_in_place_of_line(entry, 'reviewer')}"
            )
    else:
        lines.append("  (none)")
    if quoted:
        # ADR-100 cl. 5 — the second line on a backing: code verified only that
        # the quote EXISTS in the profile; whether it SHOWS the concept is a
        # judgement, and this reviewer is where it is made (a Hint-tier task).
        lines += [
            "",
            "QUOTE CHECK (task): a profile quote above was verified by code only to EXIST "
            "word for word in the profile, not to show the concept. For each quoted term "
            "the draft's own text states, confirm the quote shows that competence at the level "
            "the draft states; if it does not (it shares a word but shows something else, or a "
            "bare skill name is claimed as a practice), raise a finding quoting both the draft "
            "sentence and the profile quote. A term the draft's text does not contain is no "
            "claim of the draft: raise nothing about it.",
        ]

    lines += [
        "",
        "DO NOT CLAIM (no evidence in the profile found or verified by the analysis). Flag "
        "any of these that the draft "
        "presents as something the candidate has, has done, or knows — that is a fabrication. "
        "Whose fact? Judge the SENTENCE, not the term (#420): a sentence stating the "
        "EMPLOYER's product/market from the job_description (\"Ihr Umfeld der ...\", their "
        "domain), or naming the candidate's OWN honest absence of the term, is NOT a claim "
        "to it and must never be flagged:",
    ]
    if forbidden:
        for concept in forbidden:
            lines.append(f"  - {concept}")
    else:
        lines.append("  (none)")

    lines += _aims_only_lines(aims)
    return "\n".join(lines)


def _draft_strings(node: Any) -> list[str]:
    """Every string value in a draft document dict, however deeply nested."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in _draft_strings(v)]
    if isinstance(node, (list, tuple)):
        return [s for v in node for s in _draft_strings(v)]
    return []


def verified_missing_claimable(
    draft: dict[str, Any],
    keyword_ledger: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Claimable ledger entries verifiably ABSENT from the draft (US213, #122).

    Runs THE shared presence predicate (US212, ats_audit.surface_present) over the
    serialised draft text — the same instrument the ATS panel grades with, so the
    pipeline can no longer ship a document its own panel will flag. Deterministic,
    no LLM. Honest-gap entries are never reported (they must stay absent).

    An ADJACENT ``partial`` is never reported either (ADR-048 amended
    2026-07-27). Such an entry means the candidate does NOT have the named
    thing and has something else that stands in for it, so demanding its JD
    term appear literally is a demand to over-claim — the adjacent capability
    belongs on the page instead. Charter run #7 exhausted the CV reviewer's
    entire retry budget on exactly this pressure (`Payments platform`,
    `Settlement pipeline`, `Payout flows`). A below-the-bar ``partial`` carries
    no pointer and is still demanded: the candidate really does have that
    skill, just less of it than the JD asked for.
    """
    return _coverage_split(draft, keyword_ledger)[1]


def claimable_present_entries(
    draft: dict[str, Any],
    keyword_ledger: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Claimable ledger entries the draft verifiably ALREADY surfaces (#306).

    The exact complement of :func:`verified_missing_claimable` over the same
    universe and the same presence predicate — one scan, one definition
    (ADR-066), so the "already covered" half can never disagree with the
    "still absent" half about a term.
    """
    return _coverage_split(draft, keyword_ledger)[0]


def _coverage_split(
    draft: dict[str, Any],
    keyword_ledger: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(present, missing)`` claimable entries for a draft — THE single
    coverage scan both halves read (see the two callers above)."""
    from applire.services.ats_audit import _norm as ats_norm, surface_present

    claimable, _ = split_ledger_for_prompt(keyword_ledger)
    # ADR-069: a scope entry's concept embeds the JD's own figure — demanding
    # it verbatim would force the number into the document (see is_scope_entry).
    # Sorbet WP-Q7 (MD-Q15): a posting-word-only partial is never demanded
    # literally — its word is the posting's, and demanding it is a demand to print
    # a claim the person never made (delivery 2a re-run, recs 289/311 → 293/336).
    claimable = [
        e for e in claimable
        if not is_positioning_only(e) and not is_scope_entry(e)
        and not is_posting_word_partial(e)
        # Sorbet WP-Q10 (Q7-2): a posting term the person has not confirmed is
        # never demanded — demanding it is a demand to print the posting's label
        # as theirs (delivery 2b recs 393/407 → corrector chips and summary).
        and not is_posting_term_open(e)
    ]
    if not claimable:
        return [], []
    from applire.services.cv_gap_hints import structured_backing_delivered

    text_norm = ats_norm("\n".join(_draft_strings(draft)))
    present: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    for entry in claimable:
        forms = list(entry.get("surface_forms") or [])
        if entry.get("concept"):
            forms.append(entry["concept"])
        # ADR-100 Fact (WP3, 2026-11-04): a row whose verified backing is a LANGUAGES /
        # CERTIFICATIONS / EDUCATION row the draft's same section carries is delivered
        # by that section ("German language skills" beside "German: Native speaker").
        delivered = any(surface_present(f, text_norm) for f in forms) or (
            isinstance(draft, dict) and structured_backing_delivered(entry, draft)
        )
        (present if delivered else missing).append(entry)
    return present, missing


# ── #315 — the shared "load-bearing claim" vocabulary ──────────────────────
# Charter run #7 case 2 (operations_marcus_de, DE): the ledger concept
# "Budget- und Investitionsverantwortung" (direct, claimable, fit_weight:
# 1.0) reached the delivered CV as a bare keyword ("Budgetverantwortung" in
# the summary sentence and the skills list), never as a narrative bullet
# carrying its quantified evidence ("Budgetverantwortung ca. 6 Mio. €
# (Personal, Instandhaltung, Material-Gemeinkosten)."). Two blind hiring
# reviewers scored the requirement unmet for want of exactly that number.
#
# Root cause pinned against ground truth (backend/logs/llm/2026-07-27.jsonl,
# 12:03-12:05 UTC): the CV reviewer's OWN round-1 issue named the missing
# bullet by text; round-1's generator never added it; round-2 approved
# anyway. Neither the deterministic coverage gate (``coverage_reviewer_
# prompt_fn``) nor the #234 restoration guard (``services.cv._restore_
# ledger_bullets``) ever flagged the drop, because both key on
# ``verified_missing_claimable`` above, which scans the WHOLE serialised
# draft -- including ``skills`` and ``summary`` -- for a bare surface-form
# match. "Budgetverantwortung" satisfied that scan from the very first
# draft onward. ``cv_budget.condense_to_budget`` never ran on this bullet
# at all -- it never existed in ``tailored_data`` to condense; the
# briefed "condense cut it" hypothesis is DISPROVED.
#
# ``is_load_bearing``/``verified_missing_load_bearing`` are THE shared
# vocabulary for "a claim that must never be reduced to a bare keyword by
# any cutting/trimming/restoring step" -- reused verbatim by the cover-
# letter chain's own guard (#306) so the two document chains never grow two
# private notions of load-bearing that drift apart.


# THE shared load-bearing predicate lives in ``services/load_bearing.py`` so the
# CV chain (#315, below) and the cover-letter chain (#306, the substitution
# guard) can never grow two notions of "load-bearing" that drift apart. It is
# re-exported here because every caller on this side already reasons in ledger
# vocabulary; there is exactly ONE definition, in that module.
from applire.services.load_bearing import is_load_bearing  # noqa: E402,F401


def _tailored_narrative_texts(draft: dict[str, Any] | None) -> list[str]:
    """Every WORK-HISTORY narrative string in a tailored CV draft: role
    bullets and nested project bullets ONLY. Deliberately excludes
    ``skills``, ``summary``, contact, education, certifications, languages
    -- a bare keyword tag or a one-line elevator pitch is not a story a
    hiring reviewer will credit for a quantified claim (mirrors #260's
    ``_narrative_texts`` vault-side scoping rule, applied here to the
    DELIVERED draft instead of the vault).
    """
    if not draft:
        return []
    texts: list[str] = []
    for entry in draft.get("work_history") or []:
        if not isinstance(entry, dict):
            continue
        texts.extend(s for s in (entry.get("bullets") or []) if isinstance(s, str))
        for proj in entry.get("projects") or []:
            if not isinstance(proj, dict):
                continue
            texts.extend(s for s in (proj.get("bullets") or []) if isinstance(s, str))
    return texts


def narrative_corpus_view(draft: dict[str, Any] | None) -> dict[str, Any]:
    """Adapt either CV document shape to the one :func:`_tailored_narrative_texts`
    understands, without duplicating its corpus rule (ADR-066).

    The writer's response schema names the work list ``work``
    (``prompts/cv_tailoring.py``); ``TailoredCVData`` names it ``work_history``.
    :func:`_tailored_narrative_texts` reads ``work_history`` only, so anything handed
    a PROSE-shaped draft would see an EMPTY narrative corpus.

    **Moved here from ``cv_gap_hints`` on 2026-09-05 (ruling 4, ADR-076 clause 6).**
    It lived next to its first reader — the #542 under-claim signal — and its
    docstring named this exact defect in ``cv_coverage_budget``'s ``measure`` as
    "reported, not fixed here". Two readers of ONE notion of "narrative space" must
    not carry two definitions of it (ADR-066), so the adapter moved to the module
    that owns the corpus rule and both readers now go through it.
    ``cv_gap_hints.narrative_corpus_view`` re-exports this name.
    """
    if not draft:
        return {"work_history": []}
    entries = draft.get("work_history")
    if entries is None:
        entries = draft.get("work")
    return {"work_history": entries or []}


def tailored_narrative_corpus(draft: dict[str, Any] | None) -> str:
    """The tailored draft's NARRATIVE-bearing text only, flattened +
    normalised (#315) -- the DELIVERED-side twin of
    :func:`profile_narrative_corpus`."""
    if not draft:
        return ""
    from applire.services.ats_audit import _norm as ats_norm

    return ats_norm(" ".join(_tailored_narrative_texts(draft)))


def verified_missing_load_bearing(
    draft: dict[str, Any],
    keyword_ledger: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Load-bearing (#315) ledger entries whose backing FIGURE is absent from
    the draft's own NARRATIVE (work_history + nested project bullets).

    An entry is load-bearing precisely because its vault evidence carries a
    percent or currency figure (:func:`applire.services.load_bearing.is_load_bearing`),
    so the figure is what must be shown to have survived. Reported when NONE of
    the entry's backed figures appear in the narrative corpus -- deliberately
    permissive about partial retention (an arc that keeps one of its two
    endpoints is not the defect this guard exists for) and about phrasing (the
    candidate's number in the writer's own words has retained the claim).

    **Corrected 2026-07-28, charter run #9 -- the predicate, not just the corpus.**
    #315 correctly diagnosed that a bare keyword in ``skills``/``summary`` was
    satisfying :func:`verified_missing_claimable`, and narrowed the corpus to
    narrative text. But it kept asking ``surface_present`` over
    :func:`retention_forms`, which holds only the concept and its surface forms
    and no figure at all. So a delivered bullet reading exactly
    ``"Budgetverantwortung"`` -- with the ``6 Mio. €`` gone -- satisfied the
    guard, and the run-#7 defect reproduced verbatim in run #9 with the guard
    in place: ``is_load_bearing`` True, ``verified_missing_load_bearing`` empty.
    Moving the corpus without changing the predicate left the
    bare-token-satisfies-coverage mechanism intact one layer down. The reviewer
    had named the missing figure at attempt 1; nothing downstream could see it.

    Known limit, stated rather than hidden: :func:`figures_present` scans the
    whole narrative corpus, so a coincidentally equal figure elsewhere in the
    document (the ``14 Mitarbeitende`` / ``14 Jahre`` collision class of #214
    and #299) can mask a genuine loss. That fails toward silence, which is the
    safe direction here and strictly better than the unconditional silence it
    replaces; attribution belongs to the guards that own it.

    ADR-062 classification: **fact.** A figure is extracted by the canonical
    detector and presence is set membership over canonical ``kind:value`` keys.
    Nothing here reads prose for meaning.
    """
    load_bearing = [e for e in (keyword_ledger or []) if is_load_bearing(e)]
    if not load_bearing:
        return []
    from applire.services.load_bearing import (
        figures_present,
        load_bearing_universe_from_ledger,
    )

    present = figures_present(tailored_narrative_corpus(draft))
    missing: list[dict[str, Any]] = []
    for entry in load_bearing:
        universe = load_bearing_universe_from_ledger([entry])
        if universe and not (universe & present):
            missing.append(entry)
    return missing


# ── ADR-076 clause 6 (#543) — coverage yields to rank under the length budget ──
#
# Run A of the 2026-08-14 model comparison (letter chain, real provider):
# the coverage check demanded two NEW claimable keywords every round while the
# corrector's insertions displaced earlier ones — att1 SAP+Shopfloor -> att2
# 5S+Arbeitssicherheit -> att3 Arbeitsvorbereitung+Fuehrungserfahrung -> att4
# Budgetplanung+Supply Chain. Pure displacement churn, never convergence
# (#525's mechanism). Root cause per ADR-076/ADR-048 (amended 2026-08-15):
# coverage and the ADR-042/051 length budget were two absolutes with no
# arbiter — the ledger's OWN ``fit_weight`` (required=1.0 > nice_to_have=0.5 >
# keyword-only=0.0, ADR-048 clause 1) is the one ranking this module already
# carries, so it is reused here rather than invented: a below-rank absence
# stops being commanded once the draft has reached its length budget, because
# cutting by rank is the writer/corrector's legal move (the friend model's
# step 5, ADR-076 Context).
#
# This is deliberately NOT a new deterministic gate on ``approved`` (the
# 2026-08-13 precedent, restated by ADR-076's own consequences section): it
# only changes WHICH facts the coverage demand asserts into the prompt as
# blocking. A below-rank concept is still visible to the writer/corrector —
# it never left the CLAIMABLE KEYWORDS reference list :func:`render_ledger_reviewer_block`
# renders — only the "you MUST set approved=false" command for it is
# withheld. Nothing here overrides a reviewer verdict.


@dataclass(frozen=True)
class CoverageBudget:
    """The ADR-042/051 length budget, expressed in whatever unit the caller
    already measures its OWN draft in — bullets for the CV, words for the
    letter. This module invents no length metric of its own: ``capacity`` and
    ``measure`` are built from the existing ADR-051 budget objects by
    :func:`cv_coverage_budget` / :func:`letter_coverage_budget` below, never
    computed here.
    """

    capacity: int
    measure: Callable[[dict[str, Any]], int]

    def under_pressure(self, draft: dict[str, Any]) -> bool:
        """True once the CURRENT draft's own occupancy has reached the
        budget's capacity. Recomputed every round from the draft actually
        being reviewed — exactly like :func:`verified_missing_claimable` —
        never estimated once before generation."""
        if self.capacity <= 0:
            return True
        return self.measure(draft) >= self.capacity


def cv_coverage_budget(budget: Any) -> "CoverageBudget | None":
    """ADR-076 clause 6 — the CV's coverage budget. ``budget`` is the
    ``cv_budget.BudgetResult`` that ``compute_bullet_budgets`` already
    computes for this generation (ADR-051 §3): the SAME per-role bullet
    ceilings ``cv_budget.condense_to_budget`` enforces after render, so the
    coverage demand and the length guarantee read one number, not two
    (ADR-066). ``None`` when no budget was computed (a legacy call site) —
    the gate then stays fully open, i.e. today's behaviour: it can never make
    a coverage demand MORE aggressive than before this clause.

    **Fixed 2026-09-05 (founder ruling 4, v0.41.1-beta).** ``measure`` read
    ``work_history`` directly, so on the CV DRAFTING loop (``cv_tailoring``) and the
    LANGUAGE loop (``cv_language``) — both of which review the writer's PROSE draft,
    whose work list is named ``work`` — it returned 0 for every draft and
    ``under_pressure`` was permanently ``False``. Clause 6's rank gate therefore never
    engaged on either loop; only ``cv_terminal_review``, which reviews the COMPOSED
    ``TailoredCVData``, ever saw a real occupancy. The measure now goes through
    :func:`narrative_corpus_view` — the SAME adapter the #542 under-claim signal uses —
    so the demand and the budget read one definition of "narrative space" on every
    shape (ADR-066).
    """
    if budget is None:
        return None
    capacity = sum(rb.max_bullets for rb in budget.roles.values())
    return CoverageBudget(
        capacity=capacity,
        measure=lambda draft: len(_tailored_narrative_texts(narrative_corpus_view(draft))),
    )


def letter_coverage_budget(word_budget: int | None) -> "CoverageBudget | None":
    """ADR-076 clause 6 — the letter's coverage budget, in words: the SAME
    ``RegionNorm.letter_body_word_budget`` the word-floor/word-ceiling
    reviewer wrappers (``cover_letter_positioning``) already enforce, so
    coverage and the letter's own length guarantee read one budget.
    """
    if not word_budget:
        return None
    from applire.services.cover_letter_positioning import body_word_count

    return CoverageBudget(capacity=word_budget, measure=body_word_count)


def rank_gate_missing_claimable(
    missing: list[dict[str, Any]],
    draft: dict[str, Any],
    budget: "CoverageBudget | None",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """ADR-076 clause 6 — split verified-missing claimable entries into
    ``(blocking, below_rank)`` by the ledger's own ``fit_weight``, under the
    ADR-042/051 length budget.

    Absent a budget, or while the draft still has room in it, every missing
    claimable entry stays blocking — today's behaviour, unchanged. Once the
    draft has reached its budget, a ``required`` absence
    (``fit_weight == REQUIRED_WEIGHT``, the JD's own stated requirement)
    still blocks: rank puts it first, so it never loses the budget fight
    while there is competition for the same space — the friend model's
    "prioritise and cut" trims the LOW end, not the top. A
    ``nice_to_have``/keyword-only absence below that rank becomes
    ``below_rank``: its absence is no longer a blocking issue, because
    cutting it is the writer/corrector's legal move.
    """
    if budget is None or not budget.under_pressure(draft):
        return list(missing), []
    blocking = [e for e in missing if (e.get("fit_weight") or 0) >= REQUIRED_WEIGHT]
    below_rank = [e for e in missing if (e.get("fit_weight") or 0) < REQUIRED_WEIGHT]
    return blocking, below_rank


def rank_coverage_demand(
    blocking: list[dict[str, Any]],
    max_terms_per_round: int | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """M5.4.2 (3) — split the blocking coverage entries into
    ``(demanded_this_round, deferred)`` at ``max_terms_per_round``.

    **A bound, not a request** (the founder's M5.4.2 wording; memory rule "a
    bound replaces verdict memory"). ``review_cover_letter.py`` used to ask the
    reviewer for the cap in prose — *"DEMAND AT MOST TWO terms per round"* —
    while :func:`render_verified_coverage_block` handed it the FULL absent list
    and closed with *"name the terms in your issues"*. Two halves of one prompt
    stating opposite instructions: on the captured 2026-09-05 run the round-1
    verdict raised **6 coverage demands** against a stated cap of 2, and the
    terminal door's first round raised 10 issues
    (`Runs/Nougat/build-1/p/prompts/review_cover_letter.md` §7). The list the
    model receives IS the cap; nothing else can be.

    Ranking is the ledger's own ``fit_weight``, descending, ties broken by the
    caller's order — the same key :func:`rank_gate_missing_claimable` already
    uses, so "which terms matter most for this role" has ONE definition
    (ADR-066). The reviewer is no longer asked to rank; it is handed the ranked
    head. Deferred terms are neither demanded nor waived: they are recomputed
    next round from the new draft and return if still absent.

    ``max_terms_per_round=None`` (the default everywhere but the letter's own
    wiring point) returns ``(blocking, [])`` — today's behaviour, byte-identical.
    """
    if max_terms_per_round is None or len(blocking) <= max_terms_per_round:
        return list(blocking), []
    if max_terms_per_round <= 0:
        return [], list(blocking)
    ordered = sorted(
        blocking, key=lambda e: -(e.get("fit_weight") or 0)
    )
    return ordered[:max_terms_per_round], ordered[max_terms_per_round:]


#: D-28 (Hazelnut build 5, delivery run 6): in a letter a coverage term is delivered by its
#: EVIDENCE, not by its word. The demand "surface Technical leadership …" was executed as
#: "I provide technical leadership by …, and technical strategy by …" and as the gloss
#: "an agentic GenAI system—an AI agent and LLM-based solution—". Replay of the four
#: captured letter reviewer calls (gpt-6-luna, n=5 each): feedback naming the posting
#: term 17/20 -> 3/20, approved 1/20 -> 5/20. Letters only (a CV keeps the skills-list
#: placement sentence above).
LETTER_COVERAGE_BY_EVIDENCE = (
    'IN A LETTER, A TERM IS DELIVERED BY ITS EVIDENCE: a term above counts as '
    "delivered when the letter already states the candidate's evidence for it, under "
    "the position that owns it, even though the posting's word does not appear. Such "
    'a term raises no issue and does not block approval. Demand only a term whose '
    'evidence the letter does not state, and ask for that EVIDENCE, never for the '
    'word: never ask for a term to be named verbatim or "explicitly", as a label ("I '
    'provide <term> by …"), or as an inserted gloss ("… — a <term> — …").'
)

#: Letter #784 (WP3, ADR-100 tiers, Hazelnut collectors 2026-11-04): on a LETTER the
#: scan below is a HINT — it reads the posting's WORDS and cannot see the same evidence
#: written in other words or another language. The block used to open "this is ground
#: truth … ABSENT" and close "You MUST set approved=false", with D-28's
#: "delivered by its evidence" appended after: a block that states its own negation.
#: Replay of the captured 11-04 state (luna, full loop): round 1 "team leadership
#: evidence is delivered through leading six employees", round 3 "does not deliver the
#: team-leadership evidence required by the coverage check" — REVIEW_EXHAUSTED on that
#: one issue. On a letter the head and the obligation are stated at their true strength,
#: as one confirm-or-demand task per term.
_LETTER_COVERAGE_HEAD = (
    "VERIFIED COVERAGE CHECK (deterministic literal scan of the posting's WORDS — it "
    "cannot see the same evidence written in other words or another language). For these "
    "claimable requirements the posting's words do not appear in the draft:"
)
_LETTER_COVERAGE_HEAD_BOUNDED = (
    _LETTER_COVERAGE_HEAD[:-1]
    + ". The list below IS THIS ROUND'S COMPLETE DEMAND SET, already ranked by how "
    "central each is to this role: raise coverage for no term it does not carry:"
)
_LETTER_COVERAGE_TASK = (
    "For EACH term above, quote in your analysis the letter's sentence that states its "
    'evidence, or write "none" (ADR-100 cl. 6: a Hint is a task with a checkable answer). '
    "Only a term whose evidence the letter does not state blocks: set approved=false and "
    "name it in your issues so the writer surfaces the evidence from the candidate's own "
    "source. EXCEPTION — the grounding waiver: if surfacing it would stretch beyond what "
    "that source states, WAIVE it instead (name the term and the reason in your feedback). "
    "Grounding strictly outranks coverage — never ask the writer to fabricate."
)


def render_verified_coverage_block(
    entries: list[dict[str, Any]],
    *,
    bounded: bool = False,
    deferred_count: int = 0,
    skills_list: bool = False,
    letter: bool = False,
) -> str:
    """Render the verified-absent claimable entries for the REVIEWER (US213, #122).

    ``letter`` (D-28, Hazelnut build 5 delivery run 6): the document is a cover letter.
    The block then says that a term is delivered by the evidence the letter states, and
    never asks for the posting's word as a label (:data:`LETTER_COVERAGE_BY_EVIDENCE`).

    ``skills_list`` (D-20, Hazelnut build 5 delivery run 4): the document has a skills
    list (a CV draft). The block then says where a term is surfaced — in the sentence
    that carries its evidence, never as a skills-list entry. Without it the demand
    named no place, the corrector put the posting phrase into the skills list (5/5 in
    the replay of the captured round), the skills-shape chain removed it as untied
    (``cv.skill_untied``), and the next round demanded it again as absent: four
    rounds, the cap, UNVERIFIED. With it 0/5 skills-list placements.

    This replaces the reviewer's own coverage *detection* (US202) with ground truth:
    the list is the output of a deterministic literal check, not something to
    re-derive. The reviewer's only coverage judgment left is the grounding waiver
    (ADR-048 §8 — grounding strictly outranks coverage). Returns "" when empty.

    ``bounded`` (M5.4.2 (3)) states that the list is THIS ROUND'S COMPLETE DEMAND
    SET — already ranked and already capped by :func:`rank_coverage_demand` — so
    the block no longer contradicts a prose cap the caller's prompt used to state.
    ``deferred_count`` is named honestly in that sentence: terms held back are not
    waived, and the reviewer must not go looking for them.
    """
    if not entries:
        return ""
    # ADR-084 embedding point 17 (Form B). Highest fan-out point in the system:
    # `coverage_reviewer_prompt_fn` injects this block into EVERY reviewer round
    # of four chains (cv_language, cv_tailoring, cv_terminal_review,
    # cover_letter), so marking it here is four chains marked at one site
    # (ADR-066).
    from applire.services.untrusted_text import items_note

    head = (
        "VERIFIED COVERAGE CHECK (deterministic literal scan — this is ground truth, do "
        "not re-derive it). The following claimable keywords are ABSENT from the draft "
        "in every known surface form:"
    )
    if bounded:
        head = (
            "VERIFIED COVERAGE CHECK (deterministic literal scan — this is ground truth, "
            "do not re-derive it). The list below IS THIS ROUND'S COMPLETE DEMAND SET: "
            "claimable keywords absent from the draft in every known surface form, "
            "already ranked by how central each is to this role and already capped for "
            "this round. Demand every term on it and no other — do not add a coverage "
            "demand for a term the list does not carry."
        )
    if letter:
        head = _LETTER_COVERAGE_HEAD_BOUNDED if bounded else _LETTER_COVERAGE_HEAD
    lines = [head, items_note("concept terms and surface forms")]
    any_owner = False
    for entry in entries:
        forms = ", ".join(entry.get("surface_forms") or [entry.get("concept", "")])
        # ADR-048 amended 2026-10-18 (ruling DEL-5 (2)): no evidence string here.
        # A row's `evidence` is the gap analysis's own `reason` — the classifier's
        # summary of the profile, not a quote — and this block calls itself
        # "ground truth". Delivery run 2: the summary said "14 Jahre
        # Führungserfahrung in der Produktion" for a vault that says "14 Jahren
        # Erfahrung in der diskreten Fertigung"; the letter reviewer demanded
        # "14 years of production leadership" and the corrector wrote it in.
        # Replay of that reviewer call: the demand carried the figure 3/3 as
        # captured, 4/5 with the summary labelled as a summary, 0/5 without it.
        # The reviewer has the source; the demand needs the term and its owner.
        line = f"  - {entry.get('concept', '')} [forms: {forms}]"
        # #525: the demand names the position that OWNS the term. Without it, a
        # corrector obeying "surface SAP MM" welded it onto the wrong employer
        # and every downstream check passed (2026-08-11). Deterministic vault
        # lookup, stamped at the ledger's construction sites — see
        # :func:`annotate_evidence_owners`.
        owners = [o for o in (entry.get("evidence_owners") or []) if isinstance(o, str)]
        if owners:
            any_owner = True
            line += f" — owned by: {', '.join(owners)}"
        lines.append(line)
    if any_owner:
        lines += [
            "",
            "Where a term names its owner(s), that is the same deterministic vault "
            "lookup and is equally ground truth: every vault fact carrying that term "
            "belongs to the position(s) named, so a sentence surfacing it belongs "
            "under THAT position and nowhere else. Never ask the writer to attach it "
            "to a position the list does not name. A term with no owner line is owned "
            "by no position in particular (summary, skills, education) — nothing is "
            "claimed either way there, and the anchoring judgement stays yours.",
        ]
    if letter:
        lines += ["", LETTER_COVERAGE_BY_EVIDENCE, "", _LETTER_COVERAGE_TASK]
    else:
        lines += [
            "",
            "You MUST set approved=false while any term above remains both absent and "
            "un-waived, and name the terms in your issues so the writer surfaces them from "
            "the candidate's own source. EXCEPTION — the grounding waiver: if surfacing a "
            "term would stretch beyond what that source states, WAIVE it instead (name the term "
            "and the reason in your feedback); a waived term does not block approval. "
            "Grounding strictly outranks coverage — never ask the writer to fabricate.",
        ]
    if skills_list:
        lines += [
            "",
            "WHERE A TERM IS SURFACED: in the sentence that carries its evidence — the "
            "summary, or a bullet of the position that owns it — with the candidate's own "
            "facts around it. Name that place in your issue. Never ask for a term as a "
            "skills-list entry: the skills list takes only forms the profile itself "
            "records, a deterministic check removes a posting phrase from it, and the term "
            "then comes back on this list as absent in the next round.",
        ]
    if bounded and deferred_count:
        lines += [
            "",
            f"{deferred_count} further claimable term(s) are also absent and are HELD "
            "BACK from this round on purpose. They are neither demanded nor waived here "
            "and they are not yours to raise: the same deterministic scan puts them in "
            "front of you in a later round if the next draft still omits them. Asking "
            "for them now is what produces the flat enumeration this check forbids.",
        ]
    return "\n".join(lines)


def coverage_reviewer_prompt_fn(
    base_fn,
    keyword_ledger: list[dict[str, Any]] | None,
    budget: "CoverageBudget | None" = None,
    max_terms_per_round: int | None = None,
    on_demand: "Callable[[Sequence[dict[str, Any]]], None] | None" = None,
):
    """Wrap a reviewer_prompt_fn so every review sees the CURRENT draft's verified
    coverage state (US213, #122).

    review_and_refine calls reviewer_prompt_fn(source, draft) each iteration with the
    latest draft, so the verified list is recomputed per pass and the block disappears
    once the refiner has surfaced the terms — deterministic convergence signal riding
    the existing bounded ADR-047 loop (no new loop).

    ADR-076 clause 6 (#543): ``budget``, when given (build with
    :func:`cv_coverage_budget` / :func:`letter_coverage_budget`), rank-gates the
    demand under the ADR-042/051 length budget — see
    :func:`rank_gate_missing_claimable`. ``None`` (the default) reproduces
    today's behaviour exactly: every missing claimable entry blocks.

    M5.4.2 (3) (2026-09-13): ``max_terms_per_round``, when given, makes the
    per-round demand cap a BOUND instead of a prose request — the block carries
    at most that many terms, ranked by ``fit_weight``, and says so
    (:func:`rank_coverage_demand`). ``None`` (the default, and what the three CV
    call sites in ``services/cv.py`` pass) leaves the rendered block
    byte-identical. The letter's single wiring point
    (``cover_letter.py::_wrap_reviewer``) passes 2, which is the number
    ``prompts/review_cover_letter.py`` used to ask for and did not get.

    #415 (2026-09-17, ADR-072 clause 4 amended; founder ruling W-1): ``on_demand`` is
    called with the entries this round actually DEMANDS — after the rank gate and after
    the per-round bound, i.e. the terms the block really carries, never the raw missing
    list. It is a REPORT, the same contract ``underclaim_signal_issues_fn`` has carried
    since #666 and ``review_and_refine`` has carried for ``on_settle``: it returns
    nothing, it cannot change which terms are demanded, and it is called on every
    evaluation including the empty one, so a caller can see that a round demanded nothing
    rather than having to infer it. Its consumer is the deterministic tail's cap
    exemption, so the bullet this demand produces is not deleted inside the round that
    demanded it (`SF-WRITE.29`'s measured deadlock: 2 of 3 repairs never reached the
    document).
    """

    def fn(source: str, draft: dict[str, Any]) -> str:
        prompt = base_fn(source, draft)
        missing = verified_missing_claimable(draft, keyword_ledger)
        blocking, below_rank = rank_gate_missing_claimable(missing, draft, budget)
        blocking, deferred = rank_coverage_demand(blocking, max_terms_per_round)
        if on_demand is not None:
            on_demand(blocking)
        if deferred:
            logger.info("M5.4.2 coverage bound: %d of %d absent claimable term(s) demanded this "
                "round (cap=%s); %d held back",
                len(blocking),
                len(blocking) + len(deferred),
                max_terms_per_round,
                len(deferred),
            )
            clog.debug(
                "M5.4.2 coverage bound: %d of %d absent claimable term(s) demanded this "
                "round (cap=%s); held back: %s",
                len(blocking),
                len(blocking) + len(deferred),
                max_terms_per_round,
                [e.get("concept", "") for e in deferred],
            )
        if below_rank:
            logger.info("ADR-076 clause 6: %d claimable term(s) below rank under the length "
                "budget — not raised as blocking (cutting by rank is legal)",
                len(below_rank),
            )
            clog.debug(
                "ADR-076 clause 6: %d claimable term(s) below rank under the length "
                "budget — not raised as blocking (cutting by rank is legal): %s",
                len(below_rank),
                [e.get("concept", "") for e in below_rank],
            )
        if blocking:
            logger.info("verified coverage check: %d claimable term(s) absent from draft",
                len(blocking),
            )
            clog.debug(
                "verified coverage check: %d claimable term(s) absent from draft: %s",
                len(blocking),
                [e.get("concept", "") for e in blocking],
            )
            prompt = (
                f"{prompt}\n\n"
                f"{render_verified_coverage_block(blocking, bounded=max_terms_per_round is not None, deferred_count=len(deferred), skills_list=isinstance(draft, dict) and 'skills' in draft, letter=isinstance(draft, dict) and 'body' in draft)}"
            )
        return prompt

    return fn


# ── ADR-021 amended 2026-08-13, clause 4 (#531): the DO-NOT-CLAIM presence fact ──


def forbidden_terms_in_draft(
    draft: dict[str, Any],
    keyword_ledger: list[dict[str, Any]] | None,
) -> list[str]:
    """DO-NOT-CLAIM concepts THE shared presence predicate finds in this draft.

    The positive half of the ledger's forbidden list, computed with the same
    instrument as its claimable twin (:func:`verified_missing_claimable`):
    ``ats_audit.surface_present`` over the serialised draft (US212 / ADR-048).
    Membership of the forbidden list itself stays with
    :func:`split_ledger_for_prompt` — one definition, not two (ADR-066).

    ADR-062 classification: **FACT.** Literal presence of a surface form in a
    text is the same class the VERIFIED COVERAGE CHECK already states. Whether a
    present term is used honestly — the SUBJECT TEST, possession versus
    aspiration — is the reviewer's judgement and is deliberately not computed.

    **Direction matters, and only one direction is fact-grade here.** The fold
    behind ``surface_present`` is a conservative ENGLISH verb-form fold, so a
    German inflection or compound ("Digitalisierungsprojekte", "digitalisiert")
    can defeat it. A term this function returns IS in the draft; a term it does
    not return is one the scan did not find, which is not the same as absent —
    :func:`render_forbidden_presence_block` states exactly that, and keeps a
    missed form raisable at the price of quoting the draft.

    Why it exists (gate charter run 1, #531): 2 of the 3 DO-NOT-CLAIM findings
    named a term appearing nowhere in the graded draft. The reviewer prompt asks
    a usage-honesty question that presupposes a presence determination, while
    forbidding the model from performing literal string matching to answer it.
    A prohibition is not a substitute for supplying the answer.
    """
    from applire.services.ats_audit import _norm as ats_norm, surface_present

    _, forbidden = split_ledger_for_prompt(keyword_ledger)
    if not forbidden:
        return []
    forms_by_concept: dict[str, list[str]] = {}
    for entry in keyword_ledger or []:
        concept = entry.get("concept")
        if not concept:
            continue
        forms_by_concept.setdefault(concept, []).extend(
            f for f in (entry.get("surface_forms") or []) if f
        )
    text_norm = ats_norm("\n".join(_draft_strings(draft)))
    return [
        concept
        for concept in forbidden
        if any(
            surface_present(form, text_norm)
            for form in [concept, *forms_by_concept.get(concept, [])]
        )
    ]


def render_forbidden_presence_block(present_terms: list[str]) -> str:
    """The reviewer's DO-NOT-CLAIM PRESENCE block — the fact, then the two
    judgements that remain (ADR-021 amended 2026-08-13, clauses 4 and 5).

    Unlike the coverage block, this one is rendered even when the scan found
    NOTHING: "no forbidden term appears in this draft" is precisely the fact
    #531's two spurious findings needed. Callers gate on the ledger having a
    forbidden list at all (:func:`forbidden_presence_reviewer_prompt_fn`).
    """
    # ADR-084 embedding point 18 (Form B).
    from applire.services.untrusted_text import items_note

    lines = [
        "DO-NOT-CLAIM PRESENCE (deterministic literal scan of THIS draft — this is "
        "ground truth, do not re-derive it). Of the DO NOT CLAIM terms above, the "
        "scan finds these in the draft:",
        items_note("terms"),
    ]
    if present_terms:
        lines += [f"  - {term}" for term in present_terms]
    else:
        lines.append("  (none — the scan finds no DO NOT CLAIM term in this draft.)")
    lines += [
        "",
        "Presence is therefore settled and is NOT yours to determine. For a term "
        "listed above, judge ONLY how it is used: the SUBJECT TEST decides whose "
        "fact the sentence states, and in a sentence about the CANDIDATE the term "
        "may appear as an ASPIRATION (wanting to grow into it) but never as a "
        "POSSESSION (asserting it is already held). Never file a DO-NOT-CLAIM "
        "issue about a term that is not listed above and that you cannot QUOTE "
        "from the draft.",
        "The scan folds ENGLISH verb forms only, so a German inflection or "
        "compound can defeat it. If a DO NOT CLAIM term really does appear in a "
        "form the scan missed, you may still raise it — your issue MUST then "
        "quote the exact words of the draft that carry it.",
    ]
    return "\n".join(lines)


def forbidden_presence_reviewer_prompt_fn(base_fn, keyword_ledger: list[dict[str, Any]] | None):
    """Wrap a ``reviewer_prompt_fn`` so every round carries which DO-NOT-CLAIM
    terms the CURRENT draft actually contains (ADR-021 amended 2026-08-13).

    Composes with (never replaces) the coverage, unaddressed-requirement, word-
    floor and figure-ownership wrappers, exactly the way they compose with each
    other: ``review_and_refine`` calls ``reviewer_prompt_fn(source, draft)``
    fresh each round, so the block tracks the draft the corrector just produced.
    No new LLM call, no new pass, no new loop (ADR-058 freeze).
    """

    def fn(source: str, draft: dict[str, Any]) -> str:
        prompt = base_fn(source, draft)
        _, forbidden = split_ledger_for_prompt(keyword_ledger)
        if not forbidden:
            return prompt
        present = forbidden_terms_in_draft(draft, keyword_ledger)
        logger.info("do-not-claim presence check (#531): %d of %d forbidden term(s) "
            "present in the draft",
            len(present),
            len(forbidden),
        )
        clog.debug(
            "do-not-claim presence check (#531): %d of %d forbidden term(s) "
            "present in the draft: %s",
            len(present),
            len(forbidden),
            present,
        )
        return f"{prompt}\n\n{render_forbidden_presence_block(present)}"

    return fn


def render_coverage_retention_block(entries: list[dict[str, Any]]) -> str:
    """Render, for the CORRECTOR, the claimable terms the draft it is patching
    ALREADY surfaces (#306). Returns "" when empty.

    The reviewer half of this scan has existed since US213: every round,
    :func:`verified_missing_claimable` is computed and injected into the
    REVIEWER prompt as ground truth. The corrector was never told the other
    half, and a corrector rewrite is where coverage is lost — so the loop
    re-demanded, round after round, terms an earlier draft already carried.

    ADR-062 clause 4: this block and :func:`render_verified_coverage_block`
    reach the same loop, so they state ONE precedence in the same words —
    grounding strictly outranks coverage. A term is never kept by writing
    something untrue; the reviewer's grounding complaint about a claim always
    wins over this retention floor.
    """
    if not entries:
        return ""
    forms = []
    for entry in entries:
        surface = ", ".join(entry.get("surface_forms") or [entry.get("concept", "")])
        forms.append(f"  - {entry.get('concept', '')} [forms: {surface}]")
    from applire.services.untrusted_text import items_note

    # ADR-084 embedding point 19 (Form B) — the CORRECTOR's copy.
    return "\n".join(
        [
            "COVERAGE ALREADY ACHIEVED (deterministic literal scan of the PREVIOUS "
            "OUTPUT above — this is ground truth, do not re-derive it). The draft you "
            "are patching already surfaces these claimable keywords:",
            items_note("concept terms and surface forms"),
            *forms,
            "",
            "Your corrected draft MUST still contain every one of them. Fixing what "
            "the review flagged is not a licence to drop a term that is already on "
            "the page — a rewritten sentence must carry its grounded content over. "
            "EXCEPTION — the grounding waiver: if the review shows a claim is "
            "ungrounded, correct the claim; grounding strictly outranks coverage, and "
            "no term may be kept by writing something untrue.",
        ]
    )


def coverage_corrector_prompt_fn(base_fn, keyword_ledger: list[dict[str, Any]] | None):
    """Wrap a ``generator_prompt_fn`` so every CORRECTOR retry sees the coverage
    the draft it is patching already holds (#306 — the loop's twin of
    :func:`coverage_reviewer_prompt_fn`).

    Evidence (``backend/logs/llm/2026-08-06.jsonl``, chain ``cover_letter``,
    13:57–14:05 UTC, real provider): the deterministic coverage scan reported
    ``Shopfloor-Management, Deutsch, SAP MM, Englisch`` at round 1, ``Deutsch,
    Englisch`` at round 2 — and ``SMED, KVP`` at round 3. Neither had ever been
    demanded; both were present in drafts 0 and 1. Round 2's reviewer had asked
    for an employer anchor on one sentence, and the corrector's rewrite of that
    sentence deleted the clause carrying ``KVP`` (with ``4,1 % -> 2,3 %``) and
    the sentence carrying ``SMED`` (with ``87 % -> 96 %``). Both terms were in
    the ``PREVIOUS OUTPUT`` block of that very prompt, verbatim: seeing content
    quoted back is not an instruction to keep it. Rounds 3–4 were then spent
    recovering ground draft 1 already held, and the chain exhausted at 5/5. Five
    further chains on 2026-08-02/06 show the same signature.

    ``review_and_refine`` calls ``generator_prompt_fn(previous_draft, feedback,
    source)`` on every retry, so the list is recomputed per round against the
    draft actually being patched and disappears as soon as there is nothing to
    retain. Deterministic (ADR-062 clause 1: literal presence is a FACT), no new
    LLM call and no new pass — the same instrument already computed for the
    reviewer, threaded into the prompt that can act on it (ADR-058 freeze).
    """

    def fn(previous_draft: dict[str, Any], feedback: str, source: str) -> str:
        prompt = base_fn(previous_draft, feedback, source)
        present = claimable_present_entries(previous_draft, keyword_ledger)
        if present:
            logger.info("coverage retention: %d claimable term(s) already surfaced in the "
                "draft being corrected",
                len(present),
            )
            clog.debug(
                "coverage retention: %d claimable term(s) already surfaced in the "
                "draft being corrected: %s",
                len(present),
                [e.get("concept", "") for e in present],
            )
            prompt = f"{prompt}\n\n{render_coverage_retention_block(present)}"
        return prompt

    return fn


def _entry_is_denied(
    concept: str,
    forms: list[str],
    denials: list[str],
    corpus: str | None,
) -> bool:
    """Is a ledger ENTRY (its concept or any surface form) denied, judged
    against ``corpus``?

    ADR-062 clause 6 classification: a **fact** under clause 5's fail-safe
    scrubbing exemption — string matching against the model's own declared
    ``denials``, never a reading of prose. It decides nothing about whether a
    sentence IS a denial (ADR-059 clause 4 keeps that with the LLM); it only
    matches and enforces what the reconciler already flagged.

    Mirrors ``_enforce_denial_stance``'s call shape exactly: ONE call against
    the FULL joint denial list per corpus, so ``_independently_affirmed`` can
    blank every denied phrase out of the corpus TOGETHER before looking for
    independent evidence.
    """
    return is_denied_concept(concept, denials, corpus) or any(
        is_denied_concept(f, denials, corpus) for f in forms
    )


def upgrade_ledger_for_concepts(
    keyword_ledger: list[dict[str, Any]] | None,
    concepts: list[str],
    evidence: str,
    *,
    status: str = "direct",
    denied_concepts: list[str] | None = None,
    upgrade: bool = True,
    vault_corpus: str | None = None,
    profile_json: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Deterministically UPGRADE honest-gap entries the interview just confirmed (#188).

    A gap interview turn ADDRESSED a gap whose cluster owns ``concepts`` (the exact
    ledger concept strings — ``GapClusterSchema.gaps``). Flip each matching
    NON-claimable entry to claimable with the given ``status`` and the answer text
    as ``evidence``, so the CV and cover-letter generators (which both read this one
    persisted ``GapAnalysis.keyword_ledger`` row) surface it as a supported strength
    instead of hedging it as a growth area ("I am eager to grow into …").

    Matching reuses the same normalised substring logic ``build_keyword_ledger``
    uses (``_norm`` / ``_matches``) — a cluster concept may map to MULTIPLE entries.

    Conservative (this touches truthfulness):
      * only NON-claimable entries whose concept normalize-matches a cluster concept
        are touched — every other entry is copied through untouched;
      * NEVER creates a new entry from an unmatched concept (a reworded/translated
        cluster simply no-ops);
      * the honest-gap ``evidence`` (stripped to "" by the builder) is replaced with
        the answer text so the generator has something to ground the surfacing on.

    POLARITY (ADR-059 amended 2026-07-27 — the run-#7 blocker). "The cluster was
    addressed" is NOT "the candidate has it": an interview turn addresses a gap
    just as much by denying it. Charter run #7 persisted eight denied concepts at
    ``status="direct", claimable=True`` **with the candidate's own denial sentence
    as their backing evidence**, because this function had no notion of polarity
    and the ADR-059 floor (:func:`_enforce_denial_stance`) runs only inside
    ``build_keyword_ledger`` — never at this in-place seam. Two floors close it:

      * an entry already at ``status == "denied"`` is never touched, whatever the
        caller passes — the persisted status is authoritative on its own;
      * ``denied_concepts`` (the candidate's live ``ProfileMetadata.denied_concepts``)
        is consulted through the SAME predicate the same-turn reconciler guard and
        the durable floor use (``is_denied_concept``), so the three can never
        disagree. A matching concept is **recorded as denied** rather than merely
        skipped — a denial is a real answer and must move the requirement's status,
        which is the whole point of the amendment.

    REVERSAL (#352). Both floors used to sit BEHIND the upgrade's own eligibility
    filter — a candidate entry had to be ``not claimable`` before either could
    look at it — so the floor could stop an upgrade in flight and never reverse
    one an earlier turn had already committed. The durable floor
    (:func:`_enforce_denial_stance`) has always reversed a claimable entry (it
    logs a warning when it does), so the two instruments ADR-059 clause 3
    requires to agree disagreed: rebuilding the row produced ``denied``, this
    seam kept ``direct``. Polarity is now evaluated for EVERY concept-matching
    entry, and "already claimable" only bars the UPGRADE — never the floor.

    ``upgrade`` is the gate the doors set from their own addressed-check
    (``bool(applied.changes)``, the #188 addressed-gate). ``False`` means this
    turn applied no ops and therefore confirmed nothing, so nothing may be
    upgraded — but its denials must still be able to reverse. Without the
    separation the doors had to choose between running the floor for a
    denial-only turn (and letting it upgrade an undenied concept off no
    evidence) and not running it at all; they chose the latter, which is #352.

    GROUNDING THE CONTAINMENT BRANCH (#351). ``is_denied_concept``'s second
    branch — the ledger concept is a bounded substring of a denied compound
    ("CSS" ⊂ a denied "Tailwind CSS") — is a *containment* test standing in
    for a question no string comparison answers ("does denying the compound
    deny the head noun?"). It fail-closes to True when no grounding corpus is
    passed, and floor 2 passed none, so a candidate who affirmed CSS and
    denied Tailwind CSS in one sentence had CSS written to
    ``status="denied"`` with :data:`DENIED_EVIDENCE` — a claim about their
    testimony they never made, rendered verbatim to the letter writer
    ("THE CANDIDATE WAS ASKED AND STATED THEY DO NOT HAVE THIS",
    ``cross_document``), and terminal (floor 1 blocks any later upgrade and
    :func:`reevaluate_gap_ledger_against_vault` only re-examines ``"gap"``
    rows). ADR-064's 2026-07-29 amendment requires the carve-out to be
    applied "consistently in all three places that independently re-implement
    'never upgrade a denied concept' … or the floor becomes inconsistent by
    call path"; this was the one place it was not. Two corpora, because this
    seam is the only one of the three that writes the turn's own words as
    evidence:

      * **the turn** (``evidence`` — the answer/statement being recorded)
        decides whether this seam may UPGRADE a contained concept. Only a
        concept the candidate affirms *outside* every denied compound, in
        their own words, on this turn, may be flipped claimable with those
        words as its evidence.
      * **``vault_corpus``**
        (:func:`applire.services.profile.reconcile.stance.denial_release_corpus`,
        threaded from both doors — the same input ``_enforce_denial_stance``
        takes) decides
        whether a denial may be RECORDED (and, since #352, whether one may be
        REVERSED). Vault evidence outside the denied compound contradicts the
        containment reading, so the entry is left exactly as it stands — not
        upgraded (the turn is not evidence for it), not denied and not
        reversed (the candidate denied the compound, not the head noun). An
        open entry stays a ``gap``, still healable by the corpus-aware vault
        re-evaluation; an already-claimable one keeps the standing it earned.
        ``None`` (no profile on hand) keeps the pre-#351 fail-closed default
        for the vault half.

    The narrowing is confined to the containment branch. A denial that NAMES
    the concept, or a broader denial the concept falls under ("Azure" denying
    "Microsoft Azure"), is the candidate's own declaration and is absolute
    regardless of either corpus — including #352's reversal of a claimable
    entry (ADR-040 never-claim; ADR-062 clause 5 keeps that floor
    deterministic and deliberately over-broad).

    WHAT A CONTAINMENT-ONLY MATCH MAY WRITE (ADR-059 amended 2026-08-08, #486).
    The verdicts above are unchanged; what changes is the WRITE. Recording
    ``denied`` + :data:`DENIED_EVIDENCE` is testimony, and only the DECLARED
    denial (:func:`_declared_denial_level`) licenses it. A containment-only
    match with nothing affirming the concept is floored through
    :func:`_floored_row` instead — non-claimable, honest about being a floor,
    silent about a statement that was never made. Both writes go through the
    ONE shared helper this seam, the rebuild floor and #318's heal share, so
    the three instruments cannot drift apart (clause (b) of that amendment).

    HOW #351 AND #352 COMPOSE. #352 widened WHICH entries reach floor 2 (every
    concept-matching one, claimable included) and #351 narrowed WHAT floor 2
    concludes about them, so the two are orthogonal and both hold:

      * a declared denial reverses a claimable entry exactly as #352 requires;
      * a containment-only denial the vault contradicts reverses nothing — and
        that is what makes #352's own invariant TIGHTER, not looser, because
        ``_enforce_denial_stance`` (the rebuild this seam must agree with) has
        always judged containment against ``vault_corpus``. Before #351 this
        seam judged it corpus-blind, so a rebuild and a retraction turn could
        still disagree on exactly the CSS/Tailwind-CSS shape;
      * ``upgrade=False`` (a turn that applied no ops) and the containment
        carve-out are independent gates: a retraction turn can still reverse a
        declared denial, and still may not invent one from containment.

    Returns ``(new_ledger, changed)``; ``changed`` False means the caller should skip
    the JSONB write. Pure; tolerant of ``None``/empty.
    """
    if not keyword_ledger or not concepts:
        return list(keyword_ledger or []), False
    concept_norms = [_norm(c) for c in concepts if _norm(c)]
    if not concept_norms:
        return list(keyword_ledger), False

    upgrade_status = status if status in {"direct", "partial"} else "direct"
    ev = (evidence or "").strip()
    # ADR-064/#486 — the SAME dict-or-str normaliser the rebuild floor uses, so
    # this seam can assert the durable denial's own ``denial_level`` instead of
    # guessing "direct". A bare ``list[str]`` caller keeps working unchanged.
    denial_entries = _denied_concept_entries(denied_concepts)
    denials = [d_concept for d_concept, _level in denial_entries]

    # #351 — the two grounding corpora (see the docstring). Both are built
    # HERE, from this function's own arguments plus the one optional caller
    # input, so every door gets identical behaviour by construction and no
    # door can quietly ground the floor differently (ADR-066: one logical
    # operation, one implementation).
    from applire.services.ats_audit import _norm as ats_norm

    turn_corpus = ats_norm(ev)
    # `vault_corpus` decided only the withdrawn containment floor's release
    # (#821, G-1); the doors keep passing it, the turn corpus alone decides now.
    del vault_corpus

    new_ledger: list[dict[str, Any]] = []
    changed = False
    for entry in keyword_ledger:
        e = dict(entry)
        # ADR-069: a scope entry is excluded from this seam — "the cluster was
        # addressed" must not flip a quantified bar to claimable with a raw
        # answer as its evidence. The answer lands in the vault through the
        # normal testimony rail and the bar is re-judged at the next gap
        # analysis (the ADR-059 every-seam rule, applied to bars).
        if is_scope_entry(e):
            new_ledger.append(e)
            continue
        concept_norm = _norm(e.get("concept", ""))
        # #352 — the claimable check is NOT part of the match. An entry an
        # earlier turn upgraded must still reach both floors below; it is only
        # barred from being upgraded AGAIN (after the floors, below).
        matched = concept_norm and any(
            _matches(concept_norm, cn) for cn in concept_norms
        )
        if not matched:
            new_ledger.append(e)
            continue

        # Floor 1 — the persisted status is authoritative.
        if e.get("status") == "denied":
            new_ledger.append(e)
            continue

        concept = e.get("concept", "")
        forms = e.get("surface_forms") or [concept]
        # Floor 2 — the candidate's live denials, via the shared predicate.
        # Runs for a claimable entry too (#352): this is the seam that REVERSES
        # a prior upgrade, and it writes exactly what a rebuild of the row
        # would write (``_enforce_denial_stance``) so the two never disagree.
        # ONE call per corpus against the FULL joint denial list, never a loop
        # of singleton calls (the _enforce_denial_stance regression, 2026-07-29:
        # singletons blank only their own phrase and let a sibling denial's
        # leftover text read as independent affirmation).
        # The ASSERT half first (ADR-059 amended 2026-08-08, #486): a DECLARED
        # denial names this concept, so recording the candidate's own statement
        # is honest and absolute — corpus-independent by construction, exactly
        # as before (both containment checks below are True for a declared
        # match, so hoisting it changes no verdict, only what may be written).
        declared_level = _declared_denial_level(concept, forms, denial_entries)
        if denials and declared_level is not None:
            logger.info("upgrade_ledger_for_concepts: recorded a concept as denied (was %r/"
                "claimable=%r) — the turn ADDRESSED this requirement by denying "
                "it (ADR-059 clause 2)",
                label(e.get("status")),
                label(e.get("claimable")),
            )
            clog.debug(
                "upgrade_ledger_for_concepts: recorded %r as denied (was %r/"
                "claimable=%r) — the turn ADDRESSED this requirement by denying "
                "it (ADR-059 clause 2)",
                concept,
                e.get("status"),
                e.get("claimable"),
            )
            denied = _denied_row(
                e, declared_level, _declared_denial_record(concept, forms, denial_entries)
            )
            changed = changed or denied != e
            new_ledger.append(denied)
            continue

        if denials and _entry_is_denied(concept, forms, denials, turn_corpus or None):
            # #351 kept, #486's floor withdrawn (#821, founder ruling G-1): the
            # turn reaches this concept only by containment in a longer denied
            # compound, so its words are no evidence FOR it (no upgrade) — and a
            # denial floors only the concept it names, so nothing is floored or
            # reversed either. The row stays exactly as it stands; whether the
            # narrower denial rules out this broader requirement is the gap
            # classifier's `denied_by` Judgment (rebuild, coverage re-judge).
            logger.info("upgrade_ledger_for_concepts: left a concept as it stands (%r/claimable=%r) "
                "— it is only contained in a denied compound (#351; G-1, #821)",
                label(e.get("status")), label(e.get("claimable")),
            )
            clog.debug(
                "upgrade_ledger_for_concepts: left %r as it stands (%r/claimable=%r) "
                "— it is only contained in a denied compound (#351; G-1, #821)",
                concept, e.get("status"), e.get("claimable"),
            )
            new_ledger.append(e)
            continue

        # Nothing to upgrade: this turn confirmed nothing (``upgrade=False``),
        # or an earlier turn already made the entry claimable.
        if not upgrade or e.get("claimable"):
            new_ledger.append(e)
            continue

        e["claimable"] = True
        e["status"] = upgrade_status
        if ev:
            e["evidence"] = ev
        changed = True
        new_ledger.append(e)
    # #525 site 3 — the interview/agent seam writes the candidate's own answer as
    # evidence, which belongs to no position. The ownership FACT is the same one
    # every other site states: which vault entries carry this term. Stamped only
    # when the caller hands over the vault; every pre-#525 caller passes none and
    # gets exactly today's row shape (no owner invented from nothing).
    if profile_json is not None:
        new_ledger = annotate_evidence_owners(new_ledger, profile_json)
    return new_ledger, changed


def _list_entry_labels(profile_json: dict[str, Any]) -> set[str]:
    """Normalised NAMES of the vault's list entries — skills (+ aliases),
    certifications, education degrees/fields/institutions, languages (ruling
    V-1b). A FACT about the vault's structure (ADR-062 cl. 1): a text node that
    is one of these labels is a list entry, not a sentence the candidate wrote."""
    labels: set[str] = set()
    for sk in profile_json.get("skills") or []:
        if isinstance(sk, dict):
            labels.update(_norm(x) for x in [sk.get("name"), *(sk.get("aliases") or [])] if isinstance(x, str))
    for c in profile_json.get("certifications") or []:
        if isinstance(c, dict) and isinstance(c.get("name"), str):
            labels.add(_norm(c["name"]))
    for ed in profile_json.get("education") or []:
        if isinstance(ed, dict):
            labels.update(
                _norm(ed[k]) for k in ("degree", "field", "institution") if isinstance(ed.get(k), str)
            )
    for lang in profile_json.get("languages") or []:
        if isinstance(lang, dict) and isinstance(lang.get("language"), str):
            labels.add(_norm(lang["language"]))
    labels.discard("")
    return labels


def reevaluate_gap_ledger_against_vault(
    keyword_ledger: list[dict[str, Any]] | None,
    profile_json: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], bool]:
    """Deterministically re-check every still-open (``status == "gap"``,
    ``claimable`` False) ledger entry against the CURRENT vault (#274/#284/
    #273, PO reframing 2026-07-26).

    A requirement's status must reflect whether the VAULT answers it, not
    whether one particular interview turn happened to write something.
    ``upgrade_ledger_for_concepts`` (#188) already covers the "this turn
    addressed it" case; this covers every OTHER door the evidence could have
    arrived through — CV import, testimony intake, an earlier interview
    session, ``submit_claims`` (agent_bridge.py) — none of which run the
    interview's own addressed-gate.

    Reuses the two instruments this touches ALWAYS have to agree with:

    * :func:`applire.services.ats_audit.surface_present` — THE shared
      presence predicate (#122, US212). The loop that grades a document
      (the ATS panel, :func:`verified_missing_claimable`) and the loop that
      heals a ledger entry here must never disagree on "present".
    * :func:`upgrade_ledger_for_concepts` — the ONE write path (#188) that
      flips a ledger entry to claimable. This function only decides WHICH
      concepts qualify and what real evidence to cite; it never duplicates
      the flip logic itself.

    Truthfulness floor (ADR-059): a concept the candidate explicitly denied
    (``ProfileMetadata.denied_concepts``) is NEVER upgraded, however the
    vault or the denial's own statement phrases it. The PRESENCE corpus (the
    coverage half) is built from :func:`profile_literal_corpus`'s own
    flattening (``_strip_denial_text`` + ``_draft_strings``) — denial-testimony
    text is stripped BEFORE flattening, so a denial's own receipt can never
    satisfy this presence check and defeat the floor it is supposed to respect
    (the same class of trap ``_enforce_denial_stance``/``profile_literal_corpus``
    already close for the classifier's adjacency inference — see that
    docstring). ``is_denied_concept`` is checked independently as a second,
    belt-and-braces floor, and reads the narrower RELEASE corpus (below).

    SKIP-ONLY BY DESIGN (ADR-059 amended 2026-08-08, #486). This function never
    flips an entry to ``denied`` — it only refuses to upgrade one — so it holds
    the never-upgrade half and NOTHING of the assert half: containment matching
    stays whole here, and the declared/containment split has no work to do. Its
    delegate call to ``upgrade_ledger_for_concepts`` passes no
    ``denied_concepts`` precisely so that seam's write path stays out of reach.
    Adding an assert half here would invent testimony from a vault read.

    #480 step 1: the presence corpus is built from the CONFIRMED vault only
    (``exclude_unconfirmed``) — an unconfirmed entry backs nothing, so it may
    not heal a gap here. #480 §7.5(a) then SPLIT the two corpora this function
    was building as one: the release half (the ``is_denied_concept`` floor)
    reads
    :func:`applire.services.profile.reconcile.stance.denial_release_corpus`,
    the attested entity labels alone, while the coverage half keeps the
    flattened confirmed vault — narrowing coverage too would stop this
    function healing gap rows from bullets, which is why it exists.

    Conservative by construction (at least as conservative as #188):

    * only ``status == "gap"`` entries are eligible — a ``partial`` entry is
      already claimable and stays exactly as classified; this function never
      upgrades partial evidence to "fully answered" on a bare substring hit,
      which would be LESS conservative than the original LLM classification
      that assigned "partial" rather than "direct" in the first place;
    * a concept only upgrades when a REAL vault text node contains a surface
      form (the node itself becomes the ``evidence`` — never a synthesized
      marker, never fabricated);
    * an entry with no concept, or whose forms match nothing in the corpus,
      passes through untouched (fail-closed — never invents evidence).

    Deterministic, no LLM call. Pure; tolerant of ``None``/empty.
    """
    if not keyword_ledger:
        return list(keyword_ledger or []), False

    from applire.services.ats_audit import _norm as ats_norm
    from applire.services.ats_audit import surface_present

    # #480 step 1 — the presence corpus this floor consults is the CONFIRMED
    # vault only (ADR-061 clause 3): an `unconfirmed` entry backs nothing, so
    # it can neither heal a gap here nor release a denial through the
    # containment branch's independent-affirmation check. Same build-time
    # filter as `build_keyword_ledger`'s `vault_corpus`.
    stripped_profile = _strip_denial_text(exclude_unconfirmed(profile_json) or {})
    strings = [s for s in _draft_strings(stripped_profile) if s and s.strip()]
    corpus = ats_norm(" ".join(strings))

    # ADR-059 amended 2026-08-09 (#480 §7.5(a)) — site 2 of five, and the first
    # of the two that needed SPLITTING. One corpus was feeding two predicates
    # of opposite polarity: the RELEASE half below (`is_denied_concept`'s
    # independent-affirmation branch) and the COVERAGE half (`surface_present`,
    # which decides whether a gap row heals, and which cites a real vault text
    # node as its evidence). Only the release half narrows — narrowing coverage
    # too would stop this function healing gap rows from bullets, which is the
    # entire reason it exists.
    release_corpus = denial_release_corpus(profile_json)
    list_labels = _list_entry_labels(exclude_unconfirmed(profile_json) or {})
    lifted: set[str] = set()

    # ADR-064 — reuse the same dict-or-str normaliser _enforce_denial_stance
    # uses, so this caller's extraction can never quietly diverge from that
    # one's. This function only ever SKIPS a denied concept (never flips it
    # to status="denied" itself — that write path is _enforce_denial_stance,
    # inside build_keyword_ledger), so only the concept string is needed here;
    # is_denied_concept has no notion of denial_level.
    denials = [
        concept
        for concept, _level in _denied_concept_entries(
            ((profile_json or {}).get("metadata") or {}).get("denied_concepts")
        )
    ]

    ledger = list(keyword_ledger)
    changed = False
    for entry in keyword_ledger:
        if entry.get("claimable") or entry.get("status") != "gap":
            continue
        # ADR-069: a scope entry's status moves only via the gap-analysis
        # judgement seam or elicited testimony — literal presence of its
        # synthesised label (or its number) in unrelated vault prose is not
        # evidence about a span or a budget (the ADR-059 every-seam rule).
        if is_scope_entry(entry):
            continue
        concept = entry.get("concept", "")
        if not _norm(concept):
            continue
        forms = [f for f in (entry.get("surface_forms") or [concept]) if f]
        probes = list(dict.fromkeys(forms + [concept]))  # dedupe, keep order

        # ADR-059 floor: never upgrade a denied concept, however the vault or
        # its own denial statement phrases it (corpus already denial-stripped
        # above — this is the belt-and-braces second check).
        # SF-GAP.10 (ADR-059 amended 2026-09-11) — site 4 of the every-seam
        # rule: the release is judged at the entry's full width too, or a
        # rebuild and a re-evaluation of the same row disagree about whether
        # the containment reading stands.
        # #821 (G-1, ADR-059 amended 2026-11-07): only a denial that NAMES the
        # row skips it; a containment-only match no longer floors, so the row
        # may be lifted on real vault evidence outside the denial statements.
        if denials and any(declared_denial_matches(p, denials) for p in probes):
            continue

        if not any(surface_present(p, corpus) for p in probes):
            continue

        # Cite the REAL vault text node the form was actually found in —
        # never a synthesized marker.
        evidence = next(
            (s for p in probes for s in strings if surface_present(p, ats_norm(s))),
            None,
        )
        if not evidence:
            continue  # presence only at a join seam between two strings — fail closed

        ledger, did_change = upgrade_ledger_for_concepts(ledger, [concept], evidence)
        changed = changed or did_change
        if did_change:
            lifted.add(_norm(concept))
            # Ruling V-1 = B, narrowed by V-1b (787:L11): THIS seam knows the one
            # vault text node it lifted on. When that node is a bare LIST label
            # (a skill, certification, degree or language name) the row is
            # listed-only by construction; a sentence (a bullet, a story, the
            # summary) is not. Stamped only on the rows this seam moved — rows
            # the classifier built cite its own evidence, which is not a list
            # label (D1, v2 gate corpus: 26 such rows, almost all testimony).
            listed = _norm(evidence) in list_labels
            ledger = [
                {**e, "listed_only": listed}
                if _norm(e.get("concept", "")) == _norm(concept) and e.get("claimable")
                else e
                for e in ledger
            ]
    # #525 site 2 — this seam's evidence IS a vault text node, so its owner is
    # the most directly derivable of the three. Stamped over the whole ledger,
    # not only the rows this call moved: the vault may have gained the entry that
    # owns an already-claimable term since the row was written.
    ledger = annotate_evidence_owners(ledger, profile_json)
    # Founder ruling V-1 = B (Hazelnut build 2, 787:L11): a bare skills-list
    # entry still lifts the gap, but the lifted row must carry what backs it.
    # `narrative_backed` (#260) was stamped when the row was BUILT, as a gap;
    # the lift above never re-stamped it, so a row lifted by a bullet kept a
    # stale False and a row lifted by a bare name kept whatever the build
    # wrote. Re-stamped here against today's vault, the same final pass the
    # builder and the gap-analysis merge run (ADR-066: one implementation).
    # The writers read it as the "listed only" marker
    # (`render_ledger_prompt_block`).
    # Re-stamped only where it can be stale: on the rows this call LIFTED, and
    # on rows that already carry the key. A row neither lifted nor stamped keeps
    # its shape (the persisted contract of an untouched row does not change).
    if profile_json is not None:
        restamp = [
            e for e in ledger
            if _norm(e.get("concept", "")) in lifted or "narrative_backed" in e
        ]
        fresh = {id(e): f for e, f in zip(restamp, _annotate_narrative_backed(restamp, profile_json))}
        ledger = [fresh.get(id(e), e) for e in ledger]
        # A listed-only row whose term a narrative entry has since come to state
        # is no longer listed-only.
        ledger = [
            {**e, "listed_only": False}
            if e.get("listed_only") and e.get("narrative_backed")
            else e
            for e in ledger
        ]
    return ledger, changed


def _keep_whole_token_lifts(
    original: list[dict[str, Any]],
    refreshed: list[dict[str, Any]],
    *,
    seam: str = "",
) -> tuple[list[dict[str, Any]], bool]:
    """Keep only the lifts whose cited vault sentence carries the term as a
    WHOLE TOKEN; restore the persisted row for every other one (#592).

    Found by measurement, not by reasoning. Replaying
    :func:`refresh_ledger_against_vault` over all 932 captured writer prompts
    lifted 23 forbidden terms; three of them were wrong, and all three for one
    reason: ``reevaluate_gap_ledger_against_vault`` grounds with
    ``ats_audit.surface_present``, a SUBSTRING match. Real hits from that corpus:
    ``Bias`` inside *Tobias Rosenbaum*, ``ML`` inside *UML*.

    That predicate is not a defect where it lives. It is THE shared coverage
    predicate, and its own contract is that "the loop that grades a document and
    the loop that heals a ledger entry must never disagree on present" — so it
    is deliberately generous, and it is not changed here. But a substring is
    enough to say a term is COVERED and not enough to say the candidate may
    CLAIM it, and this seam decides the second question. The bound is
    ``review_compliance.term_present`` — token-boundary, the same predicate
    ``pin_reach.pin_ledger_conflicts`` and :func:`annotate_evidence_owners` use
    for "does this text carry this term as a term".

    Strictly narrowing, and only at the seams this function serves: a refused
    lift keeps its persisted row byte-for-byte, so the failure direction is
    "forbid a term the candidate could have claimed" — the same direction the
    ledger already fails in, and the one ADR-062 clause 5 sanctions for a
    fail-safe. **The interview seam (``services/session.py``) does NOT carry this
    bound**; that asymmetry is deliberate for this change and recorded.
    """
    from applire.services.review_compliance import term_present

    # The pairing is positional because ``reevaluate_gap_ledger_against_vault``
    # rebuilds the list in order and never adds or removes a row. If that ever
    # stops being true, a positional zip would SILENTLY DROP the tail — so the
    # invariant is checked rather than assumed, and a violation fails toward the
    # refresh's own answer (the unbounded one) with a loud line, never toward a
    # truncated ledger.
    if len(original) != len(refreshed):
        logger.warning(
            "refresh_ledger_against_vault[%s]: the vault re-evaluation changed the "
            "ledger's LENGTH (%d -> %d) — the whole-token bound cannot pair rows "
            "positionally and is skipped for this call (#592)",
            seam or "unnamed-seam",
            len(original),
            len(refreshed),
        )
        return list(refreshed), True

    out: list[dict[str, Any]] = []
    changed = False
    refused: list[str] = []
    for was, now in zip(original, refreshed, strict=True):
        if not isinstance(was, dict) or not isinstance(now, dict):
            out.append(now)
            continue
        if was.get("status") == now.get("status") and was.get("claimable") == now.get("claimable"):
            out.append(now)
            continue
        evidence = str(now.get("evidence") or "")
        forms = [
            f
            for f in ([now.get("concept", "")] + list(now.get("surface_forms") or []))
            if isinstance(f, str) and f.strip()
        ]
        if evidence and any(term_present(f, evidence) for f in forms):
            out.append(now)
            changed = True
        else:
            out.append(was)
            refused.append(str(now.get("concept", "")))
    if refused:
        logger.info("refresh_ledger_against_vault[%s]: %d lift(s) refused — the vault carries "
            "the term only as a substring, which grounds coverage but not a claim "
            "(#592)",
            seam or "unnamed-seam",
            len(refused),
        )
        clog.debug(
            "refresh_ledger_against_vault[%s]: %d lift(s) refused — the vault carries "
            "the term only as a substring, which grounds coverage but not a claim "
            "(#592): %s",
            seam or "unnamed-seam",
            len(refused),
            refused,
        )
    return out, changed


def refresh_ledger_against_vault(
    keyword_ledger: list[dict[str, Any]] | None,
    profile_json: dict[str, Any] | None,
    *,
    seam: str = "",
) -> tuple[list[dict[str, Any]], bool]:
    """THE persisted-ledger-vs-current-vault refresh (#592, ADR-048 amended).

    A ledger row is a statement about the vault *as it stood when the analysis
    ran*. The vault keeps moving after that — a CV import, a testimony intake,
    an interview turn, ``submit_claims`` — and nothing re-derives the ledger on
    the generation path. The delivered consequence is that the CV/letter writer
    receives a ``DO NOT CLAIM`` list contradicting the very profile it is handed,
    and the reviewer's check 6(b) then enforces the contradiction as a BLOCKING
    fabrication finding against the candidate's own words.

    **Measured, not asserted.** Over every captured gap-classification call
    (1608 calls, 7497 ``gap`` rows) the classifier returns ``gap`` against a term
    the same prompt's profile carries in **9 rows (0.12 %)**, and all nine are
    true gaps — six are candidate denials, three are a different sense of an
    English common noun ("the quality and reliability of a LIMS" against a JD's
    "AI reliability"). The classifier is not the defect. At the DELIVERY point
    the number is different: of **4119** forbidden-term instances across **932**
    captured writer prompts, **30 (0.73 %)** are carried by the same prompt's own
    non-metadata vault text, and **10 of those 30** are also on the denial rail
    (correctly forbidden — see the floor below). The residue is staleness.

    Pinned to one captured pair: at gap-analysis time
    (``backend/logs/llm/2026-08-24.jsonl`` rec 18, 16:09 UTC) the Anna-Bauer
    vault's two work entries carried **zero** responsibilities and **zero**
    achievements, so ``REST APIs``/``microservices``/``backend``/``Kubernetes``
    were genuinely absent and every ``gap`` verdict was right. By CV-writing time
    (``2026-08-25.jsonl`` rec 4, 17:11 UTC) the same profile carried 2+2 and 2+1
    bullets naming all four — and the DO-NOT-CLAIM block still forbade them.

    This function is **reuse, not a new mechanism** (ADR-066 clause 2): the
    whole of it is :func:`reevaluate_gap_ledger_against_vault`, which
    ``services/session.py`` has run at interview start since #274/#284/#273. It
    upgrades a still-open ``gap`` row ONLY when a real vault text node contains
    one of its surface forms, and cites that node verbatim as the new evidence.
    Denial-testimony text is stripped from its corpus before flattening, and
    ``is_denied_concept`` is checked independently as a second floor, so a
    concept the candidate denied is never lifted however the vault phrases it —
    which matters here, because 10 of the 30 measured delivery-point
    contradictions are terms that are ALSO on the denial rail. Skip-only: it
    never writes ``denied``, never demotes, and never invents evidence.

    **What this deliberately does NOT re-run: ADR-061/#318's affirmative
    invariant.** ``assert_claimable_backed`` is specified as running "at every
    ledger PERSIST seam" (its own docstring), and the seams this function serves
    are READS. Re-running it here would newly demote claimable rows whenever the
    vault SHRANK since the analysis — a real direction, but one no measurement in
    #592 asked for, and one that would silently change what every generation
    ships. That direction stays where ADR-061 put it: on the write paths
    (``gap.py`` build, the liability downgrade, the interview seam, the agent
    door). Recorded rather than assumed — see the report's open decisions.

    No new status value, no new judgement, no LLM call, and no flip this module
    did not already own: the fifth-status design of 2026-08-28 was refuted
    (ADR-062 clause 1 — "whether a negation attaches to a concept" is a
    judgement) and is not what this is.

    Returns ``(ledger, changed)``. Pure — the input list and its rows are never
    mutated. ``changed`` is the signal a persisting caller needs; a read-only
    caller may ignore it.
    """
    if not keyword_ledger or profile_json is None:
        return list(keyword_ledger or []), False
    before = [(e.get("concept"), e.get("status")) for e in keyword_ledger if isinstance(e, dict)]
    ledger, changed = reevaluate_gap_ledger_against_vault(keyword_ledger, profile_json)
    if changed:
        ledger, changed = _keep_whole_token_lifts(keyword_ledger, ledger, seam=seam)
    # D-12 (Hazelnut build 5): the one demotion this read seam owns — the
    # candidate's own "not reached yet" answer usually arrives AFTER the analysis
    # (the interview), so a stale claimable row would otherwise reach the writer.
    aimed = enforce_title_stance(enforce_aim_only_stance(ledger, profile_json), profile_json)
    if any(a is not b for a, b in zip(aimed, ledger)):
        ledger, changed = aimed, True
    # Sorbet WP-Q7: the posting-word-only stamp, re-derived against today's vault
    # on every read — a word the person has since used in their own text is theirs.
    stamped = stamp_posting_word_only(ledger, profile_json)
    if any(a is not b for a, b in zip(stamped, ledger)):
        ledger, changed = stamped, True
    if changed:
        after = [(e.get("concept"), e.get("status")) for e in ledger if isinstance(e, dict)]
        moved = [
            f"{c}: {s0} -> {s1}"
            for (c, s0), (_c1, s1) in zip(before, after, strict=False)
            if s0 != s1
        ]
        logger.info("refresh_ledger_against_vault[%s]: the persisted ledger disagreed with the "
            "current vault — %d row(s) re-derived (#592)",
            seam or "unnamed-seam",
            len(moved),
        )
        clog.debug(
            "refresh_ledger_against_vault[%s]: the persisted ledger disagreed with the "
            "current vault — %d row(s) re-derived (#592): %s",
            seam or "unnamed-seam",
            len(moved),
            moved,
        )
    return ledger, changed


async def refresh_persist_and_rescore(
    gap_analysis: Any,
    profile_json: dict[str, Any] | None,
    db: Any,
    *,
    seam: str,
) -> list[dict[str, Any]]:
    """ADR-048 amended 2026-09-05 (#670, founder ruling 9): the document-facing READ
    seams persist the refreshed ledger and re-score it.

    #592 made :func:`refresh_ledger_against_vault` run at the four document-facing
    reads and deliberately left them READ-ONLY, which left a divergence its own report
    recorded: a generated document sees the current vault while the persisted row — and
    with it the match score, the Gaps screen and the interview routing — still sees the
    old one. **Ruling: persist.** The convergence is worth a moving score; the candidate
    is shown a score that matches the document they are about to receive.

    Three things happen here, and the second is the one the ruling adds:

    1. the #592 refresh (skip-only lifts of still-open ``gap`` rows the vault now
       backs — never a demotion, never invented evidence);
    2. **ADR-061 / #318's affirmative invariant, re-run at a READ.**
       :func:`refresh_ledger_against_vault`'s own docstring records why #592 did not:
       it is specified for PERSIST seams, and running it at a read would newly demote
       claimable rows whenever the vault SHRANK since the analysis. That direction is
       exactly what the ruling asks for — a vault that shrank is not caught before
       generation today — and it is why this function persists rather than returning a
       corrected copy: a demotion the caller sees and the row does not is the divergence
       one level down;
    3. the ADR-048 §5 re-score, written with the same fields ``gap.py``'s own persist
       seams write, so a score never disagrees with the ledger it was computed from.

    **The E037 PQ-#3 monotonic-up clamp is deliberately NOT applied here.** That clamp
    exists on the ``/gaps/refresh`` path because *adding evidence can only raise the
    score*; this seam can also REMOVE evidence, and clamping would show the candidate a
    number the document does not support. The ruling names the moving score as the price
    it accepts.

    Writes only when something actually changed, flushes rather than commits (the
    caller's transaction owns the boundary), and NEVER raises: a failed persist logs and
    returns the corrected ledger anyway, because the document must reflect the current
    vault whether or not the row could be updated.
    """
    ledger, changed = refresh_ledger_against_vault(
        (getattr(gap_analysis, "keyword_ledger", None) or []), profile_json, seam=seam
    )
    ledger, violations = assert_claimable_backed(ledger, profile_json, seam=seam)
    if not (changed or violations):
        return ledger
    try:
        from applire.services.match_score import compute_match_score_from_ledger

        # JSONB tracking gotcha (mirrors session.py and gap.py): `keyword_ledger` is a
        # plain _JSON column, not a MutableList — reassign the WHOLE list.
        gap_analysis.keyword_ledger = ledger
        scored = compute_match_score_from_ledger(ledger)
        gap_analysis.match_score = scored["match_score"]
        gap_analysis.category_a = scored["category_a"]
        gap_analysis.category_b = scored["category_b"]
        gap_analysis.category_c = scored["category_c"]
        gap_analysis.critical_gaps = scored["critical_gaps"]
        gap_analysis.minor_gaps = scored["minor_gaps"]
        gap_analysis.requirement_breakdown = scored["requirement_breakdown"]
        await db.flush()
        logger.info(
            "LEDGER_READ_SEAM_PERSISTED (#670, ADR-048 amended) seam=%s lifted=%s "
            "demoted=%d match_score=%s — the persisted row, the score and the "
            "delivered document now agree",
            seam,
            changed,
            len(violations),
            scored["match_score"],
        )
    except Exception as _exc:
        logger.error(
            "LEDGER_READ_SEAM_PERSIST_FAILED (#670) seam=%s — delivering the corrected "
            "ledger anyway; the document must reflect the current vault whether or not "
            "the row could be updated (%s)",
            seam, type(_exc).__name__,
        )
        clog.debug(
            "LEDGER_READ_SEAM_PERSIST_FAILED (#670) seam=%s — delivering the corrected "
            "ledger anyway; the document must reflect the current vault whether or not "
            "the row could be updated",
            seam, exc_info=True,
        )
    return ledger


# ── #525 — the coverage demand names the vault entry that OWNS the term ─────


def annotate_evidence_owners(
    keyword_ledger: list[dict[str, Any]] | None,
    profile_json: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Stamp ``evidence_owners`` — the position(s) whose vault evidence carries
    this concept (#525).

    The coverage block hands the reviewer a term plus a bare evidence sentence
    and demands the term be surfaced. Nothing in that demand says which employer
    the term belongs to, so a corrector obeying it can weld the term onto the
    wrong position and satisfy every downstream check: 2026-08-11, a
    coverage-demanded ``SAP MM`` was welded onto Rasselstein when it belongs to
    Weberit, and the settle-time guard could not see it because
    ``load_bearing_fn`` stringifies the whole draft and counts FIGURES —
    ownership is not in its input at all.

    The identical question is already answered for FIGURES by
    ``services/letter_figure_guard.py::figure_ownership_facts``; #525's finding
    is that the ledger never threaded the same fact for TERMS. This is that
    fact, and it applies that module's own scope rules unchanged:

    * a term NO position owns — role-agnostic evidence (summary, skills,
      education, signature stories) or no vault hit at all — carries no field.
      Absent, not empty: "nobody owns it" is not a statement worth making, and
      would invite a reviewer to strip a legitimate claim;
    * the JUDGEMENT — which employer the sentence carrying the term is ABOUT —
      is deliberately not computed. It is what the reviewer is asked to make.

    ADR-062 clause 1 classification: **FACT**. Which position an evidence unit
    belongs to is settled by the profile's own structure
    (``EvidenceUnit.owner_ids``, US244/#196), not by reading prose for meaning.
    Matching is ``review_compliance.term_present`` — token-boundary, the same
    predicate ``pin_reach.pin_ledger_conflicts`` uses for the same question, and
    deliberately NOT ``surface_present``'s substring match ("REST" inside
    "restructuring") nor ``ground_skill_claim``'s ``skills_near_dupe`` fallback,
    whose threshold is calibrated for 2-5-token NAMES.

    Pure; returns new row dicts. Tolerant of ``None``/empty on both sides.
    """
    if not keyword_ledger or not profile_json:
        return list(keyword_ledger or [])
    try:
        from applire.services.letter_figure_guard import _owner_labels
        from applire.services.oracle.matchers.vault import build_vault_index
        from applire.services.review_compliance import term_present

        index = build_vault_index(exclude_unconfirmed(profile_json))
        labels = _owner_labels(profile_json)
    except Exception as exc:  # pragma: no cover - defensive, mirrors clause 5
        # Fail OPEN and loudly: no owner is stated, which is exactly the
        # pre-#525 behaviour. Never fail the ledger over an unindexable vault.
        logger.warning("annotate_evidence_owners: the vault could not be indexed (%s) — "
            "no ownership fact is stated for this ledger",
            type(exc).__name__,
        )
        clog.debug(
            "annotate_evidence_owners: the vault could not be indexed (%s: %s) — "
            "no ownership fact is stated for this ledger",
            type(exc).__name__,
            exc,
        )
        return list(keyword_ledger)

    # An OPTIMISATION, not a guard — mutation-verified: dropping this filter
    # changes no result, because a role-agnostic unit contributes an empty
    # `owner_ids` set and therefore no owner either way. It is kept because a
    # large vault's summary/skills/education units are the majority of the
    # index and `term_present` is not free. Do not read it as the mechanism that
    # keeps role-agnostic evidence out of the answer; that is `owner_ids` itself.
    owned_units = [u for u in index.units if u.owner_ids]
    # `owner_ids` is a frozenset, so the ORDER of a multi-owner unit is not
    # stable. The reviewer reads this list, and a list that reshuffles between
    # two runs of the same input reads as new information — emit it in the
    # profile's own work-experience order, which is the order every other
    # ownership surface uses.
    profile_order = [
        str(w.get("id")).strip()
        for w in ((profile_json or {}).get("work_experience") or [])
        if isinstance(w, dict) and isinstance(w.get("id"), str) and w.get("id", "").strip()
    ]
    out: list[dict[str, Any]] = []
    for entry in keyword_ledger:
        if not isinstance(entry, dict):
            out.append(entry)
            continue
        row = dict(entry)
        row.pop("evidence_owners", None)
        forms = [
            f
            for f in ([row.get("concept", "")] + list(row.get("surface_forms") or []))
            if isinstance(f, str) and f.strip()
        ]
        hit_ids: set[str] = set()
        for unit in owned_units:
            if any(term_present(f, unit.text) for f in forms):
                hit_ids |= set(unit.owner_ids)
        ordered = [i for i in profile_order if i in hit_ids]
        ordered += sorted(i for i in hit_ids if i not in profile_order)
        owners: list[str] = []
        for oid in ordered:
            label = labels.get(oid)
            if label and label not in owners:
                owners.append(label)
        if owners:
            row["evidence_owners"] = owners
        out.append(row)
    return out


# ── #260 — pre-generation keyword-liability check ───────────────────────────
# The inverse of #250 (which drops a JD-echo skill TAG with no vault tie at
# all): here the concept genuinely clears the ledger's OWN claimable
# classification (it may even be a literal vault hit) — the missing thing is
# specifically NARRATIVE depth. A hard-requirement keyword sitting only in a
# bare skills-list entry, with no bullet/achievement/signature-story anywhere
# to substantiate it, will still be echoed by the generator (it's claimable)
# but reads as unsubstantiated to a human reviewer (run-4: "RAG appears once,
# as a skills-list keyword"). Deterministic — no new LLM pass; reuses THE
# shared presence predicate (ats_audit.surface_present) already used by
# `verified_missing_claimable`/`profile_literal_corpus`.
#
# Distinct vocabulary from #249's "related" state (TruthfulnessPanel.tsx):
# "related" reclassifies a POST-generation Oracle "unbacked" verdict on a
# claim that already shipped, when the ledger's own (possibly adjacency-only)
# ADJACENCY evidence backs the same concept. This is a PRE-generation check
# on a different axis — LITERAL vault presence (claimable/narrative_backed)
# vs NARRATIVE depth (challenge/mechanism/outcome, a bullet, an achievement)
# — and never touches the Oracle verdict taxonomy or #249's frontend states.
# The two are orthogonal and additive: a concept can be #249-"related" AND
# #260-"liability" at once without contradiction (see
# test_ats_audit.py::test_249_related_and_260_liability_are_orthogonal).

_NARRATIVE_EXPERIENCE_FIELDS = ("work_experience", "projects", "volunteer_activities")
_NARRATIVE_STORY_FIELDS = ("title", "challenge", "mechanism", "outcome", "benchmark")


def _narrative_texts(profile_json: dict[str, Any] | None) -> list[str]:
    """Every narrative-bearing string in the vault (#260): work/project/
    volunteer responsibilities + achievements, and signature-story fields
    (ADR-055, challenge/mechanism/outcome/benchmark/title). Deliberately
    EXCLUDES the bare skills list, technologies[], and the professional
    summary — a skill entry alone, or a one-line elevator pitch, is not a
    story. ``None``/malformed-shape tolerant.
    """
    if not profile_json:
        return []
    texts: list[str] = []
    for field in _NARRATIVE_EXPERIENCE_FIELDS:
        for entry in profile_json.get(field) or []:
            if not isinstance(entry, dict):
                continue
            texts.extend(s for s in (entry.get("responsibilities") or []) if isinstance(s, str))
            texts.extend(s for s in (entry.get("achievements") or []) if isinstance(s, str))
    for story in profile_json.get("signature_stories") or []:
        if not isinstance(story, dict):
            continue
        for field in _NARRATIVE_STORY_FIELDS:
            v = story.get(field)
            if isinstance(v, str):
                texts.append(v)
    return texts


def profile_narrative_corpus(profile_json: dict[str, Any] | None) -> str:
    """The vault's NARRATIVE-bearing text only, flattened + normalised (#260).

    Narrower than :func:`profile_literal_corpus` (which is the WHOLE profile,
    used by the denial floor) — this scopes to the fields a human reviewer
    would recognise as "a story", so a bare skills-list/technologies[] entry
    can never count as its own narrative evidence.
    """
    if not profile_json:
        return ""
    from applire.services.ats_audit import _norm as ats_norm

    return ats_norm(" ".join(_narrative_texts(profile_json)))


def _annotate_narrative_backed(
    ledger: list[dict[str, Any]],
    profile_json: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Stamp every ledger entry with ``narrative_backed`` (#260).

    ``profile_json is None`` (the argument omitted entirely) reproduces the
    pre-#260 behaviour exactly — ``narrative_backed = True`` for every entry,
    so no caller that has no profile on hand ever raises a false liability
    signal. A profile that IS given but genuinely carries no narrative text
    is the honest opposite: every entry comes back unbacked. Runs as a final
    pass over the fully-built ledger so it never has to special-case the
    duplicate-collapse / gap-stance / denial-stance orderings above.

    ADR-100 amended 2026-11-04 (WP4, Interview #787) — two arms, like the
    affirmative floor: **(i)** the literal one above (a cheap positive), **or
    (ii)** the row's ``backing.quote`` resolves, by :func:`_verified_backing_path`
    (``quote_in_vault`` plus the floor's denial and aim stances), in a NARRATIVE
    unit — a responsibility or achievement of a position, project or
    volunteering entry, or a signature-story field, the exact field set
    :func:`_narrative_texts` reads. (ii) is a Fact: the span exists verbatim in
    one unit and the unit's path names its kind. Whether the span SHOWS the
    requirement stays the classifier's judgement (ADR-100 cl. 5). Measured on
    the 11-04 E2E tier (German vault, English posting): six interviewed rows
    were `direct` with a German quote in a responsibility and still read as
    liabilities — never `covered` on their clusters (ADR-089 A-1), and "Team
    leadership" became an interview topic of its own.
    """
    if profile_json is None:
        return [{**e, "narrative_backed": True} for e in ledger]

    from applire.services.ats_audit import surface_present

    corpus = profile_narrative_corpus(profile_json)
    quote_arm = _narrative_quote_arm(profile_json) if any(
        isinstance(e.get("backing"), dict) for e in ledger
    ) else None
    out: list[dict[str, Any]] = []
    for e in ledger:
        forms = list(e.get("surface_forms") or [e.get("concept", "")])
        if e.get("concept"):
            forms.append(e["concept"])
        backed = bool(corpus) and any(surface_present(f, corpus) for f in forms)
        if not backed and quote_arm is not None:
            backed = quote_arm(e)
        out.append({**e, "narrative_backed": backed})
    return out


#: The vault-index unit paths that are NARRATIVE (#260): the field set
#: :func:`_narrative_texts` reads, as ``build_vault_index`` names its units.
_NARRATIVE_UNIT_PATH = re.compile(
    r"^(?:(?:work_experience|projects|volunteer_activities)\[\d+\]\.(?:responsibilities|achievements)\[\d+\]"
    r"|signature_stories\[\d+\]\.(?:title|challenge|mechanism|outcome|benchmark))$"
)


def _narrative_quote_arm(profile_json: dict[str, Any]):
    """The quote arm of the narrative stamp (ADR-100 amended 2026-11-04): a
    predicate ``row -> bool`` over a vault index narrowed to NARRATIVE units, or
    ``None`` when the vault cannot be indexed (the literal arm alone decides —
    the pre-amendment behaviour, never a stronger claim)."""
    import types

    try:
        from applire.services.oracle.matchers.vault import build_vault_index

        index = build_vault_index(exclude_unconfirmed(profile_json))
    except Exception:  # noqa: BLE001 — a stamp, never a reason to fail a ledger build
        return None
    narrative = types.SimpleNamespace(
        units=[u for u in index.units if _NARRATIVE_UNIT_PATH.match(getattr(u, "path", "") or "")]
    )
    denials = [
        concept for concept, _level in _denied_concept_entries(
            ((profile_json or {}).get("metadata") or {}).get("denied_concepts")
        )
    ]
    corpus = denial_release_corpus(profile_json) or None
    from applire.services.prompt_view import aim_and_other_lines

    aims = aim_and_other_lines(profile_json)[0]

    def _arm(entry: dict[str, Any]) -> bool:
        if not isinstance(entry.get("backing"), dict):
            return False
        return _verified_backing_path(
            entry, narrative, denials=denials, corpus=corpus, aims=aims
        ) is not None

    return _arm


def keyword_liabilities(keyword_ledger: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The #260 liability slice: JD HARD-REQUIREMENT concepts that ARE
    claimable (will be echoed by the generator) but have NO narrative
    evidence anywhere in the vault.

    Scoped to ``required`` sources only — a nice-to-have bare keyword is
    never flagged (hard requirements only, per the run-4 finding). An
    honest-gap (non-claimable) entry is never a liability either: it will
    not be echoed as a strength in the first place. ``None``/empty tolerant.
    """
    return [
        e
        for e in (keyword_ledger or [])
        if e.get("claimable")
        and "required" in (e.get("sources") or [])
        and not e.get("narrative_backed", True)
    ]


def downgrade_ledger_for_concepts(
    keyword_ledger: list[dict[str, Any]] | None,
    concepts: list[str],
) -> tuple[list[dict[str, Any]], bool]:
    """Deterministically DOWNGRADE claimable entries to an honest gap (#260
    exit b — the candidate's own choice to DROP a keyword-liability concept
    rather than tell its story via ``resolve_gap``, exit a).

    Mirrors :func:`upgrade_ledger_for_concepts`'s shape/guarantees, run in
    reverse: only CLAIMABLE entries whose concept normalize-matches are
    touched; every other entry copies through untouched. Never invents or
    removes an entry — an unmatched/reworded concept simply no-ops. The
    generator's existing claimable/forbidden split
    (:func:`split_ledger_for_prompt`) then treats the downgraded concept as
    a DO-NOT-CLAIM honest gap on the next generation — never a silent echo
    of a keyword the candidate chose not to substantiate.
    """
    if not keyword_ledger or not concepts:
        return list(keyword_ledger or []), False
    concept_norms = [_norm(c) for c in concepts if _norm(c)]
    if not concept_norms:
        return list(keyword_ledger), False

    new_ledger: list[dict[str, Any]] = []
    changed = False
    for entry in keyword_ledger:
        e = dict(entry)
        concept_norm = _norm(e.get("concept", ""))
        if (
            e.get("claimable")
            and concept_norm
            and any(_matches(concept_norm, cn) for cn in concept_norms)
        ):
            e["claimable"] = False
            e["status"] = "gap"
            e["evidence"] = ""
            # ADR-048 amended 2026-08-13 (#526): the row is leaving the claimable
            # adjacent-partial shape, so the adjacency pointer leaves with it. It
            # means "the candidate does not have this term, they have that one
            # instead" — a statement the candidate has just declined to make.
            # Left standing, `render_unaddressed_hard_requirements_block` reads it
            # unconditionally and tells the letter writer to give prominence to
            # the very capability that was dropped.
            e.pop("adjacent_evidence", None)
            # No longer claimable — moot either way, but keep the flag honest
            # so a re-read never re-flags a concept the candidate just dropped.
            e["narrative_backed"] = True
            changed = True
        new_ledger.append(e)
    return new_ledger, changed


def _is_denial_receipt_change(change: Any) -> bool:
    """Is this ``FieldChange`` the durable receipt of a denial (#231)?

    Written exclusively by
    :func:`applire.services.profile.reconcile.stance.record_denials` —
    ``section == "metadata"`` and ``field == "denied_concepts"``, whatever
    the ``action``/wording (the "Noted limit: …" / "Re-confirmed limit: …"
    rationale is descriptive, not the identifying shape).

    The retraction written with it is one too: an entry's ``status`` set to ``denied``
    (a skill: ``reconcile/apply.py`` and ``profile/commit.py``, "Retracted: X marked denied — the
    candidate stated they have no experience with 'X' …"). Its text is the same
    testimony; left in, it was the first vault string naming the skill and became the
    cited evidence of a row lifted on that skill (Sorbet gate-blockers, delivery run 3).
    """
    if not isinstance(change, dict):
        return False
    if change.get("section") == "metadata" and change.get("field") == "denied_concepts":
        return True
    return change.get("field") == "status" and change.get("new_value") == "denied"


#: Metadata keys whose text is a denial's testimony or the system's own question
#: about one, never positive vault content (D-4 / MD6-10, Hazelnut build 6):
#: ``denied_concepts`` (live denials), ``withdrawn_denials`` (denials the
#: candidate took back — the statement is the SAME testimony, it does not turn
#: into evidence by being withdrawn), ``pending_confirmations`` (the questions
#: the system parks, which restate the concepts they ask about) and
#: ``denial_scope_answered`` (the answered questions' ``<denial>|<term>`` keys).
_DENIAL_TEXT_METADATA_KEYS: tuple[str, ...] = (
    "denied_concepts",
    "withdrawn_denials",
    "pending_confirmations",
    "denial_scope_answered",
    # #856 — the answered no-figure questions' keys (they restate the question).
    "no_figure_answered",
    # GB-22 — the denial-check answered keys and history records: a confirmed
    # no keeps the removed technology and the profile's quote for the restore,
    # which must never affirm the item it denied.
    "denial_check_answered",
    "denial_checks",
)


def _is_question_receipt_change(change: Any) -> bool:
    """Is this ``FieldChange`` the receipt of a resolved confirmation question?

    Written by ``reconcile.apply._apply_resolve_confirmation``:
    ``section == "metadata"``, ``field == "pending_confirmations"``,
    ``old_value`` = the question the SYSTEM wrote, ``new_value`` = the option
    the candidate picked from the system's menu. Neither is vault content (a
    paraphrase is not a source, ADR-061/048 amended): the A-1 heal question
    says "zu Microsoft Azure … noch nichts steht", and its receipt outlives the
    question. Whatever the answer changed lands as its own receipt elsewhere."""
    return (
        isinstance(change, dict)
        and change.get("section") == "metadata"
        and change.get("field") == "pending_confirmations"
    )


def _strip_denial_text(profile_json: dict[str, Any]) -> dict[str, Any]:
    """Filtered copy of ``profile_json`` with denial-testimony text removed
    (wave-6, #270-adjacent).

    The affirmation corpus (:func:`profile_literal_corpus`) must be built
    from POSITIVE vault content only — a concept can never be "independently
    affirmed" by the text of its own denial. Removes:

    * ``metadata.denied_concepts`` entirely — both the ``concept`` label and
      the verbatim ``statement`` (you cannot deny embeddings without writing
      the word "embeddings", and the *statement* is free testimony prose, not
      just the concept phrase ``_independently_affirmed`` already blanks).
    * ``metadata.withdrawn_denials`` exactly the same way (D-4 / MD6-10,
      Hazelnut build 6): a withdrawn denial keeps its verbatim statement for
      the history, and withdrawing it revokes the "no" without turning the
      words into a "yes". Left in, a withdrawn R2-2 chip clause ("…, aber zu
      Microsoft Azure steht in meinem Profil noch nichts") verified
      ``Microsoft Azure`` as ADJACENT vault material in
      :func:`assert_claimable_backed`, and would literally ground the term
      for every other coverage reader.
    * ``metadata.pending_confirmations`` and ``denial_scope_answered`` — the
      system's own questions (and answered-question keys), which restate the
      concepts they ask about (see :data:`_DENIAL_TEXT_METADATA_KEYS`).
    * ``metadata.enrichment_history[].changes`` entries that ARE a denial
      receipt (see :func:`_is_denial_receipt_change`) — the durable audit
      trail carries the same concept text (``new_value``/``old_value``) plus
      the "Noted limit: …" rationale — or the receipt of a resolved question
      (:func:`_is_question_receipt_change`), which restates the question.

    Every other field — including every OTHER enrichment-history change —
    passes through untouched, so a genuinely evidenced broad concept
    elsewhere in the vault still independently affirms (#249). Tolerant of
    ``None``/malformed shapes at every level (denial testimony may be absent,
    or the section may not even be a dict).
    """
    if not isinstance(profile_json, dict):
        return profile_json
    metadata = profile_json.get("metadata")
    if not isinstance(metadata, dict):
        return profile_json

    filtered_metadata = dict(metadata)
    for key in _DENIAL_TEXT_METADATA_KEYS:
        filtered_metadata.pop(key, None)

    history = metadata.get("enrichment_history")
    if isinstance(history, list):
        new_history: list[Any] = []
        for record in history:
            if not isinstance(record, dict):
                new_history.append(record)
                continue
            changes = record.get("changes")
            if not isinstance(changes, list):
                new_history.append(record)
                continue
            kept = [
                c
                for c in changes
                if not _is_denial_receipt_change(c) and not _is_question_receipt_change(c)
            ]
            new_history.append(record if kept == changes else {**record, "changes": kept})
        filtered_metadata["enrichment_history"] = new_history

    return {**profile_json, "metadata": filtered_metadata}


_MIN_ADJACENT_MATERIAL_CHARS = 25


def verified_adjacent_material(evidence: str | None, corpus: str | None) -> str:
    """The part of a demoted row's ``evidence`` the VAULT itself carries, verbatim.

    ADR-074 amended 2026-08-13 (PO ruling, on captured-call replay evidence).
    When :func:`assert_claimable_backed` demotes a row for
    ``no_vault_evidence_unit``, the reason is always the same: the vault says the
    same thing in **different words**. Discarding the classifier's cited material
    along with the claim throws away the only honest positioning the letter could
    have used — the replay's ``Investitionsverantwortung`` case, where the vault
    holds *"Vorlage und Umsetzung von Investitionsentscheidungen im Rahmen der
    Industrie-4.0-Roadmap"* and German compounding is the entire reason
    ``ground_skill_claim`` (whole-token, no morphological decomposition) cannot
    reach it.

    **The model's paraphrase is not evidence; the vault's own sentence is.** So
    the evidence is split into its segments and only those appearing VERBATIM in
    ``corpus`` (normalised) survive — the ADR-070 attested-quote discipline
    applied one layer up, and a FACT under ADR-062 clause 1 (literal containment,
    never a reading of meaning). Returns ``""`` when nothing verifies, which
    leaves the row an ADR-074 Restfall: telling the candidate we hold nothing
    beats handing the writer a sentence the vault cannot back.
    """
    text = (evidence or "").strip()
    if not text or not corpus:
        return ""
    # THE SAME normaliser :func:`profile_literal_corpus` built the corpus with.
    # Using this module's `_norm` here instead silently fails every comparison:
    # it keeps hyphens ("industrie-4.0-roadmap") where the corpus has spaces
    # ("industrie 4.0 roadmap"), so the check returns "" for material that IS in
    # the vault — a control that cannot fire, found by running it.
    from applire.services.ats_audit import _norm as ats_norm

    corpus_norm = ats_norm(corpus)
    if not corpus_norm:
        return ""
    # The LONGEST word-aligned span of the evidence the corpus carries verbatim,
    # not a split on punctuation. Splitting was the first implementation and it
    # failed on the captured replay: the classifier separated its two citations
    # with a COMMA ("… Industrie-4.0-Roadmap, Investitionsvorlage für …"), so the
    # whole string was one segment and nothing verified. Punctuation is the
    # model's choice; span length is a property of the vault.
    words = text.split()
    best = ""
    for start in range(len(words)):
        for end in range(len(words), start, -1):
            if end - start < 3:
                break
            span = " ".join(words[start:end]).strip().rstrip(".,;:").strip()
            # A fragment too short to be a claim is not material — it is a word
            # that happens to occur somewhere in a large corpus.
            if len(span) < _MIN_ADJACENT_MATERIAL_CHARS or len(span) <= len(best):
                break
            if ats_norm(span) in corpus_norm:
                best = span
                break
    return best


def profile_literal_corpus(profile_json: dict[str, Any] | None) -> str:
    """The vault's OWN literal text, flattened + normalised (#249 run-4,
    2026-07-24) — POSITIVE content only (wave-6, denial testimony excluded).

    Reuses :func:`_draft_strings` (already the shared flattener the US213
    verified-coverage check scans a DRAFT document with — any dict of
    arbitrary shape) against the PROFILE instead, so the SAME flattening
    logic backs both instruments. It fed ``_enforce_denial_stance``'s
    independent-affirmation check until #480 §7.5(a) (2026-08-09) — see the
    note below; the coverage question it answers today is "does the vault
    literally carry this term anywhere at all".

    Wave-6 fix: ``metadata.denied_concepts`` and denial-receipt
    enrichment-history changes are stripped BEFORE flattening
    (:func:`_strip_denial_text`) — a denial's own verbatim statement/receipt
    must never "independently affirm" the very concept it denies (a live
    vault's testimony recording a denial of "hands-on embedding model
    configuration" necessarily contains the word "embeddings", and that word
    survived into the corpus verbatim, defeating the ADR-059 denial floor).
    ``None``/empty tolerant.

    **This is the COVERAGE corpus, not the release corpus** (ADR-059 amended
    2026-08-09, #480 §7.5(a)). Its callers — ``services/cv.py`` and
    ``services/cover_letter.py``'s ``present_unsupported`` consistency guards
    and ``services/cv_diff.py``'s US147 pre-download diff — all ask "is this
    term literally grounded in the vault", which is a coverage question and
    rightly reads the whole vault. What may RELEASE a persisted denial is a
    different and much narrower question, answered by
    :func:`applire.services.profile.reconcile.stance.denial_release_corpus`;
    this function no longer feeds that predicate at any site. A denied term's
    own statement text must not count as grounding for the coverage callers
    either, so the exclusion applies unconditionally; no parameter added.
    """
    if not profile_json:
        return ""
    from applire.services.ats_audit import _norm as ats_norm

    return ats_norm(" ".join(_draft_strings(
        _strip_unclaimable(_strip_denial_text(_strip_system_metadata(profile_json)))
    )))


def _strip_system_metadata(profile_json: dict[str, Any]) -> dict[str, Any]:
    """783:247 (Hazelnut build 8, SF-VAULT.28): the coverage corpus without the
    vault's bookkeeping — parked conflicts (an UNACCEPTED incoming value),
    aspiration and identity verdicts, kept-separate pairs, counters and dates.
    No writer ever sees them (``prompt_view.PROMPT_EXCLUDED_METADATA_KEYS``, the
    ONE classification, ADR-078 cl. 3), so they cannot make a term "literally in
    the vault" either. The enrichment trail is the exception: it is filtered
    receipt by receipt (:func:`_strip_denial_text`, :func:`_strip_unclaimable`),
    because an accepted write's receipt restates content the vault carries."""
    from applire.services.prompt_view import PROMPT_EXCLUDED_METADATA_KEYS, drop_confirmations_everywhere

    if not isinstance(profile_json, dict):
        return profile_json
    # Sorbet WP-Q10: a confirmation's posting label is not the person's text —
    # neither on the skill nor in the receipt of the write that added it.
    profile_json = drop_confirmations_everywhere(profile_json)
    metadata = profile_json.get("metadata")
    if not isinstance(metadata, dict):
        return profile_json
    drop = PROMPT_EXCLUDED_METADATA_KEYS - {"enrichment_history"}
    if not (drop & metadata.keys()):
        return profile_json
    return {**profile_json, "metadata": {k: v for k, v in metadata.items() if k not in drop}}


#: The entity sections ADR-061 cl. 3 gives a status (``entry_is_claimable``).
_STATUS_SECTIONS = ("skills", "languages", "certifications")


def _entry_label(entry: Any) -> str:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        for key in ("name", "language"):
            v = entry.get(key)
            if isinstance(v, str):
                return v
    return ""


def _removed_entries(history: list[Any]) -> tuple[set[str], set[str]]:
    """Ids and lowercased names of the status-section entries a receipt REMOVED
    (790:62): ``action == "removed"`` with the entry dict as ``old_value`` (a
    removed alias string is not an entry). Facts over the trail. An entry
    re-added under the same name is still grounded by its live entry, which
    the corpus reads directly; only receipts are dropped here."""
    ids: set[str] = set()
    names: set[str] = set()
    for record in history:
        changes = record.get("changes") if isinstance(record, dict) else None
        for change in changes if isinstance(changes, list) else []:
            if not isinstance(change, dict) or change.get("action") != "removed":
                continue
            old = change.get("old_value")
            if change.get("section") not in _STATUS_SECTIONS or not isinstance(old, dict):
                continue
            if isinstance(old.get("id"), str) and old["id"]:
                ids.add(old["id"])
            label = _entry_label(old).strip().lower()
            if label:
                names.add(label)
    return ids, names


def _strip_unclaimable(profile_json: dict[str, Any]) -> dict[str, Any]:
    """Build-2 adversarial F-A (ruling R3-a, R3-1 precedent ADR-061 cl. 3): the
    coverage corpus without the vault's UNCLAIMABLE entries and the receipts
    that wrote them.

    The corpus decides "a keyword the vault literally carries is never
    unsupported". An ``unconfirmed`` entry backs nothing and a ``denied`` one was
    retracted (ADR-061 cl. 3 + amendment 2026-08-08), so neither may make that
    decision — the same ``exclude_unconfirmed`` the Oracle's index now reads
    (ADR-066: one predicate). The entity's add/rename receipt in
    ``metadata.enrichment_history`` restates its name verbatim, so a change on
    a status section naming a now-unclaimable entry (by id, else by name) is
    dropped too; every other receipt passes untouched."""
    if not isinstance(profile_json, dict):
        return profile_json
    out = exclude_unconfirmed(profile_json)
    ids: set[str] = set()
    names: set[str] = set()
    for section in _STATUS_SECTIONS:
        for e in profile_json.get(section) or []:
            if entry_is_claimable(e):
                continue
            if isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"]:
                ids.add(e["id"])
            label = _entry_label(e).strip().lower()
            if label:
                names.add(label)
    metadata = out.get("metadata")
    history = metadata.get("enrichment_history") if isinstance(metadata, dict) else None
    if not isinstance(history, list):
        return out
    # 790:62 (Hazelnut build 8): an entry the candidate REMOVED is no longer in
    # the section at all, so the loop above never sees it — yet its add receipt
    # still restates its name verbatim and grounded it literally. An entry is
    # gone when a status-section receipt removed it (``action == "removed"``,
    # the entry dict as ``old_value``); a re-add under the same name is
    # grounded by its live entry, never by a receipt.
    removed_ids, removed_names = _removed_entries(history)
    ids |= removed_ids
    names |= removed_names
    if not ids and not names:
        return out

    def _names_unclaimable(change: Any) -> bool:
        if not isinstance(change, dict) or change.get("section") not in _STATUS_SECTIONS:
            return False
        for v in (change.get("new_value"), change.get("old_value")):
            if isinstance(v, dict) and v.get("id") in ids:
                return True
        labels = [change.get("field"), _entry_label(change.get("new_value"))]
        return any(isinstance(x, str) and x.strip().lower() in names for x in labels)

    new_history: list[Any] = []
    for record in history:
        changes = record.get("changes") if isinstance(record, dict) else None
        if not isinstance(changes, list):
            new_history.append(record)
            continue
        kept = [c for c in changes if not _names_unclaimable(c)]
        new_history.append(record if kept == changes else {**record, "changes": kept})
    return {**out, "metadata": {**metadata, "enrichment_history": new_history}}


# ── #318 / ADR-061 — THE affirmative invariant ──────────────────────────────

#: Why a claimable row failed the invariant. Ordered by precedence below:
#: polarity is decided before evidence, and evidence before vault backing
#: (ADR-059 amended 2026-07-27 clause 3 — polarity precedes; #352).
_HEAL_TO_DENIED = frozenset({"denied_evidence", "denied_concept"})


def _claimable_backing_violation(
    entry: dict[str, Any],
    denials: list[str],
    vault_corpus: str | None,
    vault_index: Any,
    aims: list[str] | tuple[str, ...] = (),
) -> str | None:
    """The invariant's predicate for ONE claimable row — ``None`` when the row
    is backed, otherwise the reason string (see :data:`_HEAL_TO_DENIED`).

    Every clause is a FACT under ADR-062 clause 1: a status-enum read, an
    emptiness test, a string comparison against the one spelled sentinel, a
    match against the model's own declared denials, and set membership over
    the vault's evidence units. Nothing here reads prose for meaning, and
    nothing re-judges the classifier's ``direct``/``partial`` call.
    """
    concept = entry.get("concept", "")
    forms = [f for f in (entry.get("surface_forms") or []) if isinstance(f, str) and f.strip()]
    probes = list(dict.fromkeys(([concept] if concept else []) + forms))

    # 1 — polarity first (ADR-059 am. clause 3, #352): a denial outranks every
    # affirmative signal, so it is decided before anything else is looked at.
    evidence = (entry.get("evidence") or "").strip()
    if evidence == DENIED_EVIDENCE:
        return "denied_evidence"
    # #821 (G-1): only a denial that NAMES the row (declared match) is a
    # polarity violation; containment in a denied compound no longer is.
    if denials and probes and any(declared_denial_matches(p, denials) for p in probes):
        return "denied_concept"

    # 2 — the row's own coherence.
    if entry.get("status") not in {"direct", "partial"}:
        return "status_not_claimable"
    if not evidence:
        return "no_evidence"

    # 3 — the named exemptions (ADR-069 / ADR-048 am. 2026-07-27). Both are row
    # shapes whose concept is NOT a claim about the vault: a scope entry's
    # concept is a synthesised label carrying the JD's own figure, and a
    # positioning-only entry explicitly means "the candidate does NOT have this
    # term". Demanding a vault evidence unit for either contradicts the row's
    # own definition; both remain subject to clauses 1 and 2 above.
    if is_scope_entry(entry) or is_positioning_only(entry):
        return None

    # 4 — the affirmative floor: at least one vault evidence unit resolves this
    # concept. THE Oracle's own predicate (ADR-066 clause 2 — one logical
    # operation, one implementation), the same call the #219 selection guard
    # makes before putting a name on the page. A concept this cannot ground is
    # a concept the delivered document's own truthfulness report would mark
    # `unbacked`, so the ledger may not authorise it, however it was classified.
    if vault_index is None:
        return None
    from applire.services.oracle.matchers.grounding import ground_skill_claim

    if any(ground_skill_claim(p, vault_index) is not None for p in probes):
        return None
    # ADR-100 cl. 4 (ii) — the literal arm is a cheap POSITIVE, never the veto:
    # a miss falls through to the classifier's own verbatim vault span. "This
    # span exists in one claimable vault unit" is a Fact (ADR-062 cl. 1), and
    # language-neutral by construction; whether the span SUPPORTS the
    # requirement is the classifier's judgement, checked by the reviewers
    # (ADR-100 cl. 5). Founder UAT-3 (2026-11-04): five interview-answered rows
    # healed to `gap` here because the vault was German and the posting
    # English; the synthetic twin measured 0.20–0.68 against a truth of 0.80.
    if _verified_backing_path(entry, vault_index, denials=denials, corpus=vault_corpus, aims=aims) is not None:
        return None
    return "no_vault_evidence_unit"


def _verified_backing_path(
    entry: dict[str, Any],
    vault_index: Any,
    *,
    denials: list[str] | tuple[str, ...] = (),
    corpus: str | None = None,
    aims: list[str] | tuple[str, ...] = (),
) -> str | None:
    """The vault unit the row's ``backing.quote`` resolves in, or ``None``
    (ADR-100 cl. 3 — :func:`applire.services.citation.quote_in_vault`).

    Two stances outrank a quote, exactly as they outrank the literal arm
    (adversarial pass 2026-11-04, both reproduced on the branch):
    - cl. 7, a DENIAL: a quote naming a concept the candidate denied backs
      nothing. The row's own concept is matched against denials above; a
      cross-language concept ("supplier audits") would otherwise stand on a
      quote naming the denied "Lieferantenaudits". Fail-safe: the row heals to
      `gap`, never to `denied` — the denial is not of the row's own concept.
    - D-12, an AIM: no span of a ``not_yet_reached`` line backs anything, even
      where a description or responsibility repeats its words.
    """
    backing = entry.get("backing")
    if vault_index is None or not isinstance(backing, dict):
        return None
    quote = backing.get("quote")
    if denials and isinstance(quote, str) and is_denied_concept(quote, list(denials), corpus):
        return None
    from applire.services.citation import quote_in_vault

    return quote_in_vault(quote, getattr(vault_index, "units", None), exclude=aims)


#: ADR-100 cl. 6 — the floor's own provenance on a row it healed for want of a
#: verifiable vault quote (``unbacked`` key). Distinct from a classifier `gap`.
UNBACKED_NO_VERIFIABLE_QUOTE = "no_verifiable_quote"


def _stamp_backing(entry: dict[str, Any], vault_index: Any, **context: Any) -> dict[str, Any]:
    """A backed row leaves the floor with an honest ``backing`` (ADR-100 cl. 4):
    a quote that resolves is stamped with its unit path; a quote that does not
    resolve is dropped (the row was backed by the literal arm or is exempt —
    its unverified quote must not reach a reviewer as evidence). Re-resolved at
    every floor run, so an edited or deleted vault entry cannot leave a stale
    path behind. Pure; returns the input row unchanged when nothing moves."""
    backing = entry.get("backing")
    if vault_index is None or not isinstance(backing, dict):
        return entry
    path = _verified_backing_path(entry, vault_index, **context)
    if path is None:
        out = dict(entry)
        out.pop("backing", None)
        return out
    if backing.get("unit_path") == path:
        return entry
    return {**entry, "backing": {**backing, "unit_path": path}}


def assert_claimable_backed(
    keyword_ledger: list[dict[str, Any]] | None,
    profile_json: dict[str, Any] | None,
    *,
    seam: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """THE affirmative invariant of ADR-061, checked at every ledger PERSIST
    seam (#318): **a ``claimable`` row with no vault evidence must be
    impossible.**

    ADR-059's 2026-07-27 amendment made the NEGATIVE half explicit at every
    write seam — polarity is consulted before any status moves. This is its
    twin and, per #318, the one half of the doctrine that can be *asserted*
    rather than argued. Today the affirmative half is emergent: four seams
    (:func:`build_keyword_ledger`, :func:`upgrade_ledger_for_concepts`,
    :func:`reevaluate_gap_ledger_against_vault`, ``scope_requirements.
    build_scope_ledger_entries``) each apply their own local evidence rule, and
    nothing states the joint property or checks it on the row that is actually
    written.

    **The measured divergence (charter run #7 case 2, ``operations_marcus_de``,
    real provider).** The post-interview ledger gained ``MES`` and ``OEE`` as
    ``direct``/``claimable`` while the interview added *zero* skills to the
    vault — the ADR-046 stance guard had dropped the same turn's skill ops.
    Two seams read one turn and reached opposite conclusions, and nothing
    reconciled them. A CV writer acting on such a row produces a claim the
    Oracle must then mark ``unbacked``: **the pipeline generating its own
    truthfulness violation.** Run #7 case 1 is the other shape — eight denied
    concepts at ``status="direct", claimable=True`` with the candidate's own
    denial sentence stored as the backing evidence.

    **What it checks** (:func:`_claimable_backing_violation`), in precedence
    order — polarity, then coherence, then backing:

      1. ``denied_evidence`` — the row carries :data:`DENIED_EVIDENCE`;
      2. ``denied_concept`` — the concept matches a persisted denial, judged by
         ``is_denied_concept`` against :func:`profile_literal_corpus`: the SAME
         instrument ``_enforce_denial_stance`` and ``upgrade_ledger_for_
         concepts`` already share, never a fourth matcher;
      3. ``status_not_claimable`` — ``claimable`` set with a status that is not
         ``direct``/``partial``;
      4. ``no_evidence`` — empty/whitespace ``evidence``;
      5. ``no_vault_evidence_unit`` — no vault evidence unit resolves the
         concept or any surface form, via
         :func:`applire.services.oracle.matchers.grounding.ground_skill_claim`.

    **Why ``ground_skill_claim`` and not a new matcher.** It is the predicate
    the Oracle audits the finished document with, and #219 already converged the
    generator's *selection* side onto it for exactly this reason (ADR-066
    clause 2). Asking the same question one layer up is what makes the two
    instruments stop diverging; a second predicate here would recreate the
    defect in a new place. The vault is filtered through
    ``stance.exclude_unconfirmed`` first: ADR-061 clause 3 says an
    ``unconfirmed`` entry backs nothing.

    **The exemptions are the ones ADR-048/ADR-069 already name**, not new ones:
    :func:`is_scope_entry` (the concept is a synthesised label carrying the JD's
    own figure; its floor and citation check live in ``scope_requirements``) and
    :func:`is_positioning_only` (the row's *meaning* is "the candidate does NOT
    have this term" — demanding vault backing for it is the over-claim pressure
    ADR-059 clause 6 exists to remove). Both stay subject to the polarity and
    evidence clauses. ``profile_json is None`` makes the whole invariant vacuous
    — a caller with no vault on hand must never raise a false violation
    (mirrors :func:`_annotate_narrative_backed`).

    **HEAL, not raise — and never silent.** A violating row is downgraded:
    a polarity violation through :func:`_denied_row` — THE shared denied-write
    the rebuild floor and the upgrade seam also call, so the three cannot
    disagree (ADR-059 amended 2026-08-08 clause (b): this heal's "byte-identical
    to the rebuild" claim was already false — it never wrote ``denial_level``,
    which ``_enforce_denial_stance`` has always set) — and everything else to
    ``gap``/``""`` (byte-identical to what the builder writes for an
    unclassified expectation). A polarity violation reached only by CONTAINMENT
    heals through :func:`_floored_row` instead: the heal may not write testimony
    a rebuild of the same row would now refuse to write (#486). Both directions are
    away from claimable, which is ADR-040's never-claim-beats-claim direction.
    Raising was considered and rejected: this runs at a persist seam inside a
    live interview turn or gap analysis, so an exception would convert one bad
    row into a failed application-wide operation — trading a truthfulness
    defect for an availability defect, and leaving the caller no path that both
    keeps the good rows and drops the bad one. The gate criterion is "never
    deliver on a corrupt row", which downgrading satisfies exactly. Every heal
    logs at WARNING with the concept, the previous status and the reason, and
    the violation list is returned so a caller can surface it.

    Returns ``(healed_ledger, violations)``. ``violations`` is a list of
    ``{concept, status, reason}`` dicts — empty when the ledger is clean. Pure:
    the input list and its rows are never mutated. Deterministic, no LLM.
    """
    if not keyword_ledger:
        return [], []
    rows = list(keyword_ledger)
    if profile_json is None:
        return rows, []

    # ADR-061 clause 3 — an `unconfirmed` skill/language/certification cannot
    # back a CV bullet, a letter sentence or a `direct` ledger row, so it must
    # not count as an evidence unit here either.
    confirmed = exclude_unconfirmed(profile_json)
    # ADR-059 amended 2026-08-09 (#480 §7.5(a)) — site 3 of five, the path the
    # 2026-08-09 adversarial pass found: this heal's corpus is a FIFTH thread
    # into `_independently_affirmed`, and swapping four while leaving it would
    # recreate exactly the divergence the #486 amendment clause (b) documents.
    # The second SPLIT: `confirmed` fed both this corpus and `build_vault_index`
    # below. Only the polarity clause's corpus narrows — the affirmative floor
    # (clause 5) is a coverage question and keeps the whole confirmed vault, or
    # a claimable row grounded by a real bullet would be healed away.
    vault_corpus = denial_release_corpus(profile_json) or None
    # Only the affirmative floor needs the typed vault index, so only IT
    # degrades when the vault will not validate.
    try:
        from applire.services.oracle.matchers.vault import build_vault_index

        vault_index = build_vault_index(confirmed)
    except Exception as exc:
        # Fail OPEN on clause 5 ONLY, and loudly. Fail-closed would purge every
        # claimable row of a healthy ledger because one vault document would not
        # validate — a larger truthfulness loss than the check is worth, and not
        # recoverable from the candidate's side. Clauses 1-4 still run, so a
        # denial can never survive an unparseable vault. Never silent.
        vault_index = None
        logger.warning("assert_claimable_backed[%s]: the vault could not be indexed (%s) — "
            "the affirmative floor (clause 5) is UNCHECKED for this write; the "
            "polarity and evidence clauses still apply",
            seam or "unnamed-seam",
            type(exc).__name__,
        )
        clog.debug(
            "assert_claimable_backed[%s]: the vault could not be indexed (%s: %s) — "
            "the affirmative floor (clause 5) is UNCHECKED for this write; the "
            "polarity and evidence clauses still apply",
            seam or "unnamed-seam",
            type(exc).__name__,
            exc,
        )

    denial_entries = _denied_concept_entries(
        ((profile_json or {}).get("metadata") or {}).get("denied_concepts")
    )
    denials = [concept for concept, _level in denial_entries]
    from applire.services.prompt_view import aim_and_other_lines

    aims = aim_and_other_lines(profile_json)[0] if isinstance(profile_json, dict) else []

    healed: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []
    for entry in rows:
        if not isinstance(entry, dict) or not entry.get("claimable"):
            healed.append(entry)
            continue
        reason = _claimable_backing_violation(entry, denials, vault_corpus, vault_index, aims)
        if reason is None:
            healed.append(_stamp_backing(entry, vault_index, denials=denials, corpus=vault_corpus, aims=aims))
            continue
        was = entry.get("status")
        logger.warning("assert_claimable_backed[%s]: healed a claimable concept (was %r). "
            "ADR-061/#318: a claimable ledger row with no vault evidence is a "
            "truthfulness violation the pipeline would generate against itself.",
            seam or "unnamed-seam",
            label(was),
        )
        clog.debug(
            "assert_claimable_backed[%s]: healed claimable concept %r (was %r) — %s. "
            "ADR-061/#318: a claimable ledger row with no vault evidence is a "
            "truthfulness violation the pipeline would generate against itself.",
            seam or "unnamed-seam",
            entry.get("concept"),
            was,
            reason,
        )
        violations.append(
            {"concept": entry.get("concept", ""), "status": was, "reason": reason}
        )
        if reason in _HEAL_TO_DENIED:
            # ADR-059 amended 2026-08-08 clause (b) — ONE denied-write shape
            # for all three writers (:func:`_denied_row`), and the same
            # declared/containment split the floor makes: healing a
            # containment-only match to ``denied`` would write testimony a
            # rebuild of the very same row now refuses to write, which is the
            # instrument divergence this clause exists to close.
            level = _declared_denial_level(
                entry.get("concept", ""),
                [f for f in (entry.get("surface_forms") or []) if isinstance(f, str)],
                denial_entries,
            )
            if level is None and reason == "denied_evidence":
                # The row already CARRIES the denial marker (it was written by
                # a declared match at an earlier seam, or the denial has since
                # been revoked) — the incoherence is the ``claimable`` flag,
                # not the testimony. Keep the row's own level.
                level = entry.get("denial_level") if entry.get("denial_level") in (
                    "direct", "partial"
                ) else "direct"
            healed.append(
                _denied_row(
                    entry,
                    level,
                    _declared_denial_record(
                        entry.get("concept", ""),
                        [f for f in (entry.get("surface_forms") or []) if isinstance(f, str)],
                        denial_entries,
                    ),
                )
                if level is not None
                else _floored_row(entry)
            )
        else:
            # ADR-048 amended 2026-08-13 (#526): byte-identical to what the
            # builder writes for an unclassified expectation — which, since the
            # adjacency pointer is now an invariant of the claimable-partial
            # shape, means the pointer does not survive the heal either.
            gap_row = {**entry, "status": "gap", "claimable": False, "evidence": ""}
            gap_row.pop("adjacent_evidence", None)
            gap_row.pop("backing", None)  # its quote did not resolve: it backs nothing
            if reason == "no_vault_evidence_unit":
                # ADR-100 cl. 6 — rendered at its true strength: the classifier
                # may have judged this supported, but no span of the vault could
                # be checked. Not "absent from the profile". Read only by the
                # renderers; every branching reader keeps reading `status`.
                gap_row["unbacked"] = UNBACKED_NO_VERIFIABLE_QUOTE
            # ADR-074 amended 2026-08-13 — the ONE exception, and the line it
            # draws is deliberate: a pointer survives the demotion that is about
            # VOCABULARY (clause 5 — the vault says the same thing in other
            # words), never one that is about the candidate's own POSITION. A
            # denial, a containment floor and a declined liability all still
            # strip it, because promoting material there would argue with
            # something the candidate actually said. Verified verbatim against
            # the vault, so the model's paraphrase can never reach a writer.
            if reason == "no_vault_evidence_unit":
                material = verified_adjacent_material(
                    entry.get("evidence"), profile_literal_corpus(confirmed)
                )
                if material:
                    # ADR-061/ADR-074 amended 2026-10-22 (founder ruling G-1 = A,
                    # Hazelnut build 3 / WP-G): the vault says the same thing in
                    # its own words and the classifier cited them VERBATIM, so the
                    # requirement is met — only the JD's term is not the vault's.
                    # That is ADR-048's ADJACENT partial exactly: claimable, the
                    # writers promote the profile's wording and never the JD's term
                    # (`is_positioning_only`), half credit, "teilweise" — instead of
                    # an "offen" the candidate's own CV contradicts. Measured on the
                    # 12-run baseline matrix (luna): 9 healed core rows (Jahresab-
                    # schluss-Reporting, Management-Reporting, Backend engineering,
                    # Shift work, ...), 7 of them with verified material.
                    g1_row = {
                        **entry,
                        "status": "partial",
                        "claimable": True,
                        "evidence": material,
                        "adjacent_evidence": material,
                    }
                    # ADR-100 cl. 9: the legacy path — the row's own quote (if
                    # any) did not resolve, so it is not carried as a backing.
                    g1_row.pop("backing", None)
                    healed.append(g1_row)
                    logger.info("assert_claimable_backed[%s]: healed to an ADJACENT partial on "
                        "vault-verified material (ADR-061/074 amended 2026-10-22)",
                        seam or "unnamed-seam",
                    )
                    clog.debug(
                        "assert_claimable_backed[%s]: %r healed to an ADJACENT partial on "
                        "vault-verified material %r (ADR-061/074 amended 2026-10-22)",
                        seam or "unnamed-seam",
                        entry.get("concept"),
                        material,
                    )
                    continue
            healed.append(gap_row)
    return healed, violations


def build_keyword_ledger(
    classifications: list[dict[str, Any]],
    required_skills: list[str],
    nice_to_have_skills: list[str],
    keywords: list[str],
    *,
    denied_concepts: list[dict[str, Any]] | list[str] | None = None,
    profile_json: dict[str, Any] | None = None,
    previous_ledger: list[dict[str, Any]] | None = None,
    jd_text: str | None = None,
) -> list[dict[str, Any]]:
    """Build the Keyword Ledger from LLM classifications + the JD's own lists.

    Args:
        classifications: LLM output, one per concept:
            ``{concept, status, evidence, surface_forms?}``.
        required_skills / nice_to_have_skills / keywords: the JD's three lists.
        denied_concepts: the candidate's own testimony-denied concepts
            (``ProfileMetadata.denied_concepts``, #231) — applied as a final
            deterministic floor (``_enforce_denial_stance``) that the
            classifier's adjacency inference can never override. Accepts
            either the raw ``DeniedConcept`` dicts (carrying ``denial_level``,
            ADR-064) or a plain ``list[str]`` of concept tokens (treated as
            level ``"direct"``, back-compat).
        profile_json: the candidate's ``MasterProfile.profile_json`` (#249
            run-4) — flattened via :func:`profile_literal_corpus` and passed
            to the denial floor so a narrow denial cannot tar a broader term
            the vault independently, literally attests. ``None`` (the
            default) reproduces the pre-fix fail-closed behaviour exactly —
            back-compat for every caller that has no profile on hand.
        jd_text: the posting's own raw text (#415, ruling W-4). When given, each
            claimable entry gains a ``jd_phrase`` — the posting's own sentence
            naming that concept, VERBATIM (see :func:`jd_qualifying_phrase`), so
            the writer's input view can say WHICH evidence answers the
            requirement instead of only naming a coarse token. ``None`` (the
            default) reproduces the pre-#415 entries byte-for-byte: no key is
            added, so every existing caller, persisted row and published
            model-matrix fixture is untouched.
        previous_ledger: the SAME job's prior ``GapAnalysis.keyword_ledger``
            (SF-GAP.12, Nougat build-2 delivery-run 2026-09-11), when this
            build is a recompute rather than the first one. A fresh
            classification call is free to name a DIFFERENT (or narrower) set
            of ``surface_forms`` for the same concept than an earlier call
            did — the 2026-09-11 run reproduced the SF-GAP.10 bug's exact
            symptom this way: build 1 classified 'Produktion' with
            ``surface_forms=["Produktion", "Produktionsleiter", "Fertigung"]``
            (which released the containment-only denial via the vault's own
            attested "Produktionsleiter" role); a later recompute of the
            IDENTICAL concept, denial and vault classified it with
            ``["Produktion", "Fertigungsbereiche", "Fertigung"]`` instead —
            the releasing form simply absent from THIS call's own output —
            and the SAME (correct) containment-release logic, given only
            those forms, legitimately found nothing to release. Per concept
            (matched by :func:`_norm`), any surface form a previous build
            already carried is UNIONED into this build's own forms before the
            denial floor runs — a deterministic set union over two
            already-computed lists, never a second classifier call and never
            a new release rule. Monotonic and safe: a carried-forward form is
            still subject to the SAME :func:`containment_release_form`
            corpus check, so a stale/no-longer-attested form changes nothing.
            ``None`` (the default) reproduces the pre-fix behaviour exactly —
            back-compat for every caller with no prior ledger on hand (a
            first-ever build has none by construction).

    Returns:
        A list of ledger-entry dicts, each:
            ``{concept, surface_forms[], sources[], fit_weight, status,
               evidence, claimable, narrative_backed}``.
        ``claimable`` is ``status in {direct, partial}``, UNLESS the concept
        was explicitly denied (see ``denied_concepts`` above), which always
        wins. ``narrative_backed`` (#260) is whether the vault's narrative
        fields (work/project/volunteer responsibilities+achievements,
        signature stories) — NOT the bare skills list — substantiate the
        concept; ``True`` when ``profile_json`` is omitted (back-compat, no
        false liability signal without data to check).
    """
    # Authoritative JD expectation set: norm_key -> {"text", "sources"}.
    union: dict[str, dict[str, Any]] = {}
    for src, items in (
        ("required", required_skills or []),
        ("nice_to_have", nice_to_have_skills or []),
        ("keyword", keywords or []),
    ):
        for raw in items:
            key = _norm(raw)
            if not key:
                continue
            entry = union.setdefault(key, {"text": raw, "sources": set()})
            entry["sources"].add(src)

    # SF-GAP.12 — a prior build's own surface_forms per concept, keyed the
    # same way every other concept lookup in this module is (_norm). Read
    # once; a fresh classification call unions into this, it never replaces
    # it wholesale (see the ``previous_ledger`` docstring above).
    previous_forms_by_concept: dict[str, list[str]] = {}
    for prev in previous_ledger or []:
        if not isinstance(prev, dict):
            continue
        key = _norm(prev.get("concept", ""))
        if not key:
            continue
        forms = [
            f for f in (prev.get("surface_forms") or []) if isinstance(f, str) and f.strip()
        ]
        if forms:
            previous_forms_by_concept[key] = forms

    # Precompute each item's final surface-forms/probes once (concept + LLM
    # forms + SF-GAP.12 carry-forward) — reused below both to find each union
    # key's EXACT owner and to do the actual per-item matching, so the two
    # passes can never disagree on what an item's forms are.
    def _final_surface_forms(concept: str, item: dict[str, Any]) -> list[str]:
        forms = item.get("surface_forms") or [concept]
        carried = previous_forms_by_concept.get(_norm(concept))
        if carried:
            forms = list(dict.fromkeys([*forms, *carried]))
        return forms

    # #675 line 46 (match-score investigation) — a union key contributes its
    # fit_weight to AT MOST ONE ledger row, however many classification items'
    # surface forms substring-match it. Pre-fix, each classification item
    # summed sources over its OWN `matched_keys` independently, so a required
    # union key already carried by its own dedicated row (e.g.
    # "Budgetverantwortung") was credited AGAIN to a later, textually-similar
    # item (e.g. a "Budgetplanung" keyword item whose surface form is a
    # verbatim copy of the required text) — one real JD requirement spent
    # twice in n_total, and twice in earned_total when both were `direct`.
    #
    # A naive "first item in list order claims every key it touches" dedup
    # over-corrects: two GENUINELY DISTINCT required items can share a
    # substring (JD mock fixture: "Python" is a literal substring of the
    # separate required item "5+ years Python experience") without either
    # one being a paraphrase of the other. So a union key's credit goes to
    # its EXACT owner — the (first, by list order) item whose own concept or
    # a surface form norm-EQUALS that key — whenever one exists; only an
    # "orphan" key nothing exactly matches falls back to first-substring-
    # match-wins. This lets "Python" and "5+ years Python experience" each
    # keep their own dedicated key's credit while still stripping a
    # paraphrase's SUBSTRING-only claim on a key some other item owns
    # outright (Budgetplanung never exactly matches "Budgetverantwortung").
    #
    # ADR-089 E2E tier (2026-09-24) — among the exact owners, RANK decides
    # before list order: 0 = the item's own concept equals the key; 1 = a
    # surface form equals it and the item's concept is itself a substring
    # match of the key ("MES" owning "MES-Systeme"); 2 = only a surface form
    # equals it. A surface form is the model's matching aid, not the row's
    # identity. Measured on a real re-check: a broad `partial` row
    # ("Digitalisierung der Fertigung"), listed first with "Industrie 4.0" and
    # "MES-Systeme" among its forms, took three JD terms from the `direct`
    # rows that name them, and the score fell 74% → 70% with no requirement
    # weaker than before (the per-requirement merge keeps the fresh score
    # slot). Replay of the captured classification: 0.7024 → see the test.
    exact_owner: dict[str, int] = {}
    owner_rank: dict[str, int] = {}
    for idx, item in enumerate(classifications):
        concept = item.get("concept", "")
        concept_key = _norm(concept)
        if not concept_key:
            continue
        probes = {concept_key} | {
            _norm(sf) for sf in _final_surface_forms(concept, item)
        }
        for ukey in probes & union.keys():
            if ukey == concept_key:
                rank = 0
            elif _matches(concept_key, ukey):
                rank = 1
            else:
                rank = 2
            if ukey not in owner_rank or rank < owner_rank[ukey]:
                owner_rank[ukey] = rank
                exact_owner[ukey] = idx

    covered: set[str] = set()
    # Union keys some EARLIER item in this same loop already turned into
    # weight — a later item's own `sources` (and therefore `fit_weight`) are
    # computed from only the union keys it is entitled to (see exact_owner
    # above). `covered` (below) still tracks every matched key regardless, so
    # the "unclassified JD expectation defaults to gap" pass never re-adds a
    # key some row already matched (credited or not).
    credited_keys: set[str] = set()
    ledger: list[dict[str, Any]] = []

    for idx, item in enumerate(classifications):
        concept = item.get("concept", "")
        if not _norm(concept):
            continue
        surface_forms = _final_surface_forms(concept, item)
        # Match the concept + each surface form against the JD union.
        probes = {_norm(concept)} | {_norm(sf) for sf in surface_forms}
        matched_keys = {
            ukey for ukey in union for p in probes if _matches(p, ukey)
        }
        if not matched_keys:
            logger.warning("build_keyword_ledger: a concept matches no JD expectation — dropped")
            clog.debug(
                "build_keyword_ledger: concept %r matches no JD expectation — dropped",
                concept,
            )
            continue
        covered |= matched_keys

        # Claim a key only when it is not yet credited AND either nothing
        # exactly owns it or THIS item is that exact owner (see exact_owner
        # above) — a substring-only touch on someone else's key never wins.
        new_keys = {
            ukey
            for ukey in matched_keys
            if ukey not in credited_keys and exact_owner.get(ukey, idx) == idx
        }
        credited_keys |= new_keys

        sources: set[str] = set()
        for ukey in new_keys:
            sources |= union[ukey]["sources"]

        status = item.get("status", "gap")
        if status not in _VALID_STATUS:
            logger.warning("build_keyword_ledger: a status outside the known set, treating as gap")
            clog.debug(
                "build_keyword_ledger: unknown status %r for %r, treating as gap",
                status,
                concept,
            )
            status = "gap"
        claimable = status in {"direct", "partial"}

        entry = {
            "concept": concept,
            "surface_forms": list(surface_forms),
            "sources": sorted(sources),
            "fit_weight": _fit_weight(sources),
            "status": status,
            "evidence": (item.get("evidence", "") if claimable else ""),
            "claimable": claimable,
        }
        # ADR-048 amended 2026-07-27: WHAT makes this partial. `partial` covers
        # two different situations — "the candidate has an adjacent capability"
        # (JD wants TOGAF, candidate has arc42) and "the right capability below a
        # stated bar" — and only the first has something to promote. Carried
        # ONLY on a partial entry: on a direct entry it would invite the writer
        # to lead with a substitute over the real thing, and on gap/denied there
        # is nothing to point at. Absent (not empty) when the classifier gives
        # none, so "below the bar" stays distinguishable from "adjacent".
        adjacent = adjacent_evidence_text(item.get("adjacent_evidence"))
        if status == "partial" and adjacent:
            entry["adjacent_evidence"] = adjacent
        # ADR-100 cl. 2/4 — the classifier's verbatim vault span for this
        # requirement. Carried as cited, unverified: `assert_claimable_backed`
        # checks it (`quote_in_vault`) at every persist seam and drops it when
        # it does not resolve, so no reader ever sees an unchecked quote as a
        # backing. Only on a claimable row — a gap or a denial backs nothing.
        quote = item.get("evidence_quote")
        if claimable and isinstance(quote, str) and quote.strip():
            entry["backing"] = {"quote": quote.strip(), "instrument": "quote"}
        # ADR-100 amended 2026-11-04 (M-2) — the recorded denial the classifier
        # cited for this requirement, carried as cited and unverified:
        # `_enforce_denial_stance` below accepts it only when it is the id of a
        # live record, and drops it otherwise.
        denied_by = item.get(DENIED_BY_KEY)
        if isinstance(denied_by, str) and denied_by.strip():
            entry[DENIED_BY_KEY] = denied_by.strip()
        # #415 (ruling W-4): the posting's own qualifying sentence, verbatim. Carried
        # ONLY on a claimable entry — on a gap or a denial there is nothing to surface,
        # and quoting the posting's demand next to "never claim this" would read as an
        # instruction to claim it. Absent (not empty) when the posting has no sentence
        # naming the concept, so "the posting qualified it" stays distinguishable from
        # "no posting text was available".
        if claimable:
            phrase = jd_qualifying_phrase(concept, surface_forms, jd_text)
            if phrase:
                entry["jd_phrase"] = phrase
        ledger.append(entry)

    # Any JD expectation the LLM did not classify defaults to a gap entry —
    # never silent credit (mirrors ADR-035's unclassified-defaults-to-gap rule).
    for ukey, info in union.items():
        if ukey in covered:
            continue
        sources = info["sources"]
        ledger.append(
            {
                "concept": info["text"],
                "surface_forms": [info["text"]],
                "sources": sorted(sources),
                "fit_weight": _fit_weight(sources),
                "status": "gap",
                "evidence": "",
                "claimable": False,
            }
        )

    ledger = _enforce_gap_stance(
        _collapse_prefix_duplicates(
            ledger, attested_skills=_attested_skill_labels(profile_json)
        )
    )
    # ADR-059 amended 2026-08-09 (#480 §7.5(a)) — the corpus the RELEASE
    # predicate reads is the vault's ATTESTED ENTITY LABELS, not its flattened
    # text. ``_independently_affirmed`` (via the containment branch) lets vault
    # text release a denial; step 1 (2026-08-08) removed `unconfirmed` entries
    # from it, and this narrows the rest — editor-typed prose is not an
    # affirmation the candidate attested. Site 1 of the five that feed the
    # floor/release predicate; all five swap together or the divergence the
    # #486 amendment clause (b) documents recurs.
    vault_corpus = denial_release_corpus(profile_json)
    ledger = _enforce_denial_stance(ledger, denied_concepts, vault_corpus or None)
    ledger = enforce_aim_only_stance(ledger, profile_json)  # D-12
    ledger = enforce_title_stance(ledger, profile_json)  # Sorbet WP-Q1 (c)
    # #260: final pass — stamp narrative_backed so downstream consumers (the
    # pre-generation summary, the agent-channel ledger surface) can single
    # out a claimable-but-unstoried hard requirement without re-deriving it.
    # #525 site 1 — beside #260's narrative_backed stamp, in the same final
    # pass over the same vault: which position's evidence carries this term.
    # Sorbet WP-Q7: a below-the-bar partial whose words are the posting's only.
    return stamp_posting_word_only(annotate_evidence_owners(
        _annotate_narrative_backed(ledger, profile_json), profile_json
    ), profile_json)
