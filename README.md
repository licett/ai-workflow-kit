# AI Workflow Kit (v3.1)

一套面向 **Claude Code / Codex / Antigravity (`agy`)** 的单一真源开发与安全评估流程工具包：以确定性脚本替代可机械化的散文规则，以零僵尸文档架构和分 Profile 投射消除上下文膨胀。

## 核心架构

```text
ai-workflow-kit/
├── skills/                     # 全局常驻层（8 项，symlink 至 CC / Codex / agy 全局）
│   ├── sprint-design-reviewer/ # Sprint 设计评审（GO / PARTIAL / NO-GO，<=3 并发）
│   ├── tdd-loop-executor/      # 观察式红灯 TDD 迭代执行器（零 wrapper，禁日志词误触）
│   ├── cross-review-gate/      # 统一代码审查（Quick 内联 + 风险优先升档 Gate <=4 并发 + 不可变提交对）
│   ├── adversarial-cross-model-review/ # 独立单文件外部评审质证（Pre-CONCEDE 寻漏证 + 混合请求对称净室）
│   ├── sprint-close-auditor/   # 收口审计 + scripts/devflow_check.py（严格 Pack Tier/8 要素 + close --run-cmd）
│   ├── spec-arch-adapter/      # 唯一模板真源 + 零僵尸文档脚手架与审计器（minimal/full/impl-only/pentest + 统一 h-gates-stop.py）
│   ├── project-roadmap-research/# 只读架构调研（兼容 AGENTS.md / CLAUDE.md）
│   └── pentest-start/          # 渗透评估启动器（唯一 requirements.md 权威 + UNINITIALIZED 哨兵防竞态）
├── skills-pentest/             # 渗透仓按需层（3 项，仅挂载至渗透仓本地 .claude/skills & .agents/skills）
│   ├── pentest-drive/          # H1–H5 硬门 + PAIR 双钥匙 + 四元组证据槽主核 + 3 份按需 references
│   ├── pentest-pair/           # 双模型隔离装箱分析 + scripts/box-lint.sh（fail-closed）
│   └── kb-lookup/              # Obsidian Vault 知识检索
├── scripts/
│   ├── install_skills.py       # 三端统一投射器（前置回填存量渗透仓 + 全局 8 项 symlink + 回滚清单）
│   ├── skill_doctor.py         # Skill 与示例契约巡检器（断链 / 预算 / 禁词 / 权限防火墙 / 三端 symlink）
│   └── qa/                     # 可移植 FTS5 本地知识检索工具（--root / --ledger-repo，零外部依赖）
├── templates/                  # 非脚手架参考模板（sprint-template.md、hooks.json）
└── tests/                      # Tier A 自动化契约与回归测试套件（macOS + Linux 容器双验）
```

## 快速安装与验证

```bash
# 1. 前置回填存量渗透仓 + 投射全局 8 项到 Claude Code / Codex / Antigravity
bash install.sh

# 2. 校验全部 Skill 与示例契约及三端 symlink
python3 scripts/skill_doctor.py --check-installed

# 3. 运行 Tier A 确定性回归测试
python3 -m unittest discover -s tests -v
```

## Dev Flow 标准闭环

```text
sprint-design-reviewer (GO / PARTIAL / NO-GO, <=3 并发)
  -> tdd-loop-executor (Ask -> 观察式红灯 -> 最小绿灯 -> 运行态验收)
  -> cross-review-gate (Quick 内联 / 风险优先升档 Gate <=4 并发，不可变 base_sha..candidate_sha)
     [+ 外部评审意见 -> adversarial-cross-model-review，混合请求走双向对称扁平净室扇出]
  -> sprint-close-auditor (devflow_check.py --mode close --sprint ... --run-cmd "<native_test_cmd>" -> Partial -> Complete)
```

## 单项目文档架构初始化与审计

- **软件工程仓（`full` 6 文件）**：`python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root . --mode write --profile full`
- **精简工具仓（`minimal` 4 文件）**：`python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root . --mode write --profile minimal`
- **双仓实施仓（`impl-only` 3 文件）**：`python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root . --mode write --profile impl-only --ledger-repo ../<ledger>`
- **渗透评估仓（Day-0 活跃脊柱 + `h-gates-stop.py` + 仓级技能）**：`python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root . --mode write --profile pentest`
- **渗透 Phase 6 完整报告与收口校验**：`--with-full-report` 补全 02/04/05/06 章节，并用 `--mode audit --profile pentest --check-complete` 运行交付就绪与 `h-gates-stop.py --mode check` 权威认证。
