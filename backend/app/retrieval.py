"""Tenant-aware hybrid retrieval with one Voyage rerank and parent-last context assembly.

Pipeline:
  1. Embed the query once.
  2. Run dense Qdrant and sparse PostgreSQL search concurrently (top N each).
  3. Fuse rankings with Reciprocal Rank Fusion (RRF).
  4. Keep the fused top N-X shortlist.
  5. Reload canonical chunk rows from Neon and enforce tenant/role authorization.
  6. Rerank every authorized candidate in one Voyage API request.
  7. Analyze the returned score distribution and select candidates above an
     adaptive per-query threshold with a configurable absolute score floor.
  8. Fetch PDF parent pages only for selected child chunks.
  9. Deduplicate selected contexts by canonical parent/chunk identity and exact
     duplicate content, then build the final context list.

No sentence splitting, embedding-based compression, second reranker call, or
unfiltered fallback is performed.
"""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import math
import os
import time

from app.database import get_chunks_by_ids, get_parent_chunks
from app.embeddings import MODEL_NAME, embed_texts
from app.reranker import (
    RerankerAPIError,
    RerankerConfigurationError,
    rerank_contexts,
)
from app.sparse_store import sparse_search
from app.vector_store import search_chunks

RRF_K = 60
DEFAULT_DENSE_CANDIDATES = 30
DEFAULT_SPARSE_CANDIDATES = 30
DEFAULT_RRF_SHORTLIST_CANDIDATES = 20  # N=30 and X=10 by default.
DEFAULT_MIN_RELEVANCE_SCORE = 0.35
DEFAULT_SCORE_GAP_MIN = 0.08
SEARCH_WORKERS = 2


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer.") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
    return value


def _env_float(name: str, default: float, minimum: float, maximum: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number.") from exc
    if not minimum <= value <= maximum or not math.isfinite(value):
        raise ValueError(f"{name} must be between {minimum} and {maximum}.")
    return value


def _rrf_fuse(dense_hits: list[dict], sparse_hits: list[dict]) -> list[dict]:
    """Fuse rank positions; raw dense and sparse scores are not comparable."""
    fused: dict[str, dict] = {}
    for source, hits in (("dense", dense_hits), ("sparse", sparse_hits)):
        seen_in_arm: set[str] = set()
        for rank, hit in enumerate(hits, start=1):
            payload = hit.get("payload") or {}
            chunk_id = str(hit.get("id") or hit.get("chunk_id") or "")
            if not chunk_id or chunk_id in seen_in_arm:
                continue
            seen_in_arm.add(chunk_id)
            item = fused.setdefault(chunk_id, {
                "chunk_id": chunk_id,
                "document_id": hit.get("document_id") or payload.get("document_id"),
                "chunk_type": hit.get("chunk_type") or payload.get("chunk_type"),
                "parent_id": hit.get("parent_id") or payload.get("parent_id"),
                "dense_rank": None,
                "sparse_rank": None,
                "dense_score": None,
                "sparse_score": None,
                "rrf_score": 0.0,
            })
            item["document_id"] = item["document_id"] or hit.get("document_id") or payload.get("document_id")
            item["chunk_type"] = item["chunk_type"] or hit.get("chunk_type") or payload.get("chunk_type")
            item["parent_id"] = item["parent_id"] or hit.get("parent_id") or payload.get("parent_id")
            item[f"{source}_rank"] = rank
            item[f"{source}_score"] = hit.get("score") if source == "dense" else hit.get("sparse_score")
            item["rrf_score"] += 1.0 / (RRF_K + rank)

    return sorted(fused.values(), key=lambda item: (-item["rrf_score"], item["chunk_id"]))


def _timed_search(search_fn, *args):
    started = time.perf_counter()
    value = search_fn(*args)
    return value, round((time.perf_counter() - started) * 1000, 2)


def _parallel_hybrid_search(
    query: str,
    query_vector: list[float],
    tenant_id: str,
    role: str,
    dense_limit: int,
    sparse_limit: int,
) -> tuple[list[dict], list[dict], dict]:
    """Run both retrieval arms concurrently and report wall-clock timings."""
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=SEARCH_WORKERS, thread_name_prefix="atlas-search") as pool:
        dense_future = pool.submit(
            _timed_search, search_chunks, query_vector, tenant_id, role, dense_limit
        )
        sparse_future = pool.submit(
            _timed_search, sparse_search, query, tenant_id, role, sparse_limit
        )
        # A failed arm fails the hybrid retrieval; do not silently return one-sided results.
        dense_hits, dense_ms = dense_future.result()
        sparse_hits, sparse_ms = sparse_future.result()

    return dense_hits, sparse_hits, {
        "dense_search_ms": dense_ms,
        "sparse_search_ms": sparse_ms,
        "parallel_search_wall_ms": round((time.perf_counter() - started) * 1000, 2),
    }


def _load_authorized_candidates(
    fused_hits: list[dict], tenant_id: str, role: str
) -> list[dict]:
    """Reload candidate text and ACLs from Neon; never trust search payload text/ACLs."""
    chunk_ids = [item["chunk_id"] for item in fused_hits]
    rows = get_chunks_by_ids(chunk_ids, tenant_id, role)
    row_by_id = {str(row["id"]): row for row in rows}
    candidates: list[dict] = []

    for fused in fused_hits:
        chunk_id = fused["chunk_id"]
        row = row_by_id.get(chunk_id)
        if row is None:
            continue  # stale index entry, deleted document or ACL mismatch
        chunk_type = str(row.get("chunk_type") or "")
        # Parent pages must never enter first-stage retrieval/reranking. They are
        # loaded only after one or more child chunks have passed the reranker filter.
        if chunk_type == "pdf_parent":
            continue

        metadata = row.get("metadata") or {}
        candidates.append({
            "context_id": chunk_id,
            "chunk_id": chunk_id,
            "document_id": str(row["document_id"]),
            "filename": row.get("filename") or "Unknown document",
            "file_type": row.get("file_type"),
            "chunk_type": chunk_type,
            "parent_id": str(row["parent_id"]) if row.get("parent_id") else None,
            "chunk_index": row.get("chunk_index", 0),
            "page_number": metadata.get("page_number"),
            "heading_path": metadata.get("heading_path"),
            "metadata": metadata,
            "text": row["text"],
            "rrf_score": float(fused["rrf_score"]),
            "dense_rank": fused.get("dense_rank"),
            "sparse_rank": fused.get("sparse_rank"),
            "dense_score": fused.get("dense_score"),
            "sparse_score": fused.get("sparse_score"),
        })

    return candidates


def _score_filter_configuration() -> tuple[float, float]:
    """Return an absolute floor and minimum adjacent-gap size for adaptive filtering."""
    minimum_score = _env_float(
        "VOYAGE_MIN_RELEVANCE_SCORE", DEFAULT_MIN_RELEVANCE_SCORE, 0.0, 1.0
    )
    minimum_gap = _env_float(
        "VOYAGE_SCORE_GAP_MIN", DEFAULT_SCORE_GAP_MIN, 0.0, 1.0
    )
    return minimum_score, minimum_gap


def _select_by_reranker_scores(ranked_candidates: list[dict]) -> tuple[list[dict], dict]:
    """Select results using a per-query largest-score-gap threshold plus score floor.

    Voyage relevance scores are sorted descending. When there is a sufficiently
    large adjacent gap, the midpoint becomes the query-specific cutoff. The
    configurable absolute floor prevents a uniformly weak result set from being
    accepted merely because it contains a relative score gap.
    """
    minimum_score, minimum_gap = _score_filter_configuration()
    scored: list[dict] = []
    for item in ranked_candidates:
        try:
            score = float(item["rerank_score"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RerankerAPIError("A reranked candidate did not contain a valid relevance score.") from exc
        if not math.isfinite(score) or not 0.0 <= score <= 1.0:
            raise RerankerAPIError("Voyage returned a relevance score outside the expected 0..1 range.")
        copy = dict(item)
        copy["rerank_score"] = score
        scored.append(copy)

    scored.sort(key=lambda item: (-item["rerank_score"], str(item.get("chunk_id", ""))))
    scores = [item["rerank_score"] for item in scored]
    gaps = [
        {"gap": round(scores[index] - scores[index + 1], 6), "upper": scores[index], "lower": scores[index + 1]}
        for index in range(len(scores) - 1)
    ]
    largest_gap = max(gaps, key=lambda value: value["gap"], default=None)

    if largest_gap and largest_gap["gap"] >= minimum_gap:
        distribution_cutoff = (largest_gap["upper"] + largest_gap["lower"]) / 2.0
        threshold_method = "largest_adjacent_score_gap"
    else:
        distribution_cutoff = minimum_score
        threshold_method = "absolute_floor_no_clear_gap"

    threshold = max(minimum_score, distribution_cutoff)
    accepted = [item for item in scored if item["rerank_score"] >= threshold]
    selected_ids = {str(item.get("chunk_id")) for item in accepted}

    analysis = {
        "method": threshold_method,
        "threshold": round(threshold, 6),
        "absolute_minimum_score": minimum_score,
        "minimum_gap_for_adaptive_cutoff": minimum_gap,
        "largest_adjacent_gap": round(largest_gap["gap"], 6) if largest_gap else None,
        "score_count": len(scores),
        "score_min": round(min(scores), 6) if scores else None,
        "score_max": round(max(scores), 6) if scores else None,
        "score_mean": round(sum(scores) / len(scores), 6) if scores else None,
        "selected_count": len(accepted),
        "rejected_count": len(scored) - len(accepted),
        "scores": [
            {
                "chunk_id": str(item.get("chunk_id", "")),
                "score": round(item["rerank_score"], 6),
                "selected": str(item.get("chunk_id")) in selected_ids,
            }
            for item in scored
        ],
    }
    return accepted, analysis


def _fetch_selected_pdf_parents(
    selected_chunks: list[dict], tenant_id: str, role: str
) -> dict[tuple[str, str], dict]:
    """Fetch parents only for accepted PDF child chunks, after reranker filtering."""
    child_ids_by_document: dict[str, set[str]] = defaultdict(set)
    for item in selected_chunks:
        if item.get("chunk_type") == "pdf_child" and item.get("parent_id"):
            child_ids_by_document[str(item["document_id"])].add(str(item["chunk_id"]))

    parent_for_child: dict[tuple[str, str], dict] = {}
    for document_id, child_ids in child_ids_by_document.items():
        parents = get_parent_chunks(sorted(child_ids), tenant_id, role, document_id)
        for parent in parents:
            for child_id in parent.get("matched_child_ids") or []:
                parent_for_child[(document_id, str(child_id))] = parent
    return parent_for_child


def _normalize_text(text: str) -> str:
    return " ".join(str(text or "").casefold().split())


def _merge_source_locations(items: list[dict]) -> list[dict]:
    locations: list[dict] = []
    seen: set[tuple] = set()
    for item in items:
        metadata = item.get("metadata") or {}
        location = {
            "page_number": metadata.get("page_number", item.get("page_number")),
            "heading_path": metadata.get("heading_path", item.get("heading_path")),
        }
        key = (location["page_number"], str(location["heading_path"]))
        if key not in seen and (location["page_number"] is not None or location["heading_path"]):
            seen.add(key)
            locations.append(location)
    return locations


def _assemble_parent_and_chunk_contexts(
    selected_chunks: list[dict],
    parent_for_child: dict[tuple[str, str], dict],
    *,
    top_k: int,
) -> list[dict]:
    """Resolve PDF parents last, group selected children, and deduplicate contexts."""
    groups: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
    parent_records: dict[tuple[str, str, str], dict] = {}

    for item in selected_chunks:
        document_id = str(item["document_id"])
        chunk_id = str(item["chunk_id"])
        if item.get("chunk_type") == "pdf_child":
            parent = parent_for_child.get((document_id, chunk_id))
            if parent is None:
                continue  # parent no longer exists or failed canonical ACL recheck
            key = ("pdf_parent", document_id, str(parent["id"]))
            parent_records[key] = parent
        else:
            key = ("chunk", document_id, chunk_id)
        groups[key].append(item)

    contexts: list[dict] = []
    for key, children in groups.items():
        kind, document_id, canonical_id = key
        parent = parent_records.get(key)
        source_record = parent or children[0]
        metadata = source_record.get("metadata") or {}
        # For PDF, use the canonical full parent page. For non-PDF sources, retain
        # the selected chunk unchanged. This is parent expansion, not compression.
        context_text = str(source_record.get("text") or "").strip()
        if not context_text:
            continue

        unique_child_ids = sorted({str(item["chunk_id"]) for item in children})
        contexts.append({
            "context_id": str(parent["id"]) if parent else canonical_id,
            "document_id": document_id,
            "filename": children[0].get("filename", "Unknown document"),
            "file_type": children[0].get("file_type"),
            "chunk_type": "pdf_parent" if parent else children[0].get("chunk_type"),
            "page_number": metadata.get("page_number", children[0].get("page_number")),
            "heading_path": metadata.get("heading_path", children[0].get("heading_path")),
            "text": context_text,
            "score": max(float(item["rerank_score"]) for item in children),
            "rerank_score": max(float(item["rerank_score"]) for item in children),
            "rrf_score": max(float(item.get("rrf_score", 0.0)) for item in children),
            "matched_chunk_ids": unique_child_ids,
            "source_locations": _merge_source_locations(children),
        })

    # Merge exact duplicate content within one document while retaining all chunk
    # IDs and source locations. Different documents remain separate for provenance.
    deduplicated: list[dict] = []
    content_index: dict[tuple[str, str], dict] = {}
    for context in sorted(contexts, key=lambda item: (-item["score"], item["context_id"])):
        content_key = (context["document_id"], _normalize_text(context["text"]))
        existing = content_index.get(content_key)
        if existing is None:
            content_index[content_key] = context
            deduplicated.append(context)
            continue

        existing["score"] = max(existing["score"], context["score"])
        existing["rerank_score"] = existing["score"]
        existing["matched_chunk_ids"] = sorted(
            set(existing.get("matched_chunk_ids", [])) | set(context.get("matched_chunk_ids", []))
        )
        locations = existing.setdefault("source_locations", [])
        for location in context.get("source_locations", []):
            if location not in locations:
                locations.append(location)

    return deduplicated[:top_k]


def retrieve_context(query: str, tenant_id: str, role: str, top_k: int = 5) -> dict:
    """Parallel top-N -> RRF top-(N-X) -> ACL -> one Voyage -> score filter -> parents."""
    total_started = time.perf_counter()
    timings: dict[str, float] = {}
    query = query.strip()
    if not query:
        raise ValueError("Query cannot be empty.")
    if not 1 <= top_k <= 20:
        raise ValueError("top_k must be between 1 and 20.")

    dense_n = _env_int("DENSE_CANDIDATES", DEFAULT_DENSE_CANDIDATES, 1, 100)
    sparse_n = _env_int("SPARSE_CANDIDATES", DEFAULT_SPARSE_CANDIDATES, 1, 100)
    shortlist_n = _env_int(
        "RRF_SHORTLIST_CANDIDATES", DEFAULT_RRF_SHORTLIST_CANDIDATES, 1, 200
    )

    started = time.perf_counter()
    query_vector = embed_texts([query])[0]
    timings["query_embedding_ms"] = round((time.perf_counter() - started) * 1000, 2)

    dense_hits, sparse_hits, search_timings = _parallel_hybrid_search(
        query, query_vector, tenant_id, role, dense_n, sparse_n
    )
    timings.update(search_timings)

    started = time.perf_counter()
    fused_hits = _rrf_fuse(dense_hits, sparse_hits)
    timings["rrf_fusion_ms"] = round((time.perf_counter() - started) * 1000, 2)
    fused_shortlist = fused_hits[:shortlist_n]

    started = time.perf_counter()
    authorized_candidates = _load_authorized_candidates(fused_shortlist, tenant_id, role)
    timings["canonical_acl_filter_ms"] = round((time.perf_counter() - started) * 1000, 2)

    reranker_info: dict = {}
    score_filtering: dict = {
        "method": "not_run",
        "threshold": None,
        "score_count": 0,
        "selected_count": 0,
        "rejected_count": 0,
        "scores": [],
    }
    selected_chunks: list[dict] = []
    parent_for_child: dict[tuple[str, str], dict] = {}
    final_contexts: list[dict] = []

    if authorized_candidates:
        started = time.perf_counter()
        # Exactly one external Voyage request for this retrieval. Ask it to rank
        # every authorized N-X candidate so the threshold sees the full distribution.
        reranked, reranker_info = rerank_contexts(
            query, authorized_candidates, len(authorized_candidates)
        )
        timings["voyage_rerank_ms"] = round((time.perf_counter() - started) * 1000, 2)
        if len(reranked) != len(authorized_candidates):
            raise RerankerAPIError(
                "Voyage did not return scores for every authorized retrieval candidate."
            )

        started = time.perf_counter()
        selected_chunks, score_filtering = _select_by_reranker_scores(reranked)
        timings["score_analysis_and_filter_ms"] = round((time.perf_counter() - started) * 1000, 2)

        started = time.perf_counter()
        parent_for_child = _fetch_selected_pdf_parents(selected_chunks, tenant_id, role)
        timings["selected_parent_fetch_ms"] = round((time.perf_counter() - started) * 1000, 2)

        started = time.perf_counter()
        final_contexts = _assemble_parent_and_chunk_contexts(
            selected_chunks, parent_for_child, top_k=top_k
        )
        timings["context_dedup_and_build_ms"] = round((time.perf_counter() - started) * 1000, 2)

    timings["total_retrieval_ms"] = round((time.perf_counter() - total_started) * 1000, 2)
    return {
        "query": query,
        "tenant_id": tenant_id,
        "retrieval_method": "parallel_dense_sparse_rrf_single_voyage_score_filter_parent_fetch_dedup",
        "embedding_model": MODEL_NAME,
        "dense_candidate_limit": dense_n,
        "sparse_candidate_limit": sparse_n,
        "dense_hit_count": len(dense_hits),
        "sparse_hit_count": len(sparse_hits),
        "search_hit_count": len(dense_hits) + len(sparse_hits),
        "fused_candidate_count": len(fused_hits),
        "fused_shortlist_count": len(fused_shortlist),
        "rrf_shortlist_limit": shortlist_n,
        "authorized_candidate_count": len(authorized_candidates),
        "reranker_candidate_count": len(authorized_candidates),
        "reranker": reranker_info,
        "score_filtering": score_filtering,
        "selected_chunk_count": len(selected_chunks),
        "selected_pdf_parent_count": len({
            str(parent["id"]) for parent in parent_for_child.values()
        }),
        "context_count": len(final_contexts),
        "contexts": final_contexts,
        "timings_ms": timings,
    }
