# Contract — 设置接口（现存键集合）

**范围**：`apps/api/settings_routes.py`、`packages/model_platform/app_settings.py`
**兼容策略**：返回字段减少（删除死键）；导入对未知键宽容；已知键校验更严格。

## 1. `GET /api/settings`

```jsonc
{
  "settings": {
    "theme": "system",
    "language": "zh",
    "accent": "",
    "text_size": "normal",
    "reduce_motion": false,
    "contrast": "system",
    "wallpaper": "",
    "ui_font": "",
    "code_font": "",
    "show_projects": true,
    "show_provider_search": true,
    "allowance_display": "used",
    "tray_show_usage": true,
    "tray_show_cost": true,
    "tray_refresh_minutes": 30,
    "number_units": "compact",
    "day_start": 0,
    "quota_refresh_mode": "manual",
    "quota_refresh_minutes": 30,
    "disabled_models": "",
    "proxy": ""
  }
}
```

**不变式**：响应中的键集合 MUST 等于 `SETTINGS_SPEC` 的键集合（21 个）。

## 2. `PUT /api/settings`

- 请求体为部分更新；未知键 MUST 被忽略（不报错）。
- 已知键类型/范围错误 MUST 返回 400，响应 `{"detail": "<key>: <reason>"}`，且不写入任何键。
- 校验规则由 `SETTINGS_SPEC` 派生，不另写分支。

## 3. `POST /api/settings/reset`

- 用 `SETTINGS_SPEC` 的默认值重建；结果键集合仍为 21。
- 不影响：模型价格与币种、Provider 账号、隐私规则、Gateway keys。

## 4. `GET /api/settings/export`

```jsonc
{ "version": 1, "settings": { /* 仅 21 个键，按键名排序 */ } }
```

## 5. `POST /api/settings/import`

| 输入 | 行为 |
|---|---|
| 合法 JSON + 对象 + `settings` 对象 | 逐键校验；未知键丢弃并返回 `ignored: ["…"]` |
| 任一已知键非法 | 400，`{"detail": "<key>: <reason>"}`，不写入 |
| 顶层非对象 / JSON 非法 | 400，不写入 |
| 缺少 `settings` 且顶层像设置对象 | 视为旧格式，按逐键校验导入（兼容旧导出） |

**响应**

```jsonc
{ "ok": true, "applied": 18, "ignored": ["image_model", "tray_pace"] }
```

## 6. 额度展示（`allowance_display`）

| 设置值 | 卡片主值 | 副标题 |
|---|---|---|
| `used` | `limit_value - remaining` | `剩余 {remaining} {unit}` |
| `left` | `remaining` | `上限 {limit_value} {unit}` |
| 任一侧缺省/`limit_value<=0` | `remaining` | `未记录上限` |
| `window_name` 以 `balance` 开头（Provider 余额） | `remaining` | `Provider 余额`（钱包快照的 `limit == remaining`，按已用计会恒为 0） |

## 7. 变更影响面

| 调用方 | 变更 |
|---|---|
| `apps/web/lib/settings-api.ts` | 类型删至 21 键 |
| `apps/web/app/settings/page.tsx` | 移除死键默认值与控件；`colorblind` 开关与样式一并删除 |
| `apps/web/app/usage/page.tsx` | 配额卡片消费 `allowance_display` |
| `apps/desktop/*` | 托盘仅使用 `tray_show_usage` / `tray_show_cost` / `tray_refresh_minutes`，不受影响 |
| `specs/009-.../spec.md` §6 | 清单重写为 21 键，并注明桌面能力未实现项 |
