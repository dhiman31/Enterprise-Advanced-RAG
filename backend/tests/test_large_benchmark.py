"""Fast checks for the generated large benchmark; no model or Qdrant needed."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "evaluation" / "large_v1"


def norm(value: str) -> str:
    return " ".join(value.split())


def markdown_sections(text: str) -> dict[str, str]:
    result = {}
    current = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            result[current] = []
        elif current is not None:
            result[current].append(line)
    return {key: "\n".join(lines) for key, lines in result.items()}


def test_question_counts_and_tenant_balance():
    data = json.loads((EVAL / "datasets" / "large_240.json").read_text(encoding="utf-8"))
    noanswer = json.loads((EVAL / "datasets" / "unanswerable_40.json").read_text(encoding="utf-8"))
    assert len(data["queries"]) == 240
    assert len(noanswer["queries"]) == 40
    assert sum(q["tenant_slug"] == "northstar-analytics" for q in data["queries"]) == 120
    assert sum(q["tenant_slug"] == "bluepeak-logistics" for q in data["queries"]) == 120


def test_all_answerable_questions_have_exact_evidence():
    data = json.loads((EVAL / "datasets" / "large_240.json").read_text(encoding="utf-8"))
    manifest = json.loads((EVAL / "corpus_manifest.json").read_text(encoding="utf-8"))
    by_name = {doc["filename"]: doc for doc in manifest["documents"]}
    cached = {}
    for query in data["queries"]:
        assert query["relevant_sources"]
        for source in query["relevant_sources"]:
            doc = by_name[source["filename"]]
            assert doc["tenant_id"] == query["tenant_id"]
            assert query["role"] == "admin" or query["role"] in doc["allowed_roles"]
            path = ROOT / doc["relative_path"]
            if source["filename"] not in cached:
                if doc["file_type"] == "pdf":
                    import fitz
                    pdf = fitz.open(path)
                    cached[source["filename"]] = [page.get_text() for page in pdf]
                    pdf.close()
                else:
                    cached[source["filename"]] = markdown_sections(path.read_text(encoding="utf-8"))
            if "page_number" in source:
                actual = cached[source["filename"]][source["page_number"] - 1]
            else:
                key = source["heading_path"][-1]
                actual = cached[source["filename"]][key]
            assert norm(source["evidence_quote"]) in norm(actual), query["id"]


def test_unanswerable_questions_have_no_gold_evidence():
    data = json.loads((EVAL / "datasets" / "unanswerable_40.json").read_text(encoding="utf-8"))
    assert len(data["queries"]) == 40
    assert all(q["should_abstain"] is True for q in data["queries"])
    assert all(q["expected_answer"] is None and q["relevant_sources"] == [] for q in data["queries"])


def test_pdf_pages_are_full_length():
    manifest = json.loads((EVAL / "corpus_manifest.json").read_text(encoding="utf-8"))
    import fitz
    pages_seen = 0
    for doc in manifest["documents"]:
        if doc["file_type"] != "pdf":
            continue
        pdf = fitz.open(ROOT / doc["relative_path"])
        assert len(pdf) == 5
        for page in pdf:
            assert len(re.findall(r"\b[\w'-]+\b", page.get_text())) >= 750
            pages_seen += 1
        pdf.close()
    assert pages_seen == 65


def test_markdown_sections_are_substantial():
    manifest = json.loads((EVAL / "corpus_manifest.json").read_text(encoding="utf-8"))
    section_count = 0
    for doc in manifest["documents"]:
        if doc["file_type"] != "md":
            continue
        sections = markdown_sections((ROOT / doc["relative_path"]).read_text(encoding="utf-8"))
        assert len(sections) == 5
        for section in sections.values():
            assert len(re.findall(r"\b[\w'-]+\b", section)) >= 750
            section_count += 1
    assert section_count == 65


def test_benchmark_has_hard_multi_evidence_and_term_questions():
    data = json.loads((EVAL / "datasets" / "large_240.json").read_text(encoding="utf-8"))
    assert sum(q["question_type"] == "multi_evidence" for q in data["queries"]) == 20
    assert sum(q["keyword_mode"] == "explicit_tenant_term" for q in data["queries"]) >= 50
