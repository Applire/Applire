# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-104 cl. 5(b) — no private copy of a registry rule.

An AST lint over ``prompts/*.py`` and the rule-carrying services. A string constant or
an f-string's literal parts (docstrings excluded) that

- contains a registry sentence (``sentence``),
- shares a 5-gram of words with one (``5gram``), or
- contains one of the rule's ``key_terms`` (``key_term``)

is a hit, keyed ``module::scope::rule::kind`` (scope = the top-level name or function
the string stands in). Step 0a runs in REPORT MODE against the manifest
``tests/fixtures/rules_lint/manifest.json``: today's copies, each with its reason (a v1
constant keeps its copy, cl. 2; the step-0a anchor table; a copy not yet from the
registry). The test fails on a hit the manifest does not list (a NEW copy) and on a
manifest line that no longer hits (the list may only shrink). Regenerate the manifest
only to REMOVE lines: ``RULES_LINT_WRITE=1`` rewrites it from the current hits and
keeps every reason already written.

The residual (cl. 5(b)): a copy reworded around every key term escapes this lint; the
family measurement of cl. 7 is what sees its effect.
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path

_here = Path(__file__).parent
_backend = _here.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.rules.model import FACT_PATTERN, ROUND_PATTERN  # noqa: E402
from applire.rules.registry import REGISTRY  # noqa: E402

APP = _backend / "applire"
MANIFEST = _here.parent / "fixtures" / "rules_lint" / "manifest.json"

#: The rule-carrying services (arc42 §5.3.41's K column and cl. 4's blocks).
SERVICES = (
    "cover_letter", "cover_letter_positioning", "letter_figure_guard", "keyword_ledger",
    "cv_gap_hints", "bullet_redundancy_signal", "letter_v2", "cv_v2", "limit_grounding",
    "cross_document", "reviewer", "cv", "delivery_actions", "attribution_round",
)

#: The v1 constants: ADR-104 cl. 2 — v1 keeps its copies until US368 deletes it.
V1_SCOPES = {
    "prompts/cover_letter.py": {"SYSTEM_PROMPT", "_V1_AVAILABILITY_RULE", "_V1_TITLES_RULE_TAIL",
                                "_V1_OVERSTATE_ANCHOR", "build_cover_letter_prompt"},
    "prompts/review_cover_letter.py": {"_CHECKS", "_SHAPE_NOTE_TERMINAL", "COVER_LETTER_REFINEMENT_PROMPT",
                                       "_V1_CLOSING_DEMAND", "_V1_EMPLOYER_FACT_CHECK",
                                       "_V1_CORRECTOR_ANCHOR", "build_terminal_review_prompt"},
    "prompts/cv_tailoring.py": {"SYSTEM_PROMPT"},
    "prompts/review_cv_tailoring.py": {"_CHECKS", "_V1_DENIAL_BOUNDARY"},
}

#: The prompt modules of the v2 letter and CV chains (the registry's sites).
DOCUMENT_PROMPTS = {
    "prompts/cover_letter.py", "prompts/review_cover_letter.py", "prompts/review_rewrite.py",
    "prompts/cv_tailoring.py", "prompts/review_cv_tailoring.py", "prompts/preamble.py",
}

_WORD = re.compile(r"[0-9A-Za-zÄÖÜäöüß%€-]+")


def _norm_words(text: str) -> list[str]:
    text = ROUND_PATTERN.sub(" ", FACT_PATTERN.sub(" ", text))
    return [w.lower() for w in _WORD.findall(text)]


def _grams(words: list[str], n: int = 5) -> set[tuple[str, ...]]:
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def _registry_index():
    sentences, grams, terms = {}, {}, {}
    for r in REGISTRY:
        texts = [t for a in ("author", "reviewer", "rewriter", "judge", "classifier")
                 for w in [r.wording(a)] if w is not None for t in w.by_location.values()]
        sentences[r.id] = [" ".join(_norm_words(t)) for t in texts]
        grams[r.id] = set().union(*(_grams(_norm_words(t)) for t in texts))
        terms[r.id] = [k.lower() for k in r.key_terms]
    return sentences, grams, terms


def _strings(tree: ast.Module):
    """``(scope, text)`` for every string constant and f-string, docstrings excluded."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
                docstrings.add(id(body[0].value))

    def scope_of(stmt) -> str:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return stmt.name
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            return names[0] if names else "<module>"
        return "<module>"

    for stmt in tree.body:
        scope = scope_of(stmt)
        for node in ast.walk(stmt):
            if isinstance(node, ast.JoinedStr):
                yield scope, " ".join(v.value for v in node.values
                                      if isinstance(v, ast.Constant) and isinstance(v.value, str))
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                yield scope, node.value


def current_hits() -> set[str]:
    sentences, grams, terms = _registry_index()
    files = sorted((APP / "prompts").glob("*.py")) + [APP / "services" / f"{m}.py" for m in SERVICES]
    files.append(APP / "rules" / "legacy.py")
    hits: set[str] = set()
    for path in files:
        rel = str(path.relative_to(APP))
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for scope, text in _strings(tree):
            words = _norm_words(text)
            if len(words) < 3:
                continue
            joined = " ".join(words)
            g = _grams(words)
            for rid in grams:
                if any(s and s in joined for s in sentences[rid]):
                    hits.add(f"{rel}::{scope}::{rid}::sentence")
                elif g & grams[rid]:
                    hits.add(f"{rel}::{scope}::{rid}::5gram")
                low = text.lower()
                if any(t in low for t in terms[rid]):
                    hits.add(f"{rel}::{scope}::{rid}::key_term")
    return hits


def _reason(key: str) -> str:
    rel, scope, _rid, _kind = key.split("::")
    if rel == "rules/legacy.py":
        return "step 0a anchor table: the first and last words of each spliced part (the lint's manifest module)"
    if scope in V1_SCOPES.get(rel, set()):
        return "v1 copy (ADR-104 cl. 2: v1 keeps its copies until US368)"
    if rel == "prompts/statement_check.py":
        return "the judge's pinned constant (cl. 8): the registry's judge wording is read FROM it, never written into it"
    if rel.startswith("prompts/") and rel not in DOCUMENT_PROMPTS:
        return ("outside the document chains (vault, interview, gap, oracle, extraction prompts are not "
                "registry sites, cl. 2): a shared phrase or key term — triage in step 0b")
    return "legacy copy, not yet from the registry (step 0a): moves with its family in step 0b"


def test_no_registry_rule_has_a_private_copy_outside_the_manifest():
    hits = current_hits()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    if os.environ.get("RULES_LINT_WRITE") == "1":
        MANIFEST.parent.mkdir(parents=True, exist_ok=True)
        MANIFEST.write_text(json.dumps({k: manifest.get(k) or _reason(k) for k in sorted(hits)},
                                       ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return
    new = sorted(hits - set(manifest))
    assert not new, (
        f"{len(new)} new private cop(ies) of a registry rule — take the sentence from the "
        f"registry (applire.rules) instead: {new[:12]}")
    gone = sorted(set(manifest) - hits)
    assert not gone, f"manifest lines that no longer hit — remove them (the list only shrinks): {gone[:12]}"


def test_the_manifest_gives_every_line_a_reason():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert all(isinstance(v, str) and v.strip() for v in manifest.values())


def test_the_lint_catches_a_planted_copy(tmp_path, monkeypatch):
    """The lint fires on a copy it was not told about (mutation check, in-test)."""
    planted = APP / "prompts" / "_rules_lint_probe.py"
    rule = next(r for r in REGISTRY if r.id == "withheld.detail")
    text = next(iter(rule.author.by_location.values()))
    planted.write_text(f'PROBE = {text!r}\n', encoding="utf-8")
    try:
        hits = current_hits()
    finally:
        planted.unlink()
    assert "prompts/_rules_lint_probe.py::PROBE::withheld.detail::sentence" in hits
