"""Pinned usage-repo sync: verify-by-default and explicit re-pin, fully offline."""

from __future__ import annotations

import json
import sys

import pytest

pytestmark = pytest.mark.integration


def _make_repo(path, *, tag=None):
    from dulwich import porcelain

    repo = porcelain.init(str(path))
    (path / "file.c").write_text("int f(void) { return 0; }\n", encoding="utf-8")
    porcelain.add(repo, paths=["file.c"])
    porcelain.commit(
        repo,
        message=b"fixture",
        author=b"Test <test@example.org>",
        committer=b"Test <test@example.org>",
    )
    if tag is not None:
        porcelain.tag_create(repo, tag)
    commit = repo.head().decode("utf-8")
    repo.close()
    return commit


def _setup(monkeypatch, tmp_path, *, manifest, lock_repos):
    import tests.e2e.sync_usage_repos as sync

    manifest_path = tmp_path / "repos.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    lock_path = tmp_path / "repos.lock.json"
    if lock_repos is not None:
        lock_path.write_text(
            json.dumps({"generated_at": "x", "repos": lock_repos}), encoding="utf-8"
        )
    monkeypatch.setattr(sync, "MANIFEST", manifest_path)
    monkeypatch.setattr(sync, "LOCK", lock_path)
    monkeypatch.setattr(sync, "ROOT", tmp_path)
    monkeypatch.setattr(sync, "REPO_ROOT", tmp_path / "repos")
    return sync, lock_path


def _manifest(url, tag):
    return {
        "target": {
            "name": "demo",
            "url": url,
            "tag": tag,
            "note": "fixture",
        }
    }


def test_verify_mode_accepts_matching_checkout(tmp_path, monkeypatch) -> None:
    import tests.e2e.sync_usage_repos as sync_mod  # noqa: F401

    checkout = tmp_path / "repos" / "demo" / "v1"
    checkout.mkdir(parents=True)
    commit = _make_repo(checkout)
    manifest = _manifest("https://example.invalid/demo.git", "v1")
    sync, lock_path = _setup(
        monkeypatch,
        tmp_path,
        manifest=manifest,
        lock_repos={
            "target": {
                **manifest["target"],
                "commit": commit,
                "path": "repos/demo/v1",
            }
        },
    )
    before = lock_path.read_bytes()
    monkeypatch.setattr(sys, "argv", ["sync_usage_repos.py"])
    assert sync.main() == 0
    assert lock_path.read_bytes() == before


def test_verify_mode_rejects_drifted_checkout(tmp_path, monkeypatch) -> None:
    checkout = tmp_path / "repos" / "demo" / "v1"
    checkout.mkdir(parents=True)
    _make_repo(checkout)
    manifest = _manifest("https://example.invalid/demo.git", "v1")
    sync, lock_path = _setup(
        monkeypatch,
        tmp_path,
        manifest=manifest,
        lock_repos={
            "target": {
                **manifest["target"],
                "commit": "0" * 40,
                "path": "repos/demo/v1",
            }
        },
    )
    before = lock_path.read_bytes()
    monkeypatch.setattr(sys, "argv", ["sync_usage_repos.py"])
    assert sync.main() == 1
    assert lock_path.read_bytes() == before


def test_update_repins_from_local_origin(tmp_path, monkeypatch) -> None:
    origin = tmp_path / "origin"
    origin.mkdir()
    tagged_commit = _make_repo(origin, tag="v1")
    manifest = _manifest(origin.as_posix(), "v1")
    sync, lock_path = _setup(
        monkeypatch,
        tmp_path,
        manifest=manifest,
        lock_repos={
            "target": {
                **manifest["target"],
                "commit": "0" * 40,
                "path": "repos/demo/v1",
            }
        },
    )
    monkeypatch.setattr(sys, "argv", ["sync_usage_repos.py", "--update"])
    assert sync.main() == 0
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    assert lock["repos"]["target"]["commit"] == tagged_commit
