"""POST /api/v1/projects with a fake user and a fake Supabase client (no network)."""

from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError

from app.api.v1 import projects as projects_module
from app.auth import CurrentUser, current_user

PROJECT_ID = "11111111-1111-1111-1111-111111111111"
TOMORROW = (date.today() + timedelta(days=1)).isoformat()


class _Query:
    """Chainable stand-in for the supabase-py query builder."""

    def __init__(self, db: "FakeDb", target: str):
        self.db, self.target = db, target

    def __getattr__(self, name):  # select / eq / single / ...
        return lambda *args, **kwargs: self

    def execute(self):
        result = self.db.results[self.target]
        if isinstance(result, Exception):
            raise result
        return type("Response", (), {"data": result})()


class FakeDb:
    def __init__(self, **results: Any):
        self.results = {
            "rpc": PROJECT_ID,
            "projects": {
                "id": PROJECT_ID,
                "name": "Portal",
                "description": "Student portal",
                "goals": None,
                "deadline": TOMORROW,
                "plan_status": "none",
                "created_at": "2026-12-10T00:00:00+00:00",
                "updated_at": "2026-12-10T00:00:00+00:00",
            },
            "project_members": [
                _member("Minh", "member", None),
                _member("Lan", "leader", "u1"),
                _member("Cuong", "member", None),
            ],
        }
        self.results.update(results)
        self.rpc_calls: list[tuple[str, dict]] = []

    def rpc(self, name, params):
        self.rpc_calls.append((name, params))
        return _Query(self, "rpc")

    def table(self, name):
        return _Query(self, name)


def _member(name, role, user_id):
    return {
        "id": f"id-{name}",
        "display_name": name,
        "email": None,
        "role": role,
        "team_role": "BE",
        "skills": [],
        "user_id": user_id,
    }


@pytest.fixture
def db():
    return FakeDb()


@pytest.fixture
def client(app, db, monkeypatch):
    app.dependency_overrides[current_user] = lambda: CurrentUser(
        id="u1", email="lan@x.com", jwt="token"
    )
    monkeypatch.setattr(projects_module, "user_client", lambda jwt: db)
    return TestClient(app, raise_server_exceptions=False)


def body(**overrides) -> dict:
    data = {
        "name": "Portal",
        "description": "Student portal",
        "deadline": TOMORROW,
        "members": [
            {"display_name": "Minh", "team_role": "FE", "skills": ["React"]},
            {"display_name": "Cuong", "team_role": "BE"},
        ],
    }
    data.update(overrides)
    return data


def _error(response) -> dict:
    return response.json()["error"]


def test_creates_project_with_team(client, db):
    response = client.post("/api/v1/projects", json=body(goals="  Launch  "))

    assert response.status_code == 201
    project = response.json()
    assert project["id"] == PROJECT_ID and project["my_role"] == "leader"
    # Leader first, then members by name
    assert [m["display_name"] for m in project["members"]] == ["Lan", "Cuong", "Minh"]
    assert project["members"][0]["joined"] is True
    assert project["members"][1]["joined"] is False

    name, params = db.rpc_calls[0]
    assert name == "create_project"
    assert params["p_goals"] == "Launch"
    assert params["p_members"] == [
        {"display_name": "Minh", "team_role": "FE", "skills": ["React"]},
        {"display_name": "Cuong", "team_role": "BE", "skills": []},
    ]


def test_text_is_trimmed_and_skills_deduplicated(client, db):
    members = [
        {"display_name": "  Minh ", "team_role": " FE ", "skills": ["React", "react", " CSS "]}
    ]

    client.post("/api/v1/projects", json=body(name="  Portal  ", members=members))

    params = db.rpc_calls[0][1]
    assert params["p_name"] == "Portal"
    assert params["p_members"] == [
        {"display_name": "Minh", "team_role": "FE", "skills": ["React", "CSS"]}
    ]


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"name": "   "}, "name"),
        ({"description": ""}, "description"),
        ({"name": "x" * 121}, "name"),
        ({"deadline": date.today().isoformat()}, "deadline"),  # 2.2: after today
        ({"deadline": "2020-01-01"}, "deadline"),
        ({"deadline": "not-a-date"}, "deadline"),
        ({"members": []}, "members"),  # 2.2 L: at least one member
        ({"members": [{"display_name": "Minh"}]}, "members.0.team_role"),  # 2.2 H
        ({"members": [{"display_name": " ", "team_role": "FE"}]}, "members.0.display_name"),
        ({"members": [{"display_name": "M", "team_role": "FE"}] * 51}, "members"),
    ],
)
def test_invalid_input_is_422_with_the_field(client, db, overrides, field):
    response = client.post("/api/v1/projects", json=body(**overrides))

    assert response.status_code == 422
    error = _error(response)
    assert error["code"] == "INVALID_INPUT"
    assert field in [d["field"] for d in error["details"]]
    assert db.rpc_calls == []  # nothing reaches the database


@pytest.mark.parametrize(
    "members",
    [
        [{"display_name": "Minh", "team_role": "FE"}, {"display_name": "minh ", "team_role": "BE"}],
    ],
)
def test_duplicate_member_names_are_409(client, db, members):
    response = client.post("/api/v1/projects", json=body(members=members))

    assert response.status_code == 409
    assert _error(response)["code"] == "DUPLICATE_MEMBER"
    assert _error(response)["details"] == [
        {"field": "members.1.display_name", "issue": "duplicate"}
    ]
    assert db.rpc_calls == []


def test_member_with_the_leaders_name_is_409(client, db):
    response = client.post(
        "/api/v1/projects",
        json=body(leader_display_name="Lan", members=[{"display_name": "LAN", "team_role": "BE"}]),
    )

    assert response.status_code == 409
    assert _error(response)["details"][0]["field"] == "members.0.display_name"


@pytest.mark.parametrize(
    ("db_code", "status", "api_code"),
    [
        ("DUPLICATE_MEMBER", 409, "DUPLICATE_MEMBER"),  # clash with the profile name
        ("DEADLINE_NOT_IN_FUTURE", 422, "DEADLINE_NOT_IN_FUTURE"),
        ("MEMBERS_REQUIRED", 422, "MEMBERS_REQUIRED"),
    ],
)
def test_database_errors_are_mapped(app, monkeypatch, db_code, status, api_code):
    db = FakeDb(rpc=APIError({"code": "P0001", "message": db_code, "details": None}))
    app.dependency_overrides[current_user] = lambda: CurrentUser("u1", None, "token")
    monkeypatch.setattr(projects_module, "user_client", lambda jwt: db)

    response = TestClient(app).post("/api/v1/projects", json=body())

    assert response.status_code == status
    assert _error(response)["code"] == api_code


def test_rejected_token_is_401(app, monkeypatch):
    db = FakeDb(rpc=APIError({"code": "PGRST301", "message": "JWT expired"}))
    app.dependency_overrides[current_user] = lambda: CurrentUser("u1", None, "token")
    monkeypatch.setattr(projects_module, "user_client", lambda jwt: db)

    response = TestClient(app).post("/api/v1/projects", json=body())

    assert response.status_code == 401
    assert _error(response)["code"] == "AUTH_INVALID"


def test_unknown_database_error_is_500_without_details(app, monkeypatch):
    db = FakeDb(rpc=APIError({"code": "XX000", "message": "secret internal detail"}))
    app.dependency_overrides[current_user] = lambda: CurrentUser("u1", None, "token")
    monkeypatch.setattr(projects_module, "user_client", lambda jwt: db)

    response = TestClient(app, raise_server_exceptions=False).post("/api/v1/projects", json=body())

    assert response.status_code == 500
    assert "secret internal detail" not in response.text


def test_requires_login(app):
    response = TestClient(app).post("/api/v1/projects", json=body())

    assert response.status_code == 401
    assert _error(response)["code"] == "AUTH_MISSING"
