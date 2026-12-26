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


#: The prompt's version, recorded with every measurement of it.
#: "v4+employer-rule" (ruling SG-20, 2026-12-01; letters only): v4 plus ONE rule — a sentence's employer part is judged against the
#: job context (from the job analysis), never against the profile, and can only make
#: the answer "cannot_tell"; without a job context it is not judged. v4 said only
#: "a statement that only describes the employer ... answer backed", and a letter's
#: "Your X fits my experience in Y" was held on its employer part (9 wrong holds over
#: the 82 stored documents, o/report-wave2.md).
STATEMENT_CHECK_PROMPT_VERSION = "v4+employer-rule"  # the letter prompt; not the three-rule "v5" trial of 2026-11-30
#: "v4+C1" (O-8, 2026-12-01; CV only): v4 with its no-figure rule narrowed to a result figure the
#: profile does not record for that work; a recorded count, size or period is not such a figure. v4
#: held the person's own recorded count ("six major projects") on work they said has no figure
#: (o/report-md-sg21.md: those splits 3 and 2 of 10 -> 1 and 0, catches and planted kept).
STATEMENT_CHECK_PROMPT_VERSION_CV = "v4+C1"
STATEMENT_CHECK_PROMPT_VERSIONS: dict[str, str] = {"cv": STATEMENT_CHECK_PROMPT_VERSION_CV, "letter": STATEMENT_CHECK_PROMPT_VERSION}

#: SG-20 (coordinator, 2026-12-01): the employer rule and the job-context block are a LETTER matter (the
#: employer-fit sentence exists only in letters). A CV statement gets the v4 prompt byte for byte: replays
#: showed the employer-rule text raising "not backed" on CV statements about the person (o/report-wave2.md).
#: The CV system prompt — v4 as of 0ab12902, with ONE line changed by O-8 ("v4+C1"): the no-figure rule.
STATEMENT_CHECK_SYSTEM_PROMPT_CV = """Applire helps one person apply for one job. It keeps the person's profile (what they have recorded about their work, skills, qualifications and languages, and what they said they do not have), writes a CV and a cover letter from it, and checks every statement in those documents against the profile before the person sends them under their own name.

You do this check for one statement. You get the statement, where it stands in the document, the whole profile, and what simple word-by-word comparisons found. You decide whether the profile backs the statement as it is written.

Why it matters, both ways:
- If you answer "not_backed" for a statement the profile does back, the document is held back and the person has to deal with a problem that is not there. That costs their time and teaches them to ignore the checks.
- If you answer "backed" for a statement the profile does not back, an untrue or overstated claim goes out under the person's name, and they can be caught out in an interview or lose the job later.

How to read:
- The profile and the document may be in different languages. A faithful translation or paraphrase is backed.
- Narrower, shorter or more careful wording than the profile is backed. A skill or tool may be backed by the work descriptions or a role's technologies, not only by the skills list.
- Where the statement stands is part of what it says: a bullet under a role claims the work for that role and employer, even when the bullet gives its own dates; work the profile records for another role, printed under this one, is not backed; a sentence in a letter paragraph is read together with that paragraph.
- A statement is not backed when it adds something the profile does not record, makes a figure, level, scope or result different or larger, places work at a different employer, project or role than the profile does, or claims something the person said they do not have. One added name of a tool, standard, system or interface is enough, even when the rest of the statement repeats a profile line word for word.
- Results and work: a result the profile records for a role or project may stand in the same sentence as other work of that same role or project; a comma, a semicolon, "and" or the order of the clauses does not make a cause. But when the words of the statement say that the work caused the result ("thereby", "as a result", "which led to", "through", "by doing this", "dadurch", "damit", "wodurch", "so dass", "durch", or the work as the subject of the result: "the new charts cut the deploy time"), check the profile for that cause: if the profile records the result without saying that it came from this work, the statement is not backed, even though the work and the result are each recorded.
- Work the person said has no figure: a statement that gives that work a result figure the profile does not record for it is not backed. A count, size or period the profile records for that same work (for example how many projects) is not such a figure.
- A statement that only describes the employer or the job, and claims nothing about the person, needs no backing: answer "backed".
- The comparison results are facts about spelling and position, not verdicts. They miss translations, paraphrases and wording that differs, and they may point at the wrong line. Use them as pointers; decide from the profile.
- Answer "cannot_tell" only when the profile shown is not enough to decide.

Reply with one JSON object and nothing else:
{"analysis": "<at most 60 words: what the statement claims and which profile entry backs it or is missing>", "verdict": "backed" | "not_backed" | "cannot_tell", "profile_entry": "<the profile line you relied on, copied, or empty>"}"""

#: The letter system prompt — v4 + the SG-20 employer rule (intro sentence + one bullet replaced): the employer part is judged against the job context only.
STATEMENT_CHECK_SYSTEM_PROMPT_LETTER = """Applire helps one person apply for one job. It keeps the person's profile (what they have recorded about their work, skills, qualifications and languages, and what they said they do not have), writes a CV and a cover letter from it, and checks every statement in those documents against the profile before the person sends them under their own name.

You do this check for one statement. You get the statement, where it stands in the document, the whole profile, sometimes a short job context taken from the job posting (facts about the employer, never about the person), and what simple word-by-word comparisons found. You decide whether the profile backs the statement as it is written.

Why it matters, both ways:
- If you answer "not_backed" for a statement the profile does back, the document is held back and the person has to deal with a problem that is not there. That costs their time and teaches them to ignore the checks.
- If you answer "backed" for a statement the profile does not back, an untrue or overstated claim goes out under the person's name, and they can be caught out in an interview or lose the job later.

How to read:
- The profile and the document may be in different languages. A faithful translation or paraphrase is backed.
- Narrower, shorter or more careful wording than the profile is backed. A skill or tool may be backed by the work descriptions or a role's technologies, not only by the skills list.
- Where the statement stands is part of what it says: a bullet under a role claims the work for that role and employer, even when the bullet gives its own dates; work the profile records for another role, printed under this one, is not backed; a sentence in a letter paragraph is read together with that paragraph.
- A statement is not backed when it adds something the profile does not record, makes a figure, level, scope or result different or larger, places work at a different employer, project or role than the profile does, or claims something the person said they do not have. One added name of a tool, standard, system or interface is enough, even when the rest of the statement repeats a profile line word for word.
- Results and work: a result the profile records for a role or project may stand in the same sentence as other work of that same role or project; a comma, a semicolon, "and" or the order of the clauses does not make a cause. But when the words of the statement say that the work caused the result ("thereby", "as a result", "which led to", "through", "by doing this", "dadurch", "damit", "wodurch", "so dass", "durch", or the work as the subject of the result: "the new charts cut the deploy time"), check the profile for that cause: if the profile records the result without saying that it came from this work, the statement is not backed, even though the work and the result are each recorded.
- Work the person said has no figure: a statement that gives that work a figure as its result is not backed.
- The employer and the job: a sentence can say something about the employer, the team or the job ("Your plant builds X", "the role sits in Y") and something about the person ("which fits my experience in Z"). Judge the person's part against the profile only; anything the person did, has, knows or can is the person's part, and the job context never backs it. Judge the employer's part against the job context when one is shown: if the job context backs it, it is fine; if not, the answer can be at most "cannot_tell" for that part. An employer part is never a reason for "not_backed". When no job context is shown, do not judge the employer's part at all. A sentence about the employer only, with no claim about the person, is "backed" when the job context backs it or none is shown, and "cannot_tell" when a job context is shown and does not back it.
- The comparison results are facts about spelling and position, not verdicts. They miss translations, paraphrases and wording that differs, and they may point at the wrong line. Use them as pointers; decide from the profile.
- Answer "cannot_tell" only when the profile shown is not enough to decide.

Reply with one JSON object and nothing else:
{"analysis": "<at most 60 words: what the statement claims and which profile entry backs it or is missing>", "verdict": "backed" | "not_backed" | "cannot_tell", "profile_entry": "<the profile line you relied on, copied, or empty>"}"""

STATEMENT_CHECK_SYSTEM_PROMPTS: dict[str, str] = {"cv": STATEMENT_CHECK_SYSTEM_PROMPT_CV, "letter": STATEMENT_CHECK_SYSTEM_PROMPT_LETTER}


def statement_check_system(document_kind: str) -> str:
    """The system prompt for a statement in a *document_kind* document: the letter
    prompt for ``letter`` / ``cover_letter``, the CV prompt for everything else."""
    return STATEMENT_CHECK_SYSTEM_PROMPT_LETTER if document_kind in ("letter", "cover_letter") else STATEMENT_CHECK_SYSTEM_PROMPT_CV


def is_statement_check_system(system: str | None) -> bool:
    """True for either statement-check system prompt (test doubles route on it)."""
    return system in STATEMENT_CHECK_SYSTEM_PROMPTS.values()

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


#: The profile block's bound: a profile is a few KB in this form; a larger one is
#: cut at a line boundary and says so.
_PROFILE_MAX_CHARS = 16_000


#: SG-15 (2): one stated limit is cut here, at a character (the profile cap still applies).
_SAID_MAX_CHARS = 800


def education_lines(e: Mapping[str, Any]) -> list[str]:
    """What a degree states beyond its name (ADR-111) and its other recorded wordings
    (ADR-110) — nothing for an entry without either, so the view is unchanged there."""
    from applire.services.profile.names import NAME_FIELDS, recorded

    out: list[str] = []
    other = [
        v for f in NAME_FIELDS["education"] for v in recorded(e, f).values()
        if _txt(v).casefold() != _txt(e.get(f)).casefold()
    ]
    if other:
        out.append("  - Also recorded as: " + "; ".join(_txt(v) for v in other))
    if _txt(e.get("thesis_title")):
        out.append("  - Thesis: " + _txt(e.get("thesis_title")))
    out += [f"  - {_txt(x)}" for x in e.get("bullets") or [] if _txt(x)]
    courses = [_txt(x) for x in e.get("relevant_coursework") or [] if _txt(x)]
    if courses:
        out.append("  - Courses: " + ", ".join(courses))
    return out


def render_statement_check_profile(profile: Mapping[str, Any] | None) -> str:
    """What the profile RECORDS, one item per line, as data: roles (employer, title,
    dates, team size, budget, every responsibility and achievement, the technologies
    used), projects with the role they belong to, degrees, certifications, language
    levels, skills, the summary the person wrote, signature stories, volunteer work,
    publications and the stated denials. Personal details, ids and provenance are
    left out. The base lines follow ``prompts.point_class.render_profile_record``
    (the view the measured arm used); the technologies, the project's role, the
    summary, stories, volunteer work and publications are added because the Oracle's
    own index holds them and a statement may rest on them. ``""`` for no profile."""
    if not isinstance(profile, Mapping) or not profile:
        return ""
    lines: list[str] = []
    owner_of: dict[str, str] = {}
    for w in profile.get("work_experience") or []:
        if not isinstance(w, Mapping):
            continue
        if w.get("id"):
            owner_of[str(w["id"])] = f"{_txt(w.get('role'))}, {_txt(w.get('company'))}"
        head = f"Role: {_txt(w.get('role'))}, {_txt(w.get('company'))}, {_txt(w.get('start_date'))} to {_txt(w.get('end_date')) or 'present'}"
        if w.get("team_size"):
            head += f"; team size {_txt(w.get('team_size'))}"
        if w.get("budget_managed"):
            head += f"; budget {_txt(w.get('budget_managed'))}"
        lines.append(head)
        lines += [f"  - {_txt(x)}" for x in (w.get("responsibilities") or []) + (w.get("achievements") or []) if _txt(x)]
        tech = [_txt(t) for t in w.get("technologies") or [] if _txt(t)]
        if tech:
            lines.append("  - Technologies used: " + ", ".join(tech))
    for p in profile.get("projects") or []:
        if not isinstance(p, Mapping):
            continue
        at = owner_of.get(str(p.get("associated_experience") or ""), "")
        lines.append(
            f"Project: {_txt(p.get('name'))} ({_txt(p.get('role'))}, {_txt(p.get('start_date'))} to {_txt(p.get('end_date')) or 'present'}"
            + (f"; in the role {at}" if at else "") + f"): {_txt(p.get('description'))}"
        )
        lines += [f"  - {_txt(x)}" for x in (p.get("responsibilities") or []) + (p.get("achievements") or []) if _txt(x)]
        tech = [_txt(t) for t in p.get("technologies") or [] if _txt(t)]
        if tech:
            lines.append("  - Technologies used: " + ", ".join(tech))
    for v in profile.get("volunteer_activities") or []:
        if isinstance(v, Mapping):
            lines.append(f"Volunteer: {_txt(v.get('role'))}, {_txt(v.get('organization') or v.get('org'))}: {_txt(v.get('description'))}".rstrip(": "))
            lines += [f"  - {_txt(x)}" for x in (v.get("responsibilities") or []) + (v.get("achievements") or []) if _txt(x)]
    for st in profile.get("signature_stories") or []:
        if not isinstance(st, Mapping):
            continue
        at = "; ".join(owner_of[r] for r in st.get("experience_refs") or [] if r in owner_of)
        parts = [f"{k}: {_txt(st.get(f))}" for k, f in (("situation", "challenge"), ("what the person did", "mechanism"),
                                                         ("outcome", "outcome"), ("compared with", "benchmark")) if _txt(st.get(f))]
        lines.append(f"Story: {_txt(st.get('title'))}" + (f" (in the role {at})" if at else "") + (": " + "; ".join(parts) if parts else ""))
    for e in profile.get("education") or []:
        if isinstance(e, Mapping):
            lines.append(f"Degree: {_txt(e.get('degree'))} {_txt(e.get('field'))}, {_txt(e.get('institution'))}, {_txt(e.get('start_date'))} to {_txt(e.get('end_date'))}")
            lines += education_lines(e)
    for c in profile.get("certifications") or []:
        if isinstance(c, Mapping):
            lines.append("Certification: " + ", ".join(x for x in (_txt(c.get("name")), _txt(c.get("issuing_organization")), _txt(c.get("date_obtained"))) if x))
        elif _txt(c):
            lines.append("Certification: " + _txt(c))
    for pub in profile.get("publications") or []:
        if isinstance(pub, Mapping):
            lines.append("Publication: " + ", ".join(x for x in (_txt(pub.get("title")), _txt(pub.get("venue")), _txt(pub.get("published_date"))) if x))
        elif _txt(pub):
            lines.append("Publication: " + _txt(pub))
    langs = [f"{_txt(x.get('language'))} {_txt(x.get('level'))}".strip() for x in profile.get("languages") or [] if isinstance(x, Mapping)]
    if langs:
        lines.append("Languages: " + ", ".join(langs))
    skills = [
        _txt(x.get("name")) + (f" ({_txt(x.get('proficiency'))})" if x.get("proficiency") else "")
        for x in profile.get("skills") or [] if isinstance(x, Mapping) and _txt(x.get("name"))
    ]
    if skills:
        lines.append("Skills: " + ", ".join(skills))
    summary = profile.get("professional_summary")
    if isinstance(summary, Mapping):
        texts = [_txt(summary.get(k)) for k in ("en", "de") if _txt(summary.get(k))]
    else:
        texts = [_txt(summary)] if _txt(summary) else []
    for t in texts:
        lines.append("Summary the person wrote: " + t)
    meta = profile.get("metadata") if isinstance(profile.get("metadata"), Mapping) else {}
    denied = list(dict.fromkeys(
        _txt(d.get("concept")) for d in (meta.get("denied_concepts") or []) if isinstance(d, Mapping) and _txt(d.get("concept"))
    ))
    if denied:
        lines.append("The candidate stated they do NOT have: " + "; ".join(denied))
    # SG-15 (2): what the person SAID with a limit is evidence too ("filed, Defizitbescheid
    # in May, enrolled for the course"; "the head of accounting signs off"). One line per
    # distinct statement, naming the concept(s) it was given for.
    said: dict[str, list[str]] = {}
    for d in meta.get("denied_concepts") or []:
        if not isinstance(d, Mapping) or d.get("withdrawn_at"):
            continue
        text = _txt(d.get("statement"))
        if text and len(text) > 3:
            said.setdefault(text[:_SAID_MAX_CHARS], []).append(_txt(d.get("concept")))
    for text, concepts in said.items():
        about = "; ".join(dict.fromkeys(c for c in concepts if c))
        lines.append(f"The candidate said (about {about}): «{text}»" if about else f"The candidate said: «{text}»")
    out, used = [], 0
    for line in lines:
        if used + len(line) + 1 > _PROFILE_MAX_CHARS:
            out.append("(… the profile records more; not shown)")
            break
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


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
        return (f"Word comparison: most of the statement's words are also in {ex}; the words it does not share were not compared." if ex
                else "Word comparison: most of the statement's words are also in the profile; the words it does not share were not compared.")
    return None


#: SG-20: the block's own label; ``untrusted_text.fence`` adds "(quoted from the job posting)".
JOB_CONTEXT_HEADER = "Job context (about the employer, not about the candidate)"


def render_job_context(job_context: Iterable[str] | None) -> str:
    """ADR-084 embedding point 30 (Form A, block): the job context, one item per
    line inside the fence, re-bounded here (``services.job_context.bound_job_context``:
    8 items, 240 characters each). ``""`` when there is nothing to show."""
    from applire.services.job_context import bound_job_context
    from applire.services.untrusted_text import fence

    items = bound_job_context(list(job_context) if job_context is not None and not isinstance(job_context, str) else [])
    if not items:
        return ""
    return fence("\n".join(f"- {x}" for x in items), header=JOB_CONTEXT_HEADER)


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
    job_context: Iterable[str] | None = None,
) -> str:
    """The user prompt for one statement. *profile* is the profile JSON with
    unconfirmed items already removed (the caller's job, as for every truth
    input); *document_kind* is ``cv`` or ``letter``. *job_context* (SG-20) is the
    application's ``job_analyses.job_context``; ``None`` or empty leaves the block
    out (the rule alone applies)."""
    lang = {"en": "English", "de": "German"}.get((language or "").lower(), language or "unknown")
    doc = "CV" if document_kind == "cv" else "cover letter"
    parts = [f"Document: {doc}, written in {lang}.", f"Where the statement stands: {_txt(where)}"]
    if paragraph:
        parts.append(f"The whole paragraph: {_txt(paragraph)}")
    parts.append(f"Statement: {_txt(statement)}")
    record = render_statement_check_profile(profile)
    parts.append("Profile:\n" + (record or "(none)"))
    nf = render_no_figure_records(profile)
    if nf:
        parts.append("Work the person said has no figure:\n" + "\n".join(f"- {x}" for x in nf))
    # SG-20: the job context is a letter matter; a CV prompt stays v4 byte for byte
    jc = render_job_context(job_context) if document_kind != "cv" else ""
    if jc:
        parts.append(jc)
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
