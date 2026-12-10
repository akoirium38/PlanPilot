"""Promote / demote co-lead (2.9) against hosted Supabase.

Own temporary project led by Olivia (outsider@). Minh (member@) joins through the
real invite flow, then is promoted and demoted.
"""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.supabase_client import service_client
from scripts.seed_data import LEADER_EMAIL, MEMBER_EMAIL, OUTSIDER_EMAIL
from tests.integration.test_rls import _login

pytestmark = pytest.mark.integration


def _headers(email: str) -> dict:
    return {"Authorization": f"Bearer {_login(email).auth.get_session().access_token}"}


@pytest.fixture(scope="module")
def api():
    return TestClient(create_app())


@pytest.fixture(scope="module")
def olivia():
    return _headers(OUTSIDER_EMAIL)


@pytest.fixture(scope="module")
def minh():
    return _headers(MEMBER_EMAIL)


@pytest.fixture(scope="module")
def project(api, olivia, minh):
    created = api.post(
        "/api/v1/projects",
        headers=olivia,
        json={
            "name": "API test: roles",
            "description": "Created by test_members_api.py, deleted afterwards.",
            "deadline": (date.today() + timedelta(days=30)).isoformat(),
            "members": [
                {"display_name": "Role Minh", "team_role": "FE"},
                {"display_name": "Role Unjoined", "team_role": "BE"},
            ],
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    ids = {m["display_name"]: m["id"] for m in body["members"]}
    leader_id = next(m["id"] for m in body["members"] if m["role"] == "leader")

    invite = api.post(
        f"/api/v1/projects/{body['id']}/members/{ids['Role Minh']}/invite",
        headers=olivia,
        json={"email": MEMBER_EMAIL},
    )
    token = invite.json()["invite_url"].rsplit("/", 1)[1]
    assert (
        api.post("/api/v1/invites/accept", headers=minh, json={"token": token}).status_code == 200
    )

    yield {
        "id": body["id"],
        "minh": ids["Role Minh"],
        "unjoined": ids["Role Unjoined"],
        "leader": leader_id,
    }
    service_client().table("projects").delete().eq("id", body["id"]).execute()


def _set_role(api, headers, project, member_key, role):
    return api.put(
        f"/api/v1/projects/{project['id']}/members/{project[member_key]}/role",
        headers=headers,
        json={"role": role},
    )


def test_promote_then_demote(api, olivia, minh, project):
    invites_url = f"/api/v1/projects/{project['id']}/invites"
    # As a member, Minh can't list invites
    assert api.get(invites_url, headers=minh).json()["error"]["code"] == "EDITOR_ONLY"

    promoted = _set_role(api, olivia, project, "minh", "co_lead")
    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["role"] == "co_lead" and promoted.json()["changed"] is True

    # 2.9 J: Minh's next request has co-lead rights
    assert api.get(invites_url, headers=minh).status_code == 200

    # E5: same role again
    again = _set_role(api, olivia, project, "minh", "co_lead")
    assert again.status_code == 200 and again.json()["changed"] is False

    # E1: a co-lead can't change roles
    by_co_lead = _set_role(api, minh, project, "minh", "member")
    assert by_co_lead.status_code == 403
    assert by_co_lead.json()["error"]["code"] == "LEADER_ONLY"

    demoted = _set_role(api, olivia, project, "minh", "member")
    assert demoted.json()["role"] == "member" and demoted.json()["changed"] is True
    assert api.get(invites_url, headers=minh).json()["error"]["code"] == "EDITOR_ONLY"


def test_unjoined_member_cannot_become_co_lead(api, olivia, project):
    response = _set_role(api, olivia, project, "unjoined", "co_lead")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "MEMBER_NOT_JOINED"


def test_leader_role_is_locked(api, olivia, project):
    response = _set_role(api, olivia, project, "leader", "member")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "LEADER_ROLE_LOCKED"


def test_member_of_another_project_is_not_found(api, olivia, project):
    # A real member id, but from the seeded demo project
    demo_member = (
        service_client()
        .table("project_members")
        .select("id")
        .eq("email", "huy@planpilot.test")
        .execute()
        .data[0]["id"]
    )
    response = api.put(
        f"/api/v1/projects/{project['id']}/members/{demo_member}/role",
        headers=olivia,
        json={"role": "co_lead"},
    )

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "MEMBER_NOT_FOUND"


def test_outsider_cannot_change_roles(api, project):
    # Lan leads the demo project but isn't in this one
    response = _set_role(api, _headers(LEADER_EMAIL), project, "minh", "co_lead")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "NOT_A_PROJECT_MEMBER"
