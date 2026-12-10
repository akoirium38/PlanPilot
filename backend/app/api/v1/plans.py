"""Plans (docs/api-design.md). 3.4 / workflow 2.4: POST /plan/generate.

Synchronous: the request waits while Gemini writes the plan (up to 3 attempts, inside
PLAN_GENERATION_BUDGET_SECONDS). Between start and save, plan_status = generating
blocks a second run (2.4 D). Every failure puts plan_status back (E4, E5, E6).
"""

import logging
from datetime import date
from functools import lru_cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from postgrest.exceptions import APIError
from pydantic import BaseModel
from supabase import Client

from app.ai.gemini import AiNotConfigured, AiUnavailable, GeminiClient
from app.ai.plan_generation import (
    JsonModel,
    PlanInvalid,
    ProjectBrief,
    generate_plan,
    team_from_rows,
    to_rows,
)
from app.auth import CurrentUser, CurrentUserDep
from app.config import get_settings
from app.db_errors import to_api_error
from app.errors import ApiError
from app.plan_view import Plan, load_plan
from app.supabase_client import service_client, user_client

log = logging.getLogger(__name__)
router = APIRouter(tags=["plans"])


@lru_cache
def _gemini() -> GeminiClient:
    return GeminiClient()


def get_plan_model() -> JsonModel:
    """The model that writes plans. Tests replace this dependency with a fake."""
    try:
        return _gemini()
    except AiNotConfigured as exc:
        log.error("Gemini is not configured: %s", exc)
        raise ApiError(503, "AI_UNAVAILABLE", "The AI service is not set up.") from exc


PlanModelDep = Annotated[JsonModel, Depends(get_plan_model)]


class GeneratePlan(BaseModel):
    # 2.4 G: true after the user confirmed "replace the plan and lose task progress"
    replace_existing: bool = False


_START_ERRORS = {
    "NOT_A_PROJECT_MEMBER": (403, "You are not a member of this project."),
    "EDITOR_ONLY": (403, "Only the project leader or a co-lead can generate the plan."),  # B
    "PROJECT_INCOMPLETE": (422, "Add the missing project details first."),  # C
    "GENERATION_IN_PROGRESS": (409, "A plan is already being generated. Try again soon."),  # D
    "PLAN_EXISTS": (409, "A plan exists. Confirm that it should be replaced."),  # F
    "AUTH_MISSING": (401, "Log in to continue."),
}
_SAVE_ERRORS = {
    "EDITOR_ONLY": (403, "Only the project leader or a co-lead can generate the plan."),
    "GENERATION_SUPERSEDED": (409, "Another plan generation took over. Reload the plan."),
    "AUTH_MISSING": (401, "Log in to continue."),
}
_MISSING_TEXT = {
    "description": "Add a project description.",
    "deadline": "Set a deadline that is today or later.",
    "members": "Add at least one team member.",
}


def _start(db: Client, project_id: str, replace: bool) -> dict:
    try:
        return (
            db.rpc("start_plan_generation", {"p_project_id": project_id, "p_replace": replace})
            .execute()
            .data
        )
    except APIError as exc:
        error = to_api_error(exc, _START_ERRORS)
        if error.code == "PROJECT_INCOMPLETE" and exc.details:
            error.details = [
                {"field": f, "message": _MISSING_TEXT.get(f, f)} for f in exc.details.split(",")
            ]
        raise error from exc


def _team(db: Client, project_id: str) -> list[dict]:
    try:
        return (
            db.table("project_members")
            .select("id, display_name, team_role, skills")
            .eq("project_id", project_id)
            .execute()
            .data
        )
    except APIError as exc:
        raise to_api_error(exc) from exc


def _save(db: Client, project_id: str, started_at: str, milestones: list[dict]) -> dict:
    try:
        return (
            db.rpc(
                "save_generated_plan",
                {
                    "p_project_id": project_id,
                    "p_started_at": started_at,
                    "p_milestones": milestones,
                },
            )
            .execute()
            .data
        )
    except APIError as exc:
        raise to_api_error(exc, _SAVE_ERRORS) from exc


def _cancel(db: Client, project_id: str, started: dict) -> None:
    """Put plan_status back. If this fails too, the 5-minute stale limit frees it."""
    try:
        db.rpc(
            "cancel_plan_generation",
            {
                "p_project_id": project_id,
                "p_started_at": started["started_at"],
                "p_previous_status": started["previous_status"],
            },
        ).execute()
    except Exception:
        log.exception("Could not reset plan_status for project %s", project_id)


def _system_note(project_id: str, user: CurrentUser, milestones: int, tasks: int) -> None:
    """2.4 Q: note in the chat history. System messages are written with the secret key
    (docs/rls-policies.md); a failure here doesn't undo the saved plan."""
    try:
        service_client().table("chat_messages").insert(
            {
                "project_id": project_id,
                "role": "system",
                "author_id": user.id,
                "content": f"A new plan was generated: {milestones} milestones, {tasks} tasks.",
            }
        ).execute()
    except Exception:
        log.exception("Could not write the plan note for project %s", project_id)


@router.post("/projects/{project_id}/plan/generate", response_model=Plan)
async def generate(
    project_id: UUID, body: GeneratePlan, user: CurrentUserDep, model: PlanModelDep
) -> Plan:
    pid = str(project_id)
    db = user_client(user.jwt)
    started = await run_in_threadpool(_start, db, pid, body.replace_existing)  # B-H

    try:
        team = team_from_rows(await run_in_threadpool(_team, db, pid))
        brief = ProjectBrief(
            name=started["name"],
            description=started["description"],
            goals=started.get("goals"),
            deadline=date.fromisoformat(started["deadline"]),
            today=date.today(),
            team=team,
        )
        result = await generate_plan(  # I-N
            model, brief, budget_seconds=get_settings().plan_generation_budget_seconds
        )
        saved = await run_in_threadpool(  # O-P
            _save, db, pid, started["started_at"], to_rows(result.plan, brief)
        )
    except AiUnavailable as exc:  # E4
        log.warning("Plan generation for %s: AI unavailable: %s", pid, exc)
        await run_in_threadpool(_cancel, db, pid, started)
        raise ApiError(
            503, "AI_UNAVAILABLE", "The AI service is busy or unavailable. Try again."
        ) from exc
    except PlanInvalid as exc:  # E5
        log.warning("Plan generation for %s: no valid plan: %s", pid, exc.errors[:10])
        await run_in_threadpool(_cancel, db, pid, started)
        raise ApiError(
            502, "AI_INVALID_OUTPUT", "The AI could not make a valid plan. Try again."
        ) from exc
    except BaseException:  # E6 and anything unexpected: the old plan stays as it was
        await run_in_threadpool(_cancel, db, pid, started)
        raise

    log.info("Plan generated for %s in %d attempt(s): %s", pid, result.attempts, saved)
    await run_in_threadpool(_system_note, pid, user, saved["milestones"], saved["tasks"])  # Q
    return await run_in_threadpool(load_plan, db, pid, user.id)  # R
