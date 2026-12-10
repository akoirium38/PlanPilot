"""GET /api/v1/me with real Supabase logins and the real JWKS."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from scripts.seed_data import LEADER_EMAIL, MEMBER_EMAIL, OUTSIDER_EMAIL, PROJECT_NAME
from tests.integration.test_rls import _login

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def api():
    return TestClient(create_app())


def _token(email: str) -> str:
    return _login(email).auth.get_session().access_token


def _me(api, email: str):
    return api.get("/api/v1/me", headers={"Authorization": f"Bearer {_token(email)}"})


def test_leader_sees_profile_and_project_role(api):
    response = _me(api, LEADER_EMAIL)

    assert response.status_code == 200
    body = response.json()
    assert body["email"] == LEADER_EMAIL
    assert body["display_name"] == "Lan"
    demo = [p for p in body["projects"] if p["name"] == PROJECT_NAME]
    assert demo and demo[0]["my_role"] == "leader" and demo[0]["plan_status"] == "ready"


def test_member_role_is_member(api):
    projects = _me(api, MEMBER_EMAIL).json()["projects"]

    assert [p["my_role"] for p in projects if p["name"] == PROJECT_NAME] == ["member"]


def test_outsider_has_no_projects(api):
    response = _me(api, OUTSIDER_EMAIL)

    assert response.status_code == 200
    assert response.json()["projects"] == []


def test_tampered_token_is_rejected(api):
    header, payload, signature = _token(MEMBER_EMAIL).split(".")
    flipped = ("A" if signature[0] != "A" else "B") + signature[1:]

    response = api.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {header}.{payload}.{flipped}"}
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_INVALID"
