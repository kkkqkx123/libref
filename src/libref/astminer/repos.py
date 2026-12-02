"""Repository management: use local directories directly, shallow-clone remote ones, walk files by extension."""

from __future__ import annotations

import sqlite3
from pathlib import Path, PurePosixPath

_SKIP_DIRS = frozenset(
    {
        ".git",
        "__pycache__",
        "node_modules",
        "vendor",
        ".venv",
        "venv",
        "target",
        "dist",
        "build",
        ".tox",
        ".eggs",
        "eggs",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "__pypackages__",
        ".hg",
        ".svn",
        ".idea",
        ".vscode",
        "test",
        "testing",
        "__tests__",
    }
)


def _peel_commit(repo, sha):
    """Follow annotated tags to the commit they point at."""
    from dulwich.objects import Tag

    obj = repo[bytes(sha)]
    while isinstance(obj, Tag):
        obj = repo[obj.object[1]]
    return obj.id


def _resolve_revision(repo, revision):
    """Resolve a tag, branch, or commit SHA to a commit id, or None when absent."""
    import re

    rev = str(revision or "").strip()
    if not rev:
        return None
    needle = rev.encode()
    for ref in (
        b"refs/tags/" + needle,
        b"refs/heads/" + needle,
        b"refs/remotes/origin/" + needle,
    ):
        try:
            sha = repo.refs[ref]
        except KeyError:
            continue
        return _peel_commit(repo, sha)
    if re.fullmatch(r"[0-9a-fA-F]{40}", rev):
        try:
            return _peel_commit(repo, needle.lower())
        except KeyError:
            return None
    return None


def _should_skip(rel: str) -> bool:
    lowered = rel.lower()
    for part in lowered.split("/"):
        if part in _SKIP_DIRS:
            return True
    filename = lowered.rsplit("/", 1)[-1]
    if filename.startswith("test_") or filename.endswith("_test.py"):
        return True
    if filename in ("conftest.py", "test.py"):
        return True
    if filename.endswith((".g.py", ".pb2.py", ".pb2_grpc.py")):
        return True
    return ".min." in lowered


def iter_source_files(
    root: Path,
    suffixes: tuple[str, ...],
    *,
    max_file_bytes: int = 1_000_000,
):
    found: list[str] = []
    for path in root.rglob("*"):
        try:
            if path.is_symlink():
                continue
        except OSError:
            continue
        if not path.is_file():
            continue
        if path.suffix not in suffixes:
            continue
        rel = path.relative_to(root).as_posix()
        if _should_skip(rel):
            continue
        try:
            if path.stat().st_size > max_file_bytes:
                continue
        except OSError:
            continue
        found.append(rel)
    found.sort()
    yield from found


def census_of_relpaths(
    items: list[tuple[str, int | None]],
    *,
    suffixes: tuple[str, ...],
    max_file_bytes: int = 1_000_000,
    subdir: str | None = None,
    exclude_patterns: tuple[str, ...] | list[str] | None = None,
) -> dict:
    """File census over (relative path, size) pairs; unknown size skips the oversize check."""
    import re as _re

    prefix = (subdir or "").strip().strip("/")
    try:
        exclude_res = tuple(_re.compile(p) for p in (exclude_patterns or ()))
    except _re.error as exc:
        raise ValueError(f"invalid exclude pattern: {exc}") from exc
    wanted: list[str] = []
    suffix_counts: dict[str, int] = {}
    top_dirs: dict[str, int] = {}
    dir_files: dict[str, int] = {}
    skipped = 0
    oversized = 0
    skipped_paths: list[str] = []
    for rel, size in items:
        suffix = PurePosixPath(rel).suffix
        if suffix not in suffixes:
            continue
        if prefix and rel != prefix and not rel.startswith(prefix + "/"):
            continue
        if any(rx.search(rel) for rx in exclude_res):
            continue
        if _should_skip(rel):
            skipped += 1
            skipped_paths.append(rel)
            continue
        if size is None:
            pass
        elif size < 0:
            skipped += 1
            skipped_paths.append(rel)
            continue
        elif size > max_file_bytes:
            oversized += 1
            continue
        suffix_counts[suffix] = suffix_counts.get(suffix, 0) + 1
        head = rel.split("/", 1)[0] if "/" in rel else "(root)"
        top_dirs[head] = top_dirs.get(head, 0) + 1
        parent = rel.rpartition("/")[0]
        while parent:
            dir_files[parent] = dir_files.get(parent, 0) + 1
            parent = parent.rpartition("/")[0]
        wanted.append(rel)
    wanted.sort()
    return {
        "files": wanted,
        "suffix_counts": suffix_counts,
        "top_dirs": top_dirs,
        "dir_files": dir_files,
        "skipped": skipped,
        "oversized": oversized,
        "skipped_paths": skipped_paths,
    }


def describe_source_files(
    root: Path,
    suffixes: tuple[str, ...],
    *,
    max_file_bytes: int = 1_000_000,
    subdir: str | None = None,
    exclude_patterns: tuple[str, ...] | list[str] | None = None,
) -> dict:
    """Read-only file census for probes: effective list plus skip and shape counters."""
    items: list[tuple[str, int | None]] = []
    for path in root.rglob("*"):
        try:
            if path.is_symlink():
                continue
        except OSError:
            continue
        if not path.is_file():
            continue
        if path.suffix not in suffixes:
            continue
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        items.append((rel, size))
    return census_of_relpaths(
        items,
        suffixes=suffixes,
        max_file_bytes=max_file_bytes,
        subdir=subdir,
        exclude_patterns=exclude_patterns,
    )


class RepoManager:
    def __init__(self, base_dir: Path):
        self._base = Path(base_dir)
        self._base.mkdir(parents=True, exist_ok=True)

    def ensure(
        self,
        conn: sqlite3.Connection,
        name: str,
        source: str,
        *,
        update: bool = False,
        revision: str | None = None,
    ) -> tuple[Path, str]:
        if not source:
            raise ValueError("empty repo source")
        maybe_local = Path(source)
        if maybe_local.is_dir():
            local = maybe_local.resolve()
            if (local / ".git").is_dir():
                if revision:
                    self._enforce_revision(local, revision)
                try:
                    commit = self._head_commit(local)
                except Exception:  # noqa: BLE001 — corrupt git dir degrades to local marker
                    commit = "local"
            else:
                commit = "local"
            self._record(conn, name, source, commit, str(local))
            return local, commit
        target = self._base / name
        base_real = self._base.resolve()
        target_real = target.resolve()
        if target_real != base_real and base_real not in target_real.parents:
            raise ValueError(f"invalid repo name: {name!r}")
        if target.exists() and not target.is_dir():
            raise ValueError(f"repo path exists and is not a directory: {target}")
        if target.is_dir() and not (target / ".git").is_dir():
            if any(target.iterdir()):
                raise ValueError(
                    f"repo directory is not a git checkout: {target} "
                    "(remove it or index a different version)"
                )
            target.rmdir()
        if target.is_dir() and (target / ".git").is_dir():
            if update:
                self._pull(target)
            if revision:
                self._enforce_revision(target, revision)
            commit = self._head_commit(target)
            self._record(conn, name, source, commit, str(target))
            return target, commit
        self._clone(source, target)
        if revision:
            self._enforce_revision(target, revision)
        commit = self._head_commit(target)
        self._record(conn, name, source, commit, str(target))
        return target, commit

    def _enforce_revision(self, target: Path, revision: str) -> None:
        """Move a managed git checkout to the requested revision.

        The current branch is pointed at the revision (it may diverge from its
        remote afterwards) and the worktree is hard-reset to match, so the
        indexed content always equals the declared version. Unknown revisions
        are fetched once; when the revision stays unresolvable (for example
        offline with a shallow checkout) the existing checkout is reused with
        a warning instead of failing. Dirty worktrees are never moved: they
        raise instead.
        """
        import warnings

        from dulwich import porcelain
        from dulwich.repo import Repo

        if not (target / ".git").is_dir():
            return
        try:
            repo = Repo(str(target))
        except Exception:  # noqa: BLE001 — unusable git dir keeps previous laxity
            return
        try:
            want = _resolve_revision(repo, revision)
            if want is None:
                try:
                    porcelain.fetch(str(target), quiet=True)
                except Exception:  # noqa: BLE001, S110 — offline fetch degrades to reuse
                    pass
                else:
                    repo.close()
                    repo = Repo(str(target))
                want = _resolve_revision(repo, revision)
                if want is None:
                    warnings.warn(
                        f"repo {target}: revision {revision!r} not present; "
                        "reusing the existing checkout as-is",
                        stacklevel=2,
                    )
                    return
            try:
                head = repo.head()
            except Exception:  # noqa: BLE001 — unreadable HEAD always re-syncs
                head = None
            if head is not None:
                if bytes(head) == str(revision or "").strip().lower().encode():
                    # Detached exactly at the requested pin (for example a tag
                    # object id): nothing to do.
                    return
                try:
                    head_commit = _peel_commit(repo, bytes(head))
                except Exception:  # noqa: BLE001 — unresolvable HEAD always re-syncs
                    head_commit = None
                if head_commit is not None and bytes(head_commit) == bytes(want):
                    return
            try:
                status = porcelain.status(repo)
            except Exception as exc:  # dulwich cannot assess some HEAD states
                raise ValueError(
                    f"repo {target}: cannot verify a clean worktree for "
                    f"revision {revision!r}: {exc}"
                ) from exc
            staged = status.staged
            if isinstance(staged, dict):
                dirty = any(staged.values()) or status.unstaged
            else:
                dirty = bool(staged) or bool(status.unstaged)
            if dirty:
                raise ValueError(
                    f"repo {target} has local modifications; refusing to check "
                    f"out revision {revision!r}"
                )
            from dulwich.refs import Ref

            repo.refs[Ref(b"HEAD")] = want
            porcelain.reset(repo, "hard")
        finally:
            repo.close()

    def _clone(self, url: str, target: Path) -> None:
        import random as _random
        import shutil as _shutil
        import tempfile as _tempfile
        import time as _time

        from dulwich import porcelain

        Path(target).parent.mkdir(parents=True, exist_ok=True)
        last: Exception | None = None
        for attempt in range(3):
            staging_parent = Path(
                _tempfile.mkdtemp(
                    prefix=target.name + ".clone-", dir=str(target.parent)
                )
            )
            staging = staging_parent / "repo"
            try:
                porcelain.clone(url, str(staging), depth=1)
            except Exception as exc:  # noqa: BLE001 — clone retries then surfaces as RuntimeError
                last = exc
                _shutil.rmtree(staging_parent, ignore_errors=True)
                if attempt >= 2:
                    break
                _time.sleep(min(0.5 * (2**attempt), 8.0) + _random.uniform(0.0, 0.1))
                continue
            try:
                staging.replace(target)
            except Exception as exc:
                _shutil.rmtree(staging_parent, ignore_errors=True)
                raise RuntimeError(f"clone failed for {url}: {exc}") from exc
            try:
                _shutil.rmtree(staging_parent, ignore_errors=True)
            except OSError:
                pass
            return
        raise RuntimeError(f"clone failed for {url}: {last}") from last

    def _pull(self, target: Path) -> None:
        import random as _random
        import time as _time

        from dulwich import porcelain

        last: Exception | None = None
        for attempt in range(3):
            try:
                porcelain.pull(str(target))
                return
            except Exception as exc:  # noqa: BLE001 — pull retries then surfaces as RuntimeError
                last = exc
                if attempt >= 2:
                    break
                _time.sleep(min(0.5 * (2**attempt), 8.0) + _random.uniform(0.0, 0.1))
        raise RuntimeError(f"pull failed for {target}: {last}") from last

    def _head_commit(self, target: Path) -> str:
        from dulwich.repo import Repo

        try:
            repo = Repo(str(target))
        except Exception as exc:
            raise RuntimeError(f"cannot open repo at {target}: {exc}") from exc
        try:
            head = repo.head()
            return head.decode() if isinstance(head, bytes) else str(head)
        except Exception as exc:
            raise RuntimeError(f"cannot read HEAD for {target}: {exc}") from exc
        finally:
            repo.close()

    def _record(
        self,
        conn: sqlite3.Connection,
        name: str,
        url: str,
        commit: str,
        local_path: str,
    ) -> None:
        conn.execute(
            "INSERT INTO repos(name, url, commit_sha, local_path)"
            " VALUES(?, ?, ?, ?)"
            " ON CONFLICT(tenant_id, name) DO UPDATE SET url=excluded.url,"
            " commit_sha=excluded.commit_sha, local_path=excluded.local_path",
            (name, url, commit, local_path),
        )
