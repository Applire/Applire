# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""T-4 (b), review of 1175d091 (#895) — an op's receipt is left out only when the import
already lists that very entry. "SAP" listed says nothing about "SAP CO"."""
from __future__ import annotations

import pytest

from applire.schemas.profile import ImportNotApplied
from applire.services.profile.reconcile.op_receipt import names_entry
from tests.support.r2_profile_doors import Provider, _import, _profile, _seed, db  # noqa: F401 — db is a fixture


def _item(section, label, reason):
    return ImportNotApplied(section=section, label=label, reason=reason)


def _listed(section, label):
    return _item(section, label, "no_op_carried_entry")


@pytest.mark.parametrize("item,listed,same", [
    (_item("skills", "SAP CO", "op_rejected"), _listed("skills", "SAP"), False),
    (_item("skills", "SAP", "op_rejected"), _listed("skills", "SAP CO"), False),
    (_item("skills", "sap co", "op_rejected"), _listed("skills", "SAP CO"), True),
    (_item("certifications", "SAP", "op_rejected"), _listed("skills", "SAP"), False),
    (_item("skills", "SAP", "op_rejected"), _listed("skills", ""), False),
    (_item("skills", "", "op_rejected"), _listed("skills", ""), False),
    (_item(None, "match_existing: SAP", "target_unresolved"), _listed("skills", "SAP"), True),
    (_item(None, "match_existing: SAP CO", "target_unresolved"), _listed("skills", "SAP"), False),
    (_item(None, "add_bullets: SAP", "target_unresolved"), _listed("skills", "SAP"), False),
])
def test_only_the_whole_label_in_the_same_section_is_the_same_loss(item, listed, same):
    assert names_entry(item, listed) is same


@pytest.mark.asyncio
@pytest.mark.parametrize("listed,said,texts", [
    # another entry's receipt stays, whatever the listed label is part of
    ([("skills", "SAP")], ("skills", "SAP CO", "op_rejected"), ["SAP", "SAP CO"]),
    ([("skills", "")], ("skills", "SAP CO", "op_rejected"), ["", "SAP CO"]),
    ([("skills", "SAP")], ("certifications", "SAP", "op_rejected"), ["SAP", "SAP"]),
    # the same loss is named once
    ([("skills", "SAP")], ("skills", "SAP", "op_rejected"), ["SAP"]),
    ([("skills", "SAP")], (None, "match_existing: SAP", "target_unresolved"), ["SAP"]),
])
async def test_the_import_names_every_loss_once(db, monkeypatch, listed, said, texts):
    from applire.services.profile.reconcile import import_bridge

    real = import_bridge.apply_ops

    def with_receipt(*a, **k):
        out = real(*a, **k)
        out.not_applied.append(_item(*said))
        return out

    monkeypatch.setattr(import_bridge, "apply_ops", with_receipt)
    monkeypatch.setattr(import_bridge, "compute_import_not_applied", lambda *a, **k: [_listed(*x) for x in listed])
    await _seed(db, _profile())
    out = await _import(db, Provider([]))
    assert [i.label for i in out.not_applied if i.section != "education"] == texts
