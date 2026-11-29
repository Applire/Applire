# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The logging ratchet sees the leak that emptied 12 caplog tests in CI's
one-process shape (``tests/support/logger_state.py``), and the harness tests no
longer leave it.

``install_log_readers`` set ``applire.providers.llm.propagate = False`` on a
logger that did not exist before the harness ran; the usage sink's caplog tests
(``backend/tests/unit/test_adr096_sink_recovery.py``) then read nothing.
"""

from __future__ import annotations

import logging
from pathlib import Path

from tests.support.logger_state import (
    HARNESS_LOGGERS,
    leaked_changes,
    logging_snapshot,
    restore_snapshot,
    restored_loggers,
)

_PROBE = "applire.providers.llm.ratchet_probe_parent"


def test_a_logger_created_and_silenced_during_a_test_is_a_change():
    before = logging_snapshot()
    probe = logging.getLogger(_PROBE)  # absent before: reads as the default
    try:
        probe.propagate = False
        changes = leaked_changes(before, logging_snapshot())
        assert changes == [f"{_PROBE}: propagate/disabled (True, False) -> (False, False)"]
    finally:
        restore_snapshot(before)
    assert probe.propagate is True
    assert leaked_changes(before, logging_snapshot()) == []


def test_disabled_and_logging_disable_are_changes_and_are_put_back():
    before = logging_snapshot()
    probe = logging.getLogger(_PROBE)
    try:
        probe.disabled = True
        logging.disable(logging.CRITICAL)
        changes = leaked_changes(before, logging_snapshot())
        assert any(c.startswith("logging.disable: ") for c in changes), changes
        assert any(c.startswith(f"{_PROBE}: ") for c in changes), changes
    finally:
        restore_snapshot(before)
    assert probe.disabled is False and logging.root.manager.disable == before["logging.disable"][0]


def test_the_content_tree_never_propagates_by_design_and_is_not_a_change():
    before = logging_snapshot()
    logging.getLogger("applire.content.ratchet_probe").propagate = False
    try:
        assert leaked_changes(before, logging_snapshot()) == []
    finally:
        logging.getLogger("applire.content.ratchet_probe").propagate = True


def test_restored_loggers_puts_the_harness_loggers_back(caplog):
    class _Reader(logging.Handler):
        def emit(self, record):  # pragma: no cover - never reached
            pass

    with restored_loggers(*HARNESS_LOGGERS):
        lg = logging.getLogger("applire.providers.llm")
        lg.propagate = False
        lg.setLevel(logging.INFO)
        lg.addHandler(_Reader())
    lg = logging.getLogger("applire.providers.llm")
    assert lg.propagate is True and not any(isinstance(h, _Reader) for h in lg.handlers)
    with caplog.at_level("INFO", logger="applire.providers.llm.usage"):
        logging.getLogger("applire.providers.llm.usage").info("reaches the root logger")
    assert "reaches the root logger" in caplog.text


def test_every_test_file_that_runs_the_harness_puts_its_loggers_back():
    """A static net beside the ratchet: the ratchet names a leak when it runs; this
    names a harness test file that would leak before anyone runs it."""
    here = Path(__file__).resolve().parent
    runs_it = [p for p in sorted(here.glob("test_*.py"))
               if p.name != Path(__file__).name
               and ("install_log_readers(" in (t := p.read_text("utf-8")) or "mm.main(" in t)]
    assert runs_it, "no harness test file found: the scan is looking in the wrong place"
    missing = [p.name for p in runs_it
               if "restored_loggers(" not in p.read_text("utf-8")
               and "def _restore_loggers" not in p.read_text("utf-8")]
    assert missing == [], f"these run mm.main / install_log_readers without putting the loggers back: {missing}"
