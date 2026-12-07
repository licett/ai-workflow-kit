# End-to-End Walkthrough: 从零到交付的完整流程（v3.1）

本文以一个命令行工具 **`csv-dedup`**（CSV 行去重 CLI）为例，展示 `ai-workflow-kit` v3.1 从文档初始化到 Sprint 收口的完整闭环。

## 全流程鸟瞰

```text
  步骤                        你输入什么                           产出什么
  ────                       ────────                           ────────
  0. 初始化项目               spec_arch_audit.py --profile full   零僵尸文档骨架（6 files）
  1. 产出 Sprint 设计文档      给 AI 需求描述                       docs/sprint/sprint1.md（具体 Tier + 8 要素）
  2. 设计评审                 /sprint-design-reviewer s1 review   GO / PARTIAL / NO-GO + devflow_check --mode design
  3. TDD 开发                 /tdd-loop-executor s1 go            代码 + 测试 + docs/task/pitfalls.md 卡片
  4. 风险分级代码审查          /cross-review-gate s1               Quick 内联或 <=4 并发 Gate（不可变提交对）
  5. Sprint 收口审计          /sprint-close-auditor s1 close       devflow_check --mode close --run-cmd -> Complete
```

---

## Step 0：初始化项目（6 文件零僵尸骨架）

```bash
bash /path/to/ai-workflow-kit/install.sh
mkdir csv-dedup && cd csv-dedup && git init && touch pyproject.toml
python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root . --mode write --profile full
python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root . --mode audit --profile full --strict
```

生成的 6 个高价值文件（无 `README.en.md`、无空 `spec/design/research` 占位、无过时 `PROJECT_RULES.md`）：
```text
csv-dedup/
├── AGENTS.md                 # 常驻红线（含只读诊断红线）+ 内联 v3 8 要素 Pack 范例
├── CLAUDE.md                 # 2 行普通指针文件（非软链）
├── README.md                 # 项目概览与检测到的运行方式
└── docs/
    ├── README.md             # 托管块动态文档索引
    └── task/
        ├── progress.md       # 活跃任务游标
        └── pitfalls.md       # 活跃坑位索引（含归档规则）
```

> 若采用**决策账本仓 + 独立实施仓**双仓模式，在实施仓使用 `--profile impl-only --ledger-repo ../<ledger>` 仅生成 3 个入口文件，不重复生成 `docs/task/` 游标。

---

## Step 1–2：产出 Sprint 设计并做机械校验 + 评审

按 `AGENTS.md` 中的 v3 8 要素规范（每个 Pack 声明具体 `Tier: T1` / `T2` / `T3`，新建文件在反引号外标 `(to-create)`）创建 `docs/sprint/sprint1.md`，然后运行机械设计核查与设计评审：

```bash
python3 ~/.claude/skills/sprint-close-auditor/scripts/devflow_check.py \
  --mode design --repo . --sprint docs/sprint/sprint1.md
```

再执行：
```text
/sprint-design-reviewer s1 review
```
评审输出 `GO` / `PARTIAL` / `NO-GO`。修复 Confirmed Findings 直至 `GO`。

---

## Step 3：观察式红灯 TDD 开发

```text
/tdd-loop-executor s1 go
```

- **Ask 阶段**：读取 `AGENTS.md`、`docs/sprint/sprint1.md`、`docs/task/progress.md` 与 `docs/task/pitfalls.md`，显式输出 `pitfalls hit: ...` 与最小范围计划。
- **Code 阶段**：先写失败测试并观察到与假设匹配的红灯，再做最小实现转绿（0-SKIP）；命中 bug 根因时同步新增/更新 `docs/task/pitfalls.md` ACTIVE 卡片；每轮更新 `docs/task/progress.md`。
- 跨会话恢复只需输入 `continue`。

---

## Step 4：风险优先代码审查

```text
/cross-review-gate s1
```

- 先运行 `devflow_check.py --mode diff` 收集跳过测试、断言弱化、大 diff 与密钥信号（脏工作树预审结论上限为 `Partial`）。
- 低风险小改动直接 **Quick 内联评审**；涉及多文件/接口契约/runtime/deploy/security/发布 `GO` 时自动升档至 **≤ 4 并行专家 Gate**，绑定不可变 `(base_sha, candidate_sha)`。

---

## Step 5：Sprint 收口审计与洁净提交

提交候选 commit 后运行：
```text
/sprint-close-auditor s1 close
```

机械门禁会基于洁净工作树校验 `HEAD` SHA、Sprint 设计契约并独立重跑测试（执行用例 >0 且 0-SKIP）：
```bash
python3 ~/.claude/skills/sprint-close-auditor/scripts/devflow_check.py \
  --mode close --repo . --sprint docs/sprint/sprint1.md \
  --run-cmd "python3 -m unittest discover -s tests -v"
```

---

## 进阶场景

- **只读诊断报错（零误写）**：直接粘贴错误日志让 AI 排查原因即可——根目录 `AGENTS.md` 的常驻「只读诊断红线」会自动锁定严格只读模式，只输出证据时间线、竞争假设与最小验证命令，不修改工作树。
- **独立核查外部模型评审意见**：使用 `/adversarial-cross-model-review` 粘贴对方意见，按源码事实核验 `Adopt / Partial / Reject / Defer`。
- **本地知识检索**：
  ```bash
  python3 /path/to/ai-workflow-kit/scripts/qa/build_knowledge_db.py --root .
  python3 /path/to/ai-workflow-kit/scripts/qa/search.py --root . "BOM" --scope pitfalls
  ```
