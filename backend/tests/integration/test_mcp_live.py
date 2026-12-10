"""MCP server over real HTTP + hosted Supabase, and one live Gemini call.

uv run python -m scripts.seed
uv run pytest -m integration
"""

import os
import socket
import threading
import time
import uuid

import pytest
import uvicorn
from google.genai import types

from app.ai.gemini import GeminiClient
from app.ai.tool_loop import ToolOutcome, mcp_tool_caller, run_tool_loop
from app.config import get_settings
from app.mcp_server.server import mcp
from scripts.seed_data import CO_LEAD_EMAIL, LEADER_EMAIL, MEMBER_EMAIL, PROJECT_NAME
from tests.integration.test_rls import _login

pytestmark = pytest.mark.integration
settings = get_settings()


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="module")
def mcp_url():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            mcp.streamable_http_app(host="127.0.0.1"),
            host="127.0.0.1",
            port=port,
            log_level="warning",
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(timeout=5)


def _session(email: str):
    client = _login(email)
    return client, client.auth.get_session().access_token


@pytest.fixture(scope="module")
def leader_ctx():
    client, token = _session(LEADER_EMAIL)
    project_id = (
        client.table("projects").select("id").eq("name", PROJECT_NAME).execute().data[0]["id"]
    )
    return token, project_id


@pytest.mark.anyio
async def test_leader_gets_the_plan_over_http(mcp_url, leader_ctx):
    token, project_id = leader_ctx
    async with mcp_tool_caller(mcp_url, jwt=token, project_id=project_id) as tools:
        assert [t.name for t in await tools.list_tools()] == ["get_plan"]
        outcome = await tools.call_tool("get_plan", {})

    assert outcome.ok, outcome
    plan = outcome.data
    assert plan["project"]["name"] == PROJECT_NAME
    assert [len(m["tasks"]) for m in plan["milestones"]] == [4, 3]
    assert len(plan["team"]) == 4


@pytest.mark.anyio
async def test_co_lead_can_use_the_tools(mcp_url, leader_ctx):
    _, project_id = leader_ctx
    _, token = _session(CO_LEAD_EMAIL)
    async with mcp_tool_caller(mcp_url, jwt=token, project_id=project_id) as tools:
        assert (await tools.call_tool("get_plan", {})).ok


@pytest.mark.anyio
async def test_member_is_forbidden(mcp_url, leader_ctx):
    _, project_id = leader_ctx
    _, token = _session(MEMBER_EMAIL)
    async with mcp_tool_caller(mcp_url, jwt=token, project_id=project_id) as tools:
        outcome = await tools.call_tool("get_plan", {})

    assert outcome.error_code == "FORBIDDEN"


@pytest.mark.anyio
async def test_other_project_id_is_forbidden(mcp_url, leader_ctx):
    token, _ = leader_ctx
    async with mcp_tool_caller(mcp_url, jwt=token, project_id=str(uuid.uuid4())) as tools:
        outcome = await tools.call_tool("get_plan", {})

    assert outcome.error_code == "FORBIDDEN"


@pytest.mark.anyio
async def test_forged_token_is_forbidden(mcp_url, leader_ctx):
    token, project_id = leader_ctx
    header, payload, _ = token.split(".")
    async with mcp_tool_caller(
        mcp_url, jwt=f"{header}.{payload}.forged", project_id=project_id
    ) as t:
        outcome = await t.call_tool("get_plan", {})

    assert outcome.error_code == "FORBIDDEN"


class _StaticPlanTools:
    async def list_tools(self):
        from mcp import types as mcp_types

        return [
            mcp_types.Tool(
                name="get_plan",
                description="Get the current project plan.",
                input_schema={"type": "object", "properties": {}},
            )
        ]

    async def call_tool(self, name, arguments):
        return ToolOutcome(
            ok=True,
            data={"milestones": [{"title": "Login"}, {"title": "Grades"}, {"title": "Launch"}]},
        )


@pytest.mark.anyio
@pytest.mark.skipif(
    os.environ.get("LIVE_GEMINI") != "1",
    reason="Live Gemini test is opt-in (Gemini was returning 503 high demand on 2026-12-10). "
    "Run with LIVE_GEMINI=1 to include it.",
)
@pytest.mark.skipif(
    not (settings.gemini_api_key and settings.gemini_model),
    reason="GEMINI_API_KEY / GEMINI_MODEL missing",
)
async def test_live_gemini_calls_a_tool_and_answers():
    result = await run_tool_loop(
        GeminiClient(),
        _StaticPlanTools(),
        system_instruction="Answer questions about the project plan. Use get_plan to read it.",
        contents=[
            types.Content(
                role="user", parts=[types.Part(text="How many milestones does the plan have?")]
            )
        ],
    )

    assert [c.name for c in result.calls] == ["get_plan"]
    assert "3" in result.text or "three" in result.text.lower()
