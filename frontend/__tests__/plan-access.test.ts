import { describe, expect, it } from "vitest";
import { canEditPlan, isOwnTask, viewerMemberFor } from "@/lib/plan/access";
import type { Member, Task } from "@/lib/plan/types";

const members: Member[] = [
  { id: "m1", user_id: "u1", display_name: "Lee", team_role: null, role: "leader" },
  { id: "m2", user_id: null, display_name: "Pending", team_role: null, role: "member" },
];

const task: Task = {
  id: "t1",
  milestone_id: "ms1",
  assignee_member_id: "m2",
  title: "T",
  description: null,
  start_date: "2027-01-01",
  end_date: "2027-01-02",
  status: "todo",
  position: 1,
};

describe("plan access rules", () => {
  it("finds the viewer by user id", () => {
    expect(viewerMemberFor(members, "u1")?.id).toBe("m1");
    expect(viewerMemberFor(members, "nobody")).toBeNull();
  });

  it("does not match a member who has not joined yet (user_id null)", () => {
    expect(viewerMemberFor(members, "")).toBeNull();
  });

  it("lets leader and co-lead edit, but not members", () => {
    expect(canEditPlan("leader")).toBe(true);
    expect(canEditPlan("co_lead")).toBe(true);
    expect(canEditPlan("member")).toBe(false);
  });

  it("treats only the assignee's tasks as their own", () => {
    expect(isOwnTask(task, members[1])).toBe(true);
    expect(isOwnTask(task, members[0])).toBe(false);
    expect(isOwnTask({ ...task, assignee_member_id: null }, members[1])).toBe(false);
  });
});
