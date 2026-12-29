"""Build the retrieval benchmark dataset from the frozen fixture archive.

`fetch.py` performs the one-time acquisition and freezes the result under
`fixtures/{project}/{kind}`; this script verifies that archive (identity,
payload digest, and the content digest of the pages or source tree) and replays
it offline through the production cleaning, chunking, indexing and mining paths.
A rebuild never touches the network, and a modified archive is a hard failure
rather than a silently different corpus.

Usage:
    uv run python -m tests.e2e.bench.build [--out DIR] [--fixture ID]...
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from libref.text.cjk import CJK_RUN_RE
from tests.e2e.bench import archive as bench_archive

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="build the retrieval benchmark dataset"
    )
    parser.add_argument("--out", default=str(DATA))
    parser.add_argument(
        "--fixture",
        action="append",
        default=None,
        help="fixture id such as httpx/docs; defaults to every archived fixture",
    )
    return parser.parse_args()


DATASET_MEMBERS = frozenset({"bench.db", "manifest.json"})


def _prepare_out(out_dir: Path) -> None:
    """Reuse only an empty directory or a previous dataset, never an arbitrary one."""
    if not out_dir.exists():
        return
    extra = {path.name for path in out_dir.iterdir()} - DATASET_MEMBERS
    if extra:
        raise bench_archive.ArchiveError(
            f"refusing to rebuild {out_dir}: it holds {sorted(extra)}; point --out at "
            "a dataset directory or remove it yourself"
        )
    shutil.rmtree(out_dir)


def _verify_pages(entry: dict[str, Any], meta: dict[str, Any]) -> Path:
    payload = bench_archive.payload_path(entry, meta)
    pages, urls = bench_archive.pages_content(payload)
    if pages != meta["content"]["pages"] or urls != meta["content"]["urls_sha256"]:
        raise bench_archive.ArchiveError(
            f"fixture {bench_archive.fixture_id(entry)}: page payload does not match "
            "the archived content digest"
        )
    return payload


def _source(entry: dict[str, Any], meta: dict[str, Any], parent: Path) -> Path:
    payload = bench_archive.payload_path(entry, meta)
    root = bench_archive.extract_source(payload, parent / entry["project"])
    digest, files = bench_archive.tree_digest(root)
    if digest != meta["content"]["tree_sha256"] or files != meta["content"]["files"]:
        raise bench_archive.ArchiveError(
            f"fixture {bench_archive.fixture_id(entry)}: source payload does not "
            "match the archived content digest"
        )
    return root


def _index_docs(conn, settings, entry: dict[str, Any], meta: dict[str, Any]) -> dict:
    """Replay the archived page bodies through the production clean, split and store path."""
    from libref.chunking import split_markdown_dual
    from libref.services.docs.page_pipeline import PagePipeline
    from libref.services.docs.scrape_plan import build_doc_inputs, doc_budgets
    from libref.services.registry.libraries import LibraryService
    from libref.store.document_store import DocumentStore
    from libref.text.normalize import classify_content

    library = str(entry["library"])
    version = str(entry["version"])
    ecosystem = str(entry["ecosystem"])
    library_id, version_id = LibraryService(conn).ensure_library_version(
        library, version, ecosystem
    )
    budgets = doc_budgets(settings)
    pipeline = PagePipeline(settings)
    store = DocumentStore(conn)
    lanes = {"embedding": 0, "bm25": 0}
    pages = 0
    chunks = 0
    empty = 0
    cjk_pages = 0
    paths: list[str] = []
    stages = {"clean": 0.0, "split": 0.0, "store": 0.0, "commit": 0.0}
    for row in bench_archive.iter_pages(_verify_pages(entry, meta)):
        url = row["url"]
        content_type = row["content_type"]
        started = time.perf_counter()
        markdown = pipeline.clean_with_cache(
            classify_content(content_type, url), row["body"], url
        )
        stages["clean"] += time.perf_counter() - started
        if not markdown.strip():
            empty += 1
            continue
        started = time.perf_counter()
        dual = split_markdown_dual(markdown, url, budgets=budgets)
        inputs = build_doc_inputs(
            dual.embedding + dual.bm25, "text/markdown", "markdown"
        )
        stages["split"] += time.perf_counter() - started
        if not inputs:
            empty += 1
            continue
        started = time.perf_counter()
        store.store_page(
            version_id,
            library_id,
            url,
            "stored",
            chunks=inputs,
            raw_content=markdown,
        )
        stages["store"] += time.perf_counter() - started
        pages += 1
        paths.append(urlsplit(url).path or "/")
        if CJK_RUN_RE.search(markdown):
            cjk_pages += 1
        chunks += len(inputs)
        for item in inputs:
            lanes[item.chunk_path] = lanes.get(item.chunk_path, 0) + 1
    started = time.perf_counter()
    conn.commit()
    stages["commit"] += time.perf_counter() - started
    evidence = meta["content"]["doc_version"]
    return {
        "stages_ms": {name: int(value * 1000) for name, value in stages.items()},
        "pages": pages,
        "page_paths": paths,
        "cjk_pages": cjk_pages,
        "empty": empty,
        "chunks": chunks,
        "lanes": lanes,
        "urls_sha256": meta["content"]["urls_sha256"],
        "doc_version": evidence["value"],
        "doc_version_signal": evidence["signal"],
    }


def _check_docs(name: str, entry: dict[str, Any], info: dict) -> None:
    """Fail on an empty corpus, and on a corpus language the pages do not show.

    The declared language decides which side of the cross-lingual comparison the
    fixture measures, so it is measured from the indexed pages instead of trusted.
    A fixture that limits its stream with path prefixes additionally asserts every
    page stays inside them: a prefix that matches nothing fails silently otherwise.
    Declared URL exclusions are checked the same way, so a re-acquisition that
    starts pulling the excluded pages again cannot pass as the same corpus.
    """
    if not info["pages"] or not info["chunks"]:
        raise bench_archive.ArchiveError(
            f"fixture {name}: pages={info['pages']} chunks={info['chunks']}"
        )
    declared = str(entry.get("corpus_lang") or "")
    if not declared:
        raise bench_archive.ArchiveError(f"fixture {name}: spec has no corpus_lang")
    measured = "cjk" if info["cjk_pages"] * 2 >= info["pages"] else "en"
    if measured != declared:
        raise bench_archive.ArchiveError(
            f"fixture {name}: corpus_lang={declared} but "
            f"{info['cjk_pages']}/{info['pages']} pages contain CJK"
        )
    prefixes = [str(p) for p in (entry.get("path_prefixes") or ())]
    if prefixes:
        outside = [
            url
            for url in info.get("page_paths", [])
            if not any(
                url == prefix or url.startswith(prefix.rstrip("/") + "/")
                for prefix in prefixes
            )
        ]
        if outside:
            raise bench_archive.ArchiveError(
                f"fixture {name}: {len(outside)} pages escape path_prefixes "
                f"{prefixes}: {outside[:3]}"
            )
    exclusions = [str(p) for p in (entry.get("exclude_patterns") or ())]
    if exclusions:
        hits = [
            url
            for url in info.get("page_paths", [])
            if any(re.search(pattern, url) for pattern in exclusions)
        ]
        if hits:
            raise bench_archive.ArchiveError(
                f"fixture {name}: {len(hits)} pages match exclude_patterns "
                f"{exclusions}: {hits[:3]}"
            )
    _check_budget(name, entry, info)


def _check_budget(name: str, entry: dict[str, Any], info: dict) -> None:
    """Cost bounds the spec declares: a warehouse that outgrows its budget fails loudly."""
    if entry.get("max_build_ms") is not None and info.get("elapsed_ms", 0) > int(
        entry["max_build_ms"]
    ):
        raise bench_archive.ArchiveError(
            f"fixture {name}: build took {info.get('elapsed_ms')}ms, "
            f"over budget {entry['max_build_ms']}ms"
        )


def _languages(root: Path) -> set[str]:
    """Languages present in an archived tree, from the suffixes the extractor accepts."""
    from libref.astminer.config import config_for_suffix

    found: set[str] = set()
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        config = config_for_suffix(path.suffix)
        if config is not None:
            found.add(config.name)
    return found


def _check_code(name: str, entry: dict[str, Any], info: dict, root: Path) -> None:
    """Fail on a silently empty extraction instead of reporting a green corpus."""
    expected = set(entry.get("languages") or ())
    if not expected:
        raise bench_archive.ArchiveError(f"fixture {name}: spec has no languages")
    found = _languages(root)
    if found != expected:
        raise bench_archive.ArchiveError(
            f"fixture {name}: sources are {sorted(found)} but the spec says "
            f"{sorted(expected)}"
        )
    if not info["files"] or info["parsed"] != info["files"]:
        raise bench_archive.ArchiveError(
            f"fixture {name}: parsed {info['parsed']} of {info['files']} files"
        )
    if int(info.get("skipped_oversize", 0)):
        raise bench_archive.ArchiveError(
            f"fixture {name}: {info['skipped_oversize']} oversize files skipped"
        )
    for key in ("entities", "calls", "source_chunks"):
        if not info[key]:
            raise bench_archive.ArchiveError(f"fixture {name}: {key} is zero")
    if entry.get("max_files") is not None and info["files"] > int(entry["max_files"]):
        raise bench_archive.ArchiveError(
            f"fixture {name}: {info['files']} files over budget {entry['max_files']}"
        )


def _index_code(conn, settings, entry: dict[str, Any], meta: dict[str, Any]) -> dict:
    """Index the frozen source archive through the production parse, chunk and mine path.

    The archive already holds only the indexed subtree, so the unpacked tree is
    the index root. It is unpacked into a temporary directory: third-party
    sources never land inside the repository, where they would be collected by
    tooling and would add a second copy of the archive on disk.
    """
    from libref.services.code.code_ingest import index_repo
    from libref.services.code.mining_refresh import mine_patterns
    from libref.services.registry.libraries import LibraryService

    stages = {"unpack": 0.0, "index": 0.0, "verify": 0.0, "mine": 0.0}
    with tempfile.TemporaryDirectory(prefix="libref-bench-src-") as tmp:
        started = time.perf_counter()
        source = _source(entry, meta, Path(tmp))
        stages["unpack"] += time.perf_counter() - started
        started = time.perf_counter()
        counts = index_repo(
            conn,
            str(entry["library"]),
            str(entry["version"]),
            str(source),
            repos_dir=Path(tmp),
            ecosystem=str(entry["ecosystem"]),
            settings=settings,
        )
        stages["index"] += time.perf_counter() - started
        started = time.perf_counter()
        _check_code(
            bench_archive.fixture_id(entry),
            entry,
            {
                "files": int(counts.get("files", 0)),
                "parsed": int(counts.get("parsed", 0)),
                "entities": int(counts.get("entities", 0)),
                "calls": int(counts.get("calls", 0)),
                "source_chunks": int(counts.get("source_chunks", 0)),
            },
            source,
        )
        stages["verify"] += time.perf_counter() - started
    library = str(entry["library"])
    version = str(entry["version"])
    ecosystem = str(entry["ecosystem"])
    started = time.perf_counter()
    # Code corpora hold only implementation sources, so the default usage
    # profile is empty by design. Mine the implementation profile here to keep
    # the code side-table populated and the build assertion meaningful.
    patterns = mine_patterns(
        conn, library, version, ecosystem=ecosystem, profile="implementation"
    )
    stages["mine"] += time.perf_counter() - started
    _library_id, version_id = LibraryService(conn).ensure_library_version(
        library, version, ecosystem
    )
    patterns_total = conn.execute(
        "SELECT count(*) FROM seq_patterns WHERE version_id=?", (version_id,)
    ).fetchone()
    clusters = conn.execute(
        "SELECT count(*) FROM api_clusters WHERE version_id=?", (version_id,)
    ).fetchone()
    return {
        "stages_ms": {name: int(value * 1000) for name, value in stages.items()},
        "files": int(counts.get("files", 0)),
        "parsed": int(counts.get("parsed", 0)),
        "entities": int(counts.get("entities", 0)),
        "calls": int(counts.get("calls", 0)),
        "source_chunks": int(counts.get("source_chunks", 0)),
        "skipped_oversize": int(counts.get("skipped_oversize", 0)),
        "patterns": int(patterns_total[0]) if patterns_total else 0,
        "pattern_hits": len(patterns),
        "clusters": int(clusters[0]) if clusters else 0,
        "commit": str(meta["content"].get("commit") or ""),
    }


def _bind_entity_sources(conn, entries: list[dict[str, Any]]) -> dict[str, str]:
    """Bind every docs version to its code entity source after a rebuild.

    The spec declares the binding (`entity_source`); the dataset carries it as
    rows, so a rebuild without this step leaves doc retrieval without entities
    and silently changes mining reads."""
    from libref.services.registry.libraries import LibraryService
    from tests.e2e.bench import archive as bench_archive

    bound: dict[str, str] = {}
    for entry in entries:
        if entry.get("kind") != "docs":
            continue
        source_ref = str(entry.get("entity_source") or "")
        if not source_ref:
            continue
        source = next(
            (item for item in entries if bench_archive.fixture_id(item) == source_ref),
            None,
        )
        if source is None:
            continue
        LibraryService(conn).bind_entity_source(
            str(entry["library"]),
            str(entry["version"]),
            str(source["version"]),
            ecosystem=str(entry["ecosystem"]),
            source_ecosystem=str(source["ecosystem"]),
        )
        bound[bench_archive.fixture_id(entry)] = source_ref
    return bound


def _mine_doc_usage(
    conn, settings, entries: list[dict[str, Any]], manifest: dict
) -> None:
    """Mine doc-snippet usage patterns and refresh derived features per docs fixture.

    The frozen dataset carries the mining signals itself, so a sweep against
    `data/bench.db` exercises the same rows a calibration copy would; the
    calibration script remains only a refresh shortcut for an existing copy.
    A docs fixture whose derivation produced no feature rows is a silent-empty
    corpus and fails the build, while a zero pattern count is legitimate for
    corpora whose snippets never repeat a call sequence.
    """
    from libref.services.code.mining_refresh import mine_patterns
    from libref.services.docs.feature_refresh import refresh_doc_features
    from tests.e2e.bench.evaluate_doc_features import (
        _bind_entity_source,
        _ingest_code_blocks,
    )

    for entry in entries:
        if entry.get("kind") != "docs":
            continue
        name = bench_archive.fixture_id(entry)
        info = manifest["fixtures"][name]
        started = time.monotonic()
        _bind_entity_source(conn, entry, info)
        version_row = conn.execute(
            "SELECT v.id FROM versions v JOIN libraries l ON l.id=v.library_id"
            " WHERE l.name=? AND l.ecosystem=? AND v.version=?",
            (info["library"], info["ecosystem"], info["version"]),
        ).fetchone()
        if version_row is None:
            raise bench_archive.ArchiveError(f"fixture {name}: version not indexed")
        version_id = int(version_row[0])
        sourced = _ingest_code_blocks(conn, entry, info, version_id, settings)
        patterns = mine_patterns(
            conn,
            str(info["library"]),
            str(info["version"]),
            ecosystem=str(info["ecosystem"]),
            profile="usage",
        )
        counts = refresh_doc_features(
            conn,
            str(info["library"]),
            str(info["version"]),
            ecosystem=str(info["ecosystem"]),
            settings=settings,
        )
        conn.commit()
        feature_rows = int(
            conn.execute(
                "SELECT count(*) FROM doc_features WHERE version_id=?", (version_id,)
            ).fetchone()[0]
        )
        if not feature_rows:
            raise bench_archive.ArchiveError(
                f"fixture {name}: doc_features is empty after usage derivation"
            )
        from tests.e2e.bench.evaluate import _snippet_funnel

        info["usage_snippet_pages"] = int(sourced.get("pages", 0))
        info["usage_patterns"] = len(patterns)
        info["snippet_funnel"] = _snippet_funnel(conn, version_id)
        info["derived_features"] = counts
        info["mining_elapsed_ms"] = int((time.monotonic() - started) * 1000)


def build(
    out_dir: Path = DATA,
    names: list[str] | None = None,
    settings_overrides: dict | None = None,
) -> dict:
    """Rebuild the dataset from the archive and write its manifest.

    Settings overrides exist for indexing-parameter sweeps: chunk budgets are
    fixed at build time, so a variant needs its own dataset.
    """
    from libref.db import apply_migrations, open_db
    from tests.e2e.bench.fakes import bench_settings

    entries = bench_archive.select(names)
    verified = {bench_archive.fixture_id(e): bench_archive.verify(e) for e in entries}
    _prepare_out(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / "bench.db"
    settings = bench_settings(db_path, **(settings_overrides or {}))
    conn = open_db(db_path)
    apply_migrations(conn)
    manifest: dict[str, Any] = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fixtures": {},
    }
    try:
        for entry in entries:
            name = bench_archive.fixture_id(entry)
            meta = verified[name]
            started = time.monotonic()
            if entry["kind"] == "docs":
                info = _index_docs(conn, settings, entry, meta)
            else:
                info = _index_code(conn, settings, entry, meta)
            info["elapsed_ms"] = int((time.monotonic() - started) * 1000)
            if entry["kind"] == "docs":
                _check_docs(name, entry, info)
            else:
                _check_budget(name, entry, info)
            info.update(
                {
                    "kind": entry["kind"],
                    "project": entry["project"],
                    "library": entry["library"],
                    "version": entry["version"],
                    "ecosystem": entry["ecosystem"],
                    "tier": str(entry.get("tier") or "main"),
                    "revision": meta["revision"],
                    "payload_sha256": meta["payload"]["sha256"],
                    "acquired_at": meta["acquired_at"],
                    "source": meta["recipe"].get(
                        "start_url" if entry["kind"] == "docs" else "repo_url", ""
                    ),
                }
            )
            manifest["fixtures"][name] = info
        bound = _bind_entity_sources(conn, entries)
        for name, source_ref in bound.items():
            manifest["fixtures"][name]["entity_source"] = source_ref
        _mine_doc_usage(conn, settings, entries, manifest)
    finally:
        conn.close()
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    args = _parse_args()
    try:
        manifest = build(Path(args.out), args.fixture)
    except bench_archive.ArchiveError as exc:
        print(f"FAIL {exc}")
        return 1
    for name, info in manifest["fixtures"].items():
        summary = ", ".join(f"{key}={value}" for key, value in info.items())
        print(f"{name}: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
