from fastapi.testclient import TestClient
import pytest

from app import database, main


@pytest.fixture

def client_with_tenant(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DATABASE_PATH", tmp_path / "test.db")
    monkeypatch.setattr(main, "initialize_vector_store", lambda: None)
    database.initialize_database()

    with TestClient(main.app) as client:
        registration = client.post("/api/v1/auth/register-tenant", json={
            "tenant_name": "Acme Technologies",
            "tenant_slug": "acme",
            "admin_name": "Admin User",
            "admin_email": "admin@acme.test",
            "password": "secure-password-123",
        })
        assert registration.status_code == 201
        login = client.post("/api/v1/auth/login", json={
            "email": "admin@acme.test",
            "password": "secure-password-123",
        })
        assert login.status_code == 200
        yield client, login.json()["access_token"], login.json()["user"]


def test_search_endpoint_uses_authenticated_tenant_and_role(client_with_tenant, monkeypatch):
    client, token, user = client_with_tenant
    captured = {}

    def fake_retrieve_context(query, tenant_id, role, top_k):
        captured.update({
            "query": query,
            "tenant_id": tenant_id,
            "role": role,
            "top_k": top_k,
        })
        return {"query": query, "contexts": [], "context_count": 0}

    monkeypatch.setattr(main, "retrieve_context", fake_retrieve_context)
    response = client.post(
        "/api/v1/retrieval/search",
        headers={"Authorization": f"Bearer {token}"},
        json={"query": "What is the leave policy?", "top_k": 7},
    )

    assert response.status_code == 200
    assert captured == {
        "query": "What is the leave policy?",
        "tenant_id": user["tenant_id"],
        "role": "admin",
        "top_k": 7,
    }


def test_search_endpoint_requires_authentication(client_with_tenant):
    client, _, _ = client_with_tenant
    response = client.post(
        "/api/v1/retrieval/search",
        json={"query": "What is the leave policy?"},
    )
    assert response.status_code == 401


def test_search_endpoint_validates_top_k(client_with_tenant):
    client, token, _ = client_with_tenant
    response = client.post(
        "/api/v1/retrieval/search",
        headers={"Authorization": f"Bearer {token}"},
        json={"query": "What is the leave policy?", "top_k": 50},
    )
    assert response.status_code == 422
