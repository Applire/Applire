# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-104 cl. 9(d) — every registry wording is pinned, so no entry changes unseen.

The golden prompts pin what the chain driver reaches. The delivery tier's adversarial
pass (2026-12-07) appended " zz" to one registry wording at a time: eight ``block:``
wordings changed and every rules test stayed green (``availability_finding``,
``invented_limit_finding``, ``language_check#whole``, ``language_finding#whole``,
``name_finding``, ``redundancy_pair``, ``scope_instruction``, ``scope_own_frame``),
because no golden scenario renders them.

This pin holds the SHA-256 of every wording at every location and audience, each
market override, each entry's class, markets, documents and pipelines. A family
commit that changes an entry re-captures it with its measurement
(``RULES_WORDING_CAPTURE=1``), as the golden prompts are re-captured; the diff names
the entry and the location. It also checks that every golden fixture's ``texts`` map
holds exactly the texts its ``calls`` hash to.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

_here = Path(__file__).parent
_backend = _here.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

from applire.rules.model import AUDIENCES, KEEP  # noqa: E402
from applire.rules.registry import REGISTRY  # noqa: E402

GOLDEN_DIR = _here.parent / "fixtures" / "rules_golden"
PIN = GOLDEN_DIR / "registry_wordings.json"
CAPTURE = os.environ.get("RULES_WORDING_CAPTURE") == "1"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _wordings(prefix: str, holder, audiences, out: dict) -> None:
    for a in audiences:
        w = getattr(holder, a)
        if w is KEEP:
            continue
        if w is None:
            out[f"{prefix}::{a}"] = None
            continue
        for loc, text in sorted(w.by_location.items()):
            out[f"{prefix}::{a}::{loc}"] = _sha(text)


def registry_pin() -> dict:
    out: dict = {}
    for r in REGISTRY:
        out[f"{r.id}::meta"] = {
            "documents": sorted(r.documents), "pipelines": sorted(r.pipelines),
            "markets": r.markets if isinstance(r.markets, str) else sorted(r.markets),
            "blocks": r.blocks, "needs": list(r.needs), "owner": r.owner, "legacy": r.legacy,
        }
        _wordings(r.id, r, AUDIENCES, out)
        for market, ov in sorted(r.overrides.items()):
            out[f"{r.id}::override:{market}::blocks"] = ov.blocks
            _wordings(f"{r.id}::override:{market}", ov, AUDIENCES, out)
    return out


def test_every_registry_wording_is_pinned():
    got = registry_pin()
    if CAPTURE:
        PIN.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return
    want = json.loads(PIN.read_text(encoding="utf-8"))
    changed = sorted(k for k in set(got) | set(want) if got.get(k, "<absent>") != want.get(k, "<absent>"))
    assert not changed, (
        f"{len(changed)} registry wording(s) or field(s) changed: {changed[:12]} — a changed entry "
        "is re-measured on every call that reads it (ADR-104 cl. 7, cl. 9(d)); re-capture with "
        "RULES_WORDING_CAPTURE=1 in the family commit that carries the measurement")


@pytest.mark.parametrize("location", [
    "block:availability_finding", "block:invented_limit_finding", "block:language_check#whole",
    "block:language_finding#whole", "block:name_finding", "block:redundancy_pair",
    "block:scope_instruction", "block:scope_own_frame",
])
def test_the_pin_sees_a_wording_no_golden_scenario_renders(location):
    """The eight the adversarial pass found: the same " zz" plant now fails the pin."""
    if CAPTURE:
        pytest.skip("capture run")
    keys = [k for k in registry_pin() if k.endswith(f"::{location}")]
    assert keys, f"no registry wording at {location}"
    rule = next(r for r in REGISTRY if any(k.startswith(f"{r.id}::") for k in keys))
    audience = keys[0].split("::")[1]
    w = getattr(rule, audience)
    original = dict(w.by_location)
    object.__setattr__(w, "by_location", {**original, location: original[location] + " zz"})
    try:
        with pytest.raises(AssertionError, match=location.replace("#", ".")):
            test_every_registry_wording_is_pinned()
    finally:
        object.__setattr__(w, "by_location", original)
    test_every_registry_wording_is_pinned()


@pytest.mark.parametrize("path", sorted(GOLDEN_DIR.glob("*.json")), ids=lambda p: p.stem)
def test_every_golden_text_is_the_text_its_calls_hash_to(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if "calls" not in data:
        pytest.skip("not a golden prompt scenario")
    texts = data["texts"]
    for h, t in texts.items():
        assert _sha(t) == h, f"{path.stem}: a stored text does not hash to its key {h[:12]}"
    used = set()
    for i, c in enumerate(data["calls"]):
        for part in ("system", "prompt"):
            h = c[f"{part}_sha256"]
            assert h in texts, f"{path.stem} call {i}: no stored text for its {part}"
            assert len(texts[h]) == c[f"{part}_chars"], f"{path.stem} call {i}: {part} length"
            used.add(h)
    assert set(texts) == used, f"{path.stem}: {len(set(texts) - used)} stored text(s) no call uses"
