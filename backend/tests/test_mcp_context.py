import base64
import json
import uuid

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.mcp_server.context import PROJECT_HEADER, call_context_from_headers

USER_ID = str(uuid.uuid4())
PROJECT_ID = str(uuid.uuid4())


def _token(payload: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"header.{body}.signature"


def _headers(**overrides) -> dict[str, str]:
    headers = {"authorization": f"Bearer {_token({'sub': USER_ID})}", PROJECT_HEADER: PROJECT_ID}
    headers.update(overrides)
    return headers


def test_reads_token_user_and_project():
    ctx = call_context_from_headers(_headers())

    assert ctx.user_id == USER_ID
    assert ctx.project_id == PROJECT_ID
    assert ctx.jwt.startswith("header.")


def test_header_names_are_case_insensitive():
    headers = {
        "AUTHORIZATION": f"bearer {_token({'sub': USER_ID})}",
        PROJECT_HEADER.lower(): PROJECT_ID,
    }

    assert call_context_from_headers(headers).project_id == PROJECT_ID


@pytest.mark.parametrize(
    "headers",
    [
        None,
        {},
        _headers(authorization=""),
        _headers(authorization="Basic abc"),
        _headers(authorization="Bearer "),
        _headers(authorization="Bearer not-a-jwt"),
        _headers(authorization=f"Bearer {_token({'sub': 'not-a-uuid'})}"),
        _headers(authorization=f"Bearer {_token({'role': 'anon'})}"),
        _headers(**{PROJECT_HEADER: ""}),
        _headers(**{PROJECT_HEADER: "123"}),
    ],
)
def test_missing_or_bad_context_is_forbidden(headers):
    with pytest.raises(ToolError, match=r"^FORBIDDEN: "):
        call_context_from_headers(headers)
