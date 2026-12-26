# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-099 cl. 11 (UAT-1, U-9, U-11) — the profile hub's decisions: which
outcomes a dispute offers, and the four small model calls behind "Zusammen-
führen", a typed answer, the same-position question and the entry merge.

Deterministic here: the outcome SET per dispute (a fact about the field), the
membership check on every model answer, the presence of a corrected value
and of every offered OTHER fact (TF-6) in the candidate's own words, and whether a merge's two differing values are worth
a question (``merge_values``). A merged sentence is the model's and the
candidate confirms it (ADR-099 am. 2026-11-02, M-1e). Judgements are the
model's (ADR-062 cl. 1).
"""
from __future__ import annotations

import logging
import unicodedata
from dataclasses import dataclass
from typing import Any, Literal

from applire.prompts.profile_decisions import (
    ASPIRATION_SYSTEM,
    LANGUAGE_HINT_SYSTEM,
    NAME_LANGUAGES_SYSTEM,
    SECOND_WORDING_SYSTEM,
    PRESENT_SYSTEM,
    DUPLICATES_SYSTEM,
    IDENTITY_SYSTEM,
    MERGE_SYSTEM,
    REPLY_SYSTEM,
    build_aspiration_prompt,
    build_language_hint_prompt,
    build_name_languages_prompt,
    build_second_wording_prompt,
    build_present_prompt,
    build_duplicates_prompt,
    build_identity_prompt,
    build_merge_prompt,
    build_reply_prompt,
)
from applire.services.profile.names import LANGS, is_name_field
from applire.services.profile.merge_values import value_in, values_differ
from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

Outcome = Literal["keep_current", "take_new", "keep_both", "merge", "same_two_languages"]

#: The bullet lists a ``flag_conflict`` may name (prompt rule 13 / the
#: ``flag_conflict`` vocabulary). A dispute on one of them is a LIST conflict.
LIST_FIELDS: frozenset[str] = frozenset({"responsibilities", "achievements", "technologies"})
#: RULING A1-i1 (main, 2026-10-28; precedent F4/#73): a scalar dispute on one of
#: these identity fields of a work / volunteer ENTRY may be two different
#: entries — "keep both" creates the second one.
ENTRY_SECTIONS: frozenset[str] = frozenset({"work_experience", "volunteer_activities"})
ENTRY_IDENTITY_FIELDS: frozenset[str] = frozenset(
    {"role", "company", "organization", "start_date", "end_date"}
)

#: Outcome key → the ``ResolveField.resolution`` it writes.
RESOLUTION_FOR_OUTCOME: dict[str, str] = {
    "keep_current": "existing",
    "take_new": "incoming",
    "keep_both": "both",
    "merge": "merge",
    "same_two_languages": "same",
}


def conflict_shape(section: str | None, field: str | None, entity_id: str | None) -> tuple[str, list[str]]:
    """``("list" | "scalar", allowed outcomes)`` for one dispute (ADR-099 cl. 11)."""
    if (field or "") in LIST_FIELDS:
        return "list", ["keep_current", "take_new", "keep_both", "merge"]
    outcomes = ["keep_current", "take_new"]
    if entity_id and is_name_field(section, field):
        # ADR-110 (#889) — a name, a title or a degree can be the same thing in two
        # languages; a date, a figure or a level never is.
        outcomes.insert(0, "same_two_languages")
    if entity_id and (
        ((section or "") in ENTRY_SECTIONS and (field or "") in ENTRY_IDENTITY_FIELDS)
        or (section, field) == ("education", "degree")
    ):
        outcomes.append("keep_both")
    return "scalar", outcomes


def _norm(text: Any) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(text or "")).split()).casefold()


def _sentence_or_none(raw: Any) -> str | None:
    """A model's sentence, or ``None`` — including the literal string "null"
    that gpt-6-luna returns for a JSON null (2/45 proposals, 2026-10-28)."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or text.casefold() in {"null", "none", "n/a"}:
        return None
    return text


def _stage(label: str):
    from applire.providers.llm.debug_log import llm_log_stage

    return llm_log_stage(label)


# ── "Zusammenführen" ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class MergeProposal:
    proposal: str | None
    verifier: Literal["passed", "failed"]
    sources: tuple[str, str]
    #: ADR-099 am. 2026-11-02 (M-1c): the two differing values to ask about,
    #: each written in its own bullet; set only when ``proposal`` is None.
    question: tuple[str, str] | None = None


async def _merge_call(
    provider, first: str, second: str, entry_label: str | None, choice: dict[str, Any] | None
) -> tuple[str | None, tuple[str, str] | None]:
    """ONE merge call → (sentence or None, differing values or None)."""
    try:
        with _stage("profile_merge_proposal"):
            data = await provider.aparse_json(
                build_merge_prompt(first, second, entry_label, choice),
                system=MERGE_SYSTEM,
                temperature=0.1,
                max_tokens=600,
            )
    except Exception as exc:  # noqa: BLE001 — a failed call is a failed proposal, never a 500
        logger.warning("propose_merge: model call failed; offering no merge: %s", type(exc).__name__)
        clog.debug("propose_merge: model call failed; offering no merge", exc_info=True)
        return None, None
    if not isinstance(data, dict):
        return None, None
    pair = None
    differing = data.get("differing")
    if isinstance(differing, list) and len(differing) == 2:
        a, b = (_sentence_or_none(v) for v in differing)
        if a and b:
            pair = (a, b)
    return _sentence_or_none(data.get("merged")), pair


def _values_of(pair: tuple[str, str], first: str, second: str) -> bool:
    """Each of the model's two values is written in its own bullet and is a
    value, not the whole bullet (adversarial pass: whole bullets came back)."""
    a, b = pair
    return (
        value_in(a, first) and value_in(b, second)
        and _norm(a) != _norm(first) and _norm(b) != _norm(second)
    )


async def propose_merge(
    provider,
    existing: str,
    incoming: str,
    entry_label: str | None = None,
    *,
    choice: dict[str, Any] | None = None,
    allow_question: bool = True,
) -> MergeProposal:
    """"Zusammenführen": a sentence, a value question, or nothing.

    ONE model call (ADR-099 am. 2026-11-02, M-1e: the prompt states the rules,
    in one language; code does not check the sentence — the candidate confirms
    it beside both originals). Two differing values become a question when
    they are values of their bullets and really differ; ``choice`` = the candidate's pick on it (M-1c). When the model
    calls two values different that code reads as the same ("€2,5 Mio." /
    "EUR 2.5M", "sieben" / "7"), one more call writes the value once."""
    sources = (str(existing or ""), str(incoming or ""))
    first, second = sources
    sentence, pair = await _merge_call(provider, first, second, entry_label, choice)
    if sentence is not None:
        return MergeProposal(sentence, "passed", sources)
    if pair is None or choice is not None:
        return MergeProposal(None, "failed", sources)
    if not _values_of(pair, first, second):
        return MergeProposal(None, "failed", sources)
    if values_differ(*pair):
        return MergeProposal(None, "failed", sources, pair if allow_question else None)
    same = {"kind": "same", "values": list(pair)}
    sentence, _ = await _merge_call(provider, first, second, entry_label, same)
    return MergeProposal(sentence, "passed" if sentence else "failed", sources)


# ── typed answer on a dispute ─────────────────────────────────────────────────


@dataclass(frozen=True)
class ReplyReading:
    outcome: str | None = None
    corrected_value: str | None = None
    follow_up: str | None = None
    #: TF-6 (ADR-099 cl. 11 am. 2026-12-23) — the reply's OTHER career facts,
    #: each written in the reply itself (:func:`_other_facts`). Returned beside
    #: any reading; the session offers them only after a resolved dispute.
    other_facts: tuple[str, ...] = ()


#: TF-6 — bounds on the offered facts: a reply is a few sentences, and the
#: person reads every item before anything is saved.
MAX_OTHER_FACTS = 5
MAX_OTHER_FACT_CHARS = 400


def _other_facts(raw: Any, reply: str, corrected: str | None) -> tuple[str, ...]:
    """The model's ``other_facts`` that code can verify (ADR-062 cl. 1): a
    non-empty string written in the candidate's own reply (whitespace/case
    normalised), not the corrected value itself, each once; at most
    :data:`MAX_OTHER_FACTS` items of at most :data:`MAX_OTHER_FACT_CHARS`."""
    if not isinstance(raw, list):
        return ()
    in_reply = _norm(reply)
    skip = {_norm(corrected)} if corrected else set()
    kept: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        text = " ".join(item.split())
        key = _norm(text)
        if not key or len(text) > MAX_OTHER_FACT_CHARS:
            continue
        # A fact the model composed, reworded or translated is never offered.
        if key not in in_reply or key in skip or key in seen:
            continue
        seen.add(key)
        kept.append(text)
        if len(kept) == MAX_OTHER_FACTS:
            break
    return tuple(kept)


_DEFAULT_FOLLOW_UP = {
    "de": "Ich habe deine Antwort nicht eindeutig zuordnen können. Bitte wähle eine der Optionen unten.",
    "en": "I could not tell which option you mean. Please pick one of the options below.",
}


def default_follow_up(lang: str) -> str:
    return _DEFAULT_FOLLOW_UP.get(lang, _DEFAULT_FOLLOW_UP["en"])


#: RULING V-6 (with MD-G22) — the re-ask on a TEAM-SIZE dispute: only the
#: chip or a bare number answers it, so the person is told the number works.
_SIZE_FOLLOW_UP = {
    "de": "Ich habe deine Antwort nicht eindeutig zuordnen können. "
          "Wähle eine der Optionen unten oder antworte nur mit der Zahl.",
    "en": "I could not tell which option you mean. "
          "Pick one of the options below, or reply with just the number.",
}


def size_follow_up(lang: str) -> str:
    return _SIZE_FOLLOW_UP.get(lang, _SIZE_FOLLOW_UP["en"])


async def interpret_reply(
    provider,
    *,
    reply: str,
    entry_label: str | None,
    field: str,
    existing: Any,
    incoming: Any,
    outcomes: list[str],
    lang: str = "en",
) -> ReplyReading:
    """The model reads the reply; code keeps only an answer it can verify:
    an outcome from the OFFERED set, or a corrected value written in the
    candidate's own reply. Anything else becomes the one follow-up."""
    try:
        with _stage("profile_conflict_reply"):
            data = await provider.aparse_json(
                build_reply_prompt(
                    entry_label=entry_label, field=field, existing=existing,
                    incoming=incoming, outcomes=list(outcomes), reply=reply,
                ),
                system=REPLY_SYSTEM,
                temperature=0.1,
                # TF-6: room for ``other_facts`` beside the reading (a cut-off
                # JSON object would lose the reading itself).
                max_tokens=1200,
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("interpret_reply: model call failed; asking the follow-up: %s", type(exc).__name__)
        clog.debug("interpret_reply: model call failed; asking the follow-up", exc_info=True)
        data = {}
    if not isinstance(data, dict):
        data = {}
    raw_corrected = data.get("corrected_value")
    facts = _other_facts(
        data.get("other_facts"), reply,
        raw_corrected.strip() if isinstance(raw_corrected, str) else None,
    )
    outcome = data.get("outcome")
    if isinstance(outcome, str) and outcome in outcomes:
        return ReplyReading(outcome=outcome, other_facts=facts)
    corrected = raw_corrected
    if isinstance(corrected, str) and corrected.strip():
        value = corrected.strip()
        # A FACT (ADR-062 cl. 1): the value is written in the candidate's own
        # reply. A value the model composed is never written (RULING A1-1 A).
        if _norm(value) and _norm(value) in _norm(reply):
            return ReplyReading(corrected_value=value, other_facts=facts)
        logger.info("interpret_reply: corrected value not in the reply's own words; follow-up")
    follow = data.get("follow_up")
    if isinstance(follow, str) and follow.strip():
        return ReplyReading(follow_up=follow.strip(), other_facts=facts)
    return ReplyReading(follow_up=default_follow_up(lang), other_facts=facts)


# ── ADR-110 (#889): the language of each side of a name dispute ───────────────


async def judge_name_languages(
    provider, pairs: list[tuple[str, str, str]]
) -> dict[str, dict[str, str | None]]:
    """ONE model call: ``{conflict id: {"existing": lang, "incoming": lang}}``. A side
    that is neither German nor English, or cannot be told, is ``None``. ``{}`` on any
    failure — the card then shows no tag and the person can swap."""
    if not pairs:
        return {}
    try:
        with _stage("profile_name_languages"):
            data = await provider.aparse_json(
                build_name_languages_prompt([(a, b) for _id, a, b in pairs]),
                system=NAME_LANGUAGES_SYSTEM,
                temperature=0.0,
                max_tokens=200 + 40 * len(pairs),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("judge_name_languages: model call failed; no language shown: %s", type(exc).__name__)
        clog.debug("judge_name_languages: model call failed; no language shown", exc_info=True)
        return {}
    out: dict[str, dict[str, str | None]] = {}
    for row in (data.get("pairs") if isinstance(data, dict) else None) or []:
        if not isinstance(row, dict):
            continue
        try:
            i = int(row.get("pair")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(pairs):
            out[pairs[i][0]] = {
                side: (row.get(key) if row.get(key) in LANGS else None)
                for side, key in (("existing", "a"), ("incoming", "b"))
            }
    return out


#: What a name field is called in the call below.
_NAME_KINDS = {
    ("certifications", "name"): "certificate", ("education", "degree"): "degree",
    ("education", "field"): "field of study", ("education", "institution"): "school",
    ("education", "thesis_title"): "thesis title",
}
_PAIRS_PER_CALL = 7


async def judge_second_wordings(
    provider, wordings: list[tuple[str, str, str, str]]
) -> dict[int, dict[str, Any]]:
    """RULING R2-12 — ``{index: {"same": bool, "a": lang, "b": lang}}`` for
    ``(section, field, stored, incoming)``. A pair a failed call or a malformed reply
    leaves out is missing: the caller stores nothing for it."""
    out: dict[int, dict[str, Any]] = {}
    for start in range(0, len(wordings), _PAIRS_PER_CALL):
        part = wordings[start:start + _PAIRS_PER_CALL]
        kinds = [
            _NAME_KINDS.get((s, f)) or ("job title" if f == "role" else "organisation") for s, f, _a, _b in part
        ]
        try:
            with _stage("profile_second_wording"):
                data = await provider.aparse_json(
                    build_second_wording_prompt([(k, a, b) for k, (_s, _f, a, b) in zip(kinds, part)]),
                    system=SECOND_WORDING_SYSTEM, temperature=0.0, max_tokens=200 + 60 * len(part),
                )
        except Exception as exc:  # noqa: BLE001 — never fail the import
            logger.warning("judge_second_wordings: model call failed; nothing kept: %s", type(exc).__name__)
            clog.debug("judge_second_wordings: model call failed", exc_info=True)
            continue
        rows = data.get("pairs") if isinstance(data, dict) else None
        for row in rows if isinstance(rows, list) else []:
            number = row.get("pair") if isinstance(row, dict) else None
            if type(number) is int and 1 <= number <= len(part) and type(row.get("same")) is bool:
                out[start + number - 1] = {k: row.get(k) for k in ("same", "a", "b")}
    return out


# ── ADR-111 (#895): a foreign language an education text names ────────────────


async def judge_language_hints(
    provider, texts: list[str]
) -> list[tuple[int, str, Literal["thesis", "study", "other"], str]] | None:
    """ONE model call: ``(text index, language, kind, quote)`` per text that says it was
    written or studied in a foreign language. ``None`` on any failure. The caller
    checks the quote; a level is never part of the reply."""
    if not texts:
        return []
    try:
        with _stage("profile_language_hints"):
            data = await provider.aparse_json(
                build_language_hint_prompt(texts),
                system=LANGUAGE_HINT_SYSTEM,
                temperature=0.0,
                max_tokens=200 + 60 * len(texts),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("judge_language_hints: model call failed; nothing asked: %s", type(exc).__name__)
        clog.debug("judge_language_hints: model call failed; nothing asked", exc_info=True)
        return None
    if not isinstance(data, dict) or not isinstance(data.get("hints"), list):
        return None
    out: list[tuple[int, str, Literal["thesis", "study", "other"], str]] = []
    for row in data["hints"]:
        if not isinstance(row, dict):
            continue
        try:
            i = int(row.get("text")) - 1
        except (TypeError, ValueError):
            continue
        language, quote = row.get("language"), row.get("quote")
        if not (0 <= i < len(texts) and isinstance(language, str) and isinstance(quote, str)):
            continue
        kind = row.get("kind") if row.get("kind") in ("thesis", "study") else "other"
        out.append((i, language.strip(), kind, quote.strip()))
    return out


# ── U-9: the same position under two names ───────────────────────────────────

Verdict = Literal["same", "different", "unsure"]


async def judge_identity(provider, pairs: list[dict[str, Any]]) -> dict[str, Verdict]:
    """One model call over every candidate pair; ``{}`` on any failure (the hub
    then asks the candidate — an unjudged pair is shown, never hidden)."""
    if not pairs:
        return {}
    try:
        with _stage("profile_entry_identity"):
            data = await provider.aparse_json(
                build_identity_prompt(pairs),
                system=IDENTITY_SYSTEM,
                temperature=0.0,
                max_tokens=200 + 40 * len(pairs),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("judge_identity: model call failed; pairs stay unjudged: %s", type(exc).__name__)
        clog.debug("judge_identity: model call failed; pairs stay unjudged", exc_info=True)
        return {}
    wanted = {str(p.get("pair_id")) for p in pairs}
    out: dict[str, Verdict] = {}
    for row in (data.get("verdicts") if isinstance(data, dict) else None) or []:
        if not isinstance(row, dict):
            continue
        pid, verdict = str(row.get("pair_id")), row.get("verdict")
        if pid in wanted and verdict in ("same", "different", "unsure"):
            out[pid] = verdict  # type: ignore[assignment]
    return out


# ── U-11: duplicate bullets between two entries ──────────────────────────────


@dataclass(frozen=True)
class DuplicatePair:
    target_index: int
    source_index: int
    proposal: str | None


async def find_duplicate_pairs(
    provider, target_bullets: list[str], source_bullets: list[str]
) -> list[DuplicatePair]:
    """The model names the pairs, each with its proposal (or ``None``).
    Indices out of range and repeated bullets are dropped."""
    if not target_bullets or not source_bullets:
        return []
    try:
        with _stage("profile_entry_duplicates"):
            data = await provider.aparse_json(
                build_duplicates_prompt(target_bullets, source_bullets),
                system=DUPLICATES_SYSTEM,
                temperature=0.1,
                max_tokens=400 + 200 * min(len(target_bullets), len(source_bullets)),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("find_duplicate_pairs: model call failed; no pairs offered: %s", type(exc).__name__)
        clog.debug("find_duplicate_pairs: model call failed; no pairs offered", exc_info=True)
        return []
    pairs: list[DuplicatePair] = []
    used_t: set[int] = set()
    used_s: set[int] = set()
    for row in (data.get("pairs") if isinstance(data, dict) else None) or []:
        if not isinstance(row, dict):
            continue
        try:
            ti = int(str(row.get("t", "")).lstrip("Tt")) - 1
            si = int(str(row.get("s", "")).lstrip("Ss")) - 1
        except ValueError:
            continue
        if not (0 <= ti < len(target_bullets) and 0 <= si < len(source_bullets)):
            continue
        if ti in used_t or si in used_s:
            continue
        used_t.add(ti)
        used_s.add(si)
        # M-1e: the proposal is the model's; the candidate confirms it.
        pairs.append(DuplicatePair(ti, si, _sentence_or_none(row.get("merged"))))
    return pairs


# ── RULING B-1 (U-7): a current role's goal/task-worded bullet ────────────────


async def judge_aspirations(provider, bullets: list[str]) -> set[int] | None:
    """ONE model call: the indices of ``bullets`` worded as a goal or a task
    still to be done. ``None`` on any failure (nothing is asked then — the
    question is a courtesy, never a gate). The judgement is the model's
    (ADR-062 cl. 1); code keeps only in-range indices."""
    if not bullets:
        return set()
    try:
        with _stage("profile_aspiration"):
            data = await provider.aparse_json(
                build_aspiration_prompt(bullets),
                system=ASPIRATION_SYSTEM,
                temperature=0.0,
                max_tokens=200 + 8 * len(bullets),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("judge_aspirations: model call failed; nothing asked: %s", type(exc).__name__)
        clog.debug("judge_aspirations: model call failed; nothing asked", exc_info=True)
        return None
    out: set[int] = set()
    for n in (data.get("items") if isinstance(data, dict) else None) or []:
        try:
            i = int(n) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(bullets):
            out.add(i)
    return out


# ── D-2: a not-applied import item that is already in the vault ───────────────


async def judge_already_present(
    provider,
    items: list[dict[str, Any]],
    existing: dict[str, list[dict[str, Any]]],
    *,
    system: str = PRESENT_SYSTEM,
    stage: str = "profile_not_applied_present",
    also_in: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, str] | None:
    """ONE model call: ``{item id: existing entry id}`` for every not-applied
    item the model judges to be an entry the vault already holds under another
    name. Code keeps only ids it offered for that item's own section; ``None``
    on any failure (nothing is hidden then — the item stays asked).

    D-5 reuses it for certificates an import has just added (``system`` =
    ``CERT_SAME_SYSTEM``, its own stage). D-2b: ``also_in`` names the further
    sections whose ids an item of a section may match (a skill item that is a
    held certificate)."""
    if not items:
        return {}
    try:
        with _stage(stage):
            data = await provider.aparse_json(
                build_present_prompt(items, existing),
                system=system,
                temperature=0.0,
                max_tokens=200 + 40 * len(items),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("judge_already_present: model call failed; items stay asked: %s", type(exc).__name__)
        clog.debug("judge_already_present: model call failed; items stay asked", exc_info=True)
        return None
    section_of = {str(i["item"]): i["section"] for i in items}
    offered = {sec: {str(e["id"]) for e in rows} for sec, rows in existing.items()}
    out: dict[str, str] = {}
    for row in (data.get("matches") if isinstance(data, dict) else None) or []:
        if not isinstance(row, dict):
            continue
        item, match = str(row.get("item")), row.get("existing")
        if item not in section_of or not isinstance(match, str):
            continue
        sections = (section_of[item], *((also_in or {}).get(section_of[item], ())))
        if any(match in offered.get(sec, set()) for sec in sections):
            out[item] = match
    return out
