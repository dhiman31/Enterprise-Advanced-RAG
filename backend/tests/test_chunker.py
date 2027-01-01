from app.chunker import chunk_document, chunk_markdown, chunk_pdf, recursive_split
from app.document_parser import ParsedDocument


def test_markdown_chunks_follow_heading_structure() -> None:
    markdown = """# Employee Handbook

General information.

## Annual Leave

Employees receive 20 days of annual leave.

### Request Process

Submit requests through the HR portal.

## Sick Leave

Employees receive 10 sick days.
"""

    chunks = chunk_markdown(markdown)

    assert len(chunks) == 4
    assert chunks[0].metadata["heading_path"] == ["Employee Handbook"]
    assert chunks[1].metadata["heading_path"] == ["Employee Handbook", "Annual Leave"]
    assert chunks[2].metadata["heading_path"] == [
        "Employee Handbook",
        "Annual Leave",
        "Request Process",
    ]
    assert chunks[3].metadata["heading_path"] == ["Employee Handbook", "Sick Leave"]
    assert "20 days" in chunks[1].text


def test_markdown_large_section_is_split_and_keeps_heading_context() -> None:
    markdown = "# Policy\n\n" + "\n\n".join(
        [f"Paragraph {number}. " + "Policy details. " * 12 for number in range(8)]
    )

    chunks = chunk_markdown(markdown, chunk_size=180, chunk_overlap=30)

    assert len(chunks) > 1
    assert all(chunk.metadata["heading_path"] == ["Policy"] for chunk in chunks)
    assert all(chunk.text.startswith("Policy\n\n") for chunk in chunks)


def test_markdown_heading_inside_code_fence_is_not_a_heading() -> None:
    markdown = """# Setup

Example:

```markdown
## This is code, not a heading
print('hello')
```
"""

    chunks = chunk_markdown(markdown)

    assert len(chunks) == 1
    assert chunks[0].metadata["heading_path"] == ["Setup"]
    assert "## This is code, not a heading" in chunks[0].text


def test_pdf_creates_one_parent_per_page_and_child_chunks() -> None:
    pages = [
        "Page one. " * 100,
        "Page two. " * 100,
    ]

    chunks = chunk_pdf(pages, chunk_size=250, chunk_overlap=30)
    parents = [chunk for chunk in chunks if chunk.chunk_type == "pdf_parent"]
    children = [chunk for chunk in chunks if chunk.chunk_type == "pdf_child"]

    assert len(parents) == 2
    assert len(children) > 2
    assert all(child.parent_id for child in children)
    assert all(child.parent_id in {parent.chunk_id for parent in parents} for child in children)
    assert {parent.metadata["page_number"] for parent in parents} == {1, 2}
    assert all(child.metadata["page_number"] in {1, 2} for child in children)


def test_pdf_small_page_still_has_one_child() -> None:
    chunks = chunk_pdf(["A short page."], chunk_size=250)

    parents = [chunk for chunk in chunks if chunk.chunk_type == "pdf_parent"]
    children = [chunk for chunk in chunks if chunk.chunk_type == "pdf_child"]

    assert len(parents) == 1
    assert len(children) == 1
    assert children[0].text == parents[0].text
    assert children[0].parent_id == parents[0].chunk_id


def test_recursive_split_respects_size_and_overlap() -> None:
    text = " ".join([f"word{number}" for number in range(100)])
    chunks = recursive_split(text, chunk_size=100, chunk_overlap=20)

    assert len(chunks) > 1
    assert all(len(chunk) <= 100 for chunk in chunks)
    assert all(chunk.strip() for chunk in chunks)


def test_chunk_document_selects_strategy() -> None:
    markdown = ParsedDocument(text="# Policy\n\nEmployees receive leave.")
    md_chunks = chunk_document(markdown, "md")
    assert md_chunks[0].chunk_type == "markdown_section"

    pdf = ParsedDocument(text="A PDF page.", page_texts=["A PDF page."])
    pdf_chunks = chunk_document(pdf, "pdf")
    assert [chunk.chunk_type for chunk in pdf_chunks] == ["pdf_parent", "pdf_child"]


def test_chunk_document_handles_plain_text() -> None:
    text = ParsedDocument(text="First paragraph.\n\nSecond paragraph.")
    chunks = chunk_document(text, ".txt")
    assert chunks[0].chunk_type == "paragraph"
