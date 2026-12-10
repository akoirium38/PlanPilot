"""Projects (docs/api-design.md). 3.2 / workflow 2.2: POST /projects with the team."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, status
from postgrest.exceptions import APIError
from pydantic import AfterValidator, BaseModel, Field, StringConstraints, field_validator

from app.auth import CurrentUserDep
from app.db_errors import to_api_error
from app.errors import ApiError
from app.supabase_client import user_client

router = APIRouter(tags=["projects"])

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
TeamRole = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Skill = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
MAX_MEMBERS = 50


def _clean_skills(skills: list[str]) -> list[str]:
    """Drop duplicates (case-insensitive), keep the first spelling and the order."""
    seen: set[str] = set()
    result = []
    for skill in skills:
        if skill.lower() not in seen:
            seen.add(skill.lower())
            result.append(skill)
    return result


Skills = Annotated[list[Skill], Field(max_length=20), AfterValidator(_clean_skills)]


class NewMember(BaseModel):
    display_name: Name
    # 2.2 H: role (BE / FE / other) is required
    team_role: TeamRole
    skills: Skills = Field(default_factory=list)


class CreateProject(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
    ]
    goals: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None = None
    deadline: date
    # The leader is the logged-in user; these describe them as a team member.
    leader_display_name: Name | None = None
    leader_team_role: TeamRole | None = None
    leader_skills: Skills = Field(default_factory=list)
    # 2.2 L: at least one member besides the leader
    members: list[NewMember] = Field(min_length=1, max_length=MAX_MEMBERS)

    @field_validator("deadline")
    @classmethod
    def _deadline_after_today(cls, value: date) -> date:
        # 2.2 D (the database checks this again)
        if value <= date.today():
            raise ValueError("The deadline must be after today.")
        return value


class Member(BaseModel):
    id: str
    display_name: str
    email: str | None
    role: str
    team_role: str | None
    skills: list[str]
    joined: bool


class Project(BaseModel):
    id: str
    name: str
    description: str
    goals: str | None
    deadline: date
    plan_status: str
    my_role: str
    created_at: str
    updated_at: str
    members: list[Member]


# Errors from public.create_project() (migration 20261210120000)
_CREATE_ERRORS = {
    "DEADLINE_NOT_IN_FUTURE": (422, "The deadline must be after today."),
    "MEMBERS_REQUIRED": (422, "Add at least one team member."),
    "TOO_MANY_MEMBERS": (422, f"A team can have at most {MAX_MEMBERS} members."),
    "DUPLICATE_MEMBER": (409, "Two team members have the same name."),
    "AUTH_MISSING": (401, "Log in to continue."),
    "AUTH_INVALID": (401, "Invalid access token."),
}

_ROLE_ORDER = {"leader": 0, "co_lead": 1, "member": 2}


def _find_duplicate(body: CreateProject) -> int | None:
    """Index in `members` of the first name already used (leader included), or None."""
    seen = {body.leader_display_name.lower()} if body.leader_display_name else set()
    for index, member in enumerate(body.members):
        key = member.display_name.lower()
        if key in seen:
            return index
        seen.add(key)
    return None


@router.post("/projects", status_code=status.HTTP_201_CREATED, response_model=Project)
def create_project(body: CreateProject, user: CurrentUserDep) -> Project:
    # 2.2 I: duplicate names. Checked here to point at the field; the database checks
    # again (and also catches a clash with the leader's profile name).
    duplicate = _find_duplicate(body)
    if duplicate is not None:
        raise ApiError(
            409,
            "DUPLICATE_MEMBER",
            "Two team members have the same name.",
            [{"field": f"members.{duplicate}.display_name", "issue": "duplicate"}],
        )

    db = user_client(user.jwt)
    try:
        project_id = (
            db.rpc(
                "create_project",
                {
                    "p_name": body.name,
                    "p_description": body.description,
                    "p_deadline": body.deadline.isoformat(),
                    "p_goals": body.goals,
                    "p_leader_display_name": body.leader_display_name,
                    "p_leader_team_role": body.leader_team_role,
                    "p_leader_skills": body.leader_skills,
                    "p_members": [m.model_dump() for m in body.members],
                },
            )
            .execute()
            .data
        )

        # Read back with the user's token: proves RLS lets the new leader see it.
        project = db.table("projects").select("*").eq("id", project_id).single().execute().data
        members = (
            db.table("project_members")
            .select("id, display_name, email, role, team_role, skills, user_id")
            .eq("project_id", project_id)
            .execute()
            .data
        )
    except APIError as exc:
        raise to_api_error(exc, _CREATE_ERRORS) from exc

    members.sort(key=lambda m: (_ROLE_ORDER[m["role"]], m["display_name"].lower()))
    return Project(
        **{k: project[k] for k in ("id", "name", "description", "goals", "deadline")},
        plan_status=project["plan_status"],
        my_role="leader",
        created_at=project["created_at"],
        updated_at=project["updated_at"],
        members=[
            Member(
                id=m["id"],
                display_name=m["display_name"],
                email=m["email"],
                role=m["role"],
                team_role=m["team_role"],
                skills=m["skills"],
                joined=m["user_id"] is not None,
            )
            for m in members
        ],
    )
