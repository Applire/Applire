# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-104 cl. 5(b) — no private copy of a registry rule.

An AST lint over ``prompts/*.py`` and the rule-carrying services. A string constant or
an f-string's literal parts (docstrings excluded) that

- contains a registry sentence (``sentence``),
- shares a 5-gram of words with one (``5gram``), or
- contains one of the rule's ``key_terms`` (``key_term``)

is a hit, keyed ``module::scope::rule::kind`` (scope = the top-level name or function
the string stands in). Each key also has a COUNT (``counts.json`` beside the manifest):
the 5-gram positions, sentence copies or key-term occurrences it found, so a second copy
inside a scope the manifest already lists fails too (delivery tier, adversarial pass
2026-12-07: a 12-word copy inside ``cross_document.gap_ladder_rule`` passed the key-only
lint). The lint reads EVERY module under ``services/`` (the same pass: a rule sentence
planted in ``services/pin_reach.py`` passed, because the list of rule-carrying services
was a hand-kept subset). Step 0a runs in REPORT MODE against the manifest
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
COUNTS = _here.parent / "fixtures" / "rules_lint" / "counts.json"

#: The rule-carrying services (arc42 §5.3.41's K column and cl. 4's blocks). Their
#: unlisted hits read "legacy copy"; every OTHER module under ``services/`` is scanned
#: too (delivery tier, 2026-12-07) and its hits carry the reasons of ``_reason``.
SERVICES = (
    "cover_letter", "cover_letter_positioning", "letter_figure_guard", "keyword_ledger",
    "cv_gap_hints", "bullet_redundancy_signal", "letter_v2", "cv_v2", "limit_grounding",
    "cross_document", "reviewer", "cv", "delivery_actions", "attribution_round",
)

#: Services scanned since the delivery tier whose strings a v2 document call reads
#: (code-written blocks and prompt lines outside the registry's site table).
PROMPT_BLOCK_SERVICES = {
    "pin_reach", "vault_evidence", "story_reach", "skill_shape", "cv_budget", "review_anchor",
    "outcome_critic", "jd_grounding", "prompt_view",
}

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


def _files() -> list[Path]:
    services = sorted(p for p in (APP / "services").rglob("*.py")
                      if p.name != "__init__.py" and "__pycache__" not in p.parts)
    return sorted((APP / "prompts").glob("*.py")) + services + [APP / "rules" / "legacy.py"]


def current_hit_counts(overrides: dict[Path, str] | None = None) -> dict[str, int]:
    """Every hit with its count: sentence copies, 5-gram positions, key-term occurrences.
    ``overrides`` gives a module's text in place of its file (the in-test plants)."""
    sentences, grams, terms = _registry_index()
    counts: dict[str, int] = {}

    def add(key: str, n: int) -> None:
        counts[key] = counts.get(key, 0) + n

    for path in _files():
        rel = str(path.relative_to(APP))
        source = (overrides or {}).get(path)
        tree = ast.parse(source if source is not None else path.read_text(encoding="utf-8"))
        for scope, text in _strings(tree):
            words = _norm_words(text)
            if len(words) < 3:
                continue
            joined = " ".join(words)
            for rid in grams:
                n_sent = sum(joined.count(s) for s in sentences[rid] if s)
                if n_sent:
                    add(f"{rel}::{scope}::{rid}::sentence", n_sent)
                else:
                    n_gram = sum(1 for i in range(len(words) - 4) if tuple(words[i:i + 5]) in grams[rid])
                    if n_gram:
                        add(f"{rel}::{scope}::{rid}::5gram", n_gram)
                low = text.lower()
                n_term = sum(low.count(t) for t in terms[rid])
                if n_term:
                    add(f"{rel}::{scope}::{rid}::key_term", n_term)
    return counts


def current_hits() -> set[str]:
    return set(current_hit_counts())


def _reason(key: str) -> str:
    rel, scope, _rid, _kind = key.split("::")
    module = rel[len("services/"):-len(".py")] if rel.startswith("services/") else None
    if rel == "prompts/cv_segmented.py":
        return ("the v2 CV writer's segmented path (services/cv.py generate_cv_segmented: a small "
                "output cap, or the fallback after a truncated, timed-out or malformed single call): "
                "its rules are hand-written, NOT from the registry — open line (delivery tier "
                "2026-12-07), owed to the CV families with a measurement")
    if rel == "prompts/review_cv_language.py":
        return ("a cv_language site's own base text (wired in bundle C-B): the registry splices "
                "cv.language here; a sentence hit is the base the span replaces at assembly")
    if module is not None and module not in SERVICES:
        if module in PROMPT_BLOCK_SERVICES:
            return ("a code-written block a v2 call reads, outside the registry's site table; "
                    "scanned since the delivery tier (2026-12-07): copy owed to its family "
                    "(collector line)")
        return ("code, not a writer, reviewer or rewriter prompt (a pattern, a finding or card "
                "label, a class key) or a vault, interview, gap or oracle step outside the "
                "document chains (cl. 2); scanned since the delivery tier (2026-12-07)")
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
    counts = current_hit_counts()
    hits = set(counts)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    if os.environ.get("RULES_LINT_WRITE") == "1":
        MANIFEST.parent.mkdir(parents=True, exist_ok=True)
        MANIFEST.write_text(json.dumps({k: manifest.get(k) or _reason(k) for k in sorted(hits)},
                                       ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        COUNTS.write_text(json.dumps(dict(sorted(counts.items())), indent=1) + "\n", encoding="utf-8")
        return
    new = sorted(hits - set(manifest))
    assert not new, (
        f"{len(new)} new private cop(ies) of a registry rule — take the sentence from the "
        f"registry (applire.rules) instead: {new[:12]}")
    gone = sorted(set(manifest) - hits)
    assert not gone, f"manifest lines that no longer hit — remove them (the list only shrinks): {gone[:12]}"
    want = json.loads(COUNTS.read_text(encoding="utf-8"))
    grown = sorted(k for k in hits if counts[k] > want.get(k, 0))
    assert not grown, (
        f"{len(grown)} listed scope(s) hold MORE copies of a registry rule than recorded — a new "
        f"copy inside a known scope; take it from the registry (applire.rules): "
        f"{[(k, want.get(k), counts[k]) for k in grown[:12]]}")
    shrunk = sorted(k for k in hits if counts[k] < want.get(k, 0))
    assert not shrunk, (f"counts that fell — rewrite with RULES_LINT_WRITE=1 (the list only shrinks): "
                        f"{[(k, want[k], counts[k]) for k in shrunk[:12]]}")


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


def test_the_lint_reads_every_service_module():
    """Delivery tier 2026-12-07: a rule sentence in a service outside the hand-kept list."""
    path = APP / "services" / "pin_reach.py"
    rule = next(r for r in REGISTRY if r.id == "withheld.detail")
    text = next(iter(rule.author.by_location.values()))
    planted = path.read_text(encoding="utf-8") + f"\n_RULES_LINT_PROBE = {text!r}\n"
    hits = set(current_hit_counts({path: planted}))
    assert "services/pin_reach.py::_RULES_LINT_PROBE::withheld.detail::sentence" in hits


def test_the_lint_counts_a_second_copy_inside_a_listed_scope():
    """Delivery tier 2026-12-07: a 12-word copy of the gap ladder appended inside
    ``cross_document.gap_ladder_rule`` (scope, rule and kind already listed) raises its count."""
    path = APP / "services" / "cross_document.py"
    rule = next(r for r in REGISTRY if r.id == "gap.ladder")
    words = next(t for w in (rule.author, rule.reviewer, rule.rewriter) if w is not None
                 for t in w.by_location.values() if len(_norm_words(t)) >= 12)
    fragment = " ".join(words.split()[:12])
    original = path.read_text(encoding="utf-8")
    anchor = "def gap_ladder_rule("
    assert original.count(anchor) == 1
    before = current_hit_counts()
    line = "\n    from applire.rules import block_text\n"
    at = original.index(line, original.index(anchor)) + len(line)
    planted = original[:at] + f"    _probe = {fragment!r}  # noqa: F841\n" + original[at:]
    after = current_hit_counts({path: planted})
    grown = [k for k in after if k.startswith("services/cross_document.py::gap_ladder_rule::gap.ladder::")
             and after[k] > before.get(k, 0)]
    assert grown, "a second copy inside a listed scope went uncounted"
