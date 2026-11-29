# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""US244 — grounding + figure matching against the vault index.

Pure functions, no LLM. Presence testing goes through THE shared surface
predicate (``surface_present``, ADR-048/US212) and the shared skill-token
instrument (``skill_tokens`` / ``skills_near_dupe``, #172) — the Oracle adds
no new near-dupe implementation by construction.
"""
from __future__ import annotations

import functools
import re

from dataclasses import dataclass, field

from applire.services.ats_audit import (
    _norm,
    skill_tokens,
    skills_near_dupe,
    surface_present,
    surface_present_whole_token,
)
from applire.services.oracle.matchers.figures import Figure
from applire.services.oracle.matchers.vault import EvidenceUnit, VaultIndex

# A text claim counts as deterministically grounded when this fraction of its
# content tokens is present in a single vault evidence unit.
GROUNDED_MIN_COVERAGE = 0.6

#: #790 line L7 (2026-10-20): in the SKILL-UNION fallback a claim token this
#: short ("it", "ki", "qa") is matched as a WHOLE token — the union is asked
#: "does the vault name this competence", the question the whole-token sibling
#: was built for (ground_skill_claim). Under the substring predicate "IT" was
#: present in "scikit-learn": "I am used to working with research IT teams"
#: grounded on the skills "scikit-learn" + "Leitung kleiner Entwicklerteams"
#: while the keyword check (correctly) called "Research IT" unsupported.
#: Longer tokens keep the ADR-048 substring reach ("teams" in
#: "Entwicklerteams"). Scoped to the union on purpose: applied to the four
#: narrative coverage sites as well, the offline corpus (1,219 pairs) moved
#: 143 claims grounded -> unverifiable and flipped 12 documents to
#: unverifiable-dominated — short function tokens ("am", "st") carry genuine
#: paraphrase coverage there today; that is a collector line, not this fix.
_SHORT_TOKEN_MAX = 3


def claim_token_present(token: str, text_norm: str) -> bool:
    """Presence of one claim content token in a normalised evidence text."""
    if len(token) <= _SHORT_TOKEN_MAX:
        return surface_present_whole_token(token, text_norm)
    return surface_present(token, text_norm)

# #237 (run-4 residual): ``skill_tokens`` was built for SHORT SKILL NAMES — its
# stopword list is deliberately minimal (bare conjunctions/articles), because
# a skill name almost never carries a pronoun or an auxiliary verb. Full
# narrative sentences/clauses (the letter path's own claim shape, #237) do,
# constantly — "My background in...", "I have extensive experience...",
# "additionally, as Founder of..." — and every one of those function words
# counts as a "content token" the coverage floor has to explain, diluting a
# genuine paraphrase below ``GROUNDED_MIN_COVERAGE`` for no evidentiary
# reason. This set is PURELY function words (pronouns, demonstratives,
# common prepositions/conjunctions/auxiliary verbs) — never a domain or
# action word — and is subtracted ONLY inside prose-grounding paths
# (:func:`ground_text_claim`, :func:`ground_via_role_union`), never from
# ``skill_tokens`` itself (a shared instrument other modules rely on
# unchanged) and never from the skill-union fallback's own scaffold list
# (a different, enumeration-specific concern). Removing pure function words
# can only ever RAISE a genuine paraphrase's coverage — a fabricated clause's
# real (non-function) content words still won't match anything, so this
# cannot manufacture a false positive on its own.
#
# Deliberately EXCLUDES prepositions ("on", "at", "in", "within"...) — unlike
# pronouns/auxiliaries, a preposition occasionally IS the coincidental word
# that makes a real match ("My focus is increasingly on AI" vs a claim
# "...focus on AI..." — stripping "on" there costs a genuine hit, not just
# noise), so the dilution risk isn't worth it for a token class that rarely
# dominates a claim's token count anyway.
_NARRATIVE_STOPWORDS = frozenset(
    {
        # EN pronouns / demonstratives
        "i", "my", "me", "mine", "myself", "we", "us", "our", "ours",
        "you", "your", "yours", "it", "its", "this", "that", "these", "those",
        # EN connective adverbs (additive framing, never content-bearing)
        "as", "also", "additionally", "further", "furthermore", "moreover",
        "therefore", "thus", "hence", "so",
        # EN auxiliary/linking verbs
        "have", "has", "had", "is", "are", "was", "were", "be", "been",
        "being", "will", "would", "can", "could", "should", "shall", "may",
        "might", "do", "does", "did",
        # DE mirror (pronouns, demonstratives, common connectives)
        "ich", "mein", "meine", "meiner", "meinem", "meinen", "mir", "mich",
        "wir", "uns", "unser", "unsere", "sie", "ihr", "ihre", "es",
        "diese", "dieser", "dieses", "diesen", "diesem",
        "auch", "sowie", "zudem", "außerdem", "ausserdem", "weiterhin",
        "daher", "somit",
        "habe", "hat", "hatte", "bin", "ist", "war", "waren", "sein",
        "werde", "wird", "kann", "koennte", "könnte", "soll",
    }
)


@dataclass
class FigureMatchResult:
    matched: list[tuple[Figure, list[EvidenceUnit]]] = field(default_factory=list)
    unmatched: list[Figure] = field(default_factory=list)


def match_figures(figures: list[Figure], index: VaultIndex) -> FigureMatchResult:
    """Match document figures against the vault by (kind, canonical value)."""
    result = FigureMatchResult()
    for fig in figures:
        units = index.figure_map.get((fig.kind, fig.value), [])
        if units:
            result.matched.append((fig, units))
        else:
            result.unmatched.append(fig)
    return result


@dataclass
class GroundingResult:
    # Fraction of the claim's content tokens found in the single best unit.
    best_coverage: float
    best_unit: EvidenceUnit | None
    # Fraction found anywhere in the vault (paraphrase ceiling).
    overall_coverage: float
    content_tokens: int
    # Best-scoring units in descending hit order (entailment context).
    top_units: list[EvidenceUnit] = field(default_factory=list)
    # EVERY unit that independently clears GROUNDED_MIN_COVERAGE — the backing
    # set for the attribution matcher (#196). Deliberately NOT capped at the
    # top-3 entailment window: a same-role unit ranked 4th by tie-break must
    # still clear the claim (2026-07-19 adversarial review).
    qualifying_units: list[EvidenceUnit] = field(default_factory=list)


def ground_text_claim(text: str, index: VaultIndex) -> GroundingResult:
    tokens = sorted(skill_tokens(text) - _NARRATIVE_STOPWORDS)
    if not tokens:
        return GroundingResult(0.0, None, 0.0, 0)

    overall_hits = sum(1 for t in tokens if surface_present(t, index.all_text_norm))
    scored: list[tuple[int, int, EvidenceUnit]] = []
    for order, unit in enumerate(index.units):
        hits = sum(1 for t in tokens if surface_present(t, unit.text_norm))
        if hits > 0:
            scored.append((-hits, order, unit))
    scored.sort()
    top = [u for _, _, u in scored[:3]]
    best_unit = top[0] if top else None
    best_hits = -scored[0][0] if scored else 0
    n = len(tokens)
    qualifying = [
        u for neg_hits, _, u in scored if -neg_hits / n >= GROUNDED_MIN_COVERAGE
    ]
    return GroundingResult(
        best_hits / n, best_unit, overall_hits / n, n, top, qualifying
    )


# ── skill-union fallback for enumeration clauses (adversarial-pass residual,
# 2026-07-23) ─────────────────────────────────────────────────────────────
#
# A truthful multi-skill enumeration ("My experience includes designing and
# implementing RESTful APIs with Python, FastAPI") spans several independent
# vault skill units — no SINGLE unit clears ``GROUNDED_MIN_COVERAGE``, so
# ``ground_text_claim`` alone leaves it unverifiable even though every named
# skill is individually attested. This fallback computes coverage over the
# UNION of role-agnostic vault ``skills[]`` units instead of one best unit.
#
# Only skill units may aggregate this way — union-ing work-experience
# narrative units would let a cross-role blend slip past the attribution
# matcher (the #196 lesson), so callers MUST run the attribution red-flag
# check against the single-unit grounding's own evidence BEFORE ever trying
# this fallback (see services/oracle/audit.py) — a misattribution verdict is
# never eligible to be rescued by it.
#
# Raw connective verbs/nouns that frame a skill list without being checkable
# content themselves. Passed through ``skill_tokens`` too (below) so the guarded
# plural fold (e.g. "includes" -> "include") lines up with how claim text is
# tokenized — a raw/stemmed mismatch would silently leave a scaffold word
# uncovered and wrongly count against the enumeration's coverage.
_UNION_SCAFFOLD_WORDS_RAW = (
    # EN
    "my", "i", "have", "has", "had",
    "experience", "includes", "including", "included",
    "designing", "designed", "implementing", "implemented",
    "developing", "developed", "building", "built",
    "managing", "automating", "automated", "integrating", "maintaining",
    "supporting", "delivering", "leading", "establishing",
    "operating", "configuring", "administering", "coordinating",
    "overseeing", "leveraging",
    "worked", "working", "work",
    "use", "used", "using", "utilizing", "utilized",
    "such", "as", "various", "several", "multiple",
    # DE
    "erfahrung", "einschliesslich", "einschließlich",
    "entwickelt", "entwickelte", "entwickelten",
    "implementiert", "implementierte",
    "gearbeitet", "arbeite", "arbeitete",
    "mit", "und", "sowie", "verwendet", "genutzt", "nutzung",
    # #790 line L7 (2026-10-20): German articles/prepositions/conjunctions.
    # Under the substring predicate they were free hits ("die" inside any
    # word); once a short token must match whole (``claim_token_present``)
    # they would instead count AGAINST an honest enumeration. They are
    # function words, never content, so they leave the denominator — the
    # same argument as ``_NARRATIVE_STOPWORDS``.
    "der", "die", "das", "den", "dem", "des",
    "ein", "eine", "einen", "einem", "einer", "eines",
    "oder", "für", "fuer", "im", "in", "am", "an", "auf", "bei", "zu", "zum", "zur",
    "von", "vom", "aus", "als", "nach", "über", "ueber", "ich", "er", "sie",
    # EN articles/prepositions the scaffold list did not carry yet
    "the", "a", "an", "of", "in", "on", "at", "to", "for", "with", "and", "or",
)
_UNION_SCAFFOLD_STOPWORDS = frozenset(skill_tokens(" ".join(_UNION_SCAFFOLD_WORDS_RAW)))


def _skill_union_units(index: VaultIndex) -> list[EvidenceUnit]:
    """Role-agnostic vault skill units — the only pool the union may draw on."""
    return [u for u in index.units if u.path.startswith("skills[")]


def ground_via_skill_union(text: str, index: VaultIndex) -> GroundingResult | None:
    """Skill-union grounding for enumeration clauses, or ``None`` if it fails.

    Content tokens are stripped of the scaffold/verb stopwords above (union
    path only — ``ground_text_claim`` is untouched) and coverage is measured
    against the union of ALL ``skills[]`` units, not one best unit. Returns a
    :class:`GroundingResult` (``qualifying_units`` = every matched skill unit)
    when the remaining tokens clear ``GROUNDED_MIN_COVERAGE``, else ``None`` —
    callers fall through to their existing unverifiable/entailment path.
    """
    tokens = sorted(skill_tokens(text) - _UNION_SCAFFOLD_STOPWORDS)
    if not tokens:
        return None
    union_units = _skill_union_units(index)
    if not union_units:
        return None
    matched_units: list[EvidenceUnit] = []
    hits = 0
    for t in tokens:
        for unit in union_units:
            if claim_token_present(t, unit.text_norm):
                hits += 1
                if unit not in matched_units:
                    matched_units.append(unit)
                break
    n = len(tokens)
    coverage = hits / n
    if coverage < GROUNDED_MIN_COVERAGE or not matched_units:
        return None
    return GroundingResult(
        best_coverage=coverage,
        best_unit=matched_units[0],
        overall_coverage=coverage,
        content_tokens=n,
        top_units=matched_units,
        qualifying_units=matched_units,
    )


# ── credential lists (delivery re-probe 2026-11-28) ──────────────────────────
#
# "I hold Advanced Life Support certification, NMC Registered Nurse (Adult)
# registration, a Goethe-Zertifikat B1" names three certification entries the
# profile records; no single unit covers the sentence. Stricter than the
# skill union: EVERY listed item must be covered, word for word, by ONE
# certification or education entry — an item the profile does not record (a
# certificate, a level, an act, a negation, an aim) leaves the sentence where
# it was. Only a closed opener ("I hold", "Ich besitze" …) and closed
# credential nouns are not compared.
_CREDENTIAL_OPENER_RE = re.compile(
    r"^\s*(?:i\s+(?:also\s+)?(?:hold|have|possess)|ich\s+(?:besitze|habe|verfüge\s+über)(?:\s+auch)?)\s+",
    re.IGNORECASE,
)
_CREDENTIAL_SCAFFOLD = frozenset(skill_tokens(
    "a an the my der die das den dem des ein eine einen einem mein meine meinen "
    "certification certificate registration licence license zertifikat zertifizierung zulassung"
))
_CREDENTIAL_PATH_RE = re.compile(r"^(?:certifications|education)\[\d+\]$")


def ground_via_credential_list(text: str, index: VaultIndex) -> list[EvidenceUnit] | None:
    """The certification/education units backing every item of a credential
    list, else ``None``: each item's words (closed opener and credential nouns
    aside) all stand in one entry."""
    units = [u for u in index.units if _CREDENTIAL_PATH_RE.match(u.path)]
    if not units:
        return None
    body = _CREDENTIAL_OPENER_RE.sub("", (text or "").strip().rstrip(".!"), count=1)
    parts = _list_parts(body)
    backing: list[EvidenceUnit] = []
    for part in parts:
        tokens = skill_tokens(part) - _CREDENTIAL_SCAFFOLD
        if not tokens:
            return None
        unit = next((u for u in units if all(claim_token_present(t, u.text_norm) for t in tokens)), None)
        if unit is None:
            return None
        if unit not in backing:
            backing.append(unit)
    return backing


# ── role-union fallback for anchored narrative claims (#237 run-4 residual) ──
#
# A letter claim genuinely ANCHORED to one position (``source_experience_id``
# set — by the strict per-sentence anchor, #237, or its same-company
# current-role tie-break / paragraph-continuation inheritance) often narrates
# several distinct facts about that SAME role in one sentence ("...my hands-on
# experience in production AI, cross-functional collaboration, and commercial
# AI product development.") — content scattered across that role's OWN
# responsibilities/achievements/technologies, no single bullet of which
# clears ``GROUNDED_MIN_COVERAGE`` alone. Exactly the skill-union fallback's
# shape, generalized from "the union of role-agnostic skills[]" to "the union
# of evidence OWNED BY THIS ONE EXPERIENCE ID" — safe because the pool is
# scoped to a single, already-resolved owner: it can never blend evidence
# across roles the way a whole-vault union would (the #196 lesson the
# skill-union docstring itself calls out), and unlike the skill-union path it
# is deliberately NOT offered to unanchored claims (there is no "this role"
# to scope the union to without a real anchor).
#
# #237 round-3: the pool also includes ``same_employer_ids`` — every OTHER
# position at the SAME company as ``source_id`` (``VaultIndex.
# same_employer_ids``). A tenure-spanning sentence anchored to the CURRENT
# role (the extract.py current-role tie-break) narrating a fact that
# actually lives on a PAST role at the identical employer is an ordinary
# same-employer claim, not a cross-role blend — mirrors
# ``matchers.attribution.find_foreign_owner``'s identical widening, so the
# grounding fallback and the attribution guard never disagree about what
# counts as "this claim's own company".
def _role_union_units(
    index: VaultIndex, source_id: str, same_employer_ids: frozenset[str] = frozenset()
) -> list[EvidenceUnit]:
    allowed = same_employer_ids | {source_id}
    return [u for u in index.units if u.owner_ids & allowed]


def ground_via_role_union(
    text: str,
    index: VaultIndex,
    source_id: str,
    same_employer_ids: frozenset[str] = frozenset(),
) -> GroundingResult | None:
    """Union-of-one-EMPLOYER grounding for a narrative claim anchored to it.

    Mirrors :func:`ground_via_skill_union`'s mechanics (narrative stopwords
    stripped, coverage measured over the union rather than one best unit),
    scoped to the units :func:`_role_union_units` returns for ``source_id``
    and its same-employer siblings. Returns ``None`` (never a verdict) when
    the pool is empty or coverage doesn't clear the floor — callers fall
    through to their existing unverifiable/entailment/skill-union path.
    """
    tokens = sorted(skill_tokens(text) - _NARRATIVE_STOPWORDS)
    if not tokens:
        return None
    role_units = _role_union_units(index, source_id, same_employer_ids)
    if not role_units:
        return None
    matched_units: list[EvidenceUnit] = []
    hits = 0
    for t in tokens:
        for unit in role_units:
            if surface_present(t, unit.text_norm):
                hits += 1
                if unit not in matched_units:
                    matched_units.append(unit)
                break
    n = len(tokens)
    coverage = hits / n
    if coverage < GROUNDED_MIN_COVERAGE or not matched_units:
        return None
    return GroundingResult(
        best_coverage=coverage,
        best_unit=matched_units[0],
        overall_coverage=coverage,
        content_tokens=n,
        top_units=matched_units,
        qualifying_units=matched_units,
    )


def _ledger_sibling_forms(name: str, ledger_forms: list[list[str]]) -> list[str]:
    """Every OTHER surface form of the claimable ledger row(s) ``name`` is a
    form of — the job's own synonym set for one competence.

    Membership is decided on the normalised literal form only (``_norm``),
    never on a near-dupe judgement: the row already IS the statement that
    these strings name one competence, so no second equivalence decision is
    taken here.
    """
    key = _norm(name)
    if not key:
        return []
    out: list[str] = []
    for group in ledger_forms or []:
        forms = [f for f in group if isinstance(f, str) and f.strip()]
        if not any(_norm(f) == key for f in forms):
            continue
        for f in forms:
            if _norm(f) != key and f not in out:
                out.append(f)
    return out


def ground_skill_claim(
    name: str,
    index: VaultIndex,
    ledger_forms: list[list[str]] | None = None,
    *,
    _equivalent: bool = False,
) -> EvidenceUnit | None:
    """Evidence unit backing a skill claim, or None if the vault has nothing.

    A skill is backed when its surface form appears in the vault (skills,
    technologies, bullets) **as a whole token**, or a vault skill is a
    near-dupe of it, or — when the job's Keyword Ledger is supplied — one of
    the SIBLING surface forms of the claimable ledger row naming this same
    competence is backed that way. All three go through the shared
    instruments, so the Oracle still adds no near-dupe implementation of its
    own.

    **Whole token, not substring** (blind Kaile probe, 2026-09-19,
    ``generated_cvs`` 1b581b82…). This matcher used ``surface_present``,
    whose substring reach is right for the ATS coverage question and wrong
    for this one: the chips "Gruppe", "Vertrieb" and "Produktion" — bare
    nouns lifted from the job ad, none of them a vault skill — all graded
    ``grounded`` against a vault that only ever says "Diehl-Gruppe",
    "Vertriebsreporting" and "Produktionsstandorte". A blind hiring manager
    read the delivered section as keyword stuffing without evidence.
    ``surface_present_whole_token`` keeps the same closed normalisation
    (``_norm``, plural fold, the ``_verb_form_present`` token fallback) and
    only requires word boundaries.

    **The ledger arm** closes the twin false NEGATIVE the same probe found:
    "Produktionscontrolling" graded ``unbacked`` although the job's own
    keyword ledger carries it as ``status: direct, claimable: true`` with
    ``surface_forms: [Produktionscontrolling, Werkscontrolling, Production
    Controlling]`` and the vault says "Acht Jahre Werkscontrolling an zwei
    Produktionsstandorten". The vault names the competence in the CANDIDATE's
    vocabulary; the document names it in the JOB's. The ledger row is the
    already-recorded statement that the two are one competence — an existing
    decided fact, not a fresh equivalence judgement taken here (ADR-076
    clause 4) — so the grounding follows it to a real vault unit and cites
    THAT unit. ``ledger_forms`` is the claimable surface-form GROUPS of the
    job's latest ledger (``keyword_ledger.claimable_surface_form_groups``);
    omit it and the behaviour is vault-only, exactly as before — which is
    what ``keyword_ledger._claimable_backing_violation`` must keep doing, or
    a ledger row would be allowed to back itself.
    """
    for unit in index.units:
        if surface_present_whole_token(name, unit.text_norm):
            return unit
    # MD-Q7 F3 / MD-Q9 R5: a merged chip "X (A, B)" is backed only when EVERY
    # module is a skill the vault holds under ITS OWN base ("X A",
    # ``module_backing``). It never falls through to the near-dupe arm, where
    # "SAP (PP, MM)" grounded on "SAP MM" alone with PP invented. A chip with a
    # parenthesis that is not a merged chip (nested, unreadable) grounds only on
    # its whole string above — never on a part.
    modules = module_chip_parts(name)
    if modules:
        backing = [module_backing(base, mod, index) for base, mod in modules]
        return backing[0] if all(u is not None for u in backing) else None
    if "(" in name or ")" in name:
        return None
    for i, vault_skill in enumerate(index.skill_names):
        if skills_near_dupe(name, vault_skill):
            for unit in index.units:
                if unit.path == f"skills[{i}]":
                    return unit
    # Bug #797, the vault-side twin: the vault spells the enumeration ("SAP
    # PP/MM", "PP/MM-Praxis") and the document names one part ("SAP MM").
    if "/" not in name:
        for unit in index.units:
            expanded = _expand_slash_enumerations(unit.text_norm)
            if expanded is not None and surface_present_whole_token(name, expanded):
                return unit
    for sibling in _ledger_sibling_forms(name, ledger_forms or []):
        for unit in index.units:
            if surface_present_whole_token(sibling, unit.text_norm):
                return unit
        for i, vault_skill in enumerate(index.skill_names):
            if skills_near_dupe(sibling, vault_skill):
                for unit in index.units:
                    if unit.path == f"skills[{i}]":
                        return unit
    # U-13 (build 5 run 5): an acronym and its fixed expansion are ONE name
    # ("CI/CD" ≡ "continuous integration and delivery") — a closed table
    # (matchers/acronyms.py), read both ways, so the verdict no longer depends on
    # which sibling forms the ledger model happened to list. One level only.
    if not _equivalent:
        from applire.services.oracle.matchers.acronyms import acronym_equivalents

        for alt in acronym_equivalents(name):
            unit = ground_skill_claim(alt, index, ledger_forms, _equivalent=True)
            if unit is not None:
                return unit
    parts = slash_enumeration_parts(name)
    if parts:
        backing = [ground_skill_claim(part, index, ledger_forms) for part in parts]
        if all(u is not None for u in backing):
            return backing[0]
    return _ground_compound(name, index, ledger_forms)


# D-10 (Hazelnut build 5, delivery re-run 2026-10-28): a skill chip the writer
# COMPOSED from attested parts — "Software development with Delphi and .NET",
# every part named in one bullet ("…transition of software development from
# legacy Delphi 5 to .NET…") — never occurs as one string, so the whole-token
# test read a true skill as unbacked and the card's only exit deleted it. The
# #797 precedent (a slash enumeration grounds when every part does), extended:
# - a LIST ("A, B and C", "A und B", "A & B") grounds when every part grounds;
# - a RELATION ("X with Y", "X mit Y") says more than its parts — it grounds
#   only when X and every part of Y are named in ONE vault entry.
# A presence fact over the shared instruments, never a judgement of meaning.
_RELATION_RE = re.compile(r"\s+(?:with|mit)\s+", re.IGNORECASE)
_LIST_RE = re.compile(r"\s*,\s*|\s+(?:and|und|sowie|&)\s+", re.IGNORECASE)
_ENTRY_RE = re.compile(r"^[a-z_]+\[\d+\]")


def _list_parts(text: str) -> list[str]:
    return [p.strip() for p in _LIST_RE.split(text) if p and p.strip()]


def _entries_naming(part: str, index: VaultIndex) -> set[str]:
    """The vault entries (``work_experience[0]``, ``projects[1]`` …) one of whose
    units names ``part`` as a whole token."""
    out: set[str] = set()
    for unit in index.units:
        if surface_present_whole_token(part, unit.text_norm):
            m = _ENTRY_RE.match(unit.path)
            if m:
                out.add(m.group(0))
    return out


def _ground_compound(name: str, index: VaultIndex, ledger_forms) -> EvidenceUnit | None:
    pieces = _RELATION_RE.split(name.strip(), maxsplit=1)
    if len(pieces) == 2:
        parts = [pieces[0].strip(), *_list_parts(pieces[1])]
        if len(parts) < 2 or any(not re.search(r"\w", p) for p in parts):
            return None
        shared = None
        for part in parts:
            entries = _entries_naming(part, index)
            shared = entries if shared is None else shared & entries
            if not shared:
                return None
        entry = sorted(shared)[0]
        for unit in index.units:
            if unit.path.startswith(entry) and surface_present_whole_token(parts[0], unit.text_norm):
                return unit
        return None
    parts = _list_parts(name)
    if len(parts) < 2 or any(not re.search(r"\w", p) for p in parts):
        return None
    backing = [ground_skill_claim(part, index, ledger_forms) for part in parts]
    return backing[0] if all(u is not None for u in backing) else None


_SLASH_ENUM_RE = re.compile(r"^(?P<head>(?:[^\s/]+\s+)*)(?P<first>[^\s/]+)(?P<rest>(?:/[^\s/]+)+)$")


_SLASH_IN_TEXT_RE = re.compile(r"(?:(?P<head>[^\W\d_][\w.+#-]*)\s+)?(?P<first>\w[\w.+#-]*)(?P<rest>(?:/\w[\w.+#-]*)+)")


@functools.lru_cache(maxsize=4096)
def _expand_slash_enumerations(text_norm: str) -> str | None:
    """The vault text with every slash enumeration also spelled out part by
    part ("sap pp/mm" → "… sap pp sap mm"), or ``None`` when it carries none.
    The word before the enumeration is distributed as its head, exactly as
    :func:`slash_enumeration_parts` reads a claim; the original text is kept,
    so this only ever ADDS a reading (it can only ground, never un-ground)."""
    if "/" not in text_norm:
        return None
    extra: list[str] = []
    for m in _SLASH_IN_TEXT_RE.finditer(text_norm):
        tails = [m.group("first")] + [t for t in m.group("rest").split("/") if t]
        if not 2 <= len(tails) <= 4:
            continue
        head = f"{m.group('head')} " if m.group("head") else ""
        extra.append(" ; ".join(f"{head}{t}" for t in tails))
    if not extra:
        return None
    return text_norm + " ; " + " ; ".join(extra)


_MODULE_CHIP_RE = re.compile(r"^(?P<base>[^()]+?)\s*\((?P<mods>[^()]+)\)$")
#: A module is one short token ("PP", "Lambda", "VBA"); a longer or multi-word
#: parenthetical is an expansion or a gloss ("MES (Maschinendatenerfassung)",
#: "MES (Manufacturing Execution System)"), never read as modules.
_MODULE_MAX_CHARS = 12


def module_chip_parts(name: str) -> list[tuple[str, str]] | None:
    """MD-Q7 F3 (Sorbet quality-1): the ``(base, module)`` pairs of a merged skills
    chip "X (A, B)" — "SAP (PP, MM)" is "SAP PP" and "SAP MM" — or ``None`` when
    ``name`` is not one.

    The CV writer joins a product and its modules into one chip (v2 rule 7), so the
    Oracle, the ATS keyword check and the CV's own module check must read the chip
    as its parts; otherwise "SAP (PP, MM)" grounds on "SAP MM" alone and a posting's
    "SAP PP" no longer matches. A fact about the chip's own characters (ADR-062
    cl. 1, the #797 slash-enumeration precedent): 1-4 modules separated by "," or
    "/", each ONE token of at most 12 characters, after a base of at most three
    words. Anything else is not read as modules."""
    m = _MODULE_CHIP_RE.match((name or "").strip())
    if not m:
        return None
    base = " ".join(m.group("base").split())
    if not base or len(base.split()) > 3 or not re.search(r"\w", base):
        return None
    mods = [x.strip() for x in re.split(r"[,/]", m.group("mods"))]
    if not 1 <= len(mods) <= 4:
        return None
    for mod in mods:
        if not mod or len(mod.split()) != 1 or len(mod) > _MODULE_MAX_CHARS or not re.search(r"\w", mod):
            return None
    return [(base, mod) for mod in mods]


def _initials(words: str) -> str:
    return "".join(w[0] for w in re.findall(r"\w+", words)).casefold()


def module_backing(base: str, mod: str, index: VaultIndex) -> EvidenceUnit | None:
    """MD-Q9 R5: the vault unit that holds module ``mod`` of a merged chip under its
    own base — "X A" as a whole token (or inside a vault slash enumeration, "SAP
    PP/MM" holds "SAP PP") — or ``None``. A module held under ANOTHER base never
    counts ("SAP (Lambda)" over "AWS Lambda", "Oracle (PP)" over "SAP PP").
    One exception, a fact about the chip's own characters: a "module" that is the
    base's initials ("Key Performance Indicator (KPI)") is the base's own
    abbreviation, backed as the base is."""
    form = f"{base} {mod}"
    for unit in index.units:
        if surface_present_whole_token(form, unit.text_norm):
            return unit
        expanded = _expand_slash_enumerations(unit.text_norm)
        if expanded is not None and surface_present_whole_token(form, expanded):
            return unit
    if len(re.findall(r"\w+", base)) > 1 and _initials(base) == mod.casefold():
        for unit in index.units:
            if surface_present_whole_token(base, unit.text_norm):
                return unit
    return None


def module_chip_forms(name: str) -> list[str]:
    """The search forms of a merged chip ("SAP PP", "SAP MM"); empty when it is none."""
    return [f"{b} {m}" for b, m in module_chip_parts(name) or []]


def slash_enumeration_parts(name: str) -> list[str] | None:
    """Bug #797 (founder ruling UX-1, 2026-10-20): the parts of a slash
    enumeration, or ``None`` when ``name`` is not one.

    "SAP PP/MM" is the job's short spelling of two competences, "SAP PP" and
    "SAP MM"; "PP/MM" of "PP" and "MM". A vault that names them separately never
    contains the slash spelling, so the whole-token test missed and the review
    told a candidate who holds both that "nothing in your profile backs" them.
    Reading the enumeration is a fact about the term's own characters (ADR-062
    cl. 1, the same shape as the identifier list continuation of #790 L16): the
    words before the first part are the shared head and are distributed onto
    every single-word part. The caller grounds EVERY part — one unbacked part
    ("IFS/BRC" with only IFS in the vault) leaves the term unbacked. A term with
    a space around the slash, an empty part, or more than four parts is not
    read as an enumeration.
    """
    m = _SLASH_ENUM_RE.match((name or "").strip())
    if not m:
        return None
    head = m.group("head")
    tails = [m.group("first")] + [t for t in m.group("rest").split("/") if t]
    if len(tails) < 2 or len(tails) > 4 or any(not re.search(r"\w", t) for t in tails):
        return None
    return [f"{head}{t}" for t in tails]
