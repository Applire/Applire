# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""``pytest.ini`` pins the rootdir. With ``backend/`` as rootdir every file under
``tests/`` named on the command line has the node id "backend", and one file's autouse
fixture then runs in all of them (a ``CV_PIPELINE=v1`` fixture broke two seam tests)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_files_of_both_trees_keep_their_own_node_ids():
    files = ["backend/tests/unit/test_424_project_near_dupe_vault_side.py", "tests/unit/test_pytest_rootdir.py"]
    out = subprocess.run(
        [sys.executable, "-m", "pytest", *files, "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT, env={**os.environ, "PYTHONPATH": "backend"}, capture_output=True, text=True,
    ).stdout
    for f in files:
        assert f"{f}::" in out, out[-2000:]
