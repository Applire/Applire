# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which line of a held ``terminal-review`` card is a POINT the person decides, and which
is ADVICE that never holds the download (founder ruling DH-1, 2026-11-25, "truth holds";
main-session default MD-G32 for code facts).

One source for the producer (``terminal_review_outcome._check_notes``, which never hides
a point behind a "… and N more" line) and the hold (``review_signals``).

* A reviewer ``finding`` is advice only when the class call (``services/point_class``)
  classed it ``coverage`` or ``form``. A missing or unknown class is truth.
* A deterministic code fact (``kind: code``) is classed by its check KEY. The two lists
  below say what each check asserts. A key on neither list is a point (fails closed),
  and ``tests/unit/test_dh_fix2_point_rules.py`` fails until the key is put on one.
* The hold is MONOTONE: adding advice never releases a point. A truth-type code fact is a
  point whatever any finding's class is.
"""
from __future__ import annotations

#: Card lines that are always points: the Oracle/ATS truth keys, an audit that did not
#: re-check the shipped content, a review state that did not read it.
POINT_KEY_PREFIXES = ("oracle.", "audit.", "review.")

#: Code facts about TRUTH: the document states something the profile does not back as
#: written. Always a point.
TRUTH_CODE_KEYS: dict[str, str] = {
    "cv.identifier_not_in_profile": "a standard or certificate identifier the profile never states",
    "letter.names": "an employer or institution named in the body that is not a recorded name",
    "letter.identifier": "a standard or certificate identifier the profile never states",
    "letter.duration": "a duration the candidate never stated",
    "letter.new_figure": "a figure no source states",
    "letter.figure": "a figure tied to an owner the profile does not record for it",
    "letter.critic_numeric": "a figure that differs from the one the profile records",
    "letter.availability": "an availability or start date the candidate did not give",
    "letter.limit": "a limit (a denial) the candidate never stated",
    "letter.limit_held": "a lack of an item the profile holds as the candidate's own",
}

#: ADR-103 cl. 5b/5e (SG-13): the comparisons' own findings about a skills entry or the
#: summary. They are FACTS the statement call reads; the call decides the statement. Never
#: a point, never advice to the writer (``cv_v2.v2_checks`` does not send them).
FACT_CODE_KEYS: dict[str, str] = {
    "cv.skill_module_unbacked": "fact — a skills entry joins a module the profile does not record by name",
    "cv.summary_posting_term": "fact — the summary uses posting words the candidate never used or confirmed",
    "cv.skill_posting_term": "fact — a skills entry in posting words the candidate never used or confirmed",
    "cv.skill_untied": "fact — a skills entry with no deterministic tie to a competence the profile records",
}

#: Code facts about COVERAGE or FORM: what the document shows of the posting, or its
#: shape, length and spelling — the claims themselves are backed. Never a point.
ADVICE_CODE_KEYS: dict[str, str] = {
    # MD-G36 (X-3a): these two report a value the WRITER returned that the COMPOSER
    # refused — ``cv_v2.compose_v2`` delivers the stored value on every path
    # (``pick_recorded`` → stored name for role, employer, degree, institution and
    # language name; the stored line for a budget whose figure changed; the stored
    # level for an upsold level code). The page is true; nothing to decide.
    "cv.level_code_changed": "the composer kept the stored language level; the writer's other level is not on the page",
    "cv.recorded_name": "the composer kept the stored name (or budget line); the writer's other form is not on the page",
    "cv.role_budget": "form — more bullets in a role than its budget",
    "cv.page_length": "form — the rendered page count over its target",
    "cv.empty_project": "form — a project listed without a bullet",
    "cv.language_shape": "form — the translation changed the number of entries",
    "cv.language_mixed": "form — items not written in the document language",
    "cv.skill_spelling": "form — a recorded skill written differently; the competence is backed",
    "cv.skills_cap": "form — the skills list over its cap",
    "cv.skills_cap_held": "form — entries kept out for the skills cap",
    "cv.skill_duplicate": "form — two skills entries that repeat each other",
    "cv.vault_field_missing": "coverage — a profile field the writer did not return",
    "cv.scope_evidence_missing": "coverage — an attested scale line the CV leaves out",
    "cv.claim_missing": "coverage — a claimable term the profile backs is absent",
    "cv.skill_without_bullet": "coverage — a backed skill no bullet states",
    "cv.project_missing": "coverage — a project the posting asks for is absent",
    "cv.project_not_mentioned": "coverage — a profile project neither shown nor mentioned",
    "cv.skill_named_in_bullet": "coverage — a skill named in a bullet, absent from the list",
    "letter.language": "form — sentences not in the letter's language",
    "letter.page_length": "form — the rendered letter over its page norm",
    "letter.salutation": "form — the salutation missing or run into the opening sentence",
    "letter.signoff": "form — the sign-off repeated in the body",
    "letter.closing": "form — no closing paragraph",
}

ADVICE_CLASSES = ("coverage", "form")


#: Advisory code facts whose ``subjects`` are terms (a competence, a skill, a project) —
#: a reviewer finding naming one of them restates the fact. Not the facts whose subjects
#: are employers or pages (``cv.role_budget``, ``cv.page_length`` …): naming an employer
#: restates nothing.
_TERM_SUBJECT_KEYS = frozenset(
    k for k, v in ADVICE_CODE_KEYS.items() if v.startswith("coverage")
) | {"cv.skill_spelling", "cv.skill_duplicate", "cv.skills_cap", "cv.skills_cap_held"}


#: GB-26 (ADR-048 am. 2026-11-30, decision 4): the optional note naming the posting terms
#: the profile backs that the delivered document does not use (``kind: note`` — never a
#: point). :func:`advisory_class_restated` reads it like a coverage code fact.
MISSING_TERMS_NOTE_KEYS = frozenset({"cv.missing_terms", "letter.missing_terms"})


def advisory_class(key: str) -> str:
    """The class of an advisory code fact: ``coverage`` or ``form`` (its description's
    first word; the composer facts are ``form``)."""
    return "coverage" if ADVICE_CODE_KEYS.get(key, "").startswith("coverage") else "form"


#: The words that join subjects in an anchor ("MES, API strategy, and integration
#: governance"). Closed list.
_JOINERS = frozenset({"and", "or", "und", "oder", "sowie", "as", "well", "&", "the", "die", "der", "das"})


def _only_subjects(anchor_norm: str, subjects: list[str]) -> bool:
    """Is the (normalised) anchor made of the subjects alone, joined by commas and
    :data:`_JOINERS`? Longest subject first, each removed where it stands."""
    import re as _re
    from applire.services.ats_audit import _norm

    rest = f" {anchor_norm} "
    hit = False
    for sub in sorted({_norm(x) for x in subjects if x.strip()}, key=len, reverse=True):
        pattern = r"(?<!\w)" + _re.escape(sub) + r"(?!\w)"
        if _re.search(pattern, rest):
            rest, hit = _re.sub(pattern, " ", rest), True
    left = [w for w in _re.findall(r"\w+|&", rest) if w not in _JOINERS]
    return hit and not left


def advisory_class_restated(text: str, notes: list[dict], anchor: str = "") -> str | None:
    """GB-16: the class of the advisory code fact among ``notes`` that the finding
    ``text`` restates, else ``None``. A finding restates a fact when its text names one
    of the fact's term subjects (the product's presence reading) and its ``anchor`` —
    the document words it is about, when it names them — is made of those subjects alone
    (:func:`_only_subjects`): a finding anchored on other words (the bullet that states a
    level, a title) is about those words and keeps its own class. ``coverage`` wins over
    ``form``."""
    from applire.services.ats_audit import _norm, surface_present, surface_present_whole_token

    def _names(subject: str, t: str) -> bool:
        # a short subject ("S3") only as a whole token
        return (surface_present if len(subject.strip()) >= 4 else surface_present_whole_token)(subject, t)

    t = _norm(text or "")
    a = _norm(anchor or "")
    found: set[str] = set()
    for n in notes:
        key = str(n.get("key") or "")
        if n.get("kind") == "note" and key in MISSING_TERMS_NOTE_KEYS:
            # GB-26: the missing-terms note is coverage advice like a coverage code fact
            pass
        elif n.get("kind") != "code" or key not in _TERM_SUBJECT_KEYS:
            continue
        subjects = [s for s in (n.get("subjects") or []) if isinstance(s, str) and len(s.strip()) >= 2]
        named = [s for s in subjects if _names(s, t)]
        if named and (not a or _only_subjects(a, subjects)):
            found.add("coverage" if key in MISSING_TERMS_NOTE_KEYS else advisory_class(key))
    if not found:
        return None
    return "coverage" if "coverage" in found else "form"


def is_advice(note: dict) -> bool:
    """An advice line: a finding classed coverage/form, a coverage/form code fact, or a
    "… and N more" line that hides advice only (stored with ``advice: true``)."""
    kind, key = note.get("kind"), str(note.get("key") or "")
    if key == "more":
        return note.get("advice") is True
    if kind == "finding":
        if note.get("anchor_found") is False:
            # GB-16: its anchor is not in the delivered document, also after one re-ask
            return True
        tag = str(note.get("tag") or "").strip().lower()
        if not tag and str(note.get("severity") or "").strip().lower() == "minor":
            # #871 (ADR-107 cl. 3): a clean verdict's minor note — the reviewer said it
            # does not block; the class call never read it. Never inferred from a row's
            # status (an approval with severity-less issues carries BLOCKING findings).
            return True
        return tag in ADVICE_CLASSES
    if kind == "code":
        return key in ADVICE_CODE_KEYS or key in FACT_CODE_KEYS
    return False


def is_point(note: dict) -> bool:
    """A point the person decides. Findings and code facts are points unless they are
    advice; an unknown code key is a point. A ``note`` line is never one."""
    kind, key = note.get("kind"), str(note.get("key") or "")
    if kind not in ("finding", "code"):
        return False
    if key.startswith(POINT_KEY_PREFIXES):
        return True
    return not is_advice(note)

#: MD-G32 (X-9): the sentence the agent relays for a code fact — the same words as the
#: web card's EN catalog (``frontend/messages/en.json`` ``ats.terminalReview.code``), never
#: the corrector's instruction (which names profile ids). ``{term}`` = the first subject,
#: ``{terms}`` = all of them. A key without a sentence gets :data:`GENERIC_CODE_SENTENCE`.
CODE_SENTENCES: dict[str, str] = {
    "cv.language_mixed": "Some items of the CV are not written in the document language.",
    "cv.language_shape": "The translated CV does not have the same entries as the original.",
    "cv.skills_cap_held": "Some skills were left out of the list to keep it within its cap.",
    "letter.language": "Some sentences of the letter are not written in its language.",
    "letter.critic_numeric": "A figure in the letter differs from the one your profile records.",
    "cv.claim_missing": "Your profile backs “{term}”, but the CV does not show it.",
    "cv.project_missing": "The role asks for “{term}”, and a project in your profile backs it – the CV does not show it.",
    "cv.project_not_mentioned": "This project from your profile is not in the CV: “{term}”.",
    "cv.skill_untied": "“{term}” is in the skills list but is not a skill in your profile. If your profile backs it, say it in the bullet with the evidence.",
    "cv.skill_spelling": "“{term}” is spelled differently in the skills list than in your profile.",
    "cv.skill_posting_term": "“{term}” is the job posting’s word, and you have not confirmed it as your skill – your own words stay in the bullets.",
    "cv.summary_posting_term": "“{term}” in the summary is the job posting’s word, and you have not confirmed it as yours – the summary says it in your own words.",
    "cv.skills_cap": "The skills list is longer than planned – the least relevant entries: {terms}.",
    "cv.skill_duplicate": "The skills list names the same thing twice: {terms}.",
    "cv.skill_named_in_bullet": "“{term}” is in a bullet but not in the skills list.",
    "cv.skill_without_bullet": "“{term}” is in the skills list or summary and your profile backs it in a role – no bullet in the CV shows it.",
    "cv.scope_evidence_missing": "Your profile states “{term}” – the posting asks about this scale, and the CV does not show it.",
    "cv.skill_module_unbacked": "“{term}” joins a module your profile does not record.",
    "cv.role_budget": "{term} has more bullets than planned.",
    "cv.page_length": "The CV is longer than its target page count.",
    "cv.recorded_name": "“{term}” was not used – the CV keeps the wording from your profile.",
    "cv.identifier_not_in_profile": "“{term}” is not written like this in your profile – check the spelling.",
    "cv.empty_project": "The project “{term}” has no bullet at all.",
    "cv.level_code_changed": "The CV shows the language level from your profile; a different level was not used.",
    "cv.vault_field_missing": "An entry from your profile is missing from the CV.",
    "letter.page_length": "The letter is longer than one page.",
    "letter.salutation": "The salutation is missing or not alone on the first line.",
    "letter.signoff": "The sign-off appears twice – the template prints it itself.",
    "letter.closing": "The last paragraph is not a real closing (interest and an invitation to talk).",
    "letter.figure": "In your profile, the figure “{term}” belongs to a different role than the sentence names.",
    "letter.limit": "The letter says you lack “{term}” – you never told us that.",
    "letter.limit_held": "The letter says you lack “{term}” – but your profile lists “{term}” as your experience. Change the sentence, or correct your profile.",
    "letter.names": "“{term}” is not the name your profile records for it.",
    "letter.identifier": "“{term}” is not written like this in your profile – check the spelling.",
    "letter.availability": "The letter names a start date you did not give.",
    "letter.new_figure": "The figure “{term}” is not in anything you told us – check it before you send the letter.",
    "letter.duration": "The duration “{term}” is not one you stated – give it as you state it yourself, or leave it out.",
}
#: MD-G36 (item 7): the sentence for a pipeline NOTE (``kind: note``) the agent relays as
#: advice — the web card's ``ats.terminalReview.note`` catalog where it has one.
NOTE_SENTENCES: dict[str, str] = {
    "letter.limit_cut": "We removed a sentence from the letter: it said you lack something you never told us. Removed: {terms}",
    "letter.limit_kept": "The letter says you lack something you never told us. We could not remove the sentence without emptying the letter – check it yourself: {terms}",
    "letter.missing_terms": "Optional: these job-posting terms are backed by your profile, and the letter does not use them word for word: {terms}.",
    "cv.missing_terms": "Optional: these job-posting terms are backed by your profile, and the CV does not use them word for word: {terms}.",
    "cv.skill_twin_left_out": "A skill was left out of the skills list because a job-posting term you confirmed stands in for it; your profile keeps both.",
}
#: An unlisted code fact is a point (fails closed), so its fallback says to look.
GENERIC_CODE_SENTENCE = 'An automatic check still flags something here – look at that part of the document.'
#: MD-G36 (item 7): the neutral fallback for a line that holds nothing (a note, or an
#: advice fact without the subject its sentence names) — the web's ``note.generic``.
NEUTRAL_SENTENCE = "Something else came up while finishing the document – read it once yourself."
GENERIC_FINDING_SENTENCE = 'A note from the final check – look at that part of the document yourself.'
MORE_SENTENCE = "… and {count} more."


def plain_sentence(note: dict) -> str:
    """MD-G32 (X-9): the one sentence a card line says to the person (EN, the agent's
    words): the reviewer's own note for a finding, the catalog sentence for a code fact,
    "… and N more." for a more line. Never the corrector's instruction text."""
    import re

    kind, key = note.get("kind"), str(note.get("key") or "")
    if key == "more":
        return MORE_SENTENCE.format(count=note.get("count") or 0)
    plain = note.get("plain")
    if kind == "finding":
        return plain.strip() if isinstance(plain, str) and plain.strip() else GENERIC_FINDING_SENTENCE
    if key.startswith(POINT_KEY_PREFIXES) and isinstance(plain, str) and plain.strip():
        return plain.strip()
    if kind == "code":
        template = CODE_SENTENCES.get(key)
        fallback = NEUTRAL_SENTENCE if key in ADVICE_CODE_KEYS else GENERIC_CODE_SENTENCE
    else:
        template = NOTE_SENTENCES.get(key)
        fallback = NEUTRAL_SENTENCE
    if not template:
        return fallback
    subjects = [str(s) for s in (note.get("subjects") or []) if str(s).strip()]
    if ("{term}" in template or "{terms}" in template) and not subjects:
        return fallback
    out = template.format(term=subjects[0] if subjects else "", terms=", ".join(subjects))
    # a subject is data the person reads; a profile id is not (never relayed)
    return fallback if re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-", out) else out
