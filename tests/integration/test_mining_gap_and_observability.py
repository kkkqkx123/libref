"""Integration checks for interval-constrained mining and read-only coverage fields."""

from __future__ import annotations

import pytest

from libref.astminer.models import CodeSnippet
from libref.services.code.mining_read import MiningReadService
from libref.services.code.mining_refresh import mine_patterns
from libref.services.code.probe import probe_repo
from libref.services.code.usage_ingest import ingest_snippets

pytestmark = pytest.mark.integration


def _far_snippets() -> list[CodeSnippet]:
    return [
        CodeSnippet(
            sample_id="far-1",
            language="python",
            code=("# variant 1\ndemo.alpha()\n" + ("\n" * 80) + "demo.beta()\n"),
        ),
        CodeSnippet(
            sample_id="far-2",
            language="python",
            code=("# variant 2\ndemo.alpha(1)\n" + ("\n" * 80) + "demo.beta(2, 3)\n"),
        ),
    ]


def test_max_gap_drops_distant_pair(conn, tmp_path) -> None:
    ingested = ingest_snippets(
        conn,
        "demo",
        "0.1",
        _far_snippets(),
        source_key="examples:far",
        source_role="official_example",
        target_filter={"prefixes": ["demo."]},
    )
    assert ingested["calls"] >= 4
    near = mine_patterns(
        conn, "demo", "0.1", minsup=2, max_gap=5, include_ambiguous=True
    )
    assert ["demo.alpha", "demo.beta"] not in [row["pattern"] for row in near]
    wide = mine_patterns(
        conn,
        "demo",
        "0.1",
        minsup=2,
        max_gap=200,
        include_ambiguous=True,
    )
    assert ["demo.alpha", "demo.beta"] in [row["pattern"] for row in wide]
    assert all("shape_audit" in row for row in wide)


def test_health_fields_are_empty_without_corpus(conn, tmp_path) -> None:
    svc = MiningReadService(conn)
    health = svc.mining_health("demo", "0.1", probe_candidates=["repo://x"])
    assert health["reusability"] == 0.0
    assert health["sampling"]["patterns"]["population"] == 0
    diagnostics = svc.mining_diagnostics("demo", "0.1", probe_candidates=["repo://x"])
    assert diagnostics["parse_rates"] == {}
    assert diagnostics["macro_coverage"]["by_language"] == {}
    assert diagnostics["macro_coverage"]["branch_interval"] == {
        "lower": None,
        "upper": None,
    }
    assert diagnostics["probe_consistency"]["extra"] == ["repo://x"]
    assert diagnostics["probe_consistency"]["missing"] == []


def test_probe_exposes_candidate_overview(conn, tmp_path) -> None:
    (tmp_path / "generated").mkdir()
    (tmp_path / "generated" / "generated.js").write_text(
        "// generated\n", encoding="utf-8"
    )
    source = tmp_path / "client.py"
    source.write_text("demo.alpha()\n", encoding="utf-8")
    probe = probe_repo(str(tmp_path), target_symbols=["demo.alpha"])
    assert probe.candidate_dirs
    assert any(item.language == "python" for item in probe.candidate_languages)
    assert probe.target_call_hits["demo.alpha"] >= 1
    assert any("generated.js" in item for item in probe.generated_file_markers)
