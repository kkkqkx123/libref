# 前端与后端集成完整性核查

> 范围：`webui/` 对 `src/libref/web/` 当前能力的消费完整性。核查以路由注册、
> OpenAPI 形状、前端实际 `api()` 调用和页面字段为事实依据，不重复已有页面功能说明。
> 结论：主链路已接通，但前端尚未覆盖当前后端的全部读取能力；契约基线已过期，
> 不能据此认为集成完整。

## 1. 核查基线

- 后端路由：`src/libref/web/app.py` 注册 9 组路由，离线导出为 47 条路径。
- 前端调用：`webui/src/` 对 40 条路径有直接 `api()` 调用，7 条后端路径未调用。
- 契约产物：`webui/openapi.snapshot.json` 仍是 43 条路径的旧快照；
  `webui/src/api/schema.d.ts` 由旧快照生成，`webui/src/api/types.ts` 的部分行类型还是手写子集。
- 核查方法：用 `tools/export_openapi.py` 离线生成当前文档，与入库快照逐路径、逐 schema 对比；
  再逐页核对请求参数、响应字段和视图分支。当前导出可执行，比较结果见 §2。

## 2. 契约基线问题（先于页面改动）

### 2.1 快照过期（已修复）

当前后端相对入库快照新增三条路径：

| 新增路径 | 用途 |
|---|---|
| `GET /mining-diagnostics` | 挖掘质量诊断，返回解析分布、解析种类、置信分布、宏覆盖等 |
| `POST /repo-source-register` | 将探查后的仓库选择固化为语料源 |
| `POST /doc-source-register` | 将探查后的文档页面固化为文档代码块语料源 |

同时新增/变更了一批 schema 字段：`AnswerResponse.debug`、`SearchResponse.debug`、
`GraphResponse.debug`、`PatternRow.weighted_support`、`DocProbeResponse.code_stats`、
`RepoProbeResponse` 的候选目录/语言/角色/目标命中字段、`MineJobParams.source_roles`、
`macro_policy`、`PatternFacetMetricsInsightResponse`、`FacetMetricsRow` 等。
旧快照没有这些内容，`npm run check:api` 会失败，`vue-tsc` 也无法提示相关漂移。

处理原则：不做快照兼容，直接重生成快照与 `schema.d.ts`；再按新生成的类型补齐
`src/api/types.ts` 的行联合类型。生成后 `npm run check` 必须重新全绿。

### 2.2 `/pattern-insight?view=diagnostics` 核查时不可用（已修复）

后端 `PatternInsightQuery.view` 已声明 `diagnostics`，服务层也会返回诊断对象，
但 `PatternInsightResult` 的响应联合中没有对应的诊断响应模型
（`src/libref/web/api.py` 的 `PatternInsightResult`）。实测该视图返回 500，
不是前端参数问题。

因此前端接入 `diagnostics` 之前，后端必须先补一个与诊断对象一致的响应模型，
并把它加入响应联合。该修复属于本次前端改造的前置条件；否则前端只能接其他 12 个视图。

### 2.3 契约测试覆盖面不足

`tests/integration/test_openapi_contract.py` 的固定路径清单只覆盖少量路由，
新增的 `/mining-diagnostics`、两个 source-register 路径和新增视图不会因缺少响应模型而被拦住。
重生成契约时应把这三条路径和 `pattern-insight` 新增视图纳入契约测试，
避免“路由存在但 OpenAPI 不可用”再次出现。

## 3. 端点覆盖矩阵

### 3.1 完全未调用

| 端点 | 现状 | 判断 |
|---|---|---|
| `GET /graph` | 无页面、无路由、无词条、无客户端类型别名 | **P1 实质缺口**，是当前后端有完整语义但前端完全没有入口的能力 |
| `GET /mining-diagnostics` | 只在后端与 CLI/MCP 可用 | **P2**，适合放在模式页的高级诊断区 |
| `POST /repo-source-register` | 无前端入口 | **P2/P3**，需要先明确网页端是否承接语料源登记 |
| `POST /doc-source-register` | 无前端入口 | **P2/P3**，同上 |
| `GET /index-requests/{request_id}` | 申请列表直接用列表项字段，无详情请求 | **P3**，列表项已含参数、状态、作业号、错误，详情不是主流程必需 |
| `GET /link-stats` | 既有计划明确列为延后项 | **P3**，保留延后结论，不视为本轮完整性缺陷 |
| `POST/DELETE /admin/principals/{principal_id}/keys` | 只能吊销单条 Key，不能给既有主体追加或批量吊销 | **P2**，管理页的凭据轮换能力不完整 |

`/search`、`/answer`、`/graph` 的 `debug` 参数只对平台主体开放，
前端不暴露调试开关可以视为产品取舍，不列为缺口；但生成类型应包含该字段。

### 3.2 已调用但参数或响应字段不完整

| 端点 | 前端缺失 | 影响 |
|---|---|---|
| `GET /pattern-insight` | 只接 7/13 个视图：缺 `diagnostics`、`facets`、`facet_metrics`、`feature_summary`、`cluster_labels`、`drift`；缺 `ordered`、`api`、`value`、`profile`、`facet`、`compare_profile`、`min_support`、`max_support`、`min_len`、`max_len`、`exclude`、`file`、`confidence`、`min_hits`、`category`、`workflow`、`order_by_support`、`min_calls`、`min_scopes` | 模式页只能看基础列表；带来源过滤、形态筛选、漂移对比、标签/聚类标签/特征摘要的完整能力不可达 |
| `GET /api-insight` | 缺 `profile`、`include_ambiguous`、`resolve_kinds`、`relation_kinds`、`min_args`、`max_args` | 无法按挖掘档案、解析来源、调用形态和实参数量筛选 |
| `GET /symbol-insight` | 缺 `resolve` 视图；缺 `profile` | 只能按精确/文件/子节点/签名查看，不能用查询文本做解析诊断 |
| `GET /call-insight` | 缺 `relation_kinds`、`profile` | 无法放行宏调用等特定调用形态，也不能切换挖掘档案 |
| `GET /import-insight` | 缺 `profile` | 同上 |
| `GET /doc-insight` | 缺 `profile` | 无法查看非默认挖掘档案的文档洞察 |
| `GET /mining-health` | 缺 `profile` | 模式页健康区固定读默认档案 |
| `GET /repo-deps` | 缺 `dep_ecosystem` | 依赖表只能按库生态过滤，不能按依赖生态二次筛选 |
| `GET /search` | 未展示 `cross_lingual` | 跨书写系统零命中时缺少专门提示；不影响请求 |
| `GET /answer` | 用 `answer !== ''` 伪造 `answerable`，未使用后端真实语义 | 证据不足与回答为空被混为一谈；应只按 `degraded/reasons` 和正文是否存在展示 |

### 3.3 写面参数缺口

| 端点/页面 | 前端现状 | 缺口 |
|---|---|---|
| `POST /doc-probe`（入库向导、申请页） | 只传 `start_url`、`sample_limit`、`max_pages`、`prefilter` | 缺 `scope`、`fetch_sample_limit`；探查返回的 `code_stats`、`language_distribution`、`usage_marked_pages`、`code_budget_hint` 未展示 |
| `POST /repo-probe`（申请页） | 只传 `source`、`subdir`、`max_files`、`only_files`、`exclude_patterns` | 缺 `sample_limit`、`tree_depth`、`samples_per_dir`、`target_symbols`；响应中的候选目录、候选语言、候选文件、示例目录、文档引用、目标命中、测试/生成标记、角色候选均未展示 |
| `GET /resolve`（入库向导） | 固定 `target: 'docs'`，再用前端正则判断是否仓库地址 | 没有使用后端 `target: 'repo'`，仓库识别规则在前后端各写一份，属于重复实现 |
| `POST /index-requests`（申请页） | 提交 `kind/library/version/ecosystem/source/start_url/max_pages/prefilter/update/fresh/include_prerelease/subdir/max_files/only_files/exclude_patterns` | 缺 `scope`、`source_role`、`target_filter`；仓库申请无法声明语料角色和目标 API 过滤 |
| `GET /index-requests` | 固定 `limit: 50`，无 `status` 过滤 | 申请列表不能按状态收敛 |
| `POST /jobs`（任务中心） | 新建只填 kind/library/version，`include_ambiguous` 固定为 false | `MineJobParams` 的 `minsup/topn/maxlen/minlen/cluster_threshold/cluster_min_size/resolve_kinds/min_args/max_args/profile/source_roles/macro_policy` 全部不可见；失败重提只复制 library/version，其他参数丢失 |
| `POST /admin/keys` | 签发对话框固定 `scopes: []` | 不能签发收窄 scope 的 Key；后端的 scope 约束能力不可用 |
| `GET /admin/principals` | 只展示 id/tenant/kind/name/roles/scopes/conflict | `status` 未展示；`tenant_id` 过滤未使用 |
| `GET /admin/keys` | 无 `tenant_id` 过滤、无主体维度 | 平台管理员无法按租户收敛 |
| `DELETE /admin/keys/{key_id}` | 只有单条吊销 | 缺“按主体批量吊销” |

## 4. 修改方案

### 4.1 第零步：修复契约并重生成

1. 后端补齐 `pattern-insight` 的 `diagnostics` 响应模型，并将其加入响应联合；
   同步更新 `docs/app/web.md` 的视图数量与字段说明。
2. 用离线导出重新生成 `webui/openapi.snapshot.json` 与 `webui/src/api/schema.d.ts`；
   不保留旧快照、不做双版本兼容。
3. 更新 `webui/src/api/types.ts`：补齐 `PatternInsightRow` 的六类新行/既有缺失行，
   新增 `GraphNode`、`GraphEdge`、`GraphResponse`、`PatternFacet...` 等别名，
   让页面只使用生成类型，不再手写字段镜像。
4. 扩展 `tests/integration/test_openapi_contract.py`：把新增路径、全部 pattern 视图
   和 source-register 纳入命名对象响应检查。

验收：`uv run python tools/export_openapi.py` 生成 47 条路径；
`cd webui && npm run gen:api && npm run check` 通过；`npm run check:api` 无漂移。

### 4.2 图查询页面（P1）

新增 `/insights/graph` 导航项和独立视图，放在源码洞察分组。页面表单只消费后端参数：

- 作用域：复用 `ScopeFilter`，要求库与版本必填；`profile` 放入高级筛选，默认空表示 `usage`。
- 查询参数：`mode`（neighbors/path/usage/community/impact）、`entity`、`target`
  （仅 path 模式显示且必填）、`direction`、`depth`、`relation_types` 多选、
  `include_ambiguous`。
- 前端先验：非 path 模式隐藏并清空 `target`；usage 固定一跳不提交 depth；
  community/usage 只允许 both；impact 只允许 both/backward；depth 限制在 1 到后端上限。
- 结果：摘要卡展示模式、种子节点、目标节点、是否找到、是否截断、档案与租户；
  节点表和边表分别展示 `label/kind/source_table/confidence/evidence_ref` 与
  `source/target/relation/confidence/weight`；`usage` 模式额外展示关联 API、模式提示和参数形态。
- 跳转：API 节点跳 API/符号洞察，文档节点用 `url` 跳阅读器，其余节点保持当前筛选。
- 深链：把上述参数全部写入 `utils/query.ts` 的快照，返回页面时可复现。
- 实现边界：本轮用 Element Plus 表格和摘要完成可用查询，不引入图形库；
  若后续要画布，再用现有节点/边数据做 SVG 布局，不改变接口。

验收：五种 mode 都能得到表格结果；path 缺 target、非 path 传 target、
非法 relation_type 都由前端先拦截或展示后端 400 原文；节点可跳转且 URL 可复现。

### 4.3 洞察读取面补全（P1/P2）

**模式页**：视图从 7 个扩到 13 个（`diagnostics` 待后端修复后加入），
视图选择改为下拉或分组选择，避免单选按钮过多。筛选器按视图分组显示：

- 通用：`profile`、`limit`、`pattern`、`containing`、`prefix`、`ordered` 三态；
- 证据：`file`、`confidence`、`min_hits`、`dedup`、`per_file_limit`；
- 模式列表：`min_support`、`max_support`、`min_len`、`max_len`、`exclude`；
- 特征：`min_calls`、`min_scopes`；
- 形态：`facet`、`value`、`api`；
- 标签：`category`、`workflow`、`order_by_support`；
- 漂移：`compare_profile`。

按后端要求做视图级校验：`evidence/snippets` 必须有 pattern，
`facet_metrics` 必须有 facet 与 value，`drift` 必须有 compare_profile。
新增行类型与列定义：`FacetRow`、`FacetMetricsRow`、`FeatureSummaryRow`、
`ClusterLabelRow`、`DriftRow`，并在 `patterns` 列中补 `weighted_support`。
旧的三态布尔（`ordered`、`dedup`）不能用单个 checkbox 表达“缺省”，
改用“跟随配置/是/否”选择器，提交时缺省不发送。

**API 洞察页**：增加 `profile`、`include_ambiguous`、`resolve_kinds`、
`relation_kinds`、`min_args`、`max_args`；多值字段继续复用 `TagInput`，
数值字段做非负校验。

**符号洞察页**：增加 `resolve` 视图，标注为“解析（调试）”，不作为正式检索链路；
增加 `profile`，并让 `resolve` 只要求查询文本，其他视图保持现有必填规则。

**调用/导入/文档/健康**：统一补 `profile`；调用页补 `relation_kinds`。
`ReaderView` 调用 `/doc-insight` 时也带当前 profile，避免阅读器与洞察页口径不一致。

**问答页**：删除用回答正文伪造 `answerable` 的写法；有 `degraded/reasons` 或正文为空时
按后端语义展示证据不足。`cross_lingual` 作为搜索页降级原因的一种文案补充。

验收：13 个 pattern 视图、5 个 symbol 视图、3 个 call 视图都能从深链复现；
新增行的表格列不出 `undefined`；缺失必填参数在前端被拦住。

### 4.4 入库、探查与申请（P2）

1. **范围对象**：在入库向导与申请页增加 `scope` JSON 输入，提交前做 JSON 解析与对象校验；
   不复制后端的范围规则。`doc-probe` 同时补 `fetch_sample_limit`。
2. **文档探查结果**：展示 `code_stats` 的语言分布、每页代码块数、可解析/超预算标记、
   `usage_marked_pages` 与 `code_budget_hint`，让用户能判断代码块是否进入 usage 语料。
3. **仓库探查**：在申请页补 `sample_limit/tree_depth/samples_per_dir/target_symbols`，
   展示 `candidate_dirs/candidate_languages/candidate_files/example_candidate_dirs/
   doc_references/target_file_hits/target_call_hits/test_fixture_markers/
   generated_file_markers/role_candidates`。角色候选只展示，不自动改变 `source_role`。
4. **仓库解析**：入库向导改为调用 `/resolve` 的 `target: 'repo'` 获取仓库地址，
   删除 `isRepoAddress` 的前端正则判断；仓库流程继续落到申请页，不抓取仓库当文档。
5. **申请参数**：申请页补 `source_role` 与结构化的 `target_filter`（prefixes/names），
   docs 申请补 `scope`，并让 `reapply` 一并恢复这些字段；列表补 `status` 过滤。
6. **source-register**：先做产品决策。若网页端承接语料源登记，则在探查结果确认后
   提供“登记为语料源”动作：仓库登记要求远端地址与 commit sha，文档登记要求
   start_url，`pages/scope/code_rules/limits` 用 JSON 编辑器；本地路径不进入网页入口。
   若不承接，则在 `docs/app/web.md` 与前端能力表中明确标注“命令行/MCP 专用”，
   避免把“存在路由”误读为“前端必须实现”。
7. **申请详情**：列表项已足够主流程；若需要深链详情，再接 `GET /index-requests/{id}`，
   不复制一套本地参数解析逻辑。

### 4.5 任务与管理面（P2/P3）

**任务中心**：新建表单从两个 kind 的最小表单扩展为按 kind 显示的参数区，
覆盖 `MineJobParams` 与 `InduceJobParams` 的可用字段；复杂参数用可折叠高级区，
JSON 对象（如 limits/scope 类）复用同一套格式校验。失败重提直接使用详情里的完整
`params`，只替换用户显式修改的字段，不能重新拼装成 library/version 两个字段。

**管理页**：

- 签发对话框增加 `scopes` 选择，默认空表示继承角色；保留后端“scope 只能收窄”的语义。
- 主体表增加 `status` 展示，并提供“给既有主体追加 Key”和“吊销该主体全部 Key”两个动作；
  追加 Key 的 scope/有效期沿用签发对话框的约束。
- Key 列表与配额列表补 `tenant_id` 过滤，平台管理员可按租户收敛。
- 这些动作成功后刷新对应列表，并继续展示审计提示。

**低优先级**：`GET /link-stats` 仍按既有计划延后；`debug` 开关维持平台主体专用，
前端若实现则只在检测到平台 scope 时显示，不改变普通用户界面。

### 4.6 文档同步

实施时同步更新以下镜像，避免规划与能力再次脱节：

- `docs/plan/frontend/README.md`：功能域表补图查询、文档洞察、索引申请与源登记决策。
- `docs/plan/frontend/pages.md`：补图查询页、洞察新视图、申请详情与源登记。
- `docs/plan/frontend/api-mapping.md`：补 `/graph`、`/mining-diagnostics`、
  两个 source-register、`/index-requests/{id}`，并把“延后项”与“未实现”分开。
- `docs/plan/frontend/components-state.md`：补三态布尔、profile、JSON 编辑器和图查询深链。
- `docs/app/web.md` 与 `docs/architecture/modules/web.md`：补当前已存在但未列出的路由。

## 5. 验收清单

| 检查 | 期望 |
|---|---|
| `uv run python tools/export_openapi.py` | 路径数与当前后端一致；`/pattern-insight` 的 diagnostics 视图有响应模型 |
| `cd webui && npm run gen:api` | 快照与 `schema.d.ts` 更新，无手工字段镜像 |
| `cd webui && npm run check` | `vue-tsc`、`check:api`、词条与令牌检查全部通过 |
| `cd webui && npm test` | 新增图查询、模式视图、申请参数测试通过 |
| `uv run pytest tests/integration/test_openapi_contract.py` | 新增路径与全部视图纳入契约检查 |
| 手工回归 | `/graph` 五种模式、13 个 pattern 视图、source-register 决策路径、申请重提、主体批量吊销均可操作 |

## 6. 风险与待定决策

1. **诊断视图契约已修复**：`pattern-insight?view=diagnostics` 的响应模型已补齐，
   页面与 `/mining-diagnostics` 高级诊断区均返回 200；后续改动需保持该联合类型同步。
2. **source-register 已按网页端承接处理**：索引申请页提供“登记为语料源”，
   仓库登记要求远端地址与 commit SHA，文档登记要求 HTTP(S) 起始地址；
   本地路径仍只允许命令行入口。
3. **图查询的可视化范围**：本轮只做节点/边表格与摘要，不引入新依赖；
   图布局是后续增强，不阻塞查询能力。
4. **不做事后兼容**：快照、生成类型、页面字段全部直接对齐当前后端；
   旧类型别名和前端本地镜像已改为生成 schema 派生类型。

## 7. 实施结果

本轮已按上述方案落地，核对结果如下：

- 契约基线：后端补齐 `MiningDiagnosticsRow` 与 `PatternDiagnosticsInsightResponse`，
  `/mining-diagnostics` 使用完整诊断模型；快照与 `schema.d.ts` 已重生成，
  `/pattern-insight?view=diagnostics` 与 `/mining-diagnostics` 均返回 200。
- 端点覆盖：前端已对全部 47 条后端路径产生调用，新增关系图页、模式页六类视图、
  高级诊断区、语料源登记、申请详情、链接统计与主体批量密钥操作。
- 读取面：API/符号/调用/导入/文档/健康/模式页已补 `profile`，调用与 API 洞察补
  `relation_kinds`，符号页补 `resolve`，模式页补三态布尔与全部视图筛选。
- 写入面：入库向导补 `scope`、`fetch_sample_limit` 与仓库目标解析；申请页补
  `source_role`、`target_filter`、探查参数、语料源登记与状态过滤；任务中心补完整
  挖掘参数与按原参数重提；管理页补 scope 收窄、主体追加密钥与批量吊销。
- 文档同步：`docs/app/web.md`、`docs/architecture/modules/web.md`、
  `docs/plan/frontend/README.md` 与 `api-mapping.md` 已补当前端点与视图。

验证命令与结果：

- `uv run pytest tests/integration/test_openapi_contract.py -q`：9 passed。
- `cd webui && npm run check`：类型、契约漂移、i18n 与设计令牌检查通过。
- `cd webui && npm test`：72 passed。
- `cd webui && npm run build`：构建成功。
