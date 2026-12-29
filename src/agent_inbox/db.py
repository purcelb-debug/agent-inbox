"""SQLite storage for tasks. Each function opens its own connection, so it's safe to call
from FastAPI's worker threads."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from agent_inbox.models import Status, Task

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    text              TEXT    NOT NULL,
    status            TEXT    NOT NULL,
    created_at        TEXT    NOT NULL,
    repo              TEXT,
    agent             TEXT,
    forced_agent      INTEGER NOT NULL DEFAULT 0,
    router_confidence REAL,
    router_reason     TEXT,
    result            TEXT,
    citations         TEXT    NOT NULL DEFAULT '[]',
    started_at        TEXT,
    finished_at       TEXT,
    duration_s        REAL,
    turns             INTEGER,
    cost_usd          REAL,
    error             TEXT,
    command           TEXT    NOT NULL DEFAULT '[]',
    denials           TEXT    NOT NULL DEFAULT '[]',
    router_duration_s REAL,
    router_cost_usd   REAL
)
"""

# Columns added after the first version. Older databases get them on startup, so a
# database made by an earlier build keeps working.
ADDED_COLUMNS = {
    "command": "TEXT NOT NULL DEFAULT '[]'",
    "denials": "TEXT NOT NULL DEFAULT '[]'",
    "router_duration_s": "REAL",
    "router_cost_usd": "REAL",
}
JSON_FIELDS = ("citations", "command", "denials")

# The only columns update_task may change. Checking names against this list is what makes
# building the UPDATE statement from keyword arguments safe from SQL injection.
UPDATABLE = {
    "status", "agent", "forced_agent", "router_confidence", "router_reason", "result",
    "citations", "started_at", "finished_at", "duration_s", "turns", "cost_usd", "error",
    "command", "denials", "repo", "router_duration_s", "router_cost_usd",
}  # fmt: skip


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class TaskStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(SCHEMA)
            existing = {row["name"] for row in conn.execute("PRAGMA table_info(tasks)")}
            for name, definition in ADDED_COLUMNS.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE tasks ADD COLUMN {name} {definition}")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row  # rows behave like dicts: row["text"]
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def create(self, text: str, repo: str | None = None) -> Task:
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO tasks (text, status, created_at, repo) VALUES (?, ?, ?, ?)",
                (text, Status.QUEUED, now(), repo),
            )
            task_id = cursor.lastrowid
        return self.get(task_id)

    def get(self, task_id: int) -> Task | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return _to_task(row) if row else None

    def list(self) -> list[Task]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM tasks ORDER BY id DESC").fetchall()
        return [_to_task(row) for row in rows]

    def fail_interrupted(self) -> int:
        """Mark tasks left in progress by a stopped server as failed. Returns how many."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE tasks SET status = ?, error = ?, finished_at = ? WHERE status IN (?, ?)",
                (Status.FAILED, "Interrupted: the server stopped while this was running",
                 now(), Status.ROUTING, Status.RUNNING),
            )  # fmt: skip
            return cursor.rowcount

    def update(self, task_id: int, **fields) -> Task:
        unknown = set(fields) - UPDATABLE
        if unknown:
            raise ValueError(f"Can't update these fields: {sorted(unknown)}")
        for name in JSON_FIELDS:
            if name in fields:
                fields[name] = json.dumps(fields[name])
        assignments = ", ".join(f"{name} = ?" for name in fields)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE tasks SET {assignments} WHERE id = ?", (*fields.values(), task_id)
            )
        return self.get(task_id)


def _to_task(row: sqlite3.Row) -> Task:
    data = dict(row)
    for name in JSON_FIELDS:
        data[name] = json.loads(data[name])
    data["forced_agent"] = bool(data["forced_agent"])
    return Task(**data)
