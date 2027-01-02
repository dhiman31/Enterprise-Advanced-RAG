"""Unit tests for the RRF combiner without requiring the full app stack."""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path


def _load_retrieval_module():
    """Load retrieval.py with harmless dependency stubs for its import surface."""
    root = Path(__file__).resolve().parents[1]
    source = root / "app" / "retrieval.py"
    dependency_values = {
        "app.database": {
            "get_chunks_by_ids": lambda *args, **kwargs: [],
            "get_document": lambda *args, **kwargs: None,
            "get_parent_chunks": lambda *args, **kwargs: [],
        },
        "app.embeddings": {
            "MODEL_NAME": "test-embedding-model",
            "embed_texts": lambda texts: [],
        },
        "app.sparse_store": {"sparse_search": lambda *args, **kwargs: []},
        "app.vector_store": {"search_chunks": lambda *args, **kwargs: []},
    }

    previous = {}
    for module_name, attributes in dependency_values.items():
        previous[module_name] = sys.modules.get(module_name)
        stub = types.ModuleType(module_name)
        for attribute, value in attributes.items():
            setattr(stub, attribute, value)
        sys.modules[module_name] = stub

    try:
        spec = importlib.util.spec_from_file_location("retrieval_no_reranker_test", source)
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
        return module
    finally:
        for module_name, prior in previous.items():
            if prior is None:
                sys.modules.pop(module_name, None)
            else:
                sys.modules[module_name] = prior


def test_rrf_combines_dense_and_sparse_rankings_without_raw_score_comparison():
    retrieval = _load_retrieval_module()
    dense_hits = [
        {"id": "shared", "score": 0.99, "payload": {
            "document_id": "doc-1", "chunk_type": "pdf_child", "parent_id": "page-1"
        }},
        {"id": "dense-only", "score": 0.60, "payload": {
            "document_id": "doc-1", "chunk_type": "markdown_section"
        }},
    ]
    sparse_hits = [
        {"chunk_id": "shared", "document_id": "doc-1", "chunk_type": "pdf_child", "parent_id": "page-1", "bm25_score": -9.5},
        {"chunk_id": "sparse-only", "document_id": "doc-2", "chunk_type": "markdown_section", "bm25_score": -7.0},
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
    retrieval = _load_retrieval_module()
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
    retrieval = _load_retrieval_module()
    assert retrieval._rrf_fuse([{"score": 0.9, "payload": {}}], []) == []


def test_retrieval_has_no_cross_encoder_import_or_call():
    source = (Path(__file__).resolve().parents[1] / "app" / "retrieval.py").read_text(encoding="utf-8")
    assert "app.reranker" not in source
    assert "CrossEncoder" not in source
    assert "rerank_contexts" not in source
