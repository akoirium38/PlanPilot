"""The whole plan with progress numbers, as GET /plan returns it (docs/api-design.md, 2.5).

Used by POST /plan/generate (2.4) to return the new plan. Reads run under the
caller's RLS, so a member only ever sees their own project.
"""

from datetime import date, datetime
from decimal import Decimal

from postgrest.exceptions import APIError
from pydantic import BaseModel
from supabase import Client

from app.db_errors import to_api_error
from app.permissions import EDITOR_ROLES


class Progress(BaseModel):
    done: int
    total: int


class Assignee(BaseModel):
    member_id: str
    display_name: str


class PlanTask(BaseModel):
    id: str
    title: str
    description: str | None
    start_date: date
    end_date: date
    estimate_hours: float | None
    status: str
    completed_at: datetime | None
    assignee: Assignee | None
    is_mine: bool
    can_tick: bool
    updated_at: datetime


class PlanMilestone(BaseModel):
    id: str
    title: str
    description: str | None
    start_date: date
    end_date: date
    position: int
    progress: Progress
    tasks: list[PlanTask]


class MemberProgress(BaseModel):
    member_id: str
    display_name: str
    done: int
    total: int


class Plan(BaseModel):
    plan_status: str
    progress: Progress
    milestones: list[PlanMilestone]
    member_progress: list[MemberProgress]


def _hours(value) -> float | None:
    return None if value is None else float(Decimal(str(value)))


def load_plan(db: Client, project_id: str, user_id: str) -> Plan:
    try:
        project = db.table("projects").select("plan_status").eq("id", project_id).execute().data
        members = (
            db.table("project_members")
            .select("id, display_name, user_id, role")
            .eq("project_id", project_id)
            .execute()
            .data
        )
        milestones = (
            db.table("milestones")
            .select("id, title, description, start_date, end_date, position")
            .eq("project_id", project_id)
            .order("position")
            .execute()
            .data
        )
        tasks = (
            db.table("tasks")
            .select(
                "id, milestone_id, assignee_member_id, title, description, start_date, "
                "end_date, estimate_hours, status, completed_at, position, updated_at"
            )
            .eq("project_id", project_id)
            .order("position")
            .execute()
            .data
        )
    except APIError as exc:
        raise to_api_error(exc) from exc

    by_id = {m["id"]: m for m in members}
    me = next((m for m in members if m["user_id"] == user_id), None)
    is_editor = me is not None and me["role"] in EDITOR_ROLES

    tasks_by_milestone: dict[str, list[PlanTask]] = {}
    per_member: dict[str, list[int]] = {}  # member id -> [done, total]
    for t in tasks:
        member = by_id.get(t["assignee_member_id"]) if t["assignee_member_id"] else None
        is_mine = me is not None and member is not None and member["id"] == me["id"]
        task = PlanTask(
            id=t["id"],
            title=t["title"],
            description=t["description"],
            start_date=t["start_date"],
            end_date=t["end_date"],
            estimate_hours=_hours(t["estimate_hours"]),
            status=t["status"],
            completed_at=t["completed_at"],
            assignee=Assignee(member_id=member["id"], display_name=member["display_name"])
            if member
            else None,
            is_mine=is_mine,
            can_tick=is_mine or is_editor,  # 2.6
            updated_at=t["updated_at"],
        )
        tasks_by_milestone.setdefault(t["milestone_id"], []).append(task)
        if member:
            counts = per_member.setdefault(member["id"], [0, 0])
            counts[0] += task.status == "done"
            counts[1] += 1

    plan_milestones = []
    for m in milestones:
        m_tasks = tasks_by_milestone.get(m["id"], [])
        plan_milestones.append(
            PlanMilestone(
                **m,
                progress=Progress(
                    done=sum(t.status == "done" for t in m_tasks), total=len(m_tasks)
                ),
                tasks=m_tasks,
            )
        )

    member_progress = sorted(
        (
            MemberProgress(member_id=mid, display_name=by_id[mid]["display_name"], done=d, total=n)
            for mid, (d, n) in per_member.items()
        ),
        key=lambda p: p.display_name.lower(),
    )
    return Plan(
        plan_status=project[0]["plan_status"] if project else "none",
        progress=Progress(done=sum(t["status"] == "done" for t in tasks), total=len(tasks)),
        milestones=plan_milestones,
        member_progress=member_progress,
    )
