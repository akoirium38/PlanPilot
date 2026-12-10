"""Plan generation (2.4) against hosted Supabase (needs migration 20261210140000).

Gemini is replaced by a fake that answers instantly, so these tests check the
database side: locking, replacing, rolling back. One live Gemini test is opt-in
(LIVE_GEMINI=1). Uses a temporary project led by Olivia (outsider@).
"""

import os
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.ai.gemini import AiUnavailable
from app.api.v1.plans import get_plan_model
from app.main import create_app
from app.supabase_client import service_client
from scripts.seed_data import LEADER_EMAIL, MEMBER_EMAIL, OUTSIDER_EMAIL
from tests.integration.test_rls import _login
from tests.test_plan_generation import FakeModel

pytestmark = pytest.mark.integration
TODAY = date.today()


def d(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def _plan(title="Build it", tasks=2) -> dict:
    return {
        "milestones": [
            {
                "title": title,
                "description": "First part",
                "start_date": d(0),
                "end_date": d(10),
                "tasks": [
                    {
                        "title": f"Task {i}",
                        "description": "",
                        "assignee": f"m{i % 2 + 1}",
                        "start_date": d(1),
                        "end_date": d(5),
                        "estimate_hours": 3.5,
                    }
                    for i in range(tasks)
                ],
            }
        ]
    }


def _headers(email: str) -> dict:
    return {"Authorization": f"Bearer {_login(email).auth.get_session().access_token}"}


class Holder:
    model = None


@pytest.fixture(scope="module")
def api():
    app = create_app()
    app.dependency_overrides[get_plan_model] = lambda: Holder.model
    return TestClient(app)


@pytest.fixture(scope="module")
def olivia():
    return _headers(OUTSIDER_EMAIL)


@pytest.fixture(scope="module")
def project(api, olivia):
    response = api.post(
        "/api/v1/projects",
        headers=olivia,
        json={
            "name": "API test: plan generation",
            "description": "A small to-do app for a student team, with login and sharing.",
            "goals": "Working MVP",
            "deadline": d(30),
            "leader_team_role": "PM",
            "members": [{"display_name": "Gen Binh", "team_role": "BE", "skills": ["Python"]}],
        },
    )
    assert response.status_code == 201, response.text
    project_id = response.json()["id"]
    yield project_id
    service_client().table("projects").delete().eq("id", project_id).execute()


def _generate(api, headers, project_id, replace=False):
    return api.post(
        f"/api/v1/projects/{project_id}/plan/generate",
        headers=headers,
        json={"replace_existing": replace},
    )


def _status(project_id) -> tuple[str, str | None]:
    row = (
        service_client()
        .table("projects")
        .select("plan_status, generation_started_at")
        .eq("id", project_id)
        .execute()
        .data[0]
    )
    return row["plan_status"], row["generation_started_at"]


def _set_status(project_id, status, started_at=None):
    service_client().table("projects").update(
        {"plan_status": status, "generation_started_at": started_at}
    ).eq("id", project_id).execute()


def _milestone_titles(project_id) -> list[str]:
    rows = (
        (service_client().table("milestones").select("title").eq("project_id", project_id))
        .execute()
        .data
    )
    return [r["title"] for r in rows]


def test_generate_replace_and_roll_back(api, olivia, project):
    # A-R: first plan
    Holder.model = FakeModel(_plan("First plan"))
    first = _generate(api, olivia, project)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["plan_status"] == "ready"
    assert body["progress"] == {"done": 0, "total": 2}
    assert {t["assignee"]["display_name"] for t in body["milestones"][0]["tasks"]} == {
        "Gen Binh",
        "Olivia",
    }
    assert _status(project) == ("ready", None)

    # Q: system note in the chat history
    notes = (
        service_client()
        .table("chat_messages")
        .select("role, content")
        .eq("project_id", project)
        .execute()
        .data
    )
    assert notes == [
        {"role": "system", "content": "A new plan was generated: 1 milestones, 2 tasks."}
    ]

    # F: a plan exists, not confirmed
    exists = _generate(api, olivia, project)
    assert exists.status_code == 409
    assert exists.json()["error"]["code"] == "PLAN_EXISTS"

    # E4 while replacing: the old plan stays and the status goes back to ready
    Holder.model = FakeModel(AiUnavailable("503"))
    failed = _generate(api, olivia, project, replace=True)
    assert failed.json()["error"]["code"] == "AI_UNAVAILABLE"
    assert _milestone_titles(project) == ["First plan"]
    assert _status(project) == ("ready", None)

    # G: confirmed replace
    Holder.model = FakeModel(_plan("Second plan", tasks=3))
    replaced = _generate(api, olivia, project, replace=True)
    assert replaced.status_code == 200
    assert _milestone_titles(project) == ["Second plan"]
    assert replaced.json()["progress"]["total"] == 3


def test_generation_in_progress_and_stale(api, olivia, project):
    # D: someone else's generation started just now
    _set_status(project, "generating", datetime.now(UTC).isoformat())
    busy = _generate(api, olivia, project, replace=True)
    assert busy.status_code == 409
    assert busy.json()["error"]["code"] == "GENERATION_IN_PROGRESS"

    # Stuck for 6 minutes (backend crashed): a new generation may start
    _set_status(project, "generating", (datetime.now(UTC) - timedelta(minutes=6)).isoformat())
    Holder.model = FakeModel(_plan("After stale"))
    response = _generate(api, olivia, project, replace=True)
    assert response.status_code == 200, response.text
    assert _status(project) == ("ready", None)


def test_superseded_generation_cannot_save(project):
    db = _login(OUTSIDER_EMAIL)
    first = db.rpc("start_plan_generation", {"p_project_id": project, "p_replace": True}).execute()
    # Taken over: pretend it went stale and a second run started
    _set_status(project, "generating", (datetime.now(UTC) - timedelta(minutes=6)).isoformat())
    second = db.rpc("start_plan_generation", {"p_project_id": project, "p_replace": True}).execute()

    with pytest.raises(Exception, match="GENERATION_SUPERSEDED"):
        db.rpc(
            "save_generated_plan",
            {"p_project_id": project, "p_started_at": first.data["started_at"], "p_milestones": []},
        ).execute()
    # Cancelling the old run does nothing; cancelling the current one works
    old = db.rpc(
        "cancel_plan_generation",
        {
            "p_project_id": project,
            "p_started_at": first.data["started_at"],
            "p_previous_status": "ready",
        },
    ).execute()
    assert old.data is False
    current = db.rpc(
        "cancel_plan_generation",
        {
            "p_project_id": project,
            "p_started_at": second.data["started_at"],
            "p_previous_status": "ready",
        },
    ).execute()
    assert current.data is True
    assert _status(project) == ("ready", None)


def test_incomplete_project(api, olivia, project):
    service_client().table("projects").update({"description": "  ", "deadline": d(-1)}).eq(
        "id", project
    ).execute()
    try:
        response = _generate(api, olivia, project, replace=True)
    finally:
        service_client().table("projects").update(
            {"description": "A small to-do app.", "deadline": d(30)}
        ).eq("id", project).execute()

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "PROJECT_INCOMPLETE"
    assert [x["field"] for x in error["details"]] == ["description", "deadline"]


def test_only_editors_can_generate(api, project):
    Holder.model = FakeModel(_plan())
    # Lan isn't in this project
    outsider = _generate(api, _headers(LEADER_EMAIL), project)
    assert outsider.json()["error"]["code"] == "NOT_A_PROJECT_MEMBER"

    # Minh is a plain member of the demo project
    demo = service_client().table("projects").select("id").eq("name", "Demo: Student portal")
    demo_id = demo.execute().data[0]["id"]
    member = _generate(api, _headers(MEMBER_EMAIL), demo_id, replace=True)
    assert member.status_code == 403
    assert member.json()["error"]["code"] == "EDITOR_ONLY"
    assert Holder.model.calls == []


@pytest.mark.skipif(
    os.environ.get("LIVE_GEMINI") != "1",
    reason="Live Gemini test is opt-in (uses quota). Run with LIVE_GEMINI=1.",
)
def test_live_gemini_plan(api, olivia, project):
    Holder.model = None
    api.app.dependency_overrides.pop(get_plan_model)
    try:
        response = _generate(api, olivia, project, replace=True)
    finally:
        api.app.dependency_overrides[get_plan_model] = lambda: Holder.model

    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["progress"]["total"] >= 2
    for milestone in plan["milestones"]:
        assert d(0) <= milestone["start_date"] <= milestone["end_date"] <= d(30)
        for task in milestone["tasks"]:
            assert milestone["start_date"] <= task["start_date"] <= task["end_date"]
            assert task["end_date"] <= milestone["end_date"]
            assert task["assignee"] is not None
