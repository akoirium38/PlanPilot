"""App settings, read from environment variables and `backend/.env`."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "PlanPilot API"
    environment: str = "development"
    # Origins allowed to call the API from a browser (2.13: the Next.js dev server only).
    cors_origins: list[str] = ["http://localhost:3000"]
    # Used to build links that open the frontend, e.g. invite links (2.3).
    frontend_url: str = "http://localhost:3000"

    # Supabase (hosted). Optional here so the app and unit tests run without them.
    supabase_url: str | None = None
    # Publishable (anon) key: safe in the browser, all access goes through RLS.
    supabase_publishable_key: str | None = None
    # Secret (service role) key: bypasses RLS. Backend only, never sent to the browser.
    supabase_secret_key: str | None = None

    # Password for the demo users created by scripts/seed.py (dev only).
    seed_user_password: str | None = None

    # Gemini (Google AI Studio)
    gemini_api_key: str | None = None
    gemini_model: str | None = None
    gemini_timeout_seconds: float = 30.0
    # Total tries per Gemini call (1 = no retry). Only overload / server errors are retried.
    # 3 tries x 30 s + waits stays under the 120 s request budget (docs/api-design.md).
    gemini_retry_attempts: int = 3
    # 2.4: total time for one plan generation (all Gemini attempts), under the 120 s
    # request timeout in docs/api-design.md.
    plan_generation_budget_seconds: float = 110.0

    # MCP server (docs/mcp-tools.md): its own process on localhost
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8001

    @property
    def mcp_server_url(self) -> str:
        return f"http://{self.mcp_host}:{self.mcp_port}/mcp"


@lru_cache
def get_settings() -> Settings:
    return Settings()
