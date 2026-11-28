# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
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

"""#853 shape 2 — the ruled follow-up line is ONE copy: the backend asks it
(``services/interview/no_example.FOLLOW_UP``) and both frontend catalogs hold it
under ``interview.noExampleFollowUp`` (DE ruled 2026-11-26, EN RULING I-1)."""

import json
from pathlib import Path

import pytest

from applire.services.interview.no_example import FOLLOW_UP, FOLLOW_UP_ABOUT

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("lang, text", [
    ("de", "Hast du damit gearbeitet, auch ohne konkretes Beispiel?"),
    ("en", "Have you worked with it, even without a specific example?"),
])
def test_the_ruled_line_is_the_same_in_the_backend_and_the_catalog(lang, text):
    catalog = json.loads((ROOT / "frontend" / "messages" / f"{lang}.json").read_text(encoding="utf-8"))
    assert FOLLOW_UP[lang] == text
    assert catalog["interview"]["noExampleFollowUp"] == text


@pytest.mark.parametrize("lang, text", [
    ("de", "Zu {item}: Hast du damit gearbeitet, auch ohne konkretes Beispiel?"),
    ("en", "About {item}: have you worked with it, even without a specific example?"),
])
def test_the_item_led_line_is_the_same_in_the_backend_and_the_catalog(lang, text):
    """RULING I-6 (2026-11-28): the item in front, the ruled sentence unchanged."""
    catalog = json.loads((ROOT / "frontend" / "messages" / f"{lang}.json").read_text(encoding="utf-8"))
    assert FOLLOW_UP_ABOUT[lang] == text
    assert catalog["interview"]["noExampleFollowUpAbout"] == text
