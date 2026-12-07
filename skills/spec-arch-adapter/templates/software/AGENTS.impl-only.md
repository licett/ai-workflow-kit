# Repository Guidelines (Implementation Repo — Dual-Repo Mode)

本仓库 `__PROJECT_NAME__` 是独立**实施仓（impl-only）**；Sprint 设计、任务进度游标与活跃坑位统一维护在决策/账本仓 `__LEDGER_REPO__` 中。本仓不重复维护 `docs/task/` 游标，防双脑分裂。

## Project Context
- Languages: `__LANGUAGES__`
- Entry candidates: `__ENTRYPOINTS__`
- Manifests: `__MANIFESTS__`
- Test commands: `__TEST_COMMANDS__`
- Ledger / Decision Repo: `__LEDGER_REPO__`

## Hard Guardrails (Always-On)
1. **只读诊断红线（Read-Only Analysis Guard）**：当用户仅请求分析原因、查看日志、排查报错或评估方案且未明确指令修改代码时，保持严格只读，严禁修改工作树文件。
2. **三条证据红线**：任何“已完成 / 已修复 / 已验证 / GO”声明必须附匹配当前 `HEAD` 的可执行证据；未验证归因只称 `hypothesis`；宣称不可测前必须给出可证伪条件。
3. **并发上限**：单批并行子代理严格 **≤ 4**。
4. **安全卫生**：严禁提交或回显密钥、Cookie、私钥、真实 token 或本地敏感配置。
5. **最小改动与 TDD**：先读取账本仓 Sprint/Progress/Pitfalls，再观察式红灯 -> 最小绿灯 -> 必要重构；`SKIP` 不计为测试通过。

## Dual-Repo Verification Contract
- **设计核查**：`devflow_check.py --mode design --repo . --sprint __LEDGER_REPO__/docs/sprint/sprintN.md`
- **收口门禁**：`devflow_check.py --mode close --repo . --ledger-repo __LEDGER_REPO__ --run-cmd "<test_cmd>"`（同时校验实施仓与账本仓工作树洁净、`HEAD` SHA 绑定与 0-SKIP 重跑）。

## Navigation Map
- [README.md](README.md) — 本实施仓概览与运行方式
- `__LEDGER_REPO__/docs/task/progress.md` — 活跃任务游标（账本仓）
- `__LEDGER_REPO__/docs/task/pitfalls.md` — 活跃坑位卡片（账本仓）
- `__LEDGER_REPO__/docs/sprint/` — Sprint 设计与 Pack 契约（账本仓）
