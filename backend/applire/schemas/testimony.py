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

"""The `testimony/1` free-text intake contract (#258, ADR-046/ADR-058/ADR-059).

Testimony is a candidate-authored free-text document ("anything else recruiters
should know") — a whole pasted/uploaded dossier, not an itemized elicited claim.
It runs through the SAME reconcile -> stance -> apply chain as `submit_claims`
and the interview, with a distinct `testimony` provenance marker, so the vault
effect is identical regardless of which door (UI paste box or MCP tool)
submitted it (ADR-058 door-parity invariant). Published as MCP resource
`schema://testimony`.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from applire.schemas.claims import NoExampleFollowUp
from applire.schemas.profile import (
    Conflict,
    FieldChange,
    MatchReceipt,
    PendingConfirmation,
)

TESTIMONY_SCHEMA_VERSION = "testimony/1"

# Generous ceiling for a pasted dossier (several off-CV pages) while still
# bounding a single reconcile call's input size; not a claims-style itemized
# cap (see ClaimItem.statement's 2000 chars — a whole dossier does not fit
# there, which is exactly why this is its own door, not a submit_claims call).
TESTIMONY_MAX_CHARS = 20_000


class TestimonyRequest(BaseModel):
    """One free-text testimony submission, in the candidate's own words."""

    model_config = {"extra": "forbid"}

    text: str = Field(
        min_length=1,
        max_length=TESTIMONY_MAX_CHARS,
        description=(
            "Free-text testimony in the candidate's own words — pasted or "
            "uploaded prose, not itemized claims. This text is the ONLY "
            "grounding corpus for token claims: skills, languages, "
            "certifications and figures not stated here are dropped by the "
            "stance guard, and an explicit denial is recorded, not dropped."
        ),
    )


# ── Result envelope (returned by submit_testimony; not part of the input
#    contract published at schema://testimony) ────────────────────────────────


class NotApplied(BaseModel):
    """One piece of the submitted testimony the committed ops do not carry (#370).

    FACTS only (ADR-062 clause 1) — computed by the deterministic witness
    (`services.profile.reconcile.witness.compute_not_applied`), never a
    judgement about whether the content "really" landed: a span is listed
    because its normalised digit string is not LITERALLY present in any op's
    payload, any denial, or the pre-turn vault content (or, for `kind="op"`,
    because the model's own raw op failed schema validation at parse time).
    No item here is proof of loss — see `witness`'s module docstring,
    "False-positive shapes of the figure channel", for the named ways this
    still over-reports; the caller (or a human) still makes the call on what
    a listed span means.

    **Deliberately figure/op only — no sentence-level channel.** An earlier
    version also reported a testimony SENTENCE sharing no content token with
    any op's payload. Dropped by the ADR-063 amendment (item 7, after a
    refutation pass): ops carry no source spans back to the testimony text,
    so token overlap against a field value silently inherits the
    reconciler's OWN judgement calls (paraphrase, translation, an
    id-targeted merge that need not restate the entity it merges into) — a
    judgement wearing a fact's label, not itself a fact. See `witness`'s
    module docstring for the full reasoning.
    """

    model_config = {"extra": "forbid"}

    #: The verbatim testimony text this item is about (a figure's own written
    #: form), truncated to 200 chars. For `kind="op"` there is no testimony
    #: excerpt to quote — the loss happened in the MODEL's raw output, not at
    #: a location in the submitted text — so this carries the rejected op's
    #: own declared `"op"` type string instead (`"<unknown>"` when the raw
    #: item carried no string `op` key at all).
    span: str
    kind: Literal["figure", "op"]
    #: `figure_not_in_any_op` — a numeric figure in the testimony whose
    #: normalised digit string appears in no op's serialised payload, no
    #: denial, AND not already present in the vault before the turn (see
    #: `witness._ops_haystack`). The literal name predates the vault fold and
    #: is kept — the ADR-063 amendment pins the two-reason vocabulary — but
    #: covers all three sources now.
    #: `op_rejected` — a raw op the model emitted failed schema validation at
    #: `engine._parse_ops` and was dropped before ever reaching the applier.
    #: `not_written` — an op passed the parser, and the profile took none of it;
    #: `span` names the entry and the text.
    reason: Literal["figure_not_in_any_op", "op_rejected", "not_written"]


class TestimonyResult(BaseModel):
    """The outcome of reconciling one testimony submission into the vault.

    `status` precedence (#370 amendment — `partial` inserted): error >
    needs_confirmation > conflict > partial > applied > denial_recorded >
    no_change. One submission can yield changes AND a confirmation AND a
    conflict AND a denial AND unapplied content all at once; `status` reports
    the single most-actionable outcome while `changes` / `confirmations` /
    `conflicts` / `not_applied` carry the full parallel detail.

    `partial` — at least one change landed (`bool(changes)`) AND
    `not_applied` is non-empty: SOME of the submission is visibly missing.
    `applied` now specifically means "changes landed AND nothing is known to
    be missing" — `applied` no longer means "applied some of it" (#370's ask).

    `no_change` + a POPULATED `not_applied` (#371, folded into #370): the
    reconciler produced no ops at all, but the witness can still point at
    which testimony content shares no token with anything the model emitted —
    distinguishing "genuinely nothing new was said" (`not_applied` empty,
    e.g. "Just saying hello") from "the model was given content and produced
    nothing from it" (`not_applied` populated). `status` itself stays
    `no_change` either way — there is no positive change to elevate it to
    `partial`, which requires `bool(changes)`.

    `not_applied` is computed over the ops the reconcile ENGINE produced
    (post-parse/stance/attribution), not over what the committer/applier
    finally persisted — see `witness.compute_not_applied`'s docstring for the
    exact scope and its known blind spots (e.g. an `add_bullets` op whose
    `target` never resolves at APPLY time is invisible to this witness; that
    is a distinct, not-yet-covered loss mechanism — Part A of #370's trace).
    """

    submission_id: str
    schema_version: str = TESTIMONY_SCHEMA_VERSION
    status: Literal[
        "error",
        "needs_confirmation",
        "conflict",
        "partial",
        "applied",
        "denial_recorded",
        "no_change",
    ]
    changes: list[FieldChange] = Field(default_factory=list)
    confirmations: list[PendingConfirmation] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    #: #370 — which spans of the submission the committed ops do not
    #: literally carry, and why. Populated whenever the witness finds
    #: something, regardless of `status` (including `no_change` — #371).
    #: Empty for a truncated (`status="error"`) submission: nothing was
    #: reconciled at all, so there is no op batch to check content against.
    not_applied: list[NotApplied] = Field(default_factory=list)
    #: #674 line 72 (#707/#708, ADR-063 door parity) — the batch's
    #: `match_existing` receipts: what the reconciler recognised as already
    #: present rather than wrote. Deliberately NOT folded into `changes`
    #: (see `MatchReceipt`: five readers take `bool(changes)` as "the vault
    #: changed", and a restatement must never address a gap), and deliberately
    #: not a `_derive_status` input for the same reason.
    matched: list[MatchReceipt] = Field(default_factory=list)
    detail: str | None = None
    #: R2-13 (Hazelnut build 4, additive) — a stable machine code beside the
    #: English ``detail`` when ``status == "error"``, so a UI renders the
    #: failure in its own language. ``"not_saved"``: the reconcile call failed
    #: after its retry (``ReconcileFailedError``) and NOTHING was written —
    #: the same text can be submitted again unchanged. ``None`` otherwise.
    error_code: str | None = None
    #: #853 shape 2 — additive: for each item the person only said they cannot
    #: give an example of, the one question to ask them (nothing was stored).
    follow_up_questions: list[NoExampleFollowUp] = Field(default_factory=list)
