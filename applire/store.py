# Copyright (C) 2026 Tobias Rosenbaum
# SPDX-License-Identifier: AGPL-3.0-or-later
"""One SQLite file holds everything. Documents are stored as JSON, validated on the way out."""

from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .models import Agent, Application, Person, Source, now

MIGRATIONS = [
    """
    CREATE TABLE person (id TEXT PRIMARY KEY, data TEXT NOT NULL, photo BLOB, updated TEXT NOT NULL);
    CREATE TABLE source (
        id TEXT NOT NULL, person TEXT NOT NULL REFERENCES person(id) ON DELETE CASCADE,
        data TEXT NOT NULL, PRIMARY KEY (person, id));
    CREATE TABLE application (
        id TEXT PRIMARY KEY, person TEXT NOT NULL REFERENCES person(id) ON DELETE CASCADE,
        data TEXT NOT NULL, updated TEXT NOT NULL);
    CREATE TABLE history (
        n INTEGER PRIMARY KEY AUTOINCREMENT,
        application TEXT NOT NULL REFERENCES application(id) ON DELETE CASCADE,
        doc TEXT NOT NULL, data TEXT NOT NULL);
    CREATE TABLE file (
        id TEXT PRIMARY KEY, person TEXT NOT NULL REFERENCES person(id) ON DELETE CASCADE,
        application TEXT REFERENCES application(id) ON DELETE CASCADE,
        role TEXT NOT NULL, name TEXT NOT NULL, content BLOB NOT NULL, created TEXT NOT NULL);
    CREATE TABLE setting (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE usage (
        at TEXT NOT NULL, task TEXT NOT NULL, model TEXT NOT NULL,
        tokens_in INTEGER NOT NULL, tokens_out INTEGER NOT NULL, cost REAL);
    """,
    """
    CREATE TABLE agent (
        id TEXT PRIMARY KEY, person TEXT NOT NULL REFERENCES person(id) ON DELETE CASCADE,
        name TEXT NOT NULL, key TEXT NOT NULL UNIQUE, created TEXT NOT NULL,
        used TEXT NOT NULL DEFAULT '');
    """,
    """
    CREATE TABLE journal (
        n INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL,
        person TEXT REFERENCES person(id) ON DELETE CASCADE,
        application TEXT REFERENCES application(id) ON DELETE CASCADE,
        what TEXT NOT NULL, data TEXT NOT NULL);
    """,
]
JOURNAL = 500  # entries kept


def new_key() -> str:
    return secrets.token_urlsafe(9)


class Store:
    def __init__(self, path: Path | str) -> None:
        if isinstance(path, Path):
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA secure_delete = ON")
        if isinstance(path, Path):
            path.chmod(0o600)
        self._migrate()

    def _migrate(self) -> None:
        version = self._db.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            self._db.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def _all(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def _one(self, sql: str, *args: Any) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    # --- people ---

    def add_person(self, name: str = "") -> Person:
        person = Person(id=new_key(), name=name)
        self.save_person(person)
        return person

    def save_person(self, person: Person) -> None:
        person.updated = now()
        with self._write() as db:
            db.execute(
                "INSERT INTO person (id, data, updated) VALUES (?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET data = excluded.data, updated = excluded.updated",
                (person.id, person.model_dump_json(exclude={"has_photo"}), person.updated),
            )

    def _person(self, row: sqlite3.Row) -> Person:
        person = Person.model_validate_json(row["data"])
        person.has_photo = bool(row["has_photo"])
        return person

    def person(self, person_id: str) -> Person | None:
        row = self._one(
            "SELECT data, photo IS NOT NULL AS has_photo FROM person WHERE id = ?", person_id
        )
        return self._person(row) if row else None

    def people(self) -> list[Person]:
        rows = self._all("SELECT data, photo IS NOT NULL AS has_photo FROM person ORDER BY rowid")
        return [self._person(row) for row in rows]

    def delete_person(self, person_id: str) -> None:
        with self._write() as db:
            db.execute("DELETE FROM person WHERE id = ?", (person_id,))

    def photo(self, person_id: str) -> bytes | None:
        row = self._one("SELECT photo FROM person WHERE id = ?", person_id)
        return row["photo"] if row else None

    def set_photo(self, person_id: str, photo: bytes | None) -> None:
        with self._write() as db:
            db.execute("UPDATE person SET photo = ? WHERE id = ?", (photo, person_id))

    # --- agents ---

    def add_agent(self, person_id: str, name: str, key: str) -> Agent:
        """`key` is a fingerprint. The key itself is shown once and never stored."""
        agent = Agent(id=new_key(), person=person_id, name=name)
        with self._write() as db:
            db.execute(
                "INSERT INTO agent (id, person, name, key, created) VALUES (?, ?, ?, ?, ?)",
                (agent.id, person_id, name, key, agent.created),
            )
        return agent

    def agents(self, person_id: str) -> list[Agent]:
        rows = self._all(
            "SELECT id, person, name, created, used FROM agent WHERE person = ? ORDER BY rowid",
            person_id,
        )
        return [Agent(**dict(row)) for row in rows]

    def agent(self, key: str) -> Agent | None:
        row = self._one("SELECT id, person, name, created, used FROM agent WHERE key = ?", key)
        return Agent(**dict(row)) if row else None

    def agent_was_here(self, agent_id: str) -> None:
        with self._write() as db:
            db.execute("UPDATE agent SET used = ? WHERE id = ?", (now(), agent_id))

    def delete_agent(self, person_id: str, agent_id: str) -> bool:
        with self._write() as db:
            gone = db.execute(
                "DELETE FROM agent WHERE id = ? AND person = ?", (agent_id, person_id)
            )
            return gone.rowcount > 0

    # --- sources ---

    def add_source(self, source: Source) -> Source:
        with self._write() as db:
            if not source.id:
                row = db.execute(
                    "SELECT COALESCE(MAX(CAST(SUBSTR(id, 2) AS INTEGER)), 0) + 1 AS n "
                    "FROM source WHERE person = ?",
                    (source.person,),
                ).fetchone()
                source.id = f"q{row['n']}"
            db.execute(
                "INSERT INTO source (id, person, data) VALUES (?, ?, ?)",
                (source.id, source.person, source.model_dump_json()),
            )
        return source

    def sources(self, person_id: str) -> list[Source]:
        rows = self._all("SELECT data FROM source WHERE person = ? ORDER BY rowid", person_id)
        return [Source.model_validate_json(row["data"]) for row in rows]

    def delete_source(self, person_id: str, source_id: str) -> None:
        with self._write() as db:
            db.execute("DELETE FROM source WHERE person = ? AND id = ?", (person_id, source_id))

    # --- applications ---

    def save_application(self, app: Application) -> None:
        app.updated = now()
        with self._write() as db:
            db.execute(
                "INSERT INTO application (id, person, data, updated) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET data = excluded.data, updated = excluded.updated",
                (app.id, app.person, app.model_dump_json(), app.updated),
            )

    def application(self, app_id: str) -> Application | None:
        row = self._one("SELECT data FROM application WHERE id = ?", app_id)
        return Application.model_validate_json(row["data"]) if row else None

    def applications(self, person_id: str) -> list[Application]:
        rows = self._all(
            "SELECT data FROM application WHERE person = ? ORDER BY rowid DESC", person_id
        )
        return [Application.model_validate_json(row["data"]) for row in rows]

    def delete_application(self, app_id: str) -> None:
        with self._write() as db:
            db.execute("DELETE FROM application WHERE id = ?", (app_id,))

    # --- undo ---

    def remember(self, app_id: str, doc: str, data: str) -> None:
        with self._write() as db:
            db.execute(
                "INSERT INTO history (application, doc, data) VALUES (?, ?, ?)", (app_id, doc, data)
            )
            db.execute(
                "DELETE FROM history WHERE application = ? AND doc = ? AND n NOT IN "
                "(SELECT n FROM history WHERE application = ? AND doc = ? ORDER BY n DESC LIMIT 50)",
                (app_id, doc, app_id, doc),
            )

    def recall(self, app_id: str, doc: str) -> str | None:
        with self._write() as db:
            row = db.execute(
                "DELETE FROM history WHERE n = (SELECT MAX(n) FROM history "
                "WHERE application = ? AND doc = ?) RETURNING data",
                (app_id, doc),
            ).fetchone()
        return row["data"] if row else None

    def undo_depth(self, app_id: str, doc: str) -> int:
        row = self._one(
            "SELECT COUNT(*) AS n FROM history WHERE application = ? AND doc = ?", app_id, doc
        )
        return row["n"] if row else 0

    # --- files: certificates to attach, and copies of what was sent ---

    def add_file(
        self, person_id: str, role: str, name: str, content: bytes, app_id: str | None = None
    ) -> str:
        file_id = new_key()
        with self._write() as db:
            db.execute(
                "INSERT INTO file VALUES (?, ?, ?, ?, ?, ?, ?)",
                (file_id, person_id, app_id, role, name, content, now()),
            )
        return file_id

    def files(self, person_id: str, role: str, app_id: str | None = None) -> list[dict[str, Any]]:
        rows = self._all(
            "SELECT id, name, LENGTH(content) AS size, created FROM file "
            "WHERE person = ? AND role = ? AND application IS ? ORDER BY rowid",
            person_id,
            role,
            app_id,
        )
        return [dict(row) for row in rows]

    def file(self, file_id: str) -> tuple[str, str, bytes] | None:
        row = self._one("SELECT person, name, content FROM file WHERE id = ?", file_id)
        return (row["person"], row["name"], row["content"]) if row else None

    def delete_file(self, file_id: str) -> None:
        with self._write() as db:
            db.execute("DELETE FROM file WHERE id = ?", (file_id,))

    # --- settings and usage ---

    def setting(self, key: str) -> Any:
        row = self._one("SELECT value FROM setting WHERE key = ?", key)
        return json.loads(row["value"]) if row else None

    def set_setting(self, key: str, value: Any) -> None:
        with self._write() as db:
            db.execute(
                "INSERT INTO setting VALUES (?, ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )

    def log_usage(
        self, task: str, model: str, tokens_in: int, tokens_out: int, cost: float | None
    ) -> None:
        with self._write() as db:
            db.execute(
                "INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?)",
                (now(), task, model, tokens_in, tokens_out, cost),
            )

    # --- journal: what happened, for finding out later why ---

    def note(self, what: str, data: Any, person_id: str = "", app_id: str = "") -> None:
        """Goes with the person or the application it is about when that is deleted."""
        with self._write() as db:
            db.execute(
                "INSERT INTO journal (at, person, application, what, data) "
                "SELECT ?, (SELECT id FROM person WHERE id = ?), "
                "(SELECT id FROM application WHERE id = ?), ?, ?",
                (now(), person_id, app_id, what, json.dumps(data, ensure_ascii=False)),
            )
            db.execute(
                "DELETE FROM journal WHERE n <= (SELECT MAX(n) FROM journal) - ?", (JOURNAL,)
            )

    def journal(self, person_id: str) -> list[dict[str, Any]]:
        rows = self._all(
            "SELECT at, application, what, data FROM journal WHERE person = ? ORDER BY n", person_id
        )
        return [dict(row) | {"data": json.loads(row["data"])} for row in rows]

    def versions(self, app_id: str) -> list[dict[str, Any]]:
        rows = self._all("SELECT doc, data FROM history WHERE application = ? ORDER BY n", app_id)
        return [{"doc": row["doc"], **json.loads(row["data"])} for row in rows]

    def usage(self) -> dict[str, Any]:
        row = self._one(
            "SELECT COUNT(*) AS calls, COALESCE(SUM(tokens_in), 0) AS tokens_in, "
            "COALESCE(SUM(tokens_out), 0) AS tokens_out, "
            # Some providers do not say what a call cost, and half a sum is a wrong one.
            "CASE WHEN COUNT(cost) = COUNT(*) THEN SUM(cost) END AS cost FROM usage"
        )
        return dict(row) if row else {}
