"""Format-aware document chunking for the first local RAG version."""

from dataclasses import asdict, dataclass, field
import re
from uuid import uuid4

from app.document_parser import ParsedDocument


DEFAULT_CHUNK_SIZE = 900
DEFAULT_CHUNK_OVERLAP = 120


@dataclass
class DocumentChunk:
    chunk_id: str
    text: str
    chunk_type: str
    parent_id: str | None = None
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def chunk_document(
    parsed: ParsedDocument,
    file_type: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[DocumentChunk]:
    """Choose a chunking strategy based on the original file type."""
    if chunk_size < 100:
        raise ValueError("chunk_size must be at least 100 characters.")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be >= 0 and smaller than chunk_size.")

    file_type = file_type.lower().lstrip(".")

    if file_type == "md":
        return chunk_markdown(parsed.text, chunk_size, chunk_overlap)
    if file_type == "pdf":
        return chunk_pdf(parsed.page_texts or [parsed.text], chunk_size, chunk_overlap)
    if file_type in {"txt", "docx"}:
        return chunk_plain_text(parsed.text, chunk_size, chunk_overlap)

    raise ValueError(f"No chunking strategy is available for '{file_type}'.")


def chunk_markdown(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[DocumentChunk]:
    """Chunk Markdown by heading hierarchy, keeping each chunk's heading path."""
    sections = _read_markdown_sections(text)
    chunks: list[DocumentChunk] = []

    for section in sections:
        heading_path = section["heading_path"]
        body = section["body"].strip()
        if not body:
            continue

        heading = " > ".join(heading_path) if heading_path else "Document content"
        blocks = _split_markdown_blocks(body)
        grouped_blocks: list[str] = []
        current = ""

        for block in blocks:
            # Keep tables and fenced code blocks intact where possible.
            if len(block) > chunk_size and not _is_table_or_code(block):
                block_parts = recursive_split(block, chunk_size, chunk_overlap)
            else:
                block_parts = [block]

            for part in block_parts:
                candidate = f"{current}\n\n{part}".strip() if current else part
                if current and len(candidate) > chunk_size:
                    grouped_blocks.append(current)
                    current = part
                else:
                    current = candidate

        if current:
            grouped_blocks.append(current)

        for part_number, block_text in enumerate(grouped_blocks, start=1):
            chunks.append(
                DocumentChunk(
                    chunk_id=str(uuid4()),
                    text=f"{heading}\n\n{block_text}".strip(),
                    chunk_type="markdown_section",
                    metadata={
                        "heading_path": heading_path,
                        "section_title": heading_path[-1] if heading_path else None,
                        "part": part_number,
                        "source_type": "markdown",
                    },
                )
            )

    return chunks


def chunk_pdf(
    page_texts: list[str],
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[DocumentChunk]:
    """Create one parent per PDF page and recursively split it into child chunks.

    Retrieval will search child chunks, fetch their parent pages, and deduplicate
    parents by parent_id before building the final LLM context.
    """
    chunks: list[DocumentChunk] = []

    for page_number, page_text in enumerate(page_texts, start=1):
        page_text = page_text.strip()
        if not page_text:
            continue

        parent_id = str(uuid4())
        chunks.append(
            DocumentChunk(
                chunk_id=parent_id,
                text=page_text,
                chunk_type="pdf_parent",
                metadata={
                    "page_number": page_number,
                    "page_start": page_number,
                    "page_end": page_number,
                    "source_type": "pdf",
                },
            )
        )

        child_texts = recursive_split(page_text, chunk_size, chunk_overlap)
        for child_number, child_text in enumerate(child_texts, start=1):
            chunks.append(
                DocumentChunk(
                    chunk_id=str(uuid4()),
                    text=child_text,
                    chunk_type="pdf_child",
                    parent_id=parent_id,
                    metadata={
                        "page_number": page_number,
                        "child_number": child_number,
                        "source_type": "pdf",
                    },
                )
            )

    return chunks


def recursive_split(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split text using paragraph, line, sentence, word, then character boundaries."""
    if chunk_size < 1:
        raise ValueError("chunk_size must be positive.")
    if chunk_overlap < 0 or chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be >= 0 and smaller than chunk_size.")

    text = text.strip()
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    separators = ["\n\n", "\n", ". ", " ", ""]
    return _recursive_split(text, chunk_size, chunk_overlap, separators)


def _recursive_split(
    text: str,
    chunk_size: int,
    chunk_overlap: int,
    separators: list[str],
) -> list[str]:
    if len(text) <= chunk_size:
        return [text.strip()] if text.strip() else []

    separator = next((item for item in separators if item and item in text), "")
    if not separator:
        return _split_by_characters(text, chunk_size, chunk_overlap)

    pieces = text.split(separator)
    split_pieces: list[str] = []

    for index, piece in enumerate(pieces):
        if not piece:
            continue
        if index < len(pieces) - 1:
            piece += separator

        if len(piece) > chunk_size:
            next_separators = separators[separators.index(separator) + 1 :]
            split_pieces.extend(
                _recursive_split(piece, chunk_size, chunk_overlap, next_separators)
            )
        else:
            split_pieces.append(piece)

    return _merge_pieces(split_pieces, chunk_size, chunk_overlap)


def _merge_pieces(pieces: list[str], chunk_size: int, chunk_overlap: int) -> list[str]:
    chunks: list[str] = []
    current = ""

    for piece in pieces:
        piece = piece.strip()
        if not piece:
            continue

        candidate = f"{current} {piece}".strip() if current else piece
        if current and len(candidate) > chunk_size:
            chunks.append(current)
            overlap = current[-chunk_overlap:] if chunk_overlap else ""
            current = f"{overlap} {piece}".strip()

            # A long overlap plus a large piece must not create an oversized chunk.
            if len(current) > chunk_size:
                current = piece
        else:
            current = candidate

    if current:
        chunks.append(current)

    return chunks


def _split_by_characters(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    chunks: list[str] = []
    step = chunk_size - chunk_overlap
    for start in range(0, len(text), step):
        part = text[start : start + chunk_size].strip()
        if part:
            chunks.append(part)
        if start + chunk_size >= len(text):
            break
    return chunks


def chunk_plain_text(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[DocumentChunk]:
    parts = recursive_split(text, chunk_size, chunk_overlap)
    return [
        DocumentChunk(
            chunk_id=str(uuid4()),
            text=part,
            chunk_type="paragraph",
            metadata={"part": index, "source_type": "plain_text"},
        )
        for index, part in enumerate(parts, start=1)
    ]


def _read_markdown_sections(text: str) -> list[dict]:
    sections: list[dict] = []
    heading_stack: list[tuple[int, str]] = []
    current_body: list[str] = []
    inside_fence = False

    def save_section() -> None:
        body = "\n".join(current_body).strip()
        if body:
            sections.append(
                {
                    "heading_path": [title for _, title in heading_stack],
                    "body": body,
                }
            )

    for line in text.splitlines():
        if line.strip().startswith(("```", "~~~")):
            inside_fence = not inside_fence
            current_body.append(line)
            continue

        heading_match = None if inside_fence else re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if heading_match:
            save_section()
            current_body.clear()

            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
        else:
            current_body.append(line)

    save_section()

    if not sections and text.strip():
        return [{"heading_path": [], "body": text.strip()}]
    return sections


def _split_markdown_blocks(text: str) -> list[str]:
    blocks: list[str] = []
    current: list[str] = []
    inside_fence = False

    for line in text.splitlines():
        if line.strip().startswith(("```", "~~~")):
            inside_fence = not inside_fence
            current.append(line)
        elif not line.strip() and not inside_fence:
            block = "\n".join(current).strip()
            if block:
                blocks.append(block)
            current = []
        else:
            current.append(line)

    block = "\n".join(current).strip()
    if block:
        blocks.append(block)
    return blocks


def _is_table_or_code(block: str) -> bool:
    lines = block.splitlines()
    is_code = block.lstrip().startswith(("```", "~~~"))
    is_table = len(lines) > 1 and any("|" in line for line in lines)
    return is_code or is_table
