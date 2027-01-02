"""Tenant-aware hybrid retrieval: Qdrant + PostgreSQL full-text + RRF + Voyage reranking."""
from __future__ import annotations
from collections import defaultdict
import os

from app.database import get_chunks_by_ids, get_document, get_parent_chunks
from app.embeddings import MODEL_NAME, embed_texts
from app.reranker import RerankerAPIError, RerankerConfigurationError, rerank_contexts
from app.sparse_store import sparse_search
from app.vector_store import search_chunks

RRF_K = 60
DENSE_CANDIDATES = 30
SPARSE_CANDIDATES = 30
DEFAULT_RERANK_CANDIDATES = 20

def _rrf_fuse(dense_hits: list[dict], sparse_hits: list[dict]) -> list[dict]:
    """Fuse rankings without comparing dense and sparse raw scores."""
    fused = {}
    for source, hits in (("dense", dense_hits), ("sparse", sparse_hits)):
        for rank, hit in enumerate(hits, start=1):
            payload = hit.get("payload") or {}
            chunk_id = str(hit.get("id") or hit.get("chunk_id") or "")
            if not chunk_id:
                continue
            item = fused.setdefault(chunk_id, {
                "chunk_id": chunk_id,
                "document_id": hit.get("document_id") or payload.get("document_id"),
                "chunk_type": hit.get("chunk_type") or payload.get("chunk_type"),
                "parent_id": hit.get("parent_id") or payload.get("parent_id"),
                "dense_rank": None, "sparse_rank": None, "rrf_score": 0.0,
            })
            item["document_id"] = item["document_id"] or hit.get("document_id") or payload.get("document_id")
            item["chunk_type"] = item["chunk_type"] or hit.get("chunk_type") or payload.get("chunk_type")
            item["parent_id"] = item["parent_id"] or hit.get("parent_id") or payload.get("parent_id")
            item[f"{source}_rank"] = rank
            item["rrf_score"] += 1.0 / (RRF_K + rank)
    return sorted(fused.values(), key=lambda x: (-x["rrf_score"], x["chunk_id"]))

def _resolve_authorized_contexts(fused_hits: list[dict], tenant_id: str, role: str) -> list[dict]:
    """Read candidate text from canonical PostgreSQL and recheck access before external reranking."""
    rrf_scores = {x["chunk_id"]: x["rrf_score"] for x in fused_hits}
    pdf_children = defaultdict(list)
    parent_by_child = {}
    normal_ids = []
    for item in fused_hits:
        doc_id, chunk_id = item.get("document_id"), item["chunk_id"]
        if not doc_id:
            continue
        if item.get("chunk_type") == "pdf_child":
            pdf_children[doc_id].append(chunk_id)
            parent_by_child[chunk_id] = item.get("parent_id")
        else:
            normal_ids.append(chunk_id)

    contexts = {}
    document_cache = {}
    def get_authorized_document(doc_id):
        if doc_id not in document_cache:
            document_cache[doc_id] = get_document(doc_id, tenant_id, role)
        return document_cache[doc_id]

    for doc_id, child_ids in pdf_children.items():
        document = get_authorized_document(doc_id)
        if not document:
            continue
        for parent in get_parent_chunks(child_ids, tenant_id, role, doc_id):
            parent_id = parent["id"]
            matched = parent.get("matched_child_ids") or [
                child for child in child_ids if parent_by_child.get(child) == parent_id
            ]
            score = max((rrf_scores.get(child, 0.0) for child in matched), default=0.0)
            metadata = parent.get("metadata", {})
            if parent_id in contexts:
                existing = contexts[parent_id]
                existing["rrf_score"] = max(existing["rrf_score"], score)
                existing["score"] = existing["rrf_score"]
                existing["matched_chunk_ids"] = sorted(set(existing["matched_chunk_ids"]) | set(matched))
                continue
            contexts[parent_id] = {
                "context_id": parent_id, "document_id": doc_id,
                "filename": document["filename"], "file_type": document["file_type"],
                "chunk_type": "pdf_parent", "page_number": metadata.get("page_number"),
                "heading_path": metadata.get("heading_path"), "text": parent["text"],
                "score": score, "rrf_score": score, "matched_chunk_ids": matched,
            }

    for chunk in get_chunks_by_ids(normal_ids, tenant_id, role):
        doc_id = chunk["document_id"]
        document = get_authorized_document(doc_id)
        if not document:
            continue
        chunk_id = chunk["id"]
        metadata = chunk.get("metadata", {})
        score = rrf_scores.get(chunk_id, 0.0)
        contexts[chunk_id] = {
            "context_id": chunk_id, "document_id": doc_id,
            "filename": document["filename"], "file_type": document["file_type"],
            "chunk_type": chunk["chunk_type"], "page_number": metadata.get("page_number"),
            "heading_path": metadata.get("heading_path"), "text": chunk["text"],
            "score": score, "rrf_score": score, "matched_chunk_ids": [chunk_id],
        }
    return sorted(contexts.values(), key=lambda x: (-x["rrf_score"], x["context_id"]))

def retrieve_context(query: str, tenant_id: str, role: str, top_k: int = 5) -> dict:
    """Dense + PostgreSQL full-text -> RRF -> authorized shortlist -> Voyage -> final top-K."""
    query = query.strip()
    if not query:
        raise ValueError("Query cannot be empty.")
    if not 1 <= top_k <= 20:
        raise ValueError("top_k must be between 1 and 20.")

    vector = embed_texts([query])[0]
    dense_hits = search_chunks(vector, tenant_id, role, DENSE_CANDIDATES)
    sparse_hits = sparse_search(query, tenant_id, role, SPARSE_CANDIDATES)
    fused_hits = _rrf_fuse(dense_hits, sparse_hits)

    # Critical security boundary: only canonical, authorized contexts are sent to Voyage.
    authorized = _resolve_authorized_contexts(fused_hits, tenant_id, role)
    rerank_n = int(os.getenv("RERANKER_CANDIDATES", str(DEFAULT_RERANK_CANDIDATES)))
    if not 1 <= rerank_n <= 60:
        raise ValueError("RERANKER_CANDIDATES must be between 1 and 60.")
    shortlist = authorized[:rerank_n]

    status = "not_run"
    reranker_info = {}
    reranked = []
    if shortlist:
        try:
            reranked, reranker_info = rerank_contexts(query, shortlist, min(top_k, len(shortlist)))
            status = "success"
        except (RerankerAPIError, RerankerConfigurationError) as exc:
            # Availability-first fallback; inspect reranker_status in telemetry.
            status = "fallback_rrf"
            reranker_info = {
                "provider": "voyage", "candidate_count": len(shortlist), "error": str(exc)
            }

    final_contexts = reranked[:top_k] if reranked else shortlist[:top_k]
    return {
        "query": query, "tenant_id": tenant_id,
        "retrieval_method": "hybrid_dense_sparse_rrf_voyage_reranker",
        "embedding_model": MODEL_NAME,
        "dense_hit_count": len(dense_hits), "sparse_hit_count": len(sparse_hits),
        "fused_candidate_count": len(fused_hits),
        "authorized_context_count": len(authorized),
        "reranker_candidate_count": len(shortlist),
        "search_hit_count": len(dense_hits) + len(sparse_hits),
        "reranker_status": status, "reranker": reranker_info,
        "context_count": len(final_contexts), "contexts": final_contexts,
    }
