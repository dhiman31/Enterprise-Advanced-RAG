"""PostgreSQL full-text sparse retrieval with tenant and role filtering."""
from __future__ import annotations

import json
import re

from app.db import get_connection

TOKEN_RE = re.compile(r"[A-Za-z0-9_]+", re.UNICODE)


def _query_tokens(query: str) -> list[str]:
    return list(dict.fromkeys(token.lower() for token in TOKEN_RE.findall(query) if len(token) > 1))[:24]


def _fts_query(query: str) -> str:
    """Return a sanitized OR query; retained as a small, directly testable helper."""
    return " OR ".join(f'"{token}"' for token in _query_tokens(query))


def _postgres_tsquery(query: str) -> str:
    """Build a safe prefix-OR tsquery from alphanumeric tokens only."""
    return " | ".join(f"{token}:*" for token in _query_tokens(query))


def initialize_sparse_store() -> None:
    """Create the sparse index table and its GIN/scope indexes in Neon."""
    with get_connection() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS sparse_chunks (
                chunk_id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                allowed_roles JSONB NOT NULL,
                filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                chunk_type TEXT NOT NULL,
                parent_id TEXT,
                metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                text TEXT NOT NULL,
                search_vector TSVECTOR GENERATED ALWAYS AS (
                    to_tsvector('simple'::regconfig, coalesce(text, ''))
                ) STORED
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_sparse_chunks_search "
            "ON sparse_chunks USING GIN (search_vector)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_sparse_chunks_tenant_document "
            "ON sparse_chunks (tenant_id, document_id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_sparse_chunks_roles "
            "ON sparse_chunks USING GIN (allowed_roles)"
        )


def index_document_chunks(
    *, document_id, tenant_id, allowed_roles, filename, file_type, chunks
) -> int:
    """Replace one document's sparse entries atomically."""
    rows = []
    serialized_roles = json.dumps(sorted(set(allowed_roles)))

    for chunk in chunks:
        getter = (
            (lambda key, default=None: getattr(chunk, key, default))
            if not isinstance(chunk, dict)
            else chunk.get
        )
        chunk_type = getter("chunk_type", "")
        if chunk_type == "pdf_parent":
            continue
        text = getter("text", "")
        if not text or not text.strip():
            continue
        rows.append(
            (
                str(getter("chunk_id", "")), document_id, tenant_id, serialized_roles,
                filename, file_type, chunk_type, getter("parent_id"),
                json.dumps(getter("metadata", {}) or {}, ensure_ascii=False), text,
            )
        )

    with get_connection() as connection:
        connection.execute(
            "DELETE FROM sparse_chunks WHERE document_id = %s AND tenant_id = %s",
            (document_id, tenant_id),
        )
        if rows:
            # Psycopg 3 exposes executemany() on Cursor, not Connection.
            with connection.cursor() as cursor:
                cursor.executemany(
                    """INSERT INTO sparse_chunks (
                        chunk_id, document_id, tenant_id, allowed_roles, filename,
                        file_type, chunk_type, parent_id, metadata, text
                    ) VALUES (
                        %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s::jsonb, %s
                    )""",
                    rows,
                )
    return len(rows)


def delete_document_chunks(document_id: str, tenant_id: str) -> int:
    """Delete only the sparse entries belonging to the supplied tenant/document."""
    with get_connection() as connection:
        cursor = connection.execute(
            "DELETE FROM sparse_chunks WHERE document_id = %s AND tenant_id = %s",
            (document_id, tenant_id),
        )
        return cursor.rowcount


def sparse_search(query: str, tenant_id: str, role: str, limit: int = 30) -> list[dict]:
    if limit < 1:
        raise ValueError("limit must be positive")
    parsed_query = _postgres_tsquery(query)
    if not parsed_query:
        return []

    role_clause = "" if role == "admin" else "AND s.allowed_roles @> jsonb_build_array(%s)"
    parameters: tuple = (parsed_query, parsed_query, tenant_id)
    if role != "admin":
        parameters += (role,)
    parameters += (limit,)

    with get_connection() as connection:
        rows = connection.execute(
            f"""SELECT s.chunk_id, s.document_id, s.filename, s.file_type,
                       s.chunk_type, s.parent_id, s.metadata, s.text,
                       ts_rank_cd(s.search_vector, to_tsquery('simple'::regconfig, %s))
                           AS sparse_score
                FROM sparse_chunks AS s
                WHERE s.search_vector @@ to_tsquery('simple'::regconfig, %s)
                  AND s.tenant_id = %s
                  {role_clause}
                ORDER BY sparse_score DESC, s.chunk_id ASC
                LIMIT %s""",
            parameters,
        ).fetchall()
    return rows


def rebuild_from_qdrant_payloads(payloads) -> int:
    """Rebuild sparse entries from Qdrant payloads (used by recovery tooling)."""
    initialize_sparse_store()
    grouped = {}
    for payload in payloads:
        if not payload or payload.get("chunk_type") == "pdf_parent":
            continue
        key = (str(payload.get("document_id", "")), str(payload.get("tenant_id", "")))
        if all(key):
            grouped.setdefault(key, []).append(payload)

    count = 0
    for (document_id, tenant_id), items in grouped.items():
        first = items[0]
        count += index_document_chunks(
            document_id=document_id,
            tenant_id=tenant_id,
            allowed_roles=list(first.get("allowed_roles") or []),
            filename=str(first.get("filename") or "unknown"),
            file_type=str(first.get("file_type") or ""),
            chunks=items,
        )
    return count
