# Copyright (C) 2024-2026 Tobias Rosenbaum
#
# This file is part of Applire.
#
# Applire is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# Applire is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with Applire. If not, see <https://www.gnu.org/licenses/>.

"""Mock LLM provider for CI/CD and E2E testing — no API key required.

Activated via LLM_PROVIDER=mock in .env.ci.

Detection strategy: inspects the `system` prompt to identify which service
is calling, then returns a canned schema-valid response instantly.

System prompt fingerprints:
  "HR analyst"                     → job analysis          (aparse_json → dict)
  "CV analyst"                     → profile parsing       (aparse_json → dict)
  "three-category gap analysis"    → gap analysis          (aparse_json → dict)
  "dach career consultant"         → CV tailoring — PROSE shape, ids parsed from
                                     the caller's prompt (aparse_json → dict)
  "expert career analyst"          → gap clustering        (aparse_json → list)
  "expert career coach"            → targeted question     (aparse_json → dict)
  "expert dach career coach"       → cover letter          (aparse_json → dict)
  "cv profile corrector"           → CV extraction refinement   (aparse_json → dict)
  "profile data corrector"         → profile extraction refinement (aparse_json → dict)
  "tailored cv corrector"          → CV tailoring refinement    (aparse_json → dict)
  "career analyst. given a candidate's complete experience history"
                                   → batch skill estimation (aparse_json → dict, prompt-keyed)
  "experience field analyst"       → role field expectations    (aparse_json → dict, prompt-keyed)
  "verifying one narrow claim"     → ADR-061 stance adjudication (aparse_json → dict, prompt-keyed)
  "you check bullet points of one person's professional profile"
                                   → D-B3V6 import restatement check (aparse_json → {"items": []})
  "strict verification function"   → Oracle narrow entailment (#404 retrofit) (aparse_json → dict)
  "truthfulness oracle's equivalence judge" → ADR-068 bounded equivalence judgement
                                     (cross-language + restatement seams) (aparse_json → dict, prompt-keyed)
  "truthfulness oracle's sentence triage classifier" → ADR-068 (2026-08-08) sentence
                                     triage seam (aparse_json → dict, prompt-keyed)
  "you review one edit of one line of a job-application document"
                                   → #856 M-13 take-out reviewer (aparse_json → {"verdict": "SAME_MINUS_RESULT"})
  "the words of the document it is about"
                                   → GB-16 final-review anchor call (aparse_json → {"anchors": [...]},
                                     every point anchored on words the draft contains)
  (acomplete, any)                 → interview question    (acomplete → str)
"""

import copy
import json
import re
from typing import Any

from applire.prompts.preamble import own_system
from applire.prompts.oracle_triage import (
    # ADR-068 (2026-08-08) — the sentence-triage user prompt's item shape,
    # imported rather than re-declared: the caller's citation check compares
    # against exactly the sentence this regex lifts back out.
    ORACLE_TRIAGE_ITEM_RE as _TRIAGE_ITEM_RE,
)
from applire.providers.llm.base import LLMProvider


_JOB_ANALYSIS_RESPONSE: dict[str, Any] = {
    "company_name": "TechVision GmbH",
    "role_title": "Senior Software Engineer",
    "required_skills": ["Python", "FastAPI", "PostgreSQL", "Docker", "REST APIs", "CI/CD pipelines", "5+ years Python experience"],
    "nice_to_have_skills": ["Kubernetes", "GraphQL", "Redis"],
    "keywords": ["backend", "microservices", "CI/CD", "agile", "DACH"],
    "seniority_level": "Senior",
    "company_culture_signals": ["agile", "remote-friendly", "innovation-driven"],
    "language_requirement": "German B2 or English fluent",
}

_PROFILE_PARSE_RESPONSE: dict[str, Any] = {
    # Rich profile: completeness = personal_info (0.15) + work_experience (0.40)
    #               + languages (0.10) = 0.65 — passes the > 0.6 upload/import assertions.
    "personal_info": {
        "name": "Anna Bauer",
        "email": "anna.bauer@example.de",
        "phone": "+49 170 1234567",
        "location": "Munich, Germany",
    },
    "work_experience": [
        {
            "company": "TechVision GmbH",
            "role": "Senior Software Engineer",
            "start_date": "2021-03",
            "end_date": None,
            "is_current": True,  # #155 — extraction marks ongoing roles explicitly
            "description": "Backend development with Python and FastAPI.",
            "bullets": [
                "Built REST APIs serving 50k daily active users.",
                "Introduced CI/CD pipelines, reducing deploy time by 40%.",
            ],
        },
        {
            "company": "StartupX AG",
            "role": "Software Engineer",
            "start_date": "2018-06",
            "end_date": "2021-02",
            "description": "Full-stack development in an agile team.",
            "bullets": [
                "Improved test coverage from 30% to 85% using pytest.",
            ],
        },
    ],
    "education": [
        {
            "institution": "Technische Universität Berlin",
            "degree": "Master of Science",
            "field": "Computer Science",
            "start_date": "2016-10",
            "end_date": "2018-05",
        }
    ],
    "skills": [
        {"name": "Python", "category": "technical", "proficiency": "expert"},
        {"name": "FastAPI", "category": "technical", "proficiency": "advanced"},
        {"name": "PostgreSQL", "category": "technical", "proficiency": "advanced"},
        {"name": "Docker", "category": "technical", "proficiency": "intermediate"},
        {"name": "Git", "category": "technical", "proficiency": "advanced"},
    ],
    "languages": [
        {"language": "German", "level": "Native"},
        {"language": "English", "level": "C1"},
    ],
    # #190 — a certification whose name also reads as a framework/standard (ITIL),
    # so the mock exercises the cert-import path end-to-end; without this key the
    # whole suite was blind to certification loss on import.
    "certifications": [
        {
            "name": "ITIL Foundation",
            "issuing_organization": "AXELOS",
            "date_obtained": "2020-05-01",
            "expiry_date": None,
            "credential_id": None,
            "credential_url": None,
        }
    ],
    "projects": [
        {
            "name": "CI/CD Migration",
            "description": "Migrated legacy Jenkins pipelines to GitHub Actions.",
            "role": "Lead Developer",
            "start_date": "2022-01",
            "end_date": "2022-06",
            "responsibilities": ["Designed pipeline architecture", "Wrote reusable workflow templates"],
            "achievements": ["Reduced average build time from 18 min to 4 min (−78%)"],
            "technologies": ["GitHub Actions", "Docker", "Python"],
            "url": None,
            "associated_experience": "TechVision GmbH",
        }
    ],
}

_GAP_ANALYSIS_RESPONSE: dict[str, Any] = {
    # One entry per JD requirement (required_skills + nice_to_have_skills).
    # Statuses are grounded in _PROFILE_PARSE_RESPONSE for Anna Bauer.
    # Score (REQUIRED_SLOT=1.0, NICE_TO_HAVE_SLOT=0.5, direct=1.0, partial=0.5, gap=0.0):
    #   earned = 6×1.0 + 0×1.0 + 1×0.5×0.5 + 0×0.5 + 0×0.5 = 6.25
    #   total  = 7×1.0 + 3×0.5 = 8.5  →  score ≈ 0.735
    # Each item also carries surface_forms (literal ATS aliases, ADR-048) — the
    # gap LLM groups keyword variants under the concept the candidate holds.
    "classifications": [
        # required_skills — all 7 must be covered
        {"requirement": "Python",                    "status": "direct",  "reason": "listed as expert in skills", "surface_forms": ["Python"]},
        {"requirement": "FastAPI",                   "status": "direct",  "reason": "listed as advanced in skills", "surface_forms": ["FastAPI"]},
        {"requirement": "PostgreSQL",                "status": "direct",  "reason": "listed as advanced in skills", "surface_forms": ["PostgreSQL", "Postgres"]},
        {"requirement": "Docker",                    "status": "direct",  "reason": "listed as intermediate in skills", "surface_forms": ["Docker"]},
        {"requirement": "REST APIs",                 "status": "direct",  "reason": "built REST APIs serving 50k DAU", "surface_forms": ["REST APIs", "REST"]},
        {"requirement": "CI/CD pipelines",           "status": "direct",  "reason": "introduced CI/CD pipelines in current role", "surface_forms": ["CI/CD pipelines", "CI/CD"]},
        {"requirement": "5+ years Python experience","status": "gap",     "reason": "duration not explicitly stated in profile", "surface_forms": ["5+ years Python experience"]},
        # nice_to_have_skills — all 3 covered
        {"requirement": "Kubernetes",                "status": "partial", "reason": "adjacent Docker experience, no Kubernetes explicitly", "surface_forms": ["Kubernetes", "K8s"]},
        {"requirement": "GraphQL",                   "status": "gap",     "reason": "no signal in profile", "surface_forms": ["GraphQL"]},
        {"requirement": "Redis",                     "status": "gap",     "reason": "no signal in profile", "surface_forms": ["Redis"]},
        # keyword-only ATS terms (fit_weight 0 — classified for coverage, ADR-048)
        {"requirement": "backend",                   "status": "direct",  "reason": "backend engineer across roles", "surface_forms": ["backend", "back-end"]},
        {"requirement": "microservices",             "status": "gap",     "reason": "no microservices signal in profile", "surface_forms": ["microservices", "microservices architecture"]},
        {"requirement": "agile",                     "status": "direct",  "reason": "agile delivery in current role", "surface_forms": ["agile", "Scrum"]},
        {"requirement": "DACH",                      "status": "partial", "reason": "German-speaking, DACH market context", "surface_forms": ["DACH"]},
    ],
    "strengths": ["Python", "FastAPI", "PostgreSQL", "REST APIs", "CI/CD pipelines"],
    "keyword_gaps": ["microservices architecture", "Kubernetes", "GraphQL"],
}

# E049 / ADR-067: the CV writer's response is PROSE ONLY — summary, id-keyed work
# bullets, skills. Contact, employer/role/dates, education and languages are joined
# deterministically from the vault by services.cv.assemble_tailored_cv, so the mock
# no longer hardcodes any of them. Work-entry ids are NOT canned either: they are
# parsed from the caller's own prompt (see _mock_cv_tailoring), because assembly
# fails closed on an id that is not in the vault set.
_CV_TAILORING_SUMMARY = (
    "Experienced software engineer with a strong background in Python and FastAPI, "
    "specialising in backend systems for the DACH market. "
    "Proven track record delivering scalable REST APIs and CI/CD pipelines."
)

_CV_TAILORING_SKILLS = ["Python", "FastAPI", "PostgreSQL", "Docker", "REST APIs", "CI/CD", "Git"]

# Per-entry bullet sets, assigned to the prompt's work-entry ids in order (cycling).
_CV_TAILORING_BULLETS: list[list[str]] = [
    [
        "Designed and implemented microservices with FastAPI and PostgreSQL.",
        "Introduced CI/CD pipelines via GitHub Actions, reducing deploy time by 40%.",
        "Led migration from monolith to containerised Docker architecture.",
    ],
    [
        "Built REST APIs serving 50k daily active users.",
        "Improved test coverage from 30% to 85% using pytest.",
    ],
]

# The id channel's own header (``cv_budget.render_budget_table``), anchored at
# LINE START: prompt prose legitimately names the block mid-sentence (the #303
# evidence digest tells the writer "within the ROLE BULLET BUDGETS ceiling"),
# and a bare substring search would start the block at that mention and sweep
# in every bulleted line beneath it. Matching is scoped to the block — see
# ``_budget_block``.
_BUDGET_HEADER_RE = re.compile(r"^ROLE BULLET BUDGETS", re.MULTILINE)
_BUDGET_ID_RE = re.compile(r"^\s*-\s*\[([^\]]+)\]", re.MULTILINE)
_PROFILE_BLOCK_RE = re.compile(
    r"CANDIDATE PROFILE[^\n]*:\n(?P<json>\{.*?\})\s*(?:\n\n[A-Z]|\Z)", re.DOTALL
)
_ID_RE = re.compile(r'"id"\s*:\s*"([^"]+)"')


def _budget_block(prompt: str) -> str:
    """The ROLE BULLET BUDGETS block only, or "" when the prompt has none.

    The id channel is a BLOCK, not a line shape, and reading it as a line
    shape is how PR #473's integration stack came to key CV prose to the
    work-entry id ``'Python'``: ``_BUDGET_ID_RE`` was run over the whole
    prompt, so any other block leading its items with ``- [label]`` was read
    as ids. The mock is what the entire integration tier's determinism rests
    on, so it fails closed (no block → no ids → the assembled CV keeps every
    vault entry with empty bullets) rather than guessing from stray text.
    """
    m = _BUDGET_HEADER_RE.search(prompt)
    if m is None:
        return ""
    start = m.start()
    end = prompt.find("\n\n", start)
    return prompt[start:] if end < 0 else prompt[start:end]


def _prompt_work_ids(prompt: str) -> list[str]:
    """Extract the vault work-entry ids the real writer would key its response to.

    Priority: (1) the ROLE BULLET BUDGETS block's `- [<id>] ...` lines — the
    production id channel, ADR-067 clause 3, matched inside that block only
    (see :func:`_budget_block`); (2) the CANDIDATE PROFILE JSON block's
    work_experience ids; (3) any `"id": "..."` occurrences as a last resort.
    Deduped, order-preserving. Empty when the prompt carries no ids at all —
    the assembled CV then keeps every vault entry with empty bullets.
    """
    ids = _BUDGET_ID_RE.findall(_budget_block(prompt))
    if not ids:
        m = _PROFILE_BLOCK_RE.search(prompt)
        if m:
            try:
                profile = json.loads(m.group("json"))
                ids = [
                    str(w.get("id"))
                    for w in (profile.get("work_experience") or [])
                    if isinstance(w, dict) and w.get("id")
                ]
            except (ValueError, AttributeError):
                ids = _ID_RE.findall(m.group("json"))
    if not ids:
        ids = _ID_RE.findall(prompt)
    seen: set[str] = set()
    out: list[str] = []
    for i in ids:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def _mock_anchors(prompt: str) -> dict[str, Any]:
    """GB-16: ``{"anchors": [{n, anchor, missing}]}`` for the anchor call's numbered
    issues — each anchored on the first (at most 12) words of the delivered document's
    first non-empty line, so the code check finds every anchor."""
    head, _, issues = prompt.partition("\nISSUES:\n")
    document = head.split("DELIVERED DOCUMENT:\n", 1)[-1]
    first = next((ln.strip() for ln in document.splitlines() if ln.strip()), "")
    anchor = " ".join(first.split()[:12])
    numbers = [int(n) for n in re.findall(r"^(\d+)\. ", issues, flags=re.M)]
    return {"anchors": [{"n": n, "anchor": anchor, "missing": False} for n in numbers]}


def _mock_cv_tailoring(prompt: str) -> dict[str, Any]:
    """Schema-valid prose response for the CV writer AND its review-loop corrector
    (both receive the vault ids in their prompt: the writer via the budget block /
    profile JSON, the corrector via the re-sent CANDIDATE PROFILE)."""
    work = [
        {
            "id": wid,
            "bullets": list(_CV_TAILORING_BULLETS[i % len(_CV_TAILORING_BULLETS)]),
            "projects": [],
        }
        for i, wid in enumerate(_prompt_work_ids(prompt))
    ]
    return {
        "summary": _CV_TAILORING_SUMMARY,
        "work": work,
        "skills": list(_CV_TAILORING_SKILLS),
    }

_RECONCILE_RESPONSE: dict[str, Any] = {
    "ops": [
        {"op": "upsert_skill", "name": "Python", "category": "technical",
         "proficiency": "advanced", "evidence": []},
        # #190 — a certification in the new information is emitted as its own
        # upsert_certification op, never folded into upsert_skill (reconcile rule 10).
        {"op": "upsert_certification", "name": "ITIL Foundation",
         "issuing_organization": "AXELOS", "date_obtained": "2020-05-01"},
    ],
    "ambiguities": [],
}

# US185 — when the reconciler is unsure whether a new role is the same as an
# existing one it must ASK, not guess. Triggered (mock-side) by the synonym-fold
# UAT fixture ("Owner at applire" vs an existing "Founder & Lead Developer") so
# the confirmation surfacing path is exercised deterministically under the mock.
_RECONCILE_AMBIGUITY_RESPONSE: dict[str, Any] = {
    "ops": [],
    "ambiguities": [
        {
            "op": "request_confirmation",
            "question": (
                "Is 'Owner at applire' the same as your existing "
                "'Founder & Lead Developer' role?"
            ),
            "options": ["Yes, same role", "No, separate roles"],
            "context": {
                "existing": "Founder & Lead Developer",
                "incoming": "Owner at applire",
            },
        }
    ],
}

# #187 — a skill whose only relation to an existing skill is bare single-token
# containment ('Docker Compose' ⊃ 'Docker'). The reconciler is STATELESS, so it
# re-emits this identical op even on the confirmation-resolution turn — which is
# exactly what makes the interview confirmation loop reproducible under the mock.
_RECONCILE_DOCKER_COMPOSE_RESPONSE: dict[str, Any] = {
    "ops": [
        {"op": "upsert_skill", "name": "Docker Compose", "category": "technical",
         "proficiency": "intermediate", "evidence": []},
    ],
    "ambiguities": [],
}

# #353 — ONE turn whose answer names SEVERAL skills that each bare-single-token-
# contain the same existing skill ('SAP PP'/'SAP MM'/'SAP SD' vs an existing
# 'SAP'). The applier emits a containment confirmation per op, so this fixture is
# the deterministic mock-side reproduction of the charter-run shape where a
# single turn owes the candidate MORE THAN ONE question (the run had two; three
# keeps the queue itself — not just its head — under test).
_RECONCILE_SAP_MODULES_RESPONSE: dict[str, Any] = {
    "ops": [
        {"op": "upsert_skill", "name": "SAP PP", "category": "technical",
         "proficiency": "advanced", "evidence": []},
        {"op": "upsert_skill", "name": "SAP MM", "category": "technical",
         "proficiency": "advanced", "evidence": []},
        {"op": "upsert_skill", "name": "SAP SD", "category": "technical",
         "proficiency": "advanced", "evidence": []},
    ],
    "ambiguities": [],
}

_CLUSTERING_RESPONSE: list[dict] = [
    {
        "id": "cluster-python-experience",
        "label": "Python Experience Depth",
        "category": "C",
        "gaps": ["5+ years Python experience"],
        "jd_skills": ["Python", "FastAPI"],
        "jd_context": "Senior role requiring deep Python expertise",
    },
    {
        "id": "cluster-cloud-infra",
        "label": "Cloud & Infrastructure",
        "category": "B",
        "gaps": ["Kubernetes", "microservices architecture"],
        "jd_skills": ["Kubernetes", "Docker"],
        "jd_context": "Containerised microservices with Kubernetes orchestration",
    },
]

_QUESTION_RESPONSE: dict[str, Any] = {
    "question": (
        "Can you describe your experience with Python in a professional context, "
        "including projects where you used it extensively?"
    ),
    "choices": [
        "5+ years hands-on Python in production systems",
        "Used Python primarily for scripting or smaller projects",
        "Mostly self-taught or academic Python experience",
    ],
}

_COVER_LETTER_RESPONSE: dict[str, Any] = {
    "header": {
        "name": "Anna Bauer",
        "address": "Hauptstraße 42, 10115 Berlin",
        "phone": "+49 170 1234567",
        "email": "anna.bauer@example.de",
    },
    "recipient": {
        "name": "Herr Dr. Müller",
        "title": "Personalleiter",
        "company": "TechVision GmbH",
        "address": "Unter den Linden 1, 10117 Berlin",
        "date": "02. Mai 2026",
    },
    # The body deliberately sits inside the DACH norm band (REGION_NORMS["DACH"]:
    # floor 200, budget 300 words). #272 Task 6 added the lower bound, and a mock
    # that mirrors the real contract must satisfy it — otherwise every mock-stack
    # E2E letter trips the word-floor reviewer block and the mock tier stops
    # reflecting the production path (the ADR-047 "mock mirrors the shape"
    # discipline).
    "body": {
        "paragraphs": [
            (
                "Sehr geehrter Herr Dr. Müller, mit großem Interesse habe ich Ihre "
                "Stellenausschreibung als Senior Software Engineer gelesen und bewerbe "
                "mich hiermit auf diese Position. Dass Sie Ihre Backend-Plattform "
                "konsequent auf Microservices und automatisierte Auslieferung "
                "ausrichten, deckt sich unmittelbar mit dem, woran ich in den "
                "vergangenen Jahren am liebsten gearbeitet habe."
            ),
            (
                "Als erfahrene Software-Ingenieurin mit über sechs Jahren Praxis in "
                "Python und FastAPI bringe ich die gesuchten Kernkompetenzen vollständig "
                "mit. Bei TechVision GmbH habe ich skalierbare REST-APIs entwickelt und "
                "CI/CD-Prozesse eingeführt, die die Deployment-Zeit um 40 % reduzierten. "
                "Darüber hinaus habe ich Microservices in Docker containerisiert und "
                "mit PostgreSQL als zentralem Datenspeicher betrieben. In diesem Umfeld "
                "habe ich Code-Reviews als festen Bestandteil der Entwicklung etabliert "
                "und jüngere Kolleginnen und Kollegen fachlich begleitet."
            ),
            (
                "Ihr Fokus auf Microservice-Architekturen und agile Entwicklungsmethoden "
                "spricht mich besonders an, da ich in diesem Umfeld bereits erfolgreich "
                "gearbeitet habe und weitere Impulse setzen möchte. Besonders reizt mich "
                "daran, technische Standards aktiv mitzugestalten und Verantwortung für "
                "die Qualität ganzer Systeme zu übernehmen. Aus der Arbeit an verteilten "
                "Systemen weiß ich, wie sehr belastbare Schnittstellen und automatisierte "
                "Tests über die Geschwindigkeit eines wachsenden Produkts entscheiden."
            ),
            (
                "Über die Möglichkeit, mich in einem persönlichen Gespräch vorzustellen, "
                "würde ich mich sehr freuen. Meine Gehaltsvorstellung liegt bei "
                "95.000 € brutto jährlich."
            ),
        ]
    },
    "signature": {
        "closing": "Mit freundlichen Grüßen",
        "name": "Anna Bauer",
    },
}

#: M5.7.1 — the CV section assist's three responses. Deliberately German and
#: deliberately CV-shaped: the point of a mock fingerprint is that a mock-stack run
#: reads like the real one, and the assist's output is pasted into a CV section.
_ASSIST_QUESTION = (
    "Wie viele Mitarbeitende hast du in dieser Rolle direkt geführt, "
    "und über welchen Zeitraum?"
)
_ASSIST_SUGGESTION = (
    "Führung von zwei Fertigungsbereichen mit 38 Mitarbeitenden im Dreischichtbetrieb."
)
_ASSIST_REWRITE = (
    "Verantwortung für zwei Fertigungsbereiche mit 38 Mitarbeitenden; "
    "Ausschussquote von 4,1 % auf 2,3 % gesenkt."
)

_INTERVIEW_QUESTION = (
    "Can you describe a specific project where you implemented CI/CD pipelines "
    "and explain the tools and processes you used?"
)

# ADR-061 clause 2 — parses applire.prompts.stance_adjudication's exact
# user-prompt shape: "TOKEN (kind): token\n\nTURN:\nturn_text\n\nDoes TURN...".
_STANCE_ADJUDICATION_RE = re.compile(
    r"TOKEN \([^)]*\): (?P<token>.*?)\n\nTURN:\n(?P<turn>.*?)\n\nDoes TURN state",
    re.DOTALL,
)
_WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)


_SKILL_ESTIMATION_RE = re.compile(
    r"Estimate years of experience for each of the following skills:\n(\[.*?\])\n",
    re.DOTALL,
)


def _mock_skill_estimation(prompt: str) -> dict[str, Any]:
    """Deterministic stand-in for the batch skill-estimation call (#658).

    Real response shape (``{"SkillName": integer_or_null, …}``) rather than the
    generic ``{"mock": …}`` fallback, which ``skill_enrichment`` reads as "no
    estimate for anything" — so the seam was never exercised on the mock stack
    at all, in either direction. That is the #264 lesson in a new place (ADR-047:
    the mock mirrors the response SHAPE, so the mock suites test the same
    branching as production).

    No randomness, and grounded exactly as the real prompt instructs: a skill
    gets an integer ONLY when its name occurs literally in the experience
    history block the caller supplied, and ``null`` otherwise — never a number
    invented for a skill the input does not support. Both branches of the
    caller's own handling are therefore reachable on the mock stack.
    """
    match = _SKILL_ESTIMATION_RE.search(prompt)
    if not match:
        # Prompt shape changed underneath this parser — fail toward the caller's
        # own safe default (no estimates) rather than guessing.
        return {"mock": True, "raw_prompt_length": len(prompt)}

    try:
        skill_names = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {"mock": True, "raw_prompt_length": len(prompt)}

    history = prompt[: match.start()].lower()
    estimates: dict[str, Any] = {}
    for name in skill_names:
        if not isinstance(name, str):
            continue
        grounded = re.search(rf"(?<!\w){re.escape(name.lower())}(?!\w)", history)
        estimates[name] = _MOCK_SKILL_YEARS if grounded else None
    return estimates


#: Deliberately small and well inside `_max_plausible_years` (#264) for every
#: realistic career span, so the mock can never trip the caller's own ceiling.
_MOCK_SKILL_YEARS = 3


def _mock_stance_adjudication(prompt: str) -> dict[str, Any]:
    """Deterministic stand-in for the real testimony adjudication call.

    Real-shape response (``{"answer": ..., "quote": ...}``, ADR-047's "mock
    mirrors the response shape" precedent) so the mock stack exercises the
    SAME confirmed/unconfirmed branching a real provider drives, rather than
    always falling back to unconfirmed via the generic ``{"mock": ...}``
    fallback (2026-07-27 review finding — that silent difference makes the
    mock IQ/OQ/PQ suites test a different product than production).

    No randomness: "yes" is returned ONLY when a content word of TOKEN (the
    longest word first — a rough "head noun" heuristic, case-insensitive,
    word-boundary matched) appears literally in TURN, and the returned
    "quote" is always a VERBATIM substring of TURN — sliced out around the
    match, never paraphrased or invented — so it also passes the caller's own
    deterministic citation check exactly as a correct real-provider answer
    would. No match -> {"answer": "no", "quote": ""}, same as a real
    provider correctly declining to confirm.
    """
    m = _STANCE_ADJUDICATION_RE.search(prompt)
    if not m:
        # Prompt shape changed underneath this parser — fail toward the
        # caller's own safe default (malformed -> unconfirmed) rather than
        # guessing.
        return {"mock": True, "raw_prompt_length": len(prompt)}

    token = m.group("token").strip()
    turn = m.group("turn")
    # ADR-061 amended 2026-10-18 (DEL-5 (1)): a built-in interview TURN is
    # split into Applire's QUESTION and the candidate's ANSWER, and the caller
    # verifies the quote against the ANSWER only — so the mock reads and
    # quotes the ANSWER, exactly as a correct real-provider answer would.
    from applire.prompts.stance_adjudication import TURN_ANSWER_HEADING

    if TURN_ANSWER_HEADING in turn:
        turn = turn.split(TURN_ANSWER_HEADING, 1)[1].lstrip("\n")
    turn_lower = turn.lower()

    words = sorted({w for w in _WORD_RE.findall(token) if len(w) >= 2}, key=len, reverse=True)
    match_word: str | None = None
    for w in words:
        if re.search(rf"(?<!\w){re.escape(w.lower())}(?!\w)", turn_lower):
            match_word = w
            break

    if match_word is None:
        return {"answer": "no", "quote": ""}

    # Slice a verbatim "sentence" around the match out of the ORIGINAL (not
    # lower-cased) turn text, so the quote is a real substring of TURN.
    idx = turn_lower.find(match_word.lower())
    boundary_chars = ".!?;\n"
    start = max((turn.rfind(c, 0, idx) for c in boundary_chars), default=-1) + 1
    end_candidates = [turn.find(c, idx) for c in boundary_chars]
    end_candidates = [e for e in end_candidates if e != -1]
    end = (min(end_candidates) + 1) if end_candidates else len(turn)
    quote = turn[start:end].strip() or turn.strip()
    return {"answer": "yes", "quote": quote}


# ADR-068 — the bounded equivalence judgement's user prompt shape
# (applire.prompts.oracle_judgement.build_judgement_user_prompt):
# "ITEM <n> (mode: ...):\n...".
_JUDGEMENT_ITEM_RE = re.compile(r"^ITEM (\d+) \(mode: \w+\):", re.MULTILINE)


def _mock_oracle_judgement(prompt: str) -> dict[str, Any]:
    """Hermetically stable, ALWAYS fail-safe: every item comes back
    ``corresponds="uncertain"`` with an empty ``vault_quote`` — a citation
    that will never verify, so the caller's own citation-drop path is what
    resolves it, exactly the way an honest "I looked and couldn't tell"
    provider answer would. Tests that need a specific grant/deny outcome use
    a targeted stub provider instead (the ADR-061 stance-adjudication /
    outcome-critic precedent — this mock only proves the CHAIN is recognised,
    never substitutes for a real judgement)."""
    indices = [int(m) for m in _JUDGEMENT_ITEM_RE.findall(prompt)]
    if not indices:
        indices = [0]
    return {
        "items": [
            {"index": i, "corresponds": "uncertain", "vault_quote": ""} for i in indices
        ]
    }


_PLACEMENT_ITEM_RE = re.compile(r'^\{"id": "(I\d+)"', re.MULTILINE)


def _mock_figure_placement(prompt: str) -> dict[str, Any]:
    """#856 — hermetically stable and PERMISSIVE-SAFE: every item answers "the
    statement presents the figure by itself" (no work) and "every listed unit
    states the same result", so the mock stack never holds a document on this
    seam and never leaves it incomplete. Tests that need a hold use a stub provider."""
    ids = _PLACEMENT_ITEM_RE.findall(prompt) or ["I1"]
    units = re.findall(r"^(U\d+): ", prompt, re.MULTILINE)
    return {"items": [{"id": i, "works": [], "result_words": "", "result_units": list(units)} for i in ids]}


def _mock_oracle_triage(prompt: str) -> dict[str, Any]:
    """ADR-068 (amended 2026-08-08) — the pre-grading sentence-triage seam.

    Hermetically stable and ALWAYS PERMISSIVE-SAFE: every sentence comes back
    ``candidate-claim``, echoed verbatim so the caller's document-side
    citation verifies honestly. That is this seam's own fail-safe direction —
    a wrong answer here EXEMPTS a claim from audit, so the mock must never
    hand out exemptions it cannot justify; a mock-stack run that granted them
    would make CI green on a hole in the Oracle. Tests needing an
    ``employer-fact``/``epistolary-form`` outcome use a targeted stub provider
    (the ADR-061/ADR-068 precedent) — this mock only proves the CHAIN is
    recognised, never substitutes for a real judgement.
    """
    return {
        "items": [
            {
                "index": int(index),
                "classification": "candidate-claim",
                "sentence_quote": text,
            }
            for index, text in _TRIAGE_ITEM_RE.findall(prompt)
        ]
    }


def _mock_removal(prompt: str) -> str:
    """Mock of the removal rewrite: the passage minus every fenced form (case- and
    hyphen-insensitive), whitespace tidied. Deterministic, never a model judgement."""
    import re as _re

    from applire.services.untrusted_text import fenced_regions

    try:
        passage = prompt.split("----- PASSAGE START -----\n", 1)[1].rsplit(
            "\n----- PASSAGE END -----", 1
        )[0]
    except IndexError:
        return prompt
    forms = [
        line[2:].strip()
        for region in fenced_regions(prompt)
        for line in region.splitlines()
        if line.startswith("- ")
    ]
    for form in sorted(forms, key=len, reverse=True):
        pattern = r"[\s\-]+".join(_re.escape(t) for t in form.split())
        passage = _re.sub(r"\s*\b" + pattern + r"\w*", "", passage, flags=_re.IGNORECASE)
    return "\n".join(" ".join(line.split()) for line in passage.split("\n") if line.strip())


def _mock_delivery_edit(prompt: str) -> str:
    """Mock of the ADR-099 delivery edit (``DELIVERY_EDIT_SYSTEM_PROMPT``): the
    SENTENCE, unchanged for MOVE, otherwise without its figure tokens (``<EMPTY>``
    when nothing is left). Deterministic; adds nothing."""
    sentence = prompt.rsplit("SENTENCE:\n", 1)[-1].strip()
    if "TASK:\nMOVE" in prompt:
        return sentence
    kept = " ".join(t for t in sentence.split() if not any(ch.isdigit() for ch in t))
    if not kept or kept == sentence:
        return "<EMPTY>" if "TASK:\nNARROW" in prompt else sentence.rstrip(".") + " (überarbeitet)"
    return kept


class MockLLMProvider(LLMProvider):
    """Instant, deterministic LLM provider for CI/CD and E2E tests.

    Returns canned schema-valid responses without any network call.
    Identifies the calling service from the system prompt fingerprint.
    """

    async def acomplete(
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        disable_thinking: bool | None = None,
    ) -> str:
        # M5.7.1 (2026-09-13): the CV section assist's three prompts moved out of
        # `services/cv_assist.py` into `prompts/cv_assist.py`, which is what made
        # `test_mock_provider_fingerprints` able to SEE them — and it immediately
        # reported what had always been true: every assist call under the mock stack
        # returned the English interview question above, so an IQ/OQ/PQ run exercised
        # the assist's plumbing while reading nothing like its real output. Three
        # branches, each returning the SHAPE its call site consumes: a German question
        # the candidate reads, and German CV section prose for the two writing calls.
        system_lower = own_system(system).lower()  # route on the site's prompt, not the shared preamble
        if "einzigen präzisen frage" in system_lower:
            return _ASSIST_QUESTION
        if "generiere verbesserten lebenslauf-text" in system_lower:
            return _ASSIST_SUGGESTION
        if "rewrite the given cv section" in system_lower:
            return _ASSIST_REWRITE
        # ADR-090 cl. 3 (WP-B) — the *Take it out for me* removal rewrite. Returns the
        # shape its call site consumes: the PASSAGE with every listed form cut out, so a
        # mock-stack run of the review take-out saves a changed section instead of an
        # interview question (which would still contain nothing and be refused).
        if (
            "you remove wording from one passage" in system_lower
            or "you remove numbers from one passage" in system_lower  # E-1 figure variant
        ):
            return _mock_removal(prompt)
        # ADR-099 cl. 6/9 (WP-B): the one-sentence delivery edit of the review resolvers.
        if "you edit one sentence of a job-application document" in system_lower:
            return _mock_delivery_edit(prompt)
        return _INTERVIEW_QUESTION

    async def aparse_json(  # type: ignore[override]
        self,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        disable_thinking: bool | None = None,
        json_schema: dict[str, Any] | None = None,
    ) -> Any:
        system_lower = own_system(system).lower()  # route on the site's prompt, not the shared preamble

        if "language reviewer" in system_lower:
            return {"approved": True, "issues": [], "feedback": ""}

        # #856 RULING M-13 — the take-out reviewer (`delivery_actions.review_figure_out`,
        # FIGURE_OUT_REVIEW_SYSTEM_PROMPT). Real shape, the "same minus result" verdict:
        # the mock delivery edit only deletes figure tokens, so on the mock stack the
        # proposal is offered and the two-step card walks end to end. Unrecognised, the
        # generic fallback has no verdict and every take-out would be refused.
        if "you review one edit of one line of a job-application document" in system_lower:
            return {"verdict": "SAME_MINUS_RESULT"}

        # GB-16 — the final review's anchor call (`prompts/review_anchor`). The real shape,
        # one entry per numbered issue, each anchored on words the delivered draft
        # CONTAINS (the first words of its first line) and never "missing": every anchor
        # verifies, nothing is released, and a mock-stack document holds exactly as it
        # did before the anchor existed. (The mock reviewers approve, so on the mock
        # personas the call does not even run; this branch keeps it honest when it does.)
        if "the words of the document it is about" in system_lower:
            return _mock_anchors(prompt)

        # DH-1b — the open findings' class (`services/point_class`). The real shape, one
        # entry per indexed finding, every one `truth`: a mock-stack run keeps today's
        # hold (truth holds), the same as the call's fail-closed default.
        if "you sort the open findings of a final review" in system_lower:
            import re as _re

            findings = prompt.rsplit("FINDINGS:", 1)[-1]
            return {"classes": [
                {"index": int(i), "class": "truth"} for i in _re.findall(r"^\[(\d+)\] ", findings, flags=_re.M)
            ]}

        # M5.7.1 — the ADR-047 prose-segmentation fallback
        # (`services/oracle/extract.py::_segment_prose_llm`). Its instruction became a
        # `system=` argument in this build, which is what let the fingerprint check see
        # it; before that it was invisible and the call degraded to the generic dict,
        # so the segmenter's own fail-safe ("return the whole block as one claim") was
        # the only behaviour a mock run ever exercised. Returns the real
        # `{"claims": [...]}` shape, split on sentence punctuation so the response is a
        # function of the input rather than a fixed string.
        if "segment" in system_lower and "claim" in system_lower:
            import re as _re

            parts = [
                c.strip() for c in _re.split(r"(?<=[.!?])\s+", prompt) if c.strip()
            ]
            return {"claims": parts or [prompt.strip()]}

        # ADR-099 cl. 11 (Hazelnut build 5, WP-A1) — the profile hub's four
        # decision calls (`prompts/profile_decisions.py`). Real shapes, the
        # cautious answer: the merge proposal repeats bullet 1 (adds nothing
        # by construction), a typed reply gets the
        # follow-up, an identity pair is "unsure" (the hub still asks), no
        # duplicate bullets.
        if "you combine two cv bullet points" in system_lower:
            import re as _re

            m = _re.search(r"^Bullet 1: (.*)$", prompt, _re.MULTILINE)
            return {"merged": m.group(1).strip() if m else None}
        if "you read a candidate's typed reply" in system_lower:
            return {"outcome": None, "corrected_value": None,
                    "follow_up": "Which of the offered options do you mean?"}
        if "you compare pairs of entries" in system_lower:
            import re as _re

            ids = _re.findall(r'"pair_id":\s*"([^"]+)"', prompt)
            return {"verdicts": [{"pair_id": i, "verdict": "unsure"} for i in ids]}
        if "two entries of one person's cv profile are being merged" in system_lower:
            return {"pairs": []}
        # ADR-110 (#889) — the language of each side of a name dispute: the cautious
        # answer, none told (the card shows no tag).
        if "holds one name (a job title, a degree" in system_lower:
            import re as _re

            return {"pairs": [{"pair": int(i), "a": None, "b": None}
                              for i in _re.findall(r"^(\d+): A = ", prompt, _re.MULTILINE)]}
        # RULING R2-12 (#889) — the second wording of a name: the cautious answer, no
        # pair is the same name (a question or a receipt stays, nothing is kept).
        if "same name as a in the other language" in system_lower:
            import re as _re

            return {"pairs": [{"pair": int(i), "same": False, "a": None, "b": None}
                              for i in _re.findall(r"^(\d+): ", prompt, _re.MULTILINE)]}
        # ADR-111 (#895) — the language-hint reader: nothing found, nothing asked.
        if "you read short texts from the education section" in system_lower:
            return {"hints": []}
        # RULING B-1 — the goal/task-wording judge: the cautious answer, nothing
        # flagged (no hub question on the mock stack unless a test seeds one).
        if "you read the bullet points of a person's current jobs" in system_lower:
            return {"items": []}
        # D-2 — the already-present judge: nothing matched (items stay asked).
        if "an import of one person's cv did not apply some entries" in system_lower:
            return {"matches": []}
        # D-5 — the certificate identity check: no certificate is the same.
        if "you compare the certificates of one person's profile" in system_lower:
            return {"matches": []}

        # #854 (Sorbet gate-blockers WP-I) — the spoken-conflict rewrite
        # (`prompts/profile_conflict_bullet.py`). The cautious real shape: no
        # bullet, so the conflict is refused (never parked as spoken).
        if "you write one cv bullet. a person answered an interview question" in system_lower:
            return {"bullet": ""}

        # Sorbet invite-gate WP-V — the bullet-replace loop
        # (`prompts/profile_replace.py`). The cautious answers in the real
        # shapes: the author withdraws (both bullets stay, nothing is asked),
        # the reviewer revises. The restatement mock above returns no items,
        # so the mock stack never reaches the loop unless a test seeds one.
        if "you write one bullet of a person's professional profile from two bullets" in system_lower:
            return {"new": None, "reason": "mock: different facts"}
        if "you review one proposed edit of a person's professional profile" in system_lower:
            return {"decision": "revise", "evidence": [], "finding": "mock: keep both"}

        # D-B3V6 (ruling V-3 = A) — the import restatement check. The real
        # shape with nothing restated: every new bullet is written, exactly
        # what the mock stack's imports did before the check existed.
        if "you check bullet points of one person's professional profile" in system_lower:
            return {"items": []}

        # ADR-046 / US181-US182a — single-call profile reconciler. Returns a
        # representative op batch (one upsert_skill) so the interview loop's
        # apply + advance path can be exercised deterministically under the mock.
        if "profile reconciler" in system_lower:
            # US185 — the synonym-fold UAT answer triggers a confirmation request
            # so the human-in-the-loop path is exercised under the mock.
            if "owner at applire" in prompt.lower():
                return copy.deepcopy(_RECONCILE_AMBIGUITY_RESPONSE)
            # #187 — a bare single-token containment ('Docker Compose' vs an
            # existing 'Docker') re-emits the same skill op on EVERY turn, so the
            # interview confirmation-resolution loop is reproducible under the mock.
            if "docker compose" in prompt.lower():
                return copy.deepcopy(_RECONCILE_DOCKER_COMPOSE_RESPONSE)
            # #353 — one answer naming TWO modules of the same existing skill
            # produces TWO containment confirmations in a SINGLE turn.
            if "sap pp" in prompt.lower():
                return copy.deepcopy(_RECONCILE_SAP_MODULES_RESPONSE)
            return copy.deepcopy(_RECONCILE_RESPONSE)

        # ADR-061 clause 2 — the stance-guard testimony adjudication call
        # (applire/prompts/stance_adjudication.py). Must mirror the REAL
        # provider's response shape (ADR-047 precedent: the mock mirrors the
        # response shape of the real provider) — an unrecognised prompt would
        # fall through to the generic {"mock": ...} fallback, which the caller
        # correctly treats as malformed and resolves to `unconfirmed`. That is
        # *safe* but WRONG as mock-stack behaviour: every uncertain-band token
        # would silently land unconfirmed on every mock run, so the mock IQ/OQ/
        # PQ suites would never exercise the confirmed-via-adjudication path at
        # all (2026-07-27 review finding). Deterministic, not random: a real
        # citation is only returned when it can be lifted verbatim from the
        # turn text the caller supplied, so the mock's own quote always passes
        # the caller's citation check honestly, exactly as a real provider's
        # correct answer would.
        if "verifying one narrow claim" in system_lower:
            return _mock_stance_adjudication(prompt)

        # ADR-068 — the bounded equivalence judgement (cross-language +
        # restatement seams, services/oracle/audit.py). Recognised on the
        # system prompt's distinctive first line
        # (applire.prompts.oracle_judgement.ORACLE_JUDGEMENT_SYSTEM_PROMPT) —
        # an unrecognised prompt would fall to the generic {"mock": ...}
        # fallback, which fails the caller's own "items" shape check and
        # every candidate degrades to judgement_unavailable on every mock
        # run (the #264 lesson).
        if "truthfulness oracle's equivalence judge" in system_lower:
            return _mock_oracle_judgement(prompt)

        # ADR-101 amended 2026-11-27 (#856) — the figure placement judgement
        # (services/figure_placement.py). Same #264 lesson: unrecognised, every
        # mock-stack audit with a traced figure would be incomplete.
        if "which piece of work is the figure presented" in system_lower:
            return _mock_figure_placement(prompt)

        # ADR-103 (SG-13) — the statement check (services/oracle/statement_check.py).
        # Same #264 lesson: unrecognised, every mock-stack delivered audit would be
        # incomplete.
        if "checks every statement in those documents against the profile" in system_lower:
            # ADR-103: the mock reader agrees with the comparisons. A statement whose
            # facts carry a flag (a figure on other work, a name, level, certificate or
            # employer the profile does not show) is "not backed"; every other one is
            # "backed". Deterministic, so tests written against a comparison's hold
            # keep that hold, and a statement no comparison flagged is released.
            facts = prompt.split("What the word-by-word comparisons found", 1)[-1] if (
                "What the word-by-word comparisons found" in prompt) else ""
            facts = facts.split("\nQuestion:", 1)[0]
            flagged = any(m in facts for m in (
                "Figure placement:", "Name comparison:", "Certificate comparison:", "Employer comparison:",
                "Word comparison: no profile line matching", "Stance comparison:", "Figure trace: the figure(s)",
                "Posting-term list:", "Skills check:", "the level in the statement is not written",
                "the statement's level or scope is not written",
            ))
            if flagged:
                return {"analysis": "Mock reader: a comparison flagged it.", "verdict": "not_backed", "profile_entry": ""}
            return {"analysis": "Mock reader: backed.", "verdict": "backed", "profile_entry": ""}

        # SG-20 / MD-SG12 — the employer-part call on a held letter statement
        # (services/oracle/statement_check._employer_part). The mock reads every hold as
        # the candidate's, so a mock-stack hold keeps holding (the comparisons decide).
        if "whose part of the sentence the reason finds unsupported" in system_lower:
            return {"part": "candidate"}

        # ADR-048 amended 2026-12-25 — the new-evidence call (services/ledger_new_evidence).
        # The mock reads nothing into the new entries: every open requirement stays open,
        # and the entries count as read, so a mock-stack run makes the call once.
        if "say what the new entries show about it" in system_lower:
            block = prompt[prompt.find("OPEN REQUIREMENTS"):]
            names = re.findall(r'^ "(.*)",?$', block, flags=re.M)
            return {"verdicts": [{"requirement": json.loads(f'"{n}"'), "kind": "none"} for n in names]}

        # ADR-112 — the certificate call (services/certificate_choice). The mock judges
        # every certificate as fitting, so a mock-stack CV leaves none out.
        if "decide for each one whether it belongs in the cv for this job" in system_lower:
            return {"certificates": [
                {"id": h, "posting": "", "verdict": "fits", "language": "both"}
                for h in re.findall(r'^  "id": "(C\d+)"', prompt, flags=re.M)
            ]}

        # MD-SG20 — the reason-language call on a held statement (statement_check.
        # _reason_in_language). The mock gives no rewrite, so a mock-stack card keeps the
        # mock reader's reason exactly as written.
        if "write the same reason in the language named in the request" in system_lower:
            return {}

        # ADR-068 (amended 2026-08-08) — the pre-grading sentence-triage seam
        # (services/oracle/audit.py's ``_run_sentence_triage``). Same #264
        # lesson: unrecognised here, every mock-stack letter audit would run
        # with the seam permanently "unavailable" and the gate would never be
        # exercised by IQ/OQ/PQ at all.
        if "truthfulness oracle's sentence triage classifier" in system_lower:
            return _mock_oracle_triage(prompt)

        # #404 retrofit — the Oracle's narrow entailment call
        # (services/oracle/audit.py's ``_entailment``) had NO ``system=`` at
        # all until this fix, so it was invisible to this fingerprint
        # strategy and always fell to the generic fallback. Canned response
        # is the SAME safe/neutral shape that fallback already produced
        # (``unverifiable`` — never overrules a deterministic red flag
        # either way, ADR-052 §2), now via a real recognised branch instead
        # of an accident of the generic {"mock": ...} shape being invalid.
        if "strict verification function" in system_lower:
            return {"verdict": "unverifiable"}

        if "hr analyst" in system_lower:
            return dict(_JOB_ANALYSIS_RESPONSE)

        if "cv analyst" in system_lower:
            return dict(_PROFILE_PARSE_RESPONSE)

        if "expert career analyst" in system_lower:
            # #166: return the DICT envelope every real provider produces under
            # forced JSON-object mode. The mock previously returned a bare list —
            # a shape NO real provider can emit — so CI stayed green while every
            # production clustering call collapsed to [] (false "strong match").
            return {"clusters": list(_CLUSTERING_RESPONSE)}

        # Infra collector #658 — the ONE system prompt that matched no
        # fingerprint, so `services/skill_enrichment.py:410`'s direct
        # `aparse_json` degraded to the generic {"mock": ...} fallback and the
        # whole skill-estimation seam had zero IQ/OQ/PQ coverage. Distinct from
        # "expert career analyst" (gap clustering) above: this prompt opens with
        # "You are a career analyst. Given a candidate's complete experience
        # history …", so neither fingerprint can match the other's prompt.
        if "career analyst. given a candidate's complete experience history" in system_lower:
            return _mock_skill_estimation(prompt)

        if "three-category gap analysis" in system_lower:
            return dict(_GAP_ANALYSIS_RESPONSE)

        # ADR-047 / US195 — segmented CV extraction (outline → per-role detail → core).
        # Each slice mirrors _PROFILE_PARSE_RESPONSE so the assembled profile matches the
        # monolithic mock. Unrecognised → {"mock":...} fallback corrupts a capped-mock
        # extraction run.
        if "cv experience outliner" in system_lower:
            return {"work_experience": [
                {k: w.get(k) for k in ("company", "role", "start_date", "end_date", "is_current")}
                for w in (_PROFILE_PARSE_RESPONSE.get("work_experience") or [])
            ]}
        if "cv experience detail extractor" in system_lower:
            return {"responsibilities": [], "achievements": [], "technologies": []}
        if "cv core profile extractor" in system_lower:
            core = {k: v for k, v in _PROFILE_PARSE_RESPONSE.items() if k != "work_experience"}
            return copy.deepcopy(core)

        # ADR-047 / US189 — segmented CV tailoring (outline-then-expand). Each section
        # writer returns its own small schema-valid slice; the orchestrator assembles them.
        if "cv outline planner" in system_lower:
            return {
                "role_order": [],
                "summary_angle": "backend delivery focus for the DACH market",
                "skills_focus": ["Python", "FastAPI", "PostgreSQL"],
                "per_role_themes": {},
            }
        if "cv work experience writer" in system_lower:
            return {
                "bullets": [
                    "Designed and implemented microservices with FastAPI and PostgreSQL.",
                    "Introduced CI/CD pipelines via GitHub Actions.",
                ],
                "projects": [],
            }
        if "cv summary writer" in system_lower:
            return {"summary": _CV_TAILORING_SUMMARY}
        if "cv skills writer" in system_lower:
            return {"skills": list(_CV_TAILORING_SKILLS)}
        # E049/ADR-067: no "cv education writer" branch — the education/languages
        # section call is retired (transcription is copied from the vault at assembly).
        if "cv projects writer" in system_lower:
            return {"projects": []}

        # E049/ADR-067: the single-call writer returns PROSE keyed to the prompt's
        # own vault work-entry ids (assembly fails closed on an unknown id, so a
        # canned id list would break every mock generation).
        if "dach career consultant" in system_lower:
            return _mock_cv_tailoring(prompt)

        if "expert career coach" in system_lower:
            return dict(_QUESTION_RESPONSE)

        if "dach career coach" in system_lower:
            return dict(_COVER_LETTER_RESPONSE)

        # US170 — cover-letter grounding reviewer + corrector (review_cover_letter).
        # Must be recognised: an unrecognised reviewer falls through to the fallback
        # ({"mock": ...}, approved=None), which fails review_and_refine and ships a
        # corrupt letter under the mock provider.
        #
        # The v1 fingerprint was "cover-letter quality auditor" — the prompt's opening
        # line. v2 (2026-07-28) rewrote that line, and the whole mock stack silently
        # stopped recognising the chain. Fingerprint on the SUBJECT TEST instead: it is
        # the structural core of the rebuild (SF-WRITE.7) rather than an opening
        # flourish, so a future reword is far less likely to move it. Both are matched,
        # so a prompt rollback still works.
        if "the subject test" in system_lower or "cover-letter quality auditor" in system_lower:
            return {"approved": True, "issues": [], "feedback": ""}

        # US171 — CV grounding reviewers (review_cv_extraction + review_profile_extraction
        # both open "CV data quality auditor"; review_cv_tailoring opens "CV quality auditor").
        # Unrecognised → fallback approved=None → review_and_refine retries to exhaustion on
        # every mock CV upload / generation (the PQ-timeout class). The mock approves them.
        if "cv data quality auditor" in system_lower or "cv quality auditor" in system_lower:
            return {"approved": True, "issues": [], "feedback": ""}

        # #264 — JD-analysis grounding reviewer (review_job_analysis). Same trap as the
        # two above: unrecognised → fallback approved=None → review_and_refine exhausts
        # its retries and analyze_jd ships the fallback dict, which fails JobAnalysis
        # validation and surfaces as HTTP 422 on /api/jobs/analyze (caught by the CI
        # Integration & E2E job, not by unit tests that patch LLM_REVIEW_MAX_RETRIES=0).
        if "job-description data quality auditor" in system_lower:
            return {"approved": True, "issues": [], "feedback": ""}

        if "cover-letter corrector" in system_lower:
            return dict(_COVER_LETTER_RESPONSE)

        if "cv profile corrector" in system_lower:
            return dict(_PROFILE_PARSE_RESPONSE)

        if "profile data corrector" in system_lower:
            return dict(_PROFILE_PARSE_RESPONSE)

        if "tailored cv corrector" in system_lower:
            return _mock_cv_tailoring(prompt)

        # US179 — role-conditional field expectation analysis.
        # Inspects the user *prompt* for management keywords so mock-stack PQ
        # reflects realistic role differentiation rather than blanket all-three.
        if "experience field analyst" in system_lower:
            p = prompt.lower()
            mgmt = bool(re.search(
                r"\b(lead|head|manager|director|leiter|geschäftsführer|vp|chief|prokurist)\b",
                p,
            ))
            return {
                "expected": (
                    ["team_size", "budget_managed", "industry_context"] if mgmt else []
                )
            }

        # ADR-060 outcome critic — one engine, two mounts (E049 49.6). The mock
        # mirrors the real response shape AND the citation discipline: any
        # quote it returns is lifted VERBATIM from the prompt's own document
        # block, so the service's citation verification always passes (the
        # stance-adjudication precedent: an unrecognised prompt would fall to
        # the generic {"mock": ...} fallback, which the caller treats as
        # malformed → judgement_error on EVERY mock run, so the mock IQ/OQ/PQ
        # suites would never exercise the advisory path at all — exactly what
        # happened to Pass B between 2026-07-30 and 2026-07-31, when this
        # fingerprint did not exist).
        if "outcome critic" in system_lower:
            letter_unit = re.search(r"=== COVER LETTER[^\n]*===\n\[1\] (.+)", prompt)
            if letter_unit:
                return {
                    "findings": [
                        {
                            "kind": "letter_only",
                            "concept": "Mock coherence probe",
                            "cv_quote": None,
                            "cv_detail_quote": None,
                            "letter_quote": letter_unit.group(1).strip(),
                            "worth_surfacing": True,
                        }
                    ]
                }
            # Pass A (no letter block): a clean ran-and-found-nothing report.
            return {"findings": []}

        # Fallback: return a minimal valid dict for any unrecognised prompt
        return {"mock": True, "raw_prompt_length": len(prompt)}
