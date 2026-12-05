# Repository Guidelines

本文件是项目常驻 AI/流程规则入口（兼容 Claude Code / Codex / Antigravity）。项目概览与运行命令见 `README.md`；文档索引见 `docs/README.md`；详细操作细则见 `docs/review/ai-workflow.md`。

## Project Context
- Languages: {languages}
- Entry candidates: {entrypoints}
- Test commands: {test_commands}

## Hard Guardrails (Always-On)
1. **只读诊断红线（Read-Only Analysis Guard）**：当用户**仅请求分析原因、查看日志、排查报错或评估方案**且未明确指令修改代码时，保持**严格只读**——只输出证据时间线、竞争假设与最小验证命令，**严禁编辑或写入任何工作树文件**。
2. **三条证据红线**：
   - **闭环验证**：任何“已完成 / 已修复 / 已验证 / GO”声明必须附匹配当前 `HEAD` 的可执行证据；缺证据按词表强制降级（`done -> implemented but unverified`、`root cause -> working hypothesis`、`GO -> needs more evidence`）。
   - **事实驱动**：未验证的归因只能叫 `hypothesis`，不得写成 `root cause`。
   - **Scope 内穷尽**：宣称“无法完成 / 不可测”前，必须在当前 scope 内给出可运行或可观察的证伪条件。
3. **并发上限**：单批并行子代理严格 **≤ 4**。
4. **安全卫生**：严禁提交或回显密钥、Cookie、私钥、真实 token 或本地敏感配置。
5. **最小改动与 TDD**：先 Ask（规划范围 + 避坑检索），再 Code（观察式红灯 -> 最小绿灯 -> 必要重构）；禁止“顺手重构”无关模块；`SKIP` 绝不计为测试通过。

## Execution Posture（默认推进直至当前 Scope 闭环）
- 目标、范围与 DoD 清晰时直接执行至当前可评审单元完成，不做礼貌性停顿询问。
- 仅在遇到真实需求歧义、不可逆/高风险操作、缺失无法推断的外部输入或重大架构 trade-off 时停下来确认。

## Task-Tier & 8-Element Contract
- `T0`：纯事实查询 / 只读诊断（零文件改动）
- `T1`：单文件、低风险改动（最小验证）
- `T2`：跨 2+ 文件或接口/数据契约变更（强制 8 要素 spec）
- `T3`：runtime / deploy / auth / 生产默认配置 / 不可逆迁移 / `GO-NO-GO`（T2 要求 + 回滚方案 + 运行态验收）
- **8 要素（T2/T3 强制）**：`WHY` / `WHAT` / `WHERE` / `HOW MUCH` / `TRUTH / PROXY` / `PITFALLS HIT` / `DONE` / `DON'T`

## Workflows & Document Hygiene
- 详细 Ask→Code、Pack 模板与归档闭环见 `docs/review/ai-workflow.md`（单一真源，本文件不重复）。
- 每轮结束更新 `docs/task/progress.md`（建议 ≤ 100 行，旧轮次归档至 `docs/task/archive/`）；Bugfix 同步更新活跃 `pitfalls.md`（`docs/task/pitfalls.md` 或 `docs/qa/pitfalls.md`，建议 ≤ 250 行）。
- 提交前读取 `git status` 与相关 diff；用户说 `continue` 时直接从 `docs/task/progress.md` 下一步继续。
- 正式发布/合并 `GO` 必须基于洁净工作树的不可变 `(base_sha, candidate_sha)` 与非作者机械重跑（`devflow_check.py --mode close --run-cmd`）；脏工作树预审结论上限恒为 `Partial`。

## Navigation Map
- `README.md` / `docs/README.md` — 项目与文档入口
- `docs/task/progress.md` — 活跃任务游标
- `docs/sprint/` — Sprint 设计与 Pack 卡片
- `docs/qa/pitfalls.md`（或 `docs/task/pitfalls.md`）— 活跃坑位卡片
- `docs/review/ai-workflow.md` — 完整工作流与 Pack 模板
