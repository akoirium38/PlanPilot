"""Gemini <-> MCP tool loop (workflow 2.7, docs/mcp-tools.md).

Gemini picks tool calls, the backend runs each one on the MCP server with the
hidden context (user JWT + project id), and sends results or errors back so
Gemini can correct itself. At most `max_rounds` tool rounds per message.
"""

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx2
from google.genai import types
from mcp import Client
from mcp import types as mcp_types
from mcp.client.streamable_http import streamable_http_client

from app.mcp_server.context import PROJECT_HEADER

MAX_TOOL_ROUNDS = 5  # 2.7

_ERROR_CODE = re.compile(r"\b([A-Z][A-Z_]{2,}):\s*(.*)", re.DOTALL)


@dataclass
class ToolOutcome:
    ok: bool
    data: Any = None
    error_code: str | None = None
    error_message: str | None = None


class ToolCaller(Protocol):
    async def list_tools(self) -> list[mcp_types.Tool]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutcome: ...


def parse_tool_error(text: str) -> tuple[str, str]:
    """'Error executing tool x: NOT_FOUND: no such task' -> ('NOT_FOUND', 'no such task')."""
    match = _ERROR_CODE.search(text)
    if match:
        return match.group(1), match.group(2).strip()
    return "TOOL_ERROR", text.strip()


def outcome_from_result(result: mcp_types.CallToolResult) -> ToolOutcome:
    text = "\n".join(c.text for c in result.content if isinstance(c, mcp_types.TextContent))
    if result.is_error:
        code, message = parse_tool_error(text)
        return ToolOutcome(ok=False, error_code=code, error_message=message)
    data = result.structured_content if result.structured_content is not None else text
    return ToolOutcome(ok=True, data=data)


class McpToolCaller:
    def __init__(self, client: Client) -> None:
        self._client = client

    async def list_tools(self) -> list[mcp_types.Tool]:
        return list((await self._client.list_tools()).tools)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        return outcome_from_result(await self._client.call_tool(name, arguments))


@asynccontextmanager
async def mcp_tool_caller(url: str, *, jwt: str, project_id: str) -> AsyncIterator[McpToolCaller]:
    """Open an MCP session for one chat request, with the hidden context as headers."""
    headers = {"Authorization": f"Bearer {jwt}", PROJECT_HEADER: project_id}
    async with (
        httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30.0, read=120.0)) as http,
        Client(streamable_http_client(url, http_client=http)) as client,
    ):
        yield McpToolCaller(client)


def to_gemini_tool(tools: list[mcp_types.Tool]) -> types.Tool:
    return types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name=tool.name,
                description=tool.description or "",
                parameters_json_schema=tool.input_schema,
            )
            for tool in tools
        ]
    )


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict[str, Any]
    outcome: ToolOutcome


@dataclass
class LoopResult:
    text: str
    calls: list[ToolCallRecord] = field(default_factory=list)
    rounds: int = 0
    # None = Gemini finished with a text reply; "max_rounds" / "forbidden" = stopped early
    stopped: str | None = None


class Generator(Protocol):
    async def generate(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str | None = None,
        tool: types.Tool | None = None,
    ) -> types.GenerateContentResponse: ...


async def run_tool_loop(
    gemini: Generator,
    tools: ToolCaller,
    *,
    contents: list[types.Content],
    system_instruction: str | None = None,
    max_rounds: int = MAX_TOOL_ROUNDS,
) -> LoopResult:
    """Raises AiUnavailable (from GeminiClient) if Gemini fails; tool errors never raise."""
    declared = await tools.list_tools()
    gemini_tool = to_gemini_tool(declared) if declared else None
    history = list(contents)
    calls: list[ToolCallRecord] = []
    rounds = 0

    while True:
        response = await gemini.generate(
            contents=history, system_instruction=system_instruction, tool=gemini_tool
        )
        function_calls = response.function_calls or []
        if not function_calls:
            return LoopResult(text=response.text or "", calls=calls, rounds=rounds)
        if rounds >= max_rounds:
            return LoopResult(text="", calls=calls, rounds=rounds, stopped="max_rounds")

        rounds += 1
        history.append(response.candidates[0].content)
        reply_parts: list[types.Part] = []
        for fc in function_calls:
            arguments = dict(fc.args or {})
            outcome = await tools.call_tool(fc.name or "", arguments)
            calls.append(ToolCallRecord(name=fc.name or "", arguments=arguments, outcome=outcome))
            if outcome.error_code == "FORBIDDEN":
                # 2.12: the caller lost access mid-chat; stop instead of letting Gemini retry.
                return LoopResult(text="", calls=calls, rounds=rounds, stopped="forbidden")
            payload = (
                {"result": outcome.data}
                if outcome.ok
                else {"error": f"{outcome.error_code}: {outcome.error_message}"}
            )
            reply_parts.append(types.Part.from_function_response(name=fc.name, response=payload))
        # Function responses go back with role "user": the Gemini API rejects role "tool".
        history.append(types.Content(role="user", parts=reply_parts))
