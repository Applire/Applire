# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-104 step 0a — the golden-prompt driver (not a test module: no ``test_`` prefix).

Drives the v2 letter and CV chains in-process with a RECORDING provider and returns
every assembled system and user prompt the provider received, in call order, with
the preamble site the call was made under (``None`` for a call that bypasses the
site hooks, e.g. the truth round's corrector). Pure prompt builders the chains reach
only through a person's action (the delivery edits) are called directly.

The same driver runs before step 0a (to capture ``tests/fixtures/rules_golden/``)
and after it (``test_rules_golden_prompts.py``), so a byte that moves fails.
Synthetic personas only; no provider call leaves the process.
"""
from __future__ import annotations

import copy
import uuid
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

#: The site the call in flight was made under (set by the wrapped preamble hooks).
_SITE: ContextVar[str | None] = ContextVar("rules_golden_site", default=None)

#: Far enough from the capture day (2026-12-05) that an unfrozen clock read would
#: move a duration bucket ("over 7 years" vs "over 8 years") and show in the capture.
FIXED_TODAY = date(2027, 3, 15)

# ── the letter persona (synthetic; shaped like test_b6_l_seam_letter) ─────────

LIMIT_STATEMENT = "Mit Boomi habe ich nicht gearbeitet; Schnittstellen habe ich mit Apache Camel gebaut."

LETTER_PROFILE: dict[str, Any] = {
    "personal_info": {"name": "Jana Beispiel", "email": "jb@example.com", "phone": "+49 30 0000000",
                      "location": "Berlin"},
    "work_experience": [
        {"id": "11111111-1111-4111-8111-111111111111", "company": "Kestrel Logistik GmbH",
         "company_aliases": ["Kestrel Logistics"], "role": "Head of Integration",
         "role_aliases": ["Leiterin Integration"],
         "start_date": "2019-01", "is_current": True,
         "responsibilities": ["Built 40 partner interfaces on Apache Camel",
                              "Cut the onboarding time of a new partner from 6 to 2 weeks"],
         "technologies": ["Apache Camel", "Kafka"]},
        {"id": "22222222-2222-4222-8222-222222222222", "company": "Nordlicht Therapeutics SE",
         "role": "Integration Architect", "start_date": "2014-03", "end_date": "2018-12",
         "responsibilities": ["Designed the LIMS-MES-ERP integration for clinical manufacturing"]},
    ],
    "education": [{"institution": "TU Berlin", "degree": "M.Sc. Informatik", "end_date": "2013-09"}],
    "skills": [{"name": "Apache Camel", "category": "technical", "status": "confirmed",
                "source": "transcribed"},
               {"name": "Kafka", "category": "technical", "status": "confirmed", "source": "transcribed"}],
    "signature_stories": [{"title": "Kafka beside Camel", "challenge": "Kafka was new to our team",
                           "mechanism": "we ran Kafka and Camel side by side",
                           "outcome": "migrated in 3 months"}],
    "metadata": {"denied_concepts": [
        {"concept": "Boomi", "statement": LIMIT_STATEMENT, "source": "interview",
         "denial_level": "direct", "date": "2026-10-30"}]},
}


def _row(c, status, w=1.0, claimable=False, **kw):
    r = {"concept": c, "surface_forms": [c], "status": status, "claimable": claimable,
         "fit_weight": w, "sources": ["required" if w >= 1.0 else "nice_to_have"]}
    r.update(kw)
    return r


LETTER_LEDGER = [
    _row("Apache Camel", "direct", claimable=True, evidence="Built 40 partner interfaces on Apache Camel"),
    _row("Kafka", "direct", claimable=True, evidence="Kafka"),
    _row("Boomi", "denied"),
    _row("Terraform", "gap"),
    _row("OpenShift", "gap", 0.5),
]
LETTER_JD = ("Director Integration Platform at Nordlicht Therapeutics SE. Kafka event streaming, "
             "Apache Camel routes, our Boomi landscape, Terraform, OpenShift. Kafka is a must. "
             "Start: as soon as possible.")


def _letter_body(language: str) -> list[str]:
    if language == "de":
        return [
            "Sehr geehrte Damen und Herren,",
            "mit großem Interesse bewerbe ich mich bei der Nordlicht Therapeutics SE als Director "
            "Integration Platform, weil ich dort bereits die LIMS-MES-ERP-Integration entworfen habe.",
            "Bei der Kestrel Logistik GmbH habe ich 40 Partnerschnittstellen auf Apache Camel gebaut. "
            "Dort habe ich die Anbindung eines neuen Partners von 6 auf 2 Wochen verkürzt.",
            "Mit Boomi habe ich nicht gearbeitet, doch Schnittstellen baue ich seit Jahren mit Apache Camel.",
            "Ich freue mich auf ein persönliches Gespräch.",
        ]
    return [
        "Dear Hiring Manager,",
        "I am applying for the Director Integration Platform role at Nordlicht Therapeutics SE, "
        "where I designed the LIMS-MES-ERP integration for clinical manufacturing.",
        "At Kestrel Logistik GmbH I built 40 partner interfaces on Apache Camel. There, I cut the "
        "onboarding time of a new partner from 6 to 2 weeks.",
        "I have not worked with Boomi, but I have built interfaces with Apache Camel for years.",
        "I would welcome the opportunity to discuss the role with you.",
    ]


def _letter_draft(language: str, extra: str = "") -> dict:
    body = _letter_body(language)
    if extra:
        body = [*body[:-1], f"{body[-2]} {extra}".strip(), body[-1]]
        del body[-3]
    return {
        "recipient": {"name": None, "title": None, "company": "Nordlicht Therapeutics SE", "address": None},
        "body": {"paragraphs": body},
    }


def _reject(*issues, severity="blocking"):
    return {"approved": False, "feedback": "Fix the named points.",
            "issues": [{"severity": severity, "issue": t} for t in issues]}


_APPROVE = {"approved": True, "feedback": "", "issues": []}


# ── recording ────────────────────────────────────────────────────────────────


@contextmanager
def _site_hooks():
    """Wrap the preamble's two hooks so the provider double knows the call's site."""
    from applire.prompts import preamble

    real_parse, real_complete = preamble.aparse_json, preamble.acomplete

    async def parse(provider, site, prompt, **kw):
        tok = _SITE.set(site)
        try:
            return await real_parse(provider, site, prompt, **kw)
        finally:
            _SITE.reset(tok)

    async def complete(provider, site, prompt, **kw):
        tok = _SITE.set(site)
        try:
            return await real_complete(provider, site, prompt, **kw)
        finally:
            _SITE.reset(tok)

    with patch.object(preamble, "aparse_json", parse), patch.object(preamble, "acomplete", complete):
        yield


class Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.counts: dict[str, int] = {}

    def add(self, kind: str, prompt: str, system: str | None,
            label: str | None = None) -> tuple[str | None, int]:
        site = label or _SITE.get()
        key = site or "none"
        n = self.counts.get(key, 0)
        self.counts[key] = n + 1
        self.calls.append({"kind": kind, "site": site, "system": system or "", "prompt": prompt})
        return site, n


def _letter_provider(rec: Recorder, language: str):
    from applire.prompts.point_class import POINT_CLASS_SYSTEM_PROMPT, POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT
    from applire.prompts.review_anchor import ANCHOR_SYSTEM_PROMPT

    async def aparse(prompt, system=None, **kw):
        site, n = rec.add("json", prompt, system)
        if site == "cover_letter:writer":
            return _letter_draft(language)
        if site == "cover_letter:reviewer":
            return _reject("The third paragraph names a figure the profile does not record.") if n == 0 else _APPROVE
        if site == "cover_letter:corrector":
            return _letter_draft(language, extra=f"(revision {n + 1})")
        if site == "letter_terminal_review:reviewer":
            if n == 0:
                return {"approved": False, "feedback": "fix",
                        "issues": [{"severity": "blocking",
                                    "issue": "The second paragraph claims a 40 % budget cut the profile never states."},
                                   {"severity": "minor", "issue": "The closing repeats the opening sentence."}]}
            return _APPROVE
        if site == "letter_terminal_review:corrector":
            return _letter_draft(language, extra=f"(final revision {n + 1})")
        if site == "letter_condense:writer":
            return _letter_draft(language)
        own = system or ""
        if ANCHOR_SYSTEM_PROMPT in own:
            return {"anchors": []}
        if POINT_CLASS_SYSTEM_PROMPT in own or POINT_CLASS_WITH_PROFILE_SYSTEM_PROMPT in own:
            return {"classes": []}
        if site is None and "body" in prompt and "PREVIOUS" in prompt.upper():
            # the truth round's corrector (no site): a changed draft
            return _letter_draft(language, extra="(truth round)")
        return {}

    async def acomplete(prompt, system=None, **kw):
        rec.add("text", prompt, system)
        return ""

    provider = MagicMock()
    provider.aparse_json = AsyncMock(side_effect=aparse)
    provider.acomplete = AsyncMock(side_effect=acomplete)
    return provider


async def _seed_letter(db, *, language: str, pre_gen: dict):
    from applire.models.cover_letter import CoverLetterStatus, GeneratedCoverLetter
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from applire.models.user import User
    from tests.support.profile_factory import make_master_profile

    profile = make_master_profile(profile_json=copy.deepcopy(LETTER_PROFILE))
    db.add(User(id=profile.user_id, email=f"golden-{uuid.uuid4().hex[:6]}@test.com"))
    job = JobAnalysis(
        id=uuid.uuid4(), raw_text_hash=uuid.uuid4().hex, raw_text=LETTER_JD,
        role_title="Director Integration Platform", company_name="Nordlicht Therapeutics SE",
        required_skills=["Kafka", "Boomi", "Terraform"], nice_to_have_skills=["OpenShift"],
        keywords=[], seniority_level="director", company_culture_signals=[],
        language_requirement=language, jd_language="en",
    )
    db.add(job)
    db.add(profile)
    await db.flush()
    db.add(GapAnalysis(job_analysis_id=job.id, profile_id=profile.id, user_id=profile.user_id,
                       match_score=60, keyword_ledger=copy.deepcopy(LETTER_LEDGER)))
    cl = GeneratedCoverLetter(
        job_analysis_id=job.id, profile_id=profile.id, template="classic_german",
        letter_data={}, pre_gen_inputs=dict(pre_gen), status=CoverLetterStatus.pending.value,
        document_language=language,
    )
    db.add(cl)
    await db.commit()
    await db.refresh(cl)
    return job, cl, profile


def _truth_report(language: str) -> dict:
    text = _letter_body(language)[2].split(". ")[0]
    return {"claims": [{
        "claim": {"text": text, "location": "body.paragraphs[2]"},
        "verdict": {"verdict": "unbacked", "detail_key": "figureNotInVault", "evidence": []},
    }]}


async def capture_letter(db, *, language: str, pre_gen: dict) -> list[dict[str, Any]]:
    """One v2 letter generation through the real loops (drafting, truth round,
    condense, terminal review) with a scripted provider."""
    import applire.services.cover_letter as svc

    job, cl, profile = await _seed_letter(db, language=language, pre_gen=pre_gen)
    rec = Recorder()
    provider = _letter_provider(rec, language)

    def _pages(_pdf):
        n = sum(1 for c in rec.calls if c["site"] == "letter_condense:writer")
        return ("text", 1 if n >= 1 else 2)

    async def _fake_refresh(gap, profile_json, db_, seam=None, **_kw):
        return copy.deepcopy(LETTER_LEDGER)

    async def _truth(*_a, **_kw):
        return _truth_report(language)

    async def _audit(*_a, **_kw):
        return None

    with ExitStack() as stack:
        sl = stack.enter_context(patch("applire.services.cover_letter.AsyncSessionLocal"))
        sl.return_value.__aenter__.return_value = db
        stack.enter_context(_site_hooks())
        stack.enter_context(patch("applire.services.cover_letter.get_provider", return_value=provider))
        stack.enter_context(patch("applire.services.cover_letter.LLM_REVIEW_MAX_RETRIES", 2))
        stack.enter_context(patch("applire.services.keyword_ledger.refresh_persist_and_rescore",
                                  new=_fake_refresh))
        stack.enter_context(patch("applire.services.cover_letter_pdf.render_pdf",
                                  AsyncMock(return_value=b"%PDF")))
        stack.enter_context(patch("applire.services.ats_audit.extract_text_and_pages",
                                  new=MagicMock(side_effect=_pages)))
        stack.enter_context(patch("applire.services.cover_letter._letter_truth_audit", new=_truth))
        stack.enter_context(patch("applire.services.cover_letter._update_ats_report_letter", new=_audit))
        stack.enter_context(frozen_clock())
        await svc._render_cover_letter_background(cl_id=cl.id, cv_id=None, job_id=job.id,
                                                  user_id=profile.user_id)
    return rec.calls


class _FrozenDate(date):
    @classmethod
    def today(cls):
        return cls(FIXED_TODAY.year, FIXED_TODAY.month, FIXED_TODAY.day)


class _FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        base = cls(FIXED_TODAY.year, FIXED_TODAY.month, FIXED_TODAY.day, 9, 0, 0, tzinfo=timezone.utc)
        return base if tz is None else base.astimezone(tz)

    @classmethod
    def utcnow(cls):
        return cls(FIXED_TODAY.year, FIXED_TODAY.month, FIXED_TODAY.day, 9, 0, 0)

    @classmethod
    def today(cls):
        return cls.utcnow()


def import_applire() -> None:
    """Import every services / prompts / utils / norms module (their module constants,
    the rule registry's default renders among them, are built here, not inside a run)."""
    import importlib
    import pkgutil

    import applire

    for info in pkgutil.walk_packages(applire.__path__, "applire."):
        if info.name.startswith(("applire.services", "applire.prompts", "applire.utils", "applire.norms")):
            try:
                importlib.import_module(info.name)
            except Exception:  # noqa: BLE001 — a module that cannot import here reads no clock here
                pass


@contextmanager
def frozen_clock():
    """Every ``date.today()`` / ``datetime.now()`` an ``applire`` module reads through
    its own ``date`` / ``datetime`` name returns FIXED_TODAY, so a prompt that states
    a duration or a date line is the same on every day the proof runs."""
    import sys as _sys

    import_applire()
    with ExitStack() as stack:
        for name, mod in list(_sys.modules.items()):
            if not name.startswith("applire") or mod is None:
                continue
            if getattr(mod, "date", None) is date:
                stack.enter_context(patch.object(mod, "date", _FrozenDate))
            if getattr(mod, "datetime", None) is datetime:
                stack.enter_context(patch.object(mod, "datetime", _FrozenDateTime))
        yield


# ── the CV persona ───────────────────────────────────────────────────────────

CV_WORK_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
CV_WORK_ID_2 = "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff"

CV_PROFILE: dict[str, Any] = {
    "contact": {"first_name": "Anna", "last_name": "Beispiel", "email": "anna@example.com",
                "phone": None, "location": "Berlin", "linkedin": None, "xing": None, "portfolio": None},
    "professional_summary": {"de": "Erfahrene Backend-Entwicklerin", "en": "Experienced backend engineer"},
    "work_experience": [
        {"id": CV_WORK_ID, "company": "Acme GmbH", "role": "Senior Software Engineer",
         "start_date": "2020-01", "end_date": None, "is_current": True, "team_size": 7,
         "responsibilities": ["Betrieb der Services auf Kubernetes verantwortet.",
                              "Backend-Services in Python gebaut.",
                              "Die Release-Dauer von 3 Tagen auf 4 Stunden gesenkt."],
         "technologies": ["Python", "Kubernetes"]},
        {"id": CV_WORK_ID_2, "company": "Beta AG", "role": "Software Engineer",
         "start_date": "2016-04", "end_date": "2019-12",
         "responsibilities": ["REST-APIs für die Auftragsabwicklung entwickelt."]},
    ],
    "education": [{"institution": "Universität Stuttgart", "degree": "M.Sc. Informatik",
                   "end_date": "2016-03"}],
    "skills": [{"name": "Python", "category": "technical", "status": "confirmed", "source": "transcribed"},
               {"name": "Kubernetes", "category": "technical", "status": "confirmed", "source": "transcribed"}],
    "languages": [{"language": "Deutsch", "level": "Muttersprache"}, {"language": "Englisch", "level": "C1"}],
    "certifications": [],
    "metadata": {"denied_concepts": [
        {"concept": "Rust", "statement": "Mit Rust habe ich nie gearbeitet.", "source": "interview",
         "denial_level": "direct", "date": "2026-10-30"}]},
}

CV_LEDGER = [
    _row("Python", "direct", claimable=True, evidence="Backend-Services in Python gebaut."),
    _row("Kubernetes", "direct", claimable=True, evidence="Betrieb der Services auf Kubernetes verantwortet."),
    _row("Rust", "denied"),
    _row("Terraform", "gap"),
]


def _cv_payload(language: str, extra: str = "") -> dict:
    de = language == "de"
    return {
        "summary": ("Backend-Entwicklerin mit Python und Kubernetes." if de
                    else "Backend engineer with Python and Kubernetes.") + (f" {extra}" if extra else ""),
        "work": [
            {"id": CV_WORK_ID, "bullets": [
                "Betrieb der Services auf Kubernetes verantwortet." if de else "Owned the operation of the services on Kubernetes.",
                "Backend-Services in Python gebaut." if de else "Built backend services in Python.",
                "Release-Dauer von 3 Tagen auf 4 Stunden gesenkt." if de else "Cut the release time from 3 days to 4 hours.",
            ]},
            {"id": CV_WORK_ID_2, "bullets": [
                "REST-APIs für die Auftragsabwicklung entwickelt." if de else "Developed REST APIs for order processing.",
            ]},
        ],
        "skills": ["Python", "Kubernetes"],
    }


#: The segmented writer's calls carry no preamble site (``services/cv.generate_cv_segmented``
#: calls the provider directly); the driver labels them by their system prompt's role line.
_SEGMENTED_ROLES = (
    ("You are a DACH cv outline planner", "cv_segmented:outline"),
    ("You are a DACH cv work experience writer", "cv_segmented:work"),
    ("You are a DACH cv summary writer", "cv_segmented:summary"),
    ("You are a DACH cv skills writer", "cv_segmented:skills"),
    ("You are a DACH cv projects writer", "cv_segmented:projects"),
)

#: A terminal-corrector bullet in English inside a German CV: the #759 recheck fires on it.
_FOREIGN_BULLET = ("Owned the operation of all the backend services on Kubernetes and "
                   "reduced the release time for the whole team.")


def _segmented_answer(label: str, language: str, n: int) -> dict:
    payload = _cv_payload(language)
    if label == "cv_segmented:outline":
        return {"role_order": [CV_WORK_ID, CV_WORK_ID_2], "summary_angle": "backend operations",
                "skills_focus": ["Python", "Kubernetes"],
                "per_role_themes": {CV_WORK_ID: "operations", CV_WORK_ID_2: "APIs"}}
    if label == "cv_segmented:work":
        return {"bullets": list(payload["work"][min(n, len(payload["work"]) - 1)]["bullets"]),
                "projects": []}
    if label == "cv_segmented:summary":
        return {"summary": payload["summary"]}
    if label == "cv_segmented:skills":
        return {"skills": list(payload["skills"])}
    return {"projects": []}


def _cv_provider(rec: Recorder, language: str, *, language_rounds: bool = False):
    async def aparse(prompt, system=None, **kw):
        label = next((lab for head, lab in _SEGMENTED_ROLES if (system or "").startswith(head)), None)
        site, n = rec.add("json", prompt, system, label)
        if label is not None:
            return _segmented_answer(label, language, n)
        if site == "cv:writer" or site is None and "tailor" in (system or "").lower() and n == 0:
            return _cv_payload(language)
        if site in ("cv_tailoring:reviewer", "cv_terminal_review:reviewer"):
            if n == 0:
                return _reject("The third bullet of Acme GmbH states a figure the profile does not record.")
            return _APPROVE
        if site in ("cv_language:reviewer", "cv_language_recheck:reviewer"):
            if language_rounds and n == 0:
                return _reject("The summary keeps the English phrase \"Team Leadership\"; "
                               "translate it into the required language.")
            return _APPROVE
        if language_rounds and site == "cv_terminal_review:corrector":
            out = _cv_payload(language, extra=f"({site} {n + 1})")
            out["work"][0]["bullets"].append(_FOREIGN_BULLET)
            return out
        if site in ("cv_tailoring:corrector", "cv_terminal_review:corrector",
                    "cv_language:corrector", "cv_language_recheck:corrector"):
            return _cv_payload(language, extra=f"({site} {n + 1})")
        if site is None and "work" in prompt and "summary" in prompt:
            return _cv_payload(language)
        return {}

    async def acomplete(prompt, system=None, **kw):
        rec.add("text", prompt, system)
        return ""

    provider = MagicMock()
    provider.aparse_json = AsyncMock(side_effect=aparse)
    provider.acomplete = AsyncMock(side_effect=acomplete)
    return provider


async def _seed_cv(db, *, language: str):
    from applire.models.cv import GeneratedCV
    from applire.models.gap import GapAnalysis
    from applire.models.job import JobAnalysis
    from applire.models.user import User
    from tests.support.profile_factory import make_master_profile

    profile = make_master_profile(
        profile_json=copy.deepcopy(CV_PROFILE),
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    db.add(User(id=profile.user_id, email=f"golden-cv-{uuid.uuid4().hex[:6]}@test.com"))
    job = JobAnalysis(
        id=uuid.uuid4(), raw_text_hash=uuid.uuid4().hex,
        raw_text="Senior Backend Engineer at Gamma GmbH. Python, Kubernetes, Rust, Terraform.",
        role_title="Senior Backend Engineer", company_name="Gamma GmbH",
        required_skills=["Python", "Kubernetes", "Rust"], nice_to_have_skills=["Terraform"],
        keywords=["Python"], seniority_level="senior", company_culture_signals=[],
        language_requirement=language, jd_language=language,
    )
    db.add(job)
    db.add(profile)
    await db.flush()
    db.add(GapAnalysis(job_analysis_id=job.id, profile_id=profile.id, user_id=profile.user_id,
                       match_score=60, keyword_ledger=copy.deepcopy(CV_LEDGER)))
    cv = GeneratedCV(
        id=uuid.uuid4(), job_analysis_id=job.id, profile_id=profile.id,
        tailored_data={}, template="classic_german", status="pending", target_pages=2,
        document_language=language,
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
    )
    db.add(cv)
    await db.commit()
    return job, cv, profile


async def capture_cv(db, *, language: str, segmented: bool = False,
                     language_rounds: bool = False) -> list[dict[str, Any]]:
    """One v2 CV generation through the real loops with a scripted provider.

    ``segmented`` (delivery tier, MD-RR31): the writer takes the segmented path (a small
    declared output cap, ``_should_segment_upfront``): outline, one call per work entry,
    summary, skills, projects. ``language_rounds`` (MD-RR31): the language reviewer
    raises one finding (its corrector runs) and a terminal corrector round brings back
    an English bullet, so the #759 recheck runs its reviewer and corrector too."""
    from applire.services.cv import _render_cv_background

    job, cv, profile = await _seed_cv(db, language=language)
    rec = Recorder()
    provider = _cv_provider(rec, language, language_rounds=language_rounds)

    async def _fake_refresh(gap, profile_json, db_, seam=None, **_kw):
        return copy.deepcopy(CV_LEDGER)

    with ExitStack() as stack:
        sl = stack.enter_context(patch("applire.services.cv.AsyncSessionLocal"))
        sl.return_value.__aenter__.return_value = db
        stack.enter_context(_site_hooks())
        stack.enter_context(patch("applire.services.cv.get_provider", return_value=provider))
        stack.enter_context(patch("applire.services.cv.LLM_REVIEW_MAX_RETRIES", 2))
        stack.enter_context(patch("applire.services.keyword_ledger.refresh_persist_and_rescore",
                                  new=_fake_refresh))
        stack.enter_context(patch("applire.services.cv.get_cv_html",
                                  new=AsyncMock(return_value="<html></html>")))
        stack.enter_context(patch("applire.services.cv._html_to_pdf", new=AsyncMock(return_value=b"pdf")))
        stack.enter_context(patch("applire.services.ats_audit.extract_text_and_pages",
                                  new=MagicMock(side_effect=lambda pdf: ("text", 2))))
        stack.enter_context(frozen_clock())
        if segmented:
            stack.enter_context(patch("applire.services.cv._should_segment_upfront",
                                      new=AsyncMock(return_value=True)))
        await _render_cv_background(cv.id, job.id, profile.id, "classic_german", user_id=profile.user_id)
    return rec.calls


# ── pure builders reached only through a person's action ──────────────────────


def capture_builders() -> list[dict[str, Any]]:
    """The delivery edits (one sentence, per mode and language), the removal rewrites
    and the take-out review, built directly from their pure builders."""
    from applire.prompts import review_rewrite as rr

    out: list[dict[str, Any]] = []
    sentence = "At Kestrel Logistik GmbH I built 40 partner interfaces on Apache Camel, cutting costs by 30 %."
    for lang in ("de", "en"):
        for mode in ("move", "narrow", "as_goal", "drop_result", "translate"):
            prompt = rr.build_delivery_edit_prompt(
                mode, sentence, language=lang, station="Kestrel Logistik GmbH",
                profile_excerpt="Built 40 partner interfaces on Apache Camel", figure="30 %")
            out.append({"kind": "builder", "site": f"review_delivery:{mode}:{lang}",
                        "system": rr.DELIVERY_EDIT_SYSTEM_PROMPT, "prompt": prompt})
        for kind in ("summary", "skills", "bullets", "letter_paragraph"):
            for figures_only, system in ((False, rr.REVIEW_REWRITE_SYSTEM_PROMPT),
                                         (True, rr.REVIEW_FIGURE_REWRITE_SYSTEM_PROMPT)):
                prompt = rr.build_review_rewrite_prompt(
                    sentence, ["30 %"] if figures_only else ["Apache Camel"], passage_kind=kind,
                    language=lang, occurrences=["Apache Camel"], figures_only=figures_only)
                out.append({"kind": "builder", "site": f"review_rewrite:{kind}:{lang}:{figures_only}",
                            "system": system, "prompt": prompt})
    out.append({"kind": "builder", "site": "review_delivery:figure_out_review",
                "system": rr.FIGURE_OUT_REVIEW_SYSTEM_PROMPT,
                "prompt": rr.build_figure_out_review_prompt(sentence, sentence[:60] + ".", "30 %")})
    # Family P (ADR-040 §4, MD-SG28): the class call, both system prompts, on a fixed finding
    # list, document and profile record.
    from applire.prompts import point_class as pc

    findings = ["Apache Camel is stated twice in paragraph 2.", "The posting asks for Kafka; the letter never names it.",
                "\"Kestrel Logistik\" is written \"Kestrel Logistics\" in the closing."]
    document = {"body": {"paragraphs": [sentence, "I built 40 partner interfaces on Apache Camel."]}}
    profile = {"work_experience": [{"role": "Integration Engineer", "company": "Kestrel Logistik GmbH",
                                    "start_date": "2019-04", "achievements": ["Built 40 partner interfaces on Apache Camel"]}],
               "skills": [{"name": "Apache Camel"}]}
    for with_profile in (False, True):
        out.append({"kind": "builder", "site": f"terminal_point_class:{'profile' if with_profile else 'plain'}",
                    "system": pc.point_class_system_prompt(with_profile=with_profile),
                    "prompt": pc.build_point_class_prompt(findings, document, profile if with_profile else None)})
    return out


def capture_blocks() -> list[dict[str, Any]]:
    """The code-written blocks of ADR-104 cl. 4 (and the two rule-carrying blocks found
    beside them), rendered from their pure renderers with fixture rows — the parts of
    the chains above that the fixture documents do not reach (the [letter.figure] code
    finding, the CV gap hints) and every block's row-free variants."""
    from unittest import mock

    from applire.services import cover_letter as svc
    from applire.services import cover_letter_positioning as pos
    from applire.services import cv_gap_hints as gh
    from applire.services import keyword_ledger as kl
    from applire.services import letter_figure_guard as fg

    out: list[dict[str, Any]] = []

    def add(name: str, text: str) -> None:
        out.append({"kind": "block", "site": f"block:{name}", "system": "", "prompt": text})

    add("word_floor", pos._render_word_floor_block(151, 200))
    add("role_titles", pos.render_role_titles_block([
        pos.RoleTitle(title="Integration Lead", aliases=("Integrationsleiterin",), org="Kestrel Logistik GmbH",
                      span="2019-04 – present", cv_form="Integrationsleiterin"),
        pos.RoleTitle(title="Software Engineer", aliases=(), org="Nordlicht Therapeutics SE", span="2014 – 2019"),
    ]))
    for ended in (True, False):
        add(f"employer_record:{ended}", pos.render_employer_record([
            {"role": "Software Engineer", "company": "Nordlicht Therapeutics SE", "start_date": "2014",
             "end_date": "2019" if ended else "present", "ended": ended}]))
    add("figure_ownership", fg.render_figure_ownership_block([
        fg.FigureOwnership(kind="number", value="40", raw="40", owners=("Kestrel Logistik GmbH",),
                           anchor="Kestrel Logistik GmbH"),
        fg.FigureOwnership(kind="percent", value="30", raw="30 %", owners=("Nordlicht Therapeutics SE",)),
    ]))
    for audience in ("letter", "cv"):
        add(f"ledger_writer:{audience}", kl.render_ledger_prompt_block(LETTER_LEDGER, audience=audience))
    add("ledger_reviewer", kl.render_ledger_reviewer_block(LETTER_LEDGER))
    add("coverage_retention", kl.render_coverage_retention_block([LETTER_LEDGER[0]]))
    for entry, tag_only, evidence in ((None, False, ""), (None, True, "built 40 interfaces"),
                                      ("Kestrel Logistik GmbH", False, "")):
        add(f"cv_gap_hint:{entry}:{tag_only}:{bool(evidence)}", gh._issue_text(gh.UnderclaimedConcept(
            concept="Apache Kafka", evidence=evidence, fit_weight=1.0, surface_forms=("Kafka",),
            tag_only=tag_only, evidence_entry=entry)))
    borrowed = [{"raw": "30 %", "foreign_owner_labels": ["Nordlicht Therapeutics SE"],
                 "sentence": "At Kestrel Logistik GmbH I cut costs by 30 %.",
                 "placed_by": "sentence", "placed_label": "Kestrel Logistik GmbH"}]
    with mock.patch.object(fg, "letter_figure_findings", return_value=borrowed):
        findings = svc._letter_v2_findings(
            {"body": {"paragraphs": ["Dear Hiring Manager,", "At Kestrel Logistik GmbH I cut costs by 30 %."]}},
            profile_json={}, keyword_ledger=[], denied_concepts=[])
    add("letter_figure_finding", "\n".join(f.text for f in findings if f.family == "figure"))
    # MD-RR31: the CV's PINNED FACTS blocks (pin_reach): the writer header per language,
    # the corrector's reference header, and the reviewer's check block with every status.
    from applire.schemas.application import FactPin
    from applire.schemas.profile import MasterProfileData
    from applire.services import pin_reach as pr

    pin = FactPin(pin_id="p1", entry_type="work", entry_id=CV_WORK_ID,
                  quote="Backend-Services in Python gebaut.", targets=["cv"])
    pin2 = FactPin(pin_id="p2", entry_type="skill", entry_id="s1", quote="Kubernetes", targets=["cv"])
    prof = MasterProfileData.model_validate(copy.deepcopy(CV_PROFILE))
    for lang in ("en", "de"):
        add(f"pinned_cv_writer:{lang}", pr.render_pinned_facts_block(
            [pin, pin2], prof, target="cv", language=lang))
    add("pinned_cv_corrector", pr.render_pinned_facts_block(
        [pin, pin2], prof, target="cv", language="de", audience="corrector"))
    label = "work: Senior Software Engineer, Acme GmbH"
    add("pinned_cv_check", pr.render_pinned_facts_check_block(
        demand=[(pin, label)], conflicted=[(pin2, "skill", ["Rust"])], present=[(pin2, "skill")],
        already_demanded=[(pin, label)], report_only=[(pin2, "skill")]))
    return out
