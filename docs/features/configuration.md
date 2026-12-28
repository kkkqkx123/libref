# 配置内容清单

后端全部部署配置收敛在单一冻结快照中：字段声明见 `src/libref/config.py` 的 `LibrefSettings`，分节归属见 `src/libref/config_defaults.py` 的 `SECTION_FIELDS`，加载与校验见 `src/libref/config_loader.py`，完整字段参考见 `docs/app/config.md`。本清单按分节表逐项列出当前全部字段，给出环境变量名、内置默认与密钥标记；刻意保持内部定义的非配置内容单独成节说明。

## 生效规则

* 优先级：显式覆盖（命令行与调用方传入）高于环境变量（含同目录 `.env` 文件注入），环境高于配置文件，配置文件高于内置默认；快照生成后冻结只读。
* 环境变量：字段名前加 `LIBREF_` 前缀（如 `job_wait_timeout_seconds` 对应 `LIBREF_JOB_WAIT_TIMEOUT_SECONDS`）。
* 配置文件：`libref.toml`，按显式路径、当前目录、用户配置目录（`~/.config/libref/libref.toml`）顺序查找；分节写法与字段同名顶层键两形态并存，未知节与未知键直接报错。
* 密钥字段（下表标「是」）只走环境变量，写入配置文件即报错；`config-show` 输出脱敏快照并可查看每个字段的来源标注。
* 前端设置：管理页的配置页签经 Web 出口读取同一脱敏快照（值、来源、分节与指纹），共 32 项可由平台级主体修改（白名单见 `config_defaults.py` 的 `FRONTEND_WRITABLE_FIELDS`）：运行时开关（`chat_enabled`、`rerank_enabled`、`discovery_enabled`、`discovery_offline`、`registry_offline`、`registry_mirror`、`usage_mining_enabled`、`doc_code_mining_enabled`、`snapshot_enabled`、`retrieval_debug`、`quota_enabled`、`log_level`、`chat_enable_thinking`、`render_js_default`、`follow_links_default`）、检索权重（`rrf_w_fts`、`rrf_w_vec`、`rerank_candidate_limit`、`rerank_top_n`、`usage_coverage_alpha`，写入受范围校验约束）、端点与模型（`embedding_api_base`、`chat_api_base`、`chat_model`、`rerank_model`、`github_api_base`、`web_search_url`、`http_proxy`、`no_proxy`）、映射与列表（`registry_bases`、`registry_search_bases`、`mcp_enabled_tools`、`mcp_disabled_tools`）；修改写回当前生效的配置文件并刷新快照立即生效；已被环境变量覆盖的字段拒绝前端写入。密钥、启动绑定、鉴权边界与集合形态字段不开放前端写入，仅只读展示。
* 路径字段支持 `~` 展开：文件中相对路径相对配置文件所在目录，运行时相对路径相对启动目录，均冻结为绝对路径。
* 向量集合形态字段（距离、图参数、落盘、分片、副本等）变更会触发集合重建；检索期与连接期参数就地生效。

## [server]（10 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| db_path | LIBREF_DB_PATH | ~/.local/share/libref/libref.db | 否 |
| heartbeat_timeout | LIBREF_HEARTBEAT_TIMEOUT | 600.0 | 否 |
| drain_timeout | LIBREF_DRAIN_TIMEOUT | 30.0 | 否 |
| job_poll_interval_seconds | LIBREF_JOB_POLL_INTERVAL_SECONDS | 0.5 | 否 |
| job_wait_timeout_seconds | LIBREF_JOB_WAIT_TIMEOUT_SECONDS | 300.0 | 否 |
| job_wait_poll_seconds | LIBREF_JOB_WAIT_POLL_SECONDS | 0.1 | 否 |
| sqlite_busy_timeout_ms | LIBREF_SQLITE_BUSY_TIMEOUT_MS | 5000 | 否 |
| sqlite_cache_kib | LIBREF_SQLITE_CACHE_KIB | 64000 | 否 |
| instance_id | LIBREF_INSTANCE_ID | libref-1 | 否 |
| deployment_id | LIBREF_DEPLOYMENT_ID | 空 | 否 |

## [crawler]（38 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| fetch_concurrency | LIBREF_FETCH_CONCURRENCY | 4 | 否 |
| request_timeout | LIBREF_REQUEST_TIMEOUT | 30.0 | 否 |
| fetch_max_retries | LIBREF_FETCH_MAX_RETRIES | 3 | 否 |
| fetch_backoff_base_seconds | LIBREF_FETCH_BACKOFF_BASE_SECONDS | 0.5 | 否 |
| fetch_backoff_cap_seconds | LIBREF_FETCH_BACKOFF_CAP_SECONDS | 8.0 | 否 |
| fetch_delay_cap_seconds | LIBREF_FETCH_DELAY_CAP_SECONDS | 30.0 | 否 |
| http_retry_base_seconds | LIBREF_HTTP_RETRY_BASE_SECONDS | 0.05 | 否 |
| http_retry_cap_seconds | LIBREF_HTTP_RETRY_CAP_SECONDS | 0.4 | 否 |
| sitemap_max_depth | LIBREF_SITEMAP_MAX_DEPTH | 3 | 否 |
| seed_cache_cap | LIBREF_SEED_CACHE_CAP | 256 | 否 |
| source_max_file_bytes | LIBREF_SOURCE_MAX_FILE_BYTES | 1000000 | 否 |
| fetch_max_bytes | LIBREF_FETCH_MAX_BYTES | 5242880 | 否 |
| crawl_delay_default | LIBREF_CRAWL_DELAY_DEFAULT | 1.0 | 否 |
| robots_cache_ttl_days | LIBREF_ROBOTS_CACHE_TTL_DAYS | 7.0 | 否 |
| ingest_clean_cache_cap | LIBREF_INGEST_CLEAN_CACHE_CAP | 512 | 否 |
| ingest_batch_pages | LIBREF_INGEST_BATCH_PAGES | 200 | 否 |
| index_batch_files | LIBREF_INDEX_BATCH_FILES | 200 | 否 |
| usage_mining_enabled | LIBREF_USAGE_MINING_ENABLED | 开 | 否 |
| doc_code_mining_enabled | LIBREF_DOC_CODE_MINING_ENABLED | 开 | 否 |
| snippet_languages | LIBREF_SNIPPET_LANGUAGES | 空列表 | 否 |
| snippet_language_rules | LIBREF_SNIPPET_LANGUAGE_RULES | 空映射 | 否 |
| stdlib_filter_enabled | LIBREF_STDLIB_FILTER_ENABLED | 开 | 否 |
| stdlib_table_version | LIBREF_STDLIB_TABLE_VERSION | 1 | 否 |
| probe_sample_limit | LIBREF_PROBE_SAMPLE_LIMIT | 20 | 否 |
| probe_cache_ttl_hours | LIBREF_PROBE_CACHE_TTL_HOURS | 1.0 | 否 |
| probe_fetch_sample_limit | LIBREF_PROBE_FETCH_SAMPLE_LIMIT | 5 | 否 |
| probe_fetch_timeout | LIBREF_PROBE_FETCH_TIMEOUT | 10.0 | 否 |
| snippet_parse_min_rate | LIBREF_SNIPPET_PARSE_MIN_RATE | 0.5 | 否 |
| macro_coverage_warn_ratio | LIBREF_MACRO_COVERAGE_WARN_RATIO | 0.5 | 否 |
| user_agent | LIBREF_USER_AGENT | libref-crawler/0.1 | 否 |
| http_proxy | LIBREF_HTTP_PROXY | 空 | 否 |
| no_proxy | LIBREF_NO_PROXY | 空 | 否 |
| render_js_default | LIBREF_RENDER_JS_DEFAULT | 关 | 否 |
| render_wait_for | LIBREF_RENDER_WAIT_FOR | 空 | 否 |
| render_timeout_ms | LIBREF_RENDER_TIMEOUT_MS | 15000 | 否 |
| render_recycle_pages | LIBREF_RENDER_RECYCLE_PAGES | 50 | 否 |
| seeder_cache_ttl_hours | LIBREF_SEEDER_CACHE_TTL_HOURS | 0.0 | 否 |
| follow_links_default | LIBREF_FOLLOW_LINKS_DEFAULT | 关 | 否 |

## [storage]（40 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| qdrant_url | LIBREF_QDRANT_URL | http://localhost:6333 | 否 |
| vector_collection | LIBREF_VECTOR_COLLECTION | libref_chunks | 否 |
| qdrant_timeout | LIBREF_QDRANT_TIMEOUT | 5.0 | 否 |
| vector_backend | LIBREF_VECTOR_BACKEND | simvec | 否 |
| simvec_dir | LIBREF_SIMVEC_DIR | 空 | 否 |
| simvec_lib | LIBREF_SIMVEC_LIB | 空 | 否 |
| vector_distance | LIBREF_VECTOR_DISTANCE | cosine | 否 |
| vector_write_batch | LIBREF_VECTOR_WRITE_BATCH | 512 | 否 |
| qdrant_api_key | LIBREF_QDRANT_API_KEY | 空 | 是 |
| qdrant_https | LIBREF_QDRANT_HTTPS | 空 | 否 |
| qdrant_search_hnsw_ef | LIBREF_QDRANT_SEARCH_HNSW_EF | 空 | 否 |
| qdrant_search_exact | LIBREF_QDRANT_SEARCH_EXACT | 关 | 否 |
| simvec_index | LIBREF_SIMVEC_INDEX | hnsw | 否 |
| simvec_hnsw_m | LIBREF_SIMVEC_HNSW_M | 16 | 否 |
| simvec_hnsw_ef_construct | LIBREF_SIMVEC_HNSW_EF_CONSTRUCT | 100 | 否 |
| simvec_full_scan_threshold | LIBREF_SIMVEC_FULL_SCAN_THRESHOLD | 10000 | 否 |
| simvec_hnsw_ef_search | LIBREF_SIMVEC_HNSW_EF_SEARCH | 40 | 否 |
| simvec_max_indexing_threads | LIBREF_SIMVEC_MAX_INDEXING_THREADS | 空 | 否 |
| simvec_search_ef | LIBREF_SIMVEC_SEARCH_EF | 空 | 否 |
| simvec_stale_rebuild_ratio | LIBREF_SIMVEC_STALE_REBUILD_RATIO | 空 | 否 |
| vector_max_points | LIBREF_VECTOR_MAX_POINTS | 空 | 否 |
| qdrant_grpc | LIBREF_QDRANT_GRPC | 关 | 否 |
| qdrant_grpc_port | LIBREF_QDRANT_GRPC_PORT | 6334 | 否 |
| qdrant_prefix | LIBREF_QDRANT_PREFIX | 空 | 否 |
| qdrant_pool_size | LIBREF_QDRANT_POOL_SIZE | 空 | 否 |
| qdrant_on_disk_vectors | LIBREF_QDRANT_ON_DISK_VECTORS | 空 | 否 |
| qdrant_on_disk_payload | LIBREF_QDRANT_ON_DISK_PAYLOAD | 空 | 否 |
| qdrant_shard_number | LIBREF_QDRANT_SHARD_NUMBER | 空 | 否 |
| qdrant_replication_factor | LIBREF_QDRANT_REPLICATION_FACTOR | 空 | 否 |
| qdrant_write_consistency_factor | LIBREF_QDRANT_WRITE_CONSISTENCY_FACTOR | 空 | 否 |
| qdrant_hnsw_m | LIBREF_QDRANT_HNSW_M | 空 | 否 |
| qdrant_hnsw_ef_construct | LIBREF_QDRANT_HNSW_EF_CONSTRUCT | 空 | 否 |
| qdrant_full_scan_threshold | LIBREF_QDRANT_FULL_SCAN_THRESHOLD | 空 | 否 |
| qdrant_memmap_threshold_kb | LIBREF_QDRANT_MEMMAP_THRESHOLD_KB | 空 | 否 |
| qdrant_indexing_threshold_kb | LIBREF_QDRANT_INDEXING_THRESHOLD_KB | 空 | 否 |
| metadata_backend | LIBREF_METADATA_BACKEND | sqlite | 否 |
| fulltext_backend | LIBREF_FULLTEXT_BACKEND | fts5 | 否 |
| postgres_url | LIBREF_POSTGRES_URL | 空 | 是 |
| postgres_pool_size | LIBREF_POSTGRES_POOL_SIZE | 8 | 否 |
| postgres_timeout | LIBREF_POSTGRES_TIMEOUT | 10.0 | 否 |

## [chunking]（7 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| chunk_embed_max_tokens | LIBREF_CHUNK_EMBED_MAX_TOKENS | 512 | 否 |
| chunk_embed_overlap_tokens | LIBREF_CHUNK_EMBED_OVERLAP_TOKENS | 50 | 否 |
| chunk_embed_min_tokens | LIBREF_CHUNK_EMBED_MIN_TOKENS | 150 | 否 |
| chunk_bm25_max_terms | LIBREF_CHUNK_BM25_MAX_TERMS | 150 | 否 |
| chunk_bm25_overlap_terms | LIBREF_CHUNK_BM25_OVERLAP_TERMS | 5 | 否 |
| chunk_bm25_min_terms | LIBREF_CHUNK_BM25_MIN_TERMS | 45 | 否 |
| chunk_reserve_ratio | LIBREF_CHUNK_RESERVE_RATIO | 0.06 | 否 |

## [embeddings]（6 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| embedding_timeout | LIBREF_EMBEDDING_TIMEOUT | 30.0 | 否 |
| embedding_model | LIBREF_EMBEDDING_MODEL | BAAI/bge-m3 | 否 |
| embedding_dim | LIBREF_EMBEDDING_DIM | 1024 | 否 |
| embedding_api_base | LIBREF_EMBEDDING_API_BASE | https://api.siliconflow.cn/v1 | 否 |
| embedding_api_key | LIBREF_EMBEDDING_API_KEY | 空 | 是 |
| embed_batch | LIBREF_EMBED_BATCH | 64 | 否 |

## [rerank]（6 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| rerank_timeout | LIBREF_RERANK_TIMEOUT | 30.0 | 否 |
| rerank_model | LIBREF_RERANK_MODEL | BAAI/bge-reranker-v2-m3 | 否 |
| rerank_enabled | LIBREF_RERANK_ENABLED | 关 | 否 |
| rerank_candidate_limit | LIBREF_RERANK_CANDIDATE_LIMIT | 30 | 否 |
| rerank_top_n | LIBREF_RERANK_TOP_N | 10 | 否 |
| rerank_truncate | LIBREF_RERANK_TRUNCATE | 500 | 否 |

## [llm]（6 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| llm_max_retries | LIBREF_LLM_MAX_RETRIES | 3 | 否 |
| llm_retry_base_delay_seconds | LIBREF_LLM_RETRY_BASE_DELAY_SECONDS | 0.5 | 否 |
| llm_circuit_failure_threshold | LIBREF_LLM_CIRCUIT_FAILURE_THRESHOLD | 5 | 否 |
| llm_circuit_cooldown_seconds | LIBREF_LLM_CIRCUIT_COOLDOWN_SECONDS | 30.0 | 否 |
| llm_rate_per_sec | LIBREF_LLM_RATE_PER_SEC | 空 | 否 |
| llm_burst | LIBREF_LLM_BURST | 8 | 否 |

## [retrieval]（50 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| rrf_k | LIBREF_RRF_K | 20 | 否 |
| rrf_w_fts | LIBREF_RRF_W_FTS | 1.0 | 否 |
| rrf_w_vec | LIBREF_RRF_W_VEC | 1.0 | 否 |
| usage_coverage_alpha | LIBREF_USAGE_COVERAGE_ALPHA | 0.0 | 否 |
| usage_expansion_budget | LIBREF_USAGE_EXPANSION_BUDGET | 0 | 否 |
| usage_intent_filters | LIBREF_USAGE_INTENT_FILTERS | 关 | 否 |
| candidate_multiplier | LIBREF_CANDIDATE_MULTIPLIER | 3 | 否 |
| assemble_multiplier | LIBREF_ASSEMBLE_MULTIPLIER | 2 | 否 |
| assemble_min | LIBREF_ASSEMBLE_MIN | 10 | 否 |
| retrieval_max_versions | LIBREF_RETRIEVAL_MAX_VERSIONS | 8 | 否 |
| snippet_radius | LIBREF_SNIPPET_RADIUS | 60 | 否 |
| snippet_cap | LIBREF_SNIPPET_CAP | 400 | 否 |
| window_preview_cap | LIBREF_WINDOW_PREVIEW_CAP | 300 | 否 |
| fts_w_content | LIBREF_FTS_W_CONTENT | 1.0 | 否 |
| fts_w_title | LIBREF_FTS_W_TITLE | 5.0 | 否 |
| fts_w_url | LIBREF_FTS_W_URL | 1.0 | 否 |
| fts_w_path | LIBREF_FTS_W_PATH | 3.0 | 否 |
| answer_strong_threshold | LIBREF_ANSWER_STRONG_THRESHOLD | 0.8 | 否 |
| answer_weak_threshold | LIBREF_ANSWER_WEAK_THRESHOLD | 0.5 | 否 |
| retrieval_debug | LIBREF_RETRIEVAL_DEBUG | 关 | 否 |
| cluster_threshold | LIBREF_CLUSTER_THRESHOLD | 0.15 | 否 |
| cluster_min_size | LIBREF_CLUSTER_MIN_SIZE | 2 | 否 |
| cluster_link_metric | LIBREF_CLUSTER_LINK_METRIC | jaccard | 否 |
| cluster_rescue_singletons | LIBREF_CLUSTER_RESCUE_SINGLETONS | 关 | 否 |
| cluster_rescue_min_strength | LIBREF_CLUSTER_RESCUE_MIN_STRENGTH | 2.0 | 否 |
| pattern_max_gap | LIBREF_PATTERN_MAX_GAP | 0 | 否 |
| facet_topn | LIBREF_FACET_TOPN | 50 | 否 |
| facet_candidate_budget | LIBREF_FACET_CANDIDATE_BUDGET | 500 | 否 |
| facet_min_gain | LIBREF_FACET_MIN_GAIN | 0.0 | 否 |
| facet_lift_smoothing | LIBREF_FACET_LIFT_SMOOTHING | 0.05 | 否 |
| guard_enabled | LIBREF_GUARD_ENABLED | 关 | 否 |
| guard_max_line_distance | LIBREF_GUARD_MAX_LINE_DISTANCE | 1000 | 否 |
| doc_feature_annotation_top_n | LIBREF_DOC_FEATURE_ANNOTATION_TOP_N | 5 | 否 |
| graph_max_depth | LIBREF_GRAPH_MAX_DEPTH | 2 | 否 |
| graph_max_nodes | LIBREF_GRAPH_MAX_NODES | 200 | 否 |
| graph_max_fanout | LIBREF_GRAPH_MAX_FANOUT | 20 | 否 |
| graph_pattern_limit | LIBREF_GRAPH_PATTERN_LIMIT | 200 | 否 |
| graph_query_budget | LIBREF_GRAPH_QUERY_BUDGET | 400 | 否 |
| graph_cache_enabled | LIBREF_GRAPH_CACHE_ENABLED | 关 | 否 |
| graph_cache_max_edges | LIBREF_GRAPH_CACHE_MAX_EDGES | 50000 | 否 |
| graph_cache_ttl_seconds | LIBREF_GRAPH_CACHE_TTL_SECONDS | 300.0 | 否 |
| drift_topn | LIBREF_DRIFT_TOPN | 20 | 否 |
| evidence_per_file_limit | LIBREF_EVIDENCE_PER_FILE_LIMIT | 1 | 否 |
| evidence_dedup | LIBREF_EVIDENCE_DEDUP | 开 | 否 |
| induction_enabled | LIBREF_INDUCTION_ENABLED | 关 | 否 |
| induction_topn | LIBREF_INDUCTION_TOPN | 20 | 否 |
| induction_batch | LIBREF_INDUCTION_BATCH | 8 | 否 |
| induction_prompt_version | LIBREF_INDUCTION_PROMPT_VERSION | v1 | 否 |
| retriever_window_radius | LIBREF_RETRIEVER_WINDOW_RADIUS | 1 | 否 |
| retriever_expand_window | LIBREF_RETRIEVER_EXPAND_WINDOW | 关 | 否 |

## [doc_features]（14 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| doc_feature_enabled | LIBREF_DOC_FEATURE_ENABLED | 开 | 否 |
| doc_feature_candidate_budget | LIBREF_DOC_FEATURE_CANDIDATE_BUDGET | 200 | 否 |
| doc_feature_terms_per_facet | LIBREF_DOC_FEATURE_TERMS_PER_FACET | 20 | 否 |
| doc_align_call_min_confidence | LIBREF_DOC_ALIGN_CALL_MIN_CONFIDENCE | 0.4 | 否 |
| doc_align_signature_min_confidence | LIBREF_DOC_ALIGN_SIGNATURE_MIN_CONFIDENCE | 0.4 | 否 |
| doc_align_context_min_confidence | LIBREF_DOC_ALIGN_CONTEXT_MIN_CONFIDENCE | 0.4 | 否 |
| doc_align_fuzzy_min_confidence | LIBREF_DOC_ALIGN_FUZZY_MIN_CONFIDENCE | 0.4 | 否 |
| doc_align_weighted_context | LIBREF_DOC_ALIGN_WEIGHTED_CONTEXT | 关 | 否 |
| doc_deprecation_window | LIBREF_DOC_DEPRECATION_WINDOW | 0 | 否 |
| doc_deprecation_excluded_titles | LIBREF_DOC_DEPRECATION_EXCLUDED_TITLES | deprecation warning、changelog、lifecycle states、feature states、release notes、变更日志、发布说明 | 否 |
| doc_feature_enabled_facets | LIBREF_DOC_FEATURE_ENABLED_FACETS | block_type、heading_depth、length_bucket、code_ratio、has_table、deprecated、version_marker、example_language、example_symbols、param_names、return_hint、term_candidates | 否 |
| doc_consistency_min_support | LIBREF_DOC_CONSISTENCY_MIN_SUPPORT | 2 | 否 |
| doc_consistency_llm_enabled | LIBREF_DOC_CONSISTENCY_LLM_ENABLED | 关 | 否 |
| doc_consistency_batch | LIBREF_DOC_CONSISTENCY_BATCH | 8 | 否 |

## [registry]（8 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| registry_cache_ttl_days | LIBREF_REGISTRY_CACHE_TTL_DAYS | 1.0 | 否 |
| registry_offline | LIBREF_REGISTRY_OFFLINE | 关 | 否 |
| registry_allow_private | LIBREF_REGISTRY_ALLOW_PRIVATE | 关 | 否 |
| registry_mirror | LIBREF_REGISTRY_MIRROR | default | 否 |
| registry_bases | LIBREF_REGISTRY_BASES | 空映射 | 否 |
| registry_search_bases | LIBREF_REGISTRY_SEARCH_BASES | 空映射 | 否 |
| registry_overrides_file | LIBREF_REGISTRY_OVERRIDES_FILE | 空 | 否 |
| registry_override_ttl_days | LIBREF_REGISTRY_OVERRIDE_TTL_DAYS | 180.0 | 否 |

## [discovery]（7 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| discovery_enabled | LIBREF_DISCOVERY_ENABLED | 开 | 否 |
| discovery_topn | LIBREF_DISCOVERY_TOPN | 10 | 否 |
| discovery_cache_ttl_days | LIBREF_DISCOVERY_CACHE_TTL_DAYS | 1.0 | 否 |
| discovery_offline | LIBREF_DISCOVERY_OFFLINE | 关 | 否 |
| discovery_github_token | LIBREF_DISCOVERY_GITHUB_TOKEN | 空 | 是 |
| github_api_base | LIBREF_GITHUB_API_BASE | https://api.github.com | 否 |
| web_search_url | LIBREF_WEB_SEARCH_URL | https://html.duckduckgo.com/html/ | 否 |

## [chat]（8 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| chat_model | LIBREF_CHAT_MODEL | Qwen/Qwen3.5-4B | 否 |
| chat_enabled | LIBREF_CHAT_ENABLED | 关 | 否 |
| chat_api_base | LIBREF_CHAT_API_BASE | https://api.siliconflow.cn/v1 | 否 |
| chat_api_key | LIBREF_CHAT_API_KEY | 空 | 是 |
| chat_timeout | LIBREF_CHAT_TIMEOUT | 60.0 | 否 |
| chat_enable_thinking | LIBREF_CHAT_ENABLE_THINKING | 关 | 否 |
| material_limit | LIBREF_MATERIAL_LIMIT | 1500 | 否 |
| answer_total_budget | LIBREF_ANSWER_TOTAL_BUDGET | 6000 | 否 |

## [mcp]（3 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| mcp_path | LIBREF_MCP_PATH | /mcp | 否 |
| mcp_enabled_tools | LIBREF_MCP_ENABLED_TOOLS | 空 | 否 |
| mcp_disabled_tools | LIBREF_MCP_DISABLED_TOOLS | 空列表 | 否 |

## [auth]（7 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| auth_mode | LIBREF_AUTH_MODE | enforced | 否 |
| dev_principal | LIBREF_DEV_PRINCIPAL | dev-operator | 否 |
| bootstrap_admin_key | LIBREF_BOOTSTRAP_ADMIN_KEY | 空 | 是 |
| api_key_default_ttl_hours | LIBREF_API_KEY_DEFAULT_TTL_HOURS | 168.0 | 否 |
| api_key_max_ttl_hours | LIBREF_API_KEY_MAX_TTL_HOURS | 8760.0 | 否 |
| allowed_hosts | LIBREF_ALLOWED_HOSTS | 空 | 否 |
| allowed_origins | LIBREF_ALLOWED_ORIGINS | 空 | 否 |

## [quota]（6 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| quota_enabled | LIBREF_QUOTA_ENABLED | 关 | 否 |
| quota_http_requests_per_hour | LIBREF_QUOTA_HTTP_REQUESTS_PER_HOUR | 0 | 否 |
| quota_llm_tokens_per_day | LIBREF_QUOTA_LLM_TOKENS_PER_DAY | 0 | 否 |
| quota_job_submissions_per_hour | LIBREF_QUOTA_JOB_SUBMISSIONS_PER_HOUR | 0 | 否 |
| quota_index_requests_per_hour | LIBREF_QUOTA_INDEX_REQUESTS_PER_HOUR | 0 | 否 |
| quota_external_calls_per_hour | LIBREF_QUOTA_EXTERNAL_CALLS_PER_HOUR | 0 | 否 |

## [web]（7 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| web_host | LIBREF_WEB_HOST | 127.0.0.1 | 否 |
| web_port | LIBREF_WEB_PORT | 8001 | 否 |
| web_workers | LIBREF_WEB_WORKERS | 1 | 否 |
| web_access_log | LIBREF_WEB_ACCESS_LOG | 开 | 否 |
| web_timeout_keepalive_seconds | LIBREF_WEB_TIMEOUT_KEEPALIVE_SECONDS | 5 | 否 |
| web_spa_enabled | LIBREF_WEB_SPA_ENABLED | 开 | 否 |
| web_spa_dir | LIBREF_WEB_SPA_DIR | 空 | 否 |

## [retention]（6 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| snapshot_enabled | LIBREF_SNAPSHOT_ENABLED | 关 | 否 |
| snapshot_dir | LIBREF_SNAPSHOT_DIR | ~/.local/share/libref/snapshots | 否 |
| snapshot_quota_mb | LIBREF_SNAPSHOT_QUOTA_MB | 512 | 否 |
| repos_dir | LIBREF_REPOS_DIR | ~/.local/share/libref/repos | 否 |
| repos_quota_mb | LIBREF_REPOS_QUOTA_MB | 2048 | 否 |
| deletion_log_ttl_days | LIBREF_DELETION_LOG_TTL_DAYS | 30.0 | 否 |

## [logging]（5 项）

| 字段 | 环境变量 | 默认 | 密钥 |
|---|---|---|---|
| log_level | LIBREF_LOG_LEVEL | WARNING | 否 |
| log_file | LIBREF_LOG_FILE | 空 | 否 |
| log_format | LIBREF_LOG_FORMAT | text | 否 |
| log_max_bytes | LIBREF_LOG_MAX_BYTES | 5242880 | 否 |
| log_backup_count | LIBREF_LOG_BACKUP_COUNT | 1 | 否 |

字段总数：233。新增、删除或改名任一字段时，必须在同一变更内同步声明、分节表、本文档、`docs/app/config.md` 与示例模板，完备性由配置测试断言保障。
## 刻意内部定义：算法标定常量

下列数值与业务启发式绑定，调整即改变质量基准，应随代码与对拍测试变更，不进入配置：

* 正文抽取（`crawler/extract.py`）：复合评分固定阈值、标签权重表、文本/结构/长度分项权重、噪声标签与疑似渲染标记词表。
* Token 折算（`chunking/budget.py`）：按字符类别的每字符权重（字母、符号、空白、中日韩文字），随嵌入模型一同标定；分块预算本身已在 `[chunking]` 配置。
* 证据充分度（`store/evidence.py`）：头部条数、覆盖权重、集中度下限与分散惩罚；两个裁决阈值本身已配置化（`answer_strong_threshold`、`answer_weak_threshold`）。
* 挖掘内部权重：评分地板、证据来源角色权重与上限、形态分桶比例、文档对齐各档置信度偏移；对应门槛已配置化（`cluster_*`、`facet_*`、`doc_align_*` 等），偏移不进配置。
* 遍历规则：仓库跳过目录与测试文件规则、种子发现的无用地址后缀与站点地图/订阅文件名表、版本预发布词表、生态别名表。

## 刻意内部定义：协议与结构不变量

* 出口条数上限集中在 `limits.py`（检索 100、答案材料 50、列表 200、洞察 500、单文件 20），各出口默认条数同模块以命名常量给出（检索 8、发现 10、答案 5、列表 50、任务列表 20）；调用方单次显式入参仍可覆盖，条数不收归全局配置。
* SQLite 连接不变量（`db/conn.py`）：`journal_mode=WAL`、`synchronous=NORMAL`、`foreign_keys=ON`、`temp_store=MEMORY`；忙等与缓存已配置化（`sqlite_busy_timeout_ms`、`sqlite_cache_kib`），连接工厂内的结构性默认集中为该模块常量并有防漂移断言。
* 错误码与 HTTP 状态映射（`errors.py`、`web/errors.py`）、重试状态分类（429 与 5xx）、私有地址判定、时间与容量换算：协议语义，配置化只会扩大误用。

## 刻意内部定义：纯函数结构性默认

纯算法层与叶子客户端保留无配置直构时的结构性默认，经服务层装配点以普通参数注入配置值；两处默认同值由配置测试断言约束，防止单边改动漂移：

* 大模型客户端超时/重试/批大小/截断、重试策略与熔断参数：无参默认从配置声明求解（问答、嵌入、重排各自独立超时）。
* 抓取器退避与延迟上限、种子发现的站点地图深度与缓存上限、源文件体积上限、向量写入批与画像参数、分块预留比例、聚类与对齐纯函数签名默认、任务管理器轮询节拍、快照配额：装配点传配置值，直构时叶子默认与对应配置默认同值（测试断言）。
* 语言支持表（`astminer/config.py`）：语法包名、文件后缀、查询版本；新增语言按约定只加查询模块与注册。
* 镜像预设内容（`crawler/registry` 的 cn 预设）与各生态内置搜索地址：预设名与逐生态覆盖可配，预设内容是已验证的镜像地址资产，随代码维护。

## 配置体系外的环境通道

下列环境变量不属于后端配置快照，命名上与 `LIBREF_` 同前缀但由其他进程或构建环节消费，改后端配置不会影响它们：

* 客户端 `librefctl`：`LIBREF_BASE_URL`（默认本地回环服务地址）、`LIBREF_CLIENT_API_KEY`、`LIBREF_CLIENT_TIMEOUT`；服务端不读这三个键。
* 标准代理环境：`HTTP_PROXY`、`HTTPS_PROXY`、`NO_PROXY`（大小写两写）作为显式代理配置未设置时的回落，显式配置优先，本地回环始终旁路。
* 本地向量引擎桥接：`SIMVEC_LIB`（显式配置 `simvec_lib` 时由后端写入，镜像中由容器环境注入）、原生库发现的 `LD_LIBRARY_PATH` 约定。
* 前端构建期：`VITE_API_BASE`（`webui/.env.development`），同源部署时为空走相对路径。
* 测试通道：`LIBREF_RUN_E2E`、`LIBREF_RUN_PERF`、`LIBREF_TEST_POSTGRES_URL`，仅测试装配读取。

## 部署清单内的硬编码

部署编排文件是清单而非运行时配置，其中端口、镜像与探活参数保持文件内显式，需要变更时改清单本身：

* `Dockerfile`：服务以 `0.0.0.0:8001` 启动并暴露 8001，前端产物目录与 simvec 动态库路径经环境注入。
* `deploy/compose.yml`：仅回环发布端口、探活间隔与超时、服务镜像与版本标签；`LIBREF_*` 服务端配置经环境文件注入。
* `deploy/nginx*.example`：上游回环地址与端口、TLS 终止位置，是反向代理示例的明确部署选择。

## 单次显式参数层

命令行、MCP 工具与 Web 路由的逐次入参（查询串、库与版本过滤、条数、半径、挖掘边界、谓词过滤等）不进入全局配置：它们表达单次调用意图，缺省值取上文出口默认命名常量或服务层默认集。需要改变部署级行为（超时、重试、阈值、批大小、模型、端点）时使用上表配置字段，改后重启或经配置刷新重建快照生效；仅配额策略等数据库行级策略可运行时即时增删。
