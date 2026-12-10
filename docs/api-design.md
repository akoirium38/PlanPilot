# 2.13 API design

**Owner:** D1 · **Backend:** FastAPI (Python) · **Consumer:** Next.js frontend (D2) · **Based on:** workflows 2.3, 2.4, 2.6, 2.7, 2.9, `docs/db-design.md`, `docs/rls-policies.md`, `docs/mcp-tools.md`

## Basics

| Item | Decision |
|---|---|
| Base URL | `http://localhost:8000/api/v1` (run locally) |
| Format | JSON. Dates are `YYYY-MM-DD`, timestamps are ISO 8601 in UTC, ids are UUIDs |
| CORS | Allow `http://localhost:3000` (Next.js dev server) only |
| API docs | FastAPI serves the OpenAPI spec and the interactive `/docs` page, so D2 can try endpoints before the UI exists |
| Sign up / log in | **Not** in this API. The frontend uses Supabase Auth directly (2.1) and sends the session's access token to the API |
| Reads | The frontend reads through this API too, so D2 has one contract and doesn't need to know the tables. RLS still protects direct Supabase reads (2.11) |

## Authentication

Every endpoint except `GET /health` needs this header:

```
Authorization: Bearer <Supabase access token>
```

A FastAPI dependency, `current_user`, verifies the token on every request:
1. It checks the signature against the project's JWKS (`<SUPABASE_URL>/auth/v1/.well-known/jwks.json`, cached), the issuer (`<SUPABASE_URL>/auth/v1`), the audience (`authenticated`), `sub` and expiry. Decided in 3.0.5: the hosted project signs with an **ES256** key, so only asymmetric algorithms are accepted and no legacy JWT secret is used. A 30-second clock-skew allowance is applied, because Supabase's clock ran about 1 s ahead and fresh tokens were otherwise rejected.
2. It reads `sub` (the user id) and `email`.
3. It creates a **per-request Supabase client with the user's token**, so every query runs under RLS (2.11).

A second dependency, `project_role(project_id)`, looks up the caller's role in the project. It's used to give a clear error before the database is touched. RLS checks again either way.

| Problem | Status | Code |
|---|---|---|
| No header | 401 | `AUTH_MISSING` |
| Bad signature, wrong issuer / audience | 401 | `AUTH_INVALID` |
| Token expired | 401 | `AUTH_EXPIRED`. The frontend refreshes the session and retries once |
| Login service (JWKS) can't be reached | 503 | `AUTH_UNAVAILABLE` |
| Not a member of the project | 403 | `NOT_A_PROJECT_MEMBER` |
| Member, but the action needs leader / co-lead | 403 | `EDITOR_ONLY` |
| Action needs the leader | 403 | `LEADER_ONLY` |

## Errors

Every error uses the same shape, including FastAPI's own validation errors, which a custom handler converts:

```json
{
  "error": {
    "code": "INVALID_INPUT",
    "message": "Deadline must be today or later.",
    "details": [{ "field": "deadline", "issue": "before_today" }]
  }
}
```

- `code` is stable, so the frontend switches on it. `message` is for showing to the user. `details` is optional.
- 422 is used for input validation, 409 for conflicts with the current state, and 410 for invites that can't be used any more.
- 5xx errors are logged with a request id, which is sent back in the `X-Request-Id` header. The message never includes stack traces or SQL.

## Endpoints

| Method | Path | Who | Workflow |
|---|---|---|---|
| GET | `/health` | anyone | — |
| GET | `/me` | logged in | 2.1, 2.5 |
| PATCH | `/me` | logged in | 2.1 |
| POST | `/projects` | logged in | 2.2 |
| GET | `/projects/{project_id}` | member | 2.5 |
| PATCH | `/projects/{project_id}` | editor | 2.2 |
| DELETE | `/projects/{project_id}` | leader | PRD §2 |
| GET | `/projects/{project_id}/members` | member | 2.2, 2.5 |
| POST | `/projects/{project_id}/members` | editor | 2.2 |
| PATCH | `/projects/{project_id}/members/{member_id}` | editor | 2.2 |
| DELETE | `/projects/{project_id}/members/{member_id}` | editor | 2.2 |
| PUT | `/projects/{project_id}/members/{member_id}/role` | leader | 2.9 |
| POST | `/projects/{project_id}/members/{member_id}/invite` | editor | 2.3 A |
| GET | `/projects/{project_id}/invites` | editor | 2.3 A |
| DELETE | `/projects/{project_id}/invites/{invite_id}` | editor | 2.3 A |
| POST | `/invites/accept` | logged in | 2.3 B |
| GET | `/projects/{project_id}/plan` | member | 2.5 |
| POST | `/projects/{project_id}/plan/generate` | editor | 2.4 |
| PATCH | `/projects/{project_id}/tasks/{task_id}/status` | member (own task) / editor | 2.6 |
| GET | `/projects/{project_id}/chat` | editor | 2.8 |
| POST | `/projects/{project_id}/chat` | editor | 2.7 |

"Editor" means leader or co-lead. Every `/projects/{project_id}/...` endpoint first checks that the caller is a member (`NOT_A_PROJECT_MEMBER`). An id in the path that isn't in that project gives 404.

---

### `GET /health`
Returns `200 {"status": "ok"}`. It doesn't need a token and doesn't check the database.

### `GET /me`
Returns my profile and my projects, for the home page.

```json
{
  "id": "uuid", "email": "a@b.com", "display_name": "An",
  "projects": [
    { "id": "uuid", "name": "PlanPilot", "deadline": "2027-03-01", "my_role": "leader", "plan_status": "ready" }
  ]
}
```

### `PATCH /me`
Body: `{ "display_name": "An Nguyen" }` (1–100 chars). Returns: the profile. Errors: 422 `INVALID_INPUT`.

---

### `POST /projects` — 2.2
Creates the project **and its team in one request** (decided in 3.2, to match workflow 2.2). It calls `public.create_project()`, which saves the project, makes me its leader and adds the team in one transaction. The team members start with no account (2.3).

Body:
```json
{
  "name": "PlanPilot", "description": "…", "goals": "…", "deadline": "2027-03-01",
  "leader_display_name": "An", "leader_team_role": "PM", "leader_skills": ["Planning"],
  "members": [
    { "display_name": "Binh", "team_role": "BE", "skills": ["Python", "SQL"] }
  ]
}
```
- `goals` and all `leader_*` fields are optional. `leader_display_name` defaults to my profile name.
- `deadline` must be **after today** (2.2 D).
- `members`: 1–50 members, not counting the leader (2.2 L). Each needs `display_name` (1–100 chars) and `team_role` (1–50 chars). `skills` is optional, with up to 20 items, and duplicates are removed.
- Text is trimmed.

Returns: `201` + Project, with a `members` list (Member, leader first).

| 2.2 step | Status | Code |
|---|---|---|
| C / H missing or invalid fields, D deadline not after today, L no members | 422 | `INVALID_INPUT`, with the fields in `details` (e.g. `members.0.team_role`) |
| I two members with the same name (case-insensitive, leader included) | 409 | `DUPLICATE_MEMBER`, with `details` pointing at the member |
| E7 session expired | 401 | `AUTH_EXPIRED` |
| E6 server error | 500 | `INTERNAL_ERROR` |

The database checks the deadline, the member count and duplicate names again, so calling `create_project()` directly can't skip them. If it does catch something, it returns `DEADLINE_NOT_IN_FUTURE`, `MEMBERS_REQUIRED`, `TOO_MANY_MEMBERS` or `DUPLICATE_MEMBER`.

**Project:**
```json
{
  "id": "uuid", "name": "…", "description": "…", "goals": "…", "deadline": "2027-03-01",
  "plan_status": "none | generating | ready", "my_role": "leader | co_lead | member",
  "created_at": "…", "updated_at": "…"
}
```

### `GET /projects/{project_id}`
Returns: Project. The frontend also polls this for `plan_status`.

### `PATCH /projects/{project_id}` — editor
Body: any of `name`, `description`, `goals`, `deadline`.

| Error | Status | Code |
|---|---|---|
| Bad values | 422 | `INVALID_INPUT` |
| New deadline is before existing milestones / tasks end | 409 | `DEADLINE_CONFLICT`, with the affected items in `details` |
| Plan is being generated | 409 | `GENERATION_IN_PROGRESS` |

### `DELETE /projects/{project_id}` — leader
Returns `204`. This also deletes everything in the project (cascade, 2.10). The frontend asks for confirmation first.

---

### `GET /projects/{project_id}/members`
Returns: a list of Member, ordered with the leader first, then co-leads, then members by name.

**Member:**
```json
{
  "id": "uuid", "display_name": "Binh", "email": "binh@x.com", "role": "member",
  "team_role": "BE", "skills": ["Python", "SQL"],
  "joined": true,
  "invite": { "id": "uuid", "state": "pending | expired", "expires_at": "…" }
}
```
`joined` is true when the member is linked to an account. `invite` is the latest pending invite, or `null`.

### `POST /projects/{project_id}/members` — editor, 2.2
Body: `{ "display_name": "Binh", "team_role": "BE", "skills": ["Python"] }`. The new member starts with `role = member` and no account (2.3).

Returns: `201` + Member. Errors: 422 `INVALID_INPUT`, 409 `GENERATION_IN_PROGRESS`.

### `PATCH /projects/{project_id}/members/{member_id}` — editor
Body: any of `display_name`, `team_role`, `skills`. Roles go through `/role`, and email through `/invite`.

Returns: Member. Errors: 404 `MEMBER_NOT_FOUND`, 422 `INVALID_INPUT`.

### `DELETE /projects/{project_id}/members/{member_id}` — editor
Returns `204`. Their tasks become unassigned (2.10).

| Error | Status | Code |
|---|---|---|
| Member not in project | 404 | `MEMBER_NOT_FOUND` |
| Target is the leader | 409 | `LEADER_ROLE_LOCKED` |
| Target is a co-lead | 409 | `DEMOTE_FIRST`. The leader demotes them first (2.9). This matches the RLS delete policy, which only allows `role = member` (2.11) |

### `PUT /projects/{project_id}/members/{member_id}/role` — leader, 2.9
Calls `public.set_member_role()`. Body: `{ "role": "co_lead" }` or `{ "role": "member" }`.

Returns: `200` + Member, and `"changed": false` if the member already had that role (2.9 E5).

| 2.9 step | Status | Code |
|---|---|---|
| E1 caller isn't the leader | 403 | `LEADER_ONLY` |
| E2 target not in project | 404 | `MEMBER_NOT_FOUND` |
| E3 target is the leader | 409 | `LEADER_ROLE_LOCKED` |
| E4 target hasn't joined | 409 | `MEMBER_NOT_JOINED` |
| E6 DB error | 500 | `INTERNAL_ERROR` |
| `role` isn't `member` / `co_lead` | 422 | `INVALID_INPUT` |

---

### `POST /projects/{project_id}/members/{member_id}/invite` — editor, 2.3 A
Body: `{ "email": "binh@x.com" }`. Calls `public.create_invite()` (added in 3.3), which in **one transaction** saves the email on the member (lowercased), revokes any old pending invite, and creates a new one that expires in 7 days. It runs with the caller's own rights, so RLS still applies. The API makes a random token, sends only its SHA-256 hash to the database, and puts the raw token in the link. The link's base comes from `FRONTEND_URL`.

Returns `201`:
```json
{ "invite_id": "uuid", "invite_url": "http://localhost:3000/invite/<token>", "expires_at": "…" }
```
The raw token appears **only in this response**. The database stores its hash (2.10), so the link can't be shown again. Inviting again creates a new link.

| 2.3 A step | Status | Code |
|---|---|---|
| E2 bad email | 422 | `INVALID_INPUT` |
| E3 member already joined | 409 | `MEMBER_ALREADY_JOINED` |
| E4 email used by another member | 409 | `EMAIL_IN_PROJECT` |
| E5 DB error | 500 | `INTERNAL_ERROR` |
| Member not in this project | 404 | `MEMBER_NOT_FOUND` |
| Two invites for the same member at the same moment | 409 | `CONFLICT` (try again) |

### `GET /projects/{project_id}/invites` — editor
Returns: a list of `{ id, member_id, email, state: "pending | expired | accepted | revoked", expires_at, created_at, accepted_at }`. Tokens are never included.

### `DELETE /projects/{project_id}/invites/{invite_id}` — editor
Revokes a pending invite. Returns `204`. Errors: 404 `INVITE_NOT_FOUND`, 409 `INVITE_NOT_PENDING`.

### `POST /invites/accept` — logged in, 2.3 B
The frontend's `/invite/<token>` page sends the user to log in first if needed (2.3 B, step C), then calls this endpoint. It calls `public.accept_invite()`.

Body: `{ "token": "<token>" }`

Returns `200`: `{ "project_id": "uuid", "already_member": false }`. If the user was already in the project, `already_member` is `true` (2.3 B E5) and the frontend redirects the same way.

| 2.3 B step | Status | Code |
|---|---|---|
| E1 token not found | 404 | `INVITE_NOT_FOUND` |
| E2 revoked or already used | 410 | `INVITE_NO_LONGER_VALID` |
| E3 expired | 410 | `INVITE_EXPIRED` |
| E4 logged-in email ≠ invite email | 403 | `INVITE_EMAIL_MISMATCH`, with the invited email partly hidden in `details`, e.g. `b***@x.com` |
| E6 DB error | 500 | `INTERNAL_ERROR`. The invite stays valid |

---

### `GET /projects/{project_id}/plan` — 2.5
Returns the whole plan, with progress numbers worked out on the server:

```json
{
  "plan_status": "ready",
  "progress": { "done": 12, "total": 30 },
  "milestones": [
    {
      "id": "uuid", "title": "…", "description": "…", "start_date": "…", "end_date": "…", "position": 1,
      "progress": { "done": 3, "total": 5 },
      "tasks": [
        {
          "id": "uuid", "title": "…", "description": "…", "start_date": "…", "end_date": "…",
          "estimate_hours": 6, "status": "todo", "completed_at": null,
          "assignee": { "member_id": "uuid", "display_name": "Binh" },
          "is_mine": true, "can_tick": true, "updated_at": "…"
        }
      ]
    }
  ],
  "member_progress": [ { "member_id": "uuid", "display_name": "Binh", "done": 2, "total": 7 } ]
}
```
`is_mine` and `can_tick` tell the UI which checkboxes to enable (2.6). If no plan exists yet, the response has `plan_status = "none"` and `milestones: []`.

### `POST /projects/{project_id}/plan/generate` — editor, 2.4
Body: `{ "replace_existing": false }`

This is **synchronous**: the request waits until the plan is saved or fails, with up to 3 Gemini attempts. The server timeout is 120 s. The frontend shows a progress state and disables the button. While it runs, `plan_status = generating` makes a second request fail with 409 (2.4 D).

Returns: `200` + the same body as `GET /plan`.

How it runs (added in 3.4). The Gemini calls happen between two short transactions, so no database transaction stays open while Gemini works:
1. `public.start_plan_generation(project_id, replace)` checks B, C, D and F, locks the project row, and sets `plan_status = generating` with a new `generation_started_at`. Two clicks at the same moment can't both start.
2. The backend asks Gemini for the plan as JSON that matches a schema. Team members appear as `m1`, `m2` … instead of uuids. The answer is checked against the 2.4 rules, and if it fails, the errors go back to Gemini, at most 3 attempts in total. Each Gemini call also retries 429 and 5xx errors itself. All of it must fit in `PLAN_GENERATION_BUDGET_SECONDS` (110 s).
3. `public.save_generated_plan(project_id, started_at, milestones)` replaces milestones and tasks and sets `plan_status = ready`, all in one transaction. Or `public.cancel_plan_generation(project_id, started_at, previous_status)` puts the status back.

All three functions run with the caller's own rights, so RLS still applies. `started_at` identifies the run: one that was taken over after the 5-minute stale limit can't save over a newer one. The system note in `chat_messages` (Q) is written with the secret key; if that fails, the plan is still saved.

| 2.4 step | Status | Code |
|---|---|---|
| B not an editor | 403 | `EDITOR_ONLY` |
| C missing description / deadline / team | 422 | `PROJECT_INCOMPLETE`, with `details` listing what's missing |
| D generation already running | 409 | `GENERATION_IN_PROGRESS` |
| F–G plan exists and `replace_existing` is false | 409 | `PLAN_EXISTS`. The frontend shows the "replace plan + lose progress" dialog and sends again with `true` |
| E4 Gemini timeout / API error | 503 | `AI_UNAVAILABLE` |
| E5 no valid plan after 2 retries | 502 | `AI_INVALID_OUTPUT` |
| E6 DB error | 500 | `INTERNAL_ERROR` |
| The run was taken over by a newer one (stale limit) | 409 | `GENERATION_SUPERSEDED` |
| Gemini not set up in `.env` | 503 | `AI_UNAVAILABLE` |

On every error, `plan_status` goes back to its earlier value and the old plan stays as it was (2.4).

### `PATCH /projects/{project_id}/tasks/{task_id}/status` — 2.6
Body: `{ "status": "done" }` or `{ "status": "todo" }`

Returns `200`: the updated task plus fresh `progress` for its milestone, its assignee and the whole project, so the UI can update without reloading. `completed_at` and `completed_by` are set by the database trigger (2.11).

| 2.6 step | Status | Code |
|---|---|---|
| E1 not logged in | 401 | `AUTH_*` |
| E2 not a project member | 403 | `NOT_A_PROJECT_MEMBER` |
| E3 task no longer exists | 404 | `TASK_NOT_FOUND`. The frontend reloads the plan |
| E4 not own task and not an editor | 403 | `NOT_YOUR_TASK` |
| E5 DB error | 500 | `INTERNAL_ERROR` |

Setting the status it already has returns `200` with no change, so the call is safe to repeat.

---

### `GET /projects/{project_id}/chat` — editor, 2.8
Query: `limit` (1–100, default 50) and `before` (a message id, for loading older pages).

Returns the newest messages first:
```json
{
  "messages": [
    {
      "id": "uuid", "role": "user | assistant | system", "content": "…",
      "author": { "id": "uuid", "display_name": "An" },
      "changes": { "applied": ["Moved 'API auth' to 14–18 Feb"], "failed": [], "proposed": null },
      "created_at": "…"
    }
  ],
  "next_before": "uuid or null"
}
```
`changes` comes from `chat_messages.tool_calls` and is `null` on user messages. Errors: 422 `INVALID_INPUT` (bad `limit` / `before`).

### `POST /projects/{project_id}/chat` — editor, 2.7
Body: `{ "content": "Move the API milestone one week later" }`

This runs the whole 2.7 loop **synchronously** (up to 5 tool rounds, server timeout 120 s) and returns both saved messages:

```json
{
  "user_message": { "...": "ChatMessage" },
  "assistant_message": { "...": "ChatMessage" },
  "plan_changed": true
}
```
- When `plan_changed` is true, the frontend reloads `GET /plan`.
- When `assistant_message.changes.proposed` is set (a destructive change waiting for a yes, 2.12), the UI can show **Yes / No** quick replies. They just send "Yes" or "No" as the next chat message, since the confirmation lives in the chat.

| 2.7 step | Status | Code |
|---|---|---|
| E1 not an editor | 403 | `EDITOR_ONLY` |
| E2 empty or over 4000 chars | 422 | `INVALID_INPUT` |
| E3 no plan yet | 409 | `NO_PLAN`. Message: "Generate a plan first" |
| Another chat request for this project is still running | 409 | `CHAT_BUSY` |
| Plan is being generated | 409 | `GENERATION_IN_PROGRESS` |
| E4 Gemini timeout / API error | **200** | The error is saved and returned as a `system` message ("AI unavailable, nothing was changed"), because 2.7 keeps it in the chat history |

`CHAT_BUSY`: only one chat turn runs per project at a time (an in-process lock, which is enough for one local backend). This stops a leader and a co-lead from editing the same plan at the same moment.

## Workflow ↔ endpoint check

| Workflow | Endpoint(s) | Every flowchart error has a code? |
|---|---|---|
| 2.1 Sign up / log in (D2) | Supabase Auth in the frontend, then `GET /me` | — (not yet designed) |
| 2.2 Create project + team (D2) | `POST /projects`, `/members` CRUD | — (not yet designed) |
| 2.3 Invite + accept | `POST …/invite`, `GET/DELETE …/invites`, `POST /invites/accept` | ✅ A: E1–E5, B: E1–E6 |
| 2.4 AI plan generation | `POST …/plan/generate` | ✅ E1–E6 + `PLAN_EXISTS` |
| 2.5 View plan (D2) | `GET /projects/{id}`, `GET …/plan`, `GET …/members` | — (not yet designed) |
| 2.6 Tick task | `PATCH …/tasks/{id}/status` | ✅ E1–E5 |
| 2.7 Chatbox edit | `POST …/chat` | ✅ E1–E4 + `CHAT_BUSY` |
| 2.8 Load chat history (D2) | `GET …/chat` | — (not yet designed) |
| 2.9 Promote / demote co-lead | `PUT …/members/{id}/role` | ✅ E1–E6 |

## Open points for the 2.15 cross-check
- **2.1, 2.2, 2.5 and 2.8 (D2)** aren't written yet. The endpoints for them are a first proposal that D2 should check.
- **Generation and chat are synchronous** (up to 120 s). That's simple and fine for a local MVP. If it feels too slow, both can move to `202 Accepted` plus polling `plan_status` later, without changing the URLs.
- **Chat history is editor-only**, as in 2.11. If 2.8 shows the chat to members, `GET …/chat` changes to "member".
