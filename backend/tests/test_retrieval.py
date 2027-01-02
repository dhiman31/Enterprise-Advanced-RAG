from __future__ import annotations

from app import database, retrieval
from app.chunker import DocumentChunk


def test_retrieval_rejects_empty_query():
    try:
        retrieval.retrieve_context("   ", "tenant-a", "employee")
    except ValueError as exc:
        assert "empty" in str(exc).lower()
    else:
        raise AssertionError("Expected ValueError for an empty query")


def test_retrieval_rejects_invalid_top_k():
    try:
        retrieval.retrieve_context("policy", "tenant-a", "employee", top_k=50)
    except ValueError as exc:
        assert "top_k" in str(exc)
    else:
        raise AssertionError("Expected ValueError for invalid top_k")


def test_get_parent_chunks_and_chunk_lookup_are_tenant_and_role_scoped(postgres_schema):
    database.initialize_database()

    tenant_id = "tenant-a"
    user_id = "admin-a"
    document_id = "doc-a"
    parent_id = "parent-a"
    child_id = "child-a"

    database.create_tenant_and_admin(
        tenant_id=tenant_id,
        tenant_name="Acme",
        slug="acme",
        user_id=user_id,
        email="admin@acme.test",
        full_name="Admin",
        password_hash="hash",
    )

    document = {
        "id": document_id,
        "tenant_id": tenant_id,
        "tenant_name": "Acme",
        "uploaded_by": user_id,
        "allowed_roles": ["employee"],
        "filename": "handbook.pdf",
        "file_type": "pdf",
        "storage_path": "tenants/tenant-a/documents/doc-a/original.pdf",
        "storage_provider": "r2",
        "size_bytes": 100,
        "character_count": 100,
        "page_count": 1,
        "chunking_strategy": "recursive_parent_child",
        "checksum_sha256": "abc",
        "status": "processed",
    }
    chunks = [
        DocumentChunk(parent_id, "Full page text", "pdf_parent", metadata={"page_number": 1}),
        DocumentChunk(child_id, "Child text", "pdf_child", parent_id=parent_id,
                      metadata={"page_number": 1, "child_number": 1}),
    ]
    database.save_document_and_chunks(document, chunks)

    parents = database.get_parent_chunks([child_id], tenant_id, "employee", document_id)
    assert len(parents) == 1
    assert parents[0]["id"] == parent_id
    assert parents[0]["matched_child_ids"] == [child_id]

    visible_chunks = database.get_chunks_by_ids([child_id], tenant_id, "employee")
    assert len(visible_chunks) == 1
    assert visible_chunks[0]["text"] == "Child text"

    assert database.get_parent_chunks([child_id], "tenant-b", "employee", document_id) == []
    assert database.get_chunks_by_ids([child_id], "tenant-b", "employee") == []
    assert database.get_parent_chunks([child_id], tenant_id, "finance", document_id) == []
    assert database.get_chunks_by_ids([child_id], tenant_id, "finance") == []
