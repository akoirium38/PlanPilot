"""current_user with locally made keys (no network)."""

import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app.auth import CurrentUserDep, TokenVerifier, get_token_verifier

ISSUER = "https://example.supabase.co/auth/v1"
USER_ID = str(uuid.uuid4())

PRIVATE_KEY = ec.generate_private_key(ec.SECP256R1())
OTHER_KEY = ec.generate_private_key(ec.SECP256R1())


def make_token(key=PRIVATE_KEY, algorithm="ES256", **overrides) -> str:
    now = int(time.time())
    claims = {
        "sub": USER_ID,
        "email": "minh@planpilot.test",
        "aud": "authenticated",
        "iss": ISSUER,
        "iat": now,
        "exp": now + 3600,
        "role": "authenticated",
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=algorithm)


@pytest.fixture
def client(app):
    @app.get("/test/whoami")
    def whoami(user: CurrentUserDep):
        return {"id": user.id, "email": user.email, "has_jwt": bool(user.jwt)}

    app.dependency_overrides[get_token_verifier] = lambda: TokenVerifier(
        issuer=ISSUER, key_resolver=lambda token: PRIVATE_KEY.public_key()
    )
    return TestClient(app, raise_server_exceptions=False)


def _call(client, token: str | None = None, scheme: str = "Bearer"):
    headers = {"Authorization": f"{scheme} {token}"} if token is not None else {}
    return client.get("/test/whoami", headers=headers)


def test_valid_token_gives_the_user(client):
    response = _call(client, make_token())

    assert response.status_code == 200
    assert response.json() == {"id": USER_ID, "email": "minh@planpilot.test", "has_jwt": True}


@pytest.mark.parametrize(("token", "scheme"), [(None, "Bearer"), ("abc", "Basic"), ("", "Bearer")])
def test_missing_token(client, token, scheme):
    response = _call(client, token, scheme)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_MISSING"


def test_token_issued_a_little_in_the_future_is_accepted(client):
    # Supabase's clock can run ahead of ours (seen: ~1 s).
    now = int(time.time())
    response = _call(client, make_token(iat=now + 5, nbf=now + 5))

    assert response.status_code == 200


def test_token_issued_far_in_the_future_is_rejected(client):
    now = int(time.time())
    response = _call(client, make_token(iat=now + 600, nbf=now + 600))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_INVALID"


def test_expired_token(client):
    response = _call(client, make_token(exp=int(time.time()) - 60, iat=int(time.time()) - 3600))

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_EXPIRED"


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jwt",
        make_token(key=OTHER_KEY),  # signed by someone else
        make_token(iss="https://other.supabase.co/auth/v1"),
        make_token(aud="anon"),
        make_token(sub=None),  # no user id
        make_token(exp=None),  # never expires
        # Algorithm confusion: an HS256 token "signed" with a guessable secret
        jwt.encode({"sub": USER_ID, "aud": "authenticated", "iss": ISSUER}, "x" * 32, "HS256"),
    ],
    ids=["garbage", "wrong-key", "wrong-issuer", "wrong-audience", "no-sub", "no-exp", "hs256"],
)
def test_invalid_tokens(client, token):
    response = _call(client, token)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_INVALID"


def test_unsigned_token_is_rejected(client):
    header = jwt.utils.base64url_encode(b'{"alg":"none","typ":"JWT"}').decode()
    body = jwt.utils.base64url_encode(
        f'{{"sub":"{USER_ID}","aud":"authenticated","iss":"{ISSUER}"}}'.encode()
    ).decode()

    response = _call(client, f"{header}.{body}.")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_INVALID"


def test_login_service_unreachable_is_503(app):
    def unreachable(token):
        raise jwt.PyJWKClientConnectionError("down")

    @app.get("/test/whoami")
    def whoami(user: CurrentUserDep):
        return {}

    app.dependency_overrides[get_token_verifier] = lambda: TokenVerifier(ISSUER, unreachable)
    response = TestClient(app).get(
        "/test/whoami", headers={"Authorization": f"Bearer {make_token()}"}
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "AUTH_UNAVAILABLE"


def test_me_requires_login(client):
    response = client.get("/api/v1/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_MISSING"
