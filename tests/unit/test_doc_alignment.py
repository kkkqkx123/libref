"""Golden and differential checks for document-to-code alignment."""

from __future__ import annotations

import json
from pathlib import Path

from libref.mining.doc_alignment import (
    MATCH_FUZZY,
    MATCH_SYMBOL,
    _bound_deprecation,
    align_documents,
    build_api_index,
    compare_consistency,
    cover_patterns,
    link_feature_nodes,
    mechanical_audit,
    pattern_hash,
)

_FIXTURE = Path(__file__).parents[1] / "fixtures" / "doc_features" / "golden.json"


def _golden():
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def test_golden_ast_links_win_over_fuzzy_matches():
    data = _golden()
    index = build_api_index(data["entities"])
    links = align_documents(data["blocks"], index, data["snippet_calls"])
    assert [
        (row["document_id"], row["api_entity_id"], row["match_kind"])
        for row in links
        if row["document_id"] == 1
    ] == [
        (row["document_id"], row["api_entity_id"], row["match_kind"])
        for row in data["expected_links"]
    ]
    assert all(row["confidence"] >= 0.4 for row in links)


def test_ambiguous_short_name_is_dropped_without_context():
    index = build_api_index(
        [
            {"id": 1, "qualified_name": "a.Client.connect"},
            {"id": 2, "qualified_name": "b.Client.connect"},
        ]
    )
    links = align_documents(
        [{"document_id": 1, "content": "connect()", "code_hashes": [], "url": "u"}],
        index,
        [],
    )
    assert links == []


def test_ambiguous_short_name_uses_distinctive_parent_context():
    index = build_api_index(
        [
            {"id": 1, "qualified_name": "alpha.Client.connect"},
            {"id": 2, "qualified_name": "beta.Client.connect"},
        ]
    )
    links = align_documents(
        [
            {
                "document_id": 1,
                "content": "connect() from alpha.Client",
                "code_hashes": [],
                "url": "u",
                "path": "Alpha / Examples",
            }
        ],
        index,
        [],
    )
    assert [(row["api_entity_id"], row["match_kind"]) for row in links] == [
        (1, "context_symbol")
    ]


def test_name_fallback_call_is_not_promoted_to_symbol():
    index = build_api_index([{"id": 1, "qualified_name": "demo.Client.connect"}])
    links = align_documents(
        [
            {
                "document_id": 1,
                "content": "Use connect here.\n\n```python\nclient.connect()\n```",
                "code_hashes": ["other-hash"],
                "url": "u",
            }
        ],
        index,
        [
            {
                "api_entity_id": 1,
                "callee": "demo.Client.connect",
                "sample_id": "doc:1:u#1::demo.Client.connect",
                "url": "u",
                "code_hash": "",
                "bind_kind": "name",
            }
        ],
    )
    assert [(row["api_entity_id"], row["match_kind"]) for row in links] == [
        (1, "context_symbol")
    ]


def test_feature_node_links_follow_golden_parent_chains():
    data = _golden()
    names = {row["id"]: row["qualified_name"] for row in data["entities"]}
    links = [
        {"document_id": row["document_id"], "api_entity_id": row["api_entity_id"]}
        for row in data["expected_links"]
    ]
    rows = link_feature_nodes(links, names, data["feature_nodes"])
    actual = {
        (row["document_id"], row["api_entity_id"], row["node_path"]) for row in rows
    }
    expected = {
        (row["document_id"], row["api_entity_id"], row["node_path"])
        for row in data["expected_feature_nodes"]
    }
    assert actual == expected


def test_feature_node_links_skip_names_absent_from_tree():
    rows = link_feature_nodes(
        [{"document_id": 1, "api_entity_id": 8}],
        {8: "demo.Client.missing"},
        [{"path": "demo", "parent": ""}],
    )
    assert rows == []


def test_sequence_coverage_and_drift():
    data = _golden()
    patterns = [
        {**row, "pattern_hash": pattern_hash(row["pattern"])}
        for row in data["patterns"]
    ]
    coverage = cover_patterns(data["blocks"], patterns, min_support=2)
    assert any(row["covered_kind"] == "example_code" for row in coverage)
    links = [
        {"document_id": row["document_id"], "api_entity_id": row["api_entity_id"]}
        for row in data["expected_links"]
    ]
    links.append({"document_id": 2, "api_entity_id": 2})
    names = {row["id"]: row["qualified_name"] for row in data["entities"]}
    verdicts = compare_consistency(
        data["blocks"], links, coverage, entity_names=names, min_support=2
    )
    by_doc = {row["document_id"]: row for row in verdicts}
    assert by_doc[1]["verdict"] == "match"
    assert by_doc[2]["verdict"] == "drift"
    assert by_doc[2]["facet"] == "deprecated_usage"


def test_deprecation_without_bound_entity_is_unknown():
    links = [{"document_id": 1, "api_entity_id": 1}]
    names = {1: "demo.Client.close"}
    blocks = [
        {
            "document_id": 1,
            "content": "Deprecated TLS versions are avoided in this guide.",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, links, [], entity_names=names, min_support=2)
    assert verdicts[0]["verdict"] == "unknown"
    assert verdicts[0]["evidence"]["deprecation_bound"] is False


def test_negated_deprecation_is_not_drift():
    links = [{"document_id": 1, "api_entity_id": 1}]
    names = {1: "demo.Client.close"}
    blocks = [
        {
            "document_id": 1,
            "content": "Client.close will not be deprecated in this release.",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, links, [], entity_names=names, min_support=2)
    assert verdicts[0]["verdict"] == "unknown"


def test_external_standard_context_is_not_drift():
    links = [{"document_id": 1, "api_entity_id": 1}]
    names = {1: "hooks.ListenData.TLS"}
    blocks = [
        {
            "document_id": 1,
            "content": "Deprecated TLS versions cannot be negotiated.",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, links, [], entity_names=names, min_support=2)
    assert verdicts[0]["verdict"] == "unknown"


def test_code_object_deprecation_binds_without_entity_link():
    blocks = [
        {
            "document_id": 1,
            "content": "The WithTlsConfig method has been removed in favor of TLSConfig.",
            "path": "Migration guide / Proxy",
            "title": "Proxy",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, [], [], entity_names={}, min_support=2)
    assert verdicts[0]["verdict"] == "drift"
    assert "withtlsconfig" in verdicts[0]["evidence"]["local_objects"]


def test_heading_code_object_binds_short_deprecation_sentence():
    blocks = [
        {
            "document_id": 1,
            "content": "Deprecated. Use z.treeifyError() instead.",
            "path": "Formatting errors / `z.formatError()`",
            "title": "`z.formatError()`",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, [], [], entity_names={}, min_support=2)
    assert verdicts[0]["verdict"] == "drift"


def test_heading_noun_binds_deprecation_warning():
    blocks = [
        {
            "document_id": 1,
            "content": (
                "A deprecation warning is emitted when a configuration is used"
                " in an unintended role."
            ),
            "path": "Creating Dependency Configurations / Deprecated configurations",
            "title": "Deprecated configurations",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, [], [], entity_names={}, min_support=2)
    assert verdicts[0]["verdict"] == "drift"


def test_callout_scope_binds_localized_deprecation():
    blocks = [
        {
            "document_id": 1,
            "content": ":::danger Core 不再支持\n以下内容仅适用于旧版本。\n:::",
            "path": "响应性语法糖 / 显式启用",
            "title": "显式启用",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, [], [], entity_names={}, min_support=2)
    assert verdicts[0]["verdict"] == "drift"


def test_parameter_assignment_binds_deprecation_warning():
    blocks = [
        {
            "document_id": 1,
            "content": (
                "Using the data=<text/byte content> will raise a deprecation warning."
            ),
            "path": "Compatibility Guide / Request Content",
            "title": "Request Content",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, [], [], entity_names={}, min_support=2)
    assert verdicts[0]["verdict"] == "drift"


def test_table_row_object_binds_short_deprecation():
    blocks = [
        {
            "document_id": 1,
            "content": (
                "| Rules | map[string]string | **Deprecated.** Use `RuleList`. | nil |"
            ),
            "path": "Config",
            "title": "Config",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, [], [], entity_names={}, min_support=2)
    assert verdicts[0]["verdict"] == "drift"


def test_weighted_context_breaks_generic_short_name_tie():
    entities = [
        {"id": 1, "qualified_name": "alpha.special.connect"},
        {"id": 2, "qualified_name": "beta.common.connect"},
        {"id": 3, "qualified_name": "gamma.common.connect"},
    ]
    block = {
        "document_id": 1,
        "content": "connect() with alpha common",
        "path": "Alpha / Common",
        "code_hashes": [],
        "url": "u",
    }
    plain = build_api_index(entities)
    assert align_documents([block], plain, []) == []
    weighted = build_api_index(entities, weighted=True)
    links = align_documents([block], weighted, [], weighted_context=True)
    assert [(row["api_entity_id"], row["match_kind"]) for row in links] == [
        (1, "context_symbol")
    ]


def test_deprecation_window_and_negation():
    entities = {1: "demo.Client.connect"}
    negated = "demo.Client.connect is not deprecated."
    assert not _bound_deprecation(negated, {1}, entities, window=50)
    far = "the option is deprecated.\n" + ("x" * 300) + " demo.Client.connect"
    assert not _bound_deprecation(far, {1}, entities, window=20)
    assert _bound_deprecation(far, {1}, entities, window=400)


def test_fuzzy_edges_are_diagnostic_only():
    blocks = [
        {
            "document_id": 1,
            "content": "unrelated",
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(
        blocks,
        [{"document_id": 1, "api_entity_id": 1, "match_kind": MATCH_FUZZY}],
        [],
        entity_names={1: "demo.f"},
    )
    assert verdicts[0]["verdict"] == "unknown"
    assert verdicts[0]["evidence"]["entities"] == []


def test_internal_path_call_edge_is_not_a_judgement_reference():
    index = build_api_index([{"id": 1, "qualified_name": "internal.Client.connect"}])
    block = {
        "document_id": 1,
        "content": "internal.Client.connect is here",
        "code_hashes": [],
        "url": "u",
    }
    links = align_documents(
        [block],
        index,
        [
            {
                "api_entity_id": 1,
                "callee": "internal.Client.connect",
                "url": "u",
                "code_hash": "",
                "bind_kind": "ordinal",
            }
        ],
        public_names={"public.connect"},
    )
    assert [
        (row["match_kind"], row["evidence"]["judgement_reference"]) for row in links
    ] == [(MATCH_SYMBOL, False)]
    verdicts = compare_consistency(
        [block],
        [
            {
                "document_id": 1,
                "api_entity_id": 1,
                "match_kind": MATCH_SYMBOL,
            }
        ],
        [],
        entity_names={1: "internal.Client.connect"},
        public_names={"public.connect"},
    )
    assert verdicts[0]["evidence"]["entities"] == []


def test_mechanical_audit_lists_all_failure_classes():
    questions = [
        {
            "id": "Q1",
            "type": "qualified",
            "expected_entities": ["a.f"],
            "expected_facets": {"block_type": "example"},
        },
        {"id": "Q2", "type": "no_answer"},
    ]
    entries = [
        {
            "id": "Q1",
            "anchor_problems": ["url:u"],
            "facet_match": False,
            "entity_match": False,
            "entity_match_strong": False,
        },
        {"id": "Q2", "anchor_problems": [], "entities_found": ["a.f"]},
    ]
    problems = mechanical_audit(entries, questions)
    assert any("anchor" in item for item in problems)
    assert any("facet" in item for item in problems)
    assert any("entity" in item for item in problems)
    assert any("no-answer" in item for item in problems)


def test_mechanical_audit_prefers_target_block_edges():
    questions = [{"id": "Q1", "type": "no_answer"}]
    page_only = [
        {
            "id": "Q1",
            "anchor_problems": [],
            "entities_found": ["a.f"],
            "entities_found_target": [],
        }
    ]
    assert mechanical_audit(page_only, questions) == []
    target_hit = [
        {
            "id": "Q1",
            "anchor_problems": [],
            "entities_found": ["a.f"],
            "entities_found_target": ["a.f"],
        }
    ]
    problems = mechanical_audit(target_hit, questions)
    assert any("no-answer" in item for item in problems)
    fallback = [{"id": "Q1", "anchor_problems": [], "entities_found": ["a.f"]}]
    assert any("no-answer" in item for item in mechanical_audit(fallback, questions))


def test_mechanical_audit_skips_semantic_alignment():
    questions = [
        {
            "id": "S1",
            "type": "semantic",
            "expected_entities": ["a.f"],
            "expected_facets": {"block_type": "example"},
        }
    ]
    entries = [
        {
            "id": "S1",
            "anchor_problems": [],
            "facet_match": False,
            "entity_match": False,
            "entity_match_strong": False,
        }
    ]
    assert mechanical_audit(entries, questions) == []


def test_generic_deprecation_heading_is_unknown():
    blocks = [
        {
            "document_id": 1,
            "content": "Deprecated. Use the next major release.",
            "path": "版本发布 / 废弃的特性",
            "title": "废弃的特性",
            "deprecated": True,
            "code_hashes": [],
        }
    ]
    verdicts = compare_consistency(blocks, [], [], entity_names={}, min_support=2)
    assert verdicts[0]["verdict"] == "unknown"
