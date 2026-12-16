"""Call trust convergence: vocabulary, failure kinds, roles, admission parity."""

from __future__ import annotations

import sqlite3

import pytest
from pydantic import ValidationError

from libref.astminer import config as ast_config
from libref.astminer import engine as ast_engine
from libref.astminer.models import (
    ApiDeclRecord,
    CallInstanceRecord,
    RawCall,
)
from libref.astminer.resolution import resolve_calls
from libref.mining import eligibility as _eligibility


def _decl(name, file="m.py", kind="function", params=None):
    return ApiDeclRecord(
        qualified_name=name,
        kind=kind,
        file=file,
        line_start=1,
        line_end=2,
        params=list(params or []),
    )


def _raw(name, file="m.py", caller=None, **kw):
    return RawCall(
        raw_callee=name,
        caller_file=file,
        caller=caller,
        line_start=1,
        line_end=1,
        **kw,
    )


def test_failure_kinds_are_distinguished():
    decls = [_decl("a.f", "a.py"), _decl("b.f", "b.py")]
    raw = [_raw("f", "c.py")]
    resolved = resolve_calls(decls, {}, raw, "r")
    assert resolved[0].confidence == "AMBIGUOUS"
    assert resolved[0].resolve_kind == "ambiguous-multiple"

    resolved = resolve_calls(decls, {}, [_raw("missing", "c.py")], "r")
    assert resolved[0].confidence == "AMBIGUOUS"
    assert resolved[0].resolve_kind == "unresolved"


def test_param_shadowed_and_parse_error_cap():
    decls = [_decl("m.f", params=["cb"])]
    resolved = resolve_calls(decls, {}, [_raw("cb", caller="m.f")], "r")
    assert resolved[0].confidence == "AMBIGUOUS"
    assert resolved[0].resolve_kind == "param-shadowed"

    same_file = [_decl("m.g")]
    raw = [_raw("g", caller="m.g", source_parse_error=True)]
    resolved = resolve_calls(same_file, {}, raw, "r")
    assert resolved[0].resolve_kind == "same-file"
    assert resolved[0].confidence == "INFERRED"


def test_vocabulary_rejects_unknown_values():
    with pytest.raises(ValidationError):
        RawCall(
            raw_callee="x",
            caller_file="m.py",
            line_start=1,
            line_end=1,
            relation_kind="chained",
        )
    with pytest.raises(ValidationError):
        CallInstanceRecord(
            callee="x",
            caller_file="m.py",
            line_start=1,
            line_end=1,
            confidence="EXTRACTED",
            resolve_kind="guess",
        )


def test_chained_role_is_stackable_with_method_shape():
    cfg = ast_config.PYTHON_CONFIG
    source = b"def f():\n    a.b().c(1)\n"
    _decls, _aliases, raw = ast_engine.extract_file("m.py", cfg, source)
    chained = [c for c in raw if c.raw_callee == "a.b().c"]
    assert chained
    assert chained[0].relation_kind == "method"
    assert "chained" in chained[0].call_roles


def test_capture_roles_cover_categories_and_segments():
    from libref.astminer import queries as ast_queries

    assert ast_queries.roles_for_capture("call.hof.callback") == ("callback",)
    assert ast_queries.roles_for_capture("call.method.chained.to") == ("chained",)
    assert ast_queries.relation_for_capture("call.hof.callback") == "direct"
    assert ast_queries.relation_for_capture("call.method.chained") == "method"


def test_target_status_matrix():
    decls = [_decl("m.f")]
    unresolved = resolve_calls(
        decls, {}, [_raw("missing", caller="m.f")], "r", source_role="implementation"
    )
    assert unresolved[0].target_status == "not_target"
    assert unresolved[0].in_target_api is True

    prefixed = resolve_calls(
        decls,
        {},
        [_raw("rte_x", caller="m.f")],
        "r",
        source_role="official_example",
        target_prefixes=("rte_",),
    )
    assert prefixed[0].target_status == "prefix_candidate"
    assert prefixed[0].in_target_api is True


def test_admission_memory_and_sql_agree_on_the_full_matrix():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE calls(id INTEGER PRIMARY KEY, confidence TEXT,"
        " resolve_kind TEXT, relation_kind TEXT, target_status TEXT)"
    )
    conn.execute(
        "CREATE TABLE call_reviews(call_instance_id INTEGER PRIMARY KEY, status TEXT)"
    )
    combos = []
    next_id = 0
    for confidence in ("EXTRACTED", "INFERRED", "AMBIGUOUS"):
        for resolve_kind in ("same-file", "stdlib", "builtin", "unresolved"):
            for relation_kind in ("direct", "macro", "method"):
                for target_status in (
                    "resolved_target",
                    "prefix_candidate",
                    "version_unconfirmed",
                    "not_target",
                ):
                    for review in (None, "pending", "approved", "conflict"):
                        next_id += 1
                        combos.append(
                            (
                                next_id,
                                confidence,
                                resolve_kind,
                                relation_kind,
                                target_status,
                                review,
                            )
                        )
    conn.executemany("INSERT INTO calls VALUES(?,?,?,?,?)", [c[:5] for c in combos])
    conn.executemany(
        "INSERT INTO call_reviews VALUES(?,?)",
        [(c[0], c[5]) for c in combos if c[5] is not None],
    )
    settings = [
        {},
        {"include_ambiguous": True},
        {"include_unconfirmed": True},
        {"include_ambiguous": True, "include_unconfirmed": True},
        {"macro_policy": "review_only"},
        {"macro_policy": "approved_only"},
        {"macro_policy": "approved_only", "include_ambiguous": True},
        {"relation_kinds": ["direct", "macro"]},
        {"relation_kinds": ["method"], "macro_policy": "review_only"},
        {"resolve_kinds": ["same-file"]},
    ]
    for setting in settings:
        expected = {
            c[0]
            for c in combos
            if _eligibility.keep(c[1], c[2], c[3], c[4], c[5], **setting)
        }
        body, params = _eligibility.admission_sql("calls", "rs", **setting)
        rows = conn.execute(
            "SELECT calls.id FROM calls LEFT JOIN call_reviews rs"
            f" ON rs.call_instance_id = calls.id WHERE {body}",
            params,
        ).fetchall()
        assert {int(r[0]) for r in rows} == expected, setting
    conn.close()


def test_param_shadowed_rows_never_enter_review_queue():
    from libref.db import apply_migrations
    from libref.services.code.repo_persist import _upsert_calls

    conn = sqlite3.connect(":memory:")
    apply_migrations(conn)
    conn.execute("INSERT INTO libraries(ecosystem, name) VALUES ('custom', 'demo')")
    library_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
    conn.execute(
        "INSERT INTO versions(library_id, version) VALUES (?, 'v1')", (library_id,)
    )
    version_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])

    def record(name, resolve_kind, offset):
        return CallInstanceRecord(
            callee=name,
            caller_file="m.py",
            caller="m.f",
            line_start=1,
            line_end=1,
            confidence="AMBIGUOUS",
            resolve_kind=resolve_kind,
            repo="r",
            start_byte=offset,
            end_byte=offset + 1,
        )

    _upsert_calls(
        conn,
        library_id,
        version_id,
        [record("cb", "param-shadowed", 10), record("missing", "unresolved", 20)],
    )
    queued = {
        str(r[0])
        for r in conn.execute(
            "SELECT ci.callee_name FROM call_reviews r"
            " JOIN call_instances ci ON ci.id = r.call_instance_id"
        ).fetchall()
    }
    conn.close()
    assert queued == {"missing"}


def test_graph_rank_puts_certainty_before_relation_type():
    from libref.store.graph import GraphEdge, _pack_edge

    def edge(relation, confidence, token):
        return GraphEdge(
            id=token,
            source="api:1",
            target="api:2",
            relation=relation,
            confidence=confidence,
            source_table="t",
            source_id=1,
        )

    certain = _pack_edge(edge("member", "EXTRACTED", "a"))
    inferred_call = _pack_edge(edge("call", "INFERRED", "b"))
    assert certain.rank > inferred_call.rank
