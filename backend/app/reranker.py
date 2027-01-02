"""Voyage AI hosted cross-encoder reranking using Python standard library."""
from __future__ import annotations
import json
import math
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_MODEL = "rerank-3-lite"
DEFAULT_ENDPOINT = "https://api.voyageai.com/v1/rerank"

class RerankerConfigurationError(RuntimeError):
    pass

class RerankerAPIError(RuntimeError):
    pass

def rerank_contexts(query: str, contexts: list[dict], top_k: int) -> tuple[list[dict], dict]:
    """Return top_k original contexts ordered by Voyage relevance."""
    if not contexts:
        return [], {"provider": "voyage", "model": _model_name(), "total_tokens": 0}

    api_key = os.getenv("VOYAGE_API_KEY", "").strip()
    if not api_key:
        raise RerankerConfigurationError("VOYAGE_API_KEY is missing. Add it to backend/.env.")

    model = _model_name()
    timeout = float(os.getenv("VOYAGE_TIMEOUT_SECONDS", "15"))
    endpoint = os.getenv("VOYAGE_RERANK_URL", DEFAULT_ENDPOINT).strip()
    if timeout <= 0:
        raise RerankerConfigurationError("VOYAGE_TIMEOUT_SECONDS must be positive.")

    documents = [str(item.get("text") or "") for item in contexts]
    if any(not text.strip() for text in documents):
        raise ValueError("Reranker candidates must contain non-empty text.")

    payload = {
        "query": query,
        "documents": documents,
        "model": model,
        "top_k": min(max(1, top_k), len(documents)),
        "return_documents": False,
        "truncation": True,
    }
    request = Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )

    started = time.perf_counter()
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read()
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RerankerAPIError(f"Voyage rerank API returned HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise RerankerAPIError(f"Could not reach Voyage rerank API: {type(exc).__name__}: {exc}") from exc

    elapsed_ms = (time.perf_counter() - started) * 1000
    try:
        result = json.loads(body)
        rows = result["data"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RerankerAPIError("Voyage returned an invalid rerank response.") from exc

    ranked = []
    seen = set()
    for row in rows:
        try:
            index = int(row["index"])
            score = float(row["relevance_score"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RerankerAPIError("Voyage returned a malformed ranking item.") from exc
        if index < 0 or index >= len(contexts) or index in seen:
            raise RerankerAPIError("Voyage returned an invalid or duplicate document index.")
        if not math.isfinite(score) or not 0.0 <= score <= 1.0:
            raise RerankerAPIError("Voyage returned a relevance score outside the expected 0..1 range.")
        seen.add(index)
        item = dict(contexts[index])
        item["rerank_score"] = score
        ranked.append(item)

    expected_count = min(max(1, top_k), len(contexts))
    if len(ranked) != expected_count:
        raise RerankerAPIError(
            f"Voyage returned {len(ranked)} rankings; expected {expected_count}."
        )

    usage = result.get("usage") or {}
    return ranked, {
        "provider": "voyage",
        "model": result.get("model") or model,
        "total_tokens": usage.get("total_tokens"),
        "latency_ms": round(elapsed_ms, 2),
        "candidate_count": len(contexts),
        "returned_count": len(ranked),
    }

def _model_name() -> str:
    return os.getenv("VOYAGE_RERANKER_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
