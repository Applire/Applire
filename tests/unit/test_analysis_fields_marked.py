# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-084 at the agent door: every string the job analysis can hand an agent is either
named in ``_JD_DERIVED_FIELDS["analyze_jd"]`` (marked as posting text) or listed below
as not posting text, with the reason. A new string field of the analysis schema fails
this test until someone decides which it is (SG-20 added ``job_context``; the next
field must not be forgotten)."""
from __future__ import annotations

import types
import typing

from pydantic import BaseModel

#: Strings of the analysis that are not posting text, and why.
NOT_POSTING_TEXT = {
    "jd_language": "detect_language(text) in code: a language code",
    "berufsbild_code": "kept only when it is in the KldB 2020 lookup (closed set)",
    "raw_text_hash": "sha256 computed in code",
    "source_url": "the caller's own URL (their application row), not the posting's text",
    "review.settle_path": "the review loop's own vocabulary, set in code",
}


def _paths(model: type[BaseModel], prefix: str = ""):
    for name, field in model.model_fields.items():
        yield from _leaf(field.annotation, prefix + name)


def _leaf(ann, path: str):
    origin, args = typing.get_origin(ann), typing.get_args(ann)
    if origin in (typing.Union, types.UnionType):
        for a in args:
            if a is not type(None):
                yield from _leaf(a, path)
        return
    if origin in (list, tuple):
        yield from _leaf(args[0], path + "[]")
        return
    if origin is typing.Literal:
        return
    if isinstance(ann, type) and issubclass(ann, BaseModel):
        yield from _paths(ann, path + ".")
        return
    if ann is str:
        yield path


def _marked() -> set[str]:
    from applire.mcp.server import _JD_DERIVED_FIELDS

    return {p.replace("[]", "") for p in _JD_DERIVED_FIELDS["analyze_jd"]}


def test_every_string_of_the_analysis_is_marked_or_named_as_not_posting_text():
    from applire.schemas.job import JobAnalysisResponse

    strings = {p.replace("[]", "") for p in _paths(JobAnalysisResponse)}
    unclassified = strings - _marked() - set(NOT_POSTING_TEXT)
    assert not unclassified, f"decide: posting text (mark it) or not (name it here): {sorted(unclassified)}"
    assert strings >= set(NOT_POSTING_TEXT) | {"job_context"}  # the walker sees nested and new fields


def test_the_job_context_and_the_duplicate_hint_labels_are_marked():
    assert {"job_context", "berufsbild_label", "duplicate_of.company_name", "duplicate_of.role_title"} <= _marked()
