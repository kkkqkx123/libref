"""config tests: defaults + environment variable overrides + file loading precedence."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from libref.config import (
    ConfigError,
    LibrefSettings,
    load_settings,
    redacted_dict,
    resolve_config_file,
    settings_fingerprint,
)


def test_defaults(tmp_path, monkeypatch) -> None:
    # verify pure defaults under home-directory isolation: all three paths absolute and independent
    _isolated_env(monkeypatch, tmp_path)
    s = LibrefSettings()
    assert s.db_path == tmp_path / ".local/share/libref/libref.db"
    assert s.repos_dir == tmp_path / ".local/share/libref/repos"
    assert s.snapshot_dir == tmp_path / ".local/share/libref/snapshots"
    assert s.fetch_concurrency == 4
    assert s.embedding_model == "BAAI/bge-m3"
    assert s.embedding_dim == 1024
    assert s.embedding_api_base == "https://api.siliconflow.cn/v1"
    assert s.embedding_api_key is None
    assert s.registry_bases == {}
    from libref.config_defaults import DEFAULT_REGISTRY_BASES

    assert DEFAULT_REGISTRY_BASES["pypi"] == "https://pypi.org/pypi"
    assert DEFAULT_REGISTRY_BASES["npm"] == "https://registry.npmjs.org"
    assert DEFAULT_REGISTRY_BASES["maven"] == "https://repo1.maven.org/maven2"
    assert s.registry_mirror == "default"
    assert s.http_proxy is None
    assert s.no_proxy is None
    assert s.registry_overrides_file is None
    assert s.vector_backend == "simvec"
    assert s.simvec_dir is None
    assert s.simvec_lib is None
    assert s.discovery_enabled is True
    assert s.discovery_topn == 10
    assert s.discovery_cache_ttl_days == 1.0
    assert s.discovery_offline is False
    assert s.discovery_github_token is None


def test_dotenv_file(tmp_path, monkeypatch) -> None:
    # .env works via env_file (LIBREF_ prefix), and keys not persisted to the DB are injected through that channel
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text(
        "LIBREF_EMBEDDING_MODEL=some/local-model\nLIBREF_EMBEDDING_API_KEY=sk-test\n",
        encoding="utf-8",
    )
    s = LibrefSettings()
    assert s.embedding_model == "some/local-model"
    assert s.embedding_api_key == "sk-test"


def test_env_override(tmp_path, monkeypatch) -> None:
    _isolated_env(monkeypatch, tmp_path)
    monkeypatch.setenv("LIBREF_DB_PATH", "/tmp/other.db")
    monkeypatch.setenv("LIBREF_FETCH_CONCURRENCY", "8")
    s = LibrefSettings()
    assert s.db_path == Path("/tmp/other.db")
    assert s.fetch_concurrency == 8
    assert s.repos_dir == tmp_path / ".local/share/libref/repos"
    assert s.snapshot_dir == tmp_path / ".local/share/libref/snapshots"


def _isolated_env(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in [n for n in os.environ if n.startswith("LIBREF_")]:
        monkeypatch.delenv(name, raising=False)


def test_file_sections_and_top_level(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "libref.toml"
    conf.write_text(
        "fetch_concurrency = 7\n"
        "[crawler]\nrequest_timeout = 9.5\n"
        "[web]\nweb_port = 9001\n",
        encoding="utf-8",
    )
    s = load_settings(conf)
    assert s.fetch_concurrency == 7
    assert s.request_timeout == 9.5
    assert s.web_port == 9001
    assert s.fetch_max_retries == 3


def test_priority_overrides_beat_env_beats_file(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "libref.toml"
    conf.write_text("[crawler]\nfetch_concurrency = 2\n", encoding="utf-8")
    assert load_settings(conf).fetch_concurrency == 2
    monkeypatch.setenv("LIBREF_FETCH_CONCURRENCY", "8")
    assert load_settings(conf).fetch_concurrency == 8
    assert load_settings(conf, {"fetch_concurrency": 1}).fetch_concurrency == 1


def test_dotenv_beats_file(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    (tmp_path / ".env").write_text("LIBREF_FETCH_CONCURRENCY=6\n", encoding="utf-8")
    (tmp_path / "libref.toml").write_text(
        "[crawler]\nfetch_concurrency = 2\n", encoding="utf-8"
    )
    assert load_settings().fetch_concurrency == 6


def test_search_order_explicit_beats_cwd(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    (tmp_path / "libref.toml").write_text(
        "[crawler]\nfetch_concurrency = 2\n", encoding="utf-8"
    )
    other = tmp_path / "other.toml"
    other.write_text("[crawler]\nfetch_concurrency = 5\n", encoding="utf-8")
    assert load_settings().fetch_concurrency == 2
    assert load_settings(other).fetch_concurrency == 5
    assert resolve_config_file(other) == other


def test_missing_explicit_file(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    with pytest.raises(ConfigError, match="not found"):
        load_settings(tmp_path / "absent.toml")


def test_invalid_value_reports_source(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "libref.toml"
    conf.write_text("[web]\nweb_port = 99999\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="libref.toml"):
        load_settings(conf)


def test_secret_in_file_rejected(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "libref.toml"
    conf.write_text('[embeddings]\nembedding_api_key = "sk-test"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="embedding_api_key"):
        load_settings(conf)


def test_unknown_section_and_key_rejected(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    bad_section = tmp_path / "a.toml"
    bad_section.write_text("[nope]\nx = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="nope"):
        load_settings(bad_section)
    bad_key = tmp_path / "b.toml"
    bad_key.write_text("[crawler]\nnope = 1\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="nope"):
        load_settings(bad_key)


def test_legacy_mcp_auth_section_rejected(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    filled = tmp_path / "a.toml"
    filled.write_text("[mcp.auth]\nmcp_require_auth = true\n", encoding="utf-8")
    with pytest.raises(ConfigError, match=r"mcp\.auth"):
        load_settings(filled)
    web_conf = tmp_path / "b.toml"
    web_conf.write_text("[web]\nweb_port = 8100\n", encoding="utf-8")
    assert load_settings(web_conf).web_port == 8100
    empty = tmp_path / "c.toml"
    empty.write_text("[web]\n", encoding="utf-8")
    assert load_settings(empty).fetch_concurrency == 4


def test_discovery_section_and_secret_rejected(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "a.toml"
    conf.write_text("[discovery]\ndiscovery_topn = 5\n", encoding="utf-8")
    assert load_settings(conf).discovery_topn == 5
    bad = tmp_path / "b.toml"
    bad.write_text('[discovery]\ndiscovery_github_token = "tok"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="discovery_github_token"):
        load_settings(bad)


def test_legacy_mcp_token_key_rejected(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "a.toml"
    conf.write_text('[mcp.auth]\nmcp_token = "sk-test"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match=r"mcp\.auth"):
        load_settings(conf)


def test_redaction_and_fingerprint(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    monkeypatch.setenv("LIBREF_EMBEDDING_API_KEY", "sk-test")
    s = load_settings()
    dumped = redacted_dict(s)
    assert dumped["embedding_api_key"] == "***"
    assert dumped["chat_api_key"] is None
    assert settings_fingerprint(s) == settings_fingerprint(load_settings())
    other = load_settings(None, {"fetch_concurrency": 9})
    assert settings_fingerprint(other) != settings_fingerprint(s)


def test_relative_paths_resolve_to_file_dir(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    sub = tmp_path / "env"
    sub.mkdir()
    conf = sub / "conf.toml"
    conf.write_text('[server]\ndb_path = "data/x.db"\n', encoding="utf-8")
    s = load_settings(conf)
    assert s.db_path == sub / "data" / "x.db"
    abs_conf = tmp_path / "abs.toml"
    abs_conf.write_text('[server]\ndb_path = "/tmp/x.db"\n', encoding="utf-8")
    assert load_settings(abs_conf).db_path == Path("/tmp/x.db")


def test_paths_absolute_and_independent(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    monkeypatch.setenv("LIBREF_DB_PATH", "relative/other.db")
    s = LibrefSettings()
    assert s.db_path == tmp_path / "relative/other.db"
    assert s.repos_dir.is_absolute()
    assert s.snapshot_dir.is_absolute()
    assert s.repos_dir != s.db_path.parent / "repos"
    assert s.snapshot_dir != s.db_path.parent / "snapshots"


def test_snapshot_is_frozen(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    s = load_settings()
    with pytest.raises(ValidationError):
        s.fetch_concurrency = 9


def test_vector_defaults(monkeypatch, tmp_path) -> None:
    # The local engine defaults to the HNSW tier; every knob has a documented default.
    _isolated_env(monkeypatch, tmp_path)
    s = LibrefSettings()
    assert s.vector_distance == "cosine"
    assert s.vector_write_batch == 512
    assert s.simvec_index == "hnsw"
    assert s.simvec_hnsw_m == 16
    assert s.simvec_hnsw_ef_construct == 100
    assert s.simvec_full_scan_threshold == 10000
    assert s.simvec_hnsw_ef_search == 40
    assert s.simvec_max_indexing_threads is None
    assert s.deployment_id == ""
    assert s.qdrant_api_key is None
    assert s.qdrant_https is None
    assert s.qdrant_search_hnsw_ef is None
    assert s.qdrant_search_exact is False


def test_vector_validators(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    # ef_construct must cover one node's full neighborhood: max(2*m, 4).
    with pytest.raises(ValidationError, match="simvec_hnsw_ef_construct"):
        LibrefSettings(simvec_hnsw_m=32, simvec_hnsw_ef_construct=40)
    assert (
        LibrefSettings(simvec_hnsw_m=32, simvec_hnsw_ef_construct=64).simvec_hnsw_m
        == 32
    )
    # The flat tier builds no graph, so the graph parameters are not constrained.
    flat = LibrefSettings(
        simvec_index="flat", simvec_hnsw_m=32, simvec_hnsw_ef_construct=40
    )
    assert flat.simvec_index == "flat"
    with pytest.raises(ValidationError, match="qdrant_url"):
        LibrefSettings(vector_backend="qdrant", qdrant_url="  ")


def test_vector_section_keys_and_secret(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "a.toml"
    conf.write_text(
        '[server]\ndeployment_id = "prod-a"\n'
        '[storage]\nvector_distance = "dot"\nsimvec_index = "flat"\n'
        "vector_write_batch = 64\n",
        encoding="utf-8",
    )
    s = load_settings(conf)
    assert s.deployment_id == "prod-a"
    assert s.vector_distance == "dot"
    assert s.simvec_index == "flat"
    assert s.vector_write_batch == 64
    bad = tmp_path / "b.toml"
    bad.write_text('[storage]\nqdrant_api_key = "k"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="qdrant_api_key"):
        load_settings(bad)


def test_vector_secrets_and_url_masking(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    monkeypatch.setenv("LIBREF_QDRANT_API_KEY", "qdrant-secret")
    s = LibrefSettings(qdrant_url="http://operator:s3cret@vec.internal:6333")
    dumped = redacted_dict(s)
    assert dumped["qdrant_api_key"] == "***"
    # Credentials embedded in the service URL never reach logs or the fingerprint.
    assert "s3cret" not in dumped["qdrant_url"]
    assert dumped["qdrant_url"].startswith("http://operator:***@vec.internal:6333")
    # Two deployments differing only in the URL password share a fingerprint.
    other = LibrefSettings(qdrant_url="http://operator:another@vec.internal:6333")
    assert settings_fingerprint(other) == settings_fingerprint(s)


def test_qdrant_structure_defaults(monkeypatch, tmp_path) -> None:
    # None means "keep the service default", so an unconfigured deployment sends nothing.
    _isolated_env(monkeypatch, tmp_path)
    s = LibrefSettings()
    assert s.qdrant_on_disk_vectors is None
    assert s.qdrant_on_disk_payload is None
    assert s.qdrant_shard_number is None
    assert s.qdrant_replication_factor is None
    assert s.qdrant_write_consistency_factor is None
    assert s.qdrant_hnsw_m is None
    assert s.qdrant_hnsw_ef_construct is None
    assert s.qdrant_full_scan_threshold is None
    assert s.qdrant_memmap_threshold_kb is None
    assert s.qdrant_indexing_threshold_kb is None
    assert s.qdrant_grpc is False
    assert s.qdrant_grpc_port == 6334
    assert s.qdrant_prefix is None
    assert s.qdrant_pool_size is None
    assert s.vector_max_points is None


def test_qdrant_tuning_validators(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    # A lone value is never constrained by a default the operator did not choose.
    assert LibrefSettings(qdrant_hnsw_m=32).qdrant_hnsw_m == 32
    with pytest.raises(ValidationError, match="qdrant_hnsw_ef_construct"):
        LibrefSettings(qdrant_hnsw_m=32, qdrant_hnsw_ef_construct=40)
    ok = LibrefSettings(qdrant_hnsw_m=32, qdrant_hnsw_ef_construct=64)
    assert ok.qdrant_hnsw_ef_construct == 64
    # Quorum cannot exceed the replica count.
    with pytest.raises(ValidationError, match="write_consistency_factor"):
        LibrefSettings(qdrant_replication_factor=2, qdrant_write_consistency_factor=3)


def test_qdrant_structure_section_keys(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "q.toml"
    conf.write_text(
        "[storage]\n"
        "qdrant_on_disk_payload = false\n"
        "qdrant_shard_number = 4\n"
        "qdrant_replication_factor = 2\n"
        "qdrant_hnsw_m = 32\n"
        "qdrant_hnsw_ef_construct = 128\n"
        "qdrant_grpc = true\n"
        "qdrant_grpc_port = 7334\n"
        "vector_max_points = 1000000\n",
        encoding="utf-8",
    )
    s = load_settings(conf)
    assert s.qdrant_on_disk_payload is False
    assert s.qdrant_shard_number == 4
    assert s.qdrant_replication_factor == 2
    assert (s.qdrant_hnsw_m, s.qdrant_hnsw_ef_construct) == (32, 128)
    assert s.qdrant_grpc is True
    assert s.qdrant_grpc_port == 7334
    assert s.vector_max_points == 1_000_000


def test_section_fields_cover_every_field() -> None:
    from libref.config_defaults import SECTION_FIELDS

    union = set().union(*SECTION_FIELDS.values())
    assert union == set(LibrefSettings.model_fields)


def test_config_doc_lists_every_field() -> None:
    import re

    doc = Path(__file__).resolve().parents[2] / "docs" / "app" / "config.md"
    fields = set(
        re.findall(
            r"^\|\s*([a-z0-9_]+)\s*\|", doc.read_text(encoding="utf-8"), re.MULTILINE
        )
    )
    assert fields == set(LibrefSettings.model_fields)


def test_setting_or_default_resolves_factory_defaults() -> None:
    from libref.config import setting_or_default

    assert setting_or_default(None, "snippet_languages") == []
    bases = setting_or_default(None, "registry_bases")
    assert bases == {}
    bases["pypi"] = "mutated"
    assert setting_or_default(None, "registry_bases") == {}
    facets = setting_or_default(None, "doc_feature_enabled_facets")
    assert "term_candidates" in facets


def test_new_operational_defaults(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    s = LibrefSettings()
    assert s.drain_timeout == 30.0
    assert s.sqlite_busy_timeout_ms == 5000
    assert s.sqlite_cache_kib == 64000
    assert s.embedding_timeout == 30.0
    assert s.rerank_timeout == 30.0
    assert s.llm_max_retries == 3
    assert s.llm_retry_base_delay_seconds == 0.5
    assert s.llm_circuit_failure_threshold == 5
    assert s.llm_circuit_cooldown_seconds == 30.0
    assert s.llm_rate_per_sec is None
    assert s.llm_burst == 8
    assert s.fetch_backoff_base_seconds == 0.5
    assert s.fetch_backoff_cap_seconds == 8.0
    assert s.fetch_delay_cap_seconds == 30.0
    assert s.sitemap_max_depth == 3
    assert s.seed_cache_cap == 256
    assert s.source_max_file_bytes == 1_000_000
    assert s.log_max_bytes == 5242880
    assert s.log_backup_count == 1


def test_retrieval_debug_section_and_secret_rejection(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "r.toml"
    conf.write_text("[retrieval]\nretrieval_debug = true\n", encoding="utf-8")
    assert load_settings(conf).retrieval_debug is True
    bad = tmp_path / "bad.toml"
    bad.write_text('[discovery]\ndiscovery_github_token = "tok"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="discovery_github_token.*environment"):
        load_settings(bad)


def test_settings_sources_labels(monkeypatch, tmp_path) -> None:
    from libref.config import settings_sources

    _isolated_env(monkeypatch, tmp_path)
    monkeypatch.setenv("LIBREF_FETCH_CONCURRENCY", "7")
    conf = tmp_path / "s.toml"
    conf.write_text("[crawler]\nrequest_timeout = 9\n", encoding="utf-8")
    sources = settings_sources(conf, {"log_level": "DEBUG"})
    assert sources["log_level"] == "override"
    assert sources["fetch_concurrency"] == "environment"
    assert sources["request_timeout"] == "config file"
    assert sources["web_port"] == "default"


def test_new_operational_knob_defaults(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    s = LibrefSettings()
    assert s.job_poll_interval_seconds == 0.5
    assert s.job_wait_timeout_seconds == 300.0
    assert s.job_wait_poll_seconds == 0.1
    assert s.http_retry_base_seconds == 0.05
    assert s.http_retry_cap_seconds == 0.4
    assert s.render_recycle_pages == 50
    assert s.web_workers == 1
    assert s.web_access_log is True
    assert s.web_timeout_keepalive_seconds == 5
    assert s.registry_search_bases == {}
    assert s.github_api_base == "https://api.github.com"
    assert s.web_search_url == "https://html.duckduckgo.com/html/"


def test_every_field_is_consumed_outside_config_definitions() -> None:
    import re

    root = Path(__file__).resolve().parents[2] / "src" / "libref"
    excluded = {"config.py", "config_defaults.py", "config_loader.py"}
    corpus = "\n".join(
        path.read_text(encoding="utf-8")
        for path in root.rglob("*.py")
        if path.name not in excluded
    )
    missing = [
        name
        for name in LibrefSettings.model_fields
        if not re.search(rf"\b{re.escape(name)}\b", corpus)
    ]
    assert missing == []


def test_example_templates_only_name_declared_fields() -> None:
    import re
    import tomllib

    from libref.config_defaults import SECRET_FIELDS

    fields = set(LibrefSettings.model_fields)
    root = Path(__file__).resolve().parents[2]
    document = tomllib.loads((root / "libref.example.toml").read_text(encoding="utf-8"))
    named: set[str] = set()
    for key, value in document.items():
        if isinstance(value, dict):
            named.update(value)
        else:
            named.add(key)
    assert named <= fields
    assert not (named & SECRET_FIELDS)
    env_text = (root / ".env.example").read_text(encoding="utf-8")
    env_names = {name.lower() for name in re.findall(r"LIBREF_([A-Z0-9_]+)", env_text)}
    client_and_test_channels = {
        "base_url",
        "client_api_key",
        "client_timeout",
        "run_e2e",
    }
    assert env_names - client_and_test_channels <= fields


def test_llm_leaf_defaults_follow_declared_settings() -> None:
    from libref.llm.chat import ChatClient
    from libref.llm.embeddings import EMBED_BATCH, EmbeddingClient
    from libref.llm.rerank import RERANK_TRUNCATE, RerankClient
    from libref.llm.resilience import CircuitBreaker
    from libref.llm.retry import RetryPolicy

    declared = LibrefSettings.model_fields
    assert EMBED_BATCH == declared["embed_batch"].default
    assert RERANK_TRUNCATE == declared["rerank_truncate"].default
    embed = EmbeddingClient(base="https://b", api_key="k", model="m", dim=2)
    assert embed._timeout == declared["embedding_timeout"].default
    assert embed._batch == declared["embed_batch"].default
    rerank = RerankClient(base="https://b", api_key="k", model="r")
    assert rerank._timeout == declared["rerank_timeout"].default
    assert rerank._truncate == declared["rerank_truncate"].default
    chat = ChatClient(base="https://b", api_key="k", model="m")
    assert chat._timeout == declared["chat_timeout"].default
    policy = RetryPolicy()
    assert policy.max_retries == declared["llm_max_retries"].default
    assert policy.base_delay == declared["llm_retry_base_delay_seconds"].default
    breaker = CircuitBreaker()
    assert breaker._threshold == declared["llm_circuit_failure_threshold"].default
    assert breaker._cooldown == declared["llm_circuit_cooldown_seconds"].default


def test_pure_leaf_structural_defaults_match_settings() -> None:
    import inspect

    import httpx

    from libref.astminer.repos import iter_source_files
    from libref.chunking.budget import ChunkBudget
    from libref.crawler.fetcher import HttpFetcher
    from libref.crawler.http import RETRY_BASE_SECONDS, RETRY_CAP_SECONDS
    from libref.crawler.url_seeder import UrlSeeder
    from libref.mining.cluster import cluster_apis
    from libref.mining.doc_alignment import DEFAULT_THRESHOLDS
    from libref.services.infra import jobs as jobs_module
    from libref.store.snapshots import SnapshotStore
    from libref.store.vec_store.profile import VectorProfile

    declared = LibrefSettings.model_fields

    def default_of(field: str):
        info = declared[field]
        return info.default_factory() if info.default_factory else info.default

    assert RETRY_BASE_SECONDS == default_of("http_retry_base_seconds")
    assert RETRY_CAP_SECONDS == default_of("http_retry_cap_seconds")
    fetcher = HttpFetcher(httpx.AsyncClient())
    assert fetcher._max_retries == default_of("fetch_max_retries")
    assert fetcher._default_delay == default_of("crawl_delay_default")
    assert fetcher._backoff_base == default_of("fetch_backoff_base_seconds")
    assert fetcher._backoff_cap == default_of("fetch_backoff_cap_seconds")
    assert fetcher._delay_cap == default_of("fetch_delay_cap_seconds")
    seeder = UrlSeeder(httpx.AsyncClient(), None)
    assert seeder._max_sitemap_depth == default_of("sitemap_max_depth")
    assert seeder._seed_cache_cap == default_of("seed_cache_cap")
    assert inspect.signature(iter_source_files).parameters[
        "max_file_bytes"
    ].default == default_of("source_max_file_bytes")
    assert ChunkBudget(1, 1, 0).reserve_ratio == default_of("chunk_reserve_ratio")
    profile = VectorProfile()
    assert profile.hnsw_m == default_of("simvec_hnsw_m")
    assert profile.hnsw_ef_construct == default_of("simvec_hnsw_ef_construct")
    assert profile.full_scan_threshold == default_of("simvec_full_scan_threshold")
    assert profile.ef_search == default_of("simvec_hnsw_ef_search")
    cluster_defaults = inspect.signature(cluster_apis).parameters
    assert cluster_defaults["threshold"].default == default_of("cluster_threshold")
    assert cluster_defaults["min_size"].default == default_of("cluster_min_size")
    assert cluster_defaults["rescue_min_strength"].default == default_of(
        "cluster_rescue_min_strength"
    )
    assert DEFAULT_THRESHOLDS == {
        "call": default_of("doc_align_call_min_confidence"),
        "signature": default_of("doc_align_signature_min_confidence"),
        "context": default_of("doc_align_context_min_confidence"),
        "fuzzy": default_of("doc_align_fuzzy_min_confidence"),
    }
    assert jobs_module._POLL_INTERVAL == default_of("job_poll_interval_seconds")
    assert jobs_module._WAIT_TIMEOUT == default_of("job_wait_timeout_seconds")
    assert jobs_module._WAIT_POLL == default_of("job_wait_poll_seconds")
    assert jobs_module._STALE_AFTER == default_of("heartbeat_timeout")
    assert inspect.signature(SnapshotStore.__init__).parameters[
        "quota_mb"
    ].default == default_of("snapshot_quota_mb")


def test_override_stale_warning_uses_configured_ttl(caplog) -> None:
    import logging

    from libref.crawler.registry.overrides import warn_if_override_stale

    stale = {"verified_at": "2020-01-01", "repo_url": "https://example.test/r"}
    with caplog.at_level(logging.WARNING):
        assert warn_if_override_stale(stale, 180.0, ecosystem="pypi", name="demo")
    assert "registry override stale" in caplog.text
    caplog.clear()
    fresh = {"verified_at": "2999-01-01", "repo_url": "https://example.test/r"}
    with caplog.at_level(logging.WARNING):
        assert not warn_if_override_stale(fresh, 180.0, ecosystem="pypi", name="demo")
    assert "registry override stale" not in caplog.text


def test_search_endpoints_follow_explicit_bases(monkeypatch, tmp_path) -> None:
    _isolated_env(monkeypatch, tmp_path)
    settings = LibrefSettings(
        registry_search_bases={"maven": "https://search.example.test/select"},
        github_api_base="https://ghe.example.test/api/v3",
        web_search_url="https://search.example.test/html/",
    )
    from libref.crawler.github import github_search_url_for
    from libref.crawler.registry.maven import maven_search_url_for
    from libref.crawler.registry.nuget import nuget_search_url_for
    from libref.crawler.websearch import web_search_url_for

    assert maven_search_url_for(settings, "demo", 5).startswith(
        "https://search.example.test/select?"
    )
    assert nuget_search_url_for(settings, "Demo").startswith(
        "https://azuresearch-usnc.nuget.org/query?"
    )
    assert github_search_url_for(settings, "demo", 5).startswith(
        "https://ghe.example.test/api/v3/search/repositories?"
    )
    assert web_search_url_for(settings, "demo").startswith(
        "https://search.example.test/html?"
    )


def test_frontend_persist_merges_into_existing_file(monkeypatch, tmp_path) -> None:
    from libref.config_loader import persist_frontend_overrides

    _isolated_env(monkeypatch, tmp_path)
    conf = tmp_path / "libref.toml"
    conf.write_text("[crawler]\nfetch_concurrency = 9\n", encoding="utf-8")
    written = persist_frontend_overrides(
        {"chat_enabled": True, "registry_mirror": "cn", "log_level": "INFO"}
    )
    assert written == conf
    loaded = load_settings(conf)
    assert loaded.chat_enabled is True
    assert loaded.registry_mirror == "cn"
    assert loaded.log_level == "INFO"
    assert loaded.fetch_concurrency == 9


def test_frontend_persist_creates_user_config_when_absent(
    monkeypatch, tmp_path
) -> None:
    from libref.config_loader import persist_frontend_overrides

    _isolated_env(monkeypatch, tmp_path)
    written = persist_frontend_overrides({"quota_enabled": True})
    assert written == tmp_path / ".config" / "libref" / "libref.toml"
    assert load_settings(written).quota_enabled is True


def test_frontend_persist_rejects_unwritable_and_env_covered(
    monkeypatch, tmp_path
) -> None:
    from libref.config_loader import persist_frontend_overrides

    _isolated_env(monkeypatch, tmp_path)
    with pytest.raises(ConfigError, match="not frontend-writable"):
        persist_frontend_overrides({"embedding_api_key": "secret"})
    monkeypatch.setenv("LIBREF_CHAT_ENABLED", "false")
    with pytest.raises(ConfigError, match="supplied by the environment"):
        persist_frontend_overrides({"chat_enabled": True})
    assert not (tmp_path / "libref.toml").exists()
    assert not (tmp_path / ".config" / "libref" / "libref.toml").exists()


def test_frontend_update_rejects_out_of_range_retrieval_weights(
    monkeypatch, tmp_path
) -> None:
    from libref.services.infra.config_admin import update_frontend_config

    _isolated_env(monkeypatch, tmp_path)
    settings = load_settings()
    for key, value in [
        ("rrf_w_fts", -0.1),
        ("rrf_w_fts", 101.0),
        ("rrf_w_vec", -1),
        ("usage_coverage_alpha", 1.5),
        ("usage_coverage_alpha", -0.01),
        ("rerank_top_n", 0),
        ("rerank_candidate_limit", -5),
    ]:
        with pytest.raises(ValueError, match=key):
            update_frontend_config(settings, {key: value})
    assert not (tmp_path / "libref.toml").exists()
    assert not (tmp_path / ".config" / "libref" / "libref.toml").exists()


def test_frontend_update_accepts_in_range_retrieval_weights(
    monkeypatch, tmp_path
) -> None:
    from libref.services.infra.config_admin import update_frontend_config

    _isolated_env(monkeypatch, tmp_path)
    loaded = update_frontend_config(
        load_settings(),
        {
            "rrf_w_fts": 2.0,
            "rrf_w_vec": 0.0,
            "usage_coverage_alpha": 0.2,
            "rerank_top_n": 20,
            "rerank_candidate_limit": 40,
        },
    )
    assert loaded.rrf_w_fts == 2.0
    assert loaded.rrf_w_vec == 0.0
    assert loaded.usage_coverage_alpha == 0.2
    assert loaded.rerank_top_n == 20
    assert loaded.rerank_candidate_limit == 40
    persisted = tmp_path / ".config" / "libref" / "libref.toml"
    assert persisted.exists()
    assert load_settings(persisted).rrf_w_fts == 2.0
