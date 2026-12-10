"""Plan generation logic (2.4 I-N): schema, prompt, validation rules, retry loop."""

import asyncio
import json
from datetime import date, timedelta

import pytest

from app.ai.gemini import AiUnavailable
from app.ai.plan_generation import (
    MAX_ATTEMPTS,
    PlanInvalid,
    ProjectBrief,
    build_prompt,
    generate_plan,
    plan_schema,
    team_from_rows,
    to_rows,
    validate_plan,
)

TODAY = date(2026, 12, 10)
DEADLINE = date(2027, 1, 31)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _brief(**changes) -> ProjectBrief:
    team = team_from_rows(
        [
            {"id": "id-lan", "display_name": "Lan", "team_role": "PM", "skills": ["Planning"]},
            {"id": "id-binh", "display_name": "binh", "team_role": "BE", "skills": []},
        ]
    )
    values = dict(
        name="Student portal",
        description="A portal for course sign-up.",
        goals="Ship an MVP",
        deadline=DEADLINE,
        today=TODAY,
        team=team,
    )
    return ProjectBrief(**{**values, **changes})


def d(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def _task(**changes) -> dict:
    task = {
        "title": "Build login API",
        "description": "Endpoints with tests",
        "assignee": "m1",
        "start_date": d(1),
        "end_date": d(5),
        "estimate_hours": 8,
    }
    return {**task, **changes}


def _plan(*tasks, **milestone_changes) -> dict:
    milestone = {
        "title": "Backend",
        "description": "",
        "start_date": d(0),
        "end_date": d(10),
        "tasks": list(tasks) or [_task()],
    }
    return {"milestones": [{**milestone, **milestone_changes}]}


# --- Team, schema, prompt -----------------------------------------------------------


def test_team_keys_are_stable_and_sorted_by_name():
    team = _brief().team

    assert [(m.key, m.display_name) for m in team] == [("m1", "binh"), ("m2", "Lan")]


def test_schema_only_allows_team_keys_as_assignee():
    schema = plan_schema(_brief())
    task = schema["properties"]["milestones"]["items"]["properties"]["tasks"]["items"]

    assert task["properties"]["assignee"]["enum"] == ["m1", "m2"]
    assert set(task["required"]) >= {"assignee", "start_date", "end_date", "estimate_hours"}


def test_schema_has_no_keywords_gemini_refuses():
    # minItems / maxItems / minimum / maximum / format made Gemini answer 400
    # "too many states for serving"; validate_plan() checks those limits instead.
    text = str(plan_schema(_brief()))

    for keyword in ("minItems", "maxItems", "minimum", "maximum", "format"):
        assert keyword not in text


def test_prompt_has_dates_project_and_team_but_no_ids():
    prompt = build_prompt(_brief())

    assert "TODAY: 2026-12-10" in prompt and "DEADLINE: 2027-01-31" in prompt
    assert "m1: binh (BE; skills: none listed)" in prompt
    assert "m2: Lan (PM; skills: Planning)" in prompt
    assert "GOALS: Ship an MVP" in prompt
    assert "id-lan" not in prompt


def test_prompt_without_goals():
    assert "GOALS" not in build_prompt(_brief(goals=None))


# --- Validation (2.4 L) -------------------------------------------------------------


def _check(data) -> list[str]:
    plan, errors = validate_plan(json.dumps(data), _brief())
    assert (plan is None) == bool(errors)
    return errors


def test_valid_plan():
    assert _check(_plan(_task(), _task(assignee="m2", start_date=d(0), end_date=d(10)))) == []


def test_deadline_and_today_are_allowed_dates():
    data = _plan(
        _task(start_date=d(0), end_date=DEADLINE.isoformat()),
        end_date=DEADLINE.isoformat(),
    )

    assert _check(data) == []


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (_plan(_task(assignee="m9")), "not on the team"),
        (_plan(_task(start_date=d(5), end_date=d(4))), "is after end_date"),
        (_plan(_task(start_date=d(-1)), start_date=d(-1)), "before today"),
        (_plan(_task(end_date="2027-02-01"), end_date="2027-02-01"), "after the deadline"),
        (_plan(_task(end_date=d(12))), "outside its milestone"),
        (_plan(_task(start_date=d(0)), start_date=d(1)), "outside its milestone"),
        (_plan(_task(estimate_hours=0)), "estimate_hours"),
        (_plan(_task(title="  ")), "title"),
        ({"milestones": []}, "milestones"),
        (_plan(tasks=[]), "tasks"),
        ({"plan": []}, "milestones"),
    ],
)
def test_rule_breaks_are_reported(data, expected):
    errors = _check(data)

    assert any(expected in e for e in errors), errors


def test_not_json():
    plan, errors = validate_plan("Here is your plan: {", _brief())

    assert plan is None and "not valid JSON" in errors[0]


def test_empty_answer():
    plan, errors = validate_plan(None, _brief())

    assert plan is None and "empty" in errors[0]


def test_to_rows_maps_keys_to_member_ids():
    plan, _ = validate_plan(json.dumps(_plan(_task(assignee="m2", estimate_hours=2.25))), _brief())

    task = to_rows(plan, _brief())[0]["tasks"][0]
    assert task["assignee_member_id"] == "id-lan"
    assert task["estimate_hours"] == 2.2  # one decimal, like numeric(6, 1)
    assert task["start_date"] == d(1)


# --- Loop (J-N) ---------------------------------------------------------------------


class FakeModel:
    """Answers in turn; an Exception is raised, a float means 'sleep this long'."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    async def generate(self, *, contents, system_instruction=None, response_json_schema=None):
        self.calls.append({"contents": contents, "schema": response_json_schema})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, float):
            await asyncio.sleep(answer)
            answer = "{}"
        return type(
            "Response", (), {"text": answer if isinstance(answer, str) else json.dumps(answer)}
        )()


@pytest.mark.anyio
async def test_first_answer_valid():
    model = FakeModel(_plan())

    result = await generate_plan(model, _brief(), budget_seconds=10)

    assert result.attempts == 1
    assert model.calls[0]["schema"]["required"] == ["milestones"]


@pytest.mark.anyio
async def test_errors_are_sent_back_then_fixed():
    model = FakeModel(_plan(_task(assignee="m9")), "not json", _plan())

    result = await generate_plan(model, _brief(), budget_seconds=10)

    assert result.attempts == 3
    second = model.calls[1]["contents"]
    assert [c.role for c in second] == ["user", "model", "user"]
    assert "not on the team" in second[2].parts[0].text
    assert len(model.calls[2]["contents"]) == 5


@pytest.mark.anyio
async def test_gives_up_after_three_invalid_answers():
    model = FakeModel(*[_plan(_task(assignee="m9"))] * 5)

    with pytest.raises(PlanInvalid) as caught:
        await generate_plan(model, _brief(), budget_seconds=10)

    assert len(model.calls) == MAX_ATTEMPTS
    assert "not on the team" in caught.value.errors[0]


@pytest.mark.anyio
async def test_api_error_is_not_retried_here():
    # GeminiClient already retried overloads; the loop only retries invalid plans.
    model = FakeModel(AiUnavailable("503"), _plan())

    with pytest.raises(AiUnavailable):
        await generate_plan(model, _brief(), budget_seconds=10)
    assert len(model.calls) == 1


@pytest.mark.anyio
async def test_time_budget_covers_all_attempts():
    model = FakeModel(0.5, 0.5)

    with pytest.raises(AiUnavailable, match="Out of time"):
        await generate_plan(model, _brief(), budget_seconds=1.3)
