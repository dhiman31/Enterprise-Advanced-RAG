"""Hybrid rank fusion and relevance-score filtering tests."""
from app import retrieval


def test_rrf_combines_dense_and_sparse_rankings_without_raw_score_comparison():
    dense_hits = [
        {"id": "shared", "score": 0.99, "payload": {
            "document_id": "doc-1", "chunk_type": "pdf_child", "parent_id": "page-1"
        }},
        {"id": "dense-only", "score": 0.60, "payload": {
            "document_id": "doc-1", "chunk_type": "markdown_section"
        }},
    ]
    sparse_hits = [
        {"chunk_id": "shared", "document_id": "doc-1", "chunk_type": "pdf_child",
         "parent_id": "page-1", "sparse_score": 9.5},
        {"chunk_id": "sparse-only", "document_id": "doc-2", "chunk_type": "markdown_section",
         "sparse_score": 7.0},
    ]

    fused = retrieval._rrf_fuse(dense_hits, sparse_hits)
    by_id = {item["chunk_id"]: item for item in fused}

    assert fused[0]["chunk_id"] == "shared"
    assert by_id["shared"]["rrf_score"] == (1 / 61) + (1 / 61)
    assert by_id["shared"]["dense_rank"] == 1
    assert by_id["shared"]["sparse_rank"] == 1
    assert by_id["shared"]["parent_id"] == "page-1"
    assert len(fused) == 3


def test_rrf_prefers_two_source_support_over_single_source_rank_one():
    dense_hits = [
        {"id": "both", "payload": {"document_id": "d", "chunk_type": "markdown_section"}},
        {"id": "dense-first", "payload": {"document_id": "d", "chunk_type": "markdown_section"}},
    ]
    sparse_hits = [
        {"chunk_id": "both", "document_id": "d", "chunk_type": "markdown_section"},
    ]

    fused = retrieval._rrf_fuse(dense_hits, sparse_hits)
    assert fused[0]["chunk_id"] == "both"


def test_rrf_skips_hits_without_chunk_ids():
    assert retrieval._rrf_fuse([{"score": 0.9, "payload": {}}], []) == []
