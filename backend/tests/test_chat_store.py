import pytest

from app import chat_store
from app.database import create_tenant_and_admin

pytestmark = pytest.mark.usefixtures("postgres_schema")


def _create_chat_owner():
    create_tenant_and_admin(
        "tenant-a", "Tenant A", "tenant-a", "user-a",
        "user-a@example.test", "User A", "hashed",
    )


def test_chat_session_is_scoped_to_user_and_tenant():
    chat_store.initialize_chat_database()
    _create_chat_owner()

    session_id = chat_store.create_chat_session("user-a", "tenant-a", "What is the policy?")

    assert chat_store.session_belongs_to_user(session_id, "user-a", "tenant-a")
    assert not chat_store.session_belongs_to_user(session_id, "user-b", "tenant-a")
    assert not chat_store.session_belongs_to_user(session_id, "user-a", "tenant-b")


def test_chat_turn_round_trip():
    chat_store.initialize_chat_database()
    _create_chat_owner()
    session_id = chat_store.create_chat_session("user-a", "tenant-a", "Hello")

    chat_store.save_chat_turn(session_id, "user-a", "tenant-a", "Hello", "Hi there")

    history = chat_store.get_chat_history(session_id, "user-a", "tenant-a")
    assert history == [
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there"},
    ]
