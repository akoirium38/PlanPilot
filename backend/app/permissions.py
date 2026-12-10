"""The caller's role in a project, checked before touching data (docs/api-design.md).

This gives clear errors early; RLS checks every query again either way.
"""

from postgrest.exceptions import APIError
from supabase import Client

from app.db_errors import to_api_error
from app.errors import ApiError

EDITOR_ROLES = frozenset({"leader", "co_lead"})


def project_role(db: Client, project_id: str, user_id: str) -> str | None:
    """'leader' / 'co_lead' / 'member', or None if not a (joined) member."""
    try:
        rows = (
            db.table("project_members")
            .select("role")
            .eq("project_id", project_id)
            .eq("user_id", user_id)
            .execute()
            .data
        )
    except APIError as exc:
        raise to_api_error(exc) from exc
    return rows[0]["role"] if rows else None


def require_member(db: Client, project_id: str, user_id: str) -> str:
    role = project_role(db, project_id, user_id)
    if role is None:
        raise ApiError(403, "NOT_A_PROJECT_MEMBER", "You are not a member of this project.")
    return role


def require_editor(db: Client, project_id: str, user_id: str) -> str:
    role = require_member(db, project_id, user_id)
    if role not in EDITOR_ROLES:
        raise ApiError(403, "EDITOR_ONLY", "Only the project leader or a co-lead can do this.")
    return role


def require_leader(db: Client, project_id: str, user_id: str) -> str:
    role = require_member(db, project_id, user_id)
    if role != "leader":
        raise ApiError(403, "LEADER_ONLY", "Only the project leader can do this.")
    return role
