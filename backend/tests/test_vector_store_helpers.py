from app.chunker import DocumentChunk
from app.vector_store import get_searchable_chunks


def test_pdf_parent_is_not_selected_for_embedding():
    chunks = [
        DocumentChunk(chunk_id="parent", text="Whole page", chunk_type="pdf_parent"),
        DocumentChunk(
            chunk_id="child-1",
            text="Part of page",
            chunk_type="pdf_child",
            parent_id="parent",
        ),
    ]

    searchable = get_searchable_chunks(chunks)

    assert [chunk.chunk_id for chunk in searchable] == ["child-1"]


def test_markdown_and_regular_text_chunks_are_searchable():
    chunks = [
        DocumentChunk(chunk_id="md-1", text="Policy section", chunk_type="markdown_section"),
        DocumentChunk(chunk_id="txt-1", text="Text paragraph", chunk_type="paragraph"),
    ]

    searchable = get_searchable_chunks(chunks)

    assert [chunk.chunk_id for chunk in searchable] == ["md-1", "txt-1"]
