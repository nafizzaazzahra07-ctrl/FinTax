"""
toolbox.py - How the agent calls tools: via the real MCP server, or directly (fallback).
Cara agent memanggil tool: lewat server MCP asli, atau langsung (fallback).

TOOLBOX=mcp (default) -> spawns `python -m mcp_server.server` over stdio and calls tools through MCP.
TOOLBOX=local         -> direct Python calls (faster, no subprocess).
TOOLBOX=http          -> MCP_URL=https://your-server/mcp (deployed server, streamable HTTP).
"""
from __future__ import annotations
import asyncio, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ToolError(Exception):
    pass


class LocalToolbox:
    name = "local"

    def call(self, tool: str, args: dict) -> dict:
        from mcp_server.tools import TOOLS
        if tool not in TOOLS:
            raise ToolError(f"unknown tool {tool}")
        out = TOOLS[tool](**args)
        return {"result": out} if isinstance(out, list) else out


def _unwrap(res) -> dict:
    if getattr(res, "isError", False):
        text = " ".join(getattr(c, "text", "") for c in res.content)
        raise ToolError(text or "tool error")
    sc = getattr(res, "structuredContent", None)
    if isinstance(sc, dict):
        return sc  # {"result": [...]} for list-returning tools, plain dict otherwise
    texts = [c.text for c in res.content if getattr(c, "text", None)]
    if len(texts) == 1:
        return json.loads(texts[0])
    return {"result": [json.loads(t) for t in texts]}


class MCPToolbox:
    """Real MCP client. One short-lived session per call (simple and robust)."""

    def __init__(self, transport: str = "stdio", url: str | None = None):
        self.transport, self.url = transport, url
        self.name = f"mcp-{transport}"

    async def _call(self, tool: str, args: dict):
        from mcp import ClientSession
        if self.transport == "http":
            from mcp.client.streamable_http import streamablehttp_client
            cm = streamablehttp_client(self.url)
        else:
            from mcp import StdioServerParameters
            from mcp.client.stdio import stdio_client
            cm = stdio_client(StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"],
                                                    cwd=str(ROOT), env={**os.environ, "MCP_TRANSPORT": "stdio"}))
        async with cm as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(tool, args)

    def call(self, tool: str, args: dict) -> dict:
        res = asyncio.run(asyncio.wait_for(self._call(tool, args), timeout=40))
        return _unwrap(res)


class FallbackToolbox:
    """Try MCP first; if it fails, use local and record why. / Coba MCP dulu, gagal -> lokal."""

    def __init__(self, primary, fallback):
        self.primary, self.fallback = primary, fallback
        self.name = primary.name
        self.last_via, self.last_error = primary.name, None

    def call(self, tool: str, args: dict) -> dict:
        try:
            out = self.primary.call(tool, args)
            self.last_via, self.last_error = self.primary.name, None
            return out
        except Exception as e:  # noqa: BLE001
            self.last_via, self.last_error = self.fallback.name, f"{type(e).__name__}: {e}"
            return self.fallback.call(tool, args)


def get_toolbox():
    mode = os.getenv("TOOLBOX", "mcp").lower()
    if mode == "local":
        return LocalToolbox()
    if mode == "http" and os.getenv("MCP_URL"):
        return FallbackToolbox(MCPToolbox("http", os.getenv("MCP_URL")), LocalToolbox())
    return FallbackToolbox(MCPToolbox("stdio"), LocalToolbox())
