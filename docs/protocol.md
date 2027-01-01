# Agent 通信与共享状态协议

三个 Agent 通过类型化 Context/Result、消息及共享状态协作，定义以 [contracts.py](../src/test_workflow/contracts.py)、[state.py](../src/test_workflow/state.py) 和 [quality_contracts.py](../src/test_workflow/quality_contracts.py) 为准。

## 单写入交接

1. 编排器读取当前已提交状态，选出该节点尚未消费的合法消息，保存 Context。
2. 节点从快照和任务内证据读取输入，执行本职工作，返回 AgentResult 提案。
3. 编排器保存 Result，验证任务/节点/轮次/候选及产物摘要，验证补丁和消息语义。
4. 验证成功后提交新状态，标记 inbox 消息已消费，追加事件；失败则停止依赖步骤。

| 对象 | 内容与约束 |
|---|---|
| AgentContext | run_id、agent_id、轮次、工作区、状态快照及 inbox；不包含 API 密钥 |
| AgentResult | 状态、受限 StatePatch、消息、产物引用、评估与安全遥测；错误不得携带成功补丁 |
| ArtifactRef | 任务内相对路径、种类、轮次/候选和 SHA-256；防越界与文件替换 |
| WorkflowState | 原业务历史、节点记录、消息/消费集合、编排与业务状态、审查记录 |
| ExecutionAssessment | 一轮真实执行、coverage、问题及建议；未执行不能编造覆盖 |
| QualityAssessment | 当前候选的审查决策、引用核验、阻塞发现、遥测与保存证据 |

## 消息类型

| 类型 | 发送者 → 接收者 | 消费时机 |
|---|---|---|
| candidate_ready | test_generation → test_execution | 同轮，候选已校验并保存 |
| execution_feedback | test_execution → test_generation | 下一轮生成，携带执行/覆盖缺口和保护测试 |
| review_ready | test_execution → test_quality_review | 同轮，基础达标且开启审查 |
| quality_feedback | test_quality_review → test_generation | 下一轮补充，携带有规格依据的场景遗漏 |

消息校验任务标识、轮次、候选、发送与接收节点、允许的反馈边、负载与产物摘要。ID 唯一，重复或错投消息不得消费；下一轮反馈必须来自上一轮。生成候选无效或存在规格疑问时，执行节点可以只作评估而不要求正常 candidate_ready。

## 审查契约

ReviewDecision 的 verdict 仅为 approve/request_revision/request_review。approve 不允许未解决阻塞发现或疑问；request_revision 需要有依据且可执行的阻塞补充建议；request_review 需要具体问题和规格证据。引用核验检查函数/测试名、规格原文、测试片段是否真实存在，不替代语义评判。审查失败、缺响应或证据不符均不得默认批准。

批准与反馈绑定候选，只有当前有效批准才能支撑质量完成和导出。质量补充仍须通过原候选校验与历史通过测试保护。

### 规格条款和证据

宿主在 [requirements.py](../src/test_workflow/requirements.py) 中确定条款与可引用的断言。优先读取独占一行的 `[R01] 规格原文`，也允许前置 Markdown 列表标记。无显式编号且启用 `auto_requirements` 时优先用列表项，其次用正文行，按中文分号拆分。标题、代码围栏内容和表格不作为自动列表项。无可提取正文时回退到整份规格。上限 80 条。生产 DeepSeek 审查自动开启此选项，旧记录默认关闭。

`ReviewDecision.matrix` 必须恰好列出所有条款，每个编号一次。条款的文本、测试内容和行号由宿主解析，审查者只返回编号和引用。

| 状态 | 示例 | 提交条件 |
|---|---|---|
| 有证据 | `{"requirement_id":"R03","status":"covered","evidence_id":"test_at_threshold@10.4"}` | 来自本轮已映射测试的直接断言或 `pytest.raises` 语句，并有真实通过记录 |
| 缺失 | `{"requirement_id":"R03","status":"missing","finding_id":"boundary-100"}` | 关联引用对应条款原文的阻塞发现，禁止批准 |
| 待复核 | `{"requirement_id":"R03","status":"uncertain","finding_id":"ambiguous-limit"}` | 关联规格歧义和具体问题，进入人工复核 |

校验以当轮候选和已登记的 `pytest_result.json` 为准，在提交、读取上一轮反馈、最终批准和只读检查时执行。结构可核对，不能推断每个断言的语义是否充分。引用格式为测试名、行号和 Python AST 列偏移。目录保守排除嵌套函数、条件分支内的断言和常量断言。没有矩阵的历史回复保留原序列化格式。

摘要 `round_details[].quality.matrix` 提供分母、证据数、百分比和解析后的条目。Web 只展示核验通过的矩阵。`test_diffs` 按相邻轮次比较生成代码，缺少一侧代码时标为不可比较，反馈标签依据下一轮的真实消息消费记录。

## 记录与兼容

状态与 JSONL 各自落盘，节点 Context/Result 和证据可串联查看。摘要当前版本为 1.2，`model_usage` 区分 generation/review/total；未知请求量或 token 保留 null，不伪装成零。业务生成请求计数与总请求分别保留。

`inspect --summary` 验证并只读重建摘要；旧任务缺少质量字段时按默认关闭兼容。示例 [examples/contracts](../examples/contracts) 包含不同历史版本，供自动测试验证兼容性，不作为跨机器启动参数。当前协议以代码模型为准，不把旧 Schema 当成完整现行契约。

## 反馈预算与断点

`feedback_budget` 以已提交的反馈为单位。执行建议修复测试计入 `repair`，补充遗漏用例计入 `coverage`，审查要求修改计入 `quality`。生成和审查各消耗一次客户端调用额度，离线调用也计入。达到独立上限时保留节点提案和评估证据，拒绝提交不能消费的反馈或审查交接，`state.budget_stop` 与 `summary.budgets.blocked` 标明类别或 `model_calls`。业务停止原因沿用 `round_limit_reached`。若先达到总轮数，则由原轮次规则负责停止。

1. 仅编排器提交共享状态。可恢复的生产任务在 `resume.json` 中记录初始快照摘要、摘要节点开关和离线回复摘要。模型凭据不会写入恢复文件。真实模式恢复时重新读取配置并核对模型信息。
2. `node_finished` 对应节点提交。暂停只在节点完成后生效，状态为 `paused`，保留已提交的反馈及消费记录。意外退出后，磁盘的 `pending` 或 `running` 快照若已无写入者，在历史列表显示为 `interrupted`。可恢复性以实际存在的恢复记录和恢复时验证为准。
3. [恢复器](../src/test_workflow/recovery.py)取得任务锁后，核对原输入、快照、登记产物、事件序号和消息。它从初始状态沿同一条路由重建状态，逐节点检查上下文、结果、权限与消息归属。在 `last_event_seq` 处须与已保存快照一致，才可写入后续步骤。
4. JSONL 与快照分别写入。超过快照位置的日志和未完成步骤的残留文件保存在 `interrupted/` 中。已有完整结果可复用，未保存结果的步骤才会重试。外部请求若已发送但未留下结果，恢复可能再次计费。已结束的任务、历史版本缺少恢复文件的任务，以及注入自定义 Python 客户端或扩展实例的任务不支持继续执行。

`GET /api/runs` 返回本项目的 Web 任务。`POST /api/runs/{id}/pause` 和 `POST /api/runs/{id}/resume` 接收空 JSON 对象，成功受理返回 202。通过 `GET /api/runs/{id}` 查询实际状态和结果。服务重启不会主动发出模型请求。原始任务及输入目录含源码、规格与生成内容，只应在本地保留，恢复时使用可信的原目录。
