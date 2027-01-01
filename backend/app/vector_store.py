"""Persistent Qdrant storage with mandatory tenant and role filters."""

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.chunker import DocumentChunk
from app.embeddings import EMBEDDING_DIMENSION

BASE_DIR = Path(__file__).resolve().parent.parent
QDRANT_PATH = BASE_DIR / "storage" / "qdrant"
COLLECTION_NAME = "enterprise_document_chunks"


@contextmanager
def get_qdrant_client() -> Iterator:
    from qdrant_client import QdrantClient

    QDRANT_PATH.mkdir(parents=True, exist_ok=True)
    client = QdrantClient(path=str(QDRANT_PATH))
    try:
        yield client
    finally:
        client.close()


def _ensure_collection(client) -> None:
    from qdrant_client.models import Distance, PayloadSchemaType, VectorParams

    if not client.collection_exists(collection_name=COLLECTION_NAME):
        client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=VectorParams(size=EMBEDDING_DIMENSION, distance=Distance.COSINE),
        )
    for field_name in ("tenant_id", "document_id", "allowed_roles"):
        try:
            client.create_payload_index(
                collection_name=COLLECTION_NAME,
                field_name=field_name,
                field_schema=PayloadSchemaType.KEYWORD,
                wait=True,
            )
        except Exception:
            # Index may already exist; collection remains usable.
            pass


def initialize_vector_store() -> None:
    with get_qdrant_client() as client:
        _ensure_collection(client)


def get_searchable_chunks(chunks: list[DocumentChunk]) -> list[DocumentChunk]:
    return [chunk for chunk in chunks if chunk.chunk_type != "pdf_parent"]


def build_access_filter(tenant_id: str, role: str):
    """Every vector query must constrain tenant; non-admins also need role match."""
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    conditions = [FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id))]
    if role != "admin":
        conditions.append(FieldCondition(key="allowed_roles", match=MatchValue(value=role)))
    return Filter(must=conditions)


def upsert_document_chunks(
    document_id: str, filename: str, file_type: str,
    tenant_id: str, tenant_name: str, allowed_roles: list[str],
    chunks: list[DocumentChunk], vectors: list[list[float]],
) -> int:
    from qdrant_client.models import PointStruct

    if len(chunks) != len(vectors):
        raise ValueError("The number of chunks must match the number of vectors.")
    if not chunks:
        return 0

    points = []
    for chunk, vector in zip(chunks, vectors, strict=True):
        if len(vector) != EMBEDDING_DIMENSION:
            raise ValueError(f"Expected {EMBEDDING_DIMENSION} vector values.")
        metadata = dict(chunk.metadata)
        payload = {
            "tenant_id": tenant_id,
            "tenant_name": tenant_name,
            "allowed_roles": allowed_roles,
            "document_id": document_id,
            "chunk_id": chunk.chunk_id,
            "filename": filename,
            "file_type": file_type,
            "chunk_type": chunk.chunk_type,
            "parent_id": chunk.parent_id,
            "text": chunk.text,
            "metadata": metadata,
        }
        for key in ("page_number", "section_title", "heading_path", "source_type"):
            if key in metadata:
                payload[key] = metadata[key]
        points.append(PointStruct(id=chunk.chunk_id, vector=vector, payload=payload))

    with get_qdrant_client() as client:
        _ensure_collection(client)
        client.upsert(collection_name=COLLECTION_NAME, points=points, wait=True)
    return len(points)


def search_chunks(query_vector: list[float], tenant_id: str, role: str, limit: int = 5) -> list[dict]:
    """Tenant- and role-filtered dense search. Intended for the next retrieval phase."""
    if len(query_vector) != EMBEDDING_DIMENSION:
        raise ValueError(f"Expected a {EMBEDDING_DIMENSION}-dimension query vector.")
    with get_qdrant_client() as client:
        if not client.collection_exists(collection_name=COLLECTION_NAME):
            return []
        result = client.query_points(
            collection_name=COLLECTION_NAME,
            query=query_vector,
            query_filter=build_access_filter(tenant_id, role),
            limit=limit,
            with_payload=True,
            with_vectors=False,
        )
    return [
        {"id": point.id, "score": point.score, "payload": point.payload}
        for point in result.points
    ]


def get_document_vector_count(document_id: str, tenant_id: str) -> int:
    from qdrant_client.models import FieldCondition, Filter, MatchValue
    with get_qdrant_client() as client:
        if not client.collection_exists(collection_name=COLLECTION_NAME):
            return 0
        result = client.count(
            collection_name=COLLECTION_NAME,
            count_filter=Filter(must=[
                FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)),
                FieldCondition(key="document_id", match=MatchValue(value=document_id)),
            ]), exact=True,
        )
    return result.count


def delete_document_vectors(document_id: str, tenant_id: str) -> None:
    from qdrant_client.models import FieldCondition, Filter, FilterSelector, MatchValue
    with get_qdrant_client() as client:
        if not client.collection_exists(collection_name=COLLECTION_NAME):
            return
        client.delete(
            collection_name=COLLECTION_NAME,
            points_selector=FilterSelector(filter=Filter(must=[
                FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)),
                FieldCondition(key="document_id", match=MatchValue(value=document_id)),
            ])), wait=True,
        )
