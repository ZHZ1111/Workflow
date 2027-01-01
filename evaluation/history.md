# 历史证据说明

当前改动与验证见 [P1 回归记录](P1.md)和[脱敏结果](p1-results.json)。上一版的四项改进见 [P0 回归记录](P0.md)。[课程要求对照](FINAL_CHECK.md)、[final-results.json](final-results.json)、final-tests.xml 和 source-manifest.sha256 保留 10 月 19 日验收时的状态，便于对照版本变更。

| 文件 | 保留目的 |
|---|---|
| acceptance.json | 早期两个 Agent 的离线矩阵与三个真实模型案例 |
| verification.json | CLI/Web 工程验收、真实模型案例和当时的新虚拟环境安装记录 |
| quality-review-s8.json、quality-review-s8-trace.json | 质量审查 Q01–Q20 矩阵和受控反馈证据，历史全量 1029 项 |
| agent-layout-20261019.json | 三 Agent 并列迁移后的 1037 项回归与单包安装验证 |
| quality-demo-trace.json、quality-review-demo.html | 当前可重生成的固定响应二轮审查演示；真实 pytest，零模型请求 |

后续整理的[购物车实验](checkout-review/README.md)收录了三次真实模型质量审查的脱敏记录、四组原始测试和独立复测脚本。历史 JSON 可能指向本地 outputs 或旧目录。跨机器复现请使用实验目录里的脚本和快照。
