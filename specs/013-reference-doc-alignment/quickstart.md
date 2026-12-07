# Quickstart — 验证「需求基线文档与实现对齐」

## 1. 自动化

```bash
cd /Users/arron/Desktop/ArronAI007/OpenTalos
.venv/bin/pytest -q tests/test_check_doc_mappings.py
```

通过标准：正例 0 退出、反例逐条报错、锚点缺失 2 退出。

## 2. 真实仓库校验

```bash
.venv/bin/python scripts/check_doc_mappings.py
echo "exit=$?"
```

期望：`OK: N api paths, M tables`，`exit=0`。

## 3. 逐条确认已修正的 4 处漂移

```bash
# 1. Provider 导入
curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  http://127.0.0.1:8400/api/model-control/import/apply -H 'content-type: application/json' -d '{}'
# 期望 4xx（业务校验），不是 404

# 2. 安全与共享
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8400/api/m7/sharing/keys
# 3. 插件
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8400/api/m7/plugins
# 4. 表名
sqlite3 .data/chat.db ".tables" | tr ' ' '\n' | grep -x plugin_records
```

期望：前三条非 404；最后一条输出 `plugin_records`，且不存在 `plugins` 表。

## 3.5 CI 接入示例（可选，未纳入本特性范围）

```yaml
# 任意 PR 流水线中的一个步骤
- run: .venv/bin/python scripts/check_doc_mappings.py
```

退出码 `1` 表示文档漂移，`2` 表示脚本无法运行（文档章节锚点缺失）。接入 CI 本身是后续任务
（plan R6）；本特性只提供可运行脚本与其测试。

## 4. 故意破坏验证（SC-003）

```bash
cp specs/009-product-functional-reference/spec.md /tmp/spec.bak
python3 - <<'PY'
import pathlib
p=pathlib.Path("specs/009-product-functional-reference/spec.md")
p.write_text(p.read_text().replace("`/api/m7/plugins`","`/api/plugins`"))
PY
.venv/bin/python scripts/check_doc_mappings.py; echo "exit=$?"
cp /tmp/spec.bak specs/009-product-functional-reference/spec.md
```

期望：退出码 1，输出包含 `spec.md:<行号>: missing /api/plugins`。

## 5. 口径同步抽查（SC-004）

| 检查点 | 009 应写 |
|---|---|
| 日界线 | 最近一次 `day_start`（24h 例外） |
| 总请求 | 根请求数（含失败根请求） |
| 未计价 | 无价格 → 未计价，不得写 0 |
| 拒绝请求 | 计入请求数、不计费 |

## 6. 回归出口

- §1、§2、§4 退出码符合预期。
- 009 §10.1/§7.4 与实现 100% 一致；§6 设置清单与 `012-settings-hygiene` 的 21 键一致。
