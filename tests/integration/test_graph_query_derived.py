"""Route B graph gold checks over the offline derived benchmark database."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from libref.db import apply_migrations, open_db
from libref.services.factory import build_graph_query_service
from libref.store.graph_cache import (
    clear_graph_adjacency_caches,
    get_graph_adjacency_cache,
)
from tests.conftest import make_settings

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[1]
DB_DIR = ROOT / "e2e" / "bench" / "data" / "graph-gold"
DB = DB_DIR / "graph-gold.db"
MANIFEST_PATH = DB_DIR / "graph-gold.manifest.json"
GOLD_PATH = ROOT / "fixtures" / "graph_gold_derived.json"
GOLD = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
CACHE_MAX_EDGES = 20000
CACHE_CASES = frozenset(
    {"derived-inherit-unique-base", "derived-pattern-next-adjacent-pair"}
)
ROW_TABLES = {
    "api_entities",
    "call_instances",
    "seq_patterns",
    "doc_api_links",
    "api_clusters",
    "doc_feature_node_links",
    "feature_nodes",
    "import_edges",
    "doc_link_edges",
    "doc_pattern_coverage",
    "documents",
}


@pytest.fixture(autouse=True)
def _isolate_graph_caches():
    clear_graph_adjacency_caches()
    yield
    clear_graph_adjacency_caches()


@pytest.fixture
def derived_conn() -> Iterator[sqlite3.Connection]:
    if not DB.exists() or not MANIFEST_PATH.exists():
        pytest.skip("graph-gold derived database is not installed")
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        yield conn
    finally:
        conn.close()


def _ids(marker: str) -> Iterator[int]:
    for piece in marker.split(","):
        if "-" in piece:
            start, end = piece.split("-", maxsplit=1)
            yield from range(int(start), int(end) + 1)
        else:
            yield int(piece)


def _source_rows(ref: str) -> tuple[str, str, str, list[tuple[str, int]]]:
    path, separator, locator = str(ref).partition("@")
    assert separator
    scope, separator, sections = locator.partition(":")
    assert separator
    library, separator, version = scope.partition("/")
    assert separator
    rows: list[tuple[str, int]] = []
    for section in sections.split(";"):
        table, separator, marker = section.partition("#")
        assert separator and table in ROW_TABLES
        rows.extend((table, row_id) for row_id in _ids(marker))
    return path, library, version, rows


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def test_derived_manifest_matches_source_database() -> None:
    if not DB.exists() or not MANIFEST_PATH.exists():
        pytest.skip("graph-gold derived database is not installed")
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert manifest["library"] == "gradle"
    assert manifest["tenant_id"] == "default"
    assert (manifest["doc_version_id"], manifest["source_version_id"]) == (34, 35)
    assert manifest["profile_map"] == {"24": 9}
    assert manifest["normalized_base_rows"] > 0
    assert manifest["doc_link_edges"] > 0
    source_db = Path(manifest["source_db"])
    if source_db.exists():
        assert _sha256(source_db) == manifest["source_db_sha256"]


def test_derived_gold_facts_are_fixture_backed(derived_conn) -> None:
    conn = derived_conn
    relations: set[str] = set()
    names: set[str] = set()
    for case in GOLD["cases"]:
        assert case["name"] not in names
        names.add(case["name"])
        scope = case["scope"]
        path, library, version, rows = _source_rows(case["source_ref"])
        assert path == str(GOLD["database"])
        assert (scope["library"], scope["version"]) == (library, version)
        version_id = int(
            conn.execute(
                "SELECT v.id FROM versions v JOIN libraries l ON l.id=v.library_id"
                " WHERE l.name=? AND v.version=?",
                (library, version),
            ).fetchone()[0]
        )
        assert version_id == 35
        for table, row_id in rows:
            row = conn.execute(
                f"SELECT version_id FROM {table} WHERE id = ?", (row_id,)
            ).fetchone()
            assert row is not None, (case["name"], table, row_id)
            assert int(row[0]) == version_id
        for ref in case["expected_evidence_refs"]:
            table, separator, marker = str(ref).partition(":")
            assert separator and table in ROW_TABLES
            row_id, separator, tail = marker.partition("@")
            assert separator and row_id.isdigit()
            ref_version, _, tenant = tail.partition(":")
            row = conn.execute(
                f"SELECT version_id, tenant_id FROM {table} WHERE id = ?",
                (int(row_id),),
            ).fetchone()
            assert row is not None, ref
            assert int(row[0]) == int(ref_version)
            assert str(row[1]) == tenant
        for node_id in case["expected_nodes"]:
            kind, separator, marker = str(node_id).partition(":")
            if separator and kind == "api":
                assert conn.execute(
                    "SELECT 1 FROM api_entities WHERE id = ?", (int(marker),)
                ).fetchone()
        relations.update(case["expected_relations"])
    assert relations == {
        "inherit",
        "mentions",
        "pattern_next",
        "covers_pattern",
        "member",
        "parent",
        "doc_link",
    }
    modes = {case["mode"] for case in GOLD["cases"]}
    assert "community" in modes
    weak_case = next(
        case for case in GOLD["cases"] if case["name"].endswith("weak-edge-excluded")
    )
    assert weak_case["expected_relations"] == []
    assert weak_case["forbidden_nodes"]


def test_derived_gold_audit_matches_derived_database(
    derived_conn, monkeypatch, tmp_path
) -> None:
    conn = derived_conn
    service = build_graph_query_service(
        conn, make_settings(monkeypatch, tmp_path, db_path=str(DB))
    )
    report = service.audit(GOLD["cases"])
    assert report["summary"] == {
        "total": len(GOLD["cases"]),
        "matched": len(GOLD["cases"]),
        "match_rate": 1.0,
        "errors": 0,
    }
    for key in (
        "seed_resolution",
        "path_hit",
        "node_precision",
        "node_recall",
        "relation_precision",
        "relation_recall",
        "evidence_traceability",
        "node_evidence_traceability",
    ):
        assert report["metrics"][key] == 1.0, key
    assert report["metrics"]["unexpected_truncations"] == 0
    assert report["metrics"]["missed_truncations"] == 0
    assert all(case["scope"]["library"] == "gradle" for case in report["cases"])


def _copy_rows(conn, table: str, where: str, params: tuple[Any, ...]) -> None:
    columns = [
        str(row[1])
        for row in conn.execute(f"PRAGMA main.table_xinfo({table})")
        if int(row[6]) == 0
    ]
    try:
        src_columns = {
            str(row[1]) for row in conn.execute(f"PRAGMA src.table_xinfo({table})")
        }
    except Exception:  # noqa: BLE001 -- gold databases predate newer columns
        src_columns = set()
    names = ", ".join(c for c in columns if not src_columns or c in src_columns)
    conn.execute(
        f"INSERT INTO main.{table} ({names}) SELECT {names} FROM src.{table}"
        f" WHERE {where}",
        params,
    )


def _build_cache_fixture(path: Path) -> Path:
    conn = open_db(path)
    try:
        apply_migrations(conn)
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("ATTACH DATABASE ? AS src", (str(DB),))
        _copy_rows(conn, "libraries", "1=1", ())
        _copy_rows(conn, "versions", "1=1", ())
        _copy_rows(conn, "mining_profiles", "1=1", ())
        _copy_rows(conn, "api_entities", "version_id=?", (35,))
        _copy_rows(conn, "seq_patterns", "id=?", (97,))
        conn.commit()
        conn.execute("DETACH DATABASE src")
        conn.execute("PRAGMA foreign_keys=ON")
    finally:
        conn.close()
    return path


def test_derived_gold_cache_matches_sql(monkeypatch, tmp_path) -> None:
    if not DB.exists():
        pytest.skip("graph-gold derived database is not installed")
    small_db = _build_cache_fixture(tmp_path / "cache-gold.db")
    cases = [case for case in GOLD["cases"] if case["name"] in CACHE_CASES]
    assert len(cases) == len(CACHE_CASES)
    conn = sqlite3.connect(f"file:{small_db}?mode=ro", uri=True)

    def audit(cache: bool) -> dict[str, Any]:
        settings = make_settings(
            monkeypatch,
            tmp_path,
            db_path=str(small_db),
            graph_max_depth=2,
            graph_max_nodes=200,
            graph_max_fanout=20,
            graph_pattern_limit=200,
            graph_query_budget=400,
            graph_cache_enabled=cache,
            graph_cache_max_edges=CACHE_MAX_EDGES,
        )
        return build_graph_query_service(conn, settings).audit(cases)

    try:
        plain = audit(False)
        cached = audit(True)
    finally:
        conn.close()
    assert all(case["passed"] for case in plain["cases"])
    assert all(case["passed"] for case in cached["cases"])
    for key in (
        "actual_seed",
        "found",
        "actual_nodes",
        "actual_relations",
        "actual_evidence_refs",
        "truncated",
    ):
        assert [case[key] for case in plain["cases"]] == [
            case[key] for case in cached["cases"]
        ], key
    assert plain["metrics"] == cached["metrics"]
    assert get_graph_adjacency_cache(CACHE_MAX_EDGES, 300.0).stats["builds"] >= 1


def test_derived_gold_export_is_reviewable() -> None:
    if not DB.exists():
        pytest.skip("graph-gold derived database is not installed")
    tool_path = ROOT.parent / "tools" / "export_graph_audit.py"
    spec = importlib.util.spec_from_file_location("derived_graph_audit", tool_path)
    assert spec is not None and spec.loader is not None
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    report: dict[str, Any] = tool.build_report(DB, gold_path=GOLD_PATH)
    assert report["summary"]["matched"] == len(GOLD["cases"])
    text = tool.render_text_report(report)
    assert "- library: -" in text
    assert "- scope: library=gradle, version=v9.9.1" in text
    assert "derived-doc-link-cross-page" in text
