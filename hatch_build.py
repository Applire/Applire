# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Puts the web interface into the package, so that installing from source just works."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class WebBuildHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict[str, Any]) -> None:
        root = Path(self.root)
        if version == "editable" or (root / "applire/static/index.html").exists():
            return
        npm = shutil.which("npm")
        if not npm:
            raise RuntimeError(
                "Applire's web interface is not built yet, and building it needs Node.js 22 or newer "
                "(https://nodejs.org). With Docker you need neither."
            )
        for step in (["ci", "--no-audit", "--no-fund"], ["run", "build"]):
            subprocess.run([npm, *step], cwd=root / "web", check=True)
