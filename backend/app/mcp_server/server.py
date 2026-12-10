"""PlanPilot MCP server: plan-editing tools for Gemini (docs/mcp-tools.md).

3.0.4 sets up the server, the hidden context and the shared checks, with one
read-only tool (get_plan). The editing tools are added in 3.7.

Run: uv run python -m app.mcp_server
"""

from typing import Any

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from postgrest.exceptions import APIError
from supabase import Client

from app.mcp_server.context import CallContext, call_context_from_headers, forbidden
from app.supabase_client import user_client

mcp = MCPServer(
    "planpilot-plan-tools",
    instructions="Tools to read and edit one PlanPilot project plan. The project is chosen "
    "by the server; never ask the user for ids.",
)

EDITOR_ROLES = {"leader", "co_lead"}


def _db_error(exc: APIError) -> ToolError:
    # PostgREST rejects a bad / expired token with PGRST3xx codes.
    if (exc.code or "").startswith("PGRST3"):
        return forbidden("access token rejected")
    return ToolError("DB_ERROR: could not read or save the plan, nothing changed.")


def _require_editor(db: Client, ctx: CallContext) -> None:
    """2.12 step B: caller is leader / co-lead of the hidden project (RLS checks again)."""
    rows = (
        db.table("project_members")
        .select("role")
        .eq("project_id", ctx.project_id)
        .eq("user_id", ctx.user_id)
        .execute()
        .data
    )
    if not rows or rows[0]["role"] not in EDITOR_ROLES:
        raise forbidden("only the project leader or a co-lead can use the plan tools")


def _load_plan(ctx: CallContext) -> dict[str, Any]:
    db = user_client(ctx.jwt)
    try:
        _require_editor(db, ctx)
        project = (
            db.table("projects")
            .select("name, description, goals, deadline")
            .eq("id", ctx.project_id)
            .single()
            .execute()
            .data
        )
        milestones = (
            db.table("milestones")
            .select("id, title, description, start_date, end_date, position")
            .eq("project_id", ctx.project_id)
            .order("position")
            .execute()
            .data
        )
        tasks = (
            db.table("tasks")
            .select(
                "id, milestone_id, title, description, start_date, end_date, "
                "estimate_hours, status, assignee_member_id, position"
            )
            .eq("project_id", ctx.project_id)
            .order("position")
            .execute()
            .data
        )
        members = (
            db.table("project_members")
            .select("id, display_name, role, team_role, skills")
            .eq("project_id", ctx.project_id)
            .order("display_name")
            .execute()
            .data
        )
    except APIError as exc:
        raise _db_error(exc) from exc

    by_milestone: dict[str, list[dict[str, Any]]] = {m["id"]: [] for m in milestones}
    for task in tasks:
        by_milestone.setdefault(task.pop("milestone_id"), []).append(task)
    for milestone in milestones:
        milestone["tasks"] = by_milestone.get(milestone["id"], [])

    return {"project": project, "milestones": milestones, "team": members}


@mcp.tool()
async def get_plan(ctx: Context) -> dict[str, Any]:
    """Get the current plan: project details, milestones in order with their tasks
    (id, title, dates, estimate, assignee member id, status), and the team members.
    Call this to work from fresh data after earlier changes."""
    call_ctx = call_context_from_headers(ctx.headers)
    return await anyio.to_thread.run_sync(_load_plan, call_ctx)
