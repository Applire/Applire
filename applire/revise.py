# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Wishes: the person says what should be different, and only what really happened is reported.

A model says "done" whether or not it worked. So its changes are tried on a copy first. If the
program has to refuse any of them, nothing is changed yet, and the model hears why and gets a
second go. Its answer to the person is then about something it knows.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel

from .check import numbers, unknown_terms
from .llm import LLM, Call
from .models import (
    CV,
    Certificate,
    CVStation,
    Evidence,
    Fact,
    LanguageSkill,
    Letter,
    Line,
    Profile,
    Skill,
    SkillGroup,
    Source,
    Station,
    Wish,
)
from .prompts import LANGUAGE_NAMES, prompt
from .record import add_titles, claims, clean_date, find, merge, promotes, shown_text
from .render import recipient
from .talk import known_ids
from .write import (
    Brief,
    Doc,
    EditOut,
    apply_edits,
    fresh_ids,
    insert,
    lines_of,
    outline,
    review,
    row_of_skills,
    theirs,
    tidy_line,
)

NEWS = Literal["fact", "skill", "language", "certificate", "title", "start", "end", "same"]


class NewsOut(BaseModel):
    kind: NEWS
    text: str
    level: str
    about: str


class AdditionOut(BaseModel):
    after: str
    text: str
    facts: list[str]


class RevisionOut(BaseModel):
    learned: list[NewsOut]
    edits: list[EditOut]
    additions: list[AdditionOut]
    skills_place: Literal["as_it_is", "before_career", "after_career"]
    most_pages: int
    recipient: str = ""
    reply: str


@dataclass
class Revision:
    """What came of a wish."""

    doc: Doc
    profile: Profile
    reply: str
    learned: list[str] = field(default_factory=list)  # ids of what is new in the record
    refused: list[str] = field(default_factory=list)
    gone: set[str] = field(default_factory=set)  # lines that went with their station
    recipient: str = ""  # the lines above a letter, if they are to change


async def revise(
    llm: LLM,
    brief: Brief,
    doc: Doc,
    wish: Wish,
    earlier: list[Wish],
    source: Source,
    current: Callable[[], Profile],
) -> Revision:
    """`current` gives the record as it is at that moment. Nothing is awaited after the last call."""
    refused: list[str] = []
    before = "\n".join(w.wish for w in earlier if not w.via)
    for last in (False, True):
        out = await _ask(llm, brief, doc, wish, earlier, refused)
        result = attempt(doc, current(), out, brief, wish, source, last, before)
        refused = result.refused
        if not refused:
            break
    return result


async def _ask(
    llm: LLM, brief: Brief, doc: Doc, wish: Wish, earlier: list[Wish], refused: list[str]
) -> RevisionOut:
    parts = [
        brief.dossier(),
        f"<document>\n{outline(doc, brief.profile)}\n\n{_lists(doc)}\n</document>",
    ]
    if isinstance(doc, Letter):
        parts.append("<recipient>\n" + "\n".join(recipient(brief.job)) + "\n</recipient>")
    if earlier:
        said = "\n".join(f"The person: {w.wish}\nYou: {w.reply}" for w in earlier)
        parts.append(f"<before>\n{said}\n</before>")
    parts.append(f"<request>\n{wish.wish}\n</request>")
    parts.append(
        f"The request is about line {wish.line} only."
        if wish.line
        else "The request is about the document."
    )
    if refused:
        parts.append(
            "<refused>\nYou have tried this once. Nothing has been changed yet, because the"
            " program could not accept these parts:\n"
            + "\n".join(f"- {x}" for x in refused)
            + "\n</refused>\nReturn all changes again, without what is not possible, and say in"
            " `reply` what did not work and why."
        )
    return await llm.ask(
        Call(
            task="revise",
            system=prompt(
                "revise",
                ui_language=LANGUAGE_NAMES[brief.ui],
                language=LANGUAGE_NAMES[brief.language],
                style=brief.style,
                look={"de": "Aussehen", "en": "Look"}[brief.ui],
            ),
            user="\n\n".join(parts),
            schema=RevisionOut,
            effort="medium",
            max_tokens=20_000,
        ),
        RevisionOut,
    )


def _lists(doc: Doc) -> str:
    """The parts of a CV that only a wish touches."""
    if isinstance(doc, Letter):
        return ""
    rows = [f"[{x.id} language] {x.name} ({x.level})" for x in doc.languages]
    rows += [f"[{c.id} certificate] {c.name}" for c in doc.certificates]
    rows.append(f"The skills stand {'before' if doc.skills_first else 'after'} the career.")
    return "\n".join(rows)


def attempt(
    doc: Doc,
    profile: Profile,
    out: RevisionOut,
    brief: Brief,
    wish: Wish,
    source: Source,
    careful: bool = False,
    before: str = "",
) -> Revision:
    """The changes on copies of document and record. `careful`: with refusals left, remove nothing."""
    result = _attempt(doc, profile, out, brief, wish, source, before)
    if careful and result.refused:
        out = out.model_copy(update={"edits": [e for e in out.edits if e.text.strip()]})
        result = _attempt(doc, profile, out, brief, wish, source, before)
        result.refused = result.refused or ["removing"]
    return result


def _attempt(
    doc: Doc,
    profile: Profile,
    out: RevisionOut,
    brief: Brief,
    wish: Wish,
    source: Source,
    before: str,
) -> Revision:
    result = Revision(doc.model_copy(deep=True), profile.model_copy(deep=True), out.reply)
    edits, additions = list(out.edits), list(out.additions)
    if wish.line:
        edits, additions = [e for e in edits if e.id == wish.line], []
    if wish.via:
        edits, additions = _without_hearsay(result, edits, additions)
    else:
        said = f"{before}\n{source.text}"
        learned = [_take_in(result, n, source, said, brief.ui) for n in out.learned]
        result.learned = [i for i in learned if i]
    for change in [*edits, *additions]:
        change.facts = [i for f in change.facts for i in (result.learned if f == "told" else [f])]
    if isinstance(result.doc, CV):
        _show_news(result)
        if out.skills_place != "as_it_is":
            result.doc.skills_first = out.skills_place == "before_career"
        if out.most_pages:
            result.doc.pages = max(1, min(3, out.most_pages))
    for edit in edits:
        _edit(result, edit)
    if isinstance(result.doc, Letter) and not wish.line and out.recipient.strip():
        _readdress(result, out.recipient, brief, wish)
    ids = fresh_ids(result.doc)
    for add in additions:
        _add(result, add, ids())
    _check(result, doc, brief, wish)
    return result


def _without_hearsay(
    result: Revision, edits: list[EditOut], additions: list[AdditionOut]
) -> tuple[list[EditOut], list[AdditionOut]]:
    """A wish that came through an agent changes the wording, never the facts.

    What it says about the person is not evidence, and lines they wrote themselves stay.
    """
    known = known_ids(result.profile) | {"motivation", "terms"}
    own = theirs(result.doc)
    good, new = [], []
    for edit in edits:
        if edit.id in own:
            result.refused.append(f"{edit.id} was written by the person, only they can change it")
        elif not set(edit.facts) <= known:
            result.refused.append(f"“{edit.text}”: the record does not show this")
        else:
            good.append(edit)
    for add in additions:
        if add.facts and set(add.facts) <= known:
            new.append(add)
        else:
            result.refused.append(f"“{add.text}”: the record does not show this")
    return good, new


# --- What the wish says about the person ---------------------------------------------------------


def _take_in(result: Revision, news: NewsOut, source: Source, said: str, ui: str) -> str:
    """Into the record, if the person really said it. Returns the id under which it is there.

    `said` is this wish and those before it: "Call me team lead", and then "Yes, since May".
    """
    profile, text = result.profile, news.text.strip()
    if not text:
        return ""
    if news.kind == "same":
        return _unite(result, news.about, text, ui)
    thing = find(profile, news.about)
    before = " ".join(str(v) for v in thing.model_dump().values()) if thing else ""
    names = unknown_terms(f"{text} {news.level}", f"{source.text} {shown_text(profile)}")
    if names or numbers(text) - numbers(source.text) - numbers(before):
        result.refused.append(f"“{text}”: the person did not say that")
        return ""
    evidence = Evidence(source=source.id, quote=source.text[:300])
    if news.kind in ("title", "start", "end"):
        if not isinstance(thing, Station):
            result.refused.append(f"“{text}”: say in `about` which station this is")
            return ""
        if news.kind == "title":
            if promotes(text, thing) and not claims(said, text):
                result.refused.append(
                    f"“{text}” is a higher rank than the record shows, and the person did not say so"
                )
                return ""
            add_titles(profile, thing, [text], ui, ask=False)
        elif value := clean_date(text):
            setattr(thing, news.kind, value)
        return thing.id
    if news.kind == "fact":
        if isinstance(thing, Fact):
            thing.text = text
            thing.evidence.append(evidence)
            return thing.id
        fact = Fact(id=profile.new_id("f"), text=text, evidence=[evidence])
        (thing.facts if isinstance(thing, Station) else profile.general).append(fact)
        return fact.id
    profile.limits = [x for x in profile.limits if text.casefold() not in x.text.casefold()]
    pool = {
        "skill": profile.skills,
        "language": profile.languages,
        "certificate": profile.certificates,
    }[news.kind]
    known = thing if thing in pool else None
    known = known or next((x for x in pool if x.name.casefold() == text.casefold()), None)
    if isinstance(known, LanguageSkill):
        known.level = news.level.strip() or known.level
    if known:
        return known.id
    if news.kind == "skill":
        profile.skills.append(Skill(id=profile.new_id("k"), name=text, evidence=[evidence]))
        return profile.skills[-1].id
    if news.kind == "language":
        profile.languages.append(
            LanguageSkill(id=profile.new_id("s"), name=text, level=news.level.strip())
        )
        return profile.languages[-1].id
    profile.certificates.append(Certificate(id=profile.new_id("c"), name=text))
    return profile.certificates[-1].id


def _unite(result: Revision, gone: str, kept: str, ui: str) -> str:
    """The person says that two entries are one piece of work."""
    if not merge(result.profile, gone, kept, ui=ui):
        result.refused.append(f"{gone} and {kept} cannot be put together")
        return ""
    doc = result.doc
    for line in lines_of(doc):
        line.facts = list(dict.fromkeys(kept if i == gone else i for i in line.facts))
    if isinstance(doc, CV):
        for station in [s for s in doc.stations if s.station == gone]:
            result.gone |= {gone, *(x.id for x in station.lines)}
            doc.stations.remove(station)
    return kept


def _show_news(result: Revision) -> None:
    """Languages and certificates are lists that follow the record."""
    doc, profile = result.doc, result.profile
    assert isinstance(doc, CV)
    for x in profile.languages:
        if x.id in result.learned:
            shown = next((y for y in doc.languages if y.id == x.id), None)
            if shown:
                shown.level = x.level
            else:
                doc.languages.append(x.model_copy())
    shown_ids = {c.id for c in doc.certificates}
    doc.certificates += [
        c.model_copy()
        for c in profile.certificates
        if c.id in result.learned and c.id not in shown_ids
    ]


# --- Changing the document --------------------------------------------------------------------------


def _edit(result: Revision, edit: EditOut) -> None:
    doc, profile, text = result.doc, result.profile, edit.text.strip()
    if any(x.id == edit.id for x in lines_of(doc)):
        if not apply_edits(doc, [edit], profile):
            result.refused.append(f"{edit.id} cannot be empty")
        return
    if isinstance(doc, CV) and _edit_frame(result, doc, edit, text):
        return
    if text or edit.id not in result.gone:
        result.refused.append(f"there is no line {edit.id}")


def _edit_frame(result: Revision, doc: CV, edit: EditOut, text: str) -> bool:
    """What is not a line: stations with their titles, rows of skills, languages, certificates."""
    profile = result.profile
    for pool in (doc.stations, doc.skills, doc.languages, doc.certificates):
        for index, thing in enumerate(pool):
            if edit.id != (thing.station if isinstance(thing, CVStation) else thing.id):
                continue
            if not text:
                del pool[index]
            elif isinstance(thing, SkillGroup):
                _edit_skills(result, thing, edit)
            elif isinstance(thing, LanguageSkill):
                name, _, level = text.rstrip(")").partition("(")
                own = find(profile, thing.id)
                known = {thing.level, own.level if isinstance(own, LanguageSkill) else ""}
                if level.strip().casefold() not in {x.casefold() for x in known}:
                    result.refused.append(
                        f"“{text}”: the record says {thing.level or 'no level'}. If the person"
                        " corrected it, put it into `learned`"
                    )
                thing.name = name.strip() or thing.name
            elif isinstance(thing, Certificate):
                if unknown_terms(text, shown_text(profile)):
                    result.refused.append(f"“{text}”: the record does not show this certificate")
                else:
                    thing.name = text
            else:
                apply_edits(doc, [edit], profile)
                if doc.stations[index].title != text:
                    result.refused.append(
                        f"the title “{text}” is a higher rank than the record shows for {edit.id}."
                        " Only if the person says they hold it, it can go into `learned`"
                    )
            return True
    return False


def _edit_skills(result: Revision, group: SkillGroup, edit: EditOut) -> None:
    label, items, missing = row_of_skills(edit, group.items, result.profile)
    if missing:
        result.refused.append(f"the record does not show these skills: {', '.join(missing)}")
    if items:
        group.label, group.items = label or group.label, items
        group.facts = list(dict.fromkeys([*edit.facts, *group.facts]))


def _readdress(result: Revision, text: str, brief: Brief, wish: Wish) -> None:
    """A wrong street is worse than none, so every number and name must have been given."""
    given = "\n".join([wish.wish, brief.ad, *recipient(brief.job)])
    if numbers(text) - numbers(given) or unknown_terms(text, given):
        result.refused.append(f"“{text}”: neither the person nor the ad gave this address")
    else:
        result.recipient = text


def _add(result: Revision, add: AdditionOut, line_id: str) -> None:
    doc = result.doc
    text = tidy_line(doc, add.text)
    if not text:
        return
    if isinstance(doc, CV):
        rows = [g.id for g in doc.skills]
        if add.after == "skills" or add.after in rows:
            label, items, missing = row_of_skills(
                EditOut(id="", text=text, facts=add.facts), [], result.profile
            )
            if missing or not label:
                what = ", ".join(missing) or text
                result.refused.append(f"the record does not show these skills: {what}")
            if items and label:
                place = rows.index(add.after) + 1 if add.after in rows else len(rows)
                row = SkillGroup(id=line_id, label=label, items=items, facts=add.facts)
                doc.skills.insert(place, row)
            return
    if not insert(doc, add.after, Line(id=line_id, text=text, facts=add.facts)):
        result.refused.append(f"nothing can be put after “{add.after}”: {text}")


def _check(result: Revision, before: Doc, brief: Brief, wish: Wish) -> None:
    """What was changed has to hold, like everything else on the page."""
    old = {line.id: line.text for line in lines_of(before)}
    changed = {x.id: x.text for x in lines_of(result.doc) if old.get(x.id) != x.text}
    judged = Brief(**{**vars(brief), "profile": result.profile, "told": ""})
    for remark in review(result.doc, judged):
        if remark.hard and remark.line in changed:
            result.refused.append(f"“{changed[remark.line]}”: {remark.text}")


# --- What came of it -----------------------------------------------------------------------------------


def wording(doc: Doc) -> dict[str, str]:
    """Everything a wish can change, by id."""
    said = {line.id: line.text for line in lines_of(doc)}
    if isinstance(doc, Letter):
        return said
    said |= {s.station: s.title or "-" for s in doc.stations}
    said |= {g.id: f"{g.label}: {', '.join(g.items)}" for g in doc.skills}
    said |= {x.id: f"{x.name} ({x.level})" for x in doc.languages}
    said |= {c.id: c.name for c in doc.certificates}
    return said | {"skills first": str(doc.skills_first), "pages": str(doc.pages or "")}


def differences(before: dict[str, str], after: dict[str, str]) -> list[dict[str, str]]:
    return [
        {"id": i, "before": before.get(i, ""), "after": after.get(i, "")}
        for i in {**before, **after}
        if before.get(i, "") != after.get(i, "")
    ]
