# Phase 0 Research — 设置项清理与生效保证

**结论**：无 NEEDS CLARIFICATION；所有判定都有仓库内证据（键出现位置）支撑。

## R1 — 死键判定与删除

**Decision**: 以"仓库内出现位置"作为判定：一个键若在 `app_settings.py`、`settings/page.tsx`、
`settings-api.ts` 之外无任何引用，且设置页无控件，即判为死键并删除（附录 A 的 37 个）。
`allowance_display`（有控件无消费）与 `colorblind`（有消费无控件）单独处理。

**Rationale**: 上一轮审计已逐个 `grep` 确认；这类键多为上游产品移植残留（托盘 Logo、开机启动、
WebDAV 等），本仓库没有对应实现。

**Alternatives considered**: 保留但标注"未实现" → 仍是空壳，违反 009 §1.1；被拒。

## R2 — 单表驱动

**Decision**: 在 `app_settings.py` 引入 `SETTINGS_SPEC: dict[str, SettingSpec]`（`type`、`default`、
`choices`），由它派生：`DEFAULT_SETTINGS`、`normalize()` 校验、导出白名单。

**Rationale**: 现状是三处重复（默认值字典 / `_BOOL_KEYS` / 逐项 if 校验 / 前端类型），删键必然漏改。

**Alternatives considered**: 用 Pydantic 模型描述设置 → 引入一层依赖与序列化差异，收益不明显；被拒。

## R3 — `allowance_display` 的消费点

**Decision**: 用量页配额卡片按设置显示：
- `used` → `已用 = limit_value - remaining`，单位与 `remaining` 相同；
- `left` → 只显示 `remaining`（当前行为）。
限额为 0 或缺失时回退显示 `remaining` 并标注"未记录上限"。

**Rationale**: `quota_snapshots` 已同时存 `remaining` 与 `limit_value`，无需新数据。

**Alternatives considered**: 只在托盘生效 → 用量页仍不一致；被拒。

## R4 — `colorblind` 取舍

**Decision**: **删除**（键、CSS class `.colorblind` 相关样式、`applyAppearance` 中的 toggle）。
理由是当前没有任何对应的样式规则实现，补控件等于凭空造一套配色，超出本次范围。

**Rationale**: 删掉死分支比留下"开关点了没变化"更诚实；未来要做色盲主题应作为独立特性设计配色。

**Alternatives considered**: 补开关 + 最小样式 → 需要设计评审，超出"设置卫生"范围；被拒。

## R5 — 导入/导出兼容

**Decision**:
- 导入：先 `json.loads` → 必须是对象 → 逐键 `SETTINGS_SPEC` 校验；未知键丢弃并计数；任一已知键校验失败则整体拒绝（不部分写入）。
- 导出：只写 `SETTINGS_SPEC` 的键。
- 恢复默认：从 `SETTINGS_SPEC` 重建，不读取旧快照。

**Rationale**: 满足 FR-006..FR-008，且避免"半套设置"导致运行期类型错误。

**Alternatives considered**: 宽松导入（错误键跳过）→ 用户以为导入成功但设置没变；被拒。

## R6 — 文档同步

**Decision**: 009 §6 的设置清单按最终键集合重写，并注明"托盘/快捷键等桌面能力未实现"。

**Rationale**: 与 `013-reference-doc-alignment` 的校验共用同一份基线，避免两处各写一份。
