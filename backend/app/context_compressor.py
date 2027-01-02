"""Query-focused, similarity-based context compression.

The compressor is deliberately extractive: it removes low-similarity text units
without rewriting evidence. Original context metadata and source identifiers are
preserved so citations still point to the canonical document/chunk.
"""
from __future__ import annotations

import re
import time
from typing import Sequence

from app.embeddings import EMBEDDING_DIMENSION, embed_texts

SIMILARITY_THRESHOLD = 0.75

# Split after sentence-ending punctuation while avoiding most decimal/version
# boundaries. Newline/list boundaries are handled separately below.
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'`(\[])" )
_LIST_PREFIX_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)")


def _split_semantic_units(text: str) -> list[str]:
    """Split text into readable, extractive units (sentences/list items/code blocks)."""
    units: list[str] = []
    paragraphs = re.split(r"\n\s*\n", text.strip())

    for paragraph in paragraphs:
        lines = [line.rstrip() for line in paragraph.splitlines() if line.strip()]
        if not lines:
            continue

        # Keep fenced code as one unit so compression never breaks syntax line-by-line.
        if any(line.lstrip().startswith("```") for line in lines):
            units.append("\n".join(lines).strip())
            continue

        # Markdown lists and headings carry structural boundaries; keep each line
        # as a unit, splitting long list items into sentences where possible.
        if any(
            line.lstrip().startswith(("#", "- ", "* ", "+ "))
            or _LIST_PREFIX_RE.match(line)
            for line in lines
        ):
            for line in lines:
                pieces = _SENTENCE_SPLIT_RE.split(line.strip())
                units.extend(piece.strip() for piece in pieces if piece.strip())
            continue

        # PDF extractors often wrap a paragraph across physical lines. Join those
        # lines before sentence segmentation so fragments are not scored alone.
        joined = " ".join(line.strip() for line in lines)
        pieces = _SENTENCE_SPLIT_RE.split(joined)
        units.extend(piece.strip() for piece in pieces if piece.strip())

    return units


def _cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Cosine similarity; embed_texts currently returns normalized vectors."""
    if len(left) != len(right):
        raise ValueError("Embedding dimensions do not match during context compression.")
    dot = sum(float(a) * float(b) for a, b in zip(left, right, strict=True))
    left_norm = sum(float(value) ** 2 for value in left) ** 0.5
    right_norm = sum(float(value) ** 2 for value in right) ** 0.5
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (left_norm * right_norm)))


def compress_contexts(
    query: str,
    contexts: list[dict],
    *,
    query_vector: Sequence[float] | None = None,
    threshold: float = SIMILARITY_THRESHOLD,
) -> tuple[list[dict], dict]:
    """Retain only sentence-like units with query cosine similarity >= threshold.

    Compression runs after reranking. It does not rewrite evidence and it never
    falls back to unfiltered text when nothing passes the threshold.
    """
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("Context compression threshold must be between 0 and 1.")
    started = time.perf_counter()

    work: list[tuple[int, list[str]]] = []
    flat_units: list[str] = []
    for context_index, context in enumerate(contexts):
        units = _split_semantic_units(str(context.get("text") or ""))
        work.append((context_index, units))
        flat_units.extend(units)

    if not flat_units:
        return [], {
            "method": "sentence_embedding_cosine",
            "threshold": threshold,
            "candidate_unit_count": 0,
            "retained_unit_count": 0,
            "input_context_count": len(contexts),
            "output_context_count": 0,
            "input_characters": sum(len(str(item.get("text") or "")) for item in contexts),
            "output_characters": 0,
            "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        }

    if query_vector is None:
        query_vector = embed_texts([query])[0]
    if len(query_vector) != EMBEDDING_DIMENSION:
        raise ValueError(f"Expected a {EMBEDDING_DIMENSION}-dimension query vector.")

    # One batched embedding call is substantially cheaper than embedding every
    # sentence separately. The query vector is reused from the retrieval stage.
    unit_vectors = embed_texts(flat_units)
    if len(unit_vectors) != len(flat_units):
        raise RuntimeError("Compression embedding count does not match text units.")

    scores = [_cosine_similarity(query_vector, vector) for vector in unit_vectors]
    compressed: list[dict] = []
    cursor = 0
    retained_unit_count = 0
    input_characters = 0
    output_characters = 0

    for context_index, units in work:
        original = contexts[context_index]
        original_text = str(original.get("text") or "")
        input_characters += len(original_text)
        kept: list[str] = []
        kept_scores: list[float] = []

        for unit in units:
            score = scores[cursor]
            cursor += 1
            if score >= threshold:
                kept.append(unit)
                kept_scores.append(score)

        if not kept:
            continue

        compressed_text = "\n".join(kept).strip()
        if not compressed_text:
            continue

        item = dict(original)
        item["text"] = compressed_text
        item["compression"] = {
            "method": "sentence_embedding_cosine",
            "threshold": threshold,
            "max_similarity": round(max(kept_scores), 4),
            "mean_similarity": round(sum(kept_scores) / len(kept_scores), 4),
            "original_characters": len(original_text),
            "compressed_characters": len(compressed_text),
            "retained_units": len(kept),
            "candidate_units": len(units),
        }
        compressed.append(item)
        retained_unit_count += len(kept)
        output_characters += len(compressed_text)

    return compressed, {
        "method": "sentence_embedding_cosine",
        "threshold": threshold,
        "candidate_unit_count": len(flat_units),
        "retained_unit_count": retained_unit_count,
        "input_context_count": len(contexts),
        "output_context_count": len(compressed),
        "input_characters": input_characters,
        "output_characters": output_characters,
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
    }
