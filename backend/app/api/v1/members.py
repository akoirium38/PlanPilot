"""Team members (docs/api-design.md). 3.9 / workflow 2.9: promote / demote a co-lead."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from postgrest.exceptions import APIError
from pydantic import BaseModel

from app.api.v1.projects import Member
from app.auth import CurrentUserDep
from app.db_errors import to_api_error
from app.supabase_client import user_client

router = APIRouter(tags=["members"])


class SetRole(BaseModel):
    # The leader role can't be given or taken here (2.9: leadership transfer is out of scope).
    role: Literal["member", "co_lead"]


class RoleChanged(Member):
    changed: bool


# Errors from public.set_member_role(), in the order of workflow 2.9
_ROLE_ERRORS = {
    "NOT_A_PROJECT_MEMBER": (403, "You are not a member of this project."),
    "LEADER_ONLY": (403, "Only the project leader can change roles."),  # E1
    "MEMBER_NOT_FOUND": (404, "Team member not found."),  # E2
    "LEADER_ROLE_LOCKED": (409, "The leader's role can't be changed."),  # E3
    "MEMBER_NOT_JOINED": (409, "This member must accept the invite first."),  # E4
    "INVALID_INPUT": (422, "Role must be member or co_lead."),
    "AUTH_MISSING": (401, "Log in to continue."),
}


@router.put("/projects/{project_id}/members/{member_id}/role", response_model=RoleChanged)
def set_member_role(
    project_id: UUID, member_id: UUID, body: SetRole, user: CurrentUserDep
) -> RoleChanged:
    db = user_client(user.jwt)
    try:
        # The function does every 2.9 check in one transaction (row lock on the target),
        # so there is no separate permission query here.
        result = (
            db.rpc(
                "set_member_role",
                {
                    "p_project_id": str(project_id),
                    "p_member_id": str(member_id),
                    "p_role": body.role,
                },
            )
            .execute()
            .data
        )
        member = (
            db.table("project_members")
            .select("id, display_name, email, role, team_role, skills, user_id")
            .eq("id", str(member_id))
            .single()
            .execute()
            .data
        )
    except APIError as exc:
        raise to_api_error(exc, _ROLE_ERRORS) from exc

    # 2.9 J: the new permissions apply from the target's next request (RLS reads the role
    # on every query), so nothing else needs refreshing here.
    return RoleChanged(
        id=member["id"],
        display_name=member["display_name"],
        email=member["email"],
        role=member["role"],
        team_role=member["team_role"],
        skills=member["skills"],
        joined=member["user_id"] is not None,
        changed=result["changed"],
    )
