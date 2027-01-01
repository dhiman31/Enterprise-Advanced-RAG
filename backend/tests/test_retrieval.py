from app import database, retrieval
from app.chunker import DocumentChunk


def test_retrieval_deduplicates_pdf_parents_and_keeps_markdown_chunks(monkeypatch):
    tenant_id = "tenant-a"
    role = "employee"
    document_id = "doc-pdf"
    child_one = "child-one"
    child_two = "child-two"
    markdown_chunk = "markdown-one"
    parent_id = "parent-one"

    monkeypatch.setattr(retrieval, "embed_texts", lambda texts: [[0.1] * 384])

    def fake_search(query_vector, tenant_id, role, limit):
        assert tenant_id == "tenant-a"
        assert role == "employee"
        assert limit == 5
        return [
            {"id": child_one, "score": 0.93,
             "payload": {"document_id": document_id, "chunk_type": "pdf_child"}},
            {"id": child_two, "score": 0.89,
             "payload": {"document_id": document_id, "chunk_type": "pdf_child"}},
            {"id": markdown_chunk, "score": 0.84,
             "payload": {"document_id": "doc-md", "chunk_type": "markdown_section"}},
        ]

    monkeypatch.setattr(retrieval, "search_chunks", fake_search)
    monkeypatch.setattr(
        retrieval,
        "get_parent_chunks",
        lambda child_ids, tenant_id, role, document_id: [
            {
                "id": parent_id,
                "text": "Full PDF page content",
                "metadata": {"page_number": 2},
                "matched_child_ids": [child_one, child_two],
            }
        ],
    )
    monkeypatch.setattr(
        retrieval,
        "get_chunks_by_ids",
        lambda chunk_ids, tenant_id, role: [
            {
                "id": markdown_chunk,
                "document_id": "doc-md",
                "text": "Markdown section content",
                "chunk_type": "markdown_section",
                "metadata": {"heading_path": ["Security", "MFA"]},
            }
        ],
    )
    monkeypatch.setattr(
        retrieval,
        "get_document",
        lambda document_id, tenant_id, role: {
            "id": document_id,
            "filename": "handbook.pdf" if document_id == "doc-pdf" else "security.md",
            "file_type": "pdf" if document_id == "doc-pdf" else "md",
        },
    )

    result = retrieval.retrieve_context("What is the policy?", tenant_id, role, top_k=5)

    assert result["search_hit_count"] == 3
    assert result["context_count"] == 2
    pdf_context = next(item for item in result["contexts"] if item["context_id"] == parent_id)
    assert pdf_context["text"] == "Full PDF page content"
    assert pdf_context["page_number"] == 2
    assert set(pdf_context["matched_chunk_ids"]) == {child_one, child_two}
    assert pdf_context["score"] == 0.93
    assert any(item["context_id"] == markdown_chunk for item in result["contexts"])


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


def test_get_parent_chunks_and_chunk_lookup_are_tenant_and_role_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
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
        "storage_path": "storage/uploads/doc-a.pdf",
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
