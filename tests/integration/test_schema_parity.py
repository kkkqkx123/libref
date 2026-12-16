"""Schema parity: the PostgreSQL script must project the SQLite shape.

``db/schema.py`` is the single definition of the metadata schema; the
PostgreSQL script is its projection for fresh deployments. This static check
parses both and fails on drift: same tables, same columns per table, same
tenant flags, same index names. Intentional divergences live in the allowlists
below, so a new one cannot slip in silently. A live PostgreSQL instance only
adds the execution check and is not required for the parse check.
"""

from __future__ import annotations

import os
import re
import sqlite3

import pytest

from libref.db import apply_migrations
from libref.db.conn import DEFAULT_BUSY_TIMEOUT_MS, DEFAULT_CACHE_KIB
from libref.db.contract import DbIntegrityError
from libref.db.postgres_schema import POSTGRES_SCHEMA_SQL

_PG_URL = os.environ.get("LIBREF_TEST_POSTGRES_URL", "")

needs_pg = pytest.mark.skipif(not _PG_URL, reason="LIBREF_TEST_POSTGRES_URL not set")

SQLITE_ONLY_TABLES = frozenset({"schema_migrations", "sqlite_sequence"})

PG_ONLY_COLUMNS = {("documents", "content_tsv")}
PG_ONLY_INDEXES = frozenset({"idx_documents_tsv", "idx_documents_title_trgm"})

_CONSTRAINT_WORDS = frozenset({"UNIQUE", "PRIMARY", "CHECK", "CONSTRAINT", "FOREIGN"})


def _sqlite_shape() -> tuple[dict[str, set[str]], set[str]]:
    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    tables = {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'documents_fts%'"
        )
    }
    columns = {
        table: {str(row[1]) for row in conn.execute(f'PRAGMA table_xinfo("{table}")')}
        for table in tables
    }
    indexes = {
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
            " AND name NOT LIKE 'sqlite_autoindex%'"
        )
    }
    conn.close()
    return columns, indexes


def _pg_shape() -> tuple[dict[str, set[str]], set[str]]:
    columns: dict[str, set[str]] = {}
    for match in re.finditer(
        r"CREATE TABLE IF NOT EXISTS (\w+)\((.*?)\n\);",
        POSTGRES_SCHEMA_SQL,
        re.DOTALL,
    ):
        table, body = match.group(1), match.group(2)
        names: set[str] = set()
        for line in body.splitlines():
            if not line.startswith("  ") or line.startswith("   "):
                continue
            token = line.strip().split()[0].rstrip(",")
            name = token.split("(")[0]
            if name.upper() in _CONSTRAINT_WORDS:
                continue
            if not name.replace("_", "").isalnum():
                continue
            names.add(name)
        columns[table] = names
    indexes = set(
        re.findall(r"CREATE (?:UNIQUE )?INDEX IF NOT EXISTS (\w+)", POSTGRES_SCHEMA_SQL)
    )
    return columns, indexes


def test_table_and_column_parity() -> None:
    sqlite_columns, sqlite_indexes = _sqlite_shape()
    pg_columns, pg_indexes = _pg_shape()
    sqlite_tables = set(sqlite_columns) - SQLITE_ONLY_TABLES
    assert sqlite_tables == set(pg_columns), sorted(sqlite_tables ^ set(pg_columns))
    for table in sorted(sqlite_tables):
        extra_pg = {col for (name, col) in PG_ONLY_COLUMNS if name == table}
        assert sqlite_columns[table] - pg_columns[table] == set(), (
            table,
            sorted(sqlite_columns[table] - pg_columns[table]),
        )
        assert pg_columns[table] - sqlite_columns[table] == extra_pg, (
            table,
            sorted(pg_columns[table] - sqlite_columns[table]),
        )

    assert sqlite_indexes - pg_indexes == set(), sorted(sqlite_indexes - pg_indexes)
    assert pg_indexes - sqlite_indexes == PG_ONLY_INDEXES, sorted(
        pg_indexes - sqlite_indexes
    )


def test_tenant_flag_parity() -> None:
    sqlite_columns, _ = _sqlite_shape()
    pg_columns, _ = _pg_shape()
    sqlite_tenants = {t for t, cols in sqlite_columns.items() if "tenant_id" in cols}
    pg_tenants = {t for t, cols in pg_columns.items() if "tenant_id" in cols}
    assert sqlite_tenants == pg_tenants, sorted(sqlite_tenants ^ pg_tenants)


class _SqliteSettings:
    metadata_backend = "sqlite"
    fulltext_backend = "fts5"
    db_path = ""
    sqlite_busy_timeout_ms = DEFAULT_BUSY_TIMEOUT_MS
    sqlite_cache_kib = DEFAULT_CACHE_KIB


class _PostgresSettings:
    metadata_backend = "postgres"
    fulltext_backend = "postgres"
    postgres_url = _PG_URL
    postgres_pool_size = 2
    postgres_timeout = 5.0


def _fresh_postgres(url: str) -> None:
    import psycopg

    parsed = psycopg.conninfo.conninfo_to_dict(url)
    dbname = (parsed.get("dbname") or "postgres").replace('"', "")
    admin = dict(parsed, dbname="postgres")
    with psycopg.connect(**admin, autocommit=True) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{dbname}"')


@needs_pg
def test_schema_parity_on_live_postgres(tmp_path) -> None:
    from libref.db.assembly import build_metadata_session

    sqlite_settings = _SqliteSettings()
    sqlite_settings.db_path = str(tmp_path / "parity.db")
    sqlite_session = build_metadata_session(sqlite_settings)
    sqlite_session.apply_migrations()
    _fresh_postgres(_PG_URL)
    pg_session = build_metadata_session(_PostgresSettings())
    pg_session.apply_migrations()
    try:
        sqlite_tables = {
            str(row[0])
            for row in sqlite_session.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
                " AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'documents_fts%'"
            ).fetchall()
        } - SQLITE_ONLY_TABLES
        pg_tables = {
            str(row[0])
            for row in pg_session.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname='public'"
            ).fetchall()
        }
        assert sqlite_tables == pg_tables, sorted(sqlite_tables ^ pg_tables)
        for table in sorted(sqlite_tables):
            assert sqlite_session.table_has_tenant(table) == (
                pg_session.table_has_tenant(table)
            ), table

        # One behavioural check of the shared contract: block identity is the
        # chunk id, and the ordering column is not a unique key.
        for session in (sqlite_session, pg_session):
            lib = session.insert(
                "INSERT INTO libraries(ecosystem, name) VALUES(?, ?)",
                ("npm", "parity-lib"),
            )
            ver = session.insert(
                "INSERT INTO versions(library_id, version) VALUES(?, ?)",
                (lib, "1.0.0"),
            )
            page = session.insert(
                "INSERT INTO pages(version_id, url) VALUES(?, ?)",
                (ver, "https://example.com/p"),
            )
            for chunk, body in (("c1", "first"), ("c2", "second")):
                session.insert(
                    "INSERT INTO documents(library_id, version_id, page_id, url,"
                    " content, metadata, sort_order) VALUES(?,?,?,?,?,?,?)",
                    (
                        lib,
                        ver,
                        page,
                        "https://example.com/p",
                        body,
                        f'{{"chunk_id": "{chunk}"}}',
                        0,
                    ),
                )
            with pytest.raises(DbIntegrityError):
                session.insert(
                    "INSERT INTO documents(library_id, version_id, page_id, url,"
                    " content, metadata, sort_order) VALUES(?,?,?,?,?,?,?)",
                    (
                        lib,
                        ver,
                        page,
                        "https://example.com/p",
                        "duplicate",
                        '{"chunk_id": "c1"}',
                        1,
                    ),
                )
    finally:
        sqlite_session.close()
        pg_session.close()
