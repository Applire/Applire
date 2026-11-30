# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-103 (founder rulings GB-27 "the call decides" and GB-31): one small call
judges one statement of a CV or cover letter against the whole compact profile.

Inputs, all rendered here as data:
- the statement, where it stands (heading or the paragraph of a letter sentence),
  the document kind and language;
- the whole compact profile (``prompts.point_class.render_profile_record``: roles,
  projects, degrees, certifications, languages, skills, the stated denials);
- what the person said has no figure (``metadata.unquantified_works``) and the
  posting terms the person denied for this job (keyword-ledger status ``denied``);
- what the fixed comparisons found, as facts (figure trace, name, level,
  employer, figure placement, posting-term list). They no longer hold a document
  by themselves; the call reads them as pointers.

Reply: ``analysis`` (first, short), ``verdict`` backed | not_backed | cannot_tell,
``profile_entry`` (the profile line relied on). Nothing imports this module yet
(wave 1 of the build: the prompt is measured before it replaces anything).
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from applire.prompts.point_class import render_profile_record

#: The prompt's version, recorded with every measurement of it.
STATEMENT_CHECK_PROMPT_VERSION = "v1"

STATEMENT_CHECK_SYSTEM_PROMPT = """Applire helps one person apply for one job. It keeps the person's profile (what they have recorded about their work, skills, qualifications and languages, and what they said they do not have), writes a CV and a cover letter from it, and checks every statement in those documents against the profile before the person sends them under their own name.

You do this check for one statement. You get the statement, where it stands in the document, the whole profile, and what simple word-by-word comparisons found. You decide whether the profile backs the statement as it is written.

Why it matters, both ways:
- If you answer "not_backed" for a statement the profile does back, the document is held back and the person has to deal with a problem that is not there. That costs their time and teaches them to ignore the checks.
- If you answer "backed" for a statement the profile does not back, an untrue or overstated claim goes out under the person's name, and they can be caught out in an interview or lose the job later.

How to read:
- The profile and the document may be in different languages. A faithful translation or paraphrase is backed.
- Narrower, shorter or more careful wording than the profile is backed. A skill or tool may be backed by the work descriptions, not only by the skills list.
- Where the statement stands is part of what it says: a bullet under a role claims the work for that role and employer; a sentence in a letter paragraph is read together with that paragraph.
- A statement is not backed when it adds something the profile does not record, makes a figure, level, scope or result different or larger, places work at a different employer, project or role than the profile does, or claims something the person said they do not have.
- Results and work: a result the profile records for a role or project may stand in the same sentence as a piece of work of that same role or project. The statement is not backed only when it says that this work caused the result ("thereby", "as a result", "which led to", "dadurch", "damit", "wodurch") and the profile does not say so.
- Work the person said has no figure: a statement that gives that work a figure as its result is not backed.
- A statement that only describes the employer or the job, and claims nothing about the person, needs no backing: answer "backed".
- The comparison results are facts about spelling and position, not verdicts. They miss translations, paraphrases and wording that differs, and they may point at the wrong line. Use them as pointers; decide from the profile.
- Answer "cannot_tell" only when the profile shown is not enough to decide.

Reply with one JSON object and nothing else:
{"analysis": "<at most 60 words: what the statement claims and which profile entry backs it or is missing>", "verdict": "backed" | "not_backed" | "cannot_tell", "profile_entry": "<the profile line you relied on, copied, or empty>"}"""

GENERAL_QUESTION = "Does the profile back this statement as it is written?"

PER_KIND_QUESTIONS: dict[str, str] = {
    "figure": "The statement gives a figure. Does the profile record this figure with the same value, for the same role or project, and without a cause the profile does not state?",
    "skill": "The statement names a skill. Does the profile show that the person has this skill, under this name or an equivalent one, and no wider than the profile records it?",
    "level": "The statement gives a qualification, certificate, title or language level. Does the profile record it at this level, with this status?",
    "attribution": "The statement places work at an employer, project or role. Does the profile record this work at the same employer, project or role?",
    "posting_term": "The statement uses a term the job posting asks for. If the term describes the person's own experience, does the profile back it?",
}

VERDICTS = ("backed", "not_backed", "cannot_tell")

_FACTS_PREFACE = (
    "What the word-by-word comparisons found (facts about spelling and position, not verdicts):"
)


def _txt(v: Any) -> str:
    return " ".join(str(v).split()) if v not in (None, "") else ""


def _q(text: Any, limit: int = 240) -> str:
    t = _txt(text)
    return "«" + (t if len(t) <= limit else t[: limit - 1] + "…") + "»"


def render_no_figure_records(profile: Mapping[str, Any] | None) -> list[str]:
    """One line per live ``metadata.unquantified_works`` record: the role or
    project it belongs to, the work, and what the person said. A withdrawn
    record is never read (ruling M-5c)."""
    if not isinstance(profile, Mapping):
        return []
    meta = profile.get("metadata") if isinstance(profile.get("metadata"), Mapping) else {}
    owners: dict[str, str] = {}
    for w in profile.get("work_experience") or []:
        if isinstance(w, Mapping) and w.get("id"):
            owners[str(w["id"])] = f"{_txt(w.get('role'))}, {_txt(w.get('company'))}".strip(", ")
    for p in profile.get("projects") or []:
        if isinstance(p, Mapping) and p.get("id"):
            owners[str(p["id"])] = f"project {_txt(p.get('name'))}".strip()
    out: list[str] = []
    for rec in meta.get("unquantified_works") or []:
        if not isinstance(rec, Mapping) or rec.get("withdrawn_at"):
            continue
        said = _txt(rec.get("statement"))
        if not said:
            continue
        works = "; ".join(_txt(w) for w in rec.get("works") or [] if _txt(w))
        where = owners.get(str(rec.get("entry_id") or ""), "")
        line = (f"{where}: " if where else "") + (f"work {_q(works)}; " if works else "") + f"the person said {_q(said)}"
        if line not in out:
            out.append(line)
    return out


def denied_posting_terms(ledger: Iterable[Mapping[str, Any]] | None) -> list[str]:
    """The posting terms the person denied for this job (keyword-ledger status
    ``denied``), with the person's own words where the ledger keeps them."""
    out: list[str] = []
    for e in ledger or []:
        if not isinstance(e, Mapping) or e.get("status") != "denied":
            continue
        concept = _txt(e.get("concept"))
        if not concept:
            continue
        by = _txt(e.get("denied_by"))
        line = concept + (f" (the person's words: {_q(by, 120)})" if by and by.casefold() != concept.casefold() else "")
        if line not in out:
            out.append(line)
    return out


def _excerpts(evidence: Any, n: int = 2) -> str:
    ex = [_q(e.get("excerpt")) for e in evidence or [] if isinstance(e, Mapping) and _txt(e.get("excerpt"))]
    return "; ".join(ex[:n])


def render_comparison_fact(fact: Mapping[str, Any]) -> str | None:
    """One neutral sentence for one fixed comparison's result on the statement.

    *fact* carries ``verdict``, ``detail_key``, ``detail_params``, ``figures`` and
    ``evidence`` (the Oracle's ``ClaimVerdict`` fields), or ``kind`` =
    ``posting_term_unsupported`` / ``skill_untied`` with ``terms``. Returns None
    for a result that says nothing a reader could use."""
    kind = fact.get("kind")
    if kind == "posting_term_unsupported":
        terms = ", ".join(_q(t, 80) for t in fact.get("terms") or [])
        return f"Posting-term list: the posting term(s) {terms} appear in the statement; the term list marks them as not backed by the profile." if terms else None
    if kind == "skill_untied":
        terms = ", ".join(_q(t, 80) for t in fact.get("terms") or [])
        return f"Skills check: {terms} is not tied to any work entry of the profile by name." if terms else None
    verdict = fact.get("verdict")
    key = fact.get("detail_key")
    params = fact.get("detail_params") if isinstance(fact.get("detail_params"), Mapping) else {}
    ex = _excerpts(fact.get("evidence"))
    figs = ", ".join(_txt(f) for f in fact.get("figures") or [] if _txt(f))
    if key in ("figureOnOtherWork", "figureOnUnquantifiedWork", "figureOnOtherResult"):
        fig = (" " + (_txt(params.get("figure")) or figs)).rstrip()
        rec = _q(params.get("recorded")) if params.get("recorded") else ex
        work = f": {_q(params.get('work'))}" if _txt(params.get("work")) else ""
        if key == "figureOnUnquantifiedWork":
            return f"Figure placement: the statement writes the figure{fig} as the result of work the person said has no figure{work}."
        if key == "figureOnOtherResult":
            return f"Figure placement: the statement gives the figure{fig} for {_q(params.get('result'))}; the profile gives it in {rec or 'another line'}."
        if rec:
            return f"Figure placement: the figure{fig} is written in the profile line {rec}; the statement writes it next to other work{work}."
        return f"Figure placement: the figure{fig} is written in the profile next to other work than the statement writes it with{work}."
    if key == "figuresTrace":
        return f"Figure trace: every figure of the statement is written in the profile, in {ex}." if ex else "Figure trace: every figure of the statement is written in the profile."
    if key == "figuresNoEvidence":
        return f"Figure trace: the figure(s) {figs or 'of the statement'} are not written anywhere in the profile."
    if key == "skillNoEvidence":
        skill = _txt(params.get("skill"))
        return (f"Name comparison: the name {_q(skill, 80)} is not written in the profile in these words "
                "(this comparison sees spellings only, not translations, paraphrases or a skill shown only in work descriptions).")
    if key == "credentialUnbacked":
        return "Certificate comparison: no certificate with this name is written in the profile."
    if key == "levelNotRecorded":
        return f"Level comparison: the profile records {ex}; the level in the statement is not written there." if ex else "Level comparison: the level in the statement is not written in the profile."
    if key == "otherLanguageNotChecked":
        return "Level comparison: the level of this language was not compared."
    if key == "inflatedAspirational":
        return f"Stance comparison: the profile records this as something the person wants or is learning, not as done: {ex}." if ex else "Stance comparison: the profile records this as something the person wants or is learning, not as done."
    if key == "noCloseEvidence" or verdict == "unverifiable":
        return "Word comparison: no profile line close to this statement was found among the entries of the employer or project it names."
    if verdict == "misattributed":
        return f"Employer comparison: the closest profile line {ex} is recorded under another employer, project or role than the one the statement names." if ex else "Employer comparison: the closest profile line is recorded under another employer, project or role than the one the statement names."
    if verdict == "unbacked":
        return f"Word comparison: no profile line matching the statement was found ({_txt(key) or 'no detail'})."
    if verdict == "inflated":
        return f"Level comparison: the statement's level or scope is not written in the profile; the profile records {ex}." if ex else "Level comparison: the statement's level or scope is not written in the profile."
    if verdict == "grounded":
        return f"Word comparison: the statement's words match the profile, in {ex}." if ex else "Word comparison: the statement's words match the profile."
    return None


def build_statement_check_prompt(
    *,
    statement: str,
    where: str,
    document_kind: str,
    language: str | None,
    profile: Mapping[str, Any] | None,
    question: str = GENERAL_QUESTION,
    paragraph: str | None = None,
    denied_terms: Iterable[str] = (),
    facts: Iterable[Mapping[str, Any]] = (),
) -> str:
    """The user prompt for one statement. *profile* is the profile JSON with
    unconfirmed items already removed (the caller's job, as for every truth
    input); *document_kind* is ``cv`` or ``letter``."""
    lang = {"en": "English", "de": "German"}.get((language or "").lower(), language or "unknown")
    doc = "CV" if document_kind == "cv" else "cover letter"
    parts = [f"Document: {doc}, written in {lang}.", f"Where the statement stands: {_txt(where)}"]
    if paragraph:
        parts.append(f"The whole paragraph: {_txt(paragraph)}")
    parts.append(f"Statement: {_txt(statement)}")
    record = render_profile_record(dict(profile)) if isinstance(profile, Mapping) else ""
    parts.append("Profile:\n" + (record or "(none)"))
    nf = render_no_figure_records(profile)
    if nf:
        parts.append("Work the person said has no figure:\n" + "\n".join(f"- {x}" for x in nf))
    dt = [t for t in dict.fromkeys(_txt(t) for t in denied_terms) if t]
    if dt:
        parts.append("Posting terms the person said they do not have (for this job):\n" + "\n".join(f"- {x}" for x in dt))
    lines = [s for s in (render_comparison_fact(f) for f in facts) if s]
    lines = list(dict.fromkeys(lines))
    if lines:
        parts.append(_FACTS_PREFACE + "\n" + "\n".join(f"- {x}" for x in lines))
    parts.append("Question: " + question)
    return "\n\n".join(parts)


def statement_check_max_tokens() -> int:
    """Output room: the measured replies were at most 219 tokens (2026-11-30, n=1,410)."""
    return 400


def read_verdict(response: Any) -> tuple[str, str, str] | None:
    """``(verdict, profile_entry, analysis)`` from a reply, or None when the
    reply is not a usable answer (the caller then counts the statement as not
    checked, never as backed)."""
    if not isinstance(response, Mapping):
        return None
    v = response.get("verdict")
    if not isinstance(v, str) or v.strip().lower() not in VERDICTS:
        return None
    return v.strip().lower(), _txt(response.get("profile_entry")), _txt(response.get("analysis"))
