# MCP server only (deploy to Render / Railway / Fly.io). / Hanya server MCP.
FROM python:3.12-slim
WORKDIR /app
COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt
COPY mcp_server/ mcp_server/
ENV MCP_TRANSPORT=streamable-http HOST=0.0.0.0 PORT=8000
EXPOSE 8000
CMD ["python", "-m", "mcp_server.server"]
