import sqlite3
import pytest

from app import database
from app.chunker import chunk_pdf, chunk_plain_text


def setup_tenant():
    database.create_tenant_and_admin(
        "tenant-1", "Acme Technologies", "acme", "admin-1",
        "admin@acme.test", "Acme Admin", "hashed-password",
    )


def test_pdf_parent_child_chunks_are_saved_with_tenant_and_roles(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    database.initialize_database()
    setup_tenant()
    chunks = chunk_pdf(["This is a PDF page. " * 80], chunk_size=200, chunk_overlap=30)
    document = {
        "id": "document-1", "tenant_id": "tenant-1", "tenant_name": "Acme Technologies",
        "uploaded_by": "admin-1", "allowed_roles": ["hr", "employee"],
        "filename": "sample.pdf", "file_type": "pdf", "storage_path": "sample.pdf",
        "size_bytes": 100, "character_count": 1600, "page_count": 1,
        "chunking_strategy": "recursive_parent_child", "checksum_sha256": "abc123",
    }
    database.save_document_and_chunks(document, chunks)
    saved_chunks = database.get_document_chunks("document-1", "tenant-1", "employee")
    parents = [chunk for chunk in saved_chunks if chunk["chunk_type"] == "pdf_parent"]
    children = [chunk for chunk in saved_chunks if chunk["chunk_type"] == "pdf_child"]
    assert len(parents) == 1 and len(children) > 1
    assert all(child["parent_id"] == parents[0]["id"] for child in children)
    assert all(child["tenant_id"] == "tenant-1" for child in saved_chunks)
    assert all(child["allowed_roles"] == ["hr", "employee"] for child in saved_chunks)


def test_document_and_chunks_are_filtered_by_tenant_and_role(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    database.initialize_database()
    setup_tenant()
    chunks = chunk_plain_text("Internal HR policy text.")
    document = {
        "id": "hr-doc", "tenant_id": "tenant-1", "tenant_name": "Acme Technologies",
        "uploaded_by": "admin-1", "allowed_roles": ["hr"], "filename": "hr.txt",
        "file_type": "txt", "storage_path": "hr.txt", "size_bytes": 20,
        "character_count": 20, "page_count": None, "chunking_strategy": "recursive_text",
        "checksum_sha256": "hash",
    }
    database.save_document_and_chunks(document, chunks)
    assert database.get_document("hr-doc", "tenant-1", "employee") is None
    assert database.get_document("hr-doc", "tenant-2", "hr") is None
    assert database.get_document("hr-doc", "tenant-1", "hr") is not None
    assert database.get_document("hr-doc", "tenant-1", "admin") is not None
    assert database.list_documents("tenant-1", "employee") == []
    assert len(database.list_documents("tenant-1", "hr")) == 1


def test_parent_fetch_is_tenant_and_role_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    database.initialize_database()
    setup_tenant()
    chunks = chunk_pdf(["Some page content. " * 50], chunk_size=150, chunk_overlap=20)
    document = {
        "id": "pdf-1", "tenant_id": "tenant-1", "tenant_name": "Acme Technologies",
        "uploaded_by": "admin-1", "allowed_roles": ["engineering"], "filename": "guide.pdf",
        "file_type": "pdf", "storage_path": "guide.pdf", "size_bytes": 100,
        "character_count": 900, "page_count": 1, "chunking_strategy": "recursive_parent_child",
        "checksum_sha256": "hash2",
    }
    database.save_document_and_chunks(document, chunks)
    child_ids = [c.chunk_id for c in chunks if c.chunk_type == "pdf_child"]
    assert database.get_parent_chunks(child_ids, "tenant-1", "employee", "pdf-1") == []
    parents = database.get_parent_chunks(child_ids, "tenant-1", "engineering", "pdf-1")
    assert len(parents) == 1
    assert database.get_parent_chunks(child_ids, "tenant-2", "engineering", "pdf-1") == []


def test_user_email_is_unique_and_user_has_one_tenant(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    database.initialize_database()
    setup_tenant()
    database.create_tenant_and_admin(
        "tenant-2", "Beta", "beta", "admin-2",
        "admin@beta.test", "Beta Admin", "hashed-password",
    )
    with pytest.raises(sqlite3.IntegrityError):
        database.create_user(
            "same-user", "tenant-2", "admin@acme.test", "Duplicate",
            "hashed-password", "employee",
        )
