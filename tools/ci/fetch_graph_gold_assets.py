#!/usr/bin/env python3
"""Copy frozen graph-gold assets into the ignored benchmark directories.

The script reads only a local asset directory or cache. It performs no network
access and adds no checksum or signature gate; the benchmark archive metadata
remains the authority for corpus identity.
"""

from __future__ import annotations

import argparse
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DEST = ROOT / "tests" / "e2e" / "bench"
BENCH_SOURCE = Path("bench.db")
BENCH_DEST = Path("data") / "bench.db"
DOC_FIXTURE = Path("fixtures") / "gradle" / "docs"


def _copy_file(source: Path, dest: Path, *, force: bool) -> bool:
    if dest.exists() and not force:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    return True


def _copy_tree(source: Path, dest: Path, *, force: bool) -> bool:
    if dest.exists() and not force:
        return False
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, dest)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir",
        default=os.environ.get("LIBREF_GRAPH_GOLD_ASSETS"),
        help="local directory holding bench.db and fixtures/gradle/docs",
    )
    parser.add_argument("--dest-dir", type=Path, default=DEFAULT_DEST)
    parser.add_argument(
        "--force",
        action="store_true",
        help="replace assets already present in the ignored destination",
    )
    args = parser.parse_args()
    if not args.source_dir:
        parser.error("--source-dir or LIBREF_GRAPH_GOLD_ASSETS is required")

    source_root = Path(args.source_dir).resolve()
    missing = [
        path
        for path in (BENCH_SOURCE, DOC_FIXTURE)
        if not (source_root / path).exists()
    ]
    if missing:
        for path in missing:
            print(f"missing asset: {source_root / path}")
        return 2

    copied_db = _copy_file(
        source_root / BENCH_SOURCE, args.dest_dir / BENCH_DEST, force=args.force
    )
    copied_docs = _copy_tree(
        source_root / DOC_FIXTURE, args.dest_dir / DOC_FIXTURE, force=args.force
    )
    print(f"bench.db: {'copied' if copied_db else 'kept existing'}")
    print(f"gradle docs: {'copied' if copied_docs else 'kept existing'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
