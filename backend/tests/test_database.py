from app import database
from app.chunker import chunk_pdf


def test_pdf_parent_and_child_chunks_are_persisted(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    database.initialize_database()

    chunks = chunk_pdf(["This is a PDF page. " * 80], chunk_size=200, chunk_overlap=30)
    document = {
        "id": "document-1",
        "filename": "sample.pdf",
        "file_type": "pdf",
        "storage_path": "storage/uploads/sample.pdf",
        "size_bytes": 100,
        "character_count": 1600,
        "page_count": 1,
        "chunking_strategy": "recursive_parent_child",
        "checksum_sha256": "abc123",
    }

    database.save_document_and_chunks(document, chunks)

    saved_chunks = database.get_document_chunks("document-1")
    parents = [chunk for chunk in saved_chunks if chunk["chunk_type"] == "pdf_parent"]
    children = [chunk for chunk in saved_chunks if chunk["chunk_type"] == "pdf_child"]

    assert len(parents) == 1
    assert len(children) > 1
    assert all(child["parent_id"] == parents[0]["id"] for child in children)
    assert all(child["metadata"]["page_number"] == 1 for child in children)


def test_document_metadata_is_persisted(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    database.initialize_database()

    document = {
        "id": "document-2",
        "filename": "guide.md",
        "file_type": "md",
        "storage_path": "storage/uploads/guide.md",
        "size_bytes": 50,
        "character_count": 40,
        "page_count": None,
        "chunking_strategy": "structural_heading",
        "checksum_sha256": "def456",
    }

    database.save_document_and_chunks(document, [])

    saved_document = database.get_document("document-2")
    assert saved_document is not None
    assert saved_document["filename"] == "guide.md"
    assert saved_document["status"] == "processed"


def test_chunks_cannot_be_saved_without_their_document(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    database.initialize_database()

    # The foreign key ensures chunks cannot become orphaned.
    from app.chunker import chunk_plain_text

    chunk = chunk_plain_text("Some text.")[0]
    try:
        with database.get_connection() as connection:
            connection.execute(
                """
                INSERT INTO chunks (
                    id, document_id, chunk_index, chunk_type,
                    parent_id, text, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (chunk.chunk_id, "missing-document", 0, chunk.chunk_type,
                 None, chunk.text, "{}"),
            )
    except Exception as exc:
        assert "FOREIGN KEY constraint failed" in str(exc)
    else:
        raise AssertionError("Expected a foreign key constraint failure")
