# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Ask about every recorded "no" the same profile contradicts (GB-22, family 9).

Founder ruling GB-22 (2026-11-30): a "no" to something the profile holds is
asked once, with the profile's own words and two buttons. A vault can already
hold a recorded denial of X and, at the same time, X as a claimable skill or a
technology of a position or project. Such a "no" gets the question at upgrade
(the 0086 precedent: a user who only writes letters sees it too); the committer
parks the same item on every later write
(``reconcile.denial_check.park_contradicted``). Both use the same key
(``denial_check|<normalised concept>|contradicted``), so it is never parked twice.

A migration never imports application code (the 0083 precedent). The app's
matcher (``stance.declared_denial_matches``: fold variants, head-noun frames,
alias groups) is large and keeps changing, so this file carries a NARROWER one:
a held item counts when its normalised text equals the denied concept or one of
its alias forms. A miss asks nothing here and is parked by the next write; a hit
here is always a hit of the app's matcher
(``tests/unit/test_gb22_denial_check.py`` pins the subset and the copy).

* Only live vaults (``deleted_at IS NULL``) are touched. Nothing is withdrawn or
  removed: the only write is the parked question in
  ``metadata.pending_confirmations``.
* Idempotent: a concept with an open or answered question is skipped, and so is
  one whose G-5 question ("Stimmt deine frühere Angabe noch?") is open.
* No timestamp column moves.

**Downgrade** removes the OPEN items of this family (older code cannot act on
them). Answers already given stay: they are the person's acts.

**Also (RULING SG-9, same run):** the column ``cv_import_jobs.retried``
(boolean, NOT NULL, default false): an import whose merge timed out, was tried
once more automatically and failed again says so on its poll. Downgrade drops it.

Chain: 0094 (document audit state) -> 0095.
"""

import json
import logging
import re
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0095"
down_revision: Union[str, None] = "0094"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

log = logging.getLogger("alembic.runtime.migration")

_KIND = "denial_check"
_KEYS = ("confirm_no", "worked_with")
_UNCLAIMABLE = ("unconfirmed", "denied")
#: Copy of ``stance._ALIAS_GROUPS`` (2026-11-30).
_ALIAS_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"postgresql", "postgres"}),
    frozenset({"kubernetes", "k8s"}),
    frozenset({"javascript", "js"}),
    frozenset({"typescript", "ts"}),
    frozenset({"mongodb", "mongo"}),
    frozenset({"node.js", "nodejs", "node"}),
    frozenset({"amazon web services", "aws"}),
    frozenset({"google cloud platform", "gcp"}),
    frozenset({"natural language processing", "nlp"}),
    frozenset({"scikit learn", "sklearn"}),
)


def _norm(s: str) -> str:
    s = str(s or "").replace("­", "")
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"[-‐-―−]", " ", s)
    return re.sub(r"\s+", " ", s).lower().strip()


def _forms(concept: str) -> frozenset[str]:
    n = _norm(concept)
    for group in _ALIAS_GROUPS:
        if n in group:
            return group
    return frozenset({n}) if n else frozenset()


def _label(section: str, entry: dict) -> str:
    if section == "work_experience":
        parts = [str(entry.get(k) or "").strip() for k in ("role", "company")]
        return ", ".join(p for p in parts if p)
    return str(entry.get("name") or "").strip()


def held_places(profile_json: dict, concept: str) -> list[dict]:
    forms = _forms(concept)
    out: list[dict] = []
    if not forms:
        return out
    for section in ("work_experience", "projects"):
        for entry in profile_json.get(section) or []:
            if not isinstance(entry, dict):
                continue
            for value in entry.get("technologies") or []:
                if isinstance(value, str) and _norm(value) in forms:
                    out.append({"section": section, "entry_id": str(entry.get("id") or ""),
                                "label": _label(section, entry), "value": value})
    for skill in profile_json.get("skills") or []:
        if isinstance(skill, dict):
            if skill.get("status") in _UNCLAIMABLE:
                continue
            name = skill.get("name")
            sid = str(skill.get("id") or "")
        else:
            name, sid = skill, ""
        if isinstance(name, str) and _norm(name) in forms:
            out.append({"section": "skills", "entry_id": sid, "label": name, "value": name})
    return out


def _quote(profile_json: dict, places: list[dict]) -> tuple[str, str]:
    for place in places:
        if place["section"] == "skills":
            continue
        entry = next((e for e in profile_json.get(place["section"]) or []
                      if isinstance(e, dict) and str(e.get("id") or "") == place["entry_id"]), None)
        if entry is None:
            continue
        techs = ", ".join(t for t in entry.get("technologies") or [] if isinstance(t, str))
        label = place["label"]
        return (f"{label}: {techs}" if label else techs), f"{place['section']}:{place['entry_id']}"
    for place in places:
        if place["section"] == "skills":
            return place["value"], f"skills:{place['entry_id']}"
    return "", ""


def answer_key(concept: str) -> str:
    return f"{_KIND}|{_norm(concept)}|contradicted"


def denial_check_confirmation(profile_json: dict, concept: str, places: list[dict]) -> dict:
    """The persisted (``model_dump(mode="json")``) shape of the app's
    ``PendingConfirmation`` (copy of ``confirmations.denial_check_confirmation``)."""
    quote, quote_at = _quote(profile_json, places)
    x = concept.strip()
    q = quote or x
    question_de = f"Bist Du sicher? Dein Profil nennt {x}: „{q}“. Hast Du mit {x} gearbeitet?"
    question_en = f"Are you sure? Your profile names {x}: “{q}”. Have you worked with {x}?"
    options = [
        {"de": f"Stimmt, nie mit {x} gearbeitet", "en": f"Right, I never worked with {x}"},
        {"de": f"Doch, ich habe mit {x} gearbeitet", "en": f"No, I did work with {x}"},
    ]
    return {
        "confirmation_id": str(uuid.uuid4()),
        "question": question_en,
        "options": [o["en"] for o in options],
        "context": {
            "kind": _KIND,
            "state": "contradicted",
            "concept": x,
            "quote": quote,
            "quote_at": quote_at,
            "held_at": [dict(p) for p in places],
            "statement": "",
            "question_asked": "",
            "source": "profile",
            "door": "profile",
            "session_id": None,
            "asked_at": datetime.now(timezone.utc).date().isoformat(),
            "answer_key": answer_key(x),
        },
        "source": "profile",
        "resolved": False,
        "chosen_option": None,
        "question_i18n": {"de": question_de, "en": question_en},
        "options_i18n": options,
        "option_keys": list(_KEYS),
    }


def park(profile_json: Any) -> int:
    """Park the questions into ``profile_json`` in place; return how many."""
    if not isinstance(profile_json, dict):
        return 0
    metadata = profile_json.get("metadata")
    if not isinstance(metadata, dict):
        return 0
    pending = metadata.get("pending_confirmations")
    if not isinstance(pending, list):
        pending = []
    answered = metadata.get("denial_check_answered")
    asked = set(answered if isinstance(answered, list) else [])
    scope_open: set[str] = set()
    for c in pending:
        ctx = c.get("context") if isinstance(c, dict) else None
        if not isinstance(ctx, dict) or c.get("resolved"):
            continue
        if ctx.get("kind") == _KIND:
            asked.add(str(ctx.get("answer_key") or ""))
        elif ctx.get("kind") == "denial_scope":
            scope_open.add(_norm(ctx.get("denial_concept") or ""))
    added = 0
    for d in metadata.get("denied_concepts") or []:
        concept = d.get("concept") if isinstance(d, dict) else None
        if not isinstance(concept, str) or not concept.strip():
            continue
        key = answer_key(concept)
        if key in asked or _norm(concept) in scope_open:
            continue
        places = held_places(profile_json, concept)
        if not places:
            continue
        asked.add(key)
        pending.append(denial_check_confirmation(profile_json, concept, places))
        added += 1
    if added:
        metadata["pending_confirmations"] = pending
    return added


def unpark(profile_json: Any) -> int:
    """Remove the OPEN items of this family in place; return how many."""
    metadata = profile_json.get("metadata") if isinstance(profile_json, dict) else None
    pending = metadata.get("pending_confirmations") if isinstance(metadata, dict) else None
    if not isinstance(pending, list):
        return 0
    keep = [
        c for c in pending
        if not (isinstance(c, dict) and not c.get("resolved")
                and isinstance(c.get("context"), dict) and c["context"].get("kind") == _KIND)
    ]
    removed = len(pending) - len(keep)
    if removed:
        metadata["pending_confirmations"] = keep
    return removed


_profiles = sa.table(
    "master_profiles",
    sa.column("id"),
    sa.column("profile_json", sa.JSON().with_variant(JSONB(), "postgresql")),
    sa.column("deleted_at"),
)


def _rewrite(fn) -> int:
    bind = op.get_bind()
    rows = bind.execute(
        sa.select(_profiles.c.id, _profiles.c.profile_json).where(_profiles.c.deleted_at.is_(None))
    ).fetchall()
    total = 0
    for row_id, raw in rows:
        data = json.loads(raw) if isinstance(raw, str) else raw
        n = fn(data)
        if n:
            bind.execute(_profiles.update().where(_profiles.c.id == row_id).values(profile_json=data))
            total += n
    return total


def upgrade() -> None:
    op.add_column(
        "cv_import_jobs",
        sa.Column("retried", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    n = _rewrite(park)
    log.info("0095: parked %d contradicted-denial question(s)", n)


def downgrade() -> None:
    n = _rewrite(unpark)
    log.info("0095 downgrade: removed %d open contradicted-denial question(s)", n)
    with op.batch_alter_table("cv_import_jobs") as batch:
        batch.drop_column("retried")
