"""SQLite FTS5 sparse index with tenant and role filtering."""
from __future__ import annotations
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SPARSE_DB_PATH = BASE_DIR / "storage" / "sparse_index.sqlite3"
TOKEN_RE = re.compile(r"[A-Za-z0-9_]+", re.UNICODE)

@contextmanager
def _connect():
    """Yield a SQLite connection and always close its file handle.

    sqlite3.Connection's context manager commits/rolls back transactions; it
    does NOT close the connection. Explicitly closing matters on Windows,
    where TemporaryDirectory cleanup can fail while SQLite still has a handle.
    """
    SPARSE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(SPARSE_DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=30000")
    try:
        with db:
            yield db
    finally:
        db.close()

def initialize_sparse_store():
    with _connect() as db:
        db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
            text, chunk_id UNINDEXED, document_id UNINDEXED, tenant_id UNINDEXED,
            allowed_roles UNINDEXED, filename UNINDEXED, file_type UNINDEXED,
            chunk_type UNINDEXED, parent_id UNINDEXED, metadata_json UNINDEXED,
            tokenize='unicode61 remove_diacritics 2')""")

def index_document_chunks(*, document_id, tenant_id, allowed_roles, filename, file_type, chunks):
    initialize_sparse_store()
    role_blob = "|" + "|".join(sorted(set(allowed_roles))) + "|"
    rows = []
    for chunk in chunks:
        get = (lambda key, default=None: getattr(chunk, key, default)) if not isinstance(chunk, dict) else chunk.get
        chunk_type = get("chunk_type", "")
        if chunk_type == "pdf_parent":
            continue
        text = get("text", "")
        if not text or not text.strip():
            continue
        rows.append((text, str(get("chunk_id", "")), document_id, tenant_id, role_blob,
                     filename, file_type, chunk_type, get("parent_id"),
                     json.dumps(get("metadata", {}) or {}, ensure_ascii=False)))
    with _connect() as db:
        db.execute("DELETE FROM chunks_fts WHERE document_id=? AND tenant_id=?", (document_id, tenant_id))
        if rows:
            db.executemany("""INSERT INTO chunks_fts
                (text,chunk_id,document_id,tenant_id,allowed_roles,filename,file_type,
                 chunk_type,parent_id,metadata_json) VALUES (?,?,?,?,?,?,?,?,?,?)""", rows)
    return len(rows)

def delete_document_chunks(document_id, tenant_id):
    initialize_sparse_store()
    with _connect() as db:
        cur = db.execute("DELETE FROM chunks_fts WHERE document_id=? AND tenant_id=?",
                         (document_id, tenant_id))
        return cur.rowcount

def _fts_query(query):
    tokens = list(dict.fromkeys(t.lower() for t in TOKEN_RE.findall(query) if len(t) > 1))[:24]
    return " OR ".join('"' + t.replace('"', '""') + '"' for t in tokens)

def sparse_search(query, tenant_id, role, limit=30):
    if limit < 1:
        raise ValueError("limit must be positive")
    match = _fts_query(query)
    if not match:
        return []
    initialize_sparse_store()
    role_sql = "" if role == "admin" else "AND instr(f.allowed_roles, ?) > 0"
    params = [match, tenant_id]
    if role != "admin":
        params.append(f"|{role}|")
    params.append(limit)
    sql = f"""SELECT f.chunk_id,f.document_id,f.filename,f.file_type,f.chunk_type,
        f.parent_id,f.metadata_json,f.text,bm25(chunks_fts) AS bm25_score
        FROM chunks_fts AS f WHERE chunks_fts MATCH ? AND f.tenant_id=? {role_sql}
        ORDER BY bm25(chunks_fts) ASC LIMIT ?"""
    with _connect() as db:
        rows = db.execute(sql, params).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
        results.append(item)
    return results

def rebuild_from_qdrant_payloads(payloads):
    initialize_sparse_store()
    grouped = {}
    for payload in payloads:
        if not payload or payload.get("chunk_type") == "pdf_parent":
            continue
        key = (str(payload.get("document_id", "")), str(payload.get("tenant_id", "")))
        if all(key):
            grouped.setdefault(key, []).append(payload)
    count = 0
    for (doc_id, tenant_id), items in grouped.items():
        first = items[0]
        count += index_document_chunks(
            document_id=doc_id, tenant_id=tenant_id,
            allowed_roles=list(first.get("allowed_roles") or []),
            filename=str(first.get("filename") or "unknown"),
            file_type=str(first.get("file_type") or ""), chunks=items)
    return count
