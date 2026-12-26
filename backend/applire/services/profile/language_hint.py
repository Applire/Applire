# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A language named in an education entry leads to a question, never to a level —
ADR-111 cl. 5 (#895).

"Diplomarbeit auf Englisch" says something about a person's English and nothing
about its level. Three owners, kept apart (ADR-062, ADR-102):

* **The reading is the model's** — one small call over the education texts not read
  before: which text says it was written or studied in a foreign language.
* **The checks are code** — the quote stands in that text, the language is in the
  closed DE/EN name table, and the profile has no level for it.
* **The level is the person's** — a confirmation of kind :data:`KIND` with eight
  closed options. Only that click writes a level; "Nicht eintragen" writes nothing
  and the same hint is not asked again. An answer that names no option writes
  nothing and leaves the question open.

A failed call reads nothing: no text is marked as read, the next import tries again.
"""
from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

from applire.content_log import content_logger
from applire.schemas.profile import MasterProfileData, ProfileMetadata
from applire.services.profile.language_names import canonical_language, localized_language_name

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

KIND = "language_level"
CEFR: tuple[str, ...] = ("A1", "A2", "B1", "B2", "C1", "C2")
NATIVE = "native"
DECLINE = "none"
OPTION_KEYS: list[str] = [*CEFR, NATIVE, DECLINE]
#: At most this many texts per call (a profile's education section is short).
MAX_TEXTS = 40

_THESIS_NOUN = re.compile(
    r"\b(Diplomarbeit|Masterarbeit|Masterthesis|Bachelorarbeit|Bachelorthesis|Magisterarbeit|"
    r"Doktorarbeit|Dissertation|Promotion|Abschlussarbeit|Studienarbeit)\b",
    re.IGNORECASE,
)
_NOUN_FORM = {
    "masterthesis": "Masterthesis", "bachelorthesis": "Bachelorthesis", "promotion": "Dissertation",
}


def _fold(text: Any) -> str:
    return " ".join(str(text or "").split()).casefold()


def text_key(text: str) -> str:
    return hashlib.sha1(_fold(text).encode("utf-8")).hexdigest()[:12]


def hint_key(language: str) -> str:
    """One question per language: a second text naming it asks nothing new."""
    return canonical_language(language) or _fold(language)


def _texts(profile: MasterProfileData) -> list[tuple[str, str]]:
    """``(entry id, text)`` of every education text that can carry a hint."""
    out: list[tuple[str, str]] = []
    for e in profile.education:
        for text in (e.thesis_title, *e.bullets):
            if isinstance(text, str) and text.strip():
                out.append((e.id, " ".join(text.split())))
    return out


def has_level(profile: MasterProfileData, language: str) -> bool:
    """The profile states a level for this language (a mother tongue included)."""
    wanted = hint_key(language)
    return any(
        hint_key(lang.language) == wanted and str(lang.level or "").strip()
        for lang in profile.languages
    )


def unread_texts(profile: MasterProfileData) -> list[tuple[str, str]]:
    read = set(profile.metadata.language_hints_read) if profile.metadata else set()
    return [(eid, t) for eid, t in _texts(profile) if text_key(t) not in read][:MAX_TEXTS]


async def language_hint_ops(profile: MasterProfileData, provider: Any) -> list:
    """The hint call as one ``RecordLanguageHints`` op for the caller's own commit;
    ``[]`` when there is nothing to read or the call failed."""
    texts = unread_texts(profile)
    if not texts or provider is None:
        return []
    from applire.services.profile.decisions import judge_language_hints
    from applire.services.profile.reconcile.ops import LanguageHint, RecordLanguageHints

    try:
        found = await judge_language_hints(provider, [t for _eid, t in texts])
    except Exception as exc:  # noqa: BLE001 — a courtesy question never fails a write
        logger.warning("language hints skipped: %s", type(exc).__name__)
        return []
    if found is None:
        return []
    hints = []
    for index, language, kind, quote in found:
        entry_id, text = texts[index]
        if canonical_language(language) is None or not _fold(quote) or _fold(quote) not in _fold(text):
            continue
        hints.append(LanguageHint(entry_id=entry_id, language=language, kind=kind, quote=text))
    return [RecordLanguageHints(read=[text_key(t) for _e, t in texts], hints=hints)]


def _entry_label(profile: MasterProfileData, entry_id: str) -> str:
    entry = next((e for e in profile.education if e.id == entry_id), None)
    if entry is None:
        return ""
    return " · ".join(p.strip() for p in (entry.degree, entry.institution) if (p or "").strip())


def build_question(hint: Any, entry_label: str, dates: dict[str, Any]):
    """The mock's question (R2-1) for one hint, both languages."""
    from applire.services.profile.reconcile.confirmations import _build

    de = str(localized_language_name(hint.language, "de"))
    en = str(localized_language_name(hint.language, "en"))
    en = en[:1].upper() + en[1:]
    if hint.kind == "thesis":
        m = _THESIS_NOUN.search(hint.quote)
        noun = m.group(1) if m else "Abschlussarbeit"
        noun = _NOUN_FORM.get(noun.casefold(), noun[:1].upper() + noun[1:])
        lead_de = f"Du hast deine {noun} auf {de} geschrieben."
        lead_en = f"You wrote your thesis in {en}."
    else:
        lead_de = f"In deiner Ausbildung steht: „{hint.quote}“."
        lead_en = f"Your education says: “{hint.quote}”."
    options = [({"de": level, "en": level}, level) for level in CEFR]
    options.append(({"de": "Muttersprache", "en": "Native"}, NATIVE))
    options.append(({"de": "Nicht eintragen", "en": "Don't add it"}, DECLINE))
    return _build(
        f"{lead_de} In deinem Profil steht noch kein {de}niveau. Wie gut ist dein {de} heute?",
        f"{lead_en} Your profile has no {en} level yet. How good is your {en} today?",
        options,
        {
            "kind": KIND, "section": "languages", "language": en, "entry_id": hint.entry_id,
            "entry_label": entry_label, "quote": hint.quote, **dates,
        },
    )


def is_code_built(entry: Any) -> bool:
    """The option keys prove the question is this module's (the model cannot emit
    them: ``engine.strip_confirmation_extras``)."""
    keys = entry.get("option_keys") if isinstance(entry, dict) else getattr(entry, "option_keys", None)
    context = entry.get("context") if isinstance(entry, dict) else getattr(entry, "context", None)
    return (context or {}).get("kind") == KIND and list(keys or []) == OPTION_KEYS


def apply_record_hints(op: Any, profile: MasterProfileData, pending: list) -> None:
    if profile.metadata is None:
        profile.metadata = ProfileMetadata()
    meta = profile.metadata
    for key in op.read:
        if key not in meta.language_hints_read:
            meta.language_hints_read.append(key)
    for hint in op.hints:
        key = hint_key(hint.language)
        if key in meta.language_hints_asked or has_level(profile, hint.language):
            continue
        entry = next((e for e in profile.education if e.id == hint.entry_id), None)
        if entry is None:
            continue
        meta.language_hints_asked.append(key)
        pending.append(build_question(
            hint, _entry_label(profile, hint.entry_id),
            {"start_date": entry.start_date, "end_date": entry.end_date},
        ))


def chosen_level(entry: Any, chosen: str) -> str | None:
    """The option key the answer names, or ``None`` for anything else."""
    from applire.services.profile.reconcile.confirmations import resolve_option_key

    record = entry if isinstance(entry, dict) else entry.model_dump()
    key = resolve_option_key(record, chosen)
    return key if key in OPTION_KEYS else None


def level_to_write(entry: Any, key: str, profile: MasterProfileData) -> tuple[str, str] | None:
    """``(language name, level)`` for a chosen key, in the wording the profile's own
    language list uses; ``None`` when nothing is to be written."""
    if key not in OPTION_KEYS or key == DECLINE:
        return None
    context = entry.get("context") if isinstance(entry, dict) else entry.context
    language = str((context or {}).get("language") or "")
    if canonical_language(language) is None:
        return None
    held = [x.language for x in profile.languages if canonical_language(x.language)]
    english = held and all(
        _fold(localized_language_name(n, "en")) == _fold(n) and _fold(localized_language_name(n, "de")) != _fold(n)
        for n in held
    )
    lang = "en" if english else "de"
    level = key if key != NATIVE else ("Native" if lang == "en" else "Muttersprache")
    return str(localized_language_name(language, lang)), level


async def raise_after_write(db: Any, provider: Any, user_id: Any) -> bool:
    """The hint call behind a door that is no import (the education editor, an
    interview answer, testimony): reads the texts that door has just stored and parks
    the question. Runs after that door's own commit and never fails it. Returns
    whether something was recorded."""
    from applire.services.profile import _get_latest
    from applire.services.profile.commit import CommitProvenance, commit_ops

    if provider is None:
        return False
    try:
        record = await _get_latest(db, user_id)
        if record is None:
            return False
        ops = await language_hint_ops(MasterProfileData.model_validate(record.profile_json), provider)
    except Exception as exc:  # noqa: BLE001 — nothing written yet, so nothing to roll back
        logger.warning("language hint after a write skipped: %s", type(exc).__name__)
        clog.debug("language hint after a write skipped", exc_info=True)
        return False
    if not ops:
        return False
    try:
        # The call took seconds: write on the profile as it stands now.
        await db.refresh(record)
        await commit_ops(
            db, ops,
            CommitProvenance(source="manual_edit", intake="language_hint", actor="system"),
            record=record, grounding=None, snapshot=None, llm_provider=None,
        )
        await db.commit()
        return True
    except Exception as exc:  # noqa: BLE001 — a courtesy question never fails a write
        logger.warning("language hint after a write not recorded: %s", type(exc).__name__)
        clog.debug("language hint after a write not recorded", exc_info=True)
        await db.rollback()
        # A rollback expires every loaded row, and the door still answers from its own.
        for row in list(db.identity_map.values()):
            await db.refresh(row)
        return False
