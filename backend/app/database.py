"""Neon/PostgreSQL persistence for tenants, users, documents, and chunks."""
from __future__ import annotations

import json

from app.chunker import DocumentChunk
from app.db import get_connection


def initialize_database() -> None:
    """Create the clean PostgreSQL schema. Safe to call on application startup."""
    with get_connection() as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS tenants (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                slug TEXT NOT NULL UNIQUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )"""
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                email TEXT NOT NULL,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                CONSTRAINT uq_users_id_tenant UNIQUE (id, tenant_id)
            )"""
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email_lower ON users (lower(email))"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_users_tenant_id ON users (tenant_id)"
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                tenant_name TEXT NOT NULL,
                uploaded_by TEXT REFERENCES users(id) ON DELETE SET NULL,
                allowed_roles JSONB NOT NULL,
                filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                storage_path TEXT NOT NULL,
                storage_provider TEXT NOT NULL DEFAULT 'r2',
                size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
                character_count BIGINT NOT NULL CHECK (character_count >= 0),
                page_count INTEGER CHECK (page_count IS NULL OR page_count >= 0),
                chunking_strategy TEXT NOT NULL,
                checksum_sha256 TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'processed',
                created_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )"""
        )
        # Safe for an already-initialized Phase 1 Neon database.
        connection.execute(
            "ALTER TABLE documents ADD COLUMN IF NOT EXISTS storage_provider TEXT NOT NULL DEFAULT 'r2'"
        )
        connection.execute(
            """CREATE TABLE IF NOT EXISTS chunks (
                id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                tenant_name TEXT NOT NULL,
                allowed_roles JSONB NOT NULL,
                chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
                chunk_type TEXT NOT NULL,
                parent_id TEXT REFERENCES chunks(id) ON DELETE CASCADE,
                text TEXT NOT NULL,
                metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                CONSTRAINT uq_chunks_document_index UNIQUE (document_id, chunk_index)
            )"""
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_tenant_id ON documents (tenant_id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_checksum ON documents (tenant_id, checksum_sha256)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_documents_allowed_roles ON documents USING GIN (allowed_roles)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_chunks_document_id ON chunks (tenant_id, document_id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_chunks_parent_id ON chunks (tenant_id, parent_id)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_chunks_allowed_roles ON chunks USING GIN (allowed_roles)"
        )


def create_tenant_and_admin(
    tenant_id: str,
    tenant_name: str,
    slug: str,
    user_id: str,
    email: str,
    full_name: str,
    password_hash: str,
) -> dict:
    """Create a tenant and its admin in one transaction."""
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO tenants (id, name, slug) VALUES (%s, %s, %s)",
            (tenant_id, tenant_name, slug),
        )
        connection.execute(
            """INSERT INTO users
               (id, tenant_id, email, full_name, password_hash, role)
               VALUES (%s, %s, %s, %s, %s, 'admin')""",
            (user_id, tenant_id, email.strip().lower(), full_name, password_hash),
        )
    return {"id": tenant_id, "name": tenant_name, "slug": slug}


def create_user(
    user_id: str,
    tenant_id: str,
    email: str,
    full_name: str,
    password_hash: str,
    role: str,
) -> dict:
    with get_connection() as connection:
        connection.execute(
            """INSERT INTO users
               (id, tenant_id, email, full_name, password_hash, role)
               VALUES (%s, %s, %s, %s, %s, %s)""",
            (user_id, tenant_id, email.strip().lower(), full_name, password_hash, role),
        )
    user = get_user_by_id(user_id)
    if user is None:  # Defensive: successful INSERT must be visible after commit.
        raise RuntimeError("User was inserted but could not be read back.")
    return user


def get_user_by_email(email: str) -> dict | None:
    with get_connection() as connection:
        return connection.execute(
            """SELECT u.*, t.name AS tenant_name
               FROM users AS u
               JOIN tenants AS t ON t.id = u.tenant_id
               WHERE lower(u.email) = lower(%s)""",
            (email.strip(),),
        ).fetchone()


def get_user_by_id(user_id: str) -> dict | None:
    with get_connection() as connection:
        return connection.execute(
            """SELECT u.*, t.name AS tenant_name
               FROM users AS u
               JOIN tenants AS t ON t.id = u.tenant_id
               WHERE u.id = %s""",
            (user_id,),
        ).fetchone()


def get_tenant_by_slug(slug: str) -> dict | None:
    with get_connection() as connection:
        return connection.execute(
            "SELECT * FROM tenants WHERE slug = %s", (slug,)
        ).fetchone()


def _role_clause(role: str, column: str = "allowed_roles") -> tuple[str, tuple]:
    """Return a tenant-role-safe predicate using a JSONB array containment check."""
    if role == "admin":
        return "TRUE", ()
    # column is only supplied by this module's static SQL call sites.
    return f"{column} @> jsonb_build_array(%s)", (role,)


def save_document_and_chunks(document: dict, chunks: list[DocumentChunk]) -> None:
    """Persist document metadata and all chunks atomically in Neon."""
    with get_connection() as connection:
        connection.execute(
            """INSERT INTO documents (
                id, tenant_id, tenant_name, uploaded_by, allowed_roles,
                filename, file_type, storage_path, storage_provider, size_bytes, character_count,
                page_count, chunking_strategy, checksum_sha256, status
            ) VALUES (
                %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            )""",
            (
                document["id"], document["tenant_id"], document["tenant_name"],
                document.get("uploaded_by"), json.dumps(document["allowed_roles"]),
                document["filename"], document["file_type"], document["storage_path"],
                document.get("storage_provider", "r2"), document["size_bytes"],
                document["character_count"], document.get("page_count"),
                document["chunking_strategy"], document["checksum_sha256"],
                document.get("status", "processed"),
            ),
        )
        for index, chunk in enumerate(chunks):
            connection.execute(
                """INSERT INTO chunks (
                    id, document_id, tenant_id, tenant_name, allowed_roles,
                    chunk_index, chunk_type, parent_id, text, metadata
                ) VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s::jsonb)""",
                (
                    chunk.chunk_id, document["id"], document["tenant_id"],
                    document["tenant_name"], json.dumps(document["allowed_roles"]),
                    index, chunk.chunk_type, chunk.parent_id, chunk.text,
                    json.dumps(chunk.metadata or {}, ensure_ascii=False),
                ),
            )


def list_documents(tenant_id: str, role: str) -> list[dict]:
    clause, parameters = _role_clause(role)
    with get_connection() as connection:
        return connection.execute(
            f"""SELECT id, tenant_id, tenant_name, filename, file_type, size_bytes,
                       character_count, page_count, chunking_strategy, status,
                       created_at, allowed_roles
                FROM documents
                WHERE tenant_id = %s AND ({clause})
                ORDER BY created_at DESC, id DESC""",
            (tenant_id, *parameters),
        ).fetchall()


def get_document(document_id: str, tenant_id: str, role: str) -> dict | None:
    clause, parameters = _role_clause(role)
    with get_connection() as connection:
        return connection.execute(
            f"""SELECT * FROM documents
                WHERE id = %s AND tenant_id = %s AND ({clause})""",
            (document_id, tenant_id, *parameters),
        ).fetchone()


def get_document_chunks(document_id: str, tenant_id: str, role: str) -> list[dict]:
    clause, parameters = _role_clause(role)
    with get_connection() as connection:
        return connection.execute(
            f"""SELECT * FROM chunks
                WHERE document_id = %s AND tenant_id = %s AND ({clause})
                ORDER BY chunk_index""",
            (document_id, tenant_id, *parameters),
        ).fetchall()


def get_parent_chunks(
    child_ids: list[str], tenant_id: str, role: str, document_id: str
) -> list[dict]:
    """Fetch authorized parent chunks plus the exact child IDs that matched."""
    if not child_ids:
        return []

    parent_clause, parent_params = _role_clause(role, "p.allowed_roles")
    child_clause, child_params = _role_clause(role, "c.allowed_roles")
    document_clause, document_params = _role_clause(role, "d.allowed_roles")
    with get_connection() as connection:
        return connection.execute(
            f"""SELECT p.*, array_agg(DISTINCT c.id) AS matched_child_ids
                FROM chunks AS c
                JOIN chunks AS p ON p.id = c.parent_id
                JOIN documents AS d ON d.id = p.document_id
                WHERE c.id = ANY(%s)
                  AND c.tenant_id = %s AND p.tenant_id = %s AND d.tenant_id = %s
                  AND c.document_id = %s AND p.document_id = %s
                  AND ({child_clause}) AND ({parent_clause}) AND ({document_clause})
                GROUP BY p.id
                ORDER BY p.chunk_index""",
            (
                child_ids, tenant_id, tenant_id, tenant_id, document_id, document_id,
                *child_params, *parent_params, *document_params,
            ),
        ).fetchall()


def get_chunks_by_ids(chunk_ids: list[str], tenant_id: str, role: str) -> list[dict]:
    """Fetch candidate text only after rechecking tenant and role authorization."""
    if not chunk_ids:
        return []

    chunk_clause, chunk_params = _role_clause(role, "c.allowed_roles")
    document_clause, document_params = _role_clause(role, "d.allowed_roles")
    with get_connection() as connection:
        return connection.execute(
            f"""SELECT c.*, d.filename, d.file_type
                FROM chunks AS c
                JOIN documents AS d ON d.id = c.document_id
                WHERE c.id = ANY(%s)
                  AND c.tenant_id = %s AND d.tenant_id = %s
                  AND ({chunk_clause}) AND ({document_clause})
                ORDER BY c.chunk_index""",
            (chunk_ids, tenant_id, tenant_id, *chunk_params, *document_params),
        ).fetchall()


def delete_document(document_id: str, tenant_id: str) -> dict | None:
    """Delete a document only inside the supplied tenant; chunks cascade."""
    with get_connection() as connection:
        document = connection.execute(
            "SELECT * FROM documents WHERE id = %s AND tenant_id = %s",
            (document_id, tenant_id),
        ).fetchone()
        if document is not None:
            connection.execute(
                "DELETE FROM documents WHERE id = %s AND tenant_id = %s",
                (document_id, tenant_id),
            )
    return document
