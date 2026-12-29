"""Documentation pattern density: tail admission, partial parses, page support."""

from __future__ import annotations

import pytest

from libref.astminer.code_blocks import fenced_blocks
from libref.astminer.models import CodeSnippet
from libref.services.code.mining_refresh import mine_patterns
from libref.services.code.usage_ingest import ingest_snippets
from libref.services.registry.libraries import LibraryService

pytestmark = pytest.mark.integration

PAIR = "client.compute_value(1)\nclient.fetch_value(2)\n"


def _seed_entities(conn, names):
    library_id, version_id = LibraryService(conn).ensure_library_version("demo", "0.1")
    for name in names:
        conn.execute(
            "INSERT INTO api_entities(library_id, version_id, qualified_name, kind)"
            " VALUES(?, ?, ?, 'function')",
            (library_id, version_id, name),
        )
    conn.commit()
    return library_id, version_id


def _snippet(sample_id, code, page):
    return CodeSnippet(
        sample_id=sample_id,
        language="python",
        code=code,
        url=page,
        origin_location=page,
    )


def test_suffix_unique_admits_receiver_unknown_calls(conn):
    _seed_entities(
        conn,
        (
            "demo.Client.compute_value",
            "demo.Client.fetch_value",
            "demo.Other.fetch_value",
            "demo.util.helper",
        ),
    )
    ingest_snippets(
        conn,
        "demo",
        "0.1",
        [
            _snippet(
                "s1.py",
                "client.compute_value(1)\nclient.fetch_value(2)\n"
                "client.unknown_thing(3)\nhelper()\n",
                "https://docs.example/a",
            )
        ],
        source_key="doc:demo",
        source_role="doc_snippet",
    )
    rows = {
        r[0]: r[1:]
        for r in conn.execute(
            "SELECT callee_name, resolve_kind, in_target_api, target_status, confidence"
            " FROM call_instances"
        )
    }
    # Unique tail: determinate admission under the canonical entity name.
    assert rows["demo.Client.compute_value"] == (
        "suffix-unique",
        1,
        "resolved_target",
        "INFERRED",
    )
    # Ambiguous tail (two entities share fetch_value): stays out.
    assert "demo.Client.fetch_value" not in rows
    assert "demo.Other.fetch_value" not in rows
    assert rows["client.unknown_thing"][1] == 0
    # Bare calls keep the pre-existing suffix path.
    assert rows["demo.util.helper"][0] == "suffix"


def test_partial_snippets_feed_usage_mining(conn):
    _seed_entities(conn, ("demo.Client.compute_value", "demo.Client.fetch_value"))
    broken = PAIR + "def broken(:\n"
    ingest_snippets(
        conn,
        "demo",
        "0.1",
        [_snippet(f"s{i}.py", broken, f"https://docs.example/p{i}") for i in range(3)],
        source_key="doc:demo",
        source_role="doc_snippet",
    )
    statuses = {
        r[0] for r in conn.execute("SELECT parse_status FROM doc_snippet_records")
    }
    assert statuses == {"partial"}
    results = mine_patterns(conn, "demo", "0.1", minsup=2)
    pair = [
        r
        for r in results
        if r["pattern"] == ["demo.Client.compute_value", "demo.Client.fetch_value"]
    ]
    assert pair, results
    # Identical copied examples count by distinct pages, not fold count.
    assert pair[0]["support"] == 3


def test_page_support_threshold_drops_single_page_pattern(conn):
    _seed_entities(
        conn,
        (
            "demo.Client.compute_value",
            "demo.Client.fetch_value",
            "demo.Client.alpha",
            "demo.Client.beta",
        ),
    )
    snippets = [
        _snippet(f"a{i}.py", PAIR, "https://docs.example/same") for i in range(3)
    ]
    snippets += [
        _snippet(
            f"b{i}.py",
            "client.alpha(1)\nclient.beta(2)\n",
            f"https://docs.example/other{i}",
        )
        for i in range(3)
    ]
    ingest_snippets(
        conn,
        "demo",
        "0.1",
        snippets,
        source_key="doc:demo",
        source_role="doc_snippet",
    )
    patterns = [r["pattern"] for r in mine_patterns(conn, "demo", "0.1", minsup=2)]
    assert ["demo.Client.compute_value", "demo.Client.fetch_value"] not in patterns
    assert ["demo.Client.alpha", "demo.Client.beta"] in patterns


def test_self_repeat_patterns_dropped_in_page_mode(conn):
    _seed_entities(
        conn,
        ("demo.util.helper", "demo.Client.compute_value", "demo.Client.fetch_value"),
    )
    snippets = [
        _snippet(
            f"s{i}.py", "helper()\nhelper()\nhelper()\n", f"https://docs.example/p{i}"
        )
        for i in range(3)
    ]
    ingest_snippets(
        conn,
        "demo",
        "0.1",
        snippets,
        source_key="doc:demo",
        source_role="doc_snippet",
    )
    results = mine_patterns(conn, "demo", "0.1", minsup=2)
    assert results == []


def test_vue_sfc_script_extraction():
    text = (
        "# Comp\n\n```vue\n"
        '<script setup lang="ts">\n'
        "import { ref } from 'vue'\n"
        "const n = ref(0)\n"
        "</script>\n"
        "<template><div>{{ n }}</div></template>\n"
        "```\n"
    )
    blocks = fenced_blocks(text, sample_prefix="doc:comp")
    assert len(blocks) == 1
    assert blocks[0].language == "typescript"
    assert "ref(0)" in blocks[0].code
    assert "<template>" not in blocks[0].code


def test_non_code_language_recorded_non_target(conn):
    _seed_entities(conn, ("demo.util.helper",))
    ingest_snippets(
        conn,
        "demo",
        "0.1",
        [
            CodeSnippet(
                sample_id="sh-0",
                language="",
                raw_language="shell",
                code="make build && make test",
            )
        ],
        source_key="doc:demo",
        source_role="doc_snippet",
    )
    status = conn.execute(
        "SELECT parse_status FROM doc_snippet_records WHERE snippet_id='sh-0'"
    ).fetchone()[0]
    assert status == "non_target"


def test_single_candidate_fallback_parses_instead_of_unlabeled(conn):
    _seed_entities(conn, ("demo.util.helper",))
    ingest_snippets(
        conn,
        "demo",
        "0.1",
        [
            CodeSnippet(
                sample_id="r0.rs",
                language="",
                raw_language="",
                code="let stored: u32 = 5;",
            )
        ],
        source_key="doc:demo",
        source_role="doc_snippet",
        snippet_candidates=["rust"],
    )
    row = conn.execute(
        "SELECT language, parse_status FROM doc_snippet_records WHERE snippet_id='r0.rs'"
    ).fetchone()
    assert row[0] == "rust"
    assert row[1] != "unlabeled"
