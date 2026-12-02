"""Storage schema guarantees: identity, referential cleanup and review shape."""

from __future__ import annotations

import sqlite3

import pytest

from libref.db import MIGRATIONS, apply_migrations, open_db

pytestmark = pytest.mark.integration


def _indexes(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA index_list({table})").fetchall()}


def _columns(conn, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_xinfo({table})").fetchall()}


def _tables(conn) -> set[str]:
    return {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


def test_document_identity_is_the_chunk_id(conn) -> None:
    assert "chunk_id" in _columns(conn, "documents")
    assert "uq_documents_page_chunk" in _indexes(conn, "documents")


def test_derived_rows_follow_their_profile(conn) -> None:
    conn.execute("INSERT INTO libraries(ecosystem, name) VALUES('npm', 'fklib')")
    conn.execute("INSERT INTO versions(library_id, version) VALUES(1, '1')")
    conn.execute(
        "INSERT INTO mining_profiles(id, version_id, name) VALUES(7, 1, 'usage')"
    )
    conn.execute(
        "INSERT INTO seq_patterns(library_id, version_id, profile_id, pattern,"
        " pattern_hash, support) VALUES(1, 1, 7, '[\"a\"]', 'h', 1)"
    )
    conn.execute("DELETE FROM mining_profiles WHERE id=7")
    conn.commit()
    assert conn.execute("SELECT count(*) FROM seq_patterns").fetchone()[0] == 0


def test_call_review_is_one_row_per_call(conn) -> None:
    conn.execute("INSERT INTO libraries(ecosystem, name) VALUES('npm', 'reviewlib')")
    conn.execute("INSERT INTO versions(library_id, version) VALUES(1, '1')")
    conn.execute(
        "INSERT INTO call_instances(call_uid, callee_name, args, repo, caller_file,"
        " line_start, line_end, confidence, library_id, version_id)"
        " VALUES('c1', 'm.g', '[]', 'r', 'a.py', 1, 2, 'AMBIGUOUS', 1, 1)"
    )
    conn.execute(
        "INSERT INTO call_reviews(call_instance_id, status) VALUES(1, 'pending')"
    )
    conn.commit()
    conn.execute("DELETE FROM call_instances WHERE id=1")
    conn.commit()
    assert conn.execute("SELECT count(*) FROM call_reviews").fetchone()[0] == 0


def test_dead_vector_manifest_is_gone(conn) -> None:
    assert "embedding_manifest" not in _tables(conn)


def test_entity_identity_is_the_natural_key(conn) -> None:
    conn.execute("INSERT INTO libraries(ecosystem, name) VALUES('npm', 'datalib')")
    conn.execute("INSERT INTO versions(library_id, version) VALUES(1, '1')")
    conn.execute(
        "INSERT INTO api_entities(library_id, version_id, qualified_name, kind)"
        " VALUES(1, 1, 'pkg.Client', 'class')"
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO api_entities(library_id, version_id, qualified_name, kind)"
            " VALUES(1, 1, 'pkg.Client', 'class')"
        )
    conn.rollback()


def test_fresh_db_applies_every_step(tmp_path) -> None:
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
