# Contract — 文档映射格式与校验脚本

## 1. 脚本接口

```bash
.venv/bin/python scripts/check_doc_mappings.py [--doc PATH] [--json]
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--doc` | `specs/009-product-functional-reference/spec.md` | 被校验文档 |
| `--json` | 否 | 输出机器可读报告 `{ok, findings[], counts}` |
| `--root` | 仓库根（脚本上两级） | 源码根，便于测试用临时目录 |

**退出码**

| 码 | 含义 |
|---|---|
| 0 | 文档与实现一致 |
| 1 | 发现不一致（missing_api / missing_table） |
| 2 | 无法校验（文档/锚点/源码缺失） |

## 2. 文档侧契约（009）

- §10.1 表格第三列形如：`` `/api/model-control/import/preview`、`/api/model-control/import/apply` ``
- 服务标注：同一单元格内用 `（API 8400）` / `（Gateway 3421）` / `（DeepResearch 8441）` / `（AgentRL 8420）` 括注在路径之后；解析器只提取反引号内的路径，括注文本忽略，**不得新增列**（列索引是解析契约的一部分）。
- §7.4 表清单代码块每行一个表名，或用 `/` 分隔；外部服务表行内标注 `<!-- external -->`。
- 任何新增/重命名 API 与表，必须与代码同一次变更里更新文档（FR-014）。

## 3. 实现侧契约（apps/api）

- 路由必须通过 `APIRouter(prefix=…)` + `@router.<method>(…)`，或在 `main.py` 用 `@app.<method>`;
  直接拼在中间件里的路径不在校验范围（当前不存在）。
- 表必须通过 `CREATE TABLE IF NOT EXISTS <name>` 声明。

## 4. 已知例外

| 项 | 处理 |
|---|---|
| Gateway `:3421/v1` 路径 | 文档中以 `<service>` 形式出现，非 `/api/` 开头 → 跳过 |
| DeepResearch `:8441`、AgentRL `:8420` | 同上 |
| `plugin_records` | 文档必须用真实表名；不再接受 `plugins` |
| 旧路径（如 `/api/plugins`） | 文档删除；不加兼容别名 |

## 5. 验收

- `tests/test_check_doc_mappings.py`：
  - 正确文档（fixture）→ 退出 0；
  - 少一条路由 → 退出 1 且 `finding.line` 指向该行；
  - 通配前缀下 0 条路由 → 退出 1；
  - 表名写错 → 退出 1；
  - 锚点缺失 → 退出 2。
- 真实仓库运行 → 退出 0（本次修完 4 处漂移后）。
