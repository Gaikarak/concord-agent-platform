"""In-process MCP client: speaks real JSON-RPC 2.0 frames to the raw MCP server (pgmcp-raw), one connection per
principal. Same wire format a stdio client would send; no function-call shortcut around auth or the SQL guard."""

from __future__ import annotations

import json
from typing import Any

from mcp_pg.server import Server


class McpError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(f"MCP {code}: {message}")
        self.code, self.message = code, message


class McpClient:
    def __init__(self, server: Server, token: str):
        self.server, self._id = server, 0
        self._rpc(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "concord", "version": "1"},
                "_meta": {"authToken": token},
            },
        )
        self.server.handle_line(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def _rpc(self, method: str, params: dict) -> Any:
        self._id += 1
        resp = self.server.handle_line(
            json.dumps({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params})
        )
        if "error" in resp:
            raise McpError(resp["error"]["code"], resp["error"]["message"])
        return resp["result"]

    def tools(self) -> list[str]:
        return [t["name"] for t in self._rpc("tools/list", {})["tools"]]

    def call(self, tool: str, **arguments) -> Any:
        res = self._rpc("tools/call", {"name": tool, "arguments": arguments})
        payload = json.loads(res["content"][0]["text"])
        if res.get("isError"):
            raise McpError(-1, payload.get("error", "tool error"))
        return payload
