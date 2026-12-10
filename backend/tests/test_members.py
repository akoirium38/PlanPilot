"""PUT /projects/{id}/members/{member_id}/role (3.9 / workflow 2.9), fake Supabase."""

import uuid

import pytest
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError

from app.api.v1 import members as members_module
from app.auth import CurrentUser, current_user
from tests.fakes import FakeDb

PROJECT = str(uuid.uuid4())
MEMBER = str(uuid.uuid4())

MINH = {
    "id": MEMBER,
    "display_name": "Minh",
    "email": "minh@x.com",
    "role": "co_lead",
    "team_role": "FE",
    "skills": ["React"],
    "user_id": "user-minh",
}


@pytest.fixture
def db():
    return FakeDb(
        {
            "rpc:set_member_role": {"member_id": MEMBER, "role": "co_lead", "changed": True},
            "project_members": MINH,
        }
    )


@pytest.fixture
def client(app, db, monkeypatch):
    app.dependency_overrides[current_user] = lambda: CurrentUser("user-lan", "lan@x.com", "jwt")
    monkeypatch.setattr(members_module, "user_client", lambda jwt: db)
    return TestClient(app, raise_server_exceptions=False)


def _set_role(client, role="co_lead", member=MEMBER):
    return client.put(f"/api/v1/projects/{PROJECT}/members/{member}/role", json={"role": role})


def test_promote_to_co_lead(client, db):
    response = _set_role(client)

    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "co_lead" and body["changed"] is True and body["joined"] is True
    assert db.calls("rpc:set_member_role")[0].payload == {
        "p_project_id": PROJECT,
        "p_member_id": MEMBER,
        "p_role": "co_lead",
    }


def test_same_role_again_is_not_an_error(client, db):
    # 2.9 E5: no change, show the current role
    db.routes["rpc:set_member_role"] = {"member_id": MEMBER, "role": "co_lead", "changed": False}

    response = _set_role(client)

    assert response.status_code == 200
    assert response.json()["changed"] is False


def test_demote_to_member(client, db):
    db.routes["project_members"] = {**MINH, "role": "member"}

    response = _set_role(client, "member")

    assert response.json()["role"] == "member"
    assert db.calls("rpc:set_member_role")[0].payload["p_role"] == "member"


@pytest.mark.parametrize("role", ["leader", "owner", "", None])
def test_only_member_or_co_lead_can_be_set(client, db, role):
    response = _set_role(client, role)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "role"
    assert db.calls("rpc:set_member_role") == []


def test_bad_member_id_is_422(client, db):
    assert _set_role(client, member="not-a-uuid").status_code == 422


@pytest.mark.parametrize(
    ("db_code", "status"),
    [
        ("NOT_A_PROJECT_MEMBER", 403),
        ("LEADER_ONLY", 403),  # E1: co-lead or member tries
        ("MEMBER_NOT_FOUND", 404),  # E2
        ("LEADER_ROLE_LOCKED", 409),  # E3
        ("MEMBER_NOT_JOINED", 409),  # E4
    ],
)
def test_workflow_errors(client, db, db_code, status):
    db.routes["rpc:set_member_role"] = APIError(
        {"code": "P0001", "message": db_code, "details": None}
    )

    response = _set_role(client)

    assert response.status_code == status
    assert response.json()["error"]["code"] == db_code


def test_requires_login(app):
    response = TestClient(app).put(
        f"/api/v1/projects/{PROJECT}/members/{MEMBER}/role", json={"role": "co_lead"}
    )

    assert response.status_code == 401
