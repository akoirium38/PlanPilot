"""Hidden context of a tool call (docs/mcp-tools.md, "Hidden context").

The backend sends two HTTP headers with every MCP request. They are not tool
arguments, so Gemini never sees or sets them:

    Authorization: Bearer <user's Supabase JWT>
    X-PlanPilot-Project-Id: <project uuid>
"""

import base64
import json
import uuid
from collections.abc import Mapping
from dataclasses import dataclass

from mcp.server.mcpserver.exceptions import ToolError

PROJECT_HEADER = "X-PlanPilot-Project-Id"


@dataclass(frozen=True)
class CallContext:
    jwt: str
    user_id: str
    project_id: str


def forbidden(reason: str) -> ToolError:
    return ToolError(f"FORBIDDEN: {reason}")


def _header(headers: Mapping[str, str], name: str) -> str | None:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


def _jwt_subject(token: str) -> str:
    """Read `sub` without checking the signature.

    Safe here because every database call is made with this same token: Supabase
    checks the signature and rejects a forged token, so a fake `sub` gets nothing.
    """
    try:
        payload_part = token.split(".")[1]
        padded = payload_part + "=" * (-len(payload_part) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        return str(uuid.UUID(payload["sub"]))
    except (IndexError, ValueError, KeyError, TypeError) as exc:
        raise forbidden("invalid access token") from exc


def call_context_from_headers(headers: Mapping[str, str] | None) -> CallContext:
    if not headers:
        raise forbidden("no request context")

    auth = _header(headers, "Authorization") or ""
    scheme, _, token = auth.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise forbidden("missing access token")
    token = token.strip()

    raw_project = _header(headers, PROJECT_HEADER) or ""
    try:
        project_id = str(uuid.UUID(raw_project))
    except ValueError as exc:
        raise forbidden("missing or invalid project id") from exc

    return CallContext(jwt=token, user_id=_jwt_subject(token), project_id=project_id)
