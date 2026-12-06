"""Versioned migrations: one ordered tuple of schema steps.

Each step runs inside a transaction that the script opens and closes itself,
because the driver commits any pending transaction before executing a script.
A failing step therefore leaves no partial DDL behind and can be replayed.

The chain records both version and name: a database written by a different
chain is reported instead of being treated as up to date. The single step's
name carries the digest of its DDL, so editing the schema shape makes an
already-initialized database fail loudly (it must be rebuilt) rather than
silently keep the old shape.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass

from libref.db.schema import SCHEMA_SQL


def _schema_name() -> str:
    """Step name carrying the DDL digest, so an edited shape is reported, not skipped."""
    digest = hashlib.sha1(SCHEMA_SQL.encode("utf-8")).hexdigest()[:12]
    return f"schema-{digest}"


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


MIGRATIONS: tuple[Migration, ...] = (Migration(0, _schema_name(), SCHEMA_SQL),)

_MIGRATIONS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations(
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def applied_migrations(conn: sqlite3.Connection) -> dict[int, str]:
    """Recorded step versions mapped to their names (empty when uninitialized)."""
    row = conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
    ).fetchone()
    if not row or row[0] == 0:
        return {}
    return {
        int(version): str(name)
        for version, name in conn.execute("SELECT version, name FROM schema_migrations")
    }


def applied_versions(conn: sqlite3.Connection) -> set[int]:
    """Set of applied step version numbers (empty when not initialized)."""
    return set(applied_migrations(conn))


def apply_migrations(conn: sqlite3.Connection) -> list[int]:
    """Apply pending steps in order and return the versions applied this run.

    Idempotent: repeated calls are no-ops. Each step is atomic, so a failure
    leaves the database at the previous step.
    """
    conn.execute(_MIGRATIONS_TABLE_SQL)
    conn.commit()
    applied = applied_migrations(conn)
    expected = {migration.version: migration.name for migration in MIGRATIONS}
    foreign = {
        version: name
        for version, name in applied.items()
        if expected.get(version) != name
    }
    if foreign:
        raise RuntimeError(
            "database carries migration steps from a different chain: "
            + ", ".join(
                f"{version}:{name}" for version, name in sorted(foreign.items())
            )
            + "; rebuild the database instead of upgrading it"
        )
    newly_applied: list[int] = []
    for migration in MIGRATIONS:
        if migration.version in applied:
            continue
        record = (
            "INSERT INTO schema_migrations(version, name) VALUES("
            f"{migration.version}, '{migration.name.replace(chr(39), chr(39) * 2)}')"
        )
        try:
            conn.executescript(
                "BEGIN IMMEDIATE;\n" + migration.sql + "\n" + record + ";\nCOMMIT;"
            )
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        newly_applied.append(migration.version)
    return newly_applied
