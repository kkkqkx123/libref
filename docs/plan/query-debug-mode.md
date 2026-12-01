# 查询调试模式：统一设计与人机边界

> **实施状态：方案（未实施）**。本文基于对 `mcp_server/tools/`、`services/docs/search.py`、`services/docs/answer.py`、`services/graph_query.py` 的现状审计，回答两个问题：是否应该统一提供一个 debug 模式；这个模式应该挂在哪个出口、以何种方式打开。

## 0. 结论先行

- **应该统一提供 debug 模式，但不作为 MCP 工具参数。** 检索各阶段得分（BM25、向量、RRF 汇合、频次 rerank）、answer 的完整候选材料、evidence_ref 校验结果，这些中间信息对人工审计有明确价值，且数据层已具备，只缺暴露通道。
- **不混入查询参数的原因**：MCP 的调用方是 AI agent。把 `debug`/`explain`/`include_scores` 之类开关放进工具 schema 后，agent 会在不需要时随手打开，导致 payload 膨胀（中间分数可能比结果本身大数倍）、上下文浪费，还可能让 agent 把调试字段当证据引用。工具参数是 agent 的语义接口，只应承载查询意图，不应承载观测意图。
- **落点：CLI（环境变量 + 命令行参数）与 Web 管理端**。两者操作者是明确的人，开启是显式、有意的动作；MCP 出口完全不暴露该能力。这与人机分离的项目既有方向一致（参见 `docs/plan/role-separation.md`、`docs/plan/admin-key-management-and-cli-boundaries.md`）。

## 1. 现状与缺口

数据侧溯源本身是完整的：`search` 每条结果自带 `chunk_id`/`page_id`/`sort_order`/`merged_from` 等回放定位符；`answer` 有引用过滤（`cited_ids`）与降级理由；`graph_query` 的每条边带 `evidence_ref` 且审计路径会回库验证；mining 各视图带 `file`/`line`/`confidence`。

缺的是**过程可观测性**，共四类：

1. 检索中间分：`search` 只返回最终 score，BM25 与向量各自的贡献、RRF 融合、rerank 前后排序变化都不可见，检索质量问题无法离线复盘。
2. answer 的完整候选：被总预算裁剪（`omitted`）和未被引用的材料无法取回，审计者看不到"模型本可引用什么"。
3. `evidence_ref` 有效性：普通 `graph_query` 调用方拿到 ref 后没有工具验证；`_trace_evidence` 只在 gold-case 审计中调用。
4. 无统一开关：grep 全库不存在 `LIBREF_DEBUG`、`explain`、`verbose` 类配置，溯源字段无条件全量返回，观测通道没有分层。

## 2. 设计原则

- **人机分离**：MCP 工具 schema 是 agent 的接口，保持纯净；debug 是人的接口。同一个 `services/` 层能力，通过出口侧开关分别呈现。
- **显式开启、会话级生效**：debug 是"这一次运行"的属性，不是"这一次调用"的属性。由出口在构造 settings/服务时一次性解析，注入服务层，而不是每个工具调用各自传参。
- **默认关闭、只增不改**：debug 关闭时输出与现状完全一致（字节级不变）；开启时只**附加**字段，绝不改变既有字段语义。保证调试输出可以安全 diff。
- **复用现有配置机制**：`config.py` 的优先级（CLI 显式覆盖 > 环境变量 > 配置文件 > 默认值）天然支持"环境变量或命令参数"两种打开方式，不需要新机制。

## 3. 形态设计

### 3.1 配置

新增一个顶层配置项（如 `retrieval_debug`，布尔，默认关闭），由 `config.py` 统一管理，环境变量（`LIBREF_RETRIEVAL_DEBUG=1`）与 CLI 全局参数（`--debug`）两条路都能打开。归入现有的可观测性配置组（日志、`redacted_dict` 同类），不做逐子系统细粒度开关；若后续确有按阶段筛选的诉求，再在布尔之上加枚举（如 `stages`/`materials`），首版保持单开关。

### 3.2 服务层注入

debug 信息由 `SearchService`、`answer_query_async`、`GraphQueryService` 在运行中收集，出口在构造这些服务时决定是否收集。推荐一个轻量的收集器对象（如 `debug_collector`），注入为可选参数：为 `None` 时各阶段零成本跳过（不构建分数字典、不留存候选材料），开启时把各阶段快照挂到结果字典的一个统一命名空间下（如 `debug` 键）。关键点：

- 收集是**服务层行为**，与出口无关；MCP 出口只是"永远传 None"，从而在构造上（而非约定上）杜绝 agent 触发 debug 的可能。
- 附加字段只描述来源与分数（每阶段的 `(doc_id, score, 排名)`），不复制大段正文；正文取证仍走 `read_doc` 的 section/window 模式。
- answer 的完整候选材料按现有 material budget 的裁剪顺序输出编号与状态（kept/omitted/cited），正文截断展示。

### 3.3 各出口的呈现

- **CLI**：全局 `--debug` 参数或环境变量打开。检索类命令在正常输出之外渲染 debug 节段（人读格式：阶段标题 + 分数表）；输出定位为"人看"，不承诺机器可解析格式。CLI 的日志级别设置不变，debug 输出走 stdout 载荷而非日志。
- **Web 管理端**：管理角色（现有 `platform` scope，非普通查询角色）的请求可通过查询参数或请求头开启，服务端校验角色后才注入收集器；debug 字段仅对该请求附加。普通租户查询角色的响应永不携带 debug 字段。
- **MCP**：不暴露。不在工具 schema 中加任何参数，不在 `_effective_tools` 中注册调试工具，不在 docstring 中提及。agent 对 debug 能力应当完全不可见。

### 3.4 与既有机制的关系

- `degraded`/`reasons`/`answerability` 保持现状：它们是**所有调用方都需要**的正确性信号，属于正常载荷，不属于 debug。
- `evidence_ref` 校验：debug 模式下 `graph_query` 对每条边附带校验结果（`traceable` 布尔），替代单独工具；gold-case 审计路径复用同一收集器输出，不再维护两份指标代码。
- 审计留痕：debug 输出是读侧行为，不写库，与 `write_audit`（写侧动作留痕）互补，二者不混用。

## 4. 实施清单（按依赖顺序）

1. `config.py` 增加 `retrieval_debug` 设置，含默认值与文档注释（config 默认值与 `docs/app/` 相关文档同变更更新）。
2. 定义 `DebugCollector`（纯内存对象，无 db 依赖），`SearchService` 在 BM25/向量/RRF/rerank 四个阶段各埋一个收集点；关闭时短路。
3. `answer_query_async` 与 `GraphQueryService` 接入收集器（材料裁剪轨迹、evidence_ref 校验结果）。
4. CLI 全局参数与环境变量接线，检索类命令渲染 debug 节段。
5. Web 管理路由按平台角色注入；普通角色路径加测试确认响应永不出现 `debug` 键。
6. MCP 出口与 `mcp_server/` 不改动；增加一个契约测试断言工具 schema 中不存在任何 debug 类参数。
7. 测试：debug 关闭时 `search`/`answer`/`graph_query` 输出与改造前快照一致（golden 对比）；开启时四阶段分数齐全且 `doc_id` 集与最终结果一致。

## 5. 明确不做的事

- 不给任何 MCP 工具加 debug/explain/include_scores 类参数（含未来新增工具）。
- 不把 debug 输出做成机器契约的一部分（三出口共用服务，但 debug 节段只承诺"人可读"）。
- 不做逐阶段、逐字段的细粒度配置矩阵；单开关不够时再演进。
- 不在 debug 输出中携带需要脱敏的配置快照；密钥与端点信息继续走 `redacted_dict` 日志通道。
