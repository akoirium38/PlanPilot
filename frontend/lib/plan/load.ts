// Loads a project's plan for the view (workflow 2.5). Reads go through a
// PlanSource so tests can use fake data; the Supabase source is in supabase-source.ts.

import { viewerMemberFor } from "./access";
import type { Member, Milestone, MilestoneWithTasks, Plan, Project, Task } from "./types";

export interface PlanSource {
  currentUserId(): Promise<string | null>;
  // null when the project does not exist or RLS hides it from this user.
  project(projectId: string): Promise<Project | null>;
  members(projectId: string): Promise<Member[]>;
  milestones(projectId: string): Promise<Milestone[]>;
  tasks(projectId: string): Promise<Task[]>;
}

export type LoadResult =
  | { status: "ok"; plan: Plan; viewer: Member }
  | { status: "unauthenticated" }
  | { status: "not_found" }
  | { status: "error"; message: string };

export const LOAD_ERROR_MESSAGE = "Could not load the plan. Please try again.";

export async function loadPlan(source: PlanSource, projectId: string): Promise<LoadResult> {
  try {
    const userId = await source.currentUserId();
    if (!userId) return { status: "unauthenticated" };

    const project = await source.project(projectId);
    if (!project) return { status: "not_found" };

    const [members, milestones, tasks] = await Promise.all([
      source.members(projectId),
      source.milestones(projectId),
      source.tasks(projectId),
    ]);

    // Non-members get "not found", the same as a missing project (workflow 2.5).
    const viewer = viewerMemberFor(members, userId);
    if (!viewer) return { status: "not_found" };

    return {
      status: "ok",
      viewer,
      plan: { project, members, milestones: groupTasks(milestones, tasks) },
    };
  } catch {
    return { status: "error", message: LOAD_ERROR_MESSAGE };
  }
}

// Sorts milestones and tasks by position, and puts each task under its milestone.
export function groupTasks(milestones: Milestone[], tasks: Task[]): MilestoneWithTasks[] {
  const byPosition = <T extends { position: number }>(a: T, b: T) => a.position - b.position;
  return [...milestones].sort(byPosition).map((milestone) => ({
    ...milestone,
    tasks: tasks.filter((t) => t.milestone_id === milestone.id).sort(byPosition),
  }));
}
