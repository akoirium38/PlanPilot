# PlanPilot — Product Requirements Document

> Status: **Draft**. Waiting for user review (see `plan.md` task 1.2).

## 1. Overview
PlanPilot is an AI team planning assistant. A team leader describes a project and the team (members, roles such as BE/FE, skills, availability). The AI then generates a detailed plan with milestones, tasks, timelines and an assignment for each member. The leader can refine the plan through a chatbox, and members see the shared plan and track their own work.

## 2. Users & roles
| Role | Can do |
|---|---|
| **Leader** | Create the project, describe the team, generate the plan, edit everything (via chat), invite members |
| **Member** | Join by invite, view the plan, tick **their own** tasks done |

## 3. Key features
| # | Feature | Description |
|---|---|---|
| F1 | Login & sharing | Users sign up / log in. Members join a project by invite and see the shared plan. |
| F2 | Project & team setup | Leader enters project description, goals, deadline, and team members (name, role, skills, availability). |
| F3 | AI plan generation | Turns the project and team details into milestones, tasks, timelines and a per-member workplan. |
| F4 | Chatbox editing | Leader changes scope, reassigns jobs, or shifts timelines and milestones in plain language. The AI applies the changes through MCP tools. |
| F5 | Role-based access | Leader edits everything; members only view the plan and tick their own tasks done. Enforced in the database (RLS), not only in the UI. |
| F6 | Database storage | Projects, members, milestones, tasks and chat history are saved. |

## 4. Tech stack
| Layer | Technology |
|---|---|
| Frontend | Next.js (TypeScript), UI designed in Stitch |
| **Backend language** | **Python** (decided 2026-12-10) — FastAPI for the API and AI orchestration |
| AI | An LLM with tool calling (provider: TBD) |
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

## 7. Open questions
- Which LLM provider/model?
- Can the leader also edit the plan manually (forms), or only through chat?
- Can a project have more than one leader?
- Where will it be deployed (e.g. Vercel + a Python host)?
