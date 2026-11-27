---
name: literature-evidence-graph
description: Build queryable literature graphs with paragraph evidence, cross-paper entity alignment, and explicit uncertainty from supplied research papers.
---

# 文献证据图谱

把实际提供的多篇论文转为可查询的实体与关系，保留逐节点、逐边的原文证据，以及跨篇合并与不合并的理由。适用于科研阅读中的实体关系抽取、来源绑定和基本图谱查询。语义抽取由 Agent 根据原文完成；脚本负责来源整理、证据与结构核验、执行查询和导出，不自动证明科学结论。

## 先读实际输入

正式环境中，Skill 安装于 `/skills/weekly-skill`。先读取 `/input/case.json`、实际 `task.md`、输入目录清单和资源说明，确认主题、材料范围、问题、`case_id` 及 `output_contract`。文件名、领域标签和示例不是事实来源。工作文件写入 `/app/work`，最终实际产物写入 `/app/output`。本地运行可换为自己的工作路径。

针对题面修订的双论文输入，检查 `corpus-manifest.json` 中的论文身份、DOI、作者、哈希与许可证。`material.json` 是汇总索引；`primary-material.json`、`secondary-material.json` 各有独立来源。根 DOI/title/authors 只属于其对应论文。相同论文的 JSON、Markdown 和 XML 是不同表示，不算多篇论文。若输入结构与脚本支持的结构不符，先检查原始字段和 [schema](references/schema.md)；仍不能忠实解析时保留未覆盖诊断与部分产物。校验器会重新读取原文件，不要直接改写 corpus 或把不明 JSON 全文转存为“正文”来绕过诊断。

题面输入中的 `paragraph_id` 是 JATS 段落 ID，不是 PDF 页码。没有原 PDF 页码就不填写原 PDF 页码。行内公式或上下标影响结论时，对照实际提供的 `secondary-publisher.xml`；若仍不能确定，保留不确定性。不从缺失的图片像素、补充附件、底层临床或实验数据推导数值。

依赖与资源位置见 [environment/resources.yaml](environment/resources.yaml)。不要运行题面附带的网页通用安装、令牌设置或远程提交命令来替代本任务。

## 构建与核验

1. 按实际任务选取输入正文及身份清单，整理来源：

   ```text
   python /skills/weekly-skill/scripts/graph_workflow.py prepare --source /input/corpus-manifest.json --source /input/primary-material.json --source /input/secondary-material.json --out /app/work/corpus.json
   ```

   路径只是调用示意，执行时替换为确实存在的文件。阅读 `corpus.json` 的来源、段落及诊断；缺失、无法解析、缺文本层和未知结构分别处理。不要只凭 prepare 返回文件就视为材料完整。

2. 读取 [字段与查询接口](references/schema.md) 和 [抽取、对齐与复核方法](references/method.md)。根据实际原文写 `/app/work/graph.json`：在同一图中保留两篇独立论文的实质节点、关系和证据；每个实质节点和边绑定 `source_id`、`paragraph_id` 和精确原文短引。节点区分通用概念 `concept` 与具体实验对象 `instance`；边保留方向、关系类型、条件、作者自述/转述/推测和证据强度。

3. 记录跨篇候选实体的对齐决定。合并通用概念需要证据和理由；保留原节点及其来源，使用归并记录追溯。相同术语不等于相同样品、数据集、模型实例或实验条件。对不同对象、同名冲突和无法判定项记录 `keep_separate` 或 `uncertain`，不强迫合并。不把不同论文的样本、条件和数值拼成一条结论。

4. 为当前任务写至少 3 个有意义的查询，使用真实节点 ID。可查询某方法关联的任务/指标、某条件下是否存在直接比较、两对象间已报告的有向路径。让脚本执行查询；保留返回子图、证据和无结果原因。路径只表明图中连通，不自动推出因果或新的科学关系。不要手写查询答案冒充执行结果。

5. 在 `coverage` 中对照任务要求记录已覆盖与未覆盖项，在 `uncertainty` 中区分未报告、证据冲突、材料缺失与无法判断。完成 `semantic_review`，逐边复核引文是否支持关系方向、比较对象和条件；精确引文匹配本身不证明蕴含。

6. 先保存带真实状态的阶段产物，再核验并修正：

   ```text
   python /skills/weekly-skill/scripts/graph_workflow.py verify --corpus /app/work/corpus.json --graph /app/work/graph.json --out /app/work/validation.json
   ```

   对错误逐项修正或明确保留限制。不能仅更改状态、削弱任务约束或删除困难来源来取得通过。证据定位错误应回到原文；语义不支持的边应删除、改为恰当关系或记为无法判断。

## 输出正式结果

按实际 `output_contract` 把原始字段、实际答案和 `case_id` 写入候选的 `contract_result`，不要假定本地核心图格式就是正式合同。然后执行：

```text
python /skills/weekly-skill/scripts/graph_workflow.py finalize --corpus /app/work/corpus.json --graph /app/work/graph.json --case /input/case.json --out /app/output/result.json
```

检查实际退出码、`validation.json`、`query_results.json` 和图谱导出。`result.json` 必须遵守原合同，并如实报告成功、部分完成、无法判断或失败及原因。合同无法识别或不受校验器支持时，按诊断处理，不能声称正式合同已经通过。图谱和来源等附加产物保存在输出目录，不能为了附加自定义字段破坏正式合同。

材料缺失时保留可核验的部分与缺失清单；PDF 无文本层时说明需要 OCR；没有关系证据时返回无结果或无法判断，不能用常识补边。任何部分结果都写清人工可接管的位置。字段详情与脚本实际支持范围以 [schema](references/schema.md) 为准。

## 最小合成示例

以下仅用于演示接口，属于原创合成材料，不是正式科研案例或测评答案。在解包后的 Skill 根目录运行，工作目录可自选：

```text
python scripts/graph_workflow.py prepare --source examples/demo-a.json --source examples/demo-b.json --out work/corpus.json
python examples/make_demo.py --out work/demo-graph.json
python scripts/graph_workflow.py verify --corpus work/corpus.json --graph work/demo-graph.json --out work/validation.json
python scripts/graph_workflow.py finalize --corpus work/corpus.json --graph work/demo-graph.json --out work/output/result.json
```

输入说明与示意输出见 [examples/README.md](examples/README.md)。正式运行必须重新读取正式材料并抽取，不能复用示例节点、关系或答案。

版本 1.0.0，2026-11-25。维护时同步更新脚本、schema 和调用示例；更换输入或分段方法后重新整理来源并核验。此 Skill 聚焦证据图谱与基本查询，不声明已经取得平台固定案例成绩、相对增益或完整图谱系统能力。
