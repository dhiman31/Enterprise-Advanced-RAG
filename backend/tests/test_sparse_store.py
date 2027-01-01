from app import sparse_store

def _chunk(chunk_id, text):
    return {"chunk_id": chunk_id, "text": text, "chunk_type": "paragraph", "metadata": {}}

def test_sparse_search_enforces_tenant_and_role(tmp_path, monkeypatch):
    monkeypatch.setattr(sparse_store, "SPARSE_DB_PATH", tmp_path / "fts.sqlite3")
    sparse_store.index_document_chunks(document_id="a", tenant_id="t1",
        allowed_roles=["employee"], filename="a.txt", file_type="txt",
        chunks=[_chunk("a1", "RouteGrid failed delivery reason code")])
    sparse_store.index_document_chunks(document_id="b", tenant_id="t1",
        allowed_roles=["hr"], filename="b.txt", file_type="txt",
        chunks=[_chunk("b1", "RouteGrid salary review confidential")])
    sparse_store.index_document_chunks(document_id="c", tenant_id="t2",
        allowed_roles=["employee"], filename="c.txt", file_type="txt",
        chunks=[_chunk("c1", "RouteGrid failed delivery reason code")])
    assert [x["chunk_id"] for x in sparse_store.sparse_search("RouteGrid reason", "t1", "employee")] == ["a1"]
    assert [x["chunk_id"] for x in sparse_store.sparse_search("salary review", "t1", "employee")] == []
    assert [x["chunk_id"] for x in sparse_store.sparse_search("salary review", "t1", "hr")] == ["b1"]
    assert {x["chunk_id"] for x in sparse_store.sparse_search("RouteGrid", "t1", "admin")} == {"a1", "b1"}
    assert [x["chunk_id"] for x in sparse_store.sparse_search("RouteGrid", "t2", "employee")] == ["c1"]

def test_delete_is_tenant_scoped(tmp_path, monkeypatch):
    monkeypatch.setattr(sparse_store, "SPARSE_DB_PATH", tmp_path / "fts.sqlite3")
    for tenant in ("t1", "t2"):
        sparse_store.index_document_chunks(document_id="same", tenant_id=tenant,
            allowed_roles=["employee"], filename="x.txt", file_type="txt",
            chunks=[_chunk(tenant, "zebra delivery policy")])
    sparse_store.delete_document_chunks("same", "t1")
    assert sparse_store.sparse_search("zebra", "t1", "employee") == []
    assert len(sparse_store.sparse_search("zebra", "t2", "employee")) == 1

def test_query_parser_does_not_pass_fts_operators():
    assert sparse_store._fts_query('alpha OR beta "gamma"') == '"alpha" OR "or" OR "beta" OR "gamma"'
