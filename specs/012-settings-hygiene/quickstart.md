# Quickstart — 验证「设置项清理与生效保证」

## 1. 前置

```bash
cd /Users/arron/Desktop/ArronAI007/OpenTalos
uv sync --all-groups
cd apps/web && pnpm install
```

## 2. 自动化

```bash
.venv/bin/pytest -q tests/model_platform tests/apps/api/test_settings_routes.py
cd apps/web && pnpm test && pnpm lint
```

通过标准：

- `test_settings_key_snapshot` 断言键集合恰为 21 个；
- 导入含未知键的 JSON → 200 且 `ignored` 列出被丢弃键；
- 导入类型错误 → 400 且旧设置不变；
- `allowance_display=used/left` 的渲染测试各一条。

## 3. 手工场景

### 3.1 设置项全部生效（SC-001）

1. 打开设置页，逐个修改控件并返回业务页观察变化。
2. 期望：每一项都有可观察结果；不存在的项（图片模型、搜索模型、托盘 Logo 等）在界面上找不到。

### 3.2 额度显示（FR-002）

1. 设置 → 额度 → "额度显示"= 已用；回到用量 → 配额余额。
2. 期望：卡片显示 `limit - remaining`，副标题显示剩余。
3. 切到"剩余"，刷新页面。
4. 期望：卡片显示 `remaining`，副标题显示上限；选择保持不变。

### 3.3 导入兼容（FR-007/SC-003）

```bash
# 用旧导出（含已删除键）导入
curl -s -X POST http://127.0.0.1:8400/api/settings/import \
  -H 'content-type: application/json' \
  -d '{"settings":{"theme":"dark","image_model":"dall-e","tray_pace":true}}'
```

期望：200 `{"ok": true, "applied": 1, "ignored": ["image_model","tray_pace"]}`。

### 3.4 导出与恢复默认（SC-004/SC-005）

1. `GET /api/settings/export` → 键数 21，无死键。
2. `POST /api/settings/reset` → 再导出，键数仍为 21，死键未复活。
3. 检查价格、Provider 账号、隐私规则未被重置。

### 3.5 非法导入（FR-012/SC-006）

```bash
curl -s -X POST http://127.0.0.1:8400/api/settings/import \
  -H 'content-type: application/json' \
  -d '{"settings":{"day_start":"noon"}}'
```

期望：400，`detail` 指出 `day_start` 类型错误；随后 `GET /api/settings` 与导入前一致。

## 4. 回归出口

- §2 全绿，lint 无新增告警。
- §3.1–3.5 通过；009 §6 的清单与导出的 21 键一致。
