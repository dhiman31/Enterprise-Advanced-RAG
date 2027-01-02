"""Regression tests: Psycopg 3 executemany belongs to Cursor, not Connection."""
from contextlib import contextmanager

from app import chat_store, sparse_store


class _Result:
    def __init__(self, row=None):
        self._row = row

    def fetchone(self):
        return self._row


class _Cursor:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def executemany(self, query, rows):
        self.connection.batch_calls.append((query, list(rows)))


class _Connection:
    """Minimal Psycopg-like fake: deliberately has no connection.executemany."""

    def __init__(self, select_row=None):
        self.select_row = select_row
        self.execute_calls = []
        self.batch_calls = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def execute(self, query, params=None):
        self.execute_calls.append((query, params))
        return _Result(self.select_row)

    def cursor(self):
        return _Cursor(self)


@contextmanager
def _connection_context(connection):
    yield connection


def test_sparse_index_uses_cursor_executemany(monkeypatch):
    connection = _Connection()
    monkeypatch.setattr(
        sparse_store, "get_connection", lambda: _connection_context(connection)
    )

    count = sparse_store.index_document_chunks(
        document_id="doc-1",
        tenant_id="tenant-1",
        allowed_roles=["employee"],
        filename="sample.py",
        file_type="py",
        chunks=[
            {"chunk_id": "chunk-1", "chunk_type": "code", "text": "def hello(): pass"}
        ],
    )

    assert count == 1
    assert len(connection.batch_calls) == 1
    assert len(connection.batch_calls[0][1]) == 1
    assert "INSERT INTO sparse_chunks" in connection.batch_calls[0][0]


def test_chat_turn_uses_cursor_executemany(monkeypatch):
    connection = _Connection(select_row={"exists": 1})
    monkeypatch.setattr(
        chat_store, "get_connection", lambda: _connection_context(connection)
    )

    chat_store.save_chat_turn(
        session_id="session-1",
        user_id="user-1",
        tenant_id="tenant-1",
        question="How does authentication work?",
        answer="The middleware verifies the token.",
    )

    assert len(connection.batch_calls) == 1
    inserted_rows = connection.batch_calls[0][1]
    assert len(inserted_rows) == 2
    assert [row[4] for row in inserted_rows] == ["user", "assistant"]
    assert "INSERT INTO chat_messages" in connection.batch_calls[0][0]
