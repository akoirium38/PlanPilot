"""run_tool_loop with a scripted fake Gemini and fake tools (no network)."""

from typing import Any

import pytest
from google.genai import types
from mcp import types as mcp_types

from app.ai.gemini import AiUnavailable
from app.ai.tool_loop import (
    ToolOutcome,
    outcome_from_result,
    parse_tool_error,
    run_tool_loop,
    to_gemini_tool,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def text_reply(text: str) -> types.GenerateContentResponse:
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(role="model", parts=[types.Part(text=text)]))
        ]
    )


def tool_reply(*calls: tuple[str, dict]) -> types.GenerateContentResponse:
    parts = [types.Part(function_call=types.FunctionCall(name=n, args=a)) for n, a in calls]
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))]
    )


class FakeGemini:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[list[types.Content]] = []

    async def generate(self, *, contents, system_instruction=None, tool=None):
        self.requests.append(list(contents))
        reply = self.responses.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeTools:
    def __init__(self, outcomes: dict[str, ToolOutcome]):
        self.outcomes = outcomes
        self.called: list[tuple[str, dict]] = []

    async def list_tools(self):
        return [
            mcp_types.Tool(name=name, description=name, input_schema={"type": "object"})
            for name in self.outcomes
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        self.called.append((name, arguments))
        return self.outcomes.get(
            name, ToolOutcome(ok=False, error_code="TOOL_ERROR", error_message="unknown tool")
        )


START = [types.Content(role="user", parts=[types.Part(text="hi")])]


def _function_responses(contents: list[types.Content]) -> list[dict]:
    return [
        p.function_response.response for c in contents for p in c.parts or [] if p.function_response
    ]


@pytest.mark.anyio
async def test_text_reply_without_tools():
    result = await run_tool_loop(FakeGemini(text_reply("Hello")), FakeTools({}), contents=START)

    assert result.text == "Hello"
    assert result.calls == [] and result.rounds == 0 and result.stopped is None


@pytest.mark.anyio
async def test_tool_result_is_sent_back_then_final_text():
    gemini = FakeGemini(tool_reply(("get_plan", {})), text_reply("There are 2 milestones."))
    tools = FakeTools({"get_plan": ToolOutcome(ok=True, data={"milestones": [1, 2]})})

    result = await run_tool_loop(gemini, tools, contents=START)

    assert result.text == "There are 2 milestones."
    assert result.rounds == 1
    assert len(START) == 1  # the caller's history is copied, not changed
    assert tools.called == [("get_plan", {})]
    assert _function_responses(gemini.requests[1]) == [{"result": {"milestones": [1, 2]}}]
    # Gemini only accepts the roles "user" and "model" (a live run rejected "tool").
    assert [c.role for c in gemini.requests[1]] == ["user", "model", "user"]


@pytest.mark.anyio
async def test_tool_error_goes_back_to_gemini_with_its_code():
    gemini = FakeGemini(
        tool_reply(("remove_task", {"task_id": "x"})), text_reply("That task doesn't exist.")
    )
    tools = FakeTools(
        {"remove_task": ToolOutcome(ok=False, error_code="NOT_FOUND", error_message="no task")}
    )

    result = await run_tool_loop(gemini, tools, contents=START)

    assert result.stopped is None
    assert _function_responses(gemini.requests[1]) == [{"error": "NOT_FOUND: no task"}]
    assert not result.calls[0].outcome.ok


@pytest.mark.anyio
async def test_several_calls_in_one_round_are_all_run():
    gemini = FakeGemini(tool_reply(("a", {}), ("b", {"x": 1})), text_reply("done"))
    tools = FakeTools({"a": ToolOutcome(ok=True, data=1), "b": ToolOutcome(ok=True, data=2)})

    result = await run_tool_loop(gemini, tools, contents=START)

    assert [c.name for c in result.calls] == ["a", "b"]
    assert result.rounds == 1


@pytest.mark.anyio
async def test_stops_after_max_rounds():
    gemini = FakeGemini(*[tool_reply(("get_plan", {})) for _ in range(4)])
    tools = FakeTools({"get_plan": ToolOutcome(ok=True, data={})})

    result = await run_tool_loop(gemini, tools, contents=START, max_rounds=3)

    assert result.stopped == "max_rounds"
    assert result.rounds == 3
    assert len(tools.called) == 3


@pytest.mark.anyio
async def test_final_text_after_the_last_allowed_round_is_kept():
    gemini = FakeGemini(tool_reply(("get_plan", {})), text_reply("ok"))
    tools = FakeTools({"get_plan": ToolOutcome(ok=True, data={})})

    result = await run_tool_loop(gemini, tools, contents=START, max_rounds=1)

    assert result.text == "ok" and result.stopped is None


@pytest.mark.anyio
async def test_forbidden_stops_the_loop():
    gemini = FakeGemini(tool_reply(("get_plan", {}), ("other", {})))
    tools = FakeTools(
        {"get_plan": ToolOutcome(ok=False, error_code="FORBIDDEN", error_message="demoted")}
    )

    result = await run_tool_loop(gemini, tools, contents=START)

    assert result.stopped == "forbidden"
    assert tools.called == [("get_plan", {})]  # the second call is not run


@pytest.mark.anyio
async def test_gemini_failure_is_raised():
    with pytest.raises(AiUnavailable):
        await run_tool_loop(FakeGemini(AiUnavailable("timeout")), FakeTools({}), contents=START)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Error executing tool x: NOT_FOUND: no such task", ("NOT_FOUND", "no such task")),
        ("FORBIDDEN: demoted", ("FORBIDDEN", "demoted")),
        ("something broke", ("TOOL_ERROR", "something broke")),
    ],
)
def test_parse_tool_error(text, expected):
    assert parse_tool_error(text) == expected


def test_outcome_from_error_and_success_results():
    error = mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="DB_ERROR: nothing changed")],
        is_error=True,
    )
    ok = mcp_types.CallToolResult(content=[], structured_content={"a": 1})

    assert outcome_from_result(error).error_code == "DB_ERROR"
    assert outcome_from_result(ok) == ToolOutcome(ok=True, data={"a": 1})


def test_mcp_tools_become_gemini_function_declarations():
    schema = {"type": "object", "properties": {"task_id": {"type": "string"}}}
    tool = to_gemini_tool(
        [mcp_types.Tool(name="remove_task", description="Remove a task", input_schema=schema)]
    )

    declaration = tool.function_declarations[0]
    assert declaration.name == "remove_task"
    assert declaration.parameters_json_schema == schema
