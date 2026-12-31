# 意图门控与条件化覆盖：三臂基准测试方案与实测结论

本文定义并完成假设 3 的三臂实验，同时记录随实验落地的基准框架补强与实测结论，不新增业务实现。设计依据见 `docs/plan/retrieval-mining-intent-gating.md`，基准总口径见 `docs/bench/design.md` 与 `docs/tests/param-calibration-benchmark-design.md`，旧机制标定基线见 `docs/archive/mining-weight-calibration.md`。

## 一、现状判断与数据前提

代码落地且三键全关：`usage_coverage_alpha=0`、`usage_expansion_budget=0`、`usage_intent_filters=false`。排序只保留查询锚定后的条件化覆盖（实体路径、含锚模式支持度归一、健康度封顶），无正文词面兜底；扩张候选在融合层受既有召回预算约束；参数/示例意图触发文档块过滤。判定结论只由真实模型产生，离线替身仅排粗错。

本地两份数据集的现状（只读核对结果）：

| 数据 | 规模与事实 | 对实验的意义 |
|---|---|---|
| `tests/e2e/bench/data/bench.db` | 24 夹具、121215 块；`seq_patterns 4806`、`api_clusters 8095`，但 `doc_api_links=0`、`doc_features=0` | 冻库为门禁基准，永不改写；无文档对齐边与派生特征，扩张和意图过滤在此库上无信号 |
| `tests/e2e/bench/data-calib/bench.db` | 冻库副本加文档侧 `usage` 挖掘与派生刷新；`seq_patterns 4955`、`api_clusters 8225`、`doc_api_links 197871`、`doc_features 245384`、88103 块带实体 | **三臂实验使用此副本**：条件化覆盖、扩张与意图过滤三路信号齐备 |

文档侧含序列模式的九个语料为 `httpx 7 / zod 78 / jsoup 2 / fiber 0 / vue 10 / pydantic 30 / FluentValidation 2 / Rocket 0 / gradle 20`；簇与链接覆盖更广（`Rocket/docs` 有 24 个簇、`fiber/docs` 有 5 万条链接但零模式，因此条件化覆盖为零、扩张仍可能有信号）。九个源码语料的 `usage` 挖掘为空，三臂在源码语料上的差值应恒为零，作门控与接线对照。

判定集 `tests/e2e/bench/judgments.json` 共 20 个键，其中 18 个与 `data/manifest.json` 的 9 文档 + 9 源码夹具匹配，另有两项历史遗留键不参与本次实验。按 `dev` / `test` 划分：`dev` 可答 460 条（`qualified 203`、`semantic 152`、`cjk 105`）、`absent 89`；`test` 可答 383 条。扫描默认只读 `dev` 半且排除 `absent`，门禁半只在选定默认值后用于复核。

环境与数据不入库：`.env` 已配置真实 `bge-m3` 嵌入端点与密钥，`real_settings` / `real_embedder` / `real_rerank` 读取该文件并启用真实精排；密钥只走环境，不进报告。`data-calib/` 整目录在 `.gitignore` 中忽略，与 `data/` 保持一致的本地目录形态；扫描与评测通过 `--manifest tests/e2e/bench/data/manifest.json` 读取冻库夹具身份映射，`calib.py` 的报告落到 `calib-report.json`，不再覆盖清单元数据。真实向量缓存放在忽略的 `outputs/` 下，通过 `--vector-cache` 复用。

## 二、三臂与对照口径

| 臂 | 配置覆盖（相对当前默认全关） | 作用 |
|---|---|---|
| A0 关闭 | 无（全零 / 关） | 基线，即现行默认排序 |
| A1 条件化覆盖 | `usage_coverage_alpha=<待扫值>`（主档 0.15，范围 0～1） | 单独评估查询锚定后的排序加分 |
| A2 覆盖 + 扩张 + 过滤 | A1 + `usage_expansion_budget=10` + `usage_intent_filters=true` | 评估三项信号组合的总收益 |

旧机制无条件混合对照臂已被设计决策否定并随代码删除（`freq_alpha` / `facet_alpha` 不保留兼容开关），不在代码中复活；与旧机制的对照引用 `docs/archive/mining-weight-calibration.md` 的历史实测结果，并说明机制与数据差异。

报告按以下维度分栏，不以合并均值裁决：`fused` 与 `fused_rerank` 分开；文档与源码语料分开；可答查询按 `qualified` / `semantic` / `cjk` 分开；`absent` 题只用于弃答与空结果观察。

## 三、框架实现

补强只改原模块，不新建并行框架：

1. `tests/e2e/bench/sweep.py`：新增 `--manifest`、`--variants`（JSON 变体表，用于阈值网格与子开关拆分）、`--split dev|test`、`--repeat N`（重复抖动）、`--diagnose`（逐语料/类型的查询锚点命中率与误锚样例）、`--vector-cache`。每行指标补齐 `empty_rate` 与 `in_pool`，配对差值补齐两者的 95% 区间与显著性，报告增加 `query types (docs)` 分栏；`--variants` 指定时跳过索引期分块变体。
2. `tests/e2e/bench/fakes.py`：`SqliteVecStore` 支持可选 pickle 向量缓存，签名覆盖模型名与全部向量行内容，数据或模型变化自动失效，避免每次扫描重编码约五万块。
3. `tests/e2e/bench/evaluate.py`：新增 `--manifest`、`--overrides`（JSON 设置覆盖，用于非默认臂的门禁半复核）与 `--vector-cache`。
4. `tests/e2e/bench/calib.py`：输出 `calib-report.json`，不再把校准报告写成 `manifest.json`。
5. `.gitignore`：忽略 `tests/e2e/bench/data-calib/` 整目录与 `*.db-shm` / `*.db-wal` / `*.db-journal`，移除原跟踪的 `data-calib/manifest.json`。
6. 集成改进（见 `docs/plan/mining-signal-integration-refinement.md`）：扩张改为在 `recall_budget` 内竞争槽位（全文至少保留一半）；意图过滤要求 API 锚 + cue 共现且过滤池不足 `limit` 时回退；`capped_alpha` 零复用健康度归零；三路信号共享查询作用域版本集合与一次读取的 API 词表；`DebugCollector.STAGES` 补齐 `expansion` / `filter`，`status` 补 `expansion_count` / `filter_survivors`；清理 `_facet_reusability` 与 `cluster_hit*`。

## 四、执行步骤与命令

### 0. 前置检查

核对 `tests/e2e/bench/gates.json` 的 `revisions` 与 `data/manifest.json` 的 24 条修订一致（已确认一致），记录提交标识、判定集版本、模型名与三键值；单条嵌入与重排连通性检查通过；只读抽查富化副本三表行数与九语料模式数。

### 1. 离线替身粗筛

```bash
uv run python -m tests.e2e.bench.sweep \
  --data tests/e2e/bench/data-calib \
  --manifest tests/e2e/bench/data/manifest.json \
  --group mining_weight --diagnose \
  --out tests/e2e/bench/outputs/mining-gating-offline
```

仅用于排除接线破坏基线，不用于裁决。

### 2. 真实模型三臂主实验（dev 裁决依据）

```bash
uv run python -m tests.e2e.bench.sweep \
  --data tests/e2e/bench/data-calib \
  --manifest tests/e2e/bench/data/manifest.json \
  --group mining_weight --real --diagnose \
  --vector-cache tests/e2e/bench/outputs/mining-gating-grid/bench-vectors.pkl \
  --out tests/e2e/bench/outputs/mining-gating-real
```

输出 `sweep.md` / `sweep.json` / `diagnostics.json`，只读 `dev`，配对重采样 2000 次（seed 7）给出 95% 区间。

### 3. 阈值敏感性曲线、噪声带与门禁半

- 变体文件 `outputs/mining-gating-grid/threshold-variants.json` 覆盖 `usage_coverage_alpha` ∈ {0.05, 0.15, 0.3, 0.6, 1.0}、扩张预算 ∈ {5, 10, 20} 与过滤器单独一臂，仅扫 9 个文档语料，用 `--variants` 执行。
- 噪声带：`--repeat 3` 对 A0 / A1 / A2 各连跑三次，取 `mrr_at_k` / `recall_at_k` / `empty_rate` 的组间最大抖动。
- 门禁半：`--split test` 在冻结判定集的 `test` 半上复核三臂配对差值；`evaluate.py --real --no-probes --gate-only --overrides <JSON>` 核对冻结门禁。

### 4. 接线与回归门禁

```bash
uv run pytest -q
uv run ruff check src tests librefctl/src
uv run ruff format --check src tests librefctl/src
uv run ty check
```

## 五、度量与判定规则

- **主指标**：`dev` 半 `MRR@5` 配对差值及其 95% 区间，按方法 × 语料类型分栏；`Recall@5`、`nDCG@5`、`empty_rate`、`in_pool`、`duplicate_rate` 作辅证。
- **门控正确性**：`semantic` / `cjk` 查询在 A1 上应无加成，源码语料三臂应完全一致；出现非零先查 `query_api_anchors` 的短名误锚，不把门控失效误读为增益。
- **扩张专项**：A2 相对 A0 / A1 的 `Recall@5` 与空结果率变化，附 `fused_order` 的池命中 `in_pool` 变化；与排序臂分开报告。
- **结局判定**：A1 下界 > 0 且超出噪声带 → 采纳条件化覆盖；A1 不优于 A0 → 移除排序接入，单独评估扩张与过滤；区间跨 0 或落噪声带 → 维持全关并记录「未观测到显著差异」。各语料最优与公共取值的差值表保留，合并均值只作观察。

## 六、实测结果与结论

真实模型（`bge-m3` 1024 维 + 同系列重排）执行结果落在忽略的 `tests/e2e/bench/outputs/mining-gating-*/`：

- **锚点诊断**：A1 下「无 API 锚 ⇒ 零加成」成立；`semantic` / `cjk` 中出现少量锚定命中来自短名碰撞或语义题面确含 API 名（例如 `vue` 的 `computed`、`gradle` 的 `with` / `id` / `version`），不是正文词面兜底。`fiber/docs` 与所有源码语料 API 名为空，条件化覆盖恒零。
- **三臂主实验（dev，18 语料 × `fused` / `fused_rerank`）**：A1（`coverage0.15`）在两方法上均 **0 项显著**；A2 首次运行暴露出 `pydantic/code` 空结果率 `+0.190`、ΔMRR `−0.119` 的退化。
- **实测暴露并修复的缺陷**：`usage_intent_filters` 原先只按查询字面触发，对没有 `doc_features` 的源码语料仍执行 facet 过滤，导致含 `example` / 参数措辞的源码查询被全部滤空。已在 `src/libref/services/docs/search.py` 增加作用域内派生特征存在性检查，并补集成测试 `test_usage_intent_filters_inert_without_doc_features`。修复后重跑三臂：`pydantic/code` 退化消失，仅剩 `pydantic/docs/fused` 的 ΔMRR `−0.041 [−0.093, −0.007]`。
- **阈值敏感性曲线（docs，9 语料，`fused`）**：`usage_coverage_alpha` 从 0.05 到 1.0 的平均 ΔMRR 单调微降（`+0.0013 → −0.0082`），无任何显著正收益；扩张预算 5 / 10 / 20 的平均 ΔMRR 在 `−0.0028 ~ −0.0010`，无显著项；意图过滤器单独一臂复现 `pydantic/docs` 的 `−0.041` 显著负收益。
- **噪声带**：三连跑最大抖动 MRR `0.0185`、recall `0.0278`。除上述过滤负收益外，所有臂间差值均落在噪声带内。
- **门禁半（test，docs，两方法）**：A1 平均 ΔMRR `−0.0008 / +0.0001`，A2 平均 ΔMRR `−0.0017 / −0.0008`，**0 项显著**，未在门禁半复现 dev 上的过滤退化。
- **冻结门禁复核**：`evaluate.py --real --no-probes --gate-only` 在 `data/bench.db` 上得到 7 项既有失败（`fiber/code` 弃答率、`vue/docs` 排序与弃答、`gradle/docs` 排序与召回），默认全关下与三臂无关；按 `docs/tests/real-param-calibration.md` 的口径用建议下限重测并人工修订门禁文件，不放宽口径。

### 集成改进后的复测

只读审计发现首轮「扩张无收益」是接线缺陷：扩张只捡 `recall_budget - len(fts_ids)` 的剩余全文槽位，255 条文档 dev 题中全文满载 207 条、扩张候选 46 条、实际注入仅 1 条。按 `docs/plan/mining-signal-integration-refinement.md` 修正后：

- 扩张注入数由 1 提升到 46；dev 文档 9 语料 `fused` 复测中 `expansion5 / 10 / 20` 平均 ΔMRR 为 `+0.0018 / +0.0037 / +0.0062`、平均 Δrecall `+0.0087`（20 档），方向一致为正但单语料无显著项，且落三次重复噪声带（MRR `0.0185`）内；门禁半 `expansion20` 平均 ΔMRR `+0.0035`、Δrecall `+0.0041`，无显著负收益。
- 意图过滤收敛为「API 锚 + cue」并加结果池下限后，dev 与门禁半均不再出现显著负收益，但平均 ΔMRR 仍为负（dev `−0.0027`）；条件化覆盖仍无正收益。
- 组合臂（A2）dev 平均 ΔMRR `+0.0027`、门禁半 `+0.0046`，噪声带内、无显著项，且负收益来源已消除。

**结论**：维持 `usage_coverage_alpha=0.0`、`usage_expansion_budget=0`、`usage_intent_filters=false` 全关默认；不把条件化覆盖接入排序，也不启用意图过滤。扩张接线修正后已具备可测的正确性并呈小幅正向趋势，但当前证据强度不足以设为默认；下一步应先提升文档侧挖掘与实体对齐的证据质量，并在更大判定集上验证扩张的召回收益。测试结果与历史旧机制基线共同说明：在当前挖掘信号密度与真实模型质量下，挖掘侧尚无可采纳的排序增益。

### 基准完整性补强（第二轮）

对基准本身做完整性审计后完成以下改造，结论口径不变、判定强度补齐：

1. per-query 行落盘 `expansion_count`、`filter_survivors`、池大小与单查询延迟，以及与变体无关的 `anchored` / `expansion_eligible` / `filter_triggered` 合格标记；sweep 按合格子集报锚定 ΔMRR、扩张 ΔRecall、过滤 ΔMRR，不再以全量均值稀释效应。配对差值增报最小可检出效应（MDD）与重采样 p 值；挖掘组主指标预注册为锚定 ΔMRR 与扩张 ΔRecall，经 Holm 校正并把重复抖动合成进总区间后才标主显著，效应未超出抖动带时标注“噪声内”，单语料“不显著”同时报告功效下限。
2. 池命中改为块级口径（`in_pool_block` 与池前 20 块），解除页面级近饱和；表格补 ΔnDCG；空结果率与重复率退为结构不变量绝对值，不再作效应比较；每行增报 per-query 延迟中位数。
3. 补测矩阵入默认变体表：precise 路过滤臂（自带 off 基线）、扩张的 `fused_rerank` 子肩、`limit=20` 对照臂、`thorough` 预设抽测；基线按 (组, limit, 语料, 方法) 切片配对。侧表探针改为在挖掘开启设置下测量并补 assembly 侧计数。
4. 冻构建纳入文档侧 usage 挖掘与派生刷新（派生为空即构建失败），挖掘信号随夹具修订版本化，`data-calib/` 降为刷新副本；`gates.json` 新增 `mining_floors`（九文档语料 fused 下限，取门禁半 off 实测减两查询松弛），真实模式下开启任一挖掘键的评测须守住该下限。
5. 离线矩阵验证：新变体表在校准副本上端到端跑通（precise/thorough/limit=20 均产出行），块级池命中在 off 臂为 0.73~0.94，解除了页面级 0.99 饱和；过滤触发子集在 dev 上接近空集，该 slice 的效应量级仍受判定集 cue 稀缺限制。

### 作用域贯通后复测（第三轮）

数据审计确认三臂不可测的主因是信号没有到达查询作用域：文档版本词表仅 0~64 个名、dev 过滤触发为 0 条。按 `docs/plan/mining-signal-scope-resolution.md` 贯通后：

- 挖掘读取经实体源绑定归并代码侧模式与簇，词表对源侧名称设链接/限定名护栏且置信链接名直接入词表；覆盖计分实体并入置信度 ≥0.6 的对齐名。每文档语料补 INT1/INT2 意图题（dev+test），18 条全部锚定并触发过滤。dev 文档子集由锚定 51 条升至 **166 条**、扩张合格 100 条、过滤触发 **12 条**（test 16 条），数据可测性成立。
- 真实模型 dev（docs，fused）：覆盖臂锚定子集平均 ΔMRR `−0.0077`、组合臂 `−0.0037`，无主显著；test 半覆盖臂 `+0.0045`、组合臂 `+0.0076`，仅 vue 一格主显著且与 dev 方向相反。两半合看仍无一致正收益，三键维持全关。
- 贯通读取的单查询开销已同步收敛：词表按服务实例以挖掘指纹缓存，模式/簇读取改为 SQL 锚点预过滤；gradle 离线调用 median 由 618ms 降至 325ms（含本地向量扫描）。

**结论不变**：维持三键全关。第三轮的贡献是证据强度——覆盖加分在合格样本放大一个量级后仍无一致收益，“信号没到”不再是解释空间；下一步若重启标定，先解决文档侧模式密度（片段语言扩围、逐 snippet 序列）而非再调排序权重。

### 文档侧密度修复后复测（第四轮）

按 `docs/plan/doc-side-pattern-density.md` 第一至三阶段修复文档侧模式生成：唯一尾名准入、部分解析样本入挖掘、页支持计分与自重复剔除、Vue SFC 脚本提取。校准库副本全量重摄取实测：目标调用池化约 +65%，样本 (≥2 调用) 752 → 1149，usage 模式 149 → 222 且自重复 34 → 0，fiber/Rocket 由零模式变为有模式。在该副本上以真实模型聚焦子集复测（3 臂 × fused × docs，dev/test 双半，repeat=1 故无重复抖动带，总区间即自助区间；产物 `tests/e2e/bench/outputs/density-run/{dev,test}/`，复测副本为临时副本、验证后已删除）：

- 资格计数与第三轮同量级：dev 文档子集锚定 166、扩张合格 104、过滤触发 12；test 为 136、79、16。
- dev 主指标无一显著：vue 覆盖锚定 ΔMRR −0.044、pydantic 组合臂 ΔRecall −0.077 / 锚定 −0.041（历史负效应原样重现）；httpx/fiber/Rocket/gradle/jsoup 五语料覆盖 Δ 恰为 0，模式集合仍不包含其被查询锚定的 API。
- test 仅 vue 覆盖臂主显著（+0.066，CI [+0.009, +0.123]）但与 dev 反号；pydantic 组合臂 ΔRecall −0.125、锚定 −0.074 仍为大负点估计；zod 组合臂转正（ΔMRR +0.043）未达主显著。

**结论不变**：维持三键全关。密度修复证明信号生成可做诚实，但采纳门槛是跨半一致的效应而非信号存在；当前阻塞已由信号密度转移到模式对锚点 API 的身份覆盖与跨语料一致性。重启采纳讨论前须先扩身份覆盖并要求全量主显著且跨语料方向一致。

### 判定集统一（第五轮基建变更）

dev/test 分半废除：检索判定集（1022 条）与文档特征判定集（282 条）均改为单一整集，扫描、门禁与诊断不再按半切分（`sweep --split`、loader 分栏校验、报告分栏表与 `test_*` 汇总键一并删除）。理由：被测对象是预注册机制臂而非拟合参数，不存在训练泄漏可防；分半把每语料锚定/过滤切片削到不可测规模（过滤触发每语料 1–3 条），且 test 半经四轮复测早已不是留出集。代价纪律不变：主指标预注册 + Holm，下限在整集测量上标定一次后冻结。

`gates.json` 的 `precise_floors` / `real_floors` / `mining_floors` / `absent_abstain_floors` 已在冻结库全量真实评测（`outputs/density-run/pooled-gate/`）上按同一松弛口径（`_suggested_floor`：实测 − max(0.05, 2/n)；弃答取各方法族最小值 −0.15）重标。复验中 gradle/code 的 zh→en 融合召回为 0、空结果率 1.0：定位为该次全量运行末尾免费 embedding 配额耗尽（429 重试使该语料融合延迟中位 1.4s → 5.4s，其余 17 语料与历史实测逐项一致、全文路同为全空则因中文查询无词面命中），非检索回归、亦非统一化引入。据此加固评测侧：行级记录 `vector_error`、聚合出 `vector_error_rate`，真实模式门禁遇降级测量直接失败，禁止在静默降级上标定下限。gradle/code 已在配额恢复后重测（`outputs/density-run/gradle-code-rerun.json`）：zh→en 融合召回回到 0.5/0.6，其 `real_floors` 按新鲜健康测量重标（融合/精排召回 0.700 → 下限 0.65），`cross_lingual_floors` 保持原值未动，合并复验零失败。重测同时暴露替身存储的线程亲和缺陷：多版本 fan-out 在工作线程用共享 sqlite 连接必抛错并被引擎降级吞掉（仅 global 作用域查询命中），已改为 `prepare` 时预建全部版本矩阵、搜索只读缓存；其余语料 floors 在该缺陷下以两条 global 行的降级测量标定，松弛已覆盖该量级；第六轮全量运行已在修复后重测验证（见下）。限流重试同步加固：429 类错误在重试预算外继续尝试直至累积等待达 120 秒（退避封顶 30 秒、Retry-After 为下限），分钟级配额窗口可被跨越，实测端点持续 429 时单次调用在 127 秒后才放弃。由此前各轮的 dev/test 双半叙述均为历史记录，不回写。

### 全量重生产与统一数据集复测（第六轮）

第五轮的 pooled 全量产物因 gradle/code 降级切片与 global 行的替身缺陷测量已被取代：冻结库全量真实评测重跑（`outputs/density-run/pooled-fresh/`，统一整集、线程亲和修复后）结果为门禁零失败、全语料 `vector_error_rate` 恒 0，gradle/code 在同一运行内健康（zh→en 融合召回 0.5、精排 0.6，全集召回 0.700）。既有 floors 在此干净测量下依然通过，故保留不重标。先前的 dev/test 双半 sweep 目录已删除（仅存历史叙述，不再产出）。

Mining 三臂在统一整集与密度修复版校准副本上复测（3 臂 × fused × docs，repeat=1；副本即 `tests/e2e/bench/data-density/`，按密度修复脚本全量重灌重建，usage 模式 222、自重复 0，产物 `outputs/density-run/mining-sweep/`）：

- 资格计数：九文档语料共锚定 318 条、过滤触发 29 条，密度与资格均在可测范围。
- 显著格仅三处且方向不一致：zod 组合臂锚定 ΔMRR +0.052（主显著，CI [+0.002, +0.115]，但过滤触发仅 4 条）；pydantic 组合臂 ΔRecall −0.100、扩张切片 −0.263（主显著负向），pydantic 覆盖臂整体 ΔMRR −0.016 显著负向。跨语料无方向一致性。

**结论不变**：维持三键全关。统一整集消除了分半的方向翻转伪迹后，证据形状未变——单语料正效应（zod）与可复现的语料负效应（pydantic）并存，未达到跨语料一致的采纳门槛。

### 集成方式重构后复测（第七轮）

第六轮的分析结论是失败模式在结构而非参数。集成按四项改造落地并复测（同一密度副本、统一整集、真实模型）：计分与扩张改为参数/示例意图门控（cue 判定，裸 `code` 不再算示例意图）；自动意图 facet 由硬过滤改为组装期软惩罚（显式调用方过滤不变）；覆盖证据统一为支持加权平均且簇不再计分，健康门改为随平均支持连续缩放；锚定要求裸尾名在词表内唯一（泛尾不得锚定），实体证据改为元数据实体全权 + 对齐链接按置信度加权。同时，文档语料 475 条应答题的意图已按 `docs/spec/doc-feature-judgments.md` 规范逐条人工标注并写入 `judgments.json` 的 `intent` 字段（parameter 7、example 21、reference 447），扫描新增意图切片（Δ意图MRR）与诊断分意图计数。

- 显著格为零：第六轮的 pydantic 两处主显著负效应与 zod 单点正效应均消失，各语料点估计近零。重构消除了结构性伤害，但当前判定集上机制近乎惰性。
- 锚定精度：唯一尾规则后池化锚定由 318 条降至 200 条（reference 类由先前约六成降至 172/447）；意图类查询中 20/28 条锚定，15 条 example 查询触发过滤，cue 判定对人工标注的查准/查全在锚定子集上成立。
- 意图切片仅 28 条（单语料 2–4 条），任何效应在此规模不可测；池化意图 ΔMRR 亦无显著。

**结论不变**：维持三键全关。第七轮的增益是机制卫生（无害、证据加权一致、意图边界诚实），不是效果证据。若再议采纳，先扩充人工意图判定集（每语料意图题达到可测规模）再在池化意图切片上要求跨语料一致的主显著正效应。

## 七、产物与归档


落盘 `sweep.md` / `sweep.json`、`diagnostics.json`、阈值曲线与噪声带数据、门禁半评测报告，以及设置快照（提交标识、模型名、夹具修订、判定集版本、三键值与参数覆盖）。判定集与门禁口径的修改必须人工复核写入；历史基线 `docs/archive/mining-weight-calibration.md` 仅作对照引用。
