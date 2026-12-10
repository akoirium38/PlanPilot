# 2.12 MCP tool spec

**Owner:** D1 · **Server:** Python, official MCP Python SDK · **Used by:** workflow 2.7 (chatbox edit) · **Based on:** `docs/db-design.md`, `docs/rls-policies.md`

## How the tools are used

```
Leader's chat message
  → FastAPI (MCP client)
      → list_tools → converted to Gemini function declarations
      → Gemini picks tool calls
      → FastAPI calls the tool on the MCP server, adding hidden context
          → MCP server: validate → one transaction → result or ToolError
      → result / error goes back to Gemini (max 5 rounds, 2.7)
```

### Hidden context (never chosen by the model)
Gemini only sees and fills in the tool arguments listed below. The backend adds two values to every call **outside** the arguments, and the server reads them from the request context:

| Value | Why it is hidden |
|---|---|
| `project_id` | Bound to the project whose chat is open. The model can't edit another project, even if a message tells it to |
| User JWT | The server uses it for every database call, so RLS applies (2.11). It's never the service role key |

How they're carried depends on the transport, which is decided in 3.0.4. The recommendation is to run the MCP server on localhost over HTTP and send the JWT as an `Authorization: Bearer` header.

### What the tools do *not* do
These actions have their own workflows and permission checks, so the chat can't do them:
- Tick or untick tasks (2.6)
- Change team members, roles or invites (2.2, 2.3, 2.9)
- Generate a whole new plan (2.4), or delete the project

## Checks on every tool call

```mermaid
flowchart TD
    A[Backend calls tool with args + hidden project_id + JWT] --> B{JWT valid and caller is leader / co-lead of project?}
    B -- No --> E1[ToolError FORBIDDEN, backend stops the loop]
    B -- Yes --> C{Args match the input schema?}
    C -- No --> E2[ToolError INVALID_INPUT with field errors]
    C -- Yes --> D{All referenced ids exist in this project?}
    D -- No --> E3[ToolError NOT_FOUND]
    D -- Yes --> F{Business rules pass?}
    F -- No --> E4[ToolError with rule code + hint]
    F -- Yes --> G{Destructive tool and not confirmed in the chat?}
    G -- Yes --> E5[ToolError NEEDS_CONFIRMATION, nothing written]
    G -- No --> H[Apply in one transaction, RLS checks again]
    H --> I{DB write OK?}
    I -- No --> E6[ToolError DB_ERROR, logged, nothing changed]
    I -- Yes --> J[Return result: updated rows + one-line summary]
```

### Shared business rules
| Code | Rule |
|---|---|
| `NOT_FOUND` | Every `milestone_id` / `task_id` / `member_id` must belong to the hidden `project_id`. An id from another project gets the same answer as one that doesn't exist, so the model learns nothing about other projects |
| `INVALID_DATES` | `start_date <= end_date` |
| `DATE_OUT_OF_RANGE` | Every new or changed date is between today and the project deadline. Dates that a call doesn't change are not checked again |
| `OUTSIDE_MILESTONE` | A task's dates fall inside its milestone's dates. The hint tells the model to call `update_milestone` first |
| `NOT_A_MEMBER` | `assignee_member_id` is a `project_members` row of this project. Members who haven't joined yet are allowed (2.3) |
| `TOO_LONG` | Text lengths follow 2.10 (title 1–200, etc.) |

All dates are `YYYY-MM-DD`. The date "today" uses the server's local date.

### Errors
Every expected failure is raised as the SDK's `ToolError` with the message `"<CODE>: <what is wrong>. <hint>"`. The call then returns `is_error = true` and Gemini reads the message, so it can correct itself (2.7). Any other exception counts as a crash: the model only sees a generic error, and the server logs the traceback.

| Code | Backend reaction |
|---|---|
| `INVALID_INPUT`, `NOT_FOUND`, `INVALID_DATES`, `DATE_OUT_OF_RANGE`, `OUTSIDE_MILESTONE`, `NOT_A_MEMBER`, `TOO_LONG` | Send to Gemini, continue the loop |
| `NEEDS_CONFIRMATION` | Send to Gemini, which asks the leader to confirm in its reply. Save the proposed tool + args in that reply's `tool_calls` (see below) |
| `FORBIDDEN` | Stop the loop and reply "you no longer have permission" (e.g. the leader was demoted in the middle of a chat) |
| `DB_ERROR` | Send to Gemini as "could not save, nothing changed", continue the loop, log it |

## Tools

✋ = destructive or large. It needs the leader's confirmation (see "Confirmation").

### `get_plan`
Read-only. Returns the current plan, so the model works from fresh data after earlier rounds changed it.

| Arg | Type | Required |
|---|---|---|
| — | — | — |

Returns: the project (name, description, goals, deadline), milestones in order with their tasks (id, title, dates, estimate, assignee, status), and team members (id, display name, team role, skills).

### `add_milestone`
| Arg | Type | Required | Rules |
|---|---|---|---|
| `title` | string | yes | 1–200 chars |
| `description` | string | no | |
| `start_date` | date | yes | between today and the deadline |
| `end_date` | date | yes | `>= start_date`, before the deadline |
| `after_milestone_id` | uuid | no | Position: after this milestone. Missing → last |

Returns: the new milestone.

### `update_milestone`
| Arg | Type | Required | Rules |
|---|---|---|---|
| `milestone_id` | uuid | yes | in this project |
| `title`, `description` | string | no | |
| `start_date`, `end_date` | date | no | shared date rules. The milestone must still cover its tasks (`OUTSIDE_MILESTONE`) |

At least one field must be given, or it raises `INVALID_INPUT`. Returns: the updated milestone.

### `shift_milestone`
Moves a milestone **and all of its tasks** by the same number of days ("push milestone 2 back a week").

| Arg | Type | Required | Rules |
|---|---|---|---|
| `milestone_id` | uuid | yes | in this project |
| `days` | integer | yes | −365 to 365, not 0. Positive = later |

All dates after the shift must still be between today and the deadline. The move is all-or-nothing in one transaction. ✋ if the milestone has more than 5 tasks. Returns: the milestone and how many tasks moved.

### `remove_milestone` ✋
| Arg | Type | Required | Rules |
|---|---|---|---|
| `milestone_id` | uuid | yes | in this project |

This also deletes all of the milestone's tasks (cascade, 2.10). Returns: the title and how many tasks were deleted.

### `add_task`
| Arg | Type | Required | Rules |
|---|---|---|---|
| `milestone_id` | uuid | yes | in this project |
| `title` | string | yes | 1–200 chars |
| `description` | string | no | |
| `start_date`, `end_date` | date | yes | shared date rules, inside the milestone |
| `assignee_member_id` | uuid | no | `NOT_A_MEMBER` check. Missing → unassigned |
| `estimate_hours` | number | no | > 0 |

New tasks start as `todo` at the end of the milestone. Returns: the new task.

### `update_task`
| Arg | Type | Required | Rules |
|---|---|---|---|
| `task_id` | uuid | yes | in this project |
| `title`, `description` | string | no | |
| `start_date`, `end_date` | date | no | shared date rules, inside the (new) milestone |
| `estimate_hours` | number | no | > 0 |
| `milestone_id` | uuid | no | Moves the task to another milestone of this project |

At least one field must be given. `status` can't be changed here (2.6). Returns: the updated task.

### `reassign_task`
| Arg | Type | Required | Rules |
|---|---|---|---|
| `task_id` | uuid | yes | in this project |
| `assignee_member_id` | uuid or null | yes | `NOT_A_MEMBER` check. `null` = unassign |

Returns: the task with the old and new assignee names.

### `remove_task` ✋
| Arg | Type | Required | Rules |
|---|---|---|---|
| `task_id` | uuid | yes | in this project |

Returns: the deleted task's title.

### `update_project_scope`
For "change scope". This updates the project text that later plan edits are based on. The model then adds, changes or removes tasks with the other tools.

| Arg | Type | Required | Rules |
|---|---|---|---|
| `description` | string | no | max 5000 chars |
| `goals` | string | no | max 5000 chars |
| `deadline` | date | no | ≥ today. **Every** existing milestone and task must end before the new deadline. If any don't, it raises `DATE_OUT_OF_RANGE` and lists them, so the model shifts them first |

At least one field must be given. ✋ if `deadline` is moved earlier. Returns: the updated fields.

## Confirmation for destructive / large changes (2.7)

There is no separate table: the confirmation lives in the **chat itself**. The proposed change is saved in the assistant message's `chat_messages.tool_calls`, and the leader confirms by replying in the chat.

Every ✋ tool takes one extra argument, `confirmed` (boolean, default `false`).

```mermaid
flowchart TD
    A[Gemini calls a ✋ tool with confirmed = false] --> B[MCP server: run all checks, but don't write]
    B --> C{Checks pass?}
    C -- No --> E1[Normal ToolError back to Gemini]
    C -- Yes --> D[ToolError NEEDS_CONFIRMATION + summary of the change]
    D --> F[Gemini replies: 'This will delete X and its 6 tasks. Confirm?']
    F --> G[Backend saves the reply, with the proposed tool + args in tool_calls]
    G --> H[Leader replies in the chat]
    H --> I{Gemini reads the reply as a clear yes?}
    I -- No / unclear --> J[No tool call: change dropped or Gemini asks again]
    I -- Yes --> K[Gemini calls the same tool with confirmed = true]
    K --> L{Backend: the previous assistant message proposed exactly this tool + args?}
    L -- No --> E2[ToolError NEEDS_CONFIRMATION: Gemini must propose it first]
    L -- Yes --> M[MCP server checks everything again on the current plan, then writes]
    M --> N{OK?}
    N -- No --> E3[ToolError back to Gemini, nothing changed]
    N -- Yes --> O[Save the applied-changes summary to chat_messages, refresh plan]
```

- **The model can't approve its own change.** `confirmed = true` is only accepted if the **immediately previous** assistant message in this chat proposed the same tool with the same arguments, and the leader has replied since then. The backend checks this against the saved `tool_calls`, not against what the model says.
- **A proposal is only valid for one reply.** If the leader writes anything else, the next assistant message replaces the proposal, and an old proposal can't be confirmed later.
- **Changes are checked again on confirm.** Every rule runs again on the current plan, so a proposal that no longer fits the plan fails cleanly.
- **Other tool calls in the same round still run.** Non-destructive calls are applied as usual, and the reply lists what was applied and what is waiting for a yes.
- The system prompt tells Gemini to call with `confirmed = true` only after a clear yes ("yes", "confirm", "go ahead"), and to treat anything else as a no or ask again.

## Implementation notes (for 3.0.4 / 3.7)
- Each tool is one transaction (2.7). Tools that write several rows (`shift_milestone`, and `update_project_scope` with its deadline check) are Postgres functions with `security invoker`, so RLS still applies to them.
- Every write updates `updated_at`. Tool results include it, so the UI can refresh.
- Each result has a `summary` string (e.g. "Moved 'API auth' to 14–18 Feb"). The backend joins them into the applied-changes summary in `chat_messages.tool_calls` (2.7).
- Keep the input schemas simple (flat objects, strings / numbers / booleans / enums) so they convert cleanly to Gemini function declarations. Check what Gemini's schema support allows at 3.0.4.

## Edge cases covered
| Case | Result |
|---|---|
| Model invents an id, or uses one from another project | `NOT_FOUND`, Gemini asks or corrects |
| Assign to someone who isn't on the team | `NOT_A_MEMBER` |
| Move a task outside its milestone | `OUTSIDE_MILESTONE` with a hint to widen the milestone first |
| Pull the deadline in before existing work | `DATE_OUT_OF_RANGE` listing the items to shift first |
| "Delete milestone 3" | Gemini asks in the chat, the leader replies "yes", then it's deleted |
| Model sends `confirmed = true` without asking first | `NEEDS_CONFIRMATION`, nothing changed |
| Plan changed between the ask and the confirm | Every check runs again on confirm, so a stale change fails cleanly |
| Leader demoted during the chat | `FORBIDDEN`, loop stops (RLS would also reject the write) |
| Two tool calls in one round, the second fails | First is applied (own transaction), second goes back as an error. The reply lists both |
