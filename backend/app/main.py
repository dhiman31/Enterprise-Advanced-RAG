"""Cloud-first, multi-tenant Enterprise RAG API."""

import asyncio
from contextlib import asynccontextmanager
import json
import logging
from hashlib import sha256
from pathlib import Path
import mimetypes
import os
from urllib.parse import quote
from uuid import uuid4
import psycopg

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app.sparse_store import (
    delete_document_chunks,
    index_document_chunks,
    initialize_sparse_store,
)

from app.auth import (
    ROLES,
    create_access_token,
    get_current_user,
    hash_password,
    require_admin,
    verify_password,
)
from app.chat_service import (
    ChatSessionNotFound,
    answer_question,
    prepare_streaming_answer,
    stream_prepared_answer,
)
from app.chat_store import (
    get_chat_session_messages,
    initialize_chat_database,
    list_chat_sessions,
)
from app.chunker import chunk_document
from app.database import (
    create_tenant_and_admin,
    create_user,
    delete_document,
    get_document,
    get_document_chunks,
    get_parent_chunks,
    get_tenant_by_slug,
    get_user_by_email,
    initialize_database,
    list_documents,
    save_document_and_chunks,
)
from app.document_parser import DocumentParseError, SUPPORTED_EXTENSIONS, parse_document_bytes
from app.object_storage import (
    ObjectStorageError,
    check_r2_configuration,
    delete_object,
    download_object,
    upload_object,
)
from app.embeddings import (
    EMBEDDING_DIMENSION,
    MODEL_NAME,
    DEVICE,
    embed_texts,
    get_embedding_model,
)
from app.llm import LLMConfigurationError
from app.retrieval import retrieve_context
from app.vector_store import (
    COLLECTION_NAME,
    delete_document_vectors,
    get_document_vector_count,
    get_searchable_chunks,
    initialize_vector_store,
    upsert_document_chunks,
)

MAX_FILE_SIZE = 10 * 1024 * 1024
logger = logging.getLogger(__name__)


class TenantRegistration(BaseModel):
    tenant_name: str = Field(min_length=2, max_length=120)
    tenant_slug: str = Field(min_length=2, max_length=60, pattern=r"^[a-z0-9-]+$")
    admin_name: str = Field(min_length=2, max_length=120)
    admin_email: str
    password: str = Field(min_length=10, max_length=128)


class LoginRequest(BaseModel):
    email: str
    password: str


class UserCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str
    password: str = Field(min_length=10, max_length=128)
    role: str


class RetrievalRequest(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)


class ChatRequest(BaseModel):
    message: str = Field(min_length=2, max_length=4000)
    conversation_id: str | None = None
    top_k: int = Field(default=5, ge=1, le=10)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Fail fast when deployed without R2 credentials instead of accepting uploads
    # that can never be durably stored. This check does not make a network call.
    check_r2_configuration()
    initialize_database()
    initialize_vector_store()
    initialize_chat_database()
    initialize_sparse_store()

    # Warm the local embedding model before the application becomes ready.
    # This moves model download/initialization latency out of the first user
    # request. If loading fails, fail startup instead of accepting requests that
    # would fail on their first retrieval or document upload.
    logger.info(
        "Loading embedding model '%s' on device '%s'...",
        MODEL_NAME,
        DEVICE,
    )
    try:
        await asyncio.to_thread(get_embedding_model)
    except Exception:
        logger.exception("Failed to load embedding model '%s'.", MODEL_NAME)
        raise
    logger.info("Embedding model '%s' is ready.", MODEL_NAME)

    yield


app = FastAPI(
    title="Enterprise RAG API",
    description="A cloud-first, multi-tenant enterprise knowledge assistant backend.",
    version="0.8.0",
    lifespan=lifespan,
)

# Allow only explicitly configured browser origins. Bearer-token authentication
# does not require credentialed cross-site cookies.
CORS_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Accept", "Authorization", "Content-Type"],
    max_age=600,
)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/auth/register-tenant", status_code=status.HTTP_201_CREATED)
def register_tenant(data: TenantRegistration) -> dict:
    """Create a tenant and its first administrator in one transaction."""
    if "@" not in data.admin_email or "." not in data.admin_email.rsplit("@", 1)[-1]:
        raise HTTPException(status_code=422, detail="A valid admin email is required.")
    tenant_id, user_id = str(uuid4()), str(uuid4())
    try:
        tenant = create_tenant_and_admin(
            tenant_id=tenant_id,
            tenant_name=data.tenant_name.strip(),
            slug=data.tenant_slug,
            user_id=user_id,
            email=str(data.admin_email),
            full_name=data.admin_name.strip(),
            password_hash=hash_password(data.password),
        )
    except psycopg.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Tenant slug or email already exists.") from exc
    return {"tenant": tenant, "admin_user_id": user_id, "message": "Tenant created. Please log in."}


@app.post("/api/v1/auth/login")
def login(data: LoginRequest) -> dict:
    user = get_user_by_email(data.email)
    if not user or not user["is_active"] or not verify_password(data.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = create_access_token(user)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user["id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "role": user["role"],
            "tenant_id": user["tenant_id"],
            "tenant_name": user["tenant_name"],
        },
    }


@app.get("/api/v1/auth/me")
def get_me(user: dict = Depends(get_current_user)) -> dict:
    return {
        "id": user["id"], "email": user["email"], "full_name": user["full_name"],
        "role": user["role"], "tenant_id": user["tenant_id"],
        "tenant_name": user["tenant_name"],
    }


@app.post("/api/v1/admin/users", status_code=status.HTTP_201_CREATED)
def add_tenant_user(data: UserCreate, admin: dict = Depends(require_admin)) -> dict:
    if "@" not in data.email or "." not in data.email.rsplit("@", 1)[-1]:
        raise HTTPException(status_code=422, detail="A valid email is required.")
    if data.role not in ROLES:
        raise HTTPException(status_code=422, detail=f"Role must be one of: {', '.join(sorted(ROLES))}.")
    try:
        user = create_user(
            user_id=str(uuid4()), tenant_id=admin["tenant_id"], email=data.email,
            full_name=data.full_name.strip(), password_hash=hash_password(data.password),
            role=data.role,
        )
    except psycopg.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="A user with this email already exists.") from exc
    return {"id": user["id"], "email": user["email"], "role": user["role"],
            "tenant_id": user["tenant_id"], "tenant_name": user["tenant_name"]}


@app.post("/api/v1/documents/upload", status_code=status.HTTP_201_CREATED)
def upload_document(file: UploadFile = File(...), allowed_roles: list[str] = Form(...), user: dict = Depends(get_current_user)) -> dict:
    """Parse in memory and persist the original document privately in Cloudflare R2."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="A filename is required.")
    extension = Path(file.filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Upload a PDF, DOCX, TXT or MD file.")
    if not allowed_roles or any(role not in ROLES for role in allowed_roles):
        raise HTTPException(status_code=422, detail=f"allowed_roles must use: {', '.join(sorted(ROLES))}.")
    allowed_roles = sorted(set(allowed_roles))

    contents = file.file.read(MAX_FILE_SIZE + 1)
    if not contents:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Maximum upload size is 10 MB.")

    document_id = str(uuid4())
    filename = Path(file.filename.replace("\\", "/")).name
    file_type = extension[1:]
    object_key = f"tenants/{user['tenant_id']}/documents/{document_id}/original{extension}"
    checksum = sha256(contents).hexdigest()
    object_uploaded = False
    vectors_may_exist = False
    sparse_indexed = False

    try:
        # Parsing and chunking use memory only; no ephemeral local upload directory.
        parsed = parse_document_bytes(contents, extension)
        chunks = chunk_document(parsed, file_type)
        searchable_chunks = get_searchable_chunks(chunks)
        vectors = embed_texts([chunk.text for chunk in searchable_chunks])
        if len(vectors) != len(searchable_chunks):
            raise RuntimeError("Embedding count does not match searchable chunk count.")

        strategies = {
            "pdf": "recursive_parent_child", "md": "structural_heading",
            "txt": "recursive_text", "docx": "recursive_text",
        }
        content_type = file.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"

        # Upload original first. Every later failure attempts compensating cleanup.
        object_uploaded = True  # A failed response can still mean the remote write succeeded.
        upload_object(object_key, contents, content_type, checksum)

        vectors_may_exist = bool(searchable_chunks)
        vector_count = upsert_document_chunks(
            document_id=document_id, filename=filename, file_type=file_type,
            tenant_id=user["tenant_id"], tenant_name=user["tenant_name"],
            allowed_roles=allowed_roles, chunks=searchable_chunks, vectors=vectors,
        )
        sparse_indexed = True  # Also clean up if the index write partially succeeds then raises.
        index_document_chunks(
            document_id=document_id,
            tenant_id=user["tenant_id"],
            allowed_roles=allowed_roles,
            filename=filename,
            file_type=file_type,
            chunks=searchable_chunks,
        )

        document = {
            "id": document_id, "tenant_id": user["tenant_id"],
            "tenant_name": user["tenant_name"], "uploaded_by": user["id"],
            "allowed_roles": allowed_roles, "filename": filename, "file_type": file_type,
            "storage_path": object_key, "storage_provider": "r2", "size_bytes": len(contents),
            "character_count": len(parsed.text),
            "page_count": len(parsed.page_texts) if parsed.page_texts is not None else None,
            "chunking_strategy": strategies[file_type],
            "checksum_sha256": checksum, "status": "processed",
        }
        save_document_and_chunks(document, chunks)
    except DocumentParseError as exc:
        _rollback_document_upload(
            document_id, user["tenant_id"], object_key, object_uploaded,
            vectors_may_exist, sparse_indexed,
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        _rollback_document_upload(
            document_id, user["tenant_id"], object_key, object_uploaded,
            vectors_may_exist, sparse_indexed,
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        _rollback_document_upload(
            document_id, user["tenant_id"], object_key, object_uploaded,
            vectors_may_exist, sparse_indexed,
        )
        logger.exception("Document upload failed for tenant %s", user["tenant_id"])
        raise HTTPException(status_code=503, detail="Document processing or cloud storage failed.") from exc

    return {
        "document_id": document_id, "filename": filename, "file_type": file_type,
        "tenant_id": user["tenant_id"], "tenant_name": user["tenant_name"],
        "allowed_roles": allowed_roles, "chunk_count": len(chunks),
        "embedded_chunk_count": vector_count, "embedding_model": MODEL_NAME,
        "embedding_dimension": EMBEDDING_DIMENSION, "vector_collection": COLLECTION_NAME,
        "stored_in_postgresql": True, "stored_in_qdrant": True, "stored_in_r2": True,
    }


def _rollback_document_upload(
    document_id: str, tenant_id: str, object_key: str, object_uploaded: bool,
    vectors_may_exist: bool, sparse_indexed: bool,
) -> None:
    """Best-effort compensating cleanup across independent storage services."""
    if sparse_indexed:
        try:
            delete_document_chunks(document_id, tenant_id)
        except Exception:
            logger.exception("Could not roll back sparse index for document %s", document_id)
    if vectors_may_exist:
        try:
            delete_document_vectors(document_id, tenant_id)
        except Exception:
            logger.exception("Could not roll back vector index for document %s", document_id)
    if object_uploaded:
        try:
            delete_object(object_key)
        except Exception:
            logger.exception("Could not roll back R2 object %s", object_key)


@app.post("/api/v1/retrieval/search")
def search_authorized_documents(data: RetrievalRequest, user: dict = Depends(get_current_user)) -> dict:
    """Return relevant authorized source contexts; no LLM generation."""
    try:
        return retrieve_context(
            query=data.query, tenant_id=user["tenant_id"], role=user["role"], top_k=data.top_k,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Hybrid retrieval failed for user %s", user["id"])
        raise HTTPException(status_code=503, detail="Retrieval is temporarily unavailable.") from exc


@app.post("/api/v1/chat")
def chat(data: ChatRequest, user: dict = Depends(get_current_user)) -> dict:
    """Retrieve authorized evidence and generate a grounded conversational answer."""
    try:
        return answer_question(
            query=data.message,
            user=user,
            top_k=data.top_k,
            session_id=data.conversation_id,
        )
    except ChatSessionNotFound as exc:
        raise HTTPException(status_code=404, detail="Chat session not found.") from exc
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Chat generation failed for user %s", user["id"])
        raise HTTPException(
            status_code=502,
            detail="The assistant could not complete this response. Check server logs and Groq availability.",
        ) from exc


@app.post("/api/v1/chat/stream")
def stream_chat(data: ChatRequest, user: dict = Depends(get_current_user)) -> StreamingResponse:
    """Stream a grounded answer as Server-Sent Events (SSE).

    Authorization, retrieval and model configuration happen before the response
    starts, so ordinary request failures still use normal HTTP status codes.
    Once streaming begins, generation/persistence failures are sent as an SSE
    ``error`` event because the HTTP response has already been committed.
    """
    try:
        prepared = prepare_streaming_answer(
            query=data.message,
            user=user,
            top_k=data.top_k,
            session_id=data.conversation_id,
        )
    except ChatSessionNotFound as exc:
        raise HTTPException(status_code=404, detail="Chat session not found.") from exc
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Chat preparation failed for user %s", user["id"])
        raise HTTPException(
            status_code=502,
            detail="The assistant could not prepare this response. Check retrieval services and server logs.",
        ) from exc

    def event_stream():
        for event in stream_prepared_answer(prepared):
            payload = json.dumps(event["data"], ensure_ascii=False, separators=(",", ":"))
            yield f"event: {event['event']}\ndata: {payload}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/v1/chat/sessions")
def get_chat_sessions(user: dict = Depends(get_current_user)) -> dict:
    sessions = list_chat_sessions(user["id"], user["tenant_id"])
    return {"count": len(sessions), "sessions": sessions}


@app.get("/api/v1/chat/sessions/{conversation_id}")
def get_chat_session(conversation_id: str, user: dict = Depends(get_current_user)) -> dict:
    try:
        messages = get_chat_session_messages(conversation_id, user["id"], user["tenant_id"])
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Chat session not found.") from exc
    return {"conversation_id": conversation_id, "count": len(messages), "messages": messages}


@app.get("/api/v1/documents")
def get_documents(user: dict = Depends(get_current_user)) -> dict:
    documents = list_documents(user["tenant_id"], user["role"])
    return {"count": len(documents), "documents": documents}


@app.get("/api/v1/documents/{document_id}")
def get_document_by_id(document_id: str, user: dict = Depends(get_current_user)) -> dict:
    document = get_document(document_id, user["tenant_id"], user["role"])
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return document


@app.get("/api/v1/documents/{document_id}/file")
def download_document_file(document_id: str, user: dict = Depends(get_current_user)) -> Response:
    """Download the original file only after tenant and role authorization."""
    document = get_document(document_id, user["tenant_id"], user["role"])
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        contents, content_type = download_object(document["storage_path"])
    except ObjectStorageError as exc:
        logger.exception("R2 download failed for document %s", document_id)
        raise HTTPException(status_code=503, detail="Original document is temporarily unavailable.") from exc
    safe_filename = "".join(ch for ch in document["filename"] if ch.isprintable()).replace('"', "")
    encoded_filename = quote(safe_filename, safe="")
    return Response(
        content=contents,
        media_type=content_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}",
                 "X-Content-Type-Options": "nosniff"},
    )


@app.get("/api/v1/documents/{document_id}/chunks")
def get_chunks_by_document_id(document_id: str, user: dict = Depends(get_current_user)) -> dict:
    document = get_document(document_id, user["tenant_id"], user["role"])
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    chunks = get_document_chunks(document_id, user["tenant_id"], user["role"])
    return {"document_id": document_id, "count": len(chunks), "chunks": chunks}


@app.get("/api/v1/documents/{document_id}/vectors/count")
def get_document_vectors(document_id: str, user: dict = Depends(get_current_user)) -> dict:
    document = get_document(document_id, user["tenant_id"], user["role"])
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    return {
        "document_id": document_id, "collection": COLLECTION_NAME,
        "vector_count": get_document_vector_count(document_id, user["tenant_id"]),
    }


@app.get("/api/v1/documents/{document_id}/parents")
def get_document_parents(document_id: str, child_ids: list[str], user: dict = Depends(get_current_user)) -> dict:
    document = get_document(document_id, user["tenant_id"], user["role"])
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    parents = get_parent_chunks(child_ids, user["tenant_id"], user["role"], document_id)
    return {"document_id": document_id, "count": len(parents), "parents": parents}


@app.delete("/api/v1/documents/{document_id}")
def remove_document(document_id: str, admin: dict = Depends(require_admin)) -> dict:
    document = get_document(document_id, admin["tenant_id"], "admin")
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        # Delete retrieval entries before the original object and metadata. The
        # document row remains available if a later provider operation fails,
        # allowing an operator to retry cleanup rather than losing its object key.
        delete_document_vectors(document_id, admin["tenant_id"])
        delete_document_chunks(document_id, admin["tenant_id"])
        delete_object(document["storage_path"])
        delete_document(document_id, admin["tenant_id"])
    except Exception as exc:
        logger.exception("Document deletion was incomplete for %s", document_id)
        raise HTTPException(status_code=503, detail="Document deletion could not be completed.") from exc
    return {"deleted": True, "document_id": document_id, "deleted_from_r2": True}
