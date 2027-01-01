from fastapi.testclient import TestClient

from app import main


client = TestClient(main.app)


def test_health_check() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_upload_txt_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path)

    response = client.post(
        "/api/v1/documents/upload",
        files={"file": ("policy.txt", b"Employees can work remotely.", "text/plain")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["filename"] == "policy.txt"
    assert body["extracted_text"] == "Employees can work remotely."
    assert body["file_type"] == "txt"
    assert len(list(tmp_path.iterdir())) == 1


def test_upload_rejects_unsupported_file() -> None:
    response = client.post(
        "/api/v1/documents/upload",
        files={"file": ("data.xlsx", b"some data", "application/octet-stream")},
    )

    assert response.status_code == 415
