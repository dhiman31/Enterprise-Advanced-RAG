"""Small SQLite-backed, user- and tenant-scoped conversation store."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

BASE_DIR = Path(__file__).resolve().parent.parent
CHAT_DB_PATH = Path(os.getenv("CHAT_DB_PATH", BASE_DIR / "storage" / "chat_history.sqlite3"))


def _connect() -> sqlite3.Connection:
    CHAT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(CHAT_DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_chat_database() -> None:
    with _connect() as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS chat_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner
            ON chat_sessions(user_id, tenant_id, updated_at);

            CREATE TABLE IF NOT EXISTS chat_messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_chat_messages_session
            ON chat_messages(session_id, created_at);
            """
        )


def create_chat_session(user_id: str, tenant_id: str, first_message: str) -> str:
    session_id = str(uuid4())
    now = datetime.now(timezone.utc).isoformat()
    title = " ".join(first_message.split())[:80] or "New conversation"
    with _connect() as connection:
        connection.execute(
            """INSERT INTO chat_sessions (id, user_id, tenant_id, title, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (session_id, user_id, tenant_id, title, now, now),
        )
    return session_id


def session_belongs_to_user(session_id: str, user_id: str, tenant_id: str) -> bool:
    with _connect() as connection:
        row = connection.execute(
            """SELECT 1 FROM chat_sessions
               WHERE id = ? AND user_id = ? AND tenant_id = ?""",
            (session_id, user_id, tenant_id),
        ).fetchone()
    return row is not None


def get_chat_history(
    session_id: str, user_id: str, tenant_id: str, limit: int = 10
) -> list[dict[str, str]]:
    with _connect() as connection:
        rows = connection.execute(
            """SELECT role, content FROM chat_messages
               WHERE session_id = ? AND user_id = ? AND tenant_id = ?
               ORDER BY created_at DESC LIMIT ?""",
            (session_id, user_id, tenant_id, limit),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def save_chat_turn(
    session_id: str,
    user_id: str,
    tenant_id: str,
    question: str,
    answer: str,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as connection:
        session = connection.execute(
            """SELECT 1 FROM chat_sessions
               WHERE id = ? AND user_id = ? AND tenant_id = ?""",
            (session_id, user_id, tenant_id),
        ).fetchone()
        if session is None:
            raise ValueError("Chat session not found.")

        connection.executemany(
            """INSERT INTO chat_messages
               (id, session_id, user_id, tenant_id, role, content, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (str(uuid4()), session_id, user_id, tenant_id, "user", question, now),
                (str(uuid4()), session_id, user_id, tenant_id, "assistant", answer, now),
            ],
        )
        connection.execute(
            "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
            (now, session_id),
        )


def list_chat_sessions(user_id: str, tenant_id: str, limit: int = 50) -> list[dict]:
    with _connect() as connection:
        rows = connection.execute(
            """SELECT id, title, created_at, updated_at FROM chat_sessions
               WHERE user_id = ? AND tenant_id = ?
               ORDER BY updated_at DESC LIMIT ?""",
            (user_id, tenant_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def get_chat_session_messages(session_id: str, user_id: str, tenant_id: str) -> list[dict]:
    if not session_belongs_to_user(session_id, user_id, tenant_id):
        raise ValueError("Chat session not found.")
    with _connect() as connection:
        rows = connection.execute(
            """SELECT role, content, created_at FROM chat_messages
               WHERE session_id = ? AND user_id = ? AND tenant_id = ?
               ORDER BY created_at""",
            (session_id, user_id, tenant_id),
        ).fetchall()
    return [dict(row) for row in rows]
