# simvec 使用缺陷修复：任务清单

依据 `simvec-usage-review.md` 的实测结论。本文只记条目、优先级与验收，细化行为见
`simvec-usage-fix-impl.md`。

## 结论摘要

simvec 作为本地派生向量索引的定位是对的：点 id 取文档行 id、payload 承担
版本/租户/库三个过滤维度、集合可随时按 SQLite 重灌。问题集中在三处：
跨进程没有互斥导致第二个进程把活集合改名隔离、默认租户过滤退化为"放大取回 + 客户端筛"、
运行时镜像不带 Python 包装层。另有四处"用了旧入口而没用更合适的接口"的性能与运维损失。

## 缺陷清单

| 编号 | 级别 | 现象 | 影响面 |
| --- | --- | --- | --- |
| D1 | P0 | 第二个进程打开同一引擎根时 `collection_exists` 为假，`create_collection` 反而成功，原集合被改名 `c.suspect-<ts>` | 丢数据；`libref vectors *` 与 `serve` 并存即触发 |
| D2 | P0 | 默认租户用 `k*5+20` 放大取回再客户端过滤，不是真过滤 | 少召回；多租户共库时 k=10 只回 2 条，且是每个在线查询的默认路径 |
| D3 | P0 | 绑定目录靠 `sys.path` 指向源码树 `crates/simvec/bindings/python`，镜像 `--no-editable` 且不带 `crates/` | 默认后端在镜像里构造即失败 |
| D4 | P1 | 多版本检索按版本逐次 fan-out | 8 个版本 8 次检索，8.13 ms → 一次 0.31 ms |
| D5 | P1 | 重新嵌入传 4 元组点位，租户被静默写成 `default` | 重嵌后租户归属错标，检索串租户 |
| D6 | P2 | `ef_search` 落在 shape 段，改配置即删集合重建 | 调召回必须付出重建代价，无法逐查询调 |
| D7 | P2 | 未设 `stale_rebuild_ratio`，覆盖写造成的图过期永不触发重建 | 大规模覆盖写后召回缓慢下降，无自愈 |

## 不修与暂缓

* `upsert_batch_raw` 不带 payload，写不了 `version_id`/`library_id`/`tenant_id`，
  当前 schema 下无法替代 JSON 通道；已改为向上游提"raw 向量 + payload"的批量入口需求。
* 命名向量、稀疏向量、多向量空间：单库单空间的用法与现有 schema 一致，引入即过度设计。
* `search_vector_packed`、`snapshot_collection`、`apply_txn`：当前没有消费场景，
  接入只会扩大故障面。
* `drop_published_index`：`compact` 会 remap 已发布图而非丢弃，`optimize` 的
  `compact → drain → build` 次序安全，无需额外处理。

## 任务清单

* S1 引擎根目录加跨进程互斥，占用与不存在必须区分开；被占用时打开失败并说明原因。
* S2 默认租户改用 `must[version] + should[Match(default), IsNull(tenant_id)]` 真过滤，
  删除放大取回与客户端筛选；`count`、`delete_version`、`list_ids` 复用同一过滤器。
  同时对齐 Qdrant 后端的同类写法：`should` 在 `must` 存在时不参与过滤，
  需改为把 should 组嵌进 `must`。
* S3 运行时镜像随包安装 Python 包装层；绑定解析先认已安装包再回退源码树；
  报错区分"包装层缺失"与"native 库缺失"；显式换库时重新加载绑定。
* S4 新增按多个版本一次检索的入口，检索侧优先用它，缺该能力的后端回退逐版本 fan-out。
* S5 重新嵌入按文档行取租户并写 5 元组点位；无 `tenant_id` 列的老库回退 `default`。
* S6 新增查询期 `simvec_search_ef`，只影响检索宽不带入 shape 指纹；
  集合段 `simvec_hnsw_ef_search` 语义收窄为"集合默认值"。
* S7 新增 `simvec_stale_rebuild_ratio`，默认不设，仅在显式配置时进入集合形状。
* S8 同步 `docs/architecture/modules/store.md` 与 `libref.example.toml`；
  补三个回归用例：多租户共库下的默认租户召回、按版本集合检索、跨进程占用报错。

## 验收要点

* 默认租户在 950 acme / 50 default 的版本上 `k=10` 返回 10 条，`count` 一次拿到 50。
* 8 个版本一次检索的结果与逐版本 fan-out 的 top-k 逐位一致。
* 同一引擎根被第二个进程打开时抛出可读错误，目录内不出现 `*.suspect-*`。
* 镜像内 `simvec_available()` 为真，`SIMVEC_LIB` 指向缺失文件时报错指向库而非包装层。
* 重嵌后不同租户的点仍归属原租户；`vector_contract` 两后端用例全绿。
* 改 `simvec_search_ef` 不触发集合重建；未设 `simvec_stale_rebuild_ratio` 时集合形状与旧版一致。
