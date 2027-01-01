"""SQLite persistence for tenants, users, documents and chunks."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.chunker import DocumentChunk

BASE_DIR = Path(__file__).resolve().parent.parent
DATABASE_PATH = BASE_DIR / "storage" / "enterprise_rag.db"
LEGACY_TENANT_ID = "00000000-0000-4000-8000-000000000001"
LEGACY_TENANT_NAME = "Legacy Local Tenant"


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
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


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}


def initialize_database() -> None:
    """Create tables and safely add tenant fields to an earlier local database."""
    with get_connection() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS tenants (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                slug TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_users_tenant_id ON users(tenant_id);
            """
        )

        # Additive migration for databases created before multi-tenancy.
        document_columns = _columns(connection, "documents") if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='documents'"
        ).fetchone() else set()
        if not document_columns:
            connection.executescript(
                """
                CREATE TABLE documents (
                    id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    tenant_name TEXT NOT NULL,
                    uploaded_by TEXT,
                    allowed_roles_json TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    storage_path TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    character_count INTEGER NOT NULL,
                    page_count INTEGER,
                    chunking_strategy TEXT NOT NULL,
                    checksum_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'processed',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (tenant_id) REFERENCES tenants(id),
                    FOREIGN KEY (uploaded_by) REFERENCES users(id)
                );
                """
            )
        else:
            additions = {
                "tenant_id": "TEXT",
                "tenant_name": "TEXT",
                "uploaded_by": "TEXT",
                "allowed_roles_json": "TEXT",
            }
            for name, sql_type in additions.items():
                if name not in document_columns:
                    connection.execute(f"ALTER TABLE documents ADD COLUMN {name} {sql_type}")

        chunk_columns = _columns(connection, "chunks") if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='chunks'"
        ).fetchone() else set()
        if not chunk_columns:
            connection.executescript(
                """
                CREATE TABLE chunks (
                    id TEXT PRIMARY KEY,
                    document_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    tenant_name TEXT NOT NULL,
                    allowed_roles_json TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    chunk_type TEXT NOT NULL,
                    parent_id TEXT,
                    text TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (document_id) REFERENCES documents(id) ON DELETE CASCADE,
                    FOREIGN KEY (parent_id) REFERENCES chunks(id) ON DELETE CASCADE,
                    FOREIGN KEY (tenant_id) REFERENCES tenants(id),
                    UNIQUE (document_id, chunk_index)
                );
                """
            )
        else:
            additions = {
                "tenant_id": "TEXT",
                "tenant_name": "TEXT",
                "allowed_roles_json": "TEXT",
            }
            for name, sql_type in additions.items():
                if name not in chunk_columns:
                    connection.execute(f"ALTER TABLE chunks ADD COLUMN {name} {sql_type}")

        # Existing local data is quarantined in an admin-only legacy tenant.
        connection.execute(
            "INSERT OR IGNORE INTO tenants (id, name, slug) VALUES (?, ?, ?)",
            (LEGACY_TENANT_ID, LEGACY_TENANT_NAME, "legacy-local"),
        )
        connection.execute(
            """UPDATE documents
               SET tenant_id = COALESCE(tenant_id, ?),
                   tenant_name = COALESCE(tenant_name, ?),
                   allowed_roles_json = COALESCE(allowed_roles_json, '["admin"]')""",
            (LEGACY_TENANT_ID, LEGACY_TENANT_NAME),
        )
        connection.execute(
            """UPDATE chunks
               SET tenant_id = COALESCE(tenant_id, (SELECT tenant_id FROM documents WHERE documents.id=chunks.document_id)),
                   tenant_name = COALESCE(tenant_name, (SELECT tenant_name FROM documents WHERE documents.id=chunks.document_id)),
                   allowed_roles_json = COALESCE(allowed_roles_json, (SELECT allowed_roles_json FROM documents WHERE documents.id=chunks.document_id), '["admin"]')"""
        )

        connection.executescript(
            """
            CREATE INDEX IF NOT EXISTS idx_documents_tenant_id ON documents(tenant_id);
            CREATE INDEX IF NOT EXISTS idx_documents_checksum ON documents(tenant_id, checksum_sha256);
            CREATE INDEX IF NOT EXISTS idx_chunks_document_id ON chunks(tenant_id, document_id);
            CREATE INDEX IF NOT EXISTS idx_chunks_parent_id ON chunks(tenant_id, parent_id);
            """
        )


def create_tenant_and_admin(
    tenant_id: str, tenant_name: str, slug: str, user_id: str,
    email: str, full_name: str, password_hash: str,
) -> dict:
    with get_connection() as connection:
        connection.execute(
            "INSERT INTO tenants (id, name, slug) VALUES (?, ?, ?)",
            (tenant_id, tenant_name, slug),
        )
        connection.execute(
            """INSERT INTO users (id, tenant_id, email, full_name, password_hash, role)
               VALUES (?, ?, ?, ?, ?, 'admin')""",
            (user_id, tenant_id, email.lower(), full_name, password_hash),
        )
    return {"id": tenant_id, "name": tenant_name, "slug": slug}


def create_user(user_id: str, tenant_id: str, email: str, full_name: str,
                password_hash: str, role: str) -> dict:
    with get_connection() as connection:
        connection.execute(
            """INSERT INTO users (id, tenant_id, email, full_name, password_hash, role)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, tenant_id, email.lower(), full_name, password_hash, role),
        )
    return get_user_by_id(user_id)  # type: ignore[return-value]


def get_user_by_email(email: str) -> dict | None:
    with get_connection() as connection:
        row = connection.execute(
            """SELECT u.*, t.name AS tenant_name FROM users u
               JOIN tenants t ON t.id=u.tenant_id WHERE lower(u.email)=lower(?)""",
            (email,),
        ).fetchone()
    return dict(row) if row else None


def get_user_by_id(user_id: str) -> dict | None:
    with get_connection() as connection:
        row = connection.execute(
            """SELECT u.*, t.name AS tenant_name FROM users u
               JOIN tenants t ON t.id=u.tenant_id WHERE u.id=?""",
            (user_id,),
        ).fetchone()
    return dict(row) if row else None


def get_tenant_by_slug(slug: str) -> dict | None:
    with get_connection() as connection:
        row = connection.execute("SELECT * FROM tenants WHERE slug=?", (slug,)).fetchone()
    return dict(row) if row else None


def _role_clause(role: str, column: str = "allowed_roles_json") -> tuple[str, tuple]:
    if role == "admin":
        return "1=1", ()
    return f"EXISTS (SELECT 1 FROM json_each({column}) WHERE value = ?)", (role,)


def save_document_and_chunks(document: dict, chunks: list[DocumentChunk]) -> None:
    with get_connection() as connection:
        connection.execute(
            """INSERT INTO documents (
                id, tenant_id, tenant_name, uploaded_by, allowed_roles_json,
                filename, file_type, storage_path, size_bytes, character_count,
                page_count, chunking_strategy, checksum_sha256, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (document["id"], document["tenant_id"], document["tenant_name"],
             document["uploaded_by"], json.dumps(document["allowed_roles"]),
             document["filename"], document["file_type"], document["storage_path"],
             document["size_bytes"], document["character_count"], document["page_count"],
             document["chunking_strategy"], document["checksum_sha256"],
             document.get("status", "processed")),
        )
        for index, chunk in enumerate(chunks):
            connection.execute(
                """INSERT INTO chunks (
                    id, document_id, tenant_id, tenant_name, allowed_roles_json,
                    chunk_index, chunk_type, parent_id, text, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (chunk.chunk_id, document["id"], document["tenant_id"],
                 document["tenant_name"], json.dumps(document["allowed_roles"]),
                 index, chunk.chunk_type, chunk.parent_id, chunk.text,
                 json.dumps(chunk.metadata, ensure_ascii=False)),
            )


def list_documents(tenant_id: str, role: str) -> list[dict]:
    clause, params = _role_clause(role)
    with get_connection() as connection:
        rows = connection.execute(
            f"""SELECT id, tenant_id, tenant_name, filename, file_type, size_bytes,
                       character_count, page_count, chunking_strategy, status, created_at,
                       json_extract(allowed_roles_json, '$') AS allowed_roles
                FROM documents WHERE tenant_id=? AND ({clause})
                ORDER BY created_at DESC, id DESC""",
            (tenant_id, *params),
        ).fetchall()
    result = [dict(row) for row in rows]
    for item in result:
        item["allowed_roles"] = json.loads(item["allowed_roles"])
    return result


def get_document(document_id: str, tenant_id: str, role: str) -> dict | None:
    clause, params = _role_clause(role)
    with get_connection() as connection:
        row = connection.execute(
            f"SELECT * FROM documents WHERE id=? AND tenant_id=? AND ({clause})",
            (document_id, tenant_id, *params),
        ).fetchone()
    if not row:
        return None
    result = dict(row)
    result["allowed_roles"] = json.loads(result.pop("allowed_roles_json"))
    return result


def get_document_chunks(document_id: str, tenant_id: str, role: str) -> list[dict]:
    clause, params = _role_clause(role)
    with get_connection() as connection:
        rows = connection.execute(
            f"""SELECT * FROM chunks WHERE document_id=? AND tenant_id=? AND ({clause})
                ORDER BY chunk_index""",
            (document_id, tenant_id, *params),
        ).fetchall()
    result = []
    for row in rows:
        chunk = dict(row)
        chunk["metadata"] = json.loads(chunk.pop("metadata_json"))
        chunk["allowed_roles"] = json.loads(chunk.pop("allowed_roles_json"))
        result.append(chunk)
    return result


def get_parent_chunks(
    child_ids: list[str], tenant_id: str, role: str, document_id: str
) -> list[dict]:
    """Fetch authorized parent chunks and the exact matched child IDs."""
    if not child_ids:
        return []
    parent_clause, parent_params = _role_clause(role, "p.allowed_roles_json")
    child_clause, child_params = _role_clause(role, "c.allowed_roles_json")
    document_clause, document_params = _role_clause(role, "d.allowed_roles_json")
    placeholders = ",".join("?" for _ in child_ids)
    with get_connection() as connection:
        rows = connection.execute(
            f"""SELECT p.*, GROUP_CONCAT(DISTINCT c.id) AS matched_child_ids
                FROM chunks c
                JOIN chunks p ON p.id = c.parent_id
                JOIN documents d ON d.id = p.document_id
                WHERE c.id IN ({placeholders})
                  AND c.tenant_id = ? AND p.tenant_id = ? AND d.tenant_id = ?
                  AND c.document_id = ? AND p.document_id = ?
                  AND ({child_clause}) AND ({parent_clause}) AND ({document_clause})
                GROUP BY p.id
                ORDER BY p.chunk_index""",
            (*child_ids, tenant_id, tenant_id, tenant_id, document_id, document_id,
             *child_params, *parent_params, *document_params),
        ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json"))
        item["allowed_roles"] = json.loads(item.pop("allowed_roles_json"))
        raw_child_ids = item.pop("matched_child_ids") or ""
        item["matched_child_ids"] = raw_child_ids.split(",") if raw_child_ids else []
        result.append(item)
    return result


def get_chunks_by_ids(chunk_ids: list[str], tenant_id: str, role: str) -> list[dict]:
    """Fetch only authorized, current chunk records for a set of IDs."""
    if not chunk_ids:
        return []

    chunk_clause, chunk_params = _role_clause(role, "c.allowed_roles_json")
    document_clause, document_params = _role_clause(role, "d.allowed_roles_json")
    placeholders = ",".join("?" for _ in chunk_ids)

    with get_connection() as connection:
        rows = connection.execute(
            f"""SELECT c.*, d.filename, d.file_type
                FROM chunks c
                JOIN documents d ON d.id = c.document_id
                WHERE c.id IN ({placeholders})
                  AND c.tenant_id = ? AND d.tenant_id = ?
                  AND ({chunk_clause}) AND ({document_clause})
                ORDER BY c.chunk_index""",
            (*chunk_ids, tenant_id, tenant_id, *chunk_params, *document_params),
        ).fetchall()

    result = []
    for row in rows:
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json"))
        item["allowed_roles"] = json.loads(item.pop("allowed_roles_json"))
        result.append(item)
    return result


def delete_document(document_id: str, tenant_id: str) -> dict | None:
    with get_connection() as connection:
        row = connection.execute(
            "SELECT * FROM documents WHERE id=? AND tenant_id=?", (document_id, tenant_id)
        ).fetchone()
        if not row:
            return None
        document = dict(row)
        connection.execute("DELETE FROM documents WHERE id=? AND tenant_id=?", (document_id, tenant_id))
    return document
