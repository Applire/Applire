# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Logging state a test leaves behind (Sorbet gate-blockers, the 12 empty
``caplog`` tests of ``test_adr096_sink_recovery`` in CI's one-process shape).

``caplog`` reads records at the ROOT logger. A logger on the way up with
``propagate = False`` (or ``disabled = True``, or a ``logging.disable`` level)
swallows every record below it, for the rest of the process. CI runs
``tests/unit/`` and ``backend/tests/unit/`` in ONE process, the root tree first:
``scripts/model_matrix.py``'s ``install_log_readers`` (reached through
``mm.main(...)`` in three root-tree test files) sets
``applire.providers.llm.propagate = False``, and every later caplog test of an
``applire.providers.llm.*`` logger — the usage sink's — saw nothing.

* :func:`restored_loggers` puts a set of loggers back as they were (level,
  propagation, handlers, disabled) — for the tests that run the harness.
* :func:`logger_propagation_ratchet` (autouse in ``tests/unit/conftest.py``)
  fails the test that leaves an ``applire`` logger not propagating, disabled, or
  ``logging.disable`` raised, and restores it, so one leak is named at its source
  and never blinds a later test.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Iterator

import pytest

#: The loggers ``scripts/model_matrix.py``'s ``install_log_readers`` reconfigures.
HARNESS_LOGGERS = (
    "applire.providers.llm",
    "applire.services.profile.reconcile.engine",
    "applire.llm.review",
)

#: The content log's tree never propagates, by design (``applire/content_log.py``).
_EXEMPT_PREFIX = "applire.content"


@contextlib.contextmanager
def restored_loggers(*names: str) -> Iterator[None]:
    """Run the block, then put each named logger back exactly as it was."""
    saved = {}
    for name in names:
        lg = logging.getLogger(name)
        saved[name] = (lg.level, lg.propagate, lg.disabled, list(lg.handlers))
    try:
        yield
    finally:
        for name, (level, propagate, disabled, handlers) in saved.items():
            lg = logging.getLogger(name)
            lg.setLevel(level)
            lg.propagate = propagate
            lg.disabled = disabled
            lg.handlers[:] = handlers


def _is_applire(name: str) -> bool:
    return (name == "applire" or name.startswith("applire.")) and not (
        name == _EXEMPT_PREFIX or name.startswith(_EXEMPT_PREFIX + ".")
    )


def logging_snapshot() -> dict[str, tuple]:
    """``propagate`` / ``disabled`` of every ``applire`` logger, and the global
    ``logging.disable`` level. A logger not yet created reads as the default
    (propagating, enabled): creating it later is not a change, silencing it is."""
    state: dict[str, tuple] = {"logging.disable": (logging.root.manager.disable,)}
    for name, lg in list(logging.root.manager.loggerDict.items()):
        if _is_applire(name) and isinstance(lg, logging.Logger):
            if not lg.propagate or lg.disabled:
                state[name] = (lg.propagate, lg.disabled)
    return state


def leaked_changes(before: dict[str, tuple], after: dict[str, tuple]) -> list[str]:
    default = (True, False)
    out = []
    for key in sorted(set(before) | set(after)):
        if key == "logging.disable":
            if before[key] != after[key]:
                out.append(f"logging.disable: {before[key][0]} -> {after[key][0]}")
            continue
        was, now = before.get(key, default), after.get(key, default)
        if was != now:
            out.append(f"{key}: propagate/disabled {was} -> {now}")
    return out


def restore_snapshot(before: dict[str, tuple]) -> None:
    logging.disable(before["logging.disable"][0])
    for name, lg in list(logging.root.manager.loggerDict.items()):
        if _is_applire(name) and isinstance(lg, logging.Logger):
            lg.propagate, lg.disabled = before.get(name, (True, False))


@pytest.fixture(autouse=True)
def logger_propagation_ratchet():
    before = logging_snapshot()
    yield
    changes = leaked_changes(before, logging_snapshot())
    if changes:
        restore_snapshot(before)
        pytest.fail(
            "the test left applire logging silenced for the rest of the process "
            "(caplog reads at the root logger; restore it, e.g. "
            "tests.support.logger_state.restored_loggers): " + "; ".join(changes),
            pytrace=False,
        )
