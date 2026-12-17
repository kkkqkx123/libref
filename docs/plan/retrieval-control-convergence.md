# 检索控制入口收敛：前端入口补全与后端候选扩放

## 背景结论

对照前后端索引/检索参数控制现状，得出以下结论：

- 前端检索控制只有 `preset`（precise/balanced/thorough）、`limit`、范围与过滤参数；
  全部 40 个后端端点均有 UI 覆盖，但 `/search` 的 `debug=true` 诊断输出和
  RRF/rerank 权重调整没有任何前端入口。
- 后端 `preset` 是路由开关（precise 走纯 FTS 单路，其余走 HybridRetriever 融合），
  权重类参数（`rrf_k`、`rrf_w_fts`、`rrf_w_vec`、`freq_alpha` 等）只在配置文件层生效。
- Admin 在线可写字段白名单（`FRONTEND_WRITABLE_FIELDS`）仅含 `rerank_enabled`、
  `rerank_model` 等少数检索项，权重粒度与开关粒度不一致。

## 任务清单

### T1 后端：候选池随 limit 扩放

现状：`src/libref/store/retriever/engine.py` 中召回池已随 limit 扩放
（`recall_budget = max(candidate_multiplier × limit, rerank_candidate_limit)`），
但 `_apply_rerank` 的头部窗口为 `min(assemble_window, rerank_top_n)`
（默认 10）。当 `limit > rerank_top_n` 时，返回集中超出头部的部分来自未经
rerank 的原始 RRF 序，属于静默降级。

修改：rerank 头部窗口改为 `min(assemble_window, max(rerank_top_n, limit))`，
使任何合法 limit 内的结果都经过 rerank；`limit ≤ rerank_top_n` 时成本不变。

### T2 后端：扩充 FRONTEND_WRITABLE_FIELDS

修改 `src/libref/config_defaults.py`，将以下字段加入白名单：

- `rrf_w_fts`、`rrf_w_vec`（融合权重，排查检索质量最常调）
- `rerank_candidate_limit`、`rerank_top_n`（已有 `top_n ≤ candidate_limit` 校验，
  `update_frontend_config` 走完整校验路径，安全）
- `freq_alpha`（频率重排强度）

不做：`rrf_k` 等改变检索语义结构的项目保持配置文件级。

### T3 配置：example.toml 注释

在 `libref.example.toml` 的 `[retrieval]` 段补充注释，说明 preset 的语义：
preset 只切换检索路由（precise=纯 FTS；balanced/thorough=混合召回，
thorough 强制窗口扩展），不覆盖 rrf/rerank/alpha 权重；权重对本节配置全局生效。

### T4 前端：SearchView 检索诊断

在 `webui/src/views/SearchView.vue` 增加 debug 开关：

- 请求 `/search` 时附带 `debug=true`（仅开关打开时）；
- 展示返回的诊断字段：`fts_count`、`vec_count`、`fused_order`、
  `rerank_applied`、`degraded`、`reasons`、`cross_lingual`；
- 默认关闭，不改变现有请求语义。

### T5 验证

`uv run pytest`、`uv run ruff check`、`uv run ruff format --check`、`uv run ty check`；
触及检索逻辑，engine 扩放行为补最小单测。
