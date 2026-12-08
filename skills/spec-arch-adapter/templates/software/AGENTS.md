# Repository Guidelines

本文件是 `__PROJECT_NAME__` 的常驻 AI 与工程流程规则入口（兼容 Claude Code / Codex / Antigravity）。项目概览与运行命令见 [README.md](README.md)。

## Project Context
- Languages: `__LANGUAGES__`
- Entry candidates: `__ENTRYPOINTS__`
- Manifests: `__MANIFESTS__`
- Test commands: `__TEST_COMMANDS__`

## Hard Guardrails (Always-On)
1. **只读诊断红线（Read-Only Analysis Guard）**：当用户仅请求分析原因、查看日志、排查报错或评估方案且未明确指令修改代码时，保持严格只读——只输出证据时间线、竞争假设与最小验证命令，严禁修改任何工作树文件。
2. **三条证据红线**：
   - **闭环验证**：任何“已完成 / 已修复 / 已验证 / GO”声明必须附匹配当前 `HEAD` 的可执行证据；缺证据按词表强制降级（`done -> implemented but unverified`、`root cause -> working hypothesis`、`GO -> needs more evidence`）。
   - **事实驱动**：未验证的归因只能称 `hypothesis`，不得写成 `root cause`。
   - **Scope 内穷尽**：宣称“无法完成 / 不可测”前，必须在当前 scope 内给出可运行或可观察的证伪条件。
3. **并发上限**：单批并行子代理严格 **≤ 4**。
4. **安全卫生**：严禁提交或回显密钥、Cookie、私钥、真实 token 或本地敏感配置。
5. **最小改动与 TDD**：先 Ask（规划范围 + 避坑检索），再 Code（观察式红灯 -> 最小绿灯 -> 必要重构）；禁止“顺手重构”无关模块；`SKIP` 绝不计为测试通过。

## Execution Posture
- 目标、范围与 DoD 清晰时直接执行至当前可评审单元完成，不做礼貌性停顿询问。
- 仅在遇到真实需求歧义、不可逆/高风险操作、缺失无法推断的外部输入或重大架构 trade-off 时停下来确认。

## Task-Tier & 8-Element Pack Contract
- `T0`：纯事实查询 / 只读诊断（零文件改动）
- `T1`：单文件低风险改动（Pack 必填 `WHAT` / `WHERE` / `DONE`）
- `T2`：跨 2+ 文件或接口/数据契约变更（Pack 必填完整 8 要素）
- `T3`：runtime / deploy / auth / 生产默认配置 / 不可逆迁移 / `GO-NO-GO`（Pack 必填 8 要素 + `Rollback`）

多任务或高风险改动在 `docs/sprint/sprintN.md` 中使用具体 Tier（`T1` / `T2` / `T3`，禁止留空或写未定 `T2/T3`）：

```markdown
### Pack: sample-change (Tier: T3)
- Pack type: `deploy_gate`
- **WHY**: 量化问题与目标收益
- **WHAT**: 交付行为与影响（`pass -> 生效路径` / `fail -> 止损冻结`）
- **WHERE**: `src/example_module.py` (to-create), `tests/test_example.py` (to-create)
- **HOW MUCH**: <= 2 files, <= 200 LOC
- **TRUTH / PROXY**: 真实运行态验证口径 vs 单测代理口径
- **PITFALLS HIT**: `none (keywords=example)`
- **DONE**: 可复制执行的测试/探针命令（执行数 >0 且 0-SKIP）
- **DON'T**: 显式非目标与禁区
- **Rollback**: 开关回退或 `git revert` 步骤
```

## Workflows & Document Hygiene
- 每轮结束更新 `docs/task/progress.md`（建议 ≤ 100 行，旧轮次归档至 `docs/task/archive/YYYY-MM-DD.md`）。
- 首次遇到反复踩坑或关键 bugfix 时记录至 `__PITFALLS_PATH__`（建议 ≤ 250 行、≤ 10 张 ACTIVE 卡片，完整 RCA 归档至同级 `pitfalls_archive/`）。
- 提交前读取 `git status` 与相关 diff；用户说 `continue` 时直接从 `docs/task/progress.md` 下一步继续。
- 正式发布/合并 `GO` 必须基于洁净工作树的不可变 `(base_sha, candidate_sha)` 与独立机械重跑（`devflow_check.py --mode close --run-cmd`）；脏工作树预审结论上限恒为 `Partial`。

## Navigation Map
__NAV_LINKS__
