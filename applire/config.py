# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings an operator can make from outside. Everything else is set up in the app."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def default_data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or (
        os.environ.get("LOCALAPPDATA") if os.name == "nt" else None
    )
    return (Path(base) if base else Path.home() / ".local" / "share") / "applire"


@dataclass(frozen=True)
class Config:
    data_dir: Path
    password: str = ""
    provider: str = ""
    api_key: str = ""
    model: str = ""
    base_url: str = ""

    @classmethod
    def from_env(cls) -> Config:
        get = os.environ.get
        return cls(
            data_dir=Path(get("APPLIRE_DATA") or default_data_dir()),
            password=get("APPLIRE_PASSWORD", ""),
            provider=get("APPLIRE_PROVIDER", ""),
            api_key=get("APPLIRE_API_KEY", ""),
            model=get("APPLIRE_MODEL", ""),
            base_url=get("APPLIRE_BASE_URL", ""),
        )
