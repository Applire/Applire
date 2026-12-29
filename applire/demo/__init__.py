# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A finished example, so that anyone can look around before giving away a key or a CV."""

from __future__ import annotations

import json
from pathlib import Path

from ..models import Application, Person, Source
from ..store import Store, new_key

HERE = Path(__file__).parent


def load(store: Store, ui: str) -> tuple[str, str]:
    data = json.loads((HERE / f"{ui}.json").read_text("utf-8"))
    person = Person.model_validate(data["person"] | {"id": new_key(), "task": ""})
    store.save_person(person)
    photo = HERE / "photo.jpg"
    if photo.exists():
        store.set_photo(person.id, photo.read_bytes())
    for source in data["sources"]:
        store.add_source(Source.model_validate(source | {"person": person.id}))
    first = ""
    for item in data["applications"]:
        app = Application.model_validate(item | {"id": new_key(), "person": person.id, "task": ""})
        store.save_application(app)
        first = app.id
    return person.id, first
