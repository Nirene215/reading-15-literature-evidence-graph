# 合成教学示例

本目录的两段“论文”是原创虚构材料，不是真实论文、正式评测案例或预制正式答案。两篇都出现方法 BF 和样品名 Alpha；方法概念可归一，物理样品必须分别保留。两个分数的条件与测试集不同，不能直接推断优劣。材料按 CC0-1.0 提供。

在 Skill 根目录，使用 Python 3.10+ 执行：

```text
python scripts/graph_workflow.py prepare --source examples/demo-a.json --source examples/demo-b.json --out work/demo-corpus.json
python examples/make_demo.py --out work/demo-graph.json
python scripts/graph_workflow.py verify --corpus work/demo-corpus.json --graph work/demo-graph.json --out work/demo-validation.json
python scripts/graph_workflow.py finalize --corpus work/demo-corpus.json --graph work/demo-graph.json --out output/demo/result.json
```

示意输出：两篇独立来源；合并方法概念后有 5 个节点、4 条有证据的边；两个 Alpha 实例分别保留。q1 找到两条使用方法的边，q2 找到研究 A 样品到其结果的有向路径，q3 返回无匹配和不确定性。实际结果以运行产生的 JSON 为准，不将此处描述当成验证记录。

`graph.json` 保留图与归一记录，`query_results.json` 保存实际查询子图与证据，`validation.json` 保存自动检查结果，`graph.graphml` 是可供图工具读取的带属性图结构。GraphML 是结构导出，不是经过排版的图形预览。脚本不包含自动论文语义抽取器；Agent 应对实际材料另行撰写候选图并复核。

正式运行时请使用平台真实路径与输出合同，而不是此例的 case_id 或文本。若需正式合同映射，在实际候选图的 contract_result 中按原 output_contract 写入真实字段，再调用 finalize --case /input/case.json。
