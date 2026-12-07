# Data Model — 设置项清理与生效保证

**无表结构变更**：设置仍存于 `control_settings` 的单行 JSON；本特性只改变**键集合**与**校验来源**。

## 1. 设置注册表（代码内唯一真相源）

```python
@dataclass(frozen=True)
class SettingSpec:
    kind: Literal["bool", "int", "str", "enum"]
    default: Any
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    exportable: bool = True
```

`SETTINGS_SPEC` 的键集合即：默认值、导出白名单、前端类型三者共同来源。

## 2. 保留键（21）

| 分组 | 键 |
|---|---|
| 外观 | `theme`、`language`、`accent`、`text_size`、`reduce_motion`、`contrast`、`wallpaper`、`ui_font`、`code_font` |
| 侧栏 | `show_projects`、`show_provider_search` |
| 额度/托盘 | `allowance_display`、`tray_show_usage`、`tray_show_cost`、`tray_refresh_minutes`、`number_units`、`day_start`、`quota_refresh_mode`、`quota_refresh_minutes` |
| 模型/网络 | `disabled_models`、`proxy` |

> `image_model` / `search_model` 按 FR-010 删除；若未来实现独立图片/搜索模型路由，再以新键 + 消费点回归。
> `show_projects` / `show_provider_search` 的消费点是 `localStorage`（`opentalos.showProjects` /
> `opentalos.showProviderSearch`），不通过设置对象读取，因此扫描时需按缓存键核对。

## 3. 删除键（41，附录 A）

删除后必须同步清理：
1. `DEFAULT_SETTINGS` 条目；
2. `_BOOL_KEYS` / 逐项 if 校验；
3. `apps/web/lib/settings-api.ts` 的 `AppSettings` 字段；
4. `settings/page.tsx` 的默认值对象（若存在）；
5. 任何 `settings.<key>` 读取（应为 0 处，测试会断言）。

## 4. 设置快照（导入/导出）

```jsonc
{
  "settings": { "theme": "dark", "language": "zh", "allowance_display": "left", ... }
}
```

| 场景 | 行为 |
|---|---|
| 含未知键 | 丢弃该键，其余正常导入 |
| 已知键类型/范围错误 | 整体 400，附首个错误键与原因；不写入 |
| 顶层不是对象 / JSON 非法 | 400，不写入 |
| 导出 | 只含 `SETTINGS_SPEC` 键；顺序稳定（按键名排序） |
| 恢复默认 | 由 `SETTINGS_SPEC` 重建；不影响价格、密钥、Provider |

## 5. 额度展示（消费 `allowance_display`）

| 设置 | 卡片值 | 详情 |
|---|---|---|
| `used` | `limit_value - remaining` | `剩余 {remaining} {unit}` |
| `left` | `remaining` | `上限 {limit_value} {unit}` |
| `limit_value == 0` | `remaining` | `未记录上限` |

## 6. 键集合回归测试

`tests/model_platform/test_app_settings.py::test_settings_key_snapshot` 断言
`sorted(SETTINGS_SPEC)` 与显式清单完全一致——删键、复活死键、误加新键都会失败。
