# 图谱、证据与查询接口（1.0.0）

本页描述本 Skill 的内部工作格式。它不是主办方 `output_contract` 的替代品。Agent 必须先阅读真实 `case.json` 和任务，再按当次合同填写 `contract_result`；不得把合成示例当作正式答案。

## 预处理材料 corpus

`graph_workflow.py prepare --source A --source B --out corpus.json` 调用 `source_adapter.prepare(paths)`。

```json
{
  "input_paths": ["实际输入路径"],
  "sources": [{"source_id": "paper-a", "path": "实际文件", "sha256": "实际哈希", "status": "ok", "metadata": {}, "representations": []}],
  "segments": [{"source_id": "paper-a", "paragraph_id": "p1", "text": "原文", "location": {"kind": "paragraph", "generated": false}}],
  "issues": []
}
```

实际 `status`、metadata 和 location 以适配器输出为准。不要手动修改 corpus：verify/finalize 会从 `input_paths` 重新读取原文件，对照完整 sources、segments 和 issues；正文、段落 ID、位置或源哈希改变即失败。源文件缺失也不能通过校验。移动输入后应重新 prepare、重新核对候选证据。

论文身份使用独立 `source_id`。同一 DOI/论文的多个文件格式是 representations，不构成独立论文。文件哈希身份 `metadata.identity_basis=file_only` 不能证明两篇独立论文，须依据提供的书目资料或 manifest 先协调身份。根 DOI、标题和作者不得传播给另一篇。

独立 PDF/纯文本缺少机器可读 source_id/DOI 时，Agent 可阅读真实首页或文献元数据，在 `/app/work` 写 `identity-manifest.json`（文件名须含 manifest），再把 manifest 与原 PDF 一起传入 prepare。最小格式：`{"papers":[{"source_id":"实际论文ID","doi":"实际DOI（未提供则省略）","title":"实际标题","files":[{"path":"实际PDF路径","sha256":"实际文件SHA-256"}]}]}`。脚本只读取显式传入的文件，不会因 manifest 中列出路径而自动读取。不可仅凭文件名宣称不同论文；原 PDF 哈希和重读检查仍会保留。

## 候选图 graph

必需字段：`nodes`、`edges`、`alignments`、`queries` 数组；非空 `coverage` 对象；`uncertainty` 数组；`semantic_review` 对象。可选 `case_id`、`status`、`change_records`、`contract_result`。

- `status`（若提供）：`success`、`partial`、`cannot_determine` 或 `refused`。不完整状态在 finalize 中保留为恢复结果，不会因结构校验通过而升级成功。
- `coverage`：记录实际要求、已覆盖的来源/类型/问题及缺口。工具只检查容器存在，实际任务覆盖由 Agent 审核。
- `uncertainty`：非空字符串或非空对象的数组；没有已识别的未决项才写 `[]`。区分未报告、来源内冲突、资料缺失和不可解析。
- `change_records`：变更记录对象数组（默认 `[]`）。记录新来源、节点/边、合并、保留差异和修订原因。当前 CLI 不自动做前后版本的稳定 ID 比较，后续更新须由 Agent 保留旧 ID 并记录调整。

### 节点

```json
{"id":"method-a","label":"beam fitting","type":"method","scope":"concept","aliases":["BF"],"evidence":[{"source_id":"paper-a","paragraph_id":"p1","quote":"原文精确片段"}]}
```

`id` 是稳定且非空的字符串，在节点中唯一。`label` 和 `type` 非空，`aliases` 为非空字符串数组。建议的实体类型：researcher、material、method、task、metric、finding；任务确有需要时可扩展类型。

`scope=concept` 表示通用方法/材料等概念；`instance` 表示具体物理样品、模型实例、数据集、实验/临床对象和特定条件下的结果。实例节点不能混入多篇论文的证据。跨篇相同术语不代表同一实例。

每个实质节点至少一条证据。标签可为忠实规范化名称或翻译；工具不自动证明标签被引文蕴含，Agent 须检查实体确实出现在该原文片段中。

### 边

```json
{"id":"e1","source":"sample-a","target":"method-a","type":"uses","conditions":["Study A","20 C","test set A"],"attribution":"author","strength":"direct","evidence":[{"source_id":"paper-a","paragraph_id":"p2","quote":"支持方向与条件的原文短引"}]}
```

边 ID 在边中唯一，端点引用实际节点 ID。每篇可读论文都须有实质节点与至少一条有原文证据的关系；仅保留第二篇的孤立节点不算完成双论文图谱。若原材料无法支持关系，保留覆盖缺口和部分状态，不为通过检查补造边。推荐关系包括 uses、compares、outperforms、supports、contradicts、has_finding；明确方向和含义后可扩展。`conditions` 是非空字符串数组；原文未说明时用 `[]`，不能把不同论文的条件拼成新结论。

`attribution`：作者自述 `author`，他人研究转述 `cited`，假说/推测 `hypothesis`。`strength`：`direct`、`indirect`、`uncertain`；cited/hypothesis 不能标 direct。共现不是关系，综述转述不是原始实验直接证据。

### 证据

`source_id`、`paragraph_id` 和非空 `quote` 必需。quote 必须逐字符存在于该论文的该段；不做模糊匹配，不静默修正规范化差异。可加 `char_start`/`char_end`（左闭右开），两者同时提供并精确匹配；省略时使用首次精确出现位置。导出补充真实 location、char_start 和 char_end。

JATS 段落 ID 是原始段落位置，不是 PDF 页码。由适配器生成的段落 ID 会标 generated。实际 PDF 的页码只采用适配器真实解析的物理页码；输入无 PDF 页码时不要给 evidence 填 page。手填 location/page 与 corpus 不符会失败。公式线性化有歧义时，回查提供的 publisher XML，不能推断未提供的图像和底层数据。

### 跨篇对齐

保留两个原始候选节点，明确决定：

```json
{"left":"method-a","right":"method-b","decision":"merge","canonical_id":"method-a","reason":"两篇均明确使用同一通用方法概念；只归并概念，不归并实验实例","evidence":[{"source_id":"paper-a","paragraph_id":"p1","quote":"第一篇短引"},{"source_id":"paper-b","paragraph_id":"p1","quote":"第二篇短引"}]}
```

merge 只允许同 type 的 concept 节点，canonical_id 必须保留其中一个已有 ID。输出 canonical 节点保留各源证据和 `merged_from`，`redirects` 记录被归并 ID，边保留 `original_endpoints`。边的条件和证据不会因节点合并而混合。

不同对象使用 `decision=keep_separate`，不能确认使用 `uncertain`；这两种决定不合并节点，不需 canonical_id，但仍需原因及覆盖两端来源的证据。至少记录一次实际候选对齐审查，不强制至少一次 merge。与传递合并结果冲突的 keep_separate/uncertain 决定会失败。

### 语义复核

```json
{"reviewed":true,"notes":"逐项核对了实体、方向、条件、归因和冲突","edges":[{"edge_id":"e1","entailed":true,"notes":"引文明确说明样品采用此方法，条件限定在该研究的20 C试验。"}]}
```

每条边须对应一条 `entailed=true` 且 notes 非空的复核记录。只允许经核对后这样填写。脚本能验证记录齐备和引文位置，不能自动判断一条自然语言引文是否支持实体、方向、因果或条件，不应将机械校验称为科学事实已证明。

## 实际执行的查询

至少三个不同查询定义，ID 唯一；只改 id/question 的重复查询不计数。

```json
[
 {"id":"q1","type":"neighbors","node":"method-a","direction":"in","relation_type":"uses"},
 {"id":"q2","type":"path","source":"sample-a","target":"finding-a","max_hops":3},
 {"id":"q3","type":"relation","source":"sample-a","target":"sample-b","relation_type":"outperforms"}
]
```

- neighbors：direction 可为 out（默认）、in、both；返回匹配的相邻边。
- relation：只返回 source -> target 的显式边。
- path：执行有向广度优先搜索，返回一条最短路径；max_hops 为 1 到 8 的整数（默认 3）。路径不自动生成传递关系或因果结论。
- relation_type 可选，提供时按边类型精确过滤。所有端点可引用合并前 ID，由 redirects 转为 canonical ID。

每条 `query_results.json` 结果包含原查询、`executed=true`、`status=found|no_match`、nodes/edges 子图、实际支撑 evidence 和 uncertainty。无匹配不等于文献证明不存在关系；间接/推测边不会被查询升级成直接证据。

## 输出与状态

`verify --corpus corpus.json --graph candidate.json --out validation.json` 返回 `valid`、errors、warnings、checks。`valid=true` 只表示机械检查和所需复核记录通过。finalize 写出：

- `graph.json`：带证据的归并图（失败时是带状态诊断的候选/部分图）。
- `graph.graphml`：可读入图工具的有向图；evidence 等复合字段为 UTF-8 JSON 字符串属性。失败且无有效归并图时不保留旧 GraphML。
- `query_results.json`：实际执行结果。
- `validation.json`：检查结果。
- `workflow_result.json`：本 Skill 核心结果、状态、来源、覆盖、变更和限制。
- `--out result.json`：本地无 case 时为核心结果；有真实 case 时依当次合同导出。

CLI 成功退出 0；校验或运行失败退出 2。无法读取材料时 status=cannot_determine；有部分材料或候选但检查失败时 status=partial，并列明原因。不得将恢复文档当正式成功答案。

### 真实 output_contract

传 `--case /input/case.json` 时，Agent 必须把基于实际材料撰写的正式字段放入候选 `contract_result`。工具注入/核对真实 case_id。只有图谱和合同均通过时 result.json 才是该对象；核心溯源仍保留在 workflow_result.json。失败时 result.json 是 partial 恢复文档，可能含 unvalidated_contract_draft，不能提交为有效正式答案。

支持直接 JSON Schema 或 `{"schema": {...}}` 外层形式。标准库校验器支持：type、properties、required、additionalProperties、items、minItems/maxItems、enum、const、allOf/anyOf/oneOf、minimum/maximum、minLength/maxLength、pattern、布尔 schema、$defs/definitions、无循环的本地 $ref，以及 title/description/$id/$schema 注解。其他关键词（如 format、patternProperties、uniqueItems、条件 schema、远程/循环 $ref）明确报 unsupported_contract，不假称已验证。未见实际合同或合同不是可识别 Schema 时，应让 Agent 依据真实约定调整导出与验证方法，保留未验证状态；不要放宽任务合同换取成功。
