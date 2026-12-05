# Quickstart: Agent Runtime Foundation

## Prerequisites

```bash
cd /Users/arron/Desktop/ArronAI007/OpenTalos
uv sync
cd apps/web && pnpm install
```

## 1. 单元与契约测试

```bash
.venv/bin/python -m pytest -q \
  tests/storage \
  tests/agent_runtime \
  tests/apps/api/test_session_routes.py \
  tests/apps/api/test_capability_routes.py \
  tests/gateway/test_request_correlation.py
```

期望：全部通过。

前端：

```bash
cd apps/web
npx tsc --noEmit
npx eslint .
pnpm test
```

## 2. 启动本地服务

```bash
scripts/start.sh
```

或分别启动：

```bash
uv run uvicorn apps.api.main:app --port 8400 --app-dir apps/api
uv run uvicorn apps.gateway.main:app --port 3421 --app-dir apps/gateway
cd apps/web && pnpm dev
```

## 3. 创建任务并获取 Session

```bash
TASK=$(curl -sS -X POST http://127.0.0.1:8400/api/tasks \
  -H 'content-type: application/json' -d '{}')
echo "$TASK"
TASK_ID=$(echo "$TASK" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
```

创建/获取 Session：

```bash
curl -sS "http://127.0.0.1:8400/api/sessions?task_id=$TASK_ID"
```

## 4. 验证实时事件流

```bash
SESSION_ID="<sessions 返回的 id>"
curl -N "http://127.0.0.1:8400/api/sessions/$SESSION_ID/events/stream?after=0"
```

在另一个终端向任务发送消息，期望看到：

```text
session.started
turn.started
usage.updated
turn.completed
session.completed
```

## 5. 验证能力开关

查看清单：

```bash
curl -sS http://127.0.0.1:8400/api/capabilities
```

关闭 shell：

```bash
curl -sS -X PUT "http://127.0.0.1:8400/api/sessions/$SESSION_ID/capabilities" \
  -H 'content-type: application/json' \
  -d '{"capabilities":[{"id":"shell","enabled":false}]}'
```

让 Agent 请求 shell；期望工具被拒绝，事件流出现 `tool.denied`，且没有命令执行。

## 6. 验证 Token 汇总

```bash
curl -sS "http://127.0.0.1:8400/api/sessions/$SESSION_ID/usage"
curl -sS "http://127.0.0.1:8400/api/model-control/usage.csv" | head
```

期望：Session 总 Token 与关联 Gateway 请求 `billable=1` 的明细之和一致。

## 7. 断线重放

1. 打开事件流，记下最后 `id`。
2. 断开连接。
3. 用 `after=<last_id>` 重新连接。
4. 确认没有重复 `sequence`，且缺失事件被补发。

## 8. 崩溃恢复

1. 启动一个 Session 并让状态进入 `running`。
2. 杀掉 API/Gateway 进程。
3. 重新启动。
4. 查询 Session：必须恢复为可继续状态或标记 `failed`，不能永久 `running`。

## 9. 并发写入

```bash
.venv/bin/python -m pytest -q tests/storage/test_concurrency.py
```

或运行脚本：

```bash
.venv/bin/python scripts/check_session_write_load.py --sessions 10 --seconds 30
```

期望：无 `database is locked`，Session 用量与请求账本一致。
