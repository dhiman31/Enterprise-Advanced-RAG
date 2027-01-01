"""Tenant-aware dense retrieval and PDF parent-context assembly."""

from collections import defaultdict

from app.database import get_chunks_by_ids, get_document, get_parent_chunks
from app.embeddings import MODEL_NAME, embed_texts
from app.vector_store import search_chunks


def retrieve_context(
    query: str,
    tenant_id: str,
    role: str,
    top_k: int = 5,
) -> dict:
    """Search authorized child chunks and return deduplicated context records.

    PDF child matches are expanded to their complete parent pages. Non-PDF
    matches (Markdown, TXT, DOCX) are returned as their original chunks.
    SQLite is checked again so stale Qdrant points cannot expose deleted or
    no-longer-authorized content.
    """
    query = query.strip()
    if not query:
        raise ValueError("Query cannot be empty.")
    if not 1 <= top_k <= 20:
        raise ValueError("top_k must be between 1 and 20.")

    query_vector = embed_texts([query])[0]
    hits = search_chunks(
        query_vector=query_vector,
        tenant_id=tenant_id,
        role=role,
        limit=top_k,
    )

    # Keep hit IDs and scores grouped by source document.
    pdf_child_ids: dict[str, list[str]] = defaultdict(list)
    normal_chunk_ids: dict[str, list[str]] = defaultdict(list)
    scores_by_chunk_id: dict[str, float] = {}

    for hit in hits:
        payload = hit.get("payload") or {}
        document_id = payload.get("document_id")
        chunk_id = str(hit.get("id", ""))
        if not document_id or not chunk_id:
            continue

        scores_by_chunk_id[chunk_id] = float(hit.get("score") or 0.0)
        if payload.get("chunk_type") == "pdf_child":
            pdf_child_ids[document_id].append(chunk_id)
        else:
            normal_chunk_ids[document_id].append(chunk_id)

    contexts_by_id: dict[str, dict] = {}
    document_cache: dict[str, dict | None] = {}

    def get_document_details(document_id: str) -> dict | None:
        if document_id not in document_cache:
            document_cache[document_id] = get_document(document_id, tenant_id, role)
        return document_cache[document_id]

    # PDF: expand matched children to their parent pages, deduplicating by parent ID.
    for document_id, child_ids in pdf_child_ids.items():
        parents = get_parent_chunks(
            child_ids=child_ids,
            tenant_id=tenant_id,
            role=role,
            document_id=document_id,
        )
        document = get_document_details(document_id)
        if not document:
            continue

        for parent in parents:
            parent_id = parent["id"]
            matched_ids = parent.get("matched_child_ids", [])
            # Score is the highest score among retrieved children from this page.
            score = max((scores_by_chunk_id.get(child_id, 0.0) for child_id in matched_ids), default=0.0)
            existing = contexts_by_id.get(parent_id)
            if existing:
                existing["score"] = max(existing["score"], score)
                continue

            metadata = parent.get("metadata", {})
            contexts_by_id[parent_id] = {
                "context_id": parent_id,
                "document_id": document_id,
                "filename": document["filename"],
                "file_type": document["file_type"],
                "chunk_type": "pdf_parent",
                "page_number": metadata.get("page_number"),
                "heading_path": metadata.get("heading_path"),
                "text": parent["text"],
                "score": score,
                "matched_chunk_ids": matched_ids,
            }

    # Markdown, TXT and DOCX: retrieve canonical chunk text from SQLite.
    for document_id, chunk_ids in normal_chunk_ids.items():
        chunks = get_chunks_by_ids(chunk_ids, tenant_id, role)
        for chunk in chunks:
            document = get_document_details(document_id)
            if not document:
                continue

            metadata = chunk.get("metadata", {})
            chunk_id = chunk["id"]
            contexts_by_id[chunk_id] = {
                "context_id": chunk_id,
                "document_id": document_id,
                "filename": document["filename"],
                "file_type": document["file_type"],
                "chunk_type": chunk["chunk_type"],
                "page_number": metadata.get("page_number"),
                "heading_path": metadata.get("heading_path"),
                "text": chunk["text"],
                "score": scores_by_chunk_id.get(chunk_id, 0.0),
                "matched_chunk_ids": [chunk_id],
            }

    contexts = sorted(
        contexts_by_id.values(),
        key=lambda item: item["score"],
        reverse=True,
    )

    return {
        "query": query,
        "tenant_id": tenant_id,
        "retrieval_method": "dense_vector",
        "embedding_model": MODEL_NAME,
        "search_hit_count": len(hits),
        "context_count": len(contexts),
        "contexts": contexts,
    }
