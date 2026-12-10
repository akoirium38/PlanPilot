"""Invites (docs/api-design.md). 3.3 / workflow 2.3.

A: POST   /projects/{project_id}/members/{member_id}/invite   create (editor)
   GET    /projects/{project_id}/invites                      list (editor)
   DELETE /projects/{project_id}/invites/{invite_id}          revoke (editor)
B: POST   /invites/accept                                     accept (logged in)
"""

import hashlib
import re
import secrets
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Response, status
from postgrest.exceptions import APIError
from pydantic import AfterValidator, BaseModel, StringConstraints

from app.auth import CurrentUserDep
from app.config import get_settings
from app.db_errors import to_api_error
from app.errors import ApiError
from app.permissions import require_editor
from app.supabase_client import user_client

router = APIRouter(tags=["invites"])


def new_token() -> tuple[str, str]:
    """(raw token for the link, SHA-256 hex hash for the database)."""
    token = secrets.token_urlsafe(32)
    return token, hashlib.sha256(token.encode()).hexdigest()


# --- A. Create -------------------------------------------------------------------


# Same rule as public.create_invite(). Not pydantic's EmailStr: it refuses reserved
# domains such as .test, but Supabase Auth accepts them, so a user who can log in
# must also be invitable.
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _valid_email(value: str) -> str:
    value = value.lower()
    if not _EMAIL.match(value):
        raise ValueError("Enter a valid email address.")
    return value


Email = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=320), AfterValidator(_valid_email)
]


class CreateInvite(BaseModel):
    email: Email


class InviteCreated(BaseModel):
    invite_id: str
    invite_url: str
    expires_at: datetime


_CREATE_ERRORS = {
    "EDITOR_ONLY": (403, "Only the project leader or a co-lead can do this."),
    "INVALID_EMAIL": (422, "Enter a valid email address."),
    "MEMBER_NOT_FOUND": (404, "Team member not found."),
    "MEMBER_ALREADY_JOINED": (409, "This member has already joined."),
    "EMAIL_IN_PROJECT": (409, "Another member of this project already uses this email."),
    "AUTH_MISSING": (401, "Log in to continue."),
}


@router.post(
    "/projects/{project_id}/members/{member_id}/invite",
    status_code=status.HTTP_201_CREATED,
    response_model=InviteCreated,
)
def create_invite(
    project_id: UUID, member_id: UUID, body: CreateInvite, user: CurrentUserDep
) -> InviteCreated:
    db = user_client(user.jwt)
    require_editor(db, str(project_id), user.id)  # 2.3 A, B

    token, token_hash = new_token()
    try:
        result = (
            db.rpc(
                "create_invite",
                {
                    "p_project_id": str(project_id),
                    "p_member_id": str(member_id),
                    "p_email": body.email,
                    "p_token_hash": token_hash,
                },
            )
            .execute()
            .data
        )
    except APIError as exc:
        raise to_api_error(exc, _CREATE_ERRORS) from exc

    base = get_settings().frontend_url.rstrip("/")
    # The raw token is only ever in this response: the database keeps the hash.
    return InviteCreated(
        invite_id=result["invite_id"],
        invite_url=f"{base}/invite/{token}",
        expires_at=result["expires_at"],
    )


# --- A. List and revoke -----------------------------------------------------------


class Invite(BaseModel):
    id: str
    member_id: str
    email: str
    state: Literal["pending", "expired", "accepted", "revoked"]
    expires_at: datetime
    created_at: datetime
    accepted_at: datetime | None


def invite_state(status_value: str, expires_at: datetime, now: datetime) -> str:
    # "Expired" is not stored: a pending invite past its expiry (docs/db-design.md).
    if status_value == "pending" and expires_at < now:
        return "expired"
    return status_value


@router.get("/projects/{project_id}/invites", response_model=list[Invite])
def list_invites(project_id: UUID, user: CurrentUserDep) -> list[Invite]:
    db = user_client(user.jwt)
    require_editor(db, str(project_id), user.id)
    try:
        rows = (
            db.table("invites")
            .select("id, member_id, email, status, expires_at, created_at, accepted_at")
            .eq("project_id", str(project_id))
            .order("created_at", desc=True)
            .execute()
            .data
        )
    except APIError as exc:
        raise to_api_error(exc) from exc

    now = datetime.now(UTC)
    invites = []
    for row in rows:
        expires_at = datetime.fromisoformat(row["expires_at"])
        invites.append(
            Invite(
                id=row["id"],
                member_id=row["member_id"],
                email=row["email"],
                state=invite_state(row["status"], expires_at, now),
                expires_at=expires_at,
                created_at=row["created_at"],
                accepted_at=row["accepted_at"],
            )
        )
    return invites


@router.delete("/projects/{project_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invite(project_id: UUID, invite_id: UUID, user: CurrentUserDep) -> Response:
    db = user_client(user.jwt)
    require_editor(db, str(project_id), user.id)
    try:
        revoked = (
            db.table("invites")
            .update({"status": "revoked"})
            .eq("id", str(invite_id))
            .eq("project_id", str(project_id))
            .eq("status", "pending")
            .execute()
            .data
        )
        if not revoked:
            # Nothing changed: either there is no such invite here, or it isn't pending.
            existing = (
                db.table("invites")
                .select("status")
                .eq("id", str(invite_id))
                .eq("project_id", str(project_id))
                .execute()
                .data
            )
    except APIError as exc:
        raise to_api_error(exc) from exc

    if not revoked:
        if not existing:
            raise ApiError(404, "INVITE_NOT_FOUND", "Invite not found.")
        raise ApiError(409, "INVITE_NOT_PENDING", "This invite was already used or revoked.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- B. Accept ----------------------------------------------------------------------


class AcceptInvite(BaseModel):
    token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class InviteAccepted(BaseModel):
    project_id: str
    already_member: bool


_ACCEPT_ERRORS = {
    "INVITE_NOT_FOUND": (404, "This invite link is not valid."),
    "INVITE_NO_LONGER_VALID": (
        410,
        "This invite is no longer valid. Ask your project leader for a new one.",
    ),
    "INVITE_EXPIRED": (410, "This invite has expired. Ask your project leader for a new one."),
    "INVITE_EMAIL_MISMATCH": (403, "This invite is for another email address."),
    "MEMBER_ALREADY_JOINED": (409, "Someone has already joined as this team member."),
    "AUTH_MISSING": (401, "Log in to continue."),
}


@router.post("/invites/accept", response_model=InviteAccepted)
def accept_invite(body: AcceptInvite, user: CurrentUserDep) -> InviteAccepted:
    db = user_client(user.jwt)
    try:
        result = db.rpc("accept_invite", {"p_token": body.token}).execute().data
    except APIError as exc:
        error = to_api_error(exc, _ACCEPT_ERRORS)
        if error.code == "INVITE_EMAIL_MISMATCH" and exc.details:
            # 2.3 B E4: show which address the invite is for, partly hidden (b***@x.com)
            error.details = [{"field": "email", "invited_email": exc.details}]
        raise error from exc
    return InviteAccepted(project_id=result["project_id"], already_member=result["already_member"])
