# 多 Agent 测试 Workflow

为单个 Python 文件生成 pytest 测试、真实执行测试与 coverage，并在有限轮次内根据反馈修订。测试生成 Agent 复用 AgentDev，执行 Agent 负责实测与归因，可选质量审查 Agent 在基础达标后检查规格场景遗漏。CLI 与 Web 使用同一工作流服务。

**建议从「发现折扣边界遗漏」开始。** 第一轮测试已覆盖两个分支，却没有验证金额恰好为 100 时能否打折。审查 Agent 指出缺口，生成 Agent 保留原测试、补充门槛断言。页面可对照两轮代码和逐条规格证据。

另一个可复跑的例子来自[三次真实模型购物车实验](evaluation/checkout-review/README.md)。四组测试在原程序上的行和分支覆盖率均为 100%。给程序分别注入两种缺陷后，仅收到审查反馈并补测的 A2 检出了两种缺陷。缺陷是根据该次反馈设计的，本例只检验新增断言的作用。

参见[流程与设计](Design.md)、[课程要求对照](evaluation/FINAL_CHECK.md)、[本次回归记录](evaluation/P0.md)和[如何插入扩展节点](docs/extensions.md)。

## 安装

要求 **CPython 3.13**；仅前端开发测试需要 Node.js（CI 使用 24）。在仓库根目录执行：

```powershell
python scripts/bootstrap.py
.\.venv\Scripts\python.exe -m pip check
```

等价手工步骤：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
```

Linux/macOS 将 `.venv\Scripts\python.exe` 换为 `.venv/bin/python`。首次安装需要取得锁定依赖；提交包包含源代码，不包含 Python、虚拟环境或完整离线依赖库。只安装根项目这一个包，不另行安装旧 `testgen-agent`。

## 不需要密钥的快速验证

启动工作台后打开 <http://127.0.0.1:8765>，点击任一演示。所有演示使用随包提供的固定模型回复，实际在本机执行 pytest 和 coverage。

```powershell
.\.venv\Scripts\python.exe -m test_workflow web --port 8765
```

| 场景 | 观察重点 |
|---|---|
| 计算总价 | 单轮完成，下载测试和报告 |
| 补齐成绩分支 | 执行 Agent 反馈缺失分支，第二轮代码新增用例 |
| 发现折扣边界遗漏 | 查看 R03 的阻塞原因、反馈消费记录和新增断言，规格证据从 2/3 变为 3/3 |
| 保留失败断言 | 流程正常结束，业务状态为 `needs_review`，保留疑似缺陷供人工复核 |

也可在 CLI 上直接运行前三类基础流程和质量审查回放。

```powershell
# 一轮完成：生成 → 执行 → 导出
.\.venv\Scripts\python.exe -m test_workflow run --demo --source examples/calculation.py --spec examples/calculation.md
# 两轮反馈：执行 → 生成补充 → 再执行
.\.venv\Scripts\python.exe -m test_workflow run --demo --source examples/validation.py --spec examples/validation.md --with-summary
# 疑似源码缺陷：保留失败断言，needs_review，预期退出码为 1
.\.venv\Scripts\python.exe -m test_workflow run --demo --source examples/discount.py --spec examples/discount.md
# 三 Agent 二轮协作：首轮覆盖达标但遗漏边界 → 审查反馈 → 补充 → 批准
.\.venv\Scripts\python.exe scripts/prepare_quality_demo.py
```

最后一条命令同时生成 [45 秒证据回放](evaluation/quality-review-demo.html) 和新的本地运行证据。该 HTML 是离线回放，不是录制视频，也不证明真实模型的审查质量。CLI 的 `run --demo` 使用生产 Agent 与编排器，仅替换模型客户端；历史 `demo` 子命令是协议假节点示例。

## 自定义任务与真实模型

首次配置时复制 `.env.example` 为 `.env`，填写 `LLM_MODEL` 和 `DEEPSEEK_API_KEY`；已有 `.env` 时直接编辑，避免覆盖。

```powershell
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m test_workflow.agents.test_generation.core --check-config
.\.venv\Scripts\python.exe -m test_workflow run --source examples/calculation.py --spec examples/calculation.md --env-file .env --with-quality-review
.\.venv\Scripts\python.exe -m test_workflow web --port 8765
```

在 Web 展开「自定义任务 · DeepSeek」，粘贴源码和行为规格，按需勾选质量审查。较完整的输入见 [checkout.py](examples/checkout.py) 与 [checkout.md](examples/checkout.md)。工作台一次执行一个任务，展示固定运行图、节点与反馈状态、逐轮覆盖、审查证据、模型用量和产物下载。

真实模式会把源码、规格、生成测试及必要执行反馈发送到配置的模型服务，可能产生费用。密钥仅在服务端读取。页面初始化时会查询配置是否可用，离线任务无需配置，也不会发送模型请求。配置优先级为显式 CLI 参数、进程环境、指定 `.env`、默认值。

| 参数 | 用途 |
|---|---|
| `--max-rounds 1..3` | 所有修复与质量补充共享的候选轮次预算，默认 3 |
| `--timeout 1..300` | 单轮 pytest 超时秒数，默认 60 |
| `--output 新目录` | 完整任务目录；拒绝覆盖已有目录 |
| `--with-quality-review` | 基础测试与覆盖达标后调用第三个 Agent，默认关闭 |
| `--with-summary` | 添加无模型摘要扩展节点，不计作第四个 Agent |
| `--fixture 文件.json` | 离线生成候选，可按轮重复指定 |
| `--review-fixture 文件.json` | 离线审查响应，可重复；要求 `--demo --with-quality-review` |

离线启用审查必须显式给出审查 fixture，缺失、耗尽或格式错误均不会默认批准。例如：

```powershell
.\.venv\Scripts\python.exe -m test_workflow run --demo --source examples/calculation.py --spec examples/calculation.md --with-quality-review --review-fixture src/test_workflow/demo/data/quality_approve.json
```

## 如何读规格覆盖矩阵

启用审查后，可以像[折扣规格](src/test_workflow/demo/data/quality_boundary.md)一样给关键条款编号。每行一条，最多 80 条，编号在单份规格内唯一。

```markdown
- [R01] 金额为 50 时返回 50。
- [R02] 金额为 150 时返回 135。
- [R03] 金额恰好为 100 时返回 90。
```

给出编号时，只有标记条款计入分母，其他内容仍交给审查者阅读。未编号时，DeepSeek 审查优先从列表中提取条款，没有列表时读取正文行。旧版未编号的离线回复和历史任务不补造矩阵。

展开条款可核对场景、测试函数、行号和断言，或查看阻塞发现。系统核验引用与本轮真实通过的测试对应。断言是否充分验证了该条款仍由审查者判断。规格证据率与行、分支覆盖率分别统计。

在仓库根目录用 PowerShell 重现第三个演示，无需启动 Web。

```powershell
$data = "src/test_workflow/demo/data"
.\.venv\Scripts\python.exe -m test_workflow run --demo --with-quality-review --with-summary `
  --source "$data/quality_boundary.py" --spec "$data/quality_boundary.md" `
  --fixture "$data/quality_boundary_round_01.json" --fixture "$data/quality_boundary_round_02.json" `
  --review-fixture "$data/boundary_revision.json" --review-fixture "$data/boundary_approve.json"
```

## 输出与结论

默认 CLI 输出为 `outputs/workflow/<run_id>/`，Web 输出为 `outputs/web/<job_id>/`。每次运行保存状态、消息、事件、节点 Context/Result、逐轮计划/测试/执行/覆盖/审查证据，以及 `summary.json`、`report.md`；可用候选导出到 `final/test_subject.py`，并附带 `subject.py`。

```powershell
.\.venv\Scripts\python.exe -m test_workflow inspect <任务目录> --summary
```

`inspect` 只读核验已有证据；服务重启后也可读取任务，但不会续跑。`completed` 表示完成，`partial` 表示未完全达标，`needs_review` 表示需要人工复核，`failed` 表示无可用结果。退出码分别为 0（completed）、1（其他业务结论或节点错误）、2（输入/配置/持久化错误）。疑似缺陷样例退出 1 是预期行为。

输入须包含单个不超过 128 KiB、含 1–5 个顶层同步函数的 `.py` 文件，以及非空 UTF-8 行为规格；仅有源码不足以确定期望行为。不支持顶层类、异步、多文件工程、相对/通配符导入或第三方依赖。默认目标为行覆盖 ≥90%、有分支时分支覆盖 ≥80%；这些是工程选择，并非课程硬性指标。生成测试在本机执行，使用可信输入；独立目录不构成恶意代码沙箱。

## 验证与提交准备

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
node --test tests/web/*.test.cjs
.\.venv\Scripts\python.exe evaluation/checkout-review/replay.py
.\.venv\Scripts\python.exe scripts/verify_workflow.py
.\.venv\Scripts\python.exe scripts/verify_quality_acceptance.py
.\.venv\Scripts\python.exe scripts/verify_quality_install.py
```

wheel 验证离线构建并在隔离 `--target` 目录安装，用 `python -I` 检查真实 pytest/质量流程，第三方依赖复用当前锁定环境；不应称作全新依赖环境安装。`verify_install.py` 另提供全新虚拟环境验证，需要下载依赖。GitHub Actions 配置 Windows/Linux 回归，远端通过状态以实际 CI 记录为准。

交付源码时排除 `.env`、虚拟环境、缓存、构建和原始运行目录。保留 `.env.example`、锁定依赖和脱敏后的验收证据。

## 目录

```text
src/test_workflow/
  agents/
    test_generation/      生成 Agent；core/ 复用 AgentDev
    test_execution/       执行 Agent
    test_quality_review/  质量审查 Agent
  adapters/               节点与复用能力适配
  workflow.py             顺序编排、分支与有限反馈
  service.py              CLI/Web 共用服务
  contracts.py, state.py  类型化交接与共享状态
  quality_*.py            审查契约、客户端、证据与路由
  nodes/                  无模型摘要扩展
  web_static/, demo/      页面资源与离线客户端/样例
tests/                    Workflow 回归；agentdev/ 为原项目回归
examples/                 源码/规格/候选/协议样例（测试依赖，保留）
docs/                     当前协议、扩展、复用说明；agentdev/ 为来源元数据
evaluation/               最终验收、演示与来源审计；历史记录有明确标注
scripts/                  安装、验收与演示
```

进一步阅读：[设计](Design.md)、[Agent 目录](docs/agent-layout.md)、[通信协议](docs/protocol.md)、[扩展方法](docs/extensions.md)、[AgentDev 复用](docs/reuse.md)、[历史证据说明](evaluation/history.md)。
