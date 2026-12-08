"""MCP stdio server exposing web_search and web_extract for any Agent."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from apps.runtime_paths import user_data_dir

from .key_rotation import RotatingTavilyClient, SearchKeyStore

DATABASE = Path(os.environ.get("OPENTALOS_DB_PATH", user_data_dir() / "chat.db"))
STORE = SearchKeyStore(DATABASE)
CLIENT = RotatingTavilyClient(STORE)

_TOOLS = [
    {
        "name": "web_search",
        "description": "Search the web and return titles, URLs, and snippets.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "max_results": {"type": "integer"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "web_extract",
        "description": "Fetch the readable content of one or more URLs.",
        "inputSchema": {
            "type": "object",
            "properties": {"urls": {"type": "array", "items": {"type": "string"}}},
            "required": ["urls"],
        },
    },
]


async def call_tool(name: str, arguments: dict) -> dict:
    if name == "web_search":
        response = await CLIENT.search(
            str(arguments["query"]), max_results=int(arguments.get("max_results", 5))
        )
        text = "\n\n".join(
            f"{index}. {item.title}\n   URL: {item.url}\n   {item.content}"
            for index, item in enumerate(response.results, start=1)
        )
    elif name == "web_extract":
        extracted = await CLIENT.extract([str(url) for url in arguments.get("urls", [])])
        text = "\n\n".join(
            f"{page.url}\n{page.raw_content}" for page in extracted.results
        )
    else:
        raise ValueError(f"unknown tool: {name}")
    return {"content": [{"type": "text", "text": text}], "isError": False}


async def serve() -> None:
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            break
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "id" not in request:
            continue
        method = request.get("method")
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "opentalos-websearch", "version": "0.1.0"},
                }
            elif method == "tools/list":
                result = {"tools": _TOOLS}
            elif method == "tools/call":
                params = request.get("params") or {}
                result = await call_tool(
                    params.get("name"), params.get("arguments") or {}
                )
            elif method == "ping":
                result = {}
            else:
                raise ValueError(f"unknown method: {method}")
            response = {"jsonrpc": "2.0", "id": request["id"], "result": result}
        except Exception as error:  # noqa: BLE001 - report to the MCP client
            response = {
                "jsonrpc": "2.0",
                "id": request["id"],
                "error": {"code": -32000, "message": str(error)},
            }
        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    asyncio.run(serve())
