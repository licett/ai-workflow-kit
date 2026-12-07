# Sprint N — <标题>

更新时间：YYYY-MM-DD  
状态：`DESIGN` / `ACTIVE` / `CLOSED`  
Owner：@user  
Sprint type：`engineering` / `research` / `production`

---

## 0. Sprint Charter

- Sprint type：`research` / `engineering` / `production`
- Close 时生产环境会改变什么：
  - If pass：说明通过后生效的具体变更
  - If fail：说明失败后的冻结/降级/kill 动作
- 若无生产变更，本 Sprint 的成功定义：说明 research close 口径
- Mainline hypothesis：核心假设
- Mainline stop condition：假设被证伪的停止条件

---

## 1. Pack 列表

> 每个 Pack 必须声明**单一具体 Tier**（`Tier: T1`、`Tier: T2` 或 `Tier: T3`）。新建文件务必在反引号外标注 `(to-create)`，例如 `` `src/new_file.py` (to-create) ``。

### Pack: core-implementation (Tier: T2)

- Pack type：`runtime_translation`（可选：`research_only` / `runtime_translation` / `deploy_gate` / `production_change`）
- 状态：**TODO**
- **WHY**: 量化要解决的核心问题与目标收益
- **WHAT**: 交付行为与生产影响（`pass -> 启用新逻辑` / `fail -> 保持原路径`）
- **WHERE**: `src/module.py` (to-create), `tests/test_module.py` (to-create)
- **HOW MUCH**: <= 2 files, <= 200 LOC
- **TRUTH / PROXY**: 真实运行态探针口径 vs 单测代理口径及差异说明
- **PITFALLS HIT**: `none (keywords=module, core)`
- **DONE**: `python3 -m unittest discover -s tests -v`（执行数 >0 且 0-SKIP）
- **DON'T**: 不触碰无关模块、不引入未声明依赖
- **Rollback**: `git revert <commit_sha>` 恢复旧行为

---

### Pack: deploy-and-verify (Tier: T3)

- Pack type：`deploy_gate`
- 状态：**TODO**
- **WHY**: 验证上线前运行时契约与回滚路径可靠
- **WHAT**: 运行态自检与发布门禁（`pass -> 允许合入发布` / `fail -> 阻断发布`）
- **WHERE**: `scripts/selfcheck.py` (to-create), `tests/test_selfcheck.py` (to-create)
- **HOW MUCH**: <= 2 files, <= 150 LOC
- **TRUTH / PROXY**: 真实依赖集成自检 vs 本地单元测试
- **PITFALLS HIT**: `none (keywords=deploy, selfcheck)`
- **DONE**: `python3 scripts/selfcheck.py && python3 -m unittest discover -s tests -v`
- **DON'T**: 不在无回滚方案情况下修改生产默认配置
- **Rollback**: 关闭特性开关并回滚部署镜像至上一稳定 SHA

---

## 2. Early-Stop / Split Trigger

- 每完成 3–4 个 Pack，回答：`Given what we know now, production changes what?`
- 若答案是“什么都不改”，必须选择：`research close` / `split new sprint` / `continue with reason`
- 若 mainline 已被 truth contract 证伪 → 默认 `split new sprint`

---

## 3. Close Checklist

- [ ] `devflow_check.py --mode design --repo . --sprint docs/sprint/sprintN.md` 通过
- [ ] 所有 Pack DoD 满足（或 honest_negative close）
- [ ] `docs/task/progress.md` 已更新
- [ ] 活跃 `pitfalls.md`（`docs/task/pitfalls.md` 或 legacy `docs/qa/pitfalls.md`）已收口
- [ ] `devflow_check.py --mode close --repo . --sprint docs/sprint/sprintN.md --run-cmd "<test_cmd>"` 全绿（洁净工作树 + 0-SKIP）
- [ ] Sprint type 一致性：research sprint 不得暗示“快可上线”
