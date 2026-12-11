# simvec 使用缺陷修复：细化实施方案

依据 `docs/plan/simvec-usage-fix-tasks.md`。本文只定行为、边界与验收，不贴完整代码。
改动遵循既有的分层：`store/vec_store` 是后端实现，`store/retriever` 只经契约调用，
`services` 负责编排，`crates/simvec` 是外部 crate，只做必要且可回灌上游的最小改动。

## 语义决策

**一库一集合、payload 承担过滤维度**的结构保持不变。点 id 仍是文档行 id，
`version_id`/`library_id`/`tenant_id` 仍由 payload 承载。向量始终是可重建的派生索引，
SQLite 是唯一真值源。

跨进程互斥按目录粒度而不是按集合粒度。引擎根目录是一个进程的独占资源，
集合目录的锁只保护生成文件；根锁不成立时，第二个进程会把"磁盘上有、内存注册表里没有"
的集合当作损坏隔离，这是 D1 的根因。加根锁后，被占用必须表现为打开失败，
错误文案要说明"同一目录只允许一个进程"，不能与"集合不存在"混淆。

租户过滤按"服务端真过滤"实现。默认租户能看到的点有两种：写了 `tenant_id="default"`
的，以及早期没有该字段的。因此默认租户的条件是 `tenant=default` 或 `tenant` 字段缺失，
用 `should` 组表达；其他租户退化为等值匹配。过滤成立后不再放大取回，
也不再需要把 payload 拉回客户端二次筛选。

`should` 组在两个后端里的写法不同，这是本次最容易被误判的一处：
simvec 的 `should` 在 `must` 存在时仍要求至少命中一个，可以直接与 `must` 并列；
Qdrant 的 `should` 在 `must` 存在时只影响打分、不参与过滤，必须把 `should` 组
嵌套成 `must` 的一个元素才会真正收窄结果集。

多版本检索按一次查询完成。版本集合进 `MatchAny`，与租户条件在同一个过滤器里，
一次图遍历替代 N 次遍历。后端没有该能力时，检索层回退到逐版本 fan-out，
外部契约不因此破坏。

查询期参数与集合形状严格分开。`ef_search` 分两处：集合默认值写在集合配置里，
改动即重建；检索期覆盖写在查询体里，改动不重建。日常调召回只应使用后者。

`stale_rebuild_ratio` 只在显式配置时进入集合形状。默认不设时集合配置与旧版逐字节一致，
避免存量部署因升级触发重建；一旦显式设置，语义上属于建图策略，漂移重建可接受。

## 改动清单（按实施顺序，每步独立可验收）

### S1 引擎根目录跨进程互斥

涉及文件：`crates/simvec/src/engine.rs`、`crates/simvec/src/engine/core.rs`。

行为：打开引擎根时对根目录取与集合目录同一套 `CollectionLock`（inode 键、进程内引用计数、
跨进程 `flock` 独占），把句柄存进引擎实例以持有到 drop。取锁失败时返回内部错误，
文案指明根目录与"已被另一个进程打开"，不再继续枚举集合。

边界：同一进程内多个 `Engine` 指向同一根继续允许（引用计数共享同一把锁）；
非 unix 平台保持既有 no-op 行为。根锁与集合锁是不同的 inode，不互相干扰；
`.lock` 文件位于根目录下，集合枚举按目录过滤，不受影响。

验收：`probe_lock.py` 场景下第二个进程打开失败且目录内无 `*.suspect-*`；
进程内重复打开同一根仍可用；`cargo build --features c_api` 与 crate 自带测试通过。

### S2 默认租户真过滤

涉及文件：`src/libref/store/vec_store/simvec_backend.py`、
`src/libref/store/vec_store/qdrant_backend.py`。

行为：过滤器构造统一为三段——无租户：`must[version]`；非默认租户：
`must[version, tenant=wanted]`；默认租户：`must[version]` 加
`should[tenant=default, tenant is null]`。检索直接请求 `k` 条，不再乘放大系数，
不再把 payload 拉回客户端做二次筛选。

Qdrant 侧把 `should` 组从顶层移进 `must` 的第二元素（嵌套 `Filter`），
`limit` 去掉 `k*3` 放大；客户端兜底筛选保留（成本为零，且覆盖历史数据异常）。

`count` 与 `delete_version` 的默认租户分支改用同一过滤器一次完成，
删除默认租户的"scroll 全量再批量删"两趟路径；`list_ids` 保持 scroll 不变（语义就是取全集）。

验收：多租户共库时默认租户 `search(k=10)` 返回 10 条，`count` 等于两部分的实际点数，
`delete_version` 只删默认租户的点；契约测试两后端一致。

### S3 运行时包装层随包安装

涉及文件：`Dockerfile`、`src/libref/store/vec_store/simvec_backend.py`。

行为：runtime 阶段把 `crates/simvec/bindings/python/simvec` 拷进 venv 的 `site-packages`，
并在构建末尾真正打开一次引擎做冒烟，缺包装层或缺 native 库都在构建期失败而不是首次请求时。
绑定解析改为先 `import simvec`（已安装即命中），失败再把源码树目录临时加入 `sys.path` 重试，
两者都不成立时抛出区分过原因的错误：包装层不可导入与 native 库加载失败分开说明。
源码树目录不再按父级层数写死——`src/libref/...` 与 `site-packages/libref/...` 的深度不同，
原来那个 `parents[3]` 两条布局都指错，导致这些集成用例长期处于 skip 状态；
改为向上查找含 `crates/simvec/bindings/python/simvec/__init__.py` 的祖先目录。
显式传入的 `simvec_lib` 与上次不同时重新加载绑定模块，避免 `sys.modules` 缓存旧的库。

验收：按 site-packages 布局（无 `crates/`）时 `simvec_available()` 为真；
`SIMVEC_LIB` 指向不存在的文件时报错指向库路径；源码树布局下集成用例真正执行而非 skip。

### S4 按版本集合一次检索

涉及文件：`src/libref/store/vec_store/helpers.py`、`simvec_backend.py`、
`qdrant_backend.py`、`src/libref/store/retriever/candidates.py`、
`src/libref/store/retriever/engine.py`。

行为：契约新增 `search_versions(query_vec, *, k, version_ids, tenant_id)`，
语义与 `search` 相同但版本是集合。simvec 用 `MatchAny`（整数载荷必须传整数，
字符串在引擎里不相等，实测返回空），Qdrant 用 `MatchAny` 条件。
检索层：单版本仍走 `search`，多版本优先 `search_versions`，
后端未实现时回退现有逐版本 `gather`。

验收：多版本 top-k 与逐版本 fan-out 逐位一致；缺失该方法的后端走回退分支。

### S5 重新嵌入保留租户

涉及文件：`src/libref/services/ops/maintenance.py`。

行为：`reembed_library_async` 的行查询按 `documents` 是否带 `tenant_id` 列决定是否选该列；
写点位改为 5 元组，租户取行上的值，缺列时回退 `default`。
`_embed_rows` 已有的同款逻辑不复用，避免为大版本整表建点位列表。

验收：重嵌后 `acme` 的点仍归 `acme`，`count(version, "acme")` 不变；
无租户列的老库行为不变。

### S6 查询期 ef 覆盖

涉及文件：`src/libref/config.py`、`src/libref/config_defaults.py`、
`src/libref/store/vec_store/profile.py`、`src/libref/services/infra/vectors.py`、
`simvec_backend.py`。

行为：新增 `simvec_search_ef: int | None`，默认空。落在 `VectorProfile.search_ef`，
不进 `shape_identity`/`tuning_identity`，只进 `identity()` 供诊断展示，因此不参与重建判定。
设值时检索改走引擎的 `search()` 入口，查询体带 `search_mode.KNN.ef_search`；
未设值时仍走 `search_vector`，默认路径完全不变。

验收：设/不设 `simvec_search_ef` 都不触发集合重建；设值时遍历宽度随该值变化；
`diagnostics()` 能读到当前生效值。

### S7 图过期重建阈值

涉及文件：`src/libref/config.py`、`config_defaults.py`、`profile.py`、`vectors.py`、
`simvec_backend.py`。

行为：新增 `simvec_stale_rebuild_ratio: float | None`，默认空。落在
`VectorProfile.stale_rebuild_ratio`，仅在非空时进入 `shape_identity` 的 hnsw 段与
建集合请求，默认空时集合配置与旧版一致。语义是"覆盖写位置占建图时点数之比超过该值
即重建"，由引擎的维护巡检消费。

验收：默认空时 `shape_meta()` 与改动前一致（存量部署不重建）；显式设值后集合配置带该键。

### S8 文档与回归用例

涉及文件：`docs/architecture/modules/store.md`、`libref.example.toml`、
`tests/integration/test_vector_contract.py`、`tests/integration/test_simvec_store.py`。

行为：store 模块文档补"一进程一根、被占用即失败"与"查询期参数不进形状"两条约束；
示例配置补三个新键并注明哪些改动会触发重建；
用例补多租户共库下的默认租户召回、按版本集合检索、跨进程占用报错。

验收：新增用例在 simvec 分支全绿，Qdrant 分支在服务可用时同结论。

## 变更影响面

* 默认租户检索在单租户库上结果不变（所有点的 `tenant_id` 都是 `default`，条件恒真），
  只是少了一层客户端筛选。
* 存量集合不因本次改动重建：`shape_identity` 只在显式配置新键时变化。
* 单进程部署不受根锁影响；并行跑 `libref vectors *` 与 `libref serve` 会明确失败，
  这是预期行为，替代原先的静默隔离。
* `crates/simvec` 的改动可独立回灌上游；其余改动只依赖其既有公开入口。

## 实施结果

按 S1–S8 全部落地，验证记录：

| 项 | 结果 |
|---|---|
| `crates/simvec` 单元与集成测试 | 全绿（`cargo test --release --features c_api`） |
| libref 单元测试 | 641 passed |
| libref 集成测试 | 485 passed, 31 skipped（skip 均为需要 Qdrant 服务或真实网络） |
| 默认租户召回 | 950 acme / 50 default：修复前放大取回 0/10，修复后 10/10，`count` 一次得 50 |
| 跨进程占用 | 第二个进程报 `already open by another process`，目录内无 `*.suspect-*` |
| 存量集合 | 新键都不设时 `vec_profile_shape` 与旧版逐字节一致 |

顺带确认：这些 simvec 集成用例在修复前**从未真正执行**——绑定目录按父级层数推导，
源码树与 site-packages 两种布局都指错，`simvec_available()` 恒为假，用例全被 skip。
这也解释了 D2/D4 这类与既有契约不一致的实现为何没被测试拦住。
