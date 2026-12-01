"""Hand-computed checks for signature missing rate alignment."""

from __future__ import annotations

import sqlite3


def _seed_db() -> tuple[sqlite3.Connection, int]:
    from libref.db import apply_migrations

    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    conn.execute("INSERT INTO libraries(ecosystem, name) VALUES ('custom', 'demo')")
    library_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    conn.execute(
        "INSERT INTO versions(library_id, version) VALUES (?, 'v1')", (library_id,)
    )
    version_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    return conn, version_id


def _add_entity(conn, version_id, name, signature):
    library_id = conn.execute(
        "SELECT library_id FROM versions WHERE id=?", (version_id,)
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO api_entities(entity_uid, library_id, version_id,"
        " qualified_name, kind, signature)"
        " VALUES (?, ?, ?, ?, 'function', ?)",
        (f"uid-{name}", library_id, version_id, name, signature),
    )


def _add_call(conn, version_id, name, resolve_kind="resolved"):
    conn.execute(
        "INSERT INTO call_instances(call_uid, callee_name, args, repo,"
        " caller_file, line_start, line_end, confidence,"
        " version_id, resolve_kind, in_target_api)"
        " VALUES (?, ?, '[]', 'r', 'f.py', 1, 1, 'EXTRACTED', ?, ?, 1)",
        (
            f"call-{name}-{resolve_kind}-{conn.execute('SELECT count(*) FROM call_instances').fetchone()[0]}",
            name,
            version_id,
            resolve_kind,
        ),
    )


def test_signature_missing_rate_never_exceeds_one():
    from libref.services.code.mining_read import MiningReadService

    conn, version_id = _seed_db()
    try:
        _add_entity(conn, version_id, "demo.a", "def a(): ...")
        _add_entity(conn, version_id, "demo.b", "")
        _add_call(conn, version_id, "demo.a")
        _add_call(conn, version_id, "demo.b")
        _add_call(conn, version_id, "demo.missing")
        rates = MiningReadService(conn, None).quality_rates()
        assert rates["signature_missing_rate"] == 0.5
        assert rates["signature_missing_rate"] <= 1.0
    finally:
        conn.close()


def test_signature_missing_rate_zero_without_entities():
    from libref.services.code.mining_read import MiningReadService

    conn, version_id = _seed_db()
    try:
        _add_call(conn, version_id, "demo.unknown", resolve_kind="unresolved")
        rates = MiningReadService(conn, None).quality_rates()
        assert rates["signature_missing_rate"] == 0.0
    finally:
        conn.close()
