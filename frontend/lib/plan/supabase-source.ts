// Supabase implementation of PlanSource. RLS decides what each query returns.

import { createSupabaseBrowserClient } from "@/lib/supabase/client";
import type { PlanSource } from "./load";
import type { Member, Milestone, Project, Task } from "./types";

// Throws on a Supabase error so loadPlan reports it as a load error.
function check<T>(result: { data: unknown; error: { message: string } | null }): T | null {
  if (result.error) throw new Error(result.error.message);
  return result.data as T | null;
}

export function createSupabasePlanSource(): PlanSource {
  const supabase = createSupabaseBrowserClient();

  return {
    async currentUserId() {
      const { data, error } = await supabase.auth.getUser();
      if (error) throw new Error(error.message);
      return data.user?.id ?? null;
    },

    async project(projectId) {
      const result = await supabase
        .from("projects")
        .select("id, name, description, goals, deadline, plan_status")
        .eq("id", projectId)
        .maybeSingle();
      return check<Project>(result);
    },

    async members(projectId) {
      const result = await supabase
        .from("project_members")
        .select("id, user_id, display_name, team_role, role")
        .eq("project_id", projectId);
      return check<Member[]>(result) ?? [];
    },

    async milestones(projectId) {
      const result = await supabase
        .from("milestones")
        .select("id, title, description, start_date, end_date, position")
        .eq("project_id", projectId);
      return check<Milestone[]>(result) ?? [];
    },

    async tasks(projectId) {
      const result = await supabase
        .from("tasks")
        .select(
          "id, milestone_id, assignee_member_id, title, description, start_date, end_date, status, position",
        )
        .eq("project_id", projectId);
      return check<Task[]>(result) ?? [];
    },
  };
}
