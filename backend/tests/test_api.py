import pytest
from fastapi.testclient import TestClient

from app import database, main

client = TestClient(main.app)


def register_and_login(tenant_name, slug, email):
    response = client.post("/api/v1/auth/register-tenant", json={
        "tenant_name": tenant_name, "tenant_slug": slug,
        "admin_name": "Tenant Admin", "admin_email": email,
        "password": "secure-password-123",
    })
    assert response.status_code == 201, response.text
    login = client.post("/api/v1/auth/login", json={
        "email": email, "password": "secure-password-123",
    })
    assert login.status_code == 200, login.text
    return login.json()["access_token"], login.json()["user"]


@pytest.fixture(autouse=True)
def isolated_storage(tmp_path, monkeypatch, postgres_schema):
    database.initialize_database()
    objects = {}
    monkeypatch.setattr(main, "upload_object", lambda key, contents, content_type, checksum: objects.__setitem__(key, (contents, content_type)))
    monkeypatch.setattr(main, "download_object", lambda key: objects[key])
    monkeypatch.setattr(main, "delete_object", lambda key: objects.pop(key, None))
    monkeypatch.setattr(main, "embed_texts", lambda texts: [[0.0] * 384 for _ in texts])
    stored = {}

    def fake_upsert_document_chunks(document_id, filename, file_type, tenant_id, tenant_name, allowed_roles, chunks, vectors):
        stored[(tenant_id, document_id)] = len(chunks)
        return len(chunks)

    monkeypatch.setattr(main, "upsert_document_chunks", fake_upsert_document_chunks)
    monkeypatch.setattr(main, "delete_document_vectors", lambda document_id, tenant_id: stored.pop((tenant_id, document_id), None))
    monkeypatch.setattr(main, "get_document_vector_count", lambda document_id, tenant_id: stored.get((tenant_id, document_id), 0))
    monkeypatch.setattr(main, "_test_r2_objects", objects, raising=False)


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def upload(token, filename="policy.txt", content=b"Employees can work remotely.", roles=None):
    return client.post(
        "/api/v1/documents/upload", headers=auth(token),
        files={"file": (filename, content, "text/plain")},
        data={"allowed_roles": (roles or ["employee"])},
    )


def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_tenant_registration_login_and_me():
    token, user = register_and_login("Acme Technologies", "acme", "admin@acme.test")
    response = client.get("/api/v1/auth/me", headers=auth(token))
    assert response.status_code == 200
    assert response.json()["tenant_id"] == user["tenant_id"]
    assert response.json()["role"] == "admin"


def test_upload_requires_authentication():
    response = client.post("/api/v1/documents/upload", files={"file": ("a.txt", b"text")}, data={"allowed_roles": ["employee"]})
    assert response.status_code == 401


def test_upload_persists_tenant_and_allowed_roles():
    token, user = register_and_login("Acme", "acme", "admin@acme.test")
    response = upload(token, roles=["hr", "employee"])
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["tenant_id"] == user["tenant_id"]
    assert body["tenant_name"] == "Acme"
    assert body["allowed_roles"] == ["employee", "hr"]
    saved = database.get_document(body["document_id"], user["tenant_id"], "employee")
    assert saved["tenant_id"] == user["tenant_id"]
    assert saved["allowed_roles"] == ["employee", "hr"]
    assert saved["storage_provider"] == "r2"
    assert saved["storage_path"].startswith(f"tenants/{user['tenant_id']}/documents/{body['document_id']}/")
    downloaded = client.get(f"/api/v1/documents/{body['document_id']}/file", headers=auth(token))
    assert downloaded.status_code == 200
    assert downloaded.content == b"Employees can work remotely."


def test_document_is_hidden_from_other_tenant():
    token_a, user_a = register_and_login("Acme", "acme", "admin@acme.test")
    response = upload(token_a, roles=["employee"])
    document_id = response.json()["document_id"]
    token_b, _ = register_and_login("Beta", "beta", "admin@beta.test")
    assert client.get(f"/api/v1/documents/{document_id}", headers=auth(token_b)).status_code == 404
    assert database.get_document(document_id, "not-tenant-a", "admin") is None


def test_document_is_hidden_from_disallowed_role():
    admin_token, admin = register_and_login("Acme", "acme", "admin@acme.test")
    uploaded = upload(admin_token, roles=["hr"])
    document_id = uploaded.json()["document_id"]
    user_response = client.post("/api/v1/admin/users", headers=auth(admin_token), json={
        "full_name": "Engineer", "email": "engineer@acme.test",
        "password": "secure-password-456", "role": "engineering",
    })
    assert user_response.status_code == 201
    login = client.post("/api/v1/auth/login", json={
        "email": "engineer@acme.test", "password": "secure-password-456",
    })
    engineer_token = login.json()["access_token"]
    assert client.get(f"/api/v1/documents/{document_id}", headers=auth(engineer_token)).status_code == 404
    assert client.get(f"/api/v1/documents/{document_id}", headers=auth(admin_token)).status_code == 200


def test_non_admin_cannot_create_users():
    admin_token, _ = register_and_login("Acme", "acme", "admin@acme.test")
    client.post("/api/v1/admin/users", headers=auth(admin_token), json={
        "full_name": "Employee", "email": "employee@acme.test",
        "password": "secure-password-456", "role": "employee",
    })
    login = client.post("/api/v1/auth/login", json={
        "email": "employee@acme.test", "password": "secure-password-456",
    })
    response = client.post("/api/v1/admin/users", headers=auth(login.json()["access_token"]), json={
        "full_name": "Other", "email": "other@acme.test",
        "password": "secure-password-456", "role": "employee",
    })
    assert response.status_code == 403


def test_list_and_chunks_are_tenant_scoped():
    token_a, user_a = register_and_login("Acme", "acme", "admin@acme.test")
    uploaded = upload(token_a)
    doc_id = uploaded.json()["document_id"]
    listed = client.get("/api/v1/documents", headers=auth(token_a))
    assert listed.status_code == 200
    assert listed.json()["count"] == 1
    chunks = client.get(f"/api/v1/documents/{doc_id}/chunks", headers=auth(token_a))
    assert chunks.status_code == 200
    assert chunks.json()["chunks"][0]["tenant_id"] == user_a["tenant_id"]


def test_unsupported_file_rejected():
    token, _ = register_and_login("Acme", "acme", "admin@acme.test")
    response = client.post("/api/v1/documents/upload", headers=auth(token),
        files={"file": ("data.xlsx", b"data")}, data={"allowed_roles": ["employee"]})
    assert response.status_code == 415


def test_original_file_download_is_tenant_and_role_scoped():
    admin_token, admin = register_and_login("Acme", "acme", "admin@acme.test")
    uploaded = upload(admin_token, roles=["hr"])
    document_id = uploaded.json()["document_id"]

    employee = client.post("/api/v1/admin/users", headers=auth(admin_token), json={
        "full_name": "Engineer", "email": "engineer@acme.test",
        "password": "secure-password-456", "role": "engineering",
    })
    assert employee.status_code == 201
    employee_login = client.post("/api/v1/auth/login", json={
        "email": "engineer@acme.test", "password": "secure-password-456",
    })
    employee_token = employee_login.json()["access_token"]
    assert client.get(
        f"/api/v1/documents/{document_id}/file", headers=auth(employee_token)
    ).status_code == 404

    other_token, _ = register_and_login("Beta", "beta", "admin@beta.test")
    assert client.get(
        f"/api/v1/documents/{document_id}/file", headers=auth(other_token)
    ).status_code == 404


def test_admin_delete_removes_r2_object_and_document_metadata():
    token, user = register_and_login("Acme", "acme", "admin@acme.test")
    uploaded = upload(token)
    assert uploaded.status_code == 201, uploaded.text
    document_id = uploaded.json()["document_id"]
    object_store = main._test_r2_objects
    saved = database.get_document(document_id, user["tenant_id"], "admin")
    object_key = saved["storage_path"]
    assert object_key in object_store

    response = client.delete(f"/api/v1/documents/{document_id}", headers=auth(token))

    assert response.status_code == 200, response.text
    assert response.json()["deleted_from_r2"] is True
    assert object_key not in object_store
    assert database.get_document(document_id, user["tenant_id"], "admin") is None


def test_upload_failure_rolls_back_r2_object(monkeypatch):
    token, _ = register_and_login("Acme", "acme", "admin@acme.test")

    def fail_sparse_index(**kwargs):
        raise RuntimeError("simulated sparse-index failure")

    monkeypatch.setattr(main, "index_document_chunks", fail_sparse_index)
    response = upload(token)

    assert response.status_code == 503
    assert main._test_r2_objects == {}


def test_streaming_chat_endpoint_returns_sse_events(monkeypatch):
    from types import SimpleNamespace

    token, _ = register_and_login("Acme Streaming", "acme-streaming", "stream@acme.test")
    monkeypatch.setattr(
        main,
        "prepare_streaming_answer",
        lambda **kwargs: SimpleNamespace(conversation_id="conversation-stream"),
    )

    def fake_events(_prepared):
        yield {"event": "metadata", "data": {"conversation_id": "conversation-stream", "sources": []}}
        yield {"event": "token", "data": {"content": "Hello "}}
        yield {"event": "token", "data": {"content": "from Atlas."}}
        yield {"event": "complete", "data": {"conversation_id": "conversation-stream", "answer": "Hello from Atlas."}}

    monkeypatch.setattr(main, "stream_prepared_answer", fake_events)
    response = client.post(
        "/api/v1/chat/stream",
        headers=auth(token),
        json={"message": "Please stream an answer", "top_k": 5},
    )

    assert response.status_code == 200
    assert "text/event-stream" in response.headers["content-type"]
    assert "event: metadata" in response.text
    assert 'event: token\ndata: {"content":"Hello "}' in response.text
    assert "event: complete" in response.text
