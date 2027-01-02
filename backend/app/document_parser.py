from dataclasses import dataclass
from pathlib import Path
from io import BytesIO
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}

class DocumentParseError(Exception):
    """Raised when a document cannot be parsed into text."""

@dataclass
class ParsedDocument:
    text: str
    # PDF page text is kept separately so later chunks can retain page citations.
    # DOCX, TXT and Markdown do not have reliable fixed page numbers.
    page_texts: list[str] | None = None

def parse_document(file_path: Path) -> ParsedDocument:
    """Extract text from a supported document on disk (legacy/test helper)."""
    return parse_document_bytes(file_path.read_bytes(), file_path.suffix)


def parse_document_bytes(contents: bytes, filename_or_extension: str) -> ParsedDocument:
    """Extract text directly from uploaded bytes without writing to local disk."""
    extension = Path(filename_or_extension).suffix.lower()
    if not extension and filename_or_extension.startswith("."):
        extension = filename_or_extension.lower()

    if extension not in SUPPORTED_EXTENSIONS:
        raise DocumentParseError(
            f"Unsupported file type '{extension}'. Supported types: PDF, DOCX, TXT and MD."
        )

    try:
        if extension == ".pdf":
            return _parse_pdf_stream(BytesIO(contents))
        if extension == ".docx":
            return _parse_docx_stream(BytesIO(contents))
        return _parse_text_bytes(contents)
    except DocumentParseError:
        raise
    except Exception as exc:
        raise DocumentParseError(f"Could not parse this {extension[1:].upper()} file.") from exc


def _parse_pdf(file_path: Path) -> ParsedDocument:
    return _parse_pdf_stream(str(file_path))


def _parse_pdf_stream(source) -> ParsedDocument:
    reader = PdfReader(source)

    if reader.is_encrypted:
        raise DocumentParseError("Password-protected PDF files are not supported.")

    page_texts = [(page.extract_text() or "").strip() for page in reader.pages]
    text = "\n\n".join(page_text for page_text in page_texts if page_text)

    if not text.strip():
        raise DocumentParseError(
            "No selectable text was found in this PDF. It may be scanned or empty; OCR is not supported yet."
        )

    return ParsedDocument(text=text, page_texts=page_texts)


def _parse_docx(file_path: Path) -> ParsedDocument:
    return _parse_docx_stream(str(file_path))


def _parse_docx_stream(source) -> ParsedDocument:
    document = Document(source)
    parts: list[str] = []

    # Read paragraphs and tables in the same order they appear in the document.
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            value = block.text.strip()
            if value:
                parts.append(value)
        elif isinstance(block, Table):
            # Many business documents store useful information in tables.
            for row in block.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))

    text = "\n\n".join(parts).strip()
    if not text:
        raise DocumentParseError("No text was found in this DOCX file.")

    return ParsedDocument(text=text)


def _parse_text_file(file_path: Path) -> ParsedDocument:
    return _parse_text_bytes(file_path.read_bytes())


def _parse_text_bytes(contents: bytes) -> ParsedDocument:
    try:
        text = contents.decode("utf-8-sig").strip()
    except UnicodeDecodeError as exc:
        raise DocumentParseError("Text files must use UTF-8 encoding.") from exc

    if not text:
        raise DocumentParseError("This file is empty or contains no readable text.")

    # Markdown is intentionally kept as Markdown text in this first version.
    return ParsedDocument(text=text)
