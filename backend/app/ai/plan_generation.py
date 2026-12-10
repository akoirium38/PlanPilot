"""Generate a whole plan with Gemini as structured JSON (workflow 2.4, steps I-N).

Gemini gets the project, the team (with short keys like "m1" instead of uuids, which
are easy to copy wrong) and a JSON schema. The answer is checked against the 2.4
rules; if it fails, the errors go back to Gemini, up to 2 more times.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Annotated, Any, Protocol

from google.genai import types
from pydantic import BaseModel, Field, StringConstraints, ValidationError

from app.ai.gemini import AiUnavailable

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3  # the first try + 2 retries (2.4 M)
MAX_MILESTONES = 12
MAX_TASKS_PER_MILESTONE = 25
MAX_TASKS = 150
MAX_ERRORS_SENT_BACK = 15


# --- Input ----------------------------------------------------------------------------


@dataclass(frozen=True)
class TeamMember:
    key: str  # "m1", "m2" ... what Gemini sees
    member_id: str
    display_name: str
    team_role: str | None
    skills: list[str]


@dataclass(frozen=True)
class ProjectBrief:
    name: str
    description: str
    goals: str | None
    deadline: date
    today: date
    team: list[TeamMember]


def team_from_rows(rows: list[dict]) -> list[TeamMember]:
    """project_members rows -> TeamMember with stable keys (ordered by name)."""
    ordered = sorted(rows, key=lambda r: (r["display_name"].lower(), r["id"]))
    return [
        TeamMember(
            key=f"m{i}",
            member_id=row["id"],
            display_name=row["display_name"],
            team_role=row.get("team_role"),
            skills=list(row.get("skills") or []),
        )
        for i, row in enumerate(ordered, start=1)
    ]


# --- Output shape -------------------------------------------------------------------

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class GeneratedTask(BaseModel):
    title: Title
    description: Description = ""
    assignee: str
    start_date: date
    end_date: date
    estimate_hours: float = Field(gt=0, le=500)


class GeneratedMilestone(BaseModel):
    title: Title
    description: Description = ""
    start_date: date
    end_date: date
    tasks: list[GeneratedTask] = Field(min_length=1, max_length=MAX_TASKS_PER_MILESTONE)


class GeneratedPlan(BaseModel):
    milestones: list[GeneratedMilestone] = Field(min_length=1, max_length=MAX_MILESTONES)

    def task_count(self) -> int:
        return sum(len(m.tasks) for m in self.milestones)


def plan_schema(brief: ProjectBrief) -> dict:
    """JSON schema for Gemini's answer.

    Kept simple on purpose: Gemini refuses schemas with array length limits, number
    ranges or date formats ("too many states for serving", 400). Those limits are
    checked by validate_plan() instead, and broken ones are sent back to Gemini.
    """
    day = {"type": "string", "description": "Date as YYYY-MM-DD"}
    task = {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "Short, starts with a verb"},
            "description": {"type": "string", "description": "What done looks like"},
            "assignee": {
                "type": "string",
                "enum": [m.key for m in brief.team],
                "description": "Key of the team member who does it",
            },
            "start_date": day,
            "end_date": day,
            "estimate_hours": {"type": "number", "description": "Hours of work, above 0"},
        },
        "required": [
            "title",
            "description",
            "assignee",
            "start_date",
            "end_date",
            "estimate_hours",
        ],
    }
    milestone = {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "description": {"type": "string"},
            "start_date": day,
            "end_date": day,
            "tasks": {"type": "array", "items": task},
        },
        "required": ["title", "description", "start_date", "end_date", "tasks"],
    }
    return {
        "type": "object",
        "properties": {"milestones": {"type": "array", "items": milestone}},
        "required": ["milestones"],
    }


# --- Prompt -------------------------------------------------------------------------

SYSTEM_INSTRUCTION = """You are PlanPilot, a project planner for small student and \
software teams. You turn a project brief and a team list into a realistic plan: \
milestones in time order, each with concrete tasks assigned to one team member.

Rules:
- Every date is between TODAY and the DEADLINE, inclusive, in YYYY-MM-DD.
- A task's start_date <= end_date. A milestone's dates cover all of its tasks.
- Assign each task with the member's key (m1, m2, ...) to the person whose role and \
skills fit best, and spread the work fairly across the team.
- Estimates are in hours of work, not calendar time.
- Write in English. Keep titles short. Answer with JSON only."""


def build_prompt(brief: ProjectBrief) -> str:
    lines = [
        f"TODAY: {brief.today.isoformat()}",
        f"DEADLINE: {brief.deadline.isoformat()}",
        f"PROJECT: {brief.name}",
        f"DESCRIPTION: {brief.description}",
    ]
    if brief.goals:
        lines.append(f"GOALS: {brief.goals}")
    lines.append("TEAM:")
    for m in brief.team:
        role = m.team_role or "no role given"
        skills = ", ".join(m.skills) if m.skills else "none listed"
        lines.append(f"- {m.key}: {m.display_name} ({role}; skills: {skills})")
    lines.append(
        f"Make a plan with at most {MAX_MILESTONES} milestones and {MAX_TASKS} tasks in total."
    )
    return "\n".join(lines)


# --- Validation (2.4 step L) --------------------------------------------------------


def _pydantic_errors(exc: ValidationError) -> list[str]:
    errors = []
    for err in exc.errors():
        where = ".".join(str(part) for part in err["loc"]) or "plan"
        errors.append(f"{where}: {err['msg']}")
    return errors


def validate_plan(text: str | None, brief: ProjectBrief) -> tuple[GeneratedPlan | None, list[str]]:
    """(plan, []) if valid, else (None, readable errors to send back to Gemini)."""
    if not text:
        return None, ["The answer was empty. Answer with the plan JSON."]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, [f"The answer is not valid JSON ({exc.msg} at character {exc.pos})."]
    try:
        plan = GeneratedPlan.model_validate(data)
    except ValidationError as exc:
        return None, _pydantic_errors(exc)

    errors: list[str] = []
    keys = {m.key for m in brief.team}
    if plan.task_count() > MAX_TASKS:
        errors.append(f"The plan has {plan.task_count()} tasks; the maximum is {MAX_TASKS}.")

    def check_dates(where: str, start: date, end: date) -> None:
        if start > end:
            errors.append(f"{where}: start_date {start} is after end_date {end}.")
        if start < brief.today:
            errors.append(f"{where}: start_date {start} is before today ({brief.today}).")
        if end > brief.deadline:
            errors.append(f"{where}: end_date {end} is after the deadline ({brief.deadline}).")

    for i, milestone in enumerate(plan.milestones):
        m_where = f"milestones.{i} ({milestone.title!r})"
        check_dates(m_where, milestone.start_date, milestone.end_date)
        for j, task in enumerate(milestone.tasks):
            t_where = f"milestones.{i}.tasks.{j} ({task.title!r})"
            if task.assignee not in keys:
                errors.append(
                    f"{t_where}: assignee {task.assignee!r} is not on the team; "
                    f"use one of {', '.join(sorted(keys))}."
                )
            check_dates(t_where, task.start_date, task.end_date)
            if task.start_date < milestone.start_date or task.end_date > milestone.end_date:
                errors.append(
                    f"{t_where}: its dates {task.start_date}..{task.end_date} are outside "
                    f"its milestone ({milestone.start_date}..{milestone.end_date})."
                )
    return (None, errors) if errors else (plan, [])


def to_rows(plan: GeneratedPlan, brief: ProjectBrief) -> list[dict[str, Any]]:
    """The validated plan in the shape save_generated_plan() takes (keys -> member ids)."""
    ids = {m.key: m.member_id for m in brief.team}
    return [
        {
            "title": m.title,
            "description": m.description,
            "start_date": m.start_date.isoformat(),
            "end_date": m.end_date.isoformat(),
            "tasks": [
                {
                    "title": t.title,
                    "description": t.description,
                    "start_date": t.start_date.isoformat(),
                    "end_date": t.end_date.isoformat(),
                    "estimate_hours": round(t.estimate_hours, 1),
                    "assignee_member_id": ids[t.assignee],
                }
                for t in m.tasks
            ],
        }
        for m in plan.milestones
    ]


# --- The loop (steps J-N) -------------------------------------------------------------


class JsonModel(Protocol):
    async def generate(
        self,
        *,
        contents: list[types.Content],
        system_instruction: str | None = None,
        response_json_schema: dict | None = None,
    ) -> Any: ...


class PlanInvalid(RuntimeError):
    """No valid plan after every attempt (2.4 E5)."""

    def __init__(self, errors: list[str]):
        super().__init__(f"{len(errors)} validation error(s)")
        self.errors = errors


@dataclass
class GenerationResult:
    plan: GeneratedPlan
    attempts: int
    errors_per_attempt: list[list[str]] = field(default_factory=list)


async def generate_plan(
    model: JsonModel, brief: ProjectBrief, *, budget_seconds: float
) -> GenerationResult:
    """Ask Gemini until the plan passes the rules. Raises AiUnavailable or PlanInvalid."""
    deadline = time.monotonic() + budget_seconds
    schema = plan_schema(brief)
    contents = [types.Content(role="user", parts=[types.Part(text=build_prompt(brief))])]
    history: list[list[str]] = []

    for attempt in range(1, MAX_ATTEMPTS + 1):
        remaining = deadline - time.monotonic()
        if remaining <= 1:
            raise AiUnavailable(f"Out of time after {attempt - 1} attempt(s)")
        try:
            response = await asyncio.wait_for(
                model.generate(
                    contents=contents,
                    system_instruction=SYSTEM_INSTRUCTION,
                    response_json_schema=schema,
                ),
                timeout=remaining,
            )
        except TimeoutError as exc:
            raise AiUnavailable(f"Out of time on attempt {attempt}") from exc

        text = getattr(response, "text", None)
        plan, errors = validate_plan(text, brief)
        if plan is not None:
            return GenerationResult(plan=plan, attempts=attempt, errors_per_attempt=history)

        history.append(errors)
        log.warning("Plan attempt %d invalid: %s", attempt, errors[:5])
        # N: show Gemini its answer and what was wrong with it
        shown = errors[:MAX_ERRORS_SENT_BACK]
        more = len(errors) - len(shown)
        feedback = "Your plan broke these rules:\n" + "\n".join(f"- {e}" for e in shown)
        if more > 0:
            feedback += f"\n- ... and {more} more."
        feedback += "\nAnswer again with the whole corrected plan as JSON."
        contents = [
            *contents,
            types.Content(role="model", parts=[types.Part(text=text or "")]),
            types.Content(role="user", parts=[types.Part(text=feedback)]),
        ]

    raise PlanInvalid(history[-1])
