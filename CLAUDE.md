# PlanPilot — Project Instructions

## Project setup
- **IDE:** VS Code
- **Development methodology:** Waterfall
- **Backend language:** Python (FastAPI + MCP Python SDK), recorded in `PRD.md`
- **Frontend:** Next.js (TypeScript), UI designed in Stitch
- **Auth / DB:** Supabase (Auth, Postgres, row-level security)
- **AI:** Google Gemini (Google AI Studio API key) with tool calling, via an MCP server
- **Deployment:** run locally for now

## Project structure

```
PlanPilot/
├── PRD.md, plan.md          # requirements; Waterfall checklist (mark [x] when done)
├── common_errors.md         # mistakes found so far and their fixes
├── docs/                    # design: api-design, db-design, rls-policies, mcp-tools, workflows/ (2.x flowcharts)
├── supabase/
│   └── migrations/          # schema, RLS, RPC functions (pushed to hosted Supabase; never edit a pushed one)
├── backend/                 # D1: FastAPI + MCP server (uv, Python 3.12+)
│   ├── app/                 # api/v1 routers, ai/ (Gemini, plan generation, tool loop), mcp_server/, auth, permissions
│   ├── scripts/             # seed.py (demo data), get_token.py (demo user token for /docs)
│   ├── tests/               # unit tests; integration/ runs against hosted Supabase (-m integration)
│   └── .env                 # keys, git-ignored (template: .env.example)
└── frontend/                # D2: Next.js (app/, components/, lib/, __tests__/); .env.local git-ignored
```

## Rules

### Language
- Regardless of the input language, all output must be in English.

### Version notes
- This project doesn't use `version.md`. When committing (e.g. `/commit`), skip the `/version-note` check and don't suggest running it.

### Technologies
- Before the development phase (Stage 3) starts, tell the user which languages and technologies will be used.

### Backend language
- Once the backend language is decided in `PRD.md`, record it in this file (under "Project setup") and finish the IDE setup for it:
  - Add language-specific extensions to `.vscode/extensions.json`.
  - Where useful, add `.vscode/launch.json` and `.vscode/tasks.json`.
  - Add language entries to `.gitignore` (e.g. `bin/`, `obj/`).
- If `PRD.md` doesn't state the backend language (when the PRD is written, or before Stage 2 starts), remind the user and recommend a few options that fit the project's needs, with a short reason for each and one marked as recommended (C# by default, unless the PRD suggests a better fit). Record the choice in `PRD.md`.

### Plan (`plan.md`)
- At the start of the project, while designing the stages, if `plan.md` (project root) doesn't exist, remind the user and help them create it.
- `plan.md` is the checklist / to-do list for each Waterfall stage. Mark a task `[x]` as soon as it's done.
- Main stages:
  - **Stage 1: PRD** (sometimes not needed in `plan.md`).
  - **Stage 2: Design** — one task per workflow, plus database tables, then a cross-check of workflows ↔ DB and user approval. Draw each workflow as a Mermaid flowchart (`flowchart TD`), and recommend covering both the happy path and the edge cases (invalid input, errors, duplicates, timeouts, etc.).
  - **Stage 3: Implement** — setup tasks first, then one task per function, each mapped to its Stage 2 workflow.

Example `plan.md`:

```
# Plan & progress

Mark `[x]` as soon as each task is done.

### Stage 2 — Design
- [ ] 2.1 Workflow: Register (Mermaid flowchart: happy path + edge cases)
- [ ] 2.2 Workflow: Log in (Mermaid flowchart: happy path + edge cases)
- [ ] 2.3 Database design `docs/db-design.md` (ERD, tables, constraints)
- [ ] 2.4 Cross-check workflows ↔ DB, user approves design

### Stage 3 — Implement
**Setup**
- [ ] 3.0.1 Initialize backend + unit test framework
- [ ] 3.0.2 Database migration and seed data

**Functions**
- [ ] 3.1 2.1 Register
- [ ] 3.2 2.2 Log in
```

Workflow flowchart example (happy path + edge cases):

```mermaid
flowchart TD
    A[User submits register form] --> B{Input valid?}
    B -- No --> E1[Show validation errors]
    B -- Yes --> C{Email already exists?}
    C -- Yes --> E2[Show 'email taken' error]
    C -- No --> D[Create user in DB]
    D --> F{DB write OK?}
    F -- No --> E3[Show server error, log it]
    F -- Yes --> G[Send confirmation email]
    G --> H[Show success]
```

### Working as Dev 1 or Dev 2
- The team has 2 developers: **Dev 1 (D1)** = backend, AI, MCP; **Dev 2 (D2)** = frontend, UI. Each task in `plan.md` is tagged with its owner.
- When developing (design or implementation work), if it is not known whether the user is Dev 1 or Dev 2 in this session, ask before starting.
- Then work only on that dev's tasks in `plan.md`. For shared tasks (e.g. `D1 (API) + D2 (UI)` or `Both`), do only that dev's part, and don't touch the other dev's tasks or code.

### Stage 3 — Implementation flow
- Implement functions one by one. After each function, stop and wait for the user's go-ahead before starting the next, so they can review it (and possibly use `/explain`).
