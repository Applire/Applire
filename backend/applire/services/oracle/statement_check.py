# Copyright (C) 2026 Tobias Rosenbaum
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""ADR-103 "the call decides": one small call per statement reads the whole profile.

Runs inside :func:`applire.services.oracle.audit.audit_document` after every
deterministic arm, on the graded results. For each statement that is not
``not_applicable`` and not held by a rule that stays:

* the call (prompt ``prompts/statement_check.py``, general question) answers
  ``backed`` / ``not_backed`` / ``cannot_tell``;
* SG-15 (1): a first reply that is not ``backed`` (or not readable) is asked 4
  more times, in parallel; the statement HOLDS at 3 of 5 ``not_backed``, shows
  "Nicht prüfbar" at 3 of 5 ``cannot_tell``, is backed otherwise. Fewer than 3
  readable replies in all → the statement is not checked: it keeps its verdict
  and the audit is incomplete (fail-closed, ADR-103 cl. 7);
* the five comparisons (cl. 5: figure placement on other work / another result,
  skill name, certificate and level, attribution across employers) no longer
  decide: their flag is released when the call backs the statement and kept,
  as the fact that names the card's resolver, when the call holds it;
* every other deterministic flag (figure trace, tenure, identifiers, dates,
  employer and title at a position, …) and the two fixed rules that stay
  (``figureOnUnquantifiedWork``; :func:`apply_denied_term_rule`) hold whatever
  the call says, and are not asked.

``provider`` None (unit tests and the deterministic-only self-audit) → no call:
the comparisons keep deciding, exactly as before ADR-103.
"""

from __future__ import annotations

import asyncio
import copy
import hashlib
import logging
import re
import unicodedata
from collections import OrderedDict
from typing import Any, Iterable, Mapping

from applire.content_log import content_logger
from applire.prompts import statement_check as sc
from applire.prompts import statement_reason as sr
from applire.schemas.oracle import Claim, ClaimResult, ClaimVerdict

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

#: ADR-103 cl. 7 / SG-15: calls per audit (first replies and re-asks together).
STATEMENT_CHECK_MAX_CALLS = 120
#: Calls in flight at once.
STATEMENT_CHECK_PARALLEL = 8
#: Seconds per call (COUNT-82: p99 7.8 s, 0.53 % over 20 s); one retry after a failure.
STATEMENT_CHECK_TIMEOUT_S = 20.0
#: SG-15 (1): replies per statement once the first is not "backed", and the hold bar.
REPLIES_ON_DOUBT = 5
HOLD_AT = 3

#: The comparisons' flags the call decides (ADR-103 cl. 5). A flag verdict with
#: one of these detail keys (or a ``misattributed`` flag of the attribution
#: checker) is released by a "backed" answer and kept by a held one.
RELEASED_KEYS: frozenset[str] = frozenset({
    "figureOnOtherWork", "figureOnOtherResult",          # 5a figure placement
    "skillNoEvidence", "postingSkillNotHeld",             # 5b skill name, 5e posting term
    "levelNotRecorded", "languageNotRecorded", "credentialUnbacked",  # 5c
    "misattributed",                                      # 5d attribution
})
_FLAGS = frozenset({"unbacked", "inflated", "misattributed"})

#: Verdict reuse (ADR-103 cl. 7): the 5-reply OUTCOME, keyed on everything the
#: call reads (system prompt, user prompt) and the model.
_CACHE_MAX = 4096
_CACHE: "OrderedDict[str, tuple[str, list[str], str, str]]" = OrderedDict()


def is_released_flag(verdict: ClaimVerdict) -> bool:
    """True for a flag the call decides (cl. 5)."""
    if verdict.verdict not in _FLAGS:
        return False
    if verdict.detail_key in RELEASED_KEYS:
        return True
    return verdict.verdict == "misattributed" and verdict.checker == "attribution"


def _asked(verdict: ClaimVerdict) -> bool:
    """A statement the call is asked about: not n.a., not held by a rule that stays."""
    if verdict.verdict == "not_applicable":
        return False
    if verdict.verdict in _FLAGS and not is_released_flag(verdict):
        return False
    return True


# ── where a statement stands ────────────────────────────────────────────────

_WH = re.compile(r"^work_history\[(\d+)\](?:\.projects\[(\d+)\])?")
_EDU_BULLET = re.compile(r"^education\[(\d+)\]\.bullets")
_PARA = re.compile(r"^body\.paragraphs\[(\d+)\]")


def _paragraph_text(paragraph: Any) -> str:
    if isinstance(paragraph, str):
        return paragraph
    if isinstance(paragraph, list):
        return " ".join(p for p in paragraph if isinstance(p, str))
    return ""


def statement_place(
    location: str, *, tailored_data: Mapping[str, Any] | None, letter_data: Mapping[str, Any] | None,
) -> tuple[str, str | None]:
    """``(where, paragraph)`` for a claim location: the role, employer and dates a
    CV line is printed under (and its project), the section, or the letter
    paragraph with its whole text."""
    loc = location or ""
    if letter_data is not None:
        m = _PARA.match(loc)
        if m:
            body = letter_data.get("body") if isinstance(letter_data.get("body"), Mapping) else {}
            paras = body.get("paragraphs") if isinstance(body, Mapping) else None
            i = int(m.group(1))
            text = _paragraph_text(paras[i]) if isinstance(paras, list) and i < len(paras) else ""
            return f"Cover letter, paragraph {i + 1}", (text or None)
        return "Cover letter", None
    t = tailored_data or {}
    m = _WH.match(loc)
    if m:
        wh = t.get("work_history") or []
        i = int(m.group(1))
        w = wh[i] if i < len(wh) and isinstance(wh[i], Mapping) else {}
        head = f"{w.get('role') or ''}, {w.get('company') or ''} ({w.get('start_date') or ''} to {w.get('end_date') or 'present'})"
        if m.group(2) is not None:
            projects = w.get("projects") or []
            k = int(m.group(2))
            p = projects[k] if k < len(projects) and isinstance(projects[k], Mapping) else {}
            head += f" - project: {p.get('name') or ''}"
        if "bullets" not in loc:
            head = f"Entry of the role {head}"
        return head, None
    m = _EDU_BULLET.match(loc)
    if m:
        rows = t.get("education") or []
        i = int(m.group(1))
        e = rows[i] if i < len(rows) and isinstance(rows[i], Mapping) else {}
        return (
            f"Education section, under the degree {e.get('degree') or ''} {e.get('field') or ''}".rstrip()
            + f", {e.get('institution') or ''}"
        ), None
    for prefix, where in (
        ("summary", "Profile summary at the top of the CV"),
        ("skills", "Skills list of the CV"),
        ("languages", "Languages section of the CV"),
        ("certifications", "Certifications section of the CV"),
        ("education", "Education section of the CV"),
        ("headline", "Headline of the CV"),
    ):
        if loc.startswith(prefix):
            return where, None
    return "CV", None


# ── the 5-reply rule ────────────────────────────────────────────────────────


def decide_replies(replies: Iterable[str | None]) -> str | None:
    """SG-15 (1): the outcome of one statement's replies (``None`` = no readable
    reply). One reply: "backed" stands. Otherwise "not_backed" at 3 or more,
    "cannot_tell" at 3 or more, else "backed" — but fewer than 3 readable replies
    in all is no outcome (``None``): the statement was not checked."""
    rs = list(replies)
    readable = [r for r in rs if r in sc.VERDICTS]
    if len(rs) == 1:
        return "backed" if readable == ["backed"] else None
    if len(readable) < HOLD_AT:
        return None
    if readable.count("not_backed") >= HOLD_AT:
        return "not_backed"
    if readable.count("cannot_tell") >= HOLD_AT:
        return "cannot_tell"
    return "backed"


class _Bound:
    def __init__(self, limit: int) -> None:
        self.left = limit

    def take(self, n: int) -> bool:
        if self.left < n:
            return False
        self.left -= n
        return True


async def _one_call(provider: Any, prompt: str, sem: asyncio.Semaphore, system: str) -> tuple[str, str, str] | None:
    """One reply: ``read_verdict``'s triple, or None (timeout twice, error, shape)."""
    for _attempt in range(2):
        async with sem:
            try:
                resp = await asyncio.wait_for(
                    provider.aparse_json(
                        prompt, system=system, temperature=0.0,
                        max_tokens=sc.statement_check_max_tokens(), disable_thinking=True,
                    ),
                    timeout=STATEMENT_CHECK_TIMEOUT_S,
                )
            except Exception as exc:  # noqa: BLE001 — every failure is "no reply"
                logger.warning("statement check call failed (%s)", type(exc).__name__)
                continue
        got = sc.read_verdict(resp)
        if got is not None:
            return got
    return None


async def _check_one(provider: Any, prompt: str, model: str, sem: asyncio.Semaphore, bound: _Bound,
                     system: str):
    """``(outcome, replies, analysis, profile_entry)``; outcome None = not checked."""
    key = hashlib.sha256(f"{model}\x00{system}\x00{prompt}".encode()).hexdigest()
    hit = _CACHE.get(key)
    if hit is not None:
        _CACHE.move_to_end(key)
        return hit
    if not bound.take(1):
        return None, [], "", ""
    first = await _one_call(provider, prompt, sem, system)
    replies = [first]
    if first is None or first[0] != "backed":
        if bound.take(REPLIES_ON_DOUBT - 1):
            replies += await asyncio.gather(*(_one_call(provider, prompt, sem, system) for _ in range(REPLIES_ON_DOUBT - 1)))
    verdicts = [r[0] if r else None for r in replies]
    outcome = decide_replies(verdicts)
    shown = next((r for r in replies if r and r[0] == outcome), None) or next((r for r in replies if r), None)
    entry, analysis = (shown[1], shown[2]) if shown else ("", "")
    result = (outcome, [v or "none" for v in verdicts], analysis, entry)
    if outcome is not None:
        _CACHE[key] = result
        if len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)
    return result


def _quote_found(entry: str, view: str) -> bool:
    """ADR-103 cl. 4: the reply's profile entry occurs in the view (recorded, never gating)."""
    norm = lambda s: " ".join((s or "").casefold().split())  # noqa: E731
    v = norm(view)
    parts = [p for p in re.split(r"…|\.\.\.", entry or "") if norm(p)]
    return bool(parts) and all(norm(p).strip(" -") in v for p in parts)


#: The card's lines. O-2 (founder ruling SG-18): the fixed sentence, then the call's own
#: analysis as the reason. O-3 (with the founder): option B, built behind its key.
#: ``detail`` is the English line the UI shows for a key its catalog does not know and
#: the line the agent relays; ``o/CONTRACT-CARD-LINES.md`` holds the catalog contract.
NOT_BACKED_LINE = "Your profile does not back this statement as written."
CANNOT_TELL_LINE = "Your profile is not enough to judge this reliably."
BACKED_LINE = "Your profile backs this statement."
#: SG-18 condition: the reason is plain text and length-bounded.
REASON_MAX_CHARS = 400
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]")


def plain_reason(text: str | None, limit: int = REASON_MAX_CHARS) -> str:
    """The call's analysis as the card's reason: control and direction characters out,
    whitespace collapsed, at most *limit* characters (:data:`REASON_MAX_CHARS`; cut at a
    word, with an ellipsis). Shown as text, never as markup (the web escapes it; the agent
    door marks it as document content)."""
    s = " ".join(_CONTROL.sub(" ", text or "").split())
    if len(s) <= limit:
        return s
    cut = s[:limit - 1]
    cut = cut.rsplit(" ", 1)[0] if " " in cut[limit // 2:] else cut
    return cut.rstrip(" ,;:") + "\u2026"


def _final_verdict(old: ClaimVerdict, outcome: str, replies: list[str], analysis: str, entry: str, view: str) -> ClaimVerdict:
    params = dict(old.detail_params or {})
    params.update({
        "statement_check": outcome,
        "statement_check_replies": ",".join(replies),
        "quote_found": "true" if _quote_found(entry, view) else "false",
    })
    fact_key = old.detail_key if (old.verdict != "grounded" or old.detail_key) else None
    if fact_key:
        params["comparison"] = fact_key
    # The reply's profile line is kept as a parameter, never as an evidence ref: an
    # evidence ref addresses the profile by path, and the truth round reads the first
    # one as the owner of a misattributed fact.
    evidence = list(old.evidence)
    if entry:
        params["profile_entry"] = entry[:300]
    if outcome == "not_backed":
        # Held. A released comparison flag keeps its key and its ruled line: the card's
        # resolver follows that fact (cl. 3; SG-18 condition).
        if is_released_flag(old) and old.detail_key:
            return ClaimVerdict(verdict=old.verdict, checker="statement_check", evidence=evidence, detail=old.detail,
                                figures=list(old.figures), detail_key=old.detail_key, detail_params=params)
        # SG-18: the reason is the analysis of the first "not backed" reply of the set
        reason = plain_reason(analysis)
        params["reason"] = reason
        params["reason_known"] = "yes" if reason else "no"
        line = f"{NOT_BACKED_LINE} {reason}" if reason else NOT_BACKED_LINE
        return ClaimVerdict(verdict="unbacked", checker="statement_check", evidence=evidence, detail=line,
                            figures=list(old.figures), detail_key="statementNotBacked", detail_params=params)
    if outcome == "cannot_tell":
        return ClaimVerdict(verdict="unverifiable", checker="statement_check", evidence=evidence, detail=CANNOT_TELL_LINE,
                            figures=list(old.figures), detail_key="statementCannotTell", detail_params=params)
    if old.verdict == "grounded":
        # Backed and already grounded: the deterministic receipt stays, the call is recorded beside it.
        return old.model_copy(update={"detail_params": params})
    return ClaimVerdict(verdict="grounded", checker="statement_check", evidence=evidence, detail=BACKED_LINE,
                        figures=list(old.figures), detail_key="statementBacked", detail_params=params)


def _comparison_fact(v: ClaimVerdict) -> dict[str, Any]:
    return {
        "verdict": v.verdict, "detail_key": v.detail_key, "detail_params": dict(v.detail_params or {}),
        "figures": list(v.figures), "evidence": [e.model_dump() for e in v.evidence],
    }


async def apply_statement_check(
    results: list[ClaimResult],
    *,
    document_kind: str,
    document_language: str | None,
    profile: Any,
    provider: Any,
    tailored_data: Mapping[str, Any] | None = None,
    letter_data: Mapping[str, Any] | None = None,
    keyword_ledger: list[dict[str, Any]] | None = None,
    job_context: list[str] | None = None,
) -> tuple[list[ClaimResult], int]:
    """The graded results with the call's verdicts, and the number of statements
    that could not be checked (the audit is then incomplete). Never raises.
    ``job_context`` (SG-20) is the application's ``job_analyses.job_context``;
    ``None`` (an analysis made before it, or no job) leaves the block out."""
    if provider is None or not (results or (tailored_data or {}).get("languages")):
        return results, 0
    from applire.services.profile.reconcile.stance import exclude_unconfirmed

    raw = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
    view_profile = exclude_unconfirmed(copy.deepcopy(raw if isinstance(raw, dict) else {}))
    view = sc.render_statement_check_profile(view_profile)
    denied = sc.denied_posting_terms(keyword_ledger)
    kind = "letter" if document_kind == "cover_letter" else ("cv" if document_kind == "cv" else "document")
    model = str(getattr(provider, "model", "") or getattr(provider, "model_name", "") or type(provider).__name__)
    sem = asyncio.Semaphore(STATEMENT_CHECK_PARALLEL)
    bound = _Bound(STATEMENT_CHECK_MAX_CALLS)
    system = sc.statement_check_system(kind)  # SG-20: v4 + the employer rule for a letter, v4 for a CV (the builder drops a CV's job context)

    if kind == "cv":
        results = [*results, *_level_lines(results, tailored_data, raw if isinstance(raw, dict) else {})]
    jobs: list[tuple[int, str]] = []
    exempt: list[int] = []
    raw_profile = raw if isinstance(raw, dict) else {}
    confirmed = _confirmed_skills(raw_profile) if kind == "cv" else set()
    limits = _limit_texts(raw_profile) if confirmed else []
    own = own_summary_sentences(raw_profile, document_language) if kind == "cv" else set()
    named = (_limit_concepts(raw_profile) + [f for f, _ in _denied_forms(keyword_ledger)]) if own else []
    own_exempt: list[int] = []
    learning: list[int] = []
    for i, r in enumerate(results):
        if not _asked(r.verdict):
            continue
        if is_lone_learning_clause(r.claim.text):
            learning.append(i)  # MD-RR23: the einarbeiten clause on its own, no call
            continue
        if confirmed and backed_by_confirmed_skill(r, confirmed, limits):
            exempt.append(i)  # SG-21: backed by the computed fact, no call
            continue
        if own and backed_by_own_summary(r, own, named):
            own_exempt.append(i)  # MD-SG21: the person's own summary sentence, no call
            continue
        where, paragraph = statement_place(r.claim.location, tailored_data=tailored_data, letter_data=letter_data)
        prompt = sc.build_statement_check_prompt(
            statement=r.claim.text, where=where, document_kind=kind, language=document_language or "",
            profile=view_profile, question=sc.GENERAL_QUESTION, paragraph=paragraph, denied_terms=denied,
            facts=[_comparison_fact(r.verdict)], job_context=job_context,
        )
        jobs.append((i, prompt))

    async def run(i: int, prompt: str):
        try:
            return i, await _check_one(provider, prompt, model, sem, bound, system)
        except Exception as exc:  # noqa: BLE001
            logger.error("statement check failed for one statement (%s)", type(exc).__name__)
            return i, (None, [], "", "")

    outcomes = await asyncio.gather(*(run(i, p) for i, p in jobs))
    out = list(results)
    for i in exempt:
        out[i] = ClaimResult(claim=out[i].claim, verdict=_confirmed_skill_verdict(out[i].verdict))
    for i in own_exempt:
        out[i] = ClaimResult(claim=out[i].claim, verdict=_computed_backed_verdict(out[i].verdict, OWN_SUMMARY))
    for i in learning:
        out[i] = ClaimResult(claim=out[i].claim, verdict=_learning_clause_verdict(out[i].verdict))
    unchecked = 0
    for i, (outcome, replies, analysis, entry) in outcomes:
        if outcome is None:
            unchecked += 1
            continue
        old = out[i].verdict
        out[i] = ClaimResult(claim=out[i].claim, verdict=_final_verdict(old, outcome, replies, analysis, entry, view))
    if kind == "letter":
        # SG-20 / MD-SG12: an employer statement never holds. A letter statement the call
        # holds gets the separate employer-part call; only "employer" makes it the chip.
        asked = {i for i, _ in outcomes}
        held = [i for i in sorted(asked) if out[i].verdict.detail_key == "statementNotBacked"
                and out[i].verdict.checker == "statement_check"]
        parts = await asyncio.gather(*(
            _employer_part(provider, model, out[i].claim.text, str((out[i].verdict.detail_params or {}).get("reason") or ""),
                           sem, bound)
            for i in held
        ))
        for i, part in zip(held, parts):
            out[i] = ClaimResult(claim=out[i].claim, verdict=_with_part(out[i].verdict, part))
    # MD-SG20 (gate run 1, item (e)): the card's reason in the document's language. Only a
    # held statement whose reason does not read as that language; after the employer-part
    # call, which reads the reason as the judge wrote it. Never changes a verdict.
    target = sr.language_name(document_language)
    if target is not None:
        reworded = [i for i, r in enumerate(out)
                    if r.verdict.checker == "statement_check" and r.verdict.detail_key == "statementNotBacked"
                    and (r.verdict.detail_params or {}).get("reason")
                    and not reads_as((r.verdict.detail_params or {}).get("reason"), document_language)]
        texts = await asyncio.gather(*(
            _reason_in_language(provider, model, str(out[i].verdict.detail_params["reason"]), document_language,
                                sem, bound)
            for i in reworded
        ))
        for i, text in zip(reworded, texts):
            out[i] = ClaimResult(claim=out[i].claim, verdict=_with_reason(out[i].verdict, text))
    if unchecked:
        logger.warning("statement check: %d of %d statements not checked", unchecked, len(jobs))
    return out, unchecked


# ── MD-SG20: the reason in the document's language ─────────────────────────────

REASON_STAGE = "statement_reason"
_REASON_CACHE: "OrderedDict[str, str]" = OrderedDict()
#: A few function words per language (a fact about words, not a judgement): a text
#: reads as a language when it holds at least two of its words and more of them than
#: of any other listed language. A language without a list never "reads as" itself, so
#: its reasons are always reworded (cost only, never a verdict).
_FUNCTION_WORDS = {
    "de": frozenset("der die das und nicht ist eine ein einen mit von zu den im auf für sich auch als bei dass "
                    "wird werden nur aber oder des dem kein keine nach über wie diese dieser es sie er".split()),
    "en": frozenset("the and not is a an with of to in on for as by that it be only but or this does do "
                    "are was were no from which there their has have".split()),
}
_WORD = re.compile(r"[^\W\d_]+")


def reads_as(text: str | None, code: str | None) -> bool:
    lang = (code or "").strip().lower()[:2]
    own = _FUNCTION_WORDS.get(lang)
    if not own:
        return False
    words = [w.casefold() for w in _WORD.findall(text or "")]
    hits = {k: sum(w in v for w in words) for k, v in _FUNCTION_WORDS.items()}
    return hits[lang] >= 2 and all(hits[lang] > n for k, n in hits.items() if k != lang)


def _numbers_kept(before: str, after: str) -> bool:
    """A fact over the rewrite: every number the reason writes in digits is still
    stated (in digits or words), and the rewrite states no number the reason does not."""
    from applire.services.oracle.audit import _number_tokens

    digits = {d.lstrip("0") or "0" for d in re.findall(r"\d+", re.sub(r"(?<=\d)[.,](?=\d)", "", before))}
    said, rewritten = _number_tokens(before), _number_tokens(after)
    return digits <= rewritten and rewritten <= said


async def _reason_in_language(provider: Any, model: str, reason: str, code: str | None, sem: asyncio.Semaphore,
                              bound: _Bound) -> str | None:
    """The reason in the document's language, or None (no call left, a failure, a
    timeout, an unreadable reply, a reply that lost or changed a number or does not read as the
    language). Never raises."""
    from applire.providers.llm.debug_log import llm_log_stage
    from applire.providers.llm.usage import current_attribution, llm_usage_context

    language = sr.language_name(code)
    if language is None:
        return None
    prompt = sr.build_statement_reason_prompt(reason=reason, language=language)
    key = hashlib.sha256(f"{model}\x00{sr.STATEMENT_REASON_SYSTEM_PROMPT}\x00{prompt}".encode()).hexdigest()
    hit = _REASON_CACHE.get(key)
    if hit is not None:
        _REASON_CACHE.move_to_end(key)
        return hit
    if not bound.take(1):
        return None
    try:
        att = current_attribution()  # the MD-G32 pattern: the usage row names this call
        async with sem:
            with llm_usage_context(stage=REASON_STAGE, document_kind=att.document_kind, document_id=att.document_id,
                                   application_id=att.application_id, user_id=att.user_id), \
                    llm_log_stage(REASON_STAGE):
                reply = await asyncio.wait_for(
                    provider.aparse_json(prompt, system=sr.STATEMENT_REASON_SYSTEM_PROMPT, temperature=0.0,
                                         max_tokens=sr.STATEMENT_REASON_MAX_TOKENS, disable_thinking=True),
                    timeout=STATEMENT_CHECK_TIMEOUT_S,
                )
    except Exception as exc:  # noqa: BLE001 — the original reason stays
        logger.warning("reason-language call failed (%s); the reason stays as written", type(exc).__name__)
        return None
    text = sr.read_reason(reply)
    text = plain_reason(text, sr.REASON_REWRITE_MAX_CHARS) if text else None
    if not text or not _numbers_kept(reason, text) or ((code or "")[:2].lower() in _FUNCTION_WORDS
                                                       and not reads_as(text, code)):
        return None
    _REASON_CACHE[key] = text
    if len(_REASON_CACHE) > _CACHE_MAX:
        _REASON_CACHE.popitem(last=False)
    return text


def _with_reason(held: ClaimVerdict, text: str | None) -> ClaimVerdict:
    """The held verdict with the reason in the document's language; ``None`` keeps it."""
    params = dict(held.detail_params or {})
    params["reason_language"] = "rewritten" if text else "unavailable"
    if not text:
        return held.model_copy(update={"detail_params": params})
    params["reason"] = text
    return held.model_copy(update={"detail_params": params, "detail": f"{NOT_BACKED_LINE} {text}"})


# ── SG-20 / MD-SG12: the employer-part call on a held letter statement ─────────

_PART_CACHE: "OrderedDict[str, str]" = OrderedDict()
PART_STAGE = "statement_part"


async def _employer_part(provider: Any, model: str, sentence: str, reason: str, sem: asyncio.Semaphore,
                         bound: _Bound) -> str | None:
    """``candidate`` | ``employer`` | ``both``, or None (no call left, a failure, a
    timeout, an unreadable reply). Never raises."""
    from applire.prompts import statement_part as sp
    from applire.providers.llm.debug_log import llm_log_stage
    from applire.providers.llm.usage import current_attribution, llm_usage_context

    prompt = sp.build_statement_part_prompt(sentence=sentence, reason=reason)
    key = hashlib.sha256(f"{model}\x00{sp.STATEMENT_PART_SYSTEM_PROMPT}\x00{prompt}".encode()).hexdigest()
    hit = _PART_CACHE.get(key)
    if hit is not None:
        _PART_CACHE.move_to_end(key)
        return hit
    if not bound.take(1):
        return None
    try:
        att = current_attribution()  # the MD-G32 pattern: the usage row names this call
        async with sem:
            with llm_usage_context(stage=PART_STAGE, document_kind=att.document_kind, document_id=att.document_id,
                                   application_id=att.application_id, user_id=att.user_id), \
                    llm_log_stage(PART_STAGE):
                reply = await asyncio.wait_for(
                    provider.aparse_json(prompt, system=sp.STATEMENT_PART_SYSTEM_PROMPT, temperature=0.0,
                                         max_tokens=sp.STATEMENT_PART_MAX_TOKENS, disable_thinking=True),
                    timeout=STATEMENT_CHECK_TIMEOUT_S,
                )
    except Exception as exc:  # noqa: BLE001 — fail closed: the hold stays
        logger.warning("employer-part call failed (%s); the hold stays", type(exc).__name__)
        return None
    part = sp.read_part(reply)
    if part is not None:
        _PART_CACHE[key] = part
        if len(_PART_CACHE) > _CACHE_MAX:
            _PART_CACHE.popitem(last=False)
    return part


def _with_part(held: ClaimVerdict, part: str | None) -> ClaimVerdict:
    """Only ``employer`` turns the hold into the chip; anything else keeps it."""
    params = dict(held.detail_params or {})
    params["statement_part"] = part or "unavailable"
    if part != "employer":
        return held.model_copy(update={"detail_params": params})
    return ClaimVerdict(verdict="unverifiable", checker="statement_check", evidence=list(held.evidence),
                        detail=CANNOT_TELL_LINE, figures=list(held.figures), detail_key="statementCannotTell",
                        detail_params=params)


def _fold(s: Any) -> str:
    return " ".join(str(s or "").casefold().split())


# ── SG-21: the one computed exception to "every statement is judged by the call" ──

_SKILL_CHIP = re.compile(r"^skills\[\d+\]$")


def _confirmed_skills(profile: Mapping[str, Any]) -> set[str]:
    """The profile's skill names in the confirmed state (``status="confirmed"``),
    case-folded. Unconfirmed, denied and status-less entries are not confirmed."""
    return {
        _fold(e.get("name")) for e in profile.get("skills") or []
        if isinstance(e, Mapping) and e.get("status") == "confirmed" and _fold(e.get("name"))
    }


def _limit_texts(profile: Mapping[str, Any]) -> list[str]:
    """Every limit statement the person made and did not withdraw: its concept and
    its own words, case-folded."""
    meta = profile.get("metadata") if isinstance(profile.get("metadata"), Mapping) else {}
    out: list[str] = []
    for d in meta.get("denied_concepts") or []:
        if isinstance(d, Mapping) and not d.get("withdrawn_at"):
            out += [_fold(d.get("concept")), _fold(d.get("statement"))]
    return [x for x in out if x]


def _names(text: str, name: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text) is not None


def backed_by_confirmed_skill(result: ClaimResult, confirmed: set[str], limits: list[str]) -> bool:
    """SG-21: a CV skill chip equal (case-folded) to a confirmed profile skill is backed
    by this computed fact (ADR-062 clause 1), unless a limit statement names it."""
    if not _SKILL_CHIP.match(result.claim.location or ""):
        return False
    chip = _fold(result.claim.text)
    return bool(chip) and chip in confirmed and not any(_names(t, chip) for t in limits)


def _confirmed_skill_verdict(old: ClaimVerdict) -> ClaimVerdict:
    return _computed_backed_verdict(old, "confirmed_skill")


# ── MD-SG21: the person's own summary sentence (precedent SG-21, ADR-062 cl. 1) ──

OWN_SUMMARY = "own_summary"
_SUMMARY_LINE = re.compile(r"^summary\[\d+\]$")
#: O-10: typographic variants of the SAME character, mapped to one form. Nothing else is
#: folded: "+", "#", "%", ",", ".", hyphens, slashes and brackets inside a sentence are
#: part of what it says ("10+ years", "C#", "1,5", "non-smoker", "(deputy)").
_SAME_CHARACTER = str.maketrans({
    **dict.fromkeys("\u2018\u2019\u201a\u201b\u2032\u2039\u203a", "'"),
    **dict.fromkeys("\u201c\u201d\u201e\u201f\u2033\u00ab\u00bb", '"'),
    **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"),
})  # non-breaking spaces need no entry: str.split() already reads them as whitespace
_TERMINATORS = ".!?"


def _sentence_key(text: str | None) -> str:
    """The equality key (O-10): Unicode NFC, typographic variants of one character
    unified (quotes, apostrophes, the dash family, non-breaking spaces), case-folded,
    whitespace runs collapsed and trimmed, and at most ONE trailing sentence terminator
    dropped. Every other character counts, digit for digit and sign for sign."""
    t = " ".join(unicodedata.normalize("NFC", str(text or "")).translate(_SAME_CHARACTER).casefold().split())
    if t and t[-1] in _TERMINATORS:
        t = t[:-1].rstrip()
    return t


def own_summary_sentences(profile: Mapping[str, Any], document_language: str | None) -> set[str]:
    """The equality keys of the sentences of the person's own ``professional_summary``
    in the document's language (a per-language summary is read in that language only;
    no translation; without a document language it compares nothing). A plain-string
    summary is read as it is."""
    from applire.services.oracle.extract import split_sentences

    summary = profile.get("professional_summary")
    if isinstance(summary, Mapping):
        lang = (document_language or "").strip().lower()[:2]
        if not lang:
            return set()  # O-10 (F6): no document language, no per-language summary to compare with
        texts = [summary.get(lang)]
    else:
        texts = [summary]
    return {k for t in texts if isinstance(t, str) for s in split_sentences(t) if (k := _sentence_key(s))}


def _limit_concepts(profile: Mapping[str, Any]) -> list[str]:
    """The concepts of every limit statement the person made and did not withdraw."""
    meta = profile.get("metadata") if isinstance(profile.get("metadata"), Mapping) else {}
    return [c for d in meta.get("denied_concepts") or []
            if isinstance(d, Mapping) and not d.get("withdrawn_at") and (c := _fold(d.get("concept")))]


def backed_by_own_summary(result: ClaimResult, own: set[str], named: list[str]) -> bool:
    """MD-SG21: a CV summary statement EQUAL to a sentence of the person's own summary
    is backed by this computed fact, unless a fixed check flagged it or a limit, denial
    or denied posting term of the person is named in it (then the call or the rule
    decides it as before)."""
    if not _SUMMARY_LINE.match(result.claim.location or "") or result.verdict.verdict in _FLAGS:
        return False
    key = _sentence_key(result.claim.text)
    if not key or key not in own:
        return False
    text = _fold(result.claim.text)
    return not any(_names(text, _fold(n)) for n in named if _fold(n))


def _computed_backed_verdict(old: ClaimVerdict, fact: str) -> ClaimVerdict:
    params = dict(old.detail_params or {})
    params["statement_check"] = fact
    if old.verdict == "grounded":
        return old.model_copy(update={"detail_params": params})
    if old.detail_key:
        params["comparison"] = old.detail_key
    return ClaimVerdict(verdict="grounded", checker="statement_check", evidence=list(old.evidence), detail=BACKED_LINE,
                        figures=list(old.figures), detail_key="statementBacked", detail_params=params)


def _level_lines(results: list[ClaimResult], tailored_data: Mapping[str, Any] | None,
                 profile: Mapping[str, Any]) -> list[ClaimResult]:
    """C-8: a CV language line whose printed level differs from the stored level
    and that the level comparison did not flag becomes a statement the call
    decides, so every printed level is read. A line the comparison already flagged,
    or one that prints the stored level, is not added."""
    from applire.services.claim_placement import place_language

    seen = {r.claim.location for r in results}
    out: list[ClaimResult] = []
    for i, row in enumerate((tailored_data or {}).get("languages") or []):
        if not isinstance(row, Mapping):
            continue
        lang, level = str(row.get("language") or "").strip(), str(row.get("level") or "").strip()
        if not lang or not level or f"languages[{i}].level" in seen or f"languages[{i}].language" in seen:
            continue
        hit = place_language(lang, dict(profile))
        if hit is None:
            continue
        recorded = str(hit[1].get("level") or "").strip()
        if _fold(level) == _fold(recorded):
            continue
        out.append(ClaimResult(
            claim=Claim(text=f"{lang}: {level}", location=f"languages[{i}].level", kind="entry"),
            verdict=ClaimVerdict(
                verdict="unverifiable", checker="statement_check", detail_key="levelNotCompared",
                detail=f'States "{level}" for {lang}; your profile records "{recorded or "no level"}" in other words.',
                detail_params={"language": lang, "stated": level, "recorded": recorded or "\u2013"},
            ),
        ))
    return out


# ── the fixed rule that stays: a posting term the person denied (ADR-103 cl. 6b) ──


def _denied_forms(keyword_ledger: list[dict[str, Any]] | None) -> list[tuple[str, str]]:
    """``(form, concept)`` for every ledger entry with status ``denied``: its concept
    and surface forms, whitespace-folded, at least 2 characters."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for e in keyword_ledger or []:
        if not isinstance(e, Mapping) or e.get("status") != "denied":
            continue
        concept = " ".join(str(e.get("concept") or "").split())
        for f in [e.get("concept"), *(e.get("surface_forms") or [])]:
            form = " ".join(str(f or "").split())
            if len(form) >= 2 and form.casefold() not in seen:
                seen.add(form.casefold())
                out.append((form, concept or form))
    return out


#: A term the person says they WILL learn is named as a limit, not as theirs — but only
#: when a learning verb governs it directly. EN: "learn / get up to speed on / familiarise
#: myself with / become familiar with" followed by the term, with nothing between but
#: articles and a coordinated list ("on roadmap and delivery planning"). DE: "mich in /
#: mit <object> einarbeiten / vertraut machen" and "mir <object> aneignen", the term inside
#: the object, or the object first ("in X werde ich mich … einarbeiten", "in X arbeite ich
#: mich … ein"). Closed lists; anything else — a bare "will", "build up", an unclear clause —
#: holds (fail-closed: the rule rests on what the person said).
_LEARN_EN_VERBS = (
    r"(?:learn|learning|get up to speed (?:on|with)|getting up to speed (?:on|with)|"
    r"familiari[sz]e myself with|familiari[sz]ing myself with|become familiar with|get familiar with)")
_LEARN_EN = re.compile(r"\b" + _LEARN_EN_VERBS + r"\s+$")
_LIST_WORDS = frozenset({"the", "a", "an", "and", "or", "&"})
_COORD = frozenset({"and", "or", "&"})
_LEARN_DE = re.compile(
    r"\bmich\s+(?:in|mit)\s+(?P<obj>[^,;:.]{1,80}?)\s+(?:(?:schnell|zügig|rasch|gründlich|gern|gerne)\s+)?"
    r"(?:einarbeiten|einzuarbeiten|vertraut\s+machen|vertraut\s+zu\s+machen)\b"
    r"|\bmir\s+(?P<obj2>[^,;:.]{1,80}?)\s+(?:(?:schnell|zügig|rasch|gründlich)\s+)?(?:aneignen|anzueignen)\b"
    # MD-RR21 (2026-12-06): the einarbeiten clause's taught word orders (EINARBEITEN_EXAMPLES),
    # the object first: "in X werde ich mich schnell einarbeiten", "in X arbeite ich mich … ein".
    r"|\bin\s+(?P<obj3>[^,;:.]{1,80}?)\s+(?:werde|will|möchte|kann|würde)\s+ich\s+mich\s+"
    r"(?:(?:schnell|zügig|rasch|gründlich|gern|gerne)\s+)?(?:einarbeiten|vertraut\s+machen)\b"
    r"|\bin\s+(?P<obj4>[^,;:.]{1,80}?)\s+arbeite\s+ich\s+mich\s+"
    r"(?:(?:schnell|zügig|rasch|gründlich|gern|gerne)\s+)?ein\b")
_NEW_CLAIM = re.compile(r"\b(?:ich|habe|hat|bin|war|wurde|i|i've|i'm)\b")


def _in_learning_clause(text: str, start: int, end: int) -> bool:
    """Does a learning verb govern the term at ``text[start:end]`` directly?"""
    folded = text.casefold()
    # EN: the verb, then only articles and a coordinated list, then the term
    left = max(folded.rfind(c, 0, start) for c in ",;:.") + 1
    words = folded[left:start].split()
    for k in range(len(words) - 1, -1, -1):
        between = words[k + 1:]
        if len(between) > 4 or any(w not in _LIST_WORDS and not w.isalpha() for w in between):
            break
        content = [w for w in between if w not in _LIST_WORDS]
        if content and not any(w in _COORD for w in between):
            continue
        if len(content) > 2:
            break
        if _LEARN_EN.search(" ".join(words[:k + 1]) + " "):
            return True
    # DE: the term inside the object of "mich in … einarbeiten" / "mir … aneignen"
    for m in _LEARN_DE.finditer(folded):
        name = next(g for g in ("obj", "obj2", "obj3", "obj4") if m.group(g) is not None)
        s, e = m.span(name)
        if s <= start and end <= e and not _NEW_CLAIM.search(folded[s:e]):
            return True
    return False


#: MD-RR23: a statement that is ONLY a learning clause — the einarbeiten clause (G-1, MD6-2:
#: "never a claim to be verified") that the extractor split off at ";" — is not asked. The
#: closed forms above, whole-statement: an optional joining word, the person as subject with a
#: closed list of modals, the learning verb, ONE object with no figure and no claim word, an
#: optional "quickly". Anything more (a second clause, a figure, "I led …") goes to the judge.
_LONE_EN = re.compile(
    r"^(?:(?:and|but|so)\s+)?(?:i\s+(?:will\s+|would\s+|can\s+|am\s+(?:ready|keen|eager)\s+to\s+|"
    r"intend\s+to\s+|plan\s+to\s+|want\s+to\s+)?|i'll\s+)(?:(?:quickly|soon)\s+)?"
    + _LEARN_EN_VERBS + r"\s+(?P<obj>[^,;:.!?]{1,80}?)(?:\s+(?:quickly|fast|rapidly|soon))?\s*[.!]?$")
_LONE_DE_LEAD = re.compile(
    r"^(?:(?:und|aber)\s+)?(?:ich\s+(?:werde|will|möchte|kann|würde)\s+|(?:werde|will|möchte|kann|würde)\s+ich\s+|"
    r"ich\s+arbeite\s+)?(?:(?:schnell|zügig|rasch|gründlich|gern|gerne)\s+)?$")
_LONE_TAIL = re.compile(r"^\s*[.!]?\s*$")
_LONE_STRIP = " \t\n\u2026;,"
_DIGIT = re.compile(r"(?<!\w)\d")  # a figure; a digit inside a name ("HL7") is not one


def is_lone_learning_clause(text: str) -> bool:
    """Is the whole statement one learning clause (MD-RR23)? Fail-closed: no match → asked."""
    folded = " ".join((text or "").casefold().split()).strip(_LONE_STRIP).replace("\u2019", "'")
    if not folded or _DIGIT.search(folded):
        return False
    m = _LONE_EN.match(folded)
    if m is not None:
        return not _NEW_CLAIM.search(m.group("obj"))
    m = _LEARN_DE.search(folded)
    if m is None or not _LONE_DE_LEAD.match(folded[:m.start()]) or not _LONE_TAIL.match(folded[m.end():]):
        return False
    name = next(g for g in ("obj", "obj2", "obj3", "obj4") if m.group(g) is not None)
    return not _NEW_CLAIM.search(m.group(name))


def _learning_clause_verdict(old: ClaimVerdict) -> ClaimVerdict:
    return ClaimVerdict(
        verdict="not_applicable", checker="statement_check", evidence=list(old.evidence),
        detail="A clause of intent to get up to speed on something — it claims nothing about "
               "the person's past (RULING G-1, MD6-2); not asked.",
        figures=list(old.figures), detail_key="learningClause",
        detail_params={**(old.detail_params or {}), "statement_check": "learning_clause"},
    )


def apply_denied_term_rule(
    results: list[ClaimResult], keyword_ledger: list[dict[str, Any]] | None,
) -> list[ClaimResult]:
    """Per Oracle claim (SG-15 (3)): a denied posting term named, as a whole token
    and case-folded, in a claim that is not ``not_applicable`` and outside the
    claim's own denial segment and outside a clause that says the person will learn
    it (:func:`_in_learning_clause`) → ``unbacked`` ``deniedTermNamed``. A claim the
    Oracle marked not applicable (an honest denial, a stated limit, letter form, an
    employer fact) is never read. Never raises."""
    forms = _denied_forms(keyword_ledger)
    if not forms:
        return results
    from applire.services.oracle.extract import named_in_denial_segment

    out = list(results)
    for i, r in enumerate(out):
        if r.verdict.verdict == "not_applicable" or r.verdict.detail_key == "deniedTermNamed":
            continue
        text = r.claim.text or ""
        folded = text.casefold()
        for form, concept in forms:
            m = None
            # every occurrence: one outside both exemptions holds the claim
            occs = list(re.finditer(r"(?<!\w)" + re.escape(form.casefold()) + r"(?!\w)", folded))
            for occ in occs:
                # the denial check sees this occurrence alone (the others masked)
                only = text
                for other in occs:
                    if other is not occ:
                        only = only[:other.start()] + "#" * (other.end() - other.start()) + only[other.end():]
                try:
                    exempt = named_in_denial_segment(only, text[occ.start():occ.end()])
                except Exception:  # noqa: BLE001 — a failed exemption check holds (fail-closed)
                    exempt = False
                if not exempt and not _in_learning_clause(text, occ.start(), occ.end()):
                    m = occ
                    break
            if m is None:
                continue
            params = {**(r.verdict.detail_params or {}), "term": text[m.start():m.end()], "concept": concept}
            out[i] = ClaimResult(claim=r.claim, verdict=ClaimVerdict(
                verdict="unbacked", checker="grounding", evidence=list(r.verdict.evidence),
                detail=f"Names \u201c{text[m.start():m.end()]}\u201d, which you said you do not have.",
                figures=list(r.verdict.figures), detail_key="deniedTermNamed", detail_params=params,
            ))
            break
    return out
