"""POST /api/v1/projects against hosted Supabase (needs migration 20261210120000)."""

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError

from app.main import create_app
from scripts.seed_data import MEMBER_EMAIL, OUTSIDER_EMAIL
from tests.integration.test_rls import _login

pytestmark = pytest.mark.integration

NEXT_MONTH = (date.today() + timedelta(days=30)).isoformat()


@pytest.fixture(scope="module")
def api():
    return TestClient(create_app())


@pytest.fixture(scope="module")
def outsider():
    return _login(OUTSIDER_EMAIL)


def _headers(client) -> dict:
    return {"Authorization": f"Bearer {client.auth.get_session().access_token}"}


def _body(**overrides) -> dict:
    data = {
        "name": "API test: create project",
        "description": "Created by test_projects_api.py, deleted afterwards.",
        "deadline": NEXT_MONTH,
        "leader_team_role": "PM",
        "members": [
            {"display_name": "Test Minh", "team_role": "FE", "skills": ["React"]},
            {"display_name": "Test Cuong", "team_role": "BE", "skills": ["Python", "SQL"]},
        ],
    }
    data.update(overrides)
    return data


def test_create_project_with_team_then_it_is_visible_and_deletable(api, outsider):
    response = api.post("/api/v1/projects", json=_body(), headers=_headers(outsider))
    assert response.status_code == 201, response.text
    project = response.json()
    try:
        assert project["my_role"] == "leader"
        assert project["plan_status"] == "none"
        members = {m["display_name"]: m for m in project["members"]}
        assert members["Olivia"]["role"] == "leader"
        assert members["Olivia"]["team_role"] == "PM"
        assert members["Olivia"]["joined"] is True
        assert members["Test Cuong"]["skills"] == ["Python", "SQL"]
        assert members["Test Cuong"]["joined"] is False

        # The new project shows up in GET /me with the leader role
        me = api.get("/api/v1/me", headers=_headers(outsider)).json()
        assert {"id": project["id"], "my_role": "leader"}.items() <= {
            **next(p for p in me["projects"] if p["id"] == project["id"])
        }.items()

        # Another user can't see it (RLS)
        member = _login(MEMBER_EMAIL)
        assert member.table("projects").select("id").eq("id", project["id"]).execute().data == []
    finally:
        outsider.table("projects").delete().eq("id", project["id"]).execute()


def test_member_with_the_leaders_profile_name_is_rejected_by_the_database(api, outsider):
    # The API can't know the profile name ("Olivia") when leader_display_name is left out;
    # create_project() catches it and nothing is saved.
    response = api.post(
        "/api/v1/projects",
        json=_body(members=[{"display_name": "olivia", "team_role": "QA"}]),
        headers=_headers(outsider),
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DUPLICATE_MEMBER"
    names = outsider.table("projects").select("name").execute().data
    assert "API test: create project" not in [p["name"] for p in names]


@pytest.mark.parametrize(
    ("params", "code"),
    [
        ({"p_members": []}, "MEMBERS_REQUIRED"),
        ({"p_members": None}, "MEMBERS_REQUIRED"),
        ({"p_deadline": date.today().isoformat()}, "DEADLINE_NOT_IN_FUTURE"),
        (
            {"p_members": [{"display_name": "A", "team_role": "x"}] * 2},
            "DUPLICATE_MEMBER",
        ),
    ],
)
def test_database_checks_even_without_the_api(outsider, params, code):
    # Someone calling Supabase directly still can't create a project without a team.
    base = {
        "p_name": "RPC test",
        "p_description": "should not be saved",
        "p_deadline": NEXT_MONTH,
        "p_members": [{"display_name": "A", "team_role": "x"}],
    }
    with pytest.raises(APIError) as error:
        outsider.rpc("create_project", {**base, **params}).execute()

    assert error.value.message == code


def test_old_create_project_signature_is_gone(outsider):
    with pytest.raises(APIError):
        outsider.rpc(
            "create_project",
            {"p_name": "x", "p_description": "y", "p_deadline": NEXT_MONTH},
        ).execute()


def test_requires_login(api):
    response = api.post("/api/v1/projects", json=_body())

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "AUTH_MISSING"
