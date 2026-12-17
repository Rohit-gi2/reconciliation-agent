import asyncio

import pytest
from mcp import Client

from app import mcp_server


def test_mcp_exposes_only_read_only_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    counts = {"transactions": {"unresolved": 2}, "suggestions": {"pending": 3}}
    monkeypatch.setattr(mcp_server, "summary", lambda: counts)

    async def call_summary() -> None:
        async with Client(mcp_server.server) as client:
            tools = (await client.list_tools()).tools
            assert [tool.name for tool in tools] == ["get_reconciliation_summary"]
            annotations = tools[0].annotations
            assert annotations is not None and annotations.read_only_hint
            result = await client.call_tool("get_reconciliation_summary", {})
            assert not result.is_error
            assert result.structured_content == counts

    asyncio.run(call_summary())
