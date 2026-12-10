# Common errors

Mistakes found while building PlanPilot, and how they were fixed. Check here before repeating them.

## Database (Postgres / Supabase migrations)
- **`text[] || 'word'` gives "malformed array literal" (22P02).** Postgres reads an untyped literal next to an array as another array. Use `array_append(arr, 'word')`. In 3.4, this made `PROJECT_INCOMPLETE` come back as `INVALID_INPUT`.
- **A pushed migration can't be edited.** Fix it with a new migration (`create or replace function …`, same signature, so the grants stay).
- **Unit tests with a fake database miss SQL bugs.** Always run the integration tests after pushing a migration.

## Gemini (google-genai)
- **400 "too many states for serving".** The response schema was too complex: it had `minItems`/`maxItems`, `minimum`/`maximum` and `format`. Keep the schema simple and check those limits in Python (`validate_plan()`), sending violations back to Gemini.
- **"Role 'tool' is not supported".** Function responses must use role `"user"`.
- **503 "high demand".** This happened on 3.8 / 3.7 Flash and `gemini-4-hydrogen`. Retry 429/5xx with `HttpRetryOptions` (3 attempts), and switch `GEMINI_MODEL` to one that answers (`gemini-3.6-flash`). `gemini-2.5-flash` gives a 404 to new users.
- **Live Gemini tests use quota and can fail on overload,** so keep them opt-in (`LIVE_GEMINI=1`) and use a fake model elsewhere.

## Validation (Pydantic)
- **`EmailStr` refuses reserved domains like `.test`,** but Supabase Auth accepts them, so demo users couldn't be invited. Use the same regex as the database function instead.

## Auth (JWT)
- **`ImmatureSignatureError`.** Supabase's clock was about 1 s ahead of ours. Fix: verify with `leeway=30`.

## Libraries / imports
- **`supabase.lib.client_options.ClientOptions` lacks `storage`.** Import `ClientOptions` from `supabase` instead.

## Tooling / git
- **`supabase login` fails in a non-interactive shell.** The user runs login and link in their own terminal.
- **Ruff E501 / I001.** Run `uv run ruff format .` and `uv run ruff check . --fix` before committing.
- **Push rejected because Dev 2 pushed first.** Fetch and rebase onto `origin/main`, then push.
- **`plan.md` was overwritten by a stale copy from outside the session.** Restore it with `git checkout -- plan.md`, then check `git diff` before committing.
