import pytest
from fastapi.testclient import TestClient

from app import database, main


client = TestClient(main.app)


@pytest.fixture(autouse=True)
def isolated_database(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    database.initialize_database()


def test_health_check() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_upload_txt_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")

    response = client.post(
        "/api/v1/documents/upload",
        files={"file": ("policy.txt", b"Employees can work remotely.", "text/plain")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["filename"] == "policy.txt"
    assert body["file_type"] == "txt"
    assert body["chunk_count"] >= 1
    assert body["stored"] is True
    assert body["chunks"][0]["chunk_type"] == "paragraph"
    assert len(list((tmp_path / "uploads").iterdir())) == 1

    saved_document = database.get_document(body["document_id"])
    saved_chunks = database.get_document_chunks(body["document_id"])
    assert saved_document["filename"] == "policy.txt"
    assert len(saved_chunks) == body["chunk_count"]


def test_upload_rejects_unsupported_file() -> None:
    response = client.post(
        "/api/v1/documents/upload",
        files={"file": ("data.xlsx", b"some data", "application/octet-stream")},
    )

    assert response.status_code == 415


def test_upload_markdown_returns_heading_chunks(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")

    response = client.post(
        "/api/v1/documents/upload",
        files={
            "file": (
                "policy.md",
                b"# Policy\n\n## Leave\n\nEmployees receive leave.",
                "text/markdown",
            )
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["chunking_strategy"] == "structural_heading"
    assert body["chunk_count"] == 1
    assert body["chunks"][0]["metadata"]["heading_path"] == ["Policy", "Leave"]


def test_list_documents_returns_saved_document(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")

    upload_response = client.post(
        "/api/v1/documents/upload",
        files={"file": ("notes.txt", b"Important notes.", "text/plain")},
    )
    document_id = upload_response.json()["document_id"]

    response = client.get("/api/v1/documents")

    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["documents"][0]["id"] == document_id


def test_get_document_chunks_returns_persisted_chunks(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path / "uploads")

    upload_response = client.post(
        "/api/v1/documents/upload",
        files={"file": ("notes.txt", b"Important notes.", "text/plain")},
    )
    document_id = upload_response.json()["document_id"]

    response = client.get(f"/api/v1/documents/{document_id}/chunks")

    assert response.status_code == 200
    assert response.json()["count"] == 1
    assert response.json()["chunks"][0]["document_id"] == document_id
    assert response.json()["chunks"][0]["text"] == "Important notes."


def test_unknown_document_returns_404() -> None:
    response = client.get("/api/v1/documents/does-not-exist")
    assert response.status_code == 404
