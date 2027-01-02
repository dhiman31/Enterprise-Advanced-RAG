"""End-to-end RAG orchestration: retrieve, assemble context, generate, persist."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterator

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.output_parsers import StrOutputParser

from app.chat_store import (
    create_chat_session,
    get_chat_history,
    save_chat_assistant_message,
    save_chat_turn,
    save_chat_user_message,
    session_belongs_to_user,
)
from app.llm import get_chat_model
from app.prompts import ANSWER_PROMPT
from app.retrieval import retrieve_context

logger = logging.getLogger(__name__)

NO_CONTEXT_ANSWER = (
    "I couldn't find relevant information in the available company documents to answer that. "
    "Please try rephrasing the question or ask an administrator to add the relevant document."
)
MAX_CONTEXT_CHARACTERS = 30_000
MAX_CONTEXT_PER_SOURCE = 8_000


class ChatSessionNotFound(ValueError):
    """Raised when a chat session does not belong to the authenticated user."""


@dataclass
class PreparedChatStream:
    """Validated, retrieved and authorized data needed to stream one answer."""

    conversation_id: str
    user_id: str
    tenant_id: str
    query: str
    chain: Any | None
    chain_input: dict[str, Any] | None
    sources: list[dict]
    retrieval: dict
    model_name: str | None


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

    for context in contexts:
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
        source_locations = context.get("source_locations") or []
        if len(source_locations) > 1:
            page_numbers = sorted({
                item.get("page_number") for item in source_locations
                if item.get("page_number") is not None
            })
            if page_numbers:
                location = "pages " + ", ".join(str(number) for number in page_numbers)
            else:
                location = f"{len(source_locations)} source locations"
        else:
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
                "matched_chunk_ids": context.get("matched_chunk_ids", []),
                "source_locations": source_locations,
            }
        )
        total_characters += len(text)

    return "\n\n---\n\n".join(blocks), sources


def _retrieval_summary(retrieval: dict, contexts: list[dict], sources: list[dict], top_k: int) -> dict:
    """Expose safe retrieval diagnostics so quality/latency can be evaluated."""
    return {
        "method": retrieval.get("retrieval_method", "dense_vector"),
        "search_hit_count": retrieval.get("search_hit_count", len(contexts)),
        "dense_hit_count": retrieval.get("dense_hit_count", 0),
        "sparse_hit_count": retrieval.get("sparse_hit_count", 0),
        "fused_candidate_count": retrieval.get("fused_candidate_count", 0),
        "fused_shortlist_count": retrieval.get("fused_shortlist_count", 0),
        "authorized_candidate_count": retrieval.get("authorized_candidate_count", 0),
        "reranker_candidate_count": retrieval.get("reranker_candidate_count", 0),
        "reranker": retrieval.get("reranker", {}),
        "score_filtering": retrieval.get("score_filtering", {}),
        "selected_chunk_count": retrieval.get("selected_chunk_count", 0),
        "selected_pdf_parent_count": retrieval.get("selected_pdf_parent_count", 0),
        "timings_ms": retrieval.get("timings_ms", {}),
        "context_count": len(sources),
        "top_k": top_k,
    }


def answer_question(*, query: str, user: dict, top_k: int = 5, session_id: str | None = None) -> dict:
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
    retrieval = retrieve_context(query=query, tenant_id=tenant_id, role=role, top_k=top_k)
    contexts = retrieval.get("contexts", [])
    formatted_context, sources = _format_contexts(contexts)

    if not sources:
        answer = NO_CONTEXT_ANSWER
        model_name = None
        usage = None
    else:
        model = get_chat_model()
        chain = ANSWER_PROMPT | model | StrOutputParser()
        answer = chain.invoke(
            {
                "question": query,
                "context": formatted_context,
                "history": _message_history(history_rows),
            }
        ).strip()
        model_name = getattr(model, "model_name", None) or getattr(model, "model", None)
        usage = None

    save_chat_turn(active_session_id, user_id, tenant_id, query, answer)
    return {
        "conversation_id": active_session_id,
        "question": query,
        "answer": answer,
        "sources": sources,
        "retrieval": _retrieval_summary(retrieval, contexts, sources, top_k),
        "generation": {"provider": "groq" if model_name else None, "model": model_name, "usage": usage},
        "citation_validation": "not_implemented",
    }


def prepare_streaming_answer(
    *, query: str, user: dict, top_k: int = 5, session_id: str | None = None
) -> PreparedChatStream:
    """Do authorization and retrieval before opening the SSE response.

    The question is persisted once the retrieval/model setup has succeeded and
    before the first SSE event. If the client disconnects, the user's question
    remains in history while an incomplete assistant answer is never stored.
    """
    user_id = user["id"]
    tenant_id = user["tenant_id"]
    role = user["role"]

    if session_id:
        if not session_belongs_to_user(session_id, user_id, tenant_id):
            raise ChatSessionNotFound("Chat session not found.")
        active_session_id = session_id
        history_rows = get_chat_history(active_session_id, user_id, tenant_id, limit=10)
    else:
        active_session_id = None
        history_rows = []

    retrieval = retrieve_context(query=query, tenant_id=tenant_id, role=role, top_k=top_k)
    contexts = retrieval.get("contexts", [])
    formatted_context, sources = _format_contexts(contexts)

    chain = None
    chain_input = None
    model_name = None
    if sources:
        model = get_chat_model()
        chain = ANSWER_PROMPT | model | StrOutputParser()
        chain_input = {
            "question": query,
            "context": formatted_context,
            "history": _message_history(history_rows),
        }
        model_name = getattr(model, "model_name", None) or getattr(model, "model", None)

    if active_session_id is None:
        active_session_id = create_chat_session(user_id, tenant_id, query)

    save_chat_user_message(active_session_id, user_id, tenant_id, query)

    return PreparedChatStream(
        conversation_id=active_session_id,
        user_id=user_id,
        tenant_id=tenant_id,
        query=query,
        chain=chain,
        chain_input=chain_input,
        sources=sources,
        retrieval=_retrieval_summary(retrieval, contexts, sources, top_k),
        model_name=model_name,
    )


def stream_prepared_answer(prepared: PreparedChatStream) -> Iterator[dict]:
    """Yield metadata, incremental text chunks, then a persisted completion."""
    generation = {
        "provider": "groq" if prepared.model_name else None,
        "model": prepared.model_name,
        "usage": None,
    }
    yield {
        "event": "metadata",
        "data": {
            "conversation_id": prepared.conversation_id,
            "sources": prepared.sources,
            "retrieval": prepared.retrieval,
            "generation": generation,
        },
    }

    try:
        answer_parts: list[str] = []
        if prepared.chain is None:
            answer_parts.append(NO_CONTEXT_ANSWER)
            yield {"event": "token", "data": {"content": NO_CONTEXT_ANSWER}}
        else:
            for chunk in prepared.chain.stream(prepared.chain_input):
                if chunk is None:
                    continue
                content = str(chunk)
                if not content:
                    continue
                answer_parts.append(content)
                yield {"event": "token", "data": {"content": content}}

        answer = "".join(answer_parts).strip()
        if not answer:
            raise RuntimeError("The language model returned an empty response.")

        saved_message = save_chat_assistant_message(
            prepared.conversation_id, prepared.user_id, prepared.tenant_id, answer
        )
        yield {
            "event": "complete",
            "data": {
                "conversation_id": prepared.conversation_id,
                "message_id": saved_message["id"],
                "question": prepared.query,
                "answer": answer,
                "sources": prepared.sources,
                "retrieval": prepared.retrieval,
                "generation": generation,
                "citation_validation": "not_implemented",
            },
        }
    except Exception:
        logger.exception("Streaming chat generation failed for conversation %s", prepared.conversation_id)
        yield {
            "event": "error",
            "data": {
                "message": (
                    "The response was interrupted before it could be saved. "
                    "Your question is preserved; please try again."
                )
            },
        }
