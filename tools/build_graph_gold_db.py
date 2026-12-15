#!/usr/bin/env python3
"""Replay one benchmark fixture pair into an ignored graph-gold derived database.

The source benchmark database is copied, never modified. Document-side facts are
moved onto the bound source version inside the copy, mining profiles are merged,
and document navigation edges are extracted again from the frozen page bodies.
The result is a version-scoped read model for manual graph gold authoring, not a
second production truth and not a gold generator.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DOC_EXCLUSIVE_TABLES = (
    "doc_api_links",
    "doc_consistency",
    "doc_feature_node_links",
    "doc_features",
    "doc_pattern_coverage",
    "seq_patterns",
    "api_clusters",
    "feature_nodes",
    "feature_facets",
    "cluster_labels",
    "pattern_labels",
    "doc_snippet_records",
    "doc_snippet_sources",
    "doc_link_edges",
)
MIXED_TABLES = ("documents", "pages", "call_instances")
PROFILE_TABLES = (
    "doc_consistency",
    "doc_feature_node_links",
    "doc_pattern_coverage",
    "seq_patterns",
    "api_clusters",
    "feature_nodes",
    "feature_facets",
    "cluster_labels",
    "pattern_labels",
)
DATASET_MEMBERS = frozenset(
    {
        "graph-gold.db",
        "graph-gold.manifest.json",
        "graph-gold.db-shm",
        "graph-gold.db-wal",
    }
)

# Full-text search never serves graph queries; the slim copy drops it so the
# derived database stays a small version-scoped read model instead of a full
# frozen-library duplicate.
_FTS_DROP = (
    "documents_fts",
    "documents_fts_data",
    "documents_fts_idx",
    "documents_fts_docsize",
    "documents_fts_config",
)
_FTS_TRIGGERS = (
    "documents_fts_after_insert",
    "documents_fts_after_delete",
    "documents_fts_after_update",
)


def _slim_copy(
    source_db: Path, out_db: Path, doc_version_id: int, source_version_id: int
) -> dict[str, int]:
    """Build a version-scoped database holding only the two gold versions.

    A full-library copy exists only to be filtered down again; copying the
    two versions directly keeps the derived database small and makes rebuilds
    cheap. Tables without a version column are copied only when the gold
    queries need them (libraries, the one entity-source binding).
    """
    from libref.db import apply_migrations, open_db

    if out_db.exists():
        out_db.unlink()
    conn = open_db(out_db)
    try:
        apply_migrations(conn)
        # Bulk copy skips topological ordering; constraints are verified
        # after the copy instead of row by row.
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(f"ATTACH DATABASE '{source_db}' AS src")
        try:
            wanted = sorted({int(doc_version_id), int(source_version_id)})
            marks = ",".join("?" for _ in wanted)
            copied: dict[str, int] = {}
            # Libraries and versions rows first so versioned rows keep owners.
            lib_cols = [
                str(row[1])
                for row in conn.execute("PRAGMA table_info(libraries)").fetchall()
            ]
            lib_shared = [
                name
                for name in lib_cols
                if name
                in {
                    str(row[1])
                    for row in conn.execute(
                        "PRAGMA src.table_info(libraries)"
                    ).fetchall()
                }
            ]
            lib_names = ", ".join(lib_shared)
            conn.execute(
                f"INSERT INTO libraries ({lib_names}) SELECT {lib_names}"
                " FROM src.libraries"
                " WHERE id IN (SELECT library_id FROM src.versions"
                f" WHERE id IN ({marks}))",
                wanted,
            )
            ver_cols = [
                str(row[1])
                for row in conn.execute("PRAGMA table_info(versions)").fetchall()
            ]
            ver_shared = [
                name
                for name in ver_cols
                if name
                in {
                    str(row[1])
                    for row in conn.execute(
                        "PRAGMA src.table_info(versions)"
                    ).fetchall()
                }
            ]
            ver_names = ", ".join(ver_shared)
            cursor = conn.execute(
                f"INSERT INTO versions ({ver_names}) SELECT {ver_names}"
                f" FROM src.versions WHERE id IN ({marks})",
                wanted,
            )
            copied["versions"] = int(cursor.rowcount or 0)
            src_tables = [
                str(row[0])
                for row in conn.execute(
                    "SELECT name FROM src.sqlite_master"
                    " WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            for table in src_tables:
                if table in _FTS_DROP or table in ("libraries", "versions"):
                    continue
                dest_cols = [
                    str(row[1])
                    for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
                ]
                src_cols = {
                    str(row[1])
                    for row in conn.execute(
                        f"PRAGMA src.table_info({table})"
                    ).fetchall()
                }
                # Copy the shared columns only: the frozen library may lag
                # or lead the checked-in migrations by a few columns.
                shared = [name for name in dest_cols if name in src_cols]
                if not shared:
                    continue
                names = ", ".join(shared)
                if "version_id" in shared:
                    cursor = conn.execute(
                        f"INSERT INTO {table} ({names}) SELECT {names}"
                        f" FROM src.{table} WHERE version_id IN ({marks})",
                        wanted,
                    )
                    copied[table] = int(cursor.rowcount or 0)
                elif table == "entity_source_bindings":
                    bind_cols = [
                        str(row[1])
                        for row in conn.execute(
                            "PRAGMA table_info(entity_source_bindings)"
                        ).fetchall()
                    ]
                    bind_shared = [
                        name
                        for name in bind_cols
                        if name
                        in {
                            str(row[1])
                            for row in conn.execute(
                                "PRAGMA src.table_info(entity_source_bindings)"
                            ).fetchall()
                        }
                    ]
                    bind_names = ", ".join(bind_shared)
                    cursor = conn.execute(
                        f"INSERT INTO entity_source_bindings ({bind_names})"
                        f" SELECT {bind_names} FROM src.entity_source_bindings"
                        " WHERE doc_version_id=? AND source_version_id=?",
                        (int(doc_version_id), int(source_version_id)),
                    )
                    copied[table] = int(cursor.rowcount or 0)
            for trigger in _FTS_TRIGGERS:
                conn.execute(f"DROP TRIGGER IF EXISTS {trigger}")
            for table in _FTS_DROP:
                conn.execute(f"DROP TABLE IF EXISTS {table}")
            violations = conn.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise ValueError(
                    f"slim copy breaks {len(violations)} foreign keys: {violations[:3]}"
                )
            for (table,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
                " AND sql LIKE '%AUTOINCREMENT%'"
            ).fetchall():
                top = conn.execute(f"SELECT max(id) FROM {table}").fetchone()[0]
                conn.execute(
                    "UPDATE sqlite_sequence SET seq=? WHERE name=?",
                    (int(top or 0), str(table)),
                )
                if (
                    conn.execute(
                        "SELECT seq FROM sqlite_sequence WHERE name=?", (str(table),)
                    ).fetchone()
                    is None
                ):
                    conn.execute(
                        "INSERT INTO sqlite_sequence(name, seq) VALUES(?, ?)",
                        (str(table), int(top or 0)),
                    )
            conn.commit()
            return copied
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.execute("DETACH DATABASE src")
    finally:
        conn.close()


_MARKDOWN_LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")


def _prepare_out(out_dir: Path) -> None:
    if not out_dir.exists():
        return
    extra = {path.name for path in out_dir.iterdir()} - DATASET_MEMBERS
    if extra:
        raise ValueError(
            f"refusing to rebuild {out_dir}: it holds {sorted(extra)}; use an empty "
            "directory or a previous graph-gold dataset"
        )
    shutil.rmtree(out_dir)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _has_column(conn, table: str, column: str) -> bool:
    return any(
        str(row[1]) == column for row in conn.execute(f"PRAGMA table_info({table})")
    )


def _binding(conn, library: str, doc_version: str, tenant_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT b.doc_version_id, b.source_version_id, dv.version, sv.version,"
        " l.ecosystem FROM entity_source_bindings b"
        " JOIN versions dv ON dv.id=b.doc_version_id"
        " JOIN versions sv ON sv.id=b.source_version_id"
        " JOIN libraries l ON l.id=dv.library_id"
        " WHERE l.name=? AND dv.version=? AND b.tenant_id=?",
        (library, doc_version, tenant_id),
    ).fetchone()
    if row is None:
        raise ValueError(f"no entity source binding for {library} {doc_version}")
    return {
        "doc_version_id": int(row[0]),
        "source_version_id": int(row[1]),
        "doc_version": str(row[2]),
        "source_version": str(row[3]),
        "ecosystem": str(row[4]),
    }


def _profile_map(
    conn, doc_version_id: int, source_version_id: int, tenant_id: str
) -> dict[int, int]:
    rows = conn.execute(
        "SELECT id, name FROM mining_profiles"
        " WHERE version_id=? AND tenant_id=? ORDER BY id",
        (doc_version_id, tenant_id),
    ).fetchall()
    mapping: dict[int, int] = {}
    for old_id, name in rows:
        other = conn.execute(
            "SELECT id FROM mining_profiles"
            " WHERE version_id=? AND name=? AND tenant_id=? LIMIT 1",
            (source_version_id, str(name), tenant_id),
        ).fetchone()
        if other is None:
            conn.execute(
                "UPDATE mining_profiles SET version_id=? WHERE id=?",
                (source_version_id, int(old_id)),
            )
            mapping[int(old_id)] = int(old_id)
            continue
        target = int(other[0])
        if target == int(old_id):
            continue
        for table in PROFILE_TABLES:
            if not _has_column(conn, table, "profile_id"):
                continue
            clash = conn.execute(
                f"SELECT 1 FROM {table} WHERE version_id=? AND profile_id=? LIMIT 1",
                (source_version_id, target),
            ).fetchone()
            if clash is not None:
                raise ValueError(
                    f"profile merge would collide in {table} for profile {name}"
                )
        mapping[int(old_id)] = target
    return mapping


def _remap_profiles(
    conn, mapping: dict[int, int], doc_version_id: int, tenant_id: str
) -> None:
    for old_id, new_id in sorted(mapping.items()):
        if old_id == new_id:
            continue
        for table in PROFILE_TABLES:
            params: list[Any] = [new_id, old_id, doc_version_id]
            sql = f"UPDATE {table} SET profile_id=? WHERE profile_id=? AND version_id=?"
            if _has_column(conn, table, "tenant_id"):
                sql += " AND tenant_id=?"
                params.append(tenant_id)
            conn.execute(sql, params)
        conn.execute(
            "DELETE FROM mining_profiles WHERE id=? AND tenant_id=?",
            (old_id, tenant_id),
        )


def _remap_versions(
    conn, doc_version_id: int, source_version_id: int, tenant_id: str
) -> dict[str, int]:
    """Move doc rows onto the source version; discard stale source doc rows.

    Decision: discard, not archive isolation. Code versions own no documents,
    so any row in a non-profile doc table at the source version is a stale
    artifact of implementation mining derived refresh and must not survive
    into the version-scoped read model. Profile-scoped tables isolate by
    profile (the profile merge above already rejects true collisions), so the
    old whole-version existence check is dropped for them: counting every
    implementation row as a collision made every rebuild fail."""
    counts: dict[str, int] = {}
    for table in DOC_EXCLUSIVE_TABLES + MIXED_TABLES:
        if table in DOC_EXCLUSIVE_TABLES and table not in PROFILE_TABLES:
            discarded = conn.execute(
                f"DELETE FROM {table} WHERE version_id=?",
                (source_version_id,),
            )
            if discarded.rowcount:
                counts[f"{table}.discarded_source"] = int(discarded.rowcount or 0)
        params: list[Any] = [source_version_id, doc_version_id]
        sql = f"UPDATE {table} SET version_id=? WHERE version_id=?"
        if _has_column(conn, table, "tenant_id"):
            sql += " AND tenant_id=?"
            params.append(tenant_id)
        cursor = conn.execute(sql, params)
        counts[table] = int(cursor.rowcount or 0)
    return counts


def _markdown_links(raw: str) -> list[str]:
    """Collect markdown links outside fenced code, in document order."""
    links: list[str] = []
    fence = ""
    for line in raw.splitlines():
        marker = _FENCE.match(line)
        if marker is not None:
            token = marker.group(1)
            if not fence:
                fence = token[0]
            elif token[0] == fence:
                fence = ""
            continue
        if fence:
            continue
        clean = re.sub(r"`[^`]*`", "", line)
        for match in _MARKDOWN_LINK.finditer(clean):
            if not match.group(0).startswith("!"):
                links.append(match.group(1).strip("<>"))
    return links


def _canonical_doc_url(
    target: str, known: set[str], tails: dict[tuple[str, str], set[str]], crawl_key
) -> str:
    """Map a captured cross-version URL to the archived page when unambiguous."""
    key = crawl_key(target)
    if key in known:
        return key
    parts = urlsplit(key)
    segments = [segment for segment in parts.path.split("/") if segment]
    if len(segments) < 2:
        return key
    tail = "/" + "/".join(segments[1:])
    candidates = tails.get((parts.netloc, tail), set())
    if len(candidates) == 1:
        return next(iter(candidates))
    return key


TYPE_KINDS = ("class", "interface", "enum", "annotation")


def _normalize_bases(conn, version_id: int) -> int:
    """Expand short base names to unique type rows inside the derived copy."""
    changed = 0
    for row in conn.execute(
        "SELECT id, bases FROM api_entities WHERE version_id=? AND bases != '[]'",
        (version_id,),
    ).fetchall():
        try:
            bases = [str(name) for name in json.loads(str(row[1]))]
        except ValueError:
            continue
        resolved: list[str] = []
        for base in bases:
            candidates = conn.execute(
                "SELECT qualified_name FROM api_entities"
                " WHERE version_id=? AND kind IN (?,?,?,?)"
                " AND (qualified_name=? OR qualified_name LIKE ?)",
                (version_id, *TYPE_KINDS, base, f"%.{base}"),
            ).fetchall()
            resolved.append(str(candidates[0][0]) if len(candidates) == 1 else base)
        updated = json.dumps(resolved, ensure_ascii=False)
        if updated != str(row[1]):
            conn.execute(
                "UPDATE api_entities SET bases=? WHERE id=?", (updated, int(row[0]))
            )
            changed += 1
    return changed


def _extract_links(
    conn, library: str, doc_version: str, source_version_id: int, tenant_id: str
) -> int:
    from tests.e2e.bench import archive as bench_archive
    from tests.e2e.bench.fakes import bench_settings

    from libref.crawler.scope import crawl_key
    from libref.services.docs.links import replace_version_edges
    from libref.services.docs.page_pipeline import PagePipeline
    from libref.text.normalize import classify_content

    entry = next(
        (
            item
            for item in bench_archive.load_spec()
            if item["kind"] == "docs"
            and str(item["library"]) == library
            and str(item["version"]) == doc_version
        ),
        None,
    )
    if entry is None:
        raise ValueError(f"no archived docs fixture for {library} {doc_version}")
    meta = bench_archive.verify(entry)
    payload = bench_archive.payload_path(entry, meta)
    settings = bench_settings(ROOT / "tests/e2e/bench/data/graph-gold.db")
    pipeline = PagePipeline(settings)
    known = {
        str(row[0])
        for row in conn.execute(
            "SELECT url FROM documents WHERE version_id=?", (source_version_id,)
        )
    }
    tails: dict[tuple[str, str], set[str]] = {}
    for url in known:
        parts = urlsplit(url)
        segments = [segment for segment in parts.path.split("/") if segment]
        if len(segments) < 2:
            continue
        tail = "/" + "/".join(segments[1:])
        tails.setdefault((parts.netloc, tail), set()).add(url)
    edges: dict[str, set[tuple[str, str]]] = {}
    for row in bench_archive.iter_pages(payload):
        url = str(row["url"])
        raw = str(row["body"])
        kind = classify_content(str(row["content_type"]), url)
        if kind == "html":
            scraped = pipeline.scrape_cached(raw, url)
            if scraped.nofollow:
                continue
            links = (
                scraped.internal_links
                + scraped.external_links
                + scraped.structure_links
            )
        else:
            links = _markdown_links(raw)
        dsts = edges.setdefault(url, set())
        host = urlsplit(url).netloc
        for href in links:
            target = urljoin(url, href)
            key = _canonical_doc_url(target, known, tails, crawl_key)
            if not key:
                continue
            external = bool(urlsplit(key).netloc) and urlsplit(key).netloc != host
            dsts.add((key, "external" if external else "internal"))
    library_id = conn.execute(
        "SELECT id FROM libraries WHERE name=?", (library,)
    ).fetchone()[0]
    return int(replace_version_edges(conn, int(library_id), source_version_id, edges))


def build(
    *,
    source_db: Path,
    out_dir: Path,
    library: str,
    doc_version: str,
    tenant_id: str,
) -> dict[str, Any]:
    from libref.db import open_db

    if not source_db.is_file():
        raise ValueError(f"source database is missing: {source_db}")
    # Working copies live in WAL mode: checkpoint first so the file hash
    # sees the same content every reader sees (uncheckpointed frames would
    # make the recorded hash drift without any logical change). The frozen
    # library itself is never touched.
    try:
        if source_db.resolve() != (ROOT / "tests/e2e/bench/data/bench.db").resolve():
            checkpoint = open_db(source_db)
            try:
                checkpoint.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                checkpoint.commit()
            finally:
                checkpoint.close()
    except Exception as exc:  # noqa: BLE001 -- read-only sources keep best-effort hash
        import logging as _logging

        _logging.getLogger(__name__).warning(
            "source checkpoint skipped for %s: %s", source_db, exc
        )
    binding_source = _sha256(source_db)
    _prepare_out(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_db = out_dir / "graph-gold.db"
    probe = open_db(source_db)
    try:
        early = _binding(probe, library, doc_version, tenant_id)
    finally:
        probe.close()
    copied = _slim_copy(
        source_db, out_db, int(early["doc_version_id"]), int(early["source_version_id"])
    )
    conn = open_db(out_db)
    started = time.monotonic()
    try:
        binding = _binding(conn, library, doc_version, tenant_id)
        source_version_id = int(binding["source_version_id"])
        doc_version_id = int(binding["doc_version_id"])
        profile_map = _profile_map(conn, doc_version_id, source_version_id, tenant_id)
        _remap_profiles(conn, profile_map, doc_version_id, tenant_id)
        counts = _remap_versions(conn, doc_version_id, source_version_id, tenant_id)
        normalized_bases = _normalize_bases(conn, source_version_id)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_graph_gold_documents_url"
            " ON documents(version_id, url)"
        )
        links = _extract_links(conn, library, doc_version, source_version_id, tenant_id)
        conn.execute(
            "DELETE FROM entity_source_bindings WHERE doc_version_id=?"
            " AND source_version_id=? AND tenant_id=?",
            (doc_version_id, source_version_id, tenant_id),
        )
        conn.commit()
    finally:
        conn.close()
    manifest = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "source_db": str(source_db),
        "source_db_sha256": binding_source,
        "copy_mode": "slim-version-scoped",
        "library": library,
        "tenant_id": tenant_id,
        **binding,
        "profile_map": {str(k): v for k, v in sorted(profile_map.items())},
        "copied_rows": copied,
        "remapped_rows": counts,
        "doc_link_edges": links,
        "normalized_base_rows": normalized_bases,
        "derived_indexes": [
            "idx_graph_gold_documents_url",
            "cross-version document links mapped to archived pages",
            "short base names expanded to unique type qualified names",
        ],
        "elapsed_ms": int((time.monotonic() - started) * 1000),
    }
    (out_dir / "graph-gold.manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-db", type=Path, default=ROOT / "tests/e2e/bench/data/bench.db"
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "tests/e2e/bench/data/graph-gold",
    )
    parser.add_argument("--library", default="gradle")
    parser.add_argument("--doc-version", default="docs")
    parser.add_argument("--tenant-id", default="default")
    args = parser.parse_args()
    manifest = build(
        source_db=args.source_db.resolve(),
        out_dir=args.out_dir.resolve(),
        library=args.library,
        doc_version=args.doc_version,
        tenant_id=args.tenant_id,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
