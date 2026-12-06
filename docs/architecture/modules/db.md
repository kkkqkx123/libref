# db — schema、迁移与后端契约

## 职责

最底层的共享 SQL 层：SQLite/PostgreSQL 双元数据后端、FTS5/tsvector 双全文后端、版本化迁移链、后端中立契约，以及向量句柄的注入式装配。db 不依赖 `config.py`（不读配置对象，设置由 services 装配时传入）。

## 关键文件

| 文件 | 职责 |
|---|---|
| `schema.py` | 全部 DDL 的最终形态，按职责切段供运行期复用 |
| `migrations.py` | 版本化迁移（当前单步），事务写在脚本内、失败无残留、可重放 |
| `contract.py` | `MetadataSession`/`FulltextStore` 协议、错误分类、租户豁免表 |
| `conn.py` | `open_db`（统一 PRAGMA 集）、`write_lock` 可重入写锁 |
| `sqlite_session.py` | 嵌入式元数据会话与错误分类包装 |
| `postgres_session.py` / `postgres_schema.py` | 远端会话（连接池、SQL 方言改写）与同一形态的 PostgreSQL 投影 |
| `assembly.py` / `storage_bundle.py` | 后端选择唯一落点与 `Bundle` 装配 |

## 功能清单

### 连接与写锁（conn.py）

- `open_db` 统一 PRAGMA：`journal_mode=WAL`、`foreign_keys=ON`、`busy_timeout=5000`、`synchronous=NORMAL`、`temp_store=MEMORY`、`cache_size=-64000`。
- `write_lock(handle)`：handle 自带 `write_lock` 属性则直接用，否则惰性挂可重入锁。约定：写者只在同步语句批内持锁，绝不跨 await/sleep 持锁。

### schema 与迁移（schema.py + migrations.py）

`schema.SCHEMA_SQL` 是唯一的 DDL 定义，写成最终形态，按职责切段：根实体（库、版本、页面、文档与全文虚表）、源码挖掘、文档派生物、实例元数据、续跑进度、治理、身份、配额、查询索引。运行期只补自己那组表的调用方直接复用同一段文本（`GOVERNANCE_SQL`、`AUTH_TABLES_SQL`、`QUOTA_RUNTIME_SQL`、`PROGRESS_SQL`），不再有第二份建表语句。

`MIGRATIONS` 当前只有一步，步骤名带上 DDL 摘要：改形即与既有库登记的名字不符，`apply_migrations` 报错要求重建，而不是静默保留旧形态。`apply_migrations` 把 `BEGIN IMMEDIATE … COMMIT` 写进脚本文本内执行——驱动会在脚本前隐式提交未决事务，事务控制必须属于脚本本身——再登记版本号与名称。单步失败不留下任何对象、不登记版本，可安全重放。登记表里出现同名不同号的残留步骤时直接报错，要求重建数据库，不做旧链升级。

要点：

- 库、版本、仓库的唯一键都含租户列；其余子表的租户由版本继承，唯一键不再重复租户。
- `documents` 的块身份是元数据里的块标识（生成列 + 部分唯一索引），`sort_order` 只排序不唯一，重排无需暂存负序号。
- `api_entities` 以（版本、限定名、类型）为自然键与 upsert 冲突目标；`call_instances.call_uid` 覆盖版本在内的挖掘范围；`seq_patterns` 以 `pattern_hash` 为身份，原文 JSON 只作载荷。
- 派生表（序列模式、特征树、聚类、面、标签、文档覆盖与一致性）对档案是级联外键；`call_reviews` 每条调用一行、随调用级联删除。
- 语料角色、来源形态、置信度、解析状态、结论与窗口都有 CHECK 约束；事件时间用文本、存活期与心跳用浮点秒。
- 全文索引仍由三个触发器随文档表维护；标题、路径、块标识、分路、段落组是元数据的
  STORED 生成列，查询与索引都读列而不读 JSON；`api_entities.simple_name` 同样由限定名
  派生，末段名解析走 `(version_id, simple_name)` 索引而不是前缀通配扫描。

### 后端契约（contract.py）

- 错误分类：`DbIntegrityError`（唯一/外键，可当冲突处理）、`DbTimeoutError`（瞬态争用，可重试）、`DbOperationalError`。
- `TENANT_EXEMPT_TABLES = {robots_cache, registry_cache, discovery_cache, schema_meta}`：永无租户列的实例本地表。
- `Dialect` Protocol 收敛方言差异四点：`now()`、`json_extract`、`epoch_seconds`、`insert_or_ignore`。
- `MetadataSession` Protocol：服务层唯一接缝，SQL 文本进、普通行出；`table_has_tenant` 动态探测列（先查豁免表）。
- `FulltextStore` Protocol：`search(query, version_ids, weights, budget, tenant_id)` 独立于 SQL 方言。

### SQLite 会话（sqlite_session.py）

`_wrap` 错误分类：IntegrityError → 完整性；OperationalError 且消息含 locked/busy/timeout → 超时；其余操作错误。`table_columns` 用 `PRAGMA table_xinfo`（table_info 会隐藏生成列 title/path）。

### PostgreSQL 会话（postgres_session.py / postgres_schema.py）

- 方言改写：`$.a.b` → `col->'a'->>'b'`；`?` → `%s`（正则按字符串字面量切分，字面量内不动）；`INSERT OR IGNORE` → 补 `ON CONFLICT DO NOTHING`（带 RETURNING 时插在其前）。
- `psycopg_pool` 连接池，每条语句借池化连接、行急切物化（连接归还后 cursor 失效）；`session()` 跨显式事务持有同一连接。
- **同一形态的投影**：`postgres_schema.POSTGRES_SCHEMA_SQL` 与 SQLite 的最终形态逐表逐列一致，差异只有类型（JSONB、IDENTITY 主键）、加权 tsvector 生成列加 GIN 索引替代 FTS5 虚表与触发器，以及两个 PostgreSQL 专属索引。`apply_migrations` 在显式事务内建库并登记版本；静态奇偶测试解析两边 DDL 比对表、列、租户标记与索引名，允许差异仅三条文档化例外。

### 装配（assembly.py / storage_bundle.py）

- `build_metadata_session`：sqlite → `SqliteSession`；postgres → 要求 `postgres_url`；后端选择只发生在一处。
- `build_fulltext_store`：fts5 或 postgres（tsvector）。
- `build_storage_bundle(settings, *, vector)`：向量句柄需 LLM 网关，由 services 层工厂构建后**注入**——db 层不得上探到 services。`Bundle(metadata, fulltext, vector)` 是服务消费的唯一存储面。

## 对外接口

`open_db`、`write_lock`、`MIGRATIONS`、`apply_migrations`/`applied_versions`、`build_metadata_session`、`build_fulltext_store`、`build_storage_bundle`、`SqliteSession`、`PostgresSession`、`MetadataSession`/`FulltextStore`/`StorageBundle` 协议。

## 依赖与约束

零内部依赖的最底层（pydantic-settings 除外不可见——不读 config）；被 store、services 与 crawler（robots 缓存）使用。FTS5 索引写必须走触发器或维护性重建；带过滤的全文检索用相关 EXISTS 而非 `rowid IN`（见 store 文档）。
