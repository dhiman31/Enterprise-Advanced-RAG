"""Shared Neon/PostgreSQL connection management.

The application deliberately keeps no local database fallback. A missing
DATABASE_URL is a configuration error rather than a reason to silently write
persistent data to an ephemeral filesystem.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

import psycopg
from dotenv import load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row

load_dotenv()


def _database_conninfo() -> str:
    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is required. Set it to your Neon PostgreSQL connection string."
        )

    # Parse and rebuild rather than appending query parameters to the URL by
    # hand. This preserves Neon pooler parameters and avoids malformed URLs.
    parameters = conninfo_to_dict(database_url)
    parameters.setdefault("sslmode", "require")
    parameters.setdefault("connect_timeout", "10")
    return make_conninfo(**parameters)


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Yield a short-lived connection; commit on success and roll back on error.

    Psycopg's connection context manager also closes the connection when the
    block exits, which is important for serverless deployments and Neon.
    """
    with psycopg.connect(_database_conninfo(), row_factory=dict_row) as connection:
        yield connection
