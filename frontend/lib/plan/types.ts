// Plan data shapes, matching docs/db-design.md (2.10).

export type MemberRole = "leader" | "co_lead" | "member";
export type PlanStatus = "none" | "generating" | "ready";
export type TaskStatus = "todo" | "done";

export type Project = {
  id: string;
  name: string;
  description: string;
  goals: string | null;
  deadline: string; // ISO date (YYYY-MM-DD)
  plan_status: PlanStatus;
};

export type Member = {
  id: string;
  user_id: string | null; // null until the invite is accepted
  display_name: string;
  team_role: string | null;
  role: MemberRole;
};

export type Milestone = {
  id: string;
  title: string;
  description: string | null;
  start_date: string;
  end_date: string;
  position: number;
};

export type Task = {
  id: string;
  milestone_id: string;
  assignee_member_id: string | null;
  title: string;
  description: string | null;
  start_date: string;
  end_date: string;
  status: TaskStatus;
  position: number;
};

export type MilestoneWithTasks = Milestone & { tasks: Task[] };

export type Plan = {
  project: Project;
  members: Member[];
  milestones: MilestoneWithTasks[];
};
