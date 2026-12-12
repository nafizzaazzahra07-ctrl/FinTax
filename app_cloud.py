"""
app_cloud.py - Cloud HTTP + MCP entrypoint for FinTax-agent.
Exposes REST tool endpoints for frontend clients (e.g. Natively AI) alongside
the FastMCP streamable-HTTP server mounted at /mcp.
"""
from __future__ import annotations

import hmac
import os
from contextlib import asynccontextmanager
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from mcp_server.server import mcp
from mcp_server.tools import TOOLS

load_dotenv()

mcp.settings.streamable_http_path = "/"
_mcp_app = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Manage the FastMCP streamable-HTTP session manager lifecycle."""
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="FinTax-agent Cloud API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ToolCallRequest(BaseModel):
    """Request payload containing keyword arguments for a deterministic tool."""

    args: dict[str, Any] = Field(default_factory=dict)


def _verify_api_key(x_api_key: Optional[str]) -> None:
    """Require X-API-Key to match APP_API_KEY when set; allow open demo access if unset."""
    expected = os.getenv("APP_API_KEY", "").strip()
    if not expected:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


@app.get("/health")
def health() -> dict[str, Any]:
    """Return service health and available tool names."""
    return {"status": "healthy", "tools": list(TOOLS.keys())}


@app.post("/api/tools/{tool_name}")
def execute_tool(
    tool_name: str,
    req: ToolCallRequest,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> dict[str, Any]:
    """Validate optional API key and execute the requested deterministic tool."""
    _verify_api_key(x_api_key)
    tool_fn = TOOLS.get(tool_name)
    if tool_fn is None:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {tool_name}")
    try:
        result = tool_fn(**req.args)
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"tool": tool_name, "result": result}


app.mount("/mcp", _mcp_app)
