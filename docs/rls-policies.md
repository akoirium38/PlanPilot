# 2.11 Row-level security policies

**Owner:** D1 · **Based on:** `docs/db-design.md` (2.10), `PRD.md` §2 roles, workflows 2.3, 2.4, 2.6, 2.7, 2.9

The SQL here is design-level. The real migration is written in 3.0.3.

## How requests reach the database

| Caller | Key / token | RLS applies? | Used for |
|---|---|---|---|
| Frontend (supabase-js) | anon key + user's session JWT | Yes | Reads (plan view, team, chat history) if D2 reads directly |
| FastAPI backend | anon key + **the user's JWT**, forwarded per request | Yes | All user actions: create project, invite, generate plan, tick task, chat edits |
| MCP server tools | the user's JWT, passed in by the backend with the tool call | Yes | Plan edits from 2.7 |
| FastAPI backend | **service role key** | No (bypasses RLS) | Only for inserting `assistant` / `system` chat messages (2.4, 2.7) |

**Why:** the API checks permissions, and RLS checks them again on every query. A bug in the API or MCP code, or a member calling Supabase directly, still can't get past the database (PRD §6). The service role key stays in the backend's `.env` and is never sent to the browser.

## Rules for every table
- RLS is **enabled** on all 7 tables. A table with no policy for an action denies it.
- Policies are written `to authenticated`. The `anon` role gets no policies, so it can't read or write anything.
- `auth.uid()` is always wrapped as `(select auth.uid())`, so Postgres works it out once per query instead of once per row.
- Membership checks use **security definer helper functions** in a `private` schema. A policy on `project_members` that queried `project_members` again would call itself forever. The helper functions read the table without triggering RLS, which stops that loop. Policies call them as `project_id in (select private.…())`, so the result is cached once per query.

## Helper functions (`private` schema)

All of them are `security definer`, `stable`, use `set search_path = ''`, and only return rows for the current user. Only `authenticated` can execute them.

| Function | Returns | Meaning |
|---|---|---|
| `private.member_project_ids()` | `setof uuid` | Projects where I have a joined `project_members` row (any role) |
| `private.editor_project_ids()` | `setof uuid` | Projects where my role is `leader` or `co_lead` |
| `private.leader_project_ids()` | `setof uuid` | Projects where my role is `leader` |
| `private.my_member_ids()` | `setof uuid` | My own `project_members.id` values, across all projects |
| `private.co_member_user_ids()` | `setof uuid` | `user_id` of everyone in a project I'm in, including me |

Example:

```sql
create schema if not exists private;

create function private.editor_project_ids()
returns setof uuid
language sql
security definer
set search_path = ''
stable
as $$
  select project_id from public.project_members
  where user_id = (select auth.uid())
    and role in ('leader', 'co_lead')
$$;

revoke execute on function private.editor_project_ids() from public;
grant usage on schema private to authenticated;
grant execute on function private.editor_project_ids() to authenticated;
```

## Policies

"Members" means any joined role, "editors" means leader + co-lead, and "leader" means the leader only. The helper used is in brackets.

### `profiles`
| Action | Who | Policy |
|---|---|---|
| SELECT | Me, and anyone I share a project with | `id = (select auth.uid()) or id in (select private.co_member_user_ids())`. The first part covers a new user who isn't in any project yet |
| UPDATE | Me only | `using` / `with check`: `id = (select auth.uid())`. A column grant allows only `display_name` |
| INSERT | — | None. The sign-up trigger on `auth.users` creates the row |
| DELETE | — | None. The row is deleted by cascade from `auth.users` |

### `projects`
| Action | Who | Policy |
|---|---|---|
| SELECT | Members | `id in (select private.member_project_ids())` |
| INSERT | — | None. Projects are created through `public.create_project()` (see below) |
| UPDATE | Editors | `id in (select private.editor_project_ids())`. This covers project details and `plan_status` / `generation_started_at` in 2.4 |
| DELETE | Leader | `id in (select private.leader_project_ids())` (PRD: only the leader deletes a project) |

### `project_members`
| Action | Who | Policy |
|---|---|---|
| SELECT | Members | `project_id in (select private.member_project_ids())`. The whole team, including people who haven't joined yet |
| INSERT | Editors | `with check`: editor of `project_id` **and** `role = 'member'` **and** `user_id is null`. Adds team members (2.2). The leader row comes only from `create_project()` |
| UPDATE | Editors | `using` / `with check`: editor of `project_id`. A **column grant** allows only `display_name`, `team_role`, `skills` and `email`. `role` and `user_id` can only change through `set_member_role()` and `accept_invite()` |
| DELETE | Editors | `using`: editor of `project_id` **and** `role = 'member'`. The leader row is also protected by the trigger from 2.10 |

### `invites`
| Action | Who | Policy |
|---|---|---|
| SELECT | Editors | `project_id in (select private.editor_project_ids())`. The person being invited never reads this table: `accept_invite()` looks up the token |
| INSERT | Editors | `with check`: editor of `project_id` **and** `created_by = (select auth.uid())` **and** `status = 'pending'` |
| UPDATE | Editors, revoke only | `using`: editor of `project_id` and `status = 'pending'`. `with check`: `status = 'revoked'`. Column grant: `status` only. Accepting goes through `accept_invite()` |
| DELETE | — | None. Invites are kept as history |

### `milestones`
| Action | Who | Policy |
|---|---|---|
| SELECT | Members | `project_id in (select private.member_project_ids())` |
| INSERT / UPDATE / DELETE | Editors | `project_id in (select private.editor_project_ids())` (2.4 generation, 2.7 chat edits) |

### `tasks`
| Action | Who | Policy |
|---|---|---|
| SELECT | Members | `project_id in (select private.member_project_ids())` |
| INSERT / DELETE | Editors | `project_id in (select private.editor_project_ids())` |
| UPDATE (editor) | Editors | `using` / `with check`: `project_id in (select private.editor_project_ids())` |
| UPDATE (own task) | Assignee | `using` / `with check`: `assignee_member_id in (select private.my_member_ids())` (2.6) |

The two UPDATE policies are OR'd together. Plain RLS can't say "an assignee may change only `status`", so a **trigger** `private.guard_task_update` (before update) does that:
- If the caller isn't an editor of the project, every column except `status` must stay the same. Otherwise it raises `42501` (insufficient privilege).
- When `status` changes, the trigger sets `completed_at` / `completed_by` itself: `now()` and `auth.uid()` on done, null on todo. The client can't fake who completed a task, and the 2.10 check `(status = 'done') = (completed_at is not null)` always holds.

### `chat_messages`
| Action | Who | Policy |
|---|---|---|
| SELECT | Editors | `project_id in (select private.editor_project_ids())` (see open points) |
| INSERT | Editors, own user messages only | `with check`: editor of `project_id` **and** `role = 'user'` **and** `author_id = (select auth.uid())` |
| INSERT (assistant / system) | Backend only | Through the service role key, which bypasses RLS. Users can't make fake AI replies or system notes |
| UPDATE / DELETE | — | None. The chat is an append-only log |

## Security definer functions called as RPC (`public` schema)

Some actions can't be expressed as plain row access, or they need to touch rows the caller can't see yet. Each one is a Postgres function the API calls. It runs as the function owner and does its own checks, the same ones as the workflow flowchart. All of them raise an error if `auth.uid()` is null, use `set search_path = ''`, and are granted to `authenticated` only.

| Function | Workflow | Checks inside, then writes |
|---|---|---|
| `public.create_project(name, description, deadline, members, goals, leader_display_name, leader_team_role, leader_skills)` → `uuid` | 2.2 | Logged in, deadline after today, 1–50 members, no duplicate names. Inserts the `projects` row, the leader row (`user_id = auth.uid()`) and the team members in one transaction. This is how "exactly one leader" (2.10) starts out. Changed in 3.2 to take the team |
| `public.accept_invite(token text)` → `uuid` (project id) | 2.3 B | Hashes the token and finds the invite. Checks: not revoked or used, not expired, invite email = the caller's email (`auth.jwt() ->> 'email'`), caller not already in the project. Then links `user_id` and marks the invite accepted in one transaction. Each failure raises its own error code so the UI shows the right message |
| `public.set_member_role(member_id uuid, new_role member_role)` | 2.9 | Caller is the project leader. Target exists in that project, isn't the leader, has joined, and `new_role` is `member` or `co_lead`. Then updates `role` |

## Access matrix (used for test 4.2)

| Action | Leader | Co-lead | Member | Non-member | Not logged in |
|---|---|---|---|---|---|
| Read project, team, milestones, tasks | ✅ | ✅ | ✅ | ❌ | ❌ |
| Edit project details, generate plan | ✅ | ✅ | ❌ | ❌ | ❌ |
| Delete project | ✅ | ❌ | ❌ | ❌ | ❌ |
| Add / edit team members | ✅ | ✅ | ❌ | ❌ | ❌ |
| Create / revoke invites | ✅ | ✅ | ❌ | ❌ | ❌ |
| Accept invite (own email) | — | — | — | ✅ via `accept_invite()` | ❌ |
| Promote / demote co-lead | ✅ | ❌ | ❌ | ❌ | ❌ |
| Create / edit / delete milestones and tasks | ✅ | ✅ | ❌ | ❌ | ❌ |
| Tick / untick **own** task | ✅ | ✅ | ✅ | ❌ | ❌ |
| Tick / untick **someone else's** task | ✅ | ✅ | ❌ | ❌ | ❌ |
| Change other fields of own task | ✅ | ✅ | ❌ (trigger) | ❌ | ❌ |
| Read chat, send chat message | ✅ | ✅ | ❌ | ❌ | ❌ |
| Insert assistant / system message | ❌ (service role only) | ❌ | ❌ | ❌ | ❌ |

## Workflow checks ↔ database enforcement

| Workflow step | API / MCP check | Backed by |
|---|---|---|
| 2.3 A "caller is leader or co-lead" | API | `invites` INSERT policy |
| 2.3 B token / expiry / email / already linked | — | `accept_invite()` |
| 2.4 "caller is leader or co-lead" | API | `projects` UPDATE, `milestones` / `tasks` write policies |
| 2.6 "role = leader / co-lead, or own task" | API | `tasks` UPDATE policies + `guard_task_update` trigger |
| 2.7 "caller is leader or co-lead" | API + MCP server | `chat_messages` INSERT, `milestones` / `tasks` write policies |
| 2.9 "caller is the project leader" + target checks | API | `set_member_role()` + leader-row trigger (2.10) |

## Open points for the 2.15 cross-check
- **Can members read the chat?** No workflow says. This design makes chat visible to leader and co-lead only, because members can't use it (2.7). If 2.8 (D2) shows the chat to members, change `chat_messages` SELECT to `member_project_ids()`.
- **Members can see the emails of teammates who haven't joined yet** (`project_members.email`). This is fine for a small team. If it isn't wanted, move `email` to a table only editors can read.
- **2.12 MCP tools must take the user's JWT** from the backend and use it for every database call, never the service role key.
