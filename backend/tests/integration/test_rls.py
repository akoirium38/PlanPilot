"""RLS checks against the hosted Supabase project (docs/rls-policies.md access matrix).

Needs the migrations pushed, backend/.env filled in, and the demo data:
    uv run python -m scripts.seed
    uv run pytest -m integration

Every test puts back what it changes, so it can be run again.
"""

from datetime import date, timedelta

import pytest
from postgrest.exceptions import APIError
from supabase import Client, ClientOptions, create_client

from app.config import get_settings
from scripts.seed_data import (
    CO_LEAD_EMAIL,
    DEMO_INVITE_TOKEN,
    LEADER_EMAIL,
    MEMBER_EMAIL,
    OUTSIDER_EMAIL,
    PROJECT_NAME,
)

pytestmark = pytest.mark.integration

settings = get_settings()
if not (
    settings.supabase_url and settings.supabase_publishable_key and settings.seed_user_password
):
    pytest.skip("Supabase settings missing in backend/.env", allow_module_level=True)


def _client() -> Client:
    return create_client(
        settings.supabase_url,
        settings.supabase_publishable_key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


def _login(email: str) -> Client:
    client = _client()
    session = client.auth.sign_in_with_password(
        {"email": email, "password": settings.seed_user_password}
    ).session
    client.postgrest.auth(session.access_token)
    return client


@pytest.fixture(scope="module")
def leader() -> Client:
    return _login(LEADER_EMAIL)


@pytest.fixture(scope="module")
def co_lead() -> Client:
    return _login(CO_LEAD_EMAIL)


@pytest.fixture(scope="module")
def member() -> Client:
    return _login(MEMBER_EMAIL)


@pytest.fixture(scope="module")
def outsider() -> Client:
    return _login(OUTSIDER_EMAIL)


@pytest.fixture(scope="module")
def project_id(leader: Client) -> str:
    rows = leader.table("projects").select("id").eq("name", PROJECT_NAME).execute().data
    assert rows, "Demo project missing: run `uv run python -m scripts.seed` first"
    return rows[0]["id"]


def _member_row(client: Client, project_id: str, name: str) -> dict:
    return (
        client.table("project_members")
        .select("*")
        .eq("project_id", project_id)
        .eq("display_name", name)
        .single()
        .execute()
        .data
    )


def _task(client: Client, project_id: str, title: str) -> dict:
    return (
        client.table("tasks")
        .select("*")
        .eq("project_id", project_id)
        .eq("title", title)
        .single()
        .execute()
        .data
    )


# --- Reading -----------------------------------------------------------------


def test_anonymous_user_reads_nothing():
    anon = _client()
    try:
        rows = anon.table("projects").select("id").execute().data
    except APIError:
        return  # no table grant for anon: refused outright
    assert rows == []


def test_member_reads_project_team_and_tasks(member: Client, project_id: str):
    assert member.table("projects").select("id").eq("id", project_id).execute().data
    team = member.table("project_members").select("id").eq("project_id", project_id).execute()
    assert len(team.data) == 4
    tasks = member.table("tasks").select("id").eq("project_id", project_id).execute()
    assert len(tasks.data) == 7


def test_outsider_sees_nothing_of_the_project(outsider: Client, project_id: str):
    for table, column in [
        ("projects", "id"),
        ("project_members", "project_id"),
        ("milestones", "project_id"),
        ("tasks", "project_id"),
        ("chat_messages", "project_id"),
    ]:
        assert outsider.table(table).select("*").eq(column, project_id).execute().data == []


def test_member_cannot_read_chat_or_invites(member: Client, project_id: str):
    assert (
        member.table("chat_messages").select("id").eq("project_id", project_id).execute().data == []
    )
    assert member.table("invites").select("id").eq("project_id", project_id).execute().data == []


def test_editors_read_chat(co_lead: Client, project_id: str):
    rows = co_lead.table("chat_messages").select("id").eq("project_id", project_id).execute().data
    assert len(rows) == 2


# --- Ticking tasks (2.6) -------------------------------------------------------


def test_member_ticks_own_task_and_completion_is_set_by_the_database(
    member: Client, project_id: str
):
    task = _task(member, project_id, "Timetable page")
    me = member.auth.get_user().user.id
    try:
        # The client sends completed_by = null: the trigger must fill it in anyway.
        updated = (
            member.table("tasks")
            .update({"status": "done", "completed_by": None})
            .eq("id", task["id"])
            .execute()
            .data
        )
        assert updated[0]["status"] == "done"
        assert updated[0]["completed_at"] is not None
        assert updated[0]["completed_by"] == me
    finally:
        member.table("tasks").update({"status": "todo"}).eq("id", task["id"]).execute()
    again = _task(member, project_id, "Timetable page")
    assert again["completed_at"] is None and again["completed_by"] is None


def test_member_cannot_tick_someone_elses_task(member: Client, project_id: str):
    task = _task(member, project_id, "Timetable API")  # assigned to Cuong
    updated = member.table("tasks").update({"status": "done"}).eq("id", task["id"]).execute()
    assert updated.data == []
    assert _task(member, project_id, "Timetable API")["status"] == "todo"


def test_member_cannot_change_other_fields_of_own_task(member: Client, project_id: str):
    task = _task(member, project_id, "Timetable page")
    with pytest.raises(APIError) as error:
        member.table("tasks").update({"title": "Renamed"}).eq("id", task["id"]).execute()
    assert error.value.message == "NOT_YOUR_TASK"


def test_editor_can_tick_any_task(co_lead: Client, project_id: str):
    task = _task(co_lead, project_id, "Timetable page")  # assigned to Minh
    try:
        updated = co_lead.table("tasks").update({"status": "done"}).eq("id", task["id"]).execute()
        assert updated.data[0]["status"] == "done"
    finally:
        co_lead.table("tasks").update({"status": "todo"}).eq("id", task["id"]).execute()


# --- Writing the plan and chat -------------------------------------------------


def test_member_cannot_write_plan_or_chat(member: Client, project_id: str):
    milestone = member.table("milestones").select("id").eq("project_id", project_id).execute()
    ms_id = milestone.data[0]["id"]
    assert member.table("milestones").update({"title": "x"}).eq("id", ms_id).execute().data == []
    assert member.table("milestones").delete().eq("id", ms_id).execute().data == []

    me = member.auth.get_user().user.id
    with pytest.raises(APIError):
        member.table("chat_messages").insert(
            {"project_id": project_id, "role": "user", "author_id": me, "content": "hi"}
        ).execute()


def test_editor_cannot_fake_an_assistant_message(co_lead: Client, project_id: str):
    with pytest.raises(APIError):
        co_lead.table("chat_messages").insert(
            {"project_id": project_id, "role": "assistant", "content": "I am the AI"}
        ).execute()


def test_task_cannot_point_to_a_milestone_of_another_project(leader: Client, project_id: str):
    other = leader.rpc(
        "create_project",
        {
            "p_name": "RLS test: other project",
            "p_description": "temporary",
            "p_deadline": str(date.today() + timedelta(days=30)),
            "p_members": [{"display_name": "Temp member", "team_role": "QA"}],
        },
    ).execute()
    other_id = other.data
    try:
        ms = (
            leader.table("milestones")
            .insert(
                {
                    "project_id": other_id,
                    "title": "Other",
                    "start_date": str(date.today()),
                    "end_date": str(date.today() + timedelta(days=5)),
                    "position": 1,
                }
            )
            .execute()
            .data[0]
        )
        with pytest.raises(APIError):
            leader.table("tasks").insert(
                {
                    "project_id": project_id,
                    "milestone_id": ms["id"],
                    "title": "Cross-project task",
                    "start_date": str(date.today()),
                    "end_date": str(date.today()),
                    "position": 99,
                }
            ).execute()
    finally:
        # Also checks that a leader can delete a project, leader row included (cascade).
        deleted = leader.table("projects").delete().eq("id", other_id).execute()
        assert deleted.data and deleted.data[0]["id"] == other_id


# --- Roles (2.9) ---------------------------------------------------------------


def test_co_lead_cannot_change_roles(co_lead: Client, project_id: str):
    target = _member_row(co_lead, project_id, "Minh")
    with pytest.raises(APIError) as error:
        co_lead.rpc(
            "set_member_role",
            {"p_project_id": project_id, "p_member_id": target["id"], "p_role": "co_lead"},
        ).execute()
    assert error.value.message == "LEADER_ONLY"


def test_leader_promotes_and_demotes(leader: Client, project_id: str):
    target = _member_row(leader, project_id, "Minh")
    args = {"p_project_id": project_id, "p_member_id": target["id"]}
    try:
        result = leader.rpc("set_member_role", {**args, "p_role": "co_lead"}).execute().data
        assert result == {"member_id": target["id"], "role": "co_lead", "changed": True}
        same = leader.rpc("set_member_role", {**args, "p_role": "co_lead"}).execute().data
        assert same["changed"] is False
    finally:
        leader.rpc("set_member_role", {**args, "p_role": "member"}).execute()


@pytest.mark.parametrize(
    ("name", "role", "code"),
    [("Lan", "member", "LEADER_ROLE_LOCKED"), ("Huy", "co_lead", "MEMBER_NOT_JOINED")],
)
def test_role_change_rules(leader: Client, project_id: str, name: str, role: str, code: str):
    target = _member_row(leader, project_id, name)
    with pytest.raises(APIError) as error:
        leader.rpc(
            "set_member_role",
            {"p_project_id": project_id, "p_member_id": target["id"], "p_role": role},
        ).execute()
    assert error.value.message == code


def test_member_cannot_change_own_role_directly(member: Client, project_id: str):
    me = _member_row(member, project_id, "Minh")
    with pytest.raises(APIError):  # no column grant on role
        member.table("project_members").update({"role": "co_lead"}).eq("id", me["id"]).execute()


# --- Invites (2.3) -------------------------------------------------------------


def test_invite_for_another_email_is_refused(member: Client):
    with pytest.raises(APIError) as error:
        member.rpc("accept_invite", {"p_token": DEMO_INVITE_TOKEN}).execute()
    assert error.value.message == "INVITE_EMAIL_MISMATCH"
    assert error.value.details == "h***@planpilot.test"


def test_unknown_invite_token(member: Client):
    with pytest.raises(APIError) as error:
        member.rpc("accept_invite", {"p_token": "no-such-token"}).execute()
    assert error.value.message == "INVITE_NOT_FOUND"


def test_anonymous_user_cannot_call_rpc():
    with pytest.raises(APIError):
        _client().rpc("accept_invite", {"p_token": DEMO_INVITE_TOKEN}).execute()
