from qdrant_client.models import FieldCondition, Filter, MatchValue

from app import vector_store
from app.chunker import DocumentChunk

TENANT_ID = "tenant-acme"


def test_qdrant_stores_tenant_and_role_payload_and_filters_search(tmp_path, monkeypatch):
    monkeypatch.setattr(vector_store, "QDRANT_PATH", tmp_path / "qdrant-data")
    chunk = DocumentChunk(
        chunk_id="00000000-0000-0000-0000-000000000002",
        text="A smaller searchable part of the page", chunk_type="pdf_child",
        parent_id="00000000-0000-0000-0000-000000000001",
        metadata={"page_number": 1, "source_type": "pdf"},
    )
    saved = vector_store.upsert_document_chunks(
        document_id="document-1", filename="handbook.pdf", file_type="pdf",
        tenant_id=TENANT_ID, tenant_name="Acme", allowed_roles=["hr", "employee"],
        chunks=[chunk], vectors=[[0.01] * 384],
    )
    assert saved == 1
    assert vector_store.get_document_vector_count("document-1", TENANT_ID) == 1
    assert vector_store.search_chunks([0.01] * 384, TENANT_ID, "employee", 5)
    assert vector_store.search_chunks([0.01] * 384, TENANT_ID, "finance", 5) == []
    assert vector_store.search_chunks([0.01] * 384, "another-tenant", "employee", 5) == []
    assert len(vector_store.search_chunks([0.01] * 384, TENANT_ID, "admin", 5)) == 1

    with vector_store.get_qdrant_client() as client:
        points, _ = client.scroll(
            collection_name=vector_store.COLLECTION_NAME,
            scroll_filter=Filter(must=[FieldCondition(
                key="document_id", match=MatchValue(value="document-1")
            )]),
            limit=10, with_payload=True, with_vectors=False,
        )
    payload = points[0].payload
    assert payload["tenant_id"] == TENANT_ID
    assert payload["tenant_name"] == "Acme"
    assert payload["allowed_roles"] == ["hr", "employee"]
    assert payload["parent_id"] == "00000000-0000-0000-0000-000000000001"


def test_qdrant_delete_is_scoped_to_tenant(tmp_path, monkeypatch):
    monkeypatch.setattr(vector_store, "QDRANT_PATH", tmp_path / "qdrant-data")
    for tenant, chunk_id in (("tenant-a", "00000000-0000-0000-0000-000000000003"),
                             ("tenant-b", "00000000-0000-0000-0000-000000000004")):
        chunk = DocumentChunk(chunk_id=chunk_id, text="Content", chunk_type="paragraph")
        vector_store.upsert_document_chunks(
            document_id="same-doc-id", filename="notes.txt", file_type="txt",
            tenant_id=tenant, tenant_name=tenant, allowed_roles=["employee"],
            chunks=[chunk], vectors=[[0.02] * 384],
        )
    vector_store.delete_document_vectors("same-doc-id", "tenant-a")
    assert vector_store.get_document_vector_count("same-doc-id", "tenant-a") == 0
    assert vector_store.get_document_vector_count("same-doc-id", "tenant-b") == 1


def test_access_filter_always_contains_tenant_condition():
    access_filter = vector_store.build_access_filter("tenant-a", "employee")
    assert len(access_filter.must) == 2
    assert access_filter.must[0].key == "tenant_id"
    admin_filter = vector_store.build_access_filter("tenant-a", "admin")
    assert len(admin_filter.must) == 1
    assert admin_filter.must[0].key == "tenant_id"
