"""Turn Supabase / PostgREST errors into API errors (docs/api-design.md, "Errors").

The security definer functions raise `P0001` with the API error code as the
message (supabase/migrations/*_rpc_functions.sql), e.g. 'INVITE_EXPIRED'.
"""

from postgrest.exceptions import APIError

from app.errors import ApiError

# Postgres / PostgREST codes that mean the input broke a table rule.
_INPUT_ERRORS = {
    "23502": "a required value is missing",  # not_null_violation
    "23514": "a value is out of range",  # check_violation
    "22001": "a value is too long",  # string_data_right_truncation
    "22P02": "a value has the wrong format",  # invalid_text_representation
}


def to_api_error(exc: APIError, codes: dict[str, tuple[int, str]] | None = None) -> ApiError:
    """`codes` maps a function's error code (the exception message) to (status, message)."""
    code = exc.code or ""
    message = exc.message or ""

    if code.startswith("PGRST3"):  # Supabase rejected the token
        return ApiError(401, "AUTH_INVALID", "Invalid access token.")
    if code == "42501":  # RLS / missing grant
        return ApiError(403, "FORBIDDEN", "You are not allowed to do this.")
    if code == "P0001" and codes and message in codes:
        status, text = codes[message]
        return ApiError(status, message, text)
    if code == "23505":  # unique_violation: someone else saved the same thing first
        return ApiError(409, "CONFLICT", "This was changed at the same time. Try again.")
    if code in _INPUT_ERRORS:
        return ApiError(422, "INVALID_INPUT", f"Invalid input: {_INPUT_ERRORS[code]}.")
    # Unknown: let the 500 handler log it (the message never reaches the client).
    raise exc
