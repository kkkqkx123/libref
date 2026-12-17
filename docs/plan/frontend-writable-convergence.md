# 前端可写配置收敛：镜像同步与权重护栏

## 背景结论

对照配置体系与前后端参数控制现状，检索控制入口收敛（`retrieval-control-convergence.md`
T1–T5）已完成后，仍有三处镜像缺口与一处护栏缺失：

- `docs/features/configuration.md` 生效规则一节仍写「12 项运行时开关」可前端修改，
  实际 `FRONTEND_WRITABLE_FIELDS` 已含 31 项（含新增的 5 个检索权重）。
- Web 前端 mock 管理端点（`webui/src/mock/handlers/admin.ts`）的写入白名单停留在
  27 项，缺 5 个新权重字段，mock 与后端行为不一致。
- 新开放的 `rrf_w_fts`、`rrf_w_vec`、`freq_alpha`、`rerank_candidate_limit`、
  `rerank_top_n` 属于检索质量标定权重，前端写入无范围护栏；后端
  `update_frontend_config` 只走 pydantic 类型校验，非法值（负数、超界）可写入
  配置文件并立即生效，污染全局检索质量基线。

## 任务清单

### T1 文档：configuration.md 可写字段同步

更新 `docs/features/configuration.md` 生效规则中前端设置一节：将「12 项运行时
开关」改为完整可写集合描述（运行时开关 + 检索权重 + 端点/模型 + 映射/列表共
31 项），并说明检索权重写入走范围校验。

### T2 后端：检索权重范围护栏

在 `src/libref/services/infra/config_admin.py` 的 `update_frontend_config` 中为
5 个新可写权重增加取值校验：

- `rrf_w_fts`、`rrf_w_vec`：非负浮点，上限 100（RRF 权重语义）。
- `freq_alpha`：0 与 1 之间（含边界）。
- `rerank_candidate_limit`、`rerank_top_n`：正整数。

校验失败抛 `ValueError`，与现有白名单拒绝路径一致；合并后整体 pydantic 校验
与落盘行为不变。

### T3 前端 mock：白名单补齐

`webui/src/mock/handlers/admin.ts` 的 `PUT /admin/config` 白名单加入 5 个权重
字段，并对同组字段做与 T2 等价的粗校验（负数/越界拒绝），保持 mock 与后端
契约一致。

### T4 测试

- `tests/unit/test_config.py`（或就近集成测试）：权重范围校验的接受与拒绝路径。
- 前端 `AdminView.spec.ts` 如已覆盖权重写入则随 T3 回归；未覆盖不新增长尾用例。

### T5 验证

`uv run pytest`、`uv run ruff check src tests librefctl/src`、
`uv run ruff format --check src tests librefctl/src`、`uv run ty check`。

## 不做

- `[retrieval]` 分节重排（49 项按生命周期拆分）：属于纯结构调整，收益低于
  全镜像同步成本（配置测试、`docs/app/config.md`、示例模板、环境变量名），
  推迟到下一次配置面重构时一并处理。
- `rrf_k` 等改变检索语义结构的项保持配置文件级，不开放前端写入。
