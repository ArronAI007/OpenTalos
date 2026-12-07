# Feature Specification: 设置项清理与生效保证

**Feature Branch**: `012-settings-hygiene`

**Created**: 2026-12-07

**Status**: Draft

**Input**: User description: "按既定决议拆分：设置类缺陷（D11）另立 spec"
（来自 `specs/009-product-functional-reference/spec.md` §1.1「不保留空壳设置」、§6 设置各标签，
以及 `specs/010-usage-metrics-contract/audit-implementation-vs-reference.md` 的 D11。）

## 背景与现状盘点

设置默认值共 62 个键。按「是否有 UI 入口」与「是否有消费点」交叉核对，得到三类问题：

| 类型 | 含义 | 数量 | 示例 |
|---|---|---|---|
| A. 无人消费 | 既无控件也无任何读取方，纯死配置 | 40 | `image_model`、`search_model`、`reply_style`、`auto_backup`、`tray_pace` |
| B. 有消费无入口 | 代码会读，但界面上找不到开关 | 1 | `colorblind`（外观逻辑读取，设置页无控件） |
| C. 有入口无消费 | 界面能改，但没有任何地方读它 | 1 | `allowance_display`（额度显示 已用/剩余） |
| 保留 | 有控件且有消费方 | 20 | `theme`、`day_start`、`tray_show_usage`、`proxy` |

> 合计 62 键：40（A）+ 1（B）+ 1（C）+ 20（保留）。本 spec 目标是 A、B 删除（41），C 补消费。
> 删除后保留 21 键（20 + `allowance_display`）。

> 主题、语言、强调色、字号、字体、壁纸、减少动画、对比度属于「有消费有入口」，其冷启动问题由
> `011-ui-consistency-fixes` 处理，不在本 spec 范围。

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 界面上的每个设置都必须真的起作用（Priority: P1）

作为调设置的用户，我希望每个能点的开关都改变实际行为；做不到的开关不应该出现在界面上。

**Why this priority**: 009 §1.1 明确「不保留空壳设置」。空壳开关会让用户反复尝试并得出"设置坏了"的结论，
比没有这个开关更糟。

**Independent Test**: 遍历设置页所有控件，逐项修改后验证系统行为；每一项要么有可观察的变化，要么在界面上
不存在。

**Acceptance Scenarios**:

1. **Given** 设置页存在某个开关/下拉，**When** 用户修改并返回业务页面，**Then** 出现与该设置描述一致的可观察变化。
2. **Given** 某个设置无法在当期实现，**When** 用户查看设置页，**Then** 该控件不存在（不是灰置、不是"即将支持"）。
3. **Given** 用户把「额度显示」设为"剩余"，**When** 查看配额卡片，**Then** 卡片显示剩余额度；设为"已用"则显示已用。
4. **Given** 用户切换「额度显示」，**When** 刷新页面，**Then** 选择被保留并继续生效。

---

### User Story 2 - 删除永远不会生效的配置项（Priority: P1）

作为维护者，我希望清掉那些只存在于默认值和类型定义里的配置键，避免后来者以为它们是可用能力。

**Why this priority**: 41 个死键会被误读为"隐藏功能"，也会在设置导入导出中制造噪声；清理成本低、收益明确。

**Independent Test**: 删除死键后，设置读取、保存、导入、导出、恢复默认全部正常，且设置页与接口文档里不再出现这些键。

**Acceptance Scenarios**:

1. **Given** 已删除的死键不在默认值中，**When** 读取设置，**Then** 返回值不包含这些键，且读取逻辑不报错。
2. **Given** 旧版本的设置 JSON 仍包含已删除键，**When** 用户导入该 JSON，**Then** 导入成功、未知键被忽略、其余设置正常写入。
3. **Given** 用户导出设置，**When** 检查文件内容，**Then** 不包含已删除键。
4. **Given** 用户点击"恢复默认"，**When** 检查结果，**Then** 已删除键不会复活。

---

### User Story 3 - 未接入的模型设置给出明确结论（Priority: P2）

作为配置模型的用户，我希望「图片模型」「搜索模型」这类设置要么真的可用，要么不存在，而不是留一个只有默认值的空位。

**Why this priority**: 009 §6.4 声称模型设置包含图片模型与搜索模型，但当前既无控件也无消费方；留着会误导
用户以为可以指定图片/搜索模型。

**Independent Test**: 打开设置 → 模型；若系统支持指定图片/搜索模型，则存在控件且调用时真的使用该模型；
否则界面与 API 都不出现这两个键。

**Acceptance Scenarios**:

1. **Given** 系统尚未支持独立图片/搜索模型路由，**When** 用户查看设置 → 模型，**Then** 不出现这两个设置项。
2. **Given** 未来实现了图片/搜索模型路由，**When** 用户设置该模型，**Then** 对应请求真的使用该模型（否则不得上线该控件）。

---

### User Story 4 - 外观相关的"无入口"配置要么补入口要么删除（Priority: P2）

作为维护者，我希望 `colorblind` 这类"代码会读但界面没有开关"的配置有一个明确归属：补上控件，或连同样式一起删除。

**Why this priority**: 半成品配置会让样式代码变成"永远不执行的死分支"，增加维护负担。

**Independent Test**: 检查外观相关键：每个键要么在设置页有控件并能观察到效果，要么在代码与样式中都不存在。

**Acceptance Scenarios**:

1. **Given** `colorblind` 的色盲样式被保留，**When** 用户打开设置 → 常规，**Then** 存在对应开关且切换后样式立即变化。
2. **Given** 决定不提供该能力，**When** 检查代码，**Then** 键、样式类与读取逻辑一并移除，无遗留分支。

---

### User Story 5 - 清理过程不破坏既有用户设置（Priority: P3）

作为已使用一段时间的用户，我希望这次清理不会让我现有的主题、语言、模型、额度等设置丢失。

**Independent Test**: 用一份包含新旧键的设置 JSON 执行导入，再导出；所有仍在使用的键值保持不变，仅死键被丢弃。

**Acceptance Scenarios**:

1. **Given** 旧设置 JSON 同时包含保留键与已删除键，**When** 导入后重启应用，**Then** 保留键的值与导入前一致。
2. **Given** 导入的 JSON 非法或不是对象，**When** 用户导入，**Then** 返回明确错误，现有设置不被破坏。
3. **Given** 升级后首次启动，**When** 读取设置，**Then** 缺失的保留键使用默认值补齐，不出现空值导致的功能异常。

---

### Edge Cases

- 设置 JSON 中某键类型错误（如 `tray_refresh_minutes` 传字符串）：导入应拒绝并给出可读错误，而不是写入后再崩。
- 已删除键出现在导入文件中：忽略即可，不报"未知字段"错误。
- 同一份设置被两个窗口同时修改：后写入者生效，不产生混合态。
- 键被删除但旧缓存（本地存储）仍引用：启动时读取不应因未知键报错。
- 恢复默认只影响当前项目设置，不应清空价格、密钥等敏感配置。

## Requirements *(mandatory)*

### Functional Requirements

**设置生效性**

- **FR-001**: 设置页上的每个控件 MUST 有至少一个可观察的消费点；没有消费点的控件 MUST 被移除。
- **FR-002**: `allowance_display` MUST 在额度/配额展示处生效（"已用"或"剩余"），并在刷新后保持。
- **FR-003**: 所有设置项 MUST 在修改后无需重启即生效，并在重新打开应用后保持。

**死键清理**

- **FR-004**: 系统 MUST 删除无 UI 且无消费方的配置键，共 41 个（清单见附录 A；含 FR-009 决定删除的 `colorblind`）。
- **FR-005**: 删除后，设置读取接口 MUST NOT 返回这些键；校验逻辑 MUST 同步移除对应规则。
- **FR-006**: 设置导出 MUST 只包含当前存在的键。
- **FR-007**: 设置导入 MUST 忽略未知键并成功导入其余键，不得因未知键失败。
- **FR-008**: "恢复默认" MUST NOT 重新引入已删除键。

**外观无入口项**

- **FR-009**: `colorblind` MUST 二选一：补上设置控件并即时生效，或连同样式与读取逻辑一并删除；不得保留无入口的读取分支。

**模型设置**

- **FR-010**: 在独立图片/搜索模型路由未实现前，`image_model` 与 `search_model` MUST NOT 出现在设置界面或设置接口中。
- **FR-011**: 若后续实现该路由，对应设置 MUST 在真实请求中被使用，才允许上线控件。

**兼容与安全**

- **FR-012**: 设置导入 MUST 校验类型与取值范围，非法输入返回可读错误且不写入。
- **FR-013**: 清理不得影响密钥、价格、Provider 账号等敏感配置的存取。
- **FR-014**: 设置文档（009 §6）MUST 与实际存在的控件保持一致；不存在的项不得继续列出。

### Key Entities

- **设置键**：名称、默认值、类型/取值范围、UI 控件（可无）、消费点（可无）。
- **设置快照**：导出/导入的 JSON，包含当前键集合。
- **额度显示偏好**：已用 / 剩余。
- **配额/额度卡片**：消费 `allowance_display` 的展示组件。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 设置页控件的生效率为 100%（逐个修改均可观察到行为变化）。
- **SC-002**: 无 UI 且无消费方的配置键数量为 0。
- **SC-003**: 旧版设置 JSON 导入成功率 100%，其中未知键被忽略且保留键值零丢失。
- **SC-004**: 导出的设置 JSON 中死键出现次数为 0。
- **SC-005**: 恢复默认后，设置页可交互项数量与导出键数量一致（无隐藏死键）。
- **SC-006**: 违规设置（类型错误）导入时 100% 返回可读错误，且不产生部分写入。

## Assumptions

- **口径来源**：以 `app_settings.DEFAULT_SETTINGS` 的 62 个键为盘点基线。
- **清理优先**：对 41 个死键默认选择"删除"而不是"补功能"；它们大多是从上游产品移植过来的残留。
- **不做迁移脚本**：旧 JSON 中的未知键在导入时忽略即可，不需要一次性写入迁移。
- **文档同步**：009 §6 的设置清单随本 spec 一并修订（与 `013-reference-doc-alignment` 协调）。
- **范围外**：外观设置冷启动（属于 011）、托盘/快捷面板等桌面原生能力（如需保留，应作为独立特性重新立项）。

## 附录 A：待删除配置键清单（41）

```text
image_model, search_model, reply_style, in_uncached, session_terminal,
timezone, total_currency, card_details, named_proxies, bare_model_ids,
github_token, sync_provider, plugin_proxy, update_proxy, update_source,
auto_check_updates, auto_backup, provider_in_model_names,
model_ids_as_names, provider_before_model, loading_bird, tray_click,
tray_windows, tray_logos, tray_bird, tray_claude_logo, tray_pace, tray_number,
panel_artifacts, bar_icon, quick_panel_shortcut, open_at_login,
restore_agents_on_quit, quit_ask, gateway_paused, lightweight, keep_awake,
wsl_agents, dock, gpu_rendering, colorblind
```

> 注：`timezone` 与 `github_token` 在仓库中只有同名但无关的引用（`datetime.timezone`、
> 隐私规则 id），不构成设置消费方，按死键处理；删除时不得动隐私规则。
> `colorblind` 属类型 B，本 spec 决定**删除**（键 + `.colorblind` 样式 + 读取），见 research R4。
> `allowance_display`（类型 C）按 FR-002 补消费点，不删除。
