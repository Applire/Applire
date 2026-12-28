# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""What happened, in one file, for someone who is asked to find a fault.

Nothing here is ever sent anywhere. The person makes the file, looks into it and passes it on.
"""

from __future__ import annotations

import io
import json
import platform
import re
import zipfile
from pathlib import Path
from typing import Any

from . import __version__
from .config import Config
from .models import Contact, now
from .store import Store

READ_ME = """\
Applire made this file to help find out what went wrong. It has not been sent to anyone.

It holds your career, the job ads, your documents with their earlier versions, what you asked
for and what the model answered. Your name, address, phone number, mail address, birthday and
links are replaced, and keys and passwords are not in here. Employers, schools, other people's
names and everything else you wrote are.

Give it only to someone who may read that. Never attach it to a public issue.
"""


def write_report(config: Config, folder: Path) -> str:
    """Returns what to tell the person."""
    path = config.data_dir / "applire.db"
    if not path.exists():
        return f"There is nothing to report: no data in {config.data_dir}."
    store = Store(path)
    try:
        content = report(config, store)
    finally:
        store.close()
    target = folder / file_name()
    target.write_bytes(content)
    target.chmod(0o600)
    return f"{target}\nLook into it before you pass it on. READ-ME.txt says what it holds."


def file_name() -> str:
    return f"applire-report-{re.sub(r'[^0-9]', '-', now()[:16])}.zip"


def system() -> str:
    """What to know about the computer when something looks wrong on it, and no more."""
    name = "macOS" if platform.system() == "Darwin" else platform.system()
    version = platform.mac_ver()[0] if name == "macOS" else platform.release().split("-")[0]
    return f"{name} {version} ({platform.machine()})"


def report(config: Config, store: Store, only: str = "") -> bytes:
    """`only` one person: whoever asks for help with their own should not hand out the others."""
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, text in _contents(config, store, only).items():
            bundle.writestr(name, text)
    return content.getvalue()


def _contents(config: Config, store: Store, only: str) -> dict[str, str]:
    chosen = store.setting("llm") or {}
    about = {
        "applire": __version__,
        "python": platform.python_version(),
        "system": platform.platform(),
        "provider": config.provider or chosen.get("provider", ""),
        "model": config.model or chosen.get("model", ""),
        "usage": store.usage(),
    }
    files = {"READ-ME.txt": READ_ME, "about.json": _json(about)}
    people = [p for p in store.people() if not only or p.id == only]
    for number, person in enumerate(people, 1):
        contact = person.profile.contact
        journal = store.journal(person.id)
        folder = f"person-{number}"
        parts: dict[str, Any] = {
            "profile": person.profile.model_dump(exclude={"contact"}),
            "suggestions": [s.model_dump() for s in [*person.suggestions, *person.declined]],
            "sources": [s.model_dump() for s in store.sources(person.id)],
            "journal": journal,
        }
        for count, app in enumerate(reversed(store.applications(person.id)), 1):
            parts[f"application-{count}"] = {
                **app.model_dump(),
                "earlier_versions": store.versions(app.id),
            }
        for name, part in parts.items():
            files[f"{folder}/{name}.json"] = _json(_hidden(part, contact, person.name))
    keys = [k for k in (config.api_key, config.password, chosen.get("key", "")) if len(k) > 5]
    return {name: _without(content, keys) for name, content in files.items()}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1)


def _without(text: str, keys: list[str]) -> str:
    for key in keys:
        text = text.replace(key, "[key]")
    return text


def _hidden(value: Any, contact: Contact, name: str) -> Any:
    """Text by text: in JSON a line break is written as a letter and would hide where a name begins."""
    if isinstance(value, str):
        return hide(value, contact, name)
    if isinstance(value, list):
        return [_hidden(x, contact, name) for x in value]
    if isinstance(value, dict):
        return {k: _hidden(v, contact, name) for k, v in value.items()}
    return value


# A narrow column in a PDF breaks an address or a link anywhere, even inside a word.
BREAK = r"(?:-?[ \t]*\r?\n[ \t]*)?"


def hide(text: str, contact: Contact, *names: str) -> str:
    """The text without what would lead a stranger to the person's door."""
    secrets = [(value, "[link]") for value in contact.links]
    secrets += [
        (contact.email, "[mail]"),
        (contact.street, "[street]"),
        (contact.birth_place, "[birthplace]"),
    ]
    # With a postcode it is an address, without one a place to work.
    if re.search(r"\d", contact.city):
        secrets.append((contact.city, "[city]"))
    for name in (contact.name, *names):
        secrets.append((name, "[name]"))
        secrets += [(part, "[name]") for part in re.split(r"[\s-]+", name) if len(part) > 2]
    for value, label in secrets:
        if len(value.strip()) > 2:
            words = r"[\W_]*".join(BREAK.join(word) for word in re.findall(r"[^\W_]+", value))
            text = re.sub(rf"(?<![^\W_]){words}(?=s?(?![^\W_]))", label, text, flags=re.IGNORECASE)
    if born := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", contact.birth_date):
        year, month, day = (int(x) for x in born.groups())
        written = rf"0?{day}[ .,/-]+(?:0?{month}|[^\W\d]{{3,9}})[ .,/-]+{year}"
        text = re.sub(rf"\b(?:{born[0]}|{written})\b", "[birthday]", text)
    if digits := re.sub(r"\D", "", contact.phone):
        between = r"[\s()./-]*"
        # Only the number's own digits may stand on the line above. A year there is not part of it.
        area = "".join(digit + between for digit in digits[-10:-7])
        number = rf"[+(]?[\d ()/-]*(?:{area})?" + between.join(digits[-7:])
        text = re.sub(number, "[phone]", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[mail]", text)
    return re.sub(r"\+\d[\d ()/-]{7,}\d", "[phone]", text)
