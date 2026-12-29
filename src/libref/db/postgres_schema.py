"""PostgreSQL projection of the metadata schema.

The remote backend targets fresh deployments only, so this file is the same
single shape as ``db/schema.py`` written in PostgreSQL types: identity primary
keys, JSONB payloads, and a weighted tsvector generated column with a GIN index
in place of the FTS5 virtual table and its triggers. Column order, table names,
index names and constraints must stay identical to the SQLite shape; the
static parity test parses both files and fails on any difference other than the
documented allowlist.
"""

from __future__ import annotations

POSTGRES_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS libraries(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  ecosystem TEXT NOT NULL DEFAULT 'custom',
  name TEXT NOT NULL,
  description TEXT,
  homepage TEXT,
  docs_url TEXT,
  repo_url TEXT,
  resolved_from TEXT,
  resolved_at TEXT,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(tenant_id, ecosystem, name)
);

CREATE TABLE IF NOT EXISTS versions(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version TEXT NOT NULL,
  registry_confirmed INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  site_version TEXT,
  site_version_signal TEXT,
  site_version_sample TEXT,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(tenant_id, library_id, version)
);

-- Registry and discovery conclusions are instance-local rebuildable caches.
CREATE TABLE IF NOT EXISTS registry_cache(
  ecosystem TEXT NOT NULL,
  name TEXT NOT NULL,
  docs_url TEXT,
  candidates JSONB NOT NULL DEFAULT '[]',
  versions JSONB NOT NULL DEFAULT '[]',
  stable TEXT,
  homepage TEXT,
  repo_url TEXT,
  fetched_at DOUBLE PRECISION NOT NULL,
  PRIMARY KEY(ecosystem, name)
);

CREATE TABLE IF NOT EXISTS discovery_cache(
  ecosystem TEXT NOT NULL,
  query TEXT NOT NULL,
  candidates JSONB NOT NULL DEFAULT '[]',
  fetched_at DOUBLE PRECISION NOT NULL,
  PRIMARY KEY(ecosystem, query)
);

CREATE TABLE IF NOT EXISTS pages(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  url TEXT NOT NULL,
  etag TEXT,
  last_modified TEXT,
  fetched_at TEXT,
  content_hash TEXT,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, url)
);

-- Block identity is the chunk id carried in metadata; sort_order only orders
-- blocks inside a page, so reordering never has to swap a unique key.
CREATE TABLE IF NOT EXISTS documents(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  page_id BIGINT NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
  url TEXT NOT NULL,
  content TEXT,
  metadata JSONB,
  sort_order INTEGER NOT NULL,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  title TEXT GENERATED ALWAYS AS ((metadata->>'title')) STORED,
  path TEXT GENERATED ALWAYS AS ((metadata->>'path')) STORED,
  chunk_id TEXT GENERATED ALWAYS AS ((metadata->>'chunk_id')) STORED,
  chunk_path TEXT GENERATED ALWAYS AS ((metadata->>'chunk_path')) STORED,
  source_group_id TEXT GENERATED ALWAYS AS ((metadata->>'source_group_id')) STORED,
  content_tsv TSVECTOR GENERATED ALWAYS AS (
    setweight(to_tsvector('english', coalesce(metadata->>'title', '')), 'A')
    || setweight(to_tsvector('english', coalesce(content, '')), 'B')
    || setweight(to_tsvector('english',
        regexp_replace(coalesce(metadata->>'path', ''), '[^[:alnum:]_]+', ' ', 'g')), 'C')
    || setweight(to_tsvector('english',
        regexp_replace(coalesce(url, ''), '[^[:alnum:]_]+', ' ', 'g')), 'D')
  ) STORED
);

CREATE INDEX IF NOT EXISTS idx_documents_tsv ON documents USING GIN(content_tsv);

CREATE INDEX IF NOT EXISTS idx_documents_title_trgm ON documents(title text_pattern_ops);

CREATE TABLE IF NOT EXISTS repos(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  name TEXT NOT NULL,
  url TEXT,
  commit_sha TEXT,
  local_path TEXT NOT NULL,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(tenant_id, name)
);

CREATE TABLE IF NOT EXISTS ast_cache(
  repo TEXT NOT NULL,
  path TEXT NOT NULL,
  file_sha1 TEXT NOT NULL,
  fp TEXT NOT NULL,
  cfg_version INTEGER NOT NULL,
  records JSONB NOT NULL DEFAULT '[]',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  PRIMARY KEY(repo, path, fp, cfg_version)
);

-- Declarations are identified by their natural key; the hash indirection was
-- a second encoding of the same fact.
CREATE TABLE IF NOT EXISTS api_entities(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  qualified_name TEXT NOT NULL,
  kind TEXT NOT NULL,
  parent TEXT,
  signature TEXT NOT NULL DEFAULT '',
  params JSONB NOT NULL DEFAULT '[]',
  bases JSONB NOT NULL DEFAULT '[]',
  start_byte INTEGER NOT NULL DEFAULT 0,
  end_byte INTEGER NOT NULL DEFAULT 0,
  depth INTEGER NOT NULL DEFAULT 0,
  file TEXT NOT NULL DEFAULT '',
  line_start INTEGER NOT NULL DEFAULT 1,
  line_end INTEGER NOT NULL DEFAULT 1,
  param_types JSONB NOT NULL DEFAULT '[]',
  return_type TEXT NOT NULL DEFAULT '',
  has_doc INTEGER NOT NULL DEFAULT 0,
  macro_body_hash TEXT NOT NULL DEFAULT '',
  macro_body_signature TEXT NOT NULL DEFAULT '',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  simple_name TEXT GENERATED ALWAYS AS (
    regexp_replace(qualified_name, '^.*[.]', '')) STORED,
  UNIQUE(version_id, qualified_name, kind)
);

CREATE TABLE IF NOT EXISTS code_sources(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  source_key TEXT NOT NULL,
  source_role TEXT NOT NULL
      CHECK (source_role IN ('official_example','doc_snippet','readme','test',
                             'reference_project','implementation')),
  origin_kind TEXT NOT NULL
      CHECK (origin_kind IN ('repo_file','html_code_block','markdown_fence',
                             'rustdoc_doctest','manual_snippet')),
  source_url TEXT NOT NULL DEFAULT '',
  commit_sha TEXT NOT NULL DEFAULT '',
  selection JSONB NOT NULL DEFAULT '{}',
  target_filter JSONB NOT NULL DEFAULT '{}',
  weight DOUBLE PRECISION NOT NULL DEFAULT 1.0,
  limits JSONB NOT NULL DEFAULT '{}',
  enabled INTEGER NOT NULL DEFAULT 1,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, source_key)
);

CREATE TABLE IF NOT EXISTS mining_profiles(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  source_ids JSONB NOT NULL DEFAULT '[]',
  support_mode TEXT NOT NULL DEFAULT 'sample',
  params JSONB NOT NULL DEFAULT '{}',
  fingerprint TEXT NOT NULL DEFAULT '',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, name)
);

-- Call identity covers the mining scope, so two tenants indexing the same
-- repository never collide on one row.
CREATE TABLE IF NOT EXISTS call_instances(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  call_uid TEXT NOT NULL UNIQUE,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  source_id BIGINT REFERENCES code_sources(id) ON DELETE CASCADE,
  callee_entity_id BIGINT REFERENCES api_entities(id) ON DELETE SET NULL,
  caller_entity_id BIGINT REFERENCES api_entities(id) ON DELETE SET NULL,
  callee_name TEXT NOT NULL,
  args JSONB NOT NULL DEFAULT '[]',
  repo TEXT NOT NULL,
  caller_file TEXT NOT NULL,
  caller TEXT,
  line_start INTEGER NOT NULL,
  line_end INTEGER NOT NULL,
  confidence TEXT NOT NULL CHECK (confidence IN ('EXTRACTED','INFERRED','AMBIGUOUS')),
  receiver TEXT,
  func TEXT NOT NULL DEFAULT '',
  argument_count INTEGER NOT NULL DEFAULT 0,
  call_order INTEGER NOT NULL DEFAULT 0,
  start_byte INTEGER NOT NULL DEFAULT 0,
  end_byte INTEGER NOT NULL DEFAULT 0,
  commit_sha TEXT NOT NULL DEFAULT '',
  scope TEXT NOT NULL DEFAULT '',
  resolve_kind TEXT NOT NULL DEFAULT 'unresolved' CHECK (resolve_kind IN ('alias-direct','alias-external','alias-suffix','stdlib','factory','import-preferred','inherited','self-direct','self-inherited','receiver-type','same-file','suffix','scope','builtin','param-shadowed','ambiguous-multiple','unresolved','suffix-unique')),
  sample_id TEXT NOT NULL DEFAULT '',
  source_role TEXT NOT NULL DEFAULT 'implementation'
      CHECK (source_role IN ('official_example','doc_snippet','readme','test',
                             'reference_project','implementation')),
  origin_kind TEXT NOT NULL DEFAULT 'repo_file'
      CHECK (origin_kind IN ('repo_file','html_code_block','markdown_fence',
                             'rustdoc_doctest','manual_snippet')),
  in_target_api INTEGER NOT NULL DEFAULT 0,
  target_status TEXT NOT NULL DEFAULT 'resolved_target' CHECK (target_status IN ('resolved_target','prefix_candidate','version_unconfirmed','not_target')),
  relation_kind TEXT NOT NULL DEFAULT 'direct' CHECK (relation_kind IN ('direct','method','constructor','pointer','funcref','macro')),
  call_roles JSONB NOT NULL DEFAULT '[]',
  macro_generated INTEGER NOT NULL DEFAULT 0,
  macro_host TEXT NOT NULL DEFAULT '',
  macro_host_file TEXT NOT NULL DEFAULT '',
  macro_definition_line INTEGER NOT NULL DEFAULT 0,
  macro_nesting INTEGER NOT NULL DEFAULT 0,
  macro_conditions JSONB NOT NULL DEFAULT '[]',
  macro_body_kind TEXT NOT NULL DEFAULT '',
  macro_body_signature TEXT NOT NULL DEFAULT '',
  tenant_id TEXT NOT NULL DEFAULT 'default'
);

-- Review state is one row per call; removing the call removes its verdict.
CREATE TABLE IF NOT EXISTS call_reviews(
  call_instance_id BIGINT PRIMARY KEY
      REFERENCES call_instances(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','approved','conflict')),
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
);

CREATE TABLE IF NOT EXISTS seq_patterns(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  profile_id BIGINT NOT NULL
      REFERENCES mining_profiles(id) ON DELETE CASCADE,
  pattern JSONB NOT NULL,
  pattern_hash TEXT NOT NULL,
  support INTEGER NOT NULL,
  weighted_support DOUBLE PRECISION NOT NULL DEFAULT 0,
  is_closed INTEGER NOT NULL DEFAULT 0,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, pattern_hash)
);

CREATE TABLE IF NOT EXISTS feature_nodes(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  profile_id BIGINT NOT NULL
      REFERENCES mining_profiles(id) ON DELETE CASCADE,
  path TEXT NOT NULL,
  parent TEXT NOT NULL DEFAULT '',
  depth INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT 'package',
  calls INTEGER NOT NULL,
  scopes INTEGER NOT NULL,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, path)
);

CREATE TABLE IF NOT EXISTS api_clusters(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  profile_id BIGINT NOT NULL
      REFERENCES mining_profiles(id) ON DELETE CASCADE,
  cluster_id INTEGER NOT NULL,
  member TEXT NOT NULL,
  size INTEGER NOT NULL,
  representative TEXT NOT NULL,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, member)
);

CREATE TABLE IF NOT EXISTS feature_facets(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  profile_id BIGINT NOT NULL
      REFERENCES mining_profiles(id) ON DELETE CASCADE,
  facet TEXT NOT NULL,
  facet_key TEXT NOT NULL,
  value TEXT NOT NULL,
  calls INTEGER NOT NULL,
  scopes INTEGER NOT NULL,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, facet_key)
);

CREATE TABLE IF NOT EXISTS pattern_labels(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  profile_id BIGINT NOT NULL
      REFERENCES mining_profiles(id) ON DELETE CASCADE,
  pattern_hash TEXT NOT NULL,
  pattern JSONB NOT NULL,
  support INTEGER NOT NULL DEFAULT 0,
  model TEXT NOT NULL,
  prompt_version TEXT NOT NULL DEFAULT 'v1',
  name TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  category_path JSONB NOT NULL DEFAULT '[]',
  workflow TEXT NOT NULL DEFAULT '',
  related_apis JSONB NOT NULL DEFAULT '[]',
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, pattern_hash, model, prompt_version)
);

CREATE TABLE IF NOT EXISTS cluster_labels(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  profile_id BIGINT NOT NULL
      REFERENCES mining_profiles(id) ON DELETE CASCADE,
  cluster_key TEXT NOT NULL,
  members JSONB NOT NULL DEFAULT '[]',
  model TEXT NOT NULL,
  prompt_version TEXT NOT NULL DEFAULT 'v1',
  name TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  category_path JSONB NOT NULL DEFAULT '[]',
  workflow TEXT NOT NULL DEFAULT '',
  related_apis JSONB NOT NULL DEFAULT '[]',
  source_note TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, cluster_key, model, prompt_version)
);

CREATE TABLE IF NOT EXISTS mining_run_stats(
  profile_id BIGINT PRIMARY KEY REFERENCES mining_profiles(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  fingerprint TEXT NOT NULL DEFAULT '',
  truncated JSONB NOT NULL DEFAULT '{}',
  dedup JSONB NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  tenant_id TEXT NOT NULL DEFAULT 'default'
);

CREATE TABLE IF NOT EXISTS mining_dedup_map(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  profile_id BIGINT NOT NULL REFERENCES mining_profiles(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  dedup_key TEXT NOT NULL,
  sample_key TEXT NOT NULL DEFAULT '',
  members JSONB NOT NULL DEFAULT '[]',
  weight DOUBLE PRECISION NOT NULL DEFAULT 1.0,
  source_ids JSONB NOT NULL DEFAULT '[]',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, dedup_key)
);

CREATE TABLE IF NOT EXISTS import_edges(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  importer_file TEXT NOT NULL,
  alias TEXT NOT NULL,
  target TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'import',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, importer_file, alias)
);

CREATE TABLE IF NOT EXISTS repo_dependencies(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  ecosystem TEXT NOT NULL,
  name TEXT NOT NULL,
  req TEXT NOT NULL DEFAULT '',
  source_file TEXT NOT NULL DEFAULT '',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, ecosystem, name, source_file)
);

CREATE TABLE IF NOT EXISTS api_export_aliases(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  alias TEXT NOT NULL,
  target TEXT NOT NULL,
  kind TEXT NOT NULL,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, alias, target)
);

CREATE TABLE IF NOT EXISTS entity_source_bindings(
  doc_version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  source_version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  PRIMARY KEY(doc_version_id)
);

CREATE TABLE IF NOT EXISTS doc_features(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  facet TEXT NOT NULL,
  value JSONB NOT NULL DEFAULT '{}',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, document_id, facet)
);

CREATE TABLE IF NOT EXISTS doc_api_links(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  api_entity_id BIGINT NOT NULL REFERENCES api_entities(id) ON DELETE CASCADE,
  match_kind TEXT NOT NULL
      CHECK (match_kind IN ('symbol','signature','context_symbol','name_fuzzy')),
  confidence DOUBLE PRECISION NOT NULL,
  evidence JSONB NOT NULL DEFAULT '{}',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, document_id, api_entity_id)
);

CREATE TABLE IF NOT EXISTS doc_pattern_coverage(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  profile_id BIGINT NOT NULL
      REFERENCES mining_profiles(id) ON DELETE CASCADE,
  document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  pattern_hash TEXT NOT NULL,
  pattern JSONB NOT NULL,
  covered_kind TEXT NOT NULL CHECK (covered_kind IN ('example_code','prose')),
  support INTEGER NOT NULL DEFAULT 0,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, document_id, pattern_hash, covered_kind)
);

CREATE TABLE IF NOT EXISTS doc_consistency(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  profile_id BIGINT NOT NULL
      REFERENCES mining_profiles(id) ON DELETE CASCADE,
  document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  facet TEXT NOT NULL,
  verdict TEXT NOT NULL CHECK (verdict IN ('match','drift','unknown')),
  note TEXT NOT NULL DEFAULT '',
  evidence_hash TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT 'rule',
  prompt_version TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, document_id, facet, model, prompt_version)
);

CREATE TABLE IF NOT EXISTS doc_feature_node_links(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  profile_id BIGINT NOT NULL
      REFERENCES mining_profiles(id) ON DELETE CASCADE,
  document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  api_entity_id BIGINT NOT NULL REFERENCES api_entities(id) ON DELETE CASCADE,
  node_path TEXT NOT NULL,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(profile_id, version_id, document_id, api_entity_id, node_path)
);

CREATE TABLE IF NOT EXISTS doc_snippet_sources(
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  snippet_languages JSONB NOT NULL DEFAULT '[]',
  language_rules JSONB NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  tenant_id TEXT NOT NULL DEFAULT 'default',
  PRIMARY KEY(version_id)
);

CREATE TABLE IF NOT EXISTS doc_snippet_records(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  source_key TEXT NOT NULL,
  snippet_id TEXT NOT NULL,
  code_hash TEXT NOT NULL,
  code TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  heading TEXT NOT NULL DEFAULT '',
  ordinal INTEGER NOT NULL DEFAULT 0,
  origin_kind TEXT NOT NULL DEFAULT '',
  origin_location TEXT NOT NULL DEFAULT '',
  origin_start_byte INTEGER NOT NULL DEFAULT 0,
  origin_end_byte INTEGER NOT NULL DEFAULT 0,
  origin_start_line INTEGER NOT NULL DEFAULT 0,
  origin_end_line INTEGER NOT NULL DEFAULT 0,
  raw_language TEXT NOT NULL DEFAULT '',
  language TEXT NOT NULL DEFAULT '',
  language_source TEXT NOT NULL DEFAULT '',
  language_rule TEXT NOT NULL DEFAULT '',
  parse_status TEXT NOT NULL DEFAULT 'unlabeled'
      CHECK (parse_status IN ('ok','partial','unsupported','unlabeled',
                              'ambiguous','failed','non_target')),
  attempts JSONB NOT NULL DEFAULT '[]',
  source_id BIGINT,
  review_status TEXT NOT NULL DEFAULT 'pending'
      CHECK (review_status IN ('pending','confirmed','rejected')),
  annotated_language TEXT NOT NULL DEFAULT '',
  annotated_by TEXT NOT NULL DEFAULT '',
  annotated_at TEXT,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, source_key, snippet_id)
);

CREATE TABLE IF NOT EXISTS doc_link_edges(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library_id BIGINT NOT NULL REFERENCES libraries(id) ON DELETE CASCADE,
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  src_url TEXT NOT NULL,
  dst_url TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'internal',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  UNIQUE(version_id, src_url, dst_url)
);

CREATE TABLE IF NOT EXISTS schema_meta(
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vec_version_meta(
  version_id BIGINT PRIMARY KEY REFERENCES versions(id) ON DELETE CASCADE,
  model TEXT NOT NULL,
  dim INTEGER NOT NULL,
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  tenant_id TEXT NOT NULL DEFAULT 'default'
);

CREATE TABLE IF NOT EXISTS ingest_progress(
  version_id BIGINT NOT NULL REFERENCES versions(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  total INTEGER NOT NULL DEFAULT 0,
  done INTEGER NOT NULL DEFAULT 0,
  vector_done INTEGER NOT NULL DEFAULT 0,
  fingerprint TEXT NOT NULL DEFAULT '',
  batch_size INTEGER NOT NULL DEFAULT 0,
  pending TEXT NOT NULL DEFAULT '[]',
  visited TEXT NOT NULL DEFAULT '[]',
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  tenant_id TEXT NOT NULL DEFAULT 'default',
  PRIMARY KEY(version_id, kind)
);

CREATE TABLE IF NOT EXISTS jobs(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind TEXT NOT NULL,
  params JSONB NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','running','done','failed')),
  error TEXT,
  heartbeat_at DOUBLE PRECISION,
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  finished_at TEXT,
  result JSONB NOT NULL DEFAULT '{}',
  tenant_id TEXT NOT NULL DEFAULT 'default',
  principal_id BIGINT,
  owner TEXT,
  cancel_requested INTEGER NOT NULL DEFAULT 0,
  attempts INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS robots_cache(
  host TEXT PRIMARY KEY,
  body TEXT NOT NULL,
  body_md5 TEXT NOT NULL,
  fetched_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS deletion_log(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  library TEXT NOT NULL,
  version TEXT NOT NULL,
  ecosystem TEXT NOT NULL DEFAULT 'custom',
  reason TEXT NOT NULL,
  detail JSONB NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  tenant_id TEXT NOT NULL DEFAULT 'default',
  principal_id BIGINT
);

CREATE TABLE IF NOT EXISTS version_locks(
  version_key TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  heartbeat_at DOUBLE PRECISION NOT NULL,
  tenant_id TEXT NOT NULL DEFAULT 'default'
);

CREATE TABLE IF NOT EXISTS index_requests(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  principal_id BIGINT,
  requester TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL CHECK (kind IN ('repo','docs')),
  target TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT '',
  params JSONB NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','approved','queued','running','done','failed',
                        'rejected','cancelled')),
  dedupe_key TEXT NOT NULL,
  approved_by BIGINT,
  reject_reason TEXT NOT NULL DEFAULT '',
  job_id BIGINT,
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_index_requests_active_dedupe
  ON index_requests(tenant_id, dedupe_key)
  WHERE status IN ('pending','approved','queued','running');

CREATE INDEX IF NOT EXISTS idx_index_requests_tenant_owner
  ON index_requests(tenant_id, principal_id, id);

CREATE INDEX IF NOT EXISTS idx_index_requests_status
  ON index_requests(tenant_id, status, id);

CREATE TABLE IF NOT EXISTS principals(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  kind TEXT NOT NULL DEFAULT 'human',
  name TEXT NOT NULL,
  roles JSONB NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  UNIQUE(tenant_id, name)
);

CREATE TABLE IF NOT EXISTS api_keys(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  principal_id BIGINT NOT NULL REFERENCES principals(id) ON DELETE CASCADE,
  key_hash TEXT NOT NULL UNIQUE,
  key_prefix TEXT NOT NULL,
  scopes JSONB NOT NULL DEFAULT '[]',
  expires_at DOUBLE PRECISION,
  revoked_at DOUBLE PRECISION,
  last_used_at DOUBLE PRECISION,
  created_by BIGINT,
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
);

CREATE INDEX IF NOT EXISTS idx_api_keys_prefix ON api_keys(key_prefix);

CREATE TABLE IF NOT EXISTS feedback(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  principal_id BIGINT,
  entity_type TEXT NOT NULL DEFAULT 'call_instance',
  entity_id INTEGER NOT NULL DEFAULT 0,
  kind TEXT NOT NULL DEFAULT 'general',
  body TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'open'
      CHECK (status IN ('open','acknowledged','resolved')),
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  resolved_by BIGINT,
  resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_feedback_tenant ON feedback(tenant_id, status, id);

CREATE INDEX IF NOT EXISTS idx_feedback_resolve ON feedback(status, resolved_at);

CREATE TABLE IF NOT EXISTS audit_log(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  principal_id BIGINT,
  action TEXT NOT NULL,
  target TEXT NOT NULL DEFAULT '',
  result TEXT NOT NULL DEFAULT 'ok',
  request_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
);

CREATE INDEX IF NOT EXISTS idx_audit_tenant ON audit_log(tenant_id, id);

CREATE TABLE IF NOT EXISTS quota_policies(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  principal_id BIGINT NOT NULL DEFAULT 0,
  resource TEXT NOT NULL,
  limit_value INTEGER NOT NULL,
  window_type TEXT NOT NULL DEFAULT 'hour'
      CHECK (window_type IN ('hour','day','month')),
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  UNIQUE(tenant_id, principal_id, resource, window_type)
);

CREATE INDEX IF NOT EXISTS idx_quota_policies_subject
  ON quota_policies(tenant_id, principal_id, resource);

CREATE TABLE IF NOT EXISTS usage_counters(
  tenant_id TEXT NOT NULL DEFAULT 'default',
  principal_id BIGINT NOT NULL DEFAULT 0,
  resource TEXT NOT NULL,
  period_key TEXT NOT NULL,
  used INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
  PRIMARY KEY(tenant_id, principal_id, resource, period_key)
);

CREATE TABLE IF NOT EXISTS quota_events(
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  principal_id BIGINT,
  resource TEXT NOT NULL,
  result TEXT NOT NULL CHECK (result IN ('denied','degraded')),
  used INTEGER NOT NULL DEFAULT 0,
  limit_value INTEGER NOT NULL DEFAULT 0,
  request_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS'))
);

CREATE INDEX IF NOT EXISTS idx_quota_events_subject
  ON quota_events(tenant_id, principal_id, created_at);

CREATE INDEX IF NOT EXISTS idx_documents_page ON documents(page_id);

CREATE INDEX IF NOT EXISTS idx_documents_url ON documents(url, version_id);

CREATE INDEX IF NOT EXISTS idx_documents_version_page_sort
  ON documents(version_id, page_id, sort_order);

CREATE INDEX IF NOT EXISTS idx_documents_group
  ON documents(url, source_group_id);

CREATE INDEX IF NOT EXISTS idx_documents_page_chunk_path
  ON documents(page_id, chunk_path);

CREATE UNIQUE INDEX IF NOT EXISTS uq_documents_page_chunk
  ON documents(page_id, chunk_id)
  WHERE chunk_id IS NOT NULL AND chunk_id <> '';

CREATE INDEX IF NOT EXISTS idx_pages_url ON pages(url);

CREATE INDEX IF NOT EXISTS idx_versions_library ON versions(library_id);

CREATE INDEX IF NOT EXISTS idx_versions_tenant ON versions(tenant_id, library_id);

CREATE INDEX IF NOT EXISTS idx_libraries_tenant ON libraries(tenant_id, ecosystem, name);

CREATE INDEX IF NOT EXISTS idx_api_entities_name ON api_entities(qualified_name);

CREATE INDEX IF NOT EXISTS idx_api_entities_simple_name ON api_entities(version_id, simple_name);

CREATE INDEX IF NOT EXISTS idx_call_instances_callee ON call_instances(callee_entity_id);

CREATE INDEX IF NOT EXISTS idx_call_instances_caller ON call_instances(caller_entity_id);

CREATE INDEX IF NOT EXISTS idx_call_instances_version_callee
  ON call_instances(version_id, callee_name);

CREATE INDEX IF NOT EXISTS idx_call_instances_scope
  ON call_instances(version_id, caller_file, call_order, start_byte);

CREATE INDEX IF NOT EXISTS idx_call_instances_scope_key ON call_instances(version_id, scope);

CREATE INDEX IF NOT EXISTS idx_call_instances_source ON call_instances(version_id, source_id);

CREATE INDEX IF NOT EXISTS idx_call_instances_role ON call_instances(version_id, source_role);

CREATE INDEX IF NOT EXISTS idx_graph_call_caller
  ON call_instances(version_id, caller_entity_id, in_target_api);

CREATE INDEX IF NOT EXISTS idx_graph_call_callee
  ON call_instances(version_id, callee_entity_id, in_target_api);

CREATE INDEX IF NOT EXISTS idx_call_reviews_status ON call_reviews(status, updated_at);

CREATE INDEX IF NOT EXISTS idx_code_sources_version ON code_sources(version_id, enabled);

CREATE INDEX IF NOT EXISTS idx_seq_patterns_support
  ON seq_patterns(version_id, profile_id, support DESC);

CREATE INDEX IF NOT EXISTS idx_seq_patterns_profile_weighted
  ON seq_patterns(profile_id, weighted_support DESC);

CREATE INDEX IF NOT EXISTS idx_feature_nodes_parent
  ON feature_nodes(version_id, profile_id, parent);

CREATE INDEX IF NOT EXISTS idx_feature_nodes_calls
  ON feature_nodes(version_id, profile_id, calls DESC);

CREATE INDEX IF NOT EXISTS idx_feature_nodes_path
  ON feature_nodes(version_id, profile_id, path);

CREATE INDEX IF NOT EXISTS idx_api_clusters_version
  ON api_clusters(version_id, profile_id, cluster_id);

CREATE INDEX IF NOT EXISTS idx_api_clusters_profile ON api_clusters(profile_id, cluster_id);

CREATE INDEX IF NOT EXISTS idx_graph_cluster_member
  ON api_clusters(version_id, profile_id, member);

CREATE INDEX IF NOT EXISTS idx_feature_facets_profile
  ON feature_facets(profile_id, facet, calls DESC);

CREATE INDEX IF NOT EXISTS idx_pattern_labels_support
  ON pattern_labels(version_id, profile_id, support DESC);

CREATE INDEX IF NOT EXISTS idx_cluster_labels_version
  ON cluster_labels(version_id, profile_id);

CREATE INDEX IF NOT EXISTS idx_import_edges_file ON import_edges(version_id, importer_file);

CREATE INDEX IF NOT EXISTS idx_import_edges_target ON import_edges(version_id, target);

CREATE INDEX IF NOT EXISTS idx_repo_dependencies_version ON repo_dependencies(version_id);

CREATE INDEX IF NOT EXISTS idx_entity_source_bindings_source
  ON entity_source_bindings(source_version_id);

CREATE INDEX IF NOT EXISTS idx_doc_features_lookup
  ON doc_features(version_id, facet, document_id);

CREATE INDEX IF NOT EXISTS idx_doc_features_document ON doc_features(document_id);

CREATE INDEX IF NOT EXISTS idx_doc_api_links_entity
  ON doc_api_links(version_id, api_entity_id);

CREATE INDEX IF NOT EXISTS idx_doc_api_links_document ON doc_api_links(document_id);

CREATE INDEX IF NOT EXISTS idx_doc_pattern_coverage_lookup
  ON doc_pattern_coverage(profile_id, version_id, covered_kind);

CREATE INDEX IF NOT EXISTS idx_graph_pattern_hash
  ON doc_pattern_coverage(version_id, profile_id, pattern_hash);

CREATE INDEX IF NOT EXISTS idx_doc_pattern_coverage_document
  ON doc_pattern_coverage(document_id);

CREATE INDEX IF NOT EXISTS idx_doc_consistency_lookup
  ON doc_consistency(profile_id, version_id, verdict);

CREATE INDEX IF NOT EXISTS idx_graph_consistency_document
  ON doc_consistency(version_id, profile_id, document_id);

CREATE INDEX IF NOT EXISTS idx_doc_consistency_document_id ON doc_consistency(document_id);

CREATE INDEX IF NOT EXISTS idx_graph_feature_node_path
  ON doc_feature_node_links(version_id, profile_id, node_path);

CREATE INDEX IF NOT EXISTS idx_doc_feature_node_links_document
  ON doc_feature_node_links(version_id, document_id);

CREATE INDEX IF NOT EXISTS idx_doc_feature_node_links_entity
  ON doc_feature_node_links(api_entity_id);

CREATE INDEX IF NOT EXISTS idx_doc_snippet_records_status
  ON doc_snippet_records(version_id, parse_status, tenant_id);

CREATE INDEX IF NOT EXISTS idx_doc_link_edges_dst ON doc_link_edges(version_id, dst_url);

CREATE INDEX IF NOT EXISTS idx_jobs_recovery ON jobs(status, heartbeat_at);

CREATE INDEX IF NOT EXISTS idx_jobs_tenant ON jobs(tenant_id, status);
"""
