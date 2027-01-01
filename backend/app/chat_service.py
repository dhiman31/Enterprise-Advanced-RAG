"""End-to-end RAG orchestration: retrieve, assemble context, generate, persist."""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.output_parsers import StrOutputParser

from app.chat_store import (
    create_chat_session,
    get_chat_history,
    save_chat_turn,
    session_belongs_to_user,
)
from app.llm import get_chat_model
from app.prompts import ANSWER_PROMPT
from app.retrieval import retrieve_context

NO_CONTEXT_ANSWER = (
    "I couldn't find relevant information in the available company documents to answer that. "
    "Please try rephrasing the question or ask an administrator to add the relevant document."
)
MAX_CONTEXT_CHARACTERS = 30_000
MAX_CONTEXT_PER_SOURCE = 8_000


class ChatSessionNotFound(ValueError):
    """Raised when a chat session does not belong to the authenticated user."""


def _message_history(rows: list[dict[str, str]]):
    messages = []
    for row in rows:
        if row["role"] == "user":
            messages.append(HumanMessage(content=row["content"]))
        elif row["role"] == "assistant":
            messages.append(AIMessage(content=row["content"]))
    return messages


def _format_contexts(contexts: list[dict]) -> tuple[str, list[dict]]:
    """Build bounded prompt context and a source list for the API response."""
    blocks: list[str] = []
    sources: list[dict] = []
    total_characters = 0

    for index, context in enumerate(contexts, start=1):
        text = str(context.get("text", "")).strip()
        if not text:
            continue

        text = text[:MAX_CONTEXT_PER_SOURCE]
        remaining = MAX_CONTEXT_CHARACTERS - total_characters
        if remaining <= 0:
            break
        text = text[:remaining]

        source_id = f"S{len(sources) + 1}"
        filename = context.get("filename", "Unknown document")
        file_type = context.get("file_type")
        page_number = context.get("page_number")
        heading_path = context.get("heading_path")
        location = f"page {page_number}" if page_number is not None else ""
        if heading_path:
            if isinstance(heading_path, list):
                location = " > ".join(str(part) for part in heading_path)
            else:
                location = str(heading_path)
        metadata = ", ".join(part for part in [file_type, location] if part)

        blocks.append(
            f"[{source_id}] Document: {filename}\n"
            f"Location: {metadata or 'Not specified'}\n"
            f"Content:\n{text}"
        )
        sources.append(
            {
                "source_id": source_id,
                "context_id": context.get("context_id"),
                "filename": filename,
                "file_type": file_type,
                "page_number": page_number,
                "heading_path": heading_path,
                "retrieval_score": context.get("score"),
            }
        )
        total_characters += len(text)

    return "\n\n---\n\n".join(blocks), sources


def answer_question(
    *,
    query: str,
    user: dict,
    top_k: int = 5,
    session_id: str | None = None,
) -> dict:
    """Run one authenticated RAG turn and persist the resulting conversation."""
    user_id = user["id"]
    tenant_id = user["tenant_id"]
    role = user["role"]

    if session_id:
        if not session_belongs_to_user(session_id, user_id, tenant_id):
            raise ChatSessionNotFound("Chat session not found.")
        active_session_id = session_id
    else:
        active_session_id = create_chat_session(user_id, tenant_id, query)

    history_rows = get_chat_history(active_session_id, user_id, tenant_id, limit=10)

    # retrieve_context applies tenant and role filters using trusted identity values.
    retrieval = retrieve_context(
        query=query,
        tenant_id=tenant_id,
        role=role,
        top_k=top_k,
    )
    contexts = retrieval.get("contexts", [])
    formatted_context, sources = _format_contexts(contexts)

    if not sources:
        answer = NO_CONTEXT_ANSWER
        model_name = None
        usage = None
    else:
        chain = ANSWER_PROMPT | get_chat_model() | StrOutputParser()
        answer = chain.invoke(
            {
                "question": query,
                "context": formatted_context,
                "history": _message_history(history_rows),
            }
        ).strip()
        model_name = getattr(get_chat_model(), "model_name", None) or getattr(
            get_chat_model(), "model", None
        )
        usage = None

    save_chat_turn(active_session_id, user_id, tenant_id, query, answer)

    return {
        "conversation_id": active_session_id,
        "question": query,
        "answer": answer,
        "sources": sources,
        "retrieval": {
            "method": retrieval.get("retrieval_method", "dense_vector"),
            "search_hit_count": retrieval.get("search_hit_count", len(contexts)),
            "context_count": len(sources),
            "top_k": top_k,
        },
        "generation": {
            "provider": "groq" if model_name else None,
            "model": model_name,
            "usage": usage,
        },
        "citation_validation": "not_implemented",
    }
