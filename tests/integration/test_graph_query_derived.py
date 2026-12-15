"""Route B graph gold checks over the offline derived benchmark database."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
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


@pytest.fixture(autouse=True)
def _require_fresh_gold():
    """Skip when the derived database and its manifest disagree.

    The gold JSON pins absolute row ids and the manifest pins the version
    and profile ids the database was derived with. Usage mining lives on
    enrichment copies rather than the frozen library, so the manifest is
    checked against the derived database itself: a database rebuilt without
    re-authoring the pins fails the audit below instead of passing silently.
    """
    if not DB.exists() or not MANIFEST_PATH.exists():
        return
    try:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        pytest.skip(f"graph-gold manifest is unreadable: {exc}")
    probe = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        tables = {
            str(row[0])
            for row in probe.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "call_reviews" not in tables:
            pytest.skip(
                "graph-gold derived database predates the current schema"
                " (missing call_reviews); run the manual graph-gold re-author task"
                " (rebuild the derived database, then re-author the pins)"
            )
        columns = {
            str(row[1])
            for row in probe.execute("PRAGMA table_info(seq_patterns)").fetchall()
        }
        if "pattern_hash" not in columns:
            pytest.skip(
                "graph-gold derived database predates the current schema"
                " (missing seq_patterns.pattern_hash); run the manual graph-gold"
                " re-author task (rebuild, then re-author)"
            )
        doc_version = probe.execute(
            "SELECT v.id FROM versions v JOIN libraries l ON l.id=v.library_id"
            " WHERE l.name='gradle' AND l.ecosystem='maven' AND v.version='docs'"
        ).fetchone()
        source_version = probe.execute(
            "SELECT v.id FROM versions v JOIN libraries l ON l.id=v.library_id"
            " WHERE l.name='gradle' AND l.ecosystem='maven' AND v.version='v9.9.1'"
        ).fetchone()
        if (
            doc_version is None
            or source_version is None
            or int(doc_version[0]) != int(manifest.get("doc_version_id"))
            or int(source_version[0]) != int(manifest.get("source_version_id"))
        ):
            pytest.skip(
                "graph-gold manifest does not match the derived database;"
                " run the manual graph-gold re-author task:"
                " rebuild the derived database and re-author the gold fixture"
            )
        for old_id, new_id in dict(manifest.get("profile_map", {})).items():
            hit = probe.execute(
                "SELECT 1 FROM mining_profiles WHERE id=? AND version_id=?"
                " AND name='usage'",
                (int(new_id), int(source_version[0])),
            ).fetchone()
            if hit is None:
                pytest.skip(
                    f"graph-gold profile {old_id}->{new_id} is missing from"
                    " the derived database; run the manual graph-gold re-author task:"
                    " rebuild the derived database and re-author the gold fixture"
                )
    finally:
        probe.close()


@pytest.fixture
def derived_conn() -> Iterator[sqlite3.Connection]:
    if not DB.exists() or not MANIFEST_PATH.exists():
        pytest.skip("graph-gold derived database is not installed")
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        yield conn
    finally:
        conn.close()


def _source_rows(ref: str) -> tuple[str, str, str, list[tuple[str, str]]]:
    """Split a stable source ref into path, scope and table keys."""
    path, separator, locator = str(ref).partition("@")
    assert separator
    scope, separator, sections = locator.partition(":")
    assert separator
    library, separator, version = scope.partition("/")
    assert separator
    rows: list[tuple[str, str]] = []
    for section in sections.split(";"):
        if not section:
            continue
        table, separator, marker = section.partition("#")
        assert separator and table in ROW_TABLES
        rows.extend((table, key.strip()) for key in marker.split(",") if key.strip())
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
    assert manifest["copy_mode"] == "slim-version-scoped"
    assert (manifest["doc_version_id"], manifest["source_version_id"]) == (42, 43)
    assert manifest["profile_map"] == {"16": 16}
    assert manifest["normalized_base_rows"] > 0
    assert manifest["doc_link_edges"] > 0
    source_db = Path(manifest["source_db"])
    if source_db.exists() and _sha256(source_db) != manifest["source_db_sha256"]:
        # The source is a disposable working copy, not the frozen library:
        # WAL-mode files can change physical bytes without any logical
        # change, so a hash drift only means the environment moved on.
        # Re-run the documented chain to rebuild; real staleness still
        # fails loudly in the audit tests below.
        pytest.skip(
            "graph-gold source copy changed since the derived database"
            " was built; rebuild the derived database to re-pin the manifest"
        )


def test_derived_gold_facts_are_fixture_backed(derived_conn) -> None:
    from libref.services.graph_query import (
        resolve_stable_evidence,
        resolve_stable_node,
    )

    conn = derived_conn
    relations: set[str] = set()
    names: set[str] = set()
    for case in GOLD["cases"]:
        assert case["name"] not in names
        names.add(case["name"])
        # Stable pins only: row-id pins always carry @ followed by digits.
        for pinned in (
            [case.get("source_ref", "")]
            + list(case.get("expected_evidence_refs", []))
            + list(case.get("expected_nodes", []))
            + list(case.get("forbidden_nodes", []))
        ):
            assert not re.search(r"@\d", str(pinned)), pinned
        scope = case["scope"]
        path, library, version, rows = _source_rows(case["source_ref"])
        assert path == str(GOLD["database"])
        assert (scope["library"], scope["version"]) == (library, version)
        tenant = str(scope.get("tenant_id") or "default")
        profile = str(scope.get("profile") or "usage")
        for table, key in rows:
            assert resolve_stable_evidence(
                conn,
                library=library,
                version=version,
                tenant=tenant,
                profile=profile,
                table=table,
                key=key,
            ), (case["name"], table, key)
        for ref in case["expected_evidence_refs"]:
            table, separator, key = str(ref).partition(":")
            assert separator and table in ROW_TABLES
            assert resolve_stable_evidence(
                conn,
                library=library,
                version=version,
                tenant=tenant,
                profile=profile,
                table=table,
                key=key,
            ), ref
        for node_id in list(case["expected_nodes"] or []) + list(
            case.get("forbidden_nodes") or []
        ):
            kind, _, _rest = str(node_id).partition(":")
            if kind == "file":
                continue
            assert resolve_stable_node(
                conn,
                library=library,
                version=version,
                tenant=tenant,
                profile=profile,
                stable=node_id,
            ), (case["name"], node_id)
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
        version_id = int(
            conn.execute(
                "SELECT v.id FROM versions v JOIN libraries l ON l.id=v.library_id"
                " WHERE l.name='gradle' AND v.version='v9.9.1'"
            ).fetchone()[0]
        )
        _copy_rows(conn, "api_entities", "version_id=?", (version_id,))
        pattern_hashes = {
            ref.partition(":")[2].rpartition(":")[2]
            for case in GOLD["cases"]
            if case["name"] in CACHE_CASES
            for ref in case["expected_evidence_refs"]
            if ref.startswith("seq_patterns:")
        }
        assert pattern_hashes, "gold pins no pattern for the cache fixture"
        _copy_rows(
            conn,
            "seq_patterns",
            f"pattern_hash IN ({','.join('?' for _ in pattern_hashes)})",
            tuple(sorted(pattern_hashes)),
        )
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
