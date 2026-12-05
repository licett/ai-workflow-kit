# AI 工作流程（Single Source of Truth）

本文档定义本项目在 Claude Code / Codex / Antigravity (`agy`) 下的标准工程交付流程。常驻红线见根目录 `AGENTS.md`（本文件不重复常驻红线）。

## 1. Dev Flow 四阶段管道

```text
sprint-design-reviewer (GO / PARTIAL / NO-GO, <=3 并发)
  -> tdd-loop-executor (Ask -> 观察式红灯 -> 最小绿灯 -> 运行态验证)
  -> cross-review-gate (Quick 内联 / 风险优先升档 Gate <=4 并发)
     [+ 外部评审意见 -> adversarial-cross-model-review]
  -> sprint-close-auditor (devflow_check.py --mode close --run-cmd -> Partial -> Complete)
```

## 2. Ask -> Code 双阶段与避坑检索

1. **Ask 阶段（编码前强制）**：
   - 读 `AGENTS.md`、`docs/sprint/sprintN.md`、`docs/task/progress.md`。
   - 检索活跃坑位（`docs/task/pitfalls.md` 或 `docs/qa/pitfalls.md`）与历史归档 `docs/qa/pitfalls_archive/`；若项目启用了知识库，可运行 `python3 -m scripts.qa.search "<关键词>" --scope pitfalls`。
   - 显式写出命中的坑位及防回归措施（未命中写 `pitfalls hit: none (keywords=...)`）。
   - 跨多文件/高风险改动先对比 2–3 种方案 trade-off 再实施。
2. **Code 阶段（语言无关 TDD）**：
   - 既有接口 bugfix：先写回归测试并观察旧行为失败（失败签名须匹配假设），再最小实现转绿。
   - 新增 API/包：先建可编译最小接口骨架，观察行为断言失败后再实现逻辑。
   - 连续 2 轮测试/探针无新信息时触发 2-Strike 熔断，停手读 +/-50 行上下文或请新鲜视角诊断。
   - 涉及容器/服务/CLI/DB 时，补充真实依赖集成与运行态自检（`selfcheck` / 临时 DB / canary），`SKIP` 不计为通过。

## 3. Pack 执行卡片规范（嵌入 `docs/sprint/sprintN.md`）

跨 2+ 模块、涉及契约变更或高风险改动时建立 Pack（`### Pack: <短名>`），`T2/T3` 强制补全 8 要素：

```markdown
### Pack: [短名] (Tier: T2/T3 | Type: research_only / runtime_translation / deploy_gate / production_change)

- **WHY**: 量化问题与目标
- **WHAT**: 交付行为与生产影响 (`pass -> ...` / `fail -> ...`)
- **WHERE**: 允许修改的既有路径（`path/to/file`）与待新建路径（`path/to/new (to-create)`）
- **HOW MUCH**: 预计文件数与 LOC 上限
- **TRUTH / PROXY**: 真实运行态真值口径 vs 代理指标
- **PITFALLS HIT**: 命中卡片或 `none`
- **DONE**: 可复制执行的测试/构建/探针命令与产物路径
- **DON'T**: 显式非目标与禁区
- **Rollback**: 可逆策略 / 开关 / 回退步骤
```

## 4. 文档游标与收口纪律

- `docs/task/progress.md` 只保留当前 Top 3–5 热点与链接（建议 ≤ 100 行），旧进展迁入 `docs/task/archive/YYYY-MM-DD.md`。
- `pitfalls.md` 只保留 ACTIVE 卡片（建议 ≤ 250 行、≤ 10 张），完整 RCA 迁至 `docs/qa/pitfalls_archive/YYYY-MM-DD[-suffix].md`。
- Bugfix 回合必须更新或新增对应 ACTIVE 卡片；Sprint 收口前运行 `devflow_check.py --mode close --run-cmd "<native_test_cmd>"`，确认工作树洁净、SHA 一致、执行用例数 >0 且 0-SKIP。
