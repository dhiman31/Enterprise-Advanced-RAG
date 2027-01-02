"""Voyage AI hosted cross-encoder reranking with bounded retries."""
from __future__ import annotations

import json
import os
import time
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_MODEL = "rerank-3-lite"
DEFAULT_ENDPOINT = "https://api.voyageai.com/v1/rerank"
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}


class RerankerConfigurationError(RuntimeError):
    """Invalid or missing hosted reranker configuration."""


class RerankerAPIError(RuntimeError):
    """Voyage rejected the request or could not complete it."""


def _read_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, min(float(value), 10.0))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, min((retry_at - datetime.now(timezone.utc)).total_seconds(), 10.0))
        except (TypeError, ValueError, OverflowError):
            return None


def rerank_contexts(query: str, contexts: list[dict], top_k: int) -> tuple[list[dict], dict]:
    """Return original contexts in descending Voyage relevance order."""
    if not contexts:
        return [], {
            "provider": "voyage", "model": _model_name(), "total_tokens": 0,
            "latency_ms": 0.0, "candidate_count": 0, "returned_count": 0,
        }

    api_key = os.getenv("VOYAGE_API_KEY", "").strip()
    if not api_key:
        raise RerankerConfigurationError(
            "VOYAGE_API_KEY is missing. Configure it in the backend environment."
        )

    model = _model_name()
    try:
        timeout = float(os.getenv("VOYAGE_TIMEOUT_SECONDS", "20"))
        max_retries = int(os.getenv("VOYAGE_MAX_RETRIES", "2"))
    except ValueError as exc:
        raise RerankerConfigurationError(
            "VOYAGE_TIMEOUT_SECONDS and VOYAGE_MAX_RETRIES must be numeric."
        ) from exc

    if timeout <= 0 or not 0 <= max_retries <= 5:
        raise RerankerConfigurationError(
            "VOYAGE_TIMEOUT_SECONDS must be positive and VOYAGE_MAX_RETRIES must be 0..5."
        )

    endpoint = os.getenv("VOYAGE_RERANK_URL", DEFAULT_ENDPOINT).strip() or DEFAULT_ENDPOINT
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

    started = time.perf_counter()
    response_body = None

    for attempt in range(max_retries + 1):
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
        try:
            with urlopen(request, timeout=timeout) as response:
                response_body = response.read()
            break
        except HTTPError as exc:
            if exc.code in RETRYABLE_STATUS_CODES and attempt < max_retries:
                delay = _read_retry_after(exc.headers.get("Retry-After"))
                time.sleep(delay if delay is not None else min(0.5 * (2 ** attempt), 4.0))
                continue
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:800]
            except Exception:
                detail = "No error details returned."
            raise RerankerAPIError(
                f"Voyage rerank API returned HTTP {exc.code}: {detail}"
            ) from exc
        except (URLError, TimeoutError, OSError) as exc:
            if attempt < max_retries:
                time.sleep(min(0.5 * (2 ** attempt), 4.0))
                continue
            raise RerankerAPIError(
                f"Could not reach Voyage rerank API after {attempt + 1} attempts: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

    elapsed_ms = (time.perf_counter() - started) * 1000
    if response_body is None:
        raise RerankerAPIError("Voyage returned no response body.")

    try:
        result = json.loads(response_body)
        rows = result["data"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RerankerAPIError("Voyage returned an invalid rerank response.") from exc

    ranked = []
    seen_indices = set()
    for row in rows:
        try:
            index = int(row["index"])
            score = float(row["relevance_score"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RerankerAPIError("Voyage returned a malformed ranking item.") from exc
        if index < 0 or index >= len(contexts) or index in seen_indices:
            raise RerankerAPIError("Voyage returned an invalid or duplicate document index.")
        seen_indices.add(index)

        item = dict(contexts[index])
        item["rerank_score"] = score
        item["score"] = score
        ranked.append(item)

    if not ranked:
        raise RerankerAPIError("Voyage returned no ranked documents.")

    usage = result.get("usage") or {}
    return ranked, {
        "provider": "voyage",
        "model": result.get("model") or model,
        "total_tokens": usage.get("total_tokens"),
        "latency_ms": round(elapsed_ms, 2),
        "candidate_count": len(contexts),
        "returned_count": len(ranked),
        "attempts": attempt + 1,
    }


def _model_name() -> str:
    return os.getenv("VOYAGE_RERANKER_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
