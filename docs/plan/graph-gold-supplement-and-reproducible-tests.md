# 图 gold 补充与可复现测试方案

## 结论

当前合成 gold、代码侧真实 gold 与派生库 gold 均已通过本地验证，但真实数据验收仍有三处覆盖缺口：缺少真实 `community` 用例、缺少真实弱边禁止用例、派生 gold 未做 SQL/缓存差分。图查询边界参数依赖默认值，也会让部分截断期望随配置变化。

本方案只补充数据与测试，不改变图查询契约，不实施路线 C，也不引入 GitHub Actions。测试环境的可复现性由 `tools/ci/` 下的本地脚本保证：一个脚本准备冻结资产，一个脚本重建派生库并运行图 gold 检查。

## 当前状态

- 合成 gold：13 条，覆盖五种模式与九种关系，始终运行。
- 代码侧真实 gold：8 条，覆盖 `call`、`import` 与 `neighbors/path/impact/usage`。
- 派生库 gold：8 条，覆盖其余七种关系，但全部是 `neighbors`。
- 冻结库、冻结归档与派生库均在忽略目录，干净检出时真实数据测试会跳过。
- 派生库中有三条用例的截断期望来自文档页块数超过默认扇出 20，需固定测试配置。

## 数据补充

### 真实 `community` 用例

在 `tests/fixtures/graph_gold_derived.json` 增加一条 `community` 用例，复用现有簇与特征父链事实：

- 种子：`org.gradle.api.internal.artifacts.dependencies.AbstractModuleDependency.capabilities`；
- 查询：`community`，显式 `relation_types=["member"]`，深度 1；
- 证据：`api_clusters#73` 与对应的 `doc_feature_node_links` 行；
- 期望节点、关系与证据沿用 `derived-member-cluster-and-features`；
- 这条用例只证明 `community` 模式在派生库上读取同一批确定性社区事实，不扩展新的语义。

### 弱边禁止用例

在派生 gold 增加一条真实负例，使用冻结归档中完全没有强文档边的页面：

- 页面：`https://docs.gradle.org/current/userguide/play_plugin.md`；
- 事实：`doc_api_links#1892786-1892799`，全部为 `context_symbol` 或 `name_fuzzy`；
- 查询：从文档 URL 出发，`neighbors`，方向 `forward`，深度 1，关系 `mentions`；
- 期望：种子 `doc:80796`，无图边、无 API 节点；
- `forbidden_nodes` 写入这些弱边指向的 API 稳定 ID；
- `expected_truncated=false`：该页只有 14 个文档块，未超过默认扇出。

这条用例补上真实语料中的弱边排除判定，避免只依赖合成 fixture。

### 截断期望稳定化

在可复现运行脚本中显式设置图查询边界参数，而不是依赖默认值：

- `graph_max_depth=2`；
- `graph_max_nodes=200`；
- `graph_max_fanout=20`；
- `graph_pattern_limit=200`；
- `graph_query_budget=400`；
- 缓存差分阶段单独开启缓存。

这样派生 gold 的截断期望与运行配置绑定，配置变化必须显式重新复核，不会在普通默认配置漂移时无声变化。

## 测试补充

### 派生 gold 缓存差分

在 `tests/integration/test_graph_query_derived.py` 增加差分测试：

- 用同一派生库和同一 gold，分别以关闭缓存和开启缓存运行 `audit()`；
- 先清理进程内邻接缓存，避免跨测试状态污染；
- 比较每条用例的种子、节点集合、关系集合、证据集合、找到状态和截断状态；
- 比较汇总指标，不比较命中率、扫描次数或耗时。

该测试只验证 SQL 路径与派生邻接快照路径的结果一致性，缓存命中率仍不作为正确性指标。

### 运行入口测试

可复现运行脚本本身只做文件准备、派生库重建和命令调用，不为脚本新增单元测试。验证方式是按 `tools/ci/README.md` 在干净资产目录下走一遍流程，确认：

- 派生库清单与当前资产一致；
- 两个 gold 的审核结果全匹配；
- 缓存差分通过；
- 所有输出落在忽略目录。

## 可复现运行目录

新增 `tools/ci/`，只提供手动入口，不提供自动触发配置。

### `fetch_graph_gold_assets.py`

职责：

- 从配置的内部资产目录或本地缓存复制冻结资产；
- 至少需要 `bench.db` 与 gradle 文档归档载荷；
- 默认只补齐缺失文件，显式覆盖时才替换已有文件；
- 不访问公网，不新增签名或校验和门禁；
- 把实际资产来源与落盘位置打印到终端，便于人工确认。

脚本输出固定落在忽略目录：

```text
tests/e2e/bench/data/bench.db
tests/e2e/bench/fixtures/gradle/docs/
```

### `run_graph_gold_tests.py`

职责：

1. 检查冻结资产是否存在；
2. 调用 `tools/build_graph_gold_db.py` 重建派生库；
3. 调用 `tools/graph_gold_evidence.py` 输出候选证据；
4. 在固定的图查询参数下运行图相关集成测试；
5. 对两个真实 gold 调用 `export_graph_audit.py --strict`；
6. 把报告写入 `tests/e2e/outputs/graph-gold/ci/`。

脚本不生成 gold，不修改冻结资产，不写版本化目录，也不把缓存命中率写进通过条件。

### `README.md`

说明：

- 资产目录约定；
- 两条命令的先后顺序；
- 缺少资产时测试会跳过而不是失败；
- 重建派生库后必须重新核对证据行；
- 不提供 GitHub Actions 或其他自动运行入口。

## 落地状态

上述方案已实现：

- `tests/fixtures/graph_gold_derived.json` 增加真实 `community` 用例与弱边禁止用例，共 10 条；
- `tests/integration/test_graph_query_derived.py` 使用裁剪派生库做 SQL/缓存快照差分，避免整库文档块展开导致快照溢出；
- 审核器允许普通非路径用例的空关系与空证据集合，只要实际结果也为空；
- `tools/ci/fetch_graph_gold_assets.py`、`tools/ci/run_graph_gold_tests.py` 与 `tools/ci/README.md` 提供手动可复现入口；
- 运行脚本固定图查询边界参数并把报告写入忽略目录。

## 验收口径

完成后应满足：

- 合成 gold 仍全通过；
- 两个真实 gold 全部匹配，错误为 0，异常截断为 0；
- 真实用例合并覆盖五种模式与九种关系；
- 弱边禁止用例在真实语料上成立；
- 派生 gold 的 SQL 与缓存结果一致；
- 在只有冻结资产、没有派生库的环境中，两条 `tools/ci` 脚本能重建出相同判定结果；
- 冻结资产缺失时现有测试继续按标记跳过，不伪造通过。

## 不做

- 不实施路线 C 的跨版本图视图。
- 不把 695 MB 派生库纳入版本控制。
- 不新增 GitHub Actions、定时任务或其他自动触发机制。
- 不新增安全屏障、签名验证或校验和门禁。
- 不把 gold 匹配率改为默认质量门禁；`--strict` 仍由运行方显式开启。
