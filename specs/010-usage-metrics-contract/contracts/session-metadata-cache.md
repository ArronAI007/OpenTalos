# Contract — 会话元数据缓存（文件接口）

**文件**：`<data>/cache/session-metadata.json`
**生产者**：`packages/agent_platform/session_metadata.py::SessionMetadataScanner`
**消费者**：`/api/local-sessions`（`LocalSessionService.list_sessions_fast`）、`/api/model-control/usage/sessions`
**变更原因**：当前缓存路径与进程内单例写死 `Path.home()`，不区分数据目录，导致测试与便携模式串数据（审计 D7）。

## 1. 路径解析

```text
cache_path = <data>/cache/session-metadata.json
<data>     = OPENTALOS_DATA_DIR | <repo>/.data        # apps/runtime_paths.user_data_dir()
```

- `scan_session_metadata(home=None, cache_path=None)`：`cache_path` 为空时回退到
  `<data>/cache/session-metadata.json`（由调用方注入，包内不读取 `user_data_dir()`，保持分层）。
- 同一进程可以先后处理不同 `home`；**缓存与内存快照都必须按键隔离**，不得跨 home 复用。

## 2. 文件格式（v2）

```jsonc
{
  "version": 2,
  "home": "/Users/me",
  "scanned_at": 1765142400,
  "sessions": [ { "session_id": "…", "source": "codex", "title": "…", "project": "…",
                  "cwd": "…", "file": "…", "size_bytes": 1234,
                  "updated_at": "…", "started_at": "…",
                  "messages": 12, "user_messages": 4, "assistant_messages": 8,
                  "tool_calls": 3, "models": ["…"],
                  "skills": {}, "tools": {}, "tool_days": {}, "compactions": 0 } ]
}
```

**兼容**：读到 v1（裸数组或 `version` 缺失）→ 视为未命中并重扫，不抛错、不覆盖前先校验可解析。

## 3. 读取契约

| 条件 | 结果 |
|---|---|
| 文件不存在 | `None`（调用方触发重扫） |
| JSON 非法 / 顶层不是对象 / `version != 2` | `None` |
| `home != 当前 home` | `None` |
| `scanned_at` 距今 > 86400s | `None` |
| `sessions` 不是数组 | `None` |
| 其余 | 返回 `sessions` 列表 |

**不变式**

1. 读取函数**不得**返回其他 `home` 的会话（FR-026）。
2. 未命中时调用方执行一次全量扫描并原子写回；不阻塞首屏（后台任务）。
3. 写入失败（权限/磁盘）不得导致接口 500，只记录并继续用内存结果。

## 4. 写入契约

- 临时文件 + `os.replace` 原子替换，避免读到半截 JSON。
- 每次写入刷新 `scanned_at`；`home` 使用 `str(Path(home).expanduser())` 规范形式。
- 索引内容不含任何消息正文（仅标题/预览截断），符合 FR-023。

## 5. 失效与重建

| 触发 | 行为 |
|---|---|
| API 启动 | 后台 `scan_session_metadata(home, cache_path)`（首屏先从缓存返回） |
| 会话用量扫描循环（默认 60s） | 扫描后重写元数据快照 |
| 缓存过期（> 24h） | 读取即未命中，触发重扫 |
| 数据目录切换（`OPENTALOS_DATA_DIR` 变化） | 路径随之变化，天然隔离 |

## 6. 验收

- `tests/agent_platform/test_local_sessions.py::test_cache_is_scoped_to_home`：
  写入 home A 的缓存后，用 home B 读取必须返回 `None`。
- `tests/apps/api/test_local_session_routes.py::test_local_session_routes`：使用 `tmp_path` 作为 home +
  cache_path 时，列表只包含该 home 的会话（修复当前失败用例）。
- `tests/apps/api/test_local_session_routes.py::test_cache_from_other_home_is_ignored`：
  预置一份指向真实 home 的缓存文件，接口不得展示其内容。
