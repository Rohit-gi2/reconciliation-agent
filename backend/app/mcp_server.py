"""Expose dashboard counts as a local MCP tool."""

import asyncio
import json
import os
import sys

from mcp import Client, StdioServerParameters
from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from .main import summary

server = MCPServer("Bank Reconciliation")


@server.tool(annotations=ToolAnnotations(read_only_hint=True))
def get_reconciliation_summary() -> dict[str, dict[str, int]]:
    """Return aggregate counts by transaction and suggestion status."""
    return summary()


async def check_tool() -> None:
    """Launch the server and call its tool over stdio."""
    command = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp_server"],
        env={"DATABASE_URL": os.environ["DATABASE_URL"]},
    )
    async with Client(command) as client:
        result = await client.call_tool("get_reconciliation_summary", {})
        if result.is_error:
            raise SystemExit("MCP summary call failed.")
        print(json.dumps(result.structured_content, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        asyncio.run(check_tool())
    else:
        server.run(transport="stdio")
