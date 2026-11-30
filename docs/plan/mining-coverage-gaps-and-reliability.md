# 代码与文档挖掘覆盖索引

本文为索引，不含具体改动。六个方向各自独立，可单独实施，可并行，可单独验收。实施时改原模块，不建替代模块，不做向后兼容。

- 序列间隔约束挖掘见 `docs/plan/mining-sequence-gap.md`，改动范围为最大间隔投影与实参形状审计。
- 共现分组稳定性见 `docs/plan/mining-cooccur-cluster-stability.md`，改动范围为平滑强度、稳定性报告与单例挽救。
- 形态守卫准确性见 `docs/plan/mining-facets-guard-accuracy.md`，改动范围为平滑提升度、距离上界与序位稳定性。
- 文档对齐鲁棒性见 `docs/plan/doc-alignment-robustness.md`，改动范围为加权消歧、分级置信度与废弃窗口绑定。
- 宏与解析覆盖可观测见 `docs/plan/mining-macro-observability.md`，改动范围为覆盖率、可解析率与探查一致性只读字段。
- 阈值标定流程见 `docs/plan/mining-threshold-calibration.md`，改动范围为网格标定、稳定性复跑与容量记录。

已覆盖无需重复的范围：摄取扫描合并、无界参数校验、读路径批量化、向量同步收敛见性能专项。检索排序边界见检索专项，文档特征与聚类只做只读注释，不参与排序。标定方法与真实执行见测试目录两份设计：参数标定基准设计与真实参数标定执行方案，后者含首轮人工复核结论。
