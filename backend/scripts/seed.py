"""Seed the hosted Supabase project with demo users and one demo project.

Run from backend/:  uv run python -m scripts.seed

Safe to run again: users are reused (their password is reset to SEED_USER_PASSWORD)
and the demo project is deleted and created fresh. Uses the secret key, so it
bypasses RLS: never point it at a database with real data.
"""

import hashlib
import sys
from datetime import date, timedelta

from supabase import Client, ClientOptions, create_client

from app.config import get_settings
from scripts.seed_data import (
    CO_LEAD_EMAIL,
    DEMO_INVITE_TOKEN,
    LEADER_EMAIL,
    MEMBER_EMAIL,
    PROJECT_NAME,
    UNJOINED_EMAIL,
    USERS,
)


def admin_client() -> Client:
    s = get_settings()
    missing = [
        name
        for name, value in [
            ("SUPABASE_URL", s.supabase_url),
            ("SUPABASE_SECRET_KEY", s.supabase_secret_key),
            ("SEED_USER_PASSWORD", s.seed_user_password),
        ]
        if not value
    ]
    if missing:
        sys.exit(f"Missing in backend/.env: {', '.join(missing)}")
    if len(s.seed_user_password or "") < 8:
        sys.exit("SEED_USER_PASSWORD must be at least 8 characters.")
    return create_client(
        s.supabase_url,
        s.supabase_secret_key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


def find_user_id(client: Client, email: str) -> str | None:
    page = 1
    while True:
        users = client.auth.admin.list_users(page=page, per_page=200)
        for user in users:
            if (user.email or "").lower() == email:
                return user.id
        if len(users) < 200:
            return None
        page += 1


def ensure_user(client: Client, email: str, name: str, password: str) -> str:
    user_id = find_user_id(client, email)
    if user_id:
        client.auth.admin.update_user_by_id(user_id, {"password": password})
        print(f"  user exists:  {email}")
        return user_id
    response = client.auth.admin.create_user(
        {
            "email": email,
            "password": password,
            "email_confirm": True,
            "user_metadata": {"display_name": name},
        }
    )
    print(f"  user created: {email}")
    return response.user.id


def seed() -> None:
    client = admin_client()
    password = get_settings().seed_user_password or ""

    print("Users")
    ids = {email: ensure_user(client, email, name, password) for email, name in USERS.items()}
    leader, co_lead, member = ids[LEADER_EMAIL], ids[CO_LEAD_EMAIL], ids[MEMBER_EMAIL]

    print("Project")
    # Cascade removes members, invites, milestones, tasks and chat of the old demo project.
    client.table("projects").delete().eq("created_by", leader).eq("name", PROJECT_NAME).execute()

    today = date.today()
    project = (
        client.table("projects")
        .insert(
            {
                "name": PROJECT_NAME,
                "description": "A web portal where students see their timetable, grades and "
                "announcements. Login with the university account.",
                "goals": "Timetable and grades pages live before the end of term.",
                "deadline": str(today + timedelta(days=60)),
                "plan_status": "ready",
                "created_by": leader,
            }
        )
        .execute()
        .data[0]
    )
    pid = project["id"]

    rows = (
        client.table("project_members")
        .insert(
            [
                {
                    "project_id": pid,
                    "user_id": leader,
                    "display_name": "Lan",
                    "email": LEADER_EMAIL,
                    "role": "leader",
                    "team_role": "PM",
                    "skills": ["Planning"],
                },
                {
                    "project_id": pid,
                    "user_id": co_lead,
                    "display_name": "Cuong",
                    "email": CO_LEAD_EMAIL,
                    "role": "co_lead",
                    "team_role": "BE",
                    "skills": ["Python", "SQL"],
                },
                {
                    "project_id": pid,
                    "user_id": member,
                    "display_name": "Minh",
                    "email": MEMBER_EMAIL,
                    "role": "member",
                    "team_role": "FE",
                    "skills": ["React", "CSS"],
                },
                {
                    "project_id": pid,
                    "user_id": None,
                    "display_name": "Huy",
                    "email": UNJOINED_EMAIL,
                    "role": "member",
                    "team_role": "QA",
                    "skills": ["Testing"],
                },
            ]
        )
        .execute()
        .data
    )
    m = {row["display_name"]: row["id"] for row in rows}

    client.table("invites").insert(
        {
            "project_id": pid,
            "member_id": m["Huy"],
            "email": UNJOINED_EMAIL,
            "token_hash": hashlib.sha256(DEMO_INVITE_TOKEN.encode()).hexdigest(),
            "created_by": leader,
        }
    ).execute()

    def d(days: int) -> str:
        return str(today + timedelta(days=days))

    milestones = (
        client.table("milestones")
        .insert(
            [
                {
                    "project_id": pid,
                    "title": "Login and timetable",
                    "start_date": d(1),
                    "end_date": d(25),
                    "position": 1,
                },
                {
                    "project_id": pid,
                    "title": "Grades and announcements",
                    "start_date": d(26),
                    "end_date": d(55),
                    "position": 2,
                },
            ]
        )
        .execute()
        .data
    )
    ms1, ms2 = milestones[0]["id"], milestones[1]["id"]

    def task(ms, pos, title, assignee, start, end, hours, status="todo"):
        return {
            "project_id": pid,
            "milestone_id": ms,
            "position": pos,
            "title": title,
            "assignee_member_id": assignee,
            "start_date": d(start),
            "end_date": d(end),
            "estimate_hours": hours,
            "status": status,
        }

    client.table("tasks").insert(
        [
            task(ms1, 1, "Set up university SSO login", m["Cuong"], 1, 7, 10, "done"),
            task(ms1, 2, "Timetable API", m["Cuong"], 8, 18, 14),
            task(ms1, 3, "Timetable page", m["Minh"], 10, 22, 16),
            task(ms1, 4, "Test login and timetable", m["Huy"], 20, 25, 6),
            task(ms2, 1, "Grades API", m["Cuong"], 26, 38, 14),
            task(ms2, 2, "Grades and announcements pages", m["Minh"], 30, 50, 20),
            task(ms2, 3, "End-to-end tests", m["Huy"], 45, 55, 10),
        ]
    ).execute()

    client.table("chat_messages").insert(
        [
            {
                "project_id": pid,
                "role": "user",
                "author_id": leader,
                "content": "Give Minh a bit more time on the timetable page.",
            },
            {
                "project_id": pid,
                "role": "assistant",
                "content": "Moved 'Timetable page' to end 3 days later. It still fits milestone 1.",
                "tool_calls": {"applied": ["Moved 'Timetable page' end date +3 days"]},
            },
        ]
    ).execute()

    print(f"  project {pid}: 4 members, 1 pending invite, 2 milestones, 7 tasks, 2 chat messages")
    print("Done. Log in as any of:", ", ".join(USERS))


if __name__ == "__main__":
    seed()
