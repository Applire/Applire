"""
Unit test configuration.

Overrides the session-scoped docker_environment autouse fixture from the
parent conftest.py so that unit tests run without starting Docker.
"""
import os
import sys
from pathlib import Path

import pytest

# Make the applire package importable when running pytest tests/ without PYTHONPATH.
_backend = Path(__file__).parent.parent.parent / "backend"
if str(_backend) not in sys.path:
    sys.path.insert(0, str(_backend))

# Provide required settings so config.py can be imported without a real DB.
# ADR-091 cl. 3 (c): a Postgres harness database name must end in _test/_ci.
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://test:test@localhost/unit_test")
# ADR-091 cl. 3: the unit tiers run on the NoAuth harness (AUTH_PROVIDER now
# defaults to `local`; CI's unit step sets neither) — 1a NEEDS-EDIT, accepted by main.
os.environ.setdefault("AUTH_HARNESS", "true")

# MD-24 (2) — the 0-production-fallback ratchet (autouse fixture + counters).
from tests.support.owner_ratchet import (  # noqa: E402,F401
    install_owner_ratchet,
    owner_fallback_ratchet,
    register_ratchet_marker,
)

# ADR-092 cl. 8 test bootstrap (Strawberry F12): the sync autouse owner context
# (harness user) and its opt-out marker ``no_owner_context``.
from tests.support.owners import configure_test_guard, harness_owner_context, register_markers  # noqa: E402,F401

# Sorbet invite-gate round 7: the render settle window is one try in the unit
# tiers (marker ``real_settle`` opts out), and a failure mark has a ceiling.
from tests.support.settle_window import bounded_settle_window, register_settle_marker  # noqa: E402,F401

# Sorbet gate-blockers: a test that leaves an ``applire`` logger silenced fails, and
# is put back, so caplog in a later test of this process (CI runs both unit trees
# in one) reads what its logger wrote.
from tests.support.logger_state import logger_propagation_ratchet  # noqa: E402,F401


def pytest_configure(config):
    register_markers(config)
    register_settle_marker(config)
    # MD-24 (1): the statement guard runs ON in the unit suites, on every engine
    # (``APPLIRE_TEST_OWNER_GUARD=off|report`` for the isolation suite's second arm
    # and diagnostics).
    configure_test_guard()
    # MD-24 (2): production doors reach the user_id=None fallback / a context
    # owner fill 0 times — the autouse ratchet fails the test that does.
    install_owner_ratchet()
    register_ratchet_marker(config)


@pytest.fixture(scope="session", autouse=True)
def docker_environment():
    """Unit tests do not require Docker."""
    yield


# adv-K F2 — each test starts as a process that read its admin overrides once.
from tests.support.overlay_state import overrides_loaded_once  # noqa: E402,F401


@pytest.fixture(autouse=True)
def _reset_provider_latches():
    """Provider rejection latches are process-wide (`providers/llm/latches.py`);
    one test's refused schema or reasoning switch must not reach the next."""
    from applire.providers.llm.latches import reset_latches

    reset_latches()
    yield
    reset_latches()


@pytest.fixture(scope="session")
def event_loop_policy():
    """The same guard as in ``backend/tests/unit/conftest.py``: a usage writer left on a
    test's loop is ended before the loop closes. Without it the shared in-memory engine
    died in mid-call and a later test waited for ever (pytest-asyncio 0.25 only; seen in
    ``test_cross_user_isolation.py``, once in six runs)."""
    from tests.support.usage_writer_loop import UsageWriterEndingPolicy

    return UsageWriterEndingPolicy()
