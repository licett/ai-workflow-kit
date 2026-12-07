# Workflow Diagram (v3.1)

## 完整开发闭环

```text
spec_arch_audit.py (--profile full | minimal | impl-only)
    │
    ▼
Sprint 设计（docs/sprint/sprintN.md：具体 Tier + 8 要素 Pack）
    │
    ▼
devflow_check.py --mode design + /sprint-design-reviewer (<=3 并发)
    │
    ├── GO → 开工
    ├── PARTIAL → 修补设计缺口后开工
    └── NO-GO → 重新设计
    │
    ▼
编码前避坑检索（docs/task/pitfalls.md 或 legacy docs/qa/pitfalls.md）
    │
    ▼
/tdd-loop-executor（Ask → 观察式红灯 → 最小绿灯 → 运行态验证）
    │
    ├── 每轮更新 docs/task/progress.md
    ├── bugfix 同步更新活跃 pitfalls.md
    └── continue → 从 progress.md 下一步继续
    │
    ▼
/cross-review-gate（devflow_check --mode diff + Quick 内联 / 风险升档 <=4 专家 Gate）
    │
    ├── GO（洁净 commit + 不可变 base_sha..candidate_sha）→ 进入收口
    ├── Partial（脏工作树预审或待修 P2）→ 修复并提交
    └── NO-GO → 修复 P0/P1 后重跑
    │
    ▼
/sprint-close-auditor（devflow_check --mode close --sprint ... --run-cmd "<test_cmd>"）
    │
    ├── Complete → 洁净工作树 + SHA 绑定 + 0-SKIP 全绿，关闭 Sprint
    ├── Partial → 剩余项转入下个 Sprint
    └── Blocked → 解除阻塞
```

## 日常快速循环（低风险小改动）

```text
查 pitfalls.md → Ask 计划 → TDD 写代码 → /cross-review-gate (Quick) → 提交
```

## 只读排障与外部模型质证

```text
仅分析日志/报错 ──▶ AGENTS.md 常驻只读红线（零文件修改，输出假设与验证命令）
外部评审意见   ──▶ /adversarial-cross-model-review（源码核验 Adopt / Partial / Reject / Defer）
```
