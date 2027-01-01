from app import chat_store


def test_chat_session_is_scoped_to_user_and_tenant(tmp_path, monkeypatch):
    monkeypatch.setattr(chat_store, "CHAT_DB_PATH", tmp_path / "chat.sqlite3")
    chat_store.initialize_chat_database()

    session_id = chat_store.create_chat_session("user-a", "tenant-a", "What is the policy?")

    assert chat_store.session_belongs_to_user(session_id, "user-a", "tenant-a")
    assert not chat_store.session_belongs_to_user(session_id, "user-b", "tenant-a")
    assert not chat_store.session_belongs_to_user(session_id, "user-a", "tenant-b")


def test_chat_turn_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(chat_store, "CHAT_DB_PATH", tmp_path / "chat.sqlite3")
    chat_store.initialize_chat_database()
    session_id = chat_store.create_chat_session("user-a", "tenant-a", "Hello")

    chat_store.save_chat_turn(session_id, "user-a", "tenant-a", "Hello", "Hi there")

    history = chat_store.get_chat_history(session_id, "user-a", "tenant-a")
    assert history == [
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there"},
    ]
