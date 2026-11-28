# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""U-1r (Hazelnut build 5, ruling A1-U1r; ADR-046 amended 2026-10-28): a
bullet conflict must declare the two values it disputes.

Rule 13's test asks the model, before every bullet conflict, to "name the ONE
thing both bullets are about and the two different VALUES they give it". Replays
of the delivery run showed the model skipping that test in about one run in
three. It flagged rewordings of the same work, and two different duties of one
role, as conflicts. Prompt wording did not converge (see the version header
in ``prompts/reconcile.py``).

So the op now carries the declaration (``FlagConflict.values``). Code checks
only what the model itself declared; whether two bullets contradict stays the
model's judgement (ADR-062). A bullet conflict is NOT checkable, and is not
raised, when:

- ``values`` is missing or does not hold exactly two values;
- the two values are equal after normalisation;
- a value does not occur in its own bullet;
- #854 (rule 13 test (a), ADR-046 amended 2026-11-27): the two bullets are the
  same bullet (``same_bullet``), or the incoming bullet still states the old
  value, word for word up to an inflection ending, and carries no negation
  (``old_value_kept``): "Fachliche Anleitung von zwei Werkstudierenden" against
  "Fachliche Führung von drei Mitarbeitenden: zwei Werkstudierenden seit zwei
  Jahren sowie einer Junior-Controllerin" adds a detail and contradicts
  nothing. Rule 13 says so already; the Katrin replay parked it anyway (10/10,
  Luna, reasoning off), so the fact is checked here (category C).

Such a conflict is routed the way the engine routes any new bullet: an
``add_bullets`` of the incoming bullet against the same entry. On an import the
restatement check (``restatement.hold_back_restatements``, D-B3V6) then holds
back a bullet that restates a held one and receipts it as restated. A bullet
that states a new fact is written. Either way the existing bullet stays, so
nothing is lost and nothing is doubled.

A scalar conflict is untouched: its two sides ARE the values.

**#854 — the person's sentence is never a "Neu" bullet.** A bullet conflict
whose incoming bullet is a verbatim span of the person's answer (at least
:data:`SPOKEN_MIN_WORDS` words) is the answer as spoken, not a bullet ("Kleine
Korrektur: Es sind zwei Werkstudierende …"). GARH (founder ruling 2026-11-17): the finding goes back to an
author once (:func:`rewrite_spoken_conflicts`, ``prompts/profile_conflict_bullet``)
to write the bullet "Neu" would store; the rewrite is checked again (no longer a
span of the answer, the new value still in it) and parks as an ordinary
conflict. A rewrite that fails the check, or a failed call, is refused
(:func:`refuse_spoken_conflicts`): never parked, its text never written; the
held bullet stays, and the refusal is on the turn's record
(``EnrichmentRecord.refused_conflicts``).
Prompt first: the flag_conflict definition now says INCOMING is the bullet as
add_bullets would write it (raw sentence 4/10 -> 0/10 on the captured call,
Luna); this is the backstop the ruling asks for. It runs BEFORE the U-1r route,
so an unchecked conflict whose incoming is the answer as spoken is refused too,
never routed into ``add_bullets``. 13 of the 14 corpus bullet conflicts (1,744
captured interview calls) carried a verbatim span; the 14th, a written bullet,
still parks.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any

from applire.services.profile.reconcile.negation import NEGATORS
from applire.services.profile.reconcile.ops import AddBullets, FlagConflict
from applire.services.profile.reconcile.restatement import _same_word
from applire.content_log import content_logger
from applire.content_log import label

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

BULLET_FIELDS = frozenset({"responsibilities", "achievements"})
_SPACE = re.compile(r"\s+")


def _norm(text: Any) -> str:
    folded = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return _SPACE.sub(" ", folded).strip(" .,;:!?\"'()[]")


def unchecked_reason(op: FlagConflict) -> str | None:
    """Why a bullet conflict's own declaration does not hold, or ``None``."""
    values = op.values
    if not isinstance(values, list) or len(values) != 2:
        return "values_missing"
    old, new = (_norm(v) for v in values)
    if not old or not new:
        return "values_missing"
    if old == new:
        return "values_equal"
    if old not in _norm(op.existing) or new not in _norm(op.incoming):
        return "value_not_in_bullet"
    if _norm(op.existing) == _norm(op.incoming):
        return "same_bullet"
    if _keeps_value(values[0], op.incoming):
        return "old_value_kept"
    return None


_TOKEN = re.compile(r"\w+[+#]*")


def _words(text: Any) -> list[str]:
    return _TOKEN.findall(unicodedata.normalize("NFKC", str(text or "")).casefold())


def _keeps_value(old_value: Any, incoming: Any) -> bool:
    """The incoming bullet holds the old value's words (two or more) as one
    run, in order, and no negation anywhere ("nicht zwei, sondern drei
    Werkstudierende" is a conflict). A one-word value is too weak to carry it:
    "fertig" against "mit dem Ziel, … fertig zu sein" is the
    achievement-versus-target conflict and still parks (corpus, cv_paste). A word may differ by an inflection ending
    (``restatement._same_word``); a word with a digit is compared exactly."""
    old, new = _words(old_value), _words(incoming)
    if len(old) < 2 or len(new) < len(old) or any(w in NEGATORS for w in new):
        return False

    def same(a: str, b: str) -> bool:
        if any(c.isdigit() for c in a) or any(c.isdigit() for c in b):
            return a == b
        return _same_word(a, b)

    return any(
        all(same(o, new[start + i]) for i, o in enumerate(old))
        for start in range(len(new) - len(old) + 1)
    )


#: The fewest words of an answer span that make an incoming bullet "as spoken".
SPOKEN_MIN_WORDS = 4


def spoken_incoming(op: FlagConflict, answer: str | None) -> bool:
    """Is the bullet conflict's incoming bullet a verbatim span of ``answer``?
    A fact about two strings (ADR-062 cl. 1), no word list. Pure."""
    if not answer or not isinstance(op.incoming, str):
        return False
    incoming = _norm(op.incoming)
    if len(_words(incoming)) < SPOKEN_MIN_WORDS:
        return False
    return incoming in _SPACE.sub(" ", unicodedata.normalize("NFKC", answer).casefold())


def refuse_spoken_conflicts(
    ops: list, new_info: Any, source: str
) -> tuple[list, list[FlagConflict]]:
    """#854 — ``(ops, refused)``: every bullet conflict whose incoming bullet is
    the person's answer as spoken is taken out (never parked, never routed to
    ``add_bullets``). Off the statement doors it is the identity."""
    from applire.services.profile.reconcile.denial_grounding import statement_answer

    answer = statement_answer(new_info, source)
    if answer is None:
        return list(ops), []
    kept: list = []
    refused: list[FlagConflict] = []
    for op in ops:
        if (
            isinstance(op, FlagConflict)
            and op.field in BULLET_FIELDS
            and spoken_incoming(op, answer)
        ):
            refused.append(op)
            continue
        kept.append(op)
    if refused:
        logger.warning(
            "reconcile: %d bullet conflict(s) not parked — the incoming bullet is the "
            "person's answer as spoken (#854); the held bullet stays, the refusal is "
            "on the turn's record", len(refused),
        )
        clog.debug(
            "reconcile: bullet conflicts refused as spoken (#854): %r",
            [(o.target, o.field, o.incoming) for o in refused],
        )
    return kept, refused


def route_unchecked_conflicts(ops: list) -> list:
    """``ops`` with every bullet conflict whose declaration does not hold
    replaced by an ``add_bullets`` of its incoming bullet."""
    out: list = []
    for op in ops:
        if (
            isinstance(op, FlagConflict)
            and op.field in BULLET_FIELDS
            and isinstance(op.incoming, str)
            and op.incoming.strip()
        ):
            reason = unchecked_reason(op)
            if reason is not None:
                logger.warning(
                    "reconcile: bullet conflict on field %s not raised (%s); the incoming "
                    "bullet goes the add_bullets way (U-1r)", label(op.field), label(reason),
                )
                clog.debug(
                    "reconcile: bullet conflict on %s.%s not raised (%s); the incoming "
                    "bullet goes the add_bullets way (U-1r)", op.target, op.field, reason,
                )
                out.append(AddBullets(target=op.target, **{op.field: [op.incoming.strip()]}))
                continue
        out.append(op)
    return out


async def rewrite_spoken_conflicts(
    refused: list[FlagConflict], new_info: Any, source: str, provider: Any
) -> tuple[list[FlagConflict], list[FlagConflict]]:
    """#854 GARH author round — ``(rewritten, still_refused)``. One call per
    refused conflict (rare: 13 in 1,744 captured interview calls). A rewrite is
    kept only when it is no span of the answer and holds the declared new value
    (when one was declared); anything else stays refused. Never raises."""
    from applire.prompts.profile_conflict_bullet import (
        CONFLICT_BULLET_SYSTEM,
        build_conflict_bullet_prompt,
    )
    from applire.providers.llm.debug_log import llm_log_stage
    from applire.services.profile.reconcile.denial_grounding import statement_answer

    answer = statement_answer(new_info, source)
    rewritten: list[FlagConflict] = []
    still: list[FlagConflict] = []
    for op in refused:
        values = op.values if isinstance(op.values, list) and len(op.values) == 2 else None
        new_value = str(values[1]).strip() if values and str(values[1]).strip() else None
        try:
            with llm_log_stage("profile_conflict_bullet"):
                data = await provider.aparse_json(
                    build_conflict_bullet_prompt(str(op.existing), str(op.incoming), new_value),
                    system=CONFLICT_BULLET_SYSTEM,
                    temperature=0.1,
                    max_tokens=400,
                )
        except Exception as exc:  # noqa: BLE001 — a failed rewrite is a refusal, never a 500
            logger.warning("reconcile: spoken-conflict rewrite failed (%s); refused", type(exc).__name__)
            still.append(op)
            continue
        bullet = data.get("bullet") if isinstance(data, dict) else None
        candidate = (
            op.model_copy(update={"incoming": bullet.strip()})
            if isinstance(bullet, str) and bullet.strip()
            else None
        )
        if (
            candidate is None
            or spoken_incoming(candidate, answer)
            or _norm(candidate.incoming) == _norm(op.existing)
            or (new_value is not None and _norm(new_value) not in _norm(candidate.incoming))
        ):
            still.append(op)
            continue
        rewritten.append(candidate)
    if rewritten or still:
        logger.info(
            "reconcile: spoken bullet conflicts — %d rewritten and parked, %d refused (#854)",
            len(rewritten), len(still),
        )
    return rewritten, still
