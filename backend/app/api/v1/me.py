"""GET /api/v1/me: my profile and my projects (docs/api-design.md)."""

from datetime import date

from fastapi import APIRouter
from postgrest.exceptions import APIError
from pydantic import BaseModel

from app.auth import CurrentUserDep
from app.errors import ApiError
from app.supabase_client import user_client

router = APIRouter(tags=["me"])


class MyProject(BaseModel):
    id: str
    name: str
    deadline: date
    my_role: str
    plan_status: str


class Me(BaseModel):
    id: str
    email: str
    display_name: str
    projects: list[MyProject]


@router.get("/me", response_model=Me)
def get_me(user: CurrentUserDep) -> Me:
    # Sync endpoint: FastAPI runs it in a thread, so the sync Supabase client doesn't block.
    db = user_client(user.jwt)
    try:
        profile = db.table("profiles").select("*").eq("id", user.id).single().execute().data
        memberships = (
            db.table("project_members")
            .select("role, projects(id, name, deadline, plan_status)")
            .eq("user_id", user.id)
            .execute()
            .data
        )
    except APIError as exc:
        if (exc.code or "").startswith("PGRST3"):  # Supabase rejected the token
            raise ApiError(401, "AUTH_INVALID", "Invalid access token.") from exc
        raise

    projects = [
        MyProject(
            id=m["projects"]["id"],
            name=m["projects"]["name"],
            deadline=m["projects"]["deadline"],
            plan_status=m["projects"]["plan_status"],
            my_role=m["role"],
        )
        for m in memberships
        if m.get("projects")
    ]
    projects.sort(key=lambda p: (p.deadline, p.name))
    return Me(
        id=profile["id"],
        email=profile["email"],
        display_name=profile["display_name"],
        projects=projects,
    )
