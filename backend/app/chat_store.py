"""Neon/PostgreSQL conversation persistence, scoped to user and tenant."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from app.db import get_connection


def initialize_chat_database() -> None:
    """Create chat tables and indexes in the shared Neon database."""
    with get_connection() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS chat_sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                title TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                CONSTRAINT uq_chat_session_owner UNIQUE (id, user_id, tenant_id),
                FOREIGN KEY (user_id, tenant_id)
                    REFERENCES users(id, tenant_id) ON DELETE CASCADE
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS chat_messages (
                sequence_id BIGINT GENERATED ALWAYS AS IDENTITY UNIQUE,
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                FOREIGN KEY (session_id, user_id, tenant_id)
                    REFERENCES chat_sessions(id, user_id, tenant_id) ON DELETE CASCADE
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner_updated "
            "ON chat_sessions (user_id, tenant_id, updated_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_chat_messages_owner_session "
            "ON chat_messages (session_id, user_id, tenant_id, sequence_id)"
        )


def create_chat_session(user_id: str, tenant_id: str, first_message: str) -> str:
    session_id = str(uuid4())
    title = " ".join(first_message.split())[:80] or "New conversation"
    with get_connection() as connection:
        connection.execute(
            """INSERT INTO chat_sessions (id, user_id, tenant_id, title)
               VALUES (%s, %s, %s, %s)""",
            (session_id, user_id, tenant_id, title),
        )
    return session_id


def session_belongs_to_user(session_id: str, user_id: str, tenant_id: str) -> bool:
    with get_connection() as connection:
        row = connection.execute(
            """SELECT 1 FROM chat_sessions
               WHERE id = %s AND user_id = %s AND tenant_id = %s""",
            (session_id, user_id, tenant_id),
        ).fetchone()
    return row is not None


def get_chat_history(
    session_id: str, user_id: str, tenant_id: str, limit: int = 10
) -> list[dict[str, str]]:
    if limit < 1:
        raise ValueError("limit must be positive")
    with get_connection() as connection:
        rows = connection.execute(
            """SELECT role, content FROM (
                   SELECT role, content, sequence_id
                   FROM chat_messages
                   WHERE session_id = %s AND user_id = %s AND tenant_id = %s
                   ORDER BY sequence_id DESC
                   LIMIT %s
               ) AS recent
               ORDER BY sequence_id ASC""",
            (session_id, user_id, tenant_id, limit),
        ).fetchall()
    return rows


def save_chat_turn(
    session_id: str,
    user_id: str,
    tenant_id: str,
    question: str,
    answer: str,
) -> None:
    """Persist both messages and touch the session in one transaction."""
    now = datetime.now(timezone.utc)
    with get_connection() as connection:
        session = connection.execute(
            """SELECT 1 FROM chat_sessions
               WHERE id = %s AND user_id = %s AND tenant_id = %s
               FOR UPDATE""",
            (session_id, user_id, tenant_id),
        ).fetchone()
        if session is None:
            raise ValueError("Chat session not found.")

        # Psycopg 3 exposes executemany() on Cursor, not Connection.
        with connection.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO chat_messages
                   (id, session_id, user_id, tenant_id, role, content, created_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                [
                    (str(uuid4()), session_id, user_id, tenant_id, "user", question, now),
                    (str(uuid4()), session_id, user_id, tenant_id, "assistant", answer, now),
                ],
            )
        connection.execute(
            "UPDATE chat_sessions SET updated_at = %s WHERE id = %s",
            (now, session_id),
        )


def list_chat_sessions(user_id: str, tenant_id: str) -> list[dict]:
    """Return every session belonging to this user in this tenant.

    The previous 50-session cap meant older conversations silently disappeared
    from the client's history. Keep ownership filtering in SQL and return all
    session summaries; the client caches message bodies separately in IndexedDB.
    """
    with get_connection() as connection:
        return connection.execute(
            """SELECT id, title, created_at, updated_at
               FROM chat_sessions
               WHERE user_id = %s AND tenant_id = %s
               ORDER BY updated_at DESC, id DESC""",
            (user_id, tenant_id),
        ).fetchall()


def get_chat_session_messages(session_id: str, user_id: str, tenant_id: str) -> list[dict]:
    with get_connection() as connection:
        session = connection.execute(
            """SELECT 1 FROM chat_sessions
               WHERE id = %s AND user_id = %s AND tenant_id = %s""",
            (session_id, user_id, tenant_id),
        ).fetchone()
        if session is None:
            raise ValueError("Chat session not found.")

        return connection.execute(
            """SELECT id, role, content, created_at
               FROM chat_messages
               WHERE session_id = %s AND user_id = %s AND tenant_id = %s
               ORDER BY sequence_id ASC""",
            (session_id, user_id, tenant_id),
        ).fetchall()


def _save_single_chat_message(
    session_id: str,
    user_id: str,
    tenant_id: str,
    role: str,
    content: str,
) -> dict:
    """Persist one message and update its session timestamp atomically."""
    if role not in {"user", "assistant"}:
        raise ValueError("Unsupported chat message role.")
    now = datetime.now(timezone.utc)
    message_id = str(uuid4())
    with get_connection() as connection:
        session = connection.execute(
            """SELECT 1 FROM chat_sessions
               WHERE id = %s AND user_id = %s AND tenant_id = %s
               FOR UPDATE""",
            (session_id, user_id, tenant_id),
        ).fetchone()
        if session is None:
            raise ValueError("Chat session not found.")

        row = connection.execute(
            """INSERT INTO chat_messages
               (id, session_id, user_id, tenant_id, role, content, created_at)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               RETURNING id, role, content, created_at""",
            (message_id, session_id, user_id, tenant_id, role, content, now),
        ).fetchone()
        connection.execute(
            "UPDATE chat_sessions SET updated_at = %s WHERE id = %s",
            (now, session_id),
        )
    return row


def save_chat_user_message(
    session_id: str, user_id: str, tenant_id: str, question: str
) -> dict:
    """Persist the user's question before generation starts.

    This ensures an interrupted stream never loses the question itself.
    """
    return _save_single_chat_message(session_id, user_id, tenant_id, "user", question)


def save_chat_assistant_message(
    session_id: str, user_id: str, tenant_id: str, answer: str
) -> dict:
    """Persist the assistant answer only after generation completes."""
    return _save_single_chat_message(session_id, user_id, tenant_id, "assistant", answer)
