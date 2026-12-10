"""The MCP server in memory (no HTTP, so no hidden context headers)."""

import pytest
from mcp import Client

from app.ai.tool_loop import outcome_from_result
from app.mcp_server.server import mcp


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_get_plan_is_listed_without_hidden_arguments():
    async with Client(mcp) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}

    assert "get_plan" in tools
    # project_id and the JWT come from headers: Gemini must not see them as arguments.
    assert tools["get_plan"].input_schema.get("properties", {}) == {}


@pytest.mark.anyio
async def test_call_without_context_is_forbidden():
    async with Client(mcp) as client:
        result = await client.call_tool("get_plan", {})

    outcome = outcome_from_result(result)
    assert not outcome.ok
    assert outcome.error_code == "FORBIDDEN"
