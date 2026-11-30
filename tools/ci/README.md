# 图 gold 可复现测试入口

本目录只提供本地手动脚本，不包含 GitHub Actions 或其他自动触发配置。

## 资产布局

`fetch_graph_gold_assets.py` 从一个本地资产目录或缓存复制冻结资产。目录至少包含：

```text
bench.db
fixtures/gradle/docs/
```

路径通过 `--source-dir` 或环境变量 `LIBREF_GRAPH_GOLD_ASSETS` 给出。脚本只复制文件，不访问公网，不新增签名或校验和门禁。目标固定位于忽略目录：

```text
tests/e2e/bench/data/bench.db
tests/e2e/bench/fixtures/gradle/docs/
```

默认只补缺失文件；`--force` 才替换已有资产。

## 运行顺序

```bash
uv run python tools/ci/fetch_graph_gold_assets.py --source-dir /path/to/assets
uv run python tools/ci/run_graph_gold_tests.py
```

第二个脚本会：

1. 检查冻结资产；
2. 重建 `graph-gold.db` 派生库；
3. 导出候选证据；
4. 运行图查询、缓存、真实 gold 与派生 gold 集成测试；
5. 对两份真实 gold 执行严格审核导出。

脚本固定图查询边界参数，清理残留的 `LIBREF_GRAPH_*` 覆盖值，并把报告写入：

```text
tests/e2e/outputs/graph-gold/ci/
```

脚本不生成 gold，不修改冻结资产，不写版本化目录。

## 缺失资产

冻结资产缺失时运行脚本返回退出码 2，并提示先执行下载脚本；普通 pytest 中相关真实数据测试仍按既有标记跳过。

重建派生库后，事实行号可能变化，必须重新运行候选证据导出并人工复核 gold，不得从查询结果反向生成期望。
