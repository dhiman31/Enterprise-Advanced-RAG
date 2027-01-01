"""Lazy cross-encoder reranking."""
from functools import lru_cache
import os

DEFAULT_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"

@lru_cache(maxsize=1)
def _get_model():
    from sentence_transformers import CrossEncoder
    return CrossEncoder(os.getenv("RAG_RERANKER_MODEL", DEFAULT_MODEL).strip())

def rerank_contexts(query, contexts, top_k):
    if not contexts:
        return []
    scores = _get_model().predict([(query, item["text"]) for item in contexts],
                                  show_progress_bar=False)
    ranked = []
    for item, score in zip(contexts, scores, strict=True):
        result = dict(item)
        result["rerank_score"] = float(score)
        ranked.append(result)
    ranked.sort(key=lambda item: item["rerank_score"], reverse=True)
    return ranked[:top_k]
