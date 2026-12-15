# 挖掘加权标定结论（freq_alpha / facet_alpha）

> 时间：2026-12-15（UTC）。结论由真实项目基准实测产生，合成小数据集只验接线，不做依据。
> 复现命令见篇末。检索语义见 `docs/architecture/modules/store.md`，基准设计见 `docs/bench/design.md`。

## 一、作用回顾

`store/retriever/assembly.py` 在融合（或精排）之后、排序之前做唯一进排序的挖掘加成：

`final = base × (1 + alpha×bonus + facet_gate×facet_bonus)`，其中 `bonus` 为版本内归一化最大模式支持度命中（`0..1`），`facet_bonus` 为实参形态归一权重命中（`0..1`）；两者经 `capped_alpha` 按语料复用度健康门控，弱信号时压到 `0.02`。`freq_alpha` 默认 `0.15`，`facet_alpha` 默认 `0.05`，均为未标定默认值。

## 二、数据来源

`tests/e2e/bench/data/bench.db` 已按当前 schema 原位置完整重建（24 夹具，121215 文档，`manifest built 2026-12-15`）。文档版 `usage` 挖掘在校准副本上用生产路径补齐（片段摄取 + `mine_patterns(profile=usage)` + 派生刷新），冻库本身不动；模式数：`httpx 7 / zod 78 / jsoup 2 / fiber 0 / vue 10 / pydantic 30 / FV 2 / Rocket 0 / gradle 20`。`fiber/Rocket` 无重复序列属正常零信号。代码版 `usage` 按设计为空（实现源不进默认档），其检索不受加权影响，由跨库全局查询一节验证。

重建中修复三个阻塞性缺陷（详见 §五）。

## 三、离线替身扫描结论（`--group mining_weight`，`fused`）

词袋伪向量与 BM25 高度同源，融合几乎无损——按 `docs/bench/design.md` 盲区第 3 条，该模式不能裁决聚合类结论，只能排除“加权破坏基线”的粗大问题。

* 默认与全零基线在 18 个语料上全部不显著，最大 |ΔMRR| 仅 0.019。
* `freq 0.3` 在 `jsoup/docs` 上 ΔMRR −0.076 显著为负；`facet 0.15` 在 `vue/docs` 上 ΔMRR −0.038 显著为负；其余不显著。
* 代码语料全部 Δ=0（`usage` 为空，门控正确），唯一波动来自跨库全局查询命中文档版信号，已验证同设置重复跑逐位一致，排除非确定性。

方向：调大任一系数在某语料上显著变差，从未显著变好。

## 四、真实模型扫描结论（`--real`，`bge-m3` + `bge-reranker-v2-m3`）

扫描对象：`--group mining_weight` 六变体 × 18 语料 × `fused`，`dev` 划分，配对重采样 95% 区间；向量为真实 `bge-m3` 全量编码（58676 块），报告见 `tests/e2e/bench/outputs/retrieval-bench/sweep-mining-weight-real.{md,json}`。默认档绝对水平（`dev`，`fused`，MRR@5）：`httpx/docs 0.884 / zod 0.812 / jsoup 0.744 / fiber 0.590 / vue 0.692 / pydantic 0.786 / FV 0.929 / Rocket 0.738 / gradle 0.484`。

* 全零基线 vs 默认：9 个文档语料全部不显著，但方向一致偏向基线（ΔMRR +0.004 ~ +0.071，`httpx +0.058 / vue +0.071` 的区间下界恰触零）。
* `freq 0.3`：`jsoup/docs` ΔMRR **−0.111 [−0.199,−0.031] 显著为负**，其余不显著（多为轻微负向）。
* `facet 0.15`：全部不显著（离线替身下 `vue/docs` 的显著负向在真实向量下消失，为 −0.032 不显著）。
* 代码语料全部 Δ≈0（`usage` 为空，门控正确）；个别波动来自跨库全局查询命中文档版信号，已验证同设置重复跑逐位一致。

结论：保持 `freq_alpha=0.15、facet_alpha=0.05`，禁止上调（上调在 `jsoup` 上已证伪）。下调（乃至关闭）有方向性 hint 但无一显著，不予采纳；待判定集扩大与 `fused_rerank` 真实重排扫描后再议。

## 五、重建中修复的缺陷

1. `astminer/grouping.py`：组 ID 按限定名生成，同一文件内重复声明（如多个 `@click.option` 修饰器）共用一组 ID，触发 `uq_documents_page_chunk` 唯一冲突致重建失败。改为实例唯一（文件内排序号后缀），确定性不变。
2. `astminer/source_chunk.py`：无成员组的主体块与文件头上下文块共用 `::header::lane::0` 块 ID 而冲突。主体改用 `header_qual` 命名，附带使 `exact_entities` 块真正带上所属实体（原来实体名单为空）。
3. `mining/doc_alignment.py:cover_patterns`：每模式×每块重复全文本分词（`zod/code` 一次挖掘 940 万次分词调用），`mine_patterns` 在 `zod/code` 上 117 秒。改为每块分词一次复用，降至 9.5 秒，结果不变。

另修一个预存测试错误：`test_multi_version_fanout_capped` 断言并发扇出的逐版本调用顺序（线程调度顺序，本不可断言），改为断言被扇出的版本集合（语义不变：最新版本在截断上限内）。

## 六、附带发现（未改，待办）

* `facet` 门控复用 `pattern` 的健康度：`freq=0` 时 `facet_gate` 被压到地板，`facet` 无法独立标定。标定时须带 `freq>0` 载体；长远应给 `facet` 独立健康信号或明确文档化。
* 金丝雀（`test_graph_query_real`、`test_graph_query_derived`）：钉死绝对行号与版本 ID，重建即过期。已按各自契约加过期门（实现“过期则跳过、不误报回归”），原 Nov-30 派生库因早于当前 schema 已不可用（缺 `call_reviews` / `seq_patterns.pattern_hash` 非空约束），`tools/build_graph_gold_db.py` 在新库上又被实现档挖掘的文档派生行挡住（`doc_consistency` 在源版本已有行）。金丝雀重著（含构建器对实现档文档行的合并规则）是手工工作，不在本轮内。
* `.env.example` 中 `LIBREF_RRF_W_VEC=0.5` 与 `config.py` 默认 `1.0` 不一致，且仍使用旧名 `LIBREF_CLUSTER_ALPHA`（现为 `facet_alpha`）。模板与配置源需一次对齐。

## 复现

```bash
uv run python -m tests.e2e.bench.build --out tests/e2e/bench/data
uv run python -m tests.e2e.bench.sweep --group mining_weight --data <calib-dir> [--real]
uv run pytest tests/integration/test_mining_weight_calibration.py -q  # 仅接线
```
