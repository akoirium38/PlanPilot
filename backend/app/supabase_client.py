"""Supabase clients (docs/rls-policies.md, "How requests reach the database").

- user_client(jwt): publishable key + the user's token, so every query runs under RLS.
- service_client(): secret key, bypasses RLS. Only for writing assistant / system chat messages.
"""

from supabase import Client, ClientOptions, create_client

from app.config import Settings, get_settings


class SupabaseNotConfigured(RuntimeError):
    pass


def _options() -> ClientOptions:
    return ClientOptions(auto_refresh_token=False, persist_session=False)


def user_client(jwt: str, settings: Settings | None = None) -> Client:
    s = settings or get_settings()
    if not (s.supabase_url and s.supabase_publishable_key):
        raise SupabaseNotConfigured("SUPABASE_URL / SUPABASE_PUBLISHABLE_KEY missing")
    client = create_client(s.supabase_url, s.supabase_publishable_key, options=_options())
    client.postgrest.auth(jwt)
    return client


def service_client(settings: Settings | None = None) -> Client:
    s = settings or get_settings()
    if not (s.supabase_url and s.supabase_secret_key):
        raise SupabaseNotConfigured("SUPABASE_URL / SUPABASE_SECRET_KEY missing")
    return create_client(s.supabase_url, s.supabase_secret_key, options=_options())
