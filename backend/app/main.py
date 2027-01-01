from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, UploadFile, status

from app.chunker import chunk_document
from app.database import (
    get_document,
    get_document_chunks,
    initialize_database,
    list_documents,
    save_document_and_chunks,
)
from app.document_parser import (
    DocumentParseError,
    SUPPORTED_EXTENSIONS,
    parse_document,
)


BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BASE_DIR / "storage" / "uploads"
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


app = FastAPI(
    title="Enterprise RAG API",
    description="A simple local-first enterprise document assistant backend.",
    version="0.4.0",
    lifespan=lifespan,
)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/documents/upload", status_code=status.HTTP_201_CREATED)
async def upload_document(file: UploadFile = File(...)) -> dict:
    """Save, parse, chunk and persist an uploaded document."""
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A filename is required.",
        )

    extension = Path(file.filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Unsupported file type. Upload a PDF, DOCX, TXT or MD file.",
        )

    contents = await file.read(MAX_FILE_SIZE + 1)

    if not contents:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file is empty.",
        )

    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Maximum upload size is 10 MB.",
        )

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    document_id = str(uuid4())
    stored_path = UPLOAD_DIR / f"{document_id}{extension}"
    stored_path.write_bytes(contents)

    try:
        parsed = parse_document(stored_path)
        chunks = chunk_document(parsed, extension[1:])

        original_filename = Path(file.filename.replace("\\", "/")).name
        file_type = extension[1:]
        chunking_strategies = {
            "pdf": "recursive_parent_child",
            "md": "structural_heading",
            "txt": "recursive_text",
            "docx": "recursive_text",
        }

        try:
            storage_path = stored_path.relative_to(BASE_DIR).as_posix()
        except ValueError:
            # This fallback is mainly useful for tests that use a temporary
            # upload directory outside the project folder.
            storage_path = stored_path.as_posix()

        document_record = {
            "id": document_id,
            "filename": original_filename,
            "file_type": file_type,
            "storage_path": storage_path,
            "size_bytes": len(contents),
            "character_count": len(parsed.text),
            "page_count": len(parsed.page_texts) if parsed.page_texts is not None else None,
            "chunking_strategy": chunking_strategies[file_type],
            "checksum_sha256": sha256(contents).hexdigest(),
            "status": "processed",
        }

        # The document row and all chunk rows are saved atomically.
        save_document_and_chunks(document_record, chunks)

    except DocumentParseError as exc:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise

    return {
        "document_id": document_id,
        "filename": original_filename,
        "file_type": file_type,
        "size_bytes": len(contents),
        "character_count": len(parsed.text),
        "page_count": document_record["page_count"],
        "chunking_strategy": document_record["chunking_strategy"],
        "chunk_count": len(chunks),
        "stored": True,
        "chunks": [chunk.to_dict() for chunk in chunks],
    }


@app.get("/api/v1/documents")
def get_documents() -> dict:
    """List uploaded documents and their metadata."""
    documents = list_documents()
    return {"count": len(documents), "documents": documents}


@app.get("/api/v1/documents/{document_id}")
def get_document_by_id(document_id: str) -> dict:
    document = get_document(document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return document


@app.get("/api/v1/documents/{document_id}/chunks")
def get_chunks_by_document_id(document_id: str) -> dict:
    document = get_document(document_id)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )

    chunks = get_document_chunks(document_id)
    return {"document_id": document_id, "count": len(chunks), "chunks": chunks}
