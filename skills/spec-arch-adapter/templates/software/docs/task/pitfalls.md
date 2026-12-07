# Pitfalls（活跃坑位索引）

> 定位：只保留影响当前编码判断的 ACTIVE 卡片（预算 `<= 250` 行、`<= 10` 张）；长篇事故流水账与完整 RCA 归档至 `docs/task/pitfalls_archive/YYYY-MM-DD[-suffix].md`（按需建目录，含：事故概要 / 根因 / 修复 / 防回归 / 关联链接）并回链 `Canonical detail`。

## 写入与归档规则
- Bugfix 回合优先更新同根因 ACTIVE 卡片（刷新 `Last seen` / `Rule` / `Guardrail` / `Canonical detail`）；仅新根因才新增卡片。
- Sprint close、主文件超过 250 行、或 ACTIVE 卡片超过 10 张时执行归档（连续 2 个 Sprint close 未命中的卡片从主文件移除，归档文件保留）。
- 严禁记录账号、密码、Cookie、私钥或真实 token。

## ACTIVE 卡片模板

```markdown
### ACTIVE YYYY-MM-DD <标题>
- Scope: `path/to/file.py`
- Search keywords: `keyword-a`, `keyword-b`
- Rule: 未来编码必须守住的约束/不变量
- Guardrail: `tests/...` 或 close gate
- Last seen: `YYYY-MM-DD`
- Canonical detail: `docs/task/pitfalls_archive/YYYY-MM-DD[-suffix].md`
- Archive when: 连续 2 个 Sprint close 未命中，且无新证据
```

## 活跃坑位卡片

（项目初始化，暂无活跃坑位。首次 bugfix 后在此新增 ACTIVE 卡片。）
