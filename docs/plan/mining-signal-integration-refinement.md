# 挖掘信号检索集成改进设计

本文基于 `docs/tests/mining-intent-gating-benchmark.md` 的真实模型实测，定义当前集成方式的修正方案与落地顺序。只改原有模块，不新建并行模块，不恢复已删除的旧加权机制，不新增兼容开关。

## 一、实测依据

真实模型三臂与阈值曲线表明：条件化覆盖在 dev 与门禁半均无显著正收益，意图过滤在 `pydantic/docs` 造成显著负收益（ΔMRR −0.041），扩张无显著变化。但进一步只读审计发现「扩张无变化」并非信号无效，而是接线缺陷：

- 扩张槽位取 `recall_budget - len(fts_ids)`，而全文召回本身取满 `recall_budget`。在 255 条文档 dev 可答题上，全文满载 207 条、扩张产生候选 46 条，实际注入仅 1 条。
- 意图过滤只按 `code` / `usage` / `参数` / `用法` 等宽 cue 触发，不要求 API 锚，与「无锚则挖掘信号归零」不一致；过滤后也没有最小结果池保护，曾导致源码语料空结果率 `+0.190`。
- `capped_alpha` 在复用健康度为 0 时仍保留 `0.02` 下限，无模式支持时簇覆盖仍可产生残差加成。
- 条件化覆盖的版本作用域取融合结果里的实际版本，扩张与过滤取查询作用域，多版本场景不统一；API 词表在评分与扩张中重复全表读取；`DebugCollector.STAGES` 漏掉 `expansion`，导致已记录的扩张阶段被静默丢弃；`_facet_reusability` 与 `cluster_hit*` 为死代码。

## 二、改进顺序

### 1. 扩张在既有召回预算内竞争槽位

`HybridRetriever.search_async` 为扩张预留不超过一半 `recall_budget` 的预算，剩余槽位留给全文召回；合并后的 `recall_ids` 仍不超过 `recall_budget`。原始 `fts_ids` 保持不变，`fts_count` 与 `debug.fts` 继续反映真实全文召回，`debug.expansion` 反映实际注入的扩张条目。这样扩张预算 5 / 10 / 20 能产生可区分的真实扫描，且全文召回始终占多数。

### 2. 意图过滤收敛到锚定意图并加结果池下限

`_apply_usage_intent` 同时要求「查询命中挖掘 API 锚」与 cue 词，与其余两路信号共享同一门控与同一份 API 词表。由服务层判断是否因自动意图而改变了过滤条件：仅自动意图启用时传最小结果池下限给检索器；若过滤后存活数低于该下限且过滤前候选足够，退回过滤前列表。调用方显式传入的过滤条件不受此回退影响。`search_docs` 的精确路沿用同一门控与回退口径。

### 3. 弱信号归零、作用域与词表统一

去掉 `capped_alpha` 的 `0.02` 下限：复用健康度为零时直接返回零。`services/docs/answer.py` 以 `gate <= 0.02` 判空，行为保持一致。三路信号统一使用查询作用域的版本集合与一次读取的 API 词表，避免多版本混用与重复扫表；删除 `_facet_reusability` 和未使用的 `cluster_hit*`。

### 4. 可观测性补强

把 `expansion` 与 `filter` 加入 `DebugCollector.STAGES`，使扩张与过滤阶段快照真正随 debug 输出；检索状态补充扩张注入数与过滤存活数，便于从单次查询定位接线问题而不依赖 sweep 差值反推。

## 三、保持原有设计的部分

三键默认仍全关；无正文词面兜底；精确路不接扩张；排序加分仍为条件化覆盖的乘法形式；旧 `freq_alpha` / `facet_alpha` 不恢复。若重测后扩张单独带来显著召回收益且不损排序，可只评估开启扩张；若意图过滤仍为负收益，按无兼容开关原则直接移除该触发逻辑。

## 四、验证口径

- 单元与集成层：锁定扩张预算竞争下的 `recall_budget` 不变量、锚定+回退后的意图过滤、零健康度归零、词表共享与 debug 阶段输出。
- 真实模型层：复用 `tests/e2e/bench/outputs/mining-gating-grid/bench-vectors.pkl` 向量缓存，以 `sweep.py --variants` 重跑 off / 条件化覆盖 / 扩张 / 过滤 / 组合子臂，按 dev 配对 95% 区间与三次重复噪声带判定，门禁半复核，结论写回 `docs/tests/mining-intent-gating-benchmark.md`。

## 五、落地状态

四项修改已按顺序落地于原有模块：`engine.py` 的扩张预算竞争与结果池下限、`services/docs/search.py` 的锚定意图门控与精确路回退、`assembly.py` 与 `features.py` 的作用域/词表统一及死代码清理、`scoring.py` 的零健康度归零、`debug.py` / `fusion.py` 的阶段与状态补强。只读审计显示扩张注入从 255 条文档 dev 题中的 1 条提升到 46 条；真实模型复测中扩张呈正向但落噪声带内，意图过滤不再出现显著负收益，三键维持全关。

基准侧完整性随即补齐（见 `docs/tests/mining-intent-gating-benchmark.md` 第二轮补强）：per-query 机制字段与合格子集分层、MDD 与 Holm 主指标判定、块级池命中、补测矩阵（precise 过滤臂/limit=20/thorough）、延迟中位数，冻构建纳入文档侧挖掘信号且 `gates.json` 新增挖掘下限。
