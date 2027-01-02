from pathlib import Path

import pytest
from docx import Document

from app.document_parser import DocumentParseError, parse_document


def test_parse_txt_file(tmp_path: Path) -> None:
    file_path = tmp_path / "policy.txt"
    file_path.write_text("Employees can work remotely.", encoding="utf-8")

    result = parse_document(file_path)

    assert result.text == "Employees can work remotely."
    assert result.page_texts is None


def test_parse_markdown_file(tmp_path: Path) -> None:
    file_path = tmp_path / "policy.md"
    file_path.write_text("# Leave policy\n\nEmployees get leave.", encoding="utf-8")

    result = parse_document(file_path)

    assert "# Leave policy" in result.text
    assert "Employees get leave." in result.text


def test_parse_docx_file_including_table(tmp_path: Path) -> None:
    file_path = tmp_path / "policy.docx"
    document = Document()
    document.add_paragraph("Leave policy")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Annual leave"
    table.cell(0, 1).text = "20 days"
    document.save(file_path)

    result = parse_document(file_path)

    assert "Leave policy" in result.text
    assert "Annual leave | 20 days" in result.text


def test_reject_unsupported_file(tmp_path: Path) -> None:
    file_path = tmp_path / "notes.xlsx"
    file_path.write_text("not supported", encoding="utf-8")

    with pytest.raises(DocumentParseError, match="Unsupported file type"):
        parse_document(file_path)


def test_reject_empty_text_file(tmp_path: Path) -> None:
    file_path = tmp_path / "empty.txt"
    file_path.write_text("   ", encoding="utf-8")

    with pytest.raises(DocumentParseError, match="empty"):
        parse_document(file_path)


def test_parse_text_from_bytes_without_disk(tmp_path: Path) -> None:
    from app.document_parser import parse_document_bytes

    result = parse_document_bytes(b"Cloud stored source code", ".txt")
    assert result.text == "Cloud stored source code"
    assert not list(tmp_path.iterdir())
