"""Usage weighting, caps, cross-source dedup and probe registration acceptance."""

from __future__ import annotations

import pytest

from libref.services.code.mining_read import MiningReadService
from libref.services.code.mining_refresh import mine_patterns
from libref.services.code.mining_refresh.dedup import dedup_key
from libref.services.code.probe_register import (
    apply_file_selection,
    register_doc_source_from_probe,
    register_repo_source_from_probe,
)
from libref.services.code.usage_sources import (
    normalize_limits,
    normalize_weight,
    register_source,
)
from libref.services.registry.libraries import LibraryService

pytestmark = pytest.mark.integration

_UID = 0


def _next_uid(prefix: str) -> str:
    global _UID
    _UID += 1
    return f"{prefix}:{_UID}"


def _seed_calls(
    conn,
    version_id: int,
    source_id: int,
    source_role: str,
    specs: list[tuple[str, list[str]]],
    *,
    library_id: int = 1,
    salt: str = "",
    nargs: int = 0,
) -> None:
    """Insert one scope per spec entry: (caller_file, [callee, ...])."""
    for index, (caller_file, callees) in enumerate(specs):
        scope = f"{caller_file}\x00fn{index}_{source_id}"
        if salt:
            args = (
                "["
                + ", ".join(f'"{salt}{index}_{slot}"' for slot in range(index + 1))
                + "]"
            )
        elif nargs:
            args = "[" + ", ".join(f'"p{slot}"' for slot in range(nargs)) + "]"
        else:
            args = "[]"
        for order, callee in enumerate(callees):
            conn.execute(
                "INSERT INTO call_instances(call_uid, callee_name, args, repo,"
                " caller_file, line_start, line_end, confidence, library_id,"
                " version_id, caller, source_id, sample_id, source_role,"
                " origin_kind, in_target_api, scope, resolve_kind,"
                " relation_kind, target_status, argument_count, call_order,"
                " start_byte) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    _next_uid(f"w{version_id}s{source_id}"),
                    callee,
                    args,
                    "seed",
                    caller_file,
                    10 + order,
                    10 + order,
                    "EXTRACTED",
                    library_id,
                    version_id,
                    f"fn{index}_{source_id}",
                    source_id,
                    f"sample-{source_id}-{caller_file}-{index}",
                    source_role,
                    "repo_file",
                    1,
                    scope,
                    "same-file",
                    "direct",
                    "resolved_target",
                    0,
                    order,
                    order,
                ),
            )
    conn.commit()


def _setup_two_sources(conn) -> tuple[int, int, int]:
    library_id, version_id = LibraryService(conn).ensure_library_version("demo", "0.9")
    official = register_source(
        conn,
        version_id=version_id,
        source_key="official:small",
        source_role="official_example",
    )
    reference = register_source(
        conn,
        version_id=version_id,
        source_key="reference:big",
        source_role="reference_project",
    )
    conn.commit()
    return library_id, version_id, official, reference


def test_role_defaults_and_normalization(conn):
    assert normalize_weight("official_example", None) == 1.0
    assert normalize_weight("reference_project", None) == 0.4
    assert normalize_weight("test", None) == 0.6
    assert normalize_weight("official_example", 99.0) == 10.0
    assert normalize_weight("official_example", -3.0) == 0.0
    assert normalize_limits("reference_project", None)["max_per_source"] == 500
    assert normalize_limits("official_example", None)["max_per_file"] == 200
    merged = normalize_limits("reference_project", {"max_per_source": 7})
    assert merged["max_per_source"] == 7
    assert merged["max_per_file"] == 50
    _library_id, version_id = LibraryService(conn).ensure_library_version("w", "1")
    sid = register_source(
        conn, version_id=version_id, source_key="k", source_role="test"
    )
    weight, limits = conn.execute(
        "SELECT weight, limits FROM code_sources WHERE id=?", (sid,)
    ).fetchone()
    assert float(weight) == 0.6
    assert "max_per_source" in str(limits)


def test_weighted_ranking_prefers_official(conn):
    library_id, version_id, official, reference = _setup_two_sources(conn)
    _seed_calls(
        conn,
        version_id,
        official,
        "official_example",
        [(f"off{i}.py", ["w_alpha", "w_beta"]) for i in range(2)],
        library_id=library_id,
        salt="off",
    )
    _seed_calls(
        conn,
        version_id,
        reference,
        "reference_project",
        [(f"ref{i}.py", ["w_gamma", "w_delta"]) for i in range(4)],
        library_id=library_id,
        salt="ref",
    )
    results = mine_patterns(conn, "demo", "0.9", minsup=2)
    by_pattern = {tuple(r["pattern"]): r for r in results}
    assert ("w_alpha", "w_beta") in by_pattern
    assert ("w_gamma", "w_delta") in by_pattern
    official_row = by_pattern[("w_alpha", "w_beta")]
    reference_row = by_pattern[("w_gamma", "w_delta")]
    assert official_row["support"] == 2
    assert reference_row["support"] == 4
    assert official_row["weighted_support"] == pytest.approx(2.0)
    assert reference_row["weighted_support"] == pytest.approx(1.6)
    assert results[0]["pattern"] == ["w_alpha", "w_beta"]
    rows = conn.execute(
        "SELECT pattern, support, weighted_support FROM seq_patterns"
        " WHERE version_id=? ORDER BY weighted_support DESC",
        (version_id,),
    ).fetchall()
    assert float(rows[0][2]) == pytest.approx(2.0)


def test_cross_source_dedup_keeps_evidence(conn):
    library_id, version_id, official, reference = _setup_two_sources(conn)
    _seed_calls(
        conn,
        version_id,
        official,
        "official_example",
        [("dup_official.py", ["d_echo", "d_foxtrot"])],
        library_id=library_id,
    )
    _seed_calls(
        conn,
        version_id,
        reference,
        "reference_project",
        [("dup_reference.py", ["d_echo", "d_foxtrot"])],
        library_id=library_id,
    )
    _seed_calls(
        conn,
        version_id,
        official,
        "official_example",
        [("dup_official_b.py", ["d_echo", "d_foxtrot"])],
        library_id=library_id,
        nargs=2,
    )
    _seed_calls(
        conn,
        version_id,
        reference,
        "reference_project",
        [("dup_reference_b.py", ["d_echo", "d_foxtrot"])],
        library_id=library_id,
        nargs=2,
    )
    # Same language plus same call order plus same shapes fold into one key.
    assert dedup_key("python", ["d_echo", "d_foxtrot"], ["a", "b"]) == dedup_key(
        "Python", ["d_echo", "d_foxtrot"], ["a ", "b"]
    )
    results = mine_patterns(conn, "demo", "0.9", minsup=2)
    row = next(r for r in results if r["pattern"] == ["d_echo", "d_foxtrot"])
    # Support counts distinct carrier pages across all four samples;
    # weighted support sums the raw sample weights (2 x 1.0 + 2 x 0.4).
    assert row["support"] == 4
    assert row["weighted_support"] == pytest.approx(2.8)
    groups = conn.execute(
        "SELECT dedup_key, members, weight FROM mining_dedup_map WHERE version_id=?",
        (version_id,),
    ).fetchall()
    assert len(groups) == 2
    import json as _json

    assert all(len(_json.loads(key[1])) == 2 for key in groups)
    assert all(float(key[2]) == pytest.approx(1.0) for key in groups)
    evidence = MiningReadService(conn).pattern_evidence(
        ["d_echo", "d_foxtrot"],
        library="demo",
        version="0.9",
        limit=10,
        dedup=False,
    )
    assert len(evidence) == 4
    assert str(evidence[0].get("source_role")) == "official_example"


def test_caps_truncate_with_report_but_not_evidence(conn):
    library_id, version_id = LibraryService(conn).ensure_library_version("cap", "1")
    source = register_source(
        conn,
        version_id=version_id,
        source_key="reference:capped",
        source_role="reference_project",
        limits={"max_per_source": 2},
    )
    conn.commit()
    _seed_calls(
        conn,
        version_id,
        source,
        "reference_project",
        [(f"cap{i}.py", ["c_golf", "c_hotel"]) for i in range(6)],
        library_id=library_id,
        salt="cap",
    )
    assert mine_patterns(conn, "cap", "1", minsup=2) == []
    import json as _json

    stats = conn.execute(
        "SELECT truncated, dedup FROM mining_run_stats WHERE version_id=?",
        (version_id,),
    ).fetchone()
    assert stats is not None
    truncated = _json.loads(stats[0])
    assert truncated["per_source_truncated"] == 10
    assert truncated["kept_rows"] == 2
    diagnostics = MiningReadService(conn).mining_diagnostics("cap", "1")
    assert diagnostics["mining_input"]
    report = next(iter(diagnostics["mining_input"].values()))
    assert report["truncated"]["per_source_truncated"] == 10
    # Caps constrain pattern input only; evidence still sees every call.
    evidence = MiningReadService(conn).pattern_evidence(
        ["c_golf", "c_hotel"], library="cap", version="1", limit=20
    )
    assert len(evidence) == 6


def test_probe_register_roundtrip_and_idempotency(conn, tmp_path):
    repo = tmp_path / "probe_reg"
    repo.mkdir()
    (repo / "a.py").write_text("import demo\ndemo.run()\n", encoding="utf-8")
    (repo / "b.py").write_text("import demo\ndemo.walk()\n", encoding="utf-8")
    (repo / "c.txt").write_text("notes\n", encoding="utf-8")
    from libref.services.code.probe import probe_repo

    probe = probe_repo(str(repo), only_files=["a.py", "b.py"])
    assert probe.effective_files == 2
    first = register_repo_source_from_probe(
        conn,
        library="demo",
        version="0.9",
        source=str(repo),
        only_files=["a.py", "b.py"],
        source_role="reference_project",
        target_prefixes=["demo."],
        allow_local=True,
    )
    second = register_repo_source_from_probe(
        conn,
        library="demo",
        version="0.9",
        source=str(repo),
        only_files=["a.py", "b.py"],
        source_role="reference_project",
        target_prefixes=["demo."],
        allow_local=True,
    )
    assert first["source_id"] == second["source_id"]
    with pytest.raises(ValueError, match="CLI-only"):
        register_repo_source_from_probe(
            conn,
            library="demo",
            version="0.9",
            source=str(repo),
            only_files=["a.py"],
            allow_local=False,
        )
    with pytest.raises(ValueError, match="commit sha"):
        register_repo_source_from_probe(
            conn,
            library="demo",
            version="0.9",
            source="https://github.com/example/demo.git",
            allow_local=False,
        )
    kept, _ = apply_file_selection(
        ["a.py", "b.py", "c.txt"], only_files=["a.py", "b.py"]
    )
    assert kept == ["a.py", "b.py"]
    doc_first = register_doc_source_from_probe(
        conn,
        library="demo",
        version="0.9",
        start_url="https://docs.example/guide",
        pages=["https://docs.example/guide#quickstart"],
    )
    doc_second = register_doc_source_from_probe(
        conn,
        library="demo",
        version="0.9",
        start_url="https://docs.example/guide",
        pages=["https://docs.example/guide#quickstart"],
    )
    assert doc_first["source_id"] == doc_second["source_id"]
    with pytest.raises(ValueError, match="http"):
        register_doc_source_from_probe(
            conn,
            library="demo",
            version="0.9",
            start_url="/tmp/local-docs",
        )


def test_probe_selection_matches_indexed_files(conn, tmp_path):
    from libref.services.code.code_ingest import index_repo
    from libref.services.code.probe import probe_repo

    repo = tmp_path / "probe_index"
    repo.mkdir()
    (repo / "keep.py").write_text('print("hi")\nlen([1])\n', encoding="utf-8")
    (repo / "skip.txt").write_text("notes\n", encoding="utf-8")
    probe = probe_repo(str(repo), exclude_patterns=[r"\.txt$"])
    assert probe.effective_files == 1
    register_repo_source_from_probe(
        conn,
        library="demo",
        version="0.9",
        source=str(repo),
        exclude_patterns=[r"\.txt$"],
        source_role="reference_project",
        target_prefixes=["demo."],
        allow_local=True,
    )
    index_repo(
        conn,
        "demo",
        "0.9",
        str(repo),
        repos_dir=tmp_path / "repos",
        source_role="reference_project",
        exclude_patterns=[r"\.txt$"],
    )
    files = {
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT caller_file FROM call_instances"
            " WHERE version_id=(SELECT id FROM versions WHERE version='0.9'"
            " ORDER BY id DESC LIMIT 1) AND source_role='reference_project'"
        ).fetchall()
    }
    assert files
    assert all(str(name).endswith("keep.py") for name in files)


def test_fingerprint_change_rebuilds_profile(conn):
    library_id, version_id = LibraryService(conn).ensure_library_version("fp", "1")
    source = register_source(
        conn,
        version_id=version_id,
        source_key="official:fp",
        source_role="official_example",
    )
    conn.commit()
    _seed_calls(
        conn,
        version_id,
        source,
        "official_example",
        [(f"fp{i}.py", ["f_one", "f_two"]) for i in range(2)],
        library_id=library_id,
        salt="fp",
    )
    assert mine_patterns(conn, "fp", "1", minsup=2)
    before = conn.execute(
        "SELECT fingerprint FROM mining_profiles WHERE version_id=? AND name='usage'",
        (version_id,),
    ).fetchone()[0]
    register_source(
        conn,
        version_id=version_id,
        source_key="official:fp",
        source_role="official_example",
        limits={"max_per_file": 100},
    )
    conn.commit()
    assert mine_patterns(conn, "fp", "1", minsup=2)
    after = conn.execute(
        "SELECT fingerprint FROM mining_profiles WHERE version_id=? AND name='usage'",
        (version_id,),
    ).fetchone()[0]
    assert before != after
    stats = conn.execute(
        "SELECT fingerprint FROM mining_run_stats WHERE version_id=?", (version_id,)
    ).fetchone()
    assert stats is not None
    assert stats[0] == after
