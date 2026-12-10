"""Supabase JWT verification (docs/api-design.md, "Authentication").

Every endpoint except /health depends on `current_user`. The token must:
- be signed by the project's asymmetric key, published at
  <SUPABASE_URL>/auth/v1/.well-known/jwks.json (ES256 for this project; only asymmetric
  algorithms are accepted, so a token signed with a shared secret or `alg: none` is rejected)
- have iss = <SUPABASE_URL>/auth/v1, aud = "authenticated", a `sub`, and not be expired
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_settings
from app.errors import ApiError

ALLOWED_ALGORITHMS = ["ES256", "RS256"]
AUDIENCE = "authenticated"
# Allowed clock difference with Supabase. Its clock ran ~1 s ahead of this machine, so a
# brand-new token's `iat` looked like the future and was rejected without this.
CLOCK_SKEW_SECONDS = 30


@dataclass(frozen=True)
class CurrentUser:
    id: str
    email: str | None
    # The raw token, forwarded to Supabase so RLS applies (app/supabase_client.user_client).
    jwt: str


class TokenVerifier:
    def __init__(self, issuer: str, key_resolver: Callable[[str], Any]) -> None:
        self.issuer = issuer
        self._key_resolver = key_resolver

    def verify(self, token: str) -> CurrentUser:
        try:
            key = self._key_resolver(token)
        except jwt.PyJWKClientConnectionError as exc:
            raise ApiError(
                503, "AUTH_UNAVAILABLE", "Can't reach the login service, try again shortly."
            ) from exc
        except jwt.PyJWTError as exc:  # unknown kid, malformed header, ...
            raise _invalid() from exc

        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=ALLOWED_ALGORITHMS,
                audience=AUDIENCE,
                issuer=self.issuer,
                leeway=CLOCK_SKEW_SECONDS,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise ApiError(401, "AUTH_EXPIRED", "Your session has expired.") from exc
        except jwt.PyJWTError as exc:
            raise _invalid() from exc

        return CurrentUser(id=claims["sub"], email=claims.get("email"), jwt=token)


def _invalid() -> ApiError:
    return ApiError(401, "AUTH_INVALID", "Invalid access token.")


@lru_cache
def get_token_verifier() -> TokenVerifier:
    settings = get_settings()
    if not settings.supabase_url:
        raise ApiError(503, "AUTH_UNAVAILABLE", "Login is not configured on the server.")
    base = settings.supabase_url.rstrip("/")
    # Caches the key set for 5 minutes; an unknown kid (key rotation) triggers a refetch.
    jwks = jwt.PyJWKClient(f"{base}/auth/v1/.well-known/jwks.json", cache_keys=True, timeout=10)
    return TokenVerifier(
        issuer=f"{base}/auth/v1",
        key_resolver=lambda token: jwks.get_signing_key_from_jwt(token).key,
    )


_bearer = HTTPBearer(auto_error=False)


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
) -> CurrentUser:
    # HTTPBearer gives None for a missing header or a scheme other than "Bearer".
    if credentials is None or not credentials.credentials:
        raise ApiError(401, "AUTH_MISSING", "Log in to continue.")
    return verifier.verify(credentials.credentials)


CurrentUserDep = Annotated[CurrentUser, Depends(current_user)]
