"""POST /projects/{id}/plan/generate (3.4 / workflow 2.4) with fakes for Supabase and Gemini."""

import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from postgrest.exceptions import APIError

from app.ai.gemini import AiUnavailable
from app.api.v1 import plans as plans_module
from app.api.v1.plans import get_plan_model
from app.auth import CurrentUser, current_user
from tests.fakes import FakeDb
from tests.test_plan_generation import FakeModel

PROJECT = str(uuid.uuid4())
TODAY = date.today()
STARTED = {
    "started_at": "2026-12-10T10:00:00.123456+00:00",
    "previous_status": "none",
    "name": "Student portal",
    "description": "Course sign-up",
    "goals": None,
    "deadline": (TODAY + timedelta(days=40)).isoformat(),
}
MEMBERS = [
    {
        "id": "mem-lan",
        "display_name": "Lan",
        "team_role": "PM",
        "skills": [],
        "user_id": "user-1",
        "role": "leader",
    },
    {
        "id": "mem-binh",
        "display_name": "Binh",
        "team_role": "BE",
        "skills": ["SQL"],
        "user_id": None,
        "role": "member",
    },
]


def d(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def _plan(assignee="m1") -> dict:
    task = {
        "title": "Design schema",
        "description": "",
        "assignee": assignee,
        "start_date": d(1),
        "end_date": d(3),
        "estimate_hours": 4,
    }
    milestone = {
        "title": "M1",
        "description": "",
        "start_date": d(0),
        "end_date": d(5),
        "tasks": [task],
    }
    return {"milestones": [milestone]}


def db_error(message: str, details: str | None = None) -> APIError:
    return APIError({"code": "P0001", "message": message, "details": details})


@pytest.fixture
def db():
    return FakeDb(
        {
            "rpc:start_plan_generation": STARTED,
            "rpc:save_generated_plan": {"milestones": 1, "tasks": 1},
            "rpc:cancel_plan_generation": True,
            "project_members": MEMBERS,
            "projects": [{"plan_status": "ready"}],
            "milestones": [
                {
                    "id": "ms-1",
                    "title": "M1",
                    "description": None,
                    "start_date": d(0),
                    "end_date": d(5),
                    "position": 1,
                }
            ],
            "tasks": [
                {
                    "id": "t-1",
                    "milestone_id": "ms-1",
                    "assignee_member_id": "mem-binh",
                    "title": "Design schema",
                    "description": None,
                    "start_date": d(1),
                    "end_date": d(3),
                    "estimate_hours": "4.0",
                    "status": "todo",
                    "completed_at": None,
                    "position": 1,
                    "updated_at": "2026-12-10T10:01:00+00:00",
                },
                {
                    "id": "t-2",
                    "milestone_id": "ms-1",
                    "assignee_member_id": "mem-lan",
                    "title": "Review",
                    "description": None,
                    "start_date": d(1),
                    "end_date": d(3),
                    "estimate_hours": None,
                    "status": "done",
                    "completed_at": "2026-12-10T10:02:00+00:00",
                    "position": 2,
                    "updated_at": "2026-12-10T10:02:00+00:00",
                },
            ],
        }
    )


@pytest.fixture
def notes():
    return FakeDb({"chat_messages": [{}]})


@pytest.fixture
def model():
    return FakeModel(_plan())


@pytest.fixture
def client(app, db, notes, model, monkeypatch):
    app.dependency_overrides[current_user] = lambda: CurrentUser("user-1", "lan@x.com", "jwt")
    app.dependency_overrides[get_plan_model] = lambda: model
    monkeypatch.setattr(plans_module, "user_client", lambda jwt: db)
    monkeypatch.setattr(plans_module, "service_client", lambda: notes)
    return TestClient(app, raise_server_exceptions=False)


def _generate(client, replace=False):
    return client.post(
        f"/api/v1/projects/{PROJECT}/plan/generate", json={"replace_existing": replace}
    )


def _error(response) -> dict:
    return response.json()["error"]


def test_generate_saves_and_returns_the_plan(client, db, notes, model):
    response = _generate(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["plan_status"] == "ready"
    assert body["progress"] == {"done": 1, "total": 2}
    task = body["milestones"][0]["tasks"][0]
    assert task["assignee"] == {"member_id": "mem-binh", "display_name": "Binh"}
    assert task["estimate_hours"] == 4.0
    assert task["is_mine"] is False and task["can_tick"] is True  # editor
    assert body["milestones"][0]["tasks"][1]["is_mine"] is True
    assert [p["display_name"] for p in body["member_progress"]] == ["Binh", "Lan"]

    assert db.calls("rpc:start_plan_generation")[0].payload == {
        "p_project_id": PROJECT,
        "p_replace": False,
    }
    save = db.calls("rpc:save_generated_plan")[0].payload
    assert save["p_started_at"] == STARTED["started_at"]
    # Team keys are sorted by name: m1 = Binh
    assert save["p_milestones"][0]["tasks"][0]["assignee_member_id"] == "mem-binh"
    assert db.calls("rpc:cancel_plan_generation") == []

    note = notes.calls("chat_messages")[0]
    assert note.operation == "insert"
    assert note.payload["role"] == "system" and "1 milestones, 1 tasks" in note.payload["content"]
    # The prompt has the project, not member ids
    prompt = model.calls[0]["contents"][0].parts[0].text
    assert "Student portal" in prompt and "mem-binh" not in prompt


def test_replace_is_passed_on(client, db):
    _generate(client, replace=True)

    assert db.calls("rpc:start_plan_generation")[0].payload["p_replace"] is True


@pytest.mark.parametrize(
    ("db_code", "status"),
    [
        ("NOT_A_PROJECT_MEMBER", 403),
        ("EDITOR_ONLY", 403),  # B
        ("GENERATION_IN_PROGRESS", 409),  # D
        ("PLAN_EXISTS", 409),  # F
    ],
)
def test_start_refused(client, db, model, db_code, status):
    db.routes["rpc:start_plan_generation"] = db_error(db_code)

    response = _generate(client)

    assert response.status_code == status
    assert _error(response)["code"] == db_code
    assert model.calls == []  # Gemini is never called
    assert db.calls("rpc:cancel_plan_generation") == []  # nothing to undo


def test_incomplete_project_lists_what_is_missing(client, db):
    db.routes["rpc:start_plan_generation"] = db_error("PROJECT_INCOMPLETE", "description,deadline")

    response = _generate(client)

    assert response.status_code == 422
    error = _error(response)
    assert error["code"] == "PROJECT_INCOMPLETE"
    assert [d["field"] for d in error["details"]] == ["description", "deadline"]


def _assert_cancelled(db):
    cancel = db.calls("rpc:cancel_plan_generation")
    assert len(cancel) == 1
    assert cancel[0].payload == {
        "p_project_id": PROJECT,
        "p_started_at": STARTED["started_at"],
        "p_previous_status": "none",
    }
    assert db.calls("rpc:save_generated_plan") == []


def test_ai_unavailable_puts_status_back(client, db, model):  # E4
    model.answers = [AiUnavailable("503 high demand")]

    response = _generate(client)

    assert response.status_code == 503
    assert _error(response)["code"] == "AI_UNAVAILABLE"
    _assert_cancelled(db)


def test_invalid_output_after_retries_puts_status_back(client, db, model):  # E5
    model.answers = [_plan(assignee="m7")] * 3

    response = _generate(client)

    assert response.status_code == 502
    assert _error(response)["code"] == "AI_INVALID_OUTPUT"
    assert len(model.calls) == 3
    _assert_cancelled(db)


def test_db_error_on_save_puts_status_back(client, db):  # E6
    db.routes["rpc:save_generated_plan"] = APIError({"code": "XX000", "message": "boom"})

    response = _generate(client)

    assert response.status_code == 500
    assert _error(response)["code"] == "INTERNAL_ERROR"
    assert "boom" not in response.text
    assert len(db.calls("rpc:cancel_plan_generation")) == 1


def test_taken_over_generation_is_409(client, db):
    db.routes["rpc:save_generated_plan"] = db_error("GENERATION_SUPERSEDED")

    response = _generate(client)

    assert response.status_code == 409
    assert _error(response)["code"] == "GENERATION_SUPERSEDED"


def test_failed_note_does_not_fail_the_request(client, notes):
    notes.routes["chat_messages"] = RuntimeError("network down")

    assert _generate(client).status_code == 200


def test_requires_login(app):
    response = TestClient(app).post(f"/api/v1/projects/{PROJECT}/plan/generate", json={})

    assert response.status_code == 401


def test_gemini_not_configured_is_503(app, monkeypatch):
    def not_configured():
        from app.ai.gemini import AiNotConfigured

        raise AiNotConfigured("missing")

    plans_module._gemini.cache_clear()
    monkeypatch.setattr(plans_module, "_gemini", not_configured)
    app.dependency_overrides[current_user] = lambda: CurrentUser("user-1", "lan@x.com", "jwt")

    response = TestClient(app).post(f"/api/v1/projects/{PROJECT}/plan/generate", json={})

    assert response.status_code == 503
    assert _error(response)["code"] == "AI_UNAVAILABLE"
