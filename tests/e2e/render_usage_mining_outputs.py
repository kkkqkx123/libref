"""Render source-aware usage mining samples for manual review.

Usage: uv run python tests/e2e/render_usage_mining_outputs.py [--out-dir DIR]
Builds a deterministic seed database from fixtures, runs the production mining
and read services, then writes readable reports under tests/e2e/outputs.
No network, vector backend, or language model is used.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures" / "usage_mining"
DEFAULT_OUT = HERE / "outputs" / "usage_mining"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="render usage mining review samples")
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT))
    return parser.parse_args()


def load_usage_cases() -> dict[str, Any]:
    """Shared fixture loader for the renderer and its review test."""
    return json.loads((FIXTURES / "cases.json").read_text(encoding="utf-8"))


def _cases() -> dict[str, Any]:
    return load_usage_cases()


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)


def _write(out_dir: Path, name: str, body: str) -> None:
    (out_dir / name).write_text(body.rstrip() + "\n", encoding="utf-8")


def _preview(label: str, thunk) -> dict[str, Any]:
    # Keep renderer alive when a single preview query fails.
    try:
        return {"ok": True, "value": thunk()}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


async def _label_chat(messages: list[dict[str, Any]]) -> str:
    _ = messages
    return json.dumps(
        {
            "name": "usage pattern",
            "summary": "deterministic review label",
            "category_path": ["usage", "fixture"],
            "workflow": "",
            "related_apis": [],
        },
        ensure_ascii=False,
    )


def _seed(conn: sqlite3.Connection, settings: Any, tmp_path: Path, cases: dict):
    from libref.astminer.models import CodeSnippet
    from libref.services.code.code_ingest import index_repo
    from libref.services.code.repo_ids import entity_uid
    from libref.services.code.usage_ingest import ingest_snippets
    from libref.services.registry.libraries import LibraryService

    library, version = str(cases["library"]), str(cases["version"])
    root = tmp_path / "usage-symbol-repo"
    root.mkdir(parents=True, exist_ok=True)
    (root / "pkg").mkdir(exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "core.py").write_text(
        "class Service:\n"
        "    def create(self, name):\n"
        "        return name\n\n"
        "    def run(self, name):\n"
        "        return self.create(name)\n",
        encoding="utf-8",
    )
    (root / "pkg" / "factory.py").write_text(
        "from pkg.core import Service\n\n\ndef make_service():\n    return Service()\n",
        encoding="utf-8",
    )
    (root / "app.py").write_text(
        "import pkg.core as core\n"
        "from pkg.factory import make_service\n\n\n"
        "def prepare():\n"
        "    service = make_service()\n"
        "    service.run('b')\n\n\n"
        "def main():\n"
        "    service = make_service()\n"
        "    service.run('a')\n"
        "    core.Service.create('b')\n",
        encoding="utf-8",
    )
    index_repo(conn, library, version, str(root), repos_dir=tmp_path / "repos")
    _library_id, version_id = LibraryService(conn).ensure_library_version(
        library, version
    )
    for target in cases.get("extra_targets", []):
        name = str(target["name"])
        conn.execute(
            "INSERT OR IGNORE INTO api_entities(entity_uid, library_id, version_id,"
            " qualified_name, kind) VALUES(?,?,?,?,?)",
            (
                entity_uid(version_id, name, "function"),
                _library_id,
                version_id,
                name,
                "function",
            ),
        )
    conn.commit()

    for source in cases["usage_sources"]:
        snippets = []
        for item in source["samples"]:
            snippets.append(
                CodeSnippet(
                    sample_id=str(item["id"]),
                    language=str(item["language"]),
                    code=str(item["code"]),
                    origin_kind=str(source["origin_kind"]),
                    origin_location=str(
                        item.get("origin_location") or source.get("source_url") or ""
                    ),
                    origin_start_line=int(item.get("origin_start_line", 0)),
                )
            )
        ingest_snippets(
            conn,
            library,
            version,
            snippets,
            source_key=str(source["key"]),
            source_role=str(source["role"]),
            origin_kind=str(source["origin_kind"]),
            source_url=str(source.get("source_url") or ""),
            commit_sha=str(source.get("commit_sha") or ""),
            selection=source.get("selection") or {},
            target_filter=source.get("target_filter") or {},
            settings=settings,
        )
    return _library_id, version_id


def _profile_rows(conn, version_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT name, source_ids, support_mode, fingerprint FROM mining_profiles"
        " WHERE version_id=? ORDER BY name",
        (version_id,),
    ).fetchall()
    return [
        {
            "name": str(row[0]),
            "source_ids": json.loads(str(row[1])) if row[1] else [],
            "support_mode": str(row[2]),
            "fingerprint": str(row[3] or ""),
        }
        for row in rows
    ]


def _source_rows(conn, version_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT source_key, source_role, origin_kind, source_url, commit_sha,"
        " selection, target_filter FROM code_sources WHERE version_id=? ORDER BY id",
        (version_id,),
    ).fetchall()
    out = []
    for row in rows:
        out.append(
            {
                "source_key": str(row[0]),
                "source_role": str(row[1]),
                "origin_kind": str(row[2]),
                "source_url": str(row[3] or ""),
                "commit_sha": str(row[4] or ""),
                "selection": json.loads(str(row[5])) if row[5] else {},
                "target_filter": json.loads(str(row[6])) if row[6] else {},
            }
        )
    return out


def _names(patterns: list[dict[str, Any]]) -> set[str]:
    return {str(name) for item in patterns for name in item.get("pattern", [])}


def render(conn: sqlite3.Connection, settings: Any, out_dir: Path) -> dict[str, Any]:
    """Seed the review database and render every usage-mining report."""
    cases = _cases()
    library, version = str(cases["library"]), str(cases["version"])
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        _library_id, version_id = _seed(conn, settings, Path(tmp), cases)

        from libref.services.code.mining_read import MiningReadService
        from libref.services.code.mining_refresh import induce_labels, mine_patterns
        from libref.services.code.usage_sources import resolve_profile

        profile_meta: dict[str, dict[str, Any]] = {}
        patterns: dict[str, list[dict[str, Any]]] = {}
        for profile in cases["profiles"]:
            name = str(profile["name"])
            roles = tuple(profile.get("source_roles") or ()) or None
            resolved = resolve_profile(
                conn, version_id=version_id, name=name, source_roles=roles
            )
            profile_meta[name] = {
                "resolved": {
                    key: value
                    for key, value in resolved.items()
                    if key in ("name", "source_ids", "support_mode")
                },
                "roles": list(roles or []),
            }
            patterns[name] = mine_patterns(
                conn,
                library,
                version,
                minsup=2,
                minlen=2,
                profile=name,
                source_roles=roles,
            )
        impl_patterns = mine_patterns(
            conn, library, version, minsup=2, minlen=2, profile="implementation"
        )
        patterns["implementation"] = impl_patterns
        conn.commit()

        _write(out_dir, "01-sources.txt", _dump(_source_rows(conn, version_id)))
        profiles = _profile_rows(conn, version_id)
        _write(
            out_dir,
            "02-profiles.txt",
            _dump({"resolved": profile_meta, "stored": profiles}),
        )
        ordered = ["implementation"] + [
            str(profile["name"]) for profile in cases["profiles"]
        ]
        for idx, name in enumerate(ordered, start=3):
            _write(out_dir, f"{idx:02d}-patterns-{name}.txt", _dump(patterns[name]))

        reader = MiningReadService(conn, settings)
        usage_name = "usage"
        evidence_pattern = next(
            (
                item["pattern"]
                for item in patterns[usage_name]
                if "rte_eth_rx_burst" in item.get("pattern", [])
            ),
            patterns[usage_name][0]["pattern"] if patterns[usage_name] else [],
        )
        evidence = reader.pattern_evidence(
            evidence_pattern,
            library=library,
            version=version,
            limit=10,
            with_snippet=False,
            profile=usage_name,
        )
        _write(out_dir, "10-evidence-usage.txt", _dump(evidence))
        rendered_evidence = "\n\n".join(item["rendered"] for item in evidence)
        _write(out_dir, "11-evidence-usage-rendered.txt", rendered_evidence)

        health = reader.mining_health(library, version, profile=usage_name)
        _write(out_dir, "12-health-usage.txt", _dump(health))
        diagnostics = reader.mining_diagnostics(library, version, profile=usage_name)
        _write(out_dir, "12-diagnostics-usage.txt", _dump(diagnostics))
        facets = reader.list_facets(library, version, limit=50, profile=usage_name)
        _write(out_dir, "12b-facets-usage.txt", _dump(facets))
        facet_api = next(
            (str(item.get("pattern", [""])[0]) for item in patterns[usage_name]),
            "",
        )
        facets_by_api = (
            reader.list_facets(
                library, version, api=facet_api, limit=50, profile=usage_name
            )
            if facet_api
            else []
        )
        _write(out_dir, "12c-facets-by-api-usage.txt", _dump(facets_by_api))
        facet_metrics = None
        if facets:
            facet_metrics = reader.facet_metrics(
                str(facets[0]["facet"]),
                str(facets[0]["value"]),
                library,
                version,
                profile=usage_name,
            )
        _write(out_dir, "12d-facet-metrics-usage.txt", _dump(facet_metrics))

        label_result = asyncio.run(
            induce_labels(
                conn,
                settings,
                library,
                version,
                profile=usage_name,
                chat=_label_chat,
            )
        )
        labels = reader.list_labels(library, version, limit=10, profile=usage_name)
        from libref.services.docs.answer_materials import build_pattern_block

        _write(
            out_dir,
            "13-labels-usage.txt",
            _dump(
                {
                    "result": label_result,
                    "labels": labels,
                    "answer_block": build_pattern_block(labels, 3),
                }
            ),
        )

        usage_rows = patterns.get(usage_name, [])
        first_usage_pattern = (
            list(usage_rows[0].get("pattern", [])) if usage_rows else []
        )
        primary_api = (
            str(first_usage_pattern[0])
            if first_usage_pattern
            else (str(facet_api) if facet_api else "pkg.core.Service.create")
        )
        secondary_api = (
            str(first_usage_pattern[1]) if len(first_usage_pattern) > 1 else primary_api
        )
        common_apis = (
            [primary_api, secondary_api]
            if secondary_api != primary_api
            else [primary_api]
        )
        evidence_caller = str((evidence[0].get("caller") or "") if evidence else "")
        api_preview = {
            "usage": _preview(
                "usage",
                lambda: reader.api_insight(
                    "usage",
                    library=library,
                    version=version,
                    limit=10,
                    profile=usage_name,
                ),
            ),
            "related": _preview(
                "related",
                lambda: reader.api_insight(
                    "related",
                    primary_api,
                    library=library,
                    version=version,
                    limit=5,
                    profile=usage_name,
                ),
            ),
            "args": _preview(
                "args",
                lambda: reader.api_insight(
                    "args",
                    primary_api,
                    library=library,
                    version=version,
                    limit=5,
                    profile=usage_name,
                ),
            ),
            "common": _preview(
                "common",
                lambda: reader.api_insight(
                    "common",
                    apis=common_apis,
                    library=library,
                    version=version,
                    limit=5,
                    profile=usage_name,
                ),
            ),
        }
        _write(out_dir, "15-api-insight-usage.txt", _dump(api_preview))
        tree_preview = {
            "tree_all": _preview(
                "tree_all",
                lambda: reader.pattern_insight(
                    "tree",
                    library=library,
                    version=version,
                    limit=20,
                    profile=usage_name,
                ),
            ),
            "tree_pkg": _preview(
                "tree_pkg",
                lambda: reader.pattern_insight(
                    "tree",
                    prefix="pkg",
                    library=library,
                    version=version,
                    limit=20,
                    profile=usage_name,
                ),
            ),
            "clusters_all": _preview(
                "clusters_all",
                lambda: reader.pattern_insight(
                    "clusters",
                    library=library,
                    version=version,
                    limit=10,
                    profile=usage_name,
                ),
            ),
            "clusters_containing": _preview(
                "clusters_containing",
                lambda: reader.pattern_insight(
                    "clusters",
                    containing=[primary_api],
                    library=library,
                    version=version,
                    limit=10,
                    profile=usage_name,
                ),
            ),
        }
        _write(out_dir, "16-tree-clusters-usage.txt", _dump(tree_preview))
        feature_preview = {
            "snippets": _preview(
                "snippets",
                lambda: reader.pattern_insight(
                    "snippets",
                    pattern=evidence_pattern or None,
                    library=library,
                    version=version,
                    limit=3,
                    profile=usage_name,
                ),
            ),
            "feature_summary": _preview(
                "feature_summary",
                lambda: reader.pattern_insight(
                    "feature_summary",
                    library=library,
                    version=version,
                    limit=10,
                    profile=usage_name,
                ),
            ),
            "cluster_labels": _preview(
                "cluster_labels",
                lambda: reader.pattern_insight(
                    "cluster_labels",
                    library=library,
                    version=version,
                    limit=10,
                    profile=usage_name,
                ),
            ),
        }
        _write(out_dir, "17-snippets-feature-usage.txt", _dump(feature_preview))
        drift_preview = _preview(
            "drift",
            lambda: reader.pattern_insight(
                "drift",
                library=library,
                version=version,
                profile="usage-official",
                compare_profile="usage-reference",
                limit=20,
            ),
        )
        _write(
            out_dir, "18-drift-usage-official-vs-reference.txt", _dump(drift_preview)
        )
        symbol_call_preview = {
            "symbol_detail": _preview(
                "symbol_detail",
                lambda: reader.symbol_insight(
                    "detail",
                    apis=common_apis,
                    library=library,
                    version=version,
                    limit=10,
                    profile=usage_name,
                ),
            ),
            "call_callee": _preview(
                "call_callee",
                lambda: reader.call_insight(
                    "callee",
                    primary_api,
                    library=library,
                    version=version,
                    limit=5,
                    profile=usage_name,
                ),
            ),
            "call_caller": _preview(
                "call_caller",
                lambda: reader.call_insight(
                    "caller",
                    evidence_caller or primary_api,
                    library=library,
                    version=version,
                    limit=5,
                    profile=usage_name,
                ),
            ),
            "importers": _preview(
                "importers",
                lambda: reader.import_insight(
                    "importers",
                    primary_api,
                    library=library,
                    version=version,
                    limit=5,
                    profile=usage_name,
                ),
            ),
        }
        _write(out_dir, "19-symbol-call-import-usage.txt", _dump(symbol_call_preview))

        expect = cases.get("expect", {})
        impl_names = _names(impl_patterns)
        usage_names = _names(patterns[usage_name])
        official_names = _names(patterns.get("usage-official", []))
        reference_names = _names(patterns.get("usage-reference", []))
        checks = {
            "implementation_only_present": all(
                name in impl_names for name in expect.get("implementation_only", [])
            ),
            "usage_excludes_implementation": all(
                name not in usage_names for name in expect.get("usage_excludes", [])
            ),
            "official_excludes_reference": all(
                name not in official_names
                for name in expect.get("official_excludes", [])
            ),
            "reference_excludes_official": all(
                name not in reference_names
                for name in expect.get("reference_excludes", [])
            ),
            "usage_includes_reference_apis": all(
                name in usage_names for name in expect.get("usage_includes", [])
            ),
            "evidence_has_profile_fingerprint": bool(evidence)
            and all(item.get("profile_fingerprint") for item in evidence),
            "health_has_coverage": all(
                (key in health or key in diagnostics)
                for key in expect.get("health_keys", [])
            ),
            "labels_carry_profile": bool(labels)
            and all(item.get("profile_fingerprint") for item in labels),
            "api_preview_runnable": all(
                item.get("ok") for item in api_preview.values()
            ),
            "tree_clusters_runnable": all(
                item.get("ok") for item in tree_preview.values()
            ),
            "snippets_feature_runnable": all(
                item.get("ok") for item in feature_preview.values()
            ),
            "drift_runnable": bool(drift_preview.get("ok")),
            "symbol_call_runnable": all(
                item.get("ok") for item in symbol_call_preview.values()
            ),
            "snippets_subset_of_evidence": (
                not feature_preview.get("snippets", {}).get("ok")
                or not evidence
                or {
                    (g.get("caller_file"), g.get("caller"))
                    for g in feature_preview["snippets"]["value"]
                }
                <= {(g.get("caller_file"), g.get("caller")) for g in evidence}
            ),
        }
        _write(
            out_dir,
            "14-differential.txt",
            _dump(
                {
                    "implementation": sorted(impl_names),
                    "usage": sorted(usage_names),
                    "official": sorted(official_names),
                    "reference": sorted(reference_names),
                    "checks": checks,
                }
            ),
        )
        summary = {
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "library": library,
            "version": version,
            "sources": len(_source_rows(conn, version_id)),
            "profiles": len(profiles),
            "pattern_sets": sorted(patterns),
            "evidence_groups": len(evidence),
            "labels": len(labels),
            "preview_files": [
                "15-api-insight-usage.txt",
                "16-tree-clusters-usage.txt",
                "17-snippets-feature-usage.txt",
                "18-drift-usage-official-vs-reference.txt",
                "19-symbol-call-import-usage.txt",
            ],
            "checks": checks,
        }
        _write(out_dir, "SUMMARY.txt", _dump(summary))
        return summary


def main() -> int:
    from libref.config import LibrefSettings
    from libref.db import apply_migrations, open_db

    args = _parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "usage-mining.db"
        conn = open_db(db_path)
        apply_migrations(conn)
        settings = LibrefSettings(
            db_path=str(db_path),
            discovery_offline=True,
            registry_offline=True,
            induction_enabled=True,
            simvec_dir=str(Path(tmp) / "simvec"),
        )
        try:
            render(conn, settings, Path(args.out_dir))
        finally:
            conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
