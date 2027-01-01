# 多 Agent 测试 Workflow 设计

本项目实现课程的测试方向：代码与行为规格 → 测试生成 → 真实执行 → 可选质量审查 → 反馈修订或导出。默认两个 Agent，开启审查后三个 Agent；所有入口使用同一服务和编排器。最终验收见 [逐项检查](evaluation/FINAL_CHECK.md)，使用方法见 [README](README.md)。

## 架构与职责

```mermaid
flowchart TD
    CLI[CLI] --> S[共享应用服务 service.py]
    WEB[Web 工作台] --> S
    S --> W[WorkflowRunner 单写入协调者]
    W --> R[AgentRegistry + WorkflowDefinition]
    R --> G[测试生成 Agent]
    R --> E[测试执行 Agent]
    R --> Q[可选质量审查 Agent]
    R --> N[分阶段观察节点]
    N --> X[只读快照或登记独立报告]
    G --> A[AgentDev 单步生成/校验/历史保护]
    E --> P[真实 pytest + coverage + 归因]
    Q --> V[独立审查客户端 + 规格证据核对]
    V --> M[规格条款 → 场景 → 断言 → 本轮 pytest 记录]
    W --> ST[类型化状态 + Context/Result + 消息/事件日志]
    W --> O[候选选择 + 摘要/报告 + 最终测试]
```

| 组件 | 职责与边界 |
|---|---|
| TestGenerationAgent | 规划并生成一轮测试，校验候选和历史通过测试保护；不启动 pytest |
| TestExecutionAgent | 核对交接文件，执行一次 pytest/coverage，分析失败并建议下一步；不直接改源码或测试 |
| TestQualityReviewAgent | 基础达标后检查规格场景和断言遗漏，核验发现引用，返回 approve/request_revision/request_review；不执行测试 |
| WorkflowRunner | 按定义调用节点，验证并提交结果、消费消息、限制轮次、路由、选择和导出 |
| ResultSummaryNode | 可注册的无模型尾部节点，观察已确定结论，展示扩展方式；不算 Agent |

三个 Agent 在 `agents/` 下并列，原 AgentDev 源码位于生成 Agent 的 `core/`。生成、执行与审查共享原数据模型和工具，避免复制出不一致的执行模型。详细迁移与导入见 [目录说明](docs/agent-layout.md)。

## 流程与分支

```mermaid
flowchart TD
    I[校验源码/规格并创建新任务] --> G[生成一轮候选]
    G --> PRE[执行前观察]
    PRE --> E[校验候选并执行/评估]
    E --> POST[执行后观察]
    POST --> B{基础结论}
    B -->|可修复且有预算| F[execution_feedback]
    F --> G
    B -->|疑似缺陷或规格疑问| H[needs_review]
    B -->|超时/无进展/预算等停止| T[partial 或 failed]
    B -->|真实全通过且覆盖达标| EN{开启质量审查?}
    EN -->|否| C[completed]
    EN -->|是| Q[质量审查]
    Q --> QA[核验规格矩阵并提交审查]
    QA --> OBS[审查后观察]
    OBS --> A{审查结论}
    A -->|approve| C
    A -->|request_review| H
    A -->|request_revision 且有预算/进展| QF[quality_feedback]
    QF --> G
    A -->|补充预算耗尽/无进展| T
    C --> O[确定业务结论和候选 → 结束阶段观察 → 核验与导出]
    H --> O
    T --> O
```

候选总量为 1–3 轮。修复测试、补充覆盖、补充质量场景各有 0–2 次反馈机会，生成与审查合计最多调用客户端 1–6 次。编排器在提交交接前核对剩余额度，只统计已接受的反馈。用完某类额度不会消耗其他类别的次数。全局限制仍然优先，不能发出无法执行的下一步。网络重试和格式修复另计请求数。

无效候选只评估，不启动 pytest。有效候选由执行 Agent 选择[本地或 Docker 后端](src/test_workflow/executors.py)，两者共用执行前检查、结构化结果核验、覆盖率映射和决策规则。Docker 只在容器内运行测试和覆盖率工具，宿主通过标准输入输出传输数据。容器无宿主目录挂载，使用非特权用户、禁网、只读根目录和有限临时空间。容器不可用时终止该节点。

审查仅针对基础测试全通过且覆盖达标的当前候选。阻塞发现必须带规格原文，引用的函数、测试名及代码片段须真实存在；这能验证引用来源，不能保证模型判断语义正确。人工问题不能自动转为批准。审查错误停止流程，不能以默认 approve 降级。

质量反馈送至下一轮生成时，保留已通过测试并新增场景；审查在同一候选上批准后才可完成。开启审查时，导出选择核对批准对象，避免以同分较早候选替代已批准的新候选。未开启审查时沿用历史候选选择策略；报告明确展示选中轮次与最新轮次。

### 规格证据为何需要单独统计

[购物车对照实验](evaluation/checkout-review/README.md)中，四组测试的行和分支覆盖率都达到 100%。其中三组漏检了输入顺序改变和重复调用多收费。为使审查理由可查，宿主从规格确定条款，从本轮已映射测试提取断言目录。审查 Agent 逐条选择证据或指出缺口。宿主再检查证据标识、测试快照、pytest 通过记录和未解决问题。没有证据的批准不能通过，人工复核和补充测试沿用原反馈路由。

报告把有证据的条款数除以本轮审查范围内的条款数。该指标依赖分条方式和语义判断，不能替代缺陷检出实验。详细字段见[通信协议](docs/protocol.md)。

## 通信与共享状态

节点统一实现 `run(context: AgentContext) -> AgentResult`，由 `AgentRegistry` 以稳定标识注册，`WorkflowDefinition` 声明顺序依赖和反馈边。节点读取独立状态快照，返回 StatePatch、消息及带 SHA-256 的相对产物引用；只有编排器提交共享状态。

交接包括 `candidate_ready`（生成→执行）、`execution_feedback`（执行→下轮生成）、`review_ready`（执行→审查）和 `quality_feedback`（审查→下轮生成）。协调者校验任务、候选、轮次、接收者、摘要、消息唯一性及消费状态。质量发现与批准绑定具体候选，不能套用到其他轮次。详见 [协议](docs/protocol.md)。

`workflow_status` 为 pending/running/finished/error，表示编排生命周期；`task_status` 为 completed/partial/needs_review/failed，表示测试业务结论。finished 不等于测试全部通过。全通过与覆盖达标、质量批准各自独立记录；无分支覆盖率为不适用，未知模型请求/token 保留 null 并提供已知小计。

## 持久化、报告与恢复边界

任务目录保存初始快照 `run.json`、当前快照 `state.json`、`events.jsonl`、`messages.jsonl`、`node_results/`、`handoffs/`、原 AgentDev 工作区、逐轮执行与审查证据，以及 `summary.json`、`report.md` 和可用的 `final/`。每个节点的 `context.json` 和 `result.json` 按轮次及节点名保存在同一目录。可恢复任务另存 `resume.json` 和必要的离线回复副本。

文件用临时文件加原子替换保存，Windows 临时占用进行有限重试，不借此重复模型调用或执行。执行前后核对源文件与候选摘要；输出必须属于当前任务且不能覆盖已有任务。`inspect --summary` 只读核验已保存产物、反馈与批准归属，不能续跑。

每个任务通过操作系统文件锁限制并发写入。`resume` 在原目录核对快照、证据和日志，按原始流程在内存中重建已提交的状态。只有到达一致的断点后才允许追加记录。若结果已写出而尚未提交，重新校验结果并接续提交。缺少结果的中断节点保留未完成的文件后重新执行。远程调用发出到本地保存之间发生中断时，仍可能重复产生费用。恢复规则见[通信协议](docs/protocol.md)。

## CLI、Web 与扩展

CLI 和 Web 共用生产流程。离线场景仅替换生成与审查客户端，实际运行 pytest 和 coverage。Web 演示只接受预置场景名与后端选择，源码、规格、回复和轮次由服务端配套提供。自定义任务使用 DeepSeek 客户端。工作台同一时间执行一个任务，页面轮询状态和日志。服务重启后从磁盘重建历史列表，用户可以查阅结果或继续暂停及意外中断的任务。报告层比较每对相邻候选的代码快照，Web 用文本展示差异和已消费的反馈来源。

运行图展示固定流程和节点证据。开发者可将观察节点插入执行前、执行后、审查后与业务结束后四个阶段。默认只读，可授予登记独立报告的权限。宿主拒绝扩展提交状态补丁、业务消息和模型用量。引入能改变业务结论的新 Agent 还须扩展契约、状态与受控路由。详见[扩展方法](docs/extensions.md)。

## 复用与验证策略

复用 AgentDev 的生成、校验、历史保护、真实执行、coverage、归因和业务模型，未把旧 `run_agent()` 整个闭环包装成单节点。生成与执行职责由新编排器分开调用单步能力；来源 57 文件、6 项先前补丁和目录迁移哈希分别有审计记录，见 [复用说明](docs/reuse.md)。

验证覆盖协议、门禁、状态和路由单元测试，CLI/HTTP 集成，固定响应配合本地和容器内真实 pytest 的完整场景，前端测试，以及隔离目录 wheel 安装。真实模型效果需要另行联网评估。参见[本次回归](evaluation/P1.md)和[历史课程验收](evaluation/FINAL_CHECK.md)。
