from __future__ import annotations

import threading
import time

import pytest

from app import retrieval
from app.reranker import RerankerAPIError


def test_rrf_fuses_ranks_and_deduplicates_chunk_ids():
    dense = [
        {"id": "shared", "score": 0.99, "payload": {"document_id": "d1"}},
        {"id": "dense-only", "score": 0.70, "payload": {"document_id": "d1"}},
    ]
    sparse = [
        {"chunk_id": "shared", "document_id": "d1", "sparse_score": 8.0},
        {"chunk_id": "sparse-only", "document_id": "d2", "sparse_score": 6.0},
    ]
    fused = retrieval._rrf_fuse(dense, sparse)
    assert [item["chunk_id"] for item in fused][0] == "shared"
    assert len(fused) == 3
    assert fused[0]["dense_rank"] == 1
    assert fused[0]["sparse_rank"] == 1
    assert fused[0]["rrf_score"] == pytest.approx(2 / 61)


def test_adaptive_filter_uses_score_gap_and_floor(monkeypatch):
    monkeypatch.setenv("VOYAGE_MIN_RELEVANCE_SCORE", "0.35")
    monkeypatch.setenv("VOYAGE_SCORE_GAP_MIN", "0.08")
    selected, info = retrieval._select_by_reranker_scores([
        {"chunk_id": "kohli-1", "rerank_score": 0.94},
        {"chunk_id": "kohli-2", "rerank_score": 0.88},
        {"chunk_id": "bp-1", "rerank_score": 0.22},
        {"chunk_id": "bp-2", "rerank_score": 0.17},
    ])
    assert [item["chunk_id"] for item in selected] == ["kohli-1", "kohli-2"]
    assert info["method"] == "largest_adjacent_score_gap"
    assert info["threshold"] == pytest.approx(0.55)
    assert info["rejected_count"] == 2


def test_absolute_floor_rejects_uniformly_weak_scores(monkeypatch):
    monkeypatch.setenv("VOYAGE_MIN_RELEVANCE_SCORE", "0.35")
    monkeypatch.setenv("VOYAGE_SCORE_GAP_MIN", "0.08")
    selected, info = retrieval._select_by_reranker_scores([
        {"chunk_id": "weak-1", "rerank_score": 0.31},
        {"chunk_id": "weak-2", "rerank_score": 0.29},
        {"chunk_id": "weak-3", "rerank_score": 0.27},
    ])
    assert selected == []
    assert info["threshold"] == pytest.approx(0.35)
    assert info["method"] == "absolute_floor_no_clear_gap"


def test_parallel_retrieval_one_voyage_call_then_filter_then_parent_dedupe(monkeypatch):
    barrier = threading.Barrier(2)
    events: list[str] = []
    voyage_calls: list[tuple] = []
    parent_calls: list[set[str]] = []

    def dense(query_vector, tenant_id, role, limit):
        assert limit == 30
        barrier.wait(timeout=2)
        time.sleep(0.02)
        return [
            {"id": "child-1", "score": 0.96, "payload": {"document_id": "kohli-pdf"}},
            {"id": "child-2", "score": 0.91, "payload": {"document_id": "kohli-pdf"}},
            {"id": "bp-child", "score": 0.70, "payload": {"document_id": "bp-pdf"}},
        ]

    def sparse(query, tenant_id, role, limit):
        assert limit == 30
        barrier.wait(timeout=2)
        time.sleep(0.02)
        return [
            {"chunk_id": "child-1", "document_id": "kohli-pdf", "sparse_score": 9.0},
            {"chunk_id": "bp-child", "document_id": "bp-pdf", "sparse_score": 7.0},
        ]

    monkeypatch.setattr(retrieval, "embed_texts", lambda texts: [[0.1] * 384])
    monkeypatch.setattr(retrieval, "search_chunks", dense)
    monkeypatch.setattr(retrieval, "sparse_search", sparse)
    monkeypatch.setenv("DENSE_CANDIDATES", "30")
    monkeypatch.setenv("SPARSE_CANDIDATES", "30")
    monkeypatch.setenv("RRF_SHORTLIST_CANDIDATES", "20")
    monkeypatch.setenv("VOYAGE_MIN_RELEVANCE_SCORE", "0.35")
    monkeypatch.setenv("VOYAGE_SCORE_GAP_MIN", "0.08")

    def load_authorized(fused_hits, tenant_id, role):
        events.append("acl_filter")
        return [
            {"chunk_id": "child-1", "document_id": "kohli-pdf", "filename": "kohli.pdf",
             "file_type": "pdf", "chunk_type": "pdf_child", "parent_id": "page-1",
             "chunk_index": 0, "metadata": {"page_number": 1}, "text": "Kohli child one."},
            {"chunk_id": "child-2", "document_id": "kohli-pdf", "filename": "kohli.pdf",
             "file_type": "pdf", "chunk_type": "pdf_child", "parent_id": "page-1",
             "chunk_index": 1, "metadata": {"page_number": 1}, "text": "Kohli child two."},
            {"chunk_id": "bp-child", "document_id": "bp-pdf", "filename": "bp.pdf",
             "file_type": "pdf", "chunk_type": "pdf_child", "parent_id": "bp-page-1",
             "chunk_index": 0, "metadata": {"page_number": 4}, "text": "BP network outage."},
        ]

    monkeypatch.setattr(retrieval, "_load_authorized_candidates", load_authorized)

    def voyage_once(query, candidates, top_k):
        events.append("voyage")
        voyage_calls.append((query, top_k, [item["chunk_id"] for item in candidates]))
        assert top_k == len(candidates) == 3
        scores = {"child-1": 0.94, "child-2": 0.88, "bp-child": 0.19}
        return [dict(item, rerank_score=scores[item["chunk_id"]]) for item in candidates], {
            "provider": "voyage", "model": "rerank-3-lite", "candidate_count": 3,
            "returned_count": 3, "latency_ms": 20,
        }

    monkeypatch.setattr(retrieval, "rerank_contexts", voyage_once)

    def fetch_parents(child_ids, tenant_id, role, document_id):
        events.append("parent_fetch")
        parent_calls.append(set(child_ids))
        assert document_id == "kohli-pdf"
        assert set(child_ids) == {"child-1", "child-2"}
        return [{
            "id": "page-1", "document_id": "kohli-pdf", "text": "FULL KOHLI PDF PAGE",
            "chunk_type": "pdf_parent", "metadata": {"page_number": 1},
            "matched_child_ids": ["child-1", "child-2"],
        }]

    monkeypatch.setattr(retrieval, "get_parent_chunks", fetch_parents)

    result = retrieval.retrieve_context("Who is Virat Kohli?", "tenant-1", "admin", top_k=5)

    assert len(voyage_calls) == 1
    assert voyage_calls[0][0] == "Who is Virat Kohli?"
    assert events.index("acl_filter") < events.index("voyage") < events.index("parent_fetch")
    assert parent_calls == [{"child-1", "child-2"}]
    assert result["score_filtering"]["selected_count"] == 2
    assert result["score_filtering"]["rejected_count"] == 1
    assert result["selected_pdf_parent_count"] == 1
    assert result["context_count"] == 1
    assert result["contexts"][0]["context_id"] == "page-1"
    assert result["contexts"][0]["text"] == "FULL KOHLI PDF PAGE"
    assert set(result["contexts"][0]["matched_chunk_ids"]) == {"child-1", "child-2"}
    assert "compression" not in result
    assert "passage_reranker" not in result
    assert result["timings_ms"]["parallel_search_wall_ms"] < (
        result["timings_ms"]["dense_search_ms"] + result["timings_ms"]["sparse_search_ms"]
    )


def test_pdf_parent_is_excluded_from_initial_search_and_only_selected_child_expands(monkeypatch):
    monkeypatch.setattr(retrieval, "embed_texts", lambda texts: [[0.1] * 384])
    monkeypatch.setattr(retrieval, "search_chunks", lambda *args: [
        {"id": "stale-parent", "score": 0.99, "payload": {"document_id": "d"}},
        {"id": "child", "score": 0.90, "payload": {"document_id": "d"}},
    ])
    monkeypatch.setattr(retrieval, "sparse_search", lambda *args: [])
    monkeypatch.setattr(retrieval, "get_chunks_by_ids", lambda ids, tenant, role: [
        {"id": "stale-parent", "document_id": "d", "filename": "x.pdf", "file_type": "pdf",
         "chunk_type": "pdf_parent", "parent_id": None, "chunk_index": 0,
         "metadata": {"page_number": 1}, "text": "Must not be reranked."},
        {"id": "child", "document_id": "d", "filename": "x.pdf", "file_type": "pdf",
         "chunk_type": "pdf_child", "parent_id": "p1", "chunk_index": 1,
         "metadata": {"page_number": 1}, "text": "Selected child text."},
    ])
    monkeypatch.setenv("VOYAGE_MIN_RELEVANCE_SCORE", "0.35")
    monkeypatch.setenv("VOYAGE_SCORE_GAP_MIN", "0.08")

    reranked_ids = []
    def rerank(query, items, top_k):
        reranked_ids.extend(item["chunk_id"] for item in items)
        return [dict(items[0], rerank_score=0.9)], {
            "provider": "voyage", "candidate_count": 1, "returned_count": 1
        }
    monkeypatch.setattr(retrieval, "rerank_contexts", rerank)

    parent_calls = []
    def get_parents(ids, tenant, role, document_id):
        parent_calls.append(set(ids))
        return [{"id": "p1", "text": "Canonical parent page", "metadata": {"page_number": 1},
                 "matched_child_ids": ["child"]}]
    monkeypatch.setattr(retrieval, "get_parent_chunks", get_parents)

    result = retrieval.retrieve_context("relevant question", "t1", "admin")

    assert reranked_ids == ["child"]
    assert parent_calls == [{"child"}]
    assert result["contexts"][0]["text"] == "Canonical parent page"


def test_voyage_failure_does_not_use_unfiltered_candidates(monkeypatch):
    monkeypatch.setattr(retrieval, "embed_texts", lambda texts: [[0.1] * 384])
    monkeypatch.setattr(retrieval, "search_chunks", lambda *args: [
        {"id": "c1", "score": 0.9, "payload": {"document_id": "d"}}
    ])
    monkeypatch.setattr(retrieval, "sparse_search", lambda *args: [])
    monkeypatch.setattr(retrieval, "_load_authorized_candidates", lambda *args: [
        {"chunk_id": "c1", "document_id": "d", "filename": "x.md", "file_type": "md",
         "chunk_type": "markdown_section", "parent_id": None, "chunk_index": 0,
         "metadata": {}, "text": "Possibly relevant."}
    ])
    monkeypatch.setattr(retrieval, "rerank_contexts", lambda *args: (_ for _ in ()).throw(
        RerankerAPIError("Voyage unavailable")
    ))
    parent_calls = []
    monkeypatch.setattr(retrieval, "get_parent_chunks", lambda *args: parent_calls.append(args) or [])

    with pytest.raises(RerankerAPIError):
        retrieval.retrieve_context("query", "t1", "admin")
    assert parent_calls == []
