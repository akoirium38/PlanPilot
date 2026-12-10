# Plan & progress

Mark `[x]` as soon as each task is done.
Owner: **D1** = Dev 1 (backend, AI, MCP), **D2** = Dev 2 (frontend, UI), **Both** = shared.

### Stage 1 — PRD
- [x] 1.1 Draft `PRD.md` from the project brief (backend language: Python)
- [x] 1.2 Resolve open questions (Gemini, chat-only MVP, leader + co-lead, run locally)
- [x] 1.3 Confirm co-lead permissions, user approves PRD

### Stage 2 — Design
Each workflow is a Mermaid flowchart (`flowchart TD`) in `docs/workflows/`, covering the happy path and the edge cases (invalid input, errors, duplicates, timeouts, permission denied, etc.).

**Workflows**
- [x] 2.1 Workflow: Sign up / log in (Supabase Auth) — D2
- [x] 2.2 Workflow: Create project + enter team (members, roles, skills) — D2
- [x] 2.3 Workflow: Invite member + accept invite (expired / used / wrong-email invite) — D1
- [x] 2.4 Workflow: AI plan generation with Gemini (timeout, invalid output, regenerate) — D1
- [x] 2.5 Workflow: View plan (leader / co-lead / member view, no access) — D2
- [x] 2.6 Workflow: Member ticks own task done (not own task → denied) — D1
- [x] 2.7 Workflow: Chatbox edit — message → Gemini → MCP tool calls → validate → save → reply (ambiguous request, invalid change, tool error, member tries to edit → denied) — D1
- [x] 2.8 Workflow: Load chat history — D2
- [x] 2.9 Workflow: Leader promotes / demotes co-lead (not leader → denied, target not a member) — D1

**Data, API & UI**
- [x] 2.10 Database design `docs/db-design.md` (ERD, tables: profiles, projects, project_members (role: leader / co_lead / member), invites, milestones, tasks, chat_messages; constraints incl. exactly one leader per project) — D1
- [x] 2.11 Row-level security policies `docs/rls-policies.md` (leader / co-lead / member per table) — D1
- [x] 2.12 MCP tool spec `docs/mcp-tools.md` (e.g. add/update/remove task, reassign task, shift milestone, change scope; inputs, validation, errors) — D1
- [x] 2.13 API design `docs/api-design.md` (FastAPI endpoints, auth with Supabase JWT, request/response shapes) — D1
- [ ] 2.14 UI screens in Stitch (login, project setup, plan view, chat panel, invite, member roles) — D2
- [ ] 2.15 Cross-check workflows ↔ DB ↔ RLS ↔ MCP tools ↔ API ↔ UI, user approves design — Both

### Stage 3 — Implement
**Setup**
- [x] 3.0.1 Initialize backend: Python + FastAPI + pytest, finish VS Code setup (`launch.json`, `tasks.json`) — D1
- [x] 3.0.2 Initialize frontend: Next.js (TypeScript) + test framework — D2
- [x] 3.0.3 Supabase (decide hosted vs local CLI), migrations, RLS policies, seed data — D1
- [x] 3.0.4 MCP server skeleton (Python MCP SDK) + Gemini client with tool calling (Google AI Studio API key in `.env`) — D1
- [ ] 3.0.5 Auth wiring: Supabase Auth in frontend, JWT verification in FastAPI — Both (D1 part done: JWT verification + `GET /me`; D2 part open)

**Functions**
- [x] 3.1 2.1 Sign up / log in — D2
- [ ] 3.2 2.2 Create project + enter team — D1 (API) + D2 (UI) (D1 part done: `POST /projects` with the team in one request; D2 part open)
- [ ] 3.3 2.3 Invite member + accept invite — D1 (API) + D2 (UI) (D1 part done: create / list / revoke / accept invite endpoints; D2 part open)
- [ ] 3.4 2.4 AI plan generation — D1 (AI) + D2 (UI) (D1 part done: `POST /projects/{id}/plan/generate`; D2 part open)
- [x] 3.5 2.5 View plan (role-based) — D2
- [ ] 3.6 2.6 Member ticks own task done — D1 (API/RLS) + D2 (UI)
- [ ] 3.7 2.7 Chatbox edit via MCP tools — D1 (MCP tools + AI) + D2 (chat UI)
- [x] 3.8 2.8 Load chat history — D2
- [ ] 3.9 2.9 Promote / demote co-lead — D1 (API/RLS) + D2 (UI) (D1 part done: `PUT /projects/{id}/members/{member_id}/role`; D2 part open)

### Stage 4 — Test & release
- [ ] 4.1 End-to-end test of all workflows (happy path + edge cases)
- [ ] 4.2 Security check: RLS (member can't edit others' tasks, co-lead can't manage co-leads, non-member can't read project)
- [ ] 4.3 Run locally: setup guide in `README.md` (env vars, start backend + frontend), final review

### Optional — if time allows
- [ ] O.1 Design: workflow for form editing of tasks / milestones (reuses the MCP tool validation) — D1 + D2
- [ ] O.2 Implement: form editing — D1 (API) + D2 (UI)
