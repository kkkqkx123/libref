# 检索中挖掘信号的接入改造：意图门控与条件化覆盖

> 状态：已实现并随本批提交；`usage_coverage_alpha=0`、
> `usage_expansion_budget=0`、`usage_intent_filters=false` 全关，待假设 3 三臂实验
> 裁决后再定默认值与默认开关（当前进度见文末）。
> 依据：2026-12-15 真实模型标定（`docs/archive/mining-weight-calibration.md`）与
> 机制逻辑诊断。改造对象：`store/retriever/assembly.py`、`store/retriever/features.py`、
> `store/retriever/engine.py`、`mining/scoring.py`、`services/docs/search.py` 的
> 挖掘接入链路，以及配置与文档镜像。

## 一、现状与问题诊断

改造前现状：装配层在融合（或精排）之后做唯一进排序的挖掘加成
`final = base × (1 + freq_alpha×bonus + facet_gate×facet_bonus)`。其中 bonus 为
"块提及的模式成员的最大支持度"（版本内天花板归一），facet_bonus 为"块提及的
callee 的调用流行度"；正文路径用词面正则匹配 API 名兜底。查询仅通过候选集实体
并集间接参与，块级打分本身与查询意图无关。

诊断（机制层面，与标定证据互相印证）：

1. 两条信号都是**块侧流行度先验**："块提到高频 API"与"该块回答了本次查询"
   在逻辑上正交；流行度本身不构成相关性证据。
2. 无实体名单的文档块走正文词面匹配，与 BM25 的词面命中**同源**，属于双重
   计数而非增量信息。
3. 真正有区分力的信息——模式的成员构成（某 API 的典型搭档）、簇关系、调用
   顺序、实参形态——要么只被当流行度用（成员集合的交集），要么根本没进排序
   （顺序、形态、guard）。`pattern_contains_all` 这类"模式是否覆盖查询请求 API"
   的口径已存在，但只在挖掘读模型使用。
4. 标定证据：默认权重相对全零基线在 9 个文档语料全部不显著且方向一致偏向
   基线（ΔMRR +0.004 ~ +0.071）；freq=0.3 在词法已精确的 jsoup/docs 上显著为负
   （−0.111 [−0.199,−0.031]）——高频页被顶前正是流行度先验的预期副作用。

## 二、设计决策

**D1 移除无条件流行度混合。** 从排序公式中删除 freq_alpha 流行度 bonus 与
facet_alpha 加分项；`freq_alpha` / `facet_alpha` 两个配置键随实现一并移除，
不留兼容开关。旧名 `LIBREF_CLUSTER_ALPHA` 在当前 `.env.example` 中已不存在，
无需再对齐。非排序消费方（不可引用提示、模式洞察、关系图边、文档覆盖/一致性、
标签归纳、结果注释）不受影响。

实现调整：`capped_alpha` 仅作为查询锚定后的健康门控保留；语料无含锚模式时
天花板为零，加分自然归零。独立 facet 健康信号 `_facet_reusability` 保留为
诊断函数，不再参与排序。

**D2 查询意图门控。** 从查询词面抽取 API 锚（复用 `content_idents`/`name_hit`
口径，查询在装配层已可得）。实现上锚点只对当前版本已挖掘 API 名单（序列模式
成员与簇成员）做词面匹配，避免普通查询词被误判为 API；短名命中沿用既有
`name_hit` 边界口径。无 API 锚的纯语义查询：挖掘信号全部关闭（归零，
不再保留 0.02 下限残留）——语义搜索不应关心块本身的使用频率。

**D3 条件化覆盖打分（唯一保留的排序加分）。** 查询锚定 API 后，bonus 改为
块对"包含查询 API 的模式/簇"的覆盖程度（`pattern_contains_all` 口径：查询 API
须为模式成员，块覆盖模式成员计分），实体路径唯一；**删除正文词面兜底路径**
（与 BM25 同源）。归一天花板取"含查询 API 的模式集合"的最大支持度，口径在
单次查询内固定。健康门控保留（语料无用法数据时关闭），facet 独立健康信号
保留作为未来判据。暂定配置键 `usage_coverage_alpha`，默认 0，实验裁决后再定
默认开启值。

实现调整：`api_clusters` 表无 support 列，簇仅作为覆盖载体（成员数至少 2、
含查询锚），与含锚模式共用同一支持度天花板；没有含锚模式时不产生加分，簇的
主要信息增量放在 D4 的召回扩张。块侧证据只取 `documents.metadata.entities`
对齐实体。

**D4 召回扩张。** 查询 API 的模式同伴与簇成员作为扩张候选进入融合召回
（受既有候选预算约束）。这是挖掘信息唯一可能在 recall 上产生真增益的接入点；
暂定配置键 `usage_expansion_budget`（默认 0，随实验裁决）。

实现调整：`services/docs/search.py` 按当前版本范围与租户计算扩张文档 id，
交给 `HybridRetriever.search_async` 在 RRF 融合处注入，数量按既有召回预算的
剩余空位封顶；`fts_count`/`vec_count` 仍只统计原始两路，调试输出单列
`expansion` 阶段。`precise` 预设为纯 FTS 路径，不做扩张。

**D5 facet 降级为过滤项。** 实参形态不再进打分；"参数/示例"类意图自动触发
`filter_by_doc_facets` 的 block_type / code_ratio 过滤，deprecated 过滤保持。
暂定配置键 `usage_intent_filters`（默认关）。

实现调整：`filter_by_doc_facets` 扩展为支持多个 `block_type` 与 `min_code_ratio`，
两类内容条件取并集，再与 `exclude_deprecated` / `aligned_only` 取交集；调用方
显式传入的过滤参数优先于自动推断，精确与混合两路均由 `services/docs/search.py`
统一触发。

**D6 配置与文档镜像同批修改。** `config_defaults`、`libref.example.toml`、
`.env.example`、`docs/app/config.md`、`docs/app/mcp.md`、
`docs/architecture/modules/store.md`、`docs/architecture/tech-stack.md` 中
freq/facet 相关条目随实现在同一变更内更新；另同步了文档特征、基准设计与
前端配置镜像（已随本批完成）。

## 三、否决的备选

- 缩小 alpha 保留流行度混合：与标定方向性证据矛盾（方向一致偏向关闭），
  否决。
- 维持现状、等更大判定集再议：双重计数的机制缺陷不随样本量消失，否决。
- 只做意图过滤、完全不做条件化打分：丢掉唯一有逻辑依据的排序信号（模式
  覆盖度），否决。

## 四、验证方案（假设 3 三臂）

- 三臂：关闭（全零）、意图门控 + 条件化覆盖（`usage_coverage_alpha`）、
  条件化覆盖 + 召回扩张 + 意图过滤（含两个子开关）。旧机制无条件混合对照臂
  与 D1 删除配置键且不保留兼容开关的要求冲突：现行 `sweep.py` 的 mining_weight
  组已按上述三臂接线，若要与旧机制对照，只能引用历史基线结果，不在代码中
  复活旧公式。可选附加下调档；上调档已被证伪，不再扫描。
- 条件：fused 与 fused_rerank × 文档 / 源码语料分开报告，dev 划分，按查询
  配对重采样 95% 区间；扩张臂另报 recall@k 与空结果率变化。
- 判定：条件化臂相对关闭臂区间下界 >0 → 把 `usage_coverage_alpha` 提为默认
  开启值；条件化臂不优于关闭臂 → 进一步移除排序接入，仅保留扩张与过滤
  （单独评估）；区间跨 0 → 维持全关并记录"未观测到显著差异"。任一结局给出
  阈值敏感性曲线。验收线沿用 `gates.json`。

## 五、影响面与配套修改

- 代码：`store/retriever/assembly.py`（打分式与门控）、`store/retriever/features.py`
  （查询锚抽取、模式/簇查询、扩张候选与文档特征过滤）、`store/retriever/engine.py`
  （融合层扩张注入与预算约束）、`mining/scoring.py`（bonus 函数替换）、
  `services/docs/search.py`（意图过滤触发与扩张候选计算）、`config.py` /
  `config_defaults.py` / `services/infra/config_admin.py` 与 webui mock 配置镜像。
- 测试：`tests/integration/test_retriever.py`（零值 noop / 语义门控 / 注释用例）、
  `tests/unit/test_param_calibration.py`、`tests/unit/test_config.py`、
  `tests/integration/test_mining_weight_calibration.py`（接线改为新配置键，补扩张
  与意图过滤用例）；`tests/e2e/bench/sweep.py` 的 mining_weight 组改为三臂。
- 已知连带：`.env.example` 的 `LIBREF_RRF_W_VEC=0.5` 与旧名
  `LIBREF_CLUSTER_ALPHA` 在现树中已分别对齐为 1.0 与移除，本批只替换
  freq/facet 条目。

## 六、开放问题

- 纯语义转述查询（不含 API 名）的意图识别：嵌入方式抽 API 提及留待后续，
  先只做词面锚。
- 召回扩张与多版本扇出、候选预算的交互。
- 条件化打分在精排分尺度（fused_rerank）下的相对杠杆需在实验中确认。

## 七、当前进度（随本批提交）

- **已完成**：D1～D6 的代码实现、配置键替换与全部配置/架构文档镜像；无兼容
  开关、无旧数据迁移。默认全关，因此不启用时排序结果退化为纯 RRF 融合与
  精排，生产行为确定且可复现。
- **新增验证**：锚点抽取与条件化覆盖纯函数测试、语义查询零加成门控、无含锚
  模式零加成、扩张候选注入、参数/示例意图自动过滤、前端配置写入范围校验，
  以及三臂 sweep 接线。全量检查已通过（ruff check / format、ty check、pytest）。
- **待实验裁决**：三臂 bench 在真实模型与 dev 划分上跑出配对重采样区间后，
  再决定 `usage_coverage_alpha` 的默认值、`usage_expansion_budget` 与
  `usage_intent_filters` 是否默认开启；开放问题中的纯语义转述识别、多版本扇出
  交互与精排尺度杠杆随该实验一并评估。
