# PlanPilot — Product Requirements Document

> Status: **Approved** (2026-12-10).

## 1. Overview
PlanPilot is an AI team planning assistant. A team leader describes a project and the team (members, roles such as BE/FE, skills). The AI then generates a detailed plan with milestones, tasks, timelines and an assignment for each member. The leader can refine the plan through a chatbox, and members see the shared plan and track their own work.

## 2. Users & roles
| Role | Can do |
|---|---|
| **Leader** (exactly 1 per project) | Create the project, describe the team, generate the plan, edit everything (via chat), invite members, assign/remove co-leads, delete the project |
| **Co-lead** (0 or more) | Same as leader for the plan (generate, edit via chat, invite members), but **cannot** delete the project, change the leader, or assign/remove co-leads |
| **Member** | Join by invite, view the plan, tick **their own** tasks done |

## 3. Key features
| # | Feature | Description |
|---|---|---|
| F1 | Login & sharing | Users sign up / log in. Members join a project by invite and see the shared plan. |
| F2 | Project & team setup | Leader enters project description, goals, deadline, and team members (name, role, skills). |
| F3 | AI plan generation | Turns the project and team details into milestones, tasks, timelines and a per-member workplan. |
| F4 | Chatbox editing | Leader changes scope, reassigns jobs, or shifts timelines and milestones in plain language. The AI applies the changes through MCP tools. |
| F5 | Role-based access | Leader edits everything; members only view the plan and tick their own tasks done. Enforced in the database (RLS), not only in the UI. |
| F6 | Database storage | Projects, members, milestones, tasks and chat history are saved. |
| F7 | Co-lead role | Leader can promote a member to co-lead or demote them back. |
| F8 | Form editing *(optional, if time allows)* | Leader/co-lead edit tasks and milestones with forms, as an alternative to chat. MVP is chat-only. |

## 4. Tech stack
| Layer | Technology |
|---|---|
| Frontend | Next.js (TypeScript), UI designed in Stitch |
| **Backend language** | **Python** (decided 2026-12-10) — FastAPI for the API and AI orchestration |
| AI | Google Gemini with tool calling, via a Google AI Studio API key (model chosen at setup) |
| MCP server | Python (official MCP Python SDK), exposing the plan operations as tools |
| Auth / DB | Supabase: Auth, Postgres, row-level security |

Proposed repo layout: `frontend/` (Next.js), `backend/` (FastAPI + MCP server), `supabase/` (migrations, seed), `docs/` (design docs).

## 5. Team
| Dev | Responsibility |
|---|---|
| Dev 1 | Backend, AI, MCP server |
| Dev 2 | Frontend and UI (Stitch) |

## 6. Non-functional requirements
- Members must never be able to change tasks that are not theirs, even by calling the API or Supabase directly.
- AI edits must be validated before saving (e.g. no task assigned to a non-member, no end date before start date).
- AI calls must handle timeouts and invalid output without corrupting the plan.

## 7. Decisions (2026-12-10)
| Question | Decision |
|---|---|
| LLM provider | Google Gemini via Google AI Studio |
| Manual editing | Both allowed in the long run; MVP is chat-only, forms added if time allows (F8) |
| Multiple leaders | Exactly 1 leader per project, plus an optional co-lead role (F7) |
| Deployment | Run locally for now (frontend + backend on localhost) |
| Member availability | Not collected or used for planning (removed during design, 2026-12-10) |

## 8. Open points
- ~~Supabase: hosted or local?~~ Decided at 3.0.3 (2026-12-10): **hosted** free-tier project, shared by both devs. Migrations live in `supabase/migrations/` and are applied with `npx supabase db push`.
