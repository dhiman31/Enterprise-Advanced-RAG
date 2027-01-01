from app.chat_service import _format_contexts


def test_context_formatter_preserves_source_metadata():
    text, sources = _format_contexts([
        {
            "context_id": "ctx-1",
            "filename": "handbook.pdf",
            "file_type": "pdf",
            "page_number": 4,
            "heading_path": None,
            "score": 0.82,
            "text": "Employees receive 20 days of annual leave.",
        }
    ])

    assert "[S1]" in text
    assert "handbook.pdf" in text
    assert "20 days" in text
    assert sources[0]["source_id"] == "S1"
    assert sources[0]["page_number"] == 4


def test_context_formatter_handles_markdown_heading_path():
    text, sources = _format_contexts([
        {
            "context_id": "ctx-2",
            "filename": "policy.md",
            "file_type": "md",
            "heading_path": ["Policy", "Approvals"],
            "text": "Manager approval is required.",
        }
    ])

    assert "Policy > Approvals" in text
    assert sources[0]["filename"] == "policy.md"
