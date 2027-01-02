from app import chat_service
from app.chat_service import PreparedChatStream, prepare_streaming_answer, stream_prepared_answer


class FakeStreamingChain:
    def __init__(self, chunks):
        self.chunks = chunks

    def stream(self, _inputs):
        yield from self.chunks


def _prepared(chain=None):
    return PreparedChatStream(
        conversation_id="conversation-1",
        user_id="user-1",
        tenant_id="tenant-1",
        query="Where is JWT verification performed?",
        chain=chain,
        chain_input={"question": "Where is JWT verification performed?"},
        sources=[{"source_id": "S1", "filename": "auth.py"}] if chain else [],
        retrieval={"method": "hybrid", "search_hit_count": 1, "context_count": 1 if chain else 0, "top_k": 5},
        model_name="test-model" if chain else None,
    )


def test_stream_prepared_answer_emits_metadata_tokens_and_persisted_completion(monkeypatch):
    saved = {}

    def save_assistant(session_id, user_id, tenant_id, answer):
        saved.update(session_id=session_id, user_id=user_id, tenant_id=tenant_id, answer=answer)
        return {"id": "assistant-message-1"}

    monkeypatch.setattr(chat_service, "save_chat_assistant_message", save_assistant)
    events = list(stream_prepared_answer(_prepared(FakeStreamingChain(["JWT is verified ", "in middleware."]))))

    assert [event["event"] for event in events] == ["metadata", "token", "token", "complete"]
    assert events[0]["data"]["conversation_id"] == "conversation-1"
    assert events[-1]["data"]["answer"] == "JWT is verified in middleware."
    assert events[-1]["data"]["message_id"] == "assistant-message-1"
    assert saved["answer"] == "JWT is verified in middleware."


def test_stream_without_retrieved_context_returns_and_persists_fallback(monkeypatch):
    saved = []
    monkeypatch.setattr(
        chat_service,
        "save_chat_assistant_message",
        lambda *args: saved.append(args) or {"id": "assistant-message-2"},
    )

    events = list(stream_prepared_answer(_prepared()))

    assert [event["event"] for event in events] == ["metadata", "token", "complete"]
    assert events[-1]["data"]["answer"] == chat_service.NO_CONTEXT_ANSWER
    assert saved[0][-1] == chat_service.NO_CONTEXT_ANSWER


def test_prepare_streaming_answer_persists_user_question_before_stream(monkeypatch):
    saved = []
    monkeypatch.setattr(chat_service, "retrieve_context", lambda **kwargs: {"contexts": [], "retrieval_method": "hybrid"})
    monkeypatch.setattr(chat_service, "create_chat_session", lambda *args: "new-session")
    monkeypatch.setattr(chat_service, "save_chat_user_message", lambda *args: saved.append(args))

    prepared = prepare_streaming_answer(
        query="What does this repository do?",
        user={"id": "user-1", "tenant_id": "tenant-1", "role": "admin"},
        top_k=5,
    )

    assert prepared.conversation_id == "new-session"
    assert prepared.chain is None
    assert saved == [("new-session", "user-1", "tenant-1", "What does this repository do?")]


def test_stream_generation_failure_emits_error_without_saving_assistant(monkeypatch):
    class BrokenChain:
        def stream(self, _inputs):
            yield "partial "
            raise RuntimeError("provider unavailable")

    saved = []
    monkeypatch.setattr(chat_service, "save_chat_assistant_message", lambda *args: saved.append(args))

    events = list(stream_prepared_answer(_prepared(BrokenChain())))

    assert [event["event"] for event in events] == ["metadata", "token", "error"]
    assert "interrupted" in events[-1]["data"]["message"].lower()
    assert saved == []
