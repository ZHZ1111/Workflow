# 多 Agent 测试 Workflow

为单个 Python 文件生成 pytest 测试、真实执行测试与 coverage，并在有限轮次内根据反馈修订。测试生成 Agent 复用 AgentDev，执行 Agent 负责实测与归因，可选质量审查 Agent 在基础达标后检查规格场景遗漏。CLI 与 Web 使用同一工作流服务。

**建议从「发现折扣边界遗漏」开始。** 第一轮测试已覆盖两个分支，却没有验证金额恰好为 100 时能否打折。审查 Agent 指出缺口，生成 Agent 保留原测试、补充门槛断言。页面可对照两轮代码和逐条规格证据。

另一个可复跑的例子来自[三次真实模型购物车实验](evaluation/checkout-review/README.md)。四组测试在原程序上的行和分支覆盖率均为 100%。给程序分别注入两种缺陷后，仅收到审查反馈并补测的 A2 检出了两种缺陷。缺陷是根据该次反馈设计的，本例只检验新增断言的作用。

参见[流程与设计](Design.md)、[课程要求对照](evaluation/FINAL_CHECK.md)、[本次回归记录](evaluation/P1.md)和[如何插入扩展节点](docs/extensions.md)。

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

启动工作台后打开 <http://127.0.0.1:8765>，点击任一演示。所有演示使用随包提供的固定模型回复，实际执行 pytest 和 coverage。默认使用本机 Python，也可以先构建下方的 Docker 镜像并勾选「使用 Docker 执行测试」。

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

## 可选的 Docker 执行

在仓库根目录启动支持 Linux 容器的 Docker 引擎，首次使用时构建执行镜像。构建需要获取基础镜像和依赖，运行时只使用本地镜像。

```powershell
docker build -t test-workflow-runner:1 ./docker
.\.venv\Scripts\python.exe -m test_workflow run --demo --backend docker --source examples/validation.py --spec examples/validation.md
```

开启后，每轮把源码、候选测试和内置记录器送入临时容器。容器不挂载项目目录，不接收模型密钥，使用非 root 用户、只读根文件系统和禁网配置，限制为 1 CPU、384 MiB 内存、64 个进程和 64 MiB 临时空间。生成、审查和汇总仍在宿主机上完成。引擎或镜像不可用时会报告错误，不会自动改用本地执行。请仅运行可信输入，容器隔离也不能保证任意恶意代码安全。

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
| `--workflow 文件.json` | 加载[流程配置](examples/workflow.json)，可声明观察节点、审查、摘要、执行后端和预算 |
| `--backend local/docker` | 测试执行后端，默认 local |
| `--max-rounds 1..3` | 包括首轮在内的候选总轮数，默认 3 |
| `--repair-budget`、`--coverage-budget`、`--quality-budget` | 测试修复、覆盖补充、质量补测分别可反馈 0–2 次，各默认 2 |
| `--max-model-calls 1..6` | 生成与审查客户端合计调用上限，默认 6 |
| `--pause-after 节点名` | 在指定核心节点首次提交后暂停，可选 `test_generation`、`test_execution`、`test_quality_review` |
| `--timeout 1..300` | 单轮 pytest 超时秒数，默认 60 |
| `--output 新目录` | 完整任务目录；拒绝覆盖已有目录 |
| `--with-quality-review` | 基础测试与覆盖达标后调用第三个 Agent，默认关闭 |
| `--with-summary` | 添加无模型摘要扩展节点，不计作第四个 Agent |
| `--fixture 文件.json` | 离线生成候选，可按轮重复指定 |
| `--review-fixture 文件.json` | 离线审查响应，可重复，需要 `--demo` 且已开启质量审查 |

同一选项优先使用命令行显式值，再读取 JSON。未指定的轮数和超时沿用真实模型配置或离线默认值。Web 的「自定义任务」也能设置各项预算。三类反馈独立扣减，仍受总轮数与调用上限约束。把质量补测预算设为 0 仍允许审查，只会阻止根据审查再生成。离线回复同样计入客户端调用，网络重试另计。可在 `summary.json` 的 `budgets` 查看用量与阻止下一步的限制。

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

## 暂停、查找和恢复任务

在 Web 运行中点击「在节点完成后暂停」。显示「已暂停」后可关闭页面或重启服务，从「历史任务」选择原任务并点击「继续运行」。如果已完成最后一步，直接查看结果即可。重启服务不会自动发起新的模型请求。

在 PowerShell 中用[示例配置](examples/workflow.json)复现同一流程。这里使用新目录名，方便直接按路径恢复并多次练习。

```powershell
$data = "src/test_workflow/demo/data"
$task = "outputs/lesson-$([guid]::NewGuid().ToString('N'))"
.\.venv\Scripts\python.exe -m test_workflow run --demo --workflow examples/workflow.json `
  --source "$data/quality_boundary.py" --spec "$data/quality_boundary.md" `
  --fixture "$data/quality_boundary_round_01.json" --fixture "$data/quality_boundary_round_02.json" `
  --review-fixture "$data/boundary_revision.json" --review-fixture "$data/boundary_approve.json" `
  --output $task --pause-after test_quality_review
.\.venv\Scripts\python.exe -m test_workflow resume $task
.\.venv\Scripts\python.exe -m test_workflow inspect $task --summary
```

首轮审查后状态为 `paused`，尚未导出最终报告。继续后应在第二轮完成，规格证据从 2/3 提升至 3/3。`extensions` 里有三类观察报告各两份和一份结果摘要。需要换用容器时，在首条 `run` 命令中增加 `--backend docker`。

对于默认输出目录，运行 `python -m test_workflow history` 列出 CLI 和 Web 任务，再用 `python -m test_workflow resume <run_id>` 恢复标记为 `resumable` 的任务。请使用项目虚拟环境的 Python。自定义 `--output` 目录按路径恢复。保留原始源码、规格、任务目录和 Web 输入目录。真实模式需重新提供相同模型配置，使用非默认凭据文件时给 `resume` 加上 `--env-file`。

恢复前会核验已保存的节点结果和输入。已提交的生成、测试和审查不会重复执行。进程意外退出且远程请求尚未保存结果时，手动恢复可能再次调用模型并产生费用。已结束任务及缺少恢复记录的旧任务只供查看。详细规则见[通信协议](docs/protocol.md)。

## 输出与结论

默认 CLI 输出为 `outputs/workflow/<run_id>/`，Web 输出为 `outputs/web/<job_id>/`。每次运行保存状态、消息、事件、节点 Context/Result、逐轮计划/测试/执行/覆盖/审查证据，以及 `summary.json`、`report.md`；可用候选导出到 `final/test_subject.py`，并附带 `subject.py`。

```powershell
.\.venv\Scripts\python.exe -m test_workflow inspect <任务目录> --summary
```

`inspect` 只读核验已有证据。`completed` 表示完成，`partial` 表示未完全达标，`needs_review` 表示需要人工复核，`failed` 表示无可用结果。退出码为 0（完成或按要求暂停）、1（其他业务结论或节点错误）、2（输入、配置或持久化错误）。疑似缺陷样例退出 1 是预期行为。

输入须包含单个不超过 128 KiB、含 1–5 个顶层同步函数的 `.py` 文件，以及非空 UTF-8 行为规格。不支持顶层类、异步、多文件工程、相对或通配符导入、第三方依赖。默认目标为行覆盖 ≥90%、有分支时分支覆盖 ≥80%。这些是项目选择。使用本地后端时测试拥有当前用户的执行权限，独立目录仅隔离任务文件。

## 验证与提交准备

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
node --test tests/web/*.test.cjs
.\.venv\Scripts\python.exe evaluation/checkout-review/replay.py
.\.venv\Scripts\python.exe scripts/verify_workflow.py
.\.venv\Scripts\python.exe scripts/verify_quality_acceptance.py
.\.venv\Scripts\python.exe scripts/verify_quality_install.py
.\.venv\Scripts\python.exe scripts/verify_p1.py
# Docker 引擎已启动并已构建镜像时执行
.\.venv\Scripts\python.exe scripts/verify_p1.py --backend docker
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
  config.py, budgets.py   声明式配置与反馈计数
  executors.py            本地与 Docker 测试后端
  history.py, recovery.py 历史索引、写入锁和节点恢复
  nodes/                  观察报告与无模型摘要
  web_static/, demo/      页面资源与离线客户端/样例
docker/                   测试镜像与容器执行入口
tests/                    Workflow 回归；agentdev/ 为原项目回归
examples/                 源码/规格/候选/协议样例（测试依赖，保留）
docs/                     当前协议、扩展、复用说明；agentdev/ 为来源元数据
evaluation/               最终验收、演示与来源审计；历史记录有明确标注
scripts/                  安装、验收与演示
```

进一步阅读：[设计](Design.md)、[Agent 目录](docs/agent-layout.md)、[通信协议](docs/protocol.md)、[扩展方法](docs/extensions.md)、[AgentDev 复用](docs/reuse.md)、[历史证据说明](evaluation/history.md)。
