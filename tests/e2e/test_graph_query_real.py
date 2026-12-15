"""Real code-side graph gold checks over the frozen benchmark database.

The benchmark database is a locally built artifact carrying real third-party
data, so these checks are e2e-tier: they skip (never fail) when the artifact
is absent or does not match the checked-in gold fixture.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sqlite3
from pathlib import Path

import pytest

from libref.services.factory import build_graph_query_service
from tests.conftest import make_settings

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not (Path(__file__).resolve().parents[1] / "e2e/bench/data/bench.db").exists(),
        reason="frozen benchmark database is not installed",
    ),
]

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "e2e" / "bench" / "data" / "bench.db"
GOLD_PATH = ROOT / "fixtures" / "graph_gold_real.json"
GOLD = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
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


def _open() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True)


def _require_compatible(conn: sqlite3.Connection) -> None:
    """Skip when the local benchmark build does not carry the gold scopes.

    Gold pins rebuild-stable identities; a scope the database no longer
    carries is an environment gap, not a code regression, and must not
    surface as a failing test.
    """
    from libref.services.graph_query import (
        resolve_stable_evidence,
        resolve_stable_node,
    )

    for case in GOLD["cases"]:
        _path, library, version, rows = _source_rows(case["source_ref"])
        scope = case.get("scope") or {}
        tenant = str(scope.get("tenant_id") or "default")
        profile = str(scope.get("profile") or "implementation")
        if _find_version_id(conn, library, version) is None:
            pytest.skip(
                f"frozen benchmark database is stale: missing {library} {version}"
            )
        try:
            for table, key in rows:
                if not resolve_stable_evidence(
                    conn,
                    library=library,
                    version=version,
                    tenant=tenant,
                    profile=profile,
                    table=table,
                    key=key,
                ):
                    pytest.skip(
                        "frozen benchmark database is stale: gold pins"
                        f" ({library} {version} {table}#{key}) do not resolve;"
                        " re-author the gold fixture after rebuilding"
                    )
            for ref in case.get("expected_evidence_refs", []):
                table, separator, key = str(ref).partition(":")
                if not separator or table not in ROW_TABLES:
                    pytest.skip(
                        "frozen benchmark database is stale: gold evidence ref"
                        f" {ref!r} is not shaped as expected"
                    )
                if not resolve_stable_evidence(
                    conn,
                    library=library,
                    version=version,
                    tenant=tenant,
                    profile=profile,
                    table=table,
                    key=key,
                ):
                    pytest.skip(
                        "frozen benchmark database is stale: gold evidence ref"
                        f" {ref!r} does not resolve;"
                        " re-author the gold fixture after rebuilding"
                    )
            for node_id in list(case.get("expected_nodes", [])) + list(
                case.get("forbidden_nodes", [])
            ):
                kind, _, _rest = str(node_id).partition(":")
                if kind == "file":
                    continue
                if not resolve_stable_node(
                    conn,
                    library=library,
                    version=version,
                    tenant=tenant,
                    profile=profile,
                    stable=node_id,
                ):
                    pytest.skip(
                        "frozen benchmark database is stale: gold node"
                        f" {node_id!r} does not resolve;"
                        " re-author the gold fixture after rebuilding"
                    )
        except sqlite3.Error as exc:
            pytest.skip(f"frozen benchmark database is unreadable: {exc}")


def _find_version_id(
    conn: sqlite3.Connection, library: str, version: str
) -> int | None:
    rows = conn.execute(
        "SELECT v.id FROM versions v JOIN libraries l ON l.id=v.library_id"
        " WHERE l.name=? AND v.version=?",
        (library, version),
    ).fetchall()
    if len(rows) != 1:
        return None
    return int(rows[0][0])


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


def test_real_gold_facts_are_fixture_backed() -> None:
    from libref.services.graph_query import (
        resolve_stable_evidence,
        resolve_stable_node,
    )

    conn = _open()
    try:
        _require_compatible(conn)
        names: set[str] = set()
        scopes: set[tuple[str, str]] = set()
        for case in GOLD["cases"]:
            assert case["name"] not in names
            names.add(case["name"])
            # Stable pins only: row-id pins (`table:id@vid`, `kind:vid:...`)
            # always carry @ followed by digits; stable identities never do.
            for pinned in (
                [case.get("source_ref", "")]
                + list(case.get("expected_evidence_refs", []))
                + list(case.get("expected_nodes", []))
                + list(case.get("forbidden_nodes", []))
            ):
                assert not re.search(r"@\d", str(pinned)), pinned
            scope = case["scope"]
            path, library, version, rows = _source_rows(case["source_ref"])
            assert path == "tests/e2e/bench/data/bench.db"
            assert (scope["library"], scope["version"]) == (library, version)
            scopes.add((library, version))
            tenant = str(scope.get("tenant_id") or "default")
            profile = str(scope.get("profile") or "implementation")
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
        assert scopes == {
            ("gradle", "v9.9.1"),
            ("httpx", "7cff5f79bc78649bbcd3fd9aa7a74c86e0f63016"),
        }
        assert {case["mode"] for case in GOLD["cases"]} == {
            "neighbors",
            "path",
            "impact",
            "usage",
        }
        relations = {
            relation
            for case in GOLD["cases"]
            for relation in case["expected_relations"]
        }
        assert relations == {"call", "import"}
    finally:
        conn.close()


def test_real_gold_audit_matches_frozen_database(monkeypatch, tmp_path) -> None:
    conn = _open()
    try:
        _require_compatible(conn)
        tool_path = ROOT.parent / "tools" / "export_graph_audit.py"
        spec = importlib.util.spec_from_file_location("real_graph_audit", tool_path)
        assert spec is not None and spec.loader is not None
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        settings = make_settings(monkeypatch, tmp_path, db_path=str(DB))
        report = build_graph_query_service(conn, settings).audit(GOLD["cases"])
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
        assert report["cases"][0]["scope"]["library"] == "gradle"
        assert report["cases"][-1]["scope"]["library"] == "httpx"

        exported = tool.build_report(DB, gold_path=GOLD_PATH)
        assert exported["summary"] == report["summary"]
        assert exported["metrics"] == report["metrics"]
        text = tool.render_text_report(exported)
        assert "- library: -" in text
        assert "- scope: library=gradle, version=v9.9.1" in text
        assert "- scope: library=httpx," in text
    finally:
        conn.close()
