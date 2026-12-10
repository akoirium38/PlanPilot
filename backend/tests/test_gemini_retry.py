"""GeminiClient retries overload errors, using a fake HTTP transport (no network)."""

import httpx
import pytest
from google.genai import types

from app.ai.gemini import AiUnavailable, GeminiClient
from app.config import Settings

OK_BODY = {"candidates": [{"content": {"role": "model", "parts": [{"text": "OK"}]}}]}
OVERLOADED = {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}}
BAD_REQUEST = {"error": {"code": 400, "message": "bad role", "status": "INVALID_ARGUMENT"}}


@pytest.fixture
def anyio_backend():
    return "asyncio"


class ScriptedGemini(httpx.AsyncBaseTransport):
    def __init__(self, *responses: tuple[int, dict]):
        self.responses = list(responses)
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        status, body = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return httpx.Response(status, json=body, request=request)


def _client(transport, attempts=3) -> GeminiClient:
    settings = Settings(
        gemini_api_key="test", gemini_model="test-model", gemini_retry_attempts=attempts
    )
    return GeminiClient(settings, transport=transport)


async def _ask(client):
    return await client.generate(
        contents=[types.Content(role="user", parts=[types.Part(text="hi")])]
    )


@pytest.mark.anyio
async def test_overload_is_retried_until_it_works():
    transport = ScriptedGemini((503, OVERLOADED), (503, OVERLOADED), (200, OK_BODY))

    response = await _ask(_client(transport))

    assert response.text == "OK"
    assert transport.calls == 3


@pytest.mark.anyio
async def test_gives_up_after_the_last_attempt():
    transport = ScriptedGemini((503, OVERLOADED))

    with pytest.raises(AiUnavailable, match="503"):
        await _ask(_client(transport, attempts=2))
    assert transport.calls == 2


@pytest.mark.anyio
async def test_bad_request_is_not_retried():
    transport = ScriptedGemini((400, BAD_REQUEST))

    with pytest.raises(AiUnavailable, match="400"):
        await _ask(_client(transport))
    assert transport.calls == 1
