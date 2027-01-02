import pytest
from psycopg.conninfo import conninfo_to_dict

from app import db


def test_database_url_is_required(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        db._database_conninfo()


def test_neon_connection_defaults_to_tls_and_connection_timeout(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:password@host.example/db")
    parameters = conninfo_to_dict(db._database_conninfo())

    assert parameters["sslmode"] == "require"
    assert parameters["connect_timeout"] == "10"


def test_explicit_ssl_mode_is_preserved(monkeypatch):
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql://user:password@host.example/db?sslmode=verify-full",
    )
    parameters = conninfo_to_dict(db._database_conninfo())

    assert parameters["sslmode"] == "verify-full"
