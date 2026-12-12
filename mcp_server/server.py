"""
server.py - FastMCP server exposing the deterministic tax tools to the agent.
Server FastMCP yang membuka tool pajak deterministik untuk agent.

Local  / Lokal :  python -m mcp_server.server
Deploy / Deploy:  MCP_TRANSPORT=streamable-http PORT=8000 python -m mcp_server.server   (endpoint: /mcp)
Inspect:          npx @modelcontextprotocol/inspector python -m mcp_server.server
"""
import os

from mcp.server.fastmcp import FastMCP

from mcp_server.tools import TOOLS

mcp = FastMCP("fintax-agent", host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "8000")))
for _fn in TOOLS.values():
    mcp.tool()(_fn)

if __name__ == "__main__":
    transport = os.getenv("MCP_TRANSPORT", "stdio")  # stdio (local) | streamable-http (deployed)
    mcp.run() if transport == "stdio" else mcp.run(transport="streamable-http")
