"""One error shape for every response (docs/api-design.md, "Errors").

{"error": {"code": "...", "message": "...", "details": [...]}}
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.request_id import REQUEST_ID_HEADER, get_request_id

logger = logging.getLogger("planpilot")


class ApiError(Exception):
    """Raise from any endpoint to return an error with a stable code."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {"code": code, "message": message}
    if details:
        body["details"] = details
    response = JSONResponse(status_code=status_code, content={"error": body})
    # Set here too: the 500 handler runs outside the request-id middleware.
    response.headers[REQUEST_ID_HEADER] = get_request_id(request)
    return response


_HTTP_CODES = {
    401: "AUTH_MISSING",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
}


async def _api_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return error_response(request, exc.status_code, exc.code, exc.message, exc.details)


async def _http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Errors raised by FastAPI/Starlette itself, e.g. an unknown route."""
    assert isinstance(exc, StarletteHTTPException)
    code = _HTTP_CODES.get(exc.status_code, "HTTP_ERROR")
    message = exc.detail if isinstance(exc.detail, str) else "Request failed."
    return error_response(request, exc.status_code, code, message)


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    details = []
    for err in exc.errors():
        # loc looks like ("body", "deadline") or ("query", "limit"): drop the source part.
        loc = [str(part) for part in err.get("loc", ())]
        field = ".".join(loc[1:]) if len(loc) > 1 else ".".join(loc)
        details.append(
            {"field": field, "issue": err.get("type", "invalid"), "message": err.get("msg", "")}
        )
    return error_response(request, 422, "INVALID_INPUT", "Some fields are invalid.", details)


async def _unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Full traceback goes to the log only, never to the client.
    logger.exception("Unhandled error (request_id=%s)", get_request_id(request))
    return error_response(request, 500, "INTERNAL_ERROR", "Something went wrong on the server.")


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(Exception, _unexpected_error_handler)
