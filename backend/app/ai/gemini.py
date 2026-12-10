"""Thin wrapper around the Gemini API (Google AI Studio key).

Automatic function calling is off: the backend runs every tool call itself
(app/ai/tool_loop.py), so it can check and log each one.
"""

import httpx
from google import genai
from google.genai import errors, types

from app.config import Settings, get_settings


class AiNotConfigured(RuntimeError):
    pass


class AiUnavailable(RuntimeError):
    """Gemini timed out or returned an API error (2.4 E4, 2.7 E4)."""


class GeminiClient:
    def __init__(self, settings: Settings | None = None) -> None:
        s = settings or get_settings()
        if not (s.gemini_api_key and s.gemini_model):
            raise AiNotConfigured("GEMINI_API_KEY / GEMINI_MODEL missing in backend/.env")
        self.model = s.gemini_model
        self._client = genai.Client(
            api_key=s.gemini_api_key,
            http_options=types.HttpOptions(timeout=int(s.gemini_timeout_seconds * 1000)),
        )

    async def generate(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str | None = None,
        tool: types.Tool | None = None,
    ) -> types.GenerateContentResponse:
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[tool] if tool else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            return await self._client.aio.models.generate_content(
                model=self.model, contents=contents, config=config
            )
        except (errors.APIError, httpx.HTTPError, TimeoutError) as exc:
            raise AiUnavailable(f"{type(exc).__name__}: {exc}") from exc
