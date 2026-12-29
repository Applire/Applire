# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The real app with a scripted model, for the browser tests: python -m tests.serve <port>"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

import uvicorn

from applire import service
from applire.api import create_app
from applire.config import Config

from .conftest import Script


class Slow(Script):
    """Takes a moment to write, as models do, so that there is something to see."""

    @staticmethod
    def cv(call):  # type: ignore[no-untyped-def]
        time.sleep(0.4)
        return Script.cv(call)


script = Slow()
script.replies["revise"] = lambda call: {
    "edits": [{"id": "l1", "text": "Kundenberaterin und Ausbilderin", "facts": ["p1", "f3"]}],
    "additions": [],
    "learned": [],
    "skills_place": "as_it_is",
    "most_pages": 0,
    "reply": "Die Überschrift nennt jetzt die Ausbildung.",
}
service.connect = lambda *_: script  # type: ignore[assignment]
config = Config(Path(tempfile.mkdtemp()), provider="custom", model="scripted")
app = create_app(config, leave=lambda: None)  # as in the desktop app, but it stays
uvicorn.run(app, port=int(sys.argv[1]), log_level="warning")
