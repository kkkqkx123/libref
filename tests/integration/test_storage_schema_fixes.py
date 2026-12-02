"""Storage schema fixes: stage verification for index, identity, integrity and manifest."""

from __future__ import annotations

import sqlite3

import pytest

from libref.db import MIGRATIONS, apply_migrations, open_db

pytestmark = pytest.mark.integration


def _indexes(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA index_list({table})").fetchall()}


def _columns(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_xinfo({table})").fetchall()}


def test_migration_chain_has_storage_stages(conn) -> None:
    names = {m.name for m in MIGRATIONS}
    assert {
        "index-governance",
        "document-identity",
        "integrity-tenant",
        "ops-vector-manifest",
    } <= names


def test_stage_indexes_present(conn) -> None:
    assert "idx_api_entities_version_name" in _indexes(conn, "api_entities")
    assert "idx_documents_version_page_sort" in _indexes(conn, "documents")
    assert "idx_seq_patterns_profile_support" in _indexes(conn, "seq_patterns")
    assert "idx_feature_nodes_profile_parent" in _indexes(conn, "feature_nodes")
    assert "idx_api_clusters_profile" in _indexes(conn, "api_clusters")


def test_document_identity_column_and_unique(conn) -> None:
    assert "chunk_id" in _columns(conn, "documents")
    idx = _indexes(conn, "documents")
    assert "uq_documents_page_chunk" in idx


def test_tenant_unique_and_guards(conn) -> None:
    conn.execute(
        "INSERT INTO libraries(ecosystem, name, tenant_id) VALUES(?, ?, ?)",
        ("npm", "tenant-lib", "t1"),
    )
    conn.execute(
        "INSERT INTO libraries(ecosystem, name, tenant_id) VALUES(?, ?, ?)",
        ("npm", "tenant-lib", "t2"),
    )
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO libraries(ecosystem, name, tenant_id) VALUES(?, ?, ?)",
            ("npm", "tenant-lib", "t1"),
        )
    conn.rollback()
    triggers = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger'"
        ).fetchall()
    }
    assert "trg_call_instances_source_guard" in triggers
    assert "trg_seq_patterns_profile_guard" in triggers


def test_reference_guard_rejects_dangling_profile(conn) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO seq_patterns(library_id, version_id, profile_id,"
            " pattern, support) VALUES(1, 1, 999999, '[]', 1)"
        )
    conn.rollback()


def test_embedding_manifest_present(conn) -> None:
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "embedding_manifest" in tables


def test_postgres_schema_parity() -> None:
    from libref.db import postgres_schema as pg

    sql = pg.POSTGRES_SCHEMA_SQL
    for token in (
        "idx_api_entities_version_name",
        "idx_documents_version_page_sort",
        "idx_seq_patterns_profile_support",
        "embedding_manifest",
        "uq_documents_page_chunk",
        "UNIQUE(tenant_id, ecosystem, name)",
        "UNIQUE(tenant_id, library_id, version)",
        "UNIQUE(tenant_id, name)",
    ):
        assert token in sql


def test_fresh_db_applies_all_including_stages(tmp_path) -> None:
    c = open_db(tmp_path / "stages.db")
    try:
        applied = apply_migrations(c)
        assert applied == [m.version for m in MIGRATIONS]
        assert _indexes(c, "documents") >= {
            "idx_documents_version_page_sort",
            "uq_documents_page_chunk",
        }
    finally:
        c.close()
