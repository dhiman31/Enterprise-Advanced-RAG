"""Small SQLite persistence layer for documents and their chunks."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.chunker import DocumentChunk


BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_PATH = BASE_DIR / "storage" / "enterprise_rag.db"


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Open a database connection and commit or roll back one transaction."""
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    """Create the document and chunk tables if they do not exist."""
    with get_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                storage_path TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                character_count INTEGER NOT NULL,
                page_count INTEGER,
                chunking_strategy TEXT NOT NULL,
                checksum_sha256 TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'processed',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS chunks (
                id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL,
                chunk_index INTEGER NOT NULL,
                chunk_type TEXT NOT NULL,
                parent_id TEXT,
                text TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (document_id)
                    REFERENCES documents(id) ON DELETE CASCADE,
                FOREIGN KEY (parent_id)
                    REFERENCES chunks(id) ON DELETE CASCADE,
                UNIQUE (document_id, chunk_index)
            );

            CREATE INDEX IF NOT EXISTS idx_chunks_document_id
                ON chunks(document_id);

            CREATE INDEX IF NOT EXISTS idx_chunks_parent_id
                ON chunks(parent_id);

            CREATE INDEX IF NOT EXISTS idx_documents_checksum
                ON documents(checksum_sha256);
            """
        )


def save_document_and_chunks(document: dict, chunks: list[DocumentChunk]) -> None:
    """Save a document and all its chunks in one database transaction."""
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO documents (
                id, filename, file_type, storage_path, size_bytes,
                character_count, page_count, chunking_strategy,
                checksum_sha256, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                document["id"],
                document["filename"],
                document["file_type"],
                document["storage_path"],
                document["size_bytes"],
                document["character_count"],
                document["page_count"],
                document["chunking_strategy"],
                document["checksum_sha256"],
                document.get("status", "processed"),
            ),
        )

        # The PDF chunker creates each parent before its children, so the
        # self-referencing parent_id foreign key can be inserted safely.
        for chunk_index, chunk in enumerate(chunks):
            connection.execute(
                """
                INSERT INTO chunks (
                    id, document_id, chunk_index, chunk_type,
                    parent_id, text, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk.chunk_id,
                    document["id"],
                    chunk_index,
                    chunk.chunk_type,
                    chunk.parent_id,
                    chunk.text,
                    json.dumps(chunk.metadata, ensure_ascii=False),
                ),
            )


def list_documents() -> list[dict]:
    """Return document metadata without loading the full document text."""
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT id, filename, file_type, size_bytes, character_count,
                   page_count, chunking_strategy, checksum_sha256, status, created_at
            FROM documents
            ORDER BY created_at DESC, id DESC
            """
        ).fetchall()

    return [dict(row) for row in rows]


def get_document(document_id: str) -> dict | None:
    """Return one document's metadata, or None when it does not exist."""
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM documents WHERE id = ?",
            (document_id,),
        ).fetchone()

    return dict(row) if row else None


def get_document_chunks(document_id: str) -> list[dict]:
    """Return a document's chunks in their original creation order."""
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT id, document_id, chunk_index, chunk_type,
                   parent_id, text, metadata_json, created_at
            FROM chunks
            WHERE document_id = ?
            ORDER BY chunk_index
            """,
            (document_id,),
        ).fetchall()

    result = []
    for row in rows:
        chunk = dict(row)
        chunk["metadata"] = json.loads(chunk.pop("metadata_json"))
        result.append(chunk)

    return result
