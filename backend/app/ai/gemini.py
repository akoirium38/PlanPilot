"""Thin wrapper around the Gemini API (Google AI Studio key).

Automatic function calling is off: the backend runs every tool call itself
(app/ai/tool_loop.py), so it can check and log each one.
"""

import httpx
from google import genai
from google.genai import errors, types

from app.config import Settings, get_settings

# Overloaded (429, 503) or a server-side failure. A 4xx like 400 means our request is
# wrong, so retrying it would only waste time.
RETRY_STATUS_CODES = [429, 500, 502, 503, 504]


def retry_options(attempts: int) -> types.HttpRetryOptions:
    return types.HttpRetryOptions(
        attempts=max(1, attempts),
        initial_delay=1.0,
        max_delay=4.0,
        exp_base=2.0,
        http_status_codes=RETRY_STATUS_CODES,
    )


class AiNotConfigured(RuntimeError):
    pass


class AiUnavailable(RuntimeError):
    """Gemini timed out or returned an API error, after the retries (2.4 E4, 2.7 E4)."""


class GeminiClient:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,  # tests: fake HTTP responses
    ) -> None:
        s = settings or get_settings()
        if not (s.gemini_api_key and s.gemini_model):
            raise AiNotConfigured("GEMINI_API_KEY / GEMINI_MODEL missing in backend/.env")
        self.model = s.gemini_model
        self._client = genai.Client(
            api_key=s.gemini_api_key,
            http_options=types.HttpOptions(
                timeout=int(s.gemini_timeout_seconds * 1000),
                retry_options=retry_options(s.gemini_retry_attempts),
                async_client_args={"transport": transport} if transport else None,
            ),
        )

    async def generate(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str | None = None,
        tool: types.Tool | None = None,
        response_json_schema: dict | None = None,
    ) -> types.GenerateContentResponse:
        """With response_json_schema, Gemini answers with JSON shaped by that schema (2.4)."""
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=[tool] if tool else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            response_mime_type="application/json" if response_json_schema else None,
            response_json_schema=response_json_schema,
        )
        try:
            return await self._client.aio.models.generate_content(
                model=self.model, contents=contents, config=config
            )
        except (errors.APIError, httpx.HTTPError, TimeoutError) as exc:
            raise AiUnavailable(f"{type(exc).__name__}: {exc}") from exc
