# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Certificates chosen for the posting (ADR-112, #894).

One small model call per CV judges each certificate of the profile (``prompts/
certificate_choice.py``); code decides from the verdicts which ones the CV prints, and
prints them from the profile. Three rules carry the rest:

* **Left out only on an explicit ``other``.** No reply, no row, no readable verdict: kept.
* **A view, not a deletion.** The generation profile keeps every certificate; the
  :data:`MARKER` on it lists the ones to print and is in no prompt
  (``prompt_view.PROMPT_EXCLUDED_TOP_LEVEL_KEYS``). So nothing that rests on a left-out
  certificate loses its proof.
* **The person's word is a fact pin** (ADR-077) on the application, which the next
  version reads.

Panel, add, take back and the wording for this language: ``services/certificate_panel.py``.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable, Iterable, Sequence

from applire.content_log import content_logger

logger = logging.getLogger(__name__)
clog = content_logger(__name__)

STAGE = "certificate_choice"
TIMEOUT_S = 60.0
#: Up to this many certificates nothing is left out; and a selection never goes below it.
KEEP_AT_LEAST = 3
#: On the generation profile only: ``{"print": [ids] | None, "names": {id: stored name}}``.
MARKER = "certificates_for_document"
#: The posting as the call reads it. Requirements often stand at the end of a posting,
#: so this is far above the writers' excerpt.
POSTING_BUDGET = 24000

REASONS = ("asked", "fits", "newest")


@dataclass
class Choice:
    """The judgement and what code made of it; stored on ``generated_cvs.certificate_choice``."""

    #: Whether the call answered. False: every certificate is in because nothing was judged.
    judged: bool = False
    #: certificate id -> {"verdict", "posting" (words that stand in the posting), "language"}
    rows: dict[str, dict[str, str]] = field(default_factory=dict)
    #: ids that prove a requirement of the comparison
    backing: list[str] = field(default_factory=list)
    pinned: list[str] = field(default_factory=list)
    #: ids the CV prints; None = all of them, nothing was left out
    kept: list[str] | None = None

    def as_json(self) -> dict[str, Any]:
        return {"judged": self.judged, "rows": self.rows, "backing": self.backing, "kept": self.kept, "added": {}}

    def rank(self, certificate_id: str | None) -> int | None:
        """How firmly the CV holds an entry: None = never cut for length, 1 = fits,
        0 = only filled up. Unjudged entries count as fitting."""
        if not certificate_id:
            return 1
        if certificate_id in self.pinned or certificate_id in self.backing:
            return None
        verdict = self.rows.get(certificate_id, {}).get("verdict")
        return None if verdict == "asked" else 0 if verdict == "other" else 1


def stands_in_education(cert: dict[str, Any], education: Iterable[Any]) -> bool:
    """The CV prints this qualification as a degree already (786:240)."""
    from applire.services.cv import _certification_is_an_education_entry

    rows = [SimpleNamespace(**e) if isinstance(e, dict) else e for e in education or []]
    return _certification_is_an_education_entry(cert, rows)


def listable(profile_json: dict[str, Any] | None, education: Iterable[Any] = ()) -> list[dict[str, Any]]:
    """The certificates a CV may print: claimable, addressable, not printed as a degree."""
    from applire.services.profile.reconcile.stance import entry_is_claimable

    pj = profile_json or {}
    degrees = [*(pj.get("education") or []), *(education or [])]
    return [
        c for c in pj.get("certifications") or []
        if isinstance(c, dict) and c.get("id") and str(c.get("name") or "").strip()
        and entry_is_claimable(c) and not stands_in_education(c, degrees)
    ]


def _names(cert: dict[str, Any]) -> list[str]:
    from applire.services.profile.names import recorded

    out = [str(cert.get("name") or "").strip()]
    return out + [v for v in recorded(cert, "name").values() if v not in out]


def backing_ids(ledger: Sequence[dict[str, Any]] | None, profile_json: dict[str, Any] | None) -> list[str]:
    """The certificates a claimable requirement of the comparison rests on: the row's own
    verified evidence cites the entry (``backing``). The requirement's words are never
    compared with a certificate's name here."""
    from applire.services.citation import normalize_citation
    from applire.services.profile.reconcile.stance import exclude_unconfirmed

    certs = (exclude_unconfirmed(profile_json) or {}).get("certifications") or []

    def _text(c: Any) -> str:
        if not isinstance(c, dict):
            return ""
        return "\n".join(normalize_citation(t) for t in (
            f"{c.get('name') or ''} {c.get('issuing_organization') or ''}", *_names(c)))

    out: list[str] = []
    for row in ledger or []:
        backing = row.get("backing") if isinstance(row, dict) and row.get("claimable") else None
        path = str((backing or {}).get("unit_path") or "")
        quote = normalize_citation(str((backing or {}).get("quote") or ""))
        if not path.startswith("certifications[") or not quote:
            continue
        idx = path[len("certifications["):].split("]", 1)[0]
        at = int(idx) if idx.isdigit() else -1
        hits = [i for i, c in enumerate(certs) if quote in _text(c)]
        # The index is from the comparison; an entry added or removed since moves it.
        for i in [at] if at in hits else hits:
            cid = certs[i].get("id")
            if cid and str(cid) not in out:
                out.append(str(cid))
    return out


def _year_key(cert: dict[str, Any], index: int) -> tuple[int, int]:
    from applire.services.cv_page_ladder import _year_key as year

    return year(cert.get("date_obtained")), index


def what_is_kept(certs: Sequence[dict[str, Any]], choice: Choice) -> list[str] | None:
    """The ids the CV prints, in the profile's order; None when nothing is left out."""
    ids = [str(c["id"]) for c in certs]
    if not choice.judged or len(ids) <= KEEP_AT_LEAST:
        return None
    keep = {i for i in ids if choice.rank(i) != 0}
    rest = sorted(
        ((_year_key(c, n), str(c["id"])) for n, c in enumerate(certs) if str(c["id"]) not in keep),
        reverse=True,
    )
    keep |= {i for _k, i in rest[: max(0, KEEP_AT_LEAST - len(keep))]}
    return None if len(keep) == len(ids) else [i for i in ids if i in keep]


def posting_text(job: Any) -> str:
    """The posting, with the requirements read from it (a posting stored as a link or a
    short note may hold them nowhere else)."""
    from applire.services.jd_excerpt import build_jd_excerpt

    raw = getattr(job, "raw_text", None)
    parts = [build_jd_excerpt(raw if isinstance(raw, str) else "", POSTING_BUDGET)]
    for label, key in (("Required", "required_skills"), ("Nice to have", "nice_to_have_skills")):
        items = [x for x in getattr(job, key, None) or [] if isinstance(x, str) and x.strip()]
        if items:
            parts.append(f"{label}: " + "; ".join(items))
    return "\n\n".join(p for p in parts if p)


async def choose(
    profile_json: dict[str, Any] | None,
    job: Any,
    provider: Any,
    *,
    ledger: Sequence[dict[str, Any]] | None,
    pinned_ids: Iterable[str] = (),
    cv_id: Any = None,
) -> Choice:
    """The one call and the rule. Never raises: whatever fails, every certificate is in.

    ``profile_json`` is the FULL profile (every recorded wording), not the document view."""
    from applire.prompts import certificate_choice as cc
    from applire.providers.llm.debug_log import llm_log_stage
    from applire.providers.llm.usage import current_attribution, llm_usage_context
    from applire.services.citation import normalize_citation

    choice = Choice(pinned=[str(i) for i in pinned_ids])
    try:
        certs = listable(profile_json)
        if not certs:
            return choice
        choice.backing = backing_ids(ledger, profile_json)
        handles = {f"C{n}": c for n, c in enumerate(certs, 1)}
        listed = []
        for handle, c in handles.items():
            name, *others = _names(c)
            row = {"id": handle, "name": name}
            if others:
                row["also_named"] = others
            if c.get("issuing_organization"):
                row["issuer"] = c["issuing_organization"]
            if c.get("date_obtained"):
                row["date"] = str(c["date_obtained"])
            listed.append(row)
        posting = posting_text(job)
        att = current_attribution()
        with llm_usage_context(stage=STAGE, document_kind=att.document_kind, document_id=att.document_id,
                               application_id=att.application_id, user_id=att.user_id), llm_log_stage(STAGE):
            reply = await asyncio.wait_for(
                provider.aparse_json(
                    cc.build_certificate_choice_prompt(posting=posting, certificates=listed),
                    system=cc.CERTIFICATE_CHOICE_SYSTEM_PROMPT, temperature=0.0,
                    max_tokens=cc.max_tokens_for(len(certs)), disable_thinking=True,
                ),
                timeout=TIMEOUT_S,
            )
        read = cc.read_reply(reply)
        if not read or not any(h in handles for h in read):
            raise ValueError("no verdict list")
        folded = normalize_citation(posting)
        for handle, row in read.items():
            cert = handles.get(handle)
            if cert is None:
                continue
            words = normalize_citation(row["posting"]).strip(" .…")
            # "Asked for in the ad" is said to the person only with words that stand there.
            if row["verdict"] != "asked" or not words or words not in folded:
                row = {**row, "posting": ""}
            choice.rows[str(cert["id"])] = row
        choice.judged = True
        choice.kept = what_is_kept(certs, choice)
    except Exception as exc:  # noqa: BLE001 - a failed judgement leaves nothing out
        logger.warning("CERTIFICATE_CHOICE cv_id=%s failed (%s): every certificate stays in", cv_id, type(exc).__name__)
        clog.debug("CERTIFICATE_CHOICE cv_id=%s failed: %s", cv_id, exc)
        return Choice(pinned=choice.pinned, backing=choice.backing)
    logger.info(
        "CERTIFICATE_CHOICE cv_id=%s certificates=%d printed=%s asked=%d backing=%d pinned=%d", cv_id, len(certs),
        "all" if choice.kept is None else len(choice.kept),
        sum(r["verdict"] == "asked" for r in choice.rows.values()), len(choice.backing), len(choice.pinned),
    )
    return choice


def with_choice(view: dict[str, Any], profile_json: dict[str, Any] | None, choice: Choice) -> dict[str, Any]:
    """The generation profile with the marker ``_apply_certifications`` reads."""
    names = {
        str(c["id"]): str(c.get("name") or "") for c in (profile_json or {}).get("certifications") or []
        if isinstance(c, dict) and c.get("id")
    }
    return {**view, MARKER: {"print": choice.kept, "names": names}}


def printed_entries(profile_json: dict[str, Any], entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``entries`` (the certificates of a profile or of its document view) as this
    document prints them: the marker's selection, each with the name the profile stores
    when another recorded wording is printed. No marker: all, unchanged. An entry without
    an id cannot be left out."""
    marker = profile_json.get(MARKER)
    if not isinstance(marker, dict):
        return entries
    chosen, names = marker.get("print"), marker.get("names") or {}
    out = []
    for e in entries:
        cid = str(e.get("id") or "")
        if chosen is not None and cid and cid not in chosen:
            continue
        stored = names.get(cid)
        out.append({**e, "profile_name": stored} if stored and stored != e.get("name") else e)
    return out


def ladder_rank(choice: Choice) -> Callable[[dict[str, Any]], int | None]:
    """The page ladder's question about one printed certificate (see :meth:`Choice.rank`)."""
    return lambda cert: choice.rank(cert.get("id"))


def pinned_certificate_ids(pins: Iterable[Any]) -> list[str]:
    """The certificates the person pinned for the CV of this application."""
    return [
        str(p.entry_id) for p in pins
        if getattr(p, "entry_type", "") == "certification" and "cv" in getattr(p, "targets", ())
        and not getattr(p, "stale", False)
    ]
