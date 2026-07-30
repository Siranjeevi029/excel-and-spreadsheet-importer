"""MCP server exposing this project's tool registry (CSV generation, Excel
import, Google Sheets import, verification) over stdio, so any MCP client
(Claude Desktop, Claude Code, etc.) can drive the same tools this agent uses
internally — not a separate reimplementation, the exact same registry.

Run with:
    python -m agent.mcp_server
"""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from agent.registry import registry

# Importing these registers every tool with the global registry.
from agent.tools import csv_tools, excel_tools, sheets_tools, verify_tools  # noqa: F401

mcp = FastMCP("employee-data-agent")

for spec in registry.all():
    mcp.add_tool(spec.func, name=spec.name, description=spec.description)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
