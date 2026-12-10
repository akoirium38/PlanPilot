# 2.10 Database design

**Owner:** D1 · **Database:** Supabase Postgres · **Based on:** `PRD.md`, workflows 2.3, 2.4, 2.6, 2.7, 2.9

Row-level security (RLS) policies are designed separately in 2.11 (`docs/rls-policies.md`). This document covers tables, keys and constraints.

## Design decisions
- **Roles live in `project_members`**, not on `projects`. The leader is the member row with `role = leader`. A partial unique index allows only one leader per project.
- **Team members exist before they have an account** (2.3). `project_members.user_id` is nullable until the person accepts an invite, so the AI can assign tasks to them right away.
- **Same-project rules are enforced with composite foreign keys.** `tasks` stores `project_id`. `(milestone_id, project_id)` and `(assignee_member_id, project_id)` point to `(id, project_id)` in the parent table. The database itself rejects a task that points to a milestone or member from another project. This backs up the MCP validation in 2.7.
- **Invite tokens are stored as a SHA-256 hash.** The link contains the raw token, and the database only stores its hash. If someone can read the table, they still can't use the invites.
- **"Expired" is not a stored status.** An invite is expired when `status = pending` and `expires_at < now()`.
- **Cross-row rules are checked in the backend and MCP server**, not with database constraints. These are: a milestone's dates must cover its tasks, and every date falls before the project deadline (see 2.4 validation rules).
- **Enums** are Postgres enum types, so a wrong value can't be saved.
- **Deleting a project** cascades to all of its rows.

## ERD

```mermaid
erDiagram
    auth_users ||--|| profiles : "has"
    profiles ||--o{ projects : "created_by"
    profiles |o--o{ project_members : "user_id (null until joined)"
    projects ||--|{ project_members : "has"
    projects ||--o{ invites : "has"
    project_members ||--o{ invites : "invited as"
    projects ||--o{ milestones : "has"
    milestones ||--|{ tasks : "contains"
    projects ||--o{ tasks : "has (denormalized)"
    project_members |o--o{ tasks : "assignee"
    profiles |o--o{ tasks : "completed_by"
    projects ||--o{ chat_messages : "has"
    profiles |o--o{ chat_messages : "author_id"

    profiles {
        uuid id PK "= auth.users.id"
        text email
        text display_name
        timestamptz created_at
    }
    projects {
        uuid id PK
        text name
        text description
        text goals
        date deadline
        plan_status plan_status
        timestamptz generation_started_at
        uuid created_by FK
        timestamptz created_at
        timestamptz updated_at
    }
    project_members {
        uuid id PK
        uuid project_id FK
        uuid user_id FK "nullable"
        text display_name
        text email "nullable"
        member_role role
        text team_role "e.g. BE, FE"
        text_array skills
        timestamptz created_at
    }
    invites {
        uuid id PK
        uuid project_id FK
        uuid member_id FK
        text email
        text token_hash UK
        invite_status status
        timestamptz expires_at
        uuid created_by FK
        timestamptz created_at
        timestamptz accepted_at
        uuid accepted_by FK
    }
    milestones {
        uuid id PK
        uuid project_id FK
        text title
        text description
        date start_date
        date end_date
        int position
        timestamptz created_at
        timestamptz updated_at
    }
    tasks {
        uuid id PK
        uuid project_id FK
        uuid milestone_id FK
        uuid assignee_member_id FK "nullable"
        text title
        text description
        date start_date
        date end_date
        numeric estimate_hours
        task_status status
        timestamptz completed_at
        uuid completed_by FK
        int position
        timestamptz created_at
        timestamptz updated_at
    }
    chat_messages {
        uuid id PK
        uuid project_id FK
        chat_role role
        uuid author_id FK "nullable"
        text content
        jsonb tool_calls "nullable"
        timestamptz created_at
    }
```

## Enum types

| Type | Values | Used by |
|---|---|---|
| `member_role` | `leader`, `co_lead`, `member` | `project_members.role` |
| `plan_status` | `none`, `generating`, `ready` | `projects.plan_status` |
| `invite_status` | `pending`, `accepted`, `revoked` | `invites.status` |
| `task_status` | `todo`, `done` | `tasks.status` |
| `chat_role` | `user`, `assistant`, `system` | `chat_messages.role` |

## Tables

All `id` columns are `uuid` with the default `gen_random_uuid()`. All `created_at` / `updated_at` columns are `timestamptz` with the default `now()`. A shared trigger keeps `updated_at` current.

### `profiles`
One row per Supabase Auth user. A trigger on `auth.users` creates the row at sign-up.

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | PK, FK → `auth.users(id)` on delete cascade |
| `email` | text | not null |
| `display_name` | text | not null, 1–100 chars |
| `created_at` | timestamptz | not null |

### `projects`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | PK |
| `name` | text | not null, 1–120 chars |
| `description` | text | not null, max 5000 chars |
| `goals` | text | nullable, max 5000 chars |
| `deadline` | date | not null |
| `plan_status` | plan_status | not null, default `none` |
| `generation_started_at` | timestamptz | nullable. Set when `plan_status = generating` |
| `created_by` | uuid | not null, FK → `profiles(id)` |
| `created_at`, `updated_at` | timestamptz | not null |

- Check: `(plan_status = 'generating') = (generation_started_at is not null)`.
- **Stuck generation:** if the backend crashes in the middle of 2.4, `plan_status` could stay `generating` forever. The backend treats a generation as stale after 5 minutes (`generation_started_at < now() - interval '5 minutes'`) and lets a new one start.

### `project_members`
The team for one project: the leader, co-leads, and members who have or haven't joined yet.

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | PK |
| `project_id` | uuid | not null, FK → `projects(id)` on delete cascade |
| `user_id` | uuid | nullable, FK → `profiles(id)` on delete set null. Null until the person joins |
| `display_name` | text | not null, 1–100 chars |
| `email` | text | nullable. Set when invited |
| `role` | member_role | not null, default `member` |
| `team_role` | text | nullable, e.g. `BE`, `FE`, `Designer` |
| `skills` | text[] | not null, default `{}` |
| `created_at` | timestamptz | not null |

Constraints and indexes:
- `unique (id, project_id)`: target of the composite foreign keys from `tasks` and `invites`.
- **Exactly one leader:** `unique index on (project_id) where role = 'leader'` allows at most one leader. The project and its leader row are created in one transaction (a Postgres function called by the API in 2.2), so a project never has zero leaders. A trigger blocks deleting the leader row or changing its role (2.9: "leader role can't be changed").
- **Leader and co-lead must have joined:** check `role = 'member' or user_id is not null` (2.9: "member must accept the invite first").
- `unique index on (project_id, user_id) where user_id is not null`: one account joins a project only once (2.3, "user already linked").
- `unique index on (project_id, lower(email)) where email is not null`: the same email can't be used twice in a project (2.3, "email already in project").
- Index on `(user_id)`: for the "my projects" list and RLS lookups.

### `invites`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | PK |
| `project_id` | uuid | not null |
| `member_id` | uuid | not null |
| `email` | text | not null, stored lowercase |
| `token_hash` | text | not null, unique. SHA-256 of the raw token |
| `status` | invite_status | not null, default `pending` |
| `expires_at` | timestamptz | not null, default `now() + interval '7 days'` |
| `created_by` | uuid | not null, FK → `profiles(id)` |
| `created_at` | timestamptz | not null |
| `accepted_at` | timestamptz | nullable |
| `accepted_by` | uuid | nullable, FK → `profiles(id)` |

Constraints and indexes:
- FK `(member_id, project_id)` → `project_members(id, project_id)` on delete cascade. The member must be in the same project.
- `unique index on (member_id) where status = 'pending'`: only one live invite per member. Inviting again first revokes the old one (2.3).
- Check: `(status = 'accepted') = (accepted_at is not null and accepted_by is not null)`.

### `milestones`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | PK |
| `project_id` | uuid | not null, FK → `projects(id)` on delete cascade |
| `title` | text | not null, 1–200 chars |
| `description` | text | nullable |
| `start_date` | date | not null |
| `end_date` | date | not null |
| `position` | int | not null. Display order |
| `created_at`, `updated_at` | timestamptz | not null |

Constraints and indexes:
- Check: `start_date <= end_date`.
- `unique (id, project_id)`: target of the composite foreign key from `tasks`.
- Index on `(project_id, position)`.

### `tasks`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | PK |
| `project_id` | uuid | not null, FK → `projects(id)` on delete cascade |
| `milestone_id` | uuid | not null. Every task belongs to a milestone (2.4) |
| `assignee_member_id` | uuid | nullable. Unassigned is allowed |
| `title` | text | not null, 1–200 chars |
| `description` | text | nullable |
| `start_date` | date | not null |
| `end_date` | date | not null |
| `estimate_hours` | numeric(6,1) | nullable, > 0 |
| `status` | task_status | not null, default `todo` |
| `completed_at` | timestamptz | nullable |
| `completed_by` | uuid | nullable, FK → `profiles(id)` on delete set null |
| `position` | int | not null. Order inside the milestone |
| `created_at`, `updated_at` | timestamptz | not null |

Constraints and indexes:
- FK `(milestone_id, project_id)` → `milestones(id, project_id)` on delete cascade.
- FK `(assignee_member_id, project_id)` → `project_members(id, project_id)` on delete set null (`assignee_member_id`). The column-list form of `SET NULL` needs Postgres 15 or later. Without the column list, `project_id` would be set to null too.
- Check: `start_date <= end_date`.
- Check: `(status = 'done') = (completed_at is not null)` (2.6).
- Index on `(milestone_id, position)` and `(assignee_member_id)`: the plan view, and progress per member.

### `chat_messages`

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | PK |
| `project_id` | uuid | not null, FK → `projects(id)` on delete cascade |
| `role` | chat_role | not null |
| `author_id` | uuid | nullable, FK → `profiles(id)` on delete set null |
| `content` | text | not null, 1–8000 chars |
| `tool_calls` | jsonb | nullable. Summary of applied / failed changes, and a destructive change waiting for the leader's "yes" (2.7, 2.12) |
| `created_at` | timestamptz | not null |

Constraints and indexes:
- Check: `role <> 'user' or author_id is not null`. A user message always has an author. Assistant and system messages may have none.
- Index on `(project_id, created_at desc)`: loads recent history for the Gemini context (2.7) and the chat panel (2.8).

## Workflows ↔ tables

| Workflow | Reads | Writes | Constraint that backs it |
|---|---|---|---|
| 2.1 Sign up / log in *(D2, not yet designed)* | `profiles` | `profiles` (trigger) | — |
| 2.2 Create project + team *(D2, not yet designed)* | — | `projects`, `project_members` | one leader per project, unique email per project |
| 2.3 Invite + accept | `project_members`, `invites` | `invites`, `project_members.user_id` | one pending invite per member, unique user per project, unique email per project, token hash unique |
| 2.4 AI plan generation | `projects`, `project_members` | `projects.plan_status`, `milestones`, `tasks`, `chat_messages` | dates check, task → milestone / assignee in same project |
| 2.5 View plan *(D2, not yet designed)* | `projects`, `milestones`, `tasks`, `project_members` | — | (RLS, 2.11) |
| 2.6 Tick own task | `project_members`, `tasks` | `tasks.status`, `completed_at`, `completed_by` | done ↔ completed_at check (+ RLS) |
| 2.7 Chatbox edit | `projects`, `milestones`, `tasks`, `project_members`, `chat_messages` | `milestones`, `tasks`, `chat_messages` | same as 2.4, user message has an author |
| 2.8 Load chat history *(D2, not yet designed)* | `chat_messages` | — | index `(project_id, created_at desc)` |
| 2.9 Promote / demote co-lead | `project_members` | `project_members.role` | leader row locked, co-lead must have joined |

## Open points for the 2.15 cross-check
- Workflows 2.1, 2.2, 2.5 and 2.8 (D2) aren't written yet. The project fields (`name`, `description`, `goals`, `deadline`) and the team fields (`display_name`, `team_role`, `skills`) come from the PRD and should be checked against 2.2 once it exists.
- Removing a team member isn't in any workflow yet. If it gets added, their tasks become unassigned through `on delete set null`.
