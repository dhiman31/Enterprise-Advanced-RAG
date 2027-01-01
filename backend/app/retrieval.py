"""Tenant-aware hybrid retrieval: dense Qdrant + FTS5 + RRF + cross-encoder."""
from collections import defaultdict
import os

from app.database import get_chunks_by_ids, get_document, get_parent_chunks
from app.embeddings import MODEL_NAME, embed_texts
from app.reranker import rerank_contexts
from app.sparse_store import sparse_search
from app.vector_store import search_chunks

RRF_K = 60
DENSE_CANDIDATES = 30
SPARSE_CANDIDATES = 30

def _rrf_fuse(dense_hits, sparse_hits):
    fused = {}
    for source, hits in (("dense", dense_hits), ("sparse", sparse_hits)):
        for rank, hit in enumerate(hits, 1):
            payload = hit.get("payload") or {}
            chunk_id = str(hit.get("id") or hit.get("chunk_id") or "")
            if not chunk_id:
                continue
            item = fused.setdefault(chunk_id, {
                "chunk_id": chunk_id,
                "document_id": hit.get("document_id") or payload.get("document_id"),
                "chunk_type": hit.get("chunk_type") or payload.get("chunk_type"),
                "dense_rank": None, "sparse_rank": None, "rrf_score": 0.0})
            item[source + "_rank"] = rank
            item["rrf_score"] += 1.0 / (RRF_K + rank)
    return sorted(fused.values(), key=lambda x: x["rrf_score"], reverse=True)

def retrieve_context(query: str, tenant_id: str, role: str, top_k: int = 5) -> dict:
    query = query.strip()
    if not query:
        raise ValueError("Query cannot be empty.")
    if not 1 <= top_k <= 20:
        raise ValueError("top_k must be between 1 and 20.")

    dense = search_chunks(embed_texts([query])[0], tenant_id, role, DENSE_CANDIDATES)
    sparse = sparse_search(query, tenant_id, role, SPARSE_CANDIDATES)
    fused = _rrf_fuse(dense, sparse)
    rrf = {x["chunk_id"]: x["rrf_score"] for x in fused}
    dense_scores = {str(x["id"]): float(x.get("score") or 0.0) for x in dense}

    pdf_children = defaultdict(list)
    normal_ids = []
    for item in fused:
        if not item["document_id"]:
            continue
        if item["chunk_type"] == "pdf_child":
            pdf_children[item["document_id"]].append(item["chunk_id"])
        else:
            normal_ids.append(item["chunk_id"])

    contexts = {}
    document_cache = {}
    def doc_for(doc_id):
        if doc_id not in document_cache:
            document_cache[doc_id] = get_document(doc_id, tenant_id, role)
        return document_cache[doc_id]

    for doc_id, child_ids in pdf_children.items():
        doc = doc_for(doc_id)
        if not doc:
            continue
        for parent in get_parent_chunks(child_ids, tenant_id, role, doc_id):
            parent_id = parent["id"]
            matched = parent.get("matched_child_ids", [])
            score = max((rrf.get(cid, 0.0) for cid in matched), default=0.0)
            meta = parent.get("metadata", {})
            contexts[parent_id] = {
                "context_id": parent_id, "document_id": doc_id,
                "filename": doc["filename"], "file_type": doc["file_type"],
                "chunk_type": "pdf_parent", "page_number": meta.get("page_number"),
                "heading_path": meta.get("heading_path"), "text": parent["text"],
                "score": score, "rrf_score": score,
                "dense_score": max((dense_scores.get(cid, 0.0) for cid in matched), default=0.0),
                "matched_chunk_ids": matched}

    for chunk in get_chunks_by_ids(normal_ids, tenant_id, role):
        doc_id = chunk["document_id"]
        doc = doc_for(doc_id)
        if not doc:
            continue
        cid = chunk["id"]
        meta = chunk.get("metadata", {})
        score = rrf.get(cid, 0.0)
        contexts[cid] = {
            "context_id": cid, "document_id": doc_id,
            "filename": doc["filename"], "file_type": doc["file_type"],
            "chunk_type": chunk["chunk_type"], "page_number": meta.get("page_number"),
            "heading_path": meta.get("heading_path"), "text": chunk["text"],
            "score": score, "rrf_score": score, "dense_score": dense_scores.get(cid),
            "matched_chunk_ids": [cid]}

    candidates = sorted(contexts.values(), key=lambda x: x["rrf_score"], reverse=True)
    final_contexts = rerank_contexts(query, candidates, top_k)
    return {
        "query": query, "tenant_id": tenant_id,
        "retrieval_method": "hybrid_dense_sparse_rrf_cross_encoder",
        "embedding_model": MODEL_NAME,
        "reranker_model": os.getenv("RAG_RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2"),
        "dense_hit_count": len(dense), "sparse_hit_count": len(sparse),
        "fused_candidate_count": len(candidates), "context_count": len(final_contexts),
        "contexts": final_contexts}
