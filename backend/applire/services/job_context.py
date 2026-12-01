# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ruling SG-20: the job context's one bound — used where the job analysis stores
it (``services/job.py``) and where the statement check renders it
(``prompts/statement_check.render_job_context``). No imports beyond the standard
library, so a prompt module can use it."""
from __future__ import annotations

import unicodedata

#: SG-20: the job context's bounds — count, characters per item.
JOB_CONTEXT_MAX_ITEMS = 8
JOB_CONTEXT_MAX_CHARS = 240


def bound_job_context(raw: object) -> list[str]:
    """SG-20's deterministic floor on the extracted job context (facts only,
    ADR-062 cl. 1 — whether an item is stated by the posting is the reviewer's
    judgement, check 1d). Strings only; whitespace collapsed; control and
    direction characters removed; an item longer than
    :data:`JOB_CONTEXT_MAX_CHARS` is dropped whole, never cut; case-folded
    duplicates dropped; at most :data:`JOB_CONTEXT_MAX_ITEMS`. Anything else
    yields ``[]``. The statement check re-applies it where it renders the block."""
    if not isinstance(raw, list):
        return []
    kept: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        # a control character (a line break, a tab) becomes a space; a format
        # character (zero-width, direction override) is removed
        text = "".join(" " if unicodedata.category(ch) == "Cc" else ch
                       for ch in item if unicodedata.category(ch) != "Cf")
        text = " ".join(text.split())
        if not text or len(text) > JOB_CONTEXT_MAX_CHARS or text.casefold() in seen:
            continue
        seen.add(text.casefold())
        kept.append(text)
        if len(kept) >= JOB_CONTEXT_MAX_ITEMS:
            break
    return kept
