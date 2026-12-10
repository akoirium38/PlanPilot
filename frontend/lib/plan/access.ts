// Role rules for the plan view (PRD section 2). The database (RLS, task 2.11)
// is the real enforcement; these helpers only decide what the UI shows.

import type { Member, MemberRole, Task } from "./types";

// The viewer's role in the project, or null if they are not a member.
export function viewerMemberFor(members: Member[], userId: string): Member | null {
  return members.find((m) => m.user_id === userId) ?? null;
}

// Leader and co-lead can edit the plan (generate, chat edits, invite).
export function canEditPlan(role: MemberRole): boolean {
  return role === "leader" || role === "co_lead";
}

// A member can tick only their own tasks (used by task 3.6).
export function isOwnTask(task: Task, viewer: Member): boolean {
  return task.assignee_member_id !== null && task.assignee_member_id === viewer.id;
}

export function roleLabel(role: MemberRole): string {
  switch (role) {
    case "leader":
      return "Leader";
    case "co_lead":
      return "Co-lead";
    case "member":
      return "Member";
  }
}
