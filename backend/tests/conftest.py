"""Test helpers for isolated Neon/PostgreSQL integration schemas.

Set TEST_DATABASE_URL to a dedicated Neon test branch/database before running
PostgreSQL-backed tests. The suite never falls back to DATABASE_URL, preventing
an accidental test run against the application's primary database.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from uuid import uuid4

import pytest
from dotenv import load_dotenv

load_dotenv()


@pytest.fixture
def postgres_schema(monkeypatch):
    test_database_url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not test_database_url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests.")

    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row

    from app import chat_store, database, db, sparse_store

    schema_name = f"test_{uuid4().hex}"
    with psycopg.connect(test_database_url, connect_timeout=10) as admin_connection:
        admin_connection.execute(
            sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema_name))
        )

    @contextmanager
    def isolated_connection():
        with psycopg.connect(
            test_database_url,
            row_factory=dict_row,
            connect_timeout=10,
        ) as connection:
            connection.execute(
                sql.SQL("SET search_path TO {}").format(sql.Identifier(schema_name))
            )
            yield connection

    try:
        # Modules import get_connection directly, so patch each imported reference.
        for module in (db, database, chat_store, sparse_store):
            monkeypatch.setattr(module, "get_connection", isolated_connection)

        database.initialize_database()
        chat_store.initialize_chat_database()
        sparse_store.initialize_sparse_store()
        yield schema_name
    finally:
        with psycopg.connect(test_database_url, connect_timeout=10) as admin_connection:
            admin_connection.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                    sql.Identifier(schema_name)
                )
            )
