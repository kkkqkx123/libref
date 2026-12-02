"""Sync pinned real repositories for the usage-mining E2E review.

Usage: uv run python tests/e2e/sync_usage_repos.py [--only target|reference] [--update]
Default mode verifies: every wanted checkout must already resolve to the commit
recorded in repos.lock.json. A mismatch (moved tag or tampered checkout) exits 1
without rewriting the lock. --update explicitly re-pins the wanted repos to
their current tag position and rewrites the lock. Network failures exit 2 to
mark the environment unavailable; they are not regressions.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
MANIFEST = HERE / "fixtures" / "usage_mining" / "repos.json"
LOCK = HERE / "fixtures" / "usage_mining" / "repos.lock.json"
REPO_ROOT = HERE / "repos" / "usage"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="sync pinned usage-mining repos")
    parser.add_argument("--only", action="append", default=None)
    parser.add_argument(
        "--update",
        action="store_true",
        help="re-pin the wanted repos to their current tag position",
    )
    return parser.parse_args()


def _head_commit(root: Path) -> str:
    from dulwich.repo import Repo

    return Repo(str(root)).head().decode("utf-8", "replace")


def _clone(url: str, tag: str, target: Path) -> None:
    from dulwich import porcelain

    target.parent.mkdir(parents=True, exist_ok=True)
    last: Exception | None = None
    for attempt in range(3):
        parent = Path(
            tempfile.mkdtemp(prefix=target.name + ".clone-", dir=target.parent)
        )
        staging = parent / "repo"
        try:
            porcelain.clone(url, str(staging), depth=1, branch=tag)
        except Exception as exc:  # noqa: BLE001 — retries then reports env failure
            last = exc
            shutil.rmtree(parent, ignore_errors=True)
            if attempt >= 2:
                break
            time.sleep(min(0.5 * (2**attempt), 4.0) + random.uniform(0.0, 0.2))
            continue
        staging.replace(target)
        shutil.rmtree(parent, ignore_errors=True)
        return
    raise RuntimeError(f"clone failed for {url}@{tag}: {last}")


def _fresh_clone(url: str, tag: str, target: Path) -> None:
    # Re-pinning replaces the checkout so a moved tag cannot linger on disk.
    shutil.rmtree(target, ignore_errors=True)
    _clone(url, tag, target)


def main() -> int:
    args = _parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    repo_keys = [
        key
        for key, entry in manifest.items()
        if isinstance(entry, dict) and "url" in entry and "tag" in entry
    ]
    wanted = set(args.only or repo_keys)
    unknown = sorted(wanted - set(repo_keys))
    if unknown:
        print(f"unknown repo key: {unknown}", file=sys.stderr)
        return 1
    old_lock: dict[str, Any] = {}
    if LOCK.is_file():
        old_lock = json.loads(LOCK.read_text(encoding="utf-8"))
    old_repos = old_lock.get("repos", {})
    new_repos = dict(old_repos)
    changed = False
    for key in repo_keys:
        if key not in wanted:
            continue
        entry = manifest[key]
        name = str(entry["name"])
        tag = str(entry["tag"])
        target = REPO_ROOT / name / tag
        locked = old_repos.get(key, {})
        if locked.get("tag") != tag or locked.get("url") != entry["url"]:
            # Reviewed manifest intent changed: re-pin this key in any mode.
            if locked:
                print(f"{key} manifest now points at tag={tag}; pinning")
            else:
                print(f"{key} no lock entry yet; pinning tag={tag}")
            try:
                _fresh_clone(str(entry["url"]), tag, target)
                commit = _head_commit(target)
            except Exception as exc:  # noqa: BLE001
                print(f"SKIP env unavailable for {key}: {exc}", file=sys.stderr)
                return 2
            new_repos[key] = {
                **entry,
                "commit": commit,
                "path": target.relative_to(ROOT).as_posix(),
            }
            changed = True
            print(f"{key} tag={tag} commit={commit} path={new_repos[key]['path']}")
            continue
        if (target / ".git").is_dir():
            try:
                commit = _head_commit(target)
            except Exception as exc:  # noqa: BLE001
                print(f"SKIP env unavailable for {key}: {exc}", file=sys.stderr)
                return 2
            if locked.get("commit") and commit != locked["commit"]:
                if not args.update:
                    print(
                        f"lock mismatch for {key}: checkout is {commit} "
                        f"but lock pins {locked['commit']}; the tag may have "
                        "moved upstream or the checkout was tampered with; "
                        "re-run with --update to re-pin explicitly",
                        file=sys.stderr,
                    )
                    return 1
                print(f"{key} checkout drifted; re-pinning tag={tag}")
                try:
                    _fresh_clone(str(entry["url"]), tag, target)
                    commit = _head_commit(target)
                except Exception as exc:  # noqa: BLE001
                    print(f"SKIP env unavailable for {key}: {exc}", file=sys.stderr)
                    return 2
                changed = True
            new_repos[key] = {
                **entry,
                "commit": commit,
                "path": target.relative_to(ROOT).as_posix(),
            }
            print(f"{key} tag={tag} commit={commit} path={new_repos[key]['path']}")
            continue
        try:
            _clone(str(entry["url"]), tag, target)
            commit = _head_commit(target)
        except Exception as exc:  # noqa: BLE001
            print(f"SKIP env unavailable for {key}: {exc}", file=sys.stderr)
            return 2
        if locked.get("commit") and commit != locked["commit"]:
            if not args.update:
                print(
                    f"lock mismatch for {key}: fresh clone of tag={tag} is {commit} "
                    f"but lock pins {locked['commit']}; the tag moved upstream; "
                    "re-run with --update to re-pin explicitly",
                    file=sys.stderr,
                )
                return 1
            print(f"{key} tag moved upstream; re-pinning tag={tag}")
        new_repos[key] = {
            **entry,
            "commit": commit,
            "path": target.relative_to(ROOT).as_posix(),
        }
        changed = True
        print(f"{key} tag={tag} commit={commit} path={new_repos[key]['path']}")
    if changed:
        LOCK.write_text(
            json.dumps(
                {
                    "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
                    "repos": new_repos,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    else:
        print("all wanted checkouts match the lock; nothing to do")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
