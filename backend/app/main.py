from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, UploadFile, status

from app.document_parser import DocumentParseError, SUPPORTED_EXTENSIONS, parse_document


BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BASE_DIR / "storage" / "uploads"
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB for the first local version

app = FastAPI(
    title="Enterprise RAG API",
    description="A simple local-first enterprise document assistant backend.",
    version="0.1.0",
)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/v1/documents/upload", status_code=status.HTTP_201_CREATED)
async def upload_document(file: UploadFile = File(...)) -> dict:
    """Save an uploaded file locally, parse it, and return the extracted text."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="A filename is required.")

    extension = Path(file.filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail="Unsupported file type. Upload a PDF, DOCX, TXT or MD file.",
        )

    # Read one byte beyond the limit so oversized files can be detected.
    contents = await file.read(MAX_FILE_SIZE + 1)
    if not contents:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Maximum upload size is 10 MB.")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    # Never use the user's filename as the stored path.
    document_id = str(uuid4())
    stored_path = UPLOAD_DIR / f"{document_id}{extension}"
    stored_path.write_bytes(contents)

    try:
        parsed = parse_document(stored_path)
    except DocumentParseError as exc:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "document_id": document_id,
        "filename": Path(file.filename.replace("\\", "/")).name,
        "file_type": extension[1:],
        "size_bytes": len(contents),
        "character_count": len(parsed.text),
        "page_count": len(parsed.page_texts) if parsed.page_texts is not None else None,
        "page_texts": parsed.page_texts,
        "extracted_text": parsed.text,
    }
