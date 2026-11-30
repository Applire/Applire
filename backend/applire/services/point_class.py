# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""DH-1b — the class of each OPEN finding the final review left (truth | coverage | form).

Founder ruling DH-1 (2026-11-25, "reviewer tags, truth holds"): only truth points (and
the Oracle/ATS truth keys) hold the download; coverage and form points are advice on
the same card. The class comes from ONE separate call after the terminal review, never
from the reviewer itself: a class field inside the reviewer's schema made it stricter
(4 approved CVs: 1/20 → 11/20 blocking verdicts, replayed on the persisted input), so
the reviewer's prompt stays byte-identical and this call only labels what it found.

- Runs only when the review left blocking issues: a clean document costs no call.
- Fails closed: a failed or timed-out call, a wrong shape, a missing index or an
  unknown class leaves that finding untagged — and untagged is truth
  (``review_signals``).
- Stage ``terminal_point_class`` labels the LLM log record AND the ``llm_usage`` row
  (the generation's attribution is re-opened with this stage, document and application
  kept). The call runs on the review's own provider inside the same generation, so the
  allowance counts it with that job — no debit of its own.
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
from typing import Any

from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

STAGE = "terminal_point_class"
CLASSES = ("truth", "coverage", "form")
#: An answer is a handful of short JSON entries; a reasoning model still has room.
_MAX_TOKENS = 1024
_TIMEOUT_S = 90.0


def _open_findings(outcome) -> tuple[list[str], list[int]]:
    """The reviewer's own open findings: the blocking issues no deterministic check
    produced (``outcome.check_issues`` names those — the producer's data, never the
    issue's wording), and the ``finding`` notes (the shortened letter's round)."""
    from applire.services.terminal_review_outcome import TerminalNote

    checks = {t for t, _ in (getattr(outcome, "check_issues", ()) or ())}
    # GB-16: a finding whose anchor is not in the document holds nothing — not asked about
    unanchored = {t for t, _, found in (getattr(outcome, "anchor_facts", ()) or ()) if not found}
    # GB-26: a finding anchored as "a backed posting term is absent" is coverage by a fact
    coverage = set(getattr(outcome, "coverage_points", ()) or ())
    texts = [
        t for t in dict.fromkeys(outcome.blocking_issues)
        if isinstance(t, str) and t.strip() and t not in checks and t not in unanchored
        and t not in coverage
    ]
    note_idx = [
        i for i, n in enumerate(outcome.notes)
        if isinstance(n, TerminalNote) and n.kind == "finding" and (n.text or "").strip()
    ]
    return texts, note_idx


def parse_classes(response: Any, n: int) -> list[str]:
    """``{"classes": [{"index", "class"}]}`` → one class per finding, ``""`` where the
    answer has none (read as truth).

    MD-G32 (X-6): a class is accepted only as the exact word after strip/lower — a
    hedged answer ("form, but the claim is also untrue", "coverage/truth") is truth. An
    index answered twice with different classes is truth."""
    out = [""] * n
    entries = response.get("classes") if isinstance(response, dict) else None
    if not isinstance(entries, list):
        return out
    for e in entries:
        if not isinstance(e, dict):
            continue
        idx, raw = e.get("index"), e.get("class")
        if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < n:
            continue
        cls = raw.strip().lower() if isinstance(raw, str) else ""
        if cls not in CLASSES:
            cls = "truth"
        if out[idx] and out[idx] != cls:
            cls = "truth"
        out[idx] = cls
    return out


async def classify_open_points(outcome, *, document: dict | None, provider, profile: dict | None = None) -> Any:
    """``outcome`` with ``point_tags`` (and the ``finding`` notes' ``tag``) set for its
    open findings. Returns ``outcome`` unchanged when nothing is open; a failed call or a
    missing answer records ``truth`` for the finding (fails closed, also across folds).

    ``profile`` (the profile JSON the reviewer read): when given, the call also reads
    what the profile records, so a finding that asks to show a claim the profile does
    not record is classed truth however it is worded (``prompts/point_class``)."""
    if outcome is None or not outcome.blocking_issues or provider is None:
        return outcome
    texts, note_idx = _open_findings(outcome)
    items = texts + [outcome.notes[i].text for i in note_idx]
    if not items:
        return outcome
    from applire.services.terminal_review_outcome import _fold_point_tags

    if profile:
        # what the profile can back: an unconfirmed or denied entry is not a record
        from applire.services.profile.reconcile.stance import exclude_unconfirmed

        try:
            profile = exclude_unconfirmed(profile)
        except Exception:  # a malformed profile: the call runs without the record
            profile = None
    classes = await _classify(items, document, provider, profile)
    # MD-G36 (X-5b): every finding this call was asked about is RECORDED — a failed
    # call or a missing answer as ``truth`` — so a later fold with an earlier call's
    # advice class sees the disagreement and keeps the point (advice only when every
    # call that classed the text said the same advice class).
    tags = tuple((t, c or "truth") for t, c in zip(texts, classes))
    notes = list(outcome.notes)
    for j, i in enumerate(note_idx):
        notes[i] = dataclasses.replace(notes[i], tag=classes[len(texts) + j] or "truth")
    return dataclasses.replace(
        outcome, point_tags=_fold_point_tags(outcome.point_tags, tags), notes=tuple(notes),
    )


async def _classify(items: list[str], document: dict | None, provider, profile: dict | None = None) -> list[str]:
    from applire.prompts.point_class import build_point_class_prompt, point_class_system_prompt, render_profile_record
    from applire.providers.llm.debug_log import current_call_site, llm_log_stage, set_review_call_meta

    from applire.providers.llm.usage import current_attribution, llm_usage_context

    _, role, attempt = current_call_site()
    set_review_call_meta(None, None)
    # MD-G32 (X-10): the generation's usage attribution (stage "cv"/"cover_letter")
    # wins over the log stage, so the usage row is re-labelled here — same document,
    # same application, same person; only the stage names this call. Nothing debits by
    # stage (allowance counts the job), so the cost is visible without a debit of its own.
    att = current_attribution()
    try:
        with llm_usage_context(
            stage=STAGE, document_kind=att.document_kind, document_id=att.document_id,
            application_id=att.application_id, user_id=att.user_id,
        ), llm_log_stage(STAGE):
            response = await asyncio.wait_for(
                provider.aparse_json(
                    build_point_class_prompt(items, document, profile),
                    system=point_class_system_prompt(with_profile=bool(render_profile_record(profile))),
                    temperature=0.1,
                    max_tokens=_MAX_TOKENS,
                ),
                timeout=_TIMEOUT_S,
            )
    except Exception as exc:  # fails closed: every finding stays truth
        logger.warning("POINT_CLASS call failed (%s) — %d open finding(s) stay truth", type(exc).__name__, len(items))
        clog.debug("POINT_CLASS call failed", exc_info=True)
        return [""] * len(items)
    finally:
        set_review_call_meta(role, attempt)
    classes = parse_classes(response, len(items))
    logger.info(
        "POINT_CLASS %d open finding(s): %s",
        len(items), {c or "none": classes.count(c) for c in dict.fromkeys(classes)},
    )
    return classes
