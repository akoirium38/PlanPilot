"""Invite flow (2.3) against hosted Supabase (needs migration 20261210130000).

Uses its own temporary project led by Olivia (outsider@), so the seeded demo
invite used by test_rls.py is left alone. Minh (member@) is invited and joins.
"""

from datetime import UTC, date, datetime, timedelta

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
def leader_headers():
    return _headers(OUTSIDER_EMAIL)


@pytest.fixture(scope="module")
def project(api, leader_headers):
    response = api.post(
        "/api/v1/projects",
        headers=leader_headers,
        json={
            "name": "API test: invites",
            "description": "Created by test_invites_api.py, deleted afterwards.",
            "deadline": (date.today() + timedelta(days=30)).isoformat(),
            "members": [
                {"display_name": "Invitee Minh", "team_role": "FE"},
                {"display_name": "Invitee Two", "team_role": "BE"},
            ],
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    yield {
        "id": body["id"],
        "members": {m["display_name"]: m["id"] for m in body["members"]},
    }
    service_client().table("projects").delete().eq("id", body["id"]).execute()


def _invite(api, headers, project, name, email):
    return api.post(
        f"/api/v1/projects/{project['id']}/members/{project['members'][name]}/invite",
        headers=headers,
        json={"email": email},
    )


def _token(response) -> str:
    return response.json()["invite_url"].rsplit("/", 1)[1]


def _accept(api, email, token):
    return api.post("/api/v1/invites/accept", headers=_headers(email), json={"token": token})


def test_full_invite_flow(api, leader_headers, project):
    # A: invite Minh, then invite again -> the first link stops working
    first = _invite(api, leader_headers, project, "Invitee Minh", MEMBER_EMAIL)
    assert first.status_code == 201, first.text
    second = _invite(api, leader_headers, project, "Invitee Minh", MEMBER_EMAIL.upper())
    assert second.status_code == 201

    invites = api.get(f"/api/v1/projects/{project['id']}/invites", headers=leader_headers).json()
    assert sorted(i["state"] for i in invites) == ["pending", "revoked"]
    assert all(i["email"] == MEMBER_EMAIL for i in invites)

    assert _accept(api, MEMBER_EMAIL, _token(first)).json()["error"]["code"] == (
        "INVITE_NO_LONGER_VALID"
    )

    # B E4: someone else can't use Minh's link
    wrong = _accept(api, LEADER_EMAIL, _token(second))
    assert wrong.status_code == 403
    assert wrong.json()["error"]["details"][0]["invited_email"] == "m***@planpilot.test"

    # B: Minh accepts and is now a member
    accepted = _accept(api, MEMBER_EMAIL, _token(second))
    assert accepted.status_code == 200, accepted.text
    assert accepted.json() == {"project_id": project["id"], "already_member": False}
    me = api.get("/api/v1/me", headers=_headers(MEMBER_EMAIL)).json()
    assert {"id": project["id"], "my_role": "member"}.items() <= next(
        p for p in me["projects"] if p["id"] == project["id"]
    ).items()

    # The link can't be used twice
    again = _accept(api, MEMBER_EMAIL, _token(second))
    assert again.status_code == 410
    assert again.json()["error"]["code"] == "INVITE_NO_LONGER_VALID"

    # A E3: Minh has joined, so no new invite for that member
    joined = _invite(api, leader_headers, project, "Invitee Minh", MEMBER_EMAIL)
    assert joined.status_code == 409
    assert joined.json()["error"]["code"] == "MEMBER_ALREADY_JOINED"

    # Minh is a member, not an editor: can't invite or list invites
    minh = _headers(MEMBER_EMAIL)
    assert _invite(api, minh, project, "Invitee Two", "two@planpilot.test").status_code == 403
    listed = api.get(f"/api/v1/projects/{project['id']}/invites", headers=minh)
    assert listed.json()["error"]["code"] == "EDITOR_ONLY"


def test_email_already_used_in_the_project(api, leader_headers, project):
    # Olivia (the leader) already has this email in the project
    response = _invite(api, leader_headers, project, "Invitee Two", OUTSIDER_EMAIL)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "EMAIL_IN_PROJECT"


def test_revoke_then_accept_fails(api, leader_headers, project):
    created = _invite(api, leader_headers, project, "Invitee Two", "two@planpilot.test")
    invite_id = created.json()["invite_id"]

    revoke = api.delete(
        f"/api/v1/projects/{project['id']}/invites/{invite_id}", headers=leader_headers
    )
    assert revoke.status_code == 204
    again = api.delete(
        f"/api/v1/projects/{project['id']}/invites/{invite_id}", headers=leader_headers
    )
    assert again.json()["error"]["code"] == "INVITE_NOT_PENDING"

    # accept_invite() checks the status before the email (2.3 B order: E2 before E4)
    response = _accept(api, MEMBER_EMAIL, _token(created))
    assert response.json()["error"]["code"] == "INVITE_NO_LONGER_VALID"


def test_expired_invite(api, leader_headers, project):
    created = _invite(api, leader_headers, project, "Invitee Two", "two@planpilot.test")
    # Move the expiry into the past (test only, with the secret key)
    service_client().table("invites").update(
        {"expires_at": (datetime.now(UTC) - timedelta(minutes=1)).isoformat()}
    ).eq("id", created.json()["invite_id"]).execute()

    listed = api.get(f"/api/v1/projects/{project['id']}/invites", headers=leader_headers).json()
    assert {"id": created.json()["invite_id"], "state": "expired"}.items() <= next(
        i for i in listed if i["id"] == created.json()["invite_id"]
    ).items()

    response = _accept(api, MEMBER_EMAIL, _token(created))
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "INVITE_EXPIRED"


def test_unknown_token(api):
    response = _accept(api, MEMBER_EMAIL, "no-such-token")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "INVITE_NOT_FOUND"


def test_member_of_another_project_cannot_invite(api, project):
    # Lan leads the demo project but isn't in this one
    response = _invite(api, _headers(LEADER_EMAIL), project, "Invitee Two", "x@planpilot.test")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "NOT_A_PROJECT_MEMBER"
