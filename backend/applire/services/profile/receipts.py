# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The interview receipt as a summary of ONE session (ADR-040 amended
2026-10-22, D-B3V1; founder ruling V-1 = A).

UX audit 2026-10-20 (Marcus): the interview completion listed every
``FieldChange`` of every interview-sourced trail record — 38 rows over ~7
screens, list values joined with ", " into ".," fragments, a role's
``technologies`` list shown as if it were a bullet, the same fact once per
section it was written to, and no session scope (a second application re-showed
the first interview's rows).

This module is the ONE producer of the user-facing receipt. It is a VIEW: the
decision trail (``metadata.enrichment_history``) stays complete — it is the
audit and undo record — and is never rewritten here.

Everything below is a FACT about the write (ADR-062 clause 1): which section and
field an item went to, whether the same normalised text was written twice, which
entity holds it. Nothing judges whether two different sentences say the same
thing — that is the reconciler's job (ADR-082), not a receipt's.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

from applire.schemas.profile import (
    EnrichmentRecord,
    FieldChange,
    ImportReceiptSummary,
    MasterProfileData,
    MatchReceipt,
    ReceiptEntityCount,
    ReceiptFact,
    ReceiptGroup,
    ReceiptSummary,
    SecondName,
)
from applire.services.profile.entity_label import label_for
from applire.services.profile.reconcile.apply import _norm

_INTERVIEW_SOURCES = frozenset({"interview", "agent_interview"})

#: The fixed kind order "Das Wichtigste" reads in (a fact: the kind of entry;
#: not a judgement of importance between two entries of one kind).
_TOP_KINDS: tuple[str, ...] = (
    "story", "result", "position", "project", "certification", "responsibility",
)

#: Group order on the summary.
_SECTION_ORDER: tuple[str, ...] = (
    "work_experience", "projects", "volunteer_activities", "signature_stories",
    "skills", "certifications", "education", "languages", "publications",
    "professional_summary", "personal_info", "limits",
)

_ENGAGEMENT_SECTIONS = frozenset({"work_experience", "projects", "volunteer_activities"})
_BULLET_KIND = {"responsibilities": "responsibility", "achievements": "result", "technologies": "tool"}
_FLAT_KIND = {
    "skills": "skill", "certifications": "certification", "education": "education",
    "languages": "language", "publications": "detail",
}

_TOP_LIMIT = 5
_PREVIEW_LIMIT = 5


def _session_records(
    profile: MasterProfileData, session_id: str | None
) -> tuple[str | None, list[EnrichmentRecord]]:
    trail = profile.metadata.enrichment_history if profile.metadata else []
    interview = [r for r in trail if r.source in _INTERVIEW_SOURCES]
    if session_id is None:
        session_id = next(
            (r.source_session_id for r in reversed(interview) if r.source_session_id), None
        )
        if session_id is None:
            return None, []
    return session_id, [r for r in interview if r.source_session_id == session_id]


def _items(value: Any) -> list[str]:
    """A list value is one item per element; a scalar is one item."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if isinstance(v, (str, int, float)) and str(v).strip()]
    if isinstance(value, (str, int, float)):
        text = str(value).strip()
        return [text] if text else []
    return []


def _locate(profile: MasterProfileData, section: str, field: str, text: str) -> str | None:
    """The entity in ``section`` whose ``field`` list holds ``text`` — a lookup,
    for trail records written before ``FieldChange.entity_id`` existed."""
    key = _norm(text)
    for entity in getattr(profile, section, None) or []:
        values = getattr(entity, field, None)
        if isinstance(values, list) and any(_norm(v) == key for v in values if isinstance(v, str)):
            return getattr(entity, "id", None)
    return None


def _leaves(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _leaves(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _leaves(v)
    elif isinstance(value, (str, int, float)):
        yield _norm(str(value).strip())


class _RecordedNow:
    """RULING F-2 (2026-12-26) — is a fact a turn wrote still in the profile?

    The trail says what each turn wrote; a no that was taken back, an entry that
    was removed or an answer that was undone stays on it. The interview summary
    names only what the profile holds now, so every fact is looked up there: a
    limit among the recorded denials, a story by its title, everything else as a
    value of its section (an engagement's line may have moved to another
    engagement). A literal lookup, no judgement: a line reworded since is not
    this answer's line any more."""

    def __init__(self, profile: MasterProfileData) -> None:
        self._profile = profile
        denied = profile.metadata.denied_concepts if profile.metadata else []
        self._limits = {_norm(d.concept) for d in denied}
        self._titles = {_norm(s.title) for s in profile.signature_stories if s.title}
        self._values: dict[str, set[str]] = {}

    def _section(self, section: str) -> set[str] | None:
        names = _ENGAGEMENT_SECTIONS if section in _ENGAGEMENT_SECTIONS else {section}
        key = "engagements" if section in _ENGAGEMENT_SECTIONS else section
        if key not in self._values:
            if not all(hasattr(self._profile, n) for n in names):
                return None  # not a profile section: nothing to look it up in
            dump = self._profile.model_dump(mode="json", include=set(names))
            self._values[key] = set(_leaves(dump))
        return self._values[key]

    def __call__(self, fact: ReceiptFact) -> bool:
        text = _norm(fact.text)
        if fact.kind == "limit":
            return text in self._limits
        if fact.kind == "story":
            return text in self._titles
        if fact.kind in ("position", "project") and fact.entity_label:
            return True  # the label was read from the entry itself
        values = self._section(fact.section)
        return values is None or text in values


def _raw_facts(change: FieldChange, profile: MasterProfileData) -> Iterable[ReceiptFact]:
    section, field = change.section, change.field
    if section == "metadata":
        if field == "denied_concepts":
            # G-5 — a withdrawn denial names its concept on `old_value`.
            value = change.old_value if change.action == "removed" else change.new_value
            for text in _items(value):
                yield ReceiptFact(key="", section="limits", kind="limit", action=change.action, text=text)
        return  # every other metadata change is bookkeeping, not a fact
    if section == "signature_stories":
        story = change.new_value if isinstance(change.new_value, dict) else {}
        title = str(story.get("title") or field or "").strip()
        if title:
            yield ReceiptFact(
                key="", section=section, kind="story", action=change.action, text=title,
                detail=(str(story.get("outcome")).strip() or None) if story.get("outcome") else None,
            )
        return
    if section in _ENGAGEMENT_SECTIONS:
        if field in _BULLET_KIND:
            for text in _items(change.new_value):
                entity_id = change.entity_id or _locate(profile, section, field, text)
                yield ReceiptFact(
                    key="", section=section, kind=_BULLET_KIND[field], action=change.action,
                    text=text, entity_label=label_for(profile, entity_id),
                )
            return
        label = label_for(profile, change.entity_id)
        if change.action == "added" and field in {"company", "name", "organization"}:
            kind = "project" if section == "projects" else "position"
            for text in _items(change.new_value):
                yield ReceiptFact(
                    key="", section=section, kind=kind, action=change.action,
                    text=label or text, entity_label=label,
                )
            return
        for text in _items(change.new_value):
            yield ReceiptFact(
                key="", section=section, kind="detail", action=change.action,
                text=text, entity_label=label,
            )
        return
    if section in _FLAT_KIND:
        if field == "aliases":
            return  # an alternate name for an entry already there — bookkeeping
        for text in _items(change.new_value):
            yield ReceiptFact(key="", section=section, kind=_FLAT_KIND[section], action=change.action, text=text)
        return
    for text in _items(change.new_value):
        yield ReceiptFact(key="", section=section, kind="detail", action=change.action, text=text)


def summarize_session_receipts(
    profile: MasterProfileData, session_id: str | None
) -> ReceiptSummary:
    """The receipt summary of one interview session (latest when ``None``)."""
    sid, records = _session_records(profile, session_id)
    facts, groups, top = _summarize(profile, records, recorded_now=_RecordedNow(profile))
    return ReceiptSummary(
        session_id=sid,
        answers=len(records),
        facts_total=len(facts),
        groups=groups,
        top=top,
        facts=facts,
    )


def _summarize(
    profile: MasterProfileData, records: list[EnrichmentRecord],
    recorded_now: _RecordedNow | None = None,
) -> tuple[list[ReceiptFact], list[ReceiptGroup], list[ReceiptFact]]:
    """One fact per written item across ``records``, grouped per section (the
    interview receipt and the import summary share this — ADR-066)."""
    facts: list[ReceiptFact] = []
    by_key: dict[str, ReceiptFact] = {}
    for record in records:
        for change in record.changes:
            for fact in _raw_facts(change, profile):
                key = _norm(fact.text)
                if not key or (recorded_now is not None and not recorded_now(fact)):
                    continue
                if fact.kind == "limit":
                    key = f"limit:{key}"
                seen = by_key.get(key)
                if seen is not None:
                    if seen.kind == "tool" and fact.kind == "skill":
                        # One fact, listed where the vault keeps capabilities:
                        # under Skills, "also at <role>" (the technologies row).
                        seen.also_in = [seen.section, *seen.also_in]
                        seen.section, seen.kind = fact.section, fact.kind
                    elif fact.section != seen.section and fact.section not in seen.also_in:
                        seen.also_in.append(fact.section)
                    if seen.entity_label is None and fact.entity_label:
                        seen.entity_label = fact.entity_label
                    continue
                fact.key = key
                by_key[key] = fact
                facts.append(fact)

    order = {s: i for i, s in enumerate(_SECTION_ORDER)}
    facts.sort(key=lambda f: order.get(f.section, len(order)))  # stable: trail order within

    groups: list[ReceiptGroup] = []
    for section in dict.fromkeys(f.section for f in facts):
        members = [f for f in facts if f.section == section]
        entities = Counter(f.entity_label for f in members if f.entity_label)
        preview = [f.text for f in members[:_PREVIEW_LIMIT]]
        groups.append(ReceiptGroup(
            section=section,
            count=len(members),
            entities=[ReceiptEntityCount(label=label, count=n) for label, n in entities.items()],
            preview=preview,
            more=len(members) - len(preview),
        ))

    rank = {k: i for i, k in enumerate(_TOP_KINDS)}
    top = sorted((f for f in facts if f.kind in rank), key=lambda f: rank[f.kind])[:_TOP_LIMIT]

    return facts, groups, top


_IMPORT_SOURCES = frozenset({"cv_upload", "cv_paste", "linkedin_import", "xing_import"})


#: The one change the first upload's record carries (``services/profile``
#: ``_make_enrichment_record(..., new_value="initial import")``).
_CREATION_MARK = "initial import"


def _is_creation_record(record: EnrichmentRecord) -> bool:
    """783:260 — the record of the upload that CREATED the profile: it carries
    the bookkeeping change, not one change per item it wrote."""
    return any(c.section == "*" and c.new_value == _CREATION_MARK for c in record.changes)


def _current_section_sizes(profile: MasterProfileData) -> list[ReceiptGroup]:
    """The profile's list sections with their entry counts, in receipt order —
    a count of what is stored, labelled in the UI as the profile's current state."""
    groups: list[ReceiptGroup] = []
    for section in _SECTION_ORDER:
        value = getattr(profile, section, None)
        if isinstance(value, list) and value:
            groups.append(ReceiptGroup(section=section, count=len(value)))
    return groups


def second_names(profile: MasterProfileData, record: EnrichmentRecord | None) -> list[SecondName]:
    """RULING R2-12 — the other-language names ``record``'s import kept, as the profile
    holds them NOW: a removed one is gone, a swapped one shows swapped."""
    from applire.services.profile.names import recorded
    from applire.services.profile.reconcile.op_receipt import entry_label
    from applire.services.profile.reconcile.second_wording import KEPT

    out = []
    for c in record.changes if record is not None else ():
        if c.rationale_key != KEPT:
            continue
        entry = next((e for e in getattr(profile, c.section) if e.id == c.entity_id), None)
        pair = recorded(entry, c.field) if entry is not None else {}
        came_from, brought = next(
            ((k, v) for k, v in c.new_value.items() if _norm(v) != _norm(c.old_value)), (None, None)
        )
        added = next((k for k, v in pair.items() if _norm(v) == _norm(brought)), None)
        if len(pair) == 2 and added:
            out.append(SecondName(
                section=c.section, entry_id=entry.id, field=c.field, entry_label=entry_label(c.section, entry),
                de=pair["de"], en=pair["en"], added=added, came_from=came_from,
            ))
    return out


def last_import(profile: MasterProfileData) -> EnrichmentRecord | None:
    trail = profile.metadata.enrichment_history if profile.metadata else []
    return next((r for r in reversed(trail) if r.source in _IMPORT_SOURCES), None)


def summarize_last_import(
    profile: MasterProfileData, file_name: str | None = None
) -> ImportReceiptSummary:
    """R2-8 (9) (Hazelnut build 4, ruling V-2 = A) — the user-language summary
    of the LAST import, where "See what was combined" lands (#import-summary):
    what the merge wrote (one fact per item, grouped per section — the same
    producer as the interview receipt), the pairs it recognised as already
    present (FS-6: one question each unless answered or a language-table
    fact), the bindings it kept apart, and the restatements it held back.
    A VIEW of the stored record; the trail is never rewritten here."""
    record = last_import(profile)
    if record is None:
        return ImportReceiptSummary()
    if _is_creation_record(record):
        groups = _current_section_sizes(profile)
        return ImportReceiptSummary(
            record_id=record.id,
            timestamp=record.timestamp,
            source=record.source,
            file_name=file_name,
            added_total=sum(g.count for g in groups),
            groups=groups,
            created=True,
            not_applied_total=len(record.not_applied),
        )
    facts, groups, _top = _summarize(profile, [record])
    # Names kept from the other language are no fact of an entry; they have their own block.
    kept = second_names(profile, record)
    pairs: dict[tuple[str, str], MatchReceipt] = {}
    for m in record.matched:
        if m.undone_at is not None or _norm(m.incoming) == _norm(m.existing):
            continue
        pairs.setdefault((m.entity_id, _norm(m.incoming)), m)
    return ImportReceiptSummary(
        record_id=record.id,
        timestamp=record.timestamp,
        source=record.source,
        file_name=file_name,
        added_total=len(facts) + len(kept),
        groups=groups,
        facts=facts,
        matched=list(pairs.values()),
        kept_separate=list(record.kept_separate),
        restated=list(record.restated),
        second_names=kept,
        not_applied_total=len(record.not_applied),
    )
