# Data Model — 文档映射校验

**无运行时数据**；这里定义校验脚本内部的两个结构，以及文档必须满足的格式。

## 1. 文档映射条目（从 009 解析）

```python
@dataclass(frozen=True)
class DocApiEntry:
    line: int            # 文档行号，用于报错
    menu: str            # 左侧菜单名
    path: str            # /api/... 或含 * / {id}
    method: str | None   # 文档未写方法时为 None

@dataclass(frozen=True)
class DocTableEntry:
    line: int
    name: str            # 表名
    external: bool       # 标注 external 的跳过校验
```

## 2. 实现侧结构

```python
@dataclass(frozen=True)
class RouteEntry:
    method: str          # GET/POST/...
    path: str            # 完整路径（含前缀，占位符保留为 {}）

@dataclass(frozen=True)
class TableEntry:
    name: str            # CREATE TABLE IF NOT EXISTS 的名字
    source: str          # 文件:行
```

## 3. 匹配规则

| 文档写法 | 匹配方式 |
|---|---|
| `/api/x` | 精确等于某条 `RouteEntry.path` |
| `/api/x/*` | 存在同一方法下以 `/api/x/` 开头的路由（至少 1 条） |
| `/api/x/{id}` | 与 `{}` 占位后的路径逐段匹配（段数相同） |
| `<task_id>` | 同 `{id}` |
| 文档未写方法 | 任一方法命中即可 |
| 表名 | 精确等于某条 `TableEntry.name`（大小写敏感） |

**解析边界**

- §7.4 代码块中以 `~`、`/`、`.` 开头的行视为**文件路径**（如 `~/.cache/opentalos/session-metadata.json`），不参与表名解析。
- 表名通配（`privacy_*`、`agent_platform_*`）按前缀匹配，且要求至少命中 1 张真实表（与 API 通配同一规则）。
- 行内 `<!-- external -->` 或 `# external` 表示外部服务表，跳过存在性检查。

## 4. 校验报告

```python
@dataclass(frozen=True)
class Finding:
    kind: str        # missing_api | missing_table | bad_doc
    line: int
    detail: str
```

退出码：`0` 无发现；`1` 有 finding；`2` 脚本无法运行（文件/锚点缺失）。

## 5. 文档格式约束（契约）

1. §10.1 表格第三列用 `、` 分隔多个 API；每条以 `/api/` 或 `<service>` 开头。
2. §7.4 的表清单放在 ```text 代码块内，每行一个表名或以 `/` 分隔。
3. 外部服务表必须行内标注 `<!-- external -->`。
4. 不得把已废弃路径写成可用项；需要保留历史说明时放在代码块外的正文中。
