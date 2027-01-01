# 扩展节点与流程

Agent 统一实现同步 `run(context: AgentContext) -> AgentResult`，注册表按稳定标识查找实例，流程定义声明执行顺序和反馈边。生产代码见 [base.py](../src/test_workflow/agents/base.py)、[registry.py](../src/test_workflow/registry.py)、[definitions.py](../src/test_workflow/definitions.py)。

## 已实现的扩展

质量审查 Agent 是正式的第三个 Agent，可在 CLI 用 `--with-quality-review` 或 Web 复选框启用，默认关闭。它能通过受控反馈影响下一轮生成和最终结论；相关质量契约、状态、校验和路由均已加入，不能用一个普通尾部节点冒充同等能力。

ResultSummaryNode 是无模型尾部节点，通过 `--with-summary` 开启，与质量审查可组合。它读取已确定的业务结论、保存摘要并返回产物引用，不改候选、反馈、最终选择或业务结论；它不计为第四个 Agent。

```powershell
.\.venv\Scripts\python.exe -m test_workflow run --demo --with-summary --source examples/validation.py --spec examples/validation.md
```

## 用 JSON 组合内置节点

通过 `run --workflow examples/workflow.json` 读取[示例配置](../examples/workflow.json)。`quality_review_enabled` 开启审查，`with_summary` 注册结果摘要。`observers` 最多声明 12 个[内置观察节点](../src/test_workflow/nodes/observer.py)，同阶段按列表顺序调用。每项用 `agent_id` 指定唯一名称，用 `phase` 指定下表中的阶段。名称忽略大小写去重，并保留三个核心角色和 `result_summary`。

默认 `writes` 为 `none`。指定 `report` 后写出独立 JSON，包含所处阶段、当轮测试映射数、通过数、行与分支覆盖、审查状态和已提交消息数。尚未执行的指标为 `null`。配置不接受脚本、导入路径、凭据或用户指定的执行镜像。示例可直接按 [README](../README.md) 的暂停步骤运行，恢复时沿用原配置。

## 在 Python 中添加自定义观察节点

给 `run_workflow` 传入定义和实例即可。编排器按阶段调度，同一阶段按注册顺序执行。阶段和写入权限各自独立。

| `phase` | 何时调用 | 可读取的新增信息 |
|---|---|---|
| `before_execution` | 每轮生成提交后 | 候选、测试计划、校验结果 |
| `after_execution` | 每轮执行或评估提交后，路由前 | 通过数、覆盖率或没有执行的原因 |
| `after_review` | 当轮实际提交审查结果后 | 最新审查结论及反馈，要求流程启用质量审查 |
| `after_workflow`（默认） | 业务结论确定后、报告导出前一次 | 业务状态、停止原因、选中轮次 |

以下示例运行两轮，在每轮执行后打印测试结果。末尾的 `audit` 另获一次报告写入权限。

```python
from pathlib import Path
from test_workflow.config import WorkflowConfig
from test_workflow.contracts import AgentResult
from test_workflow.definitions import NodeDefinition
from test_workflow.nodes.result_summary import ResultSummaryNode
from test_workflow.service import DATA_ROOT, fixture_client, run_workflow

class ShowProgress:
    def run(self, context):
        execution = context.state.agent_state.history[-1].execution
        print(context.round, execution.passed if execution else "未执行")
        return AgentResult(agent_id=context.agent_id, run_id=context.run_id, round=context.round)

state = run_workflow(
    source=DATA_ROOT / "validation.py", specification=DATA_ROOT / "validation.md",
    output=Path("outputs/extensions"), exact_output=False,
    config=WorkflowConfig(mode="offline"), client=fixture_client("validation"),
    extensions=(
        (NodeDefinition(agent_id="watch", phase="after_execution"), ShowProgress()),
        (NodeDefinition(agent_id="audit", writes="report"), ResultSummaryNode()),
    ),
)
print(state.run_dir / "extensions" / f"{state.current_round:02d}" / "audit.json")
```

### 权限如何生效

默认 `writes="none"`，扩展只能返回空业务提案。显式授予 `writes="report"` 后可以登记 `kind="report"` 的新产物，路径限于 `extensions/{两位轮次}/{agent_id}.json` 或同名子目录。仍需提交对应候选、轮次与 SHA-256。拒绝冒用其他节点的路径、覆盖已登记文件、发送消息、修改业务状态或提交模型用量。错误结果同样受检。

观察节点读取快照，不能订阅或消费核心消息。节点出错会终止流程并记入日志，尾部阶段不保证在异常退出时执行。这些检查约束编排器接受的提案，Python 插件仍和主程序运行在同一进程，只加载可信实现。

底层接口可用 `definition.with_extension(node)` 配合 `registry.register(node.agent_id, instance)`。重复标识、替换核心角色、未开启审查却指定审查后阶段等配置会在运行前被拒绝。回归用例见 [test_extensions.py](../tests/test_extensions.py)。

## 增加会改变结论的新 Agent

除注册节点外，还须设计严格输入输出和证据契约，扩展状态与受限 StatePatch，声明消息与路由，验证反馈归属和消费时机，定义预算/无进展/错误停止条件，再同步报告、CLI/Web 和测试。质量审查就是这一类扩展的现有例子。

当前核心生成/执行语义和质量审查插入点明确固定；支持受约束的顺序扩展与有限反馈，不是任意 DAG 或并行调度器。声明 receives_from 必须有真实合法消息，不能只声明依赖而不发送交接。
